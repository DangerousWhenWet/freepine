// The label canvas. Draws the scene from Python: glyph outlines at positions computed by
// the Python text layout (ADR-0011), on Konva (ADR-0012). Model units are mm; the root
// group scales mm to CSS pixels.
//
// Editing: click selects, Shift-click adds or removes, drag moves, the transformer resizes
// and rotates. A completed gesture sends one "edit" event; Python applies it as a command
// and sends a new scene. A double-click enters a group; a click outside leaves it.
//
// A double-click also enters a table (ADR-0038). Then clicks and drags choose cells, a drag
// on a line changes a column or a row, and a text box over the cell edits its text. Events:
// "cells", "table-size", "cells-clear" and "cell-text".
//
// View: zoom (fit, or a fixed scale where 100 % is 96 CSS px per inch), pan with the wheel
// or the middle button, Ctrl+wheel zooms at the pointer. Rulers show the chosen unit from the label's
// top-left corner. Guides are dragged out of the rulers and back into them to remove them;
// changes send a "guides" event. Moves and resizes snap to the label, other elements and
// guides unless snapping is off or Alt is held. Zoom never changes the document.
//
// Shapes and lines come as draw operations from Python (render/geometry.py); Skia draws
// the same operations for PDF. A single selected line shows handles on its end points
// instead of the transformer box.
import Konva from "konva-esm";

const PAD = 24; // CSS px around the label
let zoomReports = 0; // numbers the "zoom" events: they can arrive in another order (#400)
const MIN_BOX = 4; // CSS px, smallest box the transformer allows
const RULER = 20; // CSS px, ruler width
const SNAP = 6; // CSS px, snap distance
const PX_PER_MM = 96 / 25.4; // CSS px per mm at 100 %
const ZOOM_STEPS = [10, 25, 50, 75, 100, 150, 200, 300, 400, 600, 800, 1200, 1600, 2400, 3200];
const NO_PRINT = "#8e24aa"; // the "Not printed" mark (ADR-0042)
const GUIDE = "#00acc1";
const PRINTABLE = "#ef6c00"; // edge of the area that prints (ADR-0021)
// The unit of the rulers when Python gives none (units.py). `mm`: the size of one unit.
// `nudge`: units per arrow key press, 10 times with Shift. `steps`: [labelled step, parts].
const MM = { suffix: "mm", mm: 1, nudge: 0.1, steps: [[1, 5], [2, 4], [5, 5], [10, 5], [20, 4],
  [50, 5], [100, 5], [200, 4], [500, 5], [1000, 5]] };

// Shortcuts that Python carries out: [ctrl, shift, key] -> action. Ctrl is Cmd on macOS.
const SHORTCUTS = [
  [false, false, "f4", "inspector"],
  [true, false, "z", "undo"], [true, true, "z", "redo"], [true, false, "y", "redo"],
  [true, false, "s", "save"], [true, true, "s", "save-as"],
  [true, false, "n", "new"], [true, false, "o", "open"],
  [true, false, "c", "copy"], [true, false, "x", "cut"], [true, false, "v", "paste"],
  [true, false, "d", "duplicate"],
  [true, false, "g", "group"], [true, true, "g", "ungroup"],
  [false, false, "delete", "delete"], [false, false, "backspace", "delete"],
  [true, false, "p", "print"], [true, true, "p", "preview"],
  [true, false, "]", "forward"], [true, false, "[", "backward"],
  [true, true, "]", "front"], [true, true, "[", "back"],
];
// Shortcuts that work while typing in a field too.
const ANYWHERE = new Set(["inspector", "save", "save-as", "print", "preview"]);
// Brackets by position, so Shift (which turns "]" into "}") and other layouts work.
const KEY_CODES = { BracketRight: "]", BracketLeft: "[" };
const SNAP_LINE = "#e91e63";
const HANDLE = 5; // CSS px, radius of a line end handle
const LINE_HIT = 10; // CSS px, width of a line's click area
const GRIP = 4; // CSS px, how near to a line of a table a drag moves it
const TYPE_DELAY = 120; // ms after the last key until the label shows typed text
let cellSessions = 0; // numbers the times that a cell is edited: each is one undo step

// Trace path commands from geometry.py: ["M", x, y], ["L", x, y], ["C", ...6], ["Z"].
function tracePath(c, commands) {
  c.beginPath();
  for (const cmd of commands) {
    if (cmd[0] === "M") c.moveTo(cmd[1], cmd[2]);
    else if (cmd[0] === "L") c.lineTo(cmd[1], cmd[2]);
    else if (cmd[0] === "C") c.bezierCurveTo(cmd[1], cmd[2], cmd[3], cmd[4], cmd[5], cmd[6]);
    else c.closePath();
  }
}

// One draw operation, the same way skia_output._draw_op draws it.
function drawOp(c, op) {
  c.save();
  if (op.clip) {
    tracePath(c, op.clip);
    c.clip();
  }
  if (op.path) {
    tracePath(c, op.path);
  } else if (op.segments) {
    c.beginPath();
    const s = op.segments;
    for (let i = 0; i < s.length; i += 4) {
      c.moveTo(s[i], s[i + 1]);
      c.lineTo(s[i + 2], s[i + 3]);
    }
  } else {
    c.beginPath();
    const d = op.dots, r = op.radius;
    for (let i = 0; i < d.length; i += 2) {
      c.moveTo(d[i] + r, d[i + 1]);
      c.arc(d[i], d[i + 1], r, 0, 2 * Math.PI);
    }
  }
  c.globalAlpha = op.opacity ?? 1;
  if (op.fill) {
    c.fillStyle = op.fill;
    c.fill();
  }
  if (op.stroke) {
    c.strokeStyle = op.stroke;
    c.lineWidth = op.width;
    c.lineCap = op.cap;
    c.lineJoin = op.join;
    c.miterLimit = 10;
    c.setLineDash(op.dash);
    c.stroke();
  }
  c.restore();
}

const ANCHORS = ["top-left", "top-center", "top-right", "middle-right", "middle-left",
  "bottom-left", "bottom-center", "bottom-right"];

