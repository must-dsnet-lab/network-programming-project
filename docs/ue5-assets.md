# 天门山 UE5 源码复现与素材清单

[开发路线](development-roadmap.md#tianmen-ue5-roadmap) · [运行与验收](mountain-engine-migration.md#ue5-integration-baseline) · [Git 交接规则](development-standards.md#5-gitpr-与公开范围)

**复现灰盒**需要项目源码、道路数据和开发工具。**复现本机完整驾驶室**还需原车蓝图及依赖、操作台网格和材质。**玩家试玩**使用对应版本的打包文件。三者分别记录版本、依赖和验收结果。`v0.3.3-tianmen-preview` 是迁移前的运输对照版，重建 UE5 要选择包含下列源码的版本。

<a id="ue5-clean-build"></a>

## 1. 从独立源码副本重建灰盒

在 Windows 使用 UE 5.8（本机 5.8.4）、MSVC、Windows SDK 和 Python 3.12。按照 [README](../README.md#environment-setup) 配好虚拟环境。在未复制本机资产的源码副本根目录执行。使用另一个 Python 环境时，将 `$pythonPath` 改成该环境解释器的绝对路径。

```powershell
$pythonPath = (Resolve-Path -LiteralPath '.\.venv\Scripts\python.exe').Path
$engine = 'F:\Epic Games\UE_5.8'
$out = Join-Path 'F:\RoverUE5\TianmenGraybox\Preflight' ('SourceCheck-' + [guid]::NewGuid().ToString('N'))
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
& $pythonPath -X utf8 -B -m unittest tests.test_tianmen_ue_graybox -q
if ($LASTEXITCODE -ne 0) { throw 'Route tests failed' }
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\tianmen_ue5\prepare_graybox.ps1 `
    -Python $pythonPath -EngineRoot $engine -OutputRoot $out -CompileJobs 2
if ($LASTEXITCODE -ne 0) { throw "Review $out\Logs" }
Get-Item -LiteralPath "$out\Start-Tianmen-Graybox.cmd", "$out\Build\Windows\TianmenGraybox.exe"
```

使用仓库外的空目录，避免复用已有的 `Authoring/Content`、烘焙结果或编译时本地镜片数据。省略 `-RequireTwinTruck` 与 `-DashboardInput`。构建脚本在没有本机车模的情况下排除原车镜片数据，检测到旧输出残留的镜片会中止编译。机器内存吃紧时使用 `-CompileJobs 1`。固定试驾入口和本地完整工程保持原位。保留本次 `$out` 以便继续[本机通信诊断](mountain-engine-migration.md#ue5-integration-baseline)。

| 核对点 | 从输出目录检查 |
| --- | --- |
| 路线导出 | `Import/Tianmen_FullGraybox.glb` 与同名 JSON。检查路面、地形、水系、站点、会车湾及坐标原点。 |
| 编辑器重开关卡 | `Logs/import.log` 出现 `TIANMEN_GRAYBOX_BUILD_OK`，`Authoring/Saved/TianmenGraybox/SceneValidation.json` 的 `collision_probes.failures` 为空。 |
| 打包与运行 | `Logs/compile.log`、`Logs/cook.log` 对应本轮构建。`Logs/smoke.log` 出现 `TIANMEN_GRAYBOX_SMOKE_OK`，脚本正常退出且归档包存在。 |
| 实际试驾 | 手动运行该输出目录的 `Start-Tianmen-Graybox.cmd`，确认占位车、站点、临崖和发卡弯。无渲染检查不能证明镜面清晰度、帧率或驾驶手感。 |

记录源码版本、是否含未提交改动、是否由全新克隆构建、工具版本和测试范围。源码副本的预检与发布标签的克隆复验分开登记。

<a id="ue5-isolated-upgrade"></a>

### 5.9 独立副本

**构建前检查**

UE 5.9.0 的 Win64 构建工具拒绝 MSVC 14.51。只有这个工具集时，在 Visual Studio Installer 的「修改 → 单个组件」中并行安装「适用于 x64/x86 的 MSVC 生成工具 v14.50」，选择 14.50.35723 或更高的 14.50 补丁版。保留原工具集。不同引擎补丁以该版本 `Engine/Config/Windows/Windows_SDK.json` 的首选与禁用范围及 `Logs/compile.log` 为准。

工具集目录名可能保留早期版本号。以 UnrealBuildTool 实际选中的编译器和 `cl.exe` 的产品版本为准。本机目录为 `14.50.35717`，实际选用 `14.50.35741`。游戏与编辑器目标沿用所选引擎的默认构建规则和头文件顺序。脚本支持的 5.8.4 对应 V7，5.9.0 对应 V8。两个工程都从模板读取 Enhanced Input 的玩家输入类与输入组件，避免打包后切换输入模式时找不到玩家输入。

工程描述启用了 PythonScriptPlugin、EditorScriptingUtilities、Interchange、InterchangeAssets 和 ProceduralMeshComponent。编辑器内的 [Codex 接入](https://dev.epicgames.com/documentation/unreal-engine/run-external-ai-agents-in-the-unreal-assistant-panel-in-unreal-engine) 可选。5.9 下操作台导入和关卡生成都会重新编译材质，脚本为这两步启用离屏渲染，需能运行渲染器。字体导入、烘焙和无渲染冒烟测试仍使用 NullRHI。缓存检查以日志中 Zen 的数据目录为准，应在独立输出目录的 `Cache/Zen` 内。

1.2 最初在 UE 5.8.4 上完成。下列命令记录本机升级过程。日用包已切换到 5.9.0，重新构建时将 `$next` 换成新的独立目录，避免覆盖现有包。保留原版和固定试驾入口，按 [Epic 多版本安装说明](https://dev.epicgames.com/documentation/en-us/unreal-engine/install-unreal-engine) 将 5.9 安装到另一目录。先在单独的输出目录操作。完整车模需要先复制本机的 `Authoring/Content`，不要共享可写目录或复用旧引擎缓存。两版可在同一台机器上分别复验。

```powershell
$next = 'F:\RoverUE5\TianmenGraybox\Preflight\Engine59\Twin'
$dash = 'F:\RoverUE5\TianmenGraybox\Preflight\CabLayout\DashboardReview'
$build = '.\tools\tianmen_ue5\prepare_graybox.ps1'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $build -OutputRoot $next `
    -PrepareOnly -TargetVersion 5.9 -RequireTwinTruck -DashboardInput $dash
if ($LASTEXITCODE) { throw 'Project preparation failed' }
```

`-PrepareOnly` 仅准备源码、配置与工程描述，允许安装前指定目标版本，不能证明 UE 5.9 可打开关卡或打包。正式构建读取引擎的 `Engine/Build/Build.version`。任一现有工程描述与引擎版本不一致时先停止，换用新的输出目录。源码模板和默认引擎保留在 5.8。

```powershell
$engine59 = 'F:\Epic Games\UE_5.9'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $build -OutputRoot $next `
    -EngineRoot $engine59 -RequireTwinTruck -DashboardInput $dash -Python $pythonPath -CompileJobs 3
if ($LASTEXITCODE) { throw 'Check the isolated build logs' }
$game59 = Join-Path $next 'Build\Windows\TianmenGraybox\Binaries\Win64\TianmenGraybox.exe'
& $pythonPath -B -X utf8 -m examples.check_tianmen_ue_delivery --game $game59 --output "$next\Logs\Lobby"
```

无本机素材时请改用空目录并省略两条构建命令的 `-RequireTwinTruck -DashboardInput $dash`。检查两次结算与进程回收，按[性能复验](mountain-engine-migration.md#ue5-stage-results)对照同机位 2560 × 1600 行驶、会车、双屏与镜面。另查材质、碰撞与引擎告警。保留回退包，验收完成后再切换日用入口。

2026-12-14 基于 `53c2a70` 复验。Windows PowerShell 下运行 `python -B -X utf8 -m unittest tests.test_tianmen_ue_build tests.test_tianmen_ue_graybox`，13 项通过。5.9 副本的两个描述文件和 683 个复制输入已检查，结果在 `Preflight/Engine59/Evidence`。5.8.4 用新构建脚本从空输出目录生成了不含私有镜片及车模的灰盒包，冒烟检查通过。离屏大厅两局均各结算一次、各运行 240.433 仿真秒并正常退出，结果在 `Preflight/Integration12/Evidence/PublicLobby`。两项检查分别覆盖工程准备和旧版引擎回归。

**2026-12-14 本机完整车模复验**

基于 `61f21be` 加本轮兼容性修改，在 UE 5.9.0、Windows SDK 10.0.26100.0 下构建 Win64 Development 独立包。全图重开通过 311 个路面碰撞探针。773 个包烘焙完成，零错误。两条警告涉及复用的烘焙目录清理，另一条来自原车材质函数 `MF_Roughness` 的两个空引用。保留原资产，待人工核对车漆与内饰反光。

```powershell
& $pythonPath -B -X utf8 -m unittest tests.test_tianmen_ue_build tests.test_tianmen_ue_graybox tests.test_tianmen_ue_session tests.test_tianmen_ue_process tests.test_tianmen_ue_lobby -q
if ($LASTEXITCODE) { throw 'Integration tests failed' }
& $pythonPath -B tools/tianmen_ue5/benchmark.py --game $game59 --output "$next\Logs\Native59" --presets native --views DashboardDrive DriverStraight MirrorLeft MirrorRight DashboardBay DashboardHairpin
```

36 项 Python 测试和 9 项 Tianmen 引擎自动化通过。离屏大厅连续两局各结算一次并返回大厅，每局 240.433 仿真秒。取消、子进程异常、通信中断均停稳，未生成结算。DX12 加速回放双车完成短途，均无碰撞，耐久 100%。会车时出现一次 VSM 非 Nanite 标记队列溢出，需实速复查。

在相同原生 2560 × 1600 六机位对照中，5.8.4 和 5.9.0 整卡显存采样峰值分别为 5375 和 5462 MiB。驾驶段两次帧时间 P50 / P95（毫秒）分别为 5.8.4 的 33.16 / 42.99、32.45 / 40.46 与 5.9.0 的 32.73 / 51.96、32.83 / 39.69。两版都没有达到稳定 60 FPS。记录位于本机 `Preflight/Engine59/Evidence` 的 `Native58`、`Native59`、`Repeat58`、`Repeat59`、`FinalLobby`、`Stops`、`input` 和 `render`。该次对照时尚未切换日用入口。
#### 5.9 日用包与回退

2026-12-14 以 `5af20db` 为起点，更新短途驾驶姿态和定向光阴影设置。用 UE 5.9.0 的 `Build.bat TianmenGraybox Win64 Development` 增量构建游戏模块，替换独立包内层 Win64 可执行文件，沿用既有烘焙资产。打包程序的 SHA-256 为 `CF30A3CB513DB5A0B4862259F6D5292FDD6D1E41E88D5A30C1B6FCEC50477D5E`。本轮没有重新生成关卡。运行方式和实速回归见[大厅短途](mountain-engine-migration.md#ue5-local-delivery)。

- 上面是 1.2 的构建记录。[1.5–1.7 双人运输](mountain-engine-migration.md#ue5-shared) 优先查找本机 `D:/RoverUE5/Checks/Stage17`。双窗和 UE5 联机需要支持共享驾驶位的新包。单人缺包时依次查找 [1.4.1 驾驶复验](mountain-engine-migration.md#ue5-141) 的 `D:/RoverUE5/Checks/Stage141`、[1.4 路线与难度](mountain-engine-migration.md#ue5-route-matrix) 的 `D:/RoverUE5/Checks/Stage14`、[1.3 短途双角色](mountain-engine-migration.md#ue5-role-swap) 的 `D:/RoverUE5/Checks/Stage13` 和 `Preflight/Engine59/Twin`。其中 1.3 可选 A/B，仅支持短途普通。更早的本机包只支持驾驶 A 车。指定旧包路径或使用 `Preflight/CabLayout/Start-Tianmen-Delivery.cmd` 可回退到原 5.8.4 二进制。回退仅切换 UE 包，继续共用工作区的 Python。
- 编辑器用 `Engine59/Twin/Open-Tianmen-Editor.cmd`。本机 Unreal Assistant 使用 Custom 命令，直接指向本地的 `Codex-UE.cmd`，由它给子进程提供 Node、ACP 和回环直连设置。换机器需另行配置。验证时只读查询当前关卡与选中 Actor，核对实际工具返回。对话功能、编辑器工具与打包游戏相互独立。凭据和个人偏好留在本机。
- 首次六机位测试遭遇 USB 存储中断，舍弃未完成样本。校验内层程序并比对 5 个已烘焙容器与索引后改用内置 NVMe 副本，报告和日志集中在本机 `D:/RoverUE5/Checks/20261214-Daily59/Evidence`。该目录的上一级也保留同版试驾入口，便于独立复核。

## 2. 源码与生成文件

| 范围 | 版本管理与恢复 |
| --- | --- |
| 车辆与显示 | [C++ 模块](../tools/tianmen_ue5/Source)和[Python 核心](../src/rover/core)随源码维护。模板含 `TianmenGraybox.uproject`、`Config/`、构建规则、[编辑器脚本](../tools/tianmen_ue5/editor)和[构建脚本](../tools/tianmen_ue5/prepare_graybox.ps1)。 |
| 地图 | [路线采样](../src/rover/core/tianmen_alignment.py)和[高程网格](../src/rover/core/tianmen_elevation.py)保留来源及署名信息。由[导出器](../examples/export_tianmen_ue_graybox.py)生成模型和清单，再由 [UE 编辑器脚本](../tools/tianmen_ue5/editor/build_graybox.py)建关。复现无需在线获取原始 GPX 或整幅高程瓦片。 |
| 工程与关卡 | 输出中的 `Project` 用于原生模块编译与打包，`Authoring` 用于编辑、生成和烘焙。构建会刷新描述符与配置、替换带 `TianmenGrayboxGenerated` 标签的对象。自制关卡、蓝图和手工布景保存到独立资产，保留可编辑源、依赖与经过恢复测试的备份。 |
| 暂存和发行 | 编译中间件、缓存、烘焙目录、日志、截图和性能原始数据保留在仓库外。发行包按版本单独提供，保留校验值和运行说明。账号、密钥、邀请与本机数据库不随包分发。 |

## 3. 本机完整驾驶室

原始资产与 5.8.4 回退包目录是 `F:\RoverUE5\TianmenGraybox\Preflight\CabLayout`。以下相对路径以该目录为起点。依赖记录随版本复查，涉及原车数据的文件保留在受控本机目录。公开源码与打包分发分别核对 [Twinmotion 条款](https://www.twinmotion.com/eula)及各项独立许可，分发授权待确认的素材不列入公开交付。

| 来源及用途 | 必要输入与检查 |
| --- | --- |
| Twinmotion EU Dump Truck 空载与满载 | `Authoring/Content/Tianmen/VehicleComparison/TwinTruck/BP_TwinmotionTruck_Local.uasset` 及网格、`LibraryCloud`、`Twinmotion` 下的依赖。用[迁移脚本](../tools/tianmen_ue5/editor/copy_twin_truck_assets.py)时从已有授权的来源工程读取硬引用，目标是独立工程的 `Content`。核对该次生成的 `Saved/TwinTruckAssetMigration.json` 中的 SHA-256，清单保留在本机。 |
| 操作台、屏幕及车身 | `DashboardReview` 下的 `RuntimeDashboardPanels.glb`、`RuntimeDashboardDisplays.glb` 和 `RuntimeBodyWithoutDash.glb`。调整后的镜座另需 `RuntimeBodyWithAdjustedMirrors.glb`。由[操作台导入器](../tools/tianmen_ue5/editor/build_runtime_dashboard.py)生成 `/Game/Tianmen/Cab/RuntimeDashboard`。离线重塑台面和调整镜座的脚本另依赖 NumPy 与本地原始网格。 |
| 台面塑料与屏幕 | `DashboardReview/RuntimeMaterials` 内的 `TwinDashboardPlastic_BC.png`、`TwinDashboardPlastic_N.png` 和 `TwinDashboardPlastic_R.png` 取自原车 Cab04。屏幕黑底由导入器生成。保留原纹理、裁切说明及人工确认的安装数据。 |
| 后视镜 | 源码目录 `tools/tianmen_ue5/Source/TianmenGraybox/Private` 下的 `TianmenTwinMirrorPlacement.inl` 是镜座偏移配置，和[镜座脚本](../tools/tianmen_ue5/editor/build_adjusted_twin_mirrors.py)一同维护。同目录 `TianmenTwinMirrorLensData.inl` 内含从原车提取的反射面网格，按本地资产管理。灰盒源码复验时不带该文件。 |
| 中文字体 | `DashboardReview/RuntimeMaterials/DashboardChinese.ttf` 及同目录 `DashboardChinese-OFL.txt`，许可记录为 SIL OFL 1.1。短途版用 [Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC) 500 补齐本机子集的 30 个字。[1.4 版](mountain-engine-migration.md#ue5-route-matrix) 另补 19 个字，保留旧字宽。字体文件 SHA-256 为 `a657ce48484009204ec74b34bbca3ea471b3ee00da1577acfcd1e5b5de154859`。1.4.1 从同款字重补齐 45 个汉字，保留旧字宽，共 301 个字符映射。新文件 SHA-256 为 `2e67a491c498d10ffe6dc0c3281b52edd2605ece5b38a9eb437592823cd0462d`。传入 `-DashboardInput` 且提供字体时，构建脚本通过 `-ExecutePythonScript` 运行[字体导入器](../tools/tianmen_ue5/editor/import_dashboard_font.py)，核对 `Logs/dashboard-font.log`、随包版权与许可文本、中文显示及缺字情况。未导入时可能回退到英文。 |
| 候选车与后续素材 | [Vinish、Fuso 与 Twin 选型记录](mountain-engine-migration.md#ue5-truck-comparison)。候选模型、参考视频和截图不属于灰盒构建依赖。对新素材记录作者、来源、具体许可、署名、修改、使用位置及替代方式。Fab 素材逐项核对其实际许可，参照 [Fab 标准许可](https://www.fab.com/eula)。 |

复验本机完整包时，另建独立输出目录并先备齐上述模型、材质和字体。向同一构建脚本传入 `-RequireTwinTruck` 和 `-DashboardInput`，后者指向已备齐输入的 `DashboardReview` 副本。检查 `Logs/runtime-dashboard-import.log` 的 `TIANMEN_RUNTIME_DASHBOARD_ASSETS_OK`，再查烘焙和打包日志，实拍车身、四面镜、仪表与双屏。完整包和灰盒包分别记录，不能用一份结果代替另一份。

改动车内或车外提示文字后，可先在装有 `fontTools` 的工具环境检查字库。以下命令从仓库根目录执行，把 `$font` 设为实际字体文件。仍需在打包后的任务屏、初始外景和全图检查字形与间距。

```powershell
$font = 'D:/RoverUE5/Checks/Stage141/DashboardReview/RuntimeMaterials/DashboardChinese.ttf'
@'
import sys
from pathlib import Path
from fontTools.ttLib import TTFont
src = Path("tools/tianmen_ue5/Source/TianmenGraybox/Private")
files = [src / f"Tianmen{name}.cpp" for name in ("CabDisplays", "GrayboxDashboard", "CabNavigationHints", "GrayboxGameMode")]
files.append(src / "TianmenDriveHUD.h")
required = {ord(c) for file in files for c in file.read_text(encoding="utf-8") if "\u4e00" <= c <= "\u9fff"}
with TTFont(sys.argv[1]) as font:
    missing = required - font.getBestCmap().keys()
if missing:
    sys.exit("缺少汉字 " + "".join(map(chr, sorted(missing))))
print("车内和视角提示汉字检查通过")
'@ | python -X utf8 - $font
```

## 4. 提交前检查

- 运行 `git status --short --untracked-files=all` 和 `git check-ignore -v -- <路径>`。检查新增的手工文件、原始素材、自动生成目录和源代码中内嵌的数据。`.gitignore` 仅针对已知目录与镜面提取文件，没有按 `*.uasset`、`*.umap` 或 `*.inl` 整类忽略。已跟踪文件仍需逐项核对。
- 确认适合进入源码库的自制蓝图与关卡没有间接携带本机原件。较大的自制二进制文件按需采用 Git LFS，核对团队配额和拉取步骤。GitHub 普通 Git 推送会阻止超过 100 MiB 的文件，Release 单附件须小于 2 GiB。[仓库大文件规则](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) · [Release 限制](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)
- 按[仓库规范](development-standards.md)核对可公开内容。未获分发授权的原件和派生素材不得借归档、LFS 或发行包绕过核对。完成提交后，再从该版本独立检出并复跑第 1 节。
