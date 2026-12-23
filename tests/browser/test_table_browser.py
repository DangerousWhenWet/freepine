"""#254 in a real browser engine: enter a table, choose cells, type in them, drag lines."""

import pytest

from freepine.document import container
from freepine.document.model import (
    LabelDocument,
    LiteralRun,
    Media,
    StyleOverride,
    TableCell,
    TableColumn,
    TableElement,
    TableRow,
    Variable,
    VariableRun,
)

HELP = """
const table = () => canvas.scene.tables.t;
const cell = (name) => table().cells.find((c) => c.name === name);
const texts = (name) => (cell(name)?.runs ?? []).map((r) => r.field ? `<${r.field}>` : r.text);
const at = (x, y) => canvas.stagePoint("t", x, y);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(test) {
  for (let i = 0; i < 80; i++) { if (test()) return true; await wait(50); }
  return "timeout";
}
const click = (x, y, shift = false) => canvas.pointerDrag(at(x, y), at(x, y), 1, shift);
async function double(x, y) {
  await wait(500); // not a double-click together with an earlier click
  await click(x, y);
  await click(x, y);
}
function key(name, init = {}) {
  const target = document.querySelector(".ol-cell-editor [role=textbox]") || canvas.$el;
  target.dispatchEvent(new KeyboardEvent("keydown",
    {key: name, code: name, bubbles: true, cancelable: true, ...init}));
}
const type = (text) => document.execCommand("insertText", false, text);
"""


@pytest.fixture
def label(tmp_path, request):
    turned = getattr(request, "param", 0)
    bold = StyleOverride(weight=700)
    element = TableElement(
        id="t",
        x=40 if turned else 5,
        y=4,
        rotation=turned,
        columns=[TableColumn(width=15), TableColumn(width=20)],
        rows=[TableRow(height=6)] * 3,
        cells=[
            TableCell(row=0, column=0, column_span=2, runs=[LiteralRun(text="Title")]),
            TableCell(
                row=1,
                column=0,
                runs=[
                    LiteralRun(text="No. ", style=bold),
                    VariableRun(variable="p"),
                    LiteralRun(text=" kg"),
                ],
            ),
        ],
    )
    document = LabelDocument(
        media=Media(kind="tape", width=60, height=45),
        variables=[Variable(id="p", name="Part")],
        elements=[element],
    )
    path = tmp_path / "table.fpine"
    container.save(container.DocumentPackage(document), path)
    return path


def test_choose_cells_and_drag_a_line(serve, label, run_steps):
    results = run_steps(
        serve(label),
        [
            HELP + "await double(3, 9); return canvas.tableState();",
            HELP + "await click(30, 9); return canvas.tableState().cells;",
            HELP + "await click(3, 15, true); return canvas.tableState().cells;",
            # a drag over the title takes all of the merged cell
            HELP
            + "await canvas.pointerDrag(at(3, 9), at(3, 3));"
            + "return canvas.tableState().cells;",
            HELP
            + "key('ArrowRight');"
            + "const a = canvas.tableState().cells; key('Tab');"
            + "const b = canvas.tableState().cells; key('Tab', {shiftKey: true});"
            + "return [a, b, canvas.tableState().cells];",
            HELP
            + "const shown = () => document.querySelector('input[aria-label=Cells]').value;"
            + "return [await until(() => shown() === 'B2'), shown()];",
            # the line between the columns, below the title
            HELP
            + "const z = canvas.labelBox().zoom, p = at(15, 9);"
            + "await canvas.pointerDrag(p, {x: p.x + 5 * z, y: p.y});"
            + "const ok = await until(() => table().columns[0] !== 15);"
            + "return [ok, table().columns, canvas.tableState().entered];",
            # there is no line inside the title
            HELP
            + "await canvas.pointerDrag(at(20, 3), at(26, 3)); await wait(300);"
            + "return [table().columns[0], canvas.tableState().cells];",
            HELP + "key('Escape'); return [canvas.tableState(), canvas.selectedIds()];",
        ],
    )
    assert results[0] == {"entered": "t", "cells": [1, 0, 1, 0], "editing": None}
    assert results[1] == [1, 1, 1, 1]
    assert results[2] == [1, 0, 2, 1]
    assert results[3] == [0, 0, 1, 1]
    assert results[4] == [[1, 1, 1, 1], [2, 0, 2, 0], [1, 1, 1, 1]]
    assert results[5] == [True, "B2"]
    ok, columns, entered = results[6]
    assert ok is True and entered == "t"
    assert columns == pytest.approx([20, 20], abs=0.15)
    assert results[7] == [columns[0], [0, 0, 0, 1]]
    assert results[8] == [{"entered": None, "cells": None, "editing": None}, ["t"]]


