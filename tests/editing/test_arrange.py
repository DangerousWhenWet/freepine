import pytest

from open_label.document.model import (
    BarcodeElement,
    GroupElement,
    LabelDocument,
    LabelSize,
    LiteralPart,
    TextElement,
)
from open_label.editing import arrange
from open_label.editing.commands import EditError, History
from open_label.render.scene import build_scene, provisional_values
from open_label.text.fonts import default_library


@pytest.fixture(scope="module")
def fonts():
    return default_library()


@pytest.fixture
def document():
    return LabelDocument(
        label=LabelSize(width=100, height=40),
        elements=[
            TextElement(id="a", x=5, y=2, width=10, height=4),
            TextElement(id="b", x=30, y=10, width=20, height=6),
            BarcodeElement(
                id="q", symbology="qr", x=60, y=5, module_size=0.5, data=[LiteralPart(text="x")]
            ),
            TextElement(id="r", x=80, y=20, width=10, height=4, rotation=90),
        ],
    )


def boxes(document, fonts, *ids):
    scene = build_scene(document, provisional_values(document), fonts)
    return {i: arrange.box(scene.find(i)) for i in ids}


def run(document, fonts, make):
    scene = build_scene(document, provisional_values(document), fonts)
    History(document).execute(make(scene))


def test_box_of_rotated_and_grouped_nodes(document, fonts):
    b = boxes(document, fonts, "r", "q")
    assert (b["r"].left, b["r"].top, b["r"].right, b["r"].bottom) == pytest.approx((76, 20, 80, 30))
    assert b["q"].right - b["q"].left == pytest.approx((21 + 8) * 0.5)
    group = GroupElement(id="g", x=10, y=10, rotation=90, children=[document.elements[0]])
    document.elements = [group]
    g = boxes(document, fonts, "g")["g"]
    # child box (5, 2)-(15, 6), turned 90 degrees about the group origin (10, 10)
    assert (g.left, g.top, g.right, g.bottom) == pytest.approx((4, 15, 8, 25))


QR = (21 + 8) * 0.5  # the QR code's width with its quiet zone


@pytest.mark.parametrize(
    ("how", "axis", "expected"),
    [
        ("left", "x", {"a": 5, "b": 5, "q": 5}),
        ("right", "x", {"a": 60 + QR - 10, "b": 60 + QR - 20, "q": 60}),
        ("top", "y", {"a": 2, "b": 2, "q": 2}),
    ],
)
def test_align_to_the_selection(document, fonts, how, axis, expected):
    run(document, fonts, lambda scene: arrange.align(document, scene, ["a", "b", "q"], how))
    for element_id, value in expected.items():
        assert getattr(document.find(element_id), axis) == pytest.approx(value)


def test_align_a_rotated_element_by_its_visible_box(document, fonts):
    run(document, fonts, lambda scene: arrange.align(document, scene, ["a", "r"], "left"))
    # "r" is turned 90 degrees about its origin, so its box starts 4 mm left of x.
    assert boxes(document, fonts, "r")["r"].left == pytest.approx(5)


def test_one_element_aligns_to_the_label(document, fonts):
    run(document, fonts, lambda scene: arrange.align(document, scene, ["b"], "center"))
    assert document.find("b").x == pytest.approx(40)
    run(document, fonts, lambda scene: arrange.align(document, scene, ["b"], "bottom"))
    assert document.find("b").y == pytest.approx(34)


def test_distribute_gives_equal_gaps(document, fonts):
    run(
        document,
        fonts,
        lambda scene: arrange.distribute(document, scene, ["a", "b", "q"], "horizontal"),
    )
    b = boxes(document, fonts, "a", "b", "q")
    assert b["a"].left == 5 and b["q"].right == pytest.approx(60 + QR)
    assert b["b"].left - b["a"].right == pytest.approx(b["q"].left - b["b"].right)


def test_errors(document, fonts):
    scene = build_scene(document, provisional_values(document), fonts)
    with pytest.raises(EditError, match="three or more"):
        arrange.distribute(document, scene, ["a", "b"], "vertical")
    document.find("b").x = 5
    scene = build_scene(document, provisional_values(document), fonts)
    with pytest.raises(EditError, match="already"):
        arrange.align(document, scene, ["a", "b"], "left")


@pytest.fixture
def stack():
    return LabelDocument(
        label=LabelSize(width=50, height=30),
        elements=[TextElement(id=i, width=5, height=5) for i in "abcde"],
    )


@pytest.mark.parametrize(
    ("ids", "how", "expected"),
    [
        (["b", "d"], "front", "acebd"),
        (["b", "d"], "back", "bdace"),
        (["b", "d"], "forward", "acbed"),
        (["b", "d"], "backward", "badce"),
        (["d", "e"], "forward", "abcde"),
        (["a"], "forward", "bacde"),
    ],
)
def test_restack(stack, ids, how, expected):
    from open_label.document import to_json

    before = to_json(stack)
    history = History(stack)
    if expected == "abcde":
        with pytest.raises(EditError, match="already"):
            arrange.restack(stack, ids, how)
        return
    history.execute(arrange.restack(stack, ids, how))
    assert "".join(e.id for e in stack.elements) == expected
    history.undo()
    assert to_json(stack) == before


def test_restack_inside_a_group(stack):
    stack.elements = [GroupElement(id="g", children=stack.elements)]
    History(stack).execute(arrange.restack(stack, ["a"], "front"))
    assert "".join(e.id for e in stack.find("g").children) == "bcdea"
