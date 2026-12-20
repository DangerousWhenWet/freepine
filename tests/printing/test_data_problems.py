"""Issue #110, ADR-0025: provisional and empty values are listed before printing."""

from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.data.dataset import Value
from open_label.document import load, save
from open_label.printing.check import data_problems, record_list

EXAMPLES = Path(__file__).parent.parent.parent / "examples"


def test_record_lists_read_naturally():
    assert record_list([2]) == "record 3"
    assert record_list([2, 6]) == "records 3 and 7"
    assert record_list([0, 1, 4]) == "records 1, 2 and 5"
    assert record_list(list(range(13))) == "records 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 3 more"


def test_provisional_and_empty_values_are_problems():
    document = load(EXAMPLES / "part-label.olabel").document
    rows = {
        0: {"part-number": Value("PN-1"), "description": Value("Bolt")},
        1: {"part-number": Value(" "), "description": Value("Nut")},
        2: {"part-number": Value(""), "description": Value("")},
    }
    problems = data_problems(document, rows.__getitem__, [0, 1, 1, 2])
    assert [p.message for p in problems] == [
        '"PartNumber" is empty in records 2 and 3.',
        '"Description" is empty in record 3.',
    ]

    def offline(_record):
        problem = "parts.csv was not found."
        return {
            "part-number": Value("PN-0001", provisional=True, problem=problem),
            "description": Value("Hex bolt M6 x 20", provisional=True, problem=problem),
        }

    assert [p.message for p in data_problems(document, offline, [0, 1])] == [
        '"PartNumber" uses its provisional value "PN-0001": parts.csv was not found.',
        '"Description" uses its provisional value "Hex bolt M6 x 20": parts.csv was not found.',
    ]
    assert data_problems(document, rows.__getitem__, [0]) == []


@pytest.fixture
def folder(tmp_path):
    # Saved once: the example has no document ID yet, and printing needs one (ADR-0036)
    save(load(EXAMPLES / "part-label.olabel"), tmp_path / "part-label.olabel")
    yield tmp_path
    app.set_document(None)


def texts(user: User, marker: str) -> list[str]:
    return [e.text for e in user.find(marker=marker).elements]


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def open_print(user: User) -> None:
    await user.open("/")
    user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
    await user.should_see(marker="print")


async def test_the_dialog_lists_empty_values_of_the_records_that_print(printing, folder):
    printing.states = type(printing)(printers=["PT-D600"]).states
    rows = (EXAMPLES / "parts.csv").read_text().splitlines()
    rows[3] = ",Washer 6.4 mm,A-03"  # record 3 has no part number
    (folder / "parts.csv").write_text("\n".join(rows) + "\n")
    app.set_document(folder / "part-label.olabel")
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        assert not any("empty" in p for p in texts(user, "print-problem"))  # record 1 only
        widget(user, "print-records").value = True
        problems = texts(user, "print-problem")
        # Record 3 is skipped, so its empty value is not a warning too (ADR-0045).
        assert "Barcode cannot be encoded for record 3, so it is skipped." in " ".join(problems)
        assert not any("empty" in p for p in problems)
        assert widget(user, "print-send").text == "Print anyway"


async def test_the_dialog_lists_provisional_values(printing, folder):
    printing.states = type(printing)(printers=["PT-D600"]).states
    app.set_document(folder / "part-label.olabel")  # without parts.csv
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        problems = texts(user, "print-problem")
        assert any(
            p.startswith('"PartNumber" uses its provisional value "PN-0001": ') for p in problems
        )
        assert widget(user, "print-send").text == "Print anyway"


# ---- issue #111: records whose barcode cannot be encoded are skipped


def test_barcode_failures_name_the_records():
    from open_label.printing.check import barcode_failures

    document = load(EXAMPLES / "part-label.olabel").document
    rows = {r: {"part-number": Value(f"PN-{r}"), "description": Value("x")} for r in range(5)}
    rows[2] = {"part-number": Value(""), "description": Value("x")}
    rows[4] = {"part-number": Value(""), "description": Value("x")}
    (failure,) = barcode_failures(document, rows.__getitem__, [0, 1, 2, 3, 4, 4])
    assert failure.records == [2, 4]
    assert failure.problem.message == (
        "Barcode cannot be encoded for records 3 and 5, so they are skipped. "
        "The barcode has no data."
    )
    assert barcode_failures(document, rows.__getitem__, [0, 1]) == []


def empty_record_3(folder: Path) -> None:
    rows = (EXAMPLES / "parts.csv").read_text().splitlines()
    rows[3] = ",Washer 6.4 mm,A-03"
    (folder / "parts.csv").write_text("\n".join(rows) + "\n")


async def test_print_anyway_skips_the_records_and_says_so(printing, folder):
    printing.states = type(printing)(printers=["PT-D600"]).states
    empty_record_3(folder)
    app.set_document(folder / "part-label.olabel")
    async with user_simulation(root=app.root) as user:
        await open_print(user)
        widget(user, "print-records").value = True
        problems = texts(user, "print-problem")
        assert any("cannot be encoded for record 3, so it is skipped." in p for p in problems)
        assert widget(user, "print-summary").text.startswith("3 labels")
        user.find(marker="print-send").click()
        await user.should_see("Sent 3 labels to PT-D600 (job PT-D600-1). Skipped record 3.")
    shown = [s.find("part-number-text").text.text for s in printing.jobs[0]["scenes"]]
    assert not any("PN-0003" in t for t in shown) and len(shown) == 3


async def test_a_record_that_cannot_print_blocks_printing(printing, folder):
    printing.states = type(printing)(printers=["PT-D600"]).states
    empty_record_3(folder)
    app.set_document(folder / "part-label.olabel")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="next-record").click()
        user.find(marker="next-record").click()  # record 3
        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        assert widget(user, "print-blocked").text == "No label can print: every record is skipped."
        assert not widget(user, "print-send").enabled
        assert not widget(user, "print-test").enabled  # no label without its barcode
