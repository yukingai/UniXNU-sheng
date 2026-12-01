# 小米平板 6S Pro（sheng，12 GB）上的 macOS 27：稳定性研究记录（2026-11）

代码在 `sheng-12gb-macos` 分支（第 9 节），构建步骤见 [README.md](../README.md)。English: [macos-12gb-notes.md](macos-12gb-notes.md).

这是一台 12 GB + 512 GB 的 sheng 在 zus12873 的 macOS 栈上，从 2026-11-17 到 11-27 的调试记录：死机原因、加过的诊断、试过的改动、能用的和不能用的。代码都在本仓库的分支里（见第 6 节），这里记录的是结论和证据，供后来的人少走弯路。

> 状态：项目已归档，等官方把 12 GB 机型的大内存窗口合进新核心后再继续。

## 1. 环境

| 项目 | 值 |
| --- | --- |
| 设备 | Xiaomi Pad 6S Pro（sheng），12 GB RAM，SM8550 |
| 系统 | macOS 27.3（26C5035r） |
| 核心 | zus12873/UniXNU `2130c59`（local/on-main-20261117） |
| 引导 | zus12873/DarwinBoot `bdb6ff7`（local/window-9g）+ zus12873/uefi-sheng |
| 内存窗口 | 9 GiB（`owned_memory_size = 0x240000000`，`owned_memory_floor = 0x8C0000000`），macOS 看到约 9.5 GiB |
| 编译 | 本仓库 `.github/workflows/macos-lab.yml`（GitHub macOS runner） |

## 2. 死机：三种不同的原因

用户看到的都是"卡死"，日志显示其实是三件事，要分开处理。

### 2.1 满载 + 高温

* 8 核满载：1500 MHz 稳定（纯计算 10 分钟无事）；2000 MHz、2400 MHz 在登录高峰时卡死，随后看门狗复位进 fastboot。
* 加上温度采样后（第 4 节），全频运行时 cpu3-6 那组 **84–86 °C**，在 80 °C 以上持续十几秒后卡死；同样的负载在 65 °C 起降频的版本上压在 75–80 °C，没有因此死机。
* PMIC 日志里**没有**过温、欠压、OCP 记录——不是电源芯片层面的过温关机，是 SoC 在高温下锁死后由看门狗（PS_HOLD）复位。
* 这套移植**没有操作系统层面的温控**：Android 的 thermal-engine 不在 macOS 里，芯片会一直升温直到撞上硬件的最后保护。所以要补一个温控调速器，而不是"绕过温度限制"。

### 2.2 内存耗尽

* 1500 MHz、温度正常的情况下，用了约 20 分钟后卡死：死前 10 秒内核线程用掉 33 s CPU（`VM_memorystatus` 9.2 s、`VM_compressor` 7.6 s、`VM_cswap_trigger` 5.2 s），同时一串 `memorystatus: killing_idle_process`。
* `sysctl vm.swapusage` 一直是 0，`vm.compressor.swapper.swapouts_total` 一直是 0：**交换文件从没写过**。
* 原因：这个 macOS 内核是按嵌入式配置编译的（`CONFIG_JETSAM`）。`compressor_needs_to_swap()` 在压缩区接近上限时放弃交换、改为唤醒 jetsam 杀进程；`kern.memorystatus_swap_all_apps` 默认 0 且是只读 sysctl（只能用 boot-arg `kern.swap_all_apps` 或设备树 `/defaults` 设定）。macOS 的守护进程被杀后马上重启，压缩区始终腾不出空间。
* `/System/Volumes/VM` 解析到 Data 卷、可写、空间充足（官方 macos-vm-volume.patch），位置不是问题。
* rponeawa 在 11-12 的报告里（`rponeawa/macos-memory-diagnostics-run139`）用 5 GiB 不可压缩数据测到交换能用到 4 GiB——所以交换在某些条件下是工作的，我们这边没测到交换真正发生。

  ![活动监视器显示物理内存 9.51 GB、Swap Used: 0 bytes](images/notes/swap-zero-9gb-window.jpg)

  有两次独立的截图显示了不同的读数：一次是 Wi-Fi 连接失败时拍的（见 2.4），`Swap Used` 显示 316.0 MB；另一次是开 SSH 时拍的（见 3.5），显示 320.9 MB。与此相对，用 `ssh-remote/remote.sh`（3.5 节）做的两次连续监控（每 5 秒采样一次，各跑了好几分钟）全程 `vm.swapusage: total = 0.00M used = 0.00M`，一直没变过。所以 ~320 MB 这个交换量是真实出现过两次的状态，不是单次读错；但我们还没找到是什么条件触发的，在我们专门测过的那些场景（满核负载、慢速内存耗尽）下，它仍然和 2.2 里"交换从没发生"的结论矛盾。在找到触发条件之前，可以理解为：交换在某种我们还没锁定的条件下是会发生的，只是不在本节描述的负载模式里。

