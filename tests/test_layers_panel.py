"""#69: the layers panel, and hiding elements while editing (ADR-0042)."""

import shutil
from pathlib import Path

import pytest
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.document.model import (
    Expression,
    GroupElement,
    LabelDocument,
    LiteralRun,
    Media,
    TextElement,
)
from freepine.editing.commands import History, MoveInTree
from freepine.layers_panel import drop_place, where_dropped
from freepine.render.scene import build_scene
from freepine.text.fonts import default_library

EXAMPLES = Path(__file__).parent.parent / "examples"


def text(id: str) -> TextElement:
    return TextElement(id=id, width=5, height=5, runs=[LiteralRun(text=id)])


def label() -> LabelDocument:
    # Back to front: a, g (b, c), d.
    return LabelDocument(
        media=Media(width=30, height=20),
        elements=[text("a"), GroupElement(id="g", children=[text("b"), text("c")]), text("d")],
    )


def order(document: LabelDocument) -> list:
    return [
        (e.id, [c.id for c in e.children]) if isinstance(e, GroupElement) else e.id
        for e in document.elements
    ]


@pytest.mark.parametrize(
    ("moved", "target", "where", "expected"),
    [
        (
            "a",
            "d",
            "above",
            [("g", ["b", "c"]), "d", "a"],
        ),  # in front of d: the last in the document
        ("a", "d", "below", [("g", ["b", "c"]), "a", "d"]),
        ("d", "a", "below", ["d", "a", ("g", ["b", "c"])]),
        ("a", "g", "into", [("g", ["b", "c", "a"]), "d"]),  # on top inside the group
        ("b", "d", "above", ["a", ("g", ["c"]), "d", "b"]),  # out of the group
        ("d", "b", "above", ["a", ("g", ["b", "d", "c"])]),  # into the group, in front of b
    ],
)
def test_a_drop_moves_the_element_in_front_of_or_behind_the_target(moved, target, where, expected):
    history = History(label())
    parent, index = drop_place(history.document, moved, target, where)
    history.execute(MoveInTree(moved, parent, index))
    expected = [(e[0], e[1]) if isinstance(e, tuple) else e for e in expected]
    assert order(history.document) == expected


def test_the_middle_of_a_group_row_drops_into_it():
    assert where_dropped(0.1, group=True) == "above"
    assert where_dropped(0.5, group=True) == "into"
    assert where_dropped(0.9, group=True) == "below"
    assert where_dropped(0.5, group=False) == "below"


def test_elements_hidden_while_editing_are_not_drawn():
    scene = build_scene(label(), None, default_library(), left_out={"g"})
    assert {n.id for n in scene.walk()} == {"a", "d"}


@pytest.fixture
def part_label(tmp_path):
    for name in ("part-label.fpine", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    app.set_document(tmp_path / "part-label.fpine")
    yield app._current_session()
    app.set_document(None)


@pytest.fixture
def views(monkeypatch) -> list:
    """The label views that the pages build."""
    built = []
    build = app.LabelView.build

    def record(self):
        built.append(self)
        build(self)

    monkeypatch.setattr(app.LabelView, "build", record)
    return built


def rows(user: User) -> list[str]:
    (panel,) = user.find(marker="layers-panel").elements
    return [
        marker.removeprefix("layer-")
        for child in panel.descendants()
        if child.props.get("role") == "treeitem"
        for marker in child._markers
    ]


async def test_the_panel_lists_selects_locks_and_reorders(part_label, views):
    session = part_label
    session.document.find("description-text").visible_when = Expression(text="1 == 1")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-layers").click()
        # the front first
        assert rows(user) == ["part-number-qr", "description-text", "part-number-text"]
        await user.should_see(marker="layer-description-text-condition")

        user.find(marker="layer-part-number-text").click()
        await user.should_see(marker="prop-locked")
        assert views[-1].selection == ["part-number-text"]

        user.find(marker="layer-part-number-text-lock").click()
        assert session.document.find("part-number-text").locked
        assert views[-1].selection == ["part-number-text"]  # still selected
        user.find(marker="layer-part-number-text-print").click()
        assert session.document.find("part-number-text").do_not_print
        session.history.undo()
        assert not session.document.find("part-number-text").do_not_print

        row = user.find(marker="layer-part-number-text")
        row.trigger("dragstart")
        user.find(marker="layer-part-number-qr").trigger("drop", 0.2)
        assert [e.id for e in session.document.elements][-1] == "part-number-text"
        assert rows(user)[0] == "part-number-text"
        assert session.history.undo_label == "Arrange"


async def test_the_eye_hides_an_element_while_editing_only(part_label, views):
    session = part_label
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="tab-layers").click()
        user.find(marker="layer-part-number-qr").click()
        user.find(marker="layer-part-number-qr-eye").click()
        editor = views[-1]
        assert editor.selection == []
        assert "part-number-qr" not in {n.id for n in editor.last_scene.walk()}
        await user.should_see("1 hidden while editing")
        assert not session.history.can_undo  # a view setting
        assert "part-number-qr" in {n.id for n in editor.scene(0).walk()}  # it still prints
        user.find(marker="show-all-elements").click()
        await user.should_not_see(marker="hidden-count")
        assert "part-number-qr" in {n.id for n in editor.last_scene.walk()}
