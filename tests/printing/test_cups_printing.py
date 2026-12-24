import io
import subprocess

import pypdf
import pypdfium2 as pdfium
import pytest

from freepine.document.model import Fill, LabelDocument, Media, ShapeElement, Stroke, new_id
from freepine.printing import compose, cups, jobs
from freepine.printing.profiles import PrinterIdentity, Profile
from freepine.render.scene import build_scene
from freepine.text.fonts import default_library

PX_PER_MM = 10
FONTS = default_library()
TAPE = Media(kind="tape", width=70, height=24)
PRINTER = PrinterIdentity("PT-D600", "Brother PT-D600", "ptouch", "linux")


def box(x, y, w, h):
    return ShapeElement(
        id=new_id(),
        shape="rectangle",
        x=x,
        y=y,
        width=w,
        height=h,
        fill=Fill(kind="solid"),
        stroke=Stroke(width=0),
    )


class Gray:
    """A page rendered in grey, read pixel by pixel."""

    def __init__(self, pdf: bytes, index: int = 0) -> None:
        page = pdfium.PdfDocument(pdf)[index]
        bitmap = page.render(scale=PX_PER_MM * 25.4 / 72, grayscale=True)  # px per point
        self.data, self.stride = bytes(bitmap.buffer), bitmap.stride
        self.width, self.height = bitmap.width, bitmap.height

    def dark(self, x_mm: float, y_mm: float) -> bool:
        x, y = int(x_mm * PX_PER_MM), int(y_mm * PX_PER_MM)
        assert 0 <= x < self.width and 0 <= y < self.height
        return self.data[y * self.stride + x] < 128


def render(pdf: bytes, index: int = 0) -> Gray:
    return Gray(pdf, index)


def dark(image: Gray, x_mm: float, y_mm: float) -> bool:
    return image.dark(x_mm, y_mm)


def profile(offset_x=0.0, offset_y=0.0) -> Profile:
    return Profile(PRINTER, "tape 24 mm", offset_x=offset_x, offset_y=offset_y)


def tape_pdf(prof: Profile, elements) -> bytes:
    document = LabelDocument(media=TAPE, elements=elements)
    pdf, _ = jobs.cups_pdf([build_scene(document, None, FONTS)], TAPE, prof, FONTS)
    return pdf


def test_tape_page_is_the_design_turned_a_quarter_counter_clockwise():
    # A near the design's top-left, B lower and further right.
    pdf = tape_pdf(profile(), [box(10, 2, 10, 4), box(50, 15, 5, 5)])
    mediabox = pypdf.PdfReader(io.BytesIO(pdf)).pages[0].mediabox
    assert (
        round(float(mediabox.width) * 25.4 / 72, 3),
        round(float(mediabox.height) * 25.4 / 72, 3),
    ) == (24, 70)
    image = render(pdf)
    assert dark(image, 4, 70 - 15)  # A: page x = design y, page y = 70 - design x
    assert dark(image, 17.5, 70 - 52.5)  # B
    assert not dark(image, 15, 4)  # where a mirror image (transpose) would put A
    assert not dark(image, 4, 15)


def test_tape_offset_moves_the_content_and_the_page_clips():
    pdf = tape_pdf(profile(offset_y=-3.4), [box(10, 3.4, 10, 17.2)])
    image = render(pdf)
    assert dark(image, 0.2, 55) and dark(image, 17.0, 55)  # band 3.4-20.6 now at 0-17.2
    assert not dark(image, 17.4, 55)
    moved = render(tape_pdf(profile(offset_x=5), [box(10, 2, 10, 4)]))
    assert dark(moved, 4, 70 - 20) and not dark(moved, 4, 70 - 12)  # 5 mm further along


def test_rolls_print_straight_with_the_offset():
    media = Media(width=62, height=29)
    document = LabelDocument(media=media, elements=[box(10, 5, 5, 5)])
    prof = Profile(PRINTER, "roll 62 x 29 mm", offset_x=1, offset_y=2)
    pages = compose.pages([build_scene(document, None, FONTS)], media, prof, tape_page_across=True)
    assert (pages[0].width, pages[0].height) == (62, 29)
    assert pages[0].place(10, 5) == (11, 7)


def test_print_cups_sends_one_page_per_label():
    document = LabelDocument(media=TAPE, elements=[box(10, 2, 10, 4)])
    scenes = [build_scene(document, None, FONTS)] * 3
    sent = {}

    def submit(queue, pdf, width, height, title):
        sent.update(
            queue=queue,
            pages=len(pypdf.PdfReader(io.BytesIO(pdf)).pages),
            size=(width, height),
            title=title,
        )
        return "PT-D600-7"

    result = jobs.print_cups(
        "PT-D600", scenes, TAPE, FONTS, "part", profile=profile(), submit=submit
    )
    assert (result.job_id, result.pages) == ("PT-D600-7", 3)
    assert sent == {"queue": "PT-D600", "pages": 3, "size": (24, 70), "title": "part"}
    with pytest.raises(cups.PrintError, match="nothing to print"):
        jobs.print_cups("PT-D600", [], TAPE, FONTS, "part", profile=profile(), submit=submit)


def test_lp_command_and_job_id():
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["input"]))
        return subprocess.CompletedProcess(
            command, 0, b"request id is PT-D600-9 (1 file(s))\n", b""
        )

    assert cups.submit("PT-D600", b"%PDF", 24, 70, "label", run=run) == "PT-D600-9"
    assert calls[0] == (
        [
            "lp",
            "-d",
            "PT-D600",
            "-o",
            "PageSize=Custom.24.00x70.00mm",
            "-o",
            "print-scaling=none",
            "-t",
            "label",
        ],
        b"%PDF",
    )


def test_a_refused_job_reports_the_reason():
    def run(command, **kwargs):
        return subprocess.CompletedProcess(
            command, 1, b"", b"lp: The printer or class does not exist.\n"
        )

    with pytest.raises(
        cups.PrintError, match="did not take the job: lp: The printer or class does not exist"
    ):
        cups.submit("Nope", b"%PDF", 24, 70, "label", run=run)


def test_a_print_system_that_does_not_answer():
    def run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    with pytest.raises(cups.NoAnswer, match=r"did not answer in 60 seconds. The job can still"):
        cups.submit("PT-D600", b"%PDF", 24, 70, "label", run=run)


def test_printer_states():
    text = (
        "printer PT-D600 is idle.  enabled since Fri Dec 18 10:27:53 2026\n"
        "printer Office now printing Office-12.  enabled since Fri Dec 18 2026\n"
        "printer Old disabled since Thu Dec 17 2026 -\n"
        "\tPaused by the administrator\n"
    )
    states = cups.parse_printer_states(text)
    assert [(s.queue, s.state, s.accepting) for s in states] == [
        ("PT-D600", "idle", True),
        ("Office", "printing", True),
        ("Old", "stopped", False),
    ]
    assert states[2].message == "Paused by the administrator"
