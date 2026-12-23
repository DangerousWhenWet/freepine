"""Issue #46 in a real browser engine: pointer gestures on the canvas reach the document
and come back as a new scene."""

from freepine.document import container
from freepine.document.model import (
    GroupElement,
    LabelDocument,
    LiteralRun,
    Media,
    TextElement,
)

WAIT = """
async function until(test) {
  for (let i = 0; i < 80; i++) {
    const node = canvas.scene.nodes.find((n) => n.id === NODE);
    if (test(node)) return node;
    await new Promise((r) => setTimeout(r, 50));
  }
  return "timeout";
}
"""


def step(node_id: str, body: str) -> str:
    return f"const NODE = {node_id!r};" + WAIT + body


def test_select_move_resize_rotate_and_undo(serve, example, run_steps):
    results = run_steps(
        serve(example),
        [
            "return canvas.labelBox();",
            # drag the text box 5 mm to the right
            step(
                "part-number-text",
                """
                const z = canvas.labelBox().zoom;
                const p = canvas.stagePoint(NODE, 5, 2.5);
                await canvas.pointerDrag(p, {x: p.x + 5 * z, y: p.y}, 8, false, true);  // Alt
                const n = await until((n) => Math.abs(n.x - 2) > 0.01);
                return {x: n.x, y: n.y, selected: canvas.selectedIds()};
                """,
            ),
            # the selected text box: drag its right edge 10 mm to the left
            step(
                "part-number-text",
                """
                const z = canvas.labelBox().zoom;
                const a = canvas.anchorPoint("middle-right");
                await canvas.pointerDrag(a, {x: a.x - 10 * z, y: a.y});
                const n = await until((n) => Math.abs(n.w - 38) > 0.01);
                return {w: n.w, h: n.h, x: n.x};
                """,
            ),
            # select the QR code and rotate it to 90 degrees
            step(
                "part-number-qr",
                """
                const n0 = canvas.scene.nodes.find((n) => n.id === NODE);
                const c = canvas.stagePoint(NODE, n0.w / 2, n0.h / 2);
                await canvas.pointerDrag(c, c, 1);
                const anchors = {qr: canvas.selectedIds()};
                const r = canvas.anchorPoint("rotater");
                await canvas.pointerDrag(r, {x: c.x + 200, y: c.y + 1}, 12);
                const n = await until((n) => Math.abs(n.rotation) > 0.01);
                return {rotation: n.rotation, selected: anchors.qr};
                """,
            ),
            # undo the rotation with the header button
            step(
                "part-number-qr",
                """
                const undo = [...document.querySelectorAll("button")]
                  .find((b) => b.innerText.trim() === "undo");
                undo.click();
                const n = await until((n) => Math.abs(n.rotation) < 0.01);
                return {rotation: n.rotation};
                """,
            ),
            # Shift-click adds the text box; dragging moves both in one step
            step(
                "part-number-qr",
                """
                const z = canvas.labelBox().zoom;
                const t = canvas.stagePoint("part-number-text", 3, 2);
                await canvas.pointerDrag(t, t, 1, true);
                const selected = [...canvas.selectedIds()].sort();
                const before = canvas.scene.nodes.find((n) => n.id === NODE).y;
                // Hold Alt for the exact move. At fit the lower edge may be within
                // six pixels of the label edge, depending on window width.
                await canvas.pointerDrag(t, {x: t.x, y: t.y + 2 * z}, 8, false, true);
                const n = await until((n) => Math.abs(n.y - before) > 0.01);
                const text = canvas.scene.nodes.find((n) => n.id === "part-number-text");
                return {selected, qr_dy: n.y - before, text_y: text.y};
                """,
            ),
            # a click on empty paper clears the selection
            """
            const b = canvas.labelBox();
            const p = {x: b.x + 2, y: b.y + b.h - 2};
            await canvas.pointerDrag(p, p, 1);
            return canvas.selectedIds();
            """,
        ],
    )
    box, moved, resized, rotated, undone, both, cleared = results

    assert box["zoom"] > 1
    assert abs(moved["x"] - 7) < 0.1 and moved["y"] == 1
    assert moved["selected"] == ["part-number-text"]
    assert abs(resized["w"] - 28) < 0.1 and resized["h"] == 5 and abs(resized["x"] - 7) < 0.1
    assert rotated["selected"] == ["part-number-qr"]
    assert rotated["rotation"] == 90
    assert undone["rotation"] == 0
    assert both["selected"] == ["part-number-qr", "part-number-text"]
    assert abs(both["qr_dy"] - 2) < 0.1 and abs(both["text_y"] - 3) < 0.1
    assert cleared == []


