"""CUPS on Linux: identify print queues and read what their drivers report (ADR-0021).

The local CUPS server publishes each queue's PPD at /printers/<queue>.ppd, readable without
privileges. PPD sizes are in PostScript points with the origin at the bottom left.

Tape pages run across the tape: page x is the design's y (across), and page y is the
design's x (along). `tape_margins` is the one place that maps between them.
"""

from __future__ import annotations

import os
import re
import subprocess
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from open_label.document.model import Media
from open_label.printing.profiles import PrinterIdentity, ProfileValues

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
        "margin_left": page_margins["top"],
        "margin_right": page_margins["bottom"],
    }


def _page_for(info: PpdInfo, media: Media) -> PageSize | None:
    if media.kind == "tape":
        candidates = [
            p for p in info.pages.values() if abs(p.width * PT_TO_MM - media.height) <= TAPE_MATCH
        ]
        candidates.sort(key=lambda p: abs(p.width * PT_TO_MM - media.height))
        return candidates[0] if candidates else None
    width, height = (
        (media.page.width, media.page.height) if media.page else (media.width, media.height)
    )
    for page in info.pages.values():
        if (
            abs(page.width * PT_TO_MM - width) <= TAPE_MATCH
            and abs(page.height * PT_TO_MM - height) <= TAPE_MATCH
        ):
            return page
    return None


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
    environment = {**os.environ, "LC_ALL": "C"}
    result = subprocess.run(
        ["lpstat", *args], capture_output=True, text=True, env=environment, timeout=10
    )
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
