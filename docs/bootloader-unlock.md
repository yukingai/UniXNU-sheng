# Unlocking the bootloader on a 12 GB sheng

macOS on sheng needs an unlocked bootloader so the device will run a third-party
boot image. This page records how the bootloader on this project's 12 GB Pad 6S Pro
was unlocked, in the order the steps happened, so another developer can follow the
same route. Findings and the macOS build itself are in
[macos-12gb-notes.md](macos-12gb-notes.md) and [macos-12gb.md](macos-12gb.md).
中文版：[bootloader-unlock.zh.md](bootloader-unlock.zh.md).

> **Read first.**
> - Unlocking **erases all user data** on the tablet. Back up anything you need before you start.
> - The community route below runs a **closed-source third-party tool** that uses a published device exploit (CVE-2026-43499) to get temporary root and set SELinux permissive before it can write the engineering `abl`. The tool is unverified: run it only on a device you own and are willing to wipe or risk bricking, on an account you don't mind exposing, and never on a daily driver with data on it.
> - Xiaomi's **official Mi Unlock** is the first thing to try (section 1). The community tool only exists because official unlock has a waiting period and age/account requirements; it is not more legitimate, only faster.
> - This page documents the operational steps only. It does not explain the exploit, and this project does not redistribute the tool, its download, or its password.

## 1. Try the official route first

Xiaomi's own unlock works on sheng and leaves the device in a clean state:

1. Create or sign in to a Xiaomi account on the tablet, and bind it in **Settings → … → Developer options → Mi Unlock status → Add account and device**.
2. On a PC, run the official **Mi Unlock** tool, sign in with the same account, and follow its steps.
3. Xiaomi enforces a waiting period (often 7 days or more) tied to account age before it will unlock.

If official unlock is available to you, use it and skip the rest of this page — then go straight to [first install](macos-12gb.md#4-install-for-the-first-time). The sections below are the community tool this project actually used, recorded for reference.

## 2. What you need for the community route

| Item | Notes |
| --- | --- |
| Tablet | sheng, charged, **USB debugging on** (Developer options), data backed up |
| Windows PC | Run the tool **as administrator**; use a path with no spaces, brackets or non-ASCII characters |
| The unlock toolbox | `Xiaomi-QC解锁BL工具` v2.1 (community "一键解锁BL" toolbox). Not provided here |
| Engineering package | sheng engineering `flash_all` package (the tool flashes it mid-process) |
| Official ROM package | sheng official fastboot package `flash_all` (re-flashed at the end) |

This project's device reported `OS3.0.306.0.WNXCNXM`, security patch `2026-08-01`,
Android 13, kernel `5.15.194`, SELinux `Enforcing` at the start.

## 3. The unlock sequence

The toolbox is menu-driven and does most of the work itself. These are the stages it
ran through and the few points where it waits for you. The screenshots are from this
project's run, with device identifiers, kernel addresses and the tool's contact
details blacked out.

1. **Confirm and detect.** The tool lists supported devices and the data-wipe warning, then asks to continue (`y`). With USB debugging on it connects over adb and prints the device model, codename, firmware, patch level and SELinux state.
2. **Pick the permissive/unlock scheme.** It offers `1` fastboot-permissive (old), `2` latest permissive + privilege escalation (for newer patches), `3` skip. For patch `2026.2.1` or later / `OS3.0.3xx`, choose **`2`**.

   ![Device detected and scheme menu](images/unlock/01-detect.png)

3. **Temporary root + SELinux permissive.** Scheme 2 pushes a payload and uses CVE-2026-43499 to get temporary root and set SELinux to `Permissive`. The device may freeze or reboot during this — that is expected; retry if it fails. It ends with SELinux `Permissive`.

   ![Permissive step, exploit details redacted](images/unlock/02-permissive.png)

4. **Write the engineering `abl`.** The tool writes `Pad6SPro_abl.elf` to both `abl_a` and `abl_b`, then reboots the device into fastboot. If a red exclamation screen appears, enter fastboot manually; that is normal.
5. **fastboot write access + lock check.** It erases `frp`, confirms fastboot has write access, and checks the lock state (`unlocked: no`).

   ![abl written, fastboot access, still locked](images/unlock/03-fastboot-locked.png)

6. **Flash the engineering package.** When prompted, select the engineering package's `flash_all.bat` (path with no spaces/brackets/special characters). Confirm (`y`). The tool runs a full fastboot flash of the engineering build, sets the active slot to `a`, and reboots to the bootloader.

   ![Selecting the engineering flash_all.bat](images/unlock/04-flash-engineering.png)

7. **Pick the model manually.** Back in fastboot it shows codename `sheng`, lock state still locked, and asks you to pick the model for the legacy path: choose **`2` (小米平板6SPro / Pad 6S Pro)**. Picking the wrong model here is the main way to brick the device — choose carefully, or skip (`4`) if unsure.

   ![Model selection menu](images/unlock/05-pick-model.png)

8. **Bypass table + temporary unlock image.** The tool writes a verification-bypassing `gpt_both4` partition table and temporarily boots an unlock image. The screen goes garbled/white/black — expected. Reboot the device into fastboot manually when it asks.

   ![Bypass table and temporary unlock image](images/unlock/06-unlock-image.png)

9. **Verify.** It checks the lock state again and reports `unlocked: yes`. It then restores the original `gpt_both4` table and erases all data (factory reset).

   ![unlocked: yes](images/unlock/07-unlocked.png)

10. **Re-flash the official ROM.** With the bootloader now unlocked, select the official package's `flash_all.bat` and confirm (`y`). The tool does a full official flash, sets the active slot to `a`, and finishes. The bootloader is now unlocked.

    ![Official reflash complete, unlock done](images/unlock/08-done.png)

At the end the tablet is unlocked, wiped, and back on stock firmware — ready for the
macOS [first install](macos-12gb.md#4-install-for-the-first-time).

## 4. Slot B and third-party boot

sheng is an A/B device. The unlock tool leaves the **active slot set to `a`**. macOS
is flashed to the **B** slot and booted from there, so the first install sets slot B
active explicitly:

```powershell
fastboot flash boot_b boot.img
fastboot set_active b
```

If a third-party boot image refuses to start after flashing, confirm the active slot
is `b` with `fastboot getvar current-slot` and set it again with `fastboot set_active b`.
See [first install](macos-12gb.md#4-install-for-the-first-time) for the full sequence.

## 5. If something goes wrong

| Symptom | Meaning / action |
| --- | --- |
| Device freezes or reboots during step 3 | Expected during the permissive step; retry the tool |
| Red exclamation screen | Normal fastboot prompt; enter fastboot manually and continue |
| Garbled / white / black screen in step 8 | Expected while the unlock image runs; reboot to fastboot |
| `unlocked: no` after step 9 | The temporary unlock image didn't take; re-run from step 7, check the model choice |
| fastboot has no write access | Re-run; the engineering `abl` in step 4 is what grants it |
| Wrong model picked in step 7 | High brick risk; recover with the official fastboot package, then restart |

Never re-run the unlock tool once the device is unlocked, and keep the engineering and
official packages — they are the recovery path if a later flash fails.
