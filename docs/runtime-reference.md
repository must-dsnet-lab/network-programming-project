# 图 10 · 高级版运行函数索引

`main@74dbee0` · `--secure`。展开模块可追到源码里的具体调用和回调。

[可缩放总图](../reference_image/diagrams/10-advanced-runtime.svg) · [项目首页](../README.md)

| 运行路径 | 展开节点 |
| --- | --- |
| 工程目录 → 桌面和车端入口 | [项目目录](#project-tree) · [桌面启动与线程](#desktop-entry) · [车端启动与单轮仿真](#vehicle-tick) |
| 桌面事件 ⇢ 控制后台 | [Qt 入口](#desktop-entry) · [SecureControlWorker 后台循环](#desktop-worker) |
| 控制后台 ⇄ 车端 TLS 线程 ⇢ 车端仿真循环 | [连接与报文](#management-exchange) · [线程交接](#management-mailbox) · [会话操作](#management-actions) |
| 控制后台 ⇒ 车端控制 socket → 本地裁决和仿真 | [UDP 控制发包](#udp-control-send) · [UDP 控制收包](#udp-control-receive) · [仿真步进](#vehicle-tick) |
| 车端快照 ⇒ 桌面窗口及独立观察进程 | [遥测出口](#udp-telemetry) · [桌面遥测与绘制](#telemetry-desktop) · [观察端](#telemetry-observer) |
| 停车、复位与收尾 | [故障与恢复分支](#fault-and-recovery) · [实验入口及回归](#experiment-tools) |

`→` 调用或当前步骤交给下一步骤 · `⇢` 事件、定时器或跨线程交接 · `⇄` TLS 请求和回复 · `⇒` UDP 数据报。图中端口为默认值。

<a id="project-tree"></a>

## 项目目录

<details>
<summary>展开目录和生产入口</summary>

~~~text
Project/
├── README.md
├── pyproject.toml / requirements.txt
├── src/rover/
│   ├── core/
│   │   ├── control_target.py         ControlTarget / apply_target()
│   │   ├── vehicle_model.py          VehicleState / advance()
│   │   └── simulation.py             run_steps()
│   ├── desktop/
│   │   ├── app.py                    main() / DesktopConsole
│   │   ├── control_worker.py         SecureControlWorker
│   │   ├── secure_connection.py      connect_management()
│   │   ├── management_client.py      ManagementClient
│   │   ├── secure_control.py         SecureControlSession
│   │   ├── desktop_map.py            VehicleMap
│   │   ├── map_geometry.py           world_to_screen()
│   │   └── trajectory.py             TrajectoryHistory
│   ├── protocol/
│   │   ├── management_codec.py       管理请求及回复
│   │   ├── control_codec.py          控制目标、指令和窗口化数据报
│   │   ├── control_auth.py           compute_control_mac() / verify_control_mac()
│   │   └── telemetry_codec.py        TelemetrySnapshot
│   ├── transport/
│   │   ├── tcp_transport.py          send_record() / iter_records()
│   │   ├── tcp_records.py            TcpRecordBuffer
│   │   ├── udp_transport.py          控制及遥测数据报收发
│   │   ├── udp_control_outage.py     断流实验
│   │   ├── udp_control_faults.py     丢包、延迟及顺序实验
│   │   └── udp_control_order.py      PacketOrderPolicy
│   └── vehicle/
│       ├── app.py                    cli() / main()
│       ├── management_runtime.py     management_listener()
│       ├── management_connection.py  serve_management_connection()
│       ├── management_session.py     handle_* 管理操作
│       ├── control_guard.py          ControlGuardState / update_*_guard()
│       ├── control_window.py         ControlWindow / issue_control_window()
│       ├── control_watchdog.py       AcceptedTarget / target_for_tick()
│       └── vehicle_runtime.py        step_vehicle()
├── examples/                         观察端、实验计时、汇总
├── scripts/new_local_tls.ps1
├── tests/
├── docs/
├── reference_image/diagrams/
└── local/                            本地证书、凭据及原始实验记录
~~~

[桌面入口](../src/rover/desktop/app.py#L603) · [车端入口](../src/rover/vehicle/app.py#L252) · [观察端入口](../examples/demo_udp_telemetry_receiver.py#L8)

</details>

<a id="desktop-entry"></a>

## 桌面启动与线程

<details>
<summary>Qt 主线程 · 初始化、信号与状态</summary>

~~~text
desktop.app.main()
├── getpass() → partial(connect_management, ...) → SecureControlWorker(...)
│   └── __init__() → Thread(target=worker._run)
├── QApplication → DesktopConsole.__init__()
│   ├── 绑定非阻塞 UDP 遥测 socket
│   ├── QTimer.timeout (20 ms) ⇢ poll_telemetry()
│   ├── QTimer.timeout (50 ms) ⇢ poll_secure_status() → worker.status()
│   └── worker.start() → Thread.start() ⇢ worker._run()
└── window.show() → QApplication.exec()

start_button.clicked ⇢ DesktopConsole.start_control()
├── ControlTarget(speed_mps, radians(heading)) → _secure_motion_blocked()
├── worker.apply_target(target) → Condition.notify() ⇢ _run_loop()
└── poll_secure_status() → 刷新工作线程状态和按钮
~~~

[DesktopConsole](../src/rover/desktop/app.py#L39) · [start_control](../src/rover/desktop/app.py#L296) · [poll_secure_status](../src/rover/desktop/app.py#L389)

</details>

<a id="desktop-worker"></a>

<details>
<summary>控制后台线程 · _run、_run_loop 与发送取消</summary>

~~~text
SecureControlWorker._run()
├── self._connect() → connect_management() → 已认证的 ManagementClient
├── 创建非阻塞控制 UDP socket → SecureControlSession(...)
├── session.open() → client.open_session() → 保存会话 ID 和控制密钥
├── _run_loop()
│   ├── 管理动作待处理 → _perform_action()
│   ├── 无目标 → session.stop_sending()（先前正在发送时）
│   │            仍在空闲期间 → client.open_session() → 核对原会话 ID
│   ├── 有目标 → session.start(...) / session.send(...)
│   │            send_gate = _send_gate(generation) → 发包前检查本地发送意图
│   └── 更新 WorkerStatus ⇢ Qt 的 poll_secure_status() 轮询
└── 退出上下文 → 释放 UDP / TLS socket → 更新 WorkerStatus
~~~

[后台运行入口](../src/rover/desktop/control_worker.py#L128) · [发送与保活循环](../src/rover/desktop/control_worker.py#L184) · [桌面会话](../src/rover/desktop/secure_control.py#L19)

</details>

<a id="tls-management"></a>

## 蓝色 · TLS 管理

<a id="management-exchange"></a>

<details>
<summary>连接、鉴权、分帧与回包</summary>

~~~text
桌面 connect_management()
├── ssl.create_default_context(cafile=...) → TCP create_connection()
├── SSLContext.wrap_socket(..., server_hostname=...)
└── ManagementClient.authenticate() → _exchange()

ManagementClient._exchange(request, encode, decode)
├── encode(request) → send_record() → encode_record() → SSLSocket.sendall()
├── next(self._records, None) → iter_records()
│   ├── _recv_chunk() → SSLSocket.recv()
│   ├── TcpRecordBuffer.feed() → decode_record() → _validate_payload_length()
│   └── 遇到 EOF → TcpRecordBuffer.finish()
└── decode(payload) → 核对 reply.request_id → 返回结果

桌面 ManagementClient ⇄ TLS / TCP 19177 ⇄ 车端 serve_management_connection()
车端 run_worker() → listener.accept() → SSLContext.wrap_socket(server_side=True)
└── serve_management_connection()
    ├── iter_records() → decode_authenticate_request() → verify_client_credential()
    ├── encode_authentication_result() → send_record()
    ├── 已认证的后续记录 → decode_session_request() → 对应管理回调
    └── 回调返回 → 对应 encode_*() → send_record()
~~~

[桌面 TLS](../src/rover/desktop/secure_connection.py#L11) · [ManagementClient](../src/rover/desktop/management_client.py#L32) · [读写记录](../src/rover/transport/tcp_transport.py) · [记录缓冲区](../src/rover/transport/tcp_records.py) · [车端分派](../src/rover/vehicle/management_connection.py#L32)

</details>

<a id="management-mailbox"></a>

<details>
<summary>跨线程交接 · Queue、Future 与车端 guard</summary>

~~~text
vehicle.app.cli() → 创建 management_listener(...) 上下文 → main(management=...)
vehicle.app.main() → with management as process_management
                    → Queue(maxsize=1) + Thread(target=run_worker)
                    → yield process_one 作为 process_management

TLS 线程
serve_management_connection() → on_*() → submit(apply)
├── pending.put_nowait((apply, future)) ⇢ 交给车端仿真线程
└── future.result() 等待回包数据 → 回调返回后编码响应

车端仿真线程
vehicle.app.main() → process_management(guard)（即 process_one）
├── pending.get_nowait() → apply(guard) → (next_guard, reply)
├── future.set_result(reply) ⇢ 唤醒 TLS 线程
├── return next_guard → 车端下一步继续使用该 guard
└── apply() 异常 → future.set_exception(error) + 返回原 guard
~~~

[TLS 线程及队列](../src/rover/vehicle/management_runtime.py#L22) · [仿真循环注入 process_management](../src/rover/vehicle/app.py#L29)

</details>

<a id="management-actions"></a>

<details>
<summary>管理动作 · 客户端方法、线上的消息和车端处理函数</summary>

| 桌面方法 | 请求 ⇄ 结果 | 车端回调和实际状态操作 |
| --- | --- | --- |
| `authenticate()` | `AuthenticateRequest` ⇄ `AuthenticationResult` | `serve_management_connection()` → `verify_client_credential()` |
| `open_session()` | `OpenSessionRequest` ⇄ `SessionOpened` | `on_open_session()` ⇢ `handle_open_session()` → `open_control_session()`（新会话时生成密钥） |
| `enable_session()` | `EnableSessionRequest` ⇄ `SessionEnableResult` | `on_enable_session()` ⇢ `update_control_guard()` → `handle_enable_session()` → `enable_control_session()` |
| `issue_control_window()` | `IssueControlWindowRequest` ⇄ `ControlWindowResult` | `on_issue_control_window()` ⇢ `handle_issue_control_window()` → `update_control_guard()`，批准后调用 `issue_control_window()` |
| `emergency_stop()` | `EmergencyStopRequest` ⇄ `EmergencyStopResult` | `on_emergency_stop()` ⇢ `handle_emergency_stop()` → 清目标、使能和窗口，写入锁存 |
| `reset_control()` | `ResetControlRequest` ⇄ `ResetControlResult` | `on_reset_control()` ⇢ `handle_reset_control()` → `close_control_session()`，清除锁存和连接绑定 |
| 管理连接结束 | 已认证连接的清理回调 | `on_close_connection()` ⇢ `handle_connection_closed()` → `close_control_session()`（拥有当前会话时） |

[消息与编解码](../src/rover/protocol/management_codec.py) · [车端操作](../src/rover/vehicle/management_session.py) · [图 9 管理请求](../README.md#management-request-flow)

</details>

<a id="udp-control"></a>

## 铜色 · UDP 控制

<a id="udp-control-send"></a>

<details>
<summary>桌面出口 · 控制窗口、发送时序和 HMAC</summary>

~~~text
SecureControlWorker._run_loop()
├── 首包或重新开始 → SecureControlSession.start(target)
│   └── open() → _renew_window() ⇄ issue_control_window()
│       → client.enable_session() ⇄ 车端 → send(target)
└── 后续发送 → SecureControlSession.send(target)
    ├── 到达续签时刻 → _renew_window() ⇄ issue_control_window()
    ├── ControlCommand(session_id, seq, target, window_id)
    └── with send_gate → send_windowed_control_command()
        ├── encode_windowed_command()
        │   ├── encode_command() / _validate_window_id()
        │   └── _encode_control_fields() → compute_control_mac() → 组装数据报
        └── UDP sendto() ⇒ 车端 UDP 9999 → 发送返回后递增 seq
~~~

[会话启动和发送](../src/rover/desktop/secure_control.py#L60) · [UDP 发送](../src/rover/transport/udp_transport.py#L129) · [v2 编码](../src/rover/protocol/control_codec.py#L205)

</details>

<a id="udp-control-receive"></a>

<details>
<summary>车端入口 · UDP 接收、HMAC 和准入</summary>

~~~text
vehicle.app.main()
├── try_receive_windowed_control_command(sock, key=guard.control_key)
│   ├── recvfrom() → 无数据时返回 None
│   ├── 已收包但没有活动密钥 → NoActiveControlKeyError
│   └── decode_windowed_command()
│       ├── UTF-8 / JSON → _encode_control_fields()
│       ├── verify_control_mac() → compute_control_mac() / hmac.compare_digest()
│       └── 版本、类型、窗口字段 → decode_command() → ControlCommand
└── update_windowed_command_guard_with_reason(guard, now_s, incoming)
    ├── update_control_guard() → 检查超时和锁存
    ├── control_window_rejection_reason() → 核对当前窗口
    └── _apply_session_command() → 核对使能、会话、序号
        └── 接受时写入 guard.last_accepted 和 guard.last_seq
~~~

[UDP 接收](../src/rover/transport/udp_transport.py#L139) · [v2 解码](../src/rover/protocol/control_codec.py#L222) · [准入裁决](../src/rover/vehicle/control_guard.py#L172) · [窗口判断](../src/rover/vehicle/control_window.py#L47) · [HMAC 实现](../src/rover/protocol/control_auth.py)

</details>

<a id="vehicle-tick"></a>

## 紫色 · 车端仿真

<details>
<summary>CLI 注入管理回调、循环顺序和车辆步进</summary>

~~~text
vehicle.app.cli()
├── load_trusted_credentials() → 准备 management_listener() 上下文
└── main(..., management=...)
    ├── 初始化 ControlGuardState / VehicleState
    ├── 进入管理上下文 → process_management → 绑定控制、遥测 socket
    └── 每轮
        1. monotonic() → process_management(guard) → update_control_guard()
        2. try_receive_windowed_control_command() → 至多一个控制数据报
        3. monotonic() → update_windowed_command_guard_with_reason()
        4. step_vehicle(state, guard.last_accepted, now_s, dt_s)
           ├── target_for_tick() → 选用当前目标，或者保持朝向、目标速度置零
           ├── apply_target() → VehicleState
           └── advance() → 新 VehicleState
        5. 遥测到期 → TelemetrySnapshot(state, guard.fault_latched)
        6. 输出事件 → 可选 record() → 车端 CSV
        7. sleep() → 补齐步长剩余时间
~~~

[车端 CLI](../src/rover/vehicle/app.py#L252) · [仿真循环](../src/rover/vehicle/app.py#L29) · [单步仿真](../src/rover/vehicle/vehicle_runtime.py#L6) · [目标选择](../src/rover/vehicle/control_watchdog.py#L17) · [车辆运动](../src/rover/core/vehicle_model.py)

</details>

<a id="udp-telemetry"></a>

## 青绿色 · UDP 遥测

~~~text
vehicle.app.main() → TelemetrySnapshot(state, fault_latched)
└── send_telemetry() → encode_telemetry() → UDP sendto()
    ├── ⇒ 桌面 UDP 10000 → DesktopConsole.poll_telemetry()
    └── ⇒ 可选观察端 UDP 10001 → demo_udp_telemetry_receiver.main()
~~~

[遥测传输](../src/rover/transport/udp_transport.py#L61) · [遥测编解码](../src/rover/protocol/telemetry_codec.py)

<a id="telemetry-desktop"></a>

<details>
<summary>桌面接收、轨迹和 Qt 绘制</summary>

~~~text
QTimer.timeout ⇢ DesktopConsole.poll_telemetry()
├── try_receive_telemetry() → recvfrom() → decode_telemetry()
├── 更新最近有效接收时刻
├── VehicleMap.set_state()
│   ├── TrajectoryHistory.record()
│   └── QWidget.update() ⇢ VehicleMap.paintEvent()
│       ├── TrajectoryHistory.points()
│       └── screen_point() → world_to_screen()
└── 刷新最近快照读数及遥测状态
~~~

[遥测轮询](../src/rover/desktop/app.py#L508) · [地图绘制](../src/rover/desktop/desktop_map.py) · [轨迹](../src/rover/desktop/trajectory.py)

</details>

<a id="telemetry-observer"></a>

<details>
<summary>只读观察进程</summary>

~~~text
demo_udp_telemetry_receiver.main()
└── UDP bind() → select.select()
    └── try_receive_telemetry() → recvfrom() → decode_telemetry() → print()
~~~

[观察端](../examples/demo_udp_telemetry_receiver.py#L8) · [部署和验收](../README.md#vmware-lan-acceptance)

</details>

<a id="fault-and-recovery"></a>

## 停车与恢复

<details>
<summary>停车、过期、急停、复位及连接关闭</summary>

| 事件 | 函数关系 |
| --- | --- |
| 正常停车 | `stop_motion()` → 本地已有活动目标时 `worker.apply_target(ControlTarget(0, heading))` ⇢ 周期发送零速目标 |
| 停止发包 | `stop_control()` → `worker.stop_sending()` ⇢ 后台停止新发包 → 车端 `update_control_guard()` 检查使能后首包或最后有效包的超时，`target_for_tick()` 选择零速 |
| 遥测过期 | `poll_telemetry()` → `_set_telemetry_control_suspended(True)` → `stop_control()` → 同一停发路径 |
| 急停 | `request_emergency_stop()` → `worker.emergency_stop()` → `_queue_action()` ⇢ `_perform_action()` → `session.stop_sending()` → `client.emergency_stop()` ⇄ `handle_emergency_stop()` |
| 显式复位 | `request_reset()` → `worker.reset_control()` → `_queue_action()` ⇢ `_perform_action()` → `session.reset_control()` ⇄ `handle_reset_control()` → 成功时 `_clear_session()` → `session.open()` |
| 窗口关闭 | `closeEvent()` → `worker.close()` → `wait_closed(0)` 检查后台，尚未退出时由 `poll_secure_status()` 再触发关闭 |
| TLS 连接结束 | `serve_management_connection()` 的 `finally` → `on_close_connection()` ⇢ `handle_connection_closed()` → 拥有当前会话时执行 `close_control_session()`，保留原有锁存 |
| 车端进程退出 | `vehicle.app.main()` 的 `finally` → 有活动会话时 `close_control_session()` → 退出管理上下文 → 设置停止事件、取消待办 Future、`worker.join()` |

[Qt 操作入口](../src/rover/desktop/app.py#L338) · [后台动作](../src/rover/desktop/control_worker.py#L157) · [车端看门狗](../src/rover/vehicle/control_guard.py#L26) · [车端会话](../src/rover/vehicle/management_session.py)

</details>

<a id="experiment-tools"></a>

## 实验入口及回归

<details>
<summary>展开独立进程、离线分析和相关测试</summary>

| 工具或模块 | 入口和关键调用 | 对应代码 |
| --- | --- | --- |
| N0–N3 中继 | `main()` → `relay_controls()` → 顺序实验由 `PacketOrderPolicy.receive()` / `flush_due()` 调度 | [故障中继](../src/rover/transport/udp_control_faults.py) · [顺序策略](../src/rover/transport/udp_control_order.py) · [测试](../tests/test_udp_control_faults.py) |
| N4/N5 中继 | `main()` → 启动 `_read_requests()` 线程和 `relay_controls()` → 队列传递触发信号 | [断流中继](../src/rover/transport/udp_control_outage.py) · [测试](../tests/test_udp_control_outage.py) |
| A10 管理计时 | `main()` → `measure_management()` → `print_summary()` | [计时入口](../examples/demo_management_metrics.py) · [测试](../tests/test_management_metrics.py) |
| 离线汇总 | `main()` → `summarize_trials()` → `_summarize_vehicle()` / `_summarize_relay()` | [汇总入口](../examples/summarize_network_trials.py) · [测试](../tests/test_network_trial_summary.py) |
| 管理和保护 | 记录分派、线程交接、车端准入、急停及复位 | [分派](../tests/test_management_connection.py) · [运行时](../tests/test_management_runtime.py) · [准入](../tests/test_windowed_control_guard.py) · [急停](../tests/test_emergency_stop.py) · [复位](../tests/test_control_reset.py) |
| 桌面和遥测 | 发送取消、窗口状态、数据回传和轨迹 | [后台](../tests/test_control_worker.py) · [窗口](../tests/test_desktop_control.py) · [遥测](../tests/test_udp_telemetry.py) · [轨迹](../tests/test_trajectory.py) |

[实验部署](../README.md#control-outage-lab) · [验收矩阵](../README.md#advanced-acceptance-status) · [验收补充](verification.md)

</details>

<a id="tianmen-lan-protocol"></a>

## 天门山三维联机协议与运行机制

<a id="tianmen-desktop-menu"></a>

### 两种桌面入口和行车菜单

Windows 在启动时用 `--edition ue5` 或 `--edition pyside6` 选择画面。两种入口共用房间、登录与历史。主菜单的车辆展示单独运行，不占驾驶席、不向房间发驾驶输入。见[启动和验证](mountain-engine-migration.md#ue5-24)。

- UE 驾驶进程打开菜单时，本机回环输入中增加可选的 `"menu": true`，关闭后省略。该字段只在 UE 与本机 Python 之间使用。打开时撤销油门、转向和未执行的操作，心跳继续。
- 本机单人和同机双窗暂停共同的运输计时。双窗由打开菜单的驾驶席控制，另一席收到暂停状态。确认后可在本机菜单内发出 `restart`。局域网房间拒绝该操作。
- 联机打开菜单时房间继续运行，本车制动。[驻车逻辑](../src/rover/desktop/tianmen_menu_brake.py)跳过在途快照，确认本车停稳且未驻车才请求一次驻车，避免连续切换。退出菜单保留真实驻车状态。暂时退席、主动结束和失联保护仍按各自的房间规则处理。

<a id="tianmen-android-menu"></a>

<a id="android-041-操作与数据"></a>
### Android 0.4.2 操作与数据

[0.4.2 共享物理](tianmen-physics-32.md#android-042)沿用 0.4.1 的界面。平板单人、同机双人和自建房间都使用 APK 内的模型，作为来宾时读取房主快照。修改公共物理后需一起重建并覆盖更新平板包，保持相同签名。

[安卓主菜单](../examples/android_tianmen_preflight/app/src/main/java/org/rover/tianmen/preflight/TransportHome.java)沿用轻量桌面版的操作层级，原生触控和 OpenGL ES 负责显示。以 PySide6 的驾驶、会车、装卸、保护和结算规则为共同验收标准。 以华为 MatePad Air 横屏为主，手机和竖屏也可用。

| 入口 | 操作与行为 |
| --- | --- |
| 单人运输 | 无需登录。选 A 上山卸货或 B 下山装货，AI 操作另一辆。选短、中、长途和难度后点「出发」。 |
| 同机双人 | 无需登录。选择第一驾驶窗后点「开启双窗」。横屏左右分窗，竖屏上下分窗。两人可同时触控。任一菜单会暂停两车，继续、重开、结束作用于整局。 |
| 局域网联机 | 登录后建房或用六位口令、手填、邀请文件加入。行车菜单只制动本车，停稳后仅请求一次驻车。重连遵循原保护锁定状态。 |
| 运输记录与联机账号 | 本机记录保存在设备私有目录，可以导出 CSV。我的联机记录按当前登录身份从账号服务读取。切换账号时重新登录。 |
| 游戏设置 | 切换流畅或省电模式，查看操作说明。刷新间隔目标分别为 30、50 毫秒，实际帧率取决于设备和场景。 |

1. 点「解除驻车」，点一次右侧「挡位 · 限速」升至 6 km/h，按住油门。点按继续升限速，长按逐级降。P、D、R 显示实际状态。换向前先制动，倒车限速 4.5 km/h。
2. 左手沿盘缘转动。手指转一圈对应方向盘一圈，两侧各最多两圈。手指停住保持当前角度，松手逐渐回正。右侧从上到下是倒车、制动、油门。整车入区停稳、驻车，再点 A 车的卸货或 B 车的装货。
3. 「视角」切换跟车和驾驶室。拖动环视，「全图」支持平移和双指缩放，「镜正」恢复镜头。「换车」只切观察目标，驾驶权限仍在原席位。 三个视角使用同一套控件。顶部显示本车和队友状态，队友失联优先于旧驻车信息。临时提示覆盖画面，不改变方向盘中心和道路画面尺寸。

[本机运输](../examples/android_tianmen_preflight/app/src/main/python/local_delivery.py)由一个后台任务推进，双窗每次共用一帧权威快照，分别处理输入和镜头。固定步长 16 毫秒，限制积压补步。切到后台暂停本机运输，恢复后由玩家继续。[记录模块](../src/rover/desktop/tianmen_history_store.py)在电脑和安卓使用同一套 SQLite 表和 CSV 格式。每台设备单独保存本机数据，完成一局只记一次，主动结束未完成的本机运输不计成绩。联机成绩由服务器归档。

### 连接与座位认证

| 通道 | 默认端口 | 运行职责 |
| --- | --- | --- |
| 账号服务 TCP/TLS | 开发端 `19476` | 检测、注册、登录、发布与解析口令、核销取邀请凭证、签发及兑换座位票据、接收房间事件、提供个人联机记录。 |
| 房间管理 TCP/TLS | 房主 A 座 `P`（`19477`），B 座 `P+1`（`19478`） | 来宾可单独连接一次取得邀请。常规连接负责座位认证、建立会话、驾驶授权及续期、签发控制窗口、驻车及装卸、退出及复位、读取三维实时快照。 |
| 驾驶意图 UDP | 房主 A 座 `P+2`（`19479`），B 座 `P+3`（`19480`） | 当前驾驶员发送带消息认证码的驾驶意图。房主按各座位的有效授权裁决。 |

`P` 是房间基准端口，允许 `1024` 至 `65532`。Windows 或 Android 玩家可创建房间，房间内的仿真由房主进程运行。开发端账号服务与房间可以部署在不同设备。三维玩家从房间 TLS 快照读取实时状态，本文上方的 [UDP 遥测](#udp-telemetry) 对应已有的二维实验链路。 [房间入口](../src/rover/desktop/mountain_lan_client.py) · [账号协议](../src/rover/protocol/tianmen_accounts.py)

账号配置 `tianmen-accounts.json` 保存 `version`、`host`、`port`、`ca_pem`。房间邀请 `.rover-room` 保存 `version`、房主 IPv4 `host`、`base_port`、`seat`、座位 `credential` 及房间公开 CA `ca_pem`。两条 TLS 连接各自校验证书链和服务地址。邀请携带座位凭据，应仅发给受邀玩家。账号口令用于向账号服务注册或登录，房间私钥留在房主设备。 [账号配置与票据作用域](../src/rover/protocol/tianmen_accounts.py) · [邀请格式](../src/rover/desktop/mountain_lan_invite.py) · [TLS 连接](../src/rover/desktop/secure_connection.py)

开发版的[本机服务器列表](../src/rover/desktop/tianmen_profile_store.py)使用 `tianmen-servers.json`，只保存最近十项公开配置。探测所选服务器时客户端按已保存 CA 校验 TLS，再发 `probe_tianmen_account`，不传密码或令牌。不会扫描局域网或自行替换 CA。

1. 玩家通过 `register_tianmen_account` 注册，通过 `login_tianmen_account` 获得登录令牌。房主用令牌与两席作用域调用 `open_tianmen_room`，登记房间编号、路线和难度。文件与手填可直接进入第 2 步。选择[六位口令](../src/rover/vehicle/tianmen_invite_codes.py)时，先取得同格式的邀请。
   - 房主通过 `issue_tianmen_invite` 提交房间编号、发布凭据、地址、基准端口与房间公开 CA。服务核对房间及空席，随机分配六位数字，保存在内存中最多 600 秒。换码撤销旧码和未核销的取邀请凭证。
   - 来宾用登录令牌和口令调用 `resolve_tianmen_invite`。同一账号每分钟至多查询 6 次，同一来源 IP 至多 24 次。房主不能领取本房间来宾席。返回值含地址、端口、座位、公开 CA 和一次性凭证，有效期最多 30 秒且不超过口令期限。
   - 来宾向房主来宾席单独建立 TLS 连接，发送 `redeem_tianmen_invite`。房主用发布凭据调用账号服务的 `redeem_tianmen_invite_grant`，核对房间、空席并核销成功后，直接把座位凭据交给来宾并关闭这条连接。本次操作不授予驾驶权。
2. 驾驶端根据座位及邀请凭据计算作用域，调用 `issue_seat_ticket`。账号服务签发 **30 秒内可成功兑换一次**的票据。相同作用域和未过期是兑换条件。
3. 驾驶端向对应座位的房间 TLS 连接发送 `authenticate`，包含 `client_id`、`credential`、`account_ticket`。房主核对座位凭据，并调用 `redeem_tianmen_room_seat_ticket`，让账号服务核对房间发布凭据、座位及作用域，返回已验证的用户名。`open_session` 建立驾驶会话后，房主用该用户名绑定座位。同一账号在同一房间只能占一个座位，重连需要原账号和新票据。 [账号服务](../src/rover/vehicle/tianmen_accounts.py) · [双座位验证](../src/rover/vehicle/mountain_remote.py) · [房间归档客户端](../src/rover/desktop/tianmen_room_archive_client.py)

### 报文和时间参数

TCP/TLS 上每条应用记录由 **4 字节大端正文长度**和 UTF-8 JSON 正文组成，正文最大 `4096` 字节。管理消息使用 `version=2`、`type`、`request_id`，回包用相同的 `request_id` 对应请求。账号操作每次通过一条 TLS 连接交换请求和 `tianmen_account_result`。房间连接则持续承载同一座位的会话，认证和建会话分别返回 `authentication_result`、`session_opened`，后续操作用 `session_id` 定位会话。 [TCP 记录边界](../src/rover/transport/tcp_records.py) · [管理报文编码](../src/rover/protocol/expert_management_codec.py) · [房间管理客户端](../src/rover/desktop/expert_management_client.py)

| 房间请求 | 关键字段及作用 |
| --- | --- |
| `query_authority`、`acquire_authority`、`set_authority_enabled`、`renew_authority` | 查询、取得、启用和续期驾驶权限。启用和续期带 `generation`，启用成功后经 TLS 收到 `control_key`。 |
| `issue_control_window`、`reset_control` | 用当前 `generation` 申请 `window_id` 和 `lifetime_s`。故障锁存后由独立的 `reset_control` 请求复位。 |
| `mountain_snapshot` | 回包包含 `seat`、`state`、`controls`、`pause_reason`。`state` 包含车辆、路线、难度、累计时间和结算，`controls` 包含各席会话、有效控制、锁存、AI、离席及已验证用户名状态。 |
| `mountain_action`、`mountain_leave`、`mountain_resume` | `action=park` 或 `cargo` 请求驻车切换或装卸。主动退出走 `mountain_leave`，重新领取已离席座位走 `mountain_resume`，其中 `reset_fault` 表示是否同时请求复位。 |

驾驶 UDP 使用 `version=3`、`type=authenticated_control_command`，一个数据报承载一个 UTF-8 JSON，最大 `1200` 字节。字段包括 `session_id`、`generation`（`epoch`、`number`）、`window_id`、`seq`、`drive_input`、`mac`。`drive_input` 包含 `throttle`、`brake`、`steering`、`reverse`、`gear` 和 `forward_speed_limit_mps`。`mac` 是对其余字段排序并紧凑编码后计算的 HMAC-SHA256。UDP 逐帧发送最新意图，接收端检查完整性和时效，无逐包回执。 [控制报文编码](../src/rover/protocol/control_codec.py) · [HMAC](../src/rover/protocol/control_auth.py) · [车辆输入准入](../src/rover/vehicle/control_guard.py)

| 时间参数 | 当前实现和到期行为 |
| --- | --- |
| 账号登录令牌 | 自签发起 `4` 小时。过期后需要重新登录，才能使用依赖令牌的账号服务操作。 |
| 座位票据 | `30` 秒。成功兑换即消耗，每次认证或重连重新申请。 |
| 驾驶授权租约 | `3.0` 秒。客户端每约 `1.0` 秒经 TLS 续期，期满撤销当前授权。 |
| UDP 控制窗口 | `0.25` 秒。客户端约在有效期一半时申请下一窗口，新窗口替换旧窗口。 |
| UDP 看门狗 | `0.5` 秒。启用后等待首个有效意图，收到后从最后一次接受重新计时。持续无有效意图时锁存，清空可执行目标。 |
| 客户端节奏 | 正常循环约每 `0.05` 秒发送驾驶意图。独立 UDP 发送模式下约每 `0.10` 秒查询快照。界面输入超过 `0.20` 秒未刷新时，客户端改发空闲输入。 |

账号服务与房主各自用单调时钟计算时效。驾驶授权的 `epoch` 对应该座位的授权状态实例，`number` 随新授予递增。房主只接受当前会话、当前授权代、当前未过期窗口且 `seq` 严格递增的有效包，并以这些包刷新看门狗。账号令牌与票据负责身份入口，授权租约负责控制权存续，控制窗口与看门狗约束单条控制的时效及输入中断时的保护。 [授权状态](../src/rover/vehicle/control_authority.py) · [授权租约](../src/rover/vehicle/expert_control.py) · [窗口](../src/rover/vehicle/control_window.py) · [看门狗](../src/rover/vehicle/control_watchdog.py)

### 权威状态、掉线与重连

正常开局需要两席收到有效驾驶输入。对局开始后，单席失去有效输入时，房间将失联车停稳并接合驻车，另一名仍有效控制的驾驶员可以继续。两席都无有效真人控制时，房主暂停仿真和局内计时，状态标记为 `drivers_disconnected`。房主当前房间的局域网不可用时，状态标记为 `host_network_unavailable`，房主停住两车并撤销控制授权。开局后，若房主驾驶员仍在席，房间额外锁定房主本车，通过本机状态通知界面。即使房主驾驶连接先关闭，原会话也不能清锁。房客仅因房主暂停不会新增锁定。恢复网络后需重新取得授权，旧授权下的驾驶指令被丢弃。驻车与装卸请求同样由房主核对座位和有效控制状态，暂停期间拒绝执行。 [房主仿真与守卫](../src/rover/vehicle/mountain_remote.py)

**驾驶状态。** 三端按快照中的 `controls` 判断队友状态。开局前从未接入的队友显示「未入场」。开局后，离席且有 AI 接手显示「AI 驾驶」，其余离席显示「已退出」。仍在席时，`connected=false` 优先显示「已断线」，连接存在但 `fault_latched=true` 显示「控制中断」。仅正常在席时才按装卸、驻车、车速显示队友状态。自己失联时，队友行显示「暂无数据」。PySide6 的常驻队友行位于右上进度栏下方，恢复后清除旧警告。 [桌面行车显示](../src/rover/desktop/mountain_view.py) · [联机状态与复位判断](../src/rover/desktop/mountain_lan_session.py)

**退席与恢复。** 开局后，房间收到 `mountain_leave` 并确认一席退出后由 AI 代驾。客户端用原认证会话再取一次快照，确认是否已接管或结算。只有退席回执时，提示稍后查联机记录。未收到回执时保留重连途径。失联本身不会触发退席。返场时，普通失联座位重新申请授权，已由 AI 接替的座位先请求领回。若已触发故障锁存，驾驶员需明确请求复位且车辆处于允许复位的静止状态。重连并重新取得控制后保留驻车，驾驶员主动解除后起步。 [房间保护及接回流程](../src/rover/vehicle/mountain_remote.py) · [客户端恢复流程](../src/rover/desktop/mountain_lan_client.py)

**两种结束方式。** 未完成运输时，房间确认两席均已主动退出就产生失败结算，记录为 `finished`，`result.reason=both_left`。两人同时操作也只结算一次。若一人退席、另一人仅失联，房间保持可返回。Windows 房主可在同一大厅对保留的自建房间[确认关房](final-mountain-transport-scenario.md#tianmen-room-departure)。客户端复核原账号、账号服务和选中的房间后，在房主本机停止服务。未结算时上报 `closed` 后记为 `aborted`，无结算详情。已有结算不会被关房覆盖。

```mermaid
sequenceDiagram
    participant D as 驾驶端
    participant A as Windows 账号服务
    participant R as 权威房间
    R->>A: TLS 登记房间
    D->>A: TLS 登录并申请短期座位票据
    A-->>D: 返回座位票据
    D->>R: 房间 TLS 认证座位凭据及票据
    R->>A: 兑换票据并确认用户名
    D->>R: 建立会话并启用驾驶授权
    D->>R: TLS 申请控制窗口
    D-->>R: UDP 发送带消息认证码的驾驶意图
    D->>R: TLS 请求实时快照
    R-->>D: 返回权威状态
    R->>A: TLS 按序上报座位事件
    opt 驾驶员主动退席
        D->>R: TLS 请求退席
        R-->>D: 确认该席退出
        D->>R: 原会话再取一次快照
        R-->>D: 返回接管状态或结算
    end
    opt 本局已结算
        R->>A: 上报 finished 及结算
    end
    R->>A: 关房时上报 closed
```

### 中央 SQLite 与事件证据

房主通过 `record_tianmen_room_event` 上报 `room_id`、`publisher_key`、`sequence`、`event`、`data`，序号从 `1` 开始。账号服务校验发布凭据，在同一数据库事务内追加事件并更新连续序号，拒绝跳号与同号不同内容。相同序号、类型和内容重复送达时返回成功。房主在收到确认前保留待同步事件，按原序号重试。关闭时仍未确认的记录会提示同步问题，待上传队列保存在房主进程内。 [有序发布](../src/rover/desktop/tianmen_room_archive_client.py) · [SQLite 归档及校验](../src/rover/vehicle/tianmen_room_archive.py)

`tianmen_room_events` 保存已验证驾驶员的 `seat_state`（连接、AI、退席及锁存变化）以及 `started`、`finished`、`closed`。`tianmen_rooms` 保存房间状态和结算，无结算即关闭的房间记作 `aborted`。`tianmen_room_members` 把账号与该局座位关联，`list_tianmen_player_matches` 按登录身份筛选个人历史。中央记录可用于事后查证座位、开始和结算的变化。玩家通过活跃房间的快照获取实时坐标，断线重连沿用仍在运行的房间状态。 [账号部署及个人查询](final-mountain-transport-scenario.md#tianmen-central-accounts) · [安卓建房及复测记录](development-roadmap.md#android-tianmen-host)
