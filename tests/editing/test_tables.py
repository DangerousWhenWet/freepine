"""Tables (ADR-0038): the model, changes to rows, columns and cells, lines and drawing."""

import pytest
import skia
from pydantic import ValidationError

from freepine.data.dataset import Value
from freepine.document.model import (
    GroupElement,
    LabelDocument,
    LiteralRun,
    Media,
    Stroke,
    StyleOverride,
    TableCell,
    TableColumn,
    TableElement,
    TableRow,
    TextStyle,
    Variable,
    VariableRun,
)
from freepine.document.serialize import from_json, to_json
from freepine.editing import elements, tables
from freepine.editing.commands import EditError, RemoveVariables, SetProperties, variable_uses
from freepine.printing.check import text_fit, used_variables
from freepine.render.geometry import table_lines
from freepine.render.scene import build_scene, canvas_data
from freepine.render.skia_output import to_png
from freepine.text.embedding import used_styles
from freepine.text.fonts import default_library


def cell(row, column, text="", **more):
    runs = [LiteralRun(text=text)] if text else []
    return TableCell(row=row, column=column, runs=runs, **more)


def table(rows=3, columns=3, cells=(), **more):
    return TableElement(
        id="t",
        columns=[TableColumn(width=10) for _ in range(columns)],
        rows=[TableRow(height=5) for _ in range(rows)],
        cells=list(cells),
        **more,
    )


def document(element, *variables):
    return LabelDocument(
        media=Media(kind="tape", width=40, height=20), variables=list(variables), elements=[element]
    )


def changed(element, changes):
    doc = document(element.model_copy(deep=True))
    SetProperties.build(doc, "t", **changes).apply(doc)
    return doc.elements[0]


def texts(element):
    return {tables.cell_name(*c.key): c.runs[0].text for c in element.cells if c.runs}


def spans(element):
    return {
        tables.block_text((c.row, c.column, c.last_row, c.last_column))
        for c in element.cells
        if c.merged
    }


# ---------------------------------------------------------------- the model


def test_the_size_is_the_sum_of_the_columns_and_rows():
    element = table(2, 3)
    assert (element.width, element.height) == (30, 10)
    assert element.cell_box(cell(1, 1, column_span=2)) == (10, 5, 20, 5)


@pytest.mark.parametrize(
    ("cells", "message"),
    [
        ([cell(3, 0)], "A4 is outside"),
        ([cell(0, 2, column_span=2)], "C1 is outside"),
        ([cell(0, 0, row_span=2), cell(1, 0)], "two cells use the place A2"),
    ],
)
def test_wrong_cells_are_refused(cells, message):
    with pytest.raises(ValidationError, match=message):
        table(cells=cells)


def test_save_and_load():
    doc = document(table(cells=[cell(0, 0, "Title", column_span=3, bottom=False, fill="#eeeeee")]))
    assert from_json(to_json(doc)) == doc


# ---------------------------------------------------------------- blocks


def test_read_a_block():
    element = table(cells=[cell(0, 0, row_span=2, column_span=2)])
    assert tables.read_block(element, " c3 ") == (2, 2, 2, 2)
    assert tables.read_block(element, "C3:C2") == (1, 2, 2, 2)
    assert tables.read_block(element, "B2") == (0, 0, 1, 1)  # all of a merged cell
    assert tables.read_block(element, "b2:c2") == (0, 0, 1, 2)
    for wrong in ("", "2B", "A0", "D1", "A4", "A1:Z1", "A1-B2"):
        with pytest.raises(EditError):
            tables.read_block(element, wrong)


def test_a_block_grows_over_a_chain_of_merged_cells():
    element = table(cells=[cell(0, 0, column_span=2), cell(1, 1, column_span=2), cell(2, 2)])
    assert tables.whole(element, (0, 0, 1, 0)) == (0, 0, 1, 2)


# ---------------------------------------------------------------- rows and columns


def test_insert_a_row_moves_cells_and_stretches_a_merged_one():
    element = table(cells=[cell(0, 0, "a", row_span=2), cell(1, 1, "b"), cell(2, 0, "c")])
    after = changed(element, tables.insert(element, "row", 1))
    assert len(after.rows) == 4
    assert texts(after) == {"A1": "a", "B3": "b", "A4": "c"}
    assert spans(after) == {"A1:A3"}
    first = changed(element, tables.insert(element, "column", 0))
    assert texts(first) == {"B1": "a", "C2": "b", "B3": "c"}


