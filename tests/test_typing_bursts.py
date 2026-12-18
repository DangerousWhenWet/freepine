"""Issue #66: text typed in the panel makes one undo step per typing burst (ADR-0018)."""

from pathlib import Path

import pytest
from nicegui.testing import user_simulation

from open_label import app, properties
from open_label.properties import TypingBurst

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


def feed(burst: TypingBurst, values: list[str], times: list[float] | None = None, field=1):
    """The merge decision for each change from values[i] to values[i + 1]."""
    times = times or [i * 0.2 for i in range(len(values))]
    return [
        burst.continues(field, old, new, now)
        for old, new, now in zip(values, values[1:], times[1:], strict=False)
    ]


def test_typing_continues():
    assert feed(TypingBurst(), ["", "H", "He", "Hel", "Hell"]) == [False, True, True, True]


def test_a_pause_ends_the_burst():
    assert feed(TypingBurst(), ["", "a", "ab", "abc"], [0, 0.2, 1.5, 1.7]) == [False, False, True]


def test_switching_between_typing_and_deleting():
    # type "abc", Backspace twice, type "x"
    values = ["", "a", "ab", "abc", "ab", "a", "ax"]
    assert feed(TypingBurst(), values) == [False, True, True, False, True, False]


def test_forward_delete_continues():
    burst = TypingBurst()
    burst.continues(1, "abcd", "abcdx", 0)  # caret now after "abcd"... then it moved
    # Delete at position 1, twice: "abcd" -> "acd" -> "ad"
    assert burst.continues(1, "abcd", "acd", 0.1) is False
    assert burst.continues(1, "acd", "ad", 0.2) is True


def test_a_caret_move_ends_the_burst():
    # type "ab" at the end, then type "X" at the start
    assert feed(TypingBurst(), ["", "a", "ab", "Xab", "XYab"]) == [False, True, False, True]


def test_replacing_a_selection_is_its_own_step():
    assert feed(TypingBurst(), ["abc", "abd", "abdx", "zzz"]) == [False, False, False]


def test_another_field_or_leaving_ends_the_burst():
    burst = TypingBurst()
    burst.continues(1, "", "a", 0)
    assert burst.continues(2, "a", "ab", 0.1) is False
    burst.end()
    assert burst.continues(2, "ab", "abc", 0.2) is False


@pytest.fixture
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


async def test_panel_typing_and_caret_moves(example, monkeypatch):
    clock = iter([0.0, 0.2, 0.4, 0.6, 2.0, 2.2])
    monkeypatch.setattr(properties, "_now", lambda: next(clock))
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["part-number-text"], "scope": None}
        )
        (field,) = user.find(marker="run-0-value").elements
        for value in ("Part Number: x", "Part Number: xy", "Part Number: x", "Part Number: "):
            field.value = value  # type x, y; Backspace twice
        field.value = "Part Number: z"  # after a pause
        field.value = "Part Number: zz"
        history = app._current_session().history
        texts = []
        while history.can_undo:
            history.undo()
            texts.append(app._current_session().document.find("part-number-text").runs[0].text)
        # three steps: the "z" burst, the deletions, the "xy" burst
        assert texts == ["Part Number: ", "Part Number: xy", "Part Number: "]
