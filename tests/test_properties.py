"""Issue #47: the Properties panel edits the selection through commands."""

from pathlib import Path

import pytest
from nicegui import ui
from nicegui.testing import User, user_simulation

from freepine import app
from freepine.text.fonts import OUTLINE_EM
from freepine.text.layout import PT_TO_MM

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.fpine"


@pytest.fixture(autouse=True)
def example():
    app.set_document(EXAMPLE)
    yield
    app.set_document(None)


def document():
    return app._current_session().document


def history():
    return app._current_session().history


def widget(user: User, marker: str):
    (element,) = user.find(marker=marker).elements
    return element


def select(user: User, *ids: str) -> None:
    user.find(marker="label-canvas").trigger("select", {"ids": list(ids), "scope": None})


def canvas_node(user: User, node_id: str) -> dict:
    canvas = widget(user, "label-canvas")
    return next(n for n in canvas.scene["nodes"] if n["id"] == node_id)


async def test_label_size_when_nothing_is_selected():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        width = widget(user, "media-width")
        assert width.value == 50
        width.value = 6  # typing "60" one key at a time
        width.value = 60
        assert document().media.width == 60
        assert widget(user, "label-canvas").scene["w"] == 60
        assert history().undo_label == "Change media"
        history().undo()
        assert not history().can_undo  # both keystrokes were one step
        assert document().media.width == 50
        assert width.value == 50  # the field follows the document


async def test_media_fields_follow_the_kind():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        assert widget(user, "media-kind").value == "tape"  # the example is 12 mm tape
        assert widget(user, "media-width").label == "Length"
        assert widget(user, "media-height").label == "Tape width"
        await user.should_not_see(marker="media-columns")

        widget(user, "media-kind").value = "sheet"
        media = document().media
        assert (media.kind, media.page.width, media.rows) == ("sheet", 215.9, 23)
        assert widget(user, "media-width").label == "Width"
        assert widget(user, "media-page-width").value == 215.9
        widget(user, "media-columns").value = 3
        widget(user, "media-pitch_x").value = 55
        assert (document().media.columns, document().media.pitch_x) == (3, 55)

        history().undo()
        history().undo()
        history().undo()
        assert document().media.kind == "tape"
        await user.should_not_see(marker="media-page-width")


async def test_corner_radius_reaches_the_canvas_and_bad_values_are_refused():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        radius = widget(user, "media-corner_radius")
        radius.value = 2
        assert widget(user, "label-canvas").scene["r"] == 2
        radius.value = 7  # more than half of the 12 mm tape
        assert document().media.corner_radius == 2
        assert "half the label size" in radius.error


async def test_position_follows_canvas_and_undo():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        await user.should_see("Text")
        x = widget(user, "prop-x")
        assert (x.value, widget(user, "prop-width").value) == (2, 38)

        x.value = 10
        assert document().find("part-number-text").x == 10
        assert canvas_node(user, "part-number-text")["x"] == 10
        assert widget(user, "prop-x") is x  # not built again: the field keeps its focus

        user.find(marker="label-canvas").trigger(
            "edit", {"changes": [{"id": "part-number-text", "x": 4, "y": 1, "rotation": 0}]}
        )
        assert x.value == 4
        history().undo()
        history().undo()
        assert x.value == 2


async def test_separate_focus_sessions_are_separate_steps():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-qr")
        y = widget(user, "prop-y")
        y.value = 2
        y.value = 3
        user.find(marker="prop-y").trigger("blur")
        y.value = 4
        history().undo()
        assert document().find("part-number-qr").y == 3
        history().undo()
        assert document().find("part-number-qr").y == 1.65


async def test_invalid_value_marks_the_field():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        width = widget(user, "prop-width")
        width.value = 0
        assert document().find("part-number-text").width == 38
        assert not history().can_undo
        assert "greater than 0" in width.error
        assert width.props["error"] is True
        width.value = 20
        assert width.error is None


async def test_text_runs():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        text = widget(user, "run-0-value")
        assert text.value == "Part Number: "
        assert widget(user, "run-1-value").value == "part-number"

        text.value = "PN: "
        runs = document().find("part-number-text").runs
        assert runs[0].text == "PN: " and runs[0].style.weight == 700

        user.find(marker="run-0-bold").click()  # bold off: the run inherits again
        assert document().find("part-number-text").runs[0].style is None
        user.find(marker="run-1-italic").click()
        assert document().find("part-number-text").runs[1].style.italic is True

        widget(user, "run-1-value").value = "description"
        assert document().find("part-number-text").runs[1].variable == "description"
        glyphs = canvas_node(user, "part-number-text")["glyphs"]
        assert len(glyphs) == len("PN:Hexbolt M6x20".replace(" ", ""))

        user.find(marker="add-text-run").click()
        await user.should_see(marker="run-2-value")
        widget(user, "run-2-value").value = " (bolt)"
        assert document().find("part-number-text").runs[2].text == " (bolt)"
        user.find(marker="run-0-remove").click()
        await user.should_not_see(marker="run-2-value")
        assert [r.type for r in document().find("part-number-text").runs] == [
            "variable",
            "literal",
        ]


