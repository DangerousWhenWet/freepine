"""Command line entry point: `python -m freepine`."""

import argparse
import io
import sys

from freepine import __version__


def _dump(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="freepine dump",
        description="Print document.json and the asset list of a .fpine file (for git diff).",
    )
    parser.add_argument("file", help="the .fpine file")
    args = parser.parse_args(argv)

    from freepine.document.dump import dump
    from freepine.document.serialize import DocumentError

    try:
        dump(args.file, sys.stdout)
    except (OSError, DocumentError) as error:
        print(f"freepine dump: {args.file}: {error}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # None in a Windows program without a console
            # A Windows console or pipe cannot show every character: never stop for one.
            stream.reconfigure(errors="backslashreplace")
    if argv[:1] == ["dump"]:
        return _dump(argv[1:])
    if argv[:1] in (["render"], ["validate"], ["print"]):
        from freepine import commands

        run_command = {
            "render": commands.render,
            "validate": commands.validate,
            "print": commands.print_,
        }[argv[0]]
        return run_command(argv[1:])

    operator = argv[:1] == ["run"]
    if operator:
        argv = argv[1:]
    parser = argparse.ArgumentParser(
        prog="freepine run" if operator else "freepine",
        description="Print in Operator mode."
        if operator
        else "Label designer. Use freepine run FILE for Operator mode.",
        epilog="Other commands: freepine render FILE --out LABEL.pdf writes a label to PDF or "
        "PNG. freepine validate FILE checks it with every record. "
        "freepine print FILE --printer QUEUE prints it. "
        "freepine dump FILE prints a document as text (for git diff).",
    )
    parser.add_argument("file", nargs="?", help="a .fpine document to open")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="serve the UI in the default web browser instead of a desktop window",
    )
    parser.add_argument("--port", type=int, help="HTTP port (default: automatic)")
    parser.add_argument(
        "--no-show",
        action="store_true",
        help="with --browser: serve only, do not open a browser",
    )
    parser.add_argument(
        "--self-test",
        nargs="?",
        const="",
        metavar="DIR",
        help="check the installation without a window; with DIR, keep the test output there",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if args.self_test is not None:
        from pathlib import Path

        from freepine.selftest import run as self_test

        out_dir = Path(args.self_test) if args.self_test else None
        if sys.stdout is not None:
            return self_test(sys.stdout, out_dir)
        # The packaged Windows program has no console: the report goes to a file in DIR.
        if out_dir is None:
            return self_test(io.StringIO(), None)
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / "self-test.txt").open("w", encoding="utf-8") as report:
            return self_test(report, out_dir)

    if operator and not args.file:
        parser.error("Operator mode needs a label file.")
    from freepine.app import run  # import late: NiceGUI startup is slow

    run(
        native=not args.browser,
        port=args.port,
        file=args.file,
        show=not args.no_show,
        **({"operator": True} if operator else {}),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
elif __name__ == "__mp_main__":
    main()  # NiceGUI's native window process; it must not exit here
