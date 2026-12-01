# 在 12 GB sheng 上运行 macOS 27

<p align="center"><b>简体中文</b> | <a href="docs/macos-12gb.md">English</a></p>

本文从已解锁的平板开始，用本仓库 `sheng-12gb-macos` 分支构建并安装 macOS 27.3（26C5035r），直到进入桌面。步骤顺序参照官方
[macOS 配置](https://unixnu.com/zh/porting/macos)，并记录 12 GB 机型的不同之处。问题分析与测量数据见
[docs/macos-12gb-notes.zh.md](docs/macos-12gb-notes.zh.md)。

本文假设 Bootloader 已解锁。解锁步骤见 [docs/bootloader-unlock.zh.md](docs/bootloader-unlock.zh.md)。

本分支基于 zus12873 的 macOS 栈（核心 `2130c59`、DarwinBoot `local/window-9g`、uefi-sheng），另加：

| 内容 | 位置 | 作用 |
| --- | --- | --- |
| 9 GiB 内存窗口 | zus12873 | 12 GB 机型上 macOS 显示约 9.5 GiB |
| 温控调速器（`cpufreq=5`） | `package/CpuFreqProbe.cpp` | 65 °C 起逐级降上限：2400、2000、1500、1000 MHz |
| 温度日志 | `package/ThermalProbe.cpp`、`package/BootLog.c` | 每轮日志都有 `[thermal]` 和 `[cpu thermal]` |
| PMIC 复位原因 | `package/BootReset.c` | `[reset]` 中记录 PON 日志 FIFO |
| 亮度调节 | `macos-vmm-present-proc-filter.patch`、`vmm-hide=corebrightnessd` | 控制中心滑块可调背光 |
| 每用户代理停用 | `package/BootWatchdogPolicy.c` | `lite=1` 同时停用 uid 501–504 的 LaunchAgents |
| 额外管理员账户 | `.github/workflows/macos-lab.yml` | 由 `UNIXNU_EXTRA_USERS` 创建 |
| Windows 工具 | `scripts/sheng-12gb/` | 刷写 userdata、读日志、在镜像间移植内核 |

状态：已归档。重度使用后仍会因内存压力卡死（见[已知问题](#9-已知问题)）。

## 1. 准备主机与输入

| 项目 | 说明 |
| --- | --- |
| 平板 | sheng 12 GB，Bootloader 已解锁，Android userdata 可被清除 |
| Windows 电脑 | [Android platform-tools](https://developer.android.com/tools/releases/platform-tools)（`fastboot`）、Python 3 与 `pyserial`、约 40 GB 空闲空间 |
| GitHub 账户 | Fork 本仓库；在 GitHub 的 macOS runner 上构建 |
| 平台种子 | `UNIXNU_UNIQUE_CHIP_ID`，设备的 8 位十六进制种子 |
| TianoCompress | EDK2 `BaseTools/Source/C/TianoCompress`；仅第 6 步需要 |

平台种子、密码和 Data 种子（`data.dbr`）都不要放进任何仓库。

## 2. Fork 并设置 Secrets

Fork 本仓库，在 **Settings → Secrets and variables → Actions** 添加：

| Secret | 值 |
| --- | --- |
| `UNIXNU_UNIQUE_CHIP_ID` | 8 位十六进制 |
| `UNIXNU_LAB_PASSWORD` | 第一个管理员 `unixnu` 的密码（自动登录） |
| `UNIXNU_EXTRA_USERS` | 可选。每行一个 `用户名:密码`，依次成为管理员（uid 502、503……），用户名转为小写 |

## 3. 在 GitHub 上构建

1. 打开 **Actions → macos-lab → Run workflow**，选择 `sheng-12gb-macos` 分支。
2. 首次安装时保持勾选 **Build the userdata root image**；之后只需要 boot 镜像。
3. 开始运行。完整构建约 25–40 分钟。

任务排队约 15 分钟仍未分到 macOS runner 时，GitHub 会取消它。重新运行即可，或用定时任务每 15 分钟重试一次；有缓存后再次构建会快很多。

产物保留一天：

| 产物 | 文件 |
| --- | --- |
| `sheng-boot` | `boot.img`、`package.manifest.json`、`userdata-root.json` |
| `sheng-macos-27` | 以上加 `payload.img`、`kernel.macho`、`prime-list.*`、`userdata-root.img.zst` |

公开仓库的产物在保留期内，任何登录 GitHub 的人都能下载。`boot.img` 里带有 Data 种子（`scratch-data.img`），种子和
`userdata-root.img.zst` 里都有 `UNIXNU_LAB_PASSWORD`、`UNIXNU_EXTRA_USERS` 所建账户的密码哈希。请保持
`.github/workflows/macos-lab.yml` 中的 `retention-days: 1`，或在私有仓库中构建。Actions 缓存（**Actions → Caches**）
里也有种子，不再使用时请删除。

## 4. 首次安装

这一步会清除 Android userdata 分区。

```powershell
zstd -d userdata-root.img.zst                          # 解压后约 17 GB
python scripts\sheng-12gb\flash-userdata-split.py userdata-root.img
fastboot flash boot_b boot.img
fastboot set_active b
fastboot reboot
```

Windows 上的 fastboot 刷 17 GB 镜像会中断，所以 `flash-userdata-split.py` 按 256 MiB 分片写入。它会确认设备是已解锁的
sheng，中断后可用 `--start N` 续写。

在 UniXNU 菜单中选择一次 **Initialize macOS Data and boot**。它用本次构建的种子创建 Data 卷，**会清除原有的 macOS
数据**。以后每次启动都选 **Boot**。

## 5. 选择内核参数

参数写在 boot 镜像内的 `EFI/UniXNU/unixnu.toml`，最长 1000 字节。放不下的参数写进 `package/BootWatchdogPolicy.c`
的 `PE_builtin_boot_args`，命令行中没有时内核会读取它。

| 参数 | 值 | 作用 |
| --- | --- | --- |
| `cpufreq` | `5` | 按负载调频并带温控上限（`4` 为不带温控） |
| `cpufreq-cap` | MHz | 在温控上限之外再加固定上限；不写则无 |
| `cpufreq-hot` | °C，默认 65 | 第一级降频温度 |
| `disable-jobs` | `com.apple.dasd,…` | 停用的启动任务；dasd 是登录后负载高峰的主因 |
| `lite` | `1` | 停用壁纸、小组件、Siri 代理（系统级与每用户） |
| `platform-sleep` | `1` | 息屏与唤醒 |
| `ethernet` | `1` | 必须保留：这是 Wi-Fi 网络接口，去掉后开机停在 40 % |
| `log-power` | `1` | 电池与时钟日志（温度日志不需要它） |

修改已构建镜像的参数：

```sh
python3 scripts/sheng-12gb/bootimg-payload.py --tiano TianoCompress args boot.img --set cpufreq=5 --remove cpufreq-cap --out boot-new.img
```

## 6. 只更新 boot 镜像并保留数据

新构建的内核里写的是缓存种子的 Data 卷 UUID，而不是平板上的那个，所以直接刷它的 `boot.img` 再选 Boot 会挂载 Data
失败；选 Initialize 又会清除数据。应把新构建移植到正在使用的镜像里：

```sh
python3 scripts/sheng-12gb/bootimg-payload.py --tiano TianoCompress list current-boot.img     # 显示设备的 Data UUID
python3 scripts/sheng-12gb/bootimg-payload.py --tiano TianoCompress transplant \
    --build new-ci-boot.img --base current-boot.img --uuid <Data UUID> --out boot.img
fastboot flash boot_b boot.img
```

`transplant` 从新构建取固件和整套内核文件（`kernel.macho`、`.json`、`.rootpolicies`、`.gpuaddon`、`.trustcache`、
`.adt`），从当前镜像保留 Data 种子和 `unixnu.toml`。这些文件必须来自同一次构建：root policy 不配套会停在
`root policy handoff or authentication failed`；固件来自其他核心则绿条之后内核没有任何输出。

如果已经没有能启动的镜像可以运行 `list`，可以直接从 Data 种子读出 UUID。种子是一个 APFS 容器，只有一个名为 `Data`
的卷；`seed-uuid` 从它的卷超级块读出 UUID。参数可以是单独的种子（`data.dbr`、`scratch-data.img`），也可以是启动镜像
（需加 `--tiano`）：

```sh
python3 scripts/sheng-12gb/bootimg-payload.py seed-uuid data.dbr     # 输出 <UUID>  Data
```

`transplant` 仍然需要一个 `scratch-data.img` 正是这份种子的基础镜像。

## 7. 启动与检查

| 检查点 | 正常表现 |
| --- | --- |
| UniXNU 菜单 | 版本、配置路径和四个选项 |
| 绿条 | DarwinBoot 交接；此处出现 `boot refused: Compromised Data` 表示加载器拒绝该内存窗口 |
| 进度条 | 走满；内核正常但停在 40 % 表示缺少用户态接口（如 `ethernet=1`） |
| 登录 | 自动登录 `unixnu`；额外账户出现在列表中 |
| Wi-Fi | 2.4 GHz 可连接；5 GHz 连接时卡死 |
| 亮度 | 控制中心滑块可调，背光日志中 `req` 随之变化 |
| SSH | `sudo systemsetup -setremotelogin on`，然后 `ssh <用户>@<地址>` |

前几次开机可关闭索引以减轻登录后负载：

```sh
sudo mdutil -a -i off          # Spotlight 索引
```

## 8. 读取启动日志

内核把诊断日志写到 UFS 上的保留区域。卡死后读取：

1. 按住 **电源 + 音量下** 进入 fastboot。
2. 启动只读日志读取器：`fastboot boot sheng-linux-log.img`。用 `package/linux-log/build-linux-log-boot.py` 生成；它不挂载、不写入 UFS。
3. 运行 `python scripts\sheng-12gb\read-sheng-log-win.py --out sheng-logs`。脚本自动找到串口，保存 `log.bin`、`slots.txt`、`msgbuf.txt`、`latest.txt`，并让平板回到 fastboot。不想敲命令行的话，把 `scripts/sheng-12gb/安装依赖.bat`、`读取日志.bat` 和编译好的 `sheng-linux-log.img` 放进同一个文件夹，先双击前者装好 `pyserial`（只需一次），以后双击`读取日志.bat`就会自动完成上面第 1–3 步（它会在当前文件夹、系统 PATH 里找 `fastboot.exe`）。
4. 要看 GPU、帧延迟、触摸延迟数据，对 `diag/files` 下对应的 `.bin` 文件依次跑 `decode-gpu-trace.py`、`decode-sheng-latency.py`、`decode-sheng-touchpath.py`，再对解码出来的 `diag` 目录跑 `sheng-latency-report.py`。每个脚本的输入输出见 [docs/macos-12gb-notes.zh.md 第 3.4 节](docs/macos-12gb-notes.zh.md#34-gpu延迟与触摸轨迹scriptssheng-12gb)。

重点日志：`[thermal]` 与 `[cpu thermal]` 看温度；`kernel threads` 与 `KC` 看内核 CPU 占用（末尾出现 `VM_compressor`、
`VM_memorystatus` 表示内存压力）；`[reset]` 看上次开机的 PMIC 复位原因。解码方法和时间对齐的注意事项见
[docs/macos-12gb-notes.zh.md](docs/macos-12gb-notes.zh.md)。

## 9. 已知问题

| 问题 | 状态 |
| --- | --- |
| 内存压力下卡死 | 内核用 jetsam 而非交换（`CONFIG_JETSAM`），交换从未生效。开机后不要马上开重型应用 |
| 满频卡死 | 已由温控解决：SoC 超过 80 °C 数秒后卡死 |
| 新 GPU 栈 | 需要新核心，而新核心缺少 9 GiB 窗口所需的内核补丁 |
| 5 GHz Wi-Fi | 连接时卡死 |
| USB 外设 | 无 VBUS 供电 |

## 10. 致谢

zus12873（huanmeng）提供本栈与 12 GB 窗口；rponeawa 提供内存诊断报告；witheredAd 与 DinnerABC 完成亮度与电源键工作；以及
UniXNU 官方维护者。

## 11. 上游说明

本仓库原有的设备说明（目录结构、固件与 payload 输入）见 [README.upstream.md](README.upstream.md)。