async def test_text_style_and_alignment():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "description-text")
        widget(user, "prop-font-size").value = 12
        widget(user, "prop-bold").value = True
        widget(user, "prop-align").value = "right"
        widget(user, "prop-wrap").value = False
        widget(user, "prop-color").value = "#FF0000"
        element = document().find("description-text")
        assert (element.style.size, element.style.weight, element.style.color) == (
            12,
            700,
            "#ff0000",
        )
        assert (element.align, element.wrap) == ("right", False)
        assert {g[4] for g in canvas_node(user, "description-text")["glyphs"]} == {"#ff0000"}


async def test_barcode_options():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-qr")
        await user.should_see("QR Code")
        await user.should_see("Size 8.70 x 8.70 mm, with quiet zone")
        assert widget(user, "part-0-value").value == "part-number"
        widget(user, "prop-error_correction").value = "H"
        assert document().find("part-number-qr").error_correction == "H"
        widget(user, "prop-quiet_zone").value = 2
        await user.should_see("Size 7.50 x 7.50 mm")  # (21 + 2 * 2) * 0.3 mm

        widget(user, "prop-symbology").value = "datamatrix"
        await user.should_see("Data Matrix")
        await user.should_see(marker="prop-allow_rectangle")
        await user.should_not_see(marker="prop-error_correction")
        widget(user, "prop-quiet_zone").value = 1
        assert document().find("part-number-qr").quiet_zone == 1


async def test_multiple_and_group_selection():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text", "part-number-qr")
        await user.should_see("2 elements selected.")
        select(user)
        await user.should_see("Select an element to edit it.")


async def test_rename():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-qr")
        name = widget(user, "prop-name")
        assert isinstance(name, ui.input)
        name.value = "  Part QR "
        assert document().find("part-number-qr").name == "Part QR"
        name.value = None  # cleared
        assert document().find("part-number-qr").name is None


async def test_contextual_controls_share_history_with_properties():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        widget(user, "quick-size").value = 17
        assert widget(user, "prop-font-size").value == 17
        widget(user, "prop-bold").value = True
        assert widget(user, "quick-bold").value
        user.find(marker="undo").click()
        assert not widget(user, "quick-bold").value
        select(user, "part-number-qr")
        await user.should_not_see(marker="quick-bold")
        widget(user, "quick-module").value = 0.6
        assert widget(user, "prop-module_size").value == 0.6
        widget(user, "quick-code").value = "datamatrix"
        assert widget(user, "prop-symbology").value == "datamatrix"
        await user.should_not_see(marker="quick-level")
        user.find(marker="undo").click()
        assert widget(user, "quick-code").value == "qr"
        select(user, "part-number-text", "part-number-qr")
        await user.should_not_see(marker="quick-code")
        await user.should_see("2 selected")


async def test_box_overflow_follows_layout_and_undo():
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        await user.should_not_see(marker="text-overflow")
        widget(user, "prop-height").value = 1
        await user.should_see(marker="text-overflow")
        await user.should_see("Text overflow")
        user.find(marker="warnings").click()
        await user.should_see("ID part-number-text")
        assert widget(user, "overflow-problem").text == "Part Number: PN-0001"
        history().undo()
        await user.should_not_see(marker="text-overflow")
        widget(user, "prop-wrap").value = False
        widget(user, "prop-width").value = 5
        await user.should_see(marker="text-overflow")
        widget(user, "prop-width").value = 50
        await user.should_not_see(marker="text-overflow")


async def test_wrapped_text_warns_without_resizing():
    app.set_document(None)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-text").click()
        widget(user, "run-0-value").value = "M3 x 8 socket head cap screws - stainless steel"
        await user.should_see(marker="text-overflow")
        element = document().elements[0]
        assert (element.width, element.height) == (30, 6)
        await user.should_see(marker="warnings")
        user.find(marker="warnings").click()
        excerpt = widget(user, "overflow-problem").text
        assert excerpt.startswith("M3 x 8 socket") and excerpt.endswith("...")
        widget(user, "run-0-value").value = "M3"
        await user.should_not_see(marker="text-overflow")


async def test_shrink_to_fit_in_the_inspector():
    """#240, ADR-0047."""
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        select(user, "part-number-text")
        await user.should_not_see(marker="prop-shrink-min")
        widget(user, "prop-height").value = 1
        await user.should_see("Text extends beyond this box. Enlarge it or reduce the font size.")
        size = document().find("part-number-text").style.size
        widget(user, "prop-shrink").value = True
        await user.should_see(marker="prop-shrink-min")
        element = document().find("part-number-text")
        assert element.shrink_min == round(min(6.0, size / 2), 1)
        widget(user, "prop-shrink-min").value = 0.5
        assert document().find("part-number-text").shrink_min == 0.5
        await user.should_not_see(marker="text-overflow")
        scales = [g[3] for g in canvas_node(user, "part-number-text")["glyphs"]]  # mm per unit
        assert max(scales) * OUTLINE_EM / PT_TO_MM < size
        widget(user, "prop-shrink-min").value = size
        await user.should_see(f"Text extends beyond this box even at {size:g} pt.")
        widget(user, "prop-shrink").value = False
        assert document().find("part-number-text").shrink_min is None
        await user.should_not_see(marker="prop-shrink-min")
        history().undo()
        assert document().find("part-number-text").shrink_min == size
