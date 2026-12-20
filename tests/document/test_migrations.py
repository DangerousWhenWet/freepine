import json
import re
from pathlib import Path

import pytest

from open_label.document import (
    FORMAT_VERSION,
    NewerFormatError,
    from_json,
    load,
    serialize,
    to_json,
)
from open_label.document.serialize import MIGRATIONS, migrate

EXAMPLES = Path(__file__).parent.parent / "data" / "format"


def test_every_old_version_has_a_migration():
    assert sorted(MIGRATIONS) == list(range(1, FORMAT_VERSION))


def test_every_version_has_example_files():
    for version in range(1, FORMAT_VERSION + 1):
        assert list((EXAMPLES / f"v{version}").glob("*.olabel")), f"no examples for v{version}"


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("v*/*.olabel")), ids=lambda p: p.stem)
def test_example_files_load_and_match_the_expected_text(path):
    """Each example opens with the current code and gives the stored current-version text."""
    package = load(path)
    expected = path.with_suffix(".expected.json")
    data = json.loads(to_json(package.document))
    # A file without a document ID gets a new one when it opens (ADR-0036).
    assert re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", data.pop("document_id"))
    assert data == json.loads(expected.read_text(encoding="utf-8"))


def test_newer_version_is_refused_with_the_needed_version():
    text = json.dumps({"format": "open-label", "format_version": FORMAT_VERSION + 1})
    with pytest.raises(NewerFormatError) as caught:
        from_json(text)
    assert caught.value.version == FORMAT_VERSION + 1
    assert f"format version {FORMAT_VERSION + 1}" in str(caught.value)
    assert "newer OpenLabel" in str(caught.value)


def test_migrations_run_in_order(monkeypatch):
    def step(n):
        def run(data):
            return {**data, "format_version": n + 1, "steps": [*data.get("steps", []), n]}

        return run

    monkeypatch.setattr(serialize, "FORMAT_VERSION", 4)
    monkeypatch.setattr(serialize, "MIGRATIONS", {1: step(1), 2: step(2), 3: step(3)})
    data = migrate({"format": "open-label", "format_version": 2})
    assert data == {"format": "open-label", "format_version": 4, "steps": [2, 3]}


def test_a_migration_must_set_the_version(monkeypatch):
    monkeypatch.setattr(serialize, "FORMAT_VERSION", 2)
    monkeypatch.setattr(serialize, "MIGRATIONS", {1: lambda data: data})
    with pytest.raises(AssertionError, match="did not set the version"):
        migrate({"format": "open-label", "format_version": 1})
