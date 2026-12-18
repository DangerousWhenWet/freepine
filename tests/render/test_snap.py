"""Issue #81: on a black-only printer, thin features are whole dots and never vanish."""

import itertools

import numpy as np
import pytest

from open_label.document.model import (
    BarcodeElement,
    Fill,
    Hatch,
    LabelDocument,
    LineElement,
    LiteralPart,
    Media,
    ShapeElement,
    Stroke,
    new_id,
)
from open_label.printing import compose
from open_label.printing.calibration import calibration_label
from open_label.printing.profiles import PrinterIdentity, resolve
from open_label.render.dots import page_dots
from open_label.render.scene import build_scene
from open_label.text.fonts import default_library

FONTS = default_library()
TAPE = Media(kind="tape", width=70, height=24)
PROFILE = resolve(PrinterIdentity("PT-D600", "Brother PT-D600", "ptouch", "linux"), TAPE)
DPI = 180


def printed(elements, media=TAPE, profile=PROFILE) -> np.ndarray:
    """The dots of the label, in the label's own orientation: rows along y, columns
    along x. The tape's printer page runs across the tape, so it is turned back."""
    document = LabelDocument(media=media, elements=elements)
    scene = build_scene(document, None, FONTS, DPI)
    page = compose.pages([scene], media, profile, tape_page_across=True)[0]
    placed = [(c.scene, c.transform) for c in page.placements]
    dots = page_dots(page.width, page.height, placed, FONTS, DPI)
    return np.flipud(dots).T if media.kind == "tape" else dots


def runs(line: np.ndarray) -> list[int]:
    """The lengths of the runs of dots along one row or column."""
    padded = np.concatenate([[False], line, [False]]).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return list(edges[1::2] - edges[0::2])


def line(x, y, dx, dy, width, **extra):
    return LineElement(id=new_id(), x=x, y=y, dx=dx, dy=dy, stroke=Stroke(width=width), **extra)


@pytest.mark.parametrize(("width", "dots"), [(0.05, 1), (0.1, 1), (0.25, 2), (0.3, 2), (0.5, 4)])
def test_lines_across_the_tape_are_all_present_and_even(width, dots):
    bitmap = printed([line(5 + i, 6, 0, 12, width) for i in range(50)])
    assert runs(bitmap[bitmap.shape[0] // 2]) == [dots] * 50


@pytest.mark.parametrize(("width", "dots"), [(0.1, 1), (0.25, 2)])
def test_lines_along_the_tape_are_all_present_and_even(width, dots):
    bitmap = printed([line(10, 6 + i, 40, 0, width) for i in range(12)])
    assert runs(bitmap[:, bitmap.shape[1] // 2]) == [dots] * 12


def test_a_thin_diagonal_line_has_no_gaps():
    bitmap = printed([line(10, 6, 40, 12, 0.05)])
    columns = bitmap[:, round(12 * DPI / 25.4) : round(48 * DPI / 25.4)]
    assert columns.any(axis=0).all()  # every column on the way has a dot


def test_a_thin_rotated_line_is_present():
    bitmap = printed([line(20, 12, 20, 0, 0.1, rotation=30)])
    # A 1-dot line at 30 degrees has one dot per column: cos 30 x its length.
    assert bitmap.sum() >= 0.85 * 20 * DPI / 25.4


def test_thin_filled_bars_are_at_least_one_dot_and_even():
    bars = [
        ShapeElement(
            id=new_id(),
            shape="rectangle",
            x=5 + 1.3 * i,
            y=6,
            width=0.08,
            height=12,
            fill=Fill(kind="solid"),
            stroke=Stroke(width=0),
        )
        for i in range(30)
    ]
    bitmap = printed(bars)
    assert runs(bitmap[bitmap.shape[0] // 2]) == [1] * 30


def test_touching_rectangles_have_no_gap_and_no_overlap():
    halves = [
        ShapeElement(
            id=new_id(),
            shape="rectangle",
            x=x,
            y=6,
            width=w,
            height=12,
            fill=Fill(kind="solid", color=color),
            stroke=Stroke(width=0),
        )
        for x, w, color in [(10.03, 7.41, "#000000"), (17.44, 9.0, "#000000")]
    ]
    bitmap = printed(halves)
    assert runs(bitmap[bitmap.shape[0] // 2]) == [round(16.41 * DPI / 25.4)]


def test_an_outline_has_even_sides():
    box = ShapeElement(
        id=new_id(), shape="rectangle", x=10.2, y=6.1, width=30, height=12,
        fill=Fill(kind="none"), stroke=Stroke(width=0.1),
    )  # fmt: skip
    bitmap = printed([box])
    assert runs(bitmap[bitmap.shape[0] // 2]) == [1, 1]
    assert runs(bitmap[:, bitmap.shape[1] // 3]) == [1, 1]


def test_fine_hatch_dots_print():
    box = ShapeElement(
        id=new_id(), shape="rectangle", x=10, y=6, width=20, height=12,
        fill=Fill(kind="hatch", hatch=Hatch(pattern="dots", width=0.05, spacing=1)),
        stroke=Stroke(width=0),
    )  # fmt: skip
    bitmap = printed([box])
    assert bitmap.sum() >= 20 * 12 * 0.9  # about one dot per mm²


def test_barcode_bars_are_whole_dots():
    code = BarcodeElement(
        id=new_id(), symbology="qr", data=[LiteralPart(text="OPEN-LABEL")], x=5, y=5,
        module_size=0.3,
    )  # fmt: skip
    bitmap = printed([code])
    for axis in (0, 1):
        lines = bitmap if axis == 0 else bitmap.T
        widths = {w for row in lines if row.any() for w in runs(row)}
        assert min(widths) == 2  # 0.3 mm is 2.1 dots: modules of 2 dots
        assert all(w % 2 == 0 for w in widths)


def test_the_calibration_scale_steps_by_whole_dots():
    """Each block of the top scale starts 0.25 mm (1.77 dots) further from the edge: in
    dots, the steps are 1 or 2, and every block prints."""
    plain = resolve(PrinterIdentity("x", "y", "z", "linux"), TAPE)  # no offset
    label = calibration_label(TAPE, plain, "Test").document
    bitmap = printed(label.elements, profile=plain)
    top = sorted(
        (e for e in label.elements if getattr(e, "shape", None) == "rectangle" and e.y < 6),
        key=lambda e: e.x,
    )
    gaps = []
    for block in top:
        column = bitmap[:, round((block.x + block.width / 2) * DPI / 25.4)]
        gaps.append(int(np.argmax(column)))
    assert len(gaps) > 10
    assert all(b - a in (1, 2) for a, b in itertools.pairwise(gaps))
    for k, gap in enumerate(gaps):
        assert abs(gap - k * 0.25 * DPI / 25.4) <= 0.5
