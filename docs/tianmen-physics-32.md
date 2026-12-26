# 天门山 3.2 路缘、车轴支撑与坠落

2026-12-16 · 分支 `codex/tianmen-ue5-graybox` · `b781d3a` 加当前工作区。依据 [3.1 对照](tianmen-physics-31.md)，正式运输继续使用 Python 单一裁决。玩家操作、房主判定、UE5 显示分工不变。桌面轻量版和安卓保留原有画面与操作。手驾和真机项目见[复验清单](tianmen-ue5-acceptance.md#drive-32)。

## 哪些地方可以开过去

[道路导出器](../examples/export_tianmen_ue_graybox.py)与[运输仿真](../src/rover/core/tianmen_delivery.py)共用[道路、填坡和切坡几何](../src/rover/core/tianmen_surface.py)。场景加载时生成地表和空间索引，开始运输前预计算断面、法线和护栏区间。三条路线共用静态几何，每局保留各自的车辆、耐久、护栏受撞和任务状态。重新导出的 GLB 与 JSON 各自和 3.1 的 SHA-256 相同，沿用已打包的关卡。

- 路缘和阻挡物分开。护栏、矮墙按有限长度检测，允许车角从缺口伸出。无墙侧从路肩滑过时检查实际升高的地面，当前以车轮半径约 0.559 米为阻挡高度。路肩平台可承重，外侧填坡坡度不超过 1:2 时也可承重。这两项是本轮调校值。
- [四轴支撑](../src/rover/core/tianmen_support.py)按 Twin 车模四根车轴、左右共八个位置取样，邻近叠层弯只取当前这层。轮胎部分悬空时按左右和前后高度差调整侧倾与俯仰。车身中心仍在可承重区域或轮组仍能托住中心时，可回到路面。驻车时以道路坡度为基准，避免每帧重复加上俯仰修正。
- [离地与滑动](../src/rover/core/mountain_impacts.py)保留离地时的水平动量，按重力下落，车底中心接触地形三角面后沿坡滑动。贴坡末段逐步消能，低于 0.25 m/s 或连续接触满 1.2 秒后一次性结算。去掉 24 米落差上限。只有离地满 8 秒且当前位置没有有效地形，才标记越界并失败，越界不会记为已触地。
- [UE5 显示](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenGrayboxDelivery.cpp)以车底为倾斜及离地时的定位点。垂直下落不驱动车轮旋转。车身插值考虑三维速度，结算直接采用房主最终姿态。[运输快照](../src/rover/protocol/mountain_delivery_codec.py)传递侧倾角、离地时长、接触时长和越界标志，旧快照缺少新字段时按默认值读取。

### 道路对照

直接读取导出的 4,990 个断面，覆盖 5,980.41 米道路。65,871 项为刻意生成的车身位置和角度，不能用作日常碰撞概率。按 [GLB 检查脚本](../tests/check_tianmen_road_contacts.py)结果，边界几何不匹配和已知无墙误挡均为 0。

| 车身所在位置 | 样本数 | 处理 |
| --- | ---: | --- |
| 路内净空 | 29,221 | 正常通行 |
| 护栏或矮墙 | 27,132 | 保留实体接触 |
| 无墙内侧越过铺面边缘 | 9,455 | 允许越过，另算车轮支撑 |
| 无墙侧实际升高的山坡 | 16 | 接触山体时阻挡 |
| 临崖缺口探出 | 47 | 允许探出，另算车轮支撑 |

16 次短程试验中有 5 次离地、5 次碰护栏或矮墙、3 次接触山坡、3 次在 5 秒内无接触。例如满载 A 车在 5,230 米以 5 m/s 偏左 20° 出发。原先 0.62 秒即被路缘挡住，现为 1.86 秒时车角在约 5,241.72 米、铺面以外 2.46 米处接触升高约 0.56 米的山体。该接触点与车身中心里程不同。

## 触地与结算

使用 [缺口回放](../tests/check_tianmen_fall.py)，A 从 5,406 米向右偏 20°，B 从 5,415 米反向偏 25°。对 6、14、24 km/h 分别跑 50、60、120 Hz 仿真，共 18 次。表中为 60 Hz，落差从离地时开始算，滑行距离取首次触地到终点的水平位移。

| 车 | 起始速度 km/h | 首次触地落差 m | 沿坡滑行水平位移 m |
| --- | ---: | ---: | ---: |
| A | 6 | 16.80 | 5.68 |
| A | 14 | 19.78 | 7.12 |
| A | 24 | 25.76 | 8.70 |
| B | 6 | 16.11 | 4.71 |
| B | 14 | 21.09 | 5.11 |
| B | 24 | 31.46 | 6.10 |

18 次均在地表结束，重复输入未产生二次结算。首次触地和结束时用独立 GLB 三角面采样核对，最大高度误差分别为 0.026 和 0.022 毫米。这是车底定位点对地表的误差。不同步长下同一场景首次触地落差的最大差为 0.112 米，最终落差的最大差为 0.255 米。联机沿用房主的唯一结果，客户端不独立积分。

Win64 正式包在 2560 × 1600 离屏实时时钟下分别跑 A、B 车的 14 和 24 km/h。4 次都收到 `fall` 结算确认，共核对 593 次 UE 车身变换，最大车底定位偏差 0.00033 厘米。首次调试时着色器加载触发保护驻车，已结束该测试进程。复验脚本在首批输入预热后再安置车辆，增加超时与实际姿态检查，未放宽游戏的失联保护。

**仍需实驾。** 这是简化接触与滑行模型，离地后按车底中心取地面，侧倾和俯仰有限幅。窄山脊、车身端头先撞地、越过下层路桥、多次碰撞和完整翻滚尚未按最终资产建模。阶段 6 重新核对这些场景。

## 操控、性能和跨端

本机为 Windows、Python 3.12.10、UE 5.9 Win64 Development、MSVC 14.50.35741、SDK 10.0.26100.0、RTX 4060 Laptop 8 GB。

- 15 和 23 吨在平路、正负 8% 坡道的 6 组 Python 操控测量与 3.1 相同。60 Hz 自动短途 240.43 秒，共 14,426 步。两车里程、速度、坡度与任务阶段逐步相同。另用实际 Win64 客户端跑完整短途，A 驾驶位带渲染 241.28 秒，B 驾驶位 NullRHI 240.42 秒，均为两车零碰撞、耐久 100%。两组测试使用的输入和时钟不同。
- 独立 Python 短途首步从 23.74 降到 0.31 毫秒。单步 P95 从 0.197 增到 0.237 毫秒，最大 3.90 毫秒。代价在加载阶段，本机首次生成场景约 0.84 秒，已缓存同路线重建约 0.06 毫秒。
- 实时 2560 × 1600 录制 840 帧，去掉前 180 帧，平均 30.86 FPS，帧时间 P95 为 49.87 毫秒。显存采样峰值 4,901 MiB。同期 Python 单步 P95 为 0.408 毫秒，GPU 帧耗时均值 27.05 毫秒。单次采样仍有帧波动，未见 Python 持续超过 60 Hz 仿真预算。将来若复杂场景使仿真连续超时，或需要真实轮胎、悬挂和翻滚，再比较跨平台 C++ 与 Chaos 整车。
- Win64 自动化 24 项、专项 43 项、本机混合房间 2 项和共享运行 4 项通过。全量单元测试 1,296 项，1,292 通过、4 跳过、0 失败。各组可能重复，不合计。
- 本机回环使用 UE5、PySide6 和安卓 Python 桥接端，覆盖同机双窗、口令加入、互换房主、恢复及结算。另从 Chaquopy 归档分别加载共享代码，六条坠落轨迹共 2,124 帧的完整快照摘要与源码一致。20 Hz 桥接回放共 710 包，其中 397 包离路。驻车 300 帧分别在源码和归档中通过。本轮未做 VMware 或华为平板物理联机。安卓新包部署与实机启动情况见下。

<a id="android-042"></a>
## 平板同步更新 0.4.2

2026-12-16，玩家确认本次无墙路肩能正常越过，坠崖过程改善，本阶段接受。电脑版 PySide6 和安卓显示保持原样。今后修改共同物理、伤害或结算规则时，同步更新安卓内置代码。即使轻量端不绘制完整侧倾，房主仍需使用同一套裁决逻辑。

- 平板 [单人和同机双人](../examples/android_tianmen_preflight/app/src/main/python/local_delivery.py)及[安卓自建房](../examples/android_tianmen_preflight/app/src/main/python/guest.py)执行本机 APK 的代码。来宾接收房主快照。旧 0.4.1 缺少新地形及车轴支撑模块，Windows 更新后仍需单独升级平板。
- 执行 `./examples/android_tianmen_preflight/build.ps1 -Guest`，生成 ARM64 0.4.2（15）。从成品 APK 解出 `assets/chaquopy/app.imy`，9 个共用模块与源码编译结果一致。使用该归档重跑六条轨迹，2,124 帧、710 个桥接快照与本机源码基准相同。新旧包的 DEX、资源表和 res 目录内容相同。安卓及共享物理专项 55 项通过。
- MatePad Air 原包已备份，签名核对通过。执行 `adb install -r <apk>` 从 0.4.1（14）覆盖到 0.4.2（15），未卸载或清空数据。首次安装时间不变，回读 APK 的 SHA-256 与成品一致，前 12 位 `418275B4DD1F`。实机已启动到主菜单，尚未进行玩家双端驾驶。
- 本机证据为下述目录中的 `Tablet/build.log`、`verification.log`、`stream.json`、`bridge.json`、`android-regression.log`、`install.log` 和 `start.log`。继续按[05、08](tianmen-ue5-acceptance.md#drive-32)互换房主复验。

## 复跑和本机证据

在仓库根目录激活项目 Python 3.12 环境，`$out` 指向全新的本机测试目录，`$game` 为 3.2 Win64 包内层可执行文件。按 [UE5 工作流程](mountain-engine-migration.md#ue5-development-workflow)同步独立工程源码后使用 `Build.bat TianmenGraybox Win64 Development -Project=<工程.uproject> -MaxParallelActions=2 -NoUBA -NoHotReloadFromIDE`。

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:QT_QPA_PLATFORM = "offscreen"
python -X utf8 -B -m examples.export_tianmen_ue_graybox "$out/Contacts"
python -X utf8 -B -m tests.check_tianmen_road_contacts "$out/Contacts"
python -X utf8 -B -m tests.check_tianmen_fall "$out/FallFinal" --mesh "$out/Contacts" --game $game
& $game /Game/Tianmen/Maps/Lvl_TianmenGraybox -NullRHI -NoSound -NoSplash -NoPause -Unattended "-ExecCmds=Automation RunTests Tianmen." "-TestExit=Automation Test Queue Empty" "-ABSLOG=$out/UE32.log" | Out-Null
python -X utf8 -B -m tests.check_tianmen_cpp_physics --cpp-log "$out/UE32.log" --output "$out/ue-final.json"
python -X utf8 -B -m tests.check_tianmen_ue_mixed --game $game --output "$out/Mixed" --invite-code
python -X utf8 -B -m tests.check_tianmen_ue_shared --game $game --output "$out/Shared" --invite-code
python -X utf8 -B -m unittest discover -s tests -t . -q
```

本机记录位于 `D:/RoverUE5/Checks/Stage17/Evidence/Stage32/`，原始材料和构建产物留在本机。

| 核对对象 | 文件或目录 |
| --- | --- |
| 编译、原生测试与试驾自检 | `build-ue2.log`、`UE32.log`、`DriveSmoke.log`。新版应用 SHA-256 前 12 位 `1ABD68190A27`，原版备份 `TianmenGraybox-before32.exe` |
| 几何与落点 | `Contacts/contacts.json`、`Contacts/timing.json`、`FallFinal/falls.json` 及同目录 UE 日志 |
| 旧版与新版驾驶室同镜位 | `RenderBefore/`、`RenderAfter/`，两次均使用本轮 Python 及同一组驾驶输入，只更换 Win64 客户端 |
| 驾驶和性能对照 | `Cpp/probe_session.py normal`、`Cpp/session-60.csv`、`compare.py`、`comparison.json`。沿用 3.1 的 `profile.py <game> <新目录>` 得到 `Frame/stats.json` |
| 跨端与回归 | `mixed.log`、`shared.log`、`Sync/refresh-snapshots.ps1`、`Sync/stream-verified.json`、`Sync/bytecode-source-match.log`、`focus.log`、`regression-final.log` |
