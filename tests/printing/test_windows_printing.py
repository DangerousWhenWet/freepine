"""#89: printing through Windows printer drivers (GDI).

A stand-in for `printing.gdi.Gdi` runs the backend on every platform. On Windows, the
last test prints to the built-in "Microsoft Print to PDF" printer."""

import os
import struct
import sys
import time

import numpy as np
import pytest

from freepine.document.model import Fill, LabelDocument, Media, PageSize, ShapeElement
from freepine.printing import windows
from freepine.printing.gdi import Band, PrinterInfo, bitmap_info
from freepine.printing.profiles import PrinterIdentity, resolve
from freepine.printing.windows import (
    DM_ORIENTATION,
    DM_PAPERLENGTH,
    DM_PAPERSIZE,
    DM_PAPERWIDTH,
    DMPAPER_USER,
    LANDSCAPE,
    PORTRAIT,
    Device,
    Paper,
    WindowsBackend,
    dib_rows,
    mono_rows,
    page_setup,
    printer_state,
)
from freepine.render.scene import build_scene
from freepine.text.fonts import default_library

TAPE = Media(kind="tape", width=50, height=24)
A4 = Paper(9, "A4", 210, 297)
BLACK = Fill(kind="solid", color="#000000")
GREY = Fill(kind="solid", color="#808080")
LETTER = Paper(1, "Letter", 215.9, 279.4)
TAPE_24 = Paper(260, "24mm", 24, 100)


def field(devmode: bytes, spec: tuple[int, str]) -> int:
    return struct.unpack_from(spec[1], devmode, spec[0])[0]


class FakeGdi:
    """A Brother-like driver at 180 dpi with a 1 mm unprintable border."""

    def __init__(self, papers=(TAPE_24, A4), dpi=180):
        self.papers_ = list(papers)
        self.dpi = dpi
        self.jobs: list[tuple[str, bytes, str, list[list[Band]], str | None]] = []

    def printers(self):
        return [
            PrinterInfo("Brother PT-D600", "USB001", "Brother PT-D600", 0, 0, 0),
            PrinterInfo("Office", "IP_1", "HP Universal", 0x80, 0, 0),
        ]

    def default_printer(self):
        return "Brother PT-D600"

    def papers(self, name, port):
        return [(p.id, p.name, p.width, p.length) for p in self.papers_]

    def devmode(self, name, changes=()):
        data = bytearray(220)
        struct.pack_into(DM_ORIENTATION[1], data, DM_ORIENTATION[0], 1)
        for offset, fmt, value in changes:
            struct.pack_into(fmt, data, offset, value)
        return bytes(data)

    def device_caps(self, name, devmode):
        paper = field(devmode, DM_PAPERSIZE)
        known = {p.id: p for p in self.papers_}
        width = (
            field(devmode, DM_PAPERWIDTH) / 10
            if paper == DMPAPER_USER
            else known.get(paper, A4).width
        )
        length = field(devmode, DM_PAPERLENGTH) / 10 or known.get(paper, A4).length
        if field(devmode, DM_ORIENTATION) == LANDSCAPE:
            width, length = length, width
        px = lambda mm: round(mm * self.dpi / 25.4)  # noqa: E731
        border = px(1)
        return {
            "LOGPIXELSX": self.dpi,
            "LOGPIXELSY": self.dpi,
            "PHYSICALWIDTH": px(width),
            "PHYSICALHEIGHT": px(length),
            "PHYSICALOFFSETX": border,
            "PHYSICALOFFSETY": border,
            "HORZRES": px(width) - 2 * border,
            "VERTRES": px(length) - 2 * border,
        }

    def print_pages(self, name, devmode, title, pages, output=None):
        self.jobs.append((name, devmode, title, [list(p) for p in pages], output))
        return 41 + len(self.jobs)


