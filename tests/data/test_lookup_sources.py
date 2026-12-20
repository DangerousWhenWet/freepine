"""ADR-0037, #252: one driving source and lookup sources that join on a key."""

import json
import shutil
from pathlib import Path

import pytest
from nicegui.testing import user_simulation
from pydantic import ValidationError

from open_label import app, files
from open_label.data.dataset import DataSet, Value
from open_label.document import load
from open_label.document.model import (
    CsvSource,
    LabelDocument,
    Lookup,
    Media,
    Prompt,
    Variable,
    VariableRun,
)
from open_label.document.serialize import from_json, to_json
from open_label.editing.commands import AddSource, History
from open_label.printing import planner
from open_label.printing.planner import Choices
from open_label.printing.selection import Snapshot
from open_label.session import DocumentSession

EXAMPLES = Path(__file__).parent.parent.parent / "examples"
WEIGHTS = "PN,Weight\nPN-0002,7 g\n pn-0001 ,5 g\nPN-0002,9 g\nPN-0003,\n"


@pytest.fixture
def folder(tmp_path):
    for name in ("part-label.olabel", "parts.csv"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    (tmp_path / "weights.csv").write_text(WEIGHTS, encoding="utf-8")
    return tmp_path


def with_weights(folder: Path, lookup: Lookup | None) -> tuple[DocumentSession, Variable]:
    """The example label with weights.csv as a lookup source and a "Weight" field."""
    session = DocumentSession.open(folder / "part-label.olabel")
    source = session.link_csv(folder / "weights.csv")
    if lookup is not None:
        source.lookup = lookup
    weight = Variable(name="Weight", source=source.id, column="Weight", provisional="? g")
    session.document.variables.append(weight)
    session.document.elements[0].runs.append(VariableRun(variable=weight.id))
    session.refresh()
    return session, weight


def test_a_second_linked_source_is_a_lookup_without_a_key(folder):
    session = DocumentSession.open(folder / "part-label.olabel")
    session.link_csv(folder / "weights.csv")
    parts, weights = session.document.sources
    assert parts.lookup is None and weights.lookup == Lookup()
    assert session.document.driving() is parts
    assert session.document.incomplete_lookups() == [
        'Choose the key column and the key field of the lookup source "weights".'
    ]
    history = History(load(folder / "part-label.olabel").document)
    history.execute(AddSource(CsvSource(name="other", path="weights.csv")))
    assert history.document.sources[1].lookup == Lookup()


def test_records_follow_the_driving_source_and_lookups_match_by_key(folder):
    lookup = Lookup(key_column="PN", key_field="part-number", ignore_case=True)
    session, weight = with_weights(folder, lookup)
    data = session.data
    assert data.records() == 4  # the rows of parts.csv, not of weights.csv
    values = [data.values(r)[weight.id] for r in range(4)]
    assert [v.text for v in values[:3]] == ["5 g", "7 g", ""]  # trimmed, any case, first row
    assert not values[2].no_match  # PN-0003 has a row with an empty weight
    assert values[3].no_match and values[3].text == ""
    assert values[3].problem == 'weights has no row for PartNumber "PN-0042".'
    assert data.duplicate_warnings() == [
        "weights: 1 key is in more than one row of 'PN' (\"PN-0002\"). The first row is used."
    ]
    lookup.ignore_case = False
    assert data.values(0)[weight.id].no_match  # " pn-0001 " differs in case now


def test_a_lookup_without_a_key_shows_a_problem_and_blocks_printing(folder):
    session, weight = with_weights(folder, None)
    value = session.data.values(0)[weight.id]
    assert value.provisional and value.text == "? g"
    assert value.problem == "The lookup source has no key yet."
    job = planner.plan(session.document, session.data.values, 4, Choices(records=[0]))
    assert job.blocked() == (
        'Choose the key column and the key field of the lookup source "weights".'
    )


def test_no_match_is_missing_data_that_needs_print_anyway(folder):
    session, _ = with_weights(folder, Lookup(key_column="PN", key_field="part-number"))
    job = planner.plan(session.document, session.data.values, 4, Choices(records=[3]))
    assert job.blocked() is None
    (plan,) = job.record_plans()
    assert [(r.code, r.message) for r in plan.reasons] == [
        ("no-match", '"Weight" is empty: weights has no row for PartNumber "PN-0042".')
    ]
    messages = [p.message for p in job.problems(session.data.values, None, None, None)]
    assert '"Weight" is empty in record 4: the lookup found no row.' in messages


def test_a_prompted_field_can_be_the_key(folder):
    session, weight = with_weights(folder, None)
    document = session.document
    document.sources = [s for s in document.sources if s.lookup is not None]  # no driving
    document.sources[0].lookup = None
    key = Variable(name="Scan", provisional="", prompt=Prompt(input="text"))
    document.variables = [key, weight]
    document.elements[0].runs = document.elements[0].runs[-1:]
    document.sources[0].lookup = Lookup(key_column="PN", key_field=key.id)
    session.refresh()
    assert session.data.records() == 0  # no driving source: one record
    snapshot = Snapshot(
        document, 0, session.data.values, inputs={key.id: Value("PN-0002")},
        lookup=session.data.lookups,
    )  # fmt: skip
    assert snapshot.values(0)[weight.id].text == "7 g"


def test_the_model_checks_roles_keys_and_cycles():
    media = Media(width=50, height=20)
    a, b = CsvSource(name="a", path="a.csv"), CsvSource(name="b", path="b.csv")
    with pytest.raises(ValidationError, match="only one source can drive"):
        LabelDocument(media=media, sources=[a, b])
    b.lookup = Lookup(key_column="K", key_field="nope")
    with pytest.raises(ValidationError, match="unknown field 'nope'"):
        LabelDocument(media=media, sources=[a, b])
    of_b = Variable(id="of-b", name="B", source=b.id, column="K")
    b.lookup = Lookup(key_column="K", key_field="of-b")
    with pytest.raises(ValidationError, match="its own field"):
        LabelDocument(media=media, sources=[a, b], variables=[of_b])
    c = CsvSource(name="c", path="c.csv", lookup=Lookup(key_column="K", key_field="of-b"))
    of_c = Variable(id="of-c", name="C", source=c.id, column="K")
    b.lookup = Lookup(key_column="K", key_field="of-c")
    with pytest.raises(ValidationError, match="cycle"):
        LabelDocument(media=media, sources=[a, b, c], variables=[of_b, of_c])
    of_a = Variable(id="of-a", name="A", source=a.id, column="K")
    b.lookup = Lookup(key_column="K", key_field="of-a")  # a chain: a -> b -> c
    document = LabelDocument(media=media, sources=[c, b, a], variables=[of_a, of_b, of_c])
    assert [s.name for s in document.lookup_order()] == ["b", "c"]


def test_an_old_file_with_two_sources_gets_a_lookup_without_a_key(folder):
    data = json.loads(to_json(load(folder / "part-label.olabel").document))
    data["sources"].append({"type": "csv", "id": "w", "name": "weights", "path": "weights.csv"})
    document = from_json(json.dumps(data))
    assert document.sources[0].lookup is None
    assert document.sources[1].lookup == Lookup()
    data = DataSet(document, folder)
    data.refresh()
    assert data.records() == 4


async def test_opening_a_label_with_a_lookup_without_a_key_lists_the_problem(folder, monkeypatch):
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(None))
    session, _ = with_weights(folder, None)
    session.save()
    app.set_document(folder / "part-label.olabel")
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see("Choose the key column and the key field")
    finally:
        app.set_document(None)


