import pytest

from open_label.document import to_json
from open_label.document.model import (
    GroupElement,
    LabelDocument,
    Media,
    TextElement,
    TextStyle,
)
from open_label.editing.commands import (
    Compound,
    EditError,
    History,
    InsertElement,
    MoveInTree,
    RemoveElement,
    SetMedia,
    SetProperties,
)


@pytest.fixture
def document():
    return LabelDocument(
        media=Media(width=50, height=30),
        elements=[
            TextElement(id="a", width=10, height=5),
            GroupElement(
                id="g",
                x=20,
                children=[
                    TextElement(id="b", width=10, height=5),
                    TextElement(id="c", width=10, height=5, y=6),
                ],
            ),
        ],
    )


def ids(items):
    return [e.id for e in items]


def roundtrip(history: History, command) -> None:
    """Execute, undo and redo; the document matches the state after each step."""
    before = to_json(history.document)
    history.execute(command)
    after = to_json(history.document)
    history.undo()
    assert to_json(history.document) == before
    history.redo()
    assert to_json(history.document) == after


def test_set_properties(document):
    history = History(document)
    roundtrip(history, SetProperties.build(document, "b", "Move", x=3.5, y=1))
    assert (document.find("b").x, document.find("b").y) == (3.5, 1.0)
    assert history.undo_label == "Move"


def test_set_properties_validates(document):
    with pytest.raises(EditError, match="Invalid value"):
        SetProperties.build(document, "a", width=-1)
    with pytest.raises(EditError, match="Invalid value"):
        SetProperties.build(document, "a", colour="red")
    with pytest.raises(EditError, match="cannot change"):
        SetProperties.build(document, "a", id="z")
    with pytest.raises(EditError, match="no element"):
        SetProperties.build(document, "nope", x=1)


def test_nested_values_are_copied(document):
    style = TextStyle(size=20)
    history = History(document)
    history.execute(SetProperties.build(document, "a", style=style))
    style.size = 99  # the caller's object is not the document's
    assert document.find("a").style.size == 20
    history.undo()
    history.redo()
    assert document.find("a").style.size == 20


def test_insert_and_remove(document):
    history = History(document)
    roundtrip(history, InsertElement(TextElement(id="n", width=1, height=1), "g", 1))
    assert ids(document.find("g").children) == ["b", "n", "c"]
    roundtrip(history, RemoveElement("g"))
    assert ids(document.elements) == ["a"]
    history.undo()
    assert ids(document.elements) == ["a", "g"]
    assert ids(document.find("g").children) == ["b", "n", "c"]


def test_insert_on_top_by_default(document):
    History(document).execute(InsertElement(TextElement(id="n", width=1, height=1)))
    assert ids(document.elements) == ["a", "g", "n"]


def test_insert_with_an_existing_id_fails(document):
    history = History(document)
    with pytest.raises(EditError, match="same ID"):
        history.execute(InsertElement(TextElement(id="c", width=1, height=1)))
    assert not history.can_undo


def test_move_in_tree(document):
    history = History(document)
    roundtrip(history, MoveInTree("a", "g", 2))
    assert ids(document.elements) == ["g"]
    assert ids(document.find("g").children) == ["b", "c", "a"]
    roundtrip(history, MoveInTree("c", "g", 0))
    assert ids(document.find("g").children) == ["c", "b", "a"]


def test_group_cannot_go_into_itself(document):
    history = History(document)
    history.execute(InsertElement(GroupElement(id="inner"), "g"))
    for target in ("g", "inner"):
        with pytest.raises(EditError, match="inside itself"):
            history.execute(MoveInTree("g", target, 0))
    with pytest.raises(EditError, match="not a group"):
        history.execute(MoveInTree("a", "b", 0))


def test_compound_is_one_step_and_rolls_back(document):
    history = History(document)
    before = to_json(document)
    step = Compound(
        [SetProperties.build(document, "a", x=1), SetProperties.build(document, "b", x=2)],
        "Align",
    )
    roundtrip(history, step)
    history.undo()
    assert to_json(document) == before

    failing = Compound([SetProperties.build(document, "a", x=7), RemoveElement("missing")])
    with pytest.raises(EditError):
        history.execute(failing)
    assert to_json(document) == before


def test_new_command_clears_redo(document):
    history = History(document)
    history.execute(SetProperties.build(document, "a", x=1))
    history.undo()
    assert history.can_redo
    history.execute(SetProperties.build(document, "a", x=2))
    assert not history.can_redo


def test_merge_combines_nudges(document):
    history = History(document)
    for step in range(1, 4):
        history.execute(SetProperties.build(document, "a", "Nudge", x=float(step)), merge=True)
    assert len(history._undo) == 1
    history.undo()
    assert document.find("a").x == 0
    history.execute(SetProperties.build(document, "a", "Nudge", x=5.0))
    history.execute(SetProperties.build(document, "b", "Nudge", x=5.0), merge=True)
    assert len(history._undo) == 2  # another element does not merge


