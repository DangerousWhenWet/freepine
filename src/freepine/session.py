"""An open document: the file, its path and its live data."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from freepine.data import credentials, csv_source, network, paths, trust
from freepine.data.dataset import DataSet, document_dir
from freepine.data.trust import TrustStore
from freepine.document import container
from freepine.document.container import DocumentPackage
from freepine.document.model import (
    CsvSource,
    FolderImages,
    ImageElement,
    LabelDocument,
    Lookup,
    Media,
    SqlSource,
    Variable,
    XlsxSource,
    new_document_id,
)
from freepine.editing.commands import History
from freepine.printing.state import LabelState, StateError
from freepine.render.chosen import ImageFiles
from freepine.text import embedding
from freepine.text.fonts import default_library


class DocumentSession:
    """Holds one document while it is open. Sources are read on open and on refresh."""

    def __init__(self, package: DocumentPackage, path: str | os.PathLike | None = None) -> None:
        self.package = package
        self.path = Path(os.path.abspath(path)) if path is not None else None
        self.trust = TrustStore()
        self.run_once: set[str] = set()  # queries the user let run once in this session
        self.data = DataSet(
            package.document,
            document_dir(self.path),
            trust=self.trusted,
            password=credentials.get,
            background=True,
        )
        self.data.refresh()
        self.history = History(package.document)
        self.left_out: list[embedding.Candidate] = []  # fonts not included at the last save
        # Counters and print history: the state file of a saved label (ADR-0036)
        self.state = LabelState(package.document, self.path, package.id_saved)
        self.update_counters()
        embedding.register(package, default_library())

    @classmethod
    def new(cls, media: Media) -> DocumentSession:
        return cls(DocumentPackage(LabelDocument(media=media.model_copy(deep=True))))

    @classmethod
    def open(cls, path: str | os.PathLike) -> DocumentSession:
        return cls(container.load(path), path)

    def trusted(self, source: SqlSource) -> bool:
        folder = document_dir(self.path)
        return self.trust.trusts(source, folder) or trust.key(source, folder) in self.run_once

    def allow_query(self, source_id: str, always: bool) -> None:
        """The user agreed that a query may run: once in this session, or always on this
        computer (ADR-0028). Read the source."""
        source = next(s for s in self.document.sources if s.id == source_id)
        assert isinstance(source, SqlSource)
        if always:
            self.trust.add(source, document_dir(self.path))
        else:
            self.run_once.add(trust.key(source, document_dir(self.path)))
        self.data.refresh_source(source_id)

    def password_sources(self) -> list[SqlSource]:
        """SQL sources that wait for a password."""
        states = self.data.sources
        return [
            s
            for s in self.document.sources
            if isinstance(s, SqlSource) and s.id in states and states[s.id].needs_password
        ]

    def untrusted_sources(self) -> list[SqlSource]:
        """SQL sources whose query has not run, because the user did not agree yet."""
        states = self.data.sources
        return [
            s
            for s in self.document.sources
            if isinstance(s, SqlSource) and s.id in states and states[s.id].untrusted
        ]

    def network_paths(self) -> list[tuple[str, Path]]:
        """Network paths that wait for the user (#419): what uses each one, and the path."""
        states = self.data.sources
        found = [
            (f'The source "{s.name}"', state.network)
            for s in self.document.sources
            if (state := states.get(s.id)) is not None and state.network is not None
        ]
        for element in self.document.walk():
            if isinstance(element, ImageElement) and isinstance(element.source, FolderImages):
                waits = paths.waiting_folder(element.source, document_dir(self.path))
                if waits is not None:
                    found.append(("An image", waits))
        return found

    def allow_network(self, path: Path) -> None:
        """The user agreed to use the network folder of this path: read its sources."""
        network.allow(path)
        for source in self.document.sources:
            state = self.data.sources.get(source.id)
            if state is not None and state.network is not None:
                self.data.refresh_source(source.id)

    @property
    def document(self) -> LabelDocument:
        return self.package.document

    def save(self, path: str | os.PathLike | None = None) -> None:
        """Save to the current path, or to a new one. Source paths follow the document."""
        target = Path(os.path.abspath(path)) if path is not None else self.path
        if target is None:
            raise ValueError("The document has no file name yet.")
        old_dir = document_dir(self.path)
        trusted = [
            s
            for s in self.document.sources
            if isinstance(s, SqlSource) and self.trust.trusts(s, old_dir)
        ]
        once = [s for s in self.document.sources if isinstance(s, SqlSource) and self.trusted(s)]
        # What saving changes before it writes. When the write fails, it is put back, so
        # the session still describes its old file (#190).
        document = self.document
        counters = [v.counter for v in document.variables if v.counter is not None]
        folders = [
            e.source
            for e in document.walk()
            if isinstance(e, ImageElement) and isinstance(e.source, FolderImages)
        ]
        old_folders = [(f, f.folder, f.absolute_folder) for f in folders]
        before = (
            [(s, s.path, getattr(s, "absolute_path", None)) for s in document.sources],
            list(document.fonts),
            list(document.assets),
            dict(self.package.assets),
            self.left_out,
            document.document_id,
            [c.next for c in counters],
        )
        # Save As always makes a new label: a new document ID and no history (ADR-0036).
        save_as = self.path is not None and target != self.path
        try:
            if save_as:
                document.document_id = new_document_id()
                for counter in counters:
                    counter.next = None
            else:
                self.state.forget_legacy()
            if target.parent != old_dir:
                if old_dir is not None:  # its files needed no question: do not ask now
                    network.allow(old_dir)
                for source in document.sources:
                    paths.rebase(source, old_dir, target.parent)
                for folder in folders:
                    paths.rebase_folder(folder, old_dir, target.parent)
            self.left_out = embedding.update_package(self.package, default_library())
            container.save(self.package, target)
        except BaseException:
            sources, document.fonts, document.assets, assets, self.left_out, doc_id, nexts = before
            document.document_id = doc_id
            for counter, value in zip(counters, nexts, strict=True):
                counter.next = value
            self.package.assets.clear()
            self.package.assets.update(assets)
            for source, path, absolute in sources:
                if path is not None:  # file sources; a database server has no path
                    source.path, source.absolute_path = path, absolute
            for folder, path, absolute in old_folders:
                folder.folder, folder.absolute_folder = path, absolute
            raise
        self.history.mark_saved()
        self.path = target
        # The same queries, with their paths from the new folder (#423).
        self.run_once |= {trust.key(s, target.parent) for s in once}
        with contextlib.suppress(OSError):  # the label is saved: Freepine only asks again
            for source in trusted:
                self.trust.add(source, target.parent)
        self.data.document_dir = target.parent
        if save_as:
            self.state.memory.clear()  # a new label starts at the start values
        self.state.moved(target)
        self.update_counters()

    @property
    def images(self) -> ImageFiles:
        """The images of the label, and its folder for images from files (ADR-0043)."""
        return ImageFiles(self.package.assets, document_dir(self.path))

    def refresh(self) -> None:
        self.data.refresh()
        self.update_counters()

    def update_counters(self) -> list[str]:
        """Read the counters' next values again, for the editor's preview. Returns a
        problem with the state file, if there is one."""
        try:
            self.data.counter_next = self.state.next_values()
        except StateError as error:  # next_values reports most problems as start values
            return [str(error)]
        return []

    def csv_source(self, file: str | os.PathLike, name: str | None = None) -> CsvSource:
        """A source for a CSV file, with detected encoding and delimiter. The path is
        relative to the document when the document has a file."""
        settings = csv_source.detect(file)
        network.allow(file)  # the user chose it
        path, absolute = paths.source_paths(file, document_dir(self.path))
        return CsvSource(
            name=name or Path(file).stem,
            path=path,
            absolute_path=absolute,
            encoding=settings.encoding,
            delimiter=settings.delimiter,
        )

    def excel_source(self, file: str | os.PathLike, sheet: str) -> XlsxSource:
        """A source for a sheet of an Excel file (ADR-0052)."""
        network.allow(file)  # the user chose it
        path, absolute = paths.source_paths(file, document_dir(self.path))
        return XlsxSource(name=Path(file).stem, path=path, absolute_path=absolute, sheet=sheet)

    def link_csv(self, file: str | os.PathLike, name: str | None = None) -> CsvSource:
        """Add a CSV file as a source, with detected encoding and delimiter, and read it."""
        settings = csv_source.detect(file)
        network.allow(file)  # the user chose it
        path, absolute = paths.source_paths(file, document_dir(self.path))
        source = CsvSource(
            name=name or Path(file).stem,
            path=path,
            absolute_path=absolute,
            encoding=settings.encoding,
            delimiter=settings.delimiter,
        )
        if self.document.driving() is not None:  # a lookup source (ADR-0037)
            source.lookup = Lookup()
        self.document.sources.append(source)
        self.refresh()
        return source

    def bind(self, name: str, source: CsvSource, column: str) -> Variable:
        """Add a variable bound to a source column. The first value becomes provisional."""
        table = self.data.sources[source.id].table
        if table is None or column not in table.columns:
            raise ValueError(f"The source {source.name!r} has no column {column!r}.")
        provisional = table.value(0, column) if table.rows else ""
        variable = Variable(name=name, source=source.id, column=column, provisional=provisional)
        self.document.variables.append(variable)
        return variable
