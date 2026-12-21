"""Windows GDI printers: page setup, page images and the print backend (ADR-0021, #89).

The page is set up so that device x is the design's x: tape is printed in landscape, so
x runs along the tape, as in the design (ADR-0017). Device and design axes then agree, and
`compose.pages` places labels with `tape_page_across=False`.

Each page is drawn by Skia at the printer's resolution, in bands, and sent with
StretchDIBits. The bitmap covers the whole physical page and is placed at
(-PHYSICALOFFSETX, -PHYSICALOFFSETY): GDI's origin is the corner of the printable area.
Black-only printers get dithered dots (ADR-0023), as on Linux, in a 1-bit bitmap: the
Brother driver halftones a 24-bit one and puts stray dots in its white areas (#369).

The Windows calls are in `printing.gdi`. Everything here takes a stand-in for them, so it
is tested on every platform.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
import skia

from freepine.document.model import Media
from freepine.printing import compose
from freepine.printing.cups import PrintError, PrinterState
from freepine.printing.jobs import JobResult
from freepine.printing.profiles import (
    PrinterIdentity,
    Profile,
    ProfileStore,
    ProfileValues,
    resolve,
)
from freepine.render.dots import dither, luminance
from freepine.render.scene import Scene
from freepine.render.skia_output import draw
from freepine.text.fonts import FontLibrary

MM_PER_INCH = 25.4
PAPER_MATCH = 0.5  # mm: a driver paper this close to the media is the media's paper
BAND_ROWS = 256  # rows per StretchDIBits call; a multiple of 8 keeps the dither grid
DEFAULT_DPI = 300

# DEVMODEW fields: (offset, struct format)
DM_FIELDS = (72, "<I")
DM_ORIENTATION = (76, "<h")
DM_PAPERSIZE = (78, "<h")
DM_PAPERLENGTH = (80, "<h")  # tenths of a mm
DM_PAPERWIDTH = (82, "<h")
FIELD_ORIENTATION, FIELD_PAPERSIZE, FIELD_PAPERLENGTH, FIELD_PAPERWIDTH = 0x1, 0x2, 0x4, 0x8
PORTRAIT, LANDSCAPE = 1, 2
DMPAPER_USER = 256

# PRINTER_INFO_2 Status and Attributes flags
STOPPED = {0x1: "Paused", 0x2: "Error", 0x8: "Paper jam", 0x10: "Out of paper"}
STOPPED |= {0x80: "Offline", 0x1000: "Not available", 0x40000: "Out of toner"}
STOPPED |= {0x100000: "Needs attention", 0x400000: "Door open"}
STATUS_PRINTING = 0x400
ATTRIBUTE_WORK_OFFLINE = 0x400


def driver_report(caps: dict[str, int]) -> ProfileValues:
    """Margins from GetDeviceCaps values: LOGPIXELSX/Y, PHYSICALWIDTH/HEIGHT,
    PHYSICALOFFSETX/Y and HORZRES/VERTRES, all in device pixels."""
    mm_x = MM_PER_INCH / caps["LOGPIXELSX"]
    mm_y = MM_PER_INCH / caps["LOGPIXELSY"]
    left = caps["PHYSICALOFFSETX"]
    top = caps["PHYSICALOFFSETY"]
    right = caps["PHYSICALWIDTH"] - caps["HORZRES"] - left
    bottom = caps["PHYSICALHEIGHT"] - caps["VERTRES"] - top
    return ProfileValues(
        margin_left=round(max(0, left) * mm_x, 3),
        margin_top=round(max(0, top) * mm_y, 3),
        margin_right=round(max(0, right) * mm_x, 3),
        margin_bottom=round(max(0, bottom) * mm_y, 3),
    )


# ---------------------------------------------------------------- page setup


@dataclass(frozen=True)
class Paper:
    id: int
    name: str
    width: float  # mm, portrait
    length: float  # mm


@dataclass(frozen=True)
class PageSetup:
    """What the DEVMODE asks the driver for. `paper` is None for a custom size."""

    paper: Paper | None
    width: float  # mm, portrait: across the print head. Custom sheets: the shorter side
    length: float  # mm
    landscape: bool

    def changes(self) -> list[tuple[int, str, int]]:
        """DEVMODE fields to merge: (offset, struct format, value)."""
        fields = FIELD_ORIENTATION | FIELD_PAPERSIZE
        changes = [
            (*DM_ORIENTATION, LANDSCAPE if self.landscape else PORTRAIT),
            (*DM_PAPERSIZE, self.paper.id if self.paper else DMPAPER_USER),
        ]
        if self.paper is None or abs(self.paper.length - self.length) > PAPER_MATCH:
            fields |= FIELD_PAPERLENGTH
            changes.append((*DM_PAPERLENGTH, round(self.length * 10)))
        if self.paper is None:
            fields |= FIELD_PAPERWIDTH
            changes.append((*DM_PAPERWIDTH, round(self.width * 10)))
        return [(*DM_FIELDS, fields), *changes]


def page_setup(papers: Sequence[Paper], media: Media) -> tuple[PageSetup, bool]:
    """The paper for the media, and whether the driver has a paper of that size.

    Tape: the paper as wide as the tape, in landscape, with the label's length. Other
    media: the paper of the page's size, turned only if no paper has the page's own
    orientation. Otherwise a custom size. For a roll its width is the width across the
    print head, so a wide label stays in portrait: landscape would turn it (#384).
    """
    if media.kind == "tape":
        for paper in papers:
            if abs(paper.width - media.height) <= PAPER_MATCH:
                return PageSetup(paper, paper.width, media.width, True), True
        return PageSetup(None, media.height, media.width, True), False
    width, height = (
        compose.page_size(media) if compose.imposed(media) else (media.width, media.height)
    )
    for paper in papers:
        if abs(paper.width - width) <= PAPER_MATCH and abs(paper.length - height) <= PAPER_MATCH:
            return PageSetup(paper, paper.width, paper.length, False), True
    for paper in papers:
        if abs(paper.width - height) <= PAPER_MATCH and abs(paper.length - width) <= PAPER_MATCH:
            return PageSetup(paper, paper.width, paper.length, True), True
    if media.kind == "roll":
        return PageSetup(None, width, height, False), False
    return PageSetup(None, min(width, height), max(width, height), width > height), False


# ---------------------------------------------------------------- page images


@dataclass(frozen=True)
class Device:
    """A page as the driver sets it up, in device pixels."""

    dpi_x: int
    dpi_y: int
    width: int  # PHYSICALWIDTH
    height: int  # PHYSICALHEIGHT
    offset_x: int  # PHYSICALOFFSETX
    offset_y: int

    @classmethod
    def from_caps(cls, caps: dict[str, int]) -> Device:
        return cls(
            caps["LOGPIXELSX"],
            caps["LOGPIXELSY"],
            caps["PHYSICALWIDTH"],
            caps["PHYSICALHEIGHT"],
            caps["PHYSICALOFFSETX"],
            caps["PHYSICALOFFSETY"],
        )


def band_pixels(
    page: compose.PrinterPage,
    fonts: FontLibrary,
    device: Device,
    top: int,
    rows: int,
    black_only: bool,
) -> np.ndarray:
    """Rows `top` to `top + rows` of the physical page as RGB pixels (rows, columns, 3).
    Black-only printers get dots: black or white, on the page's dot grid."""
    columns = device.width
    surface = skia.Surface(columns, rows)
    with surface as canvas:
        canvas.clear(skia.ColorWHITE)
        canvas.translate(0, -top)
        canvas.scale(device.dpi_x / MM_PER_INCH, device.dpi_y / MM_PER_INCH)
        canvas.clipRect(skia.Rect.MakeWH(page.width, page.height))
        for placement in page.placements:
            canvas.save()
            canvas.concat(skia.Matrix.MakeAll(*placement.transform, 0, 0, 1))
            draw(canvas, placement.scene, fonts, antialias=not black_only, snap=black_only)
            canvas.restore()
    pixels = np.zeros((rows, columns, 4), np.uint8)
    info = skia.ImageInfo.Make(columns, rows, skia.kRGBA_8888_ColorType, skia.kUnpremul_AlphaType)
    if not surface.makeImageSnapshot().readPixels(info, pixels, pixels.strides[0]):
        raise RuntimeError("The page pixels cannot be read.")
    if black_only:
        grey = np.where(dither(luminance(pixels)), 0, 255).astype(np.uint8)
        return np.repeat(grey[..., None], 3, axis=2)
    return pixels[..., :3]


def dib_rows(rgb: np.ndarray) -> bytes:
    """RGB pixels as the rows of a 24-bit DIB: BGR, each row padded to 4 bytes."""
    rows, columns, _ = rgb.shape
    bgr = np.ascontiguousarray(rgb[..., ::-1])
    padding = (-columns * 3) % 4
    if padding:
        bgr = np.concatenate(
            [bgr.reshape(rows, columns * 3), np.zeros((rows, padding), np.uint8)], axis=1
        )
    return bgr.tobytes()


def mono_rows(rgb: np.ndarray) -> bytes:
    """Black and white pixels as the rows of a 1-bit DIB: 0 is black, 1 is white, and each
    row is padded to 4 bytes."""
    packed = np.packbits(rgb[..., 0] >= 128, axis=1)
    return np.pad(packed, ((0, 0), (0, -packed.shape[1] % 4))).tobytes()


def page_bands(
    page: compose.PrinterPage,
    fonts: FontLibrary,
    device: Device,
    black_only: bool,
    band_rows: int = BAND_ROWS,
):
    """The bands of one page for `Gdi.print_pages`, from the physical page's top."""
    from freepine.printing.gdi import Band

    for top in range(0, device.height, band_rows):
        rows = min(band_rows, device.height - top)
        rgb = band_pixels(page, fonts, device, top, rows, black_only)
        bits, depth = (mono_rows(rgb), 1) if black_only else (dib_rows(rgb), 24)
        yield Band(-device.offset_x, top - device.offset_y, device.width, rows, bits, depth)


# ---------------------------------------------------------------- printers


def printer_state(name: str, status: int, attributes: int) -> PrinterState:
    reasons = [text for flag, text in STOPPED.items() if status & flag]
    if attributes & ATTRIBUTE_WORK_OFFLINE:
        reasons.append("Offline")
    if reasons:
        return PrinterState(name, "stopped", not status & 0x1, ", ".join(dict.fromkeys(reasons)))
    return PrinterState(name, "printing" if status & STATUS_PRINTING else "idle", True)


@dataclass
class _Printer:
    info: object  # gdi.PrinterInfo
    papers: list[Paper]


class WindowsBackend:
    """Printers through Windows printer drivers (GDI), for the print dialog."""

    name = "windows"
    tape_page_across = False  # tape is printed in landscape: device x is design x
    unavailable: str | None = None

    def __init__(self, gdi=None) -> None:
        if gdi is None:
            from freepine.printing.gdi import Gdi

            gdi = Gdi()
        self.gdi = gdi
        self._printers: dict[str, _Printer] = {}
        self._caps: dict[tuple[str, tuple], dict[str, int]] = {}

    def refresh(self) -> None:
        self._printers.clear()
        self._caps.clear()

    def _printer(self, name: str) -> _Printer:
        if name not in self._printers:
            info = next((p for p in self.gdi.printers() if p.name == name), None)
            if info is None:
                raise PrintError(f"The printer {name} is not installed.")
            papers = [Paper(*p) for p in self.gdi.papers(name, info.port)]
            self._printers[name] = _Printer(info, papers)
        return self._printers[name]

    def printers(self) -> list[PrinterState]:
        return [printer_state(p.name, p.status, p.attributes) for p in self.gdi.printers()]

    def default(self) -> str | None:
        return self.gdi.default_printer()

    def setup(self, name: str, media: Media) -> tuple[PageSetup, bool]:
        return page_setup(self._printer(name).papers, media)

    def _devmode(self, name: str, media: Media | None) -> bytes:
        changes = self.setup(name, media)[0].changes() if media is not None else []
        return self.gdi.devmode(name, changes)

    def caps(self, name: str, media: Media | None) -> dict[str, int]:
        key = (name, (media.kind, media.width, media.height) if media else ())
        if key not in self._caps:
            self._caps[key] = self.gdi.device_caps(name, self._devmode(name, media))
        return self._caps[key]

    def resolution(self, name: str) -> int:
        try:
            return self.caps(name, None)["LOGPIXELSX"] or DEFAULT_DPI
        except PrintError:
            return DEFAULT_DPI

    def identity(self, name: str) -> PrinterIdentity:
        # Windows names a driver, not a model: the driver name is the closest to one.
        driver = self._printer(name).info.driver
        return PrinterIdentity(name, driver, driver, "windows")

    def profile(self, name: str, media: Media, store: ProfileStore | None) -> Profile:
        try:
            report = driver_report(self.caps(name, media))
        except (PrintError, KeyError, ZeroDivisionError):
            report = None
        return resolve(self.identity(name), media, report, store)

    def media_problem(self, name: str, media: Media) -> str | None:
        """A message when the driver has no paper for this tape width or page size."""
        printer = self._printer(name)
        if not printer.papers:
            return None
        found = self.setup(name, media)[1]
        if found:
            return None
        if media.kind == "tape":
            return f"The driver of {name} has no paper size for {media.height:g} mm tape."
        width, height = (
            compose.page_size(media) if compose.imposed(media) else (media.width, media.height)
        )
        return (
            f"The driver of {name} has no {width:g} x {height:g} mm page. The page is sent as "
            "a custom size."
        )

    def print(
        self,
        name: str,
        scenes: Sequence[Scene],
        media: Media,
        fonts: FontLibrary,
        title: str,
        profile: Profile,
        slots: compose.JobSlots = compose.FIRST_SLOT,
        output: str | None = None,
    ) -> JobResult:
        if not scenes:
            raise PrintError("There is nothing to print.")
        devmode = self._devmode(name, media)
        device = Device.from_caps(self.gdi.device_caps(name, devmode))
        if device.dpi_x <= 0 or device.dpi_y <= 0 or device.width <= 0 or device.height <= 0:
            raise PrintError(f"The driver of {name} reports no page size.")
        pages = compose.pages(scenes, media, profile, tape_page_across=False, slots=slots)

        def images() -> Iterator:
            for page in pages:
                yield page_bands(page, fonts, device, profile.black_only)

        job = self.gdi.print_pages(name, devmode, title, images(), output)
        return JobResult(str(job), profile, len(pages), len(scenes))
