"""Run the shared simulation and check account TLS and basic UDP from Android."""

import json
from math import ceil, isclose, isfinite
from secrets import token_hex
import socket
from time import perf_counter

from rover.core.mountain_simulation import MAX_STEP_S, MountainDriveInput
from rover.core.mountain_traffic import TransportAction
from rover.core.tianmen_delivery import build_delivery
from rover.desktop.tianmen_account_client import _exchange
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile


_STEPS = 100
_UDP_TIMEOUT_S = 2.0
_CONFIG_LIMIT = 16_384


def run_simulation() -> str:
    started = perf_counter()
    scene, simulation = build_delivery("short", "normal", ai_truck=None)
    scene_ms = (perf_counter() - started) * 1000
    route = simulation.delivery
    if route is None or not scene.road.samples or not scene.terrain.heights_m:
        return json.dumps({"ok": False, "detail": "短途地图的数据不完整。"}, ensure_ascii=False)
    if simulation.toggle_parking_brake("A") is not TransportAction.RELEASED:
        return json.dumps({"ok": False, "detail": "A 车无法从起始站解除驻车。"}, ensure_ascii=False)

    initial_m = simulation.vehicle("A").truck.s_m
    drive = MountainDriveInput(0.6, 0.0, 0.0)
    brake = MountainDriveInput(0.0, 1.0, 0.0)
    timings_ms = []
    started = perf_counter()
    for _ in range(_STEPS):
        tick_started = perf_counter()
        simulation.step(drive, brake, MAX_STEP_S)
        timings_ms.append((perf_counter() - tick_started) * 1000)
    wall_ms = (perf_counter() - started) * 1000
    truck_a, truck_b = simulation.vehicle("A"), simulation.vehicle("B")
    travelled_m = truck_a.truck.s_m - initial_m
    if not all(isfinite(value) for truck in (truck_a.truck, truck_b.truck) for value in (
        truck.x_m, truck.y_m, truck.z_m, truck.heading_rad, truck.s_m, truck.speed_mps,
    )):
        return json.dumps({"ok": False, "detail": "仿真产生了无效的车辆状态。"}, ensure_ascii=False)

    p95_step_ms = sorted(timings_ms)[ceil(0.95 * len(timings_ms)) - 1]
    advanced = (
        isclose(simulation.elapsed_s, _STEPS * MAX_STEP_S)
        and travelled_m > 0.0 and truck_a.truck.speed_mps > 0.0 and not truck_a.collision
        and truck_b.parking_brake and truck_b.truck.speed_mps == 0.0
    )
    detail = (
        f"真实短途 {route.length_m:.0f} 米，运行 {_STEPS} 个 {MAX_STEP_S * 1000:.0f} ms 仿真步。"
        f"A 车前进 {travelled_m:.2f} 米，B 车维持驻车。单步 P95 {p95_step_ms:.2f} ms。"
        if advanced else "仿真未达到预期的车辆状态或时间。"
    )
    return json.dumps({
        "ok": advanced,
        "detail": detail,
        "metrics": {
            "route": route.key,
            "route_length_m": route.length_m,
            "road_samples": len(scene.road.samples),
            "terrain_rows": len(scene.terrain.heights_m),
            "step_s": MAX_STEP_S,
            "steps": _STEPS,
            "elapsed_s": simulation.elapsed_s,
            "truck_a_distance_m": travelled_m,
            "truck_b_speed_mps": truck_b.truck.speed_mps,
            "scene_ms": scene_ms,
            "wall_ms": wall_ms,
            "p95_step_ms": p95_step_ms,
        },
    }, ensure_ascii=False, allow_nan=False)


def _check_account_tls(profile: TianmenAccountProfile) -> tuple[bool, str]:
    try:
        # Empty identifiers cannot match an account. The expected refusal proves
        # the production endpoint handled a framed request after verifying TLS.
        reply = _exchange(profile, "login_tianmen_account", username="", password="")
    except TianmenAccountError as exc:
        return False, str(exc)
    if reply != {"ok": False, "reason": "invalid_login"}:
        return False, "账号服务的预检响应与预期不符。"
    return True, "账号服务 TLS 证书已校验，收到预期的匿名预检响应。"


def _check_udp(host: str, port: int) -> tuple[bool, str]:
    if type(port) is not int or not 1 <= port <= 65535:
        return False, "UDP 预检端口无效。"
    packet = f"rover-tianmen-preflight-v1:{token_hex(16)}".encode("ascii")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as channel:
            channel.settimeout(_UDP_TIMEOUT_S)
            channel.connect((host, port))
            channel.send(packet)
            reply = channel.recv(len(packet) + 1)
    except TimeoutError:
        return False, "UDP 回包超时，请检查 Windows 预检应答器、入站规则和网络互访。"
    except OSError:
        return False, "UDP 发送或接收失败，请确认预检端口及局域网连接。"
    if reply != packet:
        return False, "UDP 回包与本次预检消息不一致。"
    return True, "收到 Windows UDP 预检应答器的匹配回包。"


def check_network(account_config_json: str, probe_port: int) -> str:
    try:
        if len(account_config_json.encode("utf-8")) > _CONFIG_LIMIT:
            raise ValueError
        config = json.loads(account_config_json)
        if (not isinstance(config, dict) or config.keys() != {"version", "host", "port", "ca_pem"}
                or type(config["version"]) is not int or config["version"] != 1):
            raise ValueError
        profile = TianmenAccountProfile(config["host"], config["port"], config["ca_pem"])
    except (ValueError, RecursionError, TianmenAccountError):
        detail = "无法使用账号配置。请选择 Windows 开发端生成的公开配置文件。"
        return json.dumps({
            "ok": False, "detail": detail, "tls_ok": False, "udp_ok": False,
            "tls_detail": "未检测，账号配置无效。", "udp_detail": "未检测，账号配置无效。",
        }, ensure_ascii=False)

    tls_ok, tls_detail = _check_account_tls(profile)
    udp_ok, udp_detail = _check_udp(profile.host, probe_port)
    passed = tls_ok and udp_ok
    return json.dumps({
        "ok": passed, "detail": "可连接 Windows 账号服务和 UDP 应答器。" if passed else "局域网预检未全部通过。",
        "tls_ok": tls_ok, "udp_ok": udp_ok, "tls_detail": tls_detail, "udp_detail": udp_detail,
    }, ensure_ascii=False)
