"""Commands without a window: `freepine render` (#242), `freepine validate` (#243) and
`freepine print` (#244).

Exit status: 0 for success, 1 for an error, 2 for wrong arguments, and 3 when `validate`
found only warnings or `print` stopped because of warnings. Results go to standard output,
and other messages to standard error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

MIN_DPI, MAX_DPI = 50, 2400
DEFAULT_DPI = 300


def _dpi(text: str) -> int:
    if not text.isdecimal() or not MIN_DPI <= int(text) <= MAX_DPI:
        raise argparse.ArgumentTypeError(f"use a whole number from {MIN_DPI} to {MAX_DPI}")
    return int(text)


def _setting(text: str) -> tuple[str, str]:
    name, equals, value = text.partition("=")
    if not equals or not name.strip():
        raise argparse.ArgumentTypeError(f"{text!r} is not NAME=VALUE")
    return name.strip(), value


def _output(text: str) -> Path:
    path = Path(text)
    if path.suffix.lower() not in (".pdf", ".png"):
        raise argparse.ArgumentTypeError("the file name must end with .pdf or .png")
    return path


def add_label_arguments(parser: argparse.ArgumentParser) -> None:
    """The label, its data and its form values: the same for each command."""
    parser.add_argument("file", help="the .fpine file")
    parser.add_argument(
        "--data", metavar="FILE", help="a CSV or Excel file to use as the label's data"
    )
    parser.add_argument(
        "--records", metavar="LIST", help='record numbers, such as "3-7,12" (default: all)'
    )
    parser.add_argument(
        "--set",
        dest="settings",
        metavar="NAME=VALUE",
        type=_setting,
        action="append",
        default=[],
        help="the value of a field that the label asks for; can be used more than once",
    )
    parser.add_argument(
        "--trust-query",
        action="store_true",
        help="run the SQL queries of the label without the approval in Freepine: read them first",
    )
    parser.add_argument(
        "--trust-network",
        action="store_true",
        help="read files from the network folders that the label names, without the approval in "
        "Freepine (Windows only)",
    )


def render(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="freepine render",
        description="Write a label to PDF or PNG, once for each record.",
    )
    add_label_arguments(parser)
    parser.add_argument("--out", required=True, type=_output, help="the PDF or PNG file to write")
    parser.add_argument(
        "--dpi",
        type=_dpi,
        default=DEFAULT_DPI,
        help=f"the printer resolution (default: {DEFAULT_DPI})",
    )
    parser.add_argument(
        "--skip-invalid",
        action="store_true",
        help="leave out records that cannot print, instead of stopping",
    )
    args = parser.parse_args(argv)

    from freepine.headless import CommandError

    try:
        files = _render(args)
    except (CommandError, OSError) as error:
        _say(f"freepine render: {error}")
        return 1
    for file in files:
        print(file)
    return 0


def _say(message: str) -> None:
    print(message, file=sys.stderr)


def _render(args: argparse.Namespace) -> list[Path]:
    from freepine.headless import CommandError, HeadlessLabel
    from freepine.render.skia_output import to_pdf, to_png

    if not args.out.absolute().parent.is_dir():
        raise CommandError(f"The folder {args.out.absolute().parent} does not exist.")
    label = HeadlessLabel.open(args.file, args.trust_query, args.trust_network)
    if args.data is not None:
        label.use_data(args.data)
    label.set_inputs(dict(args.settings))
    job = label.job(args.records)
    blocked = job.blocked()
    scenes = [] if blocked else label.scenes(job, args.dpi)
    for warning in label.warnings(job, scenes, args.dpi):
        _say(f"warning: {warning}")
    if blocked:
        raise CommandError(blocked)
    if job.skipped and not args.skip_invalid:
        raise CommandError("Nothing was written. Use --skip-invalid to leave out these records.")

    if args.out.suffix.lower() == ".pdf":
        output = {args.out: to_pdf([s for _, s in scenes], label.fonts)}
    else:
        output = {
            file: to_png(scene, label.fonts, args.dpi, antialias=False)
            for file, scene in zip(
                _png_names(args.out, [r for r, _ in scenes]), (s for _, s in scenes), strict=True
            )
        }
    for file, content in output.items():
        _write(file, content)
    return list(output)


def _png_names(out: Path, records: list[int]) -> list[Path]:
    """`label.png` for one label, `label-07.png` with the record number for more."""
    if len(records) == 1:
        return [out]
    digits = len(str(max(records) + 1))
    return [out.with_name(f"{out.stem}-{r + 1:0{digits}}{out.suffix}") for r in records]


def _write(file: Path, content: bytes) -> None:
    """Write the whole file, or leave the old one as it was."""
    temporary = file.with_name(f".{file.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(content)
        os.replace(temporary, file)
    finally:
        temporary.unlink(missing_ok=True)


# ------------------------------------------------------------------------------ validate

STATUS = {"clean": 0, "errors": 1, "warnings": 3}


def validate(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="freepine validate",
        description="Check a label with every record, as before printing.",
        epilog="Exit status: 0 no problems, 1 errors, 2 wrong arguments, 3 only warnings.",
    )
    add_label_arguments(parser)
    parser.add_argument(
        "--profile",
        metavar="PRINTER",
        help="also check the printable area of this printer: the name of a print queue that "
        "you calibrated on this computer, or a model with a built-in profile, such as PT-D600",
    )
    parser.add_argument(
        "--dpi",
        type=_dpi,
        default=DEFAULT_DPI,
        help=f"the printer resolution (default: {DEFAULT_DPI})",
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)

    from freepine.headless import CommandError
    from freepine.validation import failed

    try:
        report = _validate(args)
    except (CommandError, OSError) as error:
        report = failed(args.file, str(error))
    if args.format == "json":
        print(json.dumps(report.to_json(), indent=2))  # ASCII: safe in every console
    else:
        for finding in report.findings:
            print(finding.text())
        print(f"{args.file}: {report.status}, {report.printing} of {report.records} records print")
    return STATUS[report.status]


def _validate(args: argparse.Namespace):
    from freepine.headless import CommandError, HeadlessLabel
    from freepine.printing.profiles import ProfileError, ProfileStore, media_key, named
    from freepine.validation import check

    label = HeadlessLabel.open(args.file, args.trust_query, args.trust_network)
    profile = None
    if args.profile is not None:
        media = label.document.media
        try:
            profile = named(args.profile, media, ProfileStore())
        except ProfileError as error:
            raise CommandError(str(error)) from error
        if profile is None:
            raise CommandError(f"There is no profile of {args.profile} for {media_key(media)}.")
    if args.data is not None:
        label.use_data(args.data)
    label.set_inputs(dict(args.settings))
    return check(label, args.file, args.records, profile, args.dpi)


# --------------------------------------------------------------------------------- print


def _count(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= 999:
        raise argparse.ArgumentTypeError("use a whole number from 1 to 999")
    return int(text)


def print_(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="freepine print",
        description="Print a label, once for each record.",
        epilog="Exit status: 0 sent, 1 error, 2 wrong arguments, 3 not printed because of "
        "warnings (see --anyway), 4 no answer from the print system: the job can still print.",
    )
    add_label_arguments(parser)
    parser.add_argument("--printer", required=True, metavar="QUEUE", help="the print queue")
    parser.add_argument("--copies", type=_count, help="copies of each label (default: 1)")
    parser.add_argument(
        "--numbers",
        type=_count,
        help="how many numbers to print, for a label with a counter and no data source",
    )
    parser.add_argument(
        "--start", type=_count, default=1, metavar="SLOT", help="the first free slot on a sheet"
    )
    parser.add_argument(
        "--anyway",
        action="store_true",
        help="print with warnings, and leave out records that cannot print, as Print anyway "
        "in the Print dialog",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="check everything, but print and change nothing"
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)

    from freepine.headless import CommandError
    from freepine.send import Printout
    from freepine.validation import failed

    try:
        result = _print(args)
    except (CommandError, OSError) as error:
        report = failed(args.file, str(error))
        result = Printout(report, args.printer, error=str(error))
    if args.format == "json":
        print(json.dumps(result.to_json(), indent=2))
    else:
        for finding in result.report.findings:
            _say(finding.text())
        print(_summary(result))
    for note in result.notes:
        _say(f"warning: {note}")
    return {"sent": 0, "dry-run": 0, "stopped": 3, "failed": 1, "unknown": 4}[result.outcome]


def _summary(result) -> str:
    count = "1 label" if result.labels == 1 else f"{result.labels:,} labels"
    numbers = "".join(f" {k}: {n['first']} to {n['last']}." for k, n in result.numbers.items())
    match result.outcome:
        case "sent":
            return f"Sent {count} to {result.printer} (job {result.print_job}).{numbers}"
        case "dry-run":
            return f"Dry run: {count} for {result.printer}. Nothing was printed.{numbers}"
        case "stopped":
            return "Nothing was printed, because of these problems. Use --anyway to print."
    known = [f.message for f in result.report.findings]
    return "Nothing was printed." if result.error in (None, *known) else result.error


def _print(args: argparse.Namespace):
    from freepine.headless import CommandError, HeadlessLabel
    from freepine.printing.check import used_counters
    from freepine.send import print_label

    label = HeadlessLabel.open(args.file, args.trust_query, args.trust_network)
    if args.data is not None:
        label.use_data(args.data)
    label.set_inputs(dict(args.settings))
    settings = label.document.print
    if args.copies is not None and settings is not None and settings.quantity_field is not None:
        names = {v.id: v.name for v in label.document.variables}
        raise CommandError(
            f"The field {names[settings.quantity_field]!r} gives the number of copies, so "
            "--copies cannot be used."
        )
    counted = used_counters(label.document) and label.document.driving() is None
    if args.numbers is not None and not counted:
        raise CommandError("--numbers is only for a label with a counter and no data source.")
    job = label.job(
        args.records, copies=args.copies or 1, numbers=args.numbers or 1, start=args.start
    )
    return print_label(label, job, args.file, args.printer, args.anyway, args.dry_run)
