"""#419: a label must not make Windows connect to a server before the user agrees.

`//server/share` is a network path on Windows, and an ordinary absolute path elsewhere, so
these tests run on every system."""

import json
from pathlib import Path

import pytest
from nicegui.testing import user_simulation

from freepine import app
from freepine.data import network, paths
from freepine.document import container
from freepine.document.container import DocumentPackage
from freepine.document.model import (
    CsvSource,
    Expression,
    FolderImages,
    ImageElement,
    LabelDocument,
    Media,
    Variable,
    XlsxSource,
)
from freepine.headless import CommandError, HeadlessLabel
from freepine.session import DocumentSession

SERVER = r"\\evil.example\s"
FILE = "//evil.example/s/a.csv"


@pytest.fixture(autouse=True)
def looked(monkeypatch):
    """Windows rules, and the server paths that Freepine looked for. They do not exist."""
    monkeypatch.setattr(network, "WINDOWS", True)
    monkeypatch.setattr(network, "_session", set())
    found = []
    for name in ("is_file", "is_dir"):
        real = getattr(Path, name)

        def look(path, *args, real=real, **kwargs):
            if network.share(path):
                found.append(network.share(path))
                return False
            return real(path, *args, **kwargs)

        monkeypatch.setattr(Path, name, look)
    return found


@pytest.mark.parametrize(
    ("path", "share"),
    [
        (r"\\Server\Share\a\b.csv", r"\\server\share"),
        ("//server/share/a.csv", r"\\server\share"),
        (r"\\server/share\..\..\share\a.csv", r"\\server\share"),
        (r"\\?\UNC\server\share\a.csv", r"\\server\share"),
        (r"\\.\unc\server\share\a.csv", r"\\server\share"),
        (r"\??\UNC\server\share\a.csv", r"\\server\share"),
        (r"\\server@8080\share\a.csv", r"\\server@8080\share"),
        (r"\\.\pipe\name", r"\\.\pipe\name"),
        (r"\\?\GLOBALROOT\Device\Mup\server\share", r"\\?\globalroot\device\mup\server\share"),
        (r"C:\data\a.csv", None),
        (r"\\?\C:\data\a.csv", None),
        (r"data\a.csv", None),
        (r"..\a.csv", None),
        ("/home/a.csv", None),
    ],
)
def test_the_shared_folder_of_a_path(path, share):
    assert network.share(path) == share


def csv(path=FILE, absolute=None) -> CsvSource:
    return CsvSource(id="s", name="Parts", path=path, absolute_path=absolute)


def label(tmp_path, *sources, elements=()) -> Path:
    document = LabelDocument(
        media=Media(width=50, height=30),
        sources=list(sources),
        variables=[Variable(id="pn", name="pn", source="s", column="pn")] if sources else [],
        elements=list(elements),
    )
    path = tmp_path / "label.fpine"
    container.save(DocumentPackage(document), path)
    return path


@pytest.mark.parametrize(
    "source",
    [
        csv(),
        csv("a.csv", FILE),
        XlsxSource(id="s", name="Parts", path="a.xlsx", absolute_path=FILE, sheet="A"),
    ],
)
def test_opening_a_label_does_not_look_on_the_server(tmp_path, looked, source):
    session = DocumentSession.open(label(tmp_path, source))
    state = session.data.sources["s"]
    assert state.network is not None and SERVER in state.problem
    assert not state.pending
    assert [(u, network.share(p)) for u, p in session.network_paths()] == [
        ('The source "Parts"', SERVER)
    ]
    session.save(tmp_path / "copy.fpine")
    (tmp_path / "sub").mkdir()
    session.save(tmp_path / "sub" / "copy.fpine")
    assert looked == []


def test_the_answer_is_kept_for_one_shared_folder(tmp_path, looked, app_data, monkeypatch):
    session = DocumentSession.open(label(tmp_path, csv()))
    session.allow_network(Path(FILE))
    assert looked == [SERVER]
    assert session.data.sources["s"].problem == "a.csv was not found."
    assert json.loads((app_data / "network-folders.json").read_text())["folders"] == [SERVER]
    monkeypatch.setattr(network, "_session", set())
    monkeypatch.setattr(network, "_stored", {})  # a new start of Freepine
    assert network.allowed(FILE, None)
    assert not network.allowed("//evil.example/other/a.csv", None)


def test_the_shared_folder_of_the_label_needs_no_question():
    folder = "//server/labels/team"
    assert network.allowed("//server/labels/team/data/a.csv", folder)
    assert not network.allowed("//evil.example/s/a.csv", folder)


def test_a_file_that_the_user_links_needs_no_question(tmp_path):
    file = tmp_path / "a.csv"
    file.write_text("pn\n1\n")
    session = DocumentSession.open(label(tmp_path))
    session.link_csv(file)
    assert session.data.sources[session.document.sources[0].id].table is not None
    network.allow("//server/share/a.csv")
    assert network.allowed("//server/share/b.csv", tmp_path)


def test_a_file_beside_the_label_comes_first(tmp_path, looked):
    (tmp_path / "a.csv").write_text("pn\n1\n")
    session = DocumentSession.open(label(tmp_path, csv("a.csv", FILE)))
    assert session.data.values(0)["pn"].text == "1"
    assert session.network_paths() == [] and looked == []


def image(folder: str) -> ImageElement:
    name = Expression(text='"a.png"', refs={})
    source = FolderImages(folder=folder, name=name)
    return ImageElement(id="i", x=1, y=1, width=10, height=10, source=source)


def test_an_image_folder_on_a_server(tmp_path, looked):
    session = DocumentSession.open(label(tmp_path, elements=[image("//evil.example/s/photos")]))
    source = session.document.elements[0].source
    assert paths.folder_of(source, tmp_path) is None
    assert [u for u, _ in session.network_paths()] == ["An image"]
    assert looked == []
    session.allow_network(session.network_paths()[0][1])
    assert session.network_paths() == []


def test_other_systems_do_not_ask(monkeypatch):
    monkeypatch.setattr(network, "WINDOWS", False)
    assert network.allowed(FILE, None)


def test_the_command_line_needs_an_option(tmp_path, looked, app_data):
    file = label(tmp_path, csv())
    with pytest.raises(CommandError, match="use --trust-network"):
        HeadlessLabel.open(file).job()
    assert looked == []
    with pytest.raises(CommandError, match=r"a\.csv was not found"):
        HeadlessLabel.open(file, trust_network=True).job()
    assert not (app_data / "network-folders.json").exists()


async def test_the_app_asks_once(tmp_path, looked):
    app.set_document(label(tmp_path, csv(), elements=[image("//evil.example/s/photos")]))
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_see(marker="network-dialog")
            await user.should_see(SERVER)
            user.find(marker="network-not-now").click()
            await user.should_not_see(marker="network-dialog")
            assert looked == []

            user.find(marker="tab-data").click()
            user.find(marker="source-0-refresh").click()  # asks again
            await user.should_see(marker="network-dialog")
            user.find(marker="network-allow").click()
            await user.should_not_see(marker="network-dialog")
            await user.should_see("a.csv was not found.")
            assert SERVER in looked
    finally:
        app.set_document(None)