def test_double_click_enters_a_group(serve, run_steps, tmp_path):
    def text(id: str, x: float) -> TextElement:
        return TextElement(id=id, x=x, width=10, height=5, runs=[LiteralRun(text=id)])

    document = LabelDocument(
        media=Media(width=40, height=20),
        elements=[GroupElement(id="g", x=5, y=5, children=[text("t1", 0), text("t2", 12)])],
    )
    path = tmp_path / "group.fpine"
    container.save(container.DocumentPackage(document), path)
    click = """
        const p = canvas.stagePoint("t1", 5, 2.5);
        await canvas.pointerDrag(p, p, 1);
    """
    results = run_steps(
        serve(path),
        [
            click + "return [canvas.selectedIds(), canvas.scopeId];",
            # a second click within the double-click time enters the group
            click + "return [canvas.selectedIds(), canvas.scopeId];",
            click + "return [canvas.selectedIds(), canvas.scopeId];",
            step(
                "g",
                """
                const z = canvas.labelBox().zoom;
                const p = canvas.stagePoint("t1", 5, 2.5);
                await canvas.pointerDrag(p, {x: p.x + 3 * z, y: p.y});
                const g = await until((g) => Math.abs(g.children[0].x) > 0.01);
                return {group: [g.x, g.y], child: g.children[0].x, selected: canvas.selectedIds()};
                """,
            ),
            """
            const b = canvas.labelBox();
            const p = {x: b.x + 2, y: b.y + b.h - 2};
            await canvas.pointerDrag(p, p, 1);
            return [canvas.selectedIds(), canvas.scopeId];
            """,
        ],
    )
    first, double, inside, moved, left = results
    assert first == [["g"], None]
    assert double == [[], "g"]
    assert inside == [["t1"], "g"]
    assert moved["group"] == [5, 5]
    assert abs(moved["child"] - 3) < 0.1
    assert moved["selected"] == ["t1"]  # the selection survives the new scene
    assert left == [[], None]


def test_typing_in_the_properties_panel_keeps_focus(serve, example, run_steps):
    results = run_steps(
        serve(example),
        [
            """
            canvas.select(["part-number-text"]);
            let field = null;
            for (let i = 0; i < 80 && !field; i++) {
              await new Promise((r) => setTimeout(r, 50));
              field = document.querySelector(".q-drawer textarea");
            }
            field.focus();
            field.select();
            for (const ch of "Item ") {
              document.execCommand("insertText", false, ch);
              await new Promise((r) => setTimeout(r, 30));
            }
            const node = () => canvas.scene.nodes.find((n) => n.id === "part-number-text");
            for (let i = 0; i < 80 && node().glyphs.length !== 11; i++) {
              await new Promise((r) => setTimeout(r, 50));
            }
            return {
              same: document.activeElement === field && field.isConnected,
              value: field.value,
              glyphs: node().glyphs.length,
            };
            """,
        ],
    )
    (typed,) = results
    assert typed == {"same": True, "value": "Item ", "glyphs": len("ItemPN-0001")}


def test_added_element_is_selected_on_the_canvas(serve, example, run_steps):
    results = run_steps(
        serve(example),
        [
            """
            const button = [...document.querySelectorAll("button")]
              .find((b) => b.getAttribute("aria-label") === "Add text");
            button.click();
            for (let i = 0; i < 80 && canvas.scene.nodes.length < 4; i++) {
              await new Promise((r) => setTimeout(r, 50));
            }
            await new Promise((r) => setTimeout(r, 200));
            const added = canvas.scene.nodes[3].id;
            return {
              selected: canvas.selectedIds(),
              added,
              handles: canvas.tr.nodes().map((n) => n.id()),
            };
            """,
        ],
    )
    (state,) = results
    assert state["selected"] == [state["added"]]
    assert state["handles"] == [state["added"]]


def test_resizing_a_group_resizes_its_children(serve, run_steps, tmp_path):
    def text(id: str, x: float) -> TextElement:
        return TextElement(id=id, x=x, width=10, height=5, runs=[LiteralRun(text=id)])

    document = LabelDocument(
        media=Media(width=40, height=20),
        elements=[GroupElement(id="g", x=5, y=5, children=[text("t1", 0), text("t2", 12)])],
    )
    path = tmp_path / "group.fpine"
    container.save(container.DocumentPackage(document), path)
    results = run_steps(
        serve(path),
        [
            step(
                "g",
                """
                const z = canvas.labelBox().zoom;
                const p = canvas.stagePoint("t1", 5, 2.5);
                await canvas.pointerDrag(p, p, 1);
                const a = canvas.anchorPoint("middle-right");
                await canvas.pointerDrag(a, {x: a.x + 11 * z, y: a.y});
                const g = await until((g) => Math.abs(g.children[1].x - 12) > 0.01);
                return {
                  group: [g.x, g.y],
                  children: g.children.map((c) => [c.x, c.w, c.h]),
                  handles: canvas.tr.nodes().map((n) => [n.id(), n.scaleX()]),
                };
                """,
            ),
        ],
    )
    (state,) = results
    assert state["group"] == [5, 5]
    (x1, w1, h1), (x2, w2, h2) = state["children"]
    scale = 33 / 22  # the group was 22 mm wide and got 11 mm wider
    assert x1 == 0 and abs(w1 - 10 * scale) < 0.1 and h1 == 5
    assert abs(x2 - 12 * scale) < 0.1 and abs(w2 - 10 * scale) < 0.1 and h2 == 5
    assert state["handles"] == [["g", 1]]  # the group itself keeps scale 1


