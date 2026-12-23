"""Draw operations for shapes and lines (ADR-0019).

The scene turns each shape or line into a list of `Op`s in the element's local
coordinates (mm). The PDF and raster output (Skia) and the editor canvas (Konva) replay
the same operations, so they draw the same geometry.

A closed shape's stroke lies inside its box: the outline path is inset by half the
stroke width and stroked with the full width, so the stroke's outer edge is the box. The
fill uses the same path. A line's stroke is centred on the line.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import accumulate

from freepine.document.model import Fill, Hatch, Stroke, TableElement

KAPPA = 0.5522847498307936  # cubic Bézier control distance for a quarter circle
HATCH_LIMIT = 100_000  # most lines or dots in one hatch fill
MITER_LIMIT = 10.0

# Path commands: ("M", x, y), ("L", x, y), ("C", x1, y1, x2, y2, x, y), ("Z",)
Command = tuple


class GeometryError(ValueError):
    pass


@dataclass
class Op:
    """One drawing operation. Exactly one of `path`, `segments` and `dots` is set.

    - `path`: commands, filled with `fill` and then stroked with `stroke`, if set.
    - `segments`: straight lines [x1, y1, x2, y2, ...], stroked as one path.
    - `dots`: circle centres [x, y, ...] with `radius`, filled as one path.

    One path per operation means that overlaps (crossing hatch lines) are not drawn
    twice, so they keep the opacity. `clip` limits the operation to a path.
    """

    path: list[Command] | None = None
    segments: list[float] | None = None
    dots: list[float] | None = None
    radius: float = 0.0
    fill: str | None = None
    stroke: str | None = None
    width: float = 0.0
    opacity: float = 1.0
    dash: list[float] = field(default_factory=list)
    cap: str = "butt"  # "butt" or "round"
    join: str = "miter"  # "miter" or "round"
    clip: list[Command] | None = None


# ---------------------------------------------------------------- paths


def rectangle_path(x: float, y: float, w: float, h: float, radius: float = 0.0) -> list[Command]:
    r = max(0.0, min(radius, w / 2, h / 2))
    if r <= 1e-9:
        return [("M", x, y), ("L", x + w, y), ("L", x + w, y + h), ("L", x, y + h), ("Z",)]
    k = r * KAPPA
    right, bottom = x + w, y + h
    return [
        ("M", x + r, y),
        ("L", right - r, y),
        ("C", right - r + k, y, right, y + r - k, right, y + r),
        ("L", right, bottom - r),
        ("C", right, bottom - r + k, right - r + k, bottom, right - r, bottom),
        ("L", x + r, bottom),
        ("C", x + r - k, bottom, x, bottom - r + k, x, bottom - r),
        ("L", x, y + r),
        ("C", x, y + r - k, x + r - k, y, x + r, y),
        ("Z",),
    ]


def ellipse_path(cx: float, cy: float, rx: float, ry: float) -> list[Command]:
    kx, ky = rx * KAPPA, ry * KAPPA
    return [
        ("M", cx, cy - ry),
        ("C", cx + kx, cy - ry, cx + rx, cy - ky, cx + rx, cy),
        ("C", cx + rx, cy + ky, cx + kx, cy + ry, cx, cy + ry),
        ("C", cx - kx, cy + ry, cx - rx, cy + ky, cx - rx, cy),
        ("C", cx - rx, cy - ky, cx - kx, cy - ry, cx, cy - ry),
        ("Z",),
    ]


def polygon_points(sides: int, width: float, height: float) -> list[tuple[float, float]]:
    """A regular polygon with a vertex at the top, stretched to fill the box."""
    raw = [
        (
            math.cos(-math.pi / 2 + 2 * math.pi * k / sides),
            math.sin(-math.pi / 2 + 2 * math.pi * k / sides),
        )
        for k in range(sides)
    ]
    xs, ys = [p[0] for p in raw], [p[1] for p in raw]
    left, top = min(xs), min(ys)
    sx, sy = width / (max(xs) - left), height / (max(ys) - top)
    return [((x - left) * sx, (y - top) * sy) for x, y in raw]


def _inward_normals(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The inward unit normal of each edge (points[i] -> points[i + 1]) of a convex polygon."""
    n = len(points)
    cx, cy = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    normals = []
    for i in range(n):
        (ax, ay), (bx, by) = points[i], points[(i + 1) % n]
        length = math.hypot(bx - ax, by - ay)
        nx, ny = -(by - ay) / length, (bx - ax) / length
        if (cx - ax) * nx + (cy - ay) * ny < 0:
            nx, ny = -nx, -ny
        normals.append((nx, ny))
    return normals


