#!/usr/bin/env python3
"""Flash UniXNU's userdata-root.img to sheng's userdata partition in small Android sparse pieces.

fastboot on Windows aborts (std::bad_alloc) on the 17 GB raw image. This script writes one piece at a time
(256 MiB by default) and deletes it after flashing, so the host needs no extra disk space. Each piece is a standard
Android sparse image: RAW for its own range and DONT_CARE for the rest, as fastboot does when it splits.
It writes only the userdata partition.

Usage (Windows PowerShell):
  python flash_userdata_split.py D:\\unixnu\\userdata-root.img

Resume from piece N after a failure:
  python flash_userdata_split.py D:\\unixnu\\userdata-root.img --start N
"""
import argparse
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

BLOCK = 4096
MIB = 1 << 20
SPARSE_MAGIC = 0xED26FF3A
RAW, DONT_CARE = 0xCAC1, 0xCAC3
# magic, major, minor, file_hdr_sz, chunk_hdr_sz, blk_sz, total_blks, total_chunks, image_checksum
FILE_HDR = struct.Struct('<IHHHHIIII')
# chunk_type, reserved, chunk_sz (blocks), total_sz (bytes, header included)
CHUNK_HDR = struct.Struct('<HHII')
COPY = 4 * MIB
# fastboot resparses anything above 1 GiB itself; stay well under it.
MAX_PIECE = 512 * MIB


def run(fastboot, *args):
    try:
        result = subprocess.run([fastboot, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors='replace', timeout=60)
    except FileNotFoundError:
        sys.exit(f'{fastboot} not found. Pass the full path of fastboot.exe with --fastboot.')
    except subprocess.TimeoutExpired:
        sys.exit(f'fastboot {" ".join(args)} timed out; the tablet did not answer.')
    return result.returncode, result.stdout


def getvar(fastboot, name):
    code, text = run(fastboot, 'getvar', name)
    match = re.search(r'^\s*(?:\(bootloader\)\s*)?' + re.escape(name) + r':\s*(\S+)', text, re.MULTILINE)
    if code != 0 or not match:
        sys.exit(f'Cannot read {name}. fastboot output:\n{text}')
    return match.group(1)


def write_piece(image, path, total_blocks, start, count):
    chunks = []
    if start:
        chunks.append((DONT_CARE, start))
    chunks.append((RAW, count))
    tail = total_blocks - start - count
    if tail:
        chunks.append((DONT_CARE, tail))
    with open(path, 'wb') as out:
        out.write(FILE_HDR.pack(SPARSE_MAGIC, 1, 0, FILE_HDR.size, CHUNK_HDR.size, BLOCK,
                                total_blocks, len(chunks), 0))
        for kind, blocks in chunks:
            if kind == DONT_CARE:
                out.write(CHUNK_HDR.pack(DONT_CARE, 0, blocks, CHUNK_HDR.size))
                continue
            out.write(CHUNK_HDR.pack(RAW, 0, blocks, CHUNK_HDR.size + blocks * BLOCK))
            image.seek(start * BLOCK)
            left = blocks * BLOCK
            while left:
                data = image.read(min(COPY, left))
                if not data:
                    sys.exit('The image ended early; it may be incomplete.')
                out.write(data)
                left -= len(data)


def main():
    parser = argparse.ArgumentParser(description='Flash userdata-root.img to the userdata partition in pieces')
    parser.add_argument('image', type=Path, help='the decompressed userdata-root.img')
    parser.add_argument('--start', type=int, default=1, help='first piece to flash (resume after a failure; default 1)')
    parser.add_argument('--piece-mib', type=int, default=256, help='piece size in MiB (default 256, reduced to the tablet limit)')
    parser.add_argument('--fastboot', default='fastboot', help='fastboot executable (default: fastboot on PATH)')
    parser.add_argument('--workdir', type=Path, help='directory for the temporary pieces (default: next to the image)')
    parser.add_argument('--yes', action='store_true', help='skip the confirmation prompt')
    args = parser.parse_args()

    image_path = args.image.resolve()
    if not image_path.is_file():
        sys.exit(f'Image not found: {image_path}')
    size = image_path.stat().st_size
    if size == 0 or size % BLOCK:
        sys.exit(f'Image size {size} is not a multiple of 4096; the file may be incomplete.')
    with open(image_path, 'rb') as image:
        if image.read(8) != b'SHNGROOT':
            sys.exit('The file does not start with SHNGROOT and is not a UniXNU userdata-root.img. Use the decompressed .img.')
    total_blocks = size // BLOCK

    code, text = run(args.fastboot, 'devices')
    devices = [line.split() for line in text.splitlines() if len(line.split()) >= 2 and line.split()[1] == 'fastboot']
    if len(devices) != 1:
        sys.exit(f'Connect exactly one fastboot device; found {len(devices)}. fastboot devices output:\n{text}')
    product = getvar(args.fastboot, 'product')
    if product != 'sheng':
        sys.exit(f'The product is {product}, not sheng; stopped.')
    unlocked = getvar(args.fastboot, 'unlocked')
    if unlocked != 'yes':
        sys.exit(f'The bootloader is not unlocked ({unlocked}); stopped.')
    partition = int(getvar(args.fastboot, 'partition-size:userdata'), 0)
    if size > partition:
        sys.exit(f'The image ({size} bytes) is larger than userdata ({partition} bytes); stopped.')
    download = int(getvar(args.fastboot, 'max-download-size'), 0)

    piece = min(args.piece_mib * MIB, MAX_PIECE, (download - MIB) // MIB * MIB)
    if piece < MIB:
        sys.exit(f'max-download-size is only {download} bytes.')
    piece_blocks = piece // BLOCK
    count = (total_blocks + piece_blocks - 1) // piece_blocks
    if not 1 <= args.start <= count:
        sys.exit(f'--start must be between 1 and {count}.')

    workdir = (args.workdir or image_path.parent).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    piece_path = workdir / 'userdata-piece.simg'

    print(f'Device: {devices[0][0]} (sheng, unlocked)')
    print(f'userdata: {partition / 1e9:.1f} GB; image: {size / 1e9:.2f} GB')
    print(f'Transfer limit {download // MIB} MiB; piece {piece // MIB} MiB; {count} pieces, starting at {args.start}')
    print('This overwrites userdata (all Android user data). Other partitions are untouched.')
    if not args.yes and input('Type YES and press Enter to start: ').strip() != 'YES':
        sys.exit('Cancelled; nothing was written.')

    with open(image_path, 'rb') as image:
        for index in range(args.start, count + 1):
            start = (index - 1) * piece_blocks
            blocks = min(piece_blocks, total_blocks - start)
            print(f'\n===== piece {index}/{count} =====', flush=True)
            write_piece(image, piece_path, total_blocks, start, blocks)
            result = subprocess.run([args.fastboot, 'flash', 'userdata', str(piece_path)])
            if result.returncode != 0:
                sys.exit(f'\nPiece {index} failed. Check the cable, then resume from it with:\n'
                         f'  python "{Path(sys.argv[0]).name}" "{image_path}" --start {index}')
    try:
        os.remove(piece_path)
    except OSError:
        pass
    print(f'\nAll {count} pieces flashed. Next:')
    print('  fastboot reboot bootloader')
    print('  fastboot devices')
    print('  fastboot boot D:\\unixnu\\boot.img')


if __name__ == '__main__':
    main()