def test_snapping_guides_and_zoom(serve, example, run_steps):
    results = run_steps(
        serve(example),
        [
            # drag the text box to 0.3 mm from the left edge: it snaps to the edge
            step(
                "description-text",
                """
                const z = canvas.labelBox().zoom;
                const p = canvas.stagePoint(NODE, 5, 2.5);
                await canvas.pointerDrag(p, {x: p.x - 1.7 * z, y: p.y + 0.1 * z});
                const n = await until((n) => Math.abs(n.x - 2) > 0.01);
                return [n.x, n.y];
                """,
            ),
            # drag a guide out of the left ruler to x = 25 mm
            """
            // The canvas shows the guide immediately. Wait for Python to send the new
            // scene so its redraw cannot interrupt the next drag.
            const original = canvas.scene;
            const v = canvas.viewState();
            const from = {x: 10, y: v.y + 20};
            await canvas.pointerDrag(from, {x: v.x + 25 * v.zoom, y: v.y + 20});
            for (let i = 0; i < 80 && canvas.scene === original; i++) {
              await new Promise((r) => setTimeout(r, 50));
            }
            if (canvas.scene === original) throw Error("No scene after adding the guide");
            canvas.layer.draw();
            return canvas.scene.guides;
            """,
            # move the QR code so its left edge comes near the guide: it snaps to it
            step(
                "part-number-qr",
                """
                const z = canvas.labelBox().zoom;
                const p = canvas.stagePoint(NODE, 4, 4);
                await canvas.pointerDrag(p, {x: p.x - (40.8 - 25.2) * z, y: p.y});
                const n = await until((n) => Math.abs(n.x - 40.8) > 0.01);
                return n.x;
                """,
            ),
            # zoom to 100 %, then Ctrl+wheel zooms in at the pointer
            """
            canvas.setZoomPercent(100);
            const before = canvas.viewState();
            const r = canvas.stage.content.getBoundingClientRect();
            // Whole client pixels: the browser rounds clientX and clientY of synthetic events.
            const cx = Math.round(r.left + before.x + 10 * before.zoom);
            const cy = Math.round(r.top + before.y + 5 * before.zoom);
            const at = {x: cx - r.left, y: cy - r.top};
            const label = {x: (at.x - before.x) / before.zoom, y: (at.y - before.y) / before.zoom};
            canvas.$el.dispatchEvent(new WheelEvent("wheel", {deltaY: -200, ctrlKey: true,
              clientX: cx, clientY: cy, bubbles: true, cancelable: true}));
            const after = canvas.viewState();
            const fixed = {x: (at.x - after.x) / after.zoom, y: (at.y - after.y) / after.zoom};
            canvas.$el.dispatchEvent(new WheelEvent("wheel", {deltaY: 100, bubbles: true,
              cancelable: true}));
            const panned = canvas.viewState();
            canvas.fitView();
            const fit = canvas.viewState();
            return {before, after, fixed, label, pannedBy: panned.y - after.y, fit};
            """,
        ],
    )
    snapped, guides, at_guide, zoom = results
    assert snapped == [0, 6]  # x snapped; y kept its value (the 0.1 mm wobble snapped back)
    assert guides == {"vertical": [25], "horizontal": []}
    assert at_guide == 25
    assert abs(zoom["before"]["percent"] - 100) < 1e-6
    assert abs(zoom["before"]["zoom"] - 96 / 25.4) < 1e-9
    assert zoom["after"]["percent"] > 100
    # The label point under the pointer stays under it.
    assert abs(zoom["fixed"]["x"] - zoom["label"]["x"]) < 1e-6
    assert abs(zoom["fixed"]["y"] - zoom["label"]["y"]) < 1e-6
    assert zoom["pannedBy"] == -100
    assert zoom["fit"]["mode"] == "fit"


KEYS = """
function press(key, options = {}, target = document.body) {
  const ev = new KeyboardEvent("keydown", {key, bubbles: true, cancelable: true, ...options});
  target.dispatchEvent(ev);
  return ev.defaultPrevented;
}
const pause = (ms = 300) => new Promise((r) => setTimeout(r, ms));
"""

