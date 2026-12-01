# macOS 27 on a 12 GB sheng: stability notes (November 2026)

These notes cover a 12 GB / 512 GB Xiaomi Pad 6S Pro (sheng) running zus12873's macOS stack, from 17 to 27 November 2026. They record why the system froze, the diagnostics added, the changes tried, and what worked. The code is on branch `sheng-12gb-macos` (section 9); the build steps are in [macos-12gb.md](macos-12gb.md). 中文版：[macos-12gb-notes.zh.md](macos-12gb-notes.zh.md).

Status: archived until the 12 GB window lands in the current core.

## 1. Setup

| Item | Value |
| --- | --- |
| Device | sheng, 12 GB RAM, SM8550 |
| OS | macOS 27.3 (26C5035r) |
| Core | zus12873/UniXNU `2130c59` (local/on-main-20261117) |
| Loader | zus12873/DarwinBoot `bdb6ff7` (local/window-9g), zus12873/uefi-sheng |
| Window | 9 GiB (`owned_memory_size = 0x240000000`, `owned_memory_floor = 0x8C0000000`); macOS reports about 9.5 GiB |
| Build | `.github/workflows/macos-lab.yml` on GitHub macOS runners |

## 2. Three causes of freezes

All three look the same to the user. The logs separate them.

### 2.1 Full load at high temperature

* Eight cores at full load: 1500 MHz ran 10 minutes of pure compute. 2000 and 2400 MHz froze during the login burst, then the watchdog reset into fastboot.
* With temperature logging (section 4), full frequency drove cpu3-6 to 84–86 °C and the system froze after more than ten seconds above 80 °C. A ceiling starting at 65 °C held the same burst at 75–80 °C.
* The PMIC log shows no over-temperature, UVLO or OCP record. The SoC locks up and the watchdog resets it through PS_HOLD.
* The port has no OS thermal control. Android's thermal-engine is absent, so the SoC heats until the hardware's last-resort limits act. The fix is a thermal governor, not removing limits.

### 2.2 Memory exhaustion

* At 1500 MHz and normal temperature, the system froze after about 20 minutes. In the last 10 s, kernel threads used 33 s of CPU (`VM_memorystatus` 9.2 s, `VM_compressor` 7.6 s, `VM_cswap_trigger` 5.2 s), with repeated `memorystatus: killing_idle_process`.
* `vm.swapusage` and `vm.compressor.swapper.swapouts_total` stayed at 0. No swap file was written.
* The kernel is built with `CONFIG_JETSAM`. Near the compressor limit, `compressor_needs_to_swap()` drops the swap decision and wakes jetsam. `kern.memorystatus_swap_all_apps` is 0 and read-only; only the `kern.swap_all_apps` boot-arg or the device tree `/defaults` node sets it. macOS daemons relaunch after each kill, so the compressor never drains.
* `/System/Volumes/VM` resolves into Data, is writable and has space (core `macos-vm-volume.patch`). Its location is not the problem.
* rponeawa's report of 12 November (`rponeawa/macos-memory-diagnostics-run139`) measured swap growing to 4 GiB under 5 GiB of incompressible data. Swap works under some conditions; it never ran in our tests.

  ![Activity Monitor showing 9.51 GB physical memory and Swap Used: 0 bytes](images/notes/swap-zero-9gb-window.jpg)

  Two separate captures show a different reading: one taken during a Wi-Fi join failure (section 2.4) showed `Swap Used: 316.0 MB`, and one taken while enabling SSH (section 3.5) showed `Swap Used: 320.9 MB`. Against that, two continuous 5-second-interval monitoring sessions over SSH (`ssh-remote/remote.sh`, section 3.5), each running several minutes, read `vm.swapusage: total = 0.00M used = 0.00M` throughout and never saw it move. So swap at ~320 MB is a real, repeatable state we've now seen twice, not a one-off misread — but we don't yet know what triggers it, and it still contradicts "swap never ran" from 2.2 above under the conditions we've tested deliberately (full-core load, slow memory exhaustion). Until we isolate the trigger, read this as: swap can engage, under some condition we haven't pinned down yet, outside of the load patterns this section describes.

### 2.3 Login burst

* After login, dasd, widgets, Siri, the dynamic wallpaper, VTDecoder, Spotlight (mds, mdsync) and the icon service's Metal cache rebuild start together and saturate CPU and memory.
* `disable-jobs=com.apple.dasd` reduced the burst. `sudo mdutil -a -i off` reduces memory pressure further.

  ![Activity Monitor showing dasd at 118% CPU during the login burst](images/notes/login-burst-dasd.jpg)

