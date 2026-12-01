#!/usr/bin/env python3
"""Inspect and edit the payload volume of a UniXNU sheng boot image (Android boot header v0).

The boot image holds the UEFI firmware (with DarwinBoot) as the Android kernel and the payload volume as the RAM disk:
an UNXNFAT1 container of TianoCompress chunks that together form a FAT32 volume with EFI/UniXNU/unixnu.toml and
EFI/UniXNU/Payloads/ (kernel.macho, its .json, .rootpolicies, .gpuaddon, .trustcache, .adt and scratch-data.img).

  bootimg-payload.py --tiano T list IMG
  bootimg-payload.py --tiano T cat IMG NAME > FILE
  bootimg-payload.py --tiano T args IMG [--add ARG]... [--remove KEY]... [--set KEY=VALUE]... [--out OUT]
  bootimg-payload.py --tiano T transplant --build NEW.img --base OLD.img --uuid DATA-UUID --out OUT [--add ARG]...
  bootimg-payload.py [--tiano T] seed-uuid FILE

NAME is a case-insensitive suffix of a payload path, for example kernel.macho or KERNEL~1.MAC (the volume keeps 8.3 names).
T is the TianoCompress tool from EDK2 (BaseTools/Source/C/TianoCompress).

transplant builds OUT from the firmware and kernel payload set of NEW (a fresh CI build) and the rest of OLD (its Data
seed scratch-data.img and its unixnu.toml): the kernel, .json, .rootpolicies, .gpuaddon, .trustcache and .adt must come
from one build, and so must the firmware. The kernel names the Data volume of the seed it was built with; transplant
replaces that UUID with --uuid, the Data volume of the device, and refreshes kernel_sha256 in the kernel's JSON.

seed-uuid prints the APFS volumes in a Data seed, read from their volume superblocks: FILE is a seed on its own
(data.dbr, scratch-data.img) or a boot image (then --tiano is needed). The volume named Data gives --uuid for transplant
when no image that boots on the device is left to run list on.
"""
import argparse, hashlib, re, struct, subprocess, sys, tempfile, uuid
from pathlib import Path

SET = ('KERNEL~1.MAC', 'KERNEL~1.JSO', 'KERNEL~1.VRO', 'KERNEL~1.GPU', 'KERNEL~1.TRU', 'KERNEL~1.ADT')


