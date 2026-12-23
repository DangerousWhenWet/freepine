"""Preview: the label as the printer receives it, and actual-size PDF output."""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path

from nicegui import app, ui

from freepine.dialogs import Frame
from freepine.render.scene import Scene
from freepine.render.skia_output import to_pdf, to_png
from freepine.text.fonts import FontLibrary
from freepine.units import MM, Unit

RESOLUTIONS = [180, 203, 300, 600]  # dpi
DEFAULT_RESOLUTION = 300
MAX_PREVIEW_WIDTH = 760  # CSS px


class PreviewDialog:
    """Shows one record at a printer resolution and saves PDFs.

    `scene_for(record, dpi)` builds the scene; `record_count()` and `current_record()`
    describe the data. The preview is a raster with whole printer dots, so barcode module
    snapping and thin lines look as they will print. It opens at the resolution of the
    editor's printer, `printer_dpi()`, when there is one (#275).
    """

    def __init__(
        self,
        scene_for: Callable[[int, float | None], Scene],
        record_count: Callable[[], int],
        current_record: Callable[[], int],
        fonts: FontLibrary,
        file_stem: Callable[[], str],
        printer_dpi: Callable[[], float | None] = lambda: None,
        unit: Callable[[], Unit] = lambda: MM,
    ) -> None:
        self.scene_for = scene_for
        self.record_count = record_count
        self.current_record = current_record
        self.fonts = fonts
        self.file_stem = file_stem
        self.printer_dpi = printer_dpi
        self.unit = unit
        self.dpi = DEFAULT_RESOLUTION
        self.smooth = False
        self.all_records = False

        self.record = 0
        with ui.dialog() as self.dialog:
            frame = Frame("Preview", 980, "preview", self.dialog.close)
        with frame.body, ui.element("div").classes("ol-split ol-preview"):
            with ui.column():
                with ui.element("div").classes("ol-proof"):
                    self.image = (
                        ui.element("img")
                        .style("image-rendering:pixelated")
                        .props('alt="Label proof"')
                        .mark("preview-image")
                    )
                with ui.row().classes("w-full items-center gap-1"):
                    self.previous = (
                        ui.button(icon="chevron_left", on_click=lambda: self._move(-1))
                        .props('flat dense aria-label="Previous record"')
                        .mark("preview-previous")
                    )
                    self.caption = ui.label().classes("flex-1 text-center").mark("preview-caption")
                    self.next = (
                        ui.button(icon="chevron_right", on_click=lambda: self._move(1))
                        .props('flat dense aria-label="Next record"')
                        .mark("preview-next")
                    )
            with ui.column():
                self.resolution = (
                    ui.select(
                        {r: f"{r} dpi" for r in RESOLUTIONS},
                        value=self.dpi,
                        label="Printer resolution",
                        on_change=lambda e: self._set(dpi=e.value),
                    )
                    .props("outlined dense")
                    .classes("w-full")
                    .mark("preview-resolution")
                )
                ui.checkbox(
                    "Smooth edges", value=False, on_change=lambda e: self._set(smooth=e.value)
                ).props("dense").mark("preview-smooth")
                ui.separator()
                ui.label("Save PDF").classes("font-medium")
                ui.radio(
                    {False: "This record", True: "All records"},
                    value=False,
                    on_change=lambda e: setattr(self, "all_records", e.value),
                ).props("dense").mark("pdf-records")
        with frame.actions:
            ui.space()
            ui.button("Close", on_click=self.dialog.close).props("flat")
            ui.button("Save PDF", icon="picture_as_pdf", on_click=self.save_pdf).mark("save-pdf")

    def _move(self, delta: int) -> None:
        self.record = max(0, min(self.record + delta, self.record_count() - 1))
        self.refresh()

    def open(self) -> None:
        self.record = self.current_record()
        printer = self.printer_dpi()
        dpi = round(printer) if printer else DEFAULT_RESOLUTION
        options = {r: f"{r} dpi" for r in sorted({*RESOLUTIONS, dpi})}
        if printer:
            options[dpi] = f"{dpi} dpi (printer)"
        self.resolution.set_options(options)
        if self.resolution.value != dpi:
            self.resolution.set_value(dpi)  # its change event sets self.dpi and refreshes
        else:
            self.refresh()
        self.dialog.open()

    def _set(self, **changes) -> None:
        for name, value in changes.items():
            setattr(self, name, value)
        self.refresh()

    def refresh(self) -> None:
        scene = self.scene_for(self.record, self.dpi)
        png = to_png(scene, self.fonts, self.dpi, antialias=self.smooth)
        dots_w = round(scene.width * self.dpi / 25.4)
        dots_h = round(scene.height * self.dpi / 25.4)
        zoom = max(1, MAX_PREVIEW_WIDTH // max(dots_w, 1))
        width = min(dots_w * zoom, MAX_PREVIEW_WIDTH)
        self.image.props(f'src="data:image/png;base64,{base64.b64encode(png).decode()}"')
        self.image.style(f"width: {width}px")
        count = self.record_count()
        self.previous.set_enabled(self.record > 0)
        self.next.set_enabled(self.record + 1 < count)
        unit = self.unit()
        record = f"record {self.record + 1} of {count}" if count else "no data"
        self.caption.text = (
            f"{unit.number(scene.width)} x {unit.number(scene.height)} {unit.suffix}, "
            f"{dots_w} x {dots_h} dots at "
            f"{self.dpi} dpi, {record}"
        )

    def pdf(self) -> bytes:
        count = self.record_count()
        records = range(count) if self.all_records and count else [self.record]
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