def page_image(bands: list[Band], caps: dict) -> np.ndarray:
    """The physical page put together from the bands: grey values, rows by columns."""
    image = np.full((caps["PHYSICALHEIGHT"], caps["PHYSICALWIDTH"]), 255, np.uint8)
    for band in bands:
        stride = (band.width * band.depth + 31) // 32 * 4
        rows = np.frombuffer(band.bits, np.uint8).reshape(band.height, stride)
        if band.depth == 1:
            grey = np.unpackbits(rows, axis=1)[:, : band.width] * 255
        else:
            grey = rows[:, : band.width * 3 : 3]
        top = band.y + caps["PHYSICALOFFSETY"]
        left = band.x + caps["PHYSICALOFFSETX"]
        assert left == 0  # the bitmap covers the physical page
        image[top : top + band.height, : band.width] = grey
    return image


def test_tape_uses_the_paper_as_wide_as_the_tape_in_landscape():
    setup, found = page_setup([A4, TAPE_24], TAPE)
    assert found and setup.paper == TAPE_24 and setup.landscape
    changes = {offset: value for offset, _, value in setup.changes()}
    assert changes[DM_PAPERSIZE[0]] == 260
    assert changes[DM_PAPERLENGTH[0]] == 500  # the label's length, in 0.1 mm
    assert DM_PAPERWIDTH[0] not in changes

    setup, found = page_setup([A4], Media(kind="tape", width=40, height=18))
    assert not found and setup.paper is None
    changes = {offset: value for offset, _, value in setup.changes()}
    assert changes[DM_PAPERSIZE[0]] == DMPAPER_USER
    assert (changes[DM_PAPERWIDTH[0]], changes[DM_PAPERLENGTH[0]]) == (180, 400)


def test_a_sheet_uses_the_paper_of_its_size_in_either_orientation():
    def sheet(width, height):
        return Media(
            kind="sheet", width=20, height=10, rows=1, page=PageSize(width=width, height=height)
        )

    assert page_setup([LETTER, A4], sheet(210, 297)) == (
        windows.PageSetup(A4, 210, 297, False),
        True,
    )
    assert page_setup([LETTER, A4], sheet(297, 210)) == (
        windows.PageSetup(A4, 210, 297, True),
        True,
    )
    setup, found = page_setup([LETTER, A4], sheet(100, 150))
    assert not found and (setup.width, setup.length, setup.landscape) == (100, 150, False)
    setup, found = page_setup([LETTER, A4], sheet(150, 100))
    assert not found and (setup.width, setup.length, setup.landscape) == (100, 150, True)


def test_a_wide_roll_label_is_not_turned():
    """#384: a custom size has the label's width across the print head, in portrait."""
    roll = Media(kind="roll", width=25.4, height=12.7)
    setup, found = page_setup([A4], roll)
    assert not found
    assert (setup.width, setup.length, setup.landscape) == (25.4, 12.7, False)
    changes = {offset: value for offset, _, value in setup.changes()}
    assert changes[DM_ORIENTATION[0]] == PORTRAIT
    assert (changes[DM_PAPERWIDTH[0]], changes[DM_PAPERLENGTH[0]]) == (254, 127)

    # Labels side by side: the page is one row, 2 x 25.4 mm and a 2 mm gap.
    setup, _ = page_setup([A4], Media(width=25.4, height=12.7, columns=2, pitch_x=27.4))
    assert (round(setup.width, 1), setup.length, setup.landscape) == (52.8, 12.7, False)


def test_a_roll_uses_a_turned_driver_paper_only_without_a_straight_one():
    """Some rolls feed along the label's width: the Dymo driver has its 88.9 x 28.6 mm
    address label as a paper 28.6 mm wide."""
    turned, straight = Paper(300, "Turned", 28.6, 88.9), Paper(301, "Straight", 88.9, 28.6)
    roll = Media(kind="roll", width=88.9, height=28.575)
    setup, found = page_setup([A4, turned], roll)
    assert found and setup.paper == turned and setup.landscape
    setup, found = page_setup([turned, straight], roll)
    assert found and setup.paper == straight and not setup.landscape


