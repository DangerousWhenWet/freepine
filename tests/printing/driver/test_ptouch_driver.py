"""Issue #159: print through CUPS and the real ptouch driver, without a printer.

The test runs only where `OPEN_LABEL_TEST_PTOUCH_QUEUE` names a queue made by
`setup-queue.sh`: a throwaway container, as in CI. The queue looks like a USB PT-D600, so
the app finds the built-in profile, but its backend writes the job to a file. The test
decodes that PT raster and reads the barcodes back.
"""

import os
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
import skia
import zxingcpp
from ptraster import decode

from open_label.document.model import BarcodeElement, LabelDocument, LiteralPart, Media
from open_label.printing import jobs
from open_label.render.scene import build_scene
from open_label.render.skia_output import to_png
from open_label.text.fonts import default_library

QUEUE = os.environ.get("OPEN_LABEL_TEST_PTOUCH_QUEUE", "")
OUT = Path(os.environ.get("OPEN_LABEL_TEST_PTOUCH_OUT", "/var/spool/open-label-capture"))
pytestmark = [
    pytest.mark.skipif(not QUEUE, reason="no ptouch test queue (issue #159)"),
    pytest.mark.xdist_group("ptouch-queue"),  # one queue, one output folder: one worker
]

TAPE = Media(kind="tape", width=70, height=24)
DPI = 180
MM = 25.4 / DPI  # one dot


def label() -> LabelDocument:
    """Three symbols inside the printable band of 24 mm tape (y 4 to 20.5 mm)."""

    def code(id_, x, y, symbology, text, **options):
        data = [LiteralPart(text=text)]
        return BarcodeElement(id=id_, x=x, y=y, symbology=symbology, data=data, **options)

    return LabelDocument(
        media=TAPE,
        elements=[
            code("qr", 2, 5, "qr", "OpenLabel #159", module_size=0.6),
            code("c128", 21, 5, "code128", "PT-159", module_size=0.3, bar_height=12),
            code("dm", 54, 6, "datamatrix", "OL-159", module_size=0.6),
        ],
    )


def wait_for_job(job_id: str) -> bytes:
    path = OUT / f"job-{job_id.rsplit('-', 1)[1]}.prn"
    deadline = time.monotonic() + 60
    while not path.exists():
        if time.monotonic() > deadline:
            log = subprocess.run(["lpstat", "-l", "-o"], capture_output=True, text=True).stdout
            pytest.fail(f"the driver wrote no file for {job_id}: {log}")
        time.sleep(0.2)
    return path.read_bytes()


@pytest.fixture(scope="module")
def printed():
    backend = jobs.CupsBackend()
    assert QUEUE in [p.queue for p in backend.printers()]
    assert backend.media_problem(QUEUE, TAPE) is None
    profile = backend.profile(QUEUE, TAPE, None)
    fonts = default_library()
    scene = build_scene(label(), None, fonts, backend.resolution(QUEUE))
    result = backend.print(QUEUE, [scene], TAPE, fonts, "driver test", profile)
    return profile, decode(wait_for_job(result.job_id))


def test_the_queue_gets_the_measured_profile(printed):
    profile, _ = printed
    assert profile.builtin is not None
    assert profile.builtin.model == "PT-D600"
    assert (profile.offset_x, profile.offset_y) == (0.0, -3.7)


def test_the_driver_makes_one_label_of_the_right_size(printed):
    _, raster = printed
    assert raster.tape_width_mm == 24
    assert raster.pages == 1
    assert raster.lines.shape[1] == 128  # the 128 pins of the PT-P700 / PT-D600 head
    assert len(raster.lines) == raster.declared_lines
    assert len(raster.lines) * MM == pytest.approx(70, abs=1.5 * MM)  # whole lines


def test_the_barcodes_read_back_from_the_raster(printed):
    _, raster = printed
    image = np.ascontiguousarray(np.where(raster.lines.T, 0, 255).astype(np.uint8))
    found = sorted((str(r.format), r.text) for r in zxingcpp.read_barcodes(image))
    assert found == sorted(
        [("QR Code", "OpenLabel #159"), ("Code 128", "PT-159"), ("Data Matrix", "OL-159")]
    ), found


def overlap(design: np.ndarray, dots: np.ndarray, top: int, left: int) -> float:
    """Intersection over union of the dots placed at (top, left) on the design."""
    placed = np.zeros_like(design)
    height, width = design.shape
    y0, y1 = max(0, top), min(height, top + dots.shape[0])
    x0, x1 = max(0, left), min(width, left + dots.shape[1])
    placed[y0:y1, x0:x1] = dots[y0 - top : y1 - top, x0 - left : x1 - left]
    return (placed & design).sum() / (placed | design).sum()


def test_the_raster_is_the_design_where_the_profile_puts_it(printed):
    """The raster is the design turned 180 degrees: the end of the label prints first, and
    pin 0 is at the bottom edge. With the measured offset, the 128 pins cover design y
    2.8 to 20.8 mm. This pins the result of the real prints in #7, #83 and #85."""
    _, raster = printed
    fonts = default_library()
    png = to_png(build_scene(label(), None, fonts, DPI), fonts, DPI, antialias=False)
    image = skia.Image.MakeFromEncoded(png).convert(
        colorType=skia.kGray_8_ColorType, alphaType=skia.kOpaque_AlphaType
    )
    design = np.array(image) < 128
    pins = raster.lines.T  # rows: pins across the tape; columns: lines along it
    turns = {
        "as sent": pins,
        "mirrored along": pins[:, ::-1],
        "mirrored across": pins[::-1, :],
        "turned 180": pins[::-1, ::-1],
    }
    scores = {
        (turn, top, left): overlap(design, dots, top, left)
        for turn, dots in turns.items()
        for top in range(0, 43)
        for left in range(-4, 5)
    }
    best = max(scores, key=scores.get)
    assert best == ("turned 180", 20, 0), (best, scores[best])
    assert scores[best] > 0.95