class BootImage:
    def __init__(self, path, tiano):
        self.tiano = tiano
        self.img = Path(path).read_bytes()
        if self.img[:8] != b'ANDROID!':
            sys.exit(f'{path}: not an Android boot image')
        ks, _, rs, _, ss, _, _, ps, hv, _ = struct.unpack_from('<10I', self.img, 8)
        if hv != 0 or ss != 0:
            sys.exit(f'{path}: expected header v0 without a second stage')
        self.ps = ps
        self.firmware = self.img[ps:ps + ks]
        roff = ps * (1 + -(-ks // ps))
        self.rd = self.img[roff:roff + rs]
        self.magic, self.size, self.chunk, count = struct.unpack_from('<8sQII', self.rd, 0)
        if self.magic != b'UNXNFAT1':
            sys.exit(f'{path}: payload volume is not UNXNFAT1')
        self.table = [struct.unpack_from('<II', self.rd, 24 + 8 * i) for i in range(count)]
        self.work = Path(tempfile.mkdtemp())
        self.raw = [self._tiano('-d', self.rd[o:o + l]) for o, l in self.table]
        self.fat = bytearray(b''.join(self.raw)[:self.size])
        f = self.fat
        bps, spc, res, nf = struct.unpack_from('<HBHB', f, 11)
        fsz = struct.unpack_from('<I', f, 36)[0]
        self.rootc = struct.unpack_from('<I', f, 44)[0]
        if f[82:87] != b'FAT32':
            sys.exit(f'{path}: payload volume is not FAT32')
        self.cs, self.fat0, self.data0 = bps * spc, res * bps, (res + nf * fsz) * bps
        self.files = {}
        self._walk(self.rootc, '')

    def _tiano(self, mode, data):
        (self.work / 'i').write_bytes(data)
        subprocess.run([self.tiano, mode, '--uefi', '-q', '-o', str(self.work / 'o'), str(self.work / 'i')],
                       check=True, capture_output=True)
        return (self.work / 'o').read_bytes()

    def _next(self, c):
        return struct.unpack_from('<I', self.fat, self.fat0 + 4 * c)[0] & 0x0FFFFFFF

    def _off(self, c):
        return self.data0 + (c - 2) * self.cs

    def _chain(self, c):
        out = []
        while 2 <= c < 0x0FFFFFF8:
            out.append(c)
            c = self._next(c)
        return out

    def _entries(self, c):
        for cl in self._chain(c):
            for o in range(self._off(cl), self._off(cl) + self.cs, 32):
                if self.fat[o] == 0:
                    return
                if self.fat[o] == 0xE5 or self.fat[o + 11] == 0x0F:
                    continue
                yield o

    def _cluster(self, o):
        return (struct.unpack_from('<H', self.fat, o + 20)[0] << 16) | struct.unpack_from('<H', self.fat, o + 26)[0]

    def _walk(self, c, path):
        for o in self._entries(c):
            n = self.fat[o:o + 8].decode('ascii', 'replace').rstrip()
            x = self.fat[o + 8:o + 11].decode('ascii', 'replace').rstrip()
            if n in ('.', '..'):
                continue
            name = n + ('.' + x if x else '')
            attr = self.fat[o + 11]
            if attr & 0x10:
                self._walk(self._cluster(o), path + '/' + name)
            elif not attr & 0x08:
                self.files[path + '/' + name] = (self._chain(self._cluster(o)), struct.unpack_from('<I', self.fat, o + 28)[0], o)

    def pick(self, suffix):
        m = [p for p in self.files if p.upper().endswith(suffix.upper())]
        if len(m) != 1:
            sys.exit(f'{suffix}: {len(m)} matches')
        return m[0]

    def read(self, path):
        ch, sz, _ = self.files[path]
        return bytes(b''.join(self.fat[self._off(c):self._off(c) + self.cs] for c in ch)[:sz])

    def write(self, path, data):
        ch, _, e = self.files[path]
        if len(data) > len(ch) * self.cs:
            sys.exit(f'{path}: {len(data)} bytes do not fit its {len(ch) * self.cs} bytes of clusters')
        struct.pack_into('<I', self.fat, e + 28, len(data))
        self.files[path] = (ch, len(data), e)
        buf = bytes(data) + bytes(len(ch) * self.cs - len(data))
        for i, c in enumerate(ch):
            self.fat[self._off(c):self._off(c) + self.cs] = buf[i * self.cs:(i + 1) * self.cs]

    def save(self, out, firmware=None):
        chunks = []
        for i, (o, l) in enumerate(self.table):
            part = bytes(self.fat[i * self.chunk:(i + 1) * self.chunk])
            if part == self.raw[i][:len(part)]:
                chunks.append(self.rd[o:o + l])
            else:
                chunks.append(self._tiano('-e', part + self.raw[i][len(part):]))
        rd = bytearray(struct.pack('<8sQII', self.magic, self.size, self.chunk, len(chunks))) + bytes(8 * len(chunks))
        ents = []
        for c in chunks:
            ents.append((len(rd), len(c)))
            rd += c
            rd += bytes(-len(rd) % 8)
        for i, en in enumerate(ents):
            struct.pack_into('<II', rd, 24 + 8 * i, *en)
        src = firmware or self
        fw, rd = src.firmware, bytes(rd)
        hdr = bytearray(src.img[:src.ps])
        struct.pack_into('<I', hdr, 8, len(fw))
        struct.pack_into('<I', hdr, 16, len(rd))
        h = hashlib.sha1()
        for p in (fw, rd, b''):
            h.update(p)
            h.update(struct.pack('<I', len(p)))
        hdr[576:608] = h.digest() + bytes(12)
        pad = lambda b: b + bytes(-len(b) % src.ps)
        Path(out).write_bytes(bytes(hdr) + pad(fw) + pad(rd))
        print('sha256', hashlib.sha256(Path(out).read_bytes()).hexdigest())

    def refresh_kernel_sha(self):
        k = hashlib.sha256(self.read(self.pick('KERNEL~1.MAC'))).hexdigest()
        jp = self.pick('KERNEL~1.JSO')
        j = self.read(jp)
        j2 = re.sub(rb'"kernel_sha256": "[0-9a-f]{64}"', b'"kernel_sha256": "' + k.encode() + b'"', j, count=1)
        self.write(jp, j2)

    def toml(self):
        return self.pick('UNIXNU~1.TOM')

    def edit_args(self, add=(), remove=(), set_=()):
        p = self.toml()
        lines = self.read(p).decode().split('\n')
        for n, line in enumerate(lines):
            m = re.match(r'(\s*args\s*=\s*")(.*)("\s*)$', line)
            if not m:
                continue
            toks = m.group(2).split()
            for r in remove:
                toks = [t for t in toks if t != r and not t.startswith(r + '=')]
            for s in set_:
                k = s.split('=', 1)[0]
                idx = [i for i, t in enumerate(toks) if t == k or t.startswith(k + '=')]
                if idx:
                    toks[idx[0]] = s
                else:
                    toks.append(s)
            for x in add:
                if x not in toks:
                    toks.append(x)
            new = ' '.join(toks)
            if len(new) > 1000:
                sys.exit(f'kernel arguments are {len(new)} bytes; the limit is 1000')
            lines[n] = m.group(1) + new + m.group(3)
        self.write(p, '\n'.join(lines).encode())


def data_uuids(kernel, seed):
    """Upper-case UUID strings in the kernel whose binary form is in the seed: the Data volume the kernel was built for."""
    found = set(m.decode() for m in re.findall(rb'[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}', kernel))
    return sorted(u for u in found if set(u) - set('0-') and set(u) - set('F-') and uuid.UUID(u).bytes in seed)


def apfs_volumes(seed):
    """(name, UUID) of each APFS volume superblock (APSB) in the seed, in order, without repeats."""
    seen = []
    i = seed.find(b'APSB')
    while i != -1:
        base = i - 32  # the magic follows the 32-byte object header
        if base >= 0 and len(seed) >= base + 768:
            raw = seed[base + 0xF0:base + 0x100]  # apfs_vol_uuid
            name = seed[base + 0x2C0:base + 0x2C0 + 256].split(b'\0')[0]  # apfs_volname
            try:
                entry = (name.decode(), str(uuid.UUID(bytes=raw)).upper())
            except UnicodeDecodeError:
                entry = None
            if entry and entry[0] and set(raw) != {0} and entry not in seen:
                seen.append(entry)
        i = seed.find(b'APSB', i + 1)
    return seen


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tiano', help='TianoCompress executable (needed for every command that opens a boot image)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('list'); s.add_argument('img')
    s = sub.add_parser('cat'); s.add_argument('img'); s.add_argument('name')
    s = sub.add_parser('args'); s.add_argument('img'); s.add_argument('--out')
    s.add_argument('--add', action='append', default=[]); s.add_argument('--remove', action='append', default=[])
    s.add_argument('--set', action='append', default=[])
    s = sub.add_parser('transplant'); s.add_argument('--build', required=True); s.add_argument('--base', required=True)
    s.add_argument('--uuid', required=True, help='Data volume UUID of the device (from the kernel of an image that boots)')
    s.add_argument('--out', required=True); s.add_argument('--add', action='append', default=[])
    s = sub.add_parser('seed-uuid'); s.add_argument('file')
    a = ap.parse_args()
    if a.cmd != 'seed-uuid' and not a.tiano:
        ap.error('--tiano is required')

    if a.cmd == 'seed-uuid':
        data = Path(a.file).read_bytes()
        if data[:8] == b'ANDROID!':
            if not a.tiano:
                ap.error('--tiano is required to read a boot image')
            b = BootImage(a.file, a.tiano)
            data = b.read(b.pick('SCRATC~1.IMG'))
        vols = apfs_volumes(data)
        if not vols:
            sys.exit(f'{a.file}: no APFS volume superblock found')
        for name, u in vols:
            print(f'{u}  {name}')
        return

    if a.cmd == 'list':
        b = BootImage(a.img, a.tiano)
        for p, (_, sz, _) in sorted(b.files.items()):
            print(f'{sz:>12}  {hashlib.sha256(b.read(p)).hexdigest()[:12]}  {p}')
        print(f'{len(b.firmware):>12}  {hashlib.sha256(b.firmware).hexdigest()[:12]}  (firmware)')
        print('kernel Data UUID matching the seed:', ' '.join(data_uuids(b.read(b.pick('KERNEL~1.MAC')), b.read(b.pick('SCRATC~1.IMG')))) or 'none')
    elif a.cmd == 'cat':
        b = BootImage(a.img, a.tiano)
        sys.stdout.buffer.write(b.read(b.pick(a.name)))
    elif a.cmd == 'args':
        b = BootImage(a.img, a.tiano)
        if not (a.add or a.remove or a.set):
            print(b.read(b.toml()).decode())
            return
        if not a.out:
            sys.exit('--out is required to edit')
        b.edit_args(a.add, a.remove, a.set)
        b.save(a.out)
    elif a.cmd == 'transplant':
        want = str(uuid.UUID(a.uuid)).upper()
        new, base = BootImage(a.build, a.tiano), BootImage(a.base, a.tiano)
        for name in SET:
            data = new.read(new.pick(name))
            if name == 'KERNEL~1.MAC':
                found = data_uuids(data, new.read(new.pick('SCRATC~1.IMG')))
                if len(found) != 1:
                    sys.exit(f'cannot tell the seed UUID in the new kernel: {found}')
                if data.count(found[0].encode()) != 1:
                    sys.exit(f'{found[0]} occurs {data.count(found[0].encode())} times in the kernel')
                data = data.replace(found[0].encode(), want.encode())
                print('kernel Data UUID', found[0], '->', want)
            base.write(base.pick(name), data)
            print('put', name, len(data))
        base.refresh_kernel_sha()
        if a.add:
            base.edit_args(a.add)
        base.save(a.out, firmware=new)


if __name__ == '__main__':
    main()
