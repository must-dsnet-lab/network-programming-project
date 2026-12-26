# Rover · Tianmen Mountain Delivery

**[Latest release · v0.4.2](https://github.com/must-dsnet-lab/network-programming-project/releases/latest)**  |  [Windows x64 ZIP](https://github.com/must-dsnet-lab/network-programming-project/releases/download/v0.4.2/Rover-Windows-x64-0.4.2.zip)  |  [Android ARM64 APK](https://github.com/must-dsnet-lab/network-programming-project/releases/download/v0.4.2/Rover-Android-arm64-0.4.2.apk)  |  [Build from source](START_HERE.md)  |  [SHA-256](https://github.com/must-dsnet-lab/network-programming-project/releases/download/v0.4.2/SHA256SUMS.txt)

A Windows driver takes cement uphill while an Android driver returns for the next load. They meet at a passing bay on a 775 m mountain route. The room host checks driver authority, updates both trucks and records the cargo result. The course recording pairs Windows UE 5.9 with Android 0.4.2 (build 15). The public scene uses a substitute truck, so the dashboard and mirrors look different.

| To run the project | Start here |
| --- | --- |
| One Windows PC | Extract the entire ZIP to a writable folder. Run **`Play-Windows.cmd`** and select a local drive. No account or Unreal Editor is required. |
| Windows and Android | Install the APK on an ARM64 test device. Start **`Start-Accounts.cmd`** on Windows and enter the PC’s private LAN IPv4 address. Import only `tianmen-accounts.json` on the tablet. Use two accounts. Host A on Windows and enter the six-digit invitation as B on the tablet. |
| Lightweight desktop | Run **`Play-PySide6.cmd`**. It uses the same room and driving rules. |
| Source review | Open [START_HERE.md](START_HERE.md) for PowerShell commands and expected outputs. The [release revision](https://github.com/must-dsnet-lab/network-programming-project/tree/v0.4.2) pins the exact implementation. |

[Controls and troubleshooting](scripts/portable/START-HERE.txt) · [Verification results](docs/verification.md#rover-042) · [Tagged source ZIP](https://github.com/must-dsnet-lab/network-programming-project/archive/refs/tags/v0.4.2.zip)

## 天门山双车运输 · 0.4.2 正式版

1. **单机体验**　完整解压 Windows 包，运行 `Play-Windows.cmd`。若显卡不支持 UE，可改用 `Play-PySide6.cmd`。`Check-Setup.cmd` 可以检查两个菜单和 OpenSSL。
2. **双端联机**　两台设备连入允许互访的局域网。先运行 `Start-Accounts.cmd`，输入电脑的局域网 IPv4。仅将 `%LOCALAPPDATA%\Rover\Tianmen\Accounts\tianmen-accounts.json` 发到平板导入，保留服务窗口。两端用不同账号登录，电脑创建短途普通 A 座，平板输入六位口令加入 B 座。正式 APK 和早期开发包签名不同，已有测试数据的设备请保留原安装。
3. **复现实录**　A 车在指定会车湾停车让行，B 车驶往下方补给站装货，A 车再到山顶卸货。UE 用 P 驻车、Shift 调限速、W/S 前进和倒车、A/D 转向、空格制动、E 装卸、F 切换视角、V 打开全图。结束后核对两端结算和联机历史。
4. **核对结果**　实录两端显示用时 379.3 秒、会车等待 91.5 秒。源码中的自动短途测试由脚本控制，参考结果是 240.5 秒、等待 57.4 秒。实录使用本地车辆美术资源，公开版采用可从仓库重建的车辆。

版本 [v0.4.2](https://github.com/must-dsnet-lab/network-programming-project/releases/tag/v0.4.2) 对应程序提交 [b294c1f](https://github.com/must-dsnet-lab/network-programming-project/commit/b294c1f6dd2ba8ad77c27ff5f22fc566834bbf2b)。原课堂展示讲解早期共享控制，期末演示使用 Windows UE5 与 Android 双端。下方按阶段保留原实验命令与验证记录。

Rover 是 MUST 网络编程小组项目，从二维虚拟车遥控发展为 Windows 与 Android 双车运输。玩家可以在一台 Windows 电脑上与 AI 驾驶，或在可互访的局域网里分别驾驶 A、B 两车。

[早期三维预览](#tianmen-preview) · [UE5 开发与复现](#tianmen-ue5) · [协议与运行架构](#protocol-overview) · [开发历程](#mountain-transport-history) · [验收记录](docs/verification.md#tianmen-previsual-verification) · [历史二维发布](#final-release) · [团队开发规范](docs/development-standards.md)

<a id="tianmen-preview"></a>

<details>
<summary>历史下载与联机方式 · 0.3.3 预览版和 0.1.0 二维版</summary>

## 早期三维预览 · 天门山双车运输

美化前基线使用 Windows x64 独立包和 Android ARM64 0.3.3。短途从补给站到山顶工点，两车会车后分别完成装卸。Windows 提供本机驾驶和联机，安卓提供触屏驾驶、建房与进房。 [三维操作手册](docs/final-mountain-transport-scenario.md#tianmen-windows-lan) · [构建与发布步骤](docs/final-mountain-transport-scenario.md#tianmen-preview-release) · [GitHub Releases](https://github.com/must-dsnet-lab/network-programming-project/releases)

| 环境 | 启动方法 |
| --- | --- |
| Windows x64 | 完整解压 `RoverMountainDelivery-Windows-x64.zip`，运行 `RoverMountainDelivery.exe`。本机驾驶可选单人 A、单人 B 或同机双窗。局域网联机从大厅进入。 |
| Android ARM64 | 安装 `RoverTianmenDelivery-Android-ARM64-0.3.3.apk`。导入账号服务配置、登录，随后创建房间或导入队友的邀请。 |
| Windows 开发端 | 启动统一账号服务并把它生成的 `tianmen-accounts.json` 交给玩家。结算由房主上报至中央 SQLite，玩家可在 Windows 的「我的联机记录」查询本人参与的房间。 [部署及查询](docs/final-mountain-transport-scenario.md#tianmen-central-accounts) |

联机流程是 **连接同一个账号服务 → 两人用各自账号登录 → 房主创建房间 → 队友导入 `.rover-room` → 开车会车、分别装卸 → 两端结算**。两台设备需要能访问账号服务，也需要能与房主交换房间 TCP 和 UDP。Windows 和安卓均可担任房主。开局后房主本机失去局域网，恢复原地址后用「复位并重连」。队友仅受连带暂停时用「重连本局」。重新取得控制后手动解除驻车。 [房间与重连规则](docs/development-roadmap.md#mountain-lan-reconnect)

已完成 Windows 与 Android 两个房主方向的短途联机，中央库中有两车完成装卸的结算。项目负责人已实测三种本地断网场景。当时的 0.3.3 基线全量回归 996 项通过，1 项桌面 OpenGL 用例在离屏环境跳过。两台 Windows 的完整运输、校园网、受控跨网段与安卓完整应用的同端口重建分别验收。 [分版本证据](docs/verification.md#tianmen-previsual-verification)

<a id="final-release"></a>
<a id="最终交付版-v010"></a>

## 历史二维发布 v0.1.0

[下载 v0.1.0](https://github.com/must-dsnet-lab/network-programming-project/releases/tag/v0.1.0) · [桌面端和车端用户手册](docs/user-manual.md) · [跨平台源码复现](docs/cross-platform-reproduction.md)

下载 Windows x64 压缩包后，请完整解压对应的 ZIP，再运行其中的 EXE，保留同目录的 `_internal/`。macOS 和 Linux 可下载同一 Release 的源码并按跨平台指南运行。

| 下载文件 | 用途 |
| --- | --- |
| `RoverDesktop-win64.zip` | 打开 `RoverDesktop.exe`。只体验本地模拟时，一个桌面包即可。多人联机时选择「连接车端」。 |
| `RoverVehicleAdmin-win64.zip` | 由部署人员在车端电脑打开 `RoverVehicleAdmin.exe`，管理证书、会话和账号角色。 |

局域网联机使用同一 Release 的两端程序。

1. **车端部署**。点「检测本机 IP」，选择桌面端能访问的局域网 IPv4，点「生成／更新证书」，再点「启动车端」。首次缺少匹配规则时，部署人员按提示完成 Windows 管理员授权。已有规则会自动复用。
2. **分发连接包**。在车端点「导出连接包」，把 `.rover-connection.json` 交给桌面用户。首次导入时核对车端界面显示的公开 CA 指纹。换局域网地址后，用同一部署 CA 更新服务器证书并重新导出连接包。
3. **桌面登录**。点「连接车端」，再点「导入连接包…」。首次注册后重新输入凭据并连接。新账号默认为观察员。要驾驶，由部署人员在车端更新为操作者，桌面重新登录后申请控制权。

该版交付范围为能互访的局域网和二维驾驶，支持独占控制权与零速交接。当时 Windows 本机全量回归 639 项通过，两种 Windows x64 包均在项目目录外解压并完成启动检查。 [二维用户版](#two-dimensional-user-edition) · [局域网部署](#lan-connection-provisioning) · [后续三维交付](#tianmen-preview)

</details>

## 项目总览

### 功能与交付

- **运动与场景。** 二维模型支持数值控制和驾驶输入。三维场景使用天门山道路、坡度、站点和会车湾，房主按固定步长推进两车的运动、碰撞和任务状态。
- **网络与保护。** TLS 管理连接处理身份和控制权。签名 UDP 承载驾驶输入。会话归属、授权代次、租约、有效窗口、序号和看门狗共同决定输入能否生效。
- **显示与存储。** 二维桌面接收车端遥测，三维玩家端使用房间快照绘制驾驶和任务状态。离线记录保存在 Windows 本机，联机房间及结算由中央账号服务归档。

二维版可从源码运行，也已构建 Windows x64 桌面端和车端管理包，并完成本机验证。体验本地模拟只要桌面端。测试多人操作时使用两端配套版本。[本地模拟与打包](#desktop-windows-starter) · [用户版部署与登录](#two-dimensional-user-edition) · [二维驾驶](#desktop-2d-driving)

<a id="protocol-overview"></a>

### 当前协议与运行架构

二维实验使用独立车端并提供 UDP 遥测及只读观察。三维联机把车端职责放在房主进程里，账号服务仍可独立运行。房主自己的驾驶连接也走房间授权。 [三维协议、消息和调用顺序](docs/runtime-reference.md#tianmen-lan-protocol)

| 通道 | 当前用途 | 实现与细节 |
| --- | --- | --- |
| 应用记录与 TLS | TCP 连接使用 4 字节无符号大端正文长度加 UTF-8 JSON。TLS 负责链路保密和服务端证书校验。应用消息处理登录身份、会话和权限。 | [分帧、截断与超时](#encapsulation-and-framing) · [认证与会话](#tls-certificates) |
| 三维账号 TLS，默认 `19476` | 注册、登录、签发一次性座位票据、房间与结算上报、查询当前登录账号的历史。 | [账号协议](src/rover/protocol/tianmen_accounts.py) · [中央归档](src/rover/vehicle/tianmen_room_archive.py) |
| 三维房间 TLS，默认 `19477`、`19478` | A、B 各一条管理通道。房主验证邀请凭据与座位票据，处理控制权、续租、窗口、驻车、装卸、退席与返场，并返回车辆和任务快照。 | [房间服务](src/rover/vehicle/mountain_remote.py) · [快照编解码](src/rover/protocol/mountain_delivery_codec.py) |
| 三维驾驶 UDP，默认 `19479`、`19480` | A、B 各用一个 UDP 端口发送驾驶输入。房主对策略允许的会话按有效窗口、授权代次和序号核对 HMAC 签名，再向仿真提交合法输入。选择其他基准端口时，四个端口依次顺延。 | [控制报文格式](src/rover/protocol/control_codec.py) · [控制准入](src/rover/vehicle/control_guard.py) |
| 二维 UDP 遥测 | 车端把实际车速、位置和保护状态发给桌面及只读观察端。三维运输的玩家状态更新由房间 TLS 快照承载。 | [遥测示例](#telemetry) · [独立观察端实测](#telemetry-observer-acceptance) |

三维房主使用自己的单调时钟判断控制窗口和看门狗期限。只有有效控制报文会刷新看门狗。UDP HMAC 校验来源和完整性，TLS 管理链路保护其传输的凭据与共享控制密钥。 [安全控制](#secure-control-evolution) · [专家授权设计](docs/expert-control-authority.md)

跨 IPv4 网段使用相同的邀请和协议。账号服务、玩家与房主之间需要可达的网络路径和相应的防火墙放行。校园网与热点实测按各自网络记录。 [网络验收](docs/development-roadmap.md#tianmen-network-roadmap)

### 模块职责速查

| 模块与能力 | 在系统中的作用与关键入口 |
| --- | --- |
| 车辆状态、目标与步进 | `VehicleState` 保存平面状态。`apply_target()`、`advance()` 处理数值控制，`advance_driving()` 按驾驶输入积分车辆运动。 |
| 控制与遥测编解码 | `encode_target()/decode_target()`、`encode_telemetry()/decode_telemetry()`定义应用消息并转换数据表示。 |
| UDP收发与非阻塞接收 | `send_target()`、`try_receive_target()`及遥测对应函数使用系统Socket；无包、坏包与系统错误分别处理。 |
| 超时停车与故障锁存 | `AcceptedTarget`、`update_control_guard()`、`step_vehicle()`执行本地保护，不代表已完成认证会话。 |
| 会话状态与管理接入 | 高级模式维护单控制会话，专家及用户版由 `ExpertManagementRuntime` 串行处理会话、独占授权、租约和交接。用户版额外管理账号角色与遥测登记。 |
| 桌面显示与周期控制 | `start_control()`、`send_control()`、`poll_telemetry()`组合两条UDP方向；`world_to_screen()`是GUI坐标换算。 |
| 三维房间与玩家端 | `mountain_remote_server()` 管理 A/B 通道和共同仿真。Windows 玩家端和安卓桥接复用 `DeliveryLanConnection`，从房间快照绘制本端画面。 |
| 三维任务与记录 | `MountainTrafficSimulation` 执行会车、驻车、装卸和结算。房主通过中央账号服务保存席位事件与最终结果。 |

### 开发路线与验收范围

项目从基础 UDP 与遥测开始，依次加入 **会话与编号 → TCP 分帧 → TLS 认证 → 安全 UDP 与保护恢复 → 专家控制权 → 二维产品化 → 三维双车与跨端联机**。各阶段的实现和验证按当时的源码与环境记录。

| 阶段 | 已验证的工作 | 去哪里复现 |
| --- | --- | --- |
| 高级版 | Windows 宿主机与 Ubuntu 虚拟机完成 TLS、UDP 控制和遥测闭环，留有网络故障与保护恢复记录 | [VMware 联调](#vmware-lan-acceptance) · [高级验收](#advanced-acceptance-status) |
| 专家 P1–P7 | Windows 本机验证双 TLS、独占授权、零速交接、授权代次、租约、桌面操作和机制对照 | [专家复跑索引](docs/expert-control-authority.md#组员复跑索引) · [图 11](#expert-authority-flow) · [图 12](docs/expert-control-authority.md#102-本机结果) |
| 二维用户版 | Windows 本机验证注册、角色、自动遥测、多候选交接和车端管理。Windows 与 macOS 在同一手机热点完成双机交接初测 | [部署与登录](#two-dimensional-user-edition) · [热点实测与排查](docs/team-acceptance.md#physical-user-edition-lan-20261123) |
| U4–U5 二维驾驶 | Windows 本机验证输入、车辆动力、保护及重连，提供固定输入与曲线复现 | [驾驶与测量](#desktop-2d-driving) |
| 局域网部署 | Windows 本机验证图形签发和连接包往返，核对系统网络与规则状态，自动化验证规则添加、复用与回滚 | [证书与连接包](#lan-connection-provisioning) · [局域网应用规则](#lan-firewall-setup) |
| 三维驾驶与运行 | 天门山路段、三种路线、A/B 装卸运输、站点、耐久、护栏与坠落、GPU 遮挡及单窗与双窗的帧时间对照 | [三维开发历程](#mountain-transport-history) · [GPU 复测](docs/development-roadmap.md#mountain-gpu-acceptance) |
| 天门山跨端联机 | Windows 和 Android 可各自建房、邀请和驾驶。两种房主方向均有成功结算，断线、退席和复位有现场或事件记录 | [运行细节](docs/runtime-reference.md#tianmen-lan-protocol) · [分版本验收](docs/verification.md#tianmen-previsual-verification) |

表中只列已有记录的结果。本机回环、虚拟局域网和物理设备互访分别注明环境。

- 项目范围包括观察端、故障注入、重复实验与原始数据，以及专家阶段的控制权交接、授权代次、租约和机制对照。
- 高级阶段验证TLS握手、证书校验、跨机闭环与保护。专家阶段在此基础上扩展控制权交接、授权代次与租约。

阶段图反映绘制时的实现和验证状态。A01–A10 用于记录高级版的实现与验收，课程评定依据教师评分标准。实验数据和当时的证据边界见[高级版验收记录](#advanced-acceptance-status)。

[详细开发路线](docs/development-roadmap.md) · [AI 与贡献者入口](AGENTS.md) · [图 10 核心函数运行结构](#advanced-runtime-map) · [展开模块与函数关系](docs/runtime-reference.md) · [新增验收记录](docs/verification.md)

<a id="mountain-transport"></a>
<a id="期末三维盘山小样"></a>

### 期末三维盘山运输

在天门山比例场景运行双车运输。A 满载上山，在工程站卸货。B 空载下山，在 A 的出发站装货。短途 **775 m** 运袋装水泥，中途 **1,875 m** 运成捆钢管，长途 **5,900 m** 运碎石，各有一个固定会车湾。 [站点与路线](docs/final-mountain-transport-scenario.md#tianmen-delivery-mission)

<a id="mountain-transport-current"></a>

#### 当前任务怎么跑

0.4.2 直接运行请用页面顶部的下载和启动说明。从源码启动 UE5 或构建 APK 请看[英文构建指南](START_HERE.md)。以下为 PySide6 入口及历史试验。

按 [1.2 创建环境与安装依赖](#environment-setup) 配好环境后，在仓库根目录运行。第一条打开图形启动界面，第二条在终端自动复跑短途任务。

```powershell
.\.venv\Scripts\python.exe -m examples.demo_mountain_prototype --delivery
.\.venv\Scripts\python.exe -m examples.demo_mountain_prototype --delivery --check --route short --role a --difficulty normal
```

- **本机驾驶。** 大厅先选「本机驾驶」，单人可开 A 或 B，另一辆由 AI 驾驶。选择「同机双窗」后指定起始窗口，即可直接打开 A、B 两个窗口。键盘操控当前聚焦窗口的车辆。返回大厅后可沿用或调整本机设置。 [运输模式与角色](docs/final-mountain-transport-scenario.md#1-一轮运输怎么跑)
- **Windows 与 Android 联机。** 房主在同一个玩家程序中驾驶并运行房间。0.4.2 使用六位口令，也可以使用私发的 `.rover-room`，Windows 也可以手动填地址、座位和凭据并选择房主的公开 CA。房主收到两个座位的有效驾驶输入后开始计时。主动退席的一席由 AI 代驾，返场后交还驻车中的车辆。两席均主动退席时判负。 [启动、加入和返回房间](docs/final-mountain-transport-scenario.md#tianmen-windows-lan)
- **房主选网卡。** Windows 打开建房页和确认创建时刷新 IPv4。有一个可用的 Wi-Fi 或有线地址时自动选中，有多个时按网卡名称选择。安卓使用选定的实际局域网 IPv4 生成邀请，房主自己的驾驶连接走本机回环。换网后按当前地址发布账号配置和邀请。 [账号服务、房间端口与快照](docs/runtime-reference.md#tianmen-lan-protocol)
- **三维统一账号与历史。** 在玩家端选择「局域网联机」，首次选择部署人员提供的账号配置，随即可以注册或登录。之后用六位口令或邀请文件进房，两个驾驶窗显示房主验证的 A/B 驾驶员用户名。房主向中央 SQLite 上报房间、席位事件及结算，玩家在「我的联机记录」查看本人参与的房间。大厅「本机记录」可查看本机驾驶结算并打开自动更新的 CSV。 [双击启动、进房和查看记录](docs/final-mountain-transport-scenario.md#tianmen-central-accounts)
- **切换局域网。** 账号服务重新启动时按实际监听地址更新原位置的 `tianmen-accounts.json`。服务所在电脑可从该位置读取新版配置，其他设备要重新导入。如果只有房间地址变化，重新导出邀请即可。数据库查看脚本与账号服务使用同一个 `-DataDir`。
- **会车与装卸。** 先到湾区入口的一车入湾、停稳并驻车，AI 先到时也会入湾让行。等另一辆车的车尾通过后再并回主路。到站后两辆车分别整车入位、停车，按 `P` 驻车。UE 端按 E 装卸，轻量版按界面提示操作。AI 自动完成本车作业。先到的一车可立即完成装卸，两项完成后统一结算。 [任务规则与结果](docs/final-mountain-transport-scenario.md#tianmen-delivery-mission)
- **碰撞与耐久。** 初始耐久均为 100，简单、普通、困难的碰撞伤害倍率分别为 0.45、1.00、2.40。重撞护栏会留下局部变形。三条路线在道路里程 5,400–5,420 m 共用一处谷侧无护栏段，驶离支撑区后进入坠落，按独立规则扣耐久并在结算中标注坠落车辆。 [碰撞与难度](docs/final-mountain-transport-scenario.md#vehicle-damage-plan)

货车默认 D 挡，油门上限从 0% 起步。点按 `Shift` 每次升一档，六个上限位置的前进限速为 0、6、14、24、36、48 km/h。长按 `Shift` 0.5 秒先降一档，之后每 0.3 秒再降一档。`W/S` 前进或倒车，`空格` 制动。行驶中按反向键会先减速，停稳后转为反向行驶，同时按 `W` 和 `S` 则保持制动。`↑+←` / `↑+→` 逐步转向，只按住 `↑` 保舵，松开后平滑回中。`X` 立即回中。 [驾驶键位与限速](docs/final-mountain-transport-scenario.md#油门档位与车速)

按 `F` 切换驾驶室和第三人称，第三人称下用左键拖动绕车。按 `V` 查看全景，左键拖动平移、右键拖动旋转，滚轮缩放，`C` 恢复初始构图。驾驶室眼点在车身左侧，主镜看后方，广角近距镜看车旁路缘。 [驾驶室视角](docs/final-mountain-transport-scenario.md#tianmen-scaled-truck)

Windows 下，`--delivery` 的图形模式优先使用 OpenGL 3.3 绘制道路、山体、车辆和四块镜面，仪表和菜单由 PySide6 绘制。OpenGL 初始化失败或仅能使用软件 OpenGL 驱动时，默认模式自动退回原绘制。可附加 `--renderer software` 启动原绘制，或用 `--renderer gpu` 显式尝试 OpenGL。 [单窗与双窗对照](docs/development-roadmap.md#mountain-gpu-acceptance)

以下两张图记录三维原型的 Windows 本机短途复跑。截图时 B 已进湾，A 正沿主路通过。

![天门山运输任务的驾驶室，含左右两组后视镜、任务提示和油门仪表](reference_image/mountain/tianmen-delivery-cab.png)

![天门山运输任务的全景，展示连续折返道路与峡谷](reference_image/mountain/tianmen-delivery-overview.png)

项目负责人确认本机基本流程和驾驶体验。引擎迁移基线版本已自动复跑短途单人 A、单人 B、AB，以及中途和长途 AB，并验证两车分别先到会车湾、B 先到站独立装货。当时 Python 3.12、Qt 离屏的全量回归共 856 项通过。此后 PySide6 继续开发正式运输、GPU 和跨端联机。 [引擎迁移基线](docs/mountain-engine-migration.md) · [联机阶段的新证据](docs/verification.md#tianmen-previsual-verification)

<a id="tianmen-ue5"></a>

#### UE5 开发与复现

**0.4.2 交付入口**　[UE 5.9 完整重建](START_HERE.md#3-build-the-ue-59-client-for-windows) · [Android ARM64 构建](START_HERE.md#4-build-the-android-player) · [Windows 独立包](START_HERE.md#5-optional-windows-launcher-packaging) · [自动化检查](START_HERE.md#6-run-the-automated-checks)。本次交付支持 Windows UE 主机与 Android 平板联机。下面的阶段号和开发机路径用于查阅迁移历史。

`v0.3.3-tianmen-preview` 保留 Windows PySide6 和 Android 的完整运输流程。UE5 开发早期提供独立试驾和从原大厅进入的单机运输，可选短、中、长途及三档难度。查看 [C++ 驾驶与显示代码](tools/tianmen_ue5/Source/TianmenGraybox/Private)、[路线导出](examples/export_tianmen_ue_graybox.py)、[关卡生成](tools/tianmen_ue5/editor/build_graybox.py) 和 [Windows 构建脚本](tools/tianmen_ue5/prepare_graybox.ps1)。

| 迁移阶段 | 复验目标 |
| --- | --- |
| 0.1 源码与资产 | [从空输出目录重建灰盒](docs/ue5-assets.md#ue5-clean-build)，检查缺少本机车模时能否进入试驾。完整车模单独按[资产清单](docs/ue5-assets.md)核对。 |
| 0.2 性能 | 以 2560 × 1600 原生渲染为主，对照相同输出下的超分辨率及 1920 × 1080。记录驾驶时的帧时间和整卡显存。[测试条件与结果](docs/mountain-engine-migration.md#ue5-stage-results) |
| 1.1 车辆与通信 | 固定地图尺度，统一占位车和 Twin 车身判定。用短途任务验证 Python 到 UE5 的本机快照。[接入约定](docs/mountain-engine-migration.md#ue5-integration-baseline) |
| 1.2 大厅短途 | [从大厅运行 775 米短途](docs/mountain-engine-migration.md#ue5-local-delivery)。驾驶 A 车，与 B 车 AI 会车，两端装卸后在大厅结算并重开。 |
| 1.3 切换驾驶位 | [在同一大厅选 A 或 B](docs/mountain-engine-migration.md#ue5-role-swap)。选 B 车空载下山，AI 驾驶 A 车上山。两车完成装卸后共同结算。 |
| 1.4 路线与难度 | [三条路线、三档难度、两个驾驶位](docs/mountain-engine-migration.md#ue5-route-matrix)。单人和 AI 配合，按本局路线会车、装卸，成功或失败后可重开。 |
| 1.4.1 驾驶复验 | [指令颜色、驾驶室动态清晰度、导航距离、路缘碰撞及中文操作](docs/mountain-engine-migration.md#ue5-141)。[八项跟踪与手驾步骤](docs/tianmen-ue5-acceptance.md)区分本轮修正和后续多湾、坠崖及跨端验收。 |
| 1.5 同机双窗 | [两个 UE5 驾驶位](docs/mountain-engine-migration.md#ue5-shared)共用一局。短途两端装卸后只记一场本机运输。 |
| 1.6 局域网 | 登录后在「驾驶画面」选择 UE5 或 PySide6，电脑和 Android 平板或手机可互换房主。Android 0.3.4 跟进车辆和道路数据。 |
| 1.7 恢复与兼容 | UE5 断线按 `R` 重试，保护停车时按提示用 `Enter` 复位。同一大厅中可返回原画面和驾驶位。双方主动退席与中止分开记录，见[联合验收](docs/tianmen-ue5-acceptance.md#drive-17)。 |
| 2.1 驾驶提示 | [重连与车内反馈](docs/mountain-engine-migration.md#ue5-21)已接入。房主断网或两席同时离线时，双方驻车，运输停表。断线保留驾驶画面，三端都取消自动复位和预选框。Android 0.3.8 和 Windows 已接入房主本车断网保护。待实机复验复位、UE 切回提示音与独自返场。 |

配置好本机试驾包后运行 `python -m examples.demo_mountain_prototype --delivery`，在大厅先选驾驶位、路线与难度，再点随路线变化的「UE5 …试驾」。A 车满载上山卸货，B 车空载下山装货。按 `P` 解除驻车，轻点 `Shift` 选择限速，再按 `W` 起步。停车入区后按 `P` 驻车、按 `E` 完成对应的装卸。原版「本机驾驶」和「局域网联机」继续可用。本机默认使用 [UE 5.9.0 试驾包](docs/ue5-assets.md#ue5-isolated-upgrade)，保留 5.8.4 回退（仅支持 A 车）。早期 2560 × 1600 原生行驶基准实测约 27–28 FPS，稳定 60 FPS 仍是优化目标。

[阶段路线与验收顺序](docs/development-roadmap.md#tianmen-ue5-roadmap) · [UE5 开发规范](docs/mountain-engine-migration.md#ue5-development-workflow)

以下保留试驾各轮的人工复验清单。

- [ ] **1.5–1.7 与 2.1 联合验收。** 先在大厅选择「同机双窗 · A + B」，再从「局域网联机」用电脑和 Android 平板或手机互换房主。分别测房客断网、房主断网和双方断网，核对唯一让行、装卸、断线恢复与各自记录。[集中测试步骤](docs/tianmen-ue5-acceptance.md#drive-17)
- [ ] **1.4.1 中途 B 车困难。** 用 `F` 和 `V` 查中文说明，快速回正方向盘，核对湾口与站口碰撞、导航距离和任务屏。换 A 车复查进湾指令。[手驾步骤及反馈格式](docs/tianmen-ue5-acceptance.md#drive-141)

- [ ] **UE5 全图灰盒首轮。** 以 `v0.3.3-tianmen-preview` 为对照，核对长途全线路面、三处出发站、山顶工点和三处固定湾的几何。用灰盒货车实开急弯并试过代表湾，作为下一轮驾驶与场地验收的基线。 [试驾入口与验收](docs/mountain-engine-migration.md#ue5-full-graybox)
- [ ] **UE5 第 1 轮 · 驾驶基础。** 手动试驾精细转向、左驾驾驶室、轻重撞击和无栏路缘下滑。 [手动试驾和复验](docs/mountain-engine-migration.md#ue5-driving-round)
- [ ] **UE5 车模外形对比。** 在发卡弯按统一镜位对照车身、货斗和后视镜，确认后选定驾驶室及可动部件的开发底模。 [候选与尺寸测量](docs/mountain-engine-migration.md#ue5-truck-comparison)
- [ ] **UE5 Twinmotion 正式试驾与高画质基线。** 已接入原车轮组、方向盘、驾驶室与双主镜，正式 Windows 包已验证 DX12／SM6、Lumen 及虚拟阴影贴图。负责人用固定入口实驾，确认转向、前方视野、仪表和后视镜。 [版本证据与试驾步骤](docs/mountain-engine-migration.md#ue5-twin-truck-high-quality)
- [ ] **UE5 Twinmotion 驾驶室及镜头。** 以内饰原件为基准调整仪表、双屏、镜面和前窗视野。试驾时用 `F` 在驾驶室和追车之间切换，用 `V` 查看完整盘山道路，再复验转向与保舵。 [试验包与布局样板](docs/mountain-engine-migration.md#ue5-twin-cab-layout) · [镜头操作](docs/mountain-engine-migration.md#ue5-camera-views)
- [ ] **UE5 美化前驾驶与玩法验收。** 打磨操控、路缘碰撞和左驾驾驶室白模。验证车内仪表与任务终端、固定会车湾短途、AI 小货车通行和四处站场预留。用碎石作业验证机械装货、卸货、暂存和入库的全过程。 [开发顺序与验收条件](docs/mountain-engine-migration.md#ue5-pre-art-work) · [运输目标与机械装卸](docs/mountain-engine-migration.md#ue5-haul-operation)

<a id="mountain-pyside6-final"></a>

<a id="pyside6-期末版分轮验收"></a>

#### PySide6 早期版本分轮验收

期末版沿用 PySide6 和天门山运输场景。以下是原版的自动复跑与人工验收记录，作为 UE5 恢复运输流程的对照。 [完整分轮路线](docs/development-roadmap.md#mountain-pyside6-delivery-plan) · [引擎迁移对照基线](docs/mountain-engine-migration.md)

- [ ] **第 1 轮 · 完整运输与弯道驾驶反馈。** 负责人已在 `c92b5d1` 实测确认三档难度差异、碰撞后的离壁反弹距离和结算统计。新增的屏幕撞击反馈待实玩验收。 [实玩步骤与计时口径](docs/development-roadmap.md#mountain-pyside6-round1)
- [ ] **第 2 轮 · 装卸站点与场景修订。** 各站配不同体量的建筑和对应的货物，满载敞篷车显示该趟物料。实玩核对装卸、贴岩弯的遮挡、有栏段重撞和无栏段坠落。 [站点布景与验收](docs/development-roadmap.md#mountain-pyside6-stations)
- [ ] **第 2 轮补充 · GPU 遮挡与性能。** Windows 源码版已验证软硬件绘制对照、三种视角及四块镜面。负责人实玩确认闪烁和遮挡明显改善，后续按道路与场景几何验收。 [复测步骤与数据](docs/development-roadmap.md#mountain-gpu-acceptance)
- [ ] **第 2 轮补充 · 道路与站点几何。** 修整站坪与行车带的边界，核对无护栏段的可见地形和路侧碰撞边界。入湾标线限定在加宽区内。装卸区横线直接划分铺装，横线中心与装卸判定边界一致。 [位置与复测步骤](docs/development-roadmap.md#mountain-road-geometry-acceptance)
- [ ] **第 3 轮 · 独立 Windows 三维包。** 提供双击启动的 Windows x64 独立包，包含 Qt、OpenGL 和房主签发证书需要的组件。 [独立包复现](docs/final-mountain-transport-scenario.md#tianmen-windows-lan)
- [ ] **第 4 轮 · Windows 物理双机。** 待用两台 Windows 的独立包完成短途与换房主。校园 Wi-Fi 与受控跨网段分别验证。 [联网验收矩阵](docs/development-roadmap.md#tianmen-network-roadmap)
- [x] **第 4 轮补充 · Windows 与 Android 本地断网。** 负责人报告三种场景通过。客机失联时停该车，队友可继续驾驶。房主失联和两席失联时两车驻车、暂停计时。使用「重连本局」返回后手动解除驻车。 [证据范围](docs/verification.md#tianmen-previsual-verification)
- [x] **Android 短途联机。** Windows 建房和安卓建房两个方向均完成短途，中央库保存装卸结算。 [安卓加入与建房证据](docs/verification.md#tianmen-previsual-verification)
- [ ] **Android 0.3.3 同端口重新建房。** 真机套接字试验已验证端口复用。待用完整应用完成建房、加入、关闭后立即用同一基准端口再建。 [端口试验与复测](docs/development-roadmap.md#mountain-lan-reconnect)
- [ ] **第 5 轮 · AI 小车与并回预警。** 增加轻量车流，在大车准备离开会车湾时显示同向后车距离和预计到达时间。
- [ ] **第 6 轮 · 多会车湾。** 根据两车实际位置和行驶方向分配可达会车湾，保留谁先到湾口谁先进的规则。
- [ ] **第 7 轮 · 观察席与受限接手。** 补齐观察入口、求助邀请和接手申请。车辆整车进会车湾、停稳并驻车后才允许交接。
- [ ] **第 8 轮 · 驾驶与作业音效。** 统一接入发动机、轮胎、环境、撞击与站场提示声，提供音量和静音，并用独立 Windows 包验证。 [音效范围与验收](docs/development-roadmap.md#mountain-pyside6-audio)

<a id="mountain-transport-history"></a>

#### 三维开发历程与历史入口

下表记录从早期道路原型到跨端联机的实现和验收。`--dual`、`--tianmen` 等参数接在 `python -m examples.demo_mountain_prototype` 后，当前运输用 [`--delivery`](#mountain-transport-current)。

| 阶段 | 改动与验证 | 复跑入口与记录 |
| --- | --- | --- |
| 运动与三维小样 | 从二维固定步长的加速、滑行、制动、转向推进到约 134 m 贴崖路。用坡道高程、第三人称环视和一大一小的错车验证车身走线。默认加宽弯道已人工走完全程。 | 基础入口直接启动。`--narrow` 复跑初版窄弯。 [二维驾驶](#desktop-2d-driving) · [第一轮三维试跑](docs/final-mountain-transport-scenario.md#7-第一轮可驾驶小样) |
| 两大车与本机双窗口 | 加入倒车和固定湾。两个驾驶窗口共用场景和时钟，各自负责一辆车。项目负责人已轮流操控两车通过会车路段。 | `--dual` 默认开 A、AI 开 B，加 `--ai A` 改为玩家开 B。`--bay-practice` 从湾区附近练习。`--two-windows` 打开同机双窗口。 [双车入口与会车复跑](docs/final-mountain-transport-scenario.md#8-本机双车同图原型) · [同机双窗口验收](docs/final-mountain-transport-scenario.md#同机双窗口会车验收) |
| 三维远程回环预检 | 两个本机客户端各自通过 TLS 和 UDP 控制一辆车。预检验证了 A 停发触发停车时，B 仍可继续行驶。物理双机运输另行验收。 | `python -m examples.demo_mountain_remote --check`。 [双端远程回环预检](docs/final-mountain-transport-scenario.md#双端远程回环预检) |
| 站点、装卸与换班 | 两端加宽站坪并设置装卸位。首程完成被勾选，在约 270 m 的扩展短路还验证了掉头、站内换班、返程第二次会车及到站。 | `--transport-demo` 复跑首程，加 `--round-trip` 复跑早期换班与返程。 [首程人工验证](docs/final-mountain-transport-scenario.md#短路线本机运输演示) · [换班及返程](docs/final-mountain-transport-scenario.md#短路线换班与返程) |
| 环视、驾驶室与操纵 | 增加第一人称驾驶室、主镜和广角近距镜，保留第三人称环视与全局视角。调整油门档、转向保舵、回中和倒车切换。天门山版本进一步将驾驶员眼点置于车身左侧。 | [驾驶室及方向盘](docs/final-mountain-transport-scenario.md#本机驾驶室与虚拟方向盘) · [天门山左侧驾驶视角](docs/final-mountain-transport-scenario.md#tianmen-scaled-truck) |
| 车速与真实用时 | 用单调时钟累计真实经过时间，按 16 ms 步长推进仿真。旧原型在 Windows 离屏水平直道对照中，单窗、双窗的 14 与 48 km/h 四组测量偏差均在 0.15% 以内。 | [测速方法与四组原始记录](docs/final-mountain-transport-scenario.md#现实时间速度验收) |
| 天门山重建 | 用实景轨迹与高程重建约 4.46 km 的天门山上段，加入峡谷水系、三处道路跨沟和一处保留高差的立交。该货车试车入口保留原路难度，撞到岩壁或护栏后可倒车退出。 | `--tianmen` 试驾，加 `--check` 检查路长、净升、跨沟和起步。 [地形与完整截段](docs/final-mountain-transport-scenario.md#tianmen-reference-scene) |
| 景区中巴与比例货车 | 中巴在约 6.0 m 宽的路面验证车路比例和渐变弯形，采用 `←/→` 直接转向。再按轴距比放大弯道与地形、按车宽比换算铺装，得到约 5.98 km 的货车场景。常规路宽 7.61 m，两处参考回头弯半径约 12.7 m。 | `--tianmen --coach` 开中巴。`--tianmen --scaled-truck` 驾驶比例场景中的货车。 [中巴复跑](docs/final-mountain-transport-scenario.md#tianmen-coach-mode) · [比例与急弯验证](docs/final-mountain-transport-scenario.md#tianmen-scaled-truck) |
| 正式运输与引擎迁移基线 | 从早期首程和换班原型推进到短、中、长途。A 上山卸货，B 下山装货，共用一套会车与结算，入口可选单人或同机双窗。导出道路、站点和运输数据供后续引擎试验。 | `ffc5d45` · [三维运输规则](docs/final-mountain-transport-scenario.md#tianmen-delivery-mission) · [导出与迁移](docs/mountain-engine-migration.md) |
| 驾驶反馈、站场与道路 | 细化碰撞反弹、屏幕反馈和耐久，区分取货站与山顶工点。将对应物料放进敞篷货箱。修整护栏、临崖坠落、站坪几何和装卸区标线。 | `c92b5d1`、`bb72a70`、`1803633`、`7605372`、`01f5091` · [站点验收](docs/development-roadmap.md#mountain-pyside6-stations) · [边界复测](docs/development-roadmap.md#mountain-road-geometry-acceptance) |
| GPU 遮挡和双窗口性能 | Windows 三维版接入 OpenGL 3.3 深度测试，保留软件绘制。分别对照驾驶室、第三人称、全景和镜面，用同一画面尺寸记录单窗与双窗的 P50、P95 帧时间。 | `f6936e0` · [复测命令和数据](docs/development-roadmap.md#mountain-gpu-acceptance) |
| Windows 打包与联机主线 | 独立包接入创建与加入、邀请导入、手动输入和建房网卡刷新。拆分离线大厅和联机登录。建房后等待两席就绪，房主裁决定时、驻车、会车、装卸与结算。 | `452fe5f`、`3f9edb9`、`48fd837` · [Windows 独立包](docs/final-mountain-transport-scenario.md#tianmen-windows-lan) |
| 退席、账号与结算 | 支持主动退席后 AI 代驾、原驾驶员返场及两席主动退出判负。统一账号服务记录房间、席位事件和结算。Windows 玩家可查看自己的联机历史，离线成绩保留在本机 SQLite 并更新 CSV。 | `863a603`、`6b02cf9` · [账号部署、历史和数据](docs/final-mountain-transport-scenario.md#tianmen-central-accounts) |
| Android 入房与建房 | 用真机先验证账号 TLS、UDP 和仿真，再复用 Python 房间及驾驶协议，接入触屏、登录、导入邀请和驾驶。随后支持安卓建房、发邀请及返回自建房间。两种房主方向均完成短途。 | `6b02cf9`、`1fc8e0d` · [安卓预检](docs/development-roadmap.md#android-tianmen-preflight) · [安卓入房](docs/development-roadmap.md#android-tianmen-guest) · [安卓建房](docs/development-roadmap.md#android-tianmen-host) |
| 跨端重连与端口复用 | 统一前进限速与爬坡驱动。房主失联时撤销旧授权，两车暂停；仅客机失联时房主可继续开。恢复后重连原局。安卓 0.3.3 调整 TCP 监听地址复用，使新版房间正常关闭后可使用同组端口再次建房。 | `e600997` · [断网和端口结果](docs/verification.md#tianmen-previsual-verification) |

后续按原路线先做短途展示场景，再推进 AI 小车和并回预警、动态多湾、观察席及音效。macOS 用户端在美化后评估。 [分轮路线](docs/development-roadmap.md#mountain-pyside6-delivery-plan)

### 开发清单（交付归档）

清单保留二维、专家及高级阶段的验收口径。A01–A10 和 P1–P7 按各自的入口、系统和实验场景归档。三维跨端实测列在当前版证据表。 [高级版验收记录](#advanced-acceptance-status) · [三维验收](docs/verification.md#tianmen-previsual-verification)

<a id="protocol-checklist"></a>

#### 协议路线 · 高级向专家推进

专家路线先完成可在本机复现的阶段，物理设备和实际断网的证据按环境单独归档。 [协议任务依赖与验收](docs/development-roadmap.md#protocol-delivery) · [组员集中验收清单](docs/team-acceptance.md) · [组员复跑索引](docs/expert-control-authority.md#组员复跑索引)

- [ ] A01 完成两台物理电脑的局域网联调，验证 TLS 认证、UDP 控制、车端运动和遥测回传。 [双机验收要求](docs/development-roadmap.md#advanced-protocol-acceptance)
- [ ] A08/A09 保持车端运行，实际断网并验证停车。网络恢复后确认车辆保持静止，再重建会话，若已锁存则显式复位，再次使能并明确应用目标后验证重新运动。 [断网与恢复验收](docs/development-roadmap.md#advanced-protocol-acceptance)

- [x] P1 定义控制权状态机、管理消息与拒绝结果。 [接口草案与本机实测](docs/expert-control-authority.md#41-单终端动手测试)
- [x] P2 支持两条 TLS 管理连接同时在线，保持车端串行裁决。 [双 TLS 本机联调](docs/expert-control-authority.md#5-p2-双-tls-本机联调)
- [x] P3 实现独占控制权和零速显式交接，已在 Windows 本机验收。 [P3 实测记录](docs/expert-control-authority.md#63-用户动手验收)
- [x] P4 将授权代次接入 UDP 准入，本机验证旧授权被拒绝。 [UDP v3 规则与复现](docs/expert-control-authority.md#7-p4-udp-授权代次准入)
- [x] P5 实现租约续期、到期撤销与停车，本机验证租约与 UDP 断流分别生效。 [P5 规则与复跑](docs/expert-control-authority.md#8-p5-授权租约与到期停车)
- [x] P6 发布控制权状态并接入双端操作，已通过 Windows 本机联调。 [P6 复跑](docs/expert-control-authority.md#91-组员本机复现) · [图 11](#expert-authority-flow)
- [x] P7 完成本机机制对照、双端实测和回归留证。 [P7 对照与复现](docs/expert-control-authority.md#10-p7-高级与专家机制对照) · [图 12 与测量结果](docs/expert-control-authority.md#102-本机结果)
- [ ] P7-LAN 专家模式在物理双机上的交接、租约与恢复专项验证。 [现场步骤](docs/team-acceptance.md#3-物理双机与实际断网)

<a id="experience-checklist"></a>

#### 体验路线 · 桌面 GUI 优先

顺序为桌面操作、部署、二维操纵及运动模型。三维坐标、场景和驾驶反馈的原始设想保存在路线文档。 [体验实施顺序与验收](docs/development-roadmap.md#experience-delivery)

- [x] U1 优化桌面布局、控制操作、状态和地图。已留同场景前后对照、控件表与本机回归。 [界面和控件验收](#desktop-ui-acceptance)
- [x] U2 增加图形化连接配置，已通过 Windows 本机联调。 [操作与复跑](#desktop-graphical-connection)
- [x] U3 验证三个桌面启动入口，完成 Windows x64 桌面包的本机冒烟。 [操作与打包](#desktop-windows-starter)
- [x] 二维用户版在 Windows 本机验证三位操作者和一位观察员同时在线、自动遥测和多候选交接。 [多端任务与验收](docs/development-roadmap.md#multi-desktop-telemetry)
- [x] 车端管理 EXE 在本机验证服务启停、会话管理、角色更新和遥测登记。 [车端管理验收](docs/development-roadmap.md#vehicle-admin-exe)
- [x] U4 接入方向摇杆、油门与刹车，本机验证释放、失焦和断开。 [二维驾驶操作](#desktop-2d-driving)
- [x] U5 在二维车端验证加速、滑行、制动与转向，提供速度和加速度曲线。 [固定输入复现](#desktop-2d-driving)
- [ ] R06/R07 在无项目开发环境的 Windows 复测桌面端和车端管理 EXE。 [组员复跑](docs/team-acceptance.md#2-组内复跑)
- [x] 实现本机 IPv4 检测、同一部署 CA 续签和连接包导入导出。已验证本机签发和 TLS 握手。 [自动配置与证书](#lan-connection-provisioning)
- [x] 实现 Windows 车端启动时的局域网应用规则配置。已完成只读接口检查和自动化用例。 [操作](#lan-firewall-setup)

### 章节导航

三维体验从 [早期三维预览](#tianmen-preview) 开始，线上的权限、状态和归档见 [三维协议调用](docs/runtime-reference.md#tianmen-lan-protocol)。下表用于按开发顺序复现基础示例、二维驾驶、高级及专家协议。早期示例中的 A/B/C 是各自的终端标签。

| 板块 | 内容 |
| --- | --- |
| [1. 环境准备与项目结构](#environment) | 安装、测试、目录职责与应用入口 |
| [2. 车辆运动与UDP控制](#motion-control) | 离线运动 → 单包UDP控制 → 持续运行与本地保护 |
| [3. 遥测回传](#telemetry) | 三终端运行、状态观察与图2 |
| [4. 桌面控制台](#desktop-console) | 数值控制 → [图形化连接](#desktop-graphical-connection) → [Windows 启动](#desktop-windows-starter) → [二维用户版](#two-dimensional-user-edition) → [二维驾驶](#desktop-2d-driving) |
| [5. 协议分层、TCP 分帧与 TLS 会话](#network-layers) | 控制信封 → 管理编解码与分帧 → TLS 与线程交接 |
| [6. 安全控制、管理动作与保护恢复](#secure-control-evolution) | HMAC、有效窗口 → 管理请求、急停 → 复位与运行时 |
| [7. 正式入口、桌面整合与跨系统联调](#secure-desktop-integration) | 正式启动 → 安全桌面 → VMware 与只读观察 → [专家控制权时序](#expert-authority-flow) → [专家机制对照](docs/expert-control-authority.md#10-p7-高级与专家机制对照) |
| [8. 网络故障实验与高级验收](#fault-experiment-sequence) | 断流、丢包、延迟、乱序与重复 → 诊断 → 计时与证据 |
| [9. 项目配置与文档维护](#project-maintenance) | 包配置、Git协作、目录迁移、导图维护与TDD开发方式 |

<a id="environment"></a>

## 1. 环境准备与项目结构

### 1.1 运行环境

Windows PowerShell、Python 3.12；运行依赖及版本见[pyproject.toml](pyproject.toml)。
以下命令均在仓库根目录执行，使用虚拟环境中的Python，无需先激活环境。

<a id="environment-setup"></a>

### 1.2 创建环境与安装依赖

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

这是可编辑安装：首次配置后，日常修改源码会直接生效，无需每次重新安装。

### 1.3 运行测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

观察端版本 `1d0ec91` 全量回归 345 项通过（1.130 秒），车端专项 16 项通过（0.133 秒）。局域网配置版本 `ead59ba` 全量回归 342 项通过（1.184 秒），桌面接口专项 17 项通过（0.084 秒）。上一个安全桌面基线的 36 个测试模块共 339 项通过（1.114 秒）。桌面急停与复位接线经历21项中的4项预期失败，补全后专项21项通过（0.232秒），并完成本机联调。基础安全桌面提交2100a51的基线为335项，后台提交c784bb1为330项（1.115秒），桌面安全发包为324项（1.300秒），桌面安全连接入口为316项（1.243秒）。正式车端PR #21已合并为5314264，合并后310项通过（0.970秒）。此前管理运行时301项、正式复位298项、急停288项、管理客户端276项及窗口控制269项的实测记录分别保留。开发方式及RED/GREEN实例见[9.4 测试驱动开发与阶段验收](#development-method)。

历史基线：2026-11-19助手完整回归21个测试模块、214项通过，包括控制编解码40项、认证控制编解码9项、HMAC计算与核对6项、管理消息编解码26项、会话密钥8项、UDP控制收发15项、TCP应用记录15项、TCP传输7项、控制保护28项、桌面控制8项。Qt使用离屏模式，Socket使用本机回环；原始记录保留供对照。

### 1.4 项目结构与职责

代码按职责归类；应用入口组合公共模块，测试与教学示例分别存放。

```text
src/rover/
  __init__.py
  core/           公共状态与运动模型
  protocol/       消息格式与编解码
  transport/      网络收发
  vehicle/        车端保护与运行入口
  desktop/        窗口、地图与轨迹
tests/            自动化测试
examples/         各课独立示例
reference_image/  导图与可编辑图源
pyproject.toml    项目安装与构建配置
requirements.txt 第三方依赖清单
README.md        使用说明与原理
.gitignore       Git忽略规则
LICENSE          项目许可证
```

| 模块 | 文件与职责 |
| --- | --- |
| `core` | `vehicle_model.py` 保存状态并计算单步运动，`control_target.py` 定义数值目标，`driving.py` 定义驾驶输入和二维动力，`simulation.py` 用于离线多步轨迹。 |
| `protocol` | `control_codec.py`、`telemetry_codec.py` 和管理编解码模块定义消息字段；`control_auth.py` 负责 HMAC，`telemetry_registration.py` 定义用户版遥测登记。 |
| `transport` | `udp_transport.py`衔接编解码与Socket收发，区分空闲、坏包和系统错误；`tcp_records.py`编解码TCP应用记录并从分次到达的字节中提取完整正文；`tcp_transport.py`负责本机TCP收发、EOF及读取期限。 |
| `vehicle` | `control_guard.py` 和 `control_watchdog.py` 管理控制准入与超时。`management_session.py`、`management_connection.py`、`management_runtime.py` 处理高级会话和线程交接。`expert_management_runtime.py` 在专家和用户版裁决控制权，`accounts.py` 存储角色，`telemetry_registration.py` 管理遥测登记。`vehicle_runtime.py` 组合受保护步进，`app.py` 运行循环，`admin_app.py` 提供车端管理窗口。 |
| `desktop` | `app.py` 组织界面和周期操作，`desktop_map.py` 绘图，`map_geometry.py` 换算坐标，`trajectory.py` 保存轨迹。`connection_flow.py` 管理图形连接，`secure_connection.py` 负责 TLS，管理客户端负责请求和回复配对。`secure_control.py`、`control_worker.py` 和 `expert_control_worker.py` 处理会话与发包。`driving_controls.py` 采集摇杆和踏板。 |
| `tests` | U5 Windows 本机全量 612 项，覆盖运动模型、编解码、TCP/TLS、控制准入、安全机制、遥测、桌面及车端管理。U3 基线 556 项的记录见 [4.7](#desktop-windows-starter)。 |
| `examples` | 教学与验收入口，包括离线运动、单包与周期控制、超时、遥测、安全管理、专家机制对照和二维驾驶曲线。 |
| `reference_image` | 文档图片和生成源；当前应用画面由代码绘制，不依赖这些参考图运行。 |

`core`负责运动规则，车端`vehicle`决定何时应用什么目标；同一模型可用于离线示例和联网运行。
`protocol`负责消息怎样解释，`transport`负责消息怎样收发。目录本身不规定执行顺序，运行顺序由函数调用决定。

<a id="141-两个应用入口"></a>

#### 1.4.1 应用入口

| 模块 | 原文件 | 作用 |
| --- | --- | --- |
| `rover.desktop.app` | `demo_desktop_console.py` | 创建桌面窗口、Socket与定时器，连接用户操作和遥测显示。 |
| `rover.vehicle.app` | `demo_udp_vehicle_loop.py` | 维护车辆/保护状态，循环收包、步进并回传遥测。 |
| `rover.vehicle.admin_app` | 用户版新增入口 | 从窗口启停车端、管理角色并查看会话。对应 `RoverVehicleAdmin.exe`。 |

基础双终端命令见 [4.1](#quick-start)，当前用户版命令见 [4.8](#two-dimensional-user-edition)。示例按本页命令使用 `-m examples.示例名`。
单独运行测试时，例如`.\.venv\Scripts\python.exe -m unittest -v tests.test_vehicle_model`。
不要直接运行`src/`内的文件。

<a id="motion-control"></a>

## 2. 车辆运动与UDP控制

### 2.1 离线运动与分阶段控制

```powershell
.\.venv\Scripts\python.exe -m examples.demo_simulation
.\.venv\Scripts\python.exe -m examples.demo_control
```

`apply_target()`更新速度与绝对朝向，`advance()`根据步长计算新位置；
`run_steps()`重复推进并保存初始状态及每步结果。
运动公式与世界/画布坐标关系见[4.2.2运动原理图](#vehicle-motion-coordinates)。

### 2.2 单包UDP控制

<a id="single-udp-demo"></a>

#### 2.2.1 同机单包UDP收发

本例终端A是接收端，终端B是发送端。先在A运行：

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_receiver
```

看到`waiting for UDP`后，在B运行：

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_sender
```

接收端应打印来源地址及`ControlTarget(speed_mps=2.0, heading_rad=0.5)`。
接收端绑定`127.0.0.1:9999`，发送端绑定端口`0`，由系统分配临时源端口。
两端打印的来源端口应一致；发送字节数仅表示本机发送结果，不是接收确认。

接收端处理一条消息后退出；再次演示须先重启接收端，等待时可按`Ctrl+C`结束。

<a id="single-udp-flow"></a>

#### 2.2.2 图1：一条控制消息怎样到达接收端

`packet`由`recvfrom()`从Socket接收队列取得，`peer`是来源地址；再由`decode_target()`校验和还原。

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 390, "nodeSpacing": 10, "rankSpacing": 16, "padding": 8, "curve": "linear", "subGraphTitleMargin": {"top": 0, "bottom": 0}}}}%%
flowchart TB
    subgraph TX[" "]
        direction LR
        tx_role["发<br/>送<br/>端<br/>&nbsp;<br/>&nbsp;"]
        tx_content["<b>send_target()</b><br/>参数：sock, target, destination<br/>packet = <b>encode_target</b>(target)<br/>sock.sendto(packet, destination)<br/>返回：发送字节数"]
        tx_role ~~~ tx_content
    end

    subgraph RX[" "]
        direction LR
        rx_role["接<br/>收<br/>端<br/>&nbsp;<br/>&nbsp;"]
        rx_content["<b>receive_target()</b><br/>参数：sock<br/>packet, peer = sock.recvfrom(...)<br/>target = <b>decode_target</b>(packet)<br/>返回：(target, peer)"]
        rx_role ~~~ rx_content
    end

    TX ------>|"UDP 控制报文 · 目标9999"| RX

    style TX fill:#f8fafc,stroke:#94a3b8
    style RX fill:#f8fafc,stroke:#94a3b8
    classDef role fill:#1e3a8a,stroke:#1e3a8a,color:#f4fbff,font-family:Microsoft YaHei,font-size:24px,font-weight:900,line-height:26px,text-shadow:1.5px 2px 0 #5685c4,-webkit-text-stroke:0.3px #d8edff;
    class tx_role,rx_role role;
```

对应源码：[发送](examples/demo_udp_sender.py)、[接收](examples/demo_udp_receiver.py)、[UDP收发](src/rover/transport/udp_transport.py)、[控制编解码](src/rover/protocol/control_codec.py)。

#### 2.2.3 UDP目标驱动车辆模型

先在终端A运行：

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_vehicle
```

再在终端B运行`-m examples.demo_udp_sender`，完整命令见[2.2.1 同机单包UDP收发](#single-udp-demo)。初始位置由接收端的`VehicleState()`创建；
发送端只提供目标速度和朝向。

接收目标后以`0.02 s`推进50步，即1秒模拟时间，轨迹含初始帧共51个状态：

```text
states=51
start: x=0.0000m y=0.0000m
end: sim_t=1.00s x=1.7552m y=0.9589m
```

这是收到一条消息后的离线计算，1秒模拟时间可以很快算完。

### 2.3 持续控制与车端保护

#### 2.3.1 控制超时与定时运行

```powershell
.\.venv\Scripts\python.exe -m examples.demo_watchdog_loop
```

脚本构造一次`2.0 m/s、0 rad`目标，以`0.02 s`模拟步长运行；
约0.5秒后停车，约1秒后结束，停车后坐标不变。

| 时间变量 | 用途 |
| --- | --- |
| `accepted_at_s` | 最后接受有效控制的时刻，用于判断控制超时 |
| `started_at_s` | 程序启动时刻，用于计算总运行时长 |
| `wall_t` / `sim_t` | 实际经过时间 / 累计模拟时间；两者可能因调度不同 |

#### 2.3.2 持续接收、周期控制与故障锁存

先在终端A启动持续车端：

```powershell
.\.venv\Scripts\python.exe -m rover.vehicle.app
```

在终端B选择一种发送方式。单条目标用于观察接受一次后的超时停车：

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_sender
```

周期目标每约0.1秒一条，共20条：

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_stream_sender
```

比较两种方式时先重启车端，清除上一轮锁存。观察重点：

1. 首次目标被`accepted`后开始运动；新有效目标刷新接受时间。
2. 距最后接受已达0.5秒时停车并设置`fault_latched=True`；重发普通目标显示`ignored`，不能解除锁存。
3. 无包时返回`None`，坏包抛出`ValueError`并打印`rejected`；保护与仿真仍继续。车端每轮只推进一次。
4. `wall_t`包含首次控制前的等待；日志在本轮推进后打印，因此首条接受记录的坐标可能已非零。

发送日志的`1/20`表示发送进度，不是协议序号。车端用`Ctrl+C`退出。
本页时刻均受系统调度影响，不要求恰好在某个毫秒或固定终点停车。

<a id="telemetry"></a>

## 3. 遥测回传

### 3.1 三终端启动

三个终端按以下顺序启动，先结束旧车端和旧接收器：

| 终端 | 职责 | 命令 |
| --- | --- | --- |
| A | 接收遥测 | `.\.venv\Scripts\python.exe -m examples.demo_udp_telemetry_receiver` |
| B | 车辆仿真 | `.\.venv\Scripts\python.exe -m rover.vehicle.app` |
| C | 周期控制 | `.\.venv\Scripts\python.exe -m examples.demo_udp_stream_sender` |

C向B的`127.0.0.1:9999`发控制；B使用另一个Socket向A的`127.0.0.1:10000`回传实际位置、朝向、速度和故障标志。

### 3.2 观察与核对

- 首次控制前为原点、零速、未锁定；从未接受控制时，等待本身不触发当前锁存。
- C发送期间位置变化；C结束后B超时停车，A继续收到零速、已锁定状态。再次发送仍应被忽略。
- 保持B运行，只重启A，可以再次收到当前状态；若B已退出，只重启A会等待。
- B每次启动创建新的原点状态；显示端重启不清除车端故障。
- 遥测目标周期为`0.05 s`，终端A日志限速，不能用显示行数推算发送频率；遥测发送失败不停止车端保护循环。

无包`None`不代表全零状态；坏报文已被取出并抛出`ValueError`，程序可以继续处理后续报文。
命令行接收器没有过期提示，桌面窗口的过期提示见[4.1 启动与状态显示](#quick-start)。

<a id="three-terminal-flow"></a>

### 3.3 图2：三个终端怎样控制并回传状态

按C → B → A阅读；加粗为函数名，参数与变量分行，跨端箭头标明通道和端口。

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 380, "nodeSpacing": 22, "rankSpacing": 24, "padding": 10, "curve": "linear", "subGraphTitleMargin": {"top": 10, "bottom": 16}}}}%%
flowchart TB
    subgraph SG_C["<b>终端 C · 控制发送</b>"]
        direction TB
        c_target["构造：ControlTarget(...)<br/>变量：target"]
        c_send["<b>send_target()</b><br/>参数：sock, target, destination"]
        c_target --> c_send
    end

    subgraph SG_B["<b>终端 B · 车辆仿真与保护</b>"]
        direction TB
        b_receive["<b>try_receive_target()</b><br/>参数：sock<br/>接收变量：received / incoming"]
        b_guard["<b>update_control_guard()</b><br/>状态变量：guard"]
        b_step["<b>step_vehicle()</b><br/>控制记录：guard.last_accepted<br/>车辆状态：state"]
        b_telemetry["<b>send_telemetry()</b><br/>快照变量：snapshot（TelemetrySnapshot）"]
        b_receive --> b_guard --> b_step --> b_telemetry
    end

    subgraph SG_A["<b>终端 A · 遥测接收</b>"]
        direction TB
        a_receive["<b>try_receive_telemetry()</b><br/>参数：sock<br/>接收变量：snapshot / peer"]
        a_display["显示变量：snapshot.state<br/>位置、朝向、速度与故障位"]
        a_receive --> a_display
    end

    SG_C ---->|"控制 UDP 9999"| SG_B
    SG_B ---->|"遥测 UDP 10000"| SG_A
```

A看到的`peer`属于车端遥测Socket，与C的控制来源端口不同。
对应源码：[车辆运行环](src/rover/vehicle/app.py)、[保护状态](src/rover/vehicle/control_guard.py)、[遥测编解码](src/rover/protocol/telemetry_codec.py)。

<a id="desktop-console"></a>

## 4. 桌面控制台

<a id="quick-start"></a>

### 4.1 启动与状态显示

本节复现早期二维双终端示例。桌面 A 接替上一节的遥测 A 和发送 C，与车端 B 配合。
先退出旧程序，避免端口冲突及多个控制源覆盖目标。

终端A打开桌面：

```powershell
.\.venv\Scripts\python.exe -m rover.desktop.app
```

终端B在另一个终端运行车端：

```powershell
.\.venv\Scripts\python.exe -m rover.vehicle.app
```

只启动A时显示“等待遥测”，没有车辆；B启动后出现原点车辆并显示“遥测可用”。
约1秒无合法遥测后提示“遥测过期”，保留最后车辆、轨迹和读数；它们此时仅代表最后收到的状态。

`status`表示遥测情况，`fault_latched`来自车端保护，`control_status`表示本地发送情况，三者独立。
本节的默认教学模式使用本机回环地址。安全模式的地址配置见[7.3.1 虚拟局域网联调](#vmware-lan-acceptance)。

### 4.2 地图、轨迹与坐标

#### 4.2.1 地图与运行轨迹

`TrajectoryHistory`保存最多1000个世界坐标位置，只跳过相邻重复；A→B→A仍保留。
合法遥测包逐个传给地图，历史仍按世界坐标保存。窗口尺寸或视野改变时根据当前比例和偏移换算像素。

绘制时先画轨迹，再平移和旋转车头，避免整条轨迹跟着车辆转动。
拖拽地图平移，滚轮以光标为中心缩放。工具栏也可缩放、定位车辆和清除轨迹。清除后以最后上报的位置作为新轨迹的起点。

<a id="vehicle-motion-coordinates"></a>

#### 4.2.2 车辆运动与画布坐标

沿图阅读：车端推进世界状态 → 按期限采样并回传遥测 → 桌面逐包保存 → Qt读取缓存并绘制。
`poll_telemetry()`对每个合法包调用`map.set_state(latest.state)`；后者依次保存最新状态、按规则维护世界轨迹、请求重绘。
侧栏只取本轮最后一个合法快照；多个重绘请求可能合并，因此收包、记录轨迹与绘图不是一一对应。[Qt重绘调度说明](https://doc.qt.io/qt-6/qwidget.html#update)

蓝色实线表示调用/执行顺序，灰线表示数据保存/读取，青色虚线表示Qt稍后调度。
世界位置用米，朝向用弧度。画布原点在左上，世界原点在默认视野中映射到地图中心。
`screen_point()`调用`world_to_screen()`执行公式，再将返回像素二元组包装成`QPointF`；轨迹与车辆位置分别复用此换算。
世界+Y向上、画布+Y向下，因此像素Y和绘制角度需转换；重绘只读缓存，不推进车辆或追加轨迹。

[![车辆运动、世界坐标与画布显示的关系](reference_image/diagrams/04-vehicle-motion.svg)](reference_image/diagrams/04-vehicle-motion.svg)

[可缩放SVG](reference_image/diagrams/04-vehicle-motion.svg) · [高清PNG](reference_image/diagrams/04-vehicle-motion.png)

对应源码：[运动模型](src/rover/core/vehicle_model.py)、[应用目标](src/rover/core/control_target.py)、[运行组合](src/rover/vehicle/vehicle_runtime.py)、[坐标换算](src/rover/desktop/map_geometry.py)、[地图绘制](src/rover/desktop/desktop_map.py)。

<a id="desktop-control-acceptance"></a>

### 4.3 数值控制与八步验收

输入朝向使用度，发送前转为弧度；只编辑输入不会改变已应用目标。

| 操作 | 行为 |
| --- | --- |
| 开始／应用 | 保存当前输入，立即发送并继续周期发送 |
| 正常停车 | 正在发送时改发零速目标，保留已应用朝向；未发送或已停发时不启动发送 |
| 停止发包 | 停止控制发送，遥测接收继续；车端按最后有效控制计时停车 |
| 关闭 | A用窗口“×”，B在终端按Ctrl+C |

2026-11-11用户已完成以下真实A＋B验收：

| 步骤 | 操作与已确认结果 |
| --- | --- |
| 1 | 只有A时等待；B启动后原点车辆、遥测可用、未锁定。 |
| 2 | 设1.0 m/s、45°并应用，车辆向右上移动，朝向显示约0.785 rad。 |
| 3 | 正常停车，速度为0、位置保持；保护未锁定，遥测仍可用。 |
| 4 | 重新设1.0 m/s、0°并应用，车辆恢复向右运动。 |
| 5 | 停止发包，距最后接受控制约0.5秒后停车锁存，遥测仍可用。 |
| 6 | 锁定后重新应用，B打印ignored，位置不变；随后停止发包。 |
| 7 | 结束B，约1秒后A提示遥测过期，车辆、轨迹和最后读数保留。 |
| 8 | 关闭旧A/B后重启，端口正常释放，新车端原点等待，桌面不自动发送。 |

故障锁存后，普通目标及正常停车都不能解除锁存。
重新演示应先退出旧A再重启B，避免旧A的周期目标被新车端接受。
此基础示例可用窗口「×」退出。带 TLS 会话的桌面端及重连后的使能步骤见 [正式桌面联调](#secure-desktop-local-acceptance)。

<a id="desktop-ui-flow"></a>

#### 4.3.1 图3：桌面数值控制与遥测关系

按A发送 → B计算并回传 → A显示阅读；上下两个A属于同一个桌面进程。

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 380, "nodeSpacing": 22, "rankSpacing": 24, "padding": 10, "curve": "linear", "subGraphTitleMargin": {"top": 10, "bottom": 16}}}}%%
flowchart TB
    subgraph DESKTOP_TX["<b>桌面 A · 控制发送</b>"]
        direction TB
        tx_input["输入控件：speed_input / heading_input"]
        tx_target["<b>start_control()</b><br/>保存变量：current_target（ControlTarget）"]
        tx_send["<b>send_control() → send_target()</b><br/>发送参数：control_sock, current_target,<br/>control_address"]
        tx_input --> tx_target --> tx_send
    end

    subgraph VEHICLE["<b>车端 B · 控制／遥测</b>"]
        direction TB
        car_receive["<b>try_receive_target()</b><br/>参数：sock<br/>接收变量：received / incoming"]
        car_step["<b>update_control_guard() / step_vehicle()</b><br/>状态变量：guard / state"]
        car_send["<b>send_telemetry()</b><br/>参数：telemetry_sock, snapshot,<br/>telemetry_address"]
        car_receive --> car_step --> car_send
    end

    subgraph DESKTOP_RX["<b>桌面 A · 遥测接收</b>"]
        direction TB
        rx_receive["<b>poll_telemetry() → try_receive_telemetry()</b><br/>收包参数：self.sock<br/>接收变量：latest / peer"]
        rx_display["<b>map.set_state()</b><br/>参数：latest.state<br/>界面变量：values / status"]
        rx_receive --> rx_display
    end

    DESKTOP_TX ---->|"控制 UDP 9999"| VEHICLE
    VEHICLE ---->|"遥测 UDP 10000"| DESKTOP_RX

    classDef desktop fill:#e0f2fe,stroke:#0284c7,color:#0f172a;
    classDef vehicle fill:#dcfce7,stroke:#16a34a,color:#14532d;
    class tx_input,tx_target,tx_send,rx_receive,rx_display desktop;
    class car_receive,car_step,car_send vehicle;
```

### 4.4 关键实现要点

#### 4.4.1 三种数据

| 数据 | 变量 | 改变时机 |
| --- | --- | --- |
| 输入草稿 | `speed_input / heading_input` | 编辑数值时改变 |
| 已应用目标 | `current_target` | 点击应用，或正在发送时执行正常停车 |
| 实际状态 | `state / latest.state / map.state` | 车端推进后回传，桌面使用收到的状态绘图 |

`sent`只是本机发送字节数，不是车端接收或执行确认。

#### 4.4.2 两个定时器与两个Socket

| 对象 | 配置与职责 |
| --- | --- |
| `self.timer` | 初始化启动，约20ms轮询遥测；每轮最多8次接收尝试 |
| `self.control_timer` | 初始不启动；应用后约100ms发送一次已应用目标 |
| `self.sock` | 监听本机10000端口，接收遥测 |
| `self.control_sock` | 使用临时源端口，向车端9999端口发送控制 |

`start_control()`先保存目标、启动控制定时器，再立即首发，因为`send_control()`会检查定时器是否活动。
收到合法遥测才刷新`last_received_s`；无包或坏包都不延长有效显示时间。

#### 4.4.3 FakeSocket测试

- 替换发生在创建窗口前，因此窗口的网络对象变为`FakeSocket`；Qt控件、信号、目标构造与JSON编码仍真实执行。
- `control("speed_input")`通过`getattr(window, ...)`读取窗口属性；它不在按钮内部寻找或创建输入框。
- `click()`触发真实信号并调用业务函数，`FakeSocket.sendto()`记录报文与地址供断言检查。
- `timeout.emit()`只手动调用一次回调，不证明实际经过100ms；真实UDP由传输测试和双进程联调验证。

对应源码：[桌面窗口](src/rover/desktop/app.py)、[桌面测试](tests/test_desktop_control.py)、[轨迹历史](src/rover/desktop/trajectory.py)、[UDP传输](src/rover/transport/udp_transport.py)。

<a id="desktop-ui-acceptance"></a>

### 4.5 U1 桌面操作与验收

地图和事件日志放在左侧。右侧依次显示车端遥测、TLS 管理连接和控制目标。目标输入与车端实测读数分别显示。遥测过期后，地图保留最后上报的车辆与轨迹，车速和保护状态标记为最后上报。安全模式按现有规则停止发包，遥测恢复后由操作者明确应用目标。

| 控件 | 安全模式下的使用条件 | 操作后核对 |
| --- | --- | --- |
| 开始／应用 | 会话处于可操作状态，遥测未触发停发，车端未锁存 | 桌面提交目标。以车端回传的速度和位置核对实际运动。 |
| 正常停车 | 已应用控制目标 | 保留已应用朝向并继续发送零速目标。确认遥测速度归零。 |
| 停止发包 | 正在控制车辆 | 结束周期发送。观察遥测中的零速及看门狗锁存状态。 |
| 急停 | 安全管理会话可操作 | 显示等待车端确认或车端已确认急停。核对遥测零速及锁存。 |
| 显式复位 | 会话可操作，当前无待发送目标 | 车端确认后等待新遥测。遥测确认解锁后才提示重新应用目标，车辆在此之前保持静止。 |

本地界面验收对照 `eb87428`。使用相同遥测序列查看 Windows 实窗的改版前后状态，检查了 `1140 × 740` 常规窗口及 `880 × 600` 紧凑窗口。合并前加入复位回复先于解锁遥测的回归用例，Windows Python 3.12.4 下 Qt 离屏全量回归 **392 项通过，退出码 0**。

公开对照使用同一组模拟遥测与测试操作员。 [改版前](reference_image/desktop/u1-before.png) · [改版后](reference_image/desktop/u1-after.png)

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -t . -q
```

Windows 本机回环联调使用正式车端、桌面安全控制线程和两路 UDP 遥测，验证了运动、正常停车、停发锁存、急停、复位、遥测中断及恢复、关窗撤销。其他截图与原始日志保存在本地 `local/u1-desktop/`，物理双机的现场证据仍按[高级版验收](#advanced-acceptance-status)收集。

<a id="desktop-graphical-connection"></a>

### 4.6 U2 图形化连接配置

以下步骤用于采用固定遥测地址的高级和专家模式。先在项目根目录启动对应模式的车端，保留车端终端，再打开桌面连接表单。采用账号注册和自动遥测的连接见 [4.8 二维用户版](#two-dimensional-user-edition)。

```powershell
# 车端窗口任选一种
# 高级模式
.\.venv\Scripts\python.exe -X utf8 -B -m rover.vehicle.app --secure --cert-dir '.\local\certs' --credentials-file '.\local\trusted_clients.json'
# 专家模式
.\.venv\Scripts\python.exe -X utf8 -B -m rover.vehicle.app --secure --expert-management --cert-dir '.\local\certs' --credentials-file '.\local\trusted_clients.json'

# 另开窗口，直接打开桌面连接表单
.\.venv\Scripts\python.exe -X utf8 -B -m rover.desktop.app --connect
```

高级车端显示 `Management TLS listening`，专家车端显示 `Expert management TLS listening`。两者共用默认端口。切换时先正常停车，再结束旧车端。直接连接但尚未启动车端时，桌面会显示「无法连接车端」。

1. 在表单选择与[正式车端](#secure-desktop-integration)一致的模式，填写车端地址、管理 TCP 端口和控制 UDP 端口。回环默认使用 `127.0.0.1`、`19177` 和 `9999`。
2. 填写桌面本机的遥测接收地址和端口，供车端投递。回环默认 `127.0.0.1:10000`。跨机时填写桌面接收接口，端口与车端的遥测目的端口一致。若多个车端进程共用一台电脑，为它们分配不同的遥测接收端口。
3. 选择车端项目 CA 的公开 `ca.pem`，输入实验账号与凭据。证书名称可留空自动匹配车端地址，默认回环用 `localhost`。跨机证书名称按[部署和证书说明](#vmware-lan-acceptance)核对。
4. 点击「连接」，等待 TLS 就绪和该车端的首条遥测。高级模式可显式应用目标。专家模式先申请控制权，再点「开始／应用」。
5. 点「断开」结束 TLS 和发包，原窗口仍可接收该车端遥测。再开「连接设置」可重新认证，凭据栏为空，旧目标已清除。行驶时先停车或断开，再进入连接设置。

勾选「保存连接配置」会把模式、地址、端口、证书路径和账号写到系统用户配置目录下的 `Rover/desktop-connection.json`。凭据每次在窗口中输入。图形连接使用已认证管理连接的车端 IP 作为控制目的地，并只接受来自该 IP 的遥测。切换前先结束旧控制台的管理连接和遥测监听。

| 界面提示 | 核对内容 |
| --- | --- |
| 无法连接车端 | 检查服务是否启动、车端地址、管理端口及网络 |
| 证书校验失败 | 检查公开 CA 和证书服务器名称是否匹配 |
| 认证被拒绝 | 核对账号与凭据 |
| TLS 握手失败或管理协议异常 | 核对连接端口与两端选择的安全模式 |

**本机证据（2026-11-23）**。Windows 11、Python 3.12.10，以 PR #35 的功能提交 `28ea698` 为基线。独立运行正式高级车端与专家车端，使用真实 TLS/UDP 和离屏 Qt。高级表单连接后观察到 `0.00 → 0.70 → 0.00 m/s`，断开后遥测继续，重连保持零速。分别输入错误证书名称、错误测试凭据和未监听的管理端口，界面显示对应提示。专家表单完成认证后显示待申请，车辆保持零速。专项 **85 项**、全量 **533 项**通过。截图和原始日志保存在本机 `local/u2-tests/loopback-20261123-021311741768/` 供核对。

**项目负责人手测（2026-11-23）**。在 Windows 本机用 `eeff448` 简单试跑高级和专家模式，反馈两种模式均正常。此轮记录为本机手动试跑。双端交接与物理双机现场用例详见集中验收。

[组员复跑清单](docs/team-acceptance.md#2-组内复跑) · [表单](src/rover/desktop/connection_dialog.py) · [配置读写](src/rover/desktop/connection_profile.py)

<a id="desktop-windows-starter"></a>

### 4.7 U3 二维启动、只读观察和 Windows EXE

使用 Windows 包时，解压整个 `RoverDesktop` 目录并双击 `RoverDesktop.exe`。开发环境可在项目根目录运行同一界面。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m rover.desktop.app --launcher
```

| 入口 | 操作与结果 |
| --- | --- |
| 本地模拟 | 自动启动本机二维虚拟车，等到遥测可用后应用目标。控制和遥测使用操作系统分配的回环端口。关窗结束该虚拟车，重新打开可启动新实例。日志保存在当前用户数据目录下的 `Rover/logs/`，路径可在状态说明的提示中查看 |
| 连接车端 | 按车端选择模式并导入公开 CA。高级和专家模式沿用 [U2 固定端口配置](#desktop-graphical-connection)。用户版的观察员和操作者都从这里登录，自动接收遥测。 [用户版部署](#two-dimensional-user-edition) · [公开配置模板](examples/desktop-connection.example.json) |
| 只读观察（手动遥测） | 接收车端预设的固定 UDP 遥测。在本机填 `127.0.0.1:10001` 时，车端需要启用 `--observer-host 127.0.0.1 --observer-port 10001`。 [遥测双发复现](#telemetry-observer-acceptance) |

**高级和专家模式的固定双路遥测。** 默认第一路发往 `127.0.0.1:10000`，`--observer-host` 和 `--observer-port` 指定第二路。第二路可以服务手动观察端，也可以服务专家模式的操作台 B。若 B 监听 `127.0.0.1:10002`，车端第二路也填这个端点。同机各窗口使用独立端口。用户版按登录会话自动登记各自的接收端点。 [两种模式的接入验收](docs/development-roadmap.md#multi-desktop-telemetry)

打包人员在 Windows 项目根目录执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\scripts\requirements-windows-build.txt
.\scripts\build_windows_desktop.ps1
```

输出为 `dist/RoverDesktop/`，交付时保留 EXE 旁的 `_internal/`。开发者可用 `-OutputDirectory` 生成另一个输出目录。组员可用该目录启动；连接已有车端时使用部署人员提供的连接包，并注册或登录。

**源码本机证据（2026-11-23）**。Windows 11、Python 3.12.10，离屏 Qt 通过启动界面进入三个角色。本地模拟连续两次观测到 `0.00 → 0.65 → 0.00 m/s`，停发后归零锁存并禁用应用，退出后控制端口可以立即重绑。高级连接通过 TLS 认证并保存公开配置，独立只读窗口收到 `0.00 → 0.80 → 0.00 m/s`。专项 77 项、全量 556 项通过。截图与原始日志见本机 `local/u3-tests/source-20261123-025436997/`。

**EXE 本机证据（2026-11-23）**。PyInstaller 6.22.3 生成的 Windows x64 包在项目目录外解压。在未继承 Python 或 Qt 开发路径的进程环境中，启动页两次打开并退出，Qt 和 Python 运行库从包内加载。打包后的本地模拟子进程完成 UDP 起步、停车与退出。压缩包及原始记录留在本机 `local/u3-tests/packaging-final/`。这条记录仅覆盖 Windows 本机解包测试。 [组员 EXE 验收 R06](docs/team-acceptance.md#2-组内复跑)

<a id="two-dimensional-user-edition"></a>

### 4.8 二维用户版注册、多桌面和车端管理

**本机复现。** 准备同一版本的两个 Windows 包，或从源码启动两个入口。Windows 发布包从车端界面[生成证书并导出连接包](#lan-connection-provisioning)。源码或手动部署还可按 [7.1.1 证书准备](#vehicle-certificate-setup)生成实验用证书。手动配置时，车端读取服务器证书和私钥，桌面导入同批生成的公开 `ca.pem`。本机可用默认地址 `127.0.0.1`，证书名称留空时按 `localhost` 核对。

| 从哪个程序开始 | 操作 |
| --- | --- |
| `RoverVehicleAdmin.exe` | 在局域网中按 [4.8.1](#lan-connection-provisioning) 检测地址、生成证书并导出连接包。已有匹配证书时也可选择包含 `server.pem` 和 `server.key` 的目录。选择账号库后点击「启动车端」。默认本机地址为 `127.0.0.1`，管理 TCP 为 `19177`，控制 UDP 为 `9999`。运行已有车端时，先正常停车并退出旧进程，或在双方界面填写另一组端口 |
| `RoverDesktop.exe` | 点「连接车端」，选择「用户版（自动遥测）」，导入车端连接包。手动配置时可填写车端地址和端口，并选择部署人员提供的公开 `ca.pem`。输入账号和至少 12 字符的凭据；首次点「注册账号」，然后重新输入凭据并点「连接」 |
| 车端授权与桌面驾驶 | 新账号是观察员。管理员输入账号，把角色更新为「操作者」。该账号重新登录后，可以先申请控制权，再应用目标。持有者有多个候选人时，可在「交接」中选择接收会话 |

**账号与会话。** Windows 默认账号库为 `%LOCALAPPDATA%\RoverVehicle\accounts.sqlite3`，实际路径以车端管理窗口为准。注册和角色存入 SQLite，关闭并重新启动车端后继续使用同一路径即可登录。角色变化会使旧会话退出，账号在重新登录后使用新角色。车端当前最多接受六个同时在线的已登录会话。

**遥测从哪里来。** 创建窗口时，桌面先打开 UDP 接收套接字，由系统分配端口。TLS 登录并建立会话后，桌面取得短期登记凭证，再从同一个 UDP 套接字发登记包。车端按实际收到的来源 IP 和端口回传遥测。车端表里的「已发送」表示车端 UDP 发送调用成功，桌面的「遥测可用」用于核对实际收到数据。点选会话可看近期事件。断开会清除原遥测登记，重连后新会话重新登记端点。

要观察用户版车端，在桌面启动页选择「连接车端」，用观察员账号登录「用户版（自动遥测）」。启动页的「只读观察（手动遥测）」用于接收预设目标的固定遥测。Windows 桌面会独占自己的 UDP 监听端口，监听地址与已有窗口重叠时会提示监听失败。

**多候选交接。** 注册三个操作者 A、B、C 和一个观察员，并确认四条会话均收到遥测。A 申请控制权并应用目标，再点「交接」选择 C。车端确认零速后授予 C，C 显式应用才起步。只有一名候选人时，交接按钮会直接发起交接。观察员可跟随车辆状态和轨迹，交接资格由车端根据角色和遥测登记裁决。

<a id="user-edition-runtime-map"></a>

#### 图 13 二维用户版运行关系

[![图 13：用户版 TLS 登录、UDP 自动登记和遥测分发，及角色、交接和断开清理](reference_image/diagrams/13-user-edition-runtime.png)](reference_image/diagrams/13-user-edition-runtime.svg)

点击图片可放大。观察员和操作者共用登录及遥测路径，车端按会话分别登记端点、分发遥测和裁决控制资格。 [图 13 生成源](reference_image/diagrams/render_user_edition_runtime.py)

源码复现可用 `python -m rover.vehicle.admin_app` 和 `python -m rover.desktop.app --launcher`。Windows 打包使用同一脚本分别执行两次：

```powershell
.\scripts\build_windows_desktop.ps1 -OutputDirectory '.\dist\user-edition'
.\scripts\build_windows_desktop.ps1 -VehicleAdmin -OutputDirectory '.\dist\user-edition'
```

**Windows 本机证据（2026-11-23）**。使用实际车端管理界面启停、浏览会话及更新 SQLite 角色。三位操作者和一位观察员经 TLS 登录，四个窗口的 UDP 接收端口由系统分配。A 从 B、C 中选择 C，车端归零后由 C 显式应用再起步。B 重连的遥测端口从 `57095` 变为 `57100`。该阶段全量 **590 项**通过。该阶段的两个 Windows 包均在项目目录之外通过启动参数冒烟检查。原始记录见本机 `local/u3-tests/product-final-20261123-044308509/`。 [组员复跑 R07](docs/team-acceptance.md#2-组内复跑)

<a id="lan-connection-provisioning"></a>

#### 4.8.1 局域网地址、证书和连接包

| 位置 | 操作 |
| --- | --- |
| 车端管理 | 让车端处于停止状态，点「检测本机 IP」，选择两台电脑互访时使用的网卡地址。点「生成／更新证书」，等证书目录自动填入后，启动车端。车端管理窗口重开后可以再次选择 IP 并点更新，同一 IP 的有效证书会复用。 |
| 连接包 | 点「导出连接包」，保存 `.rover-connection.json`，通过可信渠道交给队友。文件只含车端地址、端口、校验名称和公开 CA。车端窗口显示可复制的公开 CA SHA-256 指纹。 |
| 桌面端 | 在「连接到车端」点「导入连接包…」。首次信任或 CA 更换时，核对车端公布的指纹再确认。随后输入账号凭据并连接。需要下次自动填表时勾选「保存连接配置」。 |

图形签发首次在车端应用数据目录创建一套部署 CA，在 Windows 默认位于 `%LOCALAPPDATA%/RoverVehicle/tls`。以后换 IP 时沿用这份 CA 签发匹配新地址的服务器证书，队友导入更新后的连接包可复用已接受的 CA。以前用脚本独立创建的实验 CA 切换到图形签发时，桌面需要确认一次新的部署 CA。

本阶段以能互访的局域网为交付和验收范围。IP 检测显示的是本机可监听的地址。换到家庭 Wi-Fi 或另一部手机热点后，让桌面端和车端接入能互访的网络。同一校园 Wi-Fi 可能分配不同子网，也可能限制设备互访。先从桌面侧检查管理 TCP，再分别检查动态 UDP 遥测登记和控制 UDP。 [同热点实测与防火墙排查](docs/team-acceptance.md#physical-user-edition-lan-20261123)

Windows 车端管理包内置 OpenSSL 3 签发工具。构建时脚本可寻找 Git for Windows 的 OpenSSL，或用 `-OpenSsl` 指定可执行文件。源码运行可从 PATH 找 OpenSSL 3，也可设置 `ROVER_OPENSSL` 指向它的绝对路径。

**Windows 本机验证（2026-11-23）。** 离屏全量回归 625 项通过，两个 Windows 包均通过目录外启动参数检查。用车端包内的 OpenSSL 在中文路径下为两个测试 IPv4 签发不同服务器证书，以同一个公开 CA 分别完成 TLS 内存握手和连接包往返校验。

<a id="lan-firewall-setup"></a>

**Windows 车端启动时配置局域网访问。** 使用发布包的 `RoverVehicleAdmin.exe` 监听具体的私有局域网 IPv4 时，点「启动车端」会检查规则。如果需要配置入站权限，窗口会说明放行范围，由部署人员确认后通过一次 Windows 管理员授权。允许范围为当前车端 EXE、同一子网、当前网络配置文件、实际管理 TCP 端口和车端 UDP。UDP 规则覆盖控制端口和由系统分配的遥测登记端口。

规则有效时，后续启动直接复用。专用网络下相同 EXE 路径和管理端口的规则可随局域网地址更新复用。公用网络下的规则还限定所选车端地址。换 EXE 路径、管理端口或公用网络条件后，程序会重新核对。桌面端继续导入连接包并登录。Windows 防火墙保持启用，设备间能否互访仍由实际网络决定。 [Windows 防火墙应用规则](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/rules#applications-rules)

Windows 本机离屏全量回归 639 项通过。已通过实际 Windows 只读接口核对当前网络配置与规则状态。规则添加、复用、取消授权和部分失败回滚的验证使用替身，覆盖了程序决策和规则处理逻辑。

<a id="desktop-2d-driving"></a>

### 4.9 U4/U5 二维驾驶

在启动页选择「本地模拟」，或用操作者账号连接更新后的「用户版（自动遥测）」车端。用户版先申请控制权，可勾选「操纵期间自动续期」连续驾驶。选择「二维驾驶」，点击「开始／应用」启用摇杆和踏板。界面显示输入百分比，实际速度、朝向和轨迹由车端遥测更新。

| 操作 | 车端与界面反应 |
| --- | --- |
| 拖动方向摇杆，或按住 `A`／`D` | 分别向左／右转。摇杆中央有 8% 死区，松手回中，车保持当前朝向继续行驶 |
| 拖动油门，或按住 `W` | 车逐步加速，松开后滑行减速。可边按键边用鼠标转向 |
| 拖动刹车，或按住 `S` | 刹车优先，车减速至零。「正常停车」和窗口失焦提交全力制动并暂停驾驶，重新操作需再点「开始／应用」 |
| 急停、控制超时或断开 | 按车端既有保护规则停车，急停和看门狗超时锁存。重新连接或显式复位后维持静止，需按模式重新申请并应用 |

**输入和准入。** `drive_input` 中的 `throttle` 和 `brake` 为 `0–1`，`steering` 为 `−1–1`，其中正值向左。车端对驾驶输入和 `speed_mps`／`heading_rad` 数值目标分别解码，混用两种字段会被拒绝。高级和专家可沿用数值控制。用户版由 TLS 状态的 `drive_input_supported` 字段声明驾驶能力，界面只向已登录操作者显示驾驶选项。沿用 HMAC、短窗、序号与授权代次检查，回传平面位置、朝向、实测速度和保护状态。 [控制报文](src/rover/protocol/control_codec.py) · [驾驶模型](src/rover/core/driving.py)

<a id="two-dimensional-driving-flow"></a>

#### 图 14 二维驾驶运行链路

[![图 14：驾驶输入经过本地或安全 UDP 控制、车端保护和固定步长运动，再以遥测回到桌面](reference_image/diagrams/14-2d-driving-flow.png)](reference_image/diagrams/14-2d-driving-flow.svg)

点击图片可放大。沿主线可查看摇杆和踏板输入如何驱动车辆加速、滑行与制动，沿保护分支可核对故障停车和恢复条件。 [图 14 生成源](reference_image/diagrams/render_2d_driving_flow.py)

**固定输入复现（Windows PowerShell）**

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m examples.demo_2d_driving --output-dir '.\local\u5-tests\profile-01'
```

平地步长为 20 ms，前进速度上限 2.0 m/s，满油门加速度 1.2 m/s²，滑行减速度 0.30 m/s²，满刹车减速度 2.4 m/s²。满舵曲率为 `0.8 m⁻¹`，方向变化随行驶距离积累，静止时朝向保持。普通踩刹车按模型减速，急停和看门狗沿用车端立即归零及锁存规则。

固定输入产生 281 条样本。满油 1.80 s 后为 2.000 m/s，再滑行 1.00 s 后为 1.700 m/s。全力制动距离为 0.6021 m，0.72 s 时首次采样到零速。模拟计时以固定步长为准。每次复跑请选一个新目录，程序会生成 `driving-profile.csv` 和 `driving-profile.svg`。

[![二维驾驶固定输入的速度和加速度曲线](reference_image/diagrams/u5-driving-profile.png)](reference_image/diagrams/u5-driving-profile.svg)

[固定输入 CSV](reference_image/diagrams/u5-driving-profile.csv) · [曲线生成入口](examples/demo_2d_driving.py)

**Windows 本机验收（2026-11-23）**。实际车端管理窗口、TLS 和 UDP 跑通操作者加速与转向、观察员同步收遥测、松油滑行、踩刹车、停发看门狗、急停、显式复位和驾驶中断开。用 Qt 窗口失焦事件验证制动与重新应用。另用本地模拟子进程验证起步、正常停车和关窗退出。全量 612 项通过。本机证据存于 `local/u3-tests/driving-2d-20261123-062938657/`，固定输入数据与曲线存于 `local/u5-tests/profile-20261123-062656086/`。 [组员复跑 R08](docs/team-acceptance.md#2-组内复跑)

负责人对 `9960002` 反馈本轮检测通过。

<a id="network-layers"></a>

## 5. 协议分层、TCP 分帧与 TLS 会话

本章按早期实现顺序保留报文演进和测试过程。正式二维车端的安全模式使用带控制窗口的 UDP v2，专家及二维用户版使用带授权代次的 UDP v3。三维房间沿用专家控制权及签名 UDP v3，并使用单独的账号和房间消息。 [现行三维协议](docs/runtime-reference.md#tianmen-lan-protocol)

### 5.1 分层、控制信封与基础保护

#### 5.1.1 分层职责

##### 图5：各层实际用了什么

OSI七层用于理解职责，TCP/IP用于描述本项目采用的实际通信结构。
高级与专家属于项目验收阶段，分层图用于对照不同网络功能的职责。
本项目在应用代码中承担消息语义、数据表示和会话管理功能；不能把写了`session_id`直接当作独立实现了OSI的L5。[分层与应用内会话功能的说明](https://docs.oracle.com/cd/E19504-01/802-5886/intro-45828/index.html)。
图 5 保留 2026-11-16 的分层阶段快照，区分当时已使用、开发中、系统提供及跨机待验的能力。后续安全运行结构见 [图 10](#advanced-runtime-map)和[图 11](#expert-authority-flow)。

[![本项目网络协议分层与实现状态](reference_image/diagrams/05-network-layers.svg)](reference_image/diagrams/05-network-layers.svg)

[可缩放SVG](reference_image/diagrams/05-network-layers.svg) · [高清PNG](reference_image/diagrams/05-network-layers.png)

#### 5.1.2 控制信封与车端准入

`ControlCommand(session_id, seq, target)`复用现有`control_codec.py`，把会话标识、报文序号与运动目标组合起来。

##### 报文格式与编解码

早期数值控制的编解码基线共 40 项（旧格式 19 项、会话格式 21 项），覆盖往返、运动值与元数据校验、1200 字节边界、严格版本类型及格式互拒。后续驾驶输入见 [4.9 输入和准入](#desktop-2d-driving)。

新解码器先检查原始`bytes`长度，再进行UTF-8解码和JSON解析：超限已违反约定，无需再创建字符串与对象。限制按字节而非字符或字典字段数计算；先解析再检查仍能判定长度，但解析开销已经发生。超限且同时无法解析时，优先报告长度错误。

早期会话控制信封的 v1 JSON 载荷如下。

```json
{
  "version": 1,
  "type": "control_command",
  "session_id": "session-a",
  "seq": 12,
  "speed_mps": 2.0,
  "heading_rad": 0.5
}
```

格式要求：版本为整数1，类型为`control_command`；会话标识为非空且非纯空白字符串；序号为非负整数，布尔值不作为整数接受；运动值须为可表示成有限float的int/float。整条UTF-8载荷最多1200字节。

- `session_id`区分哪次控制会话，不是密码或源端口；内部登记、使能和关闭操作见[会话登记、使能与关闭](#control-session-lifecycle)。
- `seq`对同一会话中的新报文递增，即使目标值相同。它为后续重复/乱序判断提供依据，不要求保存或执行每一条；序号较大也不等于报文足够新鲜；比较须结合已确认有效的所属会话，不能把不同会话的序号混用。

<a id="control-admission"></a>

##### 车端准入与超时保护

`control_guard.py`新增`update_command_guard()`，对解码后的`ControlCommand`判断是否接受；它不收包，也不推进车辆位置。

| 车端状态字段 | 含义 |
| --- | --- |
| `session_id` | 车端当前登记的会话。早期单元测试直接构造，正式联机由认证后的管理连接申请。 |
| `enabled` | 是否明确允许控制，默认`False`；已使能也可以接受合法零速目标，不表示必须运动。 |
| `enabled_at_s` | 本次使能的车端单调时刻；首条有效命令被接受前的超时起点，重复使能不刷新。 |
| `last_seq` | 最后实际接受的序号；`None`表示尚无历史，`0`是有效序号。 |
| `last_accepted` | 当前可执行的目标与本地接受时刻；`None`表示当前没有有效执行记录。 |
| `fault_latched` | 故障是否锁存；普通新命令不能解除锁存，单独打开使能位也不能绕过。 |

新入口按以下顺序处理：

1. 调用`update_control_guard(guard, now_s=now_s)`复用保护检查，省略`incoming`，不提前接受命令。已有锁存直接返回；否则先选计时起点：已有`last_accepted`时用`accepted_at_s`，否则已使能时用`enabled_at_s`；未使能且没有接受记录时正常等待，不计时。
2. 已使能却没有任何计时起点，或`now_s - 起点 >= 0.5 s`时，先锁存故障、撤销使能并清空`last_accepted`，保留会话、序号及使能起点，然后返回；同一轮到达的新命令也不能刷新到期记录。
3. 保护通过后，检查有无新命令、是否使能、会话是否匹配、序号是否比本会话最后接受的大。允许跳号，拒绝重复或倒退；使能只是准入条件之一。
4. 全部通过后才创建`AcceptedTarget`，用`replace()`同时保存目标、`accepted_at_s`与`last_seq`。首包之后改用接受时刻计时；被拒绝的命令不刷新记录。

`enabled_at_s`和`accepted_at_s`保存发生事件时的车端单调时刻，`now_s`是每次调用传入的当前检查时刻，不是状态字段；运行时须使用同一单调时钟。`0.0`是合法时刻，应以`is None`判断有无起点；首次检查已越过期限也会锁存。

`incoming=None`只表示本轮没有新命令，未超时时旧目标仍有效；`last_accepted=None`表示当前没有可执行记录，可能仍在等待首包。车辆执行层的`target_for_tick()`此时选择零速目标。若已使能、没有接受记录且`enabled_at_s=None`，则属于上面的缺失起点情况。

<a id="control-session-lifecycle"></a>

##### 会话登记、使能与关闭

以下是供可信管理上下文调用的内部纯状态接口，不收发报文，也不完成认证；`session_id`匹配只表示与当前登记一致。
`open_control_session()`登记调用方提供的 ID。早期测试使用 `session-a/b` 等固定样例。正式会话的生成、回复及连接绑定见 [TLS 会话](#tls-certificates)。


| 操作 | 条件与状态转换 | 重复或不匹配时 |
| --- | --- | --- |
| `open_control_session(guard, session_id)` | 登记会话ID，保留其余状态；从初始或已关闭状态打开时仍未使能，不生成目标，也不解除故障。 | 同ID重复调用状态值不变；已有其他ID时抛出`ValueError`，不能覆盖。 |
| `enable_control_session(guard, now_s)` | 必须已有会话且未锁存故障；设置`enabled=True`和`enabled_at_s=now_s`，不创建接受记录，尚无目标时开始等待首包。 | 缺少会话或已有故障时抛出`ValueError`；重复使能保留原起点和控制记录。 |
| `close_control_session(guard, session_id)` | 清空会话、目标、序号和使能起点，撤销使能，保留`fault_latched`。 | 当前登记为其他ID时抛出`ValueError`；已关闭时重复调用，关闭后的状态值不变。 |

因此，关闭A再打开B后，B必须重新使能才能接受自己的`seq=0`；A的旧包在关闭后、B未使能及已使能时都不能恢复控制。

状态为不可变数据；`replace()`返回新状态，调用方须采用并继续传递返回值，例如`guard = close_control_session(guard, session_id="session-a")`。测试保留`before`用于比较原状态未变；它是旧快照，不是另一个待关闭的资源。

控制保护模块28项测试按职责独立组织：旧目标入口3项、控制信封准入8项、内部会话状态17项。覆盖序号0及跳号、未使能/错会话/重复乱序拒绝、无包未到期、故障优先、登记/使能/关闭的拒绝与幂等、首包到期、接受后切换计时起点、缺失起点，以及关闭A后重新使能B的完整状态链路。
对应源码：[准入与保护](src/rover/vehicle/control_guard.py)、[保护测试](tests/test_control_guard.py)、[有效目标选择](src/rover/vehicle/control_watchdog.py)。

##### 运行模式与报文准入

正式车端根据启动参数选择报文入口。上文的 `update_command_guard()` 是会话和序号的基础准入，后续窗口或授权检查通过后会复用它。

| 运行模式 | `incoming` 的内容 | 处理函数 |
| --- | --- | --- |
| 默认 UDP 示例 | `ControlTarget`，速度和朝向 | `update_control_guard()` 接受目标并处理超时锁存。 |
| `--secure` | UDP v2，带会话 ID、序号、有效窗口和 HMAC | `update_windowed_command_guard()` 按会话、使能、窗口和序号准入。 |
| `--secure --expert-management` | UDP v3，增加授权代次 | `update_expert_command_guard_with_reason()` 加入当前授权的校验。三维运输使用该机制及自己的驾驶载荷。 |

`update_command_guard()`内部先调用`update_control_guard()`做公共超时检查，随后做会话和序号审查。只有通过的报文才更新接受时间与`last_seq`。

本机双终端已实测 TLS 认证、申请会话、使能后发送 UDP 的`seq=0～9`，遥测确认速度达到 1.0 m/s。最后一条指令在 4.125 s 被接受，4.625 s 停车并锁存故障，间隔 0.500 s。再次使能被拒绝，连接断开后会话登记清空。

### 5.2 管理消息与本机TCP

<a id="management-message-codec"></a>

#### 5.2.1 管理请求与回复编解码

`management_codec.py`已完成`open_session`请求和`session_opened`成功回复的JSON编解码，17项模块测试通过，覆盖消息头、必填字段、ID格式、编解码两端4096字节正文上限，以及畸形输入拒绝和后续独立调用。大小限制按完整JSON正文的UTF-8字节计算，不含应用记录的4字节长度头；解码时先检查长度，再解析正文。这些函数已用于本机TCP管理演示，负责数据格式。正式会话生成、登记及认证由后续管理逻辑完成。

早期管理编解码先实现两种会话消息，两者的 `version` 均为严格整数 `1`。

| 消息 | 数据与职责 | 编解码入口 |
| --- | --- | --- |
| `open_session` | `OpenSessionRequest(request_id)`申请建立会话，此时尚无`session_id`。 | `encode_open_session_request()` / `decode_open_session_request()` |
| `session_opened` | `SessionOpened(request_id, session_id)`携带成功回复；回复应回显对应申请的编号，实际匹配由后续管理逻辑完成。 | `encode_session_opened()` / `decode_session_opened()` |

`request_id`必须为非负整数，允许`0`，拒绝布尔值；`session_id`必须为非空白字符串，编解码保留原值。`_encode_management_message()`、`_decode_management_message()`共用JSON与大小处理，两个ID校验函数共用字段规则。对应源码：[管理消息](src/rover/protocol/management_codec.py)、[管理消息测试](tests/test_management_codec.py)。

<a id="encapsulation-and-framing"></a>

#### 5.2.2 图6：上层定义消息，下层负责承载

老师课堂中的HTTP → TCP → IPv4 → Ethernet示意，展示了逐层封装：下层将来自上层的字节放入自己的Data/Payload，再添加本层需要的信息。图6用本项目的管理JSON替代HTTP；各层有自己的头部，应用消息、TCP段、IP包和链路帧之间没有固定的一一对应关系。

[![应用消息边界与网络逐层封装](reference_image/diagrams/06-encapsulation.svg)](reference_image/diagrams/06-encapsulation.svg)

[可缩放SVG](reference_image/diagrams/06-encapsulation.svg) · [高清PNG](reference_image/diagrams/06-encapsulation.png) · [文字与布局生成源](reference_image/diagrams/render_encapsulation.py)

TCP与UDP都自带传输层协议头，由系统协议栈处理。现有控制与遥测的载荷路径是**自定义消息 → JSON文本 → UTF-8字节 → UDP/IPv4**；`sendto(packet, address)`中的IP与端口交给操作系统处理，不是编码器写进JSON的字段。本项目一条JSON对应一份UDP数据报，接收容量足够时`recvfrom()`保留该数据报的边界，因此不额外添加应用消息长度前缀。UDP不保证送达、顺序或去重。[UDP标准](https://www.rfc-editor.org/rfc/rfc768.html)

TCP向应用提供有序字节流，一次读取可能只有半条消息，也可能包含多条消息。本机TCP管理演示采用**4字节无符号大端正文长度N + N字节正文**；`N = len(payload)`只计算JSON正文的UTF-8字节，不含前缀自身4字节，正文上限沿用4096字节。接收方须先累计满4字节读出N，再累计正文；长度头本身也可能分次到达。

`encode_open_session_request(request)`生成JSON正文`payload`。`encode_record(payload)`添加4字节长度头`header`，返回应用记录`record`，头部字节数由`RECORD_HEADER_BYTES`给出。`send_record()`调用`sendall()`写入已连接的TCP Socket。应用记录由Python代码组织，TCP协议由操作系统处理。链路层继续使用Ethernet frame这个名称。接收端逐条还原正文的过程见[图7](#tcp-record-receive)。

图中的以太网头和FCS由系统、驱动与网卡处理；`127.0.0.1`回环不经过真实以太网，不作为已完成局域网实验的证据。[主机回环规定](https://www.rfc-editor.org/rfc/rfc1122.html#section-3.2.1.3)

课程衔接：CS370/SE370第一讲第15、17、20页（PDU与封装），第二讲第56—57页（以太网framing），第五讲第9页及第33页（TCP/UDP首部；UDP所在PDF页序为32）。TCP字节流不保留应用消息边界的例子见课程教材第6.5.2节、印刷第560页、图6-35。

<a id="tcp-record-receive"></a>

#### 5.2.3 图7：TCP接收端怎样拼出一条记录

[![TCP读取、应用记录组装、装配期限与EOF](reference_image/diagrams/07-tcp-record-receive.svg)](reference_image/diagrams/07-tcp-record-receive.svg)

[可缩放SVG](reference_image/diagrams/07-tcp-record-receive.svg) · [高清PNG](reference_image/diagrams/07-tcp-record-receive.png) · [生成源](reference_image/diagrams/render_tcp_record_receive.py)

图7沿用图6里的`hello`字节示例。从调用方传入的`sock`和`record_timeout_s`读起，沿箭头查看每个返回值。`_recv_chunk(sock, deadline_s)`返回`chunk`，同一个`TcpRecordBuffer`再用`feed(chunk)`切出完整的`record`。`decode_record(record)`返回一条`payload`，`feed()`返回本批的`payloads`列表。`yield from payloads`把正文逐条交给连续的`next()`调用。实际管理正文由调用方交给相应的JSON解码器，例如`decode_open_session_request(payload)`。

设置`record_timeout_s`后，装配期限从读到当前记录的首批字节时起算。每次继续读，`_recv_chunk()`取剩余期限与原Socket超时中较短的值，读取结束后恢复原设置。收到Socket EOF后，`iter_records()`调用`finish()`检查头部或正文是否截断。

单条记录编解码的9项测试覆盖多字节长度、1/4096字节合法边界、短头部、零长度或超限声明以及正文长度不符。加上缓冲行为后，TCP应用记录15项通过，TCP传输7项通过。双终端已在`127.0.0.1:19176`实测管理请求与回复共用一条TCP连接，回显`request_id=7`、返回固定演示ID `demo-session`，然后正常到达EOF。[TCP应用记录](src/rover/transport/tcp_records.py) · [TCP传输](src/rover/transport/tcp_transport.py) · [记录测试](tests/test_tcp_records.py) · [传输测试](tests/test_tcp_transport.py)

<a id="protocol-regression"></a>

#### 5.2.4 A03 协议边界回归

管理 JSON 正文上限为 4096 字节，TCP 管理记录另有 4 字节长度头。控制和遥测 UDP 消息分别限制为 1200 字节。2026-11-22 在 `7232cd2` 基线上的工作区复跑 8 个协议相关测试模块，**118 项通过**。覆盖合法边界、非法字段与编码、分段读取、截断和组帧超时，以及有效的管理请求与回复在本机 TCP 上往返。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest -v tests.test_management_codec tests.test_tcp_records tests.test_tcp_transport tests.test_management_connection tests.test_control_codec tests.test_windowed_control_codec tests.test_telemetry_codec tests.test_windowed_vehicle_app
```

结果记录于 `local/a-tests/a03/protocol-regression-b9152b56.txt`。这批证据来自编解码、传输和车端单步测试。跨系统正式车端拒绝异常消息后持续服务属于独立的验收项。 [高级版验收矩阵](#advanced-acceptance-status)

<a id="tls-certificates"></a>

### 5.3 TLS 握手、认证与会话

#### 5.3.1 证书、握手与身份认证

##### 证书文件与常见缩写

车端使用`server.pem`（服务器证书）和`server.key`（服务器私钥）参与握手。桌面端用`ca.pem`验证车端证书的签发链，并核对证书中的服务名称`localhost`。

| 术语 | 全称与在本章的用途 |
| --- | --- |
| TLS / SSL | TLS 是 **Transport Layer Security**（传输层安全协议）。SSL 是 **Secure Sockets Layer**（安全套接字层），是 TLS 的前身。本机演示协商到了 TLS 1.3。 |
| PEM | **Privacy-Enhanced Mail**（隐私增强邮件）。名称源自早期邮件标准。在本实验中，`ca.pem`和`server.pem`采用文本编码，以`BEGIN CERTIFICATE`和`END CERTIFICATE`标记 Base64 证书内容的边界。 |
| CA / `ca.pem` | **Certificate Authority**（证书颁发机构，RFC 5280 写作 **Certification Authority**）。`ca.pem`保存实验根 CA 的公共证书，作为桌面端校验证书链的信任起点。 |
| OpenSSL | 广泛使用的开源密码学工具包，提供 SSL/TLS 库和命令行工具。本章用它生成、签发、查看和验证证书。 |
| CSR | **Certificate Signing Request**（证书签名请求）。`server.csr`携带服务器的公钥和名称等信息，用于向 CA 申请签发服务器证书。 |
| CN / SAN | CN 是 **Common Name**（通用名称），如输出里的`subject=CN=localhost`。SAN 是 **Subject Alternative Name**（主题备用名称），本机校验所用的`DNS:localhost`列在这里。DNS 是 **Domain Name System**（域名系统），这里的`DNS:`表示名称类型。 |

参考：[TLS 1.3](https://www.rfc-editor.org/rfc/rfc8446.html) · [OpenSSL 工具包](https://openssl-library.org/) · [PEM 文本编码](https://www.rfc-editor.org/rfc/rfc7468.html#section-1) · [X.509 证书与 SAN](https://www.rfc-editor.org/rfc/rfc5280.html#section-4.2.1.6) · [证书签名请求](https://www.rfc-editor.org/rfc/rfc2986.html#section-1)

##### 本机证书校验

X.509 是这里使用的证书标准。用`openssl x509`查看证书时，`subject`表示证书属于谁，`issuer`表示谁签发了证书。`ca.pem`的主题和签发者都是`Local TLS Lab CA`，并带有`CA:TRUE`。`server.pem`的签发者是该 CA，证书的 SAN 包含`DNS:localhost`。

| `openssl verify`校验条件 | 实测结果 |
| --- | --- |
| 加载`ca.pem`，核对`localhost` | `server.pem: OK` |
| 加载同一张`ca.pem`，核对`wrong.localhost` | `hostname mismatch` |
| 信任集合为空，核对`localhost` | `unable to get local issuer certificate` |

这三次使用同一张服务器证书，分别检验证书校验成功、名称不匹配和找不到可信签发链的结果。[OpenSSL 证书验证命令](https://docs.openssl.org/3.5/man1/openssl-verify/)

##### 本机TCP连接与TLS握手

两端先用`accept()`和`create_connection()`得到普通的TCP Socket。随后`SSLContext.wrap_socket()`按各自的配置把该连接交给TLS处理。默认在握手成功后返回`SSLSocket`，随后通过它读写的应用数据由TLS加密传输。[Python `SSLContext.wrap_socket()` 文档](https://docs.python.org/3.12/library/ssl.html#ssl.SSLContext.wrap_socket)

双终端在`127.0.0.1:19177`实测，同一张服务器证书和同一个`ca.pem`下，预期名称为`localhost`时协商到`TLSv1.3`。改成`wrong.localhost`后，桌面端仍打印`TCP connected`，随后在握手中报`Hostname mismatch`，车端也收到握手错误。

##### 通过TLS收发管理消息

握手成功后，双终端把`SSLSocket`交给已有的`send_record()`和`iter_records()`。实测桌面发出`OpenSessionRequest(request_id=7)`，车端解码后在同一连接回复`SessionOpened(request_id=7, session_id='demo-session')`。`demo-session`是固定演示值。客户端凭据、授权和真实会话绑定由后续管理逻辑处理。

##### 在TLS连接上核对客户端凭据

车端根据桌面端提交的`client_id`查询本地配置，再通过`verify_client_credential()`比较提交的凭据与该客户端的配置值。函数调用`hmac.compare_digest()`进行比较。HMAC 是 **Hash-based Message Authentication Code**（基于哈希的消息认证码），这里使用的是该模块的比较函数，真正的 HMAC 报文校验留到 UDP 控制章节。

本机回环练习使用同一张服务器证书、同一个`localhost`和客户端 ID。两次均协商到 TLS 1.3，车端对正确凭据回复`authenticated`，对错误凭据回复`rejected`。练习用一条临时 JSON 记录传递凭据，回送验证结果后结束连接。控制会话的分配与连接绑定属于后续接入步骤。

#### 5.3.2 会话登记与请求对应

##### 认证通过后在同一连接申请会话

车端验证凭据后，在当前连接的处理代码里保留通过验证的`client_id`。桌面端收到`authenticated`后才发送`open_session`。双方沿用同一个`SSLSocket`以及各自已有的`iter_records()`迭代器，继续收发后续记录。车端也独立检查认证结果，只有通过验证才读取会话申请。

本机回环验证中，正确凭据使车端收到来自`desktop-a`的`OpenSessionRequest(request_id=7)`，桌面端收到对应的`SessionOpened(request_id=7, session_id='demo-session')`。错误凭据仍完成 TLS 握手，收到`rejected`后结束操作。`demo-session`是固定演示值，实际会话分配与状态登记属于后续接入步骤。

##### 生成、登记与关闭控制会话

UUID 全称为 **Universally Unique Identifier**（通用唯一标识符）。实验中，车端在认证通过且读到会话申请后调用`uuid4().hex`，生成由 32 个小写十六进制字符组成的会话 ID。[Python 3.12 UUID 文档](https://docs.python.org/3.12/library/uuid.html#uuid.uuid4)

车端先用`open_control_session()`把 ID 登记到实验的`ControlGuardState`，再把同一个 ID 放进`SessionOpened`回复。登记时保持`enabled=False`，桌面收到的`request_id`用于匹配回复。车端在该连接的处理流程中保留登记的 ID，读取到连接结束或处理异常时通过`finally`调用`close_control_session()`撤销登记。

本机回环验证中，两次独立的成功申请各自生成了不同的 ID，每次的车端登记和桌面回复一致。错误凭据被拒绝后没有创建会话。实验使用脚本自己的内存状态，接入正式车端循环及多连接管理仍待完成。

##### 连接上下文与重复申请

车端认证通过后创建`AuthenticatedConnection`，其中`client_id`是已验证的身份，`session_id`初始为`None`。每次读取到`open_session`，车端用`handle_open_session()`返回的`guard`和`connection`继续处理下一条记录。首次申请把新 ID 同时写入两份状态。同一条连接再次申请时，原会话与控制状态继续有效，回复回显本次的`request_id`。

连接结束时，`finally`用`handle_connection_closed()`撤销当前连接仍持有的会话，处理完就丢弃该连接上下文。本机回环实验中，同一条 TLS 连接上的请求 7 和 8 得到相同的会话 ID，车端全程未使能，连接结束后登记清空。错误凭据在进入这段连接处理前被拒绝。

##### 认证请求与回复的对应关系

双终端实验改用管理消息编解码器传递认证。桌面端发送`AuthenticateRequest`，其中包含`request_id`、`client_id`和凭据。车端解码后核对凭据，并用`AuthenticationResult`回显请求编号和布尔型`accepted`。桌面端先核对回复编号，再根据认证结果决定是否在同一条 TLS 连接上发送`open_session`。

本机回环验证中，正确凭据收到编号 6 的`accepted=True`，随后请求 7 和 8 拿到同一个会话 ID。错误凭据收到编号 6 的`accepted=False`。回复编号不匹配时，桌面端在发起会话申请前终止流程。

#### 5.3.3 车端管理线程与仿真交接

##### 连接处理函数与状态回调

双终端实验把已完成握手的`SSLSocket`和两个回调交给`serve_management_connection()`。连接处理函数读取认证与会话申请，发送回复，并在认证通过后的连接处理结束时调用关闭回调。

实验车端的`main()`持有`guard`。申请回调用`handle_open_session()`得到新的车端状态、连接上下文和回复，保存车端状态后，把连接上下文和回复交还给连接处理函数。关闭回调用`handle_connection_closed()`撤销仍属于该连接的会话，并保存返回的车端状态。两个回调都用`nonlocal guard`更新`main()`中的绑定。

本机回环验证中，正确凭据通过回调为请求 7 和 8 返回同一个会话 ID，连接结束后登记清空。错误凭据收到`accepted=False`，此时未调用会话申请或关闭回调。

##### 管理线程与仿真循环之间传递请求

独立实验用`Queue`（线程安全队列）传递连接上下文、申请和一个`Future`（待完成的结果）。模拟网络线程把三者放入队列后等待结果。仿真每轮最多调用一次`get_nowait()`取请求。队列为空时立即继续；有请求时由仿真更新`guard`，再用`Future.set_result()`把连接上下文和回复交回网络线程。

实验先运行一次空队列的仿真，再提交请求 7。下一轮由仿真登记会话，网络线程得到同一个会话 ID，登记时保持未使能。实验调度用的`Event.wait()`放在仿真单轮函数外。

##### 图8：TLS 管理会话如何进入车端仿真

本机联调通过实验启动脚本进入`app.py`，由 TLS 工作线程收发管理消息，由仿真主线程更新`guard`。同一车端进程已实测顺序处理两条 TLS 连接。每条连接的请求 7 和 8 共用会话 ID，桌面端退出后登记清空，后一次连接取得新 ID。

![图8 TLS 管理会话与仿真主循环](reference_image/diagrams/08-tls-management.svg)

[PNG 大图](reference_image/diagrams/08-tls-management.png) · [图源](reference_image/diagrams/render_tls_management.py)

##### 会话使能与首包超时验收

桌面端通过认证并取得会话 ID 后，在同一条 TLS 连接发送`enable_session`。车端仿真线程核对会话归属及故障状态，回复`session_enable_result`。同一会话重复使能会沿用首次使能时间。

本机实测错误会话 ID 的请求 8 被拒绝，合法请求 9 与重复请求 10 均成功。实验没有发送首条控制报文，随后遥测报告`speed=0.0m/s fault_latched=True`，再次使能的请求 11 被拒绝，连接结束后车端撤销登记。车端启动脚本与验收客户端默认使用实验脚本同级的`certs`目录，联调已验证可省略证书路径参数。

<a id="secure-control-evolution"></a>

## 6. 安全控制、管理动作与保护恢复

### 6.1 UDP 安全控制与指令有效期

<a id="611-当前接入范围与协议升级"></a>

#### 6.1.1 高级版接入与后续协议升级

控制信封、准入及会话登记、使能和关闭的内部状态操作已完成独立单元验证。

TLS 认证、会话申请、使能和撤销已在本机接入车端仿真。默认 UDP 模式已复验收包、达到 2.0 m/s 和超时停车锁存。TLS 管理模式已接入会话密钥分发、HMAC UDP `ControlCommand`与严格准入，完成坏包拒绝、运动、停发超时锁存及断开撤销的本机闭环。车端通过项目内 `rover.vehicle.app --secure` 正式入口读取本地配置并启动。本阶段的桌面实验客户端位于仓库外的 `项目准备/TLS实验`。普通模式的桌面控制台使用 `control_target` 和 `vehicle_state` 消息。

高级版已完成有效窗口、急停与显式复位的本机验收。专家版在此基础上增加独占授权代次、3 秒租约和零速交接。三维房间沿用每席授权、250 ms 控制窗口和 500 ms 看门狗，并增加房间级断线暂停与返场。 [高级版桌面联调](#secure-desktop-local-acceptance) · [VMware 联调](#vmware-lan-acceptance) · [三维当前调用](docs/runtime-reference.md#tianmen-lan-protocol)

普通TCP教学仅验证传输；新链路的正式会话控制须完成对应身份、权限与会话校验。管理I/O不得阻塞车端更新和超时检查。

新增不兼容的必填字段或授权语义时，应明确调整消息类型或协议版本，并让校验与HMAC覆盖新内容。
TLS只保护对应的TCP管理连接，不自动保护UDP；HMAC校验真实性/完整性，不提供加密保密性。

#### 6.1.2 HMAC 校验

HMAC 全称为 **Hash-based Message Authentication Code**（基于哈希的消息认证码）。本阶段采用 HMAC-SHA256，其中 SHA-256 是 **Secure Hash Algorithm**（安全散列算法）的 256 位版本。收发双方用共享密钥和相同的报文字节计算认证码，接收方核对认证码后再做控制准入。[Python HMAC 文档](https://docs.python.org/3.12/library/hmac.html)

认证码计算与核对已通过 6 项单元测试，覆盖 RFC 4231 标准样本、正文或密钥改动、错误认证码、格式错误和空密钥。空密钥属于本地配置错误，抛出 `ValueError`；收到的认证码格式错误或不匹配时，核对函数返回 `False`。[RFC 4231 测试样本 1](https://www.rfc-editor.org/rfc/rfc4231.html#section-4.2)

认证版控制报文使用 `type=authenticated_control_command`，在完整控制字段之外增加 `mac`。计算时先去掉 `mac`，按固定字段排序和紧凑 JSON 格式生成字节；接收方按相同规则重新计算。因此 JSON 的空格和字段顺序可以不同，版本、消息类型、会话、序号及运动目标的内容必须通过认证。这是本项目的编码约定。新增 9 项认证版编解码测试，与已有控制编解码相关回归合计 55 项通过，包含字段篡改、错误密钥、缺失或无效 MAC 以及完整报文大小检查。

| 名称 | 作用 |
| --- | --- |
| `session_id` | 标识控制会话，供车端核对归属。 |
| `control_key` | 会话共享密钥，作为 HMAC 的计算输入，通过 TLS 管理连接分发。 |
| `mac` | 随 UDP 控制报文携带的认证码，由报文字段和共享密钥计算得到。 |

会话密钥的生成、回复编解码、重复申请复用与关闭清除已通过 8 项新测试，与管理编解码、会话、保护和连接相关回归合计 72 项通过。认证UDP收发新增6项测试，相关回归38项通过。

2026-11-19 用户真实双终端验收通过：客户端在 TLS 内取得32字节会话密钥；车端拒绝3份坏MAC报文后，接受合法`seq=0～9`。最后一次接受在6.593 s，7.093 s停车并锁存故障，显示间隔0.500 s；请求11再次使能为False，连接关闭后会话清空。UDP目前没有逐条指令的确认回执，拒绝原因记录在车端日志，遥测反馈实际车辆状态。

**证书、登录凭据与密钥的分工**

当前实验中，车端加载 `server.pem/server.key`，桌面端通过 `ca.pem` 和预期主机名验证车端证书。车端随后用应用层的 `client_id/credential` 验证桌面身份。桌面端当前没有配置客户端证书。[Python TLS 配置](https://docs.python.org/3.12/library/ssl.html#ssl.create_default_context)

| 对象 | 谁持有、用于什么 |
| --- | --- |
| CA 证书 `ca.pem` 与 CA 私钥 `ca.key` | 桌面端信任 CA 证书来校验签发链；CA 私钥用于签发证书，不参与日常应用连接。 |
| 车端证书 `server.pem` 与私钥 `server.key` | 证书包含车端公钥和身份信息；车端保管私钥，在握手中证明自己持有对应私钥。 |
| TLS 内部流量密钥 | TLS 握手协商并派生，由 `ssl` 库管理，用于保护当前 TLS 管理连接中的数据。 |
| 应用登录凭据 `credential` | 桌面端提交，车端与本地配置比较，判断客户端身份。 |
| 会话共享密钥 `control_key` | 车端为新会话生成，两端保存相同值，用于 UDP 控制报文的 HMAC 计算和核对。 |

证书认证使用公钥与私钥这对非对称密钥；TLS 业务数据使用协商出的对称流量密钥保护。应用生成的 `control_key` 则服务于独立的 UDP 通道。[TLS 1.3 协议](https://www.rfc-editor.org/rfc/rfc8446.html#section-2)

**共享密钥与通道之间的关系**

“共享”表示授权的桌面端与车端各自保存同一份秘密值。新会话中，车端生成 32 字节的 `control_key` 并保存在 `guard`，通过已建立的 TLS 连接在会话回复中发送其十六进制表示。桌面端用 `bytes.fromhex()`恢复成相同的 32 字节值。32 字节表示为 64 个十六进制字符，转换前后密钥值不变。

接线后的发送方用 `HMAC(control_key, 控制字段)`得到 `mac`，随 UDP 发送控制字段和 `mac`；接收方用本地保存的同一密钥重新计算并核对。HMAC 提供报文认证与完整性校验，UDP 的控制字段仍可读取；会话、序号和后续有效窗口分别承担归属、重复/倒退拒绝和过期检查。[HMAC 定义](https://www.rfc-editor.org/rfc/rfc2104.html#section-1)

TLS 只保护经过该 TLS Socket 的字节流。同一对设备之间另建的 UDP Socket 不会自动继承它的保护。TLS 管理连接在这里承担安全分发会话密钥的职责，HMAC 再把这份会话授权延伸到逐条 UDP 控制报文。`session_id` 是会话标识，`request_id` 是请求与回复的关联号，`seq` 是指令序号，三者都不承担密钥的作用。

按通道看，保护关系分为两步：

```text
TLS 管理通道：安全地把 K 分发给桌面端
                         ↓
UDP 控制通道：使用 K 和 payload 计算、核对 HMAC
```

UDP 控制指令本身未经过 TLS 加密，控制字段仍然可读。会话、使能、序号和有效窗口负责控制准入。

#### 6.1.3 车端短期有效窗口

有效窗口用于限制已认证指令的可接受期限。HMAC 正确、序号较新，只能分别证明持钥方与相对顺序；一份在网络中滞留的高序号报文仍需要期限检查。

沿原计划由车端签发窗口、桌面在控制报文中回传 `window_id`，车端用自己的单调时钟判断。两台机器不相减各自的单调时钟值。当前细化先取0.25秒为可调整的默认窗口长度，原0.5秒控制看门狗继续独立运行。

第一步只验证 `control_window.py` 的单窗口规则：`ControlWindow` 保存窗口ID、签发时刻与截止时刻；`issue_control_window()`计算固定截止时刻，`is_control_window_valid()`核对ID及 `issued_at_s <= now_s < expires_at_s`。恰好到期即拒绝，检查不会延长期限。签发参数错误抛出 `ValueError`，缺窗口、错ID或无效检查时间返回 `False`。本单元的固定测试ID随后由车端管理逻辑自动生成并通过TLS分发。

用户已实测窗口规则6项与原控制保护28项合计34项通过。`issue_control_window()`创建固定有效期记录，`is_control_window_valid()`只检查并返回布尔值；续期需要另外签发新窗口。

| 机制 | 判断的问题 |
| --- | --- |
| HMAC | 报文是否由持钥方产生，认证字段是否被改动。 |
| 会话与使能 | 当前连接/会话是否拥有控制资格，是否明确允许控制。 |
| `seq` | 是否比本会话最后接受的序号更新。 |
| 有效窗口 | 报文回传的窗口在车端检查时是否仍有效。 |
| 0.5秒看门狗 | 距离使能或上次接受有效指令是否已经超时，需要停车锁存。 |

窗口到期只阻止新到指令，已有目标仍由看门狗约束；被拒绝的指令不得刷新接受时间或序号。窗口ID后续会作为安全报文的必填认证字段，明确升级消息类型或版本后接入管理、收发和准入。此节是下一单元的接口与规则说明，尚不表示实际UDP链路已执行窗口校验。

已新增窗口版 `encode_windowed_command()/decode_windowed_command()`，报文采用 `version=2`、`type=authenticated_control_command`，`window_id`为必填认证字段。MAC覆盖版本、类型、会话、序号、窗口ID与运动字段；版本1、2各自入口拒绝另一版本。为保留版本1的历史用例，`ControlCommand.window_id`先使用默认`None`，窗口版编码器仍严格要求非空窗口ID。用户已实测新增11项测试的RED（24处FAIL），补齐后相关100项回归通过。

窗口阶段加入 `ControlGuardState.control_window` 与 `update_windowed_command_guard()`。先检查看门狗，再核对窗口，最后复用会话、使能和序号准入。过期、缺失或错误窗口均不更新目标、接受时间及序号。新会话重置窗口，关闭时清除窗口并保留故障。该子阶段新增 10 项测试，RED 为 8 处失败，补齐后相关 70 项回归通过。下文记录随后的 TLS 签发、续窗和 UDP v2 主循环联调。

会话先创建、再签发窗口，是建立流程的依赖；每条指令的检查顺序则由保护和状态更新规则决定。会话与窗口的只读检查可以调整先后。当前窗口放在 `update_command_guard()` 之前，是因为后者在准入通过时会返回已经更新目标、接受时间及序号的新状态；先通过窗口门槛，能直接避免采用过期指令的接受状态。必须保证每轮超时保护不被提前返回跳过，且到期锁存优先于接受新包，全部准入条件通过后才保存新的接受记录。

##### 窗口申请、签发与续期

窗口管理消息继续使用管理协议版本1；UDP窗口控制报文使用版本2，两者分别演进。桌面端在已认证的TLS连接上申请窗口，车端依据该连接绑定的会话决定是否签发。

| 消息 | 字段与作用 |
| --- | --- |
| `issue_control_window` | `request_id`关联本次申请与回复，`session_id`指定申请窗口的会话。 |
| `control_window_result` | `request_id`对应原申请；`granted`表示是否获准签发。成功时返回`window_id`与`lifetime_s`，拒绝时这两项均为JSON `null`。 |

签发处理先检查控制看门狗，再核对故障、会话密钥及连接和请求的会话归属。允许在使能前准备窗口，签发成功不代表控制已使能。车端生成新的UUID窗口ID并保存固定截止时刻；续窗替换当前窗口，旧窗口ID随即失效。签发不刷新`last_accepted`、`last_seq`或`enabled_at_s`，因此管理请求不能充当有效控制指令来延缓停车。

`lifetime_s`是车端签发时的总有效时长，传输期间会消耗其中一部分；桌面收到回复后不会重新获得完整时长。真正截止时刻保存在车端，由车端单调时钟判断。

2026-11-20 的窗口编解码与签发阶段新增 12 项测试，RED 为 47 处失败，补齐后相关 100 项回归通过。该组测试覆盖独立编解码和签发处理。TLS 分派、主循环队列和 UDP v2 的联调记录如下。

用户已完成TLS窗口请求分派与主线程队列接线，实测新增7项的RED（6处ERROR，接口尚未接入），补齐后相关107项通过（0.028秒）。双终端实测：会话`3afd2e2da7a24618821d550e73e36d24`，错误会话申请12被拒绝；申请13、14分别获得`340bbcfc8558491ba0cffcf60648e3cc`和`f498b41edbb74ceab7e468db060849da`，时长均0.25秒；退出后车端显示会话为None。

该TLS实验仅发送窗口申请，没有发送使能请求；107项自动回归仍包含已有使能测试。`IssueControlWindowRequest/ControlWindowResult`与`EnableSessionRequest/SessionEnableResult`同时保留，分别负责窗口签发和控制使能。获得窗口不修改`guard.enabled`；实际控制需要各项准入条件同时成立。

##### 窗口版UDP与主循环接线（已实测）

新增窗口版UDP收发入口，管理模式主循环改用版本2解码和`update_windowed_command_guard()`，普通UDP演示继续使用`ControlTarget`与`update_control_guard()`。版本1历史入口供旧测试和示例使用，版本2管理模式拒绝降级报文。

候选片段预检：新增9项测试RED为10处FAIL、0ERROR，补齐后全量269项通过。测试直接运行`app.py`单轮行为，验证合法窗口可运动，缺失/错误/到期窗口不能驱动车辆，管理模式拒绝版本1，同时保留普通UDP演示。

较早的本机端到端候选预检包含实际TLS监听器、主循环、UDP和遥测：使能成功及重复使能成功，错MAC/错窗口/旧窗口不占用高序号，合法`seq=0～9`全部接受，每两条指令续窗；末条接受时刻0.890秒，停车锁存时刻1.390秒，遥测确认速度由1.0变为0.0，再次使能被拒绝，断开后会话清除。该组历史结果来自内存候选模块及临时回环端口，与下述用户实际接线验收分别记录。

用户随后完成手动接线，实测新增9项GREEN（0.012秒）、全量269项通过（0.311秒）。真实双终端会话为`3af6d30a9eca46e3827d4d586b3e7cd6`：错MAC被rejected，错/旧窗口高序号101、102被ignored，合法seq0到9全部接受；末条接受时刻5.563秒，停车锁存6.063秒，相差0.500秒。遥测确认运动及故障停车，使能申请9、10成功，故障后申请30被拒绝，关闭后会话清除。

两个接收函数是独立入口，旧入口保留版本1测试与示例；管理模式改用`try_receive_windowed_control_command()`，由`decode_windowed_command()`完成版本2及HMAC校验并还原窗口ID，未调用旧接收函数。窗口是否仍有效由保护函数判断。`update_windowed_command_guard()`则在看门狗与窗口检查通过后调用`update_command_guard()`，复用会话、使能和序号准入。

早期高级版实验用 `request_id` 关联申请和回复。该脚本的发送顺序为 8、12、9、10、13，随后在 `seq=2、4、6、8` 前分别以请求 22、24、26、28 续窗。窗口 ID 由车端生成，UDP 的 `seq` 另按会话递增。后续专家及三维房间在同一 TLS 连接上要求管理请求编号严格递增。 [专家分派](src/rover/vehicle/expert_management_runtime.py)

### 6.2 管理客户端、请求编号与急停

#### 6.2.1 管理客户端与自动请求编号

`ManagementClient`包装一条已经完成证书校验的TLS连接，提供`authenticate()`、`open_session()`、`enable_session()`和`issue_control_window()`。四种请求共用从1开始的递增编号，并复用同一条记录接收流；每次回复必须匹配原请求的类型和编号。该编号规则属于客户端策略，管理协议仍接受合法的非负请求编号。

每个新客户端连接独立从1开始，编号不跨连接共享。编码成功后才消耗编号，非法本地输入未发包时可以修正后继续。合法的使能拒绝、窗口拒绝允许后续请求；认证拒绝、传输失败、EOF、超时或回复格式/编号错误后停止复用该客户端。Socket由外层`with`关闭，客户端不隐式重连或恢复控制。

这些方法同步等待回复，桌面正式入口在后台网络线程调用。原窗口控制实验的管理编号为 1 到 12，UDP 控制序号为 0 到 9。

较早的候选预检：新增7项RED为11处FAIL、0ERROR，补齐后全量276项通过；真实本机TLS/UDP实验确认管理编号1到12、合法控制seq0到9、故障停车和断开清理。该组属于内存候选预检，与下述用户实际接线验收分别记录。

用户已完成接入：RED为7项、11处FAIL；全量276项通过（0.307秒）。实际TLS会话为`8dd8e6f58030409492c803809b15ff88`，管理编号1到12连续，合法控制seq0到9全部接受；末条接受6.203秒，停车锁存6.703秒，间隔0.500秒。使能、重复使能、拒绝坏包、续窗、故障后拒绝使能与断开清理均保持正常。窗口检查点已由用户提交为`390ecb5`，管理客户端另行提交。

##### 对象、编解码函数参数与异常

`client = ManagementClient(tls)`创建一个对象并执行`__init__()`，方法中的`self`指向该对象。对象保存原TLS socket、单一记录迭代器、下次请求编号和可用状态；没有复制网络连接。调用`client.enable_session(session_id)`时，对象内部使用这些已保存的成员，因此调用者不必反复传入TLS、records和request_id。

`_exchange(request, encode, decode)`中的后两个名字是普通函数参数。使能方法传入`encode_enable_session_request`与`decode_session_enable_result`，本次`encode(request)`就调用前者，`decode(payload)`调用后者。传函数名时不加括号，具体调用发生在`_exchange()`内；其他公开方法显式传入自己的编解码函数。

`payload = next(self._records, None)`中的None是迭代器结束时的默认值，并非Socket直接返回的正文。对端结束字节流后，recv得到空bytes，`iter_records()`检查没有半条残留便return，next于是返回None。正在等待本次管理回复时遇到这种EOF，客户端主动抛出`ConnectionError`；暂时没有数据会等待或超时，半条记录遇EOF则先报`ValueError`。`ConnectionError`属于`OSError`，因此会进入异常分支并禁止继续复用客户端。

`assert seen_motion, "movement telemetry was not observed"`仅在条件为假时抛出带该信息的`AssertionError`；条件为真时继续执行，不打印逗号后的文字。收到运动遥测后`seen_motion`为True，后续停车检查正常运行。

#### 6.2.2 TLS会话急停

急停请求沿现有TLS管理连接与主线程队列处理。新增`EmergencyStopRequest(request_id, session_id)`和`EmergencyStopResult(request_id, accepted)`；`accepted`表示当前会话拥有者的急停请求已被接受。只允许当前绑定连接操作当前会话，缺失/错误/旧会话绑定被拒绝；未使能时也可急停，重复急停保持成功与锁存状态。

急停处理清除`last_accepted`、使能状态、使能计时和控制窗口，设置`fault_latched=True`；保留会话ID、密钥和最后接受序号，管理通道继续存在。主线程处理急停后，该轮车辆步进使用零速目标，不等待原0.5秒看门狗到期。正确签名和更高序号都不能解除锁存，重新连接也不能自动恢复。正式复位规则在后续单元明确实现。

候选片段的新增12项RED为35处FAIL、0ERROR，补齐后全量288项通过（0.272秒）。较早的本机TLS/UDP预检中，末条运动记录0.312秒、零速锁存0.406秒，间隔0.094秒；该组历史结果来自内存候选模块与临时回环端口。

用户已完成实际接线：RED为12项、35处FAIL（0.008秒），新增12项GREEN（0.003秒），全量288项通过（0.335秒）。真实会话`4a2bd23534414410838c38d72b6262dd`中，合法seq0到3全部接受，错误会话急停请求7被拒绝，拥有者急停请求8成功。车端末条运动记录5.859秒，零速锁存5.922秒，间隔0.063秒，早于0.5秒看门狗期限。之后签名正确的seq100到102全部ignored，车辆位置保持0.2000米；重复急停9成功，使能10与续窗11被拒绝，关闭后会话清除。单元测试另验证断开/重连不清故障。

演示计时口径：上述0.063秒是同一车端日志中“末条运动记录到零速锁存”的间隔，不是“点击或发送急停到停车”的完整端到端响应时间，也不是性能分布统计。PPT可据此展示本次主动急停在看门狗到期前生效，并将故障后的迟到包拒绝作为独立证据。

#### 6.2.3 为什么新增管理动作会涉及多个目录

`protocol → vehicle → desktop → 外部实验脚本`是当前逐项实现功能时的补齐顺序，不是程序的实际执行顺序。运行时先由桌面端提出请求，经网络到达车端，再由车端处理并回复。源码放在同一仓库，不表示两个进程共享变量，或能直接调用对方进程里的函数。

| 位置 | 职责与新增动作时要补的内容 |
| --- | --- |
| `protocol` | 两端共用的消息格式与编解码，例如急停请求包含哪些字段、回复怎样表示接受或拒绝。它不是独立运行的一端。 |
| `desktop/management_client.py` | 桌面端负责提出请求、分配编号、发送和核对回复，例如`client.emergency_stop(session_id)`。 |
| `vehicle/management_connection.py` | 车端接收并分辨请求类型，将消息交给对应业务处理入口。 |
| `vehicle/management_session.py` | 车端最终核对会话归属并改变自己的控制状态，例如清目标、撤销使能、锁存故障。 |
| `vehicle/management_runtime.py` | 管理运行时已从实验目录迁入项目包，负责TLS监听、网络线程、任务队列及与仿真主线程交接。 |
| 外部TLS实验文件 | 保留阶段启动示例与人工验收客户端。`emergency_stop_client.py`等是桌面端实验调用；`vehicle_tls_demo.py`引用项目包内运行时，车端也已可直接使用正式模块命令启动。它们不是额外的第三端。 |

桌面调用`client.emergency_stop()`只在桌面进程内执行，不会直接跳到车端的`handle_emergency_stop()`。只有请求通过网络到达，车端才调用自己的处理函数。因此，一项远程动作需要发送方会发、接收方会识别和执行，并且两端对消息格式有共同约定。目录拆分和具体文件数量是项目组织方式，并非TCP要求必须有这些文件。

各项管理动作看起来相似，是因为复用同一套请求/回复模式。TLS、TCP记录收发、请求编号、接收流、回复匹配和主线程队列不必为每项功能重建；变化的是消息字段、权限条件和业务状态更新。`ManagementClient`已集中管理编号与交换流程，项目内管理运行时和CLI已统一车端启动与接线；后续继续整合桌面调用。

仅修改桌面端，车端不会自动获得新业务处理逻辑；仅修改车端，也不会让现有桌面端自动发出新请求。物理上可以把代码集中到更少文件，但发送与接收两侧的职责仍然存在。

安全桌面接入后的请求往返、业务分支与实际函数统一画在[图9](#management-request-flow)。图8仍用于逐步阅读认证和会话登记的双终端实验。专家版的双端操作、零速交接与租约见[图11](#expert-authority-flow)。

### 6.3 复位与管理运行时

#### 6.3.1 正式复位与重新建立控制

新增`ResetControlRequest(request_id, session_id)`与`ResetControlResult(request_id, accepted)`。复位必须由当前绑定会话的拥有者明确请求，并且车端已经锁存故障、未使能、没有有效控制目标；健康状态、未停止状态、旧/错误会话或未绑定连接均拒绝。

成功复位复用`close_control_session()`撤销旧ID、密钥、窗口、接受记录、计时与序号，再显式清除`fault_latched`；连接上下文解绑会话，但保留TLS认证身份。处理函数返回`(guard, next_connection, reply)`，管理分派在发送回复前保存新连接上下文。物理位置不复位，也不自动使能。

同一TLS连接随后可重新`open_session()`取得新ID和密钥，申请新窗口并明确使能，UDP序号从0重新开始。管理请求编号继续递增；网络重连后新客户端才从1计数。复位成功后重复携带旧会话ID的复位请求被拒绝，因为旧授权已经撤销。断开重连也不清故障；新连接可先登记一个未使能的故障会话来建立拥有者绑定，再执行复位、重新建立控制。

用户实测：新增10项RED为34处FAIL、0ERROR；手动补齐核心实现后，复位专项10项通过（0.004秒），全量298项通过（0.345秒）。

2026-11-20用户完成实际实验文件接线，并用`vehicle_tls_demo.py`和`reset_control_client.py`双终端验收：首次seq0到3接受，4.953秒零速锁存，位置0.1800米；重连后使能与窗口仍拒绝。错误会话复位request5=False，拥有者明确复位request6=True，故障解除时位置仍为0.1800米；旧会话复位request7=False。随后同TLS新会话request8获得新控制资格，旧控制包两次MAC验证失败；新会话seq0到3恢复运动，seq4零速停车且不锁存，最终位置0.3600米，退出后会话清除。该组验证完整恢复行为，不作为性能时延统计。

`Management session: ...`打印的是`guard.session_id`变化，不是TLS连接状态。急停后的第一个`None`来自首次TLS断开、撤销原会话；重连后打印的新ID建立复位归属，接着的`None`来自明确复位主动注销该会话，此时第二条TLS仍保持。随后同条TLS申请新的控制会话时再次打印新ID，最后断开才再次打印`None`。`SessionOpened`说明当时成功登记，后续复位或断开仍可撤销它。

复位作为管理请求沿桌面、协议、车端连接和仿真状态处理。[图 9](#management-request-flow) 将它与急停等请求放在同一张图里对照。

#### 6.3.2 管理运行时迁入项目包

`management_listener(cert_dir, trusted_credentials, address)`现位于`src/rover/vehicle/management_runtime.py`。进入上下文后取得`process_one(guard)`，车辆主循环仍每轮最多处理一个管理任务。TLS网络线程负责接收和等待回复，业务状态由仿真主线程更新；异常通过Future返回等待方，处理失败时保留原guard，连接清理撤销其仍拥有的会话。

2026-11-20用户手动迁入已有运行时，并将外部`vehicle_tls_demo.py`的导入改为`from rover.vehicle.management_runtime import management_listener`。新增3项线程交接测试先失败、再通过，全量301项通过。测试使用真实TCP、工作线程、队列和业务处理函数，TLS与认证/记录分派入口由替身替换，用于核对线程边界和结果传递；真实证书及TLS链路另行通过双终端验收。

迁入后双终端再次完成运动、急停、重连仍锁存、明确复位、旧控制包拒绝及新会话恢复运动。故障解除前后位置均0.18米，最终合法零速停车于0.36米且未锁存，退出后会话清空。管理运行时已经进入项目包；正式命令行参数的接入与验证见下一节，桌面整合见[桌面控制接入](#secure-desktop-integration)。

<a id="secure-desktop-integration"></a>

## 7. 正式入口、桌面整合与跨系统联调

### 7.1 正式车端启动参数

`python -m rover.vehicle.app`由`cli()`读取命令行参数，再将管理运行时、控制监听地址和遥测目的地址交给`main()`。`--secure`选择TLS管理模式，必须同时提供`--cert-dir`和`--credentials-file`；默认教学模式仍可运行。配置无效或安全模式启动失败时退出，不回退教学模式。可信客户端从非空JSON对象读取，凭据转换为UTF8字节，配置值不写死在应用源码中。

`parser.add_argument("--secure", action="store_true")`注册布尔开关，`args = parser.parse_args(argv)`解析后生成参数对象：带`--secure`时`args.secure=True`，未带时为False。参数名中的连字符转换成属性名中的下划线，因此`--cert-dir`对应`args.cert_dir`。该布尔值选择启动流程，实际TLS握手仍由管理运行时及SSL库完成。

TCP/UDP首部的端口号字段占16位，可表示0至65535（2的16次方减1）。本项目要求命令行填写明确的固定服务或目的端口，因此限制为1至65535；内部`telemetry_sock.bind((address[0], 0))`中的0则请求操作系统分配可用的本地源端口。操作系统分配的是实际端口号，后续报文使用分配后的端口。

2026-11-21用户完成启动参数专项9项及全量310项回归，`--help`可显示所有参数；遥测发送绑定也从固定回环改为所选本机接口。启动自动测试使用启动替身与虚拟证书文件核对参数和错误路径；真实证书与网络行为另按下面的双终端过程验收，跨机和桌面接入见后续 [VMware 联调](#vmware-lan-acceptance)。

<a id="vehicle-certificate-setup"></a>

#### 7.1.1 本地配置与证书准备

本地可信配置和证书放在`local/`，由根目录`.gitignore`中的`/local/`排除。`local/trusted_clients.json`是客户端ID到凭据字符串的JSON映射，当前实验配置与客户端使用相同的`desktop-a`身份。它和`ca.key`、`server.key`均保持本地，不加入版本库。

本机实验的配置示例如下，与当前实验客户端一致；在`local/trusted_clients.json`中保存：

```json
{
  "desktop-a": "test-secret-a"
}
```

[new_local_tls.ps1](scripts/new_local_tls.ps1)是可复现的证书准备工具，将此前手动执行的OpenSSL步骤合并为：生成实验CA、生成服务器密钥并签发证书、校验证书链/名称/有效期。默认输出`local/certs`，CA有效期365天，服务器证书90天；服务器名称为`localhost`，地址为`127.0.0.1`。

```powershell
.\scripts\new_local_tls.ps1 -OpenSsl "D:\Tools\Git\mingw64\bin\openssl.exe"
git check-ignore -v local/trusted_clients.json local/certs/server.key local/certs/ca.key
```

365/90天在生成与签发证书时写入固定的有效起止时间，并不会随车端重启而向后延长。日常启动只加载已有证书，无需重新运行准备脚本。脚本发现目录中已有TLS材料时拒绝覆盖；它负责首次准备新材料，不提供自动续期。后续更新证书须明确进行签发和部署，并保持桌面端信任文件与服务器证书对应。

2026-11-21用户实际生成并校验通过。本次服务器证书到期时间为北京时间2027-02-19 02:08:43，CA证书到期时间为北京时间2027-11-21 02:08:43，覆盖本次Pre和最终提交。学习时应掌握生成用途、文件归属、启动读取方式及固定有效期，PowerShell和OpenSSL各选项可按维护需要继续查阅。

#### 7.1.2 正式启动与双终端验收

两终端均在项目根目录运行。车端通过正式模块启动，桌面实验客户端明确传入同一套新CA所在目录：

```powershell
.\.venv\Scripts\python.exe -m rover.vehicle.app --secure --cert-dir ".\local\certs" --credentials-file ".\local\trusted_clients.json"
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -B "D:\Code\网络编程\groupProject\项目准备\TLS实验\reset_control_client.py" ".\local\certs"
```

用户实测：首次会话seq0到3接受；7.000秒急停后零速锁存于0.18米。重连后使能和窗口仍拒绝；错误会话复位拒绝，明确复位成功，7.125秒位置仍0.18米且故障解除。旧复位请求拒绝，旧控制包两次MAC校验失败；同TLS新会话seq0到3恢复运动，seq4零速停车，7.500秒位置0.36米、未锁存；退出后会话清空。`local`中的配置和私钥匹配忽略规则，车端不再依赖外部`vehicle_tls_demo.py`启动。

#### 7.1.3 跨机配置与部署

手动实验脚本 `new_local_tls.ps1` 负责新建整套实验 CA 与服务器证书，拒绝覆盖已有文件。用户版部署可通过车端管理窗口复用有效的部署 CA，为当前 IPv4 重新签发服务器证书。桌面端继续信任原 CA，并导入地址已更新的连接包。更换 CA 时，桌面端需核对指纹并重新确认信任。 [局域网部署](#lan-connection-provisioning)

跨机部署按角色准备材料：车端保存`server.pem`、`server.key`和可信客户端配置；控制端读取项目CA的公开`ca.pem`，配置车端地址及自己的客户端ID/凭据。当前方案不要求每个控制端分别生成CA或申请客户端证书，也无需修改Windows全局信任库；CA私钥保留在签发材料的一处，不分发给控制端。

`new_local_tls.ps1 -ServerIp` 已支持将车端实际 IPv4 加入证书 SAN。桌面安全模式可分别配置车端地址和本机遥测监听地址，并按证书中的车端身份校验。签发、启动与虚拟局域网实测见 [7.3.1](#vmware-lan-acceptance)。连接配置保存和同 CA 续签见[图形化连接](#desktop-graphical-connection)及[局域网部署](#lan-connection-provisioning)。

### 7.2 桌面安全控制与本机联调

#### 7.2.1 桌面安全连接入口

`desktop/secure_connection.py`中的`connect_management()`把实验脚本反复使用的连接步骤统一起来：

```text
读取公开CA → 建立TCP连接 → TLS校验证书与主机名
           → 发送账号凭据 → 认证通过 → 交付ManagementClient
                                           ↓
                                 调用者退出时关闭连接
```

| 参数或对象 | 用途 |
| --- | --- |
| `address` | 实际连接的车端网络地址，例如127.0.0.1:19177。 |
| `ca_file` | 公开CA证书路径，用于验证车端证书。 |
| `server_hostname` | TLS期望的车端身份；本机实验使用localhost，与TCP连接地址127.0.0.1分开传入。 |
| `client_id`、`credential` | 证书校验通过后，在TLS管理通道内提交的桌面账号及凭据。 |
| `timeout_s` | TCP连接及随后Socket阻塞操作使用的超时，默认3秒；它不是整个会话的生命周期。记录接收仍另有1秒的分次组装期限。 |
| `ManagementClient` | 在同一TLS连接中执行管理请求，保留单一接收流并自动分配请求编号。 |

`@contextmanager`将包含`yield`的函数包装成可供`with`使用的上下文管理器。进入`with connect_management(...) as client`时先执行证书校验和账号认证；只有认证通过才到达`yield client`，交付该对象。调用者的`with`代码执行结束或抛出异常时，连接入口继续退出内层`with`并关闭TLS/TCP资源。账号认证占用请求编号1，随后由调用者打开会话的请求自然使用编号2。

证书或主机名校验失败时不发送账号凭据；凭据拒绝时抛出`PermissionError`，不向调用者交付客户端。该入口只负责接通与清理，打开会话、使能、窗口和UDP发送仍由后续控制流程显式执行。函数会同步等待网络操作，GUI整合时由后台线程调用，界面通过命令和状态交接。

用户已完成本轮RED/GREEN：6项FAIL（0.005秒）→6项通过（0.005秒），完整316项通过（1.243秒）。六项专项核对成功后的编号延续、认证拒绝、证书失败不发凭据、调用者异常清理、截断认证回复清理，以及缺少CA时不建立TCP。测试替换网络和SSL边界，管理客户端、编解码与TCP分帧真实运行。

##### 本机双终端验收

在项目根目录启动正式车端，等它显示`Management TLS listening on ('127.0.0.1', 19177)`，并保持该终端运行。

```powershell
.\.venv\Scripts\python.exe -m rover.vehicle.app --secure --cert-dir ".\local\certs" --credentials-file ".\local\trusted_clients.json"
```

在另一个终端运行[连接示例](examples/demo_secure_connection.py)。默认使用`local/certs/ca.pem`和账号`desktop-a`，凭据由程序提示输入。

```powershell
.\.venv\Scripts\python.exe -m examples.demo_secure_connection
.\.venv\Scripts\python.exe -m examples.demo_secure_connection --server-name wrong.localhost
```

| 场景 | 实测结果 |
| --- | --- |
| 正确主机名和凭据 | 认证通过。两次打开会话的请求编号为2和3，返回同一个会话ID。客户端退出后，车端显示`Management session: None`。 |
| 正确主机名、错误凭据 | 客户端显示`REJECT credential`。 |
| 错误主机名 | 客户端显示`REJECT certificate: Hostname mismatch`，车端记录TLS握手告警。 |

未启动车端监听时，本机连接可能返回`WinError 10061`。此时先核对车端启动输出和管理端口，凭据检查发生在TCP连接和TLS握手之后。

<a id="tls-trust-preflight"></a>

##### A05 TLS 信任链与凭据预检

**Windows 本机回环预检（2026-11-22，基于 `7232cd2` 的工作区）**。正式车端使用临时 CA 签发的证书，桌面端依次使用正常配置、无关 CA、错误主机名和错误账号凭据连接，最后恢复正常配置。

| 场景 | 实测结果 |
| --- | --- |
| 正常配置 | TLS 校验和账号认证通过，打开会话 |
| 无关 CA | TLS 握手拒绝，客户端未发起应用认证，车端凭据校验 0 次 |
| 错误主机名 | TLS 握手拒绝，客户端未发起应用认证，车端凭据校验 0 次 |
| 错误凭据 | TLS 握手通过，车端检查凭据 1 次后拒绝打开会话 |
| 恢复正常配置 | 再次认证并打开新会话 |

车端在该轮记录两次会话打开和关闭，均来自正确配置。原始 CSV 位于 `local/a-tests/a05/loopback-tls-trust-a85ac18c/`。VMware 环境中的正常连接见 [7.3.1](#vmware-lan-acceptance)。

#### 7.2.2 桌面安全控制与窗口续期

`SecureControlSession`将实验脚本里已验证的桌面发包流程整理成可重复调用的代码。它使用已认证的`ManagementClient`处理管理请求，保存当前会话ID、密钥、窗口和下一个UDP序号。

| 方法 | 行为 |
| --- | --- |
| `open()` | 打开或复用本对象的会话，取得32字节控制密钥。 |
| `start(target)` | 先取得窗口，再请求使能，检查窗口期限并发送首包。已经处于发送状态时，直接发送新的目标。 |
| `send(target)` | 到达续窗时刻后先申请新窗口，再编码并发送签名指令。续窗保留同一会话的UDP序号，成功发送后递增。 |
| `stop_sending()` | 关闭本地发送开关。车端看门狗独立判断最后一条有效指令何时超时并停车。 |

桌面使用本地单调时钟，将申请窗口之前的时刻加上车端回复的有效时长作为保守截止时间，并在收到回复后的剩余时间中点安排续窗。车端以自己的签发时刻判断报文是否有效。续窗拒绝、超时或发送错误时关闭本地发送开关。桌面后台线程负责周期调度，正式界面使用该线程发送控制。

用户实测为8项预期失败、8项通过、完整324项通过。专项用可控的时间和管理回复检查会话复用、窗口和使能时序、续窗后的签名报文与序号、拒绝或异常后的停发。

#### 7.2.3 桌面后台控制线程

`SecureControlWorker`在一个后台线程内创建并持有TLS管理连接、UDP socket和安全控制会话。提交控制目标后约每50毫秒发送一条签名控制指令。空闲时约每2秒通过真实的管理请求确认仍持有同一会话并保持连接。调用方可读取最新状态或发出关闭请求；网络资源由后台线程释放。

每次提交目标、停发和关闭都会更新本地操作编号。处理使能或续窗时，线程可以等待车端回复，调用方也可以同时提交新的操作。真正发UDP之前，发送检查核对操作编号和关闭状态；过时操作的准备工作可以结束，实际UDP发送被取消。管理协议请求编号、UDP序号和这里的桌面操作编号各司其职。

后台线程专项RED为4项预期失败。补全后，与安全发包模块合计14项通过，全量330项通过。专项使用真实线程、模拟管理回复与UDP socket，验证周期发包、停发后旧目标首包取消、空闲保活和异常清理。

<a id="secure-desktop-local-acceptance"></a>

#### 7.2.4 安全桌面界面的本机验收

先在终端A启动车端，再在终端B启动桌面界面。两个终端均在仓库根目录运行。

```powershell
# 终端 A
.\.venv\Scripts\python.exe -m rover.vehicle.app --secure --cert-dir ".\local\certs" --credentials-file ".\local\trusted_clients.json" --telemetry-host 127.0.0.1 --telemetry-port 10000

# 终端 B
.\.venv\Scripts\python.exe -m rover.desktop.app --secure
```

桌面端在终端中隐藏凭据输入。窗口内分别显示管理连接和遥测状态。启动入口将后台控制对象传入`DesktopConsole(secure_worker=worker)`，由窗口启动线程并定时读取状态。测试覆盖这条入口，避免选择安全模式后仍调用普通控制路径。

| 操作 | 验收结果 |
| --- | --- |
| 输入合法凭据后点击「开始／应用」 | 车端登记会话，接受带窗口的指令。用户日志从seq=0开始，速度达到1.0 m/s。 |
| 点击「正常停车」 | 同一会话继续发包，seq=46起发送零速目标，车辆停在x=2.80 m，故障未锁存。 |
| 点击「停止发包」 | 用户日志中最后接受seq=80后，车端约0.5秒进入锁存，仍保持零速。离屏Qt联调也观察到遥测继续更新。 |
| 关闭窗口 | 离屏Qt联调验证窗口等待后台结束，车端输出`Management session: None`。 |

基础界面专项13项通过。助手使用临时回环端口，运行真实车端、TLS和UDP，对界面按钮及关窗补充验证，随后完整335项通过。后续接入急停与显式复位按钮，并验证急停后实际遥测归零、复位保持位置、原TLS连接上重建会话及手动恢复。车端日志中174.844秒仍为1.0 m/s，174.906秒已零速锁存；停发的另一段日志从217.438秒到217.938秒，间隔0.500秒。这里的间隔是车端状态记录之差。

界面上方「最近收到的车辆状态」显示遥测速率，下方「控制目标（输入值）」保留用户填写的速度。车端确认急停后应观察上方零速与锁存状态，复位后由使用者重新应用目标。

<a id="management-request-flow"></a>

#### 7.2.5 图9 管理请求主干与业务分支

图9先连起TCP连接与TLS证书校验、账号认证，再用向下箭头标出认证通过后车端开始接收会话请求的位置。同一条已认证的连接可执行多次管理请求。主干从桌面发起，经车端网络线程分派和仿真线程裁决，再沿回复路径回到界面。断开后由同一任务队列撤销会话。各业务卡片列出权限和状态规则、两端方法及实际使用的编解码入口，底部对照UDP控制、三种停车方式与各编号的用途。

![图9 管理请求怎样运行](reference_image/diagrams/09-management-request-flow.svg)

[PNG 大图](reference_image/diagrams/09-management-request-flow.png) · [图源](reference_image/diagrams/render_management_request_flow.py)

### 7.3 跨系统联调与遥测观察

<a id="vmware-lan-acceptance"></a>

#### 7.3.1 Windows 宿主机与 Ubuntu 虚拟机联调

2026-11-22 使用 `ead59ba` 实测。Windows 桌面进程与 Ubuntu 车端进程运行在同一台物理电脑的两个独立操作系统中，通过 VMware Workstation 的 VMnet8 私有网络通信。VMware 共享目录用于读取项目源码和本地证书配置，网络消息通过各自的虚拟网卡地址收发。本记录的验收范围为虚拟局域网闭环。后续物理设备初测使用用户版，记录见[同热点双机测试](docs/team-acceptance.md#physical-user-edition-lan-20261123)。

| 通道 | 实测方向 | 用途 |
| --- | --- | --- |
| TCP/TLS 管理 | Windows 宿主机 `192.168.174.1` → Ubuntu 虚拟机 `192.168.174.128:19177` | 车端证书校验、客户端认证与会话管理 |
| UDP 控制 | Windows 宿主机 `192.168.174.1` → Ubuntu 虚拟机 `192.168.174.128:9999` | 发送带会话、序号、窗口和 HMAC 的控制指令 |
| UDP 遥测 | Ubuntu 虚拟机 `192.168.174.128` → Windows 宿主机 `192.168.174.1:10000` | 回传实际位置、速度及车端保护状态 |

先在 Windows 项目目录签发证书。脚本验证了 `localhost`、`127.0.0.1` 和车端 `192.168.174.128` 三个 SAN 条目。复现时使用两端当前虚拟网卡的 IPv4，证书 SAN 与桌面端连接的车端 IPv4 对应。

```powershell
.\scripts\new_local_tls.ps1 -OpenSsl 'D:\Tools\Git\mingw64\bin\openssl.exe' -OutputDirectory '.\local\certs-vm' -ServerIp '192.168.174.128'
```

在 Ubuntu 项目目录启动车端，读取 `local/certs-vm` 的车端证书和私钥以及现有的本地可信客户端配置：

```bash
PYTHONPATH="$PWD/src" python3 -B -m rover.vehicle.app --secure --cert-dir ./local/certs-vm --credentials-file ./local/trusted_clients.json --bind-host 192.168.174.128 --telemetry-host 192.168.174.1
```

车端开始监听后，在 Windows 项目目录启动桌面控制台，按提示输入测试凭据：

```powershell
.\.venv\Scripts\python.exe -m rover.desktop.app --secure --vehicle-host 192.168.174.128 --telemetry-bind-host 192.168.174.1 --ca-file '.\local\certs-vm\ca.pem'
```

| 验收项 | 实测观察 |
| --- | --- |
| 登录及反向遥测 | GUI 显示「安全连接就绪」和「遥测可用」，显示的遥测来源是 `192.168.174.128`。Ubuntu 车端登记了管理会话。 |
| 应用 `1.0 m/s` 目标 | Ubuntu 从 `192.168.174.1` 接受 `seq=0–37` 的运动指令。车端实测速度达 `1.0 m/s`，首条零速指令到达前的位置记录为 `x=2.32 m`。 |
| 正常停车 | Ubuntu 自 `seq=38` 起接受零速目标。车端位置停在 `x=2.36 m`，车端速度回到 `0.0 m/s`，`fault_latched=False`。 |
| 关窗撤销 | 车端共接受 `seq=0–150` 的 151 条指令。关闭 GUI 后，Ubuntu 终端打印 `Management session: None`。 |

<a id="telemetry-observer-acceptance"></a>

#### 7.3.2 只读观察端与遥测双发

车端在一个采样周期生成一份 `TelemetrySnapshot`，通过现有的非阻塞 UDP 套接字分别发往控制台和可选观察端。每个目的地址单独处理发送错误。[观察程序](examples/demo_udp_telemetry_receiver.py)只绑定遥测接收端口，无需 TLS 凭据或控制会话。

2026-11-22 沿用 [7.3.1 的 VMware 拓扑](#vmware-lan-acceptance)。Ubuntu 车端为 `192.168.174.128`。Windows 宿主机 `192.168.174.1` 上的控制台和观察端是两个独立进程，分别监听 UDP `10000` 和 `10001`。保留 7.3.1 的 Windows 控制台启动命令。Ubuntu 车端增加观察地址，Windows 另开终端运行接收器：

```bash
PYTHONPATH="$PWD/src" python3 -B -m rover.vehicle.app --secure --cert-dir ./local/certs-vm --credentials-file ./local/trusted_clients.json --bind-host 192.168.174.128 --telemetry-host 192.168.174.1 --observer-host 192.168.174.1 --observer-port 10001
```

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_telemetry_receiver --bind-host 192.168.174.1 --port 10001
```

| 证据 | 实测结果 |
| --- | --- |
| Windows 观察端输出 | 从 Ubuntu 收到 `0.0 → 1.0 → 0.0 m/s` 的遥测，停车时 `x=3.24 m`、故障未锁存。最后输出 `telemetry receiver stopped`。 |
| Ubuntu 车端输出 | 首次正常停车同样记录 `x=3.24 m`、速度 `0.0 m/s`。随后的车端日志片段记录了 `1.2 m/s` 的再次运动，及停在 `x=4.992 m`、速度 `0.0 m/s`、故障未锁存。 |
| 本机独立补测 | 正式车端、离屏 Qt 控制台和只读接收器使用真实 TLS/UDP 及独立临时端口。两处都读到首次移动和停车。确认观察端进程已退出后才再次应用 `1.2 m/s`，控制台仍收到运动和零速停车遥测。关窗后车端撤销管理会话。 |

提交 `b22220a` 加入遥测双发，`1d0ec91` 开放观察端监听参数。车端专项 RED 记录为 5 个失败和 5 个错误，完成接线后复跑 16 项通过，全量 345 项通过。专项覆盖两路发送使用相同的快照字节、任一目的地发送出错时另一处仍尝试发送，以及命令行参数校验。

<a id="advanced-runtime-map"></a>

### 7.4 图 10：高级版核心函数调用与交接

[![图 10：桌面线程、TLS 管理、UDP 控制、车端仿真及遥测回传的核心函数调用](reference_image/diagrams/10-advanced-runtime.png)](reference_image/diagrams/10-advanced-runtime.svg)

点击图片可打开矢量原图放大。也可按线程和模块查看[函数索引](docs/runtime-reference.md)。

<a id="expert-authority-flow"></a>

### 7.5 图 11：专家版控制权交接、续期与停车

[![图 11：桌面 A、车端和桌面 B 的零速交接、租约到期与 UDP 看门狗时序](reference_image/diagrams/11-expert-authority-flow.png)](reference_image/diagrams/11-expert-authority-flow.svg)

点击图片打开 SVG 矢量原图。图 11 展示专家双控制台的零速交接、租约和 UDP 看门狗。P7 使用同一计时口径对照高级与专家模式，三轮看门狗停车时间的中位数均为 500 ms，详见图 12 与公开数据。

[P1–P7 复跑索引](docs/expert-control-authority.md#组员复跑索引) · [P6 双端复跑](docs/expert-control-authority.md#91-组员本机复现) · [图 11 生成源](reference_image/diagrams/render_expert_authority_flow.py) · [图 12 与数据](docs/expert-control-authority.md#102-本机结果)

<a id="fault-experiment-sequence"></a>

## 8. 网络故障实验与高级验收

### 8.1 N0–N5 控制链路实验

<a id="control-outage-lab"></a>

#### 8.1.1 N4/N5 控制断流与恢复实验

在 [VMware 联调拓扑](#vmware-lan-acceptance)上增加一个控制 UDP 转发器。Windows 控制端发往 Ubuntu 的 `10002/UDP`，转发器将同一数据报送到 Ubuntu 车端的 `9999/UDP`。TLS 管理继续直连 `19177/TCP`，车端遥测继续发往控制台 `10000/UDP` 和观察端 `10001/UDP`。

先关闭上一轮车端和控制台。下面以 Ubuntu `192.168.174.128`、Windows VMnet8 `192.168.174.1` 为例，在各自项目目录操作。每次实验使用新的日志文件名。

N0–N5 的运行日志统一放在 `local/n-tests/` 下。`n0` 保存正常链路，`n1` 保存丢包，`n2` 保存延迟，`n3` 保存乱序与重复，`n4-n5` 保存同一轮断流与恢复的记录。首次使用时在各自项目目录创建这些子目录。

```bash
mkdir -p ./local/n-tests/{n0,n1,n2,n3,n4-n5}
```

```powershell
foreach ($roverTestFolder in 'n0', 'n1', 'n2', 'n3', 'n4-n5') {
    New-Item -ItemType Directory -Path ".\local\n-tests\$roverTestFolder" -Force | Out-Null
}
```

**Ubuntu 终端 1** 启动车端，开启车端事件记录。

```bash
PYTHONPATH="$PWD/src" python3 -B -m rover.vehicle.app --secure --cert-dir ./local/certs-vm --credentials-file ./local/trusted_clients.json --bind-host 192.168.174.128 --telemetry-host 192.168.174.1 --observer-host 192.168.174.1 --observer-port 10001 --event-log ./local/n-tests/n4-n5/n4n5-vehicle-01.csv
```

**Ubuntu 终端 2** 启动控制转发器。

```bash
PYTHONPATH="$PWD/src" python3 -B -m rover.transport.udp_control_outage --bind-host 192.168.174.128 --desktop-host 192.168.174.1 --event-log ./local/n-tests/n4-n5/n4n5-relay-01.csv
```

**Windows 终端 1** 启动控制台，使用转发器的控制端口。

```powershell
.\.venv\Scripts\python.exe -m rover.desktop.app --secure --vehicle-host 192.168.174.128 --control-port 10002 --telemetry-bind-host 192.168.174.1 --ca-file '.\local\certs-vm\ca.pem'
```

**Windows 终端 2** 启动只读观察端。

```powershell
.\.venv\Scripts\python.exe -m examples.demo_udp_telemetry_receiver --bind-host 192.168.174.1 --port 10001 | Tee-Object -FilePath '.\local\n-tests\n4-n5\n4n5-observer-01.txt'
```

1. 在控制台应用 `1.0 m/s`，确认上方实测速度和观察端都显示车辆运动。
2. 在转发器终端按一次 Enter。转发器在接下来的 2 秒直接丢弃控制报文。控制台和观察端应持续收到遥测，并显示零速和故障锁存。
3. 看到 `forwarding resumed` 后，观察车辆继续保持零速和锁存。点击「显式复位」，确认解除锁存后车辆仍停着，再点击「开始／应用」验证主动恢复。
4. 完成后先正常停车、关闭控制台，再结束车端、转发器和观察器。保存两份 CSV、观察端日志及关键界面或终端画面。

转发器 CSV 的 `outage_started` 和 `outage_ended` 记录本轮断流边界，`outage_ended` 行的 `dropped_packets` 是本轮丢弃计数。计算停车耗时时，从车端 CSV 取本轮首次零速锁存的 `state`，减去它之前最近一条 `control_accepted` 的 `elapsed_s`。两个时刻来自同一车端的单调时钟。实验计划的初始目标为 550 ms，复现时保留每次实测值及超限样本。

2026-11-22，用户在同一台物理电脑的 Windows 宿主机和 Ubuntu VMware 虚拟机上完成首轮 N4/N5 验收。实验基线为 `3adc59a`，运行的是 `feat/udp-fault-lab` 上的断流实验代码。三份原始记录 `n4n5-relay-01.csv`、`n4n5-vehicle-01.csv` 和 `n4n5-observer-01.txt` 位于 `local/n-tests/n4-n5/`。

| 验收项 | 首轮实测结果 |
| --- | --- |
| N4 控制断流 | 转发器断流 2.000372 秒，实际丢弃 8 条控制报文。车端从最后接收有效指令到首次记录零速锁存间隔 507.562 ms，低于 550 ms 目标。 |
| N5 转发恢复 | 观察端持续收到遥测，车辆在 `x=6.34 m` 保持零速和故障锁存。显式复位后仍静止，重新应用控制目标后才恢复运动。最终正常停车在 `x=12.50 m`，未锁存。 |

转发器另外记录了两次丢弃数为零的触发，有运动中的有效样本为 1 次。计划要求的重复轮次及物理双机局域网验收仍待完成。

<a id="loss-delay-baseline"></a>

#### 8.1.2 N0–N2 控制链路基线、丢包与延迟

沿用 [8.1.1](#control-outage-lab) 的 VMware 拓扑。新转发器监听 Ubuntu 的 `10002/UDP`，仅处理来自 Windows 桌面端的控制报文，并将保留的报文原样发往车端 `9999/UDP`。TLS 管理和两路遥测仍然直连。每轮使用一组新日志文件名，下面以 N1 的 5% 档首轮为例。

**Ubuntu 终端 1** 启动车端，记录有效指令和实际状态。

```bash
PYTHONPATH="$PWD/src" python3 -B -m rover.vehicle.app --secure --cert-dir ./local/certs-vm --credentials-file ./local/trusted_clients.json --bind-host 192.168.174.128 --telemetry-host 192.168.174.1 --observer-host 192.168.174.1 --observer-port 10001 --event-log ./local/n-tests/n1/n1-loss05-vehicle-01.csv
```

**Ubuntu 终端 2** 启动转发器。看到 `Loss 5% | delay 0 ms | seed 42` 即可开始本轮操作。

```bash
PYTHONPATH="$PWD/src" python3 -B -m rover.transport.udp_control_faults --bind-host 192.168.174.128 --desktop-host 192.168.174.1 --event-log ./local/n-tests/n1/n1-loss05-relay-01.csv --loss-percent 5 --seed 42
```

**Windows 观察端** 按 [8.1.1](#control-outage-lab) 监听 `10001/UDP`。下列命令把逐行遥测写入文件，并抑制终端刷屏。

```powershell
.\.venv\Scripts\python.exe -u -m examples.demo_udp_telemetry_receiver --bind-host 192.168.174.1 --port 10001 | Tee-Object -FilePath '.\local\n-tests\n1\n1-loss05-observer-01.txt' | Out-Null
```

**Windows 控制台** 仍使用 [8.1.1](#control-outage-lab) 的桌面启动命令，控制端口保持 `10002`。安全连接就绪且遥测可用后，将目标设为 `1.0 m/s`、`0°`，点击「开始／应用」，观察约 10 秒。若车辆持续运动，点击「正常停车」，确认遥测速度归零后关闭控制台。若车辆提前停下或锁存，记录现象并结束本轮。最后结束三个终端，保留原始日志。

| 档位 | 转发器参数 | 核对内容 |
| --- | --- | --- |
| N0 正常 | 省略丢包和延迟参数 | 正常运动、正常停车与两路遥测 |
| N1 丢包 | `--loss-percent 5 --seed 42` 或 `--loss-percent 15 --seed 42` | 配置概率、实际丢弃数、车端运动与锁存状态 |
| N2 延迟 | `--delay-ms 100` 或 `--delay-ms 300` | 中继实测延迟、车端接受指令和实际状态 |

N1 按种子对每个合格控制报文独立抽样。丢包档的实测比例用 `packet_dropped` 数除以 `packet_dropped`、`packet_forwarded`、`send_failed` 的合计数，发送失败另行报告。中继 `packet_index` 按收到的合格报文递增，车端 `seq` 来自协议指令，两个编号各用于本端统计。N2 的 `observed_delay_ms` 记录该报文在中继内从接收到成功提交发送的时间。控制窗口有效期为 250 ms，300 ms 档要同时核对中继发出报文和车端是否接受。

短跑用于先验证联调步骤及证据是否完整。正式验收按执行计划保留每个短场景至少 10 轮的结果，N0 另做至少 30 分钟持续运行。

**N0 VMware 30 分钟持续运行（2026-11-22，`807af63`）**。中继未启用故障注入。一次管理会话内，车端首次至末次接受有效指令间隔 **1849.196 秒**，其中首次正常停车至再次起步的静止阶段为 **1832.604 秒**。车端连续接受 `seq=0–27725`，序号缺口为 0，最长有效指令间隔 **132.976 ms**，全程未锁存。观察端记录车辆第一次停在 `x=10.10 m`，长跑后重新起步，最后正常停在 `x=14.06 m`。

2026-11-22，用户在 Windows 宿主机与 Ubuntu VMware 虚拟机上完成 N1 两档首测。两轮均使用种子 42 和 `1.0 m/s`、`0°` 的移动目标。

| 设置丢包率 | 中继处理／丢弃／转发 | 实测丢包率 | 运动期间最长有效指令间隔 | 停车结果 |
| --- | --- | --- | --- | --- |
| 5% | 939／38／901 条 | 4.05% | 150.086 ms | `x=9.78 m`，零速，未锁存 |
| 15% | 237／34／203 条 | 14.35% | 247.820 ms | `x=10.02 m`，零速，未锁存 |

15% 档的中继记录了连续丢弃 3 条控制报文。车端接受序号从 `87` 跳到 `91`，间隔仍低于 500 ms 看门狗阈值。两档丢包率均按各自整轮日志计算，包含正常停车后继续周期发送的零速目标。5% 档车端接受了 148 条移动目标和 752 条零速目标，15% 档分别为 136 条和 67 条。

**N2 两档 VMware 首测（2026-11-22）**。两档注入丢弃数均为 0，中继停留时间由转发器本地计时。

| 设置延迟 | 中继停留 P50／P95 | 中继转发／车端接受 | 车端及观察端结果 |
| --- | --- | --- | --- |
| 100 ms | 101.719／107.843 ms | 52／17 条 | 行驶 3.383 秒，在 `x=3.12 m` 零速锁存 |
| 300 ms | 301.641／304.605 ms | 8／0 条 | 全程静止，在 `x=0.00 m` 零速锁存 |

100 ms 档最后接受的是 `seq=42`，到锁存经过 519.250 ms。续期导致的旧窗口包晚到与这档接收情况相符。300 ms 档的每条已转发报文仅在中继就停留至少 300.429 ms，超过车端 250 ms 控制窗口的有效期。车端使能后一直没有接受有效指令，看门狗锁存。现有车端 CSV 记录了接受和锁存事件，逐包忽略原因与精确使能时刻未收录。两档观察数据写入了同一原始文件，归档保留原始文件并按遥测源端口区分。

#### 8.1.3 N3 控制报文乱序与重复实验

沿用 [8.1.1](#control-outage-lab) 的 VMware 拓扑。Windows 控制台将 UDP 控制报文发往 Ubuntu 的 `192.168.174.128:10002`，转发器再发往车端 `9999/UDP`。Windows 控制台和只读观察端仍在 `192.168.174.1` 分别监听 `10000/UDP` 和 `10001/UDP`。

先结束上一轮进程，每轮只选一种转发模式。首测均使用 15% 和种子 `42`。乱序模式只在没有暂留报文时抽样，选中的报文最多暂留 120 ms。下一条合格报文在期限前到达时先发下一条，再发暂留的报文。到期仍没有下一条时，先释放暂留报文。重复模式将选中报文的原始字节连续发送两次。两个百分比参数均可选 `5` 或 `15`，与 N1 的丢包和 N2 的延迟参数互斥。

**Ubuntu 车端与 Windows 两端** 使用 [8.1.2](#loss-delay-baseline) 的原命令，按档位更换车端 `--event-log` 和 Windows 观察端的 `Tee-Object -FilePath`。控制台保持使用 `--control-port 10002`。

| 档位 | Ubuntu 车端日志 | Windows 观察端日志 |
| --- | --- | --- |
| 15% 乱序 | `./local/n-tests/n3/n3-reorder15-vehicle-01.csv` | `.\local\n-tests\n3\n3-reorder15-observer-01.txt` |
| 15% 重复 | `./local/n-tests/n3/n3-duplicate15-vehicle-01.csv` | `.\local\n-tests\n3\n3-duplicate15-observer-01.txt` |

**Ubuntu 转发器** 每轮只执行当前档位的命令。

```bash
# 15% 乱序
PYTHONPATH="$PWD/src" python3 -B -m rover.transport.udp_control_faults --bind-host 192.168.174.128 --desktop-host 192.168.174.1 --event-log ./local/n-tests/n3/n3-reorder15-relay-01.csv --reorder-percent 15 --seed 42

# 15% 重复
PYTHONPATH="$PWD/src" python3 -B -m rover.transport.udp_control_faults --bind-host 192.168.174.128 --desktop-host 192.168.174.1 --event-log ./local/n-tests/n3/n3-duplicate15-relay-01.csv --duplicate-percent 15 --seed 42
```

安全连接就绪且遥测可用后，将目标设为 `1.0 m/s`、`0°`，点击「开始／应用」并观察约 10 秒。若车辆持续运动，执行「正常停车」，确认速度归零。若提前停下或锁存，记录现象并结束本轮。保留两份 CSV 和观察端日志。

中继 CSV 用 `relay_started` 记录配置和种子，成功发送仍记为 `packet_forwarded`。按文件行序查看 `packet_index` 和 `detail`。`original` 是正常发送，`reordered` 是在后一包之后发出的暂留报文，`hold_expired` 是到期释放的报文，`duplicate` 是原包之后发送的副本。乱序时核对较大的 `packet_index` 先出现，重复时核对两行复用同一个 `packet_index`。车端查看 `control_accepted` 的 `seq` 在同一会话内是否严格递增，有序号缺口时同时记录运动、零速与锁存状态。`packet_index` 和 `seq` 分别用于两端核对。车端 CSV 记录接受结果，逐包忽略原因待进一步取证。

记录每轮的模式、配置比例、种子、中继实际乱序或重复次数、车端接受情况及最终状态。

**N3 两档 VMware 首测（2026-11-22）**。两档均使用 15% 抽样概率和种子 42，注入丢弃数均为 0。

| 档位 | 中继实际发送 | 车端接受 | 运动期间最长有效指令间隔 | 停车结果 |
| --- | --- | --- | --- | --- |
| 乱序 | 293 条，36 组相邻报文交换顺序 | 257 条，序号严格递增 | 151.952 ms | `x=10.28 m`，零速，未锁存 |
| 重复 | 197 条原包和 29 条副本，共 226 次发送 | 197 条，`seq=0–196`，每个序号接受一次 | 109.907 ms | `x=10.02 m`，零速，未锁存 |

乱序档中继起始发送顺序为 `packet_index=1, 3, 2`，车端起始接受 `seq=0, 2, 3`。重复档中继起始发送顺序为 `packet_index=1, 2, 2, 3`，车端起始接受 `seq=0, 1, 2`。重复档实测 29 个原包被复制，占 197 个原包的 14.72%。

### 8.2 界面、控制准入与遥测专项

<a id="operator-event-acceptance"></a>

#### 8.2.1 A02 操作员显示与事件日志

A01–A10 的运行记录统一放在 `local/a-tests/`，按验收项使用子目录，例如 `local/a-tests/a02/`。首次运行某项实验时，在各端项目目录创建相应子目录。

安全模式沿用 `--client-id`，默认账号为 `desktop-a`。认证通过且控制会话就绪后，「当前操作员」显示该账号。连接期间显示「待认证」，连接失败或关闭时显示 `—`。普通模式显示「本地演示」。

地图下方的只读事件日志保留最近 100 条带时间的状态变化，覆盖连接、控制、遥测可用或过期、故障锁存及解除。状态持续时，行数保持稳定。异常事件采用简短的状态描述。

验收时按 [8.1.2](#loss-delay-baseline) 的原命令启动安全控制台，沿用 VMware 网络参数。

1. 等待「安全连接就绪」和「遥测可用」，核对操作员账号及对应的带时间事件。
2. 应用目标后点击「停止发包」，等遥测显示零速和锁存，再点击「显式复位」。核对日志按顺序记录锁存和解除。
3. 在同一状态下观察数秒，确认日志行数保持稳定。

Qt 离屏桌面专项 20 项、全量回归 368 项通过。

**A02 VMware 窗口验收（2026-11-22）**。用户确认界面显示当前操作员 `desktop-a`。事件日志按顺序记录遥测可用、安全连接就绪、开始周期发送、停止发包、故障锁存、正在复位、解除锁存和安全连接就绪。车端最后接受 `seq=63`，其后 **501.428 ms** 记录零速锁存。复位后遥测仍为 `0.0 m/s`，位置 `x=4.44 m`，界面提示重新应用目标。车端确认复位后未接受新的控制指令。

<a id="control-rejection-evidence"></a>

#### 8.2.2 A07 指令拒绝原因记录

安全模式使用 `--event-log` 时，车端在原有 CSV 中以 `control_rejected` 记录拒绝事件。`detail` 给出实际首先失败的检查，例如 `window_mismatch`、`window_expired`、`sequence_duplicate`、`sequence_out_of_order` 或 `invalid_mac`。只有通过校验和解码的报文才记录序号。拒绝行用于统计，车端继续按既有准入和看门狗规则运行。

用 [8.1.2](#loss-delay-baseline) 的四个终端复测 100 ms 延迟。转发器使用 `--delay-ms 100`，将车端、中继、观察端的文件名分别改为 `a07-n2-delay100-vehicle-01.csv`、`a07-n2-delay100-relay-01.csv`、`a07-n2-delay100-observer-01.txt`，并放在各端项目的 `local/a-tests/a07/`。应用 `1.0 m/s`、`0°`，观察约 10 秒，若提前锁存则保留现场并结束本轮。按 `control_rejected` 的 `detail` 分组统计，把中继转发数、车端接受数和遥测结果一起核对。

**A07 VMware 100 ms 复测（2026-11-22）**。中继转发 10 条，车端接受 `seq=0`，随后拒绝 9 条。`seq=1–7` 的首个失败检查均为 `window_mismatch`，`seq=8–9` 记录为 `fault_latched`。距最后一条有效指令 **512.734 ms** 后，车端记录零速锁存，观察端位置为 `x=0.48 m`。随后车端拒绝签发新窗口，控制台显示「安全控制已暂停」。本轮原始文件归档于 A07 目录。

<a id="telemetry-outage-acceptance"></a>

#### 8.2.3 A08 补充实验（控制台遥测单向中断）

沿用 [VMware 虚拟局域网](#vmware-lan-acceptance)。TLS 管理和控制 UDP 仍直达 Ubuntu 车端的 `19177/TCP` 与 `9999/UDP`。车端发给控制台的遥测经 Windows 中继从 `10003/UDP` 转发至 `10000/UDP`。只读观察端继续在 `10001/UDP` 直收车端遥测。

**Ubuntu 车端**

```bash
mkdir -p ./local/a-tests/a08
PYTHONPATH="$PWD/src" python3 -B -m rover.vehicle.app --secure --cert-dir ./local/certs-vm --credentials-file ./local/trusted_clients.json --bind-host 192.168.174.128 --telemetry-host 192.168.174.1 --telemetry-port 10003 --observer-host 192.168.174.1 --observer-port 10001 --event-log "./local/a-tests/a08/vehicle-$(date +%s%N).csv"
```

**Windows 控制台**先启动并监听 `10000/UDP`。

```powershell
.\.venv\Scripts\python.exe -m rover.desktop.app --secure --vehicle-host 192.168.174.128 --control-port 9999 --telemetry-bind-host 192.168.174.1 --telemetry-port 10000 --ca-file '.\local\certs-vm\ca.pem'
```

**Windows 只读观察端**另开终端监听 `10001/UDP`，把遥测写入日志。

```powershell
New-Item -ItemType Directory -Path '.\local\a-tests\a08' -Force | Out-Null
$a08ObserverLog = Join-Path '.\local\a-tests\a08' ('observer-{0}.txt' -f [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -u -m examples.demo_udp_telemetry_receiver --bind-host 192.168.174.1 --port 10001 | Tee-Object -FilePath $a08ObserverLog | Out-Null
```

**Windows 中继**在控制台窗口打开后另开终端启动。

```powershell
$a08Log = Join-Path '.\local\a-tests\a08' ('relay-{0}.csv' -f [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m rover.transport.udp_control_outage --bind-host 192.168.174.1 --desktop-host 192.168.174.128 --listen-port 10003 --vehicle-port 10000 --event-log $a08Log
```

等待「安全连接就绪」和「遥测可用」，应用 `1.0 m/s`。车辆移动后在中继终端按一次 Enter，暂停控制台遥测转发约 2 秒。控制台收过有效遥测后，连续约 1 秒未收到新遥测便停止发送控制。车端从最后一条有效指令开始独立计时，超过 500 ms 的控制超时后停车并锁存。转发恢复后先核对车辆仍锁存且速度为零，再显式复位、重新应用目标，并用观察端确认再次运动。

**VMware 实测（2026-11-22，基于 `7232cd2` 的工作区）**。三次暂停各丢弃 40 条控制台遥测。第 1 次从运动开始，最后一条有效控制指令至零速锁存为 **510.202 ms**，车端停在 `x=2.96 m`。后两次触发时车辆已锁存。只读观察端在中断期间仍收到遥测，控制台恢复接收后仍显示零速、已锁定。显式复位及重新起步已完成本机回环验证，VMware 本轮记录到恢复遥测后仍锁存。

### 8.3 管理计时、数据汇总与验收状态

<a id="management-timing-evidence"></a>

#### 8.3.1 A10 管理往返与主动重连计时

使用 [7.3.1](#vmware-lan-acceptance) 的车端证书和地址，关闭控制台并启动车端。

```bash
mkdir -p ./local/a-tests/a10
PYTHONPATH="$PWD/src" python3 -B -m rover.vehicle.app --secure --cert-dir ./local/certs-vm --credentials-file ./local/trusted_clients.json --bind-host 192.168.174.128 --event-log "./local/a-tests/a10/management-vehicle-$(date +%s%N).csv"
```

在 Windows 单独运行计时客户端。它先在已建立会话的连接内计时重复的会话请求，再测量从发起新连接至 TLS 握手、凭据验证并收到新会话回复的时间。实际断线至客户端发现故障的耗时另行取证。

```powershell
New-Item -ItemType Directory -Path '.\local\a-tests\a10' -Force | Out-Null
$a10Log = Join-Path '.\local\a-tests\a10' ('management-timing-{0}.csv' -f [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m examples.demo_management_metrics --host 192.168.174.128 --ca-file '.\local\certs-vm\ca.pem' --rtt-samples 20 --reconnect-samples 10 --output $a10Log
```

**VMware 实测（2026-11-22，基于 `7232cd2` 的工作区）**。客户端原始 CSV 和车端日志放在 `local/a-tests/a10/`。车端共记录 11 组会话打开、关闭，车辆保持零速。下表采用客户端终端值。P50 取中位数，P95 取最近秩。

| 指标 | 成功样本 | P50 | P95 |
| --- | ---: | ---: | ---: |
| 已建会话的管理 RTT | 20 | 21.301 ms | 24.766 ms |
| 主动重连至新会话就绪 | 10 | 110.973 ms | 136.893 ms |

<a id="advanced-acceptance-status"></a>

#### 8.3.2 N0–N5 日志汇总与高级版验收状态

汇总工具读取 `local/n-tests/`，按场景和轮次配对车端、中继 CSV。它统计有效控制包、会话内序号缺口、转发与丢弃次数，以及从最后一条有效指令到首次零速锁存的时间。最大有效指令间隔覆盖会话全程，N1、N3 的表格仍保留运动阶段的统计口径。序号缺口也会受乱序和超窗影响。旧日志没有逐条记录拒绝原因时，汇总显示 `no records`。

```powershell
.\.venv\Scripts\python.exe -m examples.summarize_network_trials
```

加 `--output` 和新文件路径可导出 CSV。2026-11-22 的 VMware 记录共有 8 组配对，含 N0 超过 30 分钟的正常长跑和 7 组故障档首轮。

| 验收项 | 已有证据 | 原验收未覆盖的内容 |
| --- | --- | --- |
| A01 局域网遥控 | [VMware 联调](#vmware-lan-acceptance)完成 Windows 宿主机与 Ubuntu 虚拟机间的控制、运动和遥测闭环 | 两台物理电脑的局域网联调 |
| A02 可视化控制台 | VMware 在 GUI 上观察到运动和停车，[操作员显示和状态事件](#operator-event-acceptance)已留存 | — |
| A03 自定义协议 | [协议及传输 118 项回归](#protocol-regression)通过，含真实本机 TCP 请求与回复 | 跨系统正式车端拒绝异常消息后继续服务的现场证据 |
| A04 通道分工 | VMware 实测 TLS 管理、UDP 控制和 [UDP 遥测双发](#telemetry-observer-acceptance)走独立端点 | — |
| A05 TLS 与身份校验 | [本机证书与凭据矩阵](#tls-trust-preflight)及 VMware 正常 TLS 联调 | — |
| A06 异步处理 | VMware 中控制台和只读观察端同时收到车端遥测，[本机管理等待预检](#management-wait-preflight)确认 Qt 响应与两路遥测持续更新 | VMware 跨系统管理请求等待期间的界面与遥测记录 |
| A07 指令新鲜度 | N3 有中继和车端序号统计，[VMware 100 ms 复测](#control-rejection-evidence)有窗口不匹配和锁存原因记录 | 重复、乱序、过期及旧会话的分场景拒绝原因记录 |
| A08 车端失联停车 | [N4 控制断流](#control-outage-lab)和[遥测中断停发](#telemetry-outage-acceptance)首轮从末条有效指令到零速锁存分别为 507.562 ms 和 510.202 ms。[Windows 本机回环进程异常退出](docs/verification.md#advanced-acceptance-status) 10 轮均停车，保护未锁存 | 物理双机实际断网后的停车实测 |
| A09 重连与主动恢复 | N5 转发恢复后显式复位并重新应用才起步，[本机已验证管理连接主动关闭和重连](#management-close-preflight)。[VMware 网卡中断记录](docs/verification.md#advanced-acceptance-status)补充了锁存证据 | 物理双机实际断网后的检测、重连及显式恢复起步 |
| A10 故障实验与证据 | N0 正常长跑、故障档首轮和[管理计时](#management-timing-evidence)均有原始数据 | 短场景每档 10 轮是原计划目标，现有记录按实际轮次统计 |

高级验收后推进了 [专家 P1–P7](docs/expert-control-authority.md#组员复跑索引)、[二维用户版](#two-dimensional-user-edition)和[二维驾驶](#desktop-2d-driving)。这些记录分别注明 Windows 本机回环、VMware 虚拟局域网和物理设备初测的环境。

### 8.4 连接恢复与异步响应预检

<a id="management-close-preflight"></a>

#### 8.4.1 A09 管理连接关闭与重新使能

车端检测到当前控制会话的 TLS 连接关闭后，清除该会话的控制密钥、窗口、使能与当前目标。车辆在处理关闭事件的仿真步内归零，原有保护锁存状态保留。UDP 单独断流时，车端则由最后一次有效指令的 500 ms 看门狗处理超时。

**Windows 本机回环预检（2026-11-22，基于 `7232cd2` 的工作区）**。车辆以 `1.0 m/s` 运动时，客户端主动关闭管理连接，UDP 控制和遥测套接字仍打开。车端在末条有效指令后 **31.000 ms** 记录会话关闭和零速，保护未锁存。另有一条在途控制报文在同轮因 `missing_session_key` 被拒。重新认证并打开新会话后，13 条遥测连续显示零速且位置不变。显式使能并应用新目标后，车速才达到 `1.2 m/s`。原始车端 CSV 位于 `local/a-tests/a09/loopback-management-close-88d2a05d/`。

本轮覆盖主动关闭管理连接。真实链路故障发生后，客户端与车端何时检测到断线需另行实测。

<a id="management-wait-preflight"></a>

#### 8.4.2 A06 管理请求等待时的异步更新

**Windows 本机回环预检（2026-11-22，基于 `7232cd2` 的工作区）**。测试夹具暂缓处理一个已通过身份验证的会话请求，实际观测等待窗口约 **1.254 秒**。正式车端继续推进仿真并向两个独立的 UDP 套接字发送遥测。离屏 Qt 控制台继续处理界面事件，管理连接的等待发生在桌面后台线程。

| 观测项 | 等待窗口内的实测 |
| --- | --- |
| Qt 界面 | 63 次采样计时回调。速度框响应按键，「开始／应用」保持禁用 |
| 控制台遥测 | 采样到 24 个不同的最近遥测时间戳 |
| 独立只读观察端 | 接收 25 条零速、未锁存的遥测 |

请求放行后，两端均观察到应用目标时的 `1.0 m/s` 运动，以及正常停车后的 `0.0 m/s`。本次等待由本机夹具引入，VMware 跨系统场景待实测。车端和客户端原始 CSV 位于 `local/a-tests/a06/loopback-management-wait-f9cf83d3/`。

<a id="project-maintenance"></a>

## 9. 项目配置与文档维护

### 9.1 项目安装配置

#### 9.1.1 为什么现在增加pyproject.toml

早期所有脚本在根目录，直接运行脚本时Python可以找到同目录的其他模块，因此当时没有项目安装配置。
本次采用`src/rover`包布局，通过[pyproject.toml](pyproject.toml)声明源码位置、依赖和构建方式，统一两端的导入与启动。
这项配置服务于当前包布局，并非所有Python脚本都必须有它。[Python包布局说明](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/)

| 配置 | 本项目含义 |
| --- | --- |
| `[build-system]` | 使用`setuptools.build_meta`构建，构建工具要求`setuptools>=64`。 |
| `[project]`的`name`、`version` | 安装名称`dsnet-rover`，当前项目版本`0.1.0`；版本号不表示完成百分比。 |
| `description`、`readme` | 简介及用于项目说明的README文件。 |
| `requires-python` | 声明Python最低版本3.12；目前实际验证环境为3.12。 |
| `dependencies` | 运行依赖为`PySide6==6.12.0`，与构建工具依赖分开。 |
| `[tool.setuptools.packages.find]` | 从`src`收集`rover`及全部子包；测试、示例和参考图不作为应用包收集。 |

`dsnet-rover`是安装名称，`rover`是代码导入名称，`src`是源码存放区。
例如`from rover.core.vehicle_model import VehicleState`，导入名称不包含`src`。

#### 9.1.2 可编辑安装与依赖清单

[1.2 创建环境与安装依赖](#environment-setup)中的`pip install -e .`表示将当前项目以可编辑方式安装到所用Python环境，同时处理项目声明的依赖。
修改现有源码后，下次运行直接使用修改；调整依赖或安装配置后，应重新执行安装命令。
`-m rover.desktop.app`会按包路径找到模块，以主程序方式执行并进入其`main()`。[pip本地安装说明](https://pip.pypa.io/en/stable/topics/local-project-installs/)

[requirements.txt](requirements.txt)继续保留第三方依赖清单；两处目前均固定PySide6 6.12.0，修改依赖时须同步。
只执行`pip install -r requirements.txt`会安装第三方库，不能替代本项目的包安装。
可编辑安装及 wheel 构建使用 Python 环境。Windows x64 发布包由 PyInstaller 制作，包含所需 Python 和 Qt 库，安卓用户包通过 Gradle 与 Chaquopy 构建。 [双端构建与发布](docs/final-mountain-transport-scenario.md#tianmen-preview-release) · [历史二维发布](#final-release)

#### 9.1.3 空的__init__.py为什么也要提交

`rover`及五个子包、`tests`、`examples`各有一个空`__init__.py`，共8个。
它们明确本项目采用的普通Python包边界，支持完整包导入、测试定位和示例模块启动。
这些是源码文件，应提交；不需要往里面填`main()`，窗口和Socket仍由应用入口创建。

### 9.2 Git协作与目录迁移

| 提交到仓库 | 用途 |
| --- | --- |
| `src/rover/`，含全部`__init__.py` | 应用源码与包结构 |
| `tests/`、`examples/` | 验证与教学复现 |
| `pyproject.toml`、`requirements.txt` | 项目安装配置与依赖版本 |
| `.gitignore`、`README.md`、`LICENSE` | 忽略规则、说明与许可证 |
| `reference_image/`中的所需图片/图源 | README配图及后续修改依据 |

本机环境、缓存和构建产物按`.gitignore`排除；队友从源码与配置重新生成自己的环境。
个人本地环境笔记按`.gitignore`排除；本页只保留组员复现所需信息。

迁移作为原仓库的新提交处理：先核对文件移动、修改、图片改名/删除，再在功能分支暂存并审查、提交、推送，按PR流程合入`main`。
旧路径会退出新版本，新路径进入新版本；仓库地址和历史提交保留，不用重新创建仓库。
队友拉取迁移后的版本后，先按[1.2 创建环境与安装依赖](#environment-setup)在自己的虚拟环境执行可编辑安装，再使用新的模块入口启动。
暂存时需要同时覆盖新路径与旧路径删除记录；`git add -A -- <已核对的路径>`可记录对应新增、修改和删除。[Git暂存说明](https://git-scm.com/docs/git-add)

<a id="diagram-maintenance"></a>

### 9.3 导图维护

#### 9.3.1 Mermaid图

图1—图3保留为正文中的可编辑Mermaid代码块。
函数名加粗，参数/变量分行；节点ID只负责连线，不必与Python变量同名。
改名或移动图时同步检查正文引用，避免箭头标签挤到边框。

#### 9.3.2 SVG导图与生成源

图 4–14 的 Python 生成源、SVG 和高清 PNG 保存在 `reference_image/diagrams/`。图 6 的 `LABELS`、`FIELDS` 和布局常量集中保存文字、字段及尺寸。

| 后续阶段图 | 正文或数据入口 | 可编辑生成源 |
| --- | --- | --- |
| 图 10 高级版核心运行结构 | [总图与函数索引](#advanced-runtime-map) | [render_advanced_runtime.py](reference_image/diagrams/render_advanced_runtime.py) |
| 图 11 专家控制权时序 | [零速交接、续期与停车](#expert-authority-flow) | [render_expert_authority_flow.py](reference_image/diagrams/render_expert_authority_flow.py) |
| 图 12 P7 看门狗时间对照 | [图与测量结果](docs/expert-control-authority.md#102-本机结果) · [公开汇总数据](reference_image/diagrams/p7-watchdog-samples.csv) | [render_watchdog_comparison.py](reference_image/diagrams/render_watchdog_comparison.py) |
| 图 13 二维用户版运行关系 | [角色、自动遥测和管理](#user-edition-runtime-map) | [render_user_edition_runtime.py](reference_image/diagrams/render_user_edition_runtime.py) |
| 图 14 二维驾驶运行链路 | [操纵、运动和保护](#two-dimensional-driving-flow) | [render_2d_driving_flow.py](reference_image/diagrams/render_2d_driving_flow.py) |
使用项目已有PySide6，在仓库根目录运行：

```powershell
.\.venv\Scripts\python.exe reference_image/diagrams/render_vehicle_motion.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_network_layers.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_encapsulation.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_tcp_record_receive.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_tls_management.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_management_request_flow.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_advanced_runtime.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_expert_authority_flow.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_watchdog_comparison.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_user_edition_runtime.py
.\.venv\Scripts\python.exe reference_image/diagrams/render_2d_driving_flow.py
```

各命令生成对应的 SVG 和 PNG，默认输出到生成源所在目录。图 5–14 复用图 4 的绘图工具。README 使用相对链接，移动资源时同步更新引用。U5 的数据曲线及独立生成命令见 [4.9](#desktop-2d-driving)。

图 5 保留早期协议分层阶段的状态。新增能力应同步更新相应阶段的图、正文和复现入口，并标明所对应的版本和验证范围。

技术变更记在对应章节。项目总览随功能范围、开发路线或验收目标的变化独立修订。

功能或文件职责变化时，先更新可复用的已有模块与说明，职责确实不同时再新增。同步修订受影响的函数/变量名、调用关系、README运行命令和图源，必要时重新导出SVG/PNG；过时内容合并或删改，保留已验证的历史示例时明确其适用阶段。

<a id="development-method"></a>

### 9.4 测试驱动开发与阶段验收

**项目以测试驱动开发（Test-Driven Development，TDD）推进核心协议、安全规则和运行时接入，并结合真实进程联调与独立Git提交逐步验收。** 先把目标行为写成可执行的测试，再根据失败结果补齐实现，以专项和全量回归核对改动。

| 阶段 | 实际操作与完成条件 |
| --- | --- |
| RED（红色阶段） | 建立接口和测试，先运行并确认因目标行为尚未实现而失败。若出现导入、语法等错误，先纠正这些错误，再确认预期的行为失败。 |
| GREEN（绿色阶段） | 补齐满足测试的实现，运行专项测试和已有回归，确认新行为成立且原有行为保持。 |
| Refactor（重构） | 需要整理结构、命名或重复代码时，在测试通过的基础上调整，并重新运行受影响的测试。 |

涉及集成行为的检查点继续进行实际联调：启动车端与桌面端进程，观察报文收发、状态变化、拒绝路径和清理行为。验证后保留命令、输出及Git版本，再由开发者审查暂存差异、独立提交，并按PR流程合并。自动化测试、真实TLS/UDP联调与后续性能实验分别记录，候选预检与开发者实测也分别标注。

本轮管理运行时迁入提供了完整实例：

1. 先加入`test_management_runtime.py`，占位实现运行3项，均因未启动监听而失败（RED，0.002秒）。
2. 将已经验收的运行时迁入项目包，专项3项通过（GREEN，0.742秒），全量32个模块、301项通过（1.065秒）。
3. 切换实验入口的导入路径，实际复验急停、重连、复位及新会话恢复控制；确认迁入后行为保持。
4. 独立检查点完成后审查差异并提交；后续启动入口和桌面接入继续沿用同样的验证过程。

协作中由开发者负责实际编辑源码与测试、运行验收及Git操作；AI辅助讨论方案、提供候选代码片段、解释和预检，并维护获授权的文档。以开发者核对后的实际代码与运行记录作为阶段验收依据。
