"""Issue #65: crash recovery copies (ADR-0018)."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from nicegui.testing import user_simulation

from open_label import app, recovery
from open_label.document import to_json
from open_label.document.model import Media, TextElement
from open_label.editing.commands import InsertElement
from open_label.session import DocumentSession

EXAMPLE = Path(__file__).parent.parent / "examples" / "part-label.olabel"


class Dialogs:
    """Stands in for the native file dialog: returns the next prepared answer."""

    def __init__(self) -> None:
        self.answers: list[Path | None] = []

    async def ask(self, kind, suggested):
        return self.answers.pop(0)


async def until(condition, timeout: float = 2.0) -> None:
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise TimeoutError("condition not met")


def dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def edited_session(path=None) -> DocumentSession:
    session = (
        DocumentSession.open(path) if path else DocumentSession.new(Media(width=50, height=30))
    )
    session.history.execute(InsertElement(TextElement(id="new-text", width=10, height=5)))
    return session


def make_leftover(folder: Path, session: DocumentSession) -> None:
    """A copy as a crashed process leaves it."""
    writer = recovery.RecoveryWriter(folder)
    writer.update(session)
    info = json.loads(writer.meta.read_text())
    info["pid"] = dead_pid()
    writer.meta.write_text(json.dumps(info))


def test_data_dir_follows_the_override(app_data):
    assert recovery.data_dir() == app_data
    assert recovery.recovery_dir() == app_data / "recovery"


def test_data_dir_default_is_per_user(monkeypatch, tmp_path):
    monkeypatch.delenv(recovery.DATA_DIR_ENV)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    if sys.platform.startswith("linux"):
        assert recovery.data_dir() == tmp_path / "open-label"
    assert recovery.data_dir().name == "open-label"


def test_writer_follows_the_modified_state(tmp_path):
    writer = recovery.RecoveryWriter(tmp_path)
    session = DocumentSession.new(Media(width=50, height=30))
    writer.update(session)
    assert not writer.package.exists()  # nothing to keep

    session.history.execute(InsertElement(TextElement(width=10, height=5)))
    writer.update(session)
    assert writer.package.exists() and writer.meta.exists()
    info = json.loads(writer.meta.read_text())
    assert info["path"] is None and isinstance(info["pid"], int) and info["time"]

    session.save(tmp_path / "saved.olabel")
    writer.update(session)
    assert not writer.package.exists() and not writer.meta.exists()
    assert (tmp_path / "saved.olabel").exists()  # the user's file is the only one left


def test_drop_stops_copies_for_that_session(tmp_path):
    writer = recovery.RecoveryWriter(tmp_path)
    session = edited_session()
    writer.update(session)
    writer.drop(session)
    assert not writer.package.exists()
    writer.update(session)  # a late timer after Don't save
    assert not writer.package.exists()
    writer.update(edited_session())  # another document is kept again
    assert writer.package.exists()


def test_running_processes_are_not_leftovers(tmp_path):
    recovery.RecoveryWriter(tmp_path).update(edited_session())  # this process: still running
    assert recovery.leftovers(tmp_path) == []
    make_leftover(tmp_path, edited_session())
    assert len(recovery.leftovers(tmp_path)) == 1


def test_broken_files_are_skipped(tmp_path):
    (tmp_path / "x.json").write_text("{not json")
    (tmp_path / "y.json").write_text(json.dumps({"pid": dead_pid(), "time": "2026-12-18T07:00"}))
    assert recovery.leftovers(tmp_path) == []  # x is broken, y has no package


def test_restore_keeps_the_path_and_is_modified(tmp_path):
    original = tmp_path / "part-label.olabel"
    shutil.copy(EXAMPLE, original)
    shutil.copy(EXAMPLE.with_name("parts.csv"), tmp_path)
    session = edited_session(original)
    make_leftover(tmp_path, session)
    (leftover,) = recovery.leftovers(tmp_path)
    assert leftover.name == "part-label.olabel" and leftover.original == original

    restored = leftover.restore()
    assert to_json(restored.document) == to_json(session.document)
    assert restored.path == original
    assert restored.history.modified
    assert not restored.history.can_undo and not restored.history.can_redo
    (source,) = restored.document.sources
    assert restored.data.record_count(source.id) == 4  # the CSV resolves next to the original
    leftover.discard()
    assert recovery.leftovers(tmp_path) == []


# ---------------------------------------------------------------- in the app


@pytest.fixture
def recovering(monkeypatch):
    monkeypatch.setattr(app, "RECOVERY_DELAY", 0.05)
    monkeypatch.setattr(app, "_recovery", recovery.RecoveryWriter())
    monkeypatch.setattr(app, "_recovery_offered", False)
    dialogs = Dialogs()
    monkeypatch.setattr(app.files, "make_files", lambda: app.files.DocumentFiles(dialogs.ask))
    app.set_document(None)
    yield dialogs
    app.set_document(None)


async def test_app_writes_and_removes_the_copy(recovering, tmp_path):
    copy = app._recovery.package
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        session = app._current_session()
        session.history.execute(InsertElement(TextElement(width=10, height=5)))
        await until(copy.exists)

        recovering.answers.append(tmp_path / "label.olabel")
        user.find(marker="save").click()
        await until(lambda: not copy.exists())
        session.history.execute(InsertElement(TextElement(width=10, height=5)))
        await until(copy.exists)

        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        user.find(marker="new-create").click()
        await user.should_see("Save the changes")
        user.find(marker="unsaved-discard").click()
        await until(lambda: not copy.exists())
        app._final_recovery()  # normal exit
        assert not copy.exists()


async def test_exit_keeps_unsaved_changes(recovering):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        app._current_session().history.execute(InsertElement(TextElement(width=10, height=5)))
        app._final_recovery()  # stopped before the timer, without the dialog
        assert app._recovery.package.exists()


async def test_start_offers_leftovers(recovering, app_data, tmp_path):
    original = tmp_path / "part-label.olabel"
    shutil.copy(EXAMPLE, original)
    shutil.copy(EXAMPLE.with_name("parts.csv"), tmp_path)
    make_leftover(recovery.recovery_dir(), edited_session(original))
    make_leftover(recovery.recovery_dir(), edited_session())
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see("OpenLabel did not close normally")
        await user.should_see("part-label.olabel")
        (later,) = user.find(marker="recovery-later").elements
        assert later.props["autofocus"]
        assert len(user.find(marker="recovery-restore").elements) == 2
        names = [leftover.name for leftover in recovery.leftovers()]  # the dialog's order
        user.find(marker=f"recovery-discard-{names.index('Untitled')}").click()
        await until(lambda: len(recovery.leftovers()) == 1)
        await user.should_see("OpenLabel did not close normally")  # one row left

        user.find(marker=f"recovery-restore-{names.index('part-label.olabel')}").click()
        await user.should_not_see("OpenLabel did not close normally")
        session = app._current_session()
        assert session.path == original
        assert session.history.modified and not session.history.can_undo
        assert session.document.find("new-text") is not None
        await user.should_see("part-label.olabel \u2022")
        assert recovery.leftovers() == []  # the old copy is gone ...
        assert app._recovery.package.exists()  # ... after this process wrote its own

    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_not_see("OpenLabel did not close normally")  # offered once
