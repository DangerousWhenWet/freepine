"""Preview: the label as the printer receives it, and actual-size PDF output."""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path

from nicegui import app, ui

from open_label.render.scene import Scene
from open_label.render.skia_output import to_pdf, to_png
from open_label.text.fonts import FontLibrary

RESOLUTIONS = [180, 203, 300, 600]  # dpi
DEFAULT_RESOLUTION = 300
MAX_PREVIEW_WIDTH = 760  # CSS px


class PreviewDialog:
    """Shows one record at a printer resolution and saves PDFs.

    `scene_for(record, dpi)` builds the scene; `record_count()` and `current_record()`
    describe the data. The preview is a raster with whole printer dots, so barcode module
    snapping and thin lines look as they will print.
    """

    def __init__(
        self,
        scene_for: Callable[[int, float | None], Scene],
        record_count: Callable[[], int],
        current_record: Callable[[], int],
        fonts: FontLibrary,
        file_stem: Callable[[], str],
    ) -> None:
        self.scene_for = scene_for
        self.record_count = record_count
        self.current_record = current_record
        self.fonts = fonts
        self.file_stem = file_stem
        self.dpi = DEFAULT_RESOLUTION
        self.smooth = False
        self.all_records = False

        with ui.dialog() as self.dialog, ui.card().classes("min-w-[820px]").mark("preview"):
            with ui.row().classes("w-full items-center"):
                ui.label("Preview").classes("text-lg font-medium")
                ui.space()
                ui.button(icon="close", on_click=self.dialog.close).props("flat round dense")
            with ui.row().classes("items-center gap-4"):
                ui.select(
                    {r: f"{r} dpi" for r in RESOLUTIONS},
                    value=self.dpi,
                    label="Printer resolution",
                    on_change=lambda e: self._set(dpi=e.value),
                ).classes("w-40").mark("preview-resolution")
                ui.checkbox(
                    "Smooth edges", value=False, on_change=lambda e: self._set(smooth=e.value)
                ).mark("preview-smooth")
            with ui.element("div").classes("w-full bg-grey-3 p-4 flex justify-center"):
                self.image = (
                    ui.element("img")
                    .style("image-rendering: pixelated; background: white")
                    .mark("preview-image")
                )
            self.caption = ui.label().classes("text-sm text-grey-8").mark("preview-caption")
            with ui.row().classes("w-full items-center"):
                ui.radio(
                    {False: "This record", True: "All records"},
                    value=False,
                    on_change=lambda e: setattr(self, "all_records", e.value),
                ).props("inline").mark("pdf-records")
                ui.space()
                ui.button("Save PDF", icon="picture_as_pdf", on_click=self.save_pdf).mark(
                    "save-pdf"
                )

    def open(self) -> None:
        self.refresh()
        self.dialog.open()

    def _set(self, **changes) -> None:
        for name, value in changes.items():
            setattr(self, name, value)
        self.refresh()

    def refresh(self) -> None:
        scene = self.scene_for(self.current_record(), self.dpi)
        png = to_png(scene, self.fonts, self.dpi, antialias=self.smooth)
        dots_w = round(scene.width * self.dpi / 25.4)
        dots_h = round(scene.height * self.dpi / 25.4)
        zoom = max(1, MAX_PREVIEW_WIDTH // max(dots_w, 1))
        width = min(dots_w * zoom, MAX_PREVIEW_WIDTH)
        self.image.props(f'src="data:image/png;base64,{base64.b64encode(png).decode()}"')
        self.image.style(f"width: {width}px")
        count = self.record_count()
        record = f"record {self.current_record() + 1} of {count}" if count else "no data"
        self.caption.text = (
            f"{scene.width:g} x {scene.height:g} mm, {dots_w} x {dots_h} dots at "
            f"{self.dpi} dpi, {record}"
        )

    def pdf(self) -> bytes:
        count = self.record_count()
        records = range(count) if self.all_records and count else [self.current_record()]
        return to_pdf([self.scene_for(r, self.dpi) for r in records], self.fonts)

    async def save_pdf(self) -> None:
        data = self.pdf()
        filename = f"{self.file_stem()}.pdf"
        window = app.native.main_window
        if window is None:  # browser mode
            ui.download.content(data, filename, "application/pdf")
            return
        import webview

        result = await window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename=filename, file_types=("PDF files (*.pdf)",)
        )
        if not result:
            return
        path = Path(result[0] if isinstance(result, tuple | list) else result)
        path.write_bytes(data)
        ui.notify(f"Saved {path.name}")
