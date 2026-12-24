"""The table tool and the inspector of a table (ADR-0038), and tables in jobs."""

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.document import container
from freepine.document.model import (
    CsvSource,
    LiteralRun,
    Media,
    TableElement,
    Variable,
    VariableRun,
)
from freepine.headless import HeadlessLabel


@pytest.fixture(autouse=True)
def new_label(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEPINE_DATA_DIR", str(tmp_path / "appdata"))
    app.set_document(None)
    yield
    app.set_document(None)


def table():
    return next(e for e in app._current_session().document.walk() if isinstance(e, TableElement))


def field(user, marker):
    (found,) = user.find(marker=marker).elements
    return found


async def choose(user, cells):
    field(user, "prop-cells").value = cells
    user.find(marker="prop-cells").trigger("keydown.enter")


async def with_table(user):
    await user.open("/")
    user.find(marker="add-table").click()
    await user.should_see(marker="prop-cells")


async def test_add_a_table_and_edit_cells():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        assert (len(table().rows), len(table().columns)) == (3, 2)
        field(user, "run-0-value").value = "Specification"
        assert table().cell_at(0, 0).runs[0].text == "Specification"
        await choose(user, "a1:b1")
        assert field(user, "prop-cells").value == "A1:B1"
        user.find(marker="merge-cells").click()
        assert table().cell_at(0, 1).column_span == 2
        field(user, "prop-cell-bold").value = True
        field(user, "prop-cell-align").value = "center"
        field(user, "prop-cell-bottom").value = False
        title = table().cell_at(0, 0)
        assert (title.style.weight, title.align, title.bottom) == (700, "center", False)
        user.find(marker="split-cells").click()
        assert not table().cell_at(0, 0).merged
        await choose(user, "B3")
        user.find(marker="add-text-run").click()
        field(user, "run-0-value").value = "10 kg"
        assert table().cell_at(2, 1).runs[0].text == "10 kg"
        history = app._current_session().history
        while history.can_undo:
            history.undo()
        assert app._current_session().document.elements == []


async def test_rows_columns_and_sizes():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        await choose(user, "A2:B3")
        field(user, "prop-row-height").value = 4
        assert [r.height for r in table().rows][1:] == [4, 4]
        for marker, size in (
            ("insert-row-above", (4, 2)), ("insert-column-right", (4, 3)),
            ("delete-rows", (3, 3)), ("delete-columns", (3, 2)),
        ):  # fmt: skip
            user.find(marker=marker).click()
            assert (len(table().rows), len(table().columns)) == size, marker
        await choose(user, "Z9")
        assert "last cell is B3" in field(user, "prop-cells").error


async def test_settings_of_the_table():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        field(user, "prop-table-size").value = 6
        field(user, "prop-table-shrink").value = True
        field(user, "prop-outer-width").value = 0.5
        field(user, "prop-row_lines-pattern").value = "dotted"
        field(user, "prop-cell-filled").value = True
        element = table()
        assert (element.style.size, element.shrink_min) == (6, 3)
        assert (element.outer.width, element.row_lines.pattern) == (0.5, "dotted")
        assert element.cell_at(0, 0).fill == "#d9d9d9"
        field(user, "prop-cell-size").value = 9
        assert element.cell_at(0, 0).style.size == 9
        field(user, "prop-cell-size").value = 6  # the size of the table
        assert element.cell_at(0, 0).style is None


async def test_resize_on_the_canvas():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        element = table()
        width, height = element.width, element.height
        change = {"id": element.id, "x": 1, "y": 1, "rotation": 0,
                  "width": width * 2, "height": height}  # fmt: skip
        user.find(marker="label-canvas").trigger("edit", {"changes": [change]})
        assert table().width == pytest.approx(width * 2, abs=0.01)
        assert table().height == pytest.approx(height, abs=0.01)
        assert app._current_session().history.undo_label == "Resize"


def test_a_cell_that_does_not_fit_is_a_warning_of_its_records(tmp_path):
    from freepine.document.model import LabelDocument, TableCell, TableColumn, TableRow, TextStyle

    (tmp_path / "d.csv").write_text("n\nok\n" + "too long " * 9 + "\n")
    cells = [
        TableCell(row=0, column=0, runs=[LiteralRun(text="Name")]),
        TableCell(row=0, column=1, runs=[VariableRun(variable="n")]),
    ]
    document = LabelDocument(
        media=Media(kind="tape", width=40, height=12),
        sources=[CsvSource(id="s", name="d", path="d.csv")],
        variables=[Variable(id="n", name="n", source="s", column="n")],
        elements=[
            TableElement(
                columns=[TableColumn(width=15)] * 2,
                rows=[TableRow(height=5)],
                style=TextStyle(size=7),
                cells=cells,
            )
        ],
    )
    container.save(container.DocumentPackage(document), tmp_path / "x.fpine")
    label = HeadlessLabel.open(tmp_path / "x.fpine")
    job = label.job()
    assert label.warnings(job, label.scenes(job, 300), 300) == [
        "Cell B1 of Table does not fit its box in record 2. The rest is cut off."
    ]


# ---------------------------------------------------------------- editing on the canvas


def send(user, event, **args):
    user.find(marker="label-canvas").trigger(event, {"id": table().id, **args})


def cell_text(user, session, *parts, row=0, column=0):
    send(user, "cell-text", row=row, column=column, session=session, parts=list(parts))


async def test_the_canvas_chooses_and_clears_cells():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        send(user, "cells", block=[1, 0, 2, 1])
        assert field(user, "prop-cells").value == "A2:B3"
        cell_text(user, 1, {"text": "a", "from": None}, row=1)
        send(user, "cells-clear", block=[0, 0, 2, 1])
        assert table().cells == []
        history = app._current_session().history
        assert history.undo_label == "Clear cells"
        send(user, "cells-clear", block=[0, 0, 0, 0])  # already empty: no undo step
        history.undo()
        assert table().cell_at(1, 0).runs[0].text == "a"


async def test_typing_in_a_cell_is_one_undo_step():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        history = app._current_session().history
        for text in ("L", "Lo", "Lot"):
            cell_text(user, 1, {"text": text, "from": None})
        cell_text(user, 2, {"text": "Lot 7", "from": 0})
        assert table().cell_at(0, 0).runs[0].text == "Lot 7"
        history.undo()
        assert table().cell_at(0, 0).runs[0].text == "Lot"
        history.undo()
        assert table().cell_at(0, 0).runs[0].text == "Text"
        assert history.undo_label != "Edit cell text"


async def test_typing_that_changes_nothing_joins_no_older_step():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        cell_text(user, 1, {"text": "a", "from": None})
        cell_text(user, 2, {"text": "a", "from": 0})
        cell_text(user, 2, {"text": "ab", "from": 0})
        app._current_session().history.undo()
        assert table().cell_at(0, 0).runs[0].text == "a"


async def test_drag_a_line_and_events_that_come_too_late():
    async with user_simulation(root=app.root) as user:
        await with_table(user)
        width, second = table().width, table().columns[1].width
        send(user, "table-size", axis="column", index=0, size=7.5)
        assert [c.width for c in table().columns] == [7.5, second] and table().width != width
        send(user, "table-size", axis="row", index=9, size=5)
        cell_text(user, 1, {"text": "x", "from": None}, row=9)
        user.find(marker="label-canvas").trigger("cells", {"id": "gone", "block": [0, 0, 0, 0]})
        assert len(table().cells) == 1 and len(table().rows) == 3


def test_typed_runs_keep_styles_and_fields():
    from freepine.document.model import StyleOverride
    from freepine.editing.tables import typed_runs

    bold = StyleOverride(weight=700)
    original = [LiteralRun(text="Part ", style=bold), VariableRun(variable="p", style=bold)]
    parts = [{"text": "No. ", "from": 0}, {"from": 1}, {"text": " kg", "from": None}, {"from": 8}]
    assert typed_runs(original, parts) == [
        LiteralRun(text="No. ", style=bold), original[1], LiteralRun(text=" kg"),
    ]  # fmt: skip
