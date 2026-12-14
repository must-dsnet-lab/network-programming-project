"""Run a pair of deliveries or all 18 route, difficulty and seat combinations through the Qt lobby."""

import argparse
from contextlib import closing
import csv
from itertools import product
import json
from pathlib import Path
import re
import sqlite3
from subprocess import Popen
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from typing import NamedTuple
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QComboBox, QLabel

from rover.core.tianmen_delivery import DELIVERY_ROUTES
from rover.desktop.mountain_delivery_launch import _DIFFICULTIES
from rover.desktop.mountain_delivery_session import DeliverySession
from rover.desktop.tianmen_ue_process import run_ue_delivery


_PAIRS = ("AA", "AB", "BA", "BB")
_ROUTES = {route.key: route for route in DELIVERY_ROUTES}


class _Trip(NamedTuple):
    route: str
    difficulty: str
    player: str

    @property
    def default_course(self) -> bool:
        return self.route == "short" and self.difficulty == "normal"


def _select(selector: QComboBox, value: str) -> None:
    index = selector.findData(value)
    if not selector.isVisible() or not selector.isEnabled() or index < 0:
        raise RuntimeError(f"Cannot select {value} in the lobby")
    selector.setCurrentIndex(index)


def _wait_for_result(app: QApplication, session: DeliverySession, timeout: int, trip: _Trip) -> None:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        app.processEvents()
        if session.launcher.ue_button.isVisible():
            raise RuntimeError(session.launcher.ue_error.text() or "UE quit before settlement")
        dialog = session.result_dialog
        if dialog is not None and dialog.isVisible() and session.history_status.startswith("已保存"):
            labels = {label.text() for label in dialog.findChildren(QLabel) if label.isVisible()}
            if not {"运输完成", _ROUTES[trip.route].label, "卸货已完成", "装货已完成"} <= labels:
                raise RuntimeError("Incorrect route or incomplete delivery in the result dialog")
            other = "B" if trip.player == "A" else "A"
            required = (f"你驾驶 {trip.player} 车", f"AI 驾驶 {other} 车", _DIFFICULTIES[trip.difficulty])
            if not any(all(field in text for field in required) for text in labels):
                raise RuntimeError("Incorrect driver or difficulty in the result dialog")
            return
        if "失败" in session.history_status:
            raise RuntimeError(session.history_status)
        sleep(.01)
    raise RuntimeError("Timed out waiting for UE settlement and local history")


def _check_history(
    history: Path, count: int, *, players: str = "AA", trips: list[_Trip] | None = None,
) -> tuple[float, float]:
    if trips is None:
        trips = [_Trip("short", "normal", player) for player in players]
    with closing(sqlite3.connect(history)) as db:
        rows = db.execute(
            "SELECT match_id, route_key, route_label, difficulty, succeeded, elapsed_s, bay_wait_s "
            "FROM local_matches ORDER BY rowid"
        ).fetchall()
        vehicles = db.execute(
            "SELECT match_id, seat, driver_kind, cargo_serviced FROM local_match_vehicles"
        ).fetchall()
    if len(rows) != count or count > len(trips):
        raise RuntimeError("Expected exactly one SQLite record per lobby launch")
    assignments = {}
    for row, trip in zip(rows, trips):
        if row[1:5] != (trip.route, _ROUTES[trip.route].label, trip.difficulty, 1):
            raise RuntimeError(f"Incorrect route, difficulty or result in SQLite for {trip}")
        assignments[row[0]] = trip
    expected = [(key, seat, "human" if seat == trip.player else "ai", 1)
                for key, trip in assignments.items() for seat in ("A", "B")]
    if sorted(vehicles) != sorted(expected):
        raise RuntimeError("Incorrect driver or missing cargo service in SQLite")
    # CSV is newest-first. Match by ID rather than assuming the SQLite order.
    with history.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
        records = list(csv.DictReader(stream))
    if sorted(row["对局编号"] for row in records) != sorted(assignments):
        raise RuntimeError("CSV and SQLite results do not match")
    for row in records:
        trip = assignments[row["对局编号"]]
        if (row["路线"], row["难度"], row["结果"]) != (_ROUTES[trip.route].label, _DIFFICULTIES[trip.difficulty], "完成"):
            raise RuntimeError(f"Incorrect route, difficulty or result in CSV for {trip}")
        for seat in ("A", "B"):
            driver = "玩家" if seat == trip.player else "AI"
            if row[f"{seat} 车驾驶方式"] != driver or row[f"{seat} 车货运完成"] != "是":
                raise RuntimeError("Incorrect driver or missing cargo service in CSV")
    return rows[-1][5], rows[-1][6]


