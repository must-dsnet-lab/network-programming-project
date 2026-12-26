"""Entry point for the standalone Windows mountain delivery bundle."""

import argparse
import sys


def _check_menu(edition: str) -> int:
    """Load the same Qt launcher as a normal start and exit before driving."""
    import os

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    from rover.desktop.mountain_delivery_session import DeliverySession

    if edition == "ue5":
        from rover.desktop.tianmen_ue_process import resolve_ue_game
        print(f"UE client: {resolve_ue_game(shared=True)}")
    app = QApplication(sys.argv[:1])
    session = DeliverySession(app, animate=False, edition=edition)
    try:
        session._present_launcher()
        app.processEvents()
        if not session.launcher.isVisible() or not session.launcher.lan_button.isEnabled():
            raise RuntimeError("The launcher did not make the LAN control available.")
        print(f"Rover {edition}: menu and LAN control ready.")
    finally:
        session.dispose()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--accounts"]:
        from rover.vehicle.tianmen_accounts import main as serve
        return serve(argv[1:])

    parser = argparse.ArgumentParser(description="Run Rover's Tianmen haul simulation.", allow_abbrev=False)
    parser.add_argument(
        "--renderer", choices=("auto", "gpu", "software"), default="auto",
        help="choose the graphical delivery renderer (default: auto)",
    )
    parser.add_argument("--edition", choices=("ue5", "pyside6"), help="select the desktop transport menu")
    parser.add_argument("--check-menu", action="store_true", help="check the launcher without driving")
    args = parser.parse_args(argv)
    if args.check_menu:
        return _check_menu(args.edition or "pyside6")

    from rover.desktop.mountain_delivery_session import run_delivery_app

    options = {"edition": args.edition} if args.edition else {}
    return run_delivery_app(render_backend=args.renderer, **options)


if __name__ == "__main__":
    raise SystemExit(main())
