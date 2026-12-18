"""Issue #67: add, edit and resize shapes and lines in the editor."""

from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.document.model import (
    GroupElement,
    LabelDocument,
    LabelSize,
    LineElement,
    ShapeElement,
)
from open_label.editing import arrange, elements
from open_label.editing.commands import History
from open_label.render.scene import build_scene
from open_label.text.fonts import default_library

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def session():
    return app._current_session()


def select(user: User, *ids: str) -> None:
    user.find(marker="label-canvas").trigger("select", {"ids": list(ids), "scope": None})


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


async def add(user: User, kind: str):
    before = {e.id for e in session().document.elements}
    user.find(marker=f"add-{kind}").click()
    (new,) = [e for e in session().document.elements if e.id not in before]
    return new


@pytest.mark.parametrize(
    ("kind", "shape"),
    [
        ("rectangle", "rectangle"),
        ("rounded", "rectangle"),
        ("ellipse", "ellipse"),
        ("polygon", "polygon"),
    ],
)
async def test_add_shapes(kind, shape):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        element = await add(user, kind)
        assert isinstance(element, ShapeElement) and element.shape == shape
        assert (element.corner_radius > 0) == (kind == "rounded")
        assert session().history.undo_label == "Add shape"
        await user.should_see(shape.capitalize())  # the panel shows the new selection
        label = session().document.label
        assert element.x >= 0 and element.x + element.width <= label.width
        assert element.y >= 0 and element.y + element.height <= label.height


async def test_add_line_and_arrow():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        line = await add(user, "line")
        arrow = await add(user, "arrow")
        assert isinstance(line, LineElement) and not line.end_arrow
        assert arrow.end_arrow and not arrow.start_arrow
        assert session().history.undo_label == "Add line"


async def test_shape_fields_change_fill_and_outline():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        shape = await add(user, "polygon")
        widget(user, "prop-sides").value = 8
        assert shape.sides == 8
        await user.should_not_see(marker="prop-hatch-spacing")
        widget(user, "prop-fill-kind").value = "hatch"
        assert shape.fill.kind == "hatch"
        widget(user, "prop-hatch-pattern").value = "dots"
        widget(user, "prop-hatch-spacing").value = 1.5
        assert (shape.fill.hatch.pattern, shape.fill.hatch.spacing) == ("dots", 1.5)
        await user.should_not_see(marker="prop-hatch-angle")  # dots have no angle
        widget(user, "prop-fill-opacity").value = 40
        assert shape.fill.opacity == 0.4
        widget(user, "prop-stroke-width").value = 0.8
        widget(user, "prop-stroke-pattern").value = "dashed"
        assert (shape.stroke.width, shape.stroke.pattern) == (0.8, "dashed")
        widget(user, "prop-stroke-color").value = "#1565C0"
        assert shape.stroke.color == "#1565c0"
        session().history.undo()
        assert shape.stroke.color == "#000000"


async def test_line_end_points_in_the_panel():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        line = await add(user, "line")
        start = (line.x, line.y)
        await user.should_not_see(marker="prop-rotation")
        widget(user, "prop-end-x").value = 30
        widget(user, "prop-end-y").value = 2
        assert (line.x, line.y) == start  # the start stays
        assert (line.x + line.dx, line.y + line.dy) == pytest.approx((30, 2))
        widget(user, "prop-start-y").value = 9
        assert (line.x + line.dx, line.y + line.dy) == pytest.approx((30, 2))  # the end stays
        widget(user, "prop-start_arrow").value = True
        assert line.start_arrow


async def test_canvas_resizes_shapes_and_moves_line_ends():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        shape = await add(user, "ellipse")
        line = await add(user, "line")
        canvas = user.find(marker="label-canvas")
        canvas.trigger(
            "edit",
            {
                "changes": [
                    {
                        "id": shape.id,
                        "x": shape.x,
                        "y": shape.y,
                        "rotation": 0,
                        "width": 5,
                        "height": 5,
                    },
                ]
            },
        )
        assert (shape.width, shape.height) == (5, 5)
        assert session().history.undo_label == "Resize"
        canvas.trigger("edit", {"changes": [{"id": line.id, "x": 1, "y": 2, "dx": 3, "dy": 4}]})
        assert (line.x, line.y, line.dx, line.dy) == (1, 2, 3, 4)


def test_group_resize_scales_shapes_and_lines():
    shape = ShapeElement(id="s", shape="rectangle", x=0, y=0, width=4, height=2)
    line = LineElement(id="l", x=4, y=2, dx=6, dy=2)
    document = LabelDocument(
        label=LabelSize(width=50, height=30),
        elements=[GroupElement(id="g", children=[shape, line])],
    )
    history = History(document)
    from open_label.editing.commands import Compound

    history.execute(Compound(elements.resize_group(document, "g", 2, 3), "Resize"))
    assert (shape.width, shape.height) == (8, 6)
    assert (line.x, line.y, line.dx, line.dy) == (8, 6, 12, 6)


def test_a_line_box_is_its_end_points():
    line = LineElement(id="l", x=10, y=10, dx=5, dy=-4, rotation=90)
    document = LabelDocument(label=LabelSize(width=50, height=30), elements=[line])
    node = build_scene(document, None, default_library()).find("l")
    box = arrange.box(node)
    # rotated 90°: (5, -4) becomes (4, 5)
    assert (box.left, box.top, box.right, box.bottom) == pytest.approx((10, 10, 14, 15))