def _verify_positions(text: str, trip: _Trip, log: Path, passing: re.Match) -> None:
    route = _ROUTES[trip.route]
    # One truck waits in the bay while the other's front edge enters it.
    # Requiring both chassis centers inside would reject a valid first passing frame.
    first = dict(re.findall(r"(\w+)=(\S+)", passing[1]))
    if first.get("loaded") != "1/0":
        raise RuntimeError(f"Incorrect cargo at passing in {log.name}")
    lo, hi = route.bay_zone
    if not any(lo <= float(first.get(seat, -1)) <= hi for seat in ("A", "B")):
        raise RuntimeError(f"Missing pass in the {trip.route} bay in {log.name}")
    terminal = re.search(r"\bTIANMEN_DELIVERY phase=complete\b(.*)done=1 success=1\b", text[passing.end():])
    final = dict(re.findall(r"(\w+)=(\S+)", terminal[1])) if terminal else {}
    if final.get("loaded") != "0/1":
        raise RuntimeError(f"Incorrect final cargo in {log.name}")
    for seat in ("A", "B"):
        lo, hi = route.station_zone(worksite=seat == "A")
        if not lo <= float(final.get(seat, -1)) <= hi:
            raise RuntimeError(f"{seat} finished outside its {trip.route} station in {log.name}")


def _verify_log(
    args: list[str], trip: _Trip | None, *, legacy_a: bool = False, realtime: bool = False,
    wall_s: float = 0.0, elapsed_s: float = 0.0,
) -> str | None:
    # Inspect only this child, even on a repeat run in the same directory.
    log = next((Path(arg.removeprefix("-ABSLOG=")) for arg in args if arg.startswith("-ABSLOG=")), None)
    if log is None:
        if legacy_a and not realtime:
            return None
        raise RuntimeError("Missing UE log path")
    text = log.read_text(encoding="utf-8", errors="replace")
    if trip is not None:
        seats = re.findall(r"\bTIANMEN_DELIVERY_SEAT\b(.*)", text)
        if not seats and not legacy_a:
            raise RuntimeError(f"Missing UE seat in {log.name}")
        for seat in seats:
            fields = dict(re.findall(r"(\w+)=(\S+)", seat))
            if fields.get("player") != trip.player:
                raise RuntimeError(f"Incorrect UE seat in {log.name}, expected {trip.player}")
            # 1.3 logged just the player. Only short/normal can be inferred from that build.
            if not trip.default_course or "route" in fields or "difficulty" in fields:
                if (fields.get("route"), fields.get("difficulty")) != (trip.route, trip.difficulty):
                    raise RuntimeError(f"Incorrect UE route or difficulty in {log.name}, expected {trip}")
    passing = re.search(r"\bTIANMEN_DELIVERY phase=passing\b(.*)", text)
    if not passing or "done=1 success=1" not in text[passing.end():]:
        raise RuntimeError(f"Missing pass or successful settlement in {log.name}")
    if trip is not None and ("loaded=" in passing[1] or " A=" in passing[1] or not trip.default_course):
        _verify_positions(text, trip, log, passing)
    if re.search(r"(?:Warning:|Error:)\s*\[VSM\][^\n]*\boverflow\b|\[VSM\] Non-Nanite Marking Job Queue overflow",
                 text, re.IGNORECASE):
        raise RuntimeError(f"VSM overflow in {log.name}")
    if realtime:
        if "Creating D3D12 RHI" not in text:
            raise RuntimeError(f"Missing rendered pass in {log.name}")
        if "r.Shadow.Virtual.Enable:1" not in text:
            raise RuntimeError(f"Missing virtual shadow map configuration in {log.name}")
        if wall_s + 0.1 < elapsed_s:
            raise RuntimeError("Unexpected accelerated playback during real-time check")
    return log.name


def _verify_realtime(args: list[str], wall_s: float, elapsed_s: float) -> str:
    return _verify_log(args, None, realtime=True, wall_s=wall_s, elapsed_s=elapsed_s)


