<a id="天门山换引擎前的对照基线"></a>

# 天门山 UE5 开发与原版对照基线

[1.5–1.7 双人运输](#ue5-shared) · [1.4.1 驾驶复验](#ue5-141) · [八项跟踪](tianmen-ue5-acceptance.md) · [1.4 路线与难度](#ue5-route-matrix) · [接回运输流程](#ue5-integration-baseline) · [灰盒源码复现与素材清单](ue5-assets.md) · [开发规范](#ue5-development-workflow) · [性能验收](#ue5-stage-results) · [总路线](development-roadmap.md#tianmen-ue5-roadmap)

## PySide6 对照基线

本基线对应 PySide6 的 `--delivery`。短途从上段补给站到山顶工程站，单程任务区间 775 m。A 满载上行卸货，B 空载下行装货，中间经过固定会车湾。沿用现有车辆、会车、碰撞和装卸规则，供新引擎核对道路、相机、车速和任务状态。 [三维演进](../README.md#mountain-transport-history) · [运输场景和已有验收](final-mountain-transport-scenario.md#tianmen-delivery-mission)

## 生成数据与启动原型

在仓库根目录使用项目的 Python 3.12 虚拟环境。已激活虚拟环境时可用 `python` 执行。

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -X utf8 -B -m examples.export_mountain_migration local/mountain-engine-baseline
python -X utf8 -B -m examples.demo_mountain_prototype --delivery
```

导出命令通过实际运输入口使用的 `build_delivery` 取得任务道路和地形，直接驱动 Python 仿真。生成文件存放在 `local/`，组员可由同一版本重新生成。

| 文件 | 内容 |
| --- | --- |
| `scene.json` | 全图有序道路中心线和左右路缘、地形高程网格、水系、跨沟里程，以及短途会车湾和 A/B 各自的装卸区。路缘由运输道路的 `bounds()` 计算，包含会车湾外扩和站点加宽。 |
| `delivery.json` | 两车按现有自动走线策略跑完短途的状态轨迹。包含先到湾口、出湾、分别驻车、装卸和双车完成。 |
| `guardrail.json` | A 解除驻车、加速、打方向撞右护栏和反弹后的状态轨迹。B 全程驻车。 |

## 导入约定

- JSON 使用 UTF-8，`schema_version` 为 `1`。Rover 以米为距离单位，`X/Y` 为水平面，`Z` 向上。`heading_rad` 从 `+X` 朝 `+Y` 为正，`pitch_rad` 为车辆纵向俯仰。车辆 `x_m/y_m/z_m` 是仿真车身参考点，挂接车模时对齐车身中心及路面，不直接套用资产自带原点。`s_m` 是沿道路中心线的里程，`lateral_m` 以里程增加时的左侧为正。
- 道路的左、右以里程增加的方向定义。按 `s_m` 顺序连接路缘，每个采样点保留自己的高度。高程网格的第 `row` 行、第 `col` 列对应 `x0_m + col × spacing_m`、`y0_m + row × spacing_m`。JSON 带的是基础高程，原型在绘制时还会沿路削地。新引擎应按两侧路缘做局部挖填或裁切，跨沟和叠层处保留各自的路面与净空，然后检查路面遮挡和碰撞边界。 [原型地形接路逻辑](../src/rover/desktop/mountain_view.py#L548)
- 状态轨迹使用脚本的 `tick × step_s` 作为时间戳。步长为 `0.016 s`，每 10 步记录一帧，驻车、让行、装卸和伤害等状态变更另存帧。位置和速度按时间戳插值，朝向按最短角差插值，任务状态在事件帧切换。两份文件用脚本生成，供画面对照。驾驶手感另用同样的人工键位和速度实验复验。

## 首次迁移的验收顺序

1. 导入一段带回头弯的道路和一个停车点。对照原型俯视图，确认米制比例、车辆前向、赛道左右边界及海拔。核对叠层附近两辆车能保持各自高度。
2. 用两份轨迹检查道路贴合、车辆可视位置、第一人称与追车相机、后视镜方向和碰撞反弹显示。对上解除驻车、进入会车、两车装卸和耐久更新的事件时刻。
3. 接入实时驾驶后，沿用 [车速与现实时间验收](final-mountain-transport-scenario.md#现实时间速度验收)，在水平测试路复测 14 和 48 km/h。用同一套短按转向、保舵、回中和制动操作对照 PySide6 版。车辆运动、会车与碰撞由 Python 仿真裁决，引擎按其结果渲染。
4. 在组员最低配 Windows 机器用打包版验证。统一分辨率和测试视角，记录驾驶室、俯视拖动以及打开/关闭后视镜时的帧时间，再决定植被密度、阴影和绘制距离。

### 复验命令

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:QT_QPA_PLATFORM = 'offscreen'
python -X utf8 -B -m unittest tests.test_mountain_migration_export tests.test_tianmen_view tests.test_tianmen_delivery tests.test_mountain_impacts -q
python -X utf8 -B -m unittest discover -s tests -t . -q
```

2026 年 12 月 4 日在 Windows、Python 3.12 和 Qt 离屏环境复跑，专项 24 项、全量 856 项均通过。`delivery.json` 的第 15,038 步记录整轮完成，两车驻车装卸且耐久均为 100。`guardrail.json` 于第 444 步记录右护栏撞击和反弹，A 的耐久为 75.333。驾驶室和全景截图来自同一轮脚本状态。打包版帧时间和实时驾驶手感由候选引擎试验复验。 [现有原型截图](../README.md#mountain-transport-current)

<a id="ue5-full-graybox"></a>

## UE5 全图灰盒首轮

工程从 `v0.3.3-tianmen-preview` 的天门山路线生成。长途任务为 5,900 米，道路模型还包含两端余量。三个出发站、山顶工点和三个固定会车湾都放在同一关内。道路、基础地形、水系、路缘护栏和站湾标记使用占位网格。

1. 从三条 PySide6 路线导出同一套中心线、站点、湾位和水系。以导出清单的 `origin_rover_m` 为原点，取相对位置 `(dx, dy, dz)` 米。glTF 使用 `(dx, dz, -dy)` 米，UE 世界位置为 `100 × (dx, -dy, dz)` 厘米。
2. 用 UE 的无界面命令导入，创建并保存 `Lvl_TianmenGraybox`，核对路面尺寸、静态碰撞和入口位置。
3. 用与 PySide6 相同车身尺寸和转向口径的占位货车试驾。全线道路能通行、典型急弯能连续转过、代表性会车湾能让两辆货车保持安全间隔，是这轮的人工验收条件。湾内使用固定停靠的 B 车复核余量，完整 AI 和装卸流程随后在短途关卡中对照。

### 构建与启动

在仓库根目录运行。需要 Python 3.12、UE 5.8、MSVC 和 Windows SDK。脚本默认使用 `F:\Epic Games\UE_5.8`，可用 `-EngineRoot` 指定安装位置。工程、缓存、导出文件和日志默认写入 `F:\RoverUE5\TianmenGraybox`，可用 `-OutputRoot` 指定其他目录。默认同时最多编译两个任务，内存紧张时可用 `-CompileJobs 1`。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\tianmen_ue5\prepare_graybox.ps1
```

`Authoring\TianmenGraybox.uproject` 是可在 UE 编辑器里查看和编辑全图的工程。构建脚本把关卡烘焙成 Windows 资产，再搭配 `Project` 中编译的 Win64 驾驶模块制作独立试驾包。每个构建目录有自己的 `Start-Tianmen-Graybox.cmd` 和 `Logs`。[1.5–1.7 大厅试驾](#ue5-shared) 从本机 `D:/RoverUE5/Checks/Stage17/Start-Tianmen-Delivery.cmd` 启动。`Preflight/Engine59/Twin` 保留原编辑工程和单车自由驾驶，`Preflight/CabLayout` 保留 UE 5.8.4 回退包。源码复现请用[独立输出目录](ue5-assets.md#ue5-clean-build)，以免覆盖本机试驾包。

<a id="ue5-development-workflow"></a>

### UE5 开发规范

开工与交付时核对[八项长期复验清单](tianmen-ue5-acceptance.md)。沿用轻量版与 UE5 共享规则、单局唯一裁决和电脑加移动设备的验收安排，区分模拟检查、独立包、手驾与跨端实机结果。

| 工作 | 实际入口与约定 |
| --- | --- |
| 关卡、材质、灯光与镜头 | 在 `F:/RoverUE5/TianmenGraybox/Authoring/TianmenGraybox.uproject` 中编辑。正式灰盒地图为 `/Game/Tianmen/Maps/Lvl_TianmenGraybox`。先在试验地图验证局部美术改动。人工定稿的布景、美术和蓝图使用独立资产或关卡，并核对正式打包入口能引用它们。 |
| 道路、地形及生成对象 | 路线导出与生成脚本分别维护在 `examples/export_tianmen_ue_graybox.py` 和 `tools/tianmen_ue5/editor/build_graybox.py`。带 `TianmenGrayboxGenerated` 标签的 Actor 会重新生成。要长期保留的尺寸、位置和生成规则改在源头，并在隔离输出目录复跑。 |
| 运行时、配置和插件 | 独立试驾的 C++ 驾驶和碰撞模型保留作对照。接入运输任务时按[单一裁决约定](#ue5-integration-baseline)工作。蓝图负责场景装配、动画、可调参数和交互反馈。项目级渲染与插件设置在 `tools/tianmen_ue5/` 的项目模板维护。构建会从模板刷新 `Authoring` 的配置与描述符。 |
| 现成模板与素材 | 免费模板、示例关卡或单件素材，在同一使用场景下效果更好且具备所需许可时可以直接复用。先检查版本、依赖、比例和可编辑性，从试验工程导入所需部分。记录来源、许可证、署名和使用位置，区分随游戏打包与在源码库分发原资产的权限。团队自行制作或生成缺失的部件。 |
| 渲染和画质 | 正式 Windows 模板使用 DX12／SM6、软件 Lumen 全局光照与反射、虚拟阴影贴图。以 DX11 灰盒为对照，在独立工程验证项目级设置，确认同场画面、帧时间和显存后写回模板并复测打包。Nanite 按资产试用，路面表现变更同时复验碰撞。 |

每轮用同一张图或同一个场景位置说明目标，写清参考图用在何处、资产来源、改动范围与可观察的通过条件。用编辑器工具核对实际 Actor 和资产路径，批量导入、放置与命名可交给可复跑的 Editor Python。使用 MCP 时先确认能读到目标工程和选中对象，再执行改动。新参数记录作用和验证方式。

视觉验收使用固定镜位、分辨率与曝光比较前后，驾驶室以实际驾驶眼点检查路缘、仪表、终端和后视镜。记录编辑器效果、打包预检与人工试驾的实际结果。以一个具有代表性的车模和弯道确认质量及复用方法，再按既定顺序扩展车辆、道路和全图布景。

<a id="ue5-integration-baseline"></a>

### 1.1 车辆与通信约定

**保持全图比例。** 固定旧地图的平面及高程缩放 `5.275 / 3.935` 和铺装宽度缩放 `2.60 / 2.05`。换车时保持中心线、常规路宽、标高、跨沟位置、四站与三湾里程。Python 与 UE 全图共用三处加宽出发站和三个会车湾的可驶范围。每次运输仍只指定一个会车湾供 AI 等待，装卸区按所选路线判定。接入实车前逐段比对可见路肩和实际可驶区，尤其检查发卡弯、临崖、进湾和靠站。

**保持车身判定。** 天门山运输以原比例 Twin 的车身长 8.557 m、宽 2.539 m、等效轴距 4.831 m 为基准。第一前轴至后双轴中点为等效轴距，轮半径约 0.559 m。两种外观使用相同的运动及碰撞参数。复验同一路段的加速、满舵、车尾扫掠、AI 放行、整车进站和碰撞。保留 `A/D` 渐进转向、右键保舵与松手回正。

联机显示端按[房主快照](../src/rover/protocol/mountain_delivery_codec.py)中的 `dimensions` 识别旧车和 Twin，缺少该字段时采用旧车尺寸。旧客户端仍可能按旧车显示，跨端验收需记录双方版本，优先同步更新后复测。

**一局只推进一次仿真。** 独立试驾由 UE5 C++ 推进。接回原运输流程时，本机由 Python 仿真、联机由房主推进，车辆位置、碰撞、会车、装卸和结算以该局结果为准。UE5 接收状态并呈现车身、仪表和动画。接入玩家输入后，客户端只提交控制意图，失焦与退出时释放输入。后续的 C++ 与 Chaos 对比另行验收。

本轮用[本机诊断入口](../examples/tianmen_ue_bridge.py)验证短途初始快照。使用包含桥接代码的 Win64 包，在已配置 Python 环境的仓库根目录执行。沿用[源码复现](ue5-assets.md#ue5-clean-build)的 `$pythonPath` 和输出目录 `$out`。

```powershell
$game = Join-Path $out 'Build\Windows\TianmenGraybox\Binaries\Win64\TianmenGraybox.exe'
$report = Join-Path $out 'Logs\bridge.json'
& $pythonPath -X utf8 -B -m examples.tianmen_ue_bridge --game $game --report $report
```

Python 在 `127.0.0.1` 上绑定临时 UDP 端口，用子进程环境传递端口和本次令牌。UE 以 `-NullRHI` 启动并请求 A/B 初始位置、朝向、车身尺寸、载货、驻车及任务。检查 `bridge.json` 中的 `ok`、`replies`、`exit_code` 和本次日志 `TIANMEN_BRIDGE_OK`。诊断期间仿真不前进，不接管驾驶，不访问现有房间或账号库。从大厅开局、AI 会车、全程驾驶、跨设备重连及双车结算另见[阶段路线](development-roadmap.md#tianmen-ue5-roadmap)。

<a id="ue5-local-delivery"></a>

### 1.2 大厅与 UE5 单机短途

Windows 环境使用已安装项目依赖的 Python 3.12 和带有本轮通信代码的 Win64 Development 包。大厅优先查找本机 `D:/RoverUE5/Checks/Stage17` 下的 5.9.0 试驾包，双人驾驶需新版通信代码。单人缺包时依次查找 `D:/RoverUE5/Checks/Stage141`、`D:/RoverUE5/Checks/Stage14`、`D:/RoverUE5/Checks/Stage13`（仅短途普通）和 `F:/RoverUE5/TianmenGraybox/Preflight/Engine59/Twin`。指定 `ROVER_TIANMEN_UE_GAME` 可换用其他版本。各版共用工作区的 Python，独立运行包、日志和临时目录按版本分开。换机器时按[构建说明](ue5-assets.md#ue5-clean-build)准备自己的输出根目录。下列 `$out` 指向该根目录。轻量版进入大厅时不启动 UE5。2.4 起，沉浸版在主菜单运行独立的车辆展示场景，详见[双入口](#ue5-24)。

```powershell
$game = Join-Path $out 'Build\Windows\TianmenGraybox\Binaries\Win64\TianmenGraybox.exe'
$env:ROVER_TIANMEN_UE_GAME = $game
& $pythonPath -B -X utf8 -m examples.demo_mountain_prototype --delivery --edition ue5
```

1. 先选「单人运输」，再选驾驶位、路线和难度，点「出发」。以短途普通难度为例，A 车满载从 5175 米处上山，B 车空载从 5950 米处下山，AI 驾驶另一辆。按 `P` 松闸，轻点 `Shift` 升到 6 或 14 km/h，长按降档。`W/S` 前进与倒车，`A/D` 转向，右键保舵，空格制动。`F` 切换车内外，`V` 全图，`C` 回正视角。
2. 按任务屏提示在指定会车湾让行。先到入口的一方入湾停稳、驻车，另一方通过后再并线。整车驶入作业区，停稳后按 `P` 驻车，再按 `E`。A 在山顶工程站卸货，B 在所选路线下站装货（短途为上段补给站）。等待队友完成作业，双车结算后返回大厅。此模式关闭独立试驾的传送与复位键。
3. 按 `Esc` 进入行车菜单，选「结束本局」并确认，或在主菜单窗口结束运输。失焦后停车，再按 `P` 恢复。中断的对局不写成绩。已结算的对局沿用本机 SQLite 和 CSV，每局一次。此入口不访问局域网房间、账号或中央库。

**状态如何同步**

[大厅工作线程](../src/rover/desktop/mountain_delivery_session.py)启动一个 UE 子进程。[本机通信](../src/rover/desktop/tianmen_ue_process.py)使用独立的回环 UDP 端口和一次性会话令牌。[UE](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenDeliveryLink.cpp) 以 v2 输入包提交递增序号、焦点、踏板、制动、转向、限速、按钮序号、结算确认和可选的[行车菜单状态](runtime-reference.md#tianmen-desktop-menu)。[Python](../src/rover/core/tianmen_ue_session.py) 以 60 Hz 推进双方，返回同序号的姿态、载荷、驻车、入区、作业、会车阶段、让行车及终局状态。实速驾驶在相邻两步间插值车身位置和朝向，最多引入一个物理步的显示延迟（约 16.7 ms）。停车、换向和位置突变直接对齐当前状态。速度、操作、碰撞和结算仍取仿真值。UE 只在首次定位时传送，之后保持连续运动，避免驾驶室随车移动时产生错误的运动模糊。驻车与作业操作重发到确认，重复包不重复执行。

失焦或超过 350 ms 无有效控制即停止推进并保护停车，恢复后丢弃保护前的按钮操作。超过 5 秒失联即结束该局。大厅收到终局确认且子进程正常退出后才交付结果。下面的复验命令使用离屏 Qt、真实 UE 进程和临时历史库，自动驾驶 A 车连续两局。默认用 NullRHI 加速回放。加 `--realtime` 后使用 DX12 以 2560 × 1600 离屏运行，保留驾驶眼点与实速时钟，逐局核对会车、结算和 VSM 队列告警。两种检查都沿用真实大厅的结算流程，手动驾驶另验。

```powershell
& $pythonPath -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --output "$out\Logs\Lobby"
& $pythonPath -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --output "$out\Logs\Realtime" --realtime
& $pythonPath -B -X utf8 -m unittest tests.test_tianmen_ue_session tests.test_tianmen_ue_process tests.test_tianmen_ue_lobby
```

**2026-12-14 本机验收**

基于 `50c0566` 和本轮修改，UE 5.8.4 Win64 Development、Python 3.12.10 与 PySide6。固定试驾目录 41 个运行文件的 SHA-256 与验收包一致。原独立试驾冒烟、1.1 初始快照和 `Automation RunTests Tianmen` 的 9 项测试通过。离屏 `python -B -X utf8 -m unittest discover -s tests -t . -v` 运行 1041 项，报告 4 个跳过项。加载证书依赖、切回 Windows Qt 平台后 `tests.test_android_room_tls` 与 `tests.test_mountain_gpu_renderer` 共 9 项通过。

| 检查 | 结果 |
| --- | --- |
| 固定目录、离屏大厅、NullRHI | 两轮各 240.433 仿真秒，等待 57.383 秒。先后完成会车、A 卸货、B 装货。两次 UE 正常退出，两轮各新增一条记录，临时库与 CSV 一致。 |
| 输入与错误恢复 | 打包程序发出松闸、加速和模拟失焦，收到驻车且车速归零。另在行驶中终止验收子进程、取消、阻断回环消息，三次均停止且未结算。 |
| 2560 × 1600 离屏加速回放 | 双车零碰撞、耐久均 100%。补齐任务字体后同机位复拍，“驶往卸货区”显示完整。会车阶段出现一次 VSM 非 Nanite 标记队列溢出，后续按同一路段复测实速行驶。 |

本机证据保存在 `Preflight/Integration12/Evidence`，含 `FixedLobby/delivery-lobby.json`、`Stops/interruption.json`、`automation.log` 和 `render`。自动回放使用原策略驾驶 A，尚待真人验证完整短途、真实窗口切换与手动会车。此轮不包含 UE 跨设备联机。

#### UE 5.9.0 1.2 日用复验（2026-12-14）

Windows、Python 3.12.10、PySide6 6.12.0、Win64 Development，项目版本见[构建与回退说明](ue5-assets.md#ue5-isolated-upgrade)。原实驾反馈确认剧烈抖动消失。自动检查使用同一仿真时钟与驾驶眼点，焦点由程序模拟。UE 的检查模式会等回包，日用模式有 10 ms 的发包间隔下限。高于 100 FPS 的同步表现和真人完整短途仍需单独验证。

- 加速回放在两车交会时复现非 Nanite 标记队列溢出。关闭批处理或仅将定向光的 `r.Shadow.Virtual.ResolutionLodBiasDirectional` 从 −1.5 调到 −1.375，仍各触发一次。实测 −1.25 通过，代价是定向光阴影采样稍疏。只在独立运输进程遇到可伸缩性设置的 −1.5 时调整。编辑器、单车自由驾驶、用户覆盖值和 VSM 告警保持原样。
- 用 `--realtime` 在原包和校验后的 NVMe 副本各连续跑两局。四局均完成会车和双车装卸，均未再记录该告警。每局只写一条临时历史，CSV 与 SQLite 一致。仿真 240.43–240.48 秒，含启动约 246–247 秒。整卡显存每秒采样峰值分别 4297、4524 MiB。日志与结果见 `Realtime`、`RealtimeNVMe`。加速对照图在 `OriginalDiag`、`RenderFinal`，加速画面不用于判断手驾运动模糊。
- `benchmark.py --presets native` 在内置盘独立运行。六机位均为 2560 × 1600、100% 场景分辨率、软件 Lumen 和虚拟阴影，均无队列溢出。整卡峰值 5067 MiB。36 km/h 行驶帧时间 P50 / P95 两次为 34.56 / 41.18、38.07 / 46.70 ms，见 `Native59` 和 `Repeat59`。
- 在同盘交替测试调整阴影前后的 5.9 可执行程序。行驶 P50 / P95（ms）按运行顺序为 `BeforeA` 33.77 / 43.58、`AfterA` 37.75 / 48.05、`AfterB` 36.11 / 45.68、`BeforeB` 35.95 / 44.05。新包这组慢帧耗时偏高。独立行驶未进入双车阴影设置分支，不能据此归因，后续按 GPU 耗时分项检查。
- `python -B -X utf8 -m unittest discover -s tests -t . -v` 报告 1051 项、4 个跳过项，无失败。原生 Qt 环境补齐可选依赖后，`tests.test_android_room_tls` 与 `tests.test_mountain_gpu_renderer` 共 9 项通过。UE 相关 Python 专项 43 项、引擎自动化 9 项、试驾包冒烟和回环快照通过。另验失焦、取消、进程异常和通信中断，均停车且未误结算。

<a id="ue5-role-swap"></a>

### 1.3 在大厅选择 A 车或 B 车

本机运行 `D:/RoverUE5/Checks/Stage13/Start-Tianmen-Delivery.cmd`。也可按上面的命令启动大厅，显式指定的 `ROVER_TIANMEN_UE_GAME` 优先。每局开始时选定驾驶位。大厅在同一张 775 米短途地图上切换驾驶员，保持 A、B 在地图和历史中的身份不变。另一辆车由 AI 控制，局域网入口仍沿用 PySide6。

| 驾驶位 | 出发与目的地 | 停车入区后的操作 |
| --- | --- | --- |
| A | 上段补给站满载上山，前往山顶工程站 | 按 P 驻车、E 卸货，等待 B 装货 |
| B | 山顶工程站空载下山，前往上段补给站 | 按 P 驻车、E 装货，等待 A 卸货 |

B 车启动参数为 `-TianmenPlayerB`，控制包带 `player=B` 确认。房间在启动前已指定驾驶员，后续报文不能换车。旧版 A 的 v2 报文仍可用，B 遇到旧包会提示换包或改选 A。UE 将驾驶镜头、车辆动画、任务和导航绑定到当前驾驶的车。手动行驶时，方向盘、前轮转角和转向表每个渲染帧读取本地输入，车身位置、速度、载荷、碰撞和成绩仍由 Python 裁定。实速收发取消了原 10 ms 间隔下限，加速回放仍按回包推进。

**2026-12-14 本机检查**　基线 `13af8ae`，UE 5.9.0 Win64 Development，Python 3.12.10、PySide6 6.12.0。沿用 1.2 烘焙内容，重编游戏模块。内层程序 SHA-256 为 `4DE540AF77E74750EF5EC03C57EFCD07864F29B4078319D6EE5C8BF9F886BDA5`。本机记录在 `D:/RoverUE5/Checks/Stage13/Evidence`。复验时给每组结果指定新的输出目录。

```powershell
$out = 'D:/RoverUE5/Checks/Stage13'
$game = Join-Path $out 'Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe'
& $pythonPath -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --players AB --output "$out/Evidence/CheckAB"
& $pythonPath -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --players BA --realtime --output "$out/Evidence/CheckBA"
& $pythonPath -B tools/tianmen_ue5/benchmark.py --game $game --views DashboardDrive --presets native mirrors screens --output "$out/Evidence/CheckPerf"
```

- `LobbyAB` 加速两局、`RealBA` 实速两局均通过。实速 B、A 仿真分别为 240.417、240.433 秒。每组临时历史从 1 条增至 2 条，核对角色、装卸、SQLite 和 CSV。两车分别验证失焦、取消、进程异常及通信中断，均停车且未误结算。拔除外置盘后用默认路径单独复验 B 车成功。
- 1.2 手驾日志在开始会车约 3.14 秒后出现非 Nanite 标记队列溢出。1.3 仅对独立运输进程的默认阴影设置做调整。沿线路程差小于 55 米时，定向光偏置由 −1.25 调至 −1.0，分离至 65 米时恢复。代价是近车时阴影采样稍疏。保留告警和用户覆盖值。实速两局整卡显存采样峰值 4159 MiB，均未出现该警告。
- 另用本机 `passing.py` 固定 A 车 24 km/h 通过，B 驻停。有效的五次快会车耗时 6.42–6.67 秒，均无溢出。一次 B 视角耗时 7.53 秒，超出时间容差，重测 6.45 秒通过。旧包同条件也有无告警样本，手动复现仍须跟进。
- 原生 2560 × 1600、36 km/h 的单车行驶按正反顺序各做一次对照。下表记录整帧 P50 / P95 毫秒，未加载 RenderDoc。冻结刷新仅用于测量。后视镜影响较明显，双屏的中位耗时差较小。两次正常行驶的慢帧波动较大，仍未达到稳定 60 FPS。

| 刷新方式 | 第一轮 | 逆序复测 |
| --- | ---: | ---: |
| 正常 | 35.51 / 42.60 | 36.57 / 54.03 |
| 冻结后视镜 | 33.28 / 41.05 | 32.71 / 39.25 |
| 冻结双屏 | 35.24 / 38.40 | 35.43 / 38.09 |

Python 专项 52 项、UE 自动化 10 项通过。上面的全量 unittest 命令报告 1060 项、4 个跳过项，无失败。原生 Qt 补测 TLS 和 GPU 两个模块共 9 项通过。独立编译 `TianmenDriveModelTests.cpp`（`g++ -std=c++17 -DTIANMEN_STANDALONE_TEST`）验证保舵、回正等输入行为。自动驾驶绕过手动方向盘显示分支，手驾还需检查方向盘连续性、B 车首帧视角、让行提示及会车时的 VSM 告警。

**1.3 手驾补验**　2026-12-14 用户完成短途普通 A 车。结算用时 243.2 秒，会车停等 60.2 秒，A 车 3 次碰撞，剩余耐久 99.6%，B 车零碰撞。记录页已显示该局，方向盘顺滑，用户未见黄色 VSM 警告。

<a id="ue5-route-matrix"></a>
### 1.4 选择路线、难度和驾驶位

本机从 `D:/RoverUE5/Checks/Stage14/Start-Tianmen-Delivery.cmd` 打开原大厅。先选车、路线与难度，再点对应的「UE5 …试驾」。本轮是单人配 AI，驾驶位、路线和难度在开局时确定。重开沿用该局配置，返回大厅可重新选择。上一版保留在 `Stage13`。默认短途普通仍兼容旧版，非默认选项须收到匹配的 UE 回执才会推进，旧包漏报时返回大厅提示。

里程按同一条山路的累计米数计算。A 车在下站满载出发，抵达山顶工程站（5950 米）卸货。B 车从山顶空载下山，到本局下站装货。1.4 旧包的导航只提示本局指定会车湾（[1.4.1](#ue5-141) 起另显示普通停车湾），入湾距离按行驶方向的入口计算，表中给出湾中心。先到的一方入湾驻车让行。

| 路线 | 下站 | 单程 | 会车湾中心 | 货物 | 本机自动回放先让行 |
| --- | --- | ---: | ---: | --- | --- |
| 短途 | 上段补给站，5175 米 | 775 米 | 5645 米 | 袋装水泥 | B |
| 中途 | 山腰转运站，4075 米 | 1875 米 | 4800 米 | 成捆钢管 | A |
| 长途 | 山脚总站，50 米 | 5900 米 | 3050 米 | 碎石 | B |

- 三档沿用 `mountain_impacts.py` 的碰撞伤害倍率，简单 0.45、普通 1.00、困难 2.40。沿用原油门、转向和保舵逻辑。任务屏显示路线、难度、目的地、货物、队友和本车耐久，耐久不高于 25% 时提示。货种由任务数据和文字区分，车模仍使用 Twin 空载与满载外观。
- 车端判定装卸、耐久耗尽或坠崖。两车结束后在大厅结算，失败原因落到本机记录和 CSV。中途退出不写成绩。正式运输局保留驻车和退出保护，禁用单车试驾的传送与复位。
- 人工建议先试中途 B 车困难。确认起点是山顶、目的地是山腰、空载时任务显示成捆钢管。会车以现场提示为准。整车停进山腰作业区后按 `P` 再按 `E` 装货。检查结算、同条件重开、返回大厅换路线，以及切换视角时镜面是否及时刷新。

**本机复验**　基线 `17179de`，Windows、UE 5.9.0 Win64 Development、Python 3.12.10、PySide6 6.12.0。在 D 盘隔离目录重编游戏模块，再用同版编辑工程副本补齐字体并烘焙。最终内层程序 SHA-256 为 `5596772EE97A5666CB8868A2CEE12D5DA0AA215AA5A2C334D3F5799FC74AAB72`。在仓库根目录、已安装项目依赖且 `src` 可导入的环境执行。替换本机输出路径即可复验。

```powershell
$out = 'D:/RoverUE5/Checks/Stage14'
$game = Join-Path $out 'Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe'
$env:PYTHONPATH = (Resolve-Path src).Path
python -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --matrix --output "$out/Evidence/MatrixRepeat"
python -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --route medium --difficulty hard --players BA --output "$out/Evidence/MediumBA"
python -B -X utf8 -m unittest discover -s tests -t . -v
```

- `Evidence/Matrix/delivery-lobby.json` 记录同一大厅 18 局。真实 UE 进程使用 NullRHI 加速回放，三条路线 × 三档难度 × 两个驾驶位均完成。每局读回车辆、任务、会车和结算，临时记录共 18 条。独立 Python 60 Hz 仿真也跑通全部组合。让行顺序是此次回放结果，手动驾驶中由实际到达顺序决定。
- `Evidence/FailureFinal/failure-ue.json` 记录另外 4 局。隔离测试设置事故前的初始车况，长途 A 车和中途 B 车各验证撞山壁耗尽耐久、驶出山路坠崖，均在困难难度。通过真实 UE 回执、失败结算、重开、返回大厅与临时历史记录检查。18 局矩阵在镜面优化、站名统一与字体重烘焙前完成。4 局失败用例在最终包复验。验收脚本使用临时记录，保留玩家历史。

- `Evidence/Impact.json` 单独在 Python 中做同条件碰撞复验。长途 A 车在里程 5175 米处以 6 m/s 初速滑向山壁，三档均在第 48 步发生一次碰撞。简单、普通、困难的剩余耐久依次为 89.47%、76.59%、43.82%。
- UE 专项 Python 测试 76 项通过。全量 unittest 1076 项，无失败，跳过 3 项可选加密依赖和 1 项原生 OpenGL。带可选依赖、切回 Windows Qt 后，另跑 `python -B -X utf8 -m unittest tests.test_android_room_tls tests.test_mountain_gpu_renderer -v`，9 项通过。

**驾驶室与性能复验**

- 旧版中文字体漏掉 19 个新增汉字。用原 Noto Sans SC 500 补字，237 个原字符宽度保持不变，导入隔离工程后重烘焙。用 UnrealPak 核对随包道路数据和 OFL 文本。最终图在 `Evidence/FinalA`（短途简单 A）、`Evidence/FinalB`（中途困难 B）及 `Evidence/LongControl`（长途困难 B）。核对屏幕上的装卸方向、货物、耐久与站名。Cook 零错误，原 Twin 材质函数 `MF_Roughness` 缺两个表达式的既有警告仍在。
- 用本机 5.9.0 独立包复跑 `examples.tianmen_ue_bridge`、NullRHI 固定关卡冒烟和 `Automation RunTests Tianmen`，桥接确认、车模、操作台、镜面及 12 项自动化均通过。证据见 `Evidence/bridge-UE59.json`、`fixed-smoke.log`、`automation.log`。
- 调整后视镜的可见性判断。仅当整块镜片位于扩展视野同一侧之外才暂停该镜刷新，留 8% 余量。RenderDoc 1.47 的两次驾驶室抓帧中，优化前有 512 × 640 镜面通道，优化后该通道消失。两次抓帧的时刻不同，且抓帧停顿使车速检查失败，抓帧仅用于检查渲染事件。显卡为 RTX 4060 Laptop。独立关闭抓帧后的 2560 × 1600 原生同路线测量，DashboardDrive 每帧中位耗时 32.86 → 29.34 ms，P95 为 51.87 → 37.01 ms。左右回看实拍均可见主副镜。见 `Evidence/Before`、`After`、`RenderDoc`、`RenderAfter`。
- `Evidence/Long` 是补字前的长途 B 车困难实时时钟试验。UE 结算 1314.20 秒，A/B 均 100% 耐久，日志未发现 VSM 标记队列溢出。整卡显存约每秒采样一次，峰值 4415 MiB。帧分析仅覆盖起步后 25000 帧，剔除最初 500 帧后平均 51.36 FPS，帧时间 P50 为 13.48 ms、P95 为 50.47 ms。没有达到稳定 60 FPS。完整行程的末段与 Python 测试存在时间重叠。
- 退出异常单独记录。上面的全程实时局有 UE 成功终态，进程退出时启动器报告错误。最终包上给加速回放附加引擎 `-csvCaptureFrames`，长途 B 困难（3000 帧）和短途 B 困难（500 帧）均在结算确认之后退出异常，Windows 退出码 777003，见 `LongFinal` 和 `CsvShort`。这两次退出检查记为失败。保留严格的结算检查，启动器新增退出码和确认状态。
- 用相同设置去掉帧采集参数，`LongControl`、`ShortControl` 两局回执齐全，Windows 和 UE 退出码均为 0。长途用时 1314.2 秒，会车停等 36.7 秒，零碰撞。另做 `LiveTail`，用相同 Python 规则先算到第 1254 秒，最后约 60 秒按实际时钟驱动独立包，结算和退出均正常。以上带画面试验日志未见 VSM 队列溢出。日常入口不使用该帧采集参数。本机记录导出 CSV 不受影响。最终包全程实时手驾仍待用户复验。

<a id="ue5-141"></a>
### 1.4.1 驾驶提示、路缘与动态清晰度

2026-12-15，本机 Windows、Python 3.12.10、UE 5.9.0 Win64 Development。用 1.4 的独立副本重编驾驶模块、重新导入道路和字库并烘焙打包。保留 1.4 旧包。1.4.1 从 `D:/RoverUE5/Checks/Stage141/Start-Tianmen-Delivery.cmd` 启动。大厅当前默认版本见[双人运输](#ue5-shared)。旧启动文件固定旧二进制，但两版均使用当前工作区的 Python。详见[复验清单](tianmen-ue5-acceptance.md#drive-141)。

- 任务屏「下一步」下方的松闸、行驶、等待、并线、装卸采用暖黄。只在当前任务分配本车入湾且仍等待进湾时显示红色强制提示。导航显示行驶方向最近的湾，指定湾标为「会车湾」，普通湾标为「停车湾」。车辆和湾入口预览范围由 180 米增加至 300 米，急弯仍为 180 米。距离不会自行触发进湾。保留原单指定湾的裁决，[多湾分配](tianmen-ue5-acceptance.md#two-bays)留在阶段 5。
- 第三人称分组显示中文操作、车辆状态和适用任务。全图保留单行平移、旋转、缩放、重置、返回。已将[字库](ue5-assets.md)加载提前至操作台初始化，首开外景也可用，车内屏幕渲染资源仍按需创建。无字体的基础包保留英文回退。
- 保持转向、保舵、回正速率和抗锯齿设置，仅在驾驶室镜头覆盖运动模糊强度为零。透过风挡的景物也受这个镜头设置影响。
- 正式运输碰撞与 UE 导出共用 4,990 个横断面，在同层道路上检查车身四角与车边跨过的横断面。把右侧护栏内面从侵入铺面 19 厘米处移到边缘。上山方向左侧地形陡降处补 47 段矮墙，避让站场，保留 5400–5420 米缺口。暂未做最终山体翻滚或不同材质碰撞。

**复验命令**

从仓库根目录使用项目虚拟环境。用新的证据目录，避免覆盖已有记录。源码重建另见[构建说明](ue5-assets.md#ue5-clean-build)。

```powershell
$out = 'D:/RoverUE5/Checks/Stage141'
$game = Join-Path $out 'Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe'
$env:PYTHONPATH = (Resolve-Path src).Path
$dest = Join-Path $out ('Evidence/Repeat-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $dest | Out-Null
python -B -X utf8 -m unittest discover -s tests -t . -v
python -B -X utf8 -m examples.tianmen_ue_bridge --game $game --report "$dest/bridge-UE59.json"
python -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game --matrix --output "$dest/Matrix"
python -B tools/tianmen_ue5/benchmark.py --game $game --output "$dest/Native" --presets native --views DashboardDrive
Start-Process -FilePath $game -ArgumentList @('/Game/Tianmen/Maps/Lvl_TianmenGraybox','-NullRHI','-Unattended','-NoSound','-NoPause','-NoSplash','"-ExecCmds=Automation RunTests Tianmen"','"-TestExit=Automation Test Queue Empty"',"-ABSLOG=$dest/automation.log") -WindowStyle Hidden -Wait
```

**本机证据**保存在该版 `Evidence/`。以下为自动复验，手驾和物理双机另记。

| 检查 | 结果与记录 |
| --- | --- |
| 编译与打包 | `build-chinese.log`、`regen.log`、`font.log`、`cook.log` 和 `stage.log`。烘焙仍有 Twinmotion 的 `MF_Roughness` 缺少两个表达式的警告，材质还需目视复核。已核对打包的路线数据及 OFL 文本。 |
| UE | `baseline-red.log` 先复现三项提示失败。最终 `automation.log` 16 项通过，`fixed-smoke.log` 核对车模、操作台与镜面，`bridge-UE59.json` 有 UE 回执且进程退出码 0。 |
| 两车与大厅 | `Matrix/delivery-lobby.json` 记录同一大厅三条路线、三档难度、两个驾驶位共 18 局，均在 NullRHI 加速检查下完成并正常退出，临时历史逐局增加至 18 条。 |
| 2560 × 1600 离屏 | `ScreenA` 短途 A 简单、`ScreenB` 中途 B 困难、`LongControl` 长途 B 困难，加速运输分别用时 241.28、496.03、1314.20 模拟秒，日志未见 VSM 标记队列溢出。长途双车零碰撞、满耐久，有结算确认，退出码 0。 |
| 人机界面 | 同镜位见 `Hud/Before*` 和 `Hud/Chinese*`。中途仿真状态回放见 `OldTask/`、`Task/`。A 车距指定湾约 243 米时预览，分配时约 20 米。对照 `BayA`、`BayB` 与 `WaitA` 核对单方红字、对方等候与驻车后的提示。 |
| 动态轮辐 | `Rim/OldFast` 与 `Rim/FinalFast` 对比。固定驾驶室镜位，以每帧 20° 的角度序列经过 360°，对同角度静止参考的轮辐区域灰度平均绝对差从 4.781 降至 1.206。单换抗锯齿仍模糊。仅用于同条件截图比较，不代表手感或实际帧率。 |
| 道路 | `Road/audit.log` 比对导出网格两侧 39,912 个平面采样点。最大横向偏差约 10.65 厘米降至 0.047 毫米以内。修复 5191.25、5195.75、5621 米处的指定误撞姿态以及 5351.25 米处漏撞。另见 `SceneValidation.json` 的 311 项 UE 探测，失败 0、最大误差 3.08 厘米。两类检查不能代替全线手驾。 |
| Python | 94 项专项和 127 项道路相关测试均通过，两组有交集。首次全量出现一次 `test_delivery_requires_a_valid_udp_command_and_serves_cargo_through_the_seat_owner` 的 `fault_latched`，原因未定。模块 5 项、单项再跑三次均通过。最终 `unit-repeat.log` 1081 项，跳过 4，无失败。使用可选加密依赖和原生 Windows Qt 另跑 TLS、OpenGL 两个模块，`extra-tests.log` 9 项通过。 |
| 性能 | `Native/summary.json`，原生 2560 × 1600，36 km/h，155 个样本。帧时间 P50 为 29.77 ms、P95 为 49.22 ms，整卡显存峰值 5137 MiB。单次短采样，尚未达到稳定 60 FPS。保留 1.4 帧采集退出异常的独立记录。 |

<a id="ue5-shared"></a>
### 1.5–1.7 同机双窗与局域网

2026-12-15，基于 `07409a9`。Windows、Python 3.12.10、PySide6 6.12.0、UE 5.9.0 Development。复制 1.4.1 的已烘焙内容，在独立目录重编 Win64 模块。没有重做场景、驾驶参数或画质。测试结果和未覆盖场景分开列在[联合验收清单](tianmen-ue5-acceptance.md#drive-17)。

- **同机双窗**　大厅驾驶位选「同机双窗 · A + B」。`DeliverySession` 打开两个 1280 × 800 窗口。每个 `UEPeer` 只接收自己进程的本地数据，核对随机令牌、驾驶位、路线、难度和递增序号。两窗由 `run_ue_dual` 共用一局 60 Hz 模拟。单套键鼠点击窗口或用 Alt + Tab 轮流操作。失焦车辆自动驻车，切回后按 P 松闸。两窗都确认结束后大厅保存一局，关闭一窗会提前结束未完成的本机试驾。
- **局域网**　大厅登录后在房间页选择「UE5 驾驶室」或「PySide6 轻量版」。UE5 使用单个 2560 × 1600 目标窗口，保留 Qt 房间面板。房主先导出邀请，再进入驾驶。来宾导入邀请。两车准备就绪后才开始计时。UE 进程通过本机 UDP 与 `DeliveryLanUE` 交换输入和显示数据，沿用 `DeliveryLanConnection` 的账号票据、TLS 管理和签名 UDP 驾驶通道。局域网内只有房主运行车辆和会车裁决。插值只改变画面，客户端不另存本机成绩。
- **恢复和退出**　失焦或数据过期时清理油门和待发按键。UE5 驾驶室、第三人称和全图按提示操作。普通重试用 R，触发保护停车后确认安全再用 Enter 明确复位。失焦、正在重连和正常驾驶时不能触发这两项操作。复位后仍需手动解除驻车。开局后房主自己断网，先恢复原局域网和 IPv4，再按 Enter 复位并重试。受连带暂停的队友仍可按 R，已有保护的队友按本车提示复位。需要重新登录时用 Alt + Tab 回房间面板。原有 Qt 控件仍可用。
- **临时退席**　Esc 淡出后由大厅向房主请求退席。未得到确认时不声称 AI 已接管。保持同一大厅运行，用原账号进入「局域网联机」，房主点「返回我的房间」，来宾点「返回上次房间」。保留该房间的画面选项和原驾驶位，不复用复位选择。来宾的上次邀请仅留在本进程内，按钮不保证远端房间仍在运行。重开大厅、换账号服务或另建房间后，来宾按原流程加入。
- **记录**　用「我的联机记录 → 刷新」查看房主上报的中央结果。最后主动退席的人收到最终快照时显示失败原因，先离开的一方可刷新记录。断线时提前关闭未结算的房间只留下中止记录。正常运输完成后退席保留原成绩，联机局不重复写入本机历史。
- **移动端**　用 `examples/android_tianmen_preflight/build.ps1 -Guest` 生成 ARM64 0.3.8（版本码 11），在驾驶页处理断网、重连和必要的显式复位。两端使用当前工作区同一套车辆尺寸和道路裁决。0.3.3 当房主时仍使用旧几何。以新版做互换测试。先在电脑用当前局域网地址运行[账号服务](final-mountain-transport-scenario.md#tianmen-central-accounts)，双方使用相同服务配置和各自账号。房间邀请仅交给对应玩家。

#### 重跑与证据

在已安装开发依赖的仓库根目录运行。显式选包时 `--game` 指向实际 Win64 游戏进程。下列联调在本机创建临时账号和临时记录，使用回环地址，无须连接真实设备。

```powershell
$out = 'D:/RoverUE5/Checks/Stage17'
$game = "$out/Build/Windows/TianmenGraybox/Binaries/Win64/TianmenGraybox.exe"
$env:PYTHONPATH = (Resolve-Path 'src').Path
python -X utf8 -B -m tests.check_tianmen_ue_shared --game $game --output "$out/Evidence/StageOne" --render
python -X utf8 -B -m tests.check_tianmen_ue_mixed --game $game --output "$out/Evidence/MixedRender" --render
python -X utf8 -B -m examples.check_tianmen_ue_delivery --game $game --output "$out/Evidence/LobbySingle" --players AB
python -X utf8 -B -m unittest discover -s tests -t . -v
```

| 检查 | 本机结果 | 覆盖范围 |
| --- | --- | --- |
| 1.5 两个 UE 进程 | 短途普通 240.42 秒，会车停等 57.4 秒。两车零碰撞、耐久均 100%，装卸完成。大厅收到一条双人历史。 | 两端分别记录让行、通过、并线和完成。加速策略回放，确认终局和历史。另用模拟切窗覆盖 A、B 分别先入湾。真实手驾待验。 |
| 1.6 移动端通信 | Windows 房主 A 观察安卓 B 移动、掉线、恢复、退席、AI 接手。安卓房主 A 与 Windows 来宾 B 在站内完成装卸，双方查到同一条结算。 | 实际 UE 进程用 NullRHI。电脑加载安卓应用的 Python 入口，TLS 和 UDP 走回环。结算用到站初值及注入的 E 操作。未在平板跑完整运输。 |
| 1.7 混合画面 | UE5 与 PySide6 互换房主、来宾，两次通过。观测同步、失焦刹停、断开本车连接、显式复位、重连原席、AI 接手和双方离开时的唯一归档。 | 真实 UE 离屏渲染与 Qt 界面，控制来自测试输入。双方离开归档与成功送达分开验证。 |
| 安卓包 | 两份已保存的 0.3.3 与新版签名一致。55 个应用与共享模块匹配。三条路线各对照 100 次 20 ms 步进和双向快照。 | 从 APK 读取编译模块在电脑检查。应用安装、触控和无线网络仍需实机。 |

双窗 DX12 在 RTX 4060 Laptop 8 GiB 上离屏加速回放，每窗 1280 × 800。`PairRender` 同一轮中，A 帧时间 P50/P95 为 21.01/68.94 ms，B 为 21.53/70.63 ms。每 500 ms 采样一次整卡显存，峰值 6239 MiB，包含其他进程。最后一次 `StageOne` 的 A 为 18.17/58.75 ms，B 为 20.38/67.65 ms。两窗日志未见 VSM 标记队列溢出。帧时间仍有波动，不能据此认定手驾稳定 60 FPS。保留单窗原生分辨率复验。

本机 `D:/RoverUE5/Checks/Stage17/Evidence` 中的 `StageOne`、`MixedRender.log`、`PairRender/gpu.csv`、`dual-switched.log`、`android-034-verified.log`、`automation.log`、`unit-full.log` 和 `unit-final.log` 可复查。Win64 自动化 17 项通过。Python 离屏回归报告 1113 项、4 项跳过，换原生桌面 Qt 并提供可选 cryptography 后，安卓证书和 OpenGL 专项共 9 项通过。 补充结算和断线同时到达的测试后，驾驶、房间、界面与安卓联机专项 110 项通过。

#### 1.7 返场与平顺性修正

2026-12-15，以 `c637e1d` 为基线。电脑端从原 Stage17 入口重开大厅。局域网仍由房主裁决，UE 收到的队友状态可区分断线、控制中断、主动退席、AI 接手和普通驻车。断线后任务屏短暂出现断续信号，随后保留按键提示，停止显示过期的会车信息。UE 仅传递操作意图，Qt 验证登录态、席位和房间，服务端确认后才恢复控制。

房主每 20 毫秒推进，50 毫秒收一次状态时，常见相邻模拟间隔为 40 和 60 毫秒。原来的画面每次收包都重新插值。新版为两辆车各保留一小段姿态序列，用连续时钟播放，目标余量约 30 毫秒。清除停车、断线、跳变和结算前的旧姿态，车轮按显示位移滚动。没有外推车辆或改动驾驶速度。模拟匀速 5 米/秒、20 Hz 到包、最高 12 毫秒抖动和 60 Hz 采样时，第 2–6 秒的显示速度范围为 4.974–5.015 米/秒。这个数字不代表渲染帧率。

本轮本机证据在 `Stage17/Evidence/Rejoin`。按上面的两条联调命令复跑，输出目录分别用 `joint-final`、`mixed-final`。双窗与移动端通信回环 3 项、UE5 与轻量版互换驾驶位 2 项、UE 自动化 17 项通过。混合联调向测试进程模拟 R 和 Enter 按键，分别断开连接和停发控制，检查原进程恢复及两端驻车。安卓触屏、实际切网和实驾体感仍需按[联合验收清单](tianmen-ue5-acceptance.md#drive-17)复验。双窗加速回放的帧时间 P95 分别为 59.88 和 65.98 毫秒，仍有波动。

Python 3.12.10、PySide6 6.12.0，`python -X utf8 -B -m unittest discover -s tests -t . -v` 独立重跑报告 1140 项、4 跳过、无失败（`unit-isolated.log`）。在原生 Qt 和可选 cryptography 环境补跑 `python -B -X utf8 -m unittest tests.test_android_room_tls tests.test_mountain_gpu_renderer -v`，9 项通过。在并行工作期间，一次全量运行中 `test_delivery_requires_a_valid_udp_command_and_serves_cargo_through_the_seat_owner` 触发了 `fault_latched`。该用例独跑 6 次通过。保留原保护阈值，并保留 `unit-rejoin.log` 和 `udp-6.log` 供排查。Android 0.3.5 已核对包名、ARM64、版本码和签名。签名证书与 0.3.4 相同，设备覆盖安装另验。

<a id="ue5-21"></a>

#### 1.7 断网与 2.1 车内反馈

2026-12-15，基线 `54c043e`。房主的本机驾驶连接与房客的跨设备连接可能在不同时间断开。此前 Windows 的地址检测周期与控制超时都是 500 毫秒，安卓还可能因切出驾驶画面推迟检测。房主观察到掉线前，房客可能已经触发超时保护。复位判据始终是本车是否已有锁定故障。

Windows 每 100 毫秒发起一次后台地址检查，同一时间只保留一个结果待取，变化时复核当前房间。Android 0.3.6 增加 Wi-Fi 关闭事件和独立的 125 毫秒复查。收到房主网络中断信号后，房间停止推进，撤销两席旧授权和待交接权限。暂停期间禁止取得控制或复位。先发生的真实锁定保留，控制超时仍为 0.5 秒。设备晚报断网时仍有可能需要单席复位。

| 驾驶时发生的情况 | 提示和操作 |
| --- | --- |
| 房主原局域网地址丢失 | 双方停车，运输停表。房主屏显示「主控断线」并等待。开局后仍在席的房主本车进入保护。恢复原地址后，房主按 Enter 复位并重试，仅受连带暂停的来宾按 R。开局前或已退席的房主不新增锁定。 |
| 只有房客断网 | 房主继续，队友状态单列。房客重连原席。 |
| 两席失联 | 保留进度，两车驻车，暂停计时。可重试时任一席可先恢复，另一席仍驻车。主动退席另走 AI 接管或双方退席结算。 |
| 已确认本车保护锁定 | 确认停稳后按 Enter 显式复位并重试。Windows 面板和安卓驾驶页显示「复位并重连」，仅本次有效。普通断线只显示「重连本局」。恢复后手动按 P 松闸，旧油门须松开重按。 |

车内用任务屏和展开的导航屏同步显示断线提示，约 1.2 秒后保留静态文字。音频开启时，一次中断只请求一个 0.2 秒提示音。窗口失焦静音时暂存提示，回到前台且仍处于断线状态时补响一次。单独出现的「正在重试」须持续 150 毫秒才响，确认断线立即提示。屏幕用本地时间刷新，暂停计时不影响动画。重连、装卸完成和允许并线用绿色标题，强制进湾红字与普通操作暖黄保持原规则。碰撞计数取自当前车的权威快照，首次接入和重连不会重放旧碰撞。低耐久阈值为 25%。驾驶室不加浮窗，F 和 V 视角用原说明面板。Esc 淡出后由原大厅处理离席。

本机复跑沿用上文的构建和联调命令，输出目录改为 `Stage17/Evidence/Stage21` 下的 `paired`、`mixed-final`、`solo-final`。联机状态日志 `shared-*.room.log` 仅写相对时间、状态、队友状态、焦点和恢复动作，留在本机。

- Windows、Python 3.12.10、PySide6 6.12.0。全量发现 1154 项，4 跳过，无失败。原生 Qt 与可选 cryptography 下补跑 TLS、GPU 模块，9 项通过。首次并行专项有一例控制超时，该例独跑 5 次与后续 104 项整组均通过。混合脚本曾误用 unittest 直接加载，缺少命令行选项，改用上文的模块入口通过。见 `unit-final.log`、`extra-tests.log`、`windows-ui-final.log`。
- UE 5.9 Win64 Development，`Automation RunTests Tianmen` 通过 18 项。单人 A、B 短途加速回放各完成一次。双窗和安卓通信回环共 3 项通过，含安卓房主网络回调中断、停表超过 0.5 秒、Windows 先重连，双方未复位，回到原局装卸和唯一归档。双窗各 1280 × 800，A/B 帧时间 P95 为 59.67 / 68.35 毫秒，整卡显存 250 毫秒采样峰值 6081 MiB。未发现 VSM 队列溢出。双窗仍有慢帧，不能据此判定单窗稳定 60 FPS。
- 真实 UE 与 PySide6 轮换房主，2 项通过。当时模拟房主地址消失后用 R 恢复，已由下文 0.3.8 规则替代。单独停发控制数据触发超时，验证用 Enter 显式复位，原驾驶窗口保持，双方仍驻车。脚本使用临时账号、回环 TLS 和签名 UDP。
- 安卓 ARM64 0.3.6（版本码 9）与 0.3.5 的签名一致，构建和校验记录见 `android-036-verify.log`。平板覆盖安装、实际 Wi-Fi 时序、音量、车外视角及手驾仍按[首轮复验](tianmen-ue5-acceptance.md#drive-21)逐项确认。

#### 断线留在驾驶页与房主独自返场

2026-12-15，基线 `50d1310`。Windows 和 Android 0.3.7 取消大厅和局内的复位勾选框。普通重连不附带复位。仅当前驾驶位确有保护锁定时，UE5 按 Enter，轻量版或平板点「复位并重连」。重试、换房和重新登录都不继承上一次确认。主动退席仍需单独操作。安卓断网时停用驾驶控件，原画面提供恢复操作，手动返回大厅不会向房间发送主动退席指令。

平板建房后，如果来宾电脑也在运行账号服务，来宾断网会影响房主原来的在线验票流程。现按[本局身份校验规则](final-mountain-transport-scenario.md#tianmen-central-accounts)允许已验证的房主在服务不可达时回到本机原驾驶位，仍经车端交还和控制权检查。新车次、其他玩家和已知失效的登录不能使用该能力。原账号重新在线登录并成功返场后更新验证记录。

本轮证据保存在 `Stage17/Evidence/Recovery22`。

- Windows，Python 3.12.10，PySide6 6.12.0。运行 `python -X utf8 -B -m unittest discover -s tests -t . -v` 共 1162 项，跳过 4 项，无失败。启用原生 Qt 和可选加密依赖后，`python -X utf8 -B -m unittest tests.test_android_room_tls tests.test_mountain_gpu_renderer -v` 9 项通过。见 `unit-final.log` 和 `extra-final.log`。
- 运行上文的 `tests.check_tianmen_ue_shared` 和 `tests.check_tianmen_ue_mixed`。两份 Win64 试驾进程、Android 通信层回环合计 4 项通过，UE5 与轻量版互换房主 2 项通过。补测登录刷新后重跑移动端 3 项与混合端 2 项通过。电脑先离线，平板房主退席后可独自返场并起步，电脑重连仍用原 UE 进程。故障注入使用临时账号、真实回环 TLS 和签名 UDP。见 `paired.log`、`mobile-final.log`、`mixed-final.log`。双窗整卡显存采样峰值 6429 MiB。
- 平板实机用 USB 覆盖升级。先核对目标设备、包名、签名和版本，再执行 `adb -d install -r RoverTianmenDelivery-Android-0.3.7.apk`。已从版本码 9 更新为 10，首次安装时间不变，设备端安装包 SHA-256 和新包一致。系统已启动驾驶应用。见 `android-037-run.txt`、`android-037-verify.log` 和 `usb-*.log`。锁屏状态下未操作游戏，真实 Wi-Fi 断连和触屏操作仍按[实机清单](tianmen-ue5-acceptance.md#drive-21)复验。

#### 2026-12-16 房主本车复位和 Windows 断线音

基线 `88f18d7`。原先房主的局域网中断会先暂停两车并撤销授权，可能在控制超时前关闭本机驾驶连接。现在由运行中的房间确认房主本机失网，保留本车保护状态，拒绝原会话迟到的复位。新连接需要驾驶员明确复位，成功后仍驻车。房主与来宾同时失网时，若房间没有独立观察到来宾超时，就无法仅凭这次暂停确认来宾也掉线。按本车提示恢复，不自动复位。

本机证据保存在 `Stage17/Evidence/Recovery23`。物理断网和实际听感仍列在[实机复验表](tianmen-ue5-acceptance.md#drive-17)。

- Windows、Python 3.12.10、PySide6 6.12.0。沿用上节两个 unittest 命令，发现 1166 项，4 项跳过，零失败。原生 Qt 和可选依赖下补测 9 项通过。见 `unit-full.log` 和 `extra-tests.log`。
- UE 5.9 Win64 Development 运行 `Automation RunTests Tianmen`。先复现失焦时提前播放，再验证补播、短暂重试、恢复及结算取消。另复现等待队友时再次断线无声，修正后 19 项通过。见 `audio-red.log`、`audio-green.log`、`waiting-red.log` 和 `waiting-green.log`。
- `python -X utf8 -B -m tests.check_tianmen_ue_mixed --game <EXE> --output <目录> --render --audio` 两种身份通过。离屏进程单独设置混音增益 0.25，普通连接中断、房主网络中断和控制超时每次各提交一次提示音。没有改动系统或试驾入口音量。见 `mixed-waiting.log`。使用 `python -X utf8 -B -m tests.check_tianmen_ue_shared --game <EXE> --output <目录> --render` 跑双窗与 Android 通信层回环 4 项通过，整卡显存采样峰值 5982 MiB。见 `shared-waiting.log`。
- 平板实机执行 `adb -d install -r RoverTianmenDelivery-Android-0.3.8.apk`，10 升至 11，签名相同，首次安装时间未变，设备端安装包 SHA-256 一致，冷启动成功。见 `usb-verify.log`、`usb-start.log`。

<a id="ue5-22"></a>

#### 2026-12-16 服务器列表和六位邀请口令

2.2 和 2.3 基于 `b781d3a` 的工作区，保留 UE 5.9 的 Win64 Development 试驾包。改动集中在共用大厅、账号与房间服务、Android 的 Java 界面及 Python 桥接。沿用[上文的 Stage17 路径和游戏变量](#ue5-shared)，原账号服务若已运行需在对局结束后重启，两个玩家端重新登录。操作与时序见[三种入房方式](final-mountain-transport-scenario.md#tianmen-quick-join)和[协议](runtime-reference.md#tianmen-lan-protocol)。

本机证据目录为 `Stage17/Evidence/Stage22-23`。Windows 使用 Python 3.12.10、PySide6 6.12.0、cryptography 42.0.8。以下命令在仓库根目录执行，设置 `PYTHONPATH` 包含 `src` 和可选加密依赖。

| 检查 | 命令 | 实际结果 |
| --- | --- | --- |
| 离屏回归 | `python -X utf8 -B -m unittest discover -s tests -t . -v` | 1195 项，零失败。Qt 离屏跳过 1 个原生 OpenGL 测试类，见 `regression-final.log`。 |
| 原生 Qt 补测 | `python -X utf8 -B -m unittest tests.test_mountain_gpu_renderer -v` | Qt 平台切回 windows，6 项通过。见 `gpu-native.log`。 |
| UE5 与 PySide6 | `python -X utf8 -B -m tests.check_tianmen_ue_mixed --game $game --output "$out/Evidence/Stage22-23/Win64" --render --invite-code` | 互换房主 2 项通过。用大厅真实控件获取并提交口令，核对原窗口重连、显式复位、AI 接管和中央归档。见 `ue-mixed.log`。 |
| 双窗及 Android 通信层 | `python -X utf8 -B -m tests.check_tianmen_ue_shared --game $game --output "$out/Evidence/Stage22-23/Shared" --invite-code` | 不渲染的 Win64 双窗 1 项和 Android 桥接回环 3 项通过。含电脑来宾与账号服务断开时平板端先返场的模拟。见 `ue-shared.log`。 |
| 原邀请文件 | 上一行去掉 `--invite-code`，输出目录改为 `FileInvite` | 同一组 4 项通过，其中 3 项联机使用文件邀请。见 `ue-file.log`。 |
| Android ARM64 | `./examples/android_tianmen_preflight/build.ps1 -Guest`，本机复用上版签名及离线 Gradle 缓存。核对包名与签名后执行 `adb install -r RoverTianmenDelivery-Android-0.3.9.apk` | 构建通过，平板从版本码 11 覆盖至 12。设备端 APK 的 SHA-256 与本机构建产物一致。见 `android-build.log`、`apk-info.txt` 和 `install.log`。 |

Windows 的 `login.png`、`host.png`、`join.png` 采用示例数据检查中文显示和按钮位置。原账号服务返回旧版请求错误，确认电脑及平板无驾驶进程后，走原入口正常停止、重启，复查 TLS 和 `probe_tianmen_account` 通过，公开配置校验值相同。见 `service-check.log`。未在平板上启动游戏或进行实机联机。按[集中验收安排](tianmen-ue5-acceptance.md#drive-22)，在 Android 驾驶画面移植后统一验收。

<a id="ue5-24"></a>

#### 2026-12-16 桌面双入口、纯享背景与行车菜单

2.4 和 2.5 在 `b781d3a` 工作区的 2.2–2.3 基础上开发。Windows 在仓库根目录执行以下命令，任选一个版本。使用已安装依赖的 Python 并将 `src` 放入 `PYTHONPATH`。UE5 需要本轮 Win64 程序和配套内容，路径沿用上面的 `$game`。直接启动试驾包内的游戏 EXE 会跳过桌面菜单。

```powershell
python -X utf8 -B -m examples.demo_mountain_prototype --delivery --edition ue5
python -X utf8 -B -m examples.demo_mountain_prototype --delivery --edition pyside6
```

本机 `D:/RoverUE5/Checks/Stage17/` 下，`Start-Tianmen-Delivery.cmd` 打开 UE5 全屏菜单，`Start-Tianmen-PySide6.cmd` 打开轻量窗口。两者调用同一份 Python 工程。命令行省略 `--edition` 默认进入轻量版。此前发布的独立包保持原有行为。

- **主菜单。** [桌面菜单](../src/rover/desktop/tianmen_menu.py)统一单人运输、同机双人、局域网联机、运输记录、设置及退出。单人可选 A 或 B，双人可选初始焦点。右上角管理账号。未登录时点击联机先登录，保留原目标页。六位口令、手填和邀请文件仍可用。本机历史支持双击查看详情，联机记录按当前身份查询。
- **背景。** [UE 展示场景](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenMenuScene.cpp)在原灰盒场景展示当前车模。[桌面接收端](../src/rover/desktop/tianmen_backdrop.py)发出镜头角度与载荷，通过本机共享内存接收画面。左键拖动环视，或点前侧、侧面、车尾。全屏启动按物理屏幕尺寸请求画面，最高 2560 × 1600。H 只切换控件和渐变遮罩，不改变相机、缩放和取景范围。再按 H 或 Esc 恢复，文本输入中的 h 照常输入。启动车辆驾驶前关闭展示进程。轻量版不启动展示进程。
- **行车。** 两版的 Esc 行车菜单可用鼠标或方向键及 Enter 操作。本机暂停整局，联机只制动本车，暂时离开需确认。详见[本机输入与房间保护](runtime-reference.md#tianmen-desktop-menu)。失联、重试和显式复位由原房间状态决定。
- **设置。** [按键说明](../src/rover/desktop/tianmen_settings.py)按版本列出行驶与装卸、转向、视角与全图、菜单、联机恢复。当前不提供改键。UE5 有最高、高、中三档和主音量，默认最高。轻量版可选自动、硬件加速、软件绘制。选项本机保存，下次进入运输生效。分项画质与分类音量留到后续。

**本机复验。** Windows，UE 5.9.0 Win64 Development，MSVC 14.50.35741，SDK 10.0.26100.0，Python 3.12.10，PySide6 6.12.0，回归补充 cryptography 42.0.8。证据在 `Stage17/Evidence/Stage24-25/`，原 EXE 与启动脚本保存在该目录的 `backup/`。本次仅更新同版试驾包的 C++ 程序，未改已烘焙资产。重建时将仓库 `tools/tianmen_ue5/Source` 同步到对应隔离工程，用该引擎 `Build.bat TianmenGraybox Win64 Development -Project=<工程路径> -MaxParallelActions=2 -NoUBA -NoHotReloadFromIDE`。见 `build-045756.log` 与 `installed.sha256`。

| 检查 | 复现与本机结果 |
| --- | --- |
| Python 全量回归 | Qt 平台 offscreen，`python -X utf8 -B -m unittest discover -s tests -t . -v`，1233 项，零失败，跳过 1 个原生 OpenGL 测试类。见 `regression-25.log`。 |
| Windows 原生 Qt | Qt 平台 windows，`python -X utf8 -B -m unittest tests.test_mountain_gpu_renderer tests.test_tianmen_menus -v`，16 项通过，含 OpenGL 6 项。见 `gpu-native.log`。 |
| 入口与镜头 | 按两个启动脚本的实际参数进入图形入口。核对窗口模式、菜单返回、隐藏及恢复。2560 × 1600 离屏同镜位逐像素核对纯享画面和 UE 原帧，恢复后与操作前一致。原生 Qt 检查中文、镜头拖动与登录返回。见 `entry-*.log`、`visual-run.log`、`native-visual.log`、`native-ue5-home.png` 和 `native-ue5-pure.png`。 |
| UE 自动化 | 新程序用 `-NullRHI -Unattended -ExecCmds="Automation RunTests Tianmen" -TestExit="Automation Test Queue Empty"`，20 项通过。见 `automation.log`。 |
| 车辆与暂停 | 在 `rover.desktop.tianmen_ue_process` 调用 `run_ue_delivery(Event(), player="A", check="menu")`。2560 × 1600 离屏回放，打开和关闭行车菜单均为 6.20 秒，恢复后推进至 6.60 秒，探针正常结束不产生结算。另以 `check="route"` 分别跑 A、B 短途，两次均完成。见 `installed.log` 与 `Installed/`。 |
| 菜单到结算 | Windows 原生 Qt 选择 B 车后用 `check="route"` 自动复跑。确认发车前展示进程已退出，结算写入临时库 1 条，返回主菜单恢复 2560 × 1600 背景。测试驱动首次在等待回放时超时，改用 Qt 事件循环后通过。见 `return.log`。
| 联机 | 沿用[2.2 的两条口令回环命令](#ue5-22)，输出改为 `Stage24-25/Mixed` 和 `Stage24-25/Shared`。UE 与轻量版互换房主 2 项、双窗及 Android 通信层 4 项通过。见 `mixed.log` 和 `shared.log`。 |

以上为本机自动检查。Android 实机驾驶和双设备局域网留到 [2.6–2.7 集中验收](tianmen-ue5-acceptance.md#drive-22)。

<a id="ue5-26"></a>

### 2.6 和 2.7　安卓三模式与三端联查

2026-12-16，`codex/tianmen-ue5-graybox` 工作区，基点 `b781d3a`。Android 0.4.0（13）将单人运输和同机双人放回主菜单，局域网联机继续使用原账号服务。以后以 PySide6 为手机和平板的玩法参照。[操作和数据边界](runtime-reference.md#tianmen-android-menu) · [2.2 至 2.7 联合验收](tianmen-ue5-acceptance.md#drive-22)。

安卓复用 Python 运输和记录逻辑，Java 负责触控、分窗和 OpenGL ES 绘制。触屏双窗各自持有踏板、方向盘、挡位、限速、镜头和观察席。两车共用一份仿真和一条本机成绩。全图按可见区域适配道路及 A、B 标记，镜面、方向盘和触控热区避开按键。驻车起点不再将未分配的会车状态显示成红色停车命令。当前每局使用一个指定会车湾，多湾规则单列在跟踪表。

#### 复验入口

在仓库根目录使用 Python 3.12、PySide6、可用的 JDK 和 Android SDK。命令中的 `$game` 指向本机 2.5 的 UE5.9 Win64 游戏程序，`$evidence` 指向仓库外的测试目录。本机证据在 `D:/RoverUE5/Checks/Stage17/Evidence/Stage26-27/`。本机单人、双窗和模拟器测试无需账号服务。

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:QT_QPA_PLATFORM = "offscreen"
python -X utf8 -B -m unittest discover -s tests -t . -v
python -X utf8 -B -m unittest tests.test_android_tianmen_guest tests.test_android_local_delivery tests.test_tianmen_lan_menu tests.test_tianmen_ue_lan tests.test_android_drive_projection tests.test_android_tianmen_controls -v
python -X utf8 -B -m tests.check_android_local_routes
python -X utf8 -B -m tests.check_tianmen_ue_shared --game $game --output "$evidence/SharedFinal" --invite-code
python -X utf8 -B -m tests.check_tianmen_ue_mixed --game $game --output "$evidence/Mixed" --render --invite-code
$env:QT_QPA_PLATFORM = "windows"
python -X utf8 -B -m unittest tests.test_mountain_gpu_renderer tests.test_tianmen_menus -v
./examples/android_tianmen_preflight/build.ps1 -Guest
```

ARM64 用户端沿用原签名和包名 `org.rover.tianmen.delivery`，覆盖安装用 `adb -d install -r` 加 APK 路径。下列脚本只用于空闲、解锁、无个人内容的专用 x86_64 模拟器。先将 `$serial` 设为该模拟器序列号，`$buildRoot` 设为安卓构建目录。先确认测试设备没有需要保留的在途任务。脚本会点按、重开和结束离线局，采集截图。多点触控检查会启动测试进程，独立测试 APK 不装入用户设备。

```powershell
./examples/android_tianmen_preflight/build.ps1 -Guest -Emulator -TouchCheck
adb -s $serial install -r "$buildRoot/RoverTianmenDelivery-Android-emulator-x86_64.apk"
adb -s $serial install -r "$buildRoot/RoverDualTouchCheck-emulator.apk"
adb -s $serial shell am start -W -n org.rover.tianmen.delivery/org.rover.tianmen.preflight.GuestActivity
python -X utf8 -B -m tests.check_android_transport --serial $serial --output "$evidence/Mobile"
adb -s $serial shell am instrument -w org.rover.tianmen.delivery.test/org.rover.tianmen.check.DualTouchCheck
```

#### 结果与边界

| 环境 | 观察和本机证据 |
| --- | --- |
| Windows、Python 3.12.10、PySide6 6.12.0 | 离屏回归运行 1,248 项，桌面 OpenGL 测试类跳过。原生窗口另跑 16 项通过，含该测试类。安卓和联机专项 57 项通过。见 `regression-final.log`、`native.log`、`android-final-tests.log`。 |
| 离线桥接回放 | 短途普通 A、B、AB，中途简单 B，长途困难 AB 全部完成。在临时库里重复读取末帧、重新创建会话后，每局仍只有一条记录。见 `routes.log`。 |
| 本机联机 | 打包 UE 双窗、Windows 和 Android Python 桥互换房主、房主提前返场共 4 项通过。UE5 和 PySide6 互换房主并实际渲染 2 项通过。均为本机联调，用临时账号和回环连接。见 `shared-final.log`、`mixed.log`。 |
| RTX 4060 Laptop 8 GB | 以 `run_ue_delivery(check="realtime")` 跑 2560 × 1600 离屏短途 A，另为本次 UE 进程传 `-csvCaptureFrames=840 -csvCompression=0`。剔除前 180 帧，660 帧 `FrameTime` 平均 32.28 ms（约 31 FPS），P50 为 25.02 ms，P95 为 53.61 ms。40 秒内整卡 80 个采样，起始 1486 MiB，峰值 4853 MiB。见 `FrameProbe/UE.csv`、`FrameProbe/summary.txt`、`frames.log`。数据包含其他应用显存，短测仍有帧时间波动。持续实驾另验。 |
| Android 13 x86_64 模拟器 | 1080 × 2280 单人与双窗分别经过菜单、出发、独立限速、驾驶室、全图、暂停、重开和放弃。竖屏上下双窗、旋转后左右双窗，B 先发车时 A 保持驻车。两种方向都验证双指按住两侧油门后，按任一顺序松手互不干扰。另以 2800 × 1840 横屏复跑单人和双窗。见 `TabletSim/`、`Mobile/`、`mobile.log`、`dual-touch.log`、`dual-horizontal.log`。 |
| ARM64 真机 | JDK 25.0.2、Gradle 9.5.0、Android SDK 37.0、Chaquopy 17.2.0。平板从 0.3.9 覆盖更新，核对签名、版本、首次安装时间和安装后 SHA-256。初版进入了单人驾驶，其他应用悬浮窗影响后续点按，停止真机自动操作。最终包见 `RoverTianmenDelivery-Android-0.4.0.apk`、`install-mobile.log`，校验值 `a293a9e08d0836dce92d5166597fe9c97ac43bc140cca04e51fb55809a072714`。双人实操、持续帧率、发热和真实断网重连待玩家联合验收。 |

<a id="ue5-27-fixes"></a>

### 2.7 实测修复与平板复核

2026-12-16，分支 `codex/tianmen-ue5-graybox` 工作区，基点 `b781d3a`，Python 3.12.10、UE 5.9 Win64 Development、Android 0.4.1（14）。保留 0.4.0 的验收记录。新证据在本机 `D:/RoverUE5/Checks/Stage17/Evidence/Stage27-Fixes/`。游戏包、系统字体、账号文件和原始日志不进仓库。

| 范围 | 改动与实测 |
| --- | --- |
| 大厅与邀请 | 主菜单先展示过场，冷启动至少 2 秒并等待有效画面，失败或 60 秒超时后允许继续操作。原入口三次实测约 3.3 至 4.6 秒，客户区 2560 × 1600，检查了原任务栏位置与 H 键恢复。放大设置页文字。UE 房主把邀请嵌入大厅，进入驾驶后隐藏控制窗，驾驶进程启动失败才提供重试。邀请截图使用演示数据。见 `entry-ue.log`、`entry-*.png`。 |
| 暂停和同机双窗 | 暂停与按键说明从本机加载中文字体，缺少可用字库时显示英文。首个试验版本暴露 Canvas 字体对象为空，改正后从原包复跑 `run_ue_delivery(check="menu")` 并逐行核对两页。主屏 150% 缩放，工作区 2560 × 1528，两扇实际 UE 外框各 1266 × 833，横向相隔 9 像素。见 `Pause/`、`dual-visible.log`。 |
| 平板优先 | 左侧方向盘按实际转角累计，各向最多两圈。三个视角保持同一组触控区。底部消息改为覆盖层，装卸线和车头取消重叠表面。按平板实测尺寸 2800 × 1840、360 dpi 在 Android 13 模拟器复跑横屏单人、双窗、双人四指及两种松手顺序，另测手机竖屏。见 `MateFinal/`、`mate-four-touch.log`、`PhoneFinal/`。MatePad Air 已覆盖安装 ARM64 0.4.1，签名匹配，首次安装时间不变，安装后与构建包 SHA-256 一致。见 `install.log`。 |
| 断网和退席 | PySide6 与 Android 分别呈现本车和队友状态，避免以旧驻车信息覆盖断线。Windows 房主与安卓桥本机同时主动退席验证同一条 `both_left` 结果。退席未获确认按断线处理，原房间可返回，房主也可主动关闭未结算房间。见 `lan-status-departure.log`。 |

复用上节命令构建和验证。首轮有邀请页入口和一次远程控制时序测试失败。修正邀请页调用条件后，网络用例单测及全量复跑通过，未改超时时限。离屏回归运行 1266 项，原生图形测试类跳过一次，Windows 原生 21 项另跑通过，涵盖最小化后恢复全屏。UE 共享包 4 项和混合渲染联机 2 项均通过。最终邀请文字调整后另跑 51 项，见 `regression-final.log`、`native-retry.log`、`shared.log`、`mixed.log`、`ui-final.log`。补充专项可运行以下命令。

```powershell
python -X utf8 -B -m unittest tests.test_tianmen_ue_multiplayer_ui tests.test_tianmen_quick_join_ui tests.test_tianmen_menus tests.test_mountain_remote -v
python -X utf8 -B -m unittest tests.test_tianmen_dual_windows tests.test_android_drive_projection tests.test_android_tianmen_controls tests.test_tianmen_return_flow -v
```

玩家随后确认平板方向盘、车头和装卸区闪烁、三端断网提示、Windows 房主时双方同时退席均通过。其他项目保留在[集中复验](tianmen-ue5-acceptance.md#drive-22)中。

<a id="ue5-menu-focus"></a>

### 2.7 桌面菜单与焦点复核

2026-12-16 在 `codex/tianmen-ue5-graybox` 的 `b781d3a` 及工作区上验证，沿用两个启动脚本。UE5 沿用车辆场景和 H 键原位纯享。大厅的单人、双人、联机、邀请、账号、设置、记录、结算使用统一字号。运行中只保留最后一帧车景供大厅和结算使用。PySide6 轻量入口保留原布局，安卓无改动。

两个入口的按钮焦点交给 [tianmen_focus.py](../src/rover/desktop/tianmen_focus.py) 处理。亮黄色标出回车目标，深色底标出已保存或已选的选项。方向键切换后静止的鼠标不会夺回选择。文本框保留输入和单次提交，方向键切换设置标签，回车进入该页控件。系统焦点框只在运输菜单按钮与页签上去除。

UE5 驾驶中的 [Esc 菜单](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenDeliveryMenu.cpp) 按同一套坐标绘制和命中，按键说明分两列。设置只影响当前驾驶窗口，下次启动的默认值仍由大厅保存。断网提示音和信号动画沿用原逻辑。只有房间允许重试或需本车复位时才弹出相应操作。Esc 收起后可再次打开。选择离席须二次确认，默认取消。房间仍负责判定是否需要复位。

**本机证据**　Windows，Python 3.12.10，PySide6 6.12.0，UE 5.9.0 Win64 Development，MSVC 14.50.35741，Windows SDK 10.0.26100.0。沿用上文隔离构建命令，证据目录为 `D:/RoverUE5/Checks/Stage17/Evidence/MenuUE/`。构建见 `build-link.log`，原程序备份在 `backup/`，安装后核对 SHA-256 见 `installed-final.txt`。按下列命令从仓库根目录复跑，`$game` 为原脚本所用游戏程序，`$evidence` 为本机验证目录。

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:QT_QPA_PLATFORM = "offscreen"
python -X utf8 -B -m unittest discover -s tests -t . -q
python -X utf8 -B -m tests.check_tianmen_ue_shared --game $game --output "$evidence/SharedFinal" --invite-code
python -X utf8 -B -m tests.check_tianmen_ue_mixed --game $game --output "$evidence/MixedFinal" --render --invite-code
$env:QT_QPA_PLATFORM = "windows"
python -X utf8 -B -m unittest tests.test_tianmen_focus tests.test_tianmen_menus tests.test_tianmen_settings tests.test_tianmen_drive_menu -q
```

离屏共运行 1281 项，其中跳过 4 项，其余通过。首次 Windows 焦点测试有 5 项鼠标断言失败，发现边界事件可能先于移动到达。补充进入事件处理和静止指针复测，使用 QWindow 发送指针事件，原生 37 项和离屏 150% 缩放 29 项通过。见 `regression-final.log`、`qtwin-final.log`、`dpi.log`。按启动脚本解析实参运行两个入口，联机邀请使用模拟口令。前台复测确认 2560 × 1600，屏幕底部命中大厅，H 往返像素一致。此前后台测试命中其他应用与任务栏。入口图见 `entry-home.png`、`entry-setup.png`、`exit.png` 和 `light-exit.png`，上一版同镜位在平级目录 `Stage27-Fixes/`。联机页前后对照在平级目录 `Stage27-Menu-LAN/`。

实包自动化 `Tianmen.Delivery.EscapeMenu` 通过。首轮在暂停和恢复通过后遇到一次引擎退出超时，窗口已销毁，原因未定。未放宽超时保护。原样复跑及正式入口复跑通过，见 `EscapeMenu-final.log`、`menu.log` 和 `PauseFinal/`。最终包 SHA-256 前缀为 `71F0192306C2`。前台全屏见 `FinalEntry/entry-ue.log`，按键高光核对见 `FocusEntry/exit.png`、`FocusEntry/display.png` 及 `FocusEntry/light-exit.png`。共享包 4 项、UE5 与 PySide6 混合渲染 2 项通过。见 `shared-final.log`、`mixed-final.log` 及 `MixedFinal/` 下两个驾驶位的重试、复位实包截图。联机探针使用本机回环与安卓桥接端，和玩家真机验收分开记录。

<a id="ue5-stage-results"></a>

### 0.2 性能验收与复验记录

**目标为 2560 × 1600 输出、稳定 60 FPS。** 在同一台 Windows 电脑上测独立包，优先考察原生渲染。另列同分辨率输出的超分试验，注明内部渲染比例和抗锯齿方式。1920 × 1080 用于历史对照。16:10 与 16:9 分别检查前窗、仪表、导航和四面镜，禁止把分辨率、画质或镜位不同的数据直接当成优化收益。

按相同车辆外观、机位、路线、光照和预热条件保存前后截图。记录样本数、帧时间 P50、P95、最大值、显卡空闲占用和整卡专用显存峰值。60 FPS 对应约 16.67 ms/帧。8 GiB 测试机以整卡 6.5 GiB 为预警、7 GiB 为重点排查线，核对其他进程和连续多局变化。虚拟阴影队列告警单独记录，结合镜面捕捉和双屏刷新逐项测量。初次优化后，每轮回归受影响场景，每阶段专项测试，发行前复测全程与多局。

#### 2026-12-14 本机复验

基于 `codex/tianmen-ue5-graybox` 的 `b440fd2` 和本轮工作区修改。使用 Windows、UE 5.8.4 Win64 Development、MSVC 14.51.36260、Windows SDK 10.0.26100.0、Python 3.12.10、PySide6 6.12.0。显卡为 RTX 4060 Laptop 8 GiB，驱动 610.88。测量使用 DX12、SM6、软件 Lumen、虚拟阴影贴图、TSR，关闭动态分辨率。下表为 `DashboardDrive` 离屏行驶测量，预热 8 秒，车速达到 36 km/h。每行单独启动进程，显存按 `nvidia-smi` 采样整个 GPU，包含桌面和其他应用。

| 版本与渲染方式 | 样本数 | P50 / P95 / 最大帧时间（ms） | 启动前 / 峰值（MiB） |
| --- | ---: | ---: | ---: |
| 原包原生 2560 × 1600，第 1 次 | 146 | 33.13 / 40.57 / 70.24 | 1903 / 5260 |
| 原包原生，第 2 次 | 144 | 33.70 / 41.56 / 55.94 | 1839 / 5310 |
| 更新包原生 2560 × 1600，第 1 次 | 143 | 34.43 / 44.18 / 49.92 | 1905 / 5575 |
| 更新包原生，第 2 次 | 147 | 33.31 / 39.96 / 42.06 | 1916 / 5426 |
| 更新包 1920 × 1200 内部渲染，TSR 输出 2560 × 1600 | 179 | 24.81 / 40.48 / 98.68 | 1962 / 5033 |
| 更新包 1920 × 1080 原生对照 | 208 | 20.69 / 38.26 / 55.31 | 1768 / 4774 |
| 更新包 2560 × 1600，仅冻结镜面刷新 | 160 | 30.22 / 37.49 / 56.88 | 1845 / 5317 |
| 更新包 2560 × 1600，仅冻结双屏刷新 | 155 | 32.50 / 34.24 / 35.38 | 1817 / 5297 |

**实测约 29–30 FPS，尚未达到稳定 60 FPS。** 两轮数据没有显示稳定的原生帧率收益或整卡显存下降。保留 2560 × 1600 全屏试驾，75% 渲染比例仅作可选对照。镜面采用缓存的相对眼点计算投影，转头仍更新。进入驾驶室时才分配双屏渲染目标，双车会车湾只创建一套双屏。冻结开关限定在性能测试，日常试驾继续实时刷新。后续优先抓取镜面场景和屏幕重绘的 GPU 耗时，复测较慢帧与多局显存。

**阴影告警。** 原包正视和右镜各复现一次 `Non-Nanite Marking Job Queue overflow`。停用方向光粗页标记后，双车会车湾仍出现一次。将沿全线铺开的路面标线和河面改为只接收阴影，保留山体、道路、护栏、车辆投影和原有警告开关。最终 5 组行驶、6 组镜位与行驶复测均未再触发。按同一位置、角度及视场角核对正视、右镜与发卡弯。后续加入体积雾、透明材质或新光源时须重新核对粗页覆盖及阴影表现。

用下列命令复验。`$game` 指向本机完整试驾包内层可执行文件，`$pythonPath` 指向 Python 3.12。每次使用新目录，`summary.json` 汇总各组，详细记录和截图按镜位命名。`--gpu` 默认为 0，多显卡时指定游戏所用的 NVIDIA 显卡编号。

```powershell
$trial = 'F:\RoverUE5\TianmenGraybox\Preflight\Engine59\Twin'
$game = Join-Path $trial 'Build\Windows\TianmenGraybox\Binaries\Win64\TianmenGraybox.exe'
$result = Join-Path $trial ('Review\Profile-' + [guid]::NewGuid().ToString('N'))
& $pythonPath -B tools/tianmen_ue5/benchmark.py --game $game --output "$result\Drive" `
    --presets native tsr reference mirrors screens
& $pythonPath -B tools/tianmen_ue5/benchmark.py --game $game --output "$result\Views" `
    --presets native --views DashboardBay MirrorLeft DashboardHairpin DriverStraight MirrorRight DashboardDrive
```

#### 源码、车辆和通信检查

1. 按[素材清单](ue5-assets.md)从工作区筛选 147 个文件，独立副本不带 Twin、原车镜片和操作台资产。无素材包与本机 Twin 包均完成关卡生成、重开、烘焙、打包及冒烟检查。各 311 个道路碰撞探针通过，最大偏差 3.09 cm 以内。新旧全图 GLB 的 SHA-256 均为 `14C9A15728527F7C298A57ABF085E56A0CEDCB27B260996F40ABCE4442BE6259`。独立副本来自本机，提交后的干净克隆仍待另验。
2. Python 普通难度的短、中、长途均分别以 A 和 B 角色通过。六局两车耐久均为 100，损伤碰撞为零。让行车已经停稳且允许对方通过时保持驻车，避免因坡面微小位置误差重新起步。通过 `python -X utf8 -B -m examples.demo_mountain_prototype --delivery --check --route short --role a --difficulty normal` 复验，替换 `short/medium/long` 和 `a/b`。
3. Windows 离屏执行 `python -X utf8 -B -m unittest discover -s tests -t . -v`，报告 1018 项、跳过 4 项、零失败。另在原生 Qt 环境补齐 `cryptography` 后执行 `python -X utf8 -B -m unittest tests.test_android_room_tls tests.test_mountain_gpu_renderer -v`，3 项证书和 6 项 OpenGL 检查全部通过。固定试驾包以 `-NullRHI -ExecCmds="Automation RunTests Tianmen" -TestExit="Automation Test Queue Empty"` 执行 UE 自动化，7 项全部通过。对照更新前后文件，原 `Saved` 与手工编辑工程保持原位。
4. 两种包以及更新后的固定试驾包均通过[本机通信诊断](#ue5-integration-baseline)。A 车在 5175 m 待卸，B 车在 5950 m 待装，两车落在道路上且驻车。旧包未应答的超时场景也已验证。手动连续试驾、从大厅接管车辆、安卓真机与跨设备房间另行验收。

补测固定试驾包 1920 × 1080 正视、左镜与右镜，以及独立灰盒包 2560 × 1600 正视，四组均成功出图且无阴影队列告警。将上述性能命令改为 `--presets reference --views DriverStraight MirrorLeft MirrorRight` 和 `--presets native --views DriverStraight` 可分别复验。

原始记录保存在本机 `F:\RoverUE5\TianmenGraybox\Preflight\Integration01`。打开 `Evidence/Review.html` 可切换同镜位截图和查阅采样。`Evidence/Before` 为旧版，`Evidence/Final` 与 `Evidence/FinalViews` 为最终包，`Evidence/bridge-Fixed.json` 和 `Evidence/automation.log` 为固定入口复验。两种工程的 `Authoring/Saved/TianmenGraybox/SceneValidation.json` 分别位于 `Public` 和 `Twin`。Python 六局记录在相邻目录 `VehicleGeometry/After/final-*.log`。

### 实车尺寸与现场验收

全图灰盒首轮的占位车长 9.243 米、宽 2.60 米、轴距 5.275 米。接入运输流程后的参数见[车辆约定](#ue5-integration-baseline)。独立试驾由固定时间步的 C++ 前轮转向模型计算，用前后轴的路面高度和车身扫掠验证驾驶空间。`W` 和 `S` 前进或倒车，`A` 和 `D` 转向，空格制动，`P` 驻车，`F` 切换追车或驾驶室，`V` 独立切换全景，`R` 回到当前选点。

| 键位 | 测试点与判定 |
| --- | --- |
| `6` | 典型回头弯。低速连续通过，核对车尾扫掠、上下层净空和入弯前的可见路缘。 |
| `4` | 短途会车湾。A 车沿主路通过，核对湾内停靠的 B 车与 A 车的间隔，再试制动和倒车。 |
| `1` | 山脚总站。沿正向驾驶到山顶，经过全部路段并进入工程站。 |
| `2`、`3`、`5` | 山腰转运站、上段补给站、山顶工程站。直接核对站口转入、掉头和起步位置。 |

检查时分别记自动校验和人工实驾结果。自动日志不能替代急弯的实际手感和长途贯通验收。

### 首轮自动验收记录

2026 年 12 月 11 日，Windows、Python 3.12 和 UE 5.8.4。`prepare_graybox.ps1 -CompileJobs 1` 完成全图导出、Win64 Development 编译、关卡导入、烘焙、独立包检查和归档。首次导入时，地形的 Nanite 简化碰撞网格在 10 个探针位置盖住了路面。灰盒导入前关闭了这组网格的 Nanite。重新保存、打开后，300 个探针全部通过，最大路面高程误差为 3.1 厘米。

独立包从七个测试位置验证了货车接地和短距移动，并让 A 车的实际碰撞盒沿会车湾连续移动 41.9 米，避开了驻车的 B 车。28 项 Python 导出和旧原型回归通过，C++ 驾驶模型的车速、倒车、驻车和满舵半径断言通过。典型弯道的人工连续驾驶和山脚到山顶的完整实驾待验收。

<a id="ue5-pre-art-work"></a>

## UE5 美化前的驾驶与玩法验收

| 顺序 | 灰盒阶段完成项 | 进入下一步前的验收 |
| --- | --- | --- |
| 1. 操控、路缘与驾驶室白模 | 对照 PySide6 打磨点按转向、保舵、逐渐回正、油门分档和制动。UE5 驾驶取消 `X` 瞬间回正。修正护栏、岩壁、可下滑边坡与临空处失去支撑的判定。用轻擦、重撞和基础车身反馈区分事件。搭左驾眼点、挡风玻璃、车柱、镜面和可读的占位仪表。 | 用左驾视角通过典型急弯，看清两侧路缘和右前方，复测有栏碰撞与无栏谷侧的下滑或坠落。 |
| 2. 站坪与固定会车 | 给四处站画出驶入、排队、靠位、驻车作业、掉头和驶离所需区域。让一辆任务大车由 AI 实际进湾、等待和出湾。把短途从出发到两端装卸跑通，用车载终端接收任务状态，并在车辆停稳驻车后操作装卸。 | 用正式货车尺寸扫过站内通道。驾驶员在车内能确认进站、驻车和作业结果。玩家与 AI 分别先到湾口时都能完成让行。短途会车湾纵坡约 8.5%，单独复验坡上驻车与出湾起步。 |
| 3. 背景车流与候选湾 | 用一辆 AI 小货车验证跟车、避让及大车驶离会车湾时的来车预警。在同一任务路段用一组互为备选的湾位试选湾，实测入口、停车净宽、车尾余量和出湾视距。 | 验证有车与无车时的过湾差异，并验证首选湾被占用时能改用安全可达的备选湾。全线交通密度与多车调度再在此基础上扩展。 |

### 驾驶室沉浸感

驾驶室模式的游戏信息全部由车内可见模块呈现，取消屏幕叠加 HUD。速度、挡位、驻车和故障用仪表及指示灯。任务清单、路线、站点状态与装卸使用车载终端。碰撞通过车身和镜头随动、仪表警示及后续声音呈现。灰盒阶段先验证仪表可读性、视线与交互，再制作正式内饰、镜面细节和材质。键盘操作映射到车辆实际部件。换挡、驻车和车载终端的操作按短途实驾结果确定。

<a id="ue5-driving-round"></a>

### 第 1 轮驾驶基础试驾

沿用 `F:\RoverUE5\TianmenGraybox\Start-Tianmen-Graybox.cmd`。目前用 `F` 切换追车与左驾驾驶室，`V` 独立打开或关闭全景。驾驶室内移动鼠标转头，`C` 回到正前方。通过方向盘、速度和驻车仪表以及左右后视镜观察车辆状态和路缘。行程终端位于仪表右侧的中控区域。方向盘沿用 PySide6 天门山货车从中位到满舵的 720° 显示角度。 [Scania XT 驾驶眼点与视野参考](https://www.scania.com/group/en/home/newsroom/news/2017/safety-with-scanias-xt-construction-truck.html) · [MAN TGX 驾驶台参考](https://media.man.eu/is/content/MAN/man-lkw-tgx-broschure-enpdf#page=13)

`Shift` 点按在 0、6、14、24、36、48 km/h 限速之间升档，按住 0.5 秒开始降档，每 0.3 秒再降一档。切测试点或按 `R` 重开后限速回到 0。`A/D` 按时间增加舵角，按住鼠标右键并松开 `A/D` 可保舵，两者松开后渐进回正。`W/S` 前进和倒车，同时按下会制动，反向输入先减速再反向。空格是行车制动，`P` 是驻车制动。

| 试驾点 | 操作和观察 |
| --- | --- |
| `6` 典型急弯 | 按 `F` 进入驾驶室，检查方向盘上方的仪表和靠右的行程终端。用鼠标分别朝两面镜子转头，同时检查 `A/D` 与右键保舵。观察道路内侧土路肩和山体的接缝。 |
| `7` 护栏 | 测试车已朝护栏侧斜放。分别用低速和较高一档驶近，比较减速、短促的镜头反馈和撞开距离。按 `R` 重新摆车。 |
| `8` 无栏临崖 | 测试车已对准临空侧的缺口。低速驶离支撑面，先看前轴失去支撑时车头是否下俯，再看整车下滑或下坠。按 `R` 回原位。 |

命令行用 `prepare_graybox.ps1 -CompileJobs 1` 在 F 盘重建。实玩验收单独检查车内仪表的可读性和镜面的观察范围。

2026 年 12 月 11 日，UE 5.8.4 Win64 Development 包通过无界面验收。302 个路面探针和 29 项 Python 回归通过，两组独立 C++ 测试验证了点按转向、保舵、渐进回正、限速和失焦，以及碰撞反弹与重力积分。打包版验证驾驶眼点位于车身左侧 62 厘米，仪表与两个镜面组件已挂载。护栏轻、重撞触发不同强度的反馈，临崖测试驶离原车道并向下移动 91 厘米。会车湾的 41.9 米实体车身扫掠同时通过。自动检查结果保存在试驾目录 `Logs\smoke.log`，驾驶室画面与手感留给实玩验收。

同日的驾驶室与路肩修订将驾驶眼点前移 57 厘米，重新分开方向盘、速度仪表与行程终端，并增加车顶、侧门窗和后围。靠山侧补入约 5.71 公里的灰盒土路肩，桥位和上下层邻近处按净空裁切。临空缺口去除谷侧路面下方的挡墙碰撞面。31 项 Python 回归、两组独立 C++ 测试及 302 个 UE 路面探针通过。打包版检查转头与转向独立、前轴悬空后车头先下俯、整车沿临崖缺口下降 91.8 厘米，以及车身碰到实际内侧坡面后维持接触。仪表和镜面可读性由实驾确认。

<a id="ue5-truck-comparison"></a>

### 车模外形对比

用 UE 5.8.4 在独立工程比较 Vinish 8×4、Fuso 三轴和 Twinmotion 两辆 EU Dump Truck。四张试验关复制同一个灰盒，货车以模型原尺寸放在 5,348 米发卡弯。统一车辆参照位置和前侧、正侧、跟车三处镜位。车模为停放预览，驾驶模块接入与护栏实车碰撞另行复验。编辑工程、测量和运行日志放在本机 `F:/RoverUE5/TianmenGraybox/Preflight/VehicleComparison`。

| 候选 | 尺度与可动部件核对 |
| --- | --- |
| Vinish 8×4 | 长 8.084 米、车身宽 2.630 米、含镜宽 3.120 米。UE 导入并重新打开后保留八个轮组、方向盘、货斗和尾门的独立 Actor。后视镜和车身共用网格。 [模型与署名](https://vinish.dev/free-3d-models/trucks#tipper-truck) |
| Fuso 三轴 | 长约 8.57 米，整模包围盒宽约 3.13 米。UE 保留 17 个网格 Actor，可对照车头、轮组、货斗和尾门结构。 [模型与授权](https://sketchfab.com/3d-models/japanese-dump-truck-bdd68dcc73be430dbffff61017c95fb8) |
| Twinmotion 两辆 EU Dump Truck | Datasmith 导出中只有两辆车的空 Actor。改用本机已领取的车型和安装目录中的材质依赖，UE 成功保存和重开两张关卡。各有 14 个材质槽，实际骨架只有一个 `BoneBase`，如要用于可驾驶车辆，先处理车轮、货斗与尾门的独立运动，再核对分发授权。 [Epic 的车辆导出说明](https://dev.epicgames.com/documentation/en-us/twinmotion/overview-of-the-twinmotion-to-unreal-engine-workflow#vehicles) |

在 5,334 至 5,375 米铺装范围内对 Vinish 做平面扫掠。按距中心线 0.95 米的指定后轴路径，谷侧最小余量为车身 36.1 厘米、含镜 8.4 厘米。路径向路中央移动 35 厘米，含镜余量约 41.0 厘米。若把模型等比放大到灰盒车身长度 9.243 米，原路径上镜端最宽处超出铺装边约 48.0 厘米。选型先用原比例，最终体积和运行时碰撞以车模实际装配复验为准。

2026 年 12 月 12 日，四张试验关保存后重新打开，核对车模位置和部件。UE 的 DX11 编辑器视口输出 13 张 1600 × 900 的实拍图，包含每辆车的前侧、侧面和跟车镜位，以及 Vinish 左驾参考眼点。Twinmotion 的装载料面可从跟车镜位观察。Fuso 当前导入在保险杠和轮组附近有可见的缺面，暂作结构对照。复跑 `python -X utf8 -B -m unittest tests.test_tianmen_ue_graybox -q` 通过 7 项。试验关用于外观选型，正式驾驶接入和高画质渲染对照待验收。

#### Twinmotion 部件试验与选型

Twinmotion EU Dump Truck 为优先候选。对满载车做过原网格拆分，生成车身、八个轮组、货斗、尾门和碎石共 12 个部件。拆分前后合计 222,198 个三角面，复核四组 UV、法线、切线和顶点颜色一致。UE 试验关逐槽绑定原有材质，保存并重新打开平放和举斗两种姿态。实拍验证前轮转向、货斗举升约 36°、尾门相对货斗打开约 38°。液压缸、铰链和辅助件需继续校正，驾驶与卸料逻辑待接入。数据和图片在本机 `F:/RoverUE5/TianmenGraybox/Preflight/VehicleComparison/Twinmotion/PartFeasibility`。

Twinmotion 车模用于本机 UE 编辑器开发、可视化和试驾。若 Twinmotion 无法满足可动部件或第一人称体验，再转 Vinish。Vinish 优先改善车漆粗糙度、货斗和尾门的 512² 底色及法线，以及驾驶位可见的 256² 塑胶和座椅细节。圆形仪表及终端与后续驾驶室布局一起校准。两款都无法达到目标时再找其他候选。 [Twinmotion 许可第 1 条](https://www.twinmotion.com/eula#1-license-grant) · [Vinish 模型许可](https://vinish.dev/free-3d-models/trucks#tipper-truck)

#### 完整车模的 UE 编辑工程

在同一个本机试验工程生成可复用的 `BP_TwinmotionTruck_Local`。轮胎与转向各有轴，方向盘、尾门、车斗与碎石独立。举斗使用原有缸体和六节伸缩套管，按原网格测得的上下铰点伸缩。平放、空载和举斗三张关卡复验了 21 个网格部件和全部 14 个原材质。拆分保留 222,198 个原三角面及四组 UV。举斗测试为 36°，尾门相对打开 38°。软管采用与该姿态配套的变形网格，连续装卸动画仍需沿实际布管校正。双击试验目录的 `Open-Twinmotion-Truck.cmd` 打开三个姿态，也可查看小货车对照关。

车头原始车标为完整的 `steel`。导入试验资产时启用的 Nanite 在 DX11 下显示简化网格，车身三角面从 104,644 降到 10,391，变形后的面板局部遮住贴花。用同一镜位比较后，在试验工程保存完整的常规静态网格，继续使用原材质和贴图。前后对照与资产检查记录在本机 `Twinmotion/CompleteUE/LogoAudit`。

Twinmotion 保持 8.557 米原车长，车身约 2.539 米宽，含镜约 2.962 米。若沿当前灰盒车在 5,334 至 5,375 米的指定后轴轨迹试算，含镜最小铺装余量约 32.3 厘米。同一车型等比放大至灰盒车长后，最小余量约 4.9 厘米。驾驶接入按实际轴距重新校准，护栏、站坪和反向会车用实时扫掠验收。

<a id="ue5-twin-truck-high-quality"></a>

#### Twinmotion 正式试驾与高画质基线

Twinmotion 原件和对应材质通过 UE 资产引用关系迁入本机 Authoring 工程。现有 C++ 车辆控制两条前轴的内外轮转角、八个轮组和原方向盘。纵向接地以前轴和后双轴中点计算，车身碰撞按 8.557 × 2.539 米校准。空载和满载预览使用相同的驾驶参数。连续举斗、卸料、整备质量变化和站点放行属于后续机械作业。

驾驶室使用 Twinmotion 的车壳、挡风玻璃、座椅和方向盘。眼点按左座网格拟合，默认俯视角 10.5°，水平视场 104°。模拟指针表安装在方向盘后方可见的仪表台上，数字读数显示车速、挡位和限速。右侧终端装在原中控饰板上，显示当前场景及行车状态。表圈、出风口、拨轮和按键按安装空间布置，饰板按不同的粗糙度和金属感配置。文字和屏面使用背光，低强度补光限定在驾驶室相关部件。左右主镜使用原镜片位置和实时画面。

驾驶位实拍参考用于核对挡风玻璃、方向盘、仪表和右中控的布局，内室全景参考用于核对饰板、出风口与控制件的层次。俯视盲区图按正前、侧前及镜面覆盖关系使用。验收在直道路段拍正视和低头读表，发卡弯拍前视与左右转头，分别观察路缘、仪表、终端和两主镜。 [平头工程车的驾驶视野设计](https://www.scania.com/group/en/home/newsroom/news/2017/safety-with-scanias-xt-construction-truck.html)

重建命令为 `tools/tianmen_ue5/prepare_graybox.ps1 -CompileJobs 1 -RequireTwinTruck`。本机正式入口仍为 `F:/RoverUE5/TianmenGraybox/Start-Tianmen-Graybox.cmd`，默认 1920 × 1080、满载预览。命令尾加 `empty` 打开空载。按 `6` 选择发卡弯，`F` 进入驾驶室，点按两次 `Shift` 选择 14 km/h 限速，再用 `W` 起步。左右移动鼠标看镜，`C` 回到正视。

2026 年 12 月 12 日，UE 5.8.4 Win64 Development 包的满载和空载通过检查。自动按姿态扫掠约 43.5 米发卡弯和 41.9 米会车湾，通过轻重护栏接触、无栏下降约 93.1 厘米和实际坡面接触。全图 311 个路面探针通过，最大高程误差约 3.1 厘米。驾驶手感、长途连续驾驶和装卸操作按各自实驾轮验收。

在 RTX 4060 Laptop 上完成 DX11、DX12／SM6、Lumen、Lumen 加虚拟阴影贴图的同场对照。在本机正式包中验证默认进入 DX12／SM6，并以 1920 × 1080 复拍直路和发卡弯的驾驶位、仪表细节、双主镜、车外和站场。七个固定镜位的帧时间 P95 为 11.1–13.4 毫秒，显卡总占用峰值约 4.42 GiB。远景地形的 Nanite 单件试验保留 1,208 个回退三角面，复跑 311 个道路探针。正式车模及碰撞网格使用常规网格。日志位于 `F:/RoverUE5/TianmenGraybox/Logs`，图像和实测数据位于本机 `Preflight/RenderQuality`。

<a id="ue5-twin-cab-layout"></a>

#### Twinmotion 驾驶室布局样板

本机试验包入口为 `F:/RoverUE5/TianmenGraybox/Preflight/CabLayout/Start-Tianmen-Graybox.cmd`。当前默认显示 Twin 原车内饰，沿用原网格、材质和驾驶逻辑。Windows 在游戏窗口处于前台时，于 `A/D` 输入边沿同步实际右键状态。保舵期间也核对是否已松手，以覆盖首次聚焦时缺少按下或释放事件的路径。下面的布局数据对应此前的对照样板，通过原生试验程序的 `-TianmenCabLayoutPreview` 参数复现。

对照样板按实拍校准左座眼点、玻璃内缘和方向盘上下的视野。试装眼点为车辆局部 `(310, -61, 58)` 厘米，水平视场为 96°。保留原车外廓和镜壳，修整前四分之一窗的内缘。双圆表显示车速和带符号的方向盘总转角，中央屏绑定行车状态，右侧屏显示站点及当前状态。左右各有主镜和广角镜，车内右上方的圆镜看右前近地面。右主镜可见范围仍受原窗分隔条与镜壳约束。

从源码仓库使用 `tools/tianmen_ue5/prepare_graybox.ps1 -OutputRoot F:/RoverUE5/TianmenGraybox/Preflight/CabLayout -RequireTwinTruck -CompileJobs 2` 重建。隔离的 `Authoring/Content` 需要原车 `Tianmen/VehicleComparison/TwinTruck`、`LibraryCloud` 和 `Twinmotion` 三处素材及引用。四个对照镜位和帧时间保存在试验目录的 `Review`，打包日志保存在 `Logs`。

2026 年 12 月 12 日，使用 UE 5.8.4 Win64 Development 复现盘面反向并修正局部旋转符号。原车网格沿转向柱轴向投影，盘面全行程对新仪表最近部件约有 1.77 厘米净空。打包检查验证 18 km/h 读数、−540°、+540° 和回正 0°。实际 DX12／SM6 另查五路镜面各有独立画面目标。8 项路线导出测试和两组独立 C++ 驾驶及接触测试通过。

本机 RTX 4060 Laptop 在 1920 × 1080、DX12／SM6、Lumen 和虚拟阴影贴图下复拍四个镜位。帧时间 P95 为 12.88–14.37 毫秒，显卡总占用峰值为 4,602 MiB。正视和低头截图可读双表及右侧终端。转头截图可观察两侧上下镜和右前圆镜。车内光照、内饰面层和人工实驾仍待验收。

当前验收按 `6` 到发卡弯，`F` 进入驾驶室。先按住鼠标右键，再点按 `A/D`。松开 `A/D` 后观察盘面保持，最后松开右键观察渐进回正。

#### 原车镜面与操作台结构对照

驾驶室试验包沿用相同启动入口。Twin 原车的四块镜片沿原镜框的网格轮廓安装，左、右各配置上方主镜和下方广角镜。移除试装圆镜。主镜用于观察侧后方，广角镜扩大车侧与近处路面视野。以驾驶眼点、反射方向和等效凸面曲率计算镜面采样，每块镜片使用独立的场景捕捉。近处视差采用单捕捉点近似，原窗分隔条仍会遮住部分镜面。镜面用途及覆盖参考间接视野规范。 [GB 15084—2022](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=6578AB2E41D80E9AB75A7D151EC3E6C4) · [UNECE R46](https://unece.org/DAM/trans/main/wp29/wp29regs/2015/R046r3e..pdf#page=30)

`Preflight/CabLayout/DashboardReview` 内有两份独立的 GLB 结构模型。Twin 原车上方的连续斜面对应实拍中横跨驾驶位和副驾驶位的大台面。实拍结构的中央面板处于上台面下方，在俯视方向独立偏向左侧驾驶员，侧剖中的面板俯仰另行表示。两只机械表计划嵌入方向盘后方的仪表区，通过方向盘上方空隙读取车速和带正负的方向盘转角。任务和队友用一块嵌入式显示屏，整张路线用另一块显示屏，以二维画面呈现道路和地形起伏。两块屏幕的安装位置待台体结构确认后确定。

本机 UE 5.8.4 Win64 Development 包通过无渲染和 DX12／SM6 的 `-TianmenGrayboxSmoke -TianmenRequireTwinTruck` 检查。发卡弯在 1920 × 1080 下复拍左右转头镜位，确认车身分别出现在两侧镜面的靠车一边。两张截图和帧时间记录在 `MirrorReview/Final-MirrorLeft` 及 `Final-MirrorRight`。双侧固定镜位 P95 分别为 9.88、10.20 毫秒，行驶中的人工验收待完成。8 项路线导出回归通过。

操作台独立审阅关位于 `CabLayout` 工程的 `/Game/Tianmen/CabLayoutReview/Lvl_TwinDashboardLayout`，双击同目录下的 `Open-Twin-Dashboard-Editor.cmd` 打开。可在大纲的「可编辑工作区」移动大台面、双表安装面、独立中控、副驾饰面、两只机械表和两块屏幕。移动仪表区会带动双表，移动中控会带动两屏。两类子件均可单独调整。关卡放置原车方向盘及驾驶眼点、全览和俯视三个镜位。保存并重开 UE 5.8.4 后验证 8 个网格仍可单独选取。移动任务屏 2 厘米时地图屏的位置保持原值，测试结束已恢复。

后视镜竖条遮挡按当前驾驶眼点向原镜片做几何采样。绕镜片中心俯仰 12° 对四面的可见范围均无改善。平移整组镜罩比改变镜片俯仰有效，左右所需方向不同。左侧样本向后约 6 厘米、向车外约 9 厘米，右侧样本向车内约 6 至 9 厘米。当轮审阅包使用原镜组位置，平移方案随后接入试驾包。

操作台按窄平板、驾驶侧宽斜板和中间竖板分件。窄平板靠挡风玻璃，左右不同深度沿曲线过渡。宽斜板保留仪器安装平面，只在朝向驾驶员的上缘做浅拱。中竖板位于中控后方。按驾驶员提交的编辑器位姿接入并保存，大台面、仪表座和中控等已有部件继续使用调整后的变换。两块右侧屏保持原尺寸的 70%，各自向中控中心回收约 3.4 厘米。左、右后视镜的支臂分别按实际可见范围布置。

后续审阅版在同一关卡把窄平板、宽斜板和竖板都延伸到左右两端。左侧平板深约 9.4 厘米，沿仪表上方浅拱，右侧平板深约 17.5 厘米且趋平。三层各为独立网格，接缝共用轮廓和法线，截面转角与向副驾扩宽的曲线平滑过渡。任务与队友屏约 14.7 × 10.0 厘米，全图屏约 15.4 × 10.5 厘米，分别跟随所在位置的斜板朝向。UE 5.8.4 重开保存后的关卡，确认三层资产及双屏挂接有效，并复拍全览、驾驶眼点和俯视。旧的仪表座、中控和副驾块保存在审阅关中，显示由新台体接替。

描边修订沿连续薄上盖、三段斜面和分区下饰板细化。左侧双表与朝左驾偏转的中控各用圆角矩形凹位，副驾一侧逐渐向上收，方向盘下方留脚部空间。中控嵌入屏扩大至约 43 × 16.2 厘米。上盖的局部路线导航为约 16.6 × 9.2 厘米的横屏，长边由两个铰轴固定在嵌入底座上。审阅关用相对俯仰 −8° 和 −90° 检查展开与收平。UE 5.8.4 重开关卡核对挂接关系并实拍两种姿态。导航路线和任务行仍用审阅占位数据。

后续审阅将任务屏外框扩至 48 × 19.2 厘米，保留五条任务示例的空间，并在凹槽内下移约 5 毫米以露出上沿。导航及其底座向驾驶员侧移动 12 厘米，水平转向驾驶员 18°，展开姿态相对底座俯仰 −16°。底座仍嵌在上盖，收平姿态仍为 −90°。UE 5.8.4 重开同一审阅关后验证两屏挂接，分别拍摄驾驶眼点及导航收放姿态。

导航屏进一步放大至 20.8 × 11.48 厘米，按同一铰轴和展开角度调整上盖凹位与底座。任务屏沿车辆竖轴从 9° 转至约 18.4°，带动凹框及斜板曲面一起调整。以两块屏幕长边在车辆水平面上的投影为准对齐，并保留各自的侧面倾角。验收用原驾驶眼点和垂直俯视图核对显示面积及水平朝向，并抽查导航收放路径中的台面净空。

按 Twin 原车挡风玻璃、窗框、左右门及地板网格完成接缝试装。上盖前缘以下沉过渡面和独立密封饰条连接玻璃下沿，下饰板向前回收后落到原车脚窝地板，两端分别沿门框留出接缝。任务屏斜板的修形限定在左上角、上缘中间和下缘中间。导航沿自身长边移动约 4.6 厘米，在车辆水平面的投影中对准任务屏上方长边中点。UE 5.8.4 重开原审阅关校验平行、居中和挂接，并复拍驾驶视角、俯视和接缝。导航与任务表仍以审阅示例展示。

任务屏标出的三处沿同一个圆角矩形截面修整，用连续的曲率接回相邻斜面。斜板与上盖、下饰板的共同边线保留原坐标。对任务屏外框取 2,507 个采样点，最小正面间隙为 0.56 厘米。

后续保留已确认的内圈，在外侧三个标记段对上下接缝共用曲线和法线。导航左侧固定脚沿上台面接缝延伸约 2.7 厘米，后缘随该段接缝走向，保留屏幕的铰轴和原挂接。挡风玻璃下沿饰条中段采用平顺拟合，两端顺原窗框收口。下饰板靠地板的落脚线在同一前后位置与高度收齐。

最新审阅件重新建立平上板、宽斜板和下饰板的几何。主体的平面轮廓以两条直线和中控转角的 11 厘米半径圆弧相切连接，三层衔接共用几何边和法线。母体成形后用 Twin 挡风玻璃、门框和地板的三角网格定边。挡风玻璃接缝由独立饰条吸收原车的小幅曲率，接触边逐点采样约留 2–6 毫米净空。两侧按原车门框收回，在命中点抽检约留 4 毫米，下饰板在原车地板上方留 2.4 毫米。任务屏保留原位置。双表随左侧斜板排布，导航底座调整落脚高度并留出玻璃净空，长边在水平投影中仍与任务屏平行居中。

UE 5.8.4 在原入口重开 `Lvl_TwinDashboardLayout`，核对三块板和显示件挂接，并复拍全览、驾驶视角、俯视及任务框近景。板件、双表和屏幕在审阅关大纲中仍可单独编辑。驾驶眼点下方向盘轮辐仍遮挡部分表盘下缘，屏幕内容继续使用布局审阅数据。

按负责人俯视草图校正三层主体。临风挡的主体前缘贯穿板厚保持一条直线，后缘从左往右为左窄直段、中间斜段、右宽直段，转折处以 5 厘米半径小圆角衔接。以厘米计，三个横向区段长约 75.4、58.0、63.5，左右主体前后深度约 20.5 和 39.8。两端按原门框的实测净空收口，独立风挡饰条接回原玻璃。任务屏中心和导航长边对齐关系保留，屏幕倾角随新斜面调整，双表沿新的左侧安装面定位。用网格等比例投影和 UE 正交俯视图对照轮廓，再用驾驶员视角检查安装。

任务屏和导航屏的外框及玻璃四角采用圆弧，外框半径分别为 2.8 和约 1.7 厘米。两块屏幕沿用确认后的尺寸和安装位姿，UE 5.8.4 重开原审阅关后核对挂接并拍摄两张近景。

#### Twin 操作台与实时双屏

新版操作台使用 Twin 原车 Cab04 的黑色塑料颜色、法线和粗糙度贴图。贴图从原车操作台实际使用的区域裁取并做无缝平铺，五块饰板使用同一物理纹理尺度。驾驶室视角用新版操作台替换原台面网格，外部视角使用完整的 Twin 车身。两块屏幕独立挂载外框和圆角玻璃，玻璃用可调反光与亮度的材质显示运行时画面。

双屏由原生 Canvas 绘制到各自的渲染目标。下方屏幕读取本车速度、限速、挡位和试驾状态。任务、货物和队友字段在对应玩法接入后绑定。上方屏幕从包内的道路及站点数据绘制以车头为上方的局部地图，路段颜色反映高程，本车位置和朝向实时更新。任务状态变化时重绘任务屏，导航根据车辆位移和转角按受控频率重绘。驾驶室内按 `N` 翻折或展开导航。

使用既有试驾入口 `F:/RoverUE5/TianmenGraybox/Preflight/CabLayout/Start-Tianmen-Graybox.cmd`。重建时在原有打包命令附加 `-DashboardInput F:/RoverUE5/TianmenGraybox/Preflight/CabLayout/DashboardReview`。模型和原车纹理留在本地输入目录。首次导入中文字体时按[素材清单](ue5-assets.md)为编辑器指定输入目录，执行 `tools/tianmen_ue5/editor/import_dashboard_font.py`，字体随包保留 OFL 许可文本。

UE 5.8.4 Win64 Development 包通过道路坐标转换和导航方向两项自动化测试，并在无界面冒烟检查中加载 4,990 个道路点和 4 个站点。检查覆盖导航翻折及复位、驾驶室与外观网格切换、四面镜和发卡弯车身扫掠。用 DX12 离屏复拍发卡弯、站点日照、模拟遮阴和模拟夜间，实拍与帧时间记录在 `CabLayout/Review/RuntimeDashboard/Final`。驾驶员移动中的操作与可读性由试驾验收。

更新后的试驾包把车速和转向的指针与各自刻线统一到同一旋转计算。车速表在静止时指向 0，转向表以驾驶员视角显示左转负角、右转正角，回中显示 `0°`。左后视镜总成后移 6 厘米、外移 9 厘米，右侧内移 7.5 厘米。镜壳、镜片与反射采样点一起移动，支臂调整到车门原固定点。原驾驶眼点的几何采样中，左宽镜、右主镜的可见面积分别增加约 46 和 12 个百分点，右宽镜减少约 3 个百分点。

任务屏与导航屏的渲染目标分别为 1536 × 582 和 1280 × 657。中文字体按目标像素直接绘制，主要信息提高字号和对比度，屏幕玻璃降低反光。UE 5.8.4 的 `Tianmen.Cab` 自动化运行通过 3 项。打包冒烟检查核对速度表 0／24／48、转向表左／中／右和新镜组资产加载。DX12 以 1920 × 1080 离屏渲染发卡弯、左右镜位和模拟夜间，图像与帧时间在 `CabLayout/Review/CabClarity`。

后续实际试驾发现任务屏可能停在 13.8 左右。旧版按整数车速决定是否重绘，屏幕显示一位小数。新版按实际显示精度刷新。仪表保留原量程和主刻线，增加每 2 km/h 的细刻线和独立的一位小数车速。导航显示约 180 米宽的车头朝上局部图，加粗当前路段与本车箭头，淡化邻近道路，放大最近可见站名。

驾驶眼点前移 6 厘米、向车内移 3 厘米、下调 4 厘米。用原车壳、方向盘和屏幕安装数据校核视线。四面 Twin 后视镜在读取图像后将颜色向等亮度灰色混合 45%，原车镜框、镜位与投影分辨率沿用。

UE 5.8.4 Win64 Development 用 NullRHI 和 DX12 离屏运行 `-TianmenGrayboxSmoke -TianmenRequireTwinTruck -TianmenRequireDashboard -TianmenRequireAdjustedMirrors`。山脚铺装路段固定步长满油门分别在 2.517 秒和 8.608 秒达到 14.0 与 48.0 km/h。渲染检查中机械表的数字和任务屏都与实速一致。`Automation RunTests Tianmen.Cab` 4 项通过，路线几何 8 项 Python 回归通过。前窗正视、发卡弯和左右镜位以 1920 × 1080 离屏复拍，正前方中央的前窗上缘多露出约 54 像素。图像保存于 `CabLayout/Review/DriveFeedback`。

<a id="ue5-camera-views"></a>

#### 第三人称、全景与前窗视野

`F` 切换追车和驾驶室。第三人称按住左键绕车，上下拖动调整高度，`C` 回到正后方。`V` 从任一驾驶视角打开全景，再按一次返回原视角。全景默认俯视完整盘山道路、站场和河谷，左键平移、右键旋转并调俯角、滚轮缩放，`C` 恢复初始构图。全景的右键只操纵镜头，驾驶视角的右键继续保舵。

上一轮按原车网格做射线测量后，试验性提高了第一人称专用网格的风挡上方饰板。后续对外视模型做截面比对，确认这块黑色饰板位于风挡外侧，试验改动造成了内外轮廓不一致。

全景取景按路面和河道网格的 30 个支撑点计算，包含站场。UE 5.8.4 Win64 Development 冒烟检查从原有键绑定复现 `F` 缺失，再通过 `-TianmenGrayboxSmoke` 验证绕车、全景平移和旋转、滚轮缩放、构图复位、返回驾驶室，以及退出全景后右键保舵恢复。验收使用 `Automation RunTests Tianmen` 和 `python -X utf8 -B -m unittest discover -s tests -p test_tianmen_ue_graybox.py -q`。前窗同眼点 1920 × 1080 实拍中央多露出约 62 像素。全景、追车和前窗截图放在 `CabLayout/Review/CameraViews`。

本轮恢复驾驶室和车外共用的 Twin 原车风挡上沿。两份车身的 88 组顶点属性逐项相同，驾驶室版本移除原操作台的 305 个三角面以安装新版。眼点距平路约 2.41 米，比上一轮前移 2 厘米、向车内移 2.5 厘米，默认俯仰从 −10.5° 调到 −9.75°。

新版上板先沿原下缘下旋 20°，再沿其平面裁切两道边。方向盘段为短圆弧，接任务屏段的直线切线，副驾段接中段最右端标高。上板重新衔接斜板，密封条重新贴合原车玻璃。任务屏整体只下移 1.30 厘米，导航整体下移 2.80 厘米，两表沿用原位。固定驾驶眼点做操作台网格对照，朝右前 30°、45° 分别多让出约 2.9°、3.9° 的向下视线。重建脚本为 `tools/tianmen_ue5/editor/reshape_runtime_dashboard.py`，离屏前后对照在 `CabLayout/Review/DashboardAndView`。

全景改用原始鼠标轴，左键按当前缩放换算屏幕平移。右键绕稳定中心旋转，俯角范围为 18° 至 89°。`C` 恢复全图构图，`V` 返回时保留上次全景位置。UE 5.8.4 Win64 Development 的 NullRHI 和 DX12 打包冒烟测试通过，模拟鼠标轴事件经游戏控制器验证全景平移、旋转、缩放和复位。5 项 UE 自动化、9 项路线几何回归通过。

#### 驾驶室可选细化

双屏正式接入和驾驶眼点验收后，再按实际视野选择以下内饰细节。

- 出风口、双闪键、旋钮和实体按键。按操作台现有角度和空间定制，有对应功能的按键优先。
- 仪表罩、表圈和指示灯。先核对仪表在方向盘各角度下的可读性，再确定罩沿和灯位。
- A 柱扶手、门板把手、遮阳板和雨刷底座。优先检查 Twin 原件，补件时复验前向和侧窗视野。
- 座椅缝线、门板软包和脚垫。沿用原件轮廓，按驾驶位可见程度补充织物、皮革和橡胶细纹。

#### AI 小货车候选

选用敞斗 Kei、篷布 Kei 和单排工程皮卡三款候选。优先用 **Vinish Kei Truck** 做短驳和首次会车。UE 5.8.4 导入并重开关卡后保留独立的四个车轮。静态发卡弯关用于对照大车与小货车占位，轴距 2.32 米，尺寸约 3.70 × 1.82 × 1.90 米。篷布版沿用相同车辆参数与 AI 行为。较长的工程皮卡单独测轴距、入湾和站内倒车。按候选实际车长、含镜宽、轴距和外廓扫掠调整关卡，AI 驾驶室先保留外面可见的部分。 [Vinish 微型货车](https://vinish.dev/free-3d-models/city-and-micro-cars#kei-truck) · [工程皮卡](https://vinish.dev/free-3d-models/pickups-and-suvs#work-pickup)

### 四处站场预留

当前导出已有站点里程和装卸区。三个出发站的装卸区沿路各长 28 米，中心附近连同行车道约宽 18 米，山脚总站所在主路的纵坡约为 9%。下一步在主路侧单独预留站坪，先确定坡度、进出口、装卸车位和车辆转弯扫掠范围。这些范围随关卡数据保存，建筑、堆料、设备和护栏布置都以实车通过的边界为准。进出引道与停车视距随站坪一起验收。

| 站点 | 预留场地 |
| --- | --- |
| 山脚总站 | 最大站坪。主路入口、待车区、碎石装货位和掉头区各自留出空间，避免等候车挡住主路或出站车。 |
| 山腰转运站 | 钢管装货位、载货车进出通道和靠位空间。先用一次倒入或驶入的实测选定停车朝向。 |
| 上段补给站 | 袋装水泥装货位、安全等待位置和进出主路的过渡区。按短途从接近站口到装完离位完整试跑。 |
| 山顶工程站 | A 车卸货、B 车发车等候和货车调头分别有空间，检查卸货中的 A 车与出站 B 车的车身轨迹是否冲突。 |

正式场景美化前，先通过全线驾通、四处站场进出、固定湾短途闭环和有背景车流的代表湾测试。站场面积按[统一后的车身](#ue5-integration-baseline)复测低速扫掠、镜端间隔和坡面净空后确定。

<a id="ue5-haul-operation"></a>

### 运输总目标与机械装卸方案

建议把一轮任务定义为交付本批物料并为下一批备车。A 车在出发站自动装好运单物料后上山，完成会车并在山顶卸货入库。B 车从山顶独立出发，空车下行，在对应出发站为下一批配货。两辆车各自到位即可作业，分别记录进度。A 的货物由仓库签收，B 的车辆装货完成并获发车许可，本轮即可结算。路上的会车顺序和湾位选择依据实际到达、占用和可达性。 [原型 A/B 任务](final-mountain-transport-scenario.md#tianmen-delivery-mission)

司机按站场灯号、标线和车载终端驶进指定泊位。整车到位、朝向与位置对准、停稳驻车且设备和接收端可用后，站方自动作业。车载终端显示对位提示、装卸状态、已经转移的数量和放行信号。作业期间由设备状态锁定发车，货箱和机械复位后释放车位。按散料重量或件货数量核对货箱、暂存和入库，避免同一批货重复记账。作业完成后，司机可按站方信号离开，仓库签收可以在后台完成。

| 货物 | 推荐装车 | 推荐卸货和入库 |
| --- | --- | --- |
| 长途碎石 | 料仓计量，经皮带送到伸缩落料口，落入自卸货箱。 | 液压举升货箱，倒入卸料斗暂存。给料机把碎石按一定流量送上皮带，运到库房或料仓。 [骨料接料斗实物参考](https://www.txdot.gov/content/txdotoms/us/en/manuals/mnt/scm/equipment_inspection/aggregate_spreader-i1008236/receiving_hopper-i1008346.html) |
| 短途袋装水泥 | 先将水泥袋码在托盘上，滚筒线送到装车工位，由移载机构放进平底货箱。 | 整托取出后进暂存的滚筒线，再入仓。用托盘数量表示装卸进度。 [自动托盘装车参考](https://www.joloda.com/en/systems/loadmatic/) |
| 中途成捆钢管 | 把成捆钢管放在有支承和限位的料架上，由龙门吊移载到货箱。 | 吊出整架并落在暂存架或移载小车上，再送入仓库。 [钢管装卸参考](https://www.tubasys.com/pdf/descargas/guia-en.pdf) |

灰盒先共用货车底盘尺寸，按路线分别占位自卸斗和平底货箱。碎石装卸用料面变化和局部物料流动表现，作业进度以计量状态为准。件货进度按托盘或料架逐件更新。

### 道路、车身与站场试排

- 保持约 7.61 米常规路宽，按 Twin 参数复测发卡弯、两车低速通过和站口转入。用包含前后悬和后视镜的车辆扫掠检查护栏净空，记录需要局部调整的曲线与路缘，留待道路定型阶段复核。 [车体扫掠方法](https://austroads.gov.au/publications/road-design/ap-g34)
- 现有约 18 米为含主路的横断面。旧占位货车按当时满舵参数估算，外侧车头回转直径约 22 米。需要一把掉头的区域可先按 24–26 米无障碍空间试排，再按 Twin 整车轨迹和坡度定稿。总站优先验证排队、装车与掉头互不挡路，小站可优先验证单向进出。
- 山顶预留自卸接料泊位、托盘与钢管的移载工位、暂存区和独立的入仓路径。车辆用站坪尺寸和净空与设备同时试排。举升货箱需留上方与车尾空间，件货工位需留整托或整架的移动范围。B 的发车和通行路线要避开 A 的作业区。

美化前优先用碎石验证机械闭环，覆盖车辆对位、进出坡道、空满载差异、自动移载、复位放行和入库计量。两种件货先在灰盒标出设备和货物流线，沿用同一套车辆、泊位及批次状态。驾驶关先验证装有代表性较重载荷的爬坡和制动，再验证固定会车、背景 AI 和候选湾切换。结果页记录实收货物、等待时间与事故，行驶期间的信息由仪表和车载终端提供。