### 2.3 开机高峰

* 登录后 dasd、小组件、Siri、动态壁纸、VTDecoder、Spotlight（mds/mdsync）、图标服务重建 Metal 缓存同时启动，CPU 和内存一起顶满。
* `disable-jobs=com.apple.dasd`（zusnodasd）明显缓解；`sudo mdutil -a -i off` 关掉 Spotlight 索引也能减轻内存压力。

  ![活动监视器显示登录高峰期间 dasd 占用 118% CPU](images/notes/login-burst-dasd.jpg)

### 2.4 一次没拿到正式 IP 的 Wi-Fi 连接

* 有一张截图显示 Wi-Fi 详情面板里的地址是 `169.254.x.x`——也就是连接退回到了 link-local，没有从路由器拿到 DHCP 地址。这张截图和上面 2.2 里那个异常的 Swap 读数是同一张。
* 这个现象只出现过一次，没有专门复现，所以这里只记录为一次性观察，不当作独立于已记录的"5 GHz Wi-Fi 连接即卡死"（见第 8 节）的新问题。

  ![Wi-Fi 详情面板显示 169.254.x.x 的 link-local 地址；MAC 地址和附近的 SSID 已打码](images/notes/wifi-link-local-swap-316mb.jpg)

## 3. 诊断手段（都在代码里）

### 3.1 PMIC 复位原因（`package/BootReset.c`）

* PMK8550 Gen3 的 PON 寄存器（PBS 0x800、HLOS 0x1300）不保存复位原因；原因在 **SDAM 0x74 的 PON 日志 FIFO** 里：推入指针在 0x46，数据 0x4B–0xBF，每条 4 字节 `{state, event, data1, data0}`，FIFO 117 字节会跨越回绕。
* 解码按 Linux `pmic-pon-log.c`：
  * state：0/6 FAULT，1 PON，2 POFF，3 ON，4 RESET，5 OFF，7 WARM_RESET
  * event 06 RESET_TRIGGER：0x80 KPDPWR_N_S2（长按电源键）、0x83 PMIC 看门狗、0x84 PS_HOLD、0x85 SW_RESET
  * event 07 RESET_TYPE：1 WARM、4 SHUTDOWN、7 HARD
  * event 09 FAULT_REASON：data0 bit6 UVLO、bit5 OVLO；data1 bit4 FAULT_WATCHDOG、bit6 RESTART_PON、bit7 OVERTEMP_STAGE3
  * event 0C FUNDAMENTAL_RESET：data0 是 S3_RESET_REASON
* **注意**：某次开机读到的 PON 日志记录的是**上一次**复位的原因。

### 3.2 温度（ThermalProbe + `cpufreq=5`）

* `thermal=1`（或 `cpufreq=5`）映射 3 个 TSENS 控制器，日志里每轮打 `[thermal]`、`[thermal lmh]`、`[thermal limit]`。
* 这些行原来挂在 `log-power` 组里，默认不打；本分支把 `thermal` 和 `cpu thermal` 改到 LogSys，始终记录。

### 3.3 读日志时的坑

