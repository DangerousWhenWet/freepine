"""Issue #45: New, Open, Save and Save As, and the question about unsaved changes."""

import asyncio
import shutil
from pathlib import Path

import pytest
from nicegui.testing import user_simulation

from open_label import app, files
from open_label.document import container, load
from open_label.document.model import TextElement
from open_label.editing.commands import InsertElement

EXAMPLE = Path(__file__).parent.parent / "examples"


class Dialogs:
    """Stands in for the native file dialog: returns the next prepared answer."""

    def __init__(self) -> None:
        self.answers: list[Path | None] = []
        self.asked: list[tuple[str, str]] = []

    async def ask(self, kind, suggested):
        self.asked.append((kind, suggested))
        return self.answers.pop(0)


@pytest.fixture
def dialogs(monkeypatch):
    fake = Dialogs()
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(fake.ask))
    app.set_document(None)
    yield fake
    app.set_document(None)


async def until(condition, timeout: float = 2.0) -> None:
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise TimeoutError("condition not met")


def session():
    return app._current_session()


def edit() -> None:
    session().history.execute(InsertElement(TextElement(width=10, height=5)))


async def test_save_untitled_asks_for_a_path_and_adds_the_extension(dialogs, tmp_path):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_see("Untitled")
        edit()
        await user.should_see("Untitled •")
        dialogs.answers = [tmp_path / "bin label"]
        user.find(marker="save").click()
        await user.should_see("bin label.olabel")
        await user.should_not_see("•")
        assert dialogs.asked == [("save", "Untitled.olabel")]
        assert len(load(tmp_path / "bin label.olabel").document.elements) == 1


async def test_save_again_does_not_ask(dialogs, tmp_path):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        dialogs.answers = [tmp_path / "a.olabel"]
        user.find(marker="save").click()
        await user.should_see("a.olabel")
        edit()
        user.find(marker="save").click()
        await user.should_not_see("•")
        assert len(dialogs.asked) == 1
        assert len(load(tmp_path / "a.olabel").document.elements) == 1


async def test_save_as_writes_a_new_file(dialogs, tmp_path):
    shutil.copy(EXAMPLE / "part-label.olabel", tmp_path / "part-label.olabel")
    shutil.copy(EXAMPLE / "parts.csv", tmp_path / "parts.csv")
    app.set_document(tmp_path / "part-label.olabel")
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        (tmp_path / "copies").mkdir()
        dialogs.answers = [tmp_path / "copies" / "copy.olabel"]
        user.find(marker="save-as").click()
        await user.should_see("copy.olabel")
        assert dialogs.asked == [("save", "part-label.olabel")]
        copy = load(tmp_path / "copies" / "copy.olabel").document
        assert copy.sources[0].path == "../parts.csv"  # the data link follows the document


async def test_open_replaces_the_document(dialogs):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        await user.should_not_see(marker="record-selector")
        dialogs.answers = [EXAMPLE / "part-label.olabel"]
        user.find(marker="open").click()
        await user.should_see("part-label.olabel")
        await user.should_see("1 / 4")
        (canvas,) = user.find(marker="label-canvas").elements
        assert canvas.scene["w"] == 50


async def test_cancelled_open_keeps_the_document(dialogs):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        dialogs.answers = [None]
        user.find(marker="open").click()
        await until(lambda: dialogs.asked)
        await user.should_see("Untitled")
        assert dialogs.asked == [("open", "")]


async def test_unsaved_changes_cancel_and_discard(dialogs):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        edit()
        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        user.find(marker="new-create").click()
        await user.should_see("Save the changes to Untitled?")
        (cancel,) = user.find(marker="unsaved-cancel").elements
        assert cancel.props["autofocus"]
        user.find(marker="unsaved-cancel").click()
        await user.should_not_see("Save the changes")
        await user.should_see("Untitled •")
        assert len(session().document.elements) == 1

        user.find(marker="new").click()
        await user.should_see(marker="new-dialog")
        user.find(marker="new-create").click()
        await user.should_see("Save the changes to Untitled?")
        user.find(marker="unsaved-discard").click()
        await user.should_not_see("Save the changes")
        await user.should_not_see("•")
        assert session().document.elements == []


async def test_unsaved_changes_save_first(dialogs, tmp_path):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        edit()
        dialogs.answers = [tmp_path / "kept.olabel", EXAMPLE / "part-label.olabel"]
        user.find(marker="open").click()
        await user.should_see("Save the changes to Untitled?")
        user.find(marker="unsaved-save").click()
        await user.should_see("part-label.olabel")
        assert len(load(tmp_path / "kept.olabel").document.elements) == 1


async def test_undo_and_redo_buttons(dialogs):
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        (undo,) = user.find(marker="undo").elements
        assert not undo.enabled
        edit()
        assert undo.enabled
        user.find(marker="undo").click()
        await user.should_see("Untitled")
        assert session().document.elements == []
        (redo,) = user.find(marker="redo").elements
        assert redo.enabled
        user.find(marker="redo").click()
        assert len(session().document.elements) == 1


async def test_browser_mode_saves_by_download(monkeypatch):
    app.set_document(None)
    monkeypatch.setattr(files, "make_files", files.BrowserFiles)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        edit()
        user.find(marker="save").click()
        response = await user.download.next()
        package = container.from_bytes(response.content)
        assert len(package.document.elements) == 1
        await user.should_not_see("•")


class FakeWindow:
    def __init__(self):
        self.calls = []

    def set_title(self, title):
        self.calls.append(("title", title))

    def destroy(self):
        self.calls.append(("destroy",))

    def signal_server_shutdown(self):  # NiceGUI calls it when the test app stops
        pass


async def test_close_request_asks_and_closes(dialogs, monkeypatch):
    from nicegui import app as nicegui_app

    window = FakeWindow()
    monkeypatch.setattr(nicegui_app.native, "main_window", window)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        edit()
        window.calls.clear()
        user.find(marker="label-canvas").trigger("close-requested")
        await user.should_see("Save the changes to Untitled?")
        user.find(marker="unsaved-cancel").click()
        await user.should_not_see("Save the changes")
        assert ("destroy",) not in window.calls

        user.find(marker="label-canvas").trigger("close-requested")
        await user.should_see("Save the changes to Untitled?")
        user.find(marker="unsaved-discard").click()
        await until(lambda: ("destroy",) in window.calls)
        # the title without the unsaved mark comes first, so the guard lets the close through
        assert window.calls[-2:] == [("title", "Untitled - OpenLabel"), ("destroy",)]