def test_removing_the_key_field_leaves_the_lookup_without_a_key(folder):
    from open_label.editing.commands import RemoveVariables

    session, _ = with_weights(folder, Lookup(key_column="PN", key_field="part-number"))
    parts = session.document.sources[0]
    fields = [v.id for v in session.document.variables if v.source == parts.id]
    session.history.execute(RemoveVariables(fields, parts.id, "Remove source"))
    weights = session.document.sources[0]
    assert session.document.driving() is None and weights.lookup.key_field is None
    session.history.undo()
    assert session.document.sources[1].lookup.key_field == "part-number"


def test_a_lookup_keyed_by_a_lookup_without_a_key_is_not_a_cycle():
    from open_label.editing.commands import History, MakeDriving

    media = Media(width=50, height=20)
    a = CsvSource(name="a", path="a.csv")
    b = CsvSource(name="b", path="b.csv", lookup=Lookup(key_column="K", key_field="of-a"))
    c = CsvSource(name="c", path="c.csv", lookup=Lookup(key_column="K", key_field="of-b"))
    fields = [
        Variable(id="of-a", name="A", source=a.id, column="K"),
        Variable(id="of-b", name="B", source=b.id, column="K"),
    ]
    document = LabelDocument(media=media, sources=[a, b, c], variables=fields)
    History(document).execute(MakeDriving(c.id))  # a is now a lookup without a key
    document.check()
    assert [s.name for s in document.lookup_order()] == ["b"]  # keyed by a field of a