export default {
  template: '<div tabindex="-1" style="width: 100%; height: 100%; overflow: hidden"></div>',
  props: { scene: Object, outlines: Object, ruler: Object },
  mounted() {
    this.paths = new Map();
    this.nodes = {};
    this.selected = []; // element IDs
    this.scopeId = null; // ID of the entered group, or null for the top level
    this.snapOn = true;
    this.entered = null; // ID of the entered table; it is also the one selected element
    this.cells = [0, 0, 0, 0]; // chosen cells: first row and column, last row and column
    this.anchor = this.far = [0, 0]; // the cell where the choice started, and its other end
    this.sizing = null; // the line that is dragged
    this.presses = []; // the cells of the last two presses
    this.cellEditor = null;
    const style = getComputedStyle(this.$el);
    const color = role => style.getPropertyValue("--ol-" + role).trim();
    this.palette = {
      handle: color("selection"), edge: color("tick"), paper: color("paper"),
      ruler: color("rail"), extent: color("line"), number: color("muted"),
    };
    this.altKey = false;
    this.stage = new Konva.Stage({ container: this.$el, width: 1, height: 1 });
    this.layer = new Konva.Layer();
    this.overlay = new Konva.Layer();
    this.stage.add(this.layer, this.overlay);
    this.guideGroup = new Konva.Group();
    this.snapGroup = new Konva.Group({ listening: false });
    this.rulers = new Konva.Shape({
      sceneFunc: (ctx) => this.drawRulers(ctx._context),
      hitFunc: (ctx, shape) => {
        const w = this.stage.width(), h = this.stage.height();
        ctx.beginPath();
        ctx.rect(0, 0, w, RULER);
        ctx.rect(0, 0, RULER, h);
        ctx.closePath();
        ctx.fillStrokeShape(shape);
      },
    });
    this.overlay.add(this.rulers);
    // The transformer is outside the scaled root, so its anchors keep their screen size.
    this.tr = new Konva.Transformer({
      anchorSize: 8, anchorStrokeWidth: 1.5, borderStrokeWidth: 1.5,
      anchorFill: this.palette.paper, anchorStroke: this.palette.handle,
      borderStroke: this.palette.handle, rotateAnchorOffset: 24,
      anchorStyleFunc: a => a.cornerRadius(a.hasName("rotater") ? 4 : 0),
      keepRatio: false,
      flipEnabled: false,
      ignoreStroke: true,
      rotationSnaps: [0, 90, 180, 270],
      rotationSnapTolerance: 4,
      boundBoxFunc: (oldBox, newBox) => {
        if (Math.abs(newBox.width) < MIN_BOX || Math.abs(newBox.height) < MIN_BOX) return oldBox;
        // Shift on one shape: equal width and height, so an ellipse becomes a circle.
        return this.shiftKey && this.oneShape() ? this.square(newBox) : newBox;
      },
      anchorDragBoundFunc: (oldPos, newPos) => this.snapAnchor(newPos),
    });
    this.tr.on("transformstart", () => this.collectTargets());
    this.tr.on("transformend", () => {
      this.clearSnapLines();
      this.gestureEnd();
    });
    this.stage.on("pointerdown", (ev) => this.onDown(ev));
    this.stage.on("dblclick dbltap", (ev) => this.onDouble(ev));
    this.stage.on("pointermove", () => this.showTableCursor());
    this.$el.addEventListener("wheel", (ev) => this.onWheel(ev), { passive: false });
    this.trackAlt = (ev) => {
      this.altKey = ev.altKey;
      this.shiftKey = ev.shiftKey;
    };
    this.onKey = (ev) => this.handleKey(ev);
    window.addEventListener("keydown", this.onKey);
    // Closing with unsaved changes: the desktop window asks through this event
    // (window_guard.py); a browser tab gets the browser's own question.
    this.onClose = () => this.$emit("close-requested");
    window.addEventListener("freepine-close", this.onClose);
    this.onUnload = (ev) => {
      if (document.title.includes(" \u2022")) {
        ev.preventDefault();
        ev.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", this.onUnload);
    window.addEventListener("pointermove", this.trackAlt, true);
    window.addEventListener("keydown", this.trackAlt, true);
    window.addEventListener("keyup", this.trackAlt, true);
    this.observer = new ResizeObserver(() => this.fit());
    this.observer.observe(this.$el);
    this.draw();
  },
  unmounted() {
    window.removeEventListener("keydown", this.onKey);
    window.removeEventListener("freepine-close", this.onClose);
    window.removeEventListener("beforeunload", this.onUnload);
    for (const type of ["pointermove", "keydown", "keyup"]) {
      window.removeEventListener(type, this.trackAlt, true);
    }
    this.observer.disconnect();
    this.stage.destroy();
  },
  watch: {
    scene() {
      this.draw();
    },
    ruler() {
      this.overlay.draw();
    },
  },
  methods: {
    unit() {
      return this.ruler || MM;
    },
    path(key) {
      let p = this.paths.get(key);
      if (!p) {
        p = new Path2D(this.outlines[key] || "");
        this.paths.set(key, p);
      }
      return p;
    },
    loadImage(src) {
      // One browser image per URL. The URL names the content, so it never changes.
      this.images = this.images || new Map();
      let img = this.images.get(src);
      if (!img) {
        img = new Image();
        img.addEventListener("load", () => this.layer.draw());
        img.src = src;
        this.images.set(src, img);
      }
      return img;
    },
    boxHit(w, h) {
      return function (ctx, shape) {
        ctx.beginPath();
        ctx.rect(0, 0, w, h);
        ctx.closePath();
        ctx.fillStrokeShape(shape);
      };
    },
    missingImage(n, common) {
      // A box with the reason. Its text is for the editor only: it does not print.
      return new Konva.Shape({
        ...common,
        width: n.w,
        height: n.h,
        stroke: "#c62828",
        strokeWidth: 1,
        strokeScaleEnabled: false,
        dash: [4, 3],
        sceneFunc(ctx, shape) {
          ctx.beginPath();
          ctx.rect(0, 0, n.w, n.h);
          ctx.closePath();
          const c = ctx._context;
          c.save();
          c.fillStyle = "#ffebee";
          c.fill();
          c.clip();
          const size = Math.min(2, n.h / 3);
          c.font = `${size}px sans-serif`;
          c.fillStyle = "#c62828";
          c.textBaseline = "top";
          let line = "", y = size * 0.3;
          for (const word of n.error.split(" ")) {
            const longer = line ? `${line} ${word}` : word;
            if (line && c.measureText(longer).width > n.w - size * 0.6) {
              c.fillText(line, size * 0.3, y);
              y += size * 1.2;
              line = word;
            } else {
              line = longer;
            }
          }
          c.fillText(line, size * 0.3, y);
          c.restore();
          ctx.beginPath();
          ctx.rect(0, 0, n.w, n.h);
          ctx.closePath();
          ctx.strokeShape(shape);
        },
        hitFunc: this.boxHit(n.w, n.h),
      });
    },
    build(n) {
      const common = { id: n.id, x: n.x, y: n.y, rotation: n.rotation, name: "element" };
      let node;
      if (n.type === "group") {
        node = new Konva.Group(common);
        for (const c of n.children) node.add(this.build(c));
      } else if (n.type === "barcode") {
        node = this.barcode(n, common);
      } else if (n.type === "image") {
        node = n.error
          ? this.missingImage(n, common)
          : new Konva.Image({ ...common, width: n.w, height: n.h, image: this.loadImage(n.src),
            hitFunc: this.boxHit(n.w, n.h) });
      } else if (n.type === "shape") {
        node = new Konva.Shape({
          ...common,
          width: n.w,
          height: n.h,
          sceneFunc(ctx) {
            for (const op of n.ops) drawOp(ctx._context, op);
          },
          hitFunc: this.boxHit(n.w, n.h),
        });
      } else if (n.type === "table") {
        const typed = (cell) => this.cellEditor && this.cellEditor.id === n.id
          && this.cellEditor.name === cell.name; // the text box shows this text
        const cells = n.cells.map((cell) => ({ ...cell,
          glyphs: cell.glyphs.map(([key, x, y, scale, color]) => [this.path(key), x, y, scale, color]) }));
        node = new Konva.Shape({
          ...common,
          width: n.w,
          height: n.h,
          sceneFunc(ctx) {
            const c = ctx._context;
            for (const cell of cells) {
              c.save();
              c.translate(cell.x, cell.y);
              c.beginPath();
              c.rect(0, 0, cell.w, cell.h);
              c.clip();
              for (const op of cell.ops) drawOp(c, op);
              for (const [p, x, y, scale, color] of typed(cell) ? [] : cell.glyphs) {
                c.save();
                c.translate(x, y);
                c.scale(scale, scale);
                c.fillStyle = color;
                c.fill(p);
                c.restore();
              }
              c.restore();
            }
            for (const op of n.ops) drawOp(c, op);
          },
          hitFunc: this.boxHit(n.w, n.h),
        });
      } else if (n.type === "line") {
        node = new Konva.Shape({
          ...common,
          stroke: "black", // for the click area only; sceneFunc draws the line
          strokeWidth: LINE_HIT,
          strokeScaleEnabled: false,
          sceneFunc(ctx) {
            for (const op of n.ops) drawOp(ctx._context, op);
          },
          hitFunc(ctx, shape) {
            ctx.beginPath();
            ctx.moveTo(0, 0);
            ctx.lineTo(n.dx, n.dy);
            ctx.strokeShape(shape);
          },
        });
        node.setAttr("end", { x: n.dx, y: n.dy });
        node.getSelfRect = () => ({ x: Math.min(0, n.dx), y: Math.min(0, n.dy),
          width: Math.abs(n.dx), height: Math.abs(n.dy) });
        node.on("dragmove", () => this.placeLineHandles());
      } else {
        const glyphs = n.glyphs.map(([key, x, y, scale, color]) => [this.path(key), x, y, scale, color]);
        const missing = Boolean(n.missing); // a font is not installed (#103): editor only
        node = new Konva.Shape({
          ...common,
          width: n.w,
          height: n.h,
          sceneFunc(ctx) {
            const c = ctx._context;
            if (missing) {
              const px = 1 / Math.abs(this.getAbsoluteScale().x); // one screen pixel
              c.save();
              c.fillStyle = "#ffebee";
              c.fillRect(0, 0, n.w, n.h);
              c.strokeStyle = "#c62828";
              c.lineWidth = px;
              c.setLineDash([4 * px, 3 * px]);
              c.strokeRect(0, 0, n.w, n.h);
              c.restore();
            }
            for (const [p, x, y, scale, color] of glyphs) {
              c.save();
              c.translate(x, y);
              c.scale(scale, scale);
              c.fillStyle = color;
              c.fill(p);
              c.restore();
            }
          },
          hitFunc: this.boxHit(n.w, n.h),
        });
      }
      node.setAttr("kind", n.type);
      if (n.hidden) this.markHidden(node); // its condition is false (ADR-0040)
      if (n.noPrint) this.markNoPrint(node); // ADR-0042
      if (n.locked) this.markLocked(node);
      node.dragBoundFunc((pos) => this.snapDrag(node, pos));
      node.on("dragstart", (ev) => {
        if (ev.target !== node) return;
        this.collectTargets();
        // Konva moves the selected nodes in sequence. Measure the whole box
        // once, before any of its nodes move, so they snap by the same delta.
        if (this.selected.length > 1 && !this.dragOrigin) {
          this.dragOrigin = {
            leader: node, box: this.selectionRect(),
            positions: new Map(this.selected.map(id => [id, this.nodes[id].absolutePosition()])),
          };
        }
      });
      node.on("dragend", (ev) => {
        if (ev.target !== node) return;
        this.clearSnapLines();
        this.gestureEnd();
      });
      this.nodes[n.id] = node;
      return node;
    },
    decorate(node, draw) {
      // Draw `draw(c, rect, px)` over a node in its own coordinates, so that it follows
      // zoom, moves and rotation. A group gets a child shape for it.
      const outline = function (c, rect) {
        const px = 1 / Math.abs(this.getAbsoluteScale().x); // one screen pixel
        c.save();
        draw(c, rect, px);
        c.restore();
      };
      if (node instanceof Konva.Group) {
        const mark = new Konva.Shape({
          listening: false,
          name: "mark",
          sceneFunc(ctx) {
            const kids = node.getChildren((k) => !k.hasName("mark"));
            if (!kids.length) return;
            const boxes = kids.map((k) => k.getClientRect({ relativeTo: node, skipShadow: true }));
            const x = Math.min(...boxes.map((b) => b.x)), y = Math.min(...boxes.map((b) => b.y));
            const r = { x, y, width: Math.max(...boxes.map((b) => b.x + b.width)) - x,
              height: Math.max(...boxes.map((b) => b.y + b.height)) - y };
            outline.call(this, ctx._context, r);
          },
        });
        node.add(mark);
        return;
      }
      const before = node.getSceneFunc();
      node.sceneFunc(function (ctx, shape) {
        before.call(this, ctx, shape);
        outline.call(this, ctx._context, this.getSelfRect());
      });
    },
    markHidden(node) {
      // Its condition is false (ADR-0040): faded, with a dashed outline. It does not print
      // for this record, but it can still be selected.
      node.opacity(0.35);
      node.setAttr("hiddenByCondition", true);
      this.decorate(node, (c, r, px) => {
        c.strokeStyle = "#455a64";
        c.lineWidth = px;
        c.setLineDash([4 * px, 3 * px]);
        c.strokeRect(r.x, r.y, r.width, r.height);
      });
    },
    markNoPrint(node) {
      // "Do not print" (ADR-0042): shown for alignment, with a dotted outline and a note.
      node.setAttr("noPrint", true);
      this.decorate(node, (c, r, px) => {
        c.strokeStyle = NO_PRINT;
        c.fillStyle = NO_PRINT;
        c.lineWidth = px;
        c.setLineDash([1.5 * px, 2.5 * px]);
        c.strokeRect(r.x, r.y, r.width, r.height);
        c.font = `${10 * px}px sans-serif`;
        c.fillText("Not printed", r.x, r.y - 4 * px);
      });
    },
    markLocked(node) {
      // Locked (ADR-0042): a click goes to the element below; selected from the layers
      // panel or after Select it shows a lock box without handles.
      node.setAttr("locked", true);
      node.listening(false);
      this.decorate(node, (c, r, px) => {
        if (!node.getAttr("lockShown")) return;
        c.strokeStyle = this.palette.handle;
        c.fillStyle = this.palette.handle;
        c.lineWidth = 1.5 * px;
        c.setLineDash([5 * px, 3 * px]);
        c.strokeRect(r.x, r.y, r.width, r.height);
        c.font = `${11 * px}px sans-serif`;
        c.fillText("Locked", r.x, r.y - 4 * px);
      });
    },
    barcode(n, common) {
      if (n.error) {
        // Editor only: a marked box with the size of a placeholder symbol.
        return new Konva.Rect({ ...common, width: n.w, height: n.h, fill: "#ffebee",
          stroke: "#c62828", strokeWidth: 1, strokeScaleEnabled: false, dash: [4, 3] });
      }
      // One path for all bars and modules, so adjacent modules have no seams.
      const p = new Path2D();
      const m = n.module, q = n.quiet;
      for (const [x, y, w, h] of n.bars) p.rect((q + x) * m, (q + y) * m, w * m, h * m);
      const glyphs = n.glyphs.map(([key, x, y, scale, color]) => [this.path(key), x, y, scale, color]);
      return new Konva.Shape({
        ...common,
        width: n.w,
        height: n.h,
        sceneFunc(ctx) {
          const c = ctx._context;
          c.fillStyle = "black";
          c.fill(p);
          for (const [g, x, y, scale, color] of glyphs) { // the readable line of 1D symbols
            c.save();
            c.translate(x, y);
            c.scale(scale, scale);
            c.fillStyle = color;
            c.fill(g);
            c.restore();
          }
        },
        hitFunc: this.boxHit(n.w, n.h),
      });
    },
    draw() {
      this.tr.nodes([]);
      this.tr.remove();
      this.layer.destroyChildren();
      this.lineHandles = this.linePreview = null; // destroyed with the layer's children
      this.nodes = {};
      const s = this.scene;
      if (!s) return;
      this.root = new Konva.Group();
      this.paper = new Konva.Rect({ width: s.w, height: s.h, cornerRadius: s.r || 0, fill: "white",
        stroke: this.palette.edge, shadowColor: this.palette.number, shadowOpacity: 0.18,
        shadowOffsetY: 0.28, shadowBlur: 0.6,
        strokeWidth: 1, strokeScaleEnabled: false });
      this.root.add(this.paper);
      for (const n of s.nodes) this.root.add(this.build(n));
      const marks = new Konva.Shape({ listening: false,
        sceneFunc: (ctx) => this.drawCellMarks(ctx._context) });
      this.layer.add(this.root, marks, this.guideGroup, this.snapGroup, this.tr);
      if (this.entered && !this.table()) this.forgetTable();
      if (this.scopeId && !this.nodes[this.scopeId]) this.scopeId = null;
      this.applyScope();
      this.select(this.selected.filter((id) => this.nodes[id]), false);
      if (this.view) {
        this.root.scale({ x: this.view.zoom, y: this.view.zoom });
        this.root.position({ x: this.view.x, y: this.view.y });
      }
      this.fit();
    },
    fit(force = false) {
      const w = this.$el.clientWidth, h = this.$el.clientHeight;
      if (!w || !h) return;
      this.stage.size({ width: w, height: h });
      const s = this.scene;
      if (s && this.root && (force || !this.view || this.view.mode === "fit")) {
        const zoom = Math.max(0.1, Math.min((w - RULER - 2 * PAD) / s.w, (h - RULER - 2 * PAD) / s.h));
        this.setView(zoom, RULER + (w - RULER - s.w * zoom) / 2, RULER + (h - RULER - s.h * zoom) / 2, "fit");
        return;
      }
      this.redrawView();
    },
    setView(zoom, x, y, mode = "fixed") {
      const changed = !this.view || this.view.mode !== mode || Math.abs(this.view.zoom - zoom) > 1e-9;
      this.view = { zoom, x, y, mode };
      if (this.root) {
        this.root.scale({ x: zoom, y: zoom });
        this.root.position({ x, y });
      }
      this.redrawView();
      if (changed) {
        this.$emit("zoom", { percent: this.zoomPercent(), fit: mode === "fit",
          number: ++zoomReports });
      }
    },
    redrawView() {
      this.drawGuides();
      this.tr.forceUpdate();
      this.placeLineHandles();
      this.placeCellEditor();
      // Draw now, not at the next frame: hit tests use the drawn hit canvas, and a click
      // right after a new scene must find the new shapes.
      this.layer.draw();
      this.overlay.draw();
    },

    // ---- zoom and pan
    zoomPercent() {
      return this.view ? (100 * this.view.zoom) / PX_PER_MM : 100;
    },
    zoomAt(zoom, point) {
      // Keep the label point under `point` (stage coordinates) in place.
      if (!this.view) return;
      zoom = Math.min(Math.max(zoom, (ZOOM_STEPS[0] / 100) * PX_PER_MM),
        (ZOOM_STEPS[ZOOM_STEPS.length - 1] / 100) * PX_PER_MM);
      const p = point || { x: (RULER + this.stage.width()) / 2, y: (RULER + this.stage.height()) / 2 };
      const mx = (p.x - this.view.x) / this.view.zoom, my = (p.y - this.view.y) / this.view.zoom;
      this.setView(zoom, p.x - mx * zoom, p.y - my * zoom);
    },
    setZoomPercent(percent) {
      this.zoomAt((percent / 100) * PX_PER_MM);
    },
    zoomStep(direction) {
      const now = this.zoomPercent();
      const next = direction > 0
        ? ZOOM_STEPS.find((z) => z > now + 0.5)
        : [...ZOOM_STEPS].reverse().find((z) => z < now - 0.5);
      if (next) this.setZoomPercent(next);
    },
    fitView() {
      this.fit(true);
    },
    panBy(dx, dy) {
      if (!this.view) return;
      this.setView(this.view.zoom, this.view.x + dx, this.view.y + dy);
    },
    onWheel(ev) {
      ev.preventDefault();
      const r = this.stage.content.getBoundingClientRect();
      if (ev.ctrlKey || ev.metaKey) {
        const factor = Math.pow(1.0015, -ev.deltaY);
        this.zoomAt(this.view.zoom * factor, { x: ev.clientX - r.left, y: ev.clientY - r.top });
      } else if (ev.shiftKey) {
        this.panBy(-ev.deltaY, -ev.deltaX);
      } else {
        this.panBy(-ev.deltaX, -ev.deltaY);
      }
    },
    startPan(ev) {
      let last = { x: ev.clientX, y: ev.clientY };
      const move = (e) => {
        this.panBy(e.clientX - last.x, e.clientY - last.y);
        last = { x: e.clientX, y: e.clientY };
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    },

    // ---- rulers
    rulerStep() {
      // The labelled step in the shown unit: at least 50 CSS px apart.
      const { steps, mm } = this.unit();
      const [major, parts] = steps.find(([s]) => s * mm * this.view.zoom >= 50)
        || steps[steps.length - 1];
      return { major, minor: major / parts };
    },
    drawRulers(c) {
      if (!this.view) return;
      const w = this.stage.width(), h = this.stage.height();
      const { zoom, x: ox, y: oy } = this.view;
      const { suffix, mm } = this.unit();
      const scale = zoom * mm; // CSS px per shown unit
      const { major, minor } = this.rulerStep();
      const text = (at) => String(Number(at.toFixed(4)) + 0); // + 0: no "-0"
      c.save();
      c.fillStyle = this.palette.ruler;
      c.fillRect(0, 0, w, RULER);
      c.fillRect(0, 0, RULER, h);
      c.fillStyle = this.palette.extent;
      if (this.scene) {
        c.fillRect(ox, RULER - 3, this.scene.w * zoom, 3); // the label's extent
        c.fillRect(RULER - 3, oy, 3, this.scene.h * zoom);
      }
      c.strokeStyle = this.palette.edge;
      c.fillStyle = this.palette.number;
      c.font = "10px sans-serif";
      c.lineWidth = 1;
      c.beginPath();
      const first = (start) => Math.floor(-start / scale / minor) * minor;
      for (let at = first(ox - RULER); ox + at * scale < w; at += minor) {
        const px = Math.round(ox + at * scale) + 0.5;
        if (px < RULER) continue;
        const isMajor = Math.abs(at / major - Math.round(at / major)) < 1e-6;
        c.moveTo(px, RULER);
        c.lineTo(px, isMajor ? 2 : RULER - 5);
        if (isMajor) c.fillText(text(at), px + 2, 10);
      }
      for (let at = first(oy - RULER); oy + at * scale < h; at += minor) {
        const py = Math.round(oy + at * scale) + 0.5;
        if (py < RULER) continue;
        const isMajor = Math.abs(at / major - Math.round(at / major)) < 1e-6;
        c.moveTo(RULER, py);
        c.lineTo(isMajor ? 2 : RULER - 5, py);
        if (isMajor) {
          c.save();
          c.translate(10, py + 2);
          c.rotate(-Math.PI / 2);
          c.textAlign = "right";
          c.fillText(text(at), 0, 0);
          c.restore();
        }
      }
      c.moveTo(0, RULER + 0.5);
      c.lineTo(w, RULER + 0.5);
      c.moveTo(RULER + 0.5, 0);
      c.lineTo(RULER + 0.5, h);
      c.stroke();
      c.fillStyle = this.palette.ruler;
      c.fillRect(0, 0, RULER, RULER);
      c.fillStyle = this.palette.number;
      c.font = "9px sans-serif";
      c.fillText(suffix, 2, 13, RULER - 3);
      c.restore();
    },

    // ---- guides
    guides() {
      const g = (this.scene && this.scene.guides) || {};
      return { vertical: [...(g.vertical || [])], horizontal: [...(g.horizontal || [])] };
    },
    drawGuides() {
      this.guideGroup.destroyChildren();
      if (!this.view) return;
      const w = this.stage.width(), h = this.stage.height();
      const g = this.guides();
      const line = (axis, index, mm) => {
        const pos = axis === "vertical" ? this.view.x + mm * this.view.zoom : this.view.y + mm * this.view.zoom;
        const points = axis === "vertical" ? [pos, RULER, pos, h] : [RULER, pos, w, pos];
        const l = new Konva.Line({ points, stroke: GUIDE, strokeWidth: 1, hitStrokeWidth: 7,
          name: "guide" });
        l.setAttr("axis", axis);
        l.setAttr("index", index);
        this.guideGroup.add(l);
      };
      g.vertical.forEach((mm, i) => line("vertical", i, mm));
      g.horizontal.forEach((mm, i) => line("horizontal", i, mm));
      this.drawPrintable();
    },
    // The edge of the printable area: a dashed line on each side that has a margin.
    drawPrintable() {
      const p = this.scene && this.scene.printable;
      if (!p || !this.view) return;
      const { zoom, x, y } = this.view;
      const left = x + p.x * zoom, top = y + p.y * zoom;
      const right = left + p.w * zoom, bottom = top + p.h * zoom;
      const edges = [
        [p.sides[0], [left, top, left, bottom]],
        [p.sides[1], [left, top, right, top]],
        [p.sides[2], [right, top, right, bottom]],
        [p.sides[3], [left, bottom, right, bottom]],
      ];
      for (const [shown, points] of edges) {
        if (!shown) continue;
        this.guideGroup.add(new Konva.Line({ points, stroke: PRINTABLE, strokeWidth: 1, dash: [5, 4],
          listening: false, name: "printable" }));
      }
    },
    startGuide(axis, index) {
      // Drag a new guide out of a ruler (index null) or move an existing one.
      const r = this.stage.content.getBoundingClientRect();
      const temp = new Konva.Line({ stroke: GUIDE, strokeWidth: 1, dash: [4, 3], listening: false });
      this.snapGroup.add(temp);
      const grid = this.unit().nudge * this.unit().mm; // a guide stops at round values
      const at = (e) => {
        const x = e.clientX - r.left, y = e.clientY - r.top;
        const mm = axis === "vertical" ? (x - this.view.x) / this.view.zoom : (y - this.view.y) / this.view.zoom;
        const inRuler = axis === "vertical" ? x < RULER : y < RULER;
        return { mm: Number((Math.round(mm / grid) * grid).toFixed(4)), inRuler };
      };
      const show = (e) => {
        const { mm } = at(e);
        const w = this.stage.width(), h = this.stage.height();
        const pos = axis === "vertical" ? this.view.x + mm * this.view.zoom : this.view.y + mm * this.view.zoom;
        temp.points(axis === "vertical" ? [pos, RULER, pos, h] : [RULER, pos, w, pos]);
        this.layer.batchDraw();
      };
      const up = (e) => {
        window.removeEventListener("pointermove", show);
        window.removeEventListener("pointerup", up);
        temp.destroy();
        const { mm, inRuler } = at(e);
        const g = this.guides();
        const list = g[axis];
        if (index !== null) list.splice(index, 1);
        if (!inRuler) list.push(mm);
        if (index === null && inRuler) {
          this.layer.batchDraw();
          return; // dragged back into the ruler: nothing
        }
        this.scene.guides = g; // show at once; Python confirms with a new scene
        this.drawGuides();
        this.layer.draw();
        this.$emit("guides", g);
      };
      window.addEventListener("pointermove", show);
      window.addEventListener("pointerup", up);
    },

    // ---- snapping
    setSnap(on) {
      this.snapOn = on;
    },
    collectTargets() {
      // Snap lines in stage coordinates: the label, the guides, the printable area, and the
      // other elements of the current scope.
      const xs = [], ys = [];
      if (this.view && this.scene) {
        const { zoom, x, y } = this.view;
        xs.push(x, x + (this.scene.w * zoom) / 2, x + this.scene.w * zoom);
        ys.push(y, y + (this.scene.h * zoom) / 2, y + this.scene.h * zoom);
        const g = this.guides();
        for (const mm of g.vertical) xs.push(x + mm * zoom);
        for (const mm of g.horizontal) ys.push(y + mm * zoom);
        const p = this.scene.printable;
        if (p) {
          xs.push(x + p.x * zoom, x + (p.x + p.w) * zoom);
          ys.push(y + p.y * zoom, y + (p.y + p.h) * zoom);
        }
      }
      const scope = this.scopeNode();
      for (const node of scope.getChildren()) {
        if (!node.id() || this.selected.includes(node.id())) continue;
        const b = node.getClientRect({ skipShadow: true, skipStroke: true });
        xs.push(b.x, b.x + b.width / 2, b.x + b.width);
        ys.push(b.y, b.y + b.height / 2, b.y + b.height);
      }
      this.targets = { xs, ys };
    },
    nearest(values, targets) {
      // The smallest move that puts one of `values` on a target, within the snap distance.
      let best = null;
      for (const v of values) {
        for (const t of targets) {
          const d = t - v;
          if (Math.abs(d) <= SNAP && (best === null || Math.abs(d) < Math.abs(best.delta))) {
            best = { delta: d, at: t };
          }
        }
      }
      return best;
    },
    snapping() {
      return this.snapOn && !this.altKey && this.targets;
    },
    selectionRect() {
      const rects = this.selected.map((id) => this.nodes[id]).filter(Boolean)
        .map((n) => n.getClientRect({ skipShadow: true, skipStroke: true }));
      if (!rects.length) return null;
      const x0 = Math.min(...rects.map((b) => b.x)), y0 = Math.min(...rects.map((b) => b.y));
      const x1 = Math.max(...rects.map((b) => b.x + b.width)), y1 = Math.max(...rects.map((b) => b.y + b.height));
      return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
    },
    snapDrag(node, pos) {
      // Konva starts a follower on the first dragmove. Its pointer offset
      // can already include a snap. Mirror the leading node instead.
      const drag = this.dragOrigin;
      if (drag && node !== drag.leader && drag.positions.has(node.id())) {
        const start = drag.positions.get(node.id());
        const origin = drag.positions.get(drag.leader.id());
        const current = drag.leader.absolutePosition();
        return { x: start.x + current.x - origin.x, y: start.y + current.y - origin.y };
      }
      if (!this.snapping()) {
        this.showSnapLines(null, null);
        return pos;
      }
      const now = this.dragOrigin?.positions.get(node.id()) || node.absolutePosition();
      const box = this.dragOrigin?.box || node.getClientRect({ skipShadow: true, skipStroke: true });
      if (!box) return pos;
      const dx = pos.x - now.x, dy = pos.y - now.y;
      const left = box.x + dx, top = box.y + dy;
      const sx = this.nearest([left, left + box.width / 2, left + box.width], this.targets.xs);
      const sy = this.nearest([top, top + box.height / 2, top + box.height], this.targets.ys);
      this.showSnapLines(sx && sx.at, sy && sy.at);
      return { x: pos.x + (sx ? sx.delta : 0), y: pos.y + (sy ? sy.delta : 0) };
    },
    snapAnchor(pos) {
      // Resize: only for unrotated selections, so an anchor moves along the axes.
      const name = this.tr.getActiveAnchor() || "";
      if (!this.snapping() || Math.abs(this.tr.rotation() % 90) > 0.01 || name === "rotater") {
        this.showSnapLines(null, null);
        return pos;
      }
      const sx = /left|right/.test(name) ? this.nearest([pos.x], this.targets.xs) : null;
      const sy = /top|bottom/.test(name) ? this.nearest([pos.y], this.targets.ys) : null;
      this.showSnapLines(sx && sx.at, sy && sy.at);
      return { x: pos.x + (sx ? sx.delta : 0), y: pos.y + (sy ? sy.delta : 0) };
    },
    showSnapLines(x, y) {
      this.snapGroup.find(".snap").forEach((l) => l.destroy());
      const w = this.stage.width(), h = this.stage.height();
      if (x !== null && x !== undefined) {
        this.snapGroup.add(new Konva.Line({ points: [x, RULER, x, h], stroke: SNAP_LINE, strokeWidth: 1, name: "snap" }));
      }
      if (y !== null && y !== undefined) {
        this.snapGroup.add(new Konva.Line({ points: [RULER, y, w, y], stroke: SNAP_LINE, strokeWidth: 1, name: "snap" }));
      }
    },
    clearSnapLines() {
      this.snapGroup.find(".snap").forEach((l) => l.destroy());
      this.targets = null;
      this.dragOrigin = null;
      this.layer.batchDraw();
    },

    // ---- selection and scope
    scopeNode() {
      return this.scopeId ? this.nodes[this.scopeId] : this.root;
    },
    applyScope() {
      const scope = this.scopeNode();
      for (const n of Object.values(this.nodes)) {
        n.draggable(n.getParent() === scope && !n.getAttr("locked") && n.id() !== this.entered);
      }
    },
    scopeChild(target) {
      // the ancestor of target that is a direct child of the current scope
      const scope = this.scopeNode();
      let n = target;
      while (n && n.getParent() !== scope) n = n.getParent();
      return n && n.id() && this.nodes[n.id()] === n ? n : null;
    },
    select(ids, emit = true) {
      const changed = ids.join() !== this.selected.join();
      this.selected = ids;
      if (this.entered && ids.join() !== this.entered) this.forgetTable();
      for (const n of Object.values(this.nodes)) {
        if (n.getAttr("locked")) n.setAttr("lockShown", ids.includes(n.id()));
      }
      // A locked element is selected without handles (ADR-0042).
      const nodes = ids.map((id) => this.nodes[id]).filter((n) => n && !n.getAttr("locked"));
      // Barcodes keep their module size, so they only move and rotate. A group resize
      // resizes its children in Python (ADR-0013). A line is changed at its end points.
      const fixed = ["barcode", "line"];
      const resizable = nodes.length > 0 && nodes.every((n) => !fixed.includes(n.getAttr("kind")));
      this.tr.enabledAnchors(resizable ? ANCHORS : []);
      const oneLine = nodes.length === 1 && nodes[0].getAttr("kind") === "line";
      // One image keeps its aspect ratio at the corners; Shift frees it. Sides stretch.
      const oneImage = nodes.length === 1 && nodes[0].getAttr("kind") === "image";
      this.tr.keepRatio(oneImage);
      this.tr.shiftBehavior(oneImage ? "inverted" : "default");
      this.tr.nodes(oneLine || this.entered ? [] : nodes);
      this.showLineHandles(oneLine ? nodes[0] : null);
      this.layer.draw(); // now: the hit canvas must have the new anchors and handles
      if (emit && changed) this.$emit("select", { ids, scope: this.scopeId });
    },
    onDown(ev) {
      // A pointer selection returns keyboard control to the canvas.
      if (ev.evt.button === 0) this.$el.focus({ preventScroll: true });
      if (ev.evt.button === 1) {
        ev.evt.preventDefault();
        this.startPan(ev.evt);
        return;
      }
      if (ev.target === this.rulers) {
        const r = this.stage.content.getBoundingClientRect();
        const inTop = ev.evt.clientY - r.top < RULER;
        const inLeft = ev.evt.clientX - r.left < RULER;
        if (inTop !== inLeft) this.startGuide(inTop ? "horizontal" : "vertical", null);
        return;
      }
      if (ev.target.hasName("guide")) {
        this.startGuide(ev.target.getAttr("axis"), ev.target.getAttr("index"));
        return;
      }
      if (ev.target.findAncestor((a) => a === this.tr)) return; // a transformer handle
      if (ev.target.hasName("line-handle")) return;
      if (this.entered && ev.evt.button === 0 && this.tableDown(ev)) return;
      let n = this.scopeChild(ev.target);
      if (!n && this.scopeId && ev.target !== this.stage && ev.target !== this.paper) {
        // clicked an element outside the entered group: leave the group
        this.scopeId = null;
        this.applyScope();
        n = this.scopeChild(ev.target);
      }
      if (!n) {
        if (this.scopeId) {
          this.scopeId = null;
          this.applyScope();
        }
        this.select([]);
        return;
      }
      const id = n.id();
      if (ev.evt.shiftKey) {
        this.select(this.selected.includes(id) ? this.selected.filter((x) => x !== id) : [...this.selected, id]);
      } else if (!this.selected.includes(id)) {
        this.select([id]);
      }
    },
    onDouble(ev) {
      const n = this.scopeChild(ev.target);
      if (n && n.getAttr("kind") === "group") {
        this.scopeId = n.id();
        this.applyScope();
        this.select([]);
      } else if (n && n.id() === this.entered) {
        // Two quick clicks on different cells also arrive here: they only choose cells.
        const [before, now] = this.presses;
        if (before && before === now && !ev.evt?.shiftKey && !this.lineAt(this.tablePointer())) this.editCell();
      } else if (n && n.getAttr("kind") === "table" && !n.getAttr("locked")) {
        this.enterTable(n.id(), this.tablePointer(n.id()));
      }
    },

    // ---- tables
    table(id = this.entered) {
      // The columns, rows and texts of a table, from Python (tables.canvas_tables).
      return (id && this.nodes[id] && this.scene.tables && this.scene.tables[id]) || null;
    },
    edges(sizes) {
      const found = [0];
      for (const size of sizes) found.push(found[found.length - 1] + size);
      return found;
    },
    tablePoint(x, y, id = this.entered) {
      return this.nodes[id].getAbsoluteTransform().copy().invert().point({ x, y });
    },
    tablePointer(id = this.entered) {
      const { x, y } = this.stage.getPointerPosition();
      return this.tablePoint(x, y, id);
    },
    cellAt(p, id = this.entered) {
      const { columns, rows } = this.table(id);
      const index = (sizes, at) => {
        const found = this.edges(sizes).slice(1).findIndex((edge) => at < edge);
        return found < 0 ? sizes.length - 1 : found;
      };
      return [index(rows, p.y), index(columns, p.x)];
    },
    wholeCells([a, b, c, d]) {
      // With all of every merged cell, inside the table: as tables.whole in Python.
      const { columns, rows, cells } = this.table();
      const lastRow = rows.length - 1, lastColumn = columns.length - 1;
      let block = [Math.min(a, lastRow), Math.min(b, lastColumn),
        Math.min(c, lastRow), Math.min(d, lastColumn)];
      for (let before = null; before !== block.join();) {
        before = block.join();
        for (const { block: m } of cells) {
          if (m[0] <= block[2] && m[2] >= block[0] && m[1] <= block[3] && m[3] >= block[1]) {
            block = [Math.min(block[0], m[0]), Math.min(block[1], m[1]),
              Math.max(block[2], m[2]), Math.max(block[3], m[3])];
          }
        }
      }
      return block;
    },
    between(a, b) {
      return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
    },
    chosenCells() {
      return this.wholeCells(this.cells);
    },
    chooseCells(anchor, far = anchor) {
      this.anchor = anchor;
      this.far = far;
      const block = this.wholeCells(this.between(anchor, far));
      const changed = block.join() !== this.cells.join();
      this.cells = block;
      this.layer.draw();
      if (changed) this.$emit("cells", { id: this.entered, block });
    },
    enterTable(id, p = null) {
      this.select([id]);
      this.entered = id;
      this.presses = [];
      this.cells = []; // so that the first choice is always sent
      this.applyScope();
      this.select([id], false); // without handles
      this.chooseCells(p ? this.cellAt(p) : [0, 0]);
    },
    showCells(id, block, enter) {
      // From Python: the inspector chose cells. A new scene can still be on its way.
      const node = this.nodes[id];
      if (this.entered !== id) {
        if (!enter || !node || node.getAttr("locked") || this.selected.join() !== id) return;
        this.entered = id;
        this.applyScope();
        this.select([id], false);
      }
      this.cells = block;
      this.anchor = [block[0], block[1]];
      this.far = [block[2], block[3]];
      this.layer.draw();
    },
    forgetTable() {
      this.closeCellEditor(false);
      this.entered = this.sizing = null;
      this.$el.style.cursor = "";
      this.applyScope();
    },
    leaveTable() {
      const ids = this.selected;
      this.forgetTable();
      this.select(ids, false); // the table stays selected, with its handles
    },
    blockBox([top, left, bottom, right]) {
      const { columns, rows } = this.table();
      const xs = this.edges(columns), ys = this.edges(rows);
      return { x: xs[left], y: ys[top], w: xs[right + 1] - xs[left], h: ys[bottom + 1] - ys[top] };
    },
    drawCellMarks(c) {
      if (!this.table()) return;
      const t = this.nodes[this.entered].getAbsoluteTransform();
      const trace = (points) => {
        c.beginPath();
        points.map(([x, y]) => t.point({ x, y })).forEach((p, i) => (i ? c.lineTo(p.x, p.y) : c.moveTo(p.x, p.y)));
      };
      const corners = ({ x, y, w, h }) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
      const { columns, rows } = this.table();
      const all = this.blockBox([0, 0, rows.length - 1, columns.length - 1]);
      c.save();
      c.strokeStyle = c.fillStyle = this.palette.handle;
      c.lineWidth = 1;
      c.setLineDash([4, 3]);
      trace(corners(all));
      c.closePath();
      c.stroke();
      c.setLineDash([]);
      trace(corners(this.blockBox(this.chosenCells())));
      c.closePath();
      c.globalAlpha = 0.14;
      c.fill();
      c.globalAlpha = 1;
      c.lineWidth = 2;
      c.stroke();
      if (this.sizing) {
        const at = this.sizing.at;
        trace(this.sizing.axis === "column" ? [[at, 0], [at, all.h]] : [[0, at], [all.w, at]]);
        c.stroke();
      }
      c.restore();
    },
    lineAt(p) {
      // The line after a column or a row at a point, also the outer right and bottom one.
      const { columns, rows } = this.table();
      const near = GRIP / this.nodes[this.entered].getAbsoluteScale().x;
      const [row, column] = this.cellAt(p);
      const find = (axis, sizes, at, other, length) => {
        if (other < -near || other > length + near) return null;
        const edges = this.edges(sizes);
        // From the end: a very small column can still be made larger.
        for (let i = sizes.length; i > 0; i--) {
          if (Math.abs(at - edges[i]) > near) continue;
          const cell = axis === "column" ? [row, i - 1] : [i - 1, column];
          const block = this.wholeCells([...cell, ...cell]);
          if (block[axis === "column" ? 3 : 2] !== i - 1) continue; // inside a merged cell
          return { axis, index: i - 1, start: edges[i - 1], at: edges[i], from: edges[i] };
        }
        return null;
      };
      const box = this.blockBox([0, 0, rows.length - 1, columns.length - 1]);
      return find("column", columns, p.x, p.y, box.h) || find("row", rows, p.y, p.x, box.w);
    },
    showTableCursor() {
      if (!this.table() || this.sizing || !this.stage.getPointerPosition()) return;
      const line = this.lineAt(this.tablePointer());
      const turned = Math.round(this.nodes[this.entered].getAbsoluteRotation() / 90) % 2 !== 0;
      this.$el.style.cursor = !line ? ""
        : (line.axis === "column") !== turned ? "col-resize" : "row-resize";
    },
    tableDown(ev) {
      // A press in the entered table: drag a line, or choose cells. False: outside it.
      if (!this.table()) return false;
      const p = this.tablePointer();
      const line = this.lineAt(p);
      if (!line && ev.target !== this.nodes[this.entered]) return false;
      const content = this.stage.content.getBoundingClientRect();
      const local = (e) => this.tablePoint(e.clientX - content.left, e.clientY - content.top);
      const cell = this.cellAt(p);
      const shift = ev.evt.shiftKey;
      this.presses = [this.presses[1], cell.join()];
      const choose = () => this.chooseCells(shift ? this.anchor : cell, cell);
      if (!line) choose();
      const from = { x: ev.evt.clientX, y: ev.evt.clientY };
      const move = (e) => {
        if (!this.table()) return;
        const at = local(e);
        if (!line) {
          const far = this.cellAt(at);
          if (far.join() !== this.far.join()) this.chooseCells(this.anchor, far);
          return;
        }
        if (!this.sizing && Math.hypot(e.clientX - from.x, e.clientY - from.y) < 3) return;
        const by = line.axis === "column" ? at.x - p.x : at.y - p.y;
        const size = Math.max(0.5, Math.round((line.from + by - line.start) * 10) / 10);
        this.sizing = { ...line, at: line.start + size, size };
        this.layer.batchDraw();
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        window.removeEventListener("pointercancel", up);
        const done = this.sizing;
        this.sizing = null;
        if (!this.table() || !line) return;
        if (!done) {
          choose(); // a click near a line
          return;
        }
        this.layer.draw();
        this.$emit("table-size", { id: this.entered, axis: done.axis, index: done.index, size: done.size });
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", up);
      return true;
    },
    nextCell(step) {
      // Tab: the next cell in reading order. A merged cell counts once.
      const { columns, rows } = this.table();
      const firsts = [];
      rows.forEach((_, r) => columns.forEach((_, c) => {
        const block = this.wholeCells([r, c, r, c]);
        if (block[0] === r && block[1] === c) firsts.push([r, c]);
      }));
      const now = this.wholeCells([...this.anchor, ...this.anchor]).slice(0, 2).join();
      const at = firsts.findIndex((f) => f.join() === now) + step;
      this.chooseCells(firsts[Math.max(0, Math.min(at, firsts.length - 1))]);
    },
    tableKey(ev, key, ctrl) {
      // Keys while cells are chosen. True: the key is used.
      if (ev.target !== document.body && !this.$el.contains(ev.target)) return false;
      const { columns, rows } = this.table();
      const text = ev.key.length === 1 && (!(ctrl || ev.altKey) || ev.getModifierState("AltGraph"));
      if (text) this.editCell(ev.key);
      else if (ctrl && key === "a") this.chooseCells([0, 0], [rows.length - 1, columns.length - 1]);
      else if (ctrl && key === "x") return true; // it would remove the whole table
      else if (ctrl) return false;
      else if (key === "escape") this.leaveTable();
      else if (key === "tab") this.nextCell(ev.shiftKey ? -1 : 1);
      else if (key === "enter" || key === "f2") this.editCell();
      else if (key === "delete" || key === "backspace") {
        this.$emit("cells-clear", { id: this.entered, block: this.chosenCells() });
      } else if (key.startsWith("arrow")) {
        const [dr, dc] = { arrowleft: [0, -1], arrowright: [0, 1], arrowup: [-1, 0], arrowdown: [1, 0] }[key];
        const clamp = (at, sizes) => Math.max(0, Math.min(at, sizes.length - 1));
        const step = ([r, c]) => [clamp(r + dr, rows), clamp(c + dc, columns)];
        if (ev.shiftKey) this.chooseCells(this.anchor, step(this.far));
        else {
          const [r, c] = this.anchor;
          const block = this.wholeCells([r, c, r, c]); // step over all of a merged cell
          this.chooseCells(step([dr > 0 ? block[2] : dr < 0 ? block[0] : r,
            dc > 0 ? block[3] : dc < 0 ? block[1] : c]));
        }
      } else return false;
      return true;
    },

    // ---- the text of a cell
    editCell(typed = null) {
      // A text box over the first chosen cell. `typed`: a first key, which replaces the text.
      this.closeCellEditor(false);
      const first = this.chosenCells().slice(0, 2);
      const block = this.wholeCells([...first, ...first]);
      this.chooseCells(first);
      const info = this.table();
      const name = String.fromCharCode(65 + block[1]) + (block[0] + 1); // as cell_name in Python
      const cell = info.cells.find((c) => c.name === name) || info.empty;
      const box = document.createElement("div");
      box.className = "ol-cell-editor";
      Object.assign(box.style, { position: "absolute", boxSizing: "border-box", display: "flex",
        flexDirection: "column", transformOrigin: "0 0", background: cell.fill || "white",
        outline: `2px solid ${this.palette.handle}`,
        justifyContent: { top: "flex-start", middle: "center", bottom: "flex-end" }[cell.vertical] });
      const text = document.createElement("div");
      text.contentEditable = "plaintext-only";
      text.setAttribute("role", "textbox");
      text.setAttribute("aria-multiline", "true");
      text.setAttribute("aria-label", `Text of cell ${name}`);
      text.spellcheck = false;
      const dress = (el, css) => Object.assign(el.style, { fontFamily: css.family,
        fontWeight: css.weight, fontStyle: css.italic ? "italic" : "normal", color: css.color });
      dress(text, cell.css);
      Object.assign(text.style, { outline: "none", whiteSpace: "pre-wrap", overflowWrap: "anywhere",
        textAlign: cell.align, minWidth: "1px", lineHeight: "1.3" });
      if (typed === null) {
        cell.runs.forEach((run, index) => {
          const span = document.createElement("span");
          span.dataset.from = index;
          dress(span, run.css);
          span.style.fontSize = `${run.css.size / cell.css.size}em`;
          span.textContent = run.field ?? run.text;
          if (run.field !== undefined) {
            span.dataset.field = "1";
            span.contentEditable = "false";
            Object.assign(span.style, { background: "color-mix(in srgb, currentColor 14%, transparent)",
              borderRadius: "3px", padding: "0 2px" });
          }
          text.append(span);
        });
      }
      text.append(document.createElement("br")); // a caret after a field needs it
      box.append(text);
      // The canvas must not see presses in the text box, and the right-click menu is the browser's.
      for (const type of ["pointerdown", "mousedown", "touchstart", "pointerup", "mouseup", "touchend",
        "click", "dblclick", "contextmenu"]) box.addEventListener(type, (e) => e.stopPropagation());
      box.addEventListener("mousedown", (e) => {
        if (e.target === box) { // beside the text: keep the caret
          e.preventDefault();
          text.focus();
        }
      });
      const editor = this.cellEditor = { id: this.entered, name, block, box, text,
        size: cell.css.size, padding: cell.padding, session: ++cellSessions, dirty: false, timer: null };
      text.addEventListener("input", () => {
        editor.dirty = true;
        clearTimeout(editor.timer);
        editor.timer = setTimeout(() => this.sendCellText(editor), TYPE_DELAY);
      });
      text.addEventListener("keydown", (e) => this.cellEditorKey(e));
      text.addEventListener("blur", () => {
        if (this.cellEditor !== editor) return;
        if (document.activeElement === text) this.sendCellText(editor); // another window is active
        else this.closeCellEditor(false);
      });
      this.stage.content.append(box);
      this.placeCellEditor();
      this.layer.draw(); // without the text of this cell
      text.focus({ preventScroll: true });
      const range = document.createRange();
      range.setStartBefore(text.lastChild); // the caret at the end
      range.collapse(true);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      if (typed !== null) document.execCommand("insertText", false, typed);
    },
    placeCellEditor() {
      const editor = this.cellEditor;
      if (!editor || !this.table()) return;
      const node = this.nodes[editor.id];
      const { x, y, w, h } = this.blockBox(this.wholeCells(editor.block));
      const at = node.getAbsoluteTransform().point({ x, y });
      const scale = node.getAbsoluteScale().x;
      Object.assign(editor.box.style, { left: `${at.x}px`, top: `${at.y}px`, width: `${w * scale}px`,
        minHeight: `${h * scale}px`, padding: `${editor.padding * scale}px`,
        transform: `rotate(${node.getAbsoluteRotation()}deg)` });
      editor.text.style.fontSize = `${editor.size * scale}px`;
    },
    cellEditorKey(ev) {
      if (ev.isComposing) {
        ev.stopPropagation();
        return;
      }
      if (ev.ctrlKey || ev.metaKey || ev.key === "F4") this.sendCellText(this.cellEditor); // save, print
      if (ev.key === "Escape" || (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey))) {
        this.closeCellEditor(true);
      } else if (ev.key === "Tab" && !ev.ctrlKey && !ev.altKey) {
        this.closeCellEditor(true);
        this.nextCell(ev.shiftKey ? -1 : 1);
      } else if (ev.key === "Enter") {
        document.execCommand("insertLineBreak");
      } else {
        return; // handleKey leaves it to the text box, except for save and print
      }
      ev.preventDefault();
      ev.stopPropagation();
    },
    cellParts(text) {
      // What the text box holds. `from`: the run that a part comes from, for its style.
      const parts = [];
      const add = (value, from) => {
        const last = parts[parts.length - 1];
        if (last && last.text !== undefined && last.from === from) last.text += value;
        else parts.push({ text: value, from });
      };
      const walk = (node, from) => {
        for (const child of node.childNodes) {
          if (child.nodeType === Node.TEXT_NODE) add(child.data, from);
          else if (child.nodeName === "BR") add("\n", from);
          else if (child.nodeType === Node.ELEMENT_NODE) {
            const own = child.dataset.from === undefined ? from : Number(child.dataset.from);
            if (child.dataset.field) parts.push({ from: own });
            else walk(child, own);
          }
        }
      };
      walk(text, null);
      // The browser never shows a line break at the very end: it only holds the caret.
      const last = parts[parts.length - 1];
      if (last && last.text !== undefined) last.text = last.text.replace(/\n$/, "");
      return parts.filter((p) => p.text !== "");
    },
    sendCellText(editor) {
      clearTimeout(editor.timer);
      if (!editor.dirty) return;
      editor.dirty = false;
      this.$emit("cell-text", { id: editor.id, row: editor.block[0], column: editor.block[1],
        session: editor.session, parts: this.cellParts(editor.text) });
    },
    closeCellEditor(focus) {
      const editor = this.cellEditor;
      if (!editor) return;
      this.sendCellText(editor);
      this.cellEditor = null; // first: the removal makes a blur event
      editor.box.remove();
      this.layer.draw();
      if (focus) this.$el.focus({ preventScroll: true });
    },

    // ---- shapes and lines
    oneShape() {
      const nodes = this.tr.nodes();
      return nodes.length === 1 && nodes[0].getAttr("kind") === "shape";
    },
    square(box) {
      // A box with equal sides. The corner or side opposite the dragged anchor stays, or
      // the centre when Konva scales from the centre (Alt).
      const name = this.tr.getActiveAnchor() || "";
      const cos = Math.cos(box.rotation), sin = Math.sin(box.rotation);
      const w = box.width, h = box.height;
      let side, fx, fy; // fx, fy: the fixed point, as fractions of the box
      if (/^(top|bottom)-(left|right)$/.test(name)) {
        side = Math.max(w, h);
        fx = name.endsWith("left") ? 1 : 0;
        fy = name.startsWith("top") ? 1 : 0;
      } else if (/center$/.test(name)) {
        side = h;
        fx = 0.5;
        fy = name.startsWith("top") ? 1 : 0;
      } else {
        side = w;
        fx = name === "middle-left" ? 1 : 0;
        fy = 0.5;
      }
      if (this.altKey || this.tr.centeredScaling()) fx = fy = 0.5; // Konva scales from the centre
      const at = (bx, by, fw, fh) => ({ x: bx + cos * fw - sin * fh, y: by + sin * fw + cos * fh });
      const fixedPoint = at(box.x, box.y, w * fx, h * fy);
      const origin = at(fixedPoint.x, fixedPoint.y, -side * fx, -side * fy);
      return { ...box, x: origin.x, y: origin.y, width: side, height: side };
    },
    lineEnds(node) {
      const t = node.getAbsoluteTransform();
      const end = node.getAttr("end");
      return [t.point({ x: 0, y: 0 }), t.point(end)];
    },
    showLineHandles(node) {
      if (this.lineHandles) this.lineHandles.forEach((h) => h.destroy());
      this.lineHandles = null;
      if (this.linePreview) this.linePreview.destroy();
      this.linePreview = null;
      if (!node) return;
      this.lineNode = node;
      this.linePreview = new Konva.Line({ stroke: this.palette.handle, strokeWidth: 1, dash: [4, 3],
        listening: false, visible: false });
      this.lineHandles = [0, 1].map((index) => {
        const handle = new Konva.Circle({ name: "line-handle", radius: HANDLE, fill: "white",
          stroke: this.palette.handle, strokeWidth: 1.5, draggable: true });
        handle.setAttr("index", index);
        handle.dragBoundFunc((pos) => this.snapLineEnd(index, pos));
        handle.on("dragstart", () => this.collectTargets());
        handle.on("dragmove", () => {
          const [a, b] = this.lineHandles.map((h) => h.absolutePosition());
          this.linePreview.points([a.x, a.y, b.x, b.y]);
          this.linePreview.visible(true);
        });
        handle.on("dragend", () => {
          this.clearSnapLines();
          this.lineEnded();
        });
        return handle;
      });
      this.layer.add(this.linePreview, ...this.lineHandles);
      this.placeLineHandles();
    },
    placeLineHandles() {
      if (!this.lineHandles) return;
      const ends = this.lineEnds(this.lineNode);
      this.lineHandles.forEach((h, i) => h.absolutePosition(ends[i]));
    },
    snapLineEnd(index, pos) {
      // Shift keeps the line at a multiple of 45 degrees; otherwise the end snaps.
      const other = this.lineHandles[1 - index].absolutePosition();
      if (this.shiftKey) {
        const dx = pos.x - other.x, dy = pos.y - other.y;
        const step = Math.PI / 4;
        const angle = Math.round(Math.atan2(dy, dx) / step) * step;
        const length = Math.hypot(dx, dy);
        this.showSnapLines(null, null);
        return { x: other.x + Math.cos(angle) * length, y: other.y + Math.sin(angle) * length };
      }
      if (!this.snapping()) {
        this.showSnapLines(null, null);
        return pos;
      }
      const sx = this.nearest([pos.x], this.targets.xs);
      const sy = this.nearest([pos.y], this.targets.ys);
      this.showSnapLines(sx && sx.at, sy && sy.at);
      return { x: pos.x + (sx ? sx.delta : 0), y: pos.y + (sy ? sy.delta : 0) };
    },
    lineEnded() {
      // New end points in the parent's coordinates; the line keeps its rotation.
      const node = this.lineNode;
      const inverse = node.getParent().getAbsoluteTransform().copy().invert();
      const [a, b] = this.lineHandles.map((h) => inverse.point(h.absolutePosition()));
      const r = (node.rotation() * Math.PI) / 180;
      const vx = b.x - a.x, vy = b.y - a.y;
      const dx = vx * Math.cos(r) + vy * Math.sin(r), dy = -vx * Math.sin(r) + vy * Math.cos(r);
      this.$emit("edit", { changes: [{ id: node.id(), x: a.x, y: a.y, dx, dy }] });
    },

    // ---- gestures
    gestureEnd() {
      // Konva fires one end event per moved node; send one edit for the gesture.
      if (this.pending) return;
      this.pending = true;
      setTimeout(() => {
        this.pending = false;
        const changes = this.selected.map((id) => this.nodes[id]).filter(Boolean).map((node) => {
          const change = { id: node.id(), x: node.x(), y: node.y(), rotation: node.rotation() };
          if (["text", "shape", "image", "table"].includes(node.getAttr("kind"))) {
            change.width = node.width() * node.scaleX();
            change.height = node.height() * node.scaleY();
          } else if (node.getAttr("kind") === "group") {
            change.scaleX = node.scaleX();
            change.scaleY = node.scaleY();
          }
          return change;
        });
        if (changes.length) this.$emit("edit", { changes });
      }, 0);
    },

    // ---- keyboard
    editing(target) {
      // Keys typed into a field belong to the field.
      if (!target || !target.closest) return false;
      return Boolean(target.closest("input, textarea, select, [contenteditable=''], [contenteditable=true], [contenteditable=plaintext-only]"));
    },
    handleKey(ev) {
      if (ev.defaultPrevented || ev.isComposing) return;
      if (document.querySelector(".q-dialog, .q-menu")) return; // a dialog or menu has the keyboard
      const ctrl = ev.ctrlKey || ev.metaKey;
      const key = KEY_CODES[ev.code] || ev.key.toLowerCase();
      const inField = this.editing(ev.target);
      // Let controls handle navigation and activation. Keep global shortcuts.
      if (!ctrl && ev.target?.closest?.("button, a, [tabindex]") && !this.$el.contains(ev.target)
          && (key.startsWith("arrow") || ["enter", "delete", "backspace"].includes(key))) return;
      if (this.table() && !inField && this.tableKey(ev, key, ctrl)) {
        ev.preventDefault();
        return;
      }
      const found = SHORTCUTS.find(([c, sh, k]) => c === ctrl && sh === ev.shiftKey && k === key);
      if (key === "f4" && (ev.altKey || ev.repeat)) return;
      if (found && (!inField || ANYWHERE.has(found[3]))) {
        ev.preventDefault();
        this.$emit("shortcut", { action: found[3] });
        return;
      }
      if (inField) return;
      if (ctrl && key === "a") {
        ev.preventDefault();
        const ids = this.scopeNode().getChildren()
          .filter((n) => n.id() && this.nodes[n.id()] && !n.getAttr("locked")).map((n) => n.id());
        this.select(ids);
      } else if (ctrl && (key === "=" || key === "+")) {
        ev.preventDefault();
        this.zoomStep(1);
      } else if (ctrl && key === "-") {
        ev.preventDefault();
        this.zoomStep(-1);
      } else if (ctrl && key === "0") {
        ev.preventDefault();
        this.fitView();
      } else if (ctrl && key === "1") {
        ev.preventDefault();
        this.setZoomPercent(100);
      } else if (!ctrl && key === "escape") {
        if (this.selected.length) this.select([]);
        else if (this.scopeId) this.leaveScope();
      } else if (!ctrl && key === "enter" && this.selected.length === 1) {
        const n = this.nodes[this.selected[0]];
        if (n && n.getAttr("kind") === "group") {
          ev.preventDefault();
          this.scopeId = n.id();
          this.applyScope();
          this.select([]);
        } else if (n && n.getAttr("kind") === "table" && !n.getAttr("locked")) {
          ev.preventDefault();
          this.enterTable(n.id());
        }
      } else if (!ctrl && key.startsWith("arrow") && this.selected.length) {
        ev.preventDefault();
        const step = (ev.shiftKey ? 10 : 1) * this.unit().nudge * this.unit().mm;
        const dir = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[key];
        if (dir) this.nudge(dir[0] * step, dir[1] * step);
      }
    },
    leaveScope() {
      this.scopeId = null;
      this.applyScope();
      this.select([]);
    },
    nudge(dx, dy) {
      // Move by dx, dy mm on the screen's axes, also inside rotated groups.
      if (!this.view) return;
      const changes = [];
      for (const id of this.selected) {
        const node = this.nodes[id];
        if (!node || node.getAttr("locked")) continue; // the arrow keys do not move it
        const inverse = node.getParent().getAbsoluteTransform().copy().invert();
        const o = inverse.point({ x: 0, y: 0 });
        const p = inverse.point({ x: dx * this.view.zoom, y: dy * this.view.zoom });
        node.position({ x: node.x() + p.x - o.x, y: node.y() + p.y - o.y });
        changes.push({ id, x: node.x(), y: node.y(), rotation: node.rotation() });
      }
      this.tr.forceUpdate();
      this.layer.batchDraw();
      if (changes.length) this.$emit("edit", { changes, nudge: true });
    },

    // ---- for checks from Python and tests
    labelBox() {
      if (!this.root) return null;
      const z = this.root.scaleX();
      return { x: this.root.x(), y: this.root.y(), zoom: z, w: this.scene.w * z, h: this.scene.h * z };
    },
    selectedIds() {
      return this.selected;
    },
    tableState() {
      return { entered: this.entered, cells: this.table() && this.chosenCells(),
        editing: this.cellEditor && this.cellEditor.name };
    },
    stagePoint(id, lx, ly) {
      return this.nodes[id].getAbsoluteTransform().point({ x: lx, y: ly });
    },
    anchorPoint(name) {
      return this.tr.findOne("." + name).getAbsolutePosition();
    },
    nodeAttrs(id) {
      const n = this.nodes[id];
      return { x: n.x(), y: n.y(), rotation: n.rotation(), width: n.width(), height: n.height() };
    },
    viewState() {
      return { ...this.view, percent: this.zoomPercent(), ruler: RULER };
    },
    async pointerDrag(from, to, steps = 8, shiftKey = false, altKey = false) {
      const el = this.stage.content.querySelector("canvas");
      const r = this.stage.content.getBoundingClientRect();
      // A browser fires a pointer event and then the compatible mouse event for real input.
      const fire = (type, p) => {
        const init = { bubbles: true, cancelable: true, clientX: r.left + p.x, clientY: r.top + p.y,
          button: 0, buttons: type === "pointerup" ? 0 : 1, shiftKey, altKey, view: window };
        el.dispatchEvent(new PointerEvent(type, { ...init, pointerId: 1, pointerType: "mouse", isPrimary: true }));
        el.dispatchEvent(new MouseEvent(type.replace("pointer", "mouse"), init));
      };
      // Timers, not animation frames: an offscreen page may never draw a frame.
      const frame = () => new Promise((res) => setTimeout(res, 16));
      fire("pointerdown", from);
      await frame();
      for (let i = 1; i <= steps; i++) {
        fire("pointermove", { x: from.x + ((to.x - from.x) * i) / steps, y: from.y + ((to.y - from.y) * i) / steps });
        await frame();
      }
      fire("pointerup", to);
      await frame();
      return true;
    },
  },
};
