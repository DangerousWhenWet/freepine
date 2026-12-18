"""Issue #85: the calibration label and the values computed from its readings."""

import pytest
from test_cups_printing import FONTS, PRINTER

from open_label.document.model import Media
from open_label.printing.calibration import (
    STEP,
    Readings,
    calibration_label,
    compute,
    disagreements,
)
from open_label.printing.profiles import Profile
from open_label.render.scene import build_scene

TAPE = Media(kind="tape", width=50, height=24)


def builtin_like(**values) -> Profile:
    profile = Profile(PRINTER, "tape 24 mm", **values)
    for name in values:
        profile.sources[name] = "built-in"
    return profile


def readings(start=None, gap=None) -> Readings:
    sides = ("left", "top", "right", "bottom")
    return Readings(
        start={s: (start or {}).get(s) for s in sides}, gap={s: (gap or {}).get(s) for s in sides}
    )


def test_the_label_on_tape_is_100_mm_long_with_scales_on_every_edge():
    profile = builtin_like(margin_top=3.7, margin_bottom=3.3, offset_y=-3.7)
    label = calibration_label(TAPE, profile, "test")
    media = label.document.media
    assert (media.kind, media.width, media.height) == ("tape", 100, 24)
    scene = build_scene(label.document, None, FONTS, 180)
    for element in label.document.elements:
        node = scene.find(element.id)
        assert node.x >= 0 and node.x + node.width <= 100 + 1e-9
        assert node.y >= 0 and node.y + node.height <= 24 + 1e-9
    blocks = [e for e in label.document.elements if e.type == "shape"]
    # the top scale: block k starts k x STEP from the edge, up to 6 mm (a quarter of 24)
    tops = sorted({round(e.y, 4) for e in blocks if e.height == 1.2 and e.y < 7})
    assert tops[:3] == [0, STEP, 2 * STEP] and tops[-1] == 6
    lefts = sorted({round(e.x, 4) for e in blocks if e.width == 1.2 and e.x < 5})
    assert lefts[:2] == [0, STEP]
    numbers = {r.text for e in label.document.elements if e.type == "text" for r in e.runs}
    assert {"0", "1", "2", "3", "4", "5", "6"} <= numbers


def test_the_pt_d600_readings_of_job_8():
    """#85, job PT-D600-8, printed with the built-in values (offset -3.7):
    top 4.0 at 3.85 mm, bottom 3.5 at 3.37 mm, left end 0.5 at 0.42 mm, right end 0 at 0.5."""
    old = builtin_like(margin_top=3.7, margin_bottom=3.3, offset_y=-3.7)
    across = readings(start={"top": 4.0, "bottom": 3.5}, gap={"top": 3.85, "bottom": 3.37})
    found = compute(old, across)
    assert found.offset_y == pytest.approx(-3.69)  # agrees with #83 (-3.7)
    assert (found.margin_top, found.margin_bottom) == (pytest.approx(3.99), pytest.approx(3.51))
    assert disagreements(across) == []

    ends = readings(start={"left": 0.5, "right": 0.0}, gap={"left": 0.42, "right": 0.5})
    assert disagreements(ends) == [
        "The left and right readings differ by 0.42 mm. The label is not just shifted on "
        "this axis; the x offset is their mean."
    ]
    only_readings = compute(old, readings(start={"left": 0.5, "right": 0.0}))
    assert (only_readings.offset_x, only_readings.margin_left) == (0, 0.5)


def test_readings_alone_keep_the_offset():
    old = builtin_like(margin_top=3.0, offset_y=-3.7)
    found = compute(old, readings(start={"top": 3.5, "left": 1.25}))
    assert (found.offset_y, found.margin_top, found.margin_left) == (-3.7, 3.5, 1.25)


def test_a_shift_moves_the_offset_and_the_margins():
    old = builtin_like(offset_y=-3.4)
    # printed 0.3 mm too low: block 3.5 at 3.8 from the top, block 3.5 at 3.2 from the bottom
    found = compute(
        old, readings(start={"top": 3.5, "bottom": 3.5}, gap={"top": 3.8, "bottom": 3.2})
    )
    assert found.offset_y == pytest.approx(-3.7)
    assert (found.margin_top, found.margin_bottom) == (pytest.approx(3.8), pytest.approx(3.2))


@pytest.mark.parametrize("tape", [3.5, 6, 9, 12, 18, 24, 36])
def test_every_tape_width_and_a_roll_get_a_label(tape):
    for media in (Media(kind="tape", width=50, height=tape), Media(width=62, height=29)):
        for profile in (Profile(PRINTER, "x"), builtin_like(margin_top=1, margin_bottom=1)):
            label = calibration_label(media, profile, "test")
            scene = build_scene(label.document, None, FONTS, 180)
            assert scene.find(label.document.elements[-1].id) is not None
