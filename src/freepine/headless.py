"""A label opened without the UI, for the command line (#242 to #245).

It uses the same data set, form checks, record selection and planner as the Print dialog,
so that both give the same labels (ADR-0039). It does not import NiceGUI. Where the dialog
asks a question or shows a stand-in value, this raises `CommandError`.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from freepine.data import credentials, csv_source, excel_source, network, paths
from freepine.data.credentials import needs_password
from freepine.data.csv_source import SourceUnavailable
from freepine.data.dataset import DataSet, DrivingRead, SourceState, Value, document_dir
from freepine.data.trust import TrustStore
from freepine.document import container
from freepine.document.container import DocumentPackage
from freepine.document.model import (
    CsvSource,
    FolderImages,
    ImageElement,
    LabelDocument,
    Source,
    SqlSource,
    XlsxSource,
)
from freepine.document.serialize import DocumentError
from freepine.printing import planner
from freepine.printing.check import missing_font_problems, used_counters
from freepine.printing.form import FormState, form
from freepine.printing.planner import Choices, Job
from freepine.printing.selection import RangeError, Selection, Snapshot, selected
from freepine.printing.state import LabelState
from freepine.render.chosen import ImageFiles
from freepine.render.scene import Scene, build_scene
from freepine.text import embedding
from freepine.text.fonts import FontLibrary, default_library


class CommandError(Exception):
    """Why a command cannot do its work: a sentence for the user."""


PASSWORD_VARIABLE = "FREEPINE_DB_PASSWORD"


def password_variable(source: Source) -> str:
    """The environment variable for the password of one source: "Stock 2" has
    FREEPINE_DB_PASSWORD_STOCK_2."""
    return f"{PASSWORD_VARIABLE}_{re.sub(r'[^A-Z0-9]+', '_', source.name.upper()).strip('_')}"


def environment_password(document: LabelDocument, source: SqlSource) -> str | None:
    """The password from the environment (#245). FREEPINE_DB_PASSWORD without a name is only
    for a label with one connection: it must not go to a second server."""
    needed = [s for s in document.sources if isinstance(s, SqlSource) and needs_password(s)]
    same_name = {
        credentials.account(s) for s in needed if password_variable(s) == password_variable(source)
    }
    named = os.environ.get(password_variable(source))
    if named is not None and len(same_name) > 1:
        raise CommandError(
            f"{password_variable(source)} is for more than one source. Rename one of them."
        )
    if named is not None:
        return named
    general = os.environ.get(PASSWORD_VARIABLE)
    if general is not None and len({credentials.account(s) for s in needed}) > 1:
        raise CommandError(
            f"The label has more than one database connection. Use {password_variable(source)} "
            f"in place of {PASSWORD_VARIABLE}."
        )
    return general


def _password(document: LabelDocument, source: SqlSource) -> str | None:
    if not needs_password(source):
        return None
    given = environment_password(document, source)
    return given if given is not None else credentials.get(source)


def _named_paths(document: LabelDocument, folder: Path | None) -> list[Path]:
    """Every path where the label looks for data files and image folders."""
    found: list[Path] = []
    for source in document.sources:
        found += paths.candidates(source, folder)
    for element in document.walk():
        if isinstance(element, ImageElement) and isinstance(element.source, FolderImages):
            found += paths.folder_candidates(element.source, folder)
    return found


@dataclass
class HeadlessLabel:
    """A label file, its data and its form values. The label file is never changed."""

    path: Path
    package: DocumentPackage
    state: LabelState
    fonts: FontLibrary
    data: DataSet
    inputs: FormState = field(init=False)
    saved: LabelDocument = field(init=False)  # as in the file, without `use_data`

    def __post_init__(self) -> None:
        self.saved = self.document.model_copy(deep=True)
        self.inputs = FormState.start(form(self.document))

    @classmethod
    def open(
        cls, path: str | os.PathLike, trust_queries: bool = False, trust_network: bool = False
    ) -> HeadlessLabel:
        """`trust_queries`: the caller read the queries of this label, and they may run now.
        `trust_network`: the label can use the network folders that it names (#419).
        Nothing is stored (ADR-0028)."""
        path = Path(os.path.abspath(path))
        try:
            package = container.load(path)
        except (OSError, DocumentError) as error:
            raise CommandError(f"{path.name} cannot be opened: {error}") from error
        fonts = default_library()
        embedding.register(package, fonts)
        if trust_network:
            for named in _named_paths(package.document, document_dir(path)):
                network.allow(named, remember=False)
        state = LabelState(package.document, path, package.id_saved)
        folder, trusted = document_dir(path), TrustStore()
        data = DataSet(
            package.document,
            folder,
            trust=lambda source: trust_queries or trusted.trusts(source, folder),
            password=lambda source: _password(package.document, source),
        )
        return cls(path, package, state, fonts, data)

    @property
    def document(self) -> LabelDocument:
        return self.package.document

    # ---- what the caller chooses

    def use_data(self, file: str | os.PathLike) -> None:
        """Read the records from this CSV or Excel file, in place of the label's own
        source. It must have the columns that the label uses."""
        old = self.document.driving()
        if old is None:
            raise CommandError("The label has no data source, so it cannot use a data file.")
        path = Path(os.path.abspath(file))
        if not path.is_file():
            raise CommandError(f"The data file {path} was not found.")
        network.allow(path, remember=False)  # the caller chose it
        header = getattr(old, "has_header", True)
        common = {"id": old.id, "name": old.name, "path": str(path), "has_header": header}
        try:
            if path.suffix.lower() in excel_source.SUFFIXES:
                new: Source = XlsxSource(**common, sheet=self._sheet(old, path))
            else:
                found = csv_source.detect(path)
                new = CsvSource(**common, encoding=found.encoding, delimiter=found.delimiter)
        except (OSError, SourceUnavailable) as error:
            raise CommandError(f"{path.name}: {error}") from error
        self.document.sources[self.document.sources.index(old)] = new

    @staticmethod
    def _sheet(old: Source, path: Path) -> str:
        """The sheet with the name in the label, or the only sheet of the file."""
        names = [s.name for s in excel_source.sheets(path)]
        if isinstance(old, XlsxSource) and old.sheet in names:
            return old.sheet
        if len(names) == 1:
            return names[0]
        raise CommandError(f"{path.name} has more than one sheet: {', '.join(names)}.")

    def set_inputs(self, values: Mapping[str, str]) -> None:
        """Values for the fields of the print form, by field name."""
        fields = {f.name: f.id for f in self.inputs.form.fields}
        names = [f.name for f in self.inputs.form.fields]
        for name, text in values.items():
            if names.count(name) > 1:
                raise CommandError(f"The label asks for more than one value named {name!r}.")
            if name not in fields:
                known = f" It asks for: {', '.join(fields)}." if fields else ""
                raise CommandError(f"The label does not ask for a value named {name!r}.{known}")
            self.inputs.set(fields[name], text)

    # ---- the job

    def job(
        self,
        records: str | None = None,
        one_value: bool = False,
        copies: int = 1,
        numbers: int = 1,
        start: int = 1,
    ) -> Job:
        """The job for these records ("3-7,12"), or for all. The label's own filter
        applies, as in the Print dialog. Reads the data. `one_value`: a field that is asked
        for before each label has the same value on all of them, for a check."""
        self._check_inputs(one_value)
        data, driving = self._read()
        missing = self._missing_columns(data)
        if missing:
            raise CommandError(f"The data has no column {', '.join(map(repr, missing))}.")
        if self.document.driving() is not None and not data.records():
            raise CommandError("The data source has no records.")
        snapshot = Snapshot(
            self.document,
            data.records(),
            data.values,
            inputs=self.inputs.values(),
            lookup=data.lookups,
            driving=driving,
            images=self.images,
        )
        settings = self.document.print
        selection = Selection(
            "all" if records is None else "ranges",
            ranges=records or "",
            filter=tuple(settings.filter) if settings else (),
        )
        try:
            chosen = selected(selection, snapshot)
        except RangeError as error:
            raise CommandError(str(error)) from error
        choices = Choices(records=chosen, copies=copies, numbers=numbers, start=start)
        return planner.plan_snapshot(self.document, snapshot, choices, self.fonts, state=self.state)

    def _check_inputs(self, one_value: bool) -> None:
        names = {f.id: f.name for f in self.inputs.form.fields}
        asked = [f.name for f in self.inputs.form.label_fields]
        if asked and not one_value:  # ADR-0041
            raise CommandError(
                f"The label asks for {', '.join(asked)} before each label. "
                "The command line cannot do that."
            )
        for field_id in self.inputs.blocking("job") + self.inputs.blocking("label"):
            check = self.inputs.check(field_id)
            what = "needs a value." if check.state == "empty" else f"is not valid. {check.message}"
            raise CommandError(f"The field {names[field_id]!r} {what} Use --set to give a value.")

    def _read(self) -> tuple[DataSet, DrivingRead | None]:
        """Read every source. A source that cannot be read is an error: a stand-in value
        must not get into the output."""
        data, read = self.data, None
        data.refresh()
        wanted = self.document.driving_inputs()
        driving = self.document.driving()
        for source in self.document.sources:
            if wanted and source is driving:
                continue  # read below, with the values of the form
            self._check_source(source, data.sources[source.id])
        if wanted:
            assert driving is not None
            read = data.read_driving(self.inputs.values())
            if read.missing:
                names = {v.id: v.name for v in self.document.variables}
                missing = ", ".join(repr(names[i]) for i in read.missing)
                raise CommandError(f"The query needs a value for {missing}. Use --set.")
            if read.state is None:
                self._check_source(driving, data.sources[driving.id])
            data = data.with_driving(read)
            self._check_source(driving, data.sources[driving.id])
        self.data = data
        return data, read

    @staticmethod
    def _check_source(source: Source, state: SourceState) -> None:
        if state.network is not None:
            raise CommandError(
                f"{source.name}: the file is in the network folder {network.share(state.network)}, "
                "which is not allowed on this computer. Open the label in Freepine and allow it, "
                "or use --trust-network."
            )
        if state.untrusted:
            raise CommandError(
                f"{source.name}: the query is not approved on this computer. Open the label "
                "in Freepine and choose to always run it, or read it and use --trust-query."
            )
        if state.needs_password:
            raise CommandError(
                f"{source.name}: the password is not saved on this computer. Open the label "
                f"in Freepine and enter it, or set {password_variable(source)}."
            )
        # A lookup that runs for each record was read with stand-in values here: the
        # planner reports the records where it fails.
        per_record = isinstance(source, SqlSource) and any(p.field for p in source.parameters)
        if state.table is None and not (per_record and source.lookup is not None):
            raise CommandError(f"{source.name}: {state.problem}")

    def _missing_columns(self, data: DataSet) -> list[str]:
        """Columns that the fields use and that their source does not have."""
        missing = []
        for variable in self.document.variables:
            state = data.sources.get(variable.source or "")
            if state and state.table and variable.column not in state.table.columns:
                missing.append(variable.column or "")
        return list(dict.fromkeys(missing))

    def scenes(self, job: Job, dpi: float) -> list[tuple[int, Scene]]:
        """Each label that prints, once, without its copies: (record, scene)."""
        kind, message = self._state_problem()
        if kind in ("foreign", "newer", "error"):
            raise CommandError(message)  # the next numbers are not known
        moment = datetime.now()
        found = []
        for record, position, _copies in job.runs():
            counters = job.counter_values(position, moment)
            found.append((record, self.scene(job, record, dpi, counters)))
        return found

    def scene(self, job: Job, record: int, dpi: float, counters: Mapping[str, Value]) -> Scene:
        assert job.snapshot is not None
        values = {**job.snapshot.values(record), **counters}
        return build_scene(self.document, values, self.fonts, dpi, self.images)

    @property
    def images(self) -> ImageFiles:
        return ImageFiles(self.package.assets, document_dir(self.path))

    def _state_problem(self) -> tuple[str, str]:
        """What is wrong with the file of the counters, or two empty texts."""
        return (used_counters(self.document) and self.state.problem()) or ("", "")

    def general_warnings(self) -> list[str]:
        """Warnings that are not about a record: of the data sources and the counters."""
        found = [
            f"{source.name}: {warning}"
            for source in self.document.sources
            if source.id in self.data.sources
            for warning in self.data.sources[source.id].warnings
        ]
        message = self._state_problem()[1]
        return [*found, message] if message else found

    def warnings(self, job: Job, scenes: Sequence[tuple[int, Scene]], dpi: float) -> list[str]:
        """What the Print dialog would show before Print anyway, without the checks that
        need a printer."""
        assert job.snapshot is not None
        found = self.general_warnings()
        for _record, scene in scenes[:1]:
            found += [p.message for p in missing_font_problems(self.document, scene)]
        # Also when nothing prints: they say why. Without a profile, no scene is checked.
        scene = scenes[0][1] if scenes else Scene(0, 0, [])
        found += [p.message for p in job.problems(job.snapshot.values, scene, None, dpi)]
        return list(dict.fromkeys(found))
