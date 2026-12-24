"""CUPS on Linux: identify print queues and read what their drivers report (ADR-0021).

The local CUPS server publishes each queue's PPD at /printers/<queue>.ppd, readable without
privileges. PPD sizes are in PostScript points with the origin at the bottom left.

Tape pages run across the tape: the design is turned a quarter turn counter-clockwise
(`compose.tape_across`). The design's top edge is the page's left edge, and the design's
left end is the page's bottom. `tape_margins` maps page margins to design margins with
the same turn.
"""

from __future__ import annotations

import os
import re
import subprocess
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from freepine.document.model import Media
from freepine.printing.compose import imposed, page_size
from freepine.printing.profiles import PrinterIdentity, ProfileValues

PT_TO_MM = 25.4 / 72
CUPS_URL = "http://localhost:631"
TAPE_MATCH = 0.5  # mm: a PPD page this close to the tape width is the tape's page


@dataclass
class PageSize:
    name: str
    width: float  # pt
    height: float  # pt
    area: tuple[float, float, float, float] | None = None  # imageable area: llx lly urx ury


@dataclass
class PpdInfo:
    model_name: str = ""
    nick_name: str = ""
    resolution: tuple[int, int] | None = None  # dpi, x and y
    pages: dict[str, PageSize] = field(default_factory=dict)


_VALUE = re.compile(r'^\*(\w+)\s*(?:([^:/]+)(?:/[^:]*)?)?:\s*"?([^"\n]*)"?', re.MULTILINE)


def _dpi(text: str) -> tuple[int, int] | None:
    match = re.match(r"(\d+)(?:x(\d+))?dpi", text.strip())
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2) or match.group(1)))


def parse_ppd(text: str) -> PpdInfo:
    """The fields of a PPD that profiles use."""
    info = PpdInfo()
    dimensions: dict[str, tuple[float, float]] = {}
    areas: dict[str, tuple[float, float, float, float]] = {}
    default_resolution = other_resolution = None
    for match in _VALUE.finditer(text):
        key, option, value = match.group(1), (match.group(2) or "").strip(), match.group(3)
        if key == "ModelName":
            info.model_name = value.strip()
        elif key == "NickName":
            info.nick_name = value.strip()
        elif key == "DefaultResolution":
            default_resolution = _dpi(value) or default_resolution
        elif key == "Resolution" or (
            key == "FoomaticRIPOptionSetting" and option.startswith("Resolution=")
        ):
            other_resolution = other_resolution or _dpi(option.removeprefix("Resolution="))
        elif key == "PaperDimension" and option:
            numbers = [float(n) for n in value.split()]
            if len(numbers) == 2:
                dimensions[option] = (numbers[0], numbers[1])
        elif key == "ImageableArea" and option:
            numbers = [float(n) for n in value.split()]
            if len(numbers) == 4:
                areas[option] = (numbers[0], numbers[1], numbers[2], numbers[3])
    info.resolution = default_resolution or other_resolution
    for name, (width, height) in dimensions.items():
        info.pages[name] = PageSize(name, width, height, areas.get(name))
    return info


def tape_margins(page_margins: dict[str, float]) -> dict[str, float]:
    """Page margins (left, top, right, bottom of the CUPS page) as design margins on tape."""
    return {
        "margin_top": page_margins["left"],
        "margin_bottom": page_margins["right"],
        "margin_left": page_margins["bottom"],
        "margin_right": page_margins["top"],
    }


def _page_for(info: PpdInfo, media: Media) -> PageSize | None:
    if media.kind == "tape":
        candidates = [
            p for p in info.pages.values() if abs(p.width * PT_TO_MM - media.height) <= TAPE_MATCH
        ]
        candidates.sort(key=lambda p: abs(p.width * PT_TO_MM - media.height))
        return candidates[0] if candidates else None
    width, height = page_size(media) if imposed(media) else (media.width, media.height)
    for page in info.pages.values():
        if (
            abs(page.width * PT_TO_MM - width) <= TAPE_MATCH
            and abs(page.height * PT_TO_MM - height) <= TAPE_MATCH
        ):
            return page
    return None


def sheet_page_name(info: PpdInfo, media: Media) -> str | None:
    """The driver's name for the page of a sheet, when it has a page of that size."""
    page = _page_for(info, media) if media.kind == "sheet" else None
    return page.name if page else None


def driver_report(info: PpdInfo, media: Media) -> ProfileValues | None:
    """The margins the PPD gives for this media, or None when it has no matching page."""
    page = _page_for(info, media)
    if page is None or page.area is None:
        return None
    llx, lly, urx, ury = page.area
    margins = {
        "left": llx * PT_TO_MM,
        "top": (page.height - ury) * PT_TO_MM,
        "right": (page.width - urx) * PT_TO_MM,
        "bottom": lly * PT_TO_MM,
    }
    margins = {k: max(0.0, round(v, 3)) for k, v in margins.items()}
    if media.kind == "tape":
        return ProfileValues(**tape_margins(margins))
    return ProfileValues(**{f"margin_{side}": value for side, value in margins.items()})


