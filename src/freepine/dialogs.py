"""Shared compact dialog frame (ADR-0044)."""

from collections.abc import Callable

from nicegui import ui


class Frame:
    """Create inside a dialog. Only the body scrolls."""

    def __init__(self, title: str, width: int, marker: str, close: Callable | None = None):
        with ui.card().classes("ol-dialog").style(f"width:{width}px").mark(marker) as self.card:
            with ui.row().classes("ol-title"):
                self.heading = ui.label(title).classes("flex-1 min-w-0 truncate")
                if close:
                    ui.button(icon="close", color=None, on_click=close).props(
                        'flat dense round aria-label="Close"'
                    )
            self.body = ui.column().classes("ol-body")
            self.actions = ui.row().classes("ol-actions")
