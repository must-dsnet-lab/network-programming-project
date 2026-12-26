# Rover · Verification

<a id="rover-042"></a>

## Rover 0.4.2 · 26 December 2026

[Release](https://github.com/must-dsnet-lab/network-programming-project/releases/tag/v0.4.2) · [Program source](https://github.com/must-dsnet-lab/network-programming-project/commit/b294c1f6dd2ba8ad77c27ff5f22fc566834bbf2b) · [Commands](../START_HERE.md)

| Check | Observation |
| --- | --- |
| Exported source | Windows x64, Python 3.12.10, PySide6 6.12.0, OpenSSL 3, UE 5.9.0 and Gradle 9.5.0. A fresh export built the Win64 client and the ARM64 guest. The staged game passed the level and collision check. |
| Automated drive | A and B completed the short normal route in 240.5 s of simulated time and waited 57.4 s at the bay. |
| Windows process and seats | 47 tests passed in 8.311 s. These overlap discovery. |
| Full discovery | 1,298 tests in 431.081 s. No failures. One class skipped native OpenGL setup offscreen. All six methods passed on the Windows platform in 1.898 s. |
| Local client pairs | Two mixed UE and PySide6 tests passed in 24.433 s. Four shared UE tests passed in 39.646 s. Both used the game extracted from the public ZIP. |
| Portable build | Both menus and the bundled OpenSSL loaded with development paths removed. A local TLS probe, registration and sign-in with two separate test accounts succeeded. |
| Android | The 0.4.2 APK uses version code 15 and arm64-v8a. Its release signature verified. All 115 Python modules in the packaged application matched the compiled sources. |
| Physical demonstration | Windows UE 5.9 hosted A. Android 0.4.2 joined as B. B loaded before going offline. A unloaded, and the room finished at 379.32 s with 91.54 s spent waiting. Both result screens showed 379.3 s and 91.5 s. |

The physical recording used an earlier installation with local cab art. The published runtime uses the clean graybox scene. Reinstalling the signed release and repeating the physical drive remain separate checks. No account profiles, private signing keys or raw session logs are included here.

### Published file hashes

```text
2f1943acdd1e079a38daf84040dbfd701cc777bb0fdeb12ca33e648d921e9ff0  Rover-Android-arm64-0.4.2.apk
3570592a6ccc52c046836b816b1342a018a0212b1224c449444d2cc6a4c820dc  Rover-Windows-x64-0.4.2.zip
```

## 高级版验收补充

[README 实验与验收](../README.md#advanced-acceptance-status) · [组内待办与分工](development-roadmap.md)

这里追加 `74dbee0` 合并后的两项实际操作。原来的 A01–A10、N0–N5、历史原理和完整启动命令可按开发阶段在 README 阅读。

<a id="advanced-acceptance-status"></a>

## 本轮补充证据

| 场景 | 运行环境与结果 | 当前结论 |
| --- | --- | --- |
| A08 桌面进程异常退出 | Windows 本机回环，车端与观察端持续运行。小车以 `1.0 m/s` 运动时强制结束本轮启动的桌面子进程，总计 10 轮。末条有效指令至首次零速为 **31–78 ms**，中位数 **31 ms** | 各轮记录 TLS 会话关闭和零速，保护未锁存。车端先撤销会话并清除目标。每轮零速后另有 4 条位置不变的遥测 |
| A09 VMware 网卡中断 | 车端收到 121 条有效指令，所录车速均为零。末条有效指令后 **517.948 ms** 锁存。网卡接回后可 ping 通 Ubuntu，Windows 到管理端口 `19177/TCP` 连接超时 | 原件保留为断流锁存记录。运动至停车及恢复起步留待组员的物理双机验收 |

A08 的逐轮原件为 `local/a-tests/a08/loopback-hard-desktop-exit-61fd000d/trials.csv`，同目录保存车端、观察端和进程事件。A09 原件为 `local/a-tests/a09/vm-link-cut-20261122-073030-839740960.csv`。合并后的两组原件已逐份核对 SHA-256。

**如何归档下一次双机结果。** 记录版本、网络拓扑、操作顺序和实际速度。先收下断网前非零速、断网后车端零速、恢复后保持静止、显式恢复后重新运动的证据。停车时间使用车端的同一单调时钟，并记录由会话撤销还是看门狗先触发。组员执行双机试验时沿用 [README 的跨系统启动流程](../README.md#vmware-lan-acceptance)。

**重复轮次。** 现有 VMware N 组档案为一组 N0 长跑和七个故障档各一轮。N4/N5 首轮的三次触发里有一次始于运动且实际丢包，算作一轮。A08 的 10 轮是本机进程退出场景，单列验收。 [N 组实验](../README.md#control-outage-lab)

<a id="tianmen-previsual-verification"></a>

## 天门山三维运输现场验收

| 场景 | 已有证据 | 验收状态 |
| --- | --- | --- |
| Windows 房主与安卓客机 | 2026-12-10，Windows A 车和 Android 12 ARM64 平板 B 车在同一手机热点完成普通难度短途。中央测试库记录 `finished`，A 卸货、B 装货，用时 697.3 秒。负责人验证了保护停车后的复位重连。 | 已完成短途与复位重连。 |
| 安卓房主与 Windows 客机 | 负责人确认互换房主后完成短途。中央库核对到 `finished`，两车均完成装卸，用时 392.32 秒。 | 已完成短途。 |
| 三种实际 Wi-Fi 断线 | 负责人依次实测客机断线、房主断线、双端断线，以及恢复后的重连。 | 本轮 Windows 与安卓组合的三种情形均通过。 |
| 主动退席、返场与判负 | 中央库留有驾驶员退席、AI 接管和原座返场事件。另有双席主动退席的失败结算 `both_left`。 | 用现场画面记录返场时的车速和驻车状态。中央库的席位事件记录连接、离席、AI 和保护状态。 |
| Android 0.3.3 同端口重建 | Android 12 ARM64 平板的隔离套接字实验验证启用 `SO_REUSEADDR` 后可立即重绑，并确认活动监听仍拒绝重复绑定。 | 在完整 APK 中用一组空闲端口建房，连入客机、关闭房间，再立即使用同一组端口重建。 |
| 校园 Wi-Fi | Windows 与平板分处不同网段时，账号 TLS 和基础 UDP 往返均超时。两台设备切到同一手机热点后，两条预检链路均通过。 | 在允许终端互访的演示网络上分别验证账号 TLS、房间 TLS 和签名驾驶 UDP。 |
| 受控跨网段 | 两端使用固定 IPv4 地址直连，各通道按邀请和账号配置指定端口。 | 在已确认双向路由和放行的两个子网上，逐项实测账号 TLS、房间 TLS、签名驾驶 UDP，并互换房主验证另一方向。 |
| 两台 Windows | 已有 Windows 与平板的完整运输记录。 | 两台电脑分别使用正式 Windows 包，完成短途后互换房主并核对结算及入站连接。 |

### 自动复跑与查验

2026-12-11，0.3.2 在 Windows 11、Python 3.12.10、PySide6 6.12.0 的 Qt 离屏环境完成全量回归，995 项通过，1 项需要桌面 OpenGL 上下文的用例跳过。0.3.3 的 TCP 监听复用、房间、安卓桥接和账号专项共 42 项通过。端口复用实现在 `e600997`。 [断线和端口复测记录](development-roadmap.md#mountain-lan-reconnect)

同日发布前复跑以 `02d45ab` 为检出基线，运行时代码与 `e600997` 一致。Windows 11、Python 3.12.10、PySide6 6.12.0、Qt 离屏并安装 Android 证书专项依赖的环境共运行 997 项，996 项通过，1 项桌面 OpenGL 用例因离屏环境跳过。用时 188.443 秒。

从仓库根目录运行。Android 证书专项需要用户包构建所用的 `cryptography`。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -X utf8 -B -m unittest discover -s tests -t . -q
python -X utf8 -B -m unittest tests.test_parallel_tls_server tests.test_mountain_lan_room tests.test_android_tianmen_guest tests.test_tianmen_accounts tests.test_mountain_remote tests.test_android_room_tls -q
```

真机复跑使用当前网络的账号配置和当局邀请。完成两端装卸后，用与账号服务同一 `-DataDir` 的查看脚本打开中央库，在 `tianmen_rooms` 核对任务结果，在 `tianmen_room_members` 核对 A/B 座位，在 `tianmen_room_events` 核对退席、AI 接管及返场顺序。 [账号服务与数据库查看](final-mountain-transport-scenario.md#tianmen-central-accounts) · [Android 房主操作](development-roadmap.md#android-tianmen-host)