# Wait for a state instead of a fixed time (#277): true once test() holds in two polls
# 50 ms apart, false after 3 s. A state that never comes still fails the test.
SETTLE = """
const settled = async (test) => {
  const start = Date.now();
  let seen = 0;
  while (Date.now() - start < 3000) {
    seen = test() ? seen + 1 : 0;
    if (seen >= 2) return true;
    await new Promise((r) => setTimeout(r, 50));
  }
  return false;
};
"""


def test_keyboard_shortcuts(serve, example, run_steps):
    results = run_steps(
        serve(example),
        [
            KEYS
            + """
            canvas.select(["part-number-text"]);
            await pause();
            const prevented = press("ArrowRight", {shiftKey: true});
            press("ArrowRight");
            press("ArrowDown");
            await pause(600);
            const moved = canvas.scene.nodes.find((n) => n.id === "part-number-text");
            const undoPrevented = press("z", {ctrlKey: true});
            await pause(600);
            const undone = canvas.scene.nodes.find((n) => n.id === "part-number-text");
            return {prevented, moved: [moved.x, moved.y], undoPrevented,
                    undone: [undone.x, undone.y]};
            """,
            KEYS
            + """
            const field = document.querySelector(".q-drawer textarea");
            field.focus();
            const inField = press("z", {ctrlKey: true}, field);
            const deleteInField = press("Delete", {}, field);
            field.blur();
            await pause();
            const nodes = canvas.scene.nodes.length;
            const all = press("a", {ctrlKey: true});
            const selectedAll = [...canvas.selectedIds()];
            const dup = press("d", {ctrlKey: true});
            await pause(600);
            const afterDuplicate = canvas.scene.nodes.length;
            press("Escape");
            const cleared = canvas.selectedIds().length;
            const zoomed = press("=", {ctrlKey: true});
            const percent = canvas.viewState().percent;
            press("0", {ctrlKey: true});
            return {inField, deleteInField, nodes, all, selectedAll, dup, afterDuplicate,
                    cleared, zoomed, percent, fit: canvas.viewState().mode};
            """,
        ],
    )
    nudged, rest = results
    assert nudged["prevented"] is True
    assert abs(nudged["moved"][0] - 3.1) < 1e-6 and abs(nudged["moved"][1] - 1.1) < 1e-6
    assert nudged["undoPrevented"] is True
    assert nudged["undone"] == [2, 1]  # the three nudges were one undo step
    assert rest["inField"] is False and rest["deleteInField"] is False  # the field's own keys
    assert rest["nodes"] == 3
    assert rest["all"] is True and len(rest["selectedAll"]) == 3
    assert rest["dup"] is True and rest["afterDuplicate"] == 6
    assert rest["cleared"] == 0
    assert rest["zoomed"] is True and rest["percent"] > 0
    assert rest["fit"] == "fit"


def test_right_click_selects_and_brackets_restack(serve, example, run_steps):
    results = run_steps(
        serve(example),
        [
            KEYS
            + """
            const p = canvas.stagePoint("part-number-qr", 4, 4);
            const el = canvas.stage.content.querySelector("canvas");
            const r = canvas.stage.content.getBoundingClientRect();
            const at = {clientX: r.left + p.x, clientY: r.top + p.y, bubbles: true,
                        cancelable: true, button: 2, buttons: 2};
            const pointer = {...at, pointerId: 1, isPrimary: true};
            el.dispatchEvent(new PointerEvent("pointerdown", pointer));
            el.dispatchEvent(new MouseEvent("mousedown", at));
            el.dispatchEvent(new PointerEvent("pointerup", {...at, buttons: 0, pointerId: 1}));
            el.dispatchEvent(new MouseEvent("mouseup", {...at, buttons: 0}));
            const menuEvent = new MouseEvent("contextmenu", at);
            el.dispatchEvent(menuEvent);
            await pause(500);
            const menu = [...document.querySelectorAll(".q-menu .q-item")].map((i) => i.innerText);
            const selected = [...canvas.selectedIds()];
            for (const type of ["keydown", "keyup"]) {
              document.dispatchEvent(new KeyboardEvent(type, {key: "Escape", keyCode: 27,
                bubbles: true}));
            }
            for (let i = 0; i < 60 && document.querySelector(".q-menu"); i++) await pause(50);
            const menuClosed = !document.querySelector(".q-menu");
            const keptSelection = [...canvas.selectedIds()];
            const prevented = press("{", {ctrlKey: true, shiftKey: true, code: "BracketLeft"});
            await pause(600);
            const order = canvas.scene.nodes.map((n) => n.id);
            return {menu, selected, menuClosed, keptSelection, prevented, order};
            """,
        ],
    )
    (state,) = results
    assert state["selected"] == ["part-number-qr"]
    assert any("Bring to front" in text for text in state["menu"])
    assert state["menuClosed"] and state["keptSelection"] == ["part-number-qr"]
    assert state["prevented"] is True
    assert state["order"][0] == "part-number-qr"  # Ctrl+Shift+[ sent it to the back


