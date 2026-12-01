# 在 12 GB sheng 上解锁 Bootloader

sheng 跑 macOS 需要解锁 Bootloader，设备才会运行第三方 boot 镜像。本文按实际发生的
顺序，记录本项目这台 12 GB Pad 6S Pro 是怎么解锁的，方便别人照着走同一条路。问题分析和
macOS 构建本身见 [macos-12gb-notes.zh.md](macos-12gb-notes.zh.md) 与 [README.md](../README.md)。
English: [bootloader-unlock.md](bootloader-unlock.md)。

> **先读这段。**
> - 解锁会**清空平板上的所有用户数据**。开始前先备份。
> - 下面的社区方案会运行一个**闭源第三方工具**，它先用一个已公开的设备漏洞（CVE-2026-43499）拿到临时 Root、把 SELinux 设为宽容，才能写入工程 `abl`。工具来路不明、未经审计：只在你自己的、愿意清空或承担变砖风险的设备上运行，用一个不介意暴露的账号，绝不要在有数据的主力机上跑。
> - 小米**官方 Mi Unlock** 应当优先尝试（第 1 节）。社区工具只是因为官方解锁有等待期和账号/年龄要求才存在，它并不更"正规"，只是更快。
> - 本文只记录操作步骤，不解释漏洞原理；本项目也不转发该工具、它的下载链接或密码。

## 1. 先走官方渠道

小米官方解锁在 sheng 上可用，且解锁后设备状态干净：

1. 平板上登录小米账号，在**设置 → …… → 开发者选项 → 设备解锁状态 → 添加账号和设备**里绑定。
2. 电脑上运行官方 **Mi Unlock** 工具，用同一账号登录，照它的步骤做。
3. 小米有和账号时长挂钩的等待期（常见 7 天或更久）才会放行解锁。

如果你能走官方解锁，就用它，本文余下部分跳过，直接去
[首次安装](README.md#4-首次安装)。下面是本项目实际用到的社区工具，仅作记录。

## 2. 社区方案需要的东西

| 项目 | 说明 |
| --- | --- |
| 平板 | sheng，电量充足，**已开 USB 调试**（开发者选项），数据已备份 |
| Windows 电脑 | **以管理员身份**运行工具；路径不要有空格、括号或非 ASCII 字符 |
| 解锁工具箱 | `Xiaomi-QC解锁BL工具` v2.1（社区"一键解锁BL"工具箱）。此处不提供 |
| 工程包 | sheng 工程 `flash_all` 线刷包（过程中工具会刷它） |
| 官方 ROM 包 | sheng 官方 fastboot 线刷包（最后会重刷一遍） |

本项目这台设备开始时显示 `OS3.0.306.0.WNXCNXM`、安全补丁 `2026-08-01`、
Android 13、内核 `5.15.194`、SELinux `Enforcing`。

## 3. 解锁流程

工具箱是菜单式的，大部分活它自己干。下面是它跑过的各个阶段，以及少数几个需要你操作的点。截图取自本项目的实际运行，设备标识、内核地址和工具的联系方式已涂黑。

1. **确认并检测。** 工具列出支持的机型和清数据警告，问是否继续（`y`）。开了 USB 调试后它通过 adb 连接，打印机型、代号、固件、补丁和 SELinux 状态。
2. **选择宽容/解锁方案。** 它给出 `1` fastboot 宽容（旧）、`2` 最新宽容提权（高版本可用）、`3` 跳过。补丁 `2026.2.1` 及以后 / `OS3.0.3xx` 选 **`2`**。

   ![检测到设备与方案菜单](images/unlock/01-detect.png)

3. **临时 Root + SELinux 宽容。** 方案 2 推送载荷，用 CVE-2026-43499 拿到临时 Root 并把 SELinux 设为 `Permissive`。过程中设备可能卡死或重启——这是正常的，失败就重试。结束时 SELinux 为 `Permissive`。

   ![宽容步骤，漏洞细节已涂黑](images/unlock/02-permissive.png)

4. **写入工程 `abl`。** 工具把 `Pad6SPro_abl.elf` 写入 `abl_a` 和 `abl_b` 两个槽，然后把设备重启进 fastboot。若出现红色感叹号界面，手动进 fastboot 即可，属正常。
5. **fastboot 写权限 + 锁状态检查。** 它擦除 `frp`，确认 fastboot 已有写权限，并检查锁状态（`unlocked: no`）。

   ![abl 已写入、fastboot 有写权限、仍未解锁](images/unlock/03-fastboot-locked.png)

6. **刷入工程包。** 出现提示时，选择工程包的 `flash_all.bat`（路径不要有空格/括号/特殊字符），确认（`y`）。工具完整线刷工程版，把活动槽设为 `a`，重启到 bootloader。

   ![选择工程包的 flash_all.bat](images/unlock/04-flash-engineering.png)

7. **手动选择机型。** 回到 fastboot 后它显示代号 `sheng`、锁状态仍为未解锁，要求为老方案选机型：选 **`2`（小米平板6SPro / Pad 6S Pro）**。这里选错机型是变砖的主要原因——务必选对，拿不准就跳过（`4`）。

   ![机型选择菜单](images/unlock/05-pick-model.png)

8. **绕过校验分区表 + 临时解锁镜像。** 工具写入一张绕过校验的 `gpt_both4` 分区表，并临时启动一个解锁镜像。屏幕会花屏/白屏/黑屏——正常。它提示时手动把设备重启进 fastboot。

   ![绕过校验分区表与临时解锁镜像](images/unlock/06-unlock-image.png)

9. **验证。** 它再次检查锁状态，报告 `unlocked: yes`。随后还原原始 `gpt_both4` 分区表，并清除所有数据（恢复出厂）。

   ![unlocked: yes](images/unlock/07-unlocked.png)

10. **重刷官方 ROM。** 此时 Bootloader 已解锁，选择官方包的 `flash_all.bat` 并确认（`y`）。工具完整线刷官方版，把活动槽设为 `a`，收尾。Bootloader 至此已解锁。

    ![官方重刷完成，解锁完成](images/unlock/08-done.png)

结束时平板已解锁、已清空、回到官方固件——可以进行 macOS
[首次安装](README.md#4-首次安装)。

## 4. Slot B 与第三方 boot

sheng 是 A/B 设备。解锁工具把**活动槽留在 `a`**。macOS 刷到 **B** 槽并从那里启动，
所以首次安装会显式把 B 槽设为活动：

```powershell
fastboot flash boot_b boot.img
fastboot set_active b
```

如果刷完第三方 boot 后起不来，用 `fastboot getvar current-slot` 确认活动槽是 `b`，
再用 `fastboot set_active b` 设一次。完整流程见
[首次安装](README.md#4-首次安装)。

## 5. 出问题时

| 现象 | 含义 / 处理 |
| --- | --- |
| 第 3 步设备卡死或重启 | 宽容阶段的正常现象；重试工具 |
| 红色感叹号界面 | 正常的 fastboot 提示；手动进 fastboot 继续 |
| 第 8 步花屏/白屏/黑屏 | 解锁镜像运行时的正常现象；重启进 fastboot |
| 第 9 步后仍 `unlocked: no` | 临时解锁镜像没生效；从第 7 步重来，检查机型是否选对 |
| fastboot 没有写权限 | 重跑；第 4 步的工程 `abl` 才是授予写权限的那步 |
| 第 7 步选错机型 | 变砖风险高；用官方 fastboot 包救回，再重来 |

设备解锁后不要再重跑解锁工具，并保留工程包和官方包——后续刷机失败时它们是救砖的退路。