@pytest.mark.parametrize("label", [90], indirect=True)
def test_type_in_cells_of_a_turned_table(serve, label, run_steps):
    results = run_steps(
        serve(label),
        [
            # a first key replaces nothing in an empty cell; Enter makes a line break
            HELP
            + "await double(30, 9); key('L'); type('ot'); key('Enter'); type('7');"
            + "return [canvas.tableState().editing, await until(() => cell('B2')),"
            + "await until(() => texts('B2').join() === 'Lot\\n7'), texts('B2')];",
            # the text box covers its cell
            HELP
            + "const b = document.querySelector('.ol-cell-editor').getBoundingClientRect();"
            + "const s = canvas.stage.content.getBoundingClientRect(), p = at(25, 9);"
            + "return [b.x + b.width / 2 - s.x - p.x, b.width / canvas.labelBox().zoom,"
            + " b.height / canvas.labelBox().zoom];",
            # Tab ends the edit and goes to the next cell
            HELP + "key('Tab'); return canvas.tableState();",
            # text around a field: the field and the styles stay
            HELP
            + "await double(3, 9); "
            + "type('/h');"
            + "await until(() => texts('A2')[2] === ' kg/h');"
            + "return [texts('A2'), cell('A2').runs.map((r) => r.css.weight)];",
            # save works while the text box is open, and Escape goes back to the cell
            HELP
            + "key('Escape');"
            + "return [canvas.tableState(), document.querySelectorAll('.ol-cell-editor').length];",
            HELP + "key('Delete'); return [await until(() => !cell('A2')), !!cell('B2')];",
            HELP
            + "key('z', {ctrlKey: true}); const a = await until(() => cell('A2'));"
            + "const t = texts('A2');"
            + "key('z', {ctrlKey: true}); await until(() => texts('A2')[2] === ' kg');"
            + "return [a, t, texts('A2'), canvas.tableState()];",
            # a key replaces the text of a chosen cell
            HELP
            + "await click(3, 3); key('N'); type('ew');"
            + "await until(() => texts('A1')[0] === 'New'); key('Escape'); return texts('A1');",
            # the line break at the end stays
            HELP
            + "key('Enter'); key('Enter'); type('x'); key('Enter');"
            + "await until(() => texts('A1').join('') === 'New\\nx\\n'); key('Escape');"
            + "return texts('A1').join('');",
        ],
    )
    assert results[0] == ["B2", True, True, ["Lot\n7"]]
    offset, across, along = results.pop(1)
    assert across >= 5.9 and along == pytest.approx(20, abs=0.1)
    assert abs(offset) < 40  # it can grow with its text
    assert results[1] == {"entered": "t", "cells": [2, 0, 2, 0], "editing": None}
    assert results[2] == [["No. ", "<Part>", " kg/h"], [700, 400, 400]]
    assert results[3] == [{"entered": "t", "cells": [1, 0, 1, 0], "editing": None}, 0]
    assert results[4] == [True, True]
    found, after_one, after_two, state = results[5]
    assert found is True and after_one == ["No. ", "<Part>", " kg/h"]
    assert after_two == ["No. ", "<Part>", " kg"] and state["entered"] == "t"
    assert results[6] == ["New"]
    assert results[7] == "New\nx\n"