# Each action is a step with its own 20 s watchdog. The drawer closes after a server round
# trip and an animation, which can take over a second on a busy CI VM (#289). A state
# that does not come in 8 s fails the step with what the page shows.
INSPECTOR = (
    KEYS
    + """
const button = [...document.querySelectorAll("button")]
    .find(b => b.innerText.includes("Inspector"));
const aside = () => document.querySelector("aside");
const visible = () => aside().getBoundingClientRect().x < innerWidth;
const focus = () => document.activeElement === button ? "Inspector button"
    : `${document.activeElement.tagName} ${(document.activeElement.innerText || "").slice(0, 40)}`;
const until = async (test, what) => {
  const start = Date.now();
  let seen = 0;
  while (Date.now() - start < 8000) {
    seen = test() ? seen + 1 : 0;
    if (seen >= 2) return;
    await new Promise((r) => setTimeout(r, 50));
  }
  const drawer = visible() ? "shown" : "hidden";
  throw new Error(`no ${what} after 8 s: drawer ${drawer}, focus ${focus()}`);
};
"""
)


def test_inspector_in_narrow_windows(serve, example, run_steps):
    steps = [
        """
        canvas.select(["part-number-text"]);
        await pause();
        const initial = visible();
        button.click();
        await until(() => !visible(), "hidden drawer");
        await until(() => document.activeElement === button, "focus on the Inspector button");
        return [innerWidth, initial];
        """,
        """
        const key = press("F4");
        await until(() => visible() && aside().contains(document.activeElement),
                    "shown drawer with focus");
        return [key, document.activeElement.innerText];
        """,
        """
        document.querySelectorAll("aside .q-tab")[1].click();
        await until(() => aside().innerText.includes("Sources"), "Data tab");
        press("F4");
        await until(() => !visible(), "drawer hidden by F4");
        return true;
        """,
        """
        button.click();
        await until(() => visible() && aside().contains(document.activeElement),
                    "drawer shown by the button, with focus");
        return [document.activeElement.innerText, canvas.selectedIds()];
        """,
    ]
    url = serve(example)
    for width in (960, 1023, 1024):
        results = run_steps(url, [INSPECTOR + step for step in steps], width=width)
        assert results == [
            [width, True],
            [True, "Properties"],
            True,
            ["Data", ["part-number-text"]],
        ]


def test_add_text_ready_to_type_from_hidden_data_tab(serve, example, run_steps):
    (result,) = run_steps(
        serve(example),
        [
            KEYS
            + """
            document.querySelectorAll("aside .q-tab")[1].click();
            await pause();
            press("F4");
            await pause(500);
            const click = icon => [...document.querySelectorAll("button")]
                .find(b => b.querySelector("i")?.innerText.trim() === icon).click();
            click("text_fields");
            await pause(700);
            const field = document.activeElement;
            if (field.tagName !== "TEXTAREA") return field.outerHTML.slice(0, 100);
            const initial = field.value.substring(field.selectionStart, field.selectionEnd);
            const deleted = press("Delete", {}, field);
            document.execCommand("insertText", false, "M3 \u00d7 8");
            await pause();
            const typed = field.value;
            click("undo");
            await pause();
            return [initial, deleted, typed, field.value, canvas.scene.nodes.length];
            """
        ],
        width=960,
    )
    assert result == ["Text", False, "M3 \u00d7 8", "Text", 4]


def test_text_inspector_field_order(serve, example, run_steps):
    (order,) = run_steps(
        serve(example),
        [
            KEYS
            + """
            canvas.select(["part-number-text"]);
            const fields = () => [...document.querySelectorAll(
                "aside .text-inspector :is(input, textarea)[aria-label]"
            )].filter(field => field.offsetWidth);
            for (let i = 0; i < 80 && !fields().length; i++) await pause(50);
            return fields().map(field => field.getAttribute("aria-label"));
            """
        ],
        width=960,
    )
    assert order == [
        "Text",
        "Field",
        "Font",
        "Size",
        "Color",
        "X",
        "Y",
        "Width",
        "Height",
        "Rotation",
        "Print when",
        "Name",
    ]


