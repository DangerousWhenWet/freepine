"""Dialogs for the media library: choose the media of a new label, and name media
saved to the library (ADR-0017)."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable

from nicegui import ui

from freepine.dialogs import Frame
from freepine.document.model import Media
from freepine.media.library import Entry, LibraryError, MediaLibrary, describe, use_entry
from freepine.units import MM, Unit

NEW_MEDIA_ID = "builtin:brother-dk-11209"  # 62 x 29 mm die-cut roll, when nothing else is set


def entry_options(library: MediaLibrary) -> dict[str, str]:
    """Select options: the user's media first, then the built-in media."""
    return {e.id: e.name if e.builtin else f"{e.name} (mine)" for e in library.entries()}


async def ask_media_name(default: str) -> str | None:
    """Ask for the name of media saved to the library."""
    with ui.dialog() as dialog, ui.card().classes("min-w-[400px]").mark("media-name-dialog"):
        ui.label("Save media to the library").classes("text-base")
        name = ui.input("Name", value=default).classes("w-full").mark("media-name")
        name.on("keydown.enter", lambda: dialog.submit(name.value))
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=lambda: dialog.submit(None)).props("flat").mark(
                "media-name-cancel"
            )
            ui.button("Save", on_click=lambda: dialog.submit(name.value)).mark("media-name-save")
    answer = await dialog
    dialog.delete()
    return answer


STOCK_ICONS = {
    "roll": (
        '<ellipse cx="7" cy="11" rx="5" ry="8"/>'
        '<ellipse cx="7" cy="11" rx="1.6" ry="3"/>'
        '<path d="M7 3h8c3 0 5 4 5 8v4l2 4H7M12 13h8"/>'
    ),
    "tape": '<path d="M2 7h20l-2 3 2 3-2 4H2zM6 7v10M10 11h6M10 14h4"/>',
    "sheet": '<rect x="4" y="2" width="16" height="20" rx="1"/><path d="M12 2v20M4 9h16M4 15h16"/>',
}


def _diagram(media: Media) -> str:
    """Draw validated dimensions only. Repeat the slot without one node per label."""
    if media.page is None:
        width, height = media.width, media.height
        shape = (
            f'<rect width="{width}" height="{height}" rx="{media.corner_radius}" '
            'fill="white" stroke="currentColor" vector-effect="non-scaling-stroke"/>'
        )
        caption = "Label proportions"
    else:
        width, height = media.page.width, media.page.height
        caption = f"Sheet with {media.columns} across and {media.rows} down"
        shape = f"""
        <rect width="{width}" height="{height}" fill="white" stroke="currentColor"/>
        <defs>
          <pattern id="slots" width="{media.pitch_x}" height="{media.pitch_y}"
                   patternUnits="userSpaceOnUse">
            <rect width="{media.width}" height="{media.height}" rx="{media.corner_radius}"
                  fill="var(--ol-subtle)" stroke="currentColor" stroke-width="1.6"/>
          </pattern>
        </defs>
        <g transform="translate({media.margin_left} {media.margin_top})">
          <rect width="{media.columns * media.pitch_x}" height="{media.rows * media.pitch_y}"
                fill="url(#slots)"/>
        </g>"""
    return (
        f'<svg viewBox="0 0 {width} {height}" width="225" height="132" '
        f'role="img" aria-label="{caption}">{shape}</svg>'
    )