### 2.4 A Wi-Fi join that never left link-local

* One capture shows the Wi-Fi details sheet with a `169.254.x.x` address — a join that fell back to link-local instead of getting a DHCP lease from the router. The same capture is the one with the anomalous swap reading in 2.2 above.
* We saw this once and did not reproduce it deliberately, so it is recorded here as a single observation, not as a confirmed issue separate from the already-documented 5 GHz freeze-on-join (section 8).

  ![Wi-Fi details sheet showing a 169.254.x.x link-local address; MAC address and nearby SSIDs redacted](images/notes/wifi-link-local-swap-316mb.jpg)

## 3. Diagnostics

### 3.1 PMIC reset reasons (`package/BootReset.c`)

* On PMK8550 (PMIC Gen3), the PON registers (PBS 0x800, HLOS 0x1300) do not hold reasons. The reasons are in the PON log FIFO in SDAM 0x74: push pointer at 0x46, data at 0x4B–0xBF, 4-byte entries `{state, event, data1, data0}`. Entries cross the 117-byte wrap.
* Decode follows Linux `pmic-pon-log.c`:
  * State: 0/6 FAULT, 1 PON, 2 POFF, 3 ON, 4 RESET, 5 OFF, 7 WARM_RESET.
  * Event 06 RESET_TRIGGER: 0x80 KPDPWR_N_S2 (power key held), 0x83 PMIC watchdog, 0x84 PS_HOLD, 0x85 SW_RESET.
  * Event 07 RESET_TYPE: 1 WARM, 4 SHUTDOWN, 7 HARD.
  * Event 09 FAULT_REASON: data0 bit 6 UVLO, bit 5 OVLO; data1 bit 4 FAULT_WATCHDOG, bit 6 RESTART_PON, bit 7 OVERTEMP_STAGE3.
  * Event 0C FUNDAMENTAL_RESET: data0 is S3_RESET_REASON.
* The PON log read during a boot describes the reset that ended the previous boot.

### 3.2 Temperatures (`package/ThermalProbe.cpp`)

* `thermal=1` or `cpufreq=5` maps the three TSENS controllers. Each log round prints `[thermal]`, `[thermal lmh]` and `[thermal limit]`.
* These rows belonged to the `log-power` group. This branch moves `thermal` and `cpu thermal` to LogSys so they are always logged.

### 3.3 Reading the boot log

* A slot's `t=` lags the kernel message timestamps by about 24 s. Align with `[timebase] physical=`.
* The header's `rounds=` can miss the last slots before a reset. Read slots directly from `log.bin` at block `slot_first + 16 × n` and use `[pmic rtc] seconds=` to keep to one boot.

### 3.4 GPU, latency and touch traces (`scripts/sheng-12gb/`)

`read-sheng-log-win.py` (section 8 of [macos-12gb.md](macos-12gb.md)) also saves a `RUN/diag/files` directory with binary trace files alongside `log.bin`. Four decode scripts turn these into JSON/JSONL for frame-timing and input-latency analysis:

| Script | Input | Output |
| --- | --- | --- |
| `decode-gpu-trace.py` | `gpu.trace.bin` | `events.jsonl` + `summary.json`: GPU ring submit/retire, display flips, fences, Turnip render passes |
| `decode-sheng-latency.py` | `kernel.latency.bin` (optionally `--frames kernel.frames.bin`, `--touch kernel.touch.bin`) | `*.jsonl` + `*.analysis.json`: user exceptions, GPU faults, thread waits, GPU counter deltas; narrowed to touch-active windows when `--touch` is given |
| `decode-sheng-touchpath.py` | `kernel.touch.bin` (TPR1 contact stream) | `--jsonl` one row per touch-contact observation (HID result, begin/end, nearest peer, merged peaks) |
| `sheng-latency-report.py` | a `RUN/diag` tree already decoded by the three scripts above | one JSON summary: frame-interval percentiles, GPU-allocation wire times, full-screen pass times over 8.33 ms, encode-thread scheduling, client crashes |

These complement `read-sheng-log-win.py`'s existing `log.bin`/`slots.txt`/`msgbuf.txt` decode; run them after a capture to turn the raw trace files into the frame- and touch-latency figures referenced in section 2.

