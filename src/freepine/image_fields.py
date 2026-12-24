"""The inspector's fields of an image: the same on every label, or chosen by data from
images in the label or from a folder (ADR-0043)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from functools import partial
from pathlib import PurePath
from typing import Any

from nicegui import ui

from freepine.data import network
from freepine.data.paths import source_paths
from freepine.document.model import (
    Asset,
    EmbeddedImages,
    FolderImages,
    ImageElement,
    image_name_key,
)
from freepine.editing.commands import AddAsset, Command, Compound, EditError
from freepine.expression_input import expression_input, expression_value
from freepine.render import images

KINDS = {
    "fixed": "The same on every label",
    "embedded": "Chosen by data, from this label",
    "folder": "Chosen by data, from a folder",
}
FITS = {"contain": "Fit inside the box", "cover": "Fill the box", "stretch": "Stretch"}


def image_kind(element: ImageElement) -> str:
    return element.source.kind if element.source is not None else "fixed"


def shape_of(element: ImageElement) -> tuple:
    """What the fields depend on. Not the names of the images: the user types them."""
    source = element.source
    if isinstance(source, EmbeddedImages):
        return ("embedded", *source.images.values())
    return (image_kind(element), element.asset)


def _literal(name: str) -> str:
    """The name as an expression that gives the same image for every record."""
    return "'" + name.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _free_name(name: str, taken: list[str]) -> str:
    keys = {image_name_key(n) for n in taken}
    found, number = name, 2
    while image_name_key(found) in keys:
        found, number = f"{name} {number}", number + 1
    return found


class ImageFields:
    """Builds the fields into the properties panel, a BoundFields."""

    def __init__(self, panel: Any, fixed: Callable[[ImageElement], None]) -> None:
        self.panel = panel
        self.fixed = fixed  # the fields of a fixed image

    def build(self, element: ImageElement) -> None:
        panel = self.panel
        kind = (
            ui.select(KINDS)
            .props('dense aria-label="Which image"')
            .classes("w-full")
            .mark("prop-image-kind")
        )
        kind.value = image_kind(element)
        panel._fields.append((kind, lambda: image_kind(panel.element())))
        kind.on_value_change(lambda e: self._change_kind(e.value))
        source = element.source
        if source is None:
            self.fixed(element)
            return
        expression_input(
            panel,
            panel.document,
            lambda: getattr(panel.element().source, "name", None),
            lambda value: self._source("Change image name", name=value or {"text": ""}),
            "prop-image-expression",
            "Image name",
        )
        example = "market" if source.kind == "embedded" else 'f"{sku}.jpg"'
        ui.label(f"A field or an expression, for example {example}.").classes("ol-note")
        status = ui.label().classes("ol-note").props('role="status"').mark("prop-image-status")
        panel._watchers.append(lambda: self._show_status(status))
        fit = ui.select(FITS).props('dense aria-label="Image fit"').classes("w-full")
        panel._field(
            fit.mark("prop-image-fit"),
            lambda: panel.element().fitting,
            lambda v: panel._set("Change image fit", fit=v),
        )
        if isinstance(source, EmbeddedImages):
            self._embedded(source)
        else:
            self._folder(source)

    def _show_status(self, label: ui.label) -> None:
        scene, element = self.panel.scene(), self.panel.element()
        node = scene.find(element.id) if scene is not None and element is not None else None
        label.text = (node.error or "") if node is not None else ""
        label.classes(add="text-negative")

    def _source(self, label: str, **changes: Any) -> Command:
        source = self.panel.element().source
        return self.panel._set(label, source={**source.model_dump(), **changes})

    def _run(self, make: Callable[[], Command]) -> None:
        try:
            self.panel.history().execute(make())
        except EditError as error:
            ui.notify(str(error), type="negative")

    # ---- images in the label

    def _embedded(self, source: EmbeddedImages) -> None:
        for index, name in enumerate(source.images):
            with ui.row().classes("w-full items-center no-wrap gap-1"):
                field = (
                    ui.input()
                    .props(f'aria-label="Name of image {index + 1}"')
                    .classes("flex-1 min-w-0")
                    .mark(f"prop-image-name-{index}")
                )
                self.panel._field(
                    field, partial(self._name_at, index), partial(self._rename, index)
                )
                ui.button(icon="close", on_click=partial(self._remove, index)).props(
                    f'flat dense size=sm aria-label="Remove image {name}"'
                ).mark(f"prop-image-remove-{index}")
        ui.button("Add images", icon="add_photo_alternate", on_click=self._add).props(
            "flat dense no-caps"
        ).mark("prop-image-add")

    def _images(self) -> dict[str, str]:
        source = self.panel.element().source
        return dict(source.images) if isinstance(source, EmbeddedImages) else {}

    def _name_at(self, index: int) -> str:
        names = list(self._images())
        return names[index] if index < len(names) else ""

    def _rename(self, index: int, name: str | None) -> Command:
        name = (name or "").strip()
        items = list(self._images().items())
        others = [n for i, (n, _) in enumerate(items) if i != index]
        if not image_name_key(name):
            raise EditError("Enter a name.")
        if _free_name(name, others) != name:
            raise EditError("Another image has this name.")
        items[index] = (name, items[index][1])
        return self._source("Rename image", images=dict(items))

    def _remove(self, index: int) -> None:
        items = list(self._images().items())
        del items[index]
        self._run(lambda: self._source("Remove image", images=dict(items)))

    async def _add(self) -> None:
        element_id = self.panel.element().id
        try:
            picked = await self.panel.files.pick_images()
        except (OSError, images.ImageError) as error:
            ui.notify(f"The images cannot be added: {error}", type="negative")
            return
        found, commands = self._images(), []
        if not picked or not self._same(element_id, "embedded"):
            return
        for name, data in picked:
            asset = self._asset(name, data)
            if asset is not None:
                commands.append(AddAsset(asset))
                found[_free_name(PurePath(name).stem or "image", list(found))] = asset.sha256
        if commands:
            self._run(
                lambda: Compound(
                    [*commands, self._source("Add images", images=found)], "Add images"
                )
            )

    def _asset(self, name: str, data: bytes) -> Asset | None:
        """List a picked file as an asset. Its bytes stay in the package by hash."""
        try:
            info = images.inspect(data)
        except images.ImageError as error:
            ui.notify(f"{name} cannot be added: {error}", type="negative")
            return None
        sha = hashlib.sha256(data).hexdigest()
        self.panel.assets().setdefault(sha, data)
        return Asset(sha256=sha, media_type=info.media_type, name=name)

    def _same(self, element_id: str, kind: str) -> bool:
        """The image is still selected and unchanged after a file dialog."""
        element = self.panel.element()
        return (
            isinstance(element, ImageElement)
            and element.id == element_id
            and image_kind(element) == kind
        )

    # ---- a folder

    def _folder(self, source: FolderImages) -> None:
        path = ui.label().classes("ol-note break-all").mark("prop-image-folder")
        self.panel._watchers.append(
            lambda: path.set_text(getattr(self.panel.element().source, "folder", ""))
        )
        ui.button("Change folder", icon="folder_open", on_click=self._change_folder).props(
            "flat dense no-caps"
        ).mark("prop-image-change-folder")

    async def _pick_folder(self) -> dict[str, str] | None:
        folder = await self.panel.files.pick_folder()
        if folder is None:
            return None
        network.allow(folder)  # the user chose it
        stored, absolute = source_paths(folder, self.panel.document_dir())
        return {"folder": stored, "absolute_folder": absolute}

    async def _change_folder(self) -> None:
        element_id = self.panel.element().id
        paths = await self._pick_folder()
        if paths is not None and self._same(element_id, "folder"):
            self._run(lambda: self._source("Change image folder", **paths))

    # ---- another kind

    async def _change_kind(self, kind: str) -> None:
        element = self.panel.element()
        if self.panel._syncing or element is None or kind == image_kind(element):
            return
        old = image_kind(element)
        try:
            command = await self._to(kind, element)
        except (OSError, images.ImageError) as error:
            ui.notify(f"The image cannot be used: {error}", type="negative")
            command = None
        if command is not None and self._same(element.id, old):
            self._run(command)
        else:
            self.panel._sync()  # show the kind that the image still has

    async def _to(self, kind: str, element: ImageElement) -> Callable[[], Command] | None:
        document, source = self.panel.document(), element.source
        entry = next((a for a in document.assets if a.sha256 == element.asset), None)
        file_name = (entry.name if entry is not None else None) or "image"
        label = "Change image kind"
        if kind == "fixed":
            if isinstance(source, EmbeddedImages) and source.images:
                sha = next(iter(source.images.values()))
                return lambda: self.panel._set(label, asset=sha, source=None, fit=None)
            picked = await self.panel.files.pick_image()
            asset = self._asset(*picked) if picked is not None else None
            if asset is None:
                return None
            return lambda: Compound(
                [
                    AddAsset(asset),
                    self.panel._set(label, asset=asset.sha256, source=None, fit=None),
                ],
                label,
            )
        new: dict[str, Any] = {"kind": kind}
        if kind == "embedded":
            stem = PurePath(file_name).stem or "image"
            new["images"] = {stem: element.asset} if element.asset is not None else {}
            text = _literal(stem)
        else:
            paths = await self._pick_folder()
            if paths is None:
                return None
            new.update(paths)
            text = _literal(file_name)
        new["name"] = (
            source.name.model_dump() if source is not None else expression_value(document, text)
        )
        return lambda: self.panel._set(label, asset=None, source=new, fit=element.fit)
