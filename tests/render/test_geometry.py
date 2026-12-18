"""Issue #67: shape and line geometry (ADR-0019)."""

import math

import pytest

from open_label.document.model import Fill, Hatch, Stroke
from open_label.render.geometry import (
    GeometryError,
    ellipse_path,
    hatch_op,
    inset_polygon,
    line_ops,
    path_length,
    polygon_points,
    rectangle_path,
    shape_ops,
)


def points(path):
    return [(c[-2], c[-1]) for c in path if c[0] != "Z"]


def bounds(path):
    xs, ys = zip(*points(path), strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def stroke_op(ops):
    (op,) = [op for op in ops if op.stroke]
    return op


def test_rectangle_stroke_lies_inside_the_box():
    op = stroke_op(shape_ops("rectangle", 10, 6, Fill(), Stroke(width=1)))
    assert op.width == 1
    left, top, right, bottom = bounds(op.path)
    # the centre line is half a stroke inside, so the outer edge is the box
    assert (left - op.width / 2, top - op.width / 2) == (0, 0)
    assert (right + op.width / 2, bottom + op.width / 2) == (10, 6)


def test_rounded_corners_shrink_with_the_inset():
    op = stroke_op(shape_ops("rectangle", 10, 6, Fill(), Stroke(width=1), corner_radius=2))
    assert op.path[0] == ("M", 0.5 + 1.5, 0.5)  # radius 2 at the outer edge, 1.5 on the centre line


def test_fill_uses_the_stroke_centre_line_or_the_box():
    with_stroke = shape_ops("ellipse", 8, 4, Fill(kind="solid"), Stroke(width=1))
    assert with_stroke[0].fill and with_stroke[0].path == with_stroke[1].path
    (fill,) = shape_ops("ellipse", 8, 4, Fill(kind="solid"), Stroke(width=0))
    assert bounds(fill.path) == (0, 0, 8, 4)


def test_wide_strokes_stop_at_the_centre():
    op = stroke_op(shape_ops("rectangle", 4, 6, Fill(), Stroke(width=10)))
    assert op.width == 2  # half of the smaller side


def test_ellipse_path_touches_the_box():
    assert bounds(ellipse_path(5, 3, 5, 3)) == (0, 0, 10, 6)
    assert path_length(ellipse_path(0, 0, 5, 5)) == pytest.approx(2 * math.pi * 5, rel=1e-3)


@pytest.mark.parametrize("sides", range(3, 13))
def test_polygon_fills_its_box(sides):
    xs, ys = zip(*polygon_points(sides, 12, 7), strict=True)
    assert (min(xs), min(ys)) == pytest.approx((0, 0))
    assert (max(xs), max(ys)) == pytest.approx((12, 7))
    assert ys.index(min(ys)) == 0  # a vertex at the top


def test_polygon_inset_moves_every_edge_by_the_distance():
    outer = polygon_points(5, 10, 9)
    inner = inset_polygon(outer, 0.4)
    for i in range(5):
        (ax, ay), (bx, by) = outer[i], outer[(i + 1) % 5]
        length = math.hypot(bx - ax, by - ay)
        for px, py in (inner[i], inner[(i + 1) % 5]):
            distance = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length
            assert distance == pytest.approx(0.4)


def test_closed_dashes_fit_the_outline():
    for pattern in ("dashed", "dotted"):
        op = stroke_op(shape_ops("ellipse", 9, 7, Fill(), Stroke(width=0.4, pattern=pattern)))
        periods = path_length(op.path) / sum(op.dash)
        assert periods == pytest.approx(round(periods))
    dotted = stroke_op(shape_ops("rectangle", 9, 7, Fill(), Stroke(width=0.4, pattern="dotted")))
    assert dotted.dash[0] == 0 and dotted.cap == "round"


def test_hatch_lines_and_cross():
    clip = rectangle_path(0, 0, 10, 5)
    lines = hatch_op(Hatch(pattern="lines", angle=0, spacing=1), "#000000", 1, 10, 5, clip)
    ys = sorted({lines.segments[i + 1] for i in range(0, len(lines.segments), 4)})
    assert ys == pytest.approx([0, 1, 2, 3, 4, 5])
    assert lines.clip == clip and lines.width == 0.2
    cross = hatch_op(Hatch(pattern="cross", angle=0, spacing=1), "#000000", 1, 10, 5, clip)
    assert len(cross.segments) // 4 == 6 + 11  # and 11 vertical lines


def test_hatch_dots_and_limit():
    dots = hatch_op(Hatch(pattern="dots", spacing=1, width=0.4), "#000000", 1, 3, 2, [])
    assert dots.dots == [0.5, 0.5, 1.5, 0.5, 2.5, 0.5, 0.5, 1.5, 1.5, 1.5, 2.5, 1.5]
    assert dots.radius == 0.2
    with pytest.raises(GeometryError, match="too dense"):
        hatch_op(Hatch(pattern="dots", spacing=0.2), "#000000", 1, 1000, 1000, [])


def test_line_with_arrowheads():
    ops = line_ops(10, 0, Stroke(width=0.5), start_arrow=True, end_arrow=True, arrow_size=2)
    shaft, start, end = ops
    assert shaft.path == [("M", 1.0, 0.0), ("L", 9.0, 0.0)]  # ends inside the heads
    assert start.path[0] == ("M", 0.0, 0.0) and end.path[0] == ("M", 10, 0)
    assert bounds(end.path) == pytest.approx((8, -1, 10, 1))  # 2 mm long, 2 mm wide
    faint = line_ops(10, 0, Stroke(width=0.5, opacity=0.5), end_arrow=True, arrow_size=2)
    assert faint[0].path[-1] == ("L", 8.0, 0.0)  # stops at the base: no double opacity


def test_line_without_length_draws_nothing():
    assert line_ops(0, 0, Stroke()) == []
