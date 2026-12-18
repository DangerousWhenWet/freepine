"""Command line entry point: `python -m open_label`."""

import argparse
import sys

from open_label import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="open-label", description="Label designer.")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="serve the UI in the default web browser instead of a desktop window",
    )
    parser.add_argument("--port", type=int, help="HTTP port (default: automatic)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    dump_parser = commands.add_parser(
        "dump",
        help="print a document as text (for git diff)",
        description="Print document.json and the asset list of a .olabel file.",
    )
    dump_parser.add_argument("file", help="the .olabel file")
    args = parser.parse_args(argv)

    if args.command == "dump":
        from open_label.document.dump import dump
        from open_label.document.serialize import DocumentError

        try:
            dump(args.file, sys.stdout)
        except (OSError, DocumentError) as error:
            print(f"open-label dump: {args.file}: {error}", file=sys.stderr)
            return 1
        return 0

    from open_label.app import run  # import late: NiceGUI startup is slow

    run(native=not args.browser, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
elif __name__ == "__mp_main__":
    main()  # NiceGUI's native window process; it must not exit here