def test_delete_a_column():
    element = table(cells=[cell(0, 0, "title", column_span=3), cell(1, 0, "a"), cell(1, 2, "c")])
    after = changed(element, tables.delete(element, "column", 0, 0))
    assert texts(after) == {"A1": "title", "B2": "c"} and spans(after) == {"A1:B1"}
    after = changed(element, tables.delete(element, "column", 1, 2))
    assert texts(after) == {"A1": "title", "A2": "a"} and spans(after) == set()
    with pytest.raises(EditError, match="at least one column"):
        tables.delete(element, "column", 0, 2)


def test_limits():
    with pytest.raises(EditError, match="26 columns"):
        tables.insert(table(1, 26), "column", 3)
    with pytest.raises(EditError, match="100 rows"):
        tables.insert(table(100, 1), "row", 0)


def test_resize_scales_columns_and_rows():
    element = table(2, 2)
    after = changed(element, tables.resized(element, 40, 5))
    assert [c.width for c in after.columns] == [20, 20]
    assert [r.height for r in after.rows] == [2.5, 2.5]


# ---------------------------------------------------------------- cells


def test_merge_and_split():
    element = table(cells=[cell(0, 0, "a"), cell(0, 1, "b"), cell(2, 2, "z")])
    merged = changed(element, tables.merge(element, (0, 0, 1, 1)))
    assert spans(merged) == {"A1:B2"}
    assert "".join(r.text for r in merged.cells[0].runs) == "a\nb"
    parted = changed(merged, tables.split(merged, (0, 0, 0, 0)))
    assert spans(parted) == set() and texts(parted) == {"A1": "a", "C3": "z"}
    with pytest.raises(EditError, match="more than one"):
        tables.merge(element, (0, 0, 0, 0))
    with pytest.raises(EditError, match="is merged"):
        tables.split(element, (0, 0, 2, 2))


def test_only_cells_with_something_are_stored():
    element = table(cells=[cell(0, 0, "a")])
    after = changed(element, tables.set_cells(element, (1, 0, 1, 2), align="center"))
    assert [c.key for c in after.cells] == [(0, 0), (1, 0), (1, 1), (1, 2)]
    after = changed(after, tables.set_cells(after, (1, 0, 1, 2), align=None))
    assert [c.key for c in after.cells] == [(0, 0)]


def test_style_of_cells():
    element = table(style=TextStyle(size=7))
    after = changed(element, tables.style_cells(element, (0, 0, 0, 1), weight=700))
    after = changed(after, tables.style_cells(after, (0, 1, 0, 1), size=9))
    assert after.cells[1].style == StyleOverride(weight=700, size=9)
    box = after.cell_text(after.cells[0])
    assert (box.style.size, box.style.weight) == (7, 700)
    assert ("Noto Sans", 700, False) in used_styles(document(after))
    after = changed(after, tables.style_cells(after, (0, 0, 0, 1), weight=None, size=None))
    assert after.cells == []


# ---------------------------------------------------------------- fields


def test_fields_in_cells():
    part = Variable(id="p", name="Part")
    element = table(cells=[TableCell(row=1, column=1, runs=[VariableRun(variable="p")])])
    doc = document(element, part)
    assert used_variables(doc) == ["p"]
    assert [e.id for e in variable_uses(doc, {"p"})] == ["t"]
    clip = elements.copy(doc, ["t"], "one")
    other = LabelDocument(media=doc.media, variables=[Variable(id="q", name="Part")])
    elements.paste(other, clip, None, "two")[0].apply(other)
    assert other.elements[0].cells[0].runs[0].variable == "q"
    command = RemoveVariables(["p"])
    before = to_json(doc)
    command.apply(doc)
    assert doc.elements[0].cells[0].runs == []
    command.revert(doc)
    assert to_json(doc) == before


def test_a_cell_cannot_use_an_unknown_field():
    with pytest.raises(ValueError, match="unknown variable"):
        document(table(cells=[TableCell(row=0, column=0, runs=[VariableRun(variable="x")])]))


