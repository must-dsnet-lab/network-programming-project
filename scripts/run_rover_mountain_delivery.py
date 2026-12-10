"""Entry point for the standalone Windows mountain delivery bundle."""

import argparse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Rover's Tianmen haul simulation.", allow_abbrev=False)
    parser.add_argument(
        "--renderer", choices=("auto", "gpu", "software"), default="auto",
        help="choose the graphical delivery renderer (default: auto)",
    )
    args = parser.parse_args(argv)

    from rover.desktop.mountain_delivery_session import run_delivery_app

    return run_delivery_app(render_backend=args.renderer)


if __name__ == "__main__":
    raise SystemExit(main())
