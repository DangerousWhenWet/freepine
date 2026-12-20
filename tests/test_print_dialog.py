"""Issue #84: the Print dialog, with a fake printing system (tests/conftest.py)."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.document import container
from open_label.printing.settings import PrintSettings

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"  # 12 mm tape, 4 records


@pytest.fixture(autouse=True)
def example(tmp_path):
    """A saved copy of the example: printing writes a state file next to the label, and
    needs a document ID, which the example does not have yet (ADR-0036)."""
    shutil.copy(EXAMPLE.with_name("parts.csv"), tmp_path)
    container.save(container.load(EXAMPLE), tmp_path / EXAMPLE.name)
    app.set_document(tmp_path / EXAMPLE.name)
    yield
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


def texts(user: User, marker: str) -> list[str]:
    return [e.text for e in user.find(marker=marker).elements]


async def open_dialog(user: User) -> None:
    await user.open("/")
    user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
    await user.should_see(marker="print")


async def test_print_sends_each_copy_and_remembers_the_printer(printing):
    printing.states = type(printing)(printers=["Office", "PT-D600"], default="Office").states
    printing._default = "Office"
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert widget(user, "print-printer").value == "Office"  # the system default
        assert widget(user, "print-media").text == "12 mm tape, labels 50 mm long"
        widget(user, "print-printer").value = "PT-D600"
        widget(user, "print-copies").value = 3
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels to PT-D600 (job PT-D600-1).")
    (job,) = printing.jobs
    assert (job["queue"], job["labels"], job["title"]) == ("PT-D600", 3, "part-label")
    assert PrintSettings().last_printer == {"tape 12 mm": "PT-D600"}

    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert widget(user, "print-printer").value == "PT-D600"  # remembered for 12 mm tape


async def test_all_records_print_one_label_each(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        records = widget(user, "print-records")
        assert records.options == {False: "This record", True: "All 4 records"}
        records.value = True
        widget(user, "print-copies").value = 2
        user.find(marker="print-send").click()
        await user.should_see("Sent 8 labels to PT-D600")
    shown = [s.find("part-number-text").text.text for s in printing.jobs[0]["scenes"]]
    assert shown[0] == shown[1] != shown[2] == shown[3]  # two copies of each record, in order
    assert len(set(shown)) == 4


async def test_problems_are_listed_and_print_anyway(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing._profile = dict(margin_left=1, margin_top=2, margin_right=1, margin_bottom=2)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        problems = texts(user, "print-problem")
        assert any("reaches past the printable area" in p and "top" in p for p in problems)
        assert widget(user, "print-send").text == "Print anyway"
        assert "Grey: does not print." in widget(user, "print-caption").text
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to PT-D600")


async def test_an_unknown_printable_area_is_a_problem(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert texts(user, "print-problem") == [
            "The printable area of PT-D600 for tape 12 mm is not known. "
            "The whole label is assumed to print. Use Calibrate to measure it."
        ]


async def test_no_printers_or_no_printing_blocks_the_button(printing):
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert texts(user, "print-blocked") == ["No printers are installed."]
        assert not widget(user, "print-send").enabled
    printing.unavailable = "Printing on this system is not ready yet."
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert texts(user, "print-blocked") == ["Printing on this system is not ready yet."]
        assert not widget(user, "print-send").enabled


async def test_a_refused_job_is_reported_and_the_dialog_stays(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.fail = "The printer PT-D600 did not take the job: no paper"
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        user.find(marker="print-send").click()
        await user.should_see("did not take the job: no paper")
        assert widget(user, "print-send").enabled
        assert PrintSettings().last_printer == {}


async def test_preview_moved_to_ctrl_shift_p():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("shortcut", {"action": "preview"})
        await user.should_see(marker="preview")


def use_media(**values) -> None:
    from open_label.document.model import Media

    app._current_session().document.media = Media(**values)


AVERY_5160 = dict(
    kind="sheet",
    width=66.675,
    height=25.4,
    columns=3,
    rows=10,
    page={"width": 215.9, "height": 279.4},
    margin_left=4.763,
    margin_top=12.7,
    pitch_x=69.85,
    pitch_y=25.4,
)


async def test_sheets_print_from_a_start_slot(printing):
    printing.states = type(printing)(printers=["Office"]).states
    use_media(**AVERY_5160)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await user.should_see(marker="print-start")
        assert widget(user, "print-summary").text == "1 label on 1 sheet"
        widget(user, "print-copies").value = 30
        widget(user, "print-start").value = 5
        assert widget(user, "print-summary").text == "30 labels on 2 sheets"
        user.find(marker="print-send").click()
        await user.should_see("Sent 30 labels on 2 sheets to Office (job Office-1).")
    (job,) = printing.jobs
    assert job["slots"].start == 5
    assert [len(p.placements) for p in job["pages"]] == [26, 4]


async def test_a_start_slot_past_the_sheet_blocks_printing(printing):
    printing.states = type(printing)(printers=["Office"]).states
    use_media(**AVERY_5160)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "print-start").value = 31
        assert texts(user, "print-blocked") == ["The start slot must be from 1 to 30."]
        assert not widget(user, "print-send").enabled


async def test_rolls_with_labels_side_by_side_print_in_rows(printing):
    printing.states = type(printing)(printers=["QL"]).states
    use_media(kind="roll", width=30, height=20, columns=3, margin_left=1, pitch_x=32)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await user.should_not_see(marker="print-start")
        widget(user, "print-copies").value = 4
        assert widget(user, "print-summary").text == "4 labels in 2 rows"
        user.find(marker="print-send").click()
        await user.should_see("Sent 4 labels in 2 rows to QL")


async def test_tape_has_no_start_slot(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        await user.should_not_see(marker="print-start")
        assert widget(user, "print-summary").text == "1 label"


async def test_calibrate_prints_the_label_and_saves_your_values(printing):
    from open_label.printing.profiles import ProfileStore

    printing.states = type(printing)(printers=["PT-D600"]).states
    printing._profile = dict(margin_left=0, margin_top=3.4, margin_right=0, margin_bottom=3.6)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        user.find(marker="print-calibrate").click()
        await user.should_see(marker="calibrate")
        assert widget(user, "cal-heading").text == "Calibrate PT-D600, tape 12 mm"
        assert widget(user, "cal-value-margin_top").text == "3.40 mm"
        await user.should_not_see(marker="cal-reset")

        user.find(marker="cal-print").click()
        await user.should_see("Sent the calibration label to PT-D600")
        job = printing.jobs[-1]
        assert (job["title"], job["pages"][0].height) == ("OpenLabel calibration", 100)

        assert not widget(user, "cal-save").enabled
        widget(user, "cal-start-top").value = 3.5
        widget(user, "cal-start-left").value = 0.5
        assert "margins 0.50 / 3.50" in widget(user, "cal-result").text
        user.find(marker="cal-save").click()
        await user.should_see("Saved the values for PT-D600, tape 12 mm.")
        saved = ProfileStore().get("PT-D600", "tape 12 mm")
        assert (saved.margin_top, saved.margin_left) == (3.5, 0.5)

        user.find(marker="print-calibrate").click()
        assert widget(user, "cal-value-margin_top").text == "3.50 mm"
        user.find(marker="cal-reset").click()
        await user.should_see("Your values are removed.")
        assert ProfileStore().get("PT-D600", "tape 12 mm") is None


async def test_the_preview_shows_the_dots_of_a_black_only_printer(printing, png_gray):
    import base64

    import numpy as np

    from open_label.document.model import Fill, ShapeElement, Stroke

    printing.states = type(printing)(printers=["PT-D600"]).states
    printing.black_only = True
    app._current_session().document.elements.append(
        ShapeElement(
            id="grey-box",
            shape="rectangle",
            x=1,
            y=1,
            width=10,
            height=10,
            fill=Fill(kind="solid", color="#808080"),
            stroke=Stroke(width=0),
        )
    )
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert "Black dots only." in widget(user, "print-caption").text
        source = widget(user, "print-image").props["src"]
        pixels = png_gray(base64.b64decode(source.split(",", 1)[1]))
        assert set(np.unique(pixels)) <= {0, 255}  # no grey: dots only
        box = pixels[8:70, 8:70]  # inside the grey box, at 180 dpi
        assert 0.4 < (box == 0).mean() < 0.6


async def test_test_print_sends_one_label_of_the_current_record(printing):
    """Issue #112, ADR-0025: whatever the records and copies, one label, no mark."""
    printing.states = type(printing)(printers=["PT-D600"]).states
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="next-record").click()  # record 2
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        widget(user, "print-records").value = True
        widget(user, "print-copies").value = 3
        user.find(marker="print-test").click()
        await user.should_see("Sent a test label to PT-D600 (job PT-D600-1).")
    (job,) = printing.jobs
    assert (job["labels"], job["title"]) == (1, "part-label (test)")
    assert job["scenes"][0].find("part-number-text").text.text.startswith("Part Number: PN-0002")


async def test_test_print_needs_a_printer(printing):
    printing.states = {}
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert not widget(user, "print-test").enabled