def test_text_that_does_not_fit_names_the_cell():
    element = table(
        style=TextStyle(size=7),
        cells=[cell(0, 0, "ok"), cell(1, 2, "far too much text for a cell " * 3)],
    )
    (fit,) = text_fit(document(element), {}, default_library())
    assert (fit.cell, fit.table.id, fit.element.id, fit.tall) == ("C2", "t", "t", True)
    scene = build_scene(document(element), None, default_library())
    assert scene.find("t").text_overflows


def test_a_group_scales_the_columns():
    group = GroupElement(id="g", children=[table(2, 2)])
    doc = document(group)
    for command in elements.resize_group(doc, "g", 2, 1):
        command.apply(doc)
    assert (doc.find("t").width, doc.find("t").height) == (40, 10)


# ---------------------------------------------------------------- lines


def segments(op):
    s = op.segments
    return {tuple(round(v, 3) for v in s[i : i + 4]) for i in range(0, len(s), 4)}


THIN = {"row_lines": Stroke(width=0.2), "column_lines": Stroke(width=0.4)}


def test_lines_of_a_plain_table():
    across, down, outer = table_lines(table(2, 2, **THIN))
    assert segments(across) == {(0, 5, 20, 5)} and segments(down) == {(10, 0, 10, 10)}
    assert outer.path[0] == ("M", 0.15, 0.15)  # the border lies inside the table


def test_no_line_inside_a_merged_cell():
    across, down, _ = table_lines(table(2, 2, [cell(0, 0, "Title", column_span=2)], **THIN))
    assert segments(across) == {(0, 5, 20, 5)}
    assert segments(down) == {(10, 4.9, 10, 10)}  # it reaches the far side of the row line


def test_a_cell_can_turn_off_its_lines():
    across, _, outer = table_lines(table(2, 2, [cell(0, 0, "a", bottom=False, left=False)], **THIN))
    assert segments(across) == {(9.8, 5, 20, 5)}
    assert (0.15, 5, 0.15, 10) in segments(outer) and (0.15, 0, 0.15, 10) not in segments(outer)
    across, *_ = table_lines(table(2, 2, [cell(1, 0, "a", top=False)], **THIN))
    assert segments(across) == {(9.8, 5, 20, 5)}  # the cell below decides too


def test_dots_stay_inside_the_table():
    across, *_ = table_lines(table(2, 2, row_lines=Stroke(width=0.4, pattern="dotted")))
    assert segments(across) == {(0.2, 5, 19.8, 5)}


def test_lines_can_be_off():
    none = Stroke(width=0)
    assert table_lines(table(outer=none, row_lines=none, column_lines=none)) == []


# ---------------------------------------------------------------- drawing


def pixels(element, dpi=254, **options):
    data = to_png(build_scene(document(element), None, default_library()), default_library(), dpi)
    return skia.Image.MakeFromEncoded(data).toarray()[..., :3]


def test_text_is_cut_off_at_the_cell():
    none = Stroke(width=0)
    lines = {"outer": none, "row_lines": none, "column_lines": none, "padding": 0}
    long = table(2, 2, [cell(0, 0, "W" * 40)], **lines)
    image = pixels(long)
    assert (image[:50, :100] < 128).any()
    assert (image[50:] == 255).all() and (image[:, 100:] == 255).all()


def test_fill_text_and_lines_are_drawn_in_order():
    element = table(1, 1, [cell(0, 0, "x", fill="#ffff00")], outer=Stroke(width=1))
    image = pixels(element)
    assert tuple(image[25, 85]) == (0, 255, 255)  # BGR yellow
    assert (image[25, 4] < 30).all()  # the border is over the fill


def test_canvas_data():
    element = table(1, 2, [cell(0, 1, "hi", fill="#ffff00")])
    data, outlines = canvas_data(
        build_scene(document(element), {"p": Value("")}, default_library()), default_library()
    )
    (node,) = data["nodes"]
    assert (node["type"], node["w"], node["h"]) == ("table", 20, 5)
    (one,) = node["cells"]
    assert (one["x"], len(one["ops"]), len(one["glyphs"])) == (10, 1, 2)
    assert len(node["ops"]) == 2 and outlines
