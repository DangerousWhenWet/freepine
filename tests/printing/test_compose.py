"""Issue #43: labels placed into the slots of sheets and rolls with labels side by side."""

import io

import pypdf
import pytest
from test_cups_printing import FONTS, PRINTER, box, render

from open_label.document.model import LabelDocument, Media
from open_label.printing import compose, cups, jobs
from open_label.printing.check import preflight
from open_label.printing.compose import ComposeError, JobSlots
from open_label.printing.profiles import Profile
from open_label.render.scene import build_scene

# 2 columns x 3 rows of 80 x 40 mm labels, gaps of 10 mm, on a 200 x 160 mm page
SHEET = Media(
    kind="sheet",
    width=80,
    height=40,
    columns=2,
    rows=3,
    page={"width": 200, "height": 160},
    margin_left=15,
    margin_top=10,
    pitch_x=90,
    pitch_y=50,
)
ROLL = Media(kind="roll", width=30, height=20, columns=3, margin_left=2, pitch_x=33)


def sheet_profile(**values) -> Profile:
    profile = Profile(PRINTER, "sheet 200 x 160 mm", **values)
    for name in values:
        profile.sources[name] = "user"
    return profile


def scene(media, elements=()):
    return build_scene(LabelDocument(media=media, elements=list(elements)), None, FONTS)


def test_slot_order_by_rows_or_by_columns():
    assert compose.slot_origins(SHEET) == [
        (15, 10), (105, 10), (15, 60), (105, 60), (15, 110), (105, 110)
    ]  # fmt: skip
    by_columns = SHEET.model_copy(update={"slot_order": "columns"})
    assert compose.slot_origins(by_columns) == [
        (15, 10), (15, 60), (15, 110), (105, 10), (105, 60), (105, 110)
    ]  # fmt: skip


def test_start_slot_and_skipped_slots_apply_to_the_first_sheet_only():
    assert compose.used_slots(SHEET, 4) == [[1, 2, 3, 4]]
    assert compose.used_slots(SHEET, 4, JobSlots(start=5)) == [[5, 6], [1, 2]]
    assert compose.used_slots(SHEET, 5, JobSlots(start=2, skip=frozenset({3, 4}))) == [
        [2, 5, 6],
        [1, 2],
    ]
    assert compose.used_slots(SHEET, 0) == []
    with pytest.raises(ComposeError, match="from 1 to 6"):
        compose.used_slots(SHEET, 1, JobSlots(start=7))
    with pytest.raises(ComposeError, match="No slot on the first sheet is free"):
        compose.used_slots(SHEET, 1, JobSlots(start=6, skip=frozenset({6})))


def test_sheet_pages_place_each_label_in_its_slot_with_the_offset():
    labels = [scene(SHEET)] * 3
    pages = compose.pages(
        labels, SHEET, sheet_profile(offset_x=1, offset_y=-2), tape_page_across=True,
        slots=JobSlots(start=6),
    )  # fmt: skip
    assert [(p.width, p.height) for p in pages] == [(200, 160), (200, 160)]
    assert [[c.slot for c in p.placements] for p in pages] == [[6], [1, 2]]
    assert pages[0].place(0, 0) == (106, 108)  # slot 6 at (105, 110), moved by (1, -2)
    assert pages[1].place(10, 5, index=1) == (116, 13)


def test_rolls_with_labels_side_by_side_fill_one_row_per_page():
    assert compose.page_size(ROLL) == (2 + 2 * 33 + 30 + 2, 20)
    pages = compose.pages(
        [scene(ROLL)] * 4, ROLL, sheet_profile(), tape_page_across=True, slots=JobSlots(start=3)
    )  # the start slot is for sheets only
    assert [[c.slot for c in p.placements] for p in pages] == [[1, 2, 3], [1]]
    assert [c.transform[2] for c in pages[0].placements] == [2, 35, 68]


def test_sheet_pdf_puts_the_labels_in_their_slots():
    marked = scene(SHEET, [box(30, 15, 20, 10)])  # 30-50 x 15-25 in each label
    pdf, _ = jobs.cups_pdf([marked] * 3, SHEET, sheet_profile(), FONTS, JobSlots(start=2))
    reader = pypdf.PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 1
    assert round(float(reader.pages[0].mediabox.width) * 25.4 / 72, 3) == 200
    image = render(pdf)
    assert not image.dark(55, 30)  # slot 1 is left free
    assert image.dark(145, 30)  # slot 2: 105 + 40, 10 + 20
    assert image.dark(55, 80) and image.dark(145, 80)  # slots 3 and 4
    assert not image.dark(55, 130)


def test_print_cups_uses_the_drivers_sheet_page():
    sent = {}

    def submit(queue, pdf, width, height, title, page_name=None):
        sent.update(size=(width, height), page_name=page_name)
        return "Office-3"

    result = jobs.print_cups(
        "Office", [scene(SHEET)] * 7, SHEET, FONTS, "bins", profile=sheet_profile(),
        submit=submit, page_name="Custom200x160",
    )  # fmt: skip
    assert (result.pages, result.labels) == (2, 7)
    assert sent == {"size": (200, 160), "page_name": "Custom200x160"}
    letter = Media.model_validate({**SHEET.model_dump(), "page": {"width": 215.9, "height": 279.4}})
    info = cups.PpdInfo(pages={"Letter": cups.PageSize("Letter", 612, 792)})
    assert cups.sheet_page_name(info, letter) == "Letter"
    assert cups.sheet_page_name(info, SHEET) is None
    assert cups.lp_command("Office", 215.9, 279.4, "t", "Letter")[4] == "PageSize=Letter"


def test_the_printable_area_of_a_sheet_is_on_the_page():
    prof = sheet_profile(margin_left=20, margin_top=5, margin_right=5, margin_bottom=5)
    areas = dict(compose.printable_areas(SHEET, prof))
    assert areas[1] == (5, -5, 175, 150)  # left column: 5 mm of the label lost
    assert areas[4][0] == 20 - 105  # right column: the whole label prints

    near_left = box(1, 15, 10, 10)
    document = LabelDocument(media=SHEET, elements=[near_left])
    messages = [p.message for p in preflight(document, scene(SHEET, [near_left]), prof)]
    assert messages == [
        "Rectangle reaches past the printable area in slots 1, 3 and 5 (4.0 mm left)."
    ]
    only_right = preflight(document, scene(SHEET, [near_left]), prof, slots=[2, 4])
    assert only_right == []


def test_the_backend_warns_when_the_driver_has_no_page_for_the_sheet(monkeypatch):
    backend = jobs.CupsBackend()
    info = cups.PpdInfo(pages={"Letter": cups.PageSize("Letter", 612, 792)})
    monkeypatch.setattr(backend, "_ppd", lambda queue: info)
    assert backend.media_problem("Office", SHEET) == (
        "The driver of Office has no 200 x 160 mm page. The page is sent as a custom size."
    )
    letter = Media.model_validate({**SHEET.model_dump(), "page": {"width": 215.9, "height": 279.4}})
    assert backend.media_problem("Office", letter) is None
