"""The editor canvas (ADR-0012)."""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui


class LabelCanvas(ui.element, component="label_canvas.js", esm={"konva-esm": "vendor/konva"}):
    """Shows a scene from `open_label.render.scene.canvas_data` and reports edits.

    `on_select(ids, scope)` gets the selected element IDs and the entered group (or None).
    `on_edit(changes)` gets one list per completed gesture: dicts with id, x, y, rotation,
    and for text boxes width and height.
    """

    def __init__(
        self,
        on_select: Callable[[list[str], str | None], None] | None = None,
        on_edit: Callable[[list[dict]], None] | None = None,
    ) -> None:
        super().__init__()
        self._props["scene"] = None
        self._props["outlines"] = {}
        if on_select is not None:
            self.on("select", lambda e: on_select(list(e.args["ids"]), e.args.get("scope")))
        if on_edit is not None:
            self.on("edit", lambda e: on_edit(list(e.args["changes"])))

    def show(self, scene: dict, outlines: dict[str, str]) -> None:
        self._props["outlines"] = outlines
        self._props["scene"] = scene
        self.update()

    def select(self, ids: list[str]) -> None:
        """Set the selection on the canvas. It sends no select event back."""
        self.run_method("select", ids, False)

    @property
    def scene(self) -> dict | None:
        return self._props["scene"]
