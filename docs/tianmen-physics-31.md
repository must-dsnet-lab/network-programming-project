# 天门山 3.1 车辆物理评估

2026-12-16，分支 `codex/tianmen-ue5-graybox`，`b781d3a` 加当日工作区。Windows、Python 3.12.10、UE 5.9.0 Win64 Development、MSVC 14.50.35741、Windows SDK 10.0.26100.0，RTX 4060 Laptop 8 GB。正式试驾包 SHA-256 为 `71F0192306C22F55145D90BE6A47543A5DA36220DB1E6C29619CD25B10C816C5`。本轮增加离线诊断和开发版自动化，保留正式程序、存档与操控参数。

**建议先保留现有运输模型。** 无墙判撞来自边界规则，空中结算来自下落截断。两处都能在现有模型中单独修正。稳定运行时的 Python 耗时远低于当前渲染耗时。若后续需要悬架、轮胎和翻滚实感，再用带轮整车原型评估 Chaos。详见[下一轮建议](#decision)。

## 三条路径各自验证了什么

| 路径 | 实际职责与验证边界 |
| --- | --- |
| 正式运输 | [共享仿真](../src/rover/core/mountain_traffic.py)计算两车运动、接触、耐久与结算。单人 UE [主机循环](../src/rover/desktop/tianmen_ue_process.py)以 60 Hz 推进，[UE 车身](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenGrayboxDelivery.cpp)按快照设置位置与姿态。联机沿用房主裁决。 |
| 自研 C++ | [自由试驾](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenDriveModel.h)有独立运动计算，[接地模块](../tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenGrayboxContact.cpp)另做车轴支撑、扫掠、离路重力和坡面运动。正式运输没有走这套接地流程。 |
| Chaos | 引擎具备刚体模拟。当前工程未接入 Chaos Vehicles 的整车、轮胎和悬架配置。[隔离测试](../tools/tianmen_ue5/Source/TianmenGraybox/Private/Tests/TianmenChaosProbeTests.cpp)采用 23 吨无轮箱体，只验证刚体接触能力。 |

## 03　哪些位置真的会挡车

[路缘检查器](../tests/check_tianmen_road_contacts.py)以三条路线共用的 4,990 个横断面为基准，用导出 GLB 的真实边线独立复核车身矩形。全长 5,980.41 米，取 5,976 处里程，合计 65,871 个姿态，覆盖发卡弯、叠层、站口、会车湾、桥位和护栏缺口。距切线 0.1 毫米以内的 4 例另按原坐标复核，3 例接触、1 例通行。

- 沿中心线以及中心偏航 ±8° 共 17,928 个姿态全部通行。正向中心线最小余量 1.834 米，位于 857 米处。采样中未复现车身完全在铺面内却被阻挡，仍保留路内偶发受阻的实驾复验。
- 共 29,221 个姿态无接触，27,132 个触及护栏或矮墙，9,471 个越过无矮墙的上山左缘仍判撞，47 个车角悬出右侧缺口可通行。刻意增加了贴边工况，这些数量不能当作发生概率。
- [打包关卡检查器](../tools/tianmen_ue5/Source/TianmenGraybox/Private/Tests/TianmenRoadEdgeProbeTests.cpp)在实际关卡两侧每段中点各量一次，向内 25 厘米检查铺面，再于路面上方 40 厘米横扫内外各 40 厘米，检测静态碰撞。两侧分别 4,989/4,989 处有路面支撑。上山左侧测到 2,671.87 米矮墙，另约 3,308.54 米未测到竖向阻挡，与 GLB 对照吻合。上山右侧测到 5,960.41 米护栏，缺口 20 米。
- [铺面裁决](../src/rover/core/mountain_road.py)对左侧全线按 `rock_wall` 处理。无矮墙部分含 3,252.55 米路肩及 55.99 米裸边。**这些路段不能直接全部放开**，仍要分清可承重路肩、上升山体、向下陡坡和架空路缘。

下表摘自 16 次动态测试。A 车满载，路中起步 5 m/s，全油门、无转向无制动，步长 0.02 秒，左偏为正。共 8 次无墙左缘判撞、5 次可见障碍接触、1 次驶出缺口、2 次在观察期内无接触。里程指沿路线的距离，接触点和车身中心有前后差。

| 起点与初始偏角 | 首次事件 | 实装关卡复核 |
| --- | --- | --- |
| 5,175 米，左偏 30° | 2.22 秒后触及 5,187.04 米裸边，耐久降至 94.87% | 该段左缘未测到墙 |
| 5,230 米，左偏 20° | 0.62 秒后触及 5,236.27 米路肩，耐久降至 97.59% | 该段左缘未测到墙 |
| 5,348 米，沿切线直行 | 车心 5,352.37 米，车角已触及 5,355.18 米护栏 | 导出模型存在护栏，注意弯中车头扫掠 |
| 5,380 米，右偏 20° | 5,386.81 米触及右侧护栏 | 该段测到护栏 |
| 5,405 米，右偏 25° | 车心越过右侧缺口后进入坠落 | 缺口覆盖 5,400–5,420 米 |
| 5,500 米，左偏 20° | 5,509.27 米触及左侧矮墙 | 该段测到矮墙 |

## 06　为什么会在坡上停住

[坠落实验](../tests/check_tianmen_fall.py)从路内驶出。A 车在 5,406 米从右侧车道向右偏 20°，B 车在 5,415 米从中心向行驶方向左偏 25°。2 个方向 × 3 档速度 × 50、60、120 Hz 共 18 例。所有案例均在仿真标记落地的同一步结束，再输入 1 秒结果不变。下表只列正式单人运输的 60 Hz。计时从车心越界进入坠落到首次落地标志。高度用车身中心下方的仿真参考点，未测四轮接地。

| 起始速度 | A 下落时间与落差 | B 下落时间与落差 | 结算时参考点高于仿真地面 A / B |
| --- | --- | --- | --- |
| 6 km/h | 1.87 秒，17.01 米 | 1.83 秒，16.22 米 | 0 / 0 米 |
| 14 km/h | 2.02 秒，19.80 米 | 2.08 秒，21.28 米 | 0 / 0 米 |
| 24 km/h | 2.22 秒，24.00 米 | 2.22 秒，24.00 米 | **1.36 / 4.86 米** |

另用实际 Win64 客户端离屏跑 14 km/h 两个方向，只替换起始姿态和驾驶输入。主机分别发出 62 和 71 个不同高度，末帧位置与离线仿真一致，两个客户端各自确认 `fall`。计数来自主机发包，不能推定每个中间高度都显示了一帧。24 km/h 案例再用导出 GLB 地形三角面独立复算，结算点仍高于地面 1.33 / 4.80 米。

[现有逻辑](../src/rover/core/mountain_impacts.py)等车心越过缺口才脱离，保留水平速度，按重力积分。俯仰以每秒 28° 改变，限幅 ±55°，航向不变，UE 运输姿态的侧倾固定为 0。地面取地形高度与起点下方 24 米两者中较高者，达到即停、结算。它会把保护上限当成落地面，也缺少落地后的滑动和翻滚。原始地形双线性采样和导出地形三角面也有小幅差异。

独立 C++ 试驾包通过护栏轻重撞、缺口失去前轴支撑、下落超过 90 厘米和坡面接触检查。护栏反馈强度 0.48 / 0.80，临崖检查在下降 93.1 厘米时达到通过条件，不能由此推断最终落差。Chaos 的无轮箱体在 50 厘米外的墙前最大前进 49.994 厘米，临崖 3 秒内最大下降 23.80 米、最大倾角约 180°。这能证明在受控场景里可以计算翻转，尚不能推断车辆手感、轮胎接地、联网一致性或整车帧时间。

## 02　转向、加速和制动

[Python 对照](../tests/check_tianmen_cpp_physics.py)与 [C++ 基准](../tools/tianmen_ue5/Source/TianmenGraybox/Private/Tests/TianmenPhysicsBaselineTests.cpp)都采用 Twin 车长 8.557 米、宽 2.539 米、轴距 4.831 米，固定 120 Hz。油门试验从静止开始，限速 48 km/h。滑行、制动及满舵滑行从 14 km/h 起步。这里比较运动核心，正式入口另有输入和碰撞流程。

| 平路工况 | Python 空载 15 吨 | Python 满载 23 吨 | C++ 自由试驾核心 |
| --- | ---: | ---: | ---: |
| 按油门 5 秒后的时速 | 48.00 | 37.53 | 27.90 |
| 松油 3 秒后的时速 | 11.41 | 11.41 | 11.41 |
| 刹停距离 | 1.969 米 | 1.969 米 | 1.969 米 |
| 刹停用时 | 1.017 秒 | 1.017 秒 | 1.017 秒 |
| 满舵后轴转弯半径 | 7.40 米 | 7.40 米 | 7.40 米 |

- 滑行、制动、转向和步长等 9 个量在对照容差内一致。UE 键盘满舵松手回正，按 30、60、120 Hz 分别测得 1.233、1.250、1.250 秒。实际试驾包的发卡弯 43.5 米和会车湾 41.9 米车身扫掠均通过。
- Python 满载在 +8% / −8% 坡道按油门 5 秒达到 24.63 / 48.00 km/h，松油 3 秒后为 2.93 / 19.88 km/h。空载满载刹停距离相同，静止松油保持不动。后续可单独讨论载重制动与防溜车。C++ 运动核心没有对应载重、坡度输入，直接替换会改变起步和坡道表现。
- Chaos 无轮箱体在 14 km/h 出发，上坡、平路、下坡最大滑移约 0.98、1.09、1.24 米。这反映箱体接触摩擦，不能与有轮车辆滑行距离排名。

## 性能　首步与持续帧率分开看

1. **完整短途仿真。** A 车自动驾驶、B 车 AI，普通难度、60 Hz，直接计时 `TianmenUESession.advance`。14,426 步、240.43 秒仿真时间，双车完成、零碰撞、耐久 100%。中位 0.149 毫秒，P95 为 0.197 毫秒，P99 为 0.236 毫秒。仅首步超过 16.67 毫秒。A 车在 5,348 米前后各 10 米区间 P95 为 0.166 毫秒。此测量不含渲染或网络。
2. **Win64 实时单人运输。** 正式包、短途 A 车、离屏、自动驾驶，CSV 各取起步 840 帧，剔除前 180 帧。FPS 用 1,000 除以平均帧时间。Python 单步和回包统计覆盖当次采样进程，包括启动与 CSV 写完后短暂的收尾。显存为每 0.5 秒采样的整卡占用，含桌面应用。

| 输出尺寸与采样 | 平均 FPS | 平均帧 / P95 毫秒 | UE 游戏线程 / GPU 平均毫秒 | Python 单步 / 处理回包 P95 毫秒 | 显存开始 / 峰值 MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2560 × 1600，Frame2 | 31.24 | 32.01 / 52.59 | 2.49 / 26.52 | 0.47 / 1.20 | 1,660 / 5,219 |
| 2560 × 1600，Frame3 | 31.68 | 31.56 / 51.32 | 2.49 / 26.38 | 0.48 / 1.20 | 1,416 / 4,894 |
| 1280 × 800，Frame4 对照 | 55.93 | 17.88 / 49.81 | 2.26 / 9.50 | 0.51 / 1.20 | 1,417 / 3,824 |

各线程与主机工作有重叠，不能将耗时直接相加。GPU 耗时已超过 60 FPS 的 16.67 毫秒预算。降低分辨率后平均帧率提高，但 P95 仍偏高。短采样未达到此前的 6.5 GiB 显存预警线，不能据此判断连续多局或美化后仍有足够余量。

3. **首次计算。** 首步会生成 4,990 个道路断面及边界缓存。另两次同分辨率进程带垃圾回收跟踪。Frame5 首步 36.56 毫秒，第 128 步 4.09 毫秒内含第 2 代回收 3.89 毫秒。Frame6 仅在试验进程将缓存构建与一次回收移到加载期，分别花费 25.27 和 3.28 毫秒，首步降到 0.42 毫秒。两次平均帧率 30.95 / 31.45。另做 3 对独立进程只提前生成缓存，均能将首步从 24–27 毫秒降至约 0.3 毫秒，300 步后 A 车里程一致。建议优先预计算，保留正常垃圾回收机制。
4. **固定镜位渲染。** 使用现有 DashboardDrive 36 km/h 诊断，输出 PNG 确认 2560 × 1600。每个预设各一次，帧时间中位 / P95 如下。该诊断与上表的运输采样用途不同。暂不调整用户画质、镜面和车内屏幕。

| 预设 | 帧数 | 中位 / P95 毫秒 | 整卡峰值 MiB |
| --- | ---: | ---: | ---: |
| 原生 | 167 | 28.80 / 36.40 | 5,168 |
| 冻结后视镜更新 | 161 | 29.63 / 39.21 | 5,129 |
| 冻结车内屏幕更新 | 182 | 27.65 / 29.09 | 4,948 |
| TSR，内部渲染比例 75% | 248 | 18.78 / 28.08 | 4,601 |

四次均未检出 VSM 队列溢出。冻结后视镜未显示提速，冻结屏幕的 P95 改善需要多次复测。TSR 对帧时间影响明显，仍须检查导航小字、方向盘和远处标线清晰度。

<a id="decision"></a>
## 下一轮建议

| 方案 | 现阶段判断 | 何时重新考虑 |
| --- | --- | --- |
| 保留共享 Python | 优先。先把可驶铺面、可承重路肩、墙体、护栏和临空断面分开。以支撑和地形接触判落地，独立保留越界超时保护。预先生成边界数据。 | 改后以同样路段和路面数据复跑，检查接触连续性、结算唯一性与不同帧率下的误差。 |
| 自研 C++ | 可复用车轴支撑与扫掠思路。现有运动核心不能直接保留满载和坡道手感。 | 若场景复杂后频繁超出仿真预算，先测最慢环节。确需迁移时做跨平台共享内核，验证旧输入回放和房主切换。 |
| Chaos Vehicles | 保留隔离样车方案。现有试验只支持刚体可接触和翻转这一结论。 | 当真实悬架、轮胎、重心动态成为目标时，先在同一 5,348 米发卡弯、±8% 坡道和 5,400 米缺口用整车对照。若仅做视觉反馈，仍由房主决定轨迹、伤害和结算。 |

一次运输只允许一个物理裁决方。后续若加入侧倾、落地阶段和角速度，需同步考虑快照、平板房主、重连、回放与旧客户端兼容。四站、会车湾、山体未定型前优先修规则，不提前把每种未来资产的接触效果写死。人工复验见 [02、03、06 和跨端清单](tianmen-ue5-acceptance.md#drive-31)。

## 复跑与证据

本机证据根目录为 `D:/RoverUE5/Checks/Stage17/Evidence/Stage31/`，只在本地保存。实际编译使用已同步源码的独立工程，先用 [UE5 工作流程](mountain-engine-migration.md#ue5-development-workflow)准备相同的 5.9 开发版包。原包用于正式入口验证。三项新增自动化使用单独编译的测试可执行文件，在相同关卡和打包内容下运行。

以下命令从仓库根目录运行。在已激活 Python 3.12 虚拟环境的 PowerShell 中，将 `$out` 指向新证据目录，`$game` 指向原始 Win64 内层可执行文件，`$probe` 指向带本轮测试的临时 Win64 可执行文件。测试版需要与原包相同的内容目录，勿覆盖正常入口。

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:QT_QPA_PLATFORM = "offscreen"
python -X utf8 -B -m examples.export_tianmen_ue_graybox "$out/Contacts"
python -X utf8 -B -m tests.check_tianmen_road_contacts "$out/Contacts"
python -X utf8 -B -m tests.check_tianmen_fall "$out/Fall" --game $game
$map = "/Game/Tianmen/Maps/Lvl_TianmenGraybox"
# Windows 图形程序需等待退出，再读取日志。
& $probe $map -NullRHI -NoSound -NoSplash -NoPause -Unattended "-ExecCmds=Automation RunTests Tianmen.Physics" "-TestExit=Automation Test Queue Empty" "-ABSLOG=$out/Physics2.log" | Out-Null
Select-String -Path "$out/Physics2.log" -Pattern "Test Completed. Result="
python -X utf8 -B -m tests.check_tianmen_cpp_physics --cpp-log "$out/Physics2.log" --output "$out/ue-final.json"
& $game $map -TianmenGrayboxSmoke -TianmenRequireTwinTruck -TianmenRequireDashboard -TianmenRequireAdjustedMirrors -NullRHI -Unattended -NoSound -NoSplash -NoPause "-ABSLOG=$out/DriveSmoke.log" | Out-Null
python -X utf8 -B -m tools.tianmen_ue5.benchmark --game $game --output "$out/Render" --views DashboardDrive --presets native mirrors screens tsr
python -X utf8 -B -m unittest discover -s tests -t . -q
```

- `Contacts/contacts.json`、`Fall/falls.json`、`Fall/ue-*-14.json` 和 `Fall/terrain-check.json` 保存几何、坠落与发包证据。GLB 来自本轮重新导出。地形交叉检查使用本地 `compare_terrain.py`，将 UE 厘米转换为 Rover 米后按地形三角面插值。
- `build-ue2.log`、`Physics2.log`、`DriveSmoke.log`、`Cpp/ue-final.json` 为编译、3/3 自动化、正式包试驾自检、同输入对照。独立工程使用 `Build.bat TianmenGraybox Win64 Development -Project=<独立工程.uproject> -MaxParallelActions=2 -NoUBA -NoHotReloadFromIDE`。测试通过表示量测和约束通过，已复现的玩法缺陷仍保留。
- `Cpp/session-60.json`、`Cpp/cold-first.txt` 和 `Cpp/ab-cache.json` 对应完整仿真、独立首步分析及预计算。采样脚本为本机 `Cpp/probe_session.py` 和 `Cpp/ab-cache.py`。首步耗时统计不使用分析器计时。
- 正式包运行 `run_ue_delivery(check="realtime")`，只对本次子进程添加 `-csvCaptureFrames=840 -csvCompression=0`。本机脚本用 `python profile.py <game> <新目录>`，低分辨率对照追加 `half`。使用 `profile_gc.py` 跟踪回收，预计算对照追加 `prewarm`。首次调试时捕获到了刚创建的空 CSV，已排除 Frame1，后续等待写完并校验 840 帧。有效数据在 `Frame2` 至 `Frame6` 的 `UE.csv`、`stats.json`、`samples.json`，独立固定镜位见 `Render/summary.json`。
- `regression.log` 共 1,281 项，1,277 通过、4 跳过、0 失败。本轮未进行 VMware、平板实机联机、手动驾驶或 Chaos 整车验收。
