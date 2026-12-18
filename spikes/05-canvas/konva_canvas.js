// Spike #5: scene canvas on Konva. Model units are mm; the root group scales mm -> CSS px.
import Konva from "konva-esm";

export default {
  template: "<div></div>",
  props: { scene: Object, glyphs: Object, zoom: Number },
  mounted() {
    this.paths = {};
    for (const [k, d] of Object.entries(this.glyphs)) this.paths[k] = new Path2D(d);
    const s = this.scene;
    const pad = 20;
    this.stage = new Konva.Stage({
      container: this.$el,
      width: s.w * this.zoom + 2 * pad,
      height: s.h * this.zoom + 2 * pad,
    });
    this.layer = new Konva.Layer();
    this.stage.add(this.layer);
    this.root = new Konva.Group({ x: pad, y: pad, scaleX: this.zoom, scaleY: this.zoom });
    this.layer.add(this.root);
    this.root.add(new Konva.Rect({ width: s.w, height: s.h, fill: "white", stroke: "#999",
      strokeWidth: 1, strokeScaleEnabled: false, listening: false }));
    this.nodes = {};
    for (const e of s.elements) this.root.add(this.build(e));
    // The transformer lives outside the scaled root, so its anchors keep their screen size.
    this.tr = new Konva.Transformer({ keepRatio: false, ignoreStroke: true, flipEnabled: false });
    this.layer.add(this.tr);
    this.setScope(this.root);
    this.stage.on("pointerdown", (ev) => this.onDown(ev));
    this.stage.on("dblclick", (ev) => this.onDbl(ev));
    this.layer.draw();
  },
  methods: {
    build(e) {
      const common = { id: e.id, x: e.x, y: e.y, rotation: e.rotation, scaleX: e.scaleX, scaleY: e.scaleY };
      let node;
      if (e.type === "group") {
        node = new Konva.Group(common);
        for (const c of e.children) node.add(this.build(c));
      } else if (e.type === "rect") {
        node = new Konva.Rect({ ...common, width: e.w, height: e.h, stroke: "black",
          strokeWidth: e.stroke, cornerRadius: e.radius });
      } else if (e.type === "path" && this.scene.path2d) {
        const p2d = new Path2D(e.d);
        node = new Konva.Shape({ ...common, width: e.w, height: e.h,
          sceneFunc(ctx, shape) { ctx._context.fillStyle = "black"; ctx._context.fill(p2d); },
          hitFunc(ctx, shape) { ctx.beginPath(); ctx.rect(0, 0, e.w, e.h); ctx.closePath(); ctx.fillStrokeShape(shape); } });
      } else if (e.type === "path") {
        node = new Konva.Path({ ...common, data: e.d, fill: "black" });
      } else if (e.type === "text") {
        // Text is drawn from Python's glyph outlines (ADR-0011); the box is the hit area.
        node = new Konva.Group(common);
        const paths = this.paths;
        node.add(new Konva.Shape({
          width: e.w, height: e.h,
          sceneFunc(ctx) {
            const c = ctx._context;
            c.fillStyle = "black";
            for (const [k, x, y, sc] of e.glyphs) {
              c.save(); c.translate(x, y); c.scale(sc, -sc); c.fill(paths[k]); c.restore();
            }
          },
          hitFunc(ctx, shape) { ctx.beginPath(); ctx.rect(0, 0, e.w, e.h); ctx.closePath(); ctx.fillStrokeShape(shape); },
        }));
        const caret = new Konva.Rect({ width: 0.15, height: e.ascent + e.descent, fill: "#1565c0",
          visible: false, listening: false, name: "caret" });
        node.add(caret);
        node.setAttr("textData", e);
      }
      node.on("dragend transformend", (ev) => {
        if (ev.target !== node) return;
        this.emitEdit(node);
      });
      this.nodes[e.id] = node;
      return node;
    },
    emitEdit(node) {
      const a = node.attrs;
      this.$emit("edit", { id: node.id(), x: a.x ?? 0, y: a.y ?? 0, rotation: a.rotation ?? 0,
        scaleX: a.scaleX ?? 1, scaleY: a.scaleY ?? 1, skewX: a.skewX ?? 0, skewY: a.skewY ?? 0 });
    },
    setScope(group) {
      this.scope = group;
      for (const n of Object.values(this.nodes)) n.draggable(n.getParent() === group);
      this.tr.nodes([]);
    },
    scopeChild(target) {
      // the ancestor of target that is a direct child of the current scope
      let n = target;
      while (n && n.getParent() !== this.scope) n = n.getParent();
      return n && n.id() ? n : null;
    },
    onDown(ev) {
      if (ev.target.findAncestor((a) => a === this.tr)) return; // a transformer handle
      let n = this.scopeChild(ev.target);
      if (!n && ev.target !== this.stage) {
        // clicked outside the entered group: leave it and select at top level
        this.setScope(this.root);
        n = this.scopeChild(ev.target);
      }
      if (!n) { this.tr.nodes([]); return; }
      const sel = this.tr.nodes();
      if (ev.evt.shiftKey) {
        this.tr.nodes(sel.includes(n) ? sel.filter((x) => x !== n) : [...sel, n]);
      } else if (!sel.includes(n)) {
        this.tr.nodes([n]);
      }
    },
    onDbl(ev) {
      const n = this.scopeChild(ev.target);
      if (!n) return;
      if (n.getAttr("textData")) this.caretAt(this.stage.getPointerPosition(), n.id());
      else if (n.getClassName() === "Group") this.setScope(n);
    },
    caretAt(stagePoint, id) {
      const n = this.nodes[id];
      const e = n.getAttr("textData");
      const p = n.getAbsoluteTransform().copy().invert().point(stagePoint);
      let line = e.lines[0];
      for (const l of e.lines) if (Math.abs(l.baseline - p.y) < Math.abs(line.baseline - p.y)) line = l;
      let best = line.carets[0];
      for (const c of line.carets) if (Math.abs(c[1] - p.x) < Math.abs(best[1] - p.x)) best = c;
      const caret = n.findOne(".caret");
      caret.position({ x: best[1], y: line.baseline - e.ascent });
      caret.visible(true);
      this.layer.batchDraw();
      return best[0];
    },

    // ---- test hooks (called from Python) ----
    enterGroup(id) { this.setScope(this.nodes[id]); },
    stagePoint(id, lx, ly) { return this.nodes[id].getAbsoluteTransform().point({ x: lx, y: ly }); },
    anchorPoint(name) { return this.tr.findOne("." + name).getAbsolutePosition(); },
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
      const frame = () => new Promise((res) => requestAnimationFrame(res));
      fire("pointerdown", from); await frame();
      for (let i = 1; i <= steps; i++) {
        fire("pointermove", { x: from.x + ((to.x - from.x) * i) / steps, y: from.y + ((to.y - from.y) * i) / steps });
        await frame();
      }
      fire("pointerup", to); await frame();
      return true;
    },
    attrs(id) { const a = this.nodes[id].attrs; return { x: a.x, y: a.y, rotation: a.rotation ?? 0, scaleX: a.scaleX ?? 1, scaleY: a.scaleY ?? 1, skewX: a.skewX ?? 0 }; },
    bench(n = 50, cached = false) {
      // cached: bitmap-cache each top-level node, as Fabric does by default
      for (const node of this.root.getChildren((c) => c.id())) {
        if (cached) node.cache({ pixelRatio: window.devicePixelRatio }); else node.clearCache();
      }
      this.layer.draw();
      const t0 = performance.now();
      for (let i = 0; i < n; i++) { this.root.x(20 + (i % 2)); this.layer.draw(); }
      return (performance.now() - t0) / n;
    },
  },
};
