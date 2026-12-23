"""Issue #84: the Print dialog, with a fake printing system (tests/conftest.py)."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.document import container
from freepine.printing.settings import PrintSettings

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.fpine"  # 12 mm tape, 4 records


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
    from freepine.document.model import Media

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
    from freepine.printing.profiles import ProfileStore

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
        assert (job["title"], job["pages"][0].height) == ("Freepine calibration", 100)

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

    from freepine.document.model import Fill, ShapeElement, Stroke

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


def prompt_example(printing, *, per_label=False):
    from freepine.document.model import Prompt

    printing.states = type(printing)(printers=["Office"]).states
    doc = app._current_session().document
    field = next(v for v in doc.variables if v.id == "part-number")
    field.source = field.column = None
    field.prompt = Prompt(input="text", per_label=per_label, caption="Reference", remember=True)
    return doc


def default_example(printing, folder):
    """The example, saved and opened, with a per-label input that a data field fills."""
    from freepine.document.model import Expression

    doc = prompt_example(printing, per_label=True)
    field = next(v for v in doc.variables if v.id == "part-number")
    field.prompt = field.prompt.model_copy(
        update={"default": Expression(text="Description", refs={"Description": "description"})}
    )
    path = folder / "defaults.fpine"
    container.save(container.DocumentPackage(doc), path)
    app.set_document(path)


async def test_print_typed_values_and_remember_only_after_submission(printing):
    prompt_example(printing)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        assert not widget(user, "print-send").enabled
        widget(user, "live-1-input").value = "QA-42"
        user.find(marker="print-test").click()
        await user.should_see("Sent a test label")
        user.find(marker="open-print").click()
        assert widget(user, "live-1-input").value == ""
        widget(user, "live-1-input").value = "QA-43"
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to Office")
        user.find(marker="open-print").click()
        assert widget(user, "live-1-input").value == "QA-43"
    assert "QA-42" in printing.jobs[0]["scenes"][0].find("part-number-text").text.text
    assert "QA-43" in printing.jobs[1]["scenes"][0].find("part-number-text").text.text


async def test_operator_steps_and_stop(printing):
    from freepine.document.model import PrintSettings, Prompt, Variable

    doc = prompt_example(printing, per_label=True)
    count = Variable(name="Count", prompt=Prompt(input="text"))
    doc.variables.append(count)
    doc.print = PrintSettings(quantity_field=count.id)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="file-menu").click()
        user.find(marker="open-operator").click()
        widget(user, "live-1-input").value = "3"
        user.find(marker="print-send").click()
        await user.should_see("Label 1 of 3")
        assert not widget(user, "form-cue").text.startswith("Another label")
        widget(user, "live-1-input").value = "Alpha"
        widget(user, "print-view").value = "history"
        widget(user, "print-view").value = "job"
        assert widget(user, "live-1-input").value == "Alpha"
        user.find(marker="print-send").click()
        await user.should_see("Label 2 of 3 · Record 1 · 2 of 3 for this record")
        assert widget(user, "form-cue").text.startswith("Another label of record 1")
        widget(user, "live-1-input").value = "Beta"
        user.find(marker="print-send").click()
        await user.should_see("Label 3 of 3")
        user.find(marker="print-stop").click()
    assert [j["scenes"][0].find("part-number-text").text.text for j in printing.jobs] == [
        "Part Number: Alpha",
        "Part Number: Beta",
    ]


@pytest.mark.parametrize(
    ("mode", "ranges", "record", "shown"),
    [
        ("this", None, 2, "Hex nut M6"),
        ("all", None, 1, "Hex bolt M6 x 20"),
        ("ranges", "4", 4, "Flange bolt M8 x 25"),
        ("checked", None, 4, "Flange bolt M8 x 25"),
    ],
)
async def test_the_first_label_shows_the_defaults_of_its_record(
    printing, tmp_path, mode, ranges, record, shown
):
    default_example(printing, tmp_path)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="next-record").click()  # the editor shows record 2
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        if mode == "checked":
            widget(user, "print-view").value = "records"
            table = widget(user, "records-table")
            user.find(marker="records-table").trigger(
                "selection", {"added": True, "rows": [table.rows[3]], "keys": [4]}
            )
            widget(user, "print-view").value = "job"
        elif mode == "all":
            widget(user, "print-records").value = True
        elif mode == "ranges":
            widget(user, "print-view").value = "records"
            widget(user, "record-mode").value = "ranges"
            widget(user, "record-ranges").value = ranges
            widget(user, "print-view").value = "job"
        assert f"Record {record}" in widget(user, "step-title").text
        assert widget(user, "live-1-input").value == shown
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to Office")
    printed = printing.jobs[0]["scenes"][0].find("part-number-text").text.text
    assert printed == f"Part Number: {shown}"


async def test_a_typed_value_stays_when_the_first_record_changes(printing, tmp_path):
    default_example(printing, tmp_path)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "live-1-input").value = "Typed"
        widget(user, "print-view").value = "records"
        widget(user, "record-mode").value = "ranges"
        widget(user, "record-ranges").value = "4"
        widget(user, "print-view").value = "job"
        assert "Record 4" in widget(user, "step-title").text
        assert widget(user, "live-1-input").value == "Typed"


async def test_copies_on_a_sheet_fill_the_slots_of_one_page(printing):
    prompt_example(printing, per_label=True)
    use_media(**AVERY_5160)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "print-copies").value = 3
        widget(user, "print-start").value = 29  # two slots are left on the first sheet
        widget(user, "live-1-input").value = "A"
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels on 2 sheets")
    (job,) = printing.jobs
    assert job["labels"] == 3


async def test_record_review_and_preflight(printing):
    printing.states = type(printing)(printers=["Office"]).states
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "print-view").value = "records"
        widget(user, "record-mode").value = "ranges"
        widget(user, "record-ranges").value = "9"
        assert not widget(user, "print-send").enabled
        widget(user, "record-ranges").value = "2,4"
        assert widget(user, "record-count").text == "2 selected"
        user.find(marker="add-filter").click()
        widget(user, "filter-0-value").value = "0042"
        widget(user, "print-view").value = "preflight"
        rows = widget(user, "preflight-table").rows
        assert [(r["row"], r["result"]) for r in rows] == [(4, "Print")]
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to Office")
    assert "PN-0042" in printing.jobs[0]["scenes"][0].find("part-number-text").text.text


async def test_standalone_operator_has_no_editor(printing):
    prompt_example(printing)
    async with user_simulation(root=app.operator_root) as user:
        await user.open("/")
        await user.should_see(marker="live-1-input")
        await user.should_not_see(marker="label-canvas")
        await user.should_not_see(marker="save")
        widget(user, "live-1-input").value = "Ready"
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to Office")
        widget(user, "print-view").value = "history"
        await user.should_see("Printed")
        await user.should_see("record 1")
        await user.should_see(marker="history-reprint")


async def test_reopen_and_confirm_reprint(printing):
    doc = prompt_example(printing)
    async with user_simulation(root=app.operator_root) as user:
        await user.open("/")
        await user.should_see(marker="live-1-input")
        widget(user, "live-1-input").value = "Stored"
        user.find(marker="print-send").click()
        await user.should_see("Sent 1 label to Office")
    next(v for v in doc.variables if v.id == "part-number").prompt.caption = "New caption"
    async with user_simulation(root=app.operator_root) as user:
        await user.open("/")
        await user.should_see(marker="live-1-input")
        widget(user, "live-1-input").value = "Draft"
        widget(user, "print-view").value = "history"
        user.find(marker="history-reprint").click()
        await user.should_see("The label changed since this job.")
        await user.should_see("Send 1 label to Office?")
        user.find(marker="cancel-reprint").click()
        await user.should_not_see(marker="confirm-reprint")
        assert len(printing.jobs) == 1
        user.find(marker="history-reprint").click()
        await user.should_see(marker="confirm-reprint")
        user.find(marker="confirm-reprint").click()
        await user.should_see("Sent 1 label to Office")
        assert "Stored" in printing.jobs[-1]["scenes"][0].find("part-number-text").text.text
        widget(user, "print-view").value = "job"
        assert widget(user, "live-1-input").value == "Draft"


async def test_two_prompt_levels_and_checked_rows(printing):
    from freepine.document.model import Prompt, Variable

    doc = prompt_example(printing, per_label=True)
    doc.variables.append(Variable(name="Title", prompt=Prompt(input="text")))
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "live-1-input").value = "Welcome"
        widget(user, "print-view").value = "records"
        table = widget(user, "records-table")
        user.find(marker="records-table").trigger(
            "selection", {"added": True, "rows": [table.rows[1], table.rows[3]], "keys": [2, 4]}
        )
        assert widget(user, "record-mode").value == "checked"
        widget(user, "print-view").value = "job"
        user.find(marker="print-send").click()
        await user.should_see("Label 1 of 2")
        assert "Record 2" in widget(user, "step-title").text
        user.find(marker="job-inputs").click()
        assert widget(user, "live-1-input").value == "Welcome"
        user.find(marker="print-send").click()
        await user.should_see("Label 1 of 2")
        widget(user, "live-1-input").value = "X"
        user.find(marker="print-send").click()
        await user.should_see("Label 2 of 2")
        assert "Record 4" in widget(user, "step-title").text
        user.find(marker="print-stop").click()
    assert len(printing.jobs) == 1


async def test_quantity_zero_skip_and_label_defaults(printing):
    from freepine.document.model import Prompt, Variable

    printing.states = type(printing)(printers=["Office"]).states
    doc = app._current_session().document
    qty = Variable(name="Count", prompt=Prompt(input="text"))
    doc.variables.append(qty)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "live-1-input").value = "0"
        widget(user, "print-view").value = "records"
        widget(user, "quantity-field").value = qty.id
        user.find(marker="save-print-defaults").click()
        assert doc.print.quantity_field == qty.id
        widget(user, "print-view").value = "preflight"
        assert widget(user, "preflight-table").rows[0]["result"] == "Zero quantity"
        widget(user, "print-view").value = "job"
        widget(user, "live-1-input").value = "bad"
        assert not widget(user, "print-send").enabled
        widget(user, "print-view").value = "preflight"
        row = widget(user, "preflight-table").rows[0]
        assert (row["check"], row["result"]) == ("Problem", "Skip")
        widget(user, "print-view").value = "job"
        widget(user, "live-1-input").value = "3"
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels")
    assert printing.jobs[0]["labels"] == 3


async def test_enter_stops_for_approval(printing):
    from freepine.document.model import PrintSettings

    doc = prompt_example(printing)
    doc.print = PrintSettings(print_when_complete=True)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "live-1-input").value = "Test"
        assert widget(user, "print-send").text == "Print anyway"
        user.find(marker="live-1-input").trigger("keydown.enter", {})
        await user.should_see("Print anyway")
        assert not printing.jobs


async def test_background_preflight_and_large_job_cancel(printing, tmp_path):

    from freepine.document.model import Variable

    container.save(container.load(EXAMPLE), tmp_path / EXAMPLE.name)  # with an ID
    rows = ["PartNumber,Description,Bin"] + [f"P{i},Item,200" for i in range(51)]
    (tmp_path / "parts.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    app.set_document(tmp_path / EXAMPLE.name)
    doc = app._current_session().document
    field = Variable(name="Quantity", source=doc.sources[0].id, column="Bin")
    doc.variables.append(field)
    printing.states = type(printing)(printers=["Office"]).states
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "print-view").value = "records"
        widget(user, "quantity-field").value = field.id
        widget(user, "record-mode").value = "all"
        await user.should_see("10200 labels", retries=40)
        assert not printing.jobs
        user.find(marker="print-send").click()
        await user.should_see(marker="confirm-large")
        user.find(marker="cancel-large").click()
        await user.should_not_see(marker="confirm-large")
        assert not printing.jobs


async def test_enter_on_valid_last_input_prints_only_if_configured(printing):
    from freepine.document.model import PrintSettings

    doc = prompt_example(printing)
    printing._profile = dict(margin_left=0, margin_right=0, margin_top=0, margin_bottom=0)
    doc.print = PrintSettings(print_when_complete=True)
    async with user_simulation(root=app.root) as user:
        await open_dialog(user)
        widget(user, "live-1-input").value = "A"
        assert not printing.jobs
        assert widget(user, "print-send").text == "Print"
        user.find(marker="live-1-input").trigger("keydown.enter", {})
        await user.should_see("Sent 1 label to Office")
        assert len(printing.jobs) == 1