def model_from_uri(uri: str) -> str:
    """The printer model in a device URI, for example usb://Brother/PT-D600?serial=… gives
    "Brother PT-D600". Empty when the URI does not name one."""
    parsed = urllib.parse.urlsplit(uri)
    if parsed.scheme != "usb":
        return ""
    return urllib.parse.unquote(f"{parsed.netloc} {parsed.path.strip('/')}").strip()


# ---------------------------------------------------------------- queries


def _lpstat(*args: str) -> str:
    """The output of lpstat. Empty when lpstat is missing or does not answer."""
    environment = {**os.environ, "LC_ALL": "C"}
    try:
        result = subprocess.run(
            ["lpstat", *args], capture_output=True, text=True, env=environment, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout


def queues() -> list[str]:
    """The print queues of the local CUPS server."""
    return [line.strip() for line in _lpstat("-e").splitlines() if line.strip()]


def fetch_ppd(queue: str) -> str | None:
    url = f"{CUPS_URL}/printers/{urllib.parse.quote(queue)}.ppd"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.read().decode("utf-8", "replace")
    except OSError:
        return None


def identity(queue: str, ppd: PpdInfo | None = None) -> PrinterIdentity:
    """The model from the device URI (the PPD's model when the URI names none), and the
    driver from the PPD."""
    if ppd is None:
        text = fetch_ppd(queue)
        ppd = parse_ppd(text) if text else PpdInfo()
    uri = ""
    for line in _lpstat("-v", queue).splitlines():
        if line.startswith(f"device for {queue}:"):
            uri = line.split(":", 1)[1].strip()
    model = model_from_uri(uri) or ppd.model_name
    return PrinterIdentity(queue, model, ppd.nick_name, "linux")


# ---------------------------------------------------------------- printers and jobs


SUBMIT_LIMIT = 60  # seconds that the print system has to take a job


class PrintError(RuntimeError):
    """CUPS did not take the job. The message is for the user."""


class NoAnswer(PrintError):
    """The print system did not answer in time. It can have the job, and print it (#407)."""

    def __init__(self) -> None:
        super().__init__(
            f"The print system did not answer in {SUBMIT_LIMIT} seconds. The job can still "
            "print: check the printer before you print again."
        )


@dataclass
class PrinterState:
    queue: str
    state: str  # "idle", "printing" or "stopped"
    accepting: bool
    message: str = ""


_PRINTER_LINE = re.compile(r"^printer (\S+) (?:is (idle)|(now printing)|(disabled))")


def parse_printer_states(text: str) -> list[PrinterState]:
    """`LC_ALL=C lpstat -p` output as states. Indented lines are status messages."""
    states: list[PrinterState] = []
    for line in text.splitlines():
        match = _PRINTER_LINE.match(line)
        if match:
            state = "idle" if match.group(2) else "printing" if match.group(3) else "stopped"
            states.append(PrinterState(match.group(1), state, state != "stopped"))
        elif states and line.startswith(("\t", " ")) and line.strip():
            states[-1].message = (states[-1].message + " " + line.strip()).strip()
    return states


def printers() -> list[PrinterState]:
    return parse_printer_states(_lpstat("-p"))


def default_printer() -> str | None:
    match = re.match(r"system default destination: (\S+)", _lpstat("-d"))
    return match.group(1) if match else None


def lp_command(
    queue: str, page_width: float, page_height: float, title: str, page_name: str | None = None
) -> list[str]:
    """The `lp` command for a PDF on stdin, at its exact size, without scaling. With
    `page_name`, the driver's own page of that size is used."""
    size = page_name or f"Custom.{page_width:.2f}x{page_height:.2f}mm"
    return [
        "lp",
        "-d",
        queue,
        "-o",
        f"PageSize={size}",
        "-o",
        "print-scaling=none",
        "-t",
        title,
    ]


_REQUEST = re.compile(r"request id is (\S+)")


def submit(
    queue: str,
    pdf: bytes,
    page_width: float,
    page_height: float,
    title: str,
    run=subprocess.run,
    page_name: str | None = None,
) -> str:
    """Send a PDF whose pages are all the same size. Returns the CUPS job ID."""
    environment = {**os.environ, "LC_ALL": "C"}
    command = lp_command(queue, page_width, page_height, title, page_name)
    try:
        result = run(command, input=pdf, capture_output=True, env=environment, timeout=SUBMIT_LIMIT)
    except subprocess.TimeoutExpired as error:
        raise NoAnswer from error
    except OSError as error:
        raise PrintError(f"The print system did not respond: {error}") from error
    output = result.stdout.decode("utf-8", "replace")
    match = _REQUEST.search(output)
    if result.returncode != 0 or match is None:
        detail = result.stderr.decode("utf-8", "replace").strip() or output.strip()
        raise PrintError(f"The printer {queue} did not take the job: {detail}")
    return match.group(1)