def test_compact_mixed_text_controls(serve, example, run_steps):
    (result,) = run_steps(
        serve(example),
        [
            KEYS
            + """
            canvas.select(["part-number-text"]);
            const panel = () => document.querySelector("aside .text-inspector");
            for (let i = 0; i < 80 && !panel(); i++) await pause(50);
            const field = panel().querySelector(".bound-field");
            const literal = panel().querySelector("textarea");
            const heights = [...panel().querySelectorAll(".q-field__control")]
                .map(c => c.offsetHeight);
            const firstHeight = literal.offsetHeight;
            literal.focus();
            literal.select();
            document.execCommand("insertText", false, "First line\\nSecond line");
            await pause();
            return [field.querySelector(".q-field__prepend i").textContent,
                    heights, literal.offsetHeight > firstHeight,
                    field.innerText.includes("PartNumber")];
            """
        ],
        width=960,
    )
    icon, heights, grew, bound = result
    assert icon == "data_object"
    assert len(heights) == 13  # with the hidden smallest size (ADR-0047) and the condition
    assert max(heights) <= 32
    assert grew and bound


def test_shared_inspector_theme(serve, example, run_steps):
    (result,) = run_steps(
        serve(example),
        [
            KEYS
            + """
            const panel = () => [...document.querySelectorAll("aside .ol-inspector")]
                .find(node => node.offsetWidth);
            const sizes = () => [...panel().querySelectorAll(".q-field__control")]
                .map(c => c.offsetHeight);
            const media = sizes();
            canvas.select(["part-number-qr"]);
            for (let i = 0; i < 80 && !panel().querySelector(".bound-field"); i++) await pause(50);
            const binding = panel().querySelector(".bound-field .q-field__control");
            const qr = sizes();
            panel().style.setProperty("--ol-binding", "rgb(24, 35, 46)");
            const color = getComputedStyle(binding).backgroundColor;
            document.querySelectorAll("aside .q-tab")[1].click();
            for (let i = 0; i < 80 && !panel()?.innerText.includes("Sources"); i++) {
                await pause(50);
            }
            return [media, qr, sizes(), color, panel().innerText.includes("Sources"),
                    panel().scrollWidth <= panel().clientWidth];
            """
        ],
        width=960,
    )
    media, qr, data, color, sources, fits = result
    assert media and qr and data
    assert set(media + qr + data) == {30}
    assert color == "rgb(24, 35, 46)"
    assert sources and fits


def test_multi_selection_snaps_as_one(serve, example, run_steps):
    (delta,) = run_steps(
        serve(example),
        [
            step(
                "part-number-qr",
                """
        canvas.select([NODE, "part-number-text"]);
        const z = canvas.labelBox().zoom;
        const p = canvas.stagePoint("part-number-text", 4, 2);
        const before = canvas.scene.nodes.find(n => n.id === NODE).y;
        await canvas.pointerDrag(p, {x:p.x, y:p.y + 1.8*z});
        const qr = await until(n => Math.abs(n.y - before) > 0.01);
        const text = canvas.scene.nodes.find(n => n.id === "part-number-text");
        return [qr.y + qr.h, qr.y - before, text.y - 1];
    """,
            )
        ],
    )
    assert abs(delta[0] - 12) < 0.01
    assert abs(delta[1] - delta[2]) < 0.001


def test_tool_rail_workspace(serve, example, run_steps):
    body = (
        KEYS
        + SETTLE
        + """
            const find = selector => document.querySelector(selector);
            const click = name => find('button[aria-label="' + name + '"]').click();
            const overflow = () => ['.ol-top','.ol-tools','.ol-foot','.ol-rail']
                .some(s => find(s).scrollWidth > find(s).clientWidth);
            const pressed = name =>
                find('[aria-label="' + name + '"]').getAttribute('aria-pressed');
            canvas.select(["part-number-text"]);
            await settled(() => pressed('Add text') === 'true');
            const rail = find('.ol-rail');
            const size = [rail.offsetWidth,canvas.stage.width(),innerHeight-canvas.stage.height()];
            const text = [overflow(),pressed('Add text')];
            click('Toggle workspace grid');
            await settled(() => canvas.$el.classList.contains('ol-grid'));
            const grid = canvas.$el.classList.contains('ol-grid');
            const tab = () => find('aside .q-tab[aria-selected=true]').innerText.trim();
            click("Show data");
            await settled(() => tab() === 'Data');
            const data = tab();
            canvas.select(["part-number-qr"]);
            await settled(() => pressed('Add barcode') === 'true');
            const qr = [overflow(),pressed('Add barcode')];
            click('Next record');
            await settled(() => find('.ol-foot').innerText.includes("2 / 4"));
            return [size,text,grid,data,qr,find('.ol-foot').innerText.includes("2 / 4"),
                    canvas.selectedIds(),getComputedStyle(find('.ol-top')).backgroundColor,
                    getComputedStyle(document.body).getPropertyValue('--q-primary').trim(),
                    find('.ol-brand img').naturalWidth,find('.ol-brand').offsetWidth];
        """
    )
    widths = (960, 1366)  # one browser, a new page for each width (#277)
    results = run_steps(serve(example), [body, {"width": widths[1]}, body], width=widths[0])
    for width, result in zip(widths, results, strict=True):
        assert result == [
            [54, width - 354, 109],
            [False, "true"],
            True,
            "Data",
            [False, "true"],
            True,
            ["part-number-qr"],
            "rgb(32, 62, 50)",
            "#306547",
            64,
            20,
        ]