def test_limit_drops_the_oldest_steps(document):
    history = History(document, limit=2)
    for step in range(1, 5):
        history.execute(SetProperties.build(document, "a", x=float(step)))
    history.undo()
    history.undo()
    assert not history.can_undo
    assert document.find("a").x == 2


def test_modified_tracking(document):
    history = History(document)
    assert not history.modified
    history.execute(SetProperties.build(document, "a", x=1))
    assert history.modified
    history.mark_saved()
    assert not history.modified
    history.undo()
    assert history.modified
    history.redo()
    assert not history.modified
    history.undo()
    history.execute(SetProperties.build(document, "a", x=9))  # saved state is gone
    assert history.modified
    history.undo()
    assert history.modified


def test_no_merge_into_the_saved_step(document):
    history = History(document)
    history.execute(SetProperties.build(document, "a", "Nudge", x=1.0))
    history.mark_saved()
    history.execute(SetProperties.build(document, "a", "Nudge", x=2.0), merge=True)
    assert history.modified
    history.undo()
    assert not history.modified


def test_listeners_are_told(document):
    history = History(document)
    calls = []
    history.on_change(lambda: calls.append(1))
    history.execute(SetProperties.build(document, "a", x=1))
    history.undo()
    history.redo()
    assert len(calls) == 3


def test_session_save_marks_the_history(tmp_path):
    from open_label.session import DocumentSession

    session = DocumentSession.new(Media(width=20, height=10))
    session.history.execute(InsertElement(TextElement(id="t", width=5, height=5)))
    assert session.history.modified
    session.save(tmp_path / "x.olabel")
    assert not session.history.modified


def test_label_size_merges_and_reverts(document):
    history = History(document)
    history.execute(SetMedia.build(document, width=60, height=30))
    history.execute(SetMedia.build(document, width=62, height=30), merge=True)
    assert document.media.width == 62
    history.undo()
    assert document.media.width == 50
    assert not history.can_undo


def test_label_size_must_be_positive(document):
    with pytest.raises(EditError, match="greater than 0"):
        SetMedia.build(document, width=0, height=30)


def test_compounds_merge_part_by_part(document):
    history = History(document)

    def nudge(x):
        return Compound(
            [
                SetProperties.build(document, "a", x=x),
                SetProperties.build(document, "g", x=x + 20),
            ],
            "Nudge",
        )

    history.execute(nudge(1))
    history.execute(nudge(2), merge=True)
    assert (document.find("a").x, document.find("g").x) == (2, 22)
    history.undo()
    assert (document.find("a").x, document.find("g").x) == (0, 20)
    assert not history.can_undo
    other = Compound([SetProperties.build(document, "a", x=5)], "Nudge")
    assert nudge(3).merge(other) is None  # different parts


def test_memory_ceiling_drops_the_oldest_steps(document):
    history = History(document, max_bytes=20_000)
    for i in range(200):
        history.execute(SetProperties.build(document, "a", name="x" * 200 + str(i)))
    assert history.size <= 20_000
    kept = len(history._undo)
    assert 10 < kept < 200
    for _ in range(kept):
        history.undo()
    assert not history.can_undo
    assert document.find("a").name == "x" * 200 + str(199 - kept)  # the oldest steps are gone
    assert history.modified  # the saved state was dropped


def test_ceiling_keeps_the_newest_step_and_counts_bytes(document):
    history = History(document, max_bytes=1_000)
    history.execute(SetProperties.build(document, "a", name="y" * 5_000))
    assert history.can_undo and history.size > 5_000
    history.undo()
    assert history.size > 5_000  # redo steps count too
    history.execute(SetProperties.build(document, "a", x=1))
    assert history.size < 1_000  # the redo step was dropped by the new edit


def test_default_ceiling_is_200_mb(document):
    from open_label.editing.commands import HISTORY_BYTES

    assert History(document).max_bytes == HISTORY_BYTES == 200 * 1024 * 1024


def test_set_media_keeps_the_gap_between_labels():
    document = LabelDocument(media=Media(width=50, height=25, columns=2, pitch_x=53))
    command = SetMedia.build(document, width=48)
    assert (command.new.width, command.new.pitch_x) == (48, 51)
    command.apply(document)
    assert document.media.pitch_x == 51
    command.revert(document)
    assert (document.media.width, document.media.pitch_x) == (50, 53)


def test_media_becomes_a_sheet_on_letter_and_tape_has_one_column():
    document = LabelDocument(media=Media(width=66.7, height=25.4, columns=3, pitch_x=69.85))
    sheet = SetMedia.build(document, kind="sheet").new
    assert (sheet.page.width, sheet.page.height) == (215.9, 279.4)
    assert sheet.rows == 11  # 11 rows of 25.4 mm fill 279.4 mm exactly
    tape = SetMedia.build(document, kind="tape").new
    assert (tape.columns, tape.rows, tape.page) == (1, None, None)


def test_set_media_refuses_impossible_values_with_a_plain_message():
    document = LabelDocument(media=Media(width=50, height=30))
    with pytest.raises(EditError, match=r"^Invalid value: The corner radius is more than half"):
        SetMedia.build(document, corner_radius=20)