def inset_polygon(points: list[tuple[float, float]], distance: float) -> list[tuple[float, float]]:
    """Move every edge of a convex polygon inwards by `distance`."""
    normals = _inward_normals(points)
    out = []
    for i, (x, y) in enumerate(points):
        n1, n2 = normals[i - 1], normals[i]  # the edges that meet at point i
        scale = distance / max(1 + n1[0] * n2[0] + n1[1] * n2[1], 1e-6)
        out.append((x + (n1[0] + n2[0]) * scale, y + (n1[1] + n2[1]) * scale))
    return out


def polygon_inradius(points: list[tuple[float, float]]) -> float:
    """The distance from the centre to the nearest edge."""
    n = len(points)
    cx, cy = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    normals = _inward_normals(points)
    return min(
        (cx - x) * nx + (cy - y) * ny for (x, y), (nx, ny) in zip(points, normals, strict=True)
    )


def _polyline(points: list[tuple[float, float]]) -> list[Command]:
    return [("M", *points[0]), *(("L", x, y) for x, y in points[1:]), ("Z",)]


def path_length(commands: list[Command]) -> float:
    """The length of a path. Curves are measured as 32 straight pieces each."""
    total = 0.0
    x = y = start_x = start_y = 0.0
    for command in commands:
        kind = command[0]
        if kind == "M":
            x, y = start_x, start_y = command[1], command[2]
        elif kind == "L":
            total += math.hypot(command[1] - x, command[2] - y)
            x, y = command[1], command[2]
        elif kind == "C":
            x1, y1, x2, y2, x3, y3 = command[1:7]
            px, py = x, y
            for i in range(1, 33):
                t = i / 32
                u = 1 - t
                qx = u**3 * x + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3
                qy = u**3 * y + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3
                total += math.hypot(qx - px, qy - py)
                px, py = qx, qy
            x, y = x3, y3
        else:
            total += math.hypot(start_x - x, start_y - y)
            x, y = start_x, start_y
    return total


# ---------------------------------------------------------------- styles


def _dash(
    stroke: Stroke, width: float, closed_length: float | None = None
) -> tuple[list[float], str]:
    """The dash pattern and line cap. On a closed outline of `closed_length`, the pattern
    is stretched so that whole periods fit, and the start and end of the outline do not
    show a short dash or two crowded dots."""
    if stroke.pattern == "dashed":
        dash, cap = [3 * width, 2 * width], "butt"
    elif stroke.pattern == "dotted":
        dash, cap = [0.0, 2 * width], "round"  # zero-length dashes with round caps are dots
    else:
        return [], "butt"
    if closed_length:
        period = sum(dash)
        scale = closed_length / (max(1, round(closed_length / period)) * period)
        dash = [d * scale for d in dash]
    return dash, cap


