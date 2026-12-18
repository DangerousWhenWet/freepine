"""Issue #103, ADR-0024: missing fonts are shown, and printing with a substitute is asked."""

from pathlib import Path

import pytest
import skia
from nicegui.testing import User, user_simulation

from open_label import app
from open_label.document.model import (
    GroupElement,
    LabelDocument,
    LiteralRun,
    Media,
    StyleOverride,
    TextElement,
    TextStyle,
)
from open_label.printing.check import missing_font_problems
from open_label.render.scene import build_scene, canvas_data
from open_label.text.fonts import FontLibrary, default_library
from open_label.text.missing import missing_fonts, missing_message

EXAMPLE = Path(__file__).parent.parent.parent / "examples" / "part-label.olabel"
NOWHERE = "No Such Font 7f3a"


def text(element_id: str, family: str, run_family: str | None = None) -> TextElement:
    run = LiteralRun(
        text="Hex bolt", style=StyleOverride(family=run_family) if run_family else None
    )
    return TextElement(
        id=element_id, width=30, height=6, style=TextStyle(family=family), runs=[run]
    )


def test_generic_shipped_and_installed_families_are_not_missing():
    fonts = default_library()
    for family in ("sans-serif", "serif", "monospace", "Noto Sans", "noto sans"):
        assert fonts.substitute(family) is None


def test_an_unknown_family_gets_the_shipped_default_in_its_style():
    fonts = FontLibrary(skia.FontMgr.New_Custom_Empty())
    assert fonts.substitute(NOWHERE) == "Noto Sans"
    face = fonts.face(NOWHERE, 700, True)
    assert (face.family, face.weight, face.italic) == ("Noto Sans", 700, True)
    assert default_library().substitute(NOWHERE) == "Noto Sans"


def test_missing_families_are_found_in_runs_and_groups():
    document = LabelDocument(
        media=Media(width=50, height=20),
        elements=[
            text("a", "Noto Sans"),
            GroupElement(id="g", children=[text("b", "Noto Sans", run_family=NOWHERE)]),
        ],
    )
    fonts = default_library()
    assert missing_fonts(document, fonts) == {NOWHERE: "Noto Sans"}
    assert missing_message({NOWHERE: "Noto Sans"}) == (
        f'Font not installed: "{NOWHERE}" (Noto Sans is used).'
    )
    scene = build_scene(document, None, fonts, 180)
    assert scene.find("b").missing == [(NOWHERE, "Noto Sans")]
    assert scene.find("a").missing == []
    (problem,) = missing_font_problems(document, scene)
    assert problem.element_id == "b"
    assert (
        problem.message == f'The font "{NOWHERE}" is not installed. Noto Sans prints in its place.'
    )
    nodes = canvas_data(scene, fonts)[0]["nodes"]
    group = next(n for n in nodes if n["id"] == "g")
    assert group["children"][0]["missing"] == [NOWHERE]
    assert "missing" not in next(n for n in nodes if n["id"] == "a")


@pytest.fixture
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


@pytest.mark.usefixtures("example")
async def test_a_label_with_a_missing_font_is_marked_and_printing_asks(printing):
    printing.states = type(printing)(printers=["PT-D600"]).states
    app._current_session().document.find("description-text").style.family = NOWHERE
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see(f'Font not installed: "{NOWHERE}" (Noto Sans is used).')
        canvas = widget(user, "label-canvas")
        node = next(n for n in canvas.scene["nodes"] if n["id"] == "description-text")
        assert node["missing"] == [NOWHERE]

        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["description-text"], "scope": None}
        )
        await user.should_see(marker="prop-family-missing")
        assert widget(user, "prop-family").value == NOWHERE  # shown, not blank
        assert widget(user, "prop-family-missing").text == (
            f'"{NOWHERE}" is not installed. Noto Sans is used instead.'
        )

        user.find(marker="label-canvas").trigger("shortcut", {"action": "print"})
        await user.should_see(marker="print")
        problems = [e.text for e in user.find(marker="print-problem").elements]
        assert f'The font "{NOWHERE}" is not installed. Noto Sans prints in its place.' in problems
        assert widget(user, "print-send").text == "Print anyway"


@pytest.mark.usefixtures("example")
async def test_choosing_an_installed_font_clears_the_marks():
    app._current_session().document.find("description-text").style.family = NOWHERE
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger(
            "select", {"ids": ["description-text"], "scope": None}
        )
        await user.should_see(marker="prop-family-missing")
        widget(user, "prop-family").value = "Noto Sans"
        await user.should_not_see(marker="prop-family-missing")
        await user.should_not_see(marker="problem")
        canvas = widget(user, "label-canvas")
        node = next(n for n in canvas.scene["nodes"] if n["id"] == "description-text")
        assert "missing" not in node
