"""Issue #70, ADR-0023: black and white dots for black-only printers."""

import io
import re
import shutil
import subprocess

import numpy as np
import pypdf
import pytest

from open_label.document.model import Fill, LabelDocument, Media, ShapeElement, Stroke, new_id
from open_label.printing import jobs
from open_label.printing.profiles import PrinterIdentity, resolve
from open_label.render.dots import BAYER8, dither, page_dots
from open_label.render.scene import build_scene
from open_label.text.fonts import default_library

FONTS = default_library()
TAPE = Media(kind="tape", width=70, height=24)
PT_D600 = PrinterIdentity("PT-D600", "Brother PT-D600", "ptouch", "linux")
GREYS = ["#e6e6e6", "#bfbfbf", "#808080", "#404040", "#ff0000"]


def patches() -> LabelDocument:
    elements = [
        ShapeElement(
            id=new_id(),
            shape="rectangle",
            x=5 + 12 * i,
            y=5,
            width=10,
            height=14,
            fill=Fill(kind="solid", color=color),
            stroke=Stroke(width=0),
        )
        for i, color in enumerate(GREYS)
    ]
    return LabelDocument(media=TAPE, elements=elements)


def test_the_matrix_has_64_levels_between_0_and_1():
    assert sorted(BAYER8.ravel()) == [(k + 0.5) / 64 for k in range(64)]


@pytest.mark.parametrize("ink", [0.0, 0.1, 0.25, 0.5, 0.75, 1.0])
def test_the_share_of_dots_is_the_ink(ink):
    dots = dither(np.full((32, 40), 1.0 - ink))
    assert dots.mean() == pytest.approx(ink, abs=1 / 64)


def test_the_pattern_is_aligned_to_the_page_grid():
    """Two grey areas side by side join without a seam: the pattern depends only on the
    dot position, not on where an area starts."""
    page = dither(np.full((16, 16), 0.5))
    assert (page[:, :8] == page[:, 8:]).all() and (page[:8] == page[8:]).all()
    assert page[0, 0] != page[0, 1]  # a checkerboard at 50 %


def test_pt_d600_is_black_only_for_every_tape_width():
    assert resolve(PT_D600, TAPE).black_only
    assert resolve(PT_D600, Media(kind="tape", width=50, height=12)).black_only  # no values
    office = PrinterIdentity("Office", "HP LaserJet", "hpcups", "linux")
    assert not resolve(office, Media(width=100, height=50)).black_only


def test_a_black_only_job_is_one_image_of_dots_without_text():
    document = patches()
    profile = resolve(PT_D600, TAPE)
    pdf, _ = jobs.cups_pdf([build_scene(document, None, FONTS, 180)], TAPE, profile, FONTS)
    page = pypdf.PdfReader(io.BytesIO(pdf)).pages[0]
    images = [x.get_object() for x in page["/Resources"]["/XObject"].values()]
    assert [(i["/Width"], i["/Height"]) for i in images] == [(170, 496)]  # 24 x 70 mm at 180 dpi
    assert "/Font" not in page["/Resources"]
    other = resolve(PrinterIdentity("x", "y", "z", "linux"), TAPE)
    vector, _ = jobs.cups_pdf([build_scene(document, None, FONTS, 180)], TAPE, other, FONTS)
    assert "/XObject" not in pypdf.PdfReader(io.BytesIO(vector)).pages[0]["/Resources"]


@pytest.mark.skipif(shutil.which("gs") is None, reason="Ghostscript is not installed")
def test_ghostscript_prints_exactly_the_dots(tmp_path):
    """The driver (Ghostscript at the printer's resolution) gets one image pixel per dot."""
    profile = resolve(PT_D600, TAPE)
    pdf, pages = jobs.cups_pdf([build_scene(patches(), None, FONTS, 180)], TAPE, profile, FONTS)
    page = pages[0]
    dots = page_dots(
        page.width, page.height, [(c.scene, c.transform) for c in page.placements], FONTS, 180
    )
    (tmp_path / "page.pdf").write_bytes(pdf)
    subprocess.run(
        ["gs", "-q", "-dBATCH", "-dNOPAUSE", "-dSAFER", "-sDEVICE=pgmraw", "-r180",
         f"-sOutputFile={tmp_path / 'page.pgm'}", str(tmp_path / "page.pdf")],
        check=True,
    )  # fmt: skip
    raw = (tmp_path / "page.pgm").read_bytes()
    header = re.match(rb"P5\s+(?:#[^\n]*\n\s*)*(\d+)\s+(\d+)\s+(\d+)\s", raw)
    width, height = int(header[1]), int(header[2])
    printed = np.frombuffer(raw[header.end() :], np.uint8)[: width * height].reshape(height, width)
    assert printed.shape == dots.shape
    assert ((printed < 128) == dots).all()
    assert 0.15 < dots.mean() < 0.25  # the grey patches, as dots
