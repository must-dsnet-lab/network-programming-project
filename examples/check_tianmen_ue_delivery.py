"""Run two short deliveries through the Qt lobby, optionally rendering in real time."""

import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
from subprocess import Popen
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel

from rover.desktop.mountain_delivery_session import DeliverySession
from rover.desktop.tianmen_ue_process import run_ue_delivery


def _wait_for_result(app: QApplication, session: DeliverySession, timeout: int) -> None:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        app.processEvents()
        if session.launcher.ue_button.isVisible():
            raise RuntimeError(session.launcher.ue_error.text() or "UE quit before settlement")
        dialog = session.result_dialog
        if dialog is not None and dialog.isVisible() and session.history_status.startswith("已保存"):
            labels = {label.text() for label in dialog.findChildren(QLabel) if label.isVisible()}
            if not {"运输完成", "卸货已完成", "装货已完成"} <= labels:
                raise RuntimeError("Incomplete delivery in the result dialog")
            return
        if "失败" in session.history_status:
            raise RuntimeError(session.history_status)
        sleep(.01)
    raise RuntimeError("Timed out waiting for UE settlement and local history")


def _check_history(history: Path, count: int) -> tuple[float, float]:
    with closing(sqlite3.connect(history)) as db:
        rows = db.execute(
            "SELECT match_id, route_key, difficulty, succeeded, elapsed_s, bay_wait_s "
            "FROM local_matches ORDER BY rowid"
        ).fetchall()
    if len(rows) != count or any(row[1:4] != ("short", "normal", 1) for row in rows):
        raise RuntimeError("Expected exactly one successful short delivery per lobby launch")
    with history.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        next(reader)
        if sorted(row[0] for row in reader) != sorted(row[0] for row in rows):
            raise RuntimeError("CSV and SQLite results do not match")
    return rows[-1][4], rows[-1][5]


def _verify_realtime(args: list[str], wall_s: float, elapsed_s: float) -> str:
    # Inspect the log of this exact child, even on a repeat run in the same directory.
    log = Path(next(arg.removeprefix("-ABSLOG=") for arg in args if arg.startswith("-ABSLOG=")))
    text = log.read_text(encoding="utf-8", errors="replace")
    markers = ("Creating D3D12 RHI", "TIANMEN_DELIVERY phase=passing ", "done=1 success=1")
    if not all(marker in text for marker in markers):
        raise RuntimeError(f"Missing rendered pass or settlement in {log.name}")
    if "r.Shadow.Virtual.Enable:1" not in text:
        raise RuntimeError(f"Missing virtual shadow map configuration in {log.name}")
    if wall_s + 0.1 < elapsed_s:
        raise RuntimeError("Unexpected accelerated playback during real-time check")
    if "[VSM] Non-Nanite Marking Job Queue overflow" in text:
        raise RuntimeError(f"VSM marking queue overflow in {log.name}")
    return log.name


def run_check(app: QApplication, game: Path, output: Path, *, realtime: bool = False) -> list[dict]:
    children = []
    rounds = []

    def record_process(*args, **kwargs):
        child = Popen(*args, **kwargs)
        children.append(child)
        return child

    def replay(stop: Event):
        # Keep the actual child handles so a clean exit is verified before the next launch.
        with patch("rover.desktop.tianmen_ue_process.subprocess.Popen", new=record_process):
            return run_ue_delivery(stop, game=game, check="realtime" if realtime else "route", log_dir=output)

    output.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output) as folder:
        history = Path(folder) / "history.sqlite3"
        session = DeliverySession(app, history_path=history, ue_runner=replay)
        lobby = session.launcher
        try:
            lobby.show()
            for number in (1, 2):
                app.processEvents()
                if not lobby.ue_button.isVisible() or not lobby.ue_button.isEnabled():
                    raise RuntimeError("UE entry is unavailable in the lobby")
                started = monotonic()
                lobby.ue_button.click()
                _wait_for_result(app, session, 420 if realtime else 180)
                wall_s = monotonic() - started
                if len(children) != number or children[-1].poll() != 0:
                    raise RuntimeError("UE process did not exit cleanly before settlement")
                elapsed, waited = _check_history(history, number)
                evidence = {}
                if realtime:
                    evidence = dict(log=_verify_realtime(children[-1].args, wall_s, elapsed),
                                    wall_s=round(wall_s, 3), realtime=True)
                session.result_dialog.lobby_button.click()
                app.processEvents()
                if session.result_dialog is not None or not lobby.ue_button.isVisible() or lobby.choice:
                    raise RuntimeError("The result dialog did not return to the lobby")
                rounds.append(dict(round=number, pid=children[-1].pid, exit_code=0, elapsed_s=round(elapsed, 3),
                                   bay_wait_s=round(waited, 3), history_rows=number, lobby_ready=True, **evidence))
        finally:
            session.dispose()
    return rounds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--realtime", action="store_true", help="Run both trips in real time at 2560x1600 offscreen")
    parser.add_argument("--output", type=Path, required=True, help="Evidence directory for UE logs and JSON")
    args = parser.parse_args()
    app = QApplication(["check_tianmen_ue_delivery", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    report = args.output / "delivery-lobby.json"
    try:
        rounds = run_check(app, args.game, args.output, realtime=args.realtime)
    except Exception as error:
        if args.output.is_dir():
            report.write_text(json.dumps(dict(ok=False, error=str(error)), ensure_ascii=False), encoding="utf-8")
        raise
    data = json.dumps(dict(ok=True, rounds=rounds), indent=2)
    report.write_text(data + "\n", encoding="utf-8")
    print(data)


if __name__ == "__main__":
    main()
