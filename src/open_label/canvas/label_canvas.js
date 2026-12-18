// The label canvas. Draws the scene from Python: glyph outlines at positions computed by
// the Python text layout (ADR-0011), on Konva (ADR-0012). Model units are mm; the root
// group scales mm to CSS pixels.
//
// Editing: click selects, Shift-click adds or removes, drag moves, the transformer resizes
// and rotates. A completed gesture sends one "edit" event; Python applies it as a command
// and sends a new scene. A double-click enters a group; a click outside leaves it.
import Konva from "konva-esm";

const PAD = 24; // CSS px around the label
const MIN_BOX = 4; // CSS px, smallest box the transformer allows
const ANCHORS = ["top-left", "top-center", "top-right", "middle-right", "middle-left",
  "bottom-left", "bottom-center", "bottom-right"];

export default {
  template: '<div style="width: 100%; height: 100%; overflow: hidden"></div>',
  props: { scene: Object, outlines: Object },
  mounted() {
    this.paths = new Map();
    this.nodes = {};
    this.selected = []; // element IDs
    this.scopeId = null; // ID of the entered group, or null for the top level
    this.stage = new Konva.Stage({ container: this.$el, width: 1, height: 1 });
    this.layer = new Konva.Layer();
    this.stage.add(this.layer);
    // The transformer is outside the scaled root, so its anchors keep their screen size.
    this.tr = new Konva.Transformer({
      keepRatio: false,
      flipEnabled: false,
      ignoreStroke: true,
      rotationSnaps: [0, 90, 180, 270],
      rotationSnapTolerance: 4,
      boundBoxFunc: (oldBox, newBox) =>
        Math.abs(newBox.width) < MIN_BOX || Math.abs(newBox.height) < MIN_BOX ? oldBox : newBox,
    });
    this.tr.on("transformend", () => this.gestureEnd());
    this.stage.on("pointerdown", (ev) => this.onDown(ev));
    this.stage.on("dblclick dbltap", (ev) => this.onDouble(ev));
    this.observer = new ResizeObserver(() => this.fit());
    this.observer.observe(this.$el);
    this.draw();
  },
  unmounted() {
    this.observer.disconnect();
    this.stage.destroy();
  },
  watch: {
    scene() {
      this.draw();
    },
  },
  methods: {
    path(key) {
      let p = this.paths.get(key);
      if (!p) {
        p = new Path2D(this.outlines[key] || "");
        this.paths.set(key, p);
      }
      return p;
    },
    boxHit(w, h) {
      return function (ctx, shape) {
        ctx.beginPath();
        ctx.rect(0, 0, w, h);
        ctx.closePath();
        ctx.fillStrokeShape(shape);
      };
    },
    build(n) {
      const common = { id: n.id, x: n.x, y: n.y, rotation: n.rotation, name: "element" };
      let node;
      if (n.type === "group") {
        node = new Konva.Group(common);
        for (const c of n.children) node.add(this.build(c));
      } else if (n.type === "barcode") {
        node = this.barcode(n, common);
      } else {
        const glyphs = n.glyphs.map(([key, x, y, scale, color]) => [this.path(key), x, y, scale, color]);
        node = new Konva.Shape({
          ...common,
          width: n.w,
          height: n.h,
          sceneFunc(ctx) {
            const c = ctx._context;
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
      node.on("dragend", (ev) => {
        if (ev.target === node) this.gestureEnd();
      });
      this.nodes[n.id] = node;
      return node;
    },
    barcode(n, common) {
      if (n.error) {
        // Editor only: a marked box with the size of a placeholder symbol.
        return new Konva.Rect({ ...common, width: n.w, height: n.h, fill: "#ffebee",
          stroke: "#c62828", strokeWidth: 1, strokeScaleEnabled: false, dash: [4, 3] });
      }
      // One path for all modules, so adjacent modules have no seams.
      const p = new Path2D();
      const m = n.module, q = n.quiet;
      for (const [row, col, len] of n.runs) p.rect((q + col) * m, (q + row) * m, len * m, m);
      return new Konva.Shape({
        ...common,
        width: n.w,
        height: n.h,
        sceneFunc(ctx) {
          ctx._context.fillStyle = "black";
          ctx._context.fill(p);
        },
        hitFunc: this.boxHit(n.w, n.h),
      });
    },
    draw() {
      this.tr.nodes([]);
      this.tr.remove();
      this.layer.destroyChildren();
      this.nodes = {};
      const s = this.scene;
      if (!s) return;
      this.root = new Konva.Group();
      this.paper = new Konva.Rect({ width: s.w, height: s.h, fill: "white", stroke: "#9e9e9e",
        strokeWidth: 1, strokeScaleEnabled: false });
      this.root.add(this.paper);
      for (const n of s.nodes) this.root.add(this.build(n));
      this.layer.add(this.root);
      this.layer.add(this.tr);
      if (this.scopeId && !this.nodes[this.scopeId]) this.scopeId = null;
      this.applyScope();
      this.select(this.selected.filter((id) => this.nodes[id]), false);
      this.fit();
    },
    fit() {
      const w = this.$el.clientWidth, h = this.$el.clientHeight;
      if (!w || !h) return;
      this.stage.size({ width: w, height: h });
      const s = this.scene;
      if (s && this.root) {
        const zoom = Math.max(0.1, Math.min((w - 2 * PAD) / s.w, (h - 2 * PAD) / s.h));
        this.root.scale({ x: zoom, y: zoom });
        this.root.position({ x: (w - s.w * zoom) / 2, y: (h - s.h * zoom) / 2 });
      }
      this.tr.forceUpdate();
      // Draw now, not at the next frame: hit tests use the drawn hit canvas, and a click
      // right after a new scene must find the new shapes.
      this.layer.draw();
    },

    // ---- selection and scope
    scopeNode() {
      return this.scopeId ? this.nodes[this.scopeId] : this.root;
    },
    applyScope() {
      const scope = this.scopeNode();
      for (const n of Object.values(this.nodes)) n.draggable(n.getParent() === scope);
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
      const nodes = ids.map((id) => this.nodes[id]).filter(Boolean);
      // Barcodes keep their module size, so they only move and rotate. A group resize
      // resizes its children in Python (ADR-0013).
      const resizable = nodes.length > 0 && nodes.every((n) => n.getAttr("kind") !== "barcode");
      this.tr.enabledAnchors(resizable ? ANCHORS : []);
      this.tr.nodes(nodes);
      this.layer.batchDraw();
      if (emit && changed) this.$emit("select", { ids, scope: this.scopeId });
    },
    onDown(ev) {
      if (ev.target.findAncestor((a) => a === this.tr)) return; // a transformer handle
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
      }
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
          if (node.getAttr("kind") === "text") {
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

    // ---- for checks from Python and tests
    labelBox() {
      if (!this.root) return null;
      const z = this.root.scaleX();
      return { x: this.root.x(), y: this.root.y(), zoom: z, w: this.scene.w * z, h: this.scene.h * z };
    },
    selectedIds() {
      return this.selected;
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
    async pointerDrag(from, to, steps = 8, shiftKey = false) {
      const el = this.stage.content.querySelector("canvas");
      const r = this.stage.content.getBoundingClientRect();
      // A browser fires a pointer event and then the compatible mouse event for real input.
      const fire = (type, p) => {
        const init = { bubbles: true, cancelable: true, clientX: r.left + p.x, clientY: r.top + p.y,
          button: 0, buttons: type === "pointerup" ? 0 : 1, shiftKey, view: window };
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