class NewDialog:
    """New label: choose its media from the library. `create` makes the document."""

    def __init__(
        self,
        library: Callable[[], MediaLibrary],
        create: Callable[[Media], Awaitable[None]],
        unit: Callable[[], Unit] = lambda: MM,
    ) -> None:
        self.library = library
        self.unit = unit
        self.create = create
        self.kinds = {}
        with ui.dialog() as self.dialog:
            frame = Frame("New label", 710, "new-dialog", self.dialog.close)
        with frame.body, ui.element("div").classes("ol-split"):
            with ui.column():
                with ui.row().classes("w-full gap-1 no-wrap"):
                    for kind, icon in STOCK_ICONS.items():
                        button = ui.button(on_click=lambda k=kind: self._filter(k))
                        button.classes("flex-1").props("dense").mark(f"new-{kind}")
                        with button:
                            ui.html(
                                '<svg aria-hidden="true" width="20" height="20"'
                                ' viewBox="0 0 24 24" '
                                'fill="none" stroke="currentColor" stroke-width="1.6" '
                                f'stroke-linejoin="round" stroke-linecap="round">{icon}</svg>',
                                sanitize=False,
                            ).classes("mr-1")
                            ui.label(kind.title())
                        self.kinds[kind] = button
                self.media = (
                    ui.radio({}, on_change=self._show)
                    .props("dense")
                    .classes("ol-stock w-full")
                    .mark("new-media")
                )
            with ui.column():
                with ui.element("div").classes("ol-proof"):
                    self.diagram = (
                        ui.html(sanitize=False).style("color:var(--ol-accent)").mark("new-diagram")
                    )
                self.description = ui.label().mark("new-description")
                self.length = (
                    ui.number("Label length", min=0, on_change=self._measure)
                    .props("outlined dense")
                    .classes("w-full")
                    .mark("new-length")
                )
                self.remove_button = (
                    ui.button("Remove from library", icon="delete", on_click=self._remove)
                    .props("flat dense color=negative")
                    .mark("new-media-remove")
                )
                self.problem = ui.label().classes("text-negative").mark("new-problem")
        with frame.actions:
            self.size = ui.label().classes("flex-1")
            ui.button("Cancel", on_click=self.dialog.close).props("flat").mark("new-cancel")
            self.confirm = ui.button("Create label", on_click=self._create).mark("new-create")

    def open(self) -> None:
        library = self.library()
        library.load()
        self.problem.text = library.problem or ""
        self._select_default()
        self.dialog.open()

    def _select_default(self) -> None:
        library = self.library()
        entry = (
            library.get(library.default)
            or library.get(NEW_MEDIA_ID)
            or next(iter(library.entries()), None)
        )
        if entry:
            self._filter(entry.media.kind, entry.id)

    def _filter(self, kind: str, wanted: str | None = None) -> None:
        entries = self.library().entries()
        for key, button in self.kinds.items():
            button.set_enabled(any(e.media.kind == key for e in entries))
            button.props(f'aria-pressed="{str(key == kind).lower()}"')
            if key == kind:
                button.props(remove="outline")
            else:
                button.props("outline")
        names = entry_options(self.library())
        options = {e.id: names[e.id] for e in entries if e.media.kind == kind}
        self.media.set_options(options, value=wanted or next(iter(options), None))
        self._show()

    def _entry(self) -> Entry | None:
        return self.library().get(self.media.value)

    def _show(self, _event: object = None) -> None:
        entry = self._entry()
        if entry:
            self.length.set_visibility(entry.media.kind == "tape")
            unit = self.unit()
            self.length.props(f'suffix="{unit.suffix}" step={unit.step(1)}')
            self.length.value = round(unit.from_mm(entry.media.width), unit.decimals)
        self._measure()
        self.remove_button.set_visibility(entry is not None and not entry.builtin)

    def _measure(self) -> None:
        entry = self._entry()
        self.selected = None
        if entry:
            media = use_entry(None, entry)
            try:
                if media.kind == "tape":
                    unit, length = self.unit(), self.length.value or 0
                    if length == round(unit.from_mm(media.width), unit.decimals):
                        length = media.width  # not changed: no rounding
                    else:
                        length = unit.to_mm(length)
                    media = Media.model_validate(
                        {
                            **media.model_dump(),
                            "width": length,
                            "pitch_x": length + (media.pitch_x - media.width),
                        }
                    )
                self.selected = media
            except ValueError:
                pass
        self.confirm.set_enabled(self.selected is not None)
        if not self.selected:
            self.size.text = "Enter a valid label length."
            return
        self.description.text = describe(media, self.unit())
        self.size.text = f"{self.unit().size(media.width, media.height)} per label"
        self.diagram.content = _diagram(media)

    def _remove(self) -> None:
        entry = self._entry()
        if entry is None:
            return
        try:
            self.library().remove(entry.id)
        except LibraryError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(f'Removed "{entry.name}" from your media library.')
        self._select_default()

    async def _create(self) -> None:
        entry = self._entry()
        if entry is None or self.selected is None:
            return
        with contextlib.suppress(LibraryError):  # if it fails, the choice is not remembered
            self.library().set_default(entry.id)
        self.dialog.close()
        await self.create(self.selected)
