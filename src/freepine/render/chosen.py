"""Images chosen by data (ADR-0043): the image of an element for one record.

An image source has a name, an expression. The name selects an image that is stored in
the label, or a file in one folder. A name comes from data, so it cannot be trusted: it
never leads outside the folder.

Files are not kept in memory. A job can have hundreds of photos: an `ImageSource` of a
file reads it again when it is drawn, through a small cache.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections import OrderedDict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock

from freepine.data import network
from freepine.data.computed import Expressions
from freepine.data.paths import folder_of, waiting_folder
from freepine.data.value import Value
from freepine.document.model import EmbeddedImages, ImageElement, image_name_key
from freepine.expressions import EvaluationError, ExpressionError, evaluate, to_text
from freepine.render import images

SUFFIXES = (".png", ".jpg", ".jpeg", ".svg")
KEPT_BYTES = 128 * 1024**2  # file contents kept in memory
KEPT_FACTS = 50_000  # files whose hash and size are known

Stamp = tuple[str, int, int]  # path, size, change time: another stamp is another image


@dataclass(frozen=True)
class ImageSource:
    """An image that can be drawn. `data` of a file is read when it is needed."""

    sha256: str
    media_type: str
    stored: bytes | None = field(default=None, repr=False)
    stamp: Stamp | None = None

    @property
    def data(self) -> bytes:
        if self.stored is not None:
            return self.stored
        assert self.stamp is not None
        data = _FILES.read(self.stamp)
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise images.ImageError(f"{self.stamp[0]} changed while it was used.")
        return data


@dataclass(frozen=True)
class Chosen:
    """The image for a record, or the reason that there is none."""

    name: str
    image: ImageSource | None = None
    problem: str = ""


class _Files:
    """Facts and recent contents of image files, for all threads."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._facts: OrderedDict[Stamp, ImageSource | str] = OrderedDict()
        self._data: OrderedDict[Stamp, bytes] = OrderedDict()
        self._by_hash: dict[str, ImageSource] = {}

    def image(self, path: Path) -> ImageSource | str:
        """The image in a file, or why it cannot be used."""
        try:
            stat = path.stat()
        except OSError as error:
            return _reason(error)
        if stat.st_size > images.MAX_IMAGE_BYTES:
            return f"The image is larger than {images.MAX_IMAGE_BYTES // 1024**2} MB."
        stamp = (str(path), stat.st_size, stat.st_mtime_ns)
        with self._lock:
            if stamp in self._facts:
                self._facts.move_to_end(stamp)
                return self._facts[stamp]
        try:
            data = self.read(stamp)
            info = images.inspect(data)
        except OSError as error:
            return _reason(error)  # not kept: a network folder can come back
        except images.ImageError as error:
            found: ImageSource | str = str(error)
        else:
            found = ImageSource(hashlib.sha256(data).hexdigest(), info.media_type, stamp=stamp)
        with self._lock:
            self._facts[stamp] = found
            if isinstance(found, ImageSource):
                self._by_hash[found.sha256] = found
            while len(self._facts) > KEPT_FACTS:
                _, old = self._facts.popitem(last=False)
                if isinstance(old, ImageSource) and self._by_hash.get(old.sha256) is old:
                    del self._by_hash[old.sha256]
        return found

    def read(self, stamp: Stamp) -> bytes:
        with self._lock:
            if stamp in self._data:
                self._data.move_to_end(stamp)
                return self._data[stamp]
        with open(stamp[0], "rb") as file:
            data = file.read(images.MAX_IMAGE_BYTES + 1)  # it can grow after the check
        with self._lock:
            self._data[stamp] = data
            while len(self._data) > 1 and sum(map(len, self._data.values())) > KEPT_BYTES:
                self._data.popitem(last=False)
        return data

    def by_hash(self, sha256: str) -> ImageSource | None:
        with self._lock:
            return self._by_hash.get(sha256)


_FILES = _Files()


def used_file(sha256: str) -> ImageSource | None:
    """A file that was chosen for a label in this program run, by its hash."""
    return _FILES.by_hash(sha256)


