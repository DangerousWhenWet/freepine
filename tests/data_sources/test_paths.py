from pathlib import Path

from open_label.data.paths import rebase, resolve, source_paths
from open_label.document.model import CsvSource


def test_relative_path_uses_forward_slashes(tmp_path):
    path, absolute = source_paths(tmp_path / "data" / "parts.csv", tmp_path)
    assert path == "data/parts.csv"
    assert absolute == str(tmp_path / "data" / "parts.csv")


def test_file_in_a_parent_folder(tmp_path):
    path, _ = source_paths(tmp_path / "parts.csv", tmp_path / "labels")
    assert path == "../parts.csv"


def test_without_document_folder_the_path_is_absolute(tmp_path):
    path, absolute = source_paths(tmp_path / "parts.csv", None)
    assert path == absolute == str(tmp_path / "parts.csv")


def make(tmp_path: Path, document_dir: Path, file: Path) -> CsvSource:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("A\n1\n")
    path, absolute = source_paths(file, document_dir)
    return CsvSource(name="p", path=path, absolute_path=absolute)


def test_relative_path_wins_when_folder_moves(tmp_path):
    """Document and data moved together: the stale absolute path is not used."""
    old = tmp_path / "old"
    source = make(tmp_path, old, old / "parts.csv")
    new = tmp_path / "new"
    (old).rename(new)
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "parts.csv").write_text("stale\n")
    assert resolve(source, new) == new / "parts.csv"


def test_absolute_fallback_when_only_the_document_moves(tmp_path):
    source = make(tmp_path, tmp_path / "labels", tmp_path / "shared" / "parts.csv")
    moved = tmp_path / "elsewhere" / "deeper"  # ../shared/parts.csv is not there
    assert resolve(source, moved) == tmp_path / "shared" / "parts.csv"


def test_relative_path_is_normalized(tmp_path):
    source = make(tmp_path, tmp_path / "labels", tmp_path / "shared" / "parts.csv")
    source.absolute_path = None
    # The folder "gone" does not exist; "gone/.." still means the parent, on every OS.
    assert resolve(source, tmp_path / "gone") == tmp_path / "shared" / "parts.csv"


def test_not_found(tmp_path):
    source = CsvSource(name="p", path="parts.csv", absolute_path=str(tmp_path / "x.csv"))
    assert resolve(source, tmp_path) is None


def test_rebase_to_a_new_folder(tmp_path):
    source = make(tmp_path, tmp_path / "a", tmp_path / "data" / "parts.csv")
    assert source.path == "../data/parts.csv"
    rebase(source, tmp_path / "a", tmp_path)
    assert source.path == "data/parts.csv"
    assert source.absolute_path == str(tmp_path / "data" / "parts.csv")


def test_rebase_of_a_missing_file_uses_the_absolute_path(tmp_path):
    source = CsvSource(name="p", path="parts.csv", absolute_path=str(tmp_path / "d" / "p.csv"))
    rebase(source, tmp_path / "x", tmp_path)
    assert source.path == "d/p.csv"
