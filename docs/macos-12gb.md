# macOS 27 on a 12 GB sheng

<p align="center"><a href="../README.md">简体中文</a> | <b>English</b></p>

This guide builds and installs macOS 27.3 (26C5035r) on a 12 GB Xiaomi Pad 6S Pro (sheng) from this fork's
`sheng-12gb-macos` branch, from an unlocked tablet to a booted desktop. It follows the steps of the official
[macOS configuration](https://unixnu.com/porting/macos) page and records what differs on the 12 GB unit. Findings and
measurements are in [macos-12gb-notes.md](macos-12gb-notes.md).

This guide assumes the bootloader is already unlocked. To unlock it, see [bootloader-unlock.md](bootloader-unlock.md).

The branch is zus12873's macOS stack (core `2130c59`, DarwinBoot `local/window-9g`, uefi-sheng) with these additions:

| Addition | Source | Effect |
| --- | --- | --- |
| 9 GiB memory window | zus12873 | macOS reports about 9.5 GiB on the 12 GB unit |
| Thermal governor (`cpufreq=5`) | `package/CpuFreqProbe.cpp` | Lowers the CPU ceiling from 65 °C: 2400, 2000, 1500, 1000 MHz |
| Temperature rows | `package/ThermalProbe.cpp`, `package/BootLog.c` | `[thermal]` and `[cpu thermal]` in every log round |
| PMIC reset reasons | `package/BootReset.c` | The PON log FIFO in the `[reset]` section |
| Brightness | `macos-vmm-present-proc-filter.patch`, `vmm-hide=corebrightnessd` | The Control Center slider drives the backlight |
| Per-user agent disables | `package/BootWatchdogPolicy.c` | `lite=1` also disables LaunchAgents for uid 501–504 |
| Extra administrator accounts | `.github/workflows/macos-lab.yml` | Accounts from the `UNIXNU_EXTRA_USERS` secret |
| Windows tools | `scripts/sheng-12gb/` | Flash userdata, read logs, move kernels between images |

Status: archived. Memory pressure still freezes the system after heavy use (see [Known issues](#9-known-issues)).

## 1. Check host and inputs

| Input | Notes |
| --- | --- |
| Tablet | sheng, 12 GB, bootloader unlocked, Android userdata may be erased |
| Windows PC | [Android platform-tools](https://developer.android.com/tools/releases/platform-tools) (`fastboot`), Python 3 with `pyserial`, about 40 GB free |
| GitHub account | A fork of this repository; builds run on GitHub's macOS runners |
| Platform seed | `UNIXNU_UNIQUE_CHIP_ID`, the device's 8 hex digit seed |
| TianoCompress | From EDK2 `BaseTools/Source/C/TianoCompress`; only for step 6 |

Keep the platform seed, passwords and the Data seed (`data.dbr`) out of every repository.

## 2. Fork and set the secrets

Fork this repository, then add these secrets under **Settings → Secrets and variables → Actions**:

| Secret | Value |
| --- | --- |
| `UNIXNU_UNIQUE_CHIP_ID` | 8 hex digits |
| `UNIXNU_LAB_PASSWORD` | Password of the first administrator, `unixnu` (auto-login) |
| `UNIXNU_EXTRA_USERS` | Optional. One `name:password` per line; each becomes an administrator (uid 502, 503, …). Names are lowercased |

## 3. Build on GitHub

1. Open **Actions → macos-lab → Run workflow** and select the `sheng-12gb-macos` branch.
2. Keep **Build the userdata root image** checked for the first install. Later builds only need the boot image.
3. Start the run. A full build takes 25–40 minutes.

GitHub cancels a job that waits about 15 minutes for a macOS runner. Re-run it, or let a scheduled job re-run it every
15 minutes; the cache keeps later runs short.

Artifacts are kept for one day:

| Artifact | Files |
| --- | --- |
| `sheng-boot` | `boot.img`, `package.manifest.json`, `userdata-root.json` |
| `sheng-macos-27` | Above plus `payload.img`, `kernel.macho`, `prime-list.*`, `userdata-root.img.zst` |

On a public repository anyone signed in to GitHub can download these artifacts while they are kept. `boot.img` carries
the Data seed (`scratch-data.img`), and the seed and `userdata-root.img.zst` hold the password hashes of the accounts
from `UNIXNU_LAB_PASSWORD` and `UNIXNU_EXTRA_USERS`. Keep `retention-days: 1` in `.github/workflows/macos-lab.yml`, or
build in a private repository. The Actions cache (**Actions → Caches**) also holds the seed; delete it when you stop.

## 4. Install for the first time

This erases the Android userdata partition.

```powershell
zstd -d userdata-root.img.zst                          # 17 GB raw image
python scripts\sheng-12gb\flash-userdata-split.py userdata-root.img
fastboot flash boot_b boot.img
fastboot set_active b
fastboot reboot
```

`flash-userdata-split.py` writes 256 MiB sparse pieces, because fastboot on Windows aborts on the 17 GB image. It
checks that the device is an unlocked sheng and resumes with `--start N`.

In the UniXNU menu, choose **Initialize macOS Data and boot** once. It creates the Data volume from the build's seed
and erases any earlier macOS Data. Every later boot uses **Boot**.

## 5. Select the kernel arguments

The arguments are in `EFI/UniXNU/unixnu.toml` inside the boot image, at most 1000 bytes. Arguments that do not fit go in
`PE_builtin_boot_args` in `package/BootWatchdogPolicy.c`, which the kernel reads when the command line lacks them.

| Argument | Value | Effect |
| --- | --- | --- |
| `cpufreq` | `5` | Load-based scaling with the thermal ceiling (`4` without it) |
| `cpufreq-cap` | MHz | Fixed ceiling on top of the thermal one; omit for none |
| `cpufreq-hot` | °C, default 65 | First thermal step |
| `disable-jobs` | `com.apple.dasd,…` | Launch jobs to disable; dasd drives the login burst |
| `lite` | `1` | Disables wallpaper, widget and Siri agents, system and per-user |
| `platform-sleep` | `1` | Display sleep and wake |
| `ethernet` | `1` | Keep: this is the Wi-Fi network interface; without it boot stops at 40 % |
| `log-power` | `1` | Battery and clock rows (temperatures are logged without it) |

To change arguments in a built image:

```sh
python3 scripts/sheng-12gb/bootimg-payload.py --tiano TianoCompress args boot.img --set cpufreq=5 --remove cpufreq-cap --out boot-new.img
```

## 6. Update the boot image and keep Data

A new build's kernel names the Data volume of the cached seed, not the one on the tablet, so flashing its `boot.img`
and choosing Boot fails to mount Data. Initialize would erase Data. Move the new build into the working image instead:

```sh
python3 scripts/sheng-12gb/bootimg-payload.py --tiano TianoCompress list current-boot.img     # shows the device's Data UUID
python3 scripts/sheng-12gb/bootimg-payload.py --tiano TianoCompress transplant \
    --build new-ci-boot.img --base current-boot.img --uuid <Data UUID> --out boot.img
fastboot flash boot_b boot.img
```

`transplant` takes the firmware and the kernel set (`kernel.macho`, `.json`, `.rootpolicies`, `.gpuaddon`,
`.trustcache`, `.adt`) from the new build and the Data seed and `unixnu.toml` from the current image. All of these
must come from one build: other root policies stop at `root policy handoff or authentication failed`, and another
core's firmware leaves the kernel silent after the green bar.

If no image that boots is left to run `list` on, read the UUID from the Data seed itself. The seed is an APFS container
with one volume named `Data`; `seed-uuid` prints the UUID from its volume superblock. It takes a seed on its own
(`data.dbr`, `scratch-data.img`) or a boot image (with `--tiano`):

```sh
python3 scripts/sheng-12gb/bootimg-payload.py seed-uuid data.dbr     # prints <UUID>  Data
```

`transplant` still needs a base image whose `scratch-data.img` is that seed.

## 7. Boot and check

| Checkpoint | Expected |
| --- | --- |
| UniXNU menu | Version, config path and four entries |
| Green bar | DarwinBoot hands off; `boot refused: Compromised Data` here means the loader rejects the memory window |
| Progress bar | Fills; stopping at 40 % with the kernel alive means a missing user space interface (for example `ethernet=1`) |
| Login | Auto-login as `unixnu`; extra accounts in the list |
| Wi-Fi | 2.4 GHz joins; 5 GHz freezes on join |
| Brightness | The Control Center slider moves and the backlight row shows `req` increasing |
| SSH | `sudo systemsetup -setremotelogin on`, then `ssh <user>@<address>` |

Reduce the login burst on the first boots:

```sh
sudo mdutil -a -i off          # Spotlight indexing
```

## 8. Read the boot log

The kernel writes its diagnostic log to a reserved UFS window. To read it after a freeze:

1. Hold **Power + Volume down** until fastboot.
2. Boot the read-only log reader: `fastboot boot sheng-linux-log.img`. Build it with `package/linux-log/build-linux-log-boot.py`; it mounts and writes nothing on UFS.
3. Run `python scripts\sheng-12gb\read-sheng-log-win.py --out sheng-logs`. It finds the reader's COM port, saves `log.bin`, `slots.txt`, `msgbuf.txt` and `latest.txt`, and returns the tablet to fastboot. To skip the command line, put `scripts/sheng-12gb/安装依赖.bat`, `读取日志.bat` and your built `sheng-linux-log.img` in one folder, double-click the former once to install `pyserial`, then double-click `读取日志.bat` to run steps 1–3 (it looks for `fastboot.exe` in that folder or on PATH).
4. For GPU, frame-timing and touch-latency figures, run `decode-gpu-trace.py`, `decode-sheng-latency.py` and `decode-sheng-touchpath.py` on the matching `.bin` files under the capture's `diag/files`, then `sheng-latency-report.py` on the resulting `diag` tree. [macos-12gb-notes.md §3.4](macos-12gb-notes.md#34-gpu-latency-and-touch-traces-scriptssheng-12gb) has the input/output of each script.

Useful rows: `[thermal]` and `[cpu thermal]` for temperatures, `kernel threads` and `KC` for kernel CPU use
(`VM_compressor` and `VM_memorystatus` near the end mean memory pressure), and `[reset]` for the PMIC reset reason of
the previous boot. [macos-12gb-notes.md](macos-12gb-notes.md) explains the decoding and the timing caveats.

## 9. Known issues

| Issue | State |
| --- | --- |
| Freeze under memory pressure | The kernel uses jetsam instead of swap (`CONFIG_JETSAM`); swap never ran. Avoid heavy apps right after boot |
| Full-frequency freezes | Fixed by the thermal governor: the SoC freezes after a few seconds above 80 °C |
| New GPU stack | Needs the current core, which lacks the 9 GiB window's kernel patches |
| 5 GHz Wi-Fi | Freezes on join |
| USB peripherals | No VBUS |

## 10. Credits

zus12873 (huanmeng) for the stack and the 12 GB window, rponeawa for the memory reports, witheredAd and DinnerABC for
brightness and power-button work, and the UniXNU maintainers.