def _reason(error: OSError) -> str:
    return f"The file cannot be read: {error.strerror or error}."


class ImageFiles(Mapping[str, bytes]):
    """The bytes of a label's assets by SHA-256, and the folder of the label, which image
    folders are relative to."""

    def __init__(
        self, assets: Mapping[str, bytes], document_dir: str | os.PathLike | None = None
    ) -> None:
        self.assets = assets
        self.document_dir = Path(document_dir) if document_dir is not None else None

    def __getitem__(self, sha256: str) -> bytes:
        return self.assets[sha256]

    def __iter__(self) -> Iterator[str]:
        return iter(self.assets)

    def __len__(self) -> int:
        return len(self.assets)

    def copy(self) -> ImageFiles:
        """For another thread: the user can add images while it runs."""
        return ImageFiles(dict(self.assets), self.document_dir)


def file_in(folder: Path, name: str) -> Path | str:
    """The file with this name in the folder, or why it cannot be used. The name comes
    from data: it cannot lead out of the folder, also not through a link."""
    parts = [p for p in re.split(r"[/\\]", name) if p != "."]
    if not parts or any(p in ("", "..") or ":" in p or "\0" in p for p in parts):
        return "The name must be a path inside the folder."
    if not parts[-1].lower().endswith(SUFFIXES):
        return "The name must end with .png, .jpg, .jpeg or .svg."
    try:
        root = folder.resolve()
        path = root.joinpath(*parts).resolve()
        if not path.is_relative_to(root):
            return "The file is a link that leads outside the folder."
        if not path.is_file():
            return "The file is not in the folder."
    except (OSError, RuntimeError, ValueError):  # for example a name that is too long
        return "The file cannot be read."
    return path


def choose(
    element: ImageElement,
    expressions: Expressions,
    values: Mapping[str, Value],
    files: Mapping[str, bytes],
) -> Chosen:
    """The image of an element with a source. `values` are resolved: computed fields and
    counters included."""
    source = element.source
    assert source is not None
    compiled = expressions.compile(source.name)
    if isinstance(compiled, ExpressionError):
        return Chosen("", problem=f"The image name has an error: {compiled}")
    try:
        name = to_text(evaluate(compiled, expressions.inputs(compiled, values))).strip()
    except EvaluationError as error:
        return Chosen("", problem=f"The image name has an error: {error}")
    if not name:
        return Chosen("", problem="The image name is empty.")
    if isinstance(source, EmbeddedImages):
        return _embedded(source, name, expressions, files)
    document_dir = getattr(files, "document_dir", None)
    folder = folder_of(source, document_dir)
    if folder is None:
        if waits := waiting_folder(source, document_dir):  # #419
            return Chosen(
                name,
                problem=f"The image folder is in the network folder {network.share(waits)}. "
                "To allow it, open the label again or use Change folder.",
            )
        return Chosen(name, problem=f"The image folder {source.folder} is not found.")
    path = file_in(folder, name)
    found = _FILES.image(path) if isinstance(path, Path) else path
    if isinstance(found, str):
        return Chosen(name, problem=f"{name}: {found}")
    return Chosen(name, found)


def _embedded(
    source: EmbeddedImages, name: str, expressions: Expressions, files: Mapping[str, bytes]
) -> Chosen:
    key = image_name_key(name)
    sha256 = next((s for n, s in source.images.items() if image_name_key(n) == key), None)
    if sha256 is None:
        return Chosen(name, problem=f"The label has no image named {name}.")
    entry = next((a for a in expressions.document.assets if a.sha256 == sha256), None)
    data = files.get(sha256)
    if entry is None or data is None:
        return Chosen(name, problem=f"{name}: The image data is missing.")
    return Chosen(name, ImageSource(sha256, entry.media_type, data))


def chosen_images(
    expressions: Expressions, values: Mapping[str, Value], files: Mapping[str, bytes]
) -> dict[str, Chosen]:
    """The images of all the elements with a source that print, by element ID."""
    if not expressions.image_elements:
        return {}
    hidden = expressions.hidden(values)
    return {
        e.id: choose(e, expressions, values, files)
        for e in expressions.image_elements
        if e.id not in hidden
    }
