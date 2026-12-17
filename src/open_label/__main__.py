"""Command line entry point: `python -m open_label`."""

import argparse

from open_label import __version__


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="open-label", description="Label designer.")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="serve the UI in the default web browser instead of a desktop window",
    )
    parser.add_argument("--port", type=int, help="HTTP port (default: automatic)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    from open_label.app import run  # import late: NiceGUI startup is slow

    run(native=not args.browser, port=args.port)


if __name__ in {"__main__", "__mp_main__"}:
    main()
