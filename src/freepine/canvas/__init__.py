"""The editor canvas (ADR-0012)."""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui


class LabelCanvas(ui.element, component="label_canvas.js", esm={"konva-esm": "vendor/konva"}):
    """Shows a scene from `freepine.render.scene.canvas_data` and reports edits.

    `on_select(ids, scope)` gets the selected element IDs and the entered group (or None).
    `on_edit(changes)` gets one list per completed gesture: dicts with id, x, y, rotation,
    for text boxes width and height, and for groups scaleX and scaleY.
    `on_guides(vertical, horizontal)` gets the guide positions after a guide change.
    `on_zoom(percent, fit)` reports the zoom after it changes. `on_edit` also gets `nudge`:
    True for an arrow-key move. `on_shortcut(action)` gets a keyboard shortcut that Python
    carries out, for example "undo" or "save".

    An entered table (ADR-0038) sends "cells" (id, block), "cells-clear" (id, block),
    "table-size" (id, axis, index, size) and "cell-text" (id, row, column, session, parts).
    `show` needs `tables.canvas_tables` in the scene's "tables" for that.
    """

    def __init__(
        self,
        on_select: Callable[[list[str], str | None], None] | None = None,
        on_edit: Callable[[list[dict], bool], None] | None = None,
        on_guides: Callable[[list[float], list[float]], None] | None = None,
        on_zoom: Callable[[float, bool], None] | None = None,
        on_shortcut: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__()
        self._props["scene"] = None
        self._props["outlines"] = {}
        self._props["ruler"] = None  # units.Unit.ruler(); None: mm
        if on_select is not None:
            self.on("select", lambda e: on_select(list(e.args["ids"]), e.args.get("scope")))
        if on_edit is not None:
            self.on(
                "edit",
                lambda e: on_edit(list(e.args["changes"]), bool(e.args.get("nudge", False))),
            )
        if on_shortcut is not None:
            self.on("shortcut", lambda e: on_shortcut(str(e.args["action"])))
        if on_guides is not None:
            self.on(
                "guides",
                lambda e: on_guides(list(e.args["vertical"]), list(e.args["horizontal"])),
            )
        if on_zoom is not None:
            self._last_zoom = 0

            def zoomed(e) -> None:
                """Before the page is connected, NiceGUI retries each event on its own timer.
                So the zoom of the first layout can arrive after the right one (#400)."""
                number = int(e.args.get("number", self._last_zoom))
                if number >= self._last_zoom:
                    self._last_zoom = number
                    on_zoom(float(e.args["percent"]), bool(e.args["fit"]))

            self.on("zoom", zoomed)

    def show(self, scene: dict, outlines: dict[str, str]) -> None:
        self._props["outlines"] = outlines
        self._props["scene"] = scene
        self.update()

    def set_ruler(self, ruler: dict) -> None:
        """The unit of the rulers, the guides and the arrow keys."""
        if self._props["ruler"] != ruler:
            self._props["ruler"] = ruler
            self.update()

    def select(self, ids: list[str]) -> None:
        """Set the selection on the canvas. It sends no select event back."""
        self.run_method("select", ids, False)

    def zoom_in(self) -> None:
        self.run_method("zoomStep", 1)

    def zoom_out(self) -> None:
        self.run_method("zoomStep", -1)

    def zoom_to(self, percent: float) -> None:
        """100 % shows the label at its physical size on a display set up for 96 dpi."""
        self.run_method("setZoomPercent", percent)

    def fit(self) -> None:
        self.run_method("fitView")

    def set_snap(self, on: bool) -> None:
        self.run_method("setSnap", on)

    def show_cells(self, table: str, block: tuple[int, int, int, int], enter: bool) -> None:
        """Mark cells of a table. It sends no event back. `enter`: also enter the table."""
        self.run_method("showCells", table, list(block), enter)

    @property
    def scene(self) -> dict | None:
        return self._props["scene"]