### 3.5 A live shell over SSH (`scripts/sheng-12gb/ssh-remote/`)

The Settings app's Remote Login toggle doesn't work on this port (`sudo systemsetup -setremotelogin on` fails with "Turning Remote Login on or off requires Full Disk Access privileges"); enable sshd directly instead:

```sh
sudo launchctl enable system/com.openssh.sshd
sudo launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist
```

![Terminal showing systemsetup -setremotelogin failing, then sshd enabled via launchctl enable/bootstrap](images/notes/openssh-sshd-enable.jpg)

Once sshd is running, `ssh-remote/make-key.ps1` generates an SSH key (if needed) and opens GitHub's add-key page; `ssh-remote/ssh-monitor.ps1` (launched by `SSH监控.bat`) prompts for the tablet's IP and account, then streams `ssh-remote/remote.sh` over the connection and tees the output to `ssh-logs/`. `remote.sh` takes one snapshot (`sw_vers`, `vm_stat`, `vm.swapusage`, top memory/CPU processes, uninterruptible/stopped processes, recent kernel log lines, diagnostic reports) and then loops a shorter one every 5 seconds until interrupted.

This is how we found the second `Swap Used: 320.9 MB` reading in section 2.2: a snapshot taken mid-session, not from one of the continuous 5-second loops (those two loops, each several minutes long, stayed at `0.00M` throughout).

![Memory Pressure panel during the same session showing Swap Used: 320.9 MB](images/notes/ssh-remote-login-swap.jpg)

## 4. Thermal governor (`package/CpuFreqProbe.cpp`, `cpufreq=5`)

* Mode 5 is mode 4 (load-based scaling) with a temperature ceiling. It samples every 16 windows (about 256 ms) and takes the hottest of cpu0-2, cpu3-6, cpu7, cpuss and gpu.
* Below `cpufreq-hot` (default 65 °C) there is no thermal ceiling. Each further 5 °C lowers the ceiling one step: 2400, 2000, 1500, 1000 MHz. A step is left 5 °C below the temperature that entered it. Before the first reading the ceiling is 1500 MHz.
* The log row is `[cpu thermal] level hottest peak ceiling changes hot/samples nodata`.
* Measured: with the first step at 75 °C the peak was 86 °C and the system froze. With 65 °C the login burst stayed at 75–80 °C.

## 5. Brightness (merged upstream)

* The Control Center brightness bar was fixed, and the backlight row showed `L st=4 req=0`: the driver worked but received no requests.
* Cause: with `vmm-present` in the device tree, CoreBrightness selects its virtual-device mode and drops requests. The iPadOS fix (`BacklightMode.m` in backboardd) is not loaded on macOS because the macOS profile removes AppSync.
* Fix: zus12873's `macos-vmm-present-proc-filter.patch` (`vmm-hide=`, listed processes read `kern.hv_vmm_present` as 0) with `corebrightnessd` in the list. Brightness works. Upstream merged witheredAd's macOS brightness fix on 28 November.

## 6. Moving a kernel into an existing image

To keep the user's Data seed and avoid Initialize, we moved newly built payloads into an existing boot image. Rules:

1. Replace the whole set from one build: `kernel.macho`, `.json`, `.rootpolicies`, `.gpuaddon`, `.trustcache` and `.adt`. A kernel with another build's root policies stops at `SourceStorage: root policy handoff or authentication failed`.

   ![Boot log showing SourceStorage: root policy handoff or authentication failed @SourceStorage.cpp:311](images/notes/sourcestorage-mismatch.jpg)

2. Use the same build's firmware. The Android kernel section of boot.img is the UEFI firmware with DarwinBoot. Builds on one core accept each other's firmware; a newer core needs its own.
3. Replace the cached seed's Data UUID in the kernel (it appears once as ASCII) with the device's UUID, and keep the image's `scratch-data.img`. `bootimg-payload.py list` finds the UUID by matching the kernel's ASCII UUIDs against the seed's bytes, so it needs an image that boots. Without one, the UUID is in the seed itself: it is an APFS container with one volume named `Data`, and `apfs_vol_uuid` (offset `0xF0` of the volume superblock, `APSB`) is the UUID. `bootimg-payload.py seed-uuid data.dbr` reads it.
4. Kernel arguments are limited to 1000 bytes. Arguments that do not fit can go in `PE_builtin_boot_args` in `package/BootWatchdogPolicy.c`. Keep `ethernet=1`: it is the Wi-Fi network interface, and without it boot stops at 40 %.
5. A `scratch-data.img` left behind by a different build (or omitted) can fail later than the root-policy check in item 1: one capture shows `offline scratch Data mount failed: 2 @kern_exec.c:10124` after the green bar, with the boot otherwise proceeding past the root-policy handoff. We have not isolated the exact mismatch that triggers it (seed vs. kernel vs. image), only that it is a distinct failure from item 1 and from the 9 GiB `Compromised Data` refusal in section 7. Keeping the whole image (kernel, policies and `scratch-data.img`) from one build, per items 1–3, has avoided it so far.

   ![Boot log showing offline scratch Data mount failed: 2 @kern_exec.c:10124](images/notes/scratch-data-mount-failed.jpg)

