"""Spike #5: compare Konva and Fabric as the canvas inside NiceGUI.

Usage (project venv): python app.py konva|fabric label|sheet [--browser]
Runs interaction checks through synthetic pointer events, prints JSON results, exits.
"""

import asyncio
import json
import sys
from pathlib import Path

from nicegui import app, ui

HERE = Path(__file__).parent
LIB, SCENE = sys.argv[1], sys.argv[2]
NATIVE = "--browser" not in sys.argv
DATA = json.loads((HERE / "scene.json").read_text())
ZOOM = {"label": 12, "sheet": 2.5}[SCENE]


class KonvaCanvas(ui.element, component="konva_canvas.js", esm={"konva-esm": "vendor/konva"}):
    pass


class FabricCanvas(ui.element, component="fabric_canvas.js", esm={"fabric-esm": "vendor/fabric"}):
    pass


edits: list[dict] = []
results: dict = {"lib": LIB, "scene": SCENE}


def find(elements, eid):
    for e in elements:
        if e["id"] == eid:
            return e
        if e["type"] == "group" and (f := find(e["children"], eid)):
            return f
    return None


def on_edit(e):
    edits.append(e.args)
    m = find(DATA["scenes"][SCENE]["elements"], e.args["id"])
    m.update({k: e.args[k] for k in ("x", "y", "rotation", "scaleX", "scaleY")})


async def run_checks(c: ui.element) -> None:
    async def call(name, *args):
        return await c.run_method(name, *args, timeout=10)

    async def drag(eid, lx, ly, dx_mm, dy_mm, shift=False):
        p = await call("stagePoint", eid, lx, ly)
        await call(
            "pointerDrag", p, {"x": p["x"] + dx_mm * ZOOM, "y": p["y"] + dy_mm * ZOOM}, 8, shift
        )
        await asyncio.sleep(0.3)

    async def step(name, fn):
        edits.clear()
        try:
            detail = await fn()
            results[name] = {"edits": [dict(e) for e in edits], **(detail or {})}
        except Exception as ex:  # record and continue with the next check
            results[name] = {"error": repr(ex), "edits": [dict(e) for e in edits]}

    await asyncio.sleep(1.0)
    if SCENE == "label":
        await step("1_drag_top_level", lambda: drag("title", 10, 2, 5, 2))

        async def scale_group():
            await drag("grp", 5, 5, 0, 0)  # click to select
            a = await call("anchorPoint", "middle-right")
            await call("pointerDrag", a, {"x": a["x"] + 3 * ZOOM, "y": a["y"]}, 8)
            await asyncio.sleep(0.3)

        await step("2_scale_group_x_only", scale_group)

        async def rotate():
            await drag("tag", 3, 2, 0, 0)
            a = await call("anchorPoint", "rotater")
            await call("pointerDrag", a, {"x": a["x"] + 40, "y": a["y"] + 5}, 8)
            await asyncio.sleep(0.3)

        await step("3_rotate", rotate)

        async def nested():
            await call("enterGroup", "grp")
            await call("enterGroup", "inner")
            await drag("cap", 5, 1.5, 2, 0)
            grp = find(DATA["scenes"]["label"]["elements"], "grp")
            return {"expected_x": 2 / grp["scaleX"], "grp_scaleX": grp["scaleX"]}

        await step("4_drag_nested_child", nested)

        async def skew():
            await call("enterGroup", "grp")
            await drag("qr", 7, 7, 0, 0)
            a = await call("anchorPoint", "rotater")
            await call("pointerDrag", a, {"x": a["x"] + 40, "y": a["y"] + 5}, 8)
            await asyncio.sleep(0.3)

        await step("5_rotate_child_of_nonuniform_group", skew)

        async def multi():
            p = await call("stagePoint", "title", -2.5, -2)  # empty label area, leaves the group
            await call("pointerDrag", p, p, 1)
            await drag("title", 10, 2, 0, 0)
            await drag("desc", 10, 2, 0, 0, shift=True)
            await drag("title", 10, 2, 1, 1)

        await step("6_multi_select_drag", multi)

        async def caret():
            tag = find(DATA["scenes"]["label"]["elements"], "tag")
            line = tag["lines"][0]
            x = line["carets"][3][1]
            p = await call("stagePoint", "tag", x + 0.1, line["baseline"] - 1)
            return {
                "caret_index": await call("caretAt", p, "tag"),
                "expected": line["carets"][3][0],
                "tag_rotation": tag["rotation"],
            }

        await step("7_caret_hit_test_rotated", caret)

    if LIB == "fabric":
        results["redraw_ms_cached"] = await call("bench", 50, True)
        results["redraw_ms_uncached"] = await call("bench", 50, False)
    else:
        results["redraw_ms_uncached"] = await call("bench", 50, False)
        results["redraw_ms_cached"] = await call("bench", 50, True)
    print("RESULTS " + json.dumps(results), flush=True)
    await asyncio.sleep(4)  # time for a screenshot
    app.shutdown()


def root():
    cls = KonvaCanvas if LIB == "konva" else FabricCanvas
    with ui.column().classes("p-2"):
        ui.label(f"{LIB} / {SCENE}")
        c = cls().props(f":zoom={ZOOM}")
        c._props["scene"] = {**DATA["scenes"][SCENE], "path2d": "--path2d" in sys.argv}
        c._props["glyphs"] = DATA["glyphs"]
        c.on("edit", on_edit)
    ui.timer(0.5, lambda: run_checks(c), once=True)


if __name__ in {"__main__", "__mp_main__"}:
    if NATIVE:
        import os

        os.environ.setdefault("QT_API", "pyside6")
        app.native.start_args["gui"] = "qt"
    ui.run(
        root,
        native=NATIVE,
        window_size=(1100, 900) if NATIVE else None,
        reload=False,
        show=False,
        title=f"spike5 {LIB}",
        show_welcome_message=False,
        port=None if NATIVE else 8790,
        host="127.0.0.1",
    )
