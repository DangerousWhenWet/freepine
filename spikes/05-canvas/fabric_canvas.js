// Spike #5: scene canvas on Fabric. Model units are mm; the viewport transform scales mm -> CSS px.
// Fabric objects are positioned by their centre and group children live in a plane centred on
// the group. The model uses parent-relative top-left origins, so this adapter converts both ways.
import * as fabric from "fabric-esm";

const { util, Point } = fabric;
const T = (x, y) => [1, 0, 0, 1, x, y];
const mul = (...ms) => ms.reduce((a, b) => util.multiplyTransformMatrices(a, b));
const local = (e) => mul(T(e.x, e.y), util.createRotateMatrix({ angle: e.rotation }), [e.scaleX, 0, 0, e.scaleY, 0, 0]);

// Never re-lay out a group: keeps the plane we computed (Fabric has no exported no-op manager).
class KeepLayout extends fabric.FixedLayout {
  shouldPerformLayout() { return false; }
}

class GlyphText extends fabric.FabricObject {
  constructor(e, paths, opts) {
    super(opts);
    Object.assign(this, { e, paths, width: e.w, height: e.h, caretAt: null });
  }
  _render(ctx) {
    ctx.translate(-this.width / 2, -this.height / 2);
    ctx.fillStyle = "black";
    for (const [k, x, y, sc] of this.e.glyphs) {
      ctx.save(); ctx.translate(x, y); ctx.scale(sc, -sc); ctx.fill(this.paths[k]); ctx.restore();
    }
    if (this.caretAt) {
      ctx.fillStyle = "#1565c0";
      ctx.fillRect(this.caretAt.x, this.caretAt.y, 0.15, this.e.ascent + this.e.descent);
    }
  }
}

function bbox(e) {
  // bounding box of a model element in its parent's coordinates
  let pts;
  if (e.type === "group") {
    const b = e.children.map(bbox);
    const [x0, y0] = [Math.min(...b.map((q) => q[0])), Math.min(...b.map((q) => q[1]))];
    const [x1, y1] = [Math.max(...b.map((q) => q[2])), Math.max(...b.map((q) => q[3]))];
    pts = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]];
  } else {
    pts = [[0, 0], [e.w, 0], [0, e.h], [e.w, e.h]];
  }
  const m = local(e);
  const w = pts.map(([x, y]) => util.transformPoint(new Point(x, y), m));
  return [Math.min(...w.map((p) => p.x)), Math.min(...w.map((p) => p.y)),
    Math.max(...w.map((p) => p.x)), Math.max(...w.map((p) => p.y))];
}

