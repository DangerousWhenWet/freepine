// The label canvas. Draws the scene from Python: glyph outlines at positions computed by
// the Python text layout (ADR-0011), on Konva (ADR-0012). Model units are mm; the root
// group scales mm to CSS pixels.
import Konva from "konva-esm";

const PAD = 24; // CSS px around the label

export default {
  template: '<div style="width: 100%; height: 100%; overflow: hidden"></div>',
  props: { scene: Object, outlines: Object },
  mounted() {
    this.paths = new Map();
    this.stage = new Konva.Stage({ container: this.$el, width: 1, height: 1 });
    this.layer = new Konva.Layer({ listening: false });
    this.stage.add(this.layer);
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
    build(n) {
      const common = { id: n.id, x: n.x, y: n.y, rotation: n.rotation };
      if (n.type === "group") {
        const g = new Konva.Group(common);
        for (const c of n.children) g.add(this.build(c));
        return g;
      }
      if (n.type === "barcode") return this.barcode(n, common);
      const glyphs = n.glyphs.map(([key, x, y, scale, color]) => [this.path(key), x, y, scale, color]);
      return new Konva.Shape({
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
      });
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
      });
    },
    draw() {
      this.layer.destroyChildren();
      const s = this.scene;
      if (!s) return;
      this.root = new Konva.Group();
      this.root.add(new Konva.Rect({ width: s.w, height: s.h, fill: "white", stroke: "#9e9e9e",
        strokeWidth: 1, strokeScaleEnabled: false }));
      for (const n of s.nodes) this.root.add(this.build(n));
      this.layer.add(this.root);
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
      this.layer.batchDraw();
    },
    // For checks from Python: the label's size and position in CSS px.
    labelBox() {
      if (!this.root) return null;
      const z = this.root.scaleX();
      return { x: this.root.x(), y: this.root.y(), zoom: z, w: this.scene.w * z, h: this.scene.h * z };
    },
  },
};