* 每格日志的 `t=` 比内核消息时间戳晚约 24 秒；对齐时用 `[timebase] physical=` 换算。
* 复位前最后几格可能没写进头部（`rounds=`），要直接按 `slot_first + 16×n` 块从 `log.bin` 里找真正的最后一格，用 `[pmic rtc] seconds=` 判断是不是同一次开机。

### 3.4 GPU、延迟与触摸轨迹（`scripts/sheng-12gb/`）

`read-sheng-log-win.py`（见 [macos-12gb.md](macos-12gb.md) 第 8 节）除了 `log.bin` 之外，还会把 `RUN/diag/files` 目录下的几个二进制轨迹文件一起保存下来。有四个解码脚本把它们转成 JSON/JSONL，用于帧时间和输入延迟分析：

| 脚本 | 输入 | 输出 |
| --- | --- | --- |
| `decode-gpu-trace.py` | `gpu.trace.bin` | `events.jsonl` + `summary.json`：GPU 环提交/完成、显示翻转、fence、Turnip 渲染 pass |
| `decode-sheng-latency.py` | `kernel.latency.bin`（可选 `--frames kernel.frames.bin`、`--touch kernel.touch.bin`） | `*.jsonl` + `*.analysis.json`：用户态异常、GPU 故障、线程等待、GPU 计数器增量；给了 `--touch` 就只看触摸活跃的时间窗 |
| `decode-sheng-touchpath.py` | `kernel.touch.bin`（TPR1 触点流） | `--jsonl` 每条触点观测一行（HID 结果、起止、最近邻点、合并的峰值） |
| `sheng-latency-report.py` | 已被上面三个脚本解码过的 `RUN/diag` 目录 | 一份 JSON 汇总：帧间隔百分位、GPU 分配 wire 耗时、超过 8.33 ms 的整屏 pass、编码线程调度、客户端崩溃 |

这些和 `read-sheng-log-win.py` 原有的 `log.bin`/`slots.txt`/`msgbuf.txt` 解码是互补关系：采集完之后跑一遍，把原始轨迹文件变成第 2 节里引用的帧延迟、触摸延迟数据。

### 3.5 通过 SSH 拿到一个实时 shell（`scripts/sheng-12gb/ssh-remote/`）

设置 App 里的"远程登录"开关在这个移植版上不起作用（`sudo systemsetup -setremotelogin on` 会报 "Turning Remote Login on or off requires Full Disk Access privileges"）；直接启用 sshd 即可：

```sh
sudo launchctl enable system/com.openssh.sshd
sudo launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist
```

![终端显示 systemsetup -setremotelogin 失败，然后用 launchctl enable/bootstrap 启用了 sshd](images/notes/openssh-sshd-enable.jpg)

sshd 跑起来之后，`ssh-remote/make-key.ps1` 会生成一个 SSH 密钥（如果还没有的话）并打开 GitHub 的添加密钥页面；`ssh-remote/ssh-monitor.ps1`（由 `SSH监控.bat` 启动）会询问平板的 IP 和账户，然后通过这个连接把 `ssh-remote/remote.sh` 的内容发过去跑，并把输出同时存一份到 `ssh-logs/`。`remote.sh` 先拍一张快照（`sw_vers`、`vm_stat`、`vm.swapusage`、内存/CPU 占用最高的进程、不可中断/已停止的进程、最近的内核日志、诊断报告），然后每 5 秒循环一次精简版，直到你按 Ctrl+C。

上面 2.2 里第二个 `Swap Used: 320.9 MB` 的读数，就是用这套工具在会话中途拍的一张快照里发现的——不是来自那两次连续 5 秒循环的监控（那两次各跑了好几分钟，全程都是 `0.00M`）。

![同一次会话里 Memory Pressure 面板显示 Swap Used: 320.9 MB](images/notes/ssh-remote-login-swap.jpg)

## 4. 温控调速器（`package/CpuFreqProbe.cpp`，`cpufreq=5`）

