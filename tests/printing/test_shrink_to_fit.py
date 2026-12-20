"""#240, ADR-0047: text that shrinks to fit its box, record by record."""

import pytest

from freepine.data.dataset import Value
from freepine.document.model import (
    CsvSource,
    LabelDocument,
    LiteralRun,
    Media,
    StyleOverride,
    TextElement,
    TextStyle,
    Variable,
    VariableRun,
)
from freepine.printing import planner
from freepine.printing.check import text_fit
from freepine.printing.planner import Choices
from freepine.printing.selection import Snapshot
from freepine.render.scene import SHRINK_STEP, build_scene, text_layout, text_spans
from freepine.text.fonts import FontLibrary
from freepine.text.layout import PT_TO_MM

SHORT = "Washer"
LONG = "Hex bolt M6 x 40 zinc plated, pack of 100"
WORD = "Supercalifragilisticexpialidocious"


@pytest.fixture(scope="module")
def fonts():
    return FontLibrary()


def label(shrink_min: float | None = 5, height: float = 5, **text) -> LabelDocument:
    """A 20 mm wide, 5 mm high box with the part name in 10 pt."""
    return LabelDocument(
        media=Media(kind="tape", width=50, height=18),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[Variable(id="name", name="Name", source="s", column="Name")],
        elements=[
            TextElement(
                id="t", name="Description", width=20, height=height, shrink_min=shrink_min,
                style=TextStyle(size=10), runs=[VariableRun(variable="name")], **text,
            )
        ],
    )  # fmt: skip


def sizes(result) -> set[float]:
    return {round(g.size, 3) for g in result.glyphs}


def laid_out(document, text, fonts):
    element = document.elements[0]
    return text_layout(element, text_spans(element, {"name": Value(text)}), fonts)


def fits(result, element) -> bool:
    return result.height <= element.height + 1e-6 and all(
        line.width <= element.width + 1e-6 for line in result.lines
    )


def test_short_text_keeps_its_size(fonts):
    assert sizes(laid_out(label(), SHORT, fonts)) == {10.0}


def test_long_text_uses_the_largest_size_that_fits(fonts):
    document = label()
    element = document.elements[0]
    result = laid_out(document, LONG, fonts)
    (size,) = sizes(result)
    assert 5 <= size < 10 and fits(result, element)
    bigger = element.model_copy(update={"style": TextStyle(size=size + SHRINK_STEP)})
    bigger = bigger.model_copy(update={"shrink_min": None})
    assert not fits(text_layout(bigger, text_spans(bigger, {"name": Value(LONG)}), fonts), bigger)


def test_text_that_cannot_fit_stays_at_the_smallest_size_and_is_listed(fonts):
    document = label(shrink_min=8)
    result = laid_out(document, LONG, fonts)
    assert sizes(result) == {8.0} and not fits(result, document.elements[0])
    (fit,) = text_fit(document, {"name": Value(LONG)}, fonts)
    assert fit.tall
    snapshot = Snapshot(document, 2, lambda r: {"name": Value([SHORT, LONG][r])})
    job = planner.plan_snapshot(document, snapshot, Choices(records=[0, 1]), fonts)
    reasons = [reason.message for plan in job.record_plans() for reason in plan.reasons]
    assert reasons == ['"Description" does not fit its box even at 8 pt: it prints past the edge.']


def test_one_word_shrinks_too(fonts):
    document = label(shrink_min=3, height=10)
    result = laid_out(document, WORD, fonts)
    assert max(sizes(result)) < 10 and fits(result, document.elements[0])
    assert text_fit(document, {"name": Value(WORD)}, fonts) == []


def test_runs_with_their_own_size_shrink_in_proportion(fonts):
    document = label()
    document.elements[0].runs = [
        LiteralRun(text="PN ", style=StyleOverride(size=20)),
        VariableRun(variable="name"),
    ]
    (big, small) = sorted(sizes(laid_out(document, LONG, fonts)), reverse=True)
    assert big == pytest.approx(2 * small, abs=1e-6) and small < 10


def test_a_smallest_size_above_the_size_changes_nothing(fonts):
    assert sizes(laid_out(label(shrink_min=12), LONG, fonts)) == {10.0}
    assert sizes(laid_out(label(shrink_min=None), LONG, fonts)) == {10.0}


def test_the_scene_shows_the_shrunk_text(fonts):
    document = label()
    node = build_scene(document, {"name": Value(LONG)}, fonts).find("t")
    assert not node.text_overflows
    assert max(g.size for g in node.text.glyphs) * PT_TO_MM < 10 * PT_TO_MM