def test_control_focus_canvas_nudges_and_fit(serve, example, run_steps):
    (result,) = run_steps(
        serve(example),
        [
            KEYS
            + SETTLE
            + """
        const id = "part-number-text";
        const x = () => canvas.scene.nodes.find(n => n.id === id).x;
        const tool = name => document.querySelector('button[aria-label^="' + name + '"]');
        const fit = () => tool('Fit (').getAttribute('aria-pressed');
        canvas.select([id]);
        const names = await settled(() =>
            tool("Remove text run 1") && tool("Remove text run 2"));
        const overflow = () => ['.ol-top','.ol-tools','.ol-foot','.ol-rail']
            .some(s => {
                const el = document.querySelector(s);
                return el.scrollWidth > el.clientWidth;
            });
        const fits = await settled(() => !overflow()
            && [...document.querySelectorAll('.ol-tools button')]
                .every(b => b.clientHeight >= b.scrollHeight));
        const before = x();
        const preview = tool("Preview (");
        preview.focus();
        const claimed = press("ArrowRight", {}, document.activeElement);
        const p = canvas.stagePoint(id, 5, 2.5);
        await canvas.pointerDrag(p, p, 1);
        const nudged = press("ArrowRight", {}, document.activeElement);
        const moved = await settled(() => Math.abs(x() - before - 0.1) < 0.001);
        canvas.fitView();
        const active = await settled(() => fit() === 'true');
        const zoom = canvas.viewState().percent;
        canvas.panBy(0, -40);
        const panned = await settled(() => fit() === 'false');
        canvas.fitView();
        const restored = await settled(() => fit() === 'true');
        return [names, fits, claimed, nudged, moved, active, panned, restored,
                zoom === canvas.viewState().percent, !overflow()];
        """
        ],
        width=640,
    )
    assert result == [True, True, False, True, True, True, True, True, True, True]


def test_an_element_hidden_by_its_condition_is_faded_and_selectable(serve, example, run_steps):
    """ADR-0040: the editor shows it with a dashed outline; Show hidden elements leaves it
    out."""
    (result,) = run_steps(
        serve(example),
        [
            KEYS
            + """
            canvas.select(["part-number-text"]);
            const field = () => document.querySelector("[aria-label='Print when']");
            for (let i = 0; i < 80 && !field(); i++) await pause(50);
            field().focus();
            document.execCommand("insertText", false, "partnumber == 'none'");
            const konva = () => canvas.stage.findOne("#part-number-text");
            for (let i = 0; i < 80 && !konva()?.getAttr("hiddenByCondition"); i++) await pause(50);
            const faded = konva().opacity();
            canvas.select([]);
            canvas.select(["part-number-text"]); // still selectable
            await pause();
            const selected = [...canvas.selected];
            const toggle = [...document.querySelectorAll("button")].find(
                b => (b.getAttribute("aria-label") || "").startsWith("Show hidden elements"));
            toggle.click();
            for (let i = 0; i < 80 && konva(); i++) await pause(50);
            return [faded, selected, Boolean(konva())];
            """
        ],
        width=960,
    )
    faded, selected, still_drawn = result
    assert faded == 0.35
    assert selected == ["part-number-text"]
    assert not still_drawn


def test_a_locked_element_lets_clicks_through_and_does_not_move(serve, run_steps, tmp_path):
    """ADR-0042: a click selects the element below a locked one. Select all and the arrow
    keys leave it out. Selected on purpose, it shows a lock box without handles."""

    def text(id: str, x: float, **flags) -> TextElement:
        return TextElement(id=id, x=x, y=5, width=10, height=5, runs=[LiteralRun(text=id)], **flags)

    document = LabelDocument(
        media=Media(width=40, height=20),
        elements=[
            text("below", 5),
            text("lock", 5, locked=True),  # on top of "below"
            text("free", 20, do_not_print=True),
        ],
    )
    path = tmp_path / "locked.fpine"
    container.save(container.DocumentPackage(document), path)
    (result,) = run_steps(
        serve(path),
        [
            KEYS
            + """
            const p = canvas.stagePoint("lock", 5, 2.5);
            await canvas.pointerDrag(p, p, 1);
            const clicked = [...canvas.selectedIds()];
            canvas.$el.focus();
            press("a", {ctrlKey: true});
            await pause();
            const all = [...canvas.selectedIds()];
            canvas.select(["lock"]);
            const handles = canvas.tr.nodes().length;
            const shown = canvas.nodes["lock"].getAttr("lockShown");
            const before = canvas.nodes["lock"].x();
            press("ArrowRight");
            await pause();
            return {clicked, all, handles, shown, moved: canvas.nodes["lock"].x() !== before,
                    noPrint: Boolean(canvas.nodes["free"].getAttr("noPrint"))};
            """
        ],
    )
    assert result == {
        "clicked": ["below"],
        "all": ["below", "free"],
        "handles": 0,
        "shown": True,
        "moved": False,
        "noPrint": True,
    }