* 模式 5 = 模式 4（按负载调频）+ 温度上限。每 16 个调度窗口（约 256 ms）采样一次，取 cpu0-2、cpu3-6、cpu7、cpuss、gpu 中最热的一个。
* 档位：`cpufreq-hot`（默认 **65 °C**）以下不加温度上限；从它起每升 5 °C 降一档：2400 → 2000 → 1500 → 1000 MHz。回落到进入温度以下 5 °C 才升回一档。没读到温度前按 1500 MHz。
* 日志 `[cpu thermal] level hottest peak ceiling changes hot/samples nodata`。
* 实测：75 °C 起降频的版本峰值 86 °C 并死机；65 °C 起降频的版本在开机高峰压在 75–80 °C。

## 5. 亮度（已被官方合并）

* 控制中心亮度条固定、拖不动，背光驱动日志 `L st=4 req=0`：驱动正常，请求没到。
* 原因：设备树有 `vmm-present`，CoreBrightness 认为自己在虚拟机里，选了丢弃请求的模式；iPadOS 的修法（`BacklightMode.m` 注入 backboardd）在 macOS 上没加载（AppSync 被移除）。
* 修法：zus12873 的 `macos-vmm-present-proc-filter.patch`（`vmm-hide=`，让列出的进程读到 `kern.hv_vmm_present = 0`），把 `corebrightnessd` 加进列表。实测亮度可调。官方 2026-11-28 也合并了 witheredAd 的 macOS 亮度修复。

## 6. 镜像拼装规则（踩过的坑）

本地不编译时，我们把新编译的内核移植进已有镜像（保留数据种子，避免 Initialize）。规则：

1. **整组替换**：`kernel.macho`、`.json`、`.rootpolicies`（VRO）、`.gpuaddon`、`.trustcache`、`.adt` 必须来自同一次编译。只换内核不换 VRO → 开机报 `SourceStorage: root policy handoff or authentication failed`。

   ![开机日志显示 SourceStorage: root policy handoff or authentication failed @SourceStorage.cpp:311](images/notes/sourcestorage-mismatch.jpg)

2. **引导程序也要配套**：boot.img 的 Android kernel 段是 UEFI 固件（含 DarwinBoot）。旧核心之间可以混用；换到新核心必须用同一次编译的固件。
3. **Data UUID**：新编译的内核里 Data UUID 是缓存种子的（ASCII 文本出现一次），改成自己的 UUID，并保留原镜像里的 `scratch-data.img`。`bootimg-payload.py list` 是拿内核里的 ASCII UUID 去匹配种子的字节，所以需要一个能启动的镜像。没有的话，UUID 就在种子本身里：种子是一个 APFS 容器，只有一个名为 `Data` 的卷，卷超级块（`APSB`）偏移 `0xF0` 处的 `apfs_vol_uuid` 就是它。可用 `bootimg-payload.py seed-uuid data.dbr` 读出。
4. **启动参数 ≤ 1000 字节**：放不下的可以加进 `package/BootWatchdogPolicy.c` 的 `PE_builtin_boot_args`（命令行没有的参数从这里取）。**不要删 `ethernet=1`**——它是 Wi-Fi 的网络接口，删了开机卡在进度条 40%。
5. **`scratch-data.img` 要跟整组镜像配套**：换过但没配套（或者干脆漏掉）的 `scratch-data.img`，可能比第 1 条的 root-policy 检查更晚才出问题：有一次截图显示绿条之后报 `offline scratch Data mount failed: 2 @kern_exec.c:10124`，当时 root-policy 握手其实已经过了。具体是种子、内核还是镜像不配套导致的，我们还没细查，只能确认这是和第 1 条、和第 7 节 9 GiB 的 `Compromised Data` 都不一样的独立故障。按 1–3 条把内核、policies、`scratch-data.img` 都保持来自同一次编译，目前为止没再遇到过。

   ![开机日志显示 offline scratch Data mount failed: 2 @kern_exec.c:10124](images/notes/scratch-data-mount-failed.jpg)

## 7. 新核心与 12 GB：为什么还不行