## 7. Current core and the 12 GB window

We tried the core of 26 November (zus12873 `cf924b2`) for the new GPU stack:

* The official `devicetree.py` and DarwinBoot accept at most 8 GiB. A 9 GiB window gives `DARWINBOOT: boot refused: Compromised Data` in the menu.

  ![UniXNU boot menu showing DARWINBOOT: boot refused: Compromised Data: firmware retained](images/notes/compromised-data-9gb.jpg)
* unixnu's `update_submodules` runs `git submodule update` and restores the core's pinned DarwinBoot. Stage the window-9g checkout with `git add drivers/DarwinBoot` first.
* With the correct loader, the new kernel stopped before its first log line. The 9 GiB window also needs kernel patches from zus12873's older core (4 KiB bootstrap table capacity, excluded ranges inside the window, outside-memory adoption), which the current core lacks.
* A 12 GB device needs those patches in the current core, or an 8 GiB window (untested).

## 8. Changes that did not work

* `sheng-macos-compressor-swap.patch` ([docs/experiments/compressor-swap.patch](experiments/compressor-swap.patch), not applied) keeps the swap decision instead of calling jetsam. Swap still did not run, jetsam no longer freed memory, and the system froze about 2 minutes after boot. This is worse than no patch. A fix must fall back to jetsam when no swap file can be written.
* `kern.swap_all_apps` in the device tree boots when the root policies match, but iPadOS-style app swap only swaps processes marked swappable. Its effect on macOS processes is unconfirmed.
* Six cores: `cpus=` panics in ArmCpu; trimming `cpu_regs` in the ADT boots but did not fix the freezes.
* 5 GHz Wi-Fi freezes on join; 2.4 GHz works.
* USB peripherals get no VBUS.

## 9. Where the code is

Branch `sheng-12gb-macos` holds everything that worked:

| Change | Files |
| --- | --- |
| Extra administrator accounts (`UNIXNU_EXTRA_USERS`) | `.github/workflows/macos-lab.yml`, `scripts/prepare-macos-install.py` |
| Touch, ArmCpu, CpuFreqProbe domains by MPIDR | `package/` |
| PMIC PON log FIFO | `package/BootReset.c` |
| `lite=1` per-user LaunchAgent disables | `package/BootWatchdogPolicy.c` |
| Thermal governor and temperature rows | `package/CpuFreqProbe.cpp`, `package/ThermalProbe.cpp`, `package/BootLog.c` |
| Brightness | `patches/xnu-12377/macos-vmm-present-proc-filter.patch`, `vmm-hide=corebrightnessd` |
| Windows and image tools | `scripts/sheng-12gb/` |

Experiments that failed are kept as patches in [docs/experiments](experiments). Apply them on `sheng-12gb-macos` in this order with `git apply`:

| Patch | Content |
| --- | --- |
| [compressor-swap.patch](experiments/compressor-swap.patch) | Compressor swap patch (section 8); freezes about 2 minutes after boot |
| [next-gpu-workflow.patch](experiments/next-gpu-workflow.patch) | Needs the patch above. Current core `cf924b2`, new GPU (AdrenoMetal `e0d8c3c`), DarwinBoot `bdb6ff7`, 9 GiB devicetree check in the workflow. The kernel stops before its first log line, because the current core lacks zus12873's 9 GiB kernel patches |

The 8 GiB variant (official DarwinBoot and memory limits) was never built and is not kept.

## 10. Credits

* zus12873 (huanmeng): the stack, the 12 GB window, `vmm-hide`, GPU IO coherence.
* rponeawa: swap and memory reports.
* witheredAd and DinnerABC: brightness, power-button sleep.
* The UniXNU maintainers.
