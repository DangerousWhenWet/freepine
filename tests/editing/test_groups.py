"""Issue #49: group and ungroup keep what the label shows; group resize (ADR-0013)."""

import numpy as np
import pytest

from open_label.document import to_json
from open_label.document.model import (
    BarcodeElement,
    GroupElement,
    LabelDocument,
    LabelSize,
    LiteralPart,
    LiteralRun,
    TextElement,
)
from open_label.editing import elements
from open_label.editing.commands import EditError, History, SetProperties
from open_label.render.scene import build_scene, provisional_values
from open_label.render.skia_output import to_png
from open_label.text.fonts import default_library


def text(id: str, x: float, y: float, rotation: float = 0) -> TextElement:
    return TextElement(
        id=id, x=x, y=y, rotation=rotation, width=14, height=5, runs=[LiteralRun(text=id)]
    )


@pytest.fixture
def document():
    return LabelDocument(
        label=LabelSize(width=60, height=30),
        elements=[
            text("a", 3, 4),
            BarcodeElement(id="q", symbology="qr", x=40, y=4, data=[LiteralPart(text="x")]),
            text("b", 10, 18, rotation=15),
            text("c", 30, 20),
        ],
    )


@pytest.fixture
def render(png_gray):
    fonts = default_library()

    def run(document: LabelDocument) -> np.ndarray:
        scene = build_scene(document, provisional_values(document), fonts)
        return png_gray(to_png(scene, fonts, dpi=300))

    return run


def ids(items):
    return [e.id for e in items]


def test_group_keeps_the_picture_and_order(document, render):
    before, json_before = render(document), to_json(document)
    history = History(document)
    command, (group_id,) = elements.group(document, ["q", "b"])
    history.execute(command)
    assert ids(document.elements) == ["a", group_id, "c"]
    group = document.find(group_id)
    assert ids(group.children) == ["q", "b"]
    assert (group.x, group.y) == (10, 4)
    assert np.array_equal(render(document), before)
    history.undo()
    assert to_json(document) == json_before


def test_ungroup_a_rotated_group_keeps_the_picture(document, render):
    history = History(document)
    command, (group_id,) = elements.group(document, ["a", "b"])
    history.execute(command)
    history.execute(SetProperties.build(document, group_id, "Rotate", rotation=30))
    before = render(document)
    json_before = to_json(document)
    command, new = elements.ungroup(document, [group_id])
    history.execute(command)
    # The group sat where "b" was, the upper of its elements: above "q".
    assert ids(document.elements) == ["q", "a", "b", "c"]
    assert new == ["a", "b"]
    assert document.find("b").rotation == pytest.approx(45)
    difference = np.abs(render(document).astype(int) - before.astype(int))
    assert (difference > 64).mean() < 0.001  # only edge pixels may round differently
    history.undo()
    assert to_json(document) == json_before


def test_group_needs_two_elements_of_one_parent(document):
    with pytest.raises(EditError, match="two or more"):
        elements.group(document, ["a"])
    command, _ = elements.group(document, ["a", "b"])
    History(document).execute(command)
    with pytest.raises(EditError, match="different groups"):
        elements.group(document, ["a", "c"])
    with pytest.raises(EditError, match="Select a group"):
        elements.ungroup(document, ["c"])


def test_resize_group_resizes_children(document):
    command, (group_id,) = elements.group(document, ["a", "q", "c"])
    history = History(document)
    history.execute(command)
    commands = elements.resize_group(document, group_id, 2, 0.5)
    for c in commands:
        history.execute(c)
    group = document.find(group_id)
    a, q, c = group.children
    assert (a.x, a.y, a.width, a.height) == (0, 0, 28, 2.5)
    assert (q.x, q.y, q.module_size) == (74, 0, 0.5)  # barcodes keep their modules
    assert (c.x, c.y, c.width) == (54, 8, 28)
    assert a.style.size == 10  # text keeps its font size
    assert group.children and not hasattr(group, "scale")


def test_resize_keeps_a_rotated_child_unsheared():
    document = LabelDocument(
        label=LabelSize(width=60, height=30),
        elements=[GroupElement(id="g", children=[text("r", 0, 0, rotation=90)])],
    )
    (command,) = elements.resize_group(document, "g", 2, 1)
    History(document).execute(command)
    child = document.find("r")
    # A child turned by 90 degrees: its width runs along the group's y axis.
    assert (child.width, child.height, child.rotation) == (14, 10, 90)


def test_resize_refuses_mirroring(document):
    command, (group_id,) = elements.group(document, ["a", "c"])
    History(document).execute(command)
    with pytest.raises(EditError):
        elements.resize_group(document, group_id, -1, 1)