我们试过把核心换成官方 11-26（zus12873 `cf924b2`）以用上新 GPU 驱动：

* 官方 `devicetree.py` 和 DarwinBoot 的窗口上限是 8 GiB；9 GiB 窗口 → 菜单里 `DARWINBOOT: boot refused: Compromised Data`。

  ![UniXNU 启动菜单显示 DARWINBOOT: boot refused: Compromised Data: firmware retained](images/notes/compromised-data-9gb.jpg)
* 换成 zus 的 window-9g 引导程序要注意：unixnu 的 `update_submodules` 会执行 `git submodule update`，把手动 checkout 的子模块改回核心记录的版本——要先 `git add drivers/DarwinBoot`。
* 引导程序对了以后，新内核仍在打出第一行日志前卡住：9 GiB 窗口还需要 zus 旧核心里的内核补丁（大窗口的 4 KiB 引导页表容量、窗口内排除区段、窗口外内存收编），官方新核心没有。
* 结论：12 GB 机型要么等这些补丁进新核心，要么用 8 GiB 窗口（未测）。

## 8. 没成功的尝试（别再踩）

* **"Mac 式交换"补丁**（[docs/experiments/compressor-swap.patch](experiments/compressor-swap.patch)，未启用）：压缩区快满时坚持交换、不叫 jetsam。实际交换没发生，进程也不再被杀，系统开机约 2 分钟就卡死——比不打补丁更糟。要改成"交换失败就退回杀进程"，或先查清交换为什么不写。
* **设备树加 `kern.swap_all_apps`**：本身能开机（之前开不了机是 VRO 没配套），但 iPad 式"应用交换"只换出被标为可交换的应用，对 macOS 进程效果未确认。
* **限 6 核**（`cpus=` 会触发 ArmCpu 断言 panic；改 ADT cpu_regs 可开机但没解决问题）。
* **5 GHz Wi-Fi**：连接时卡死，2.4 GHz 正常。
* **USB 外设**：没有 VBUS 供电。

## 9. 代码位置

可用的改动都在 `sheng-12gb-macos` 分支：

| 改动 | 文件 |
| --- | --- |
| 额外管理员账户（`UNIXNU_EXTRA_USERS`） | `.github/workflows/macos-lab.yml`、`scripts/prepare-macos-install.py` |
| 触摸、ArmCpu、CpuFreqProbe 按 MPIDR 分域 | `package/` |
| PMIC PON 日志 FIFO | `package/BootReset.c` |
| `lite=1` 停用每用户 LaunchAgents | `package/BootWatchdogPolicy.c` |
| 温控调速器与温度日志 | `package/CpuFreqProbe.cpp`、`package/ThermalProbe.cpp`、`package/BootLog.c` |
| 亮度 | `patches/xnu-12377/macos-vmm-present-proc-filter.patch`、`vmm-hide=corebrightnessd` |
| Windows 与镜像工具 | `scripts/sheng-12gb/` |

失败的实验以补丁形式保存在 [docs/experiments](experiments)。在 `sheng-12gb-macos` 上按顺序 `git apply`：

| 补丁 | 内容 |
| --- | --- |
| [compressor-swap.patch](experiments/compressor-swap.patch) | 压缩器交换补丁（第 8 节）；开机约 2 分钟卡死 |
| [next-gpu-workflow.patch](experiments/next-gpu-workflow.patch) | 需先打上一个补丁。新核心 `cf924b2`、新 GPU（AdrenoMetal `e0d8c3c`）、DarwinBoot `bdb6ff7`、workflow 中的 9 GiB devicetree 检查。内核在第一行日志前卡住，因为新核心缺少 zus12873 的 9 GiB 内核补丁 |

8 GiB 方案（官方 DarwinBoot 与内存上限）从未编译成功，不再保留。

## 10. 致谢

* zus12873（huanmeng）：本栈、12 GB 窗口、`vmm-hide`、GPU IO 一致性。
* rponeawa：交换与内存诊断报告。
* witheredAd、DinnerABC：亮度、电源键睡眠。
* UniXNU 官方。