def hatch_op(
    hatch: Hatch, color: str, opacity: float, width: float, height: float, clip: list[Command]
) -> Op:
    """Hatch lines or dots over the box (0, 0, width, height), clipped to `clip`.

    The pattern is anchored at the origin, so it moves with the element.
    """
    s = hatch.spacing
    if hatch.pattern == "dots":
        columns, rows = math.ceil(width / s), math.ceil(height / s)
        if columns * rows > HATCH_LIMIT:
            raise GeometryError("The hatch is too dense to draw.")
        dots = []
        for row in range(rows):
            for column in range(columns):
                dots += [(column + 0.5) * s, (row + 0.5) * s]
        return Op(dots=dots, radius=hatch.width / 2, fill=color, opacity=opacity, clip=clip)

    corners = [(0.0, 0.0), (width, 0.0), (0.0, height), (width, height)]
    angles = [hatch.angle] + ([hatch.angle + 90] if hatch.pattern == "cross" else [])
    segments: list[float] = []
    for angle in angles:
        a = math.radians(angle)
        dx, dy = math.cos(a), math.sin(a)  # along the lines
        nx, ny = -dy, dx  # across the lines
        across = [x * nx + y * ny for x, y in corners]
        along = [x * dx + y * dy for x, y in corners]
        first, last = math.ceil(min(across) / s), math.floor(max(across) / s)
        if (len(segments) // 4) + (last - first + 1) > HATCH_LIMIT:
            raise GeometryError("The hatch is too dense to draw.")
        start, end = min(along), max(along)
        for k in range(first, last + 1):
            ox, oy = nx * k * s, ny * k * s
            segments += [ox + dx * start, oy + dy * start, ox + dx * end, oy + dy * end]
    return Op(segments=segments, stroke=color, width=hatch.width, opacity=opacity, clip=clip)


# ---------------------------------------------------------------- elements


def shape_ops(
    shape: str,
    width: float,
    height: float,
    fill: Fill,
    stroke: Stroke,
    corner_radius: float = 0.0,
    sides: int = 6,
) -> list[Op]:
    """The operations for a closed shape in the box (0, 0, width, height).

    The stroke is at most as wide as the distance from the centre to the nearest edge;
    a wider stroke would reach past the centre.
    """
    points = polygon_points(sides, width, height) if shape == "polygon" else []
    limit = polygon_inradius(points) if points else min(width, height) / 2
    line = min(stroke.width, limit)
    half = line / 2
    if shape == "rectangle":
        path = rectangle_path(half, half, width - line, height - line, corner_radius - half)
    elif shape == "ellipse":
        path = ellipse_path(width / 2, height / 2, width / 2 - half, height / 2 - half)
    elif shape == "polygon":
        path = _polyline(inset_polygon(points, half))
    else:
        raise GeometryError(f"Unknown shape {shape!r}.")

    ops = []
    if fill.kind == "solid":
        ops.append(Op(path=path, fill=fill.color, opacity=fill.opacity))
    elif fill.kind == "hatch":
        ops.append(hatch_op(fill.hatch, fill.color, fill.opacity, width, height, path))
    if line > 0:
        dash, cap = _dash(stroke, line, path_length(path))
        ops.append(
            Op(
                path=path,
                stroke=stroke.color,
                width=line,
                opacity=stroke.opacity,
                dash=dash,
                cap=cap,
            )
        )
    return ops


def line_ops(
    dx: float,
    dy: float,
    stroke: Stroke,
    start_arrow: bool = False,
    end_arrow: bool = False,
    arrow_size: float = 2.0,
) -> list[Op]:
    """The operations for a line from (0, 0) to (dx, dy), with optional arrowheads.

    An arrowhead's tip is at the end point. It is `arrow_size` long and as wide at its
    base. The line stops inside the head; with transparency it stops at the base, so the
    two do not overlap.
    """
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return []
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    size = arrow_size
    into_head = size if stroke.opacity < 1 else size / 2
    begin = into_head if start_arrow else 0.0
    end = length - (into_head if end_arrow else 0.0)
    ops = []
    if stroke.width > 0 and end - begin > 1e-9:
        dash, cap = _dash(stroke, stroke.width)
        path = [("M", ux * begin, uy * begin), ("L", ux * end, uy * end)]
        ops.append(
            Op(
                path=path,
                stroke=stroke.color,
                width=stroke.width,
                opacity=stroke.opacity,
                dash=dash,
                cap=cap,
            )
        )
    heads = []  # (tip, direction the head points along the line)
    if start_arrow:
        heads.append(((0.0, 0.0), -1))
    if end_arrow:
        heads.append(((dx, dy), 1))
    for (tx, ty), direction in heads:
        bx, by = tx - direction * ux * size, ty - direction * uy * size
        head = [
            ("M", tx, ty),
            ("L", bx + nx * size / 2, by + ny * size / 2),
            ("L", bx - nx * size / 2, by - ny * size / 2),
            ("Z",),
        ]
        ops.append(Op(path=head, fill=stroke.color, opacity=stroke.opacity))
    return ops


# ---------------------------------------------------------------- tables (ADR-0038)


def _pieces(shown: list[bool]) -> list[tuple[int, int]]:
    """The runs of True: (first, after the last)."""
    found, start = [], None
    for index, on in enumerate([*shown, False]):
        if on and start is None:
            start = index
        elif not on and start is not None:
            found.append((start, index))
            start = None
    return found


def _segments_op(segments: list[float], stroke: Stroke) -> list[Op]:
    if not segments or stroke.width <= 0:
        return []
    dash, cap = _dash(stroke, stroke.width)
    return [
        Op(
            segments=segments,
            stroke=stroke.color,
            width=stroke.width,
            opacity=stroke.opacity,
            dash=dash,
            cap=cap,
        )
    ]


def table_lines(table: TableElement) -> list[Op]:
    """The lines of a table: between rows, between columns, then the outer border. A line
    between two cells is centred on the grid line, and is left out inside a merged cell or
    when one of the two cells turns it off. The outer border lies inside the table."""
    rows, columns = len(table.rows), len(table.columns)
    xs = list(accumulate((c.width for c in table.columns), initial=0.0))
    ys = list(accumulate((r.height for r in table.rows), initial=0.0))
    owner = {
        (r, c): cell
        for cell in table.cells
        for r in range(cell.row, cell.last_row + 1)
        for c in range(cell.column, cell.last_column + 1)
    }

    def between(first: tuple[int, int], second: tuple[int, int], sides: tuple[str, str]) -> bool:
        a, b = owner.get(first), owner.get(second)
        if a is not None and a is b:
            return False
        return (a is None or getattr(a, sides[0])) and (b is None or getattr(b, sides[1]))

    across = {  # the line above row r, at column c
        (r, c): between((r - 1, c), (r, c), ("bottom", "top"))
        for r in range(1, rows)
        for c in range(columns)
    }
    down = {  # the line left of column c, at row r
        (r, c): between((r, c - 1), (r, c), ("right", "left"))
        for r in range(rows)
        for c in range(1, columns)
    }
    # A line that ends at a crossing line reaches its far side, so corners have no notch.
    half_row = table.row_lines.width / 2
    half_column = table.column_lines.width / 2

    def inside(start: float, end: float, size: float, stroke: Stroke) -> tuple[float, float]:
        """The dots of a dotted line are round: they stay inside the table."""
        dot = stroke.width / 2 if stroke.pattern == "dotted" else 0.0
        return max(start, dot), min(end, size - dot)

    ops: list[Op] = []
    segments: list[float] = []
    for r in range(1, rows):
        for a, b in _pieces([across[r, c] for c in range(columns)]):
            meets = [down.get((r - 1, c)) or down.get((r, c)) for c in (a, b)]
            start = xs[a] - (half_column if meets[0] else 0)
            end = xs[b] + (half_column if meets[1] else 0)
            start, end = inside(start, end, xs[-1], table.row_lines)
            segments += [start, ys[r], end, ys[r]]
    ops += _segments_op(segments, table.row_lines)
    segments = []
    for c in range(1, columns):
        for a, b in _pieces([down[r, c] for r in range(rows)]):
            meets = [across.get((r, c - 1)) or across.get((r, c)) for r in (a, b)]
            start = ys[a] - (half_row if meets[0] else 0)
            end = ys[b] + (half_row if meets[1] else 0)
            start, end = inside(start, end, ys[-1], table.column_lines)
            segments += [xs[c], start, xs[c], end]
    ops += _segments_op(segments, table.column_lines)

    def side(name: str, places: list[tuple[int, int]]) -> list[bool]:
        return [p not in owner or getattr(owner[p], name) for p in places]

    top = side("top", [(0, c) for c in range(columns)])
    bottom = side("bottom", [(rows - 1, c) for c in range(columns)])
    left = side("left", [(r, 0) for r in range(rows)])
    right = side("right", [(r, columns - 1) for r in range(rows)])
    outer, width, height = table.outer, xs[-1], ys[-1]
    if outer.width <= 0:
        return ops
    line = min(outer.width, width, height)
    if all(top + bottom + left + right):
        inner_w, inner_h = width - line, height - line
        dash, cap = _dash(outer, line, 2 * (inner_w + inner_h) or None)
        path = rectangle_path(line / 2, line / 2, inner_w, inner_h)
        ops.append(
            Op(
                path=path,
                stroke=outer.color,
                width=line,
                opacity=outer.opacity,
                dash=dash,
                cap=cap,
            )
        )
        return ops
    segments = []
    for shown, y in ((top, line / 2), (bottom, height - line / 2)):
        for a, b in _pieces(shown):
            segments += [xs[a], y, xs[b], y]
    for shown, x in ((left, line / 2), (right, width - line / 2)):
        for a, b in _pieces(shown):
            segments += [x, ys[a], x, ys[b]]
    return ops + _segments_op(segments, outer.model_copy(update={"width": line}))
