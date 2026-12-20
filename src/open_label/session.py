"""An open document: the file, its path and its live data."""

from __future__ import annotations

import os
from pathlib import Path

from open_label.data import credentials, csv_source, paths, trust
from open_label.data.dataset import ONE_SOURCE, DataSet, document_dir
from open_label.data.trust import TrustStore
from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import CsvSource, LabelDocument, Media, SqlSource, Variable
from open_label.editing.commands import History
from open_label.text import embedding
from open_label.text.fonts import default_library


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
        self.counter_floor: dict[str, int] = {}  # next values reached by printing (ADR-0026)
        embedding.register(package, default_library())

    @classmethod
    def new(cls, media: Media) -> DocumentSession:
        return cls(DocumentPackage(LabelDocument(media=media.model_copy(deep=True))))

    @classmethod
    def open(cls, path: str | os.PathLike) -> DocumentSession:
        return cls(container.load(path), path)

    def trusted(self, source: SqlSource) -> bool:
        return source in self.trust or trust.key(source) in self.run_once

    def allow_query(self, source_id: str, always: bool) -> None:
        """The user agreed that a query may run: once in this session, or always on this
        computer (ADR-0028). Read the source."""
        source = next(s for s in self.document.sources if s.id == source_id)
        assert isinstance(source, SqlSource)
        if always:
            self.trust.add(source)
        else:
            self.run_once.add(trust.key(source))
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

    @property
    def document(self) -> LabelDocument:
        return self.package.document

    def save(self, path: str | os.PathLike | None = None) -> None:
        """Save to the current path, or to a new one. Source paths follow the document."""
        target = Path(os.path.abspath(path)) if path is not None else self.path
        if target is None:
            raise ValueError("The document has no file name yet.")
        old_dir = document_dir(self.path)
        # What saving changes before it writes. When the write fails, it is put back, so
        # the session still describes its old file (#190).
        document = self.document
        before = (
            [(s, s.path, getattr(s, "absolute_path", None)) for s in document.sources],
            list(document.fonts),
            list(document.assets),
            dict(self.package.assets),
            self.left_out,
        )
        try:
            if target.parent != old_dir:
                for source in document.sources:
                    paths.rebase(source, old_dir, target.parent)
            self.left_out = embedding.update_package(self.package, default_library())
            container.save(self.package, target)
        except BaseException:
            sources, document.fonts, document.assets, assets, self.left_out = before
            self.package.assets.clear()
            self.package.assets.update(assets)
            for source, path, absolute in sources:
                if path is not None:  # file sources; a database server has no path
                    source.path, source.absolute_path = path, absolute
            raise
        self.history.mark_saved()
        self.path = target
        self.data.document_dir = target.parent

    def refresh(self) -> None:
        self.data.refresh()

    def counters_printed(self, advanced: dict[str, int]) -> None:
        """A job was accepted: move each counter's next value forward, here and in the
        file on disk. Nothing else in the file changes, so other edits stay unsaved."""
        for variable in self.document.variables:
            if variable.counter is not None and variable.id in advanced:
                value = max(variable.counter.next, advanced[variable.id])
                variable.counter.next = value
                self.counter_floor[variable.id] = value
        if self.path is None or not self.path.exists():
            return
        stored = container.load(self.path)
        changed = False
        for variable in stored.document.variables:
            if variable.counter is not None and variable.id in advanced:
                value = max(variable.counter.next, advanced[variable.id])
                changed = changed or value != variable.counter.next
                variable.counter.next = value
        if changed:
            container.save(stored, self.path)

    def keep_counters(self) -> list[tuple[str, int]]:
        """Undo or an edit cannot move a next value below what printing reached. Return
        (field name, next value) of each counter that was moved back up."""
        kept = []
        for variable in self.document.variables:
            floor = self.counter_floor.get(variable.id)
            if variable.counter is not None and floor is not None and variable.counter.next < floor:
                variable.counter.next = floor
                kept.append((variable.name, floor))
        return kept

    def csv_source(self, file: str | os.PathLike, name: str | None = None) -> CsvSource:
        """A source for a CSV file, with detected encoding and delimiter. The path is
        relative to the document when the document has a file."""
        settings = csv_source.detect(file)
        path, absolute = paths.source_paths(file, document_dir(self.path))
        return CsvSource(
            name=name or Path(file).stem,
            path=path,
            absolute_path=absolute,
            encoding=settings.encoding,
            delimiter=settings.delimiter,
        )

    def link_csv(self, file: str | os.PathLike, name: str | None = None) -> CsvSource:
        """Add a CSV file as a source, with detected encoding and delimiter, and read it."""
        if self.document.sources:  # until lookup sources exist (ADR-0037, #249)
            raise ValueError(ONE_SOURCE)
        settings = csv_source.detect(file)
        path, absolute = paths.source_paths(file, document_dir(self.path))
        source = CsvSource(
            name=name or Path(file).stem,
            path=path,
            absolute_path=absolute,
            encoding=settings.encoding,
            delimiter=settings.delimiter,
        )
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