def test_the_layers_panel_selects_and_reorders_by_drag(serve, run_steps, tmp_path):
    """#69: a click on a row selects, a click on its lock button does not, and a drag
    onto the upper half of another row puts the element in front of it."""
    document = LabelDocument(
        media=Media(width=40, height=20),
        elements=[
            TextElement(id=i, x=5, y=5, width=10, height=5, runs=[LiteralRun(text=i)])
            for i in ("back", "front")
        ],
    )
    path = tmp_path / "layers.fpine"
    container.save(container.DocumentPackage(document), path)
    (result,) = run_steps(
        serve(path),
        [
            """
            const wait = (ms) => new Promise((r) => setTimeout(r, ms));
            async function until(test) {
              for (let i = 0; i < 80 && !test(); i++) await wait(50);
              return test();
            }
            const tabs = [...document.querySelectorAll(".q-tab")];
            tabs.find((t) => t.innerText.includes("Layers")).click();
            const rows = () => [...document.querySelectorAll('[role="treeitem"]')];
            await until(() => rows().length === 2);
            const name = (r) => r.innerText.split("\\n").find((s) => s.startsWith("Text"));
            const names = () => rows().map(name);
            const first = names();
            rows()[1].click();  // "back"
            await until(() => canvas.selectedIds().length === 1);
            const selected = [...canvas.selectedIds()];
            rows()[0].querySelector('button[aria-label="Lock"]').click();
            await until(() => canvas.nodes["front"].getAttr("locked"));
            const after = [...canvas.selectedIds()];
            const data = new DataTransfer();
            const [front, back] = rows();
            back.dispatchEvent(new DragEvent("dragstart", {bubbles: true, dataTransfer: data}));
            await wait(200);
            const r = front.getBoundingClientRect();
            const at = {bubbles: true, cancelable: true, dataTransfer: data,
                        clientX: r.x + 20, clientY: r.y + r.height * 0.2};
            front.dispatchEvent(new DragEvent("dragover", at));
            front.dispatchEvent(new DragEvent("drop", at));
            await until(() => canvas.scene.nodes.at(-1).id === "back");
            const order = canvas.scene.nodes.map((n) => n.id);
            return {first, selected, after, order, rows: names()};
            """
        ],
    )
    assert result == {
        "first": ['Text "front"', 'Text "back"'],
        "selected": ["back"],
        "after": ["back"],  # the lock button did not select its row
        "order": ["front", "back"],
        "rows": ['Text "back"', 'Text "front"'],
    }


def test_rulers_guides_and_arrow_keys_in_inches(serve, example, run_steps):
    """#241: chosen in the footer. The label stays in mm."""
    (result,) = run_steps(
        serve(example),
        [
            KEYS
            + """
            const drawn = () => {
              const texts = [], context = {};
              const c = new Proxy(context, {
                get: (t, k) => k === "fillText" ? (s) => texts.push(s) : t[k] || (() => {}),
                set: (t, k, v) => { t[k] = v; return true; },
              });
              canvas.drawRulers(c);
              return texts;
            };
            canvas.setZoomPercent(100);
            const mm = drawn();
            document.querySelector('[aria-label="Unit of lengths"]').click();
            await pause(400);
            [...document.querySelectorAll(".q-menu .q-item")]
              .find((i) => i.innerText.includes("Inches")).click();
            await pause(800);
            canvas.setZoomPercent(100);
            const inches = drawn();
            canvas.select(["part-number-text"]);
            await pause();
            press("ArrowRight", {shiftKey: true});
            await pause(600);
            const moved = canvas.scene.nodes.find((n) => n.id === "part-number-text").x;
            const v = canvas.viewState();
            await canvas.pointerDrag({x: 10, y: v.y + 20}, {x: v.x + 12.8 * v.zoom, y: v.y + 20});
            await pause(600);
            return {mm, inches, moved, guide: canvas.scene.guides.vertical};
            """,
        ],
    )
    assert result["mm"][-1] == "mm" and "20" in result["mm"]
    assert result["inches"][-1] == "in" and {"0", "1", "2"} <= set(result["inches"])
    assert "-0" not in result["inches"]
    assert abs(result["moved"] - (2 + 0.05 * 25.4)) < 1e-6
    (guide,) = result["guide"]
    assert abs(guide / 25.4 / 0.005 - round(guide / 25.4 / 0.005)) < 0.01  # on 0.005 in
