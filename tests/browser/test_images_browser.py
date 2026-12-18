"""Issue #63 in a real browser engine: images load on the canvas and keep their aspect
ratio at the corners."""

import skia

from open_label.document import container
from open_label.document.model import ImageElement, LabelDocument, LabelSize

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 1"><rect width="2" height="1"/></svg>'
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
const loaded = async (id) => {
  for (let i = 0; i < 80; i++) {
    const img = canvas.nodes[id].image();
    if (img && img.complete && img.naturalWidth) return img;
    await new Promise((r) => setTimeout(r, 50));
  }
  return null;
};
"""


def image_document(tmp_path):
    surface = skia.Surface(40, 20)
    with surface as c:
        c.clear(skia.ColorRED)
    png = surface.makeImageSnapshot().encodeToData().bytes()
    package = container.DocumentPackage(LabelDocument(label=LabelSize(width=50, height=30)))
    raster = package.add_asset(png, "image/png", "red.png")
    vector = package.add_asset(SVG, "image/svg+xml", "black.svg")
    package.document.elements = [
        ImageElement(id="raster", x=5, y=5, width=16, height=8, asset=raster.sha256),
        ImageElement(id="vector", x=28, y=5, width=10, height=5, asset=vector.sha256),
    ]
    path = tmp_path / "images.olabel"
    container.save(package, path)
    return path


def test_images_load_and_draw(serve, run_steps, tmp_path):
    (result,) = run_steps(
        serve(image_document(tmp_path)),
        [
            WAIT
            + """
            const raster = await loaded("raster"), vector = await loaded("vector");
            const c = canvas.layer.getCanvas();
            const ratio = c.getPixelRatio();
            const at = (id, lx, ly) => {
              const p = canvas.stagePoint(id, lx, ly);
              const x = Math.round(p.x * ratio), y = Math.round(p.y * ratio);
              return Array.from(c.getContext()._context.getImageData(x, y, 1, 1).data.slice(0, 3));
            };
            return {raster: raster && raster.naturalWidth, vector: vector && vector.naturalWidth,
                    red: at("raster", 8, 4), black: at("vector", 5, 2.5)};
            """,
        ],
    )
    assert result["raster"] == 40 and result["vector"] == 160  # SVG drawn by Skia, 16 px/mm
    assert result["red"] == [255, 0, 0] and result["black"] == [0, 0, 0]


def test_corners_keep_the_aspect_ratio(serve, run_steps, tmp_path):
    (result,) = run_steps(
        serve(image_document(tmp_path)),
        [
            WAIT
            + """
            canvas.select(["raster"]);
            const drag = async (anchor, dx, dy) => {
              const a = canvas.anchorPoint(anchor);
              const from = {x: Math.round(a.x), y: Math.round(a.y)};
              await canvas.pointerDrag(from, {x: from.x + dx, y: from.y + dy}, 8);
            };
            await drag("bottom-right", 60, 5);
            const corner = await until("raster", (n) => n && n.w !== 16);
            const cornerSize = [corner.w, corner.h];
            await drag("middle-right", -40, 0);
            const side = await until("raster", (n) => n && n.w !== cornerSize[0]);
            return {corner: cornerSize, side: [side.w, side.h]};
            """,
        ],
    )
    width, height = result["corner"]
    assert width > 16 and abs(width / height - 2) < 0.02
    assert result["side"][1] == height and result["side"][0] < width  # a side stretches
