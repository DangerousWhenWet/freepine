"""The editor canvas (ADR-0012)."""

from __future__ import annotations

from nicegui import ui


class LabelCanvas(ui.element, component="label_canvas.js", esm={"konva-esm": "vendor/konva"}):
    """Shows a scene from `open_label.render.scene.canvas_data`. Display only for now."""

    def __init__(self) -> None:
        super().__init__()
        self._props["scene"] = None
        self._props["outlines"] = {}

    def show(self, scene: dict, outlines: dict[str, str]) -> None:
        self._props["outlines"] = outlines
        self._props["scene"] = scene
        self.update()

    @property
    def scene(self) -> dict | None:
        return self._props["scene"]