def run_check(
    app: QApplication, game: Path, output: Path, *, realtime: bool = False, players: str = "AA",
    route: str = "short", difficulty: str = "normal", matrix: bool = False,
) -> list[dict]:
    if players not in _PAIRS:
        raise ValueError("Select two player seats from A and B")
    if route not in _ROUTES or difficulty not in _DIFFICULTIES:
        raise ValueError("Unknown route or difficulty")
    if matrix:
        trips = [_Trip(*fields) for fields in product(_ROUTES, _DIFFICULTIES, "AB")]
    else:
        trips = [_Trip(route, difficulty, player) for player in players]
    children = []
    rounds = []

    def record_process(args, **kwargs):
        child = Popen(args, **kwargs)
        children.append((child, args))
        return child

    def replay(stop: Event, *, player: str = "A", route: str = "short", difficulty: str = "normal"):
        expected = trips[len(children)]
        if (route, difficulty, player) != expected:
            raise RuntimeError(f"Lobby sent an incorrect route, difficulty or player, expected {expected}")
        # Keep the actual child handles so a clean exit is verified before the next launch.
        with patch("rover.desktop.tianmen_ue_process.subprocess.Popen", new=record_process):
            mode = "realtime" if realtime else "route"
            options = {} if expected.default_course else dict(route=route, difficulty=difficulty)
            if player == "B":
                options["player"] = player
            return run_ue_delivery(stop, game=game, check=mode, log_dir=output, **options)

    output.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output) as folder:
        history = Path(folder) / "history.sqlite3"
        session = DeliverySession(app, history_path=history, ue_runner=replay)
        lobby = session.launcher
        try:
            lobby.show()
            for number, trip in enumerate(trips, 1):
                app.processEvents()
                if not lobby.ue_button.isVisible() or not lobby.ue_button.isEnabled():
                    raise RuntimeError("UE entry is unavailable in the lobby")
                _select(lobby.ue_route_input, trip.route)
                _select(lobby.ue_difficulty_input, trip.difficulty)
                _select(lobby.ue_role_input, trip.player)
                started = monotonic()
                lobby.ue_button.click()
                # Long runs include the entire 5.9 km ascent, plus startup and waiting in the bay.
                timeout = 180 + int(_ROUTES[trip.route].length_m / (2 if realtime else 12))
                _wait_for_result(app, session, timeout, trip)
                wall_s = monotonic() - started
                if len(children) != number or children[-1][0].poll() != 0:
                    raise RuntimeError("UE process did not exit cleanly before settlement")
                child, args = children[-1]
                # Only the legacy A-only build predates the explicit UE seat marker.
                elapsed, waited = _check_history(history, number, trips=trips)
                legacy = trip.default_course and not matrix and players == "AA"
                log = _verify_log(args, trip, legacy_a=legacy, realtime=realtime, wall_s=wall_s, elapsed_s=elapsed)
                session.result_dialog.lobby_button.click()
                app.processEvents()
                if session.result_dialog is not None or not lobby.ue_button.isVisible() or lobby.choice:
                    raise RuntimeError("The result dialog did not return to the lobby")
                rounds.append(dict(round=number, **trip._asdict(), service="unload" if trip.player == "A" else "load",
                                   pid=child.pid, exit_code=0, elapsed_s=round(elapsed, 3),
                                   bay_wait_s=round(waited, 3), history_rows=number, lobby_ready=True,
                                   log=log, wall_s=round(wall_s, 3), realtime=realtime))
        finally:
            session.dispose()
    return rounds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--players", choices=_PAIRS, help="Driver for the first and second trips (default AA)")
    parser.add_argument("--route", choices=_ROUTES, help="Route for both trips (default short)")
    parser.add_argument("--difficulty", choices=_DIFFICULTIES, help="Difficulty for both trips (default normal)")
    parser.add_argument("--matrix", action="store_true", help="Run AB on every route and difficulty in one lobby")
    parser.add_argument("--realtime", action="store_true", help="Run in real time at 2560x1600 offscreen")
    parser.add_argument("--output", type=Path, required=True, help="Evidence directory for UE logs and JSON")
    args = parser.parse_args()
    if args.matrix and (args.players or args.route or args.difficulty):
        parser.error("--matrix already selects all routes, difficulties and players")
    app = QApplication(["check_tianmen_ue_delivery", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    report = args.output / "delivery-lobby.json"
    try:
        rounds = run_check(app, args.game, args.output, realtime=args.realtime, players=args.players or "AA",
                           route=args.route or "short", difficulty=args.difficulty or "normal", matrix=args.matrix)
    except Exception as error:
        if args.output.is_dir():
            report.write_text(json.dumps(dict(ok=False, error=str(error)), ensure_ascii=False), encoding="utf-8")
        raise
    data = json.dumps(dict(ok=True, rounds=rounds), indent=2)
    report.write_text(data + "\n", encoding="utf-8")
    print(data)


if __name__ == "__main__":
    main()