def test_printer_states_come_from_the_spooler_flags():
    assert printer_state("A", 0, 0).state == "idle"
    assert printer_state("A", 0x400, 0).state == "printing"
    offline = printer_state("A", 0x80, 0)
    assert (offline.state, offline.accepting, offline.message) == ("stopped", True, "Offline")
    paused = printer_state("A", 0x1, 0x400)
    assert (paused.accepting, paused.message) == (False, "Paused, Offline")


def test_dib_rows_are_bgr_and_padded_to_four_bytes():
    rgb = np.array([[[1, 2, 3], [4, 5, 6], [7, 8, 9]]], np.uint8)
    assert dib_rows(rgb) == bytes([3, 2, 1, 6, 5, 4, 9, 8, 7, 0, 0, 0])


def test_mono_rows_have_a_bit_per_dot_and_are_padded_to_four_bytes():
    """#369: 0 is black and 1 is white, from the highest bit."""
    dots = np.full((1, 10, 3), 255, np.uint8)
    dots[0, [0, 9]] = 0
    assert mono_rows(dots) == bytes([0b01111111, 0b10000000, 0, 0])
    assert len(mono_rows(np.zeros((2, 33, 3), np.uint8))) == 2 * 8


def test_the_header_of_a_mono_band_has_black_and_white():
    info = bytes(bitmap_info(Band(0, 0, 10, 1, bytes(4), 1)))
    assert struct.unpack_from("<IiiHH", info) == (40, 10, -1, 1, 1)
    assert info[40:] == bytes([0, 0, 0, 0, 255, 255, 255, 0])
    assert len(bytes(bitmap_info(Band(0, 0, 1, 1, bytes(4))))) == 40


def test_the_backend_lists_printers_and_reports_media_problems():
    backend = WindowsBackend(FakeGdi())
    states = {s.queue: s.state for s in backend.printers()}
    assert states == {"Brother PT-D600": "idle", "Office": "stopped"}
    assert backend.default() == "Brother PT-D600"
    assert backend.resolution("Brother PT-D600") == 180
    assert backend.media_problem("Brother PT-D600", TAPE) is None
    assert backend.media_problem("Brother PT-D600", Media(kind="tape", width=40, height=12)) == (
        "The driver of Brother PT-D600 has no paper size for 12 mm tape."
    )
    profile = backend.profile("Brother PT-D600", TAPE, None)
    assert profile.printer == PrinterIdentity(
        "Brother PT-D600", "Brother PT-D600", "Brother PT-D600", "windows"
    )
    assert profile.builtin is not None  # the measured PT-D600 profile for Windows


@pytest.mark.parametrize("black_only", [True, False])
def test_a_tape_label_lands_where_the_design_puts_it(black_only):
    """A bar from 10 to 20 mm along the tape: device x is design x, and the bitmap starts
    at the physical page's corner, left of the printable area."""
    gdi = FakeGdi()
    backend = WindowsBackend(gdi)
    document = LabelDocument(
        media=TAPE,
        elements=[ShapeElement(id="bar", shape="rectangle", x=10, width=10, height=24, fill=BLACK)],
    )
    fonts = default_library()
    scene = build_scene(document, None, fonts)
    identity = PrinterIdentity("Brother PT-D600", "Test", "Test driver", "windows")
    profile = resolve(identity, TAPE, None, None, builtins=[])
    profile.black_only = black_only
    result = backend.print("Brother PT-D600", [scene, scene], TAPE, fonts, "Job", profile)
    assert (result.job_id, result.pages, result.labels) == ("42", 2, 2)

    name, devmode, title, pages, output = gdi.jobs[0]
    assert (name, title, output, len(pages)) == ("Brother PT-D600", "Job", None, 2)
    assert field(devmode, DM_ORIENTATION) == LANDSCAPE
    caps = gdi.device_caps(name, devmode)
    image = page_image(pages[0], caps)
    assert image.shape == (round(24 * 180 / 25.4), round(50 * 180 / 25.4))  # 170 x 354
    dark = np.where((image < 128).all(axis=0))[0]
    assert abs(dark[0] - 10 * 180 / 25.4) <= 1 and abs(dark[-1] + 1 - 20 * 180 / 25.4) <= 1
    # The Brother driver puts stray dots in the white areas of a 24-bit image (#369).
    assert {band.depth for band in pages[0]} == {1 if black_only else 24}


