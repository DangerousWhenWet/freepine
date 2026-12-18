# Spike #5: canvas library (Konva vs Fabric) inside NiceGUI

Issue: jbechen/open-label#5. Date: 2026-12-17. Result: [ADR-0012](../../docs/adr/0012-konva-for-the-editor-canvas.md) (proposed).

## Question

ADR-0011 makes Python the only text layout engine. The canvas draws glyph outlines from
Python and never edits text by itself. Which library fits that role better: Konva or Fabric?

The canvas must draw a scene sent from Python, give selection handles for move, resize
and rotate on nested groups, send one edit per completed gesture in model coordinates
(mm, parent-relative), draw a caret overlay, and stay fast on a sheet of labels.

## What was built

- `make_scene.py`: builds a test scene with the spike #4 layout engine. One 62 × 29 mm
  label: two text boxes, a rotated tag, a nested group (frame, QR-like path, inner group
  with a caption). A sheet of 30 such labels: 2400 glyph draws, 30 QR paths.
- `konva_canvas.js`, `fabric_canvas.js`: the same NiceGUI component on each library.
  Text draws cached `Path2D` glyph outlines. Double-click enters a group. Edits go to
  Python as `{id, x, y, rotation, scaleX, scaleY, skewX}` in the parent's mm coordinates.
- `app.py`: runs seven checks in the real app window (pywebview + Qt WebEngine) through
  synthetic pointer and mouse events, then a redraw benchmark. `run.sh` runs one
  configuration and takes a screenshot.

Library versions: Konva 10.14.0, Fabric 7.4.0. Both MIT.

## Results

Both libraries pass all seven checks:

| Check | Konva | Fabric |
| --- | --- | --- |
| 1 Drag a top-level element 5 × 2 mm | x 3→8, y 2.5→4.5 | same |
| 2 Scale a group in X only with the side handle | scaleX 1.158, scaleY 1 | same |
| 3 Rotate with the rotation handle | ok | ok |
| 4 Drag a child two groups deep | x = 2 / 1.158 = 1.727 (parent-relative) | same |
| 5 Rotate a child of a non-uniformly scaled group | rotation + **skewX 0.08**, scale 1.014 / 0.987 | rotation only, child **appears sheared** |
| 6 Shift-click two elements, drag one | two edits | two edits |
| 7 Caret hit test on text rotated 23.6° (Konva) and 25.3° (Fabric) | index 3 (correct) | index 3 (correct) |

Konva (left) and Fabric (right) after the checks:

![Konva](result-konva-label.png) ![Fabric](result-fabric-label.png)

Full redraw time in the app window (average of 50):

| Scene | Konva | Konva, QR as Path2D | Fabric |
| --- | --- | --- | --- |
| label, uncached | 1.6 ms | - | 0.9 ms |
| label, bitmap cache per element | 0.3 ms | - | 0.5 ms |
| sheet of 30, uncached | 37 ms | **7.6 ms** | 20 ms |
| sheet of 30, cached | 0.3 ms | 0.4 ms | 0.3 ms |

Fabric caches by default; Konva caches on request (`node.cache()`). The uncached
difference comes from the stock path classes (`Konva.Path`, `fabric.Path`), not the
libraries: with the QR drawn as a `Path2D`, Konva is the fastest. We will draw barcodes
from paths made in Python, so speed does not decide.

## Observations

**Model fit.** Our model has parent-relative positions with a top-left origin and groups
that are pure transforms.

- Konva groups are pure transform nodes with a top-left origin. The edit attributes are
  the model values directly. The adapter is mostly our own selection logic, which we
  need anyway (scopes, entering groups).
- Fabric positions objects by their centre, and group children live in a plane centred
  on the group's bounding box. The adapter converts both ways with matrices, computes
  bounding boxes, and needs a layout strategy subclass that disables re-layout
  (`shouldPerformLayout` returns false). Fabric does not export its no-op layout manager.
  That override depends on Fabric internals. With re-layout off, group bounds go stale
  after a child moves, so Python must resend the group.

The adapters have a similar size (127 and 145 non-blank lines), but the Fabric lines are
coordinate conversion and the Konva lines are editor behaviour.

**Rotation in a non-uniformly scaled group (check 5).** The libraries differ:

- Konva rotates in screen space: the child stays rigid on screen and the model gets skew.
- Fabric rotates in the parent's plane: the model stays without skew, but the parent's
  scale shears the child on screen. A sheared barcode can be unreadable.

Neither is right for labels by default. We need a rule for non-uniform group scaling, for
example resizing children instead of stretching them. Decision issue: #30 (M3).

**Maintenance and size.** Konva: 23 releases in the last 12 months, 197 KB minified
(59 KB gzip). Fabric: 7 releases, 299 KB (92 KB gzip). Fabric's built-in text editing
(IText) has no use under ADR-0011.

**Integration.** Both load in NiceGUI 4 as an ES module directory (`esm=` on the element
class) without a build step. Synthetic test input must send the compatibility mouse event
after each pointer event, as a browser does: Konva's drag and transformer handles listen
to window mouse events.

## Mistakes during the spike

- Konva: my first `pointerdown` handler treated a press on a transformer handle as a click
  outside the selection and cleared it. Fixed by ignoring presses inside the transformer.
- Fabric: `util.calcRotateMatrix` does not exist (it is `createRotateMatrix`). The crash
  during scene build left objects unregistered. I first suspected Vue proxies; a check
  showed no proxies. Adapter state stays on the DOM element, which is harmless.

## Not tested

- Real mouse and touch input (only synthetic events), and IME input.
- Windows (WebView2).
- Snapping, guides, rulers, keyboard nudging, undo integration.
- Hit testing of thin shapes and very small elements at low zoom.

## Run

```sh
./fetch_vendor.sh                                   # downloads Konva and Fabric into vendor/
<spike4-venv>/bin/python make_scene.py > scene.json # needs the spike #4 venv
./run.sh konva label /tmp/out                       # or fabric; label or sheet; optional --path2d
```

`run.sh` uses the project venv, opens a window on the X display, and needs `xwininfo`
and ImageMagick `import` for the screenshot.