export default {
  template: "<div><canvas></canvas></div>",
  props: { scene: Object, glyphs: Object, zoom: Number },
  mounted() {
    this.paths = {};
    for (const [k, d] of Object.entries(this.glyphs)) this.paths[k] = new Path2D(d);
    const s = this.scene;
    const pad = 20;
    const canvas = new fabric.Canvas(this.$el.querySelector("canvas"), {
      width: s.w * this.zoom + 2 * pad, height: s.h * this.zoom + 2 * pad,
      preserveObjectStacking: true, selection: true,
    });
    // Adapter state, kept on the DOM element.
    this.$el.__st = { objs: {}, info: new Map(), canvas }; // id -> object; object -> { e, c (centre offset), parentId }

    this.st().canvas.setViewportTransform([this.zoom, 0, 0, this.zoom, pad, pad]);
    this.st().canvas.add(new fabric.Rect({ left: s.w / 2, top: s.h / 2, width: s.w, height: s.h, fill: "white",
      stroke: "#999", strokeWidth: 0.1, selectable: false, evented: false }));
    for (const e of s.elements) this.st().canvas.add(this.build(e, null, [0, 0]));
    this.st().canvas.on("object:modified", (opt) => {
      const t = opt.target;
      const objs = t instanceof fabric.ActiveSelection ? t.getObjects() : [t];
      for (const o of objs) this.emitEdit(o);
    });
    this.st().canvas.on("mouse:dblclick", (opt) => {
      const o = opt.subTargets?.[0] ?? opt.target;
      if (!o || !this.st().info.has(o)) return;
      if (o instanceof GlyphText) this.caretAt(opt.viewportPoint ?? opt.pointer, this.st().info.get(o).e.id);
      else if (o instanceof fabric.Group) this.enterGroup(this.st().info.get(o).e.id);
    });
    this.st().canvas.requestRenderAll();
  },
  computed: {},
  methods: {
    st() { return this.$el.__st; },
    // planeOrigin: position of the parent's plane origin in the parent's model-local units
    build(e, parentId, planeOrigin) {
      let o, c;
      if (e.type === "group") {
        const b = e.children.map(bbox);
        const x0 = Math.min(...b.map((q) => q[0])), y0 = Math.min(...b.map((q) => q[1]));
        const x1 = Math.max(...b.map((q) => q[2])), y1 = Math.max(...b.map((q) => q[3]));
        c = [(x0 + x1) / 2, (y0 + y1) / 2];
        const kids = e.children.map((k) => this.build(k, e.id, c));
        o = new fabric.Group(kids, { width: x1 - x0, height: y1 - y0,
          layoutManager: new fabric.LayoutManager(new KeepLayout()), subTargetCheck: false, interactive: false });
      } else if (e.type === "rect") {
        c = [e.w / 2, e.h / 2];
        o = new fabric.Rect({ width: e.w, height: e.h, rx: e.radius, ry: e.radius, fill: "",
          stroke: "black", strokeWidth: e.stroke });
      } else if (e.type === "path") {
        o = new fabric.Path(e.d, { fill: "black" });
        c = [o.pathOffset.x, o.pathOffset.y];
      } else if (e.type === "text") {
        c = [e.w / 2, e.h / 2];
        o = new GlyphText(e, this.paths, {});
      }
      // centre of the object in the parent's plane
      const centre = util.transformPoint(new Point(c[0], c[1]), local(e)).subtract(new Point(...planeOrigin));
      o.set({ angle: e.rotation, scaleX: e.scaleX, scaleY: e.scaleY, originX: "center", originY: "center",
        left: centre.x, top: centre.y });
      o.setCoords();
      this.st().info.set(o, { e, c, parentId });
      this.st().objs[e.id] = o;
      return o;
    },
    // model-local frame of an object -> world (mm), from Fabric's current matrix
    worldOf(o) {
      const { c } = this.st().info.get(o);
      return mul(o.calcTransformMatrix(), T(-c[0], -c[1]));
    },
    emitEdit(o) {
      const { e, parentId } = this.st().info.get(o);
      const parentWorld = parentId ? this.worldOf(this.st().objs[parentId]) : T(0, 0);
      const L = mul(util.invertTransform(parentWorld), this.worldOf(o));
      const d = util.qrDecompose(L);
      this.$emit("edit", { id: e.id, x: d.translateX, y: d.translateY, rotation: d.angle,
        scaleX: d.scaleX, scaleY: d.scaleY, skewX: d.skewX, skewY: 0 });
    },
    enterGroup(id) {
      // make this group and its ancestors interactive, so their children can be selected
      for (let o = this.st().objs[id]; o; o = o.parent) {
        if (o instanceof fabric.Group) { o.subTargetCheck = true; o.interactive = true; }
      }
      this.st().canvas.discardActiveObject();
      this.st().canvas.requestRenderAll();
    },
    caretAt(viewportPoint, id) {
      const o = this.st().objs[id];
      const { e } = this.st().info.get(o);
      const world = util.transformPoint(new Point(viewportPoint.x, viewportPoint.y), util.invertTransform(this.st().canvas.viewportTransform));
      const p = util.transformPoint(world, util.invertTransform(this.worldOf(o)));
      let line = e.lines[0];
      for (const l of e.lines) if (Math.abs(l.baseline - p.y) < Math.abs(line.baseline - p.y)) line = l;
      let best = line.carets[0];
      for (const k of line.carets) if (Math.abs(k[1] - p.x) < Math.abs(best[1] - p.x)) best = k;
      o.caretAt = { x: best[1], y: line.baseline - e.ascent };
      o.dirty = true;
      this.st().canvas.requestRenderAll();
      return best[0];
    },

    // ---- test hooks (called from Python) ----
    stagePoint(id, lx, ly) {
      const w = util.transformPoint(new Point(lx, ly), this.worldOf(this.st().objs[id]));
      return util.transformPoint(w, this.st().canvas.viewportTransform);
    },
    anchorPoint(name) {
      const o = this.st().canvas.getActiveObject();
      o.setCoords();
      const key = { rotater: "mtr", "middle-right": "mr", "bottom-center": "mb" }[name];
      return { x: o.oCoords[key].x, y: o.oCoords[key].y };
    },
    async pointerDrag(from, to, steps = 8, shiftKey = false) {
      const el = this.st().canvas.upperCanvasEl;
      const r = el.getBoundingClientRect();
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
    bench(n = 50, caching = true) {
      const walk = (o) => { o.objectCaching = caching; o.dirty = true; (o._objects || []).forEach(walk); };
      this.st().canvas.getObjects().forEach(walk);
      this.st().canvas.renderAll();
      const v = this.st().canvas.viewportTransform;
      const t0 = performance.now();
      for (let i = 0; i < n; i++) {
        this.st().canvas.setViewportTransform([v[0], 0, 0, v[3], 20 + (i % 2), 20]);
        this.st().canvas.renderAll();
      }
      return (performance.now() - t0) / n;
    },
  },
};
