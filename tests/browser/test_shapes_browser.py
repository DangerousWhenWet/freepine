"""Issue #67 in a real browser engine: the canvas draws shapes inside their boxes, Shift
makes a circle, and a line is changed at its end handles."""

from open_label.document import container
from open_label.document.model import (
    LabelDocument,
    LabelSize,
    LineElement,
    ShapeElement,
    Stroke,
)

WAIT = """
async function until(id, test) {
  for (let i = 0; i < 80; i++) {
    const node = canvas.scene.nodes.find((n) => n.id === id);
    if (test(node)) return node;
    await new Promise((r) => setTimeout(r, 50));
  }
  return "timeout";
}
"""


def shapes_document(tmp_path):
    document = LabelDocument(
        label=LabelSize(width=50, height=30),
        elements=[
            ShapeElement(
                id="box", shape="rectangle", x=5, y=5, width=10, height=10, stroke=Stroke(width=1)
            ),
            ShapeElement(id="oval", shape="ellipse", x=20, y=5, width=12, height=6),
            LineElement(id="line", x=5, y=22, dx=20, dy=0, stroke=Stroke(width=0.5)),
        ],
    )
    path = tmp_path / "shapes.olabel"
    container.save(container.DocumentPackage(document), path)
    return path


def test_canvas_draws_the_outline_inside_the_box(serve, run_steps, tmp_path):
    (pixels,) = run_steps(
        serve(shapes_document(tmp_path)),
        [
            """
            const c = canvas.layer.getCanvas();
            const ctx = c.getContext()._context;
            const ratio = c.getPixelRatio();
            const at = (lx, ly) => {
              const p = canvas.stagePoint("box", lx, ly);
              const x = Math.round(p.x * ratio), y = Math.round(p.y * ratio);
              return ctx.getImageData(x, y, 1, 1).data[0];
            };
            return {zoom: canvas.labelBox().zoom, outside: at(-0.3, 5), band: at(0.5, 5),
                    inside: at(1.4, 5), far: at(9.5, 5), past: at(10.3, 5)};
            """,
        ],
    )
    assert pixels["zoom"] > 5  # at least 5 px per mm, so 0.3 mm is clear of the edge
    assert pixels["band"] < 30 and pixels["far"] < 30  # the 1 mm stroke, both sides
    assert pixels["outside"] > 225 and pixels["past"] > 225  # nothing outside the box
    assert pixels["inside"] > 225  # no fill


def test_shift_resize_makes_a_circle(serve, run_steps, tmp_path):
    (result,) = run_steps(
        serve(shapes_document(tmp_path)),
        [
            WAIT
            + """
            canvas.select(["oval"]);
            const anchor = canvas.anchorPoint("bottom-right");
            const from = {x: Math.round(anchor.x), y: Math.round(anchor.y)};
            const to = {x: from.x + 40, y: from.y + 5};
            await canvas.pointerDrag(from, to, 8, true);  // Shift
            const node = await until("oval", (n) => n && n.w !== 12);
            const square = {w: node.w, h: node.h, x: node.x, y: node.y};
            // Shift and Alt: a circle about the same centre
            const corner = canvas.anchorPoint("bottom-right");
            const start = {x: Math.round(corner.x), y: Math.round(corner.y)};
            await canvas.pointerDrag(start, {x: start.x + 20, y: start.y + 3}, 8, true, true);
            const centred = await until("oval", (n) => n && n.w !== square.w);
            return {...square, centred: [centred.x + centred.w / 2, centred.y + centred.h / 2,
                                         centred.w - centred.h]};
            """,
        ],
    )
    assert result["w"] == result["h"] > 12  # a circle, as wide as the drag
    assert (result["x"], result["y"]) == (20, 5)  # the opposite corner stays
    cx, cy, difference = result["centred"]
    centre = (20 + result["w"] / 2, 5 + result["h"] / 2)
    assert abs(cx - centre[0]) < 0.01 and abs(cy - centre[1]) < 0.01 and abs(difference) < 1e-3


def test_line_end_handles(serve, run_steps, tmp_path):
    (result,) = run_steps(
        serve(shapes_document(tmp_path)),
        [
            WAIT
            + """
            canvas.select(["line"]);
            const handles = canvas.lineHandles.map((h) => h.absolutePosition());
            const transformer = canvas.tr.nodes().length;
            const zoom = canvas.labelBox().zoom;
            const from = {x: Math.round(handles[1].x), y: Math.round(handles[1].y)};
            const to = {x: from.x, y: Math.round(from.y + 6 * zoom)};
            await canvas.pointerDrag(from, to, 8, false, true);
            const moved = await until("line", (n) => n && n.dy !== 0);
            // Shift keeps 45 degree steps: drag the start straight up from (5, 22)
            const start = canvas.lineHandles[0].absolutePosition();
            const s = {x: Math.round(start.x), y: Math.round(start.y)};
            await canvas.pointerDrag(s, {x: s.x + 7, y: Math.round(s.y - 8 * zoom)}, 8, true);
            const snapped = await until("line", (n) => n && n.x !== 5);
            const ends = (n) => [n.x, n.y, n.dx, n.dy];
            return {handles: handles.length, transformer, moved: ends(moved),
                    snapped: ends(snapped)};
            """,
        ],
    )
    assert result["handles"] == 2 and result["transformer"] == 0  # handles, not a box
    x, y, dx, dy = result["moved"]
    assert (x, y, dx) == (5, 22, 20) and abs(dy - 6) < 0.3
    x, y, dx, dy = result["snapped"]
    assert x + dx == 25 and abs(y + dy - (22 + 6)) < 0.3  # the end stays
    assert abs(abs(dx) - abs(dy)) < 0.05 or abs(dx) < 0.05  # the line is at 45° steps