def test_bands_keep_the_dither_grid():
    """Bands start at multiples of 8 rows, so a grey fill dithers as one page would."""
    media = Media(kind="tape", width=30, height=24)
    document = LabelDocument(
        media=media,
        elements=[ShapeElement(id="g", shape="rectangle", width=30, height=24, fill=GREY)],
    )
    fonts = default_library()
    profile = resolve(PrinterIdentity("P", "M", "D", "windows"), media, None, None, builtins=[])
    profile.black_only = True
    device = Device(180, 180, 213, 170, 7, 7)
    page = windows.compose.pages(
        [build_scene(document, None, fonts)], media, profile, tape_page_across=False
    )[0]
    whole = list(windows.page_bands(page, fonts, device, True, band_rows=1000))
    banded = list(windows.page_bands(page, fonts, device, True, band_rows=16))
    caps = {"PHYSICALWIDTH": 213, "PHYSICALHEIGHT": 170, "PHYSICALOFFSETX": 7, "PHYSICALOFFSETY": 7}
    assert len(banded) == 11
    assert np.array_equal(page_image(whole, caps), page_image(banded, caps))


PDF_PRINTER = "Microsoft Print to PDF"


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows print API")
@pytest.mark.parametrize("black_only", [True, False])
def test_print_to_the_microsoft_pdf_printer(tmp_path, black_only):
    """The real API end to end: an A4 sheet with one black label in its first slot."""
    import pypdf

    backend = WindowsBackend()
    if PDF_PRINTER not in {s.queue for s in backend.printers()}:
        pytest.skip(f"{PDF_PRINTER} is not installed")
    media = Media(
        kind="sheet",
        width=70,
        height=37,
        columns=3,
        rows=8,
        pitch_x=70,
        pitch_y=37,
        page=PageSize(width=210, height=297),
    )
    assert backend.media_problem(PDF_PRINTER, media) is None  # A4 is one of its papers
    document = LabelDocument(
        media=media,
        elements=[
            ShapeElement(id="box", shape="rectangle", x=5, y=5, width=60, height=27, fill=BLACK)
        ],
    )
    fonts = default_library()
    profile = backend.profile(PDF_PRINTER, media, None)
    profile.black_only = black_only
    output = tmp_path / "out.pdf"
    scene = build_scene(document, None, fonts)
    result = backend.print(
        PDF_PRINTER, [scene], media, fonts, "Freepine test", profile, output=str(output)
    )
    assert int(result.job_id) > 0

    deadline = time.monotonic() + 60  # the spooler writes the file after EndDoc
    size = -1
    while time.monotonic() < deadline:
        if output.exists() and output.stat().st_size > 0 and output.stat().st_size == size:
            break
        size = output.stat().st_size if output.exists() else -1
        time.sleep(0.5)
    reader = pypdf.PdfReader(os.fspath(output))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 595.3) < 2 and abs(float(box.height) - 841.9) < 2
    assert reader.pages[0].images  # the page image
    if black_only:  # the driver stores 1-bit bands as grey pixels: the box is black
        found = [o.get_object() for o in reader.pages[0]["/Resources"]["/XObject"].values()]
        pixels = b"".join(image.get_data() for image in found)
        assert len(pixels) == sum(image["/Width"] * image["/Height"] for image in found)
        # Count dots, not a share of the page: equal blank bands can be stored once.
        dpi = backend.resolution(PDF_PRINTER)
        dark = np.count_nonzero(np.frombuffer(pixels, np.uint8) < 128)
        assert dark == pytest.approx(60 * 27 * (dpi / 25.4) ** 2, rel=0.01)
