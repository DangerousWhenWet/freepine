"""Images chosen by data (ADR-0043) in the editor, in jobs and in the print history."""

import json

import pytest
import skia
from nicegui.testing import user_simulation

from freepine import app, files
from freepine.__main__ import main
from freepine.data.computed import Expressions
from freepine.document import container
from freepine.document.model import (
    CsvSource,
    EmbeddedImages,
    Expression,
    FolderImages,
    ImageElement,
    LabelDocument,
    Media,
    Variable,
)
from freepine.editing import elements
from freepine.editing.commands import expression_uses, rename_field
from freepine.headless import HeadlessLabel
from freepine.printing.history import reprint
from freepine.printing.state import LabelState
from freepine.session import DocumentSession
from test_image_tools import SVG, images_in, png, session

AREA = {"margin_left": 0, "margin_top": 0, "margin_right": 0, "margin_bottom": 0}


@pytest.fixture(autouse=True)
def printer(tmp_path, monkeypatch, printing):
    monkeypatch.setenv("FREEPINE_DATA_DIR", str(tmp_path / "appdata"))
    fake = type(printing)(printers=["Office"], default="Office", profile=AREA)
    monkeypatch.setattr("freepine.printing.jobs.make_backend", lambda: fake)
    return fake


@pytest.fixture
def label(tmp_path):
    """Three records; the photo of the third is missing."""
    folder = tmp_path / "label"
    (folder / "photos").mkdir(parents=True)
    (folder / "photos" / "A.png").write_bytes(png())
    (folder / "photos" / "B.svg").write_bytes(SVG)
    (folder / "parts.csv").write_text("sku,file\nA,A.png\nB,B.svg\nC,C.png\n")
    source = FolderImages(folder="photos", name=Expression(text="file", refs={"file": "file"}))
    document = LabelDocument(
        media=Media(kind="tape", width=40, height=12),
        sources=[CsvSource(id="s", name="Parts", path="parts.csv")],
        variables=[Variable(id="file", name="file", source="s", column="file")],
        elements=[ImageElement(id="i", x=2, y=2, width=10, height=8, source=source, name="Photo")],
    )
    path = folder / "x.fpine"
    container.save(container.DocumentPackage(document), path)
    return path


def job(path, records=None):
    opened = HeadlessLabel.open(path)
    return opened, opened.job(records)


def test_missing_images_are_warnings_of_their_records(label):
    opened, planned = job(label)
    assert [[r.code for r in p.reasons] for p in planned.record_plans()] == [[], [], ["image"]]
    assert opened.warnings(planned, opened.scenes(planned, 300), 300) == [
        '"Photo" is left out in record 3. C.png: The file is not in the folder.'
    ]
    assert job(label, "1-2")[1].totals().needs_approval is False


def test_one_problem_for_several_records(label):
    (label.parent / "photos" / "B.svg").unlink()
    opened, planned = job(label)
    assert opened.warnings(planned, opened.scenes(planned, 300), 300) == [
        '"Photo" is left out in records 2 and 3. For example, B.svg: The file is not in the folder.'
    ]


def test_validate_and_print_from_the_command_line(label, printer, capsys):
    assert main(["validate", str(label)]) == 3
    assert main(["print", str(label), "--printer", "Office"]) == 3
    assert main(["print", str(label), "--printer", "Office", "--anyway"]) == 0
    capsys.readouterr()
    nodes = [s.find("i") for s in printer.jobs[0]["scenes"]]
    assert [n.image.media_type if n.image else None for n in nodes] == [
        "image/png", "image/svg+xml", None,
    ]  # fmt: skip


def test_the_history_keeps_the_hash_and_a_reprint_compares_it(label, capsys):
    assert main(["print", str(label), "--printer", "Office", "--anyway"]) == 0
    package = container.load(label)
    (done,) = LabelState(package.document, label, package.id_saved).jobs()
    entries = [e["images"]["i"] for e in done.details["labels"]]
    assert [e["name"] for e in entries] == ["A.png", "B.svg", "C.png"]
    assert entries[2]["sha256"] is None
    files_now = HeadlessLabel.open(label).images
    assert reprint(package.document, done, files_now).warning is None
    (label.parent / "photos" / "A.png").write_bytes(png(50, 20))
    (label.parent / "photos" / "B.svg").unlink()
    (label.parent / "photos" / "C.png").write_bytes(png())
    assert reprint(package.document, done, files_now).warning == (
        "These images changed or are missing: A.png, B.svg, C.png."
    )
    assert reprint(package.document, done).warning is None  # not compared


def test_a_file_that_changes_after_the_check_does_not_print(label, printer, capsys, monkeypatch):
    from freepine.printing import planner
    from freepine.render import chosen

    submit = planner.submit

    def late(*args):
        (label.parent / "photos" / "A.png").write_bytes(png(60, 20))
        chosen._FILES._data.clear()
        return submit(*args)

    def draw(queue, scenes, *_args, **_kwargs):
        for scene in scenes:
            for node in scene.walk():
                assert node.image is None or node.image.data

    monkeypatch.setattr(planner, "submit", late)
    monkeypatch.setattr(printer, "print", draw)
    arguments = ["print", str(label), "--printer", "Office", "--anyway", "--format", "json"]
    assert main(arguments) == 1
    assert "changed while it was used" in json.loads(capsys.readouterr().out)["error"]


def test_fields_of_image_names_follow_renames_and_cannot_be_removed(label):
    document = container.load(label).document
    rename_field(document, "file", "Picture").apply(document)
    (image,) = images_in(document)
    assert image.source.name.text == "picture"
    assert expression_uses(document, {"file"}) == ['the image name of "Photo"']


def test_a_wrong_image_name_blocks_the_label(label):
    document = container.load(label).document
    images_in(document)[0].source.name = Expression(text="nothing +")
    (problem,) = Expressions(document).problems()
    assert (problem.element_id, problem.place) == ("i", "image name")


def test_copy_to_another_label(label):
    document = container.load(label).document
    images_in(document)[0].source.absolute_folder = str(label.parent / "photos")
    clip = elements.copy(document, ["i"], "first")
    other = LabelDocument(media=document.media)
    command, _ = elements.paste(other, clip, None, "second")
    command.apply(other)
    (image,), (variable,) = images_in(other), other.variables
    assert image.source.name.refs == {"file": variable.id}
    assert image.source.folder == str(label.parent / "photos")


def test_save_as_moves_the_folder_path(label, tmp_path):
    opened = DocumentSession.open(label)
    (tmp_path / "other").mkdir()
    opened.save(tmp_path / "other" / "y.fpine")
    source = images_in(opened.document)[0].source
    assert source.folder == "../label/photos"
    assert source.absolute_folder == str(label.parent / "photos")


def test_a_failed_save_keeps_the_folder_path(label, tmp_path, monkeypatch):
    opened = DocumentSession.open(label)

    def refuse(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(container, "save", refuse)
    with pytest.raises(OSError, match="disk full"):
        opened.save(tmp_path / "y.fpine")
    assert images_in(opened.document)[0].source.folder == "photos"


# ---------------------------------------------------------------- the inspector


class Dialogs:
    def __init__(self):
        self.answers = []

    async def ask(self, kind, suggested):
        self.kind = kind
        return self.answers.pop(0)

    async def ask_images(self):
        return self.answers.pop(0)


@pytest.fixture
def dialogs(monkeypatch):
    fake = Dialogs()
    monkeypatch.setattr(files, "make_files", lambda: files.DocumentFiles(fake.ask, fake.ask_images))
    app.set_document(None)
    yield fake
    app.set_document(None)


def field(user, marker):
    (found,) = user.find(marker=marker).elements
    return found


async def settle(check):
    import asyncio

    for _ in range(100):
        if check():
            return
        await asyncio.sleep(0.02)
    assert check()


async def test_make_a_set_of_images(dialogs, tmp_path):
    for name in ("CE", "UKCA"):
        (tmp_path / f"{name}.png").write_bytes(png(40, 20 if name == "CE" else 30))
    dialogs.answers += [tmp_path / "CE.png", [tmp_path / "UKCA.png", tmp_path / "CE.png"]]
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="add-image").click()
        await user.should_see("CE.png")
        image = lambda: images_in(session().document)[0]  # noqa: E731
        field(user, "prop-image-kind").value = "embedded"
        await settle(lambda: image().source is not None)
        assert isinstance(image().source, EmbeddedImages) and image().asset is None
        assert (list(image().source.images), image().source.name.text) == (["CE"], "'CE'")
        await user.should_see(marker="prop-image-add")
        user.find(marker="prop-image-add").click()
        await settle(lambda: len(image().source.images) == 3)
        assert list(image().source.images) == ["CE", "UKCA", "CE 2"]
        await user.should_see(marker="prop-image-name-2")
        field(user, "prop-image-name-2").value = "ce"  # taken
        assert field(user, "prop-image-name-2").error == "Another image has this name."
        field(user, "prop-image-name-2").value = "FCC"
        assert list(image().source.images) == ["CE", "UKCA", "FCC"]
        user.find(marker="prop-image-remove-2").click()
        await settle(lambda: len(image().source.images) == 2)
        field(user, "prop-image-expression").value = "'nope'"
        await user.should_see("The label has no image named nope.")
        field(user, "prop-image-expression").value = "'ukca'"
        await user.should_not_see("The label has no image named")
        field(user, "prop-image-fit").value = "cover"
        assert image().fit == "cover"
        session().document.check()
        session().save(tmp_path / "set.fpine")
        assert len(container.load(tmp_path / "set.fpine").assets) >= 2
        field(user, "prop-image-kind").value = "fixed"
        await settle(lambda: image().source is None)
        assert image().asset is not None and image().fitting == "stretch"
        session().history.undo()
        assert isinstance(image().source, EmbeddedImages)


async def test_choose_a_folder(dialogs, label):
    app.set_document(label)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        user.find(marker="label-canvas").trigger("select", {"ids": ["i"], "scope": None})
        await user.should_see(marker="prop-image-folder")
        source = lambda: images_in(session().document)[0].source  # noqa: E731
        (label.parent / "more").mkdir()
        dialogs.answers.append(None)  # the user cancels
        user.find(marker="prop-image-change-folder").click()
        dialogs.answers.append(label.parent / "more")
        user.find(marker="prop-image-change-folder").click()
        await settle(lambda: source().folder == "more")
        assert dialogs.kind == "folder"
        await user.should_see("A.png: The file is not in the folder.")
        dialogs.answers.append(None)
        field(user, "prop-image-kind").value = "fixed"
        await settle(lambda: field(user, "prop-image-kind").value == "folder")
        assert isinstance(source(), FolderImages)


async def test_the_canvas_can_load_a_file(dialogs, label):
    app.set_document(label)
    async with user_simulation(root=app.root) as user:
        await user.open("/")
        opened = HeadlessLabel.open(label)
        planned = opened.job()
        node = opened.scenes(planned, 300)[0][1].find("i")
        url = f"/_freepine/image/{node.image.sha256}.png"
        answer = app._image_route(f"{node.image.sha256}.png", 10, 8, "contain")
        assert url and answer.status_code == 200
        drawn = skia.Image.MakeFromEncoded(answer.body)
        assert (drawn.width(), drawn.height()) == (160, 128)
        assert app._image_route(f"{node.image.sha256}.png", 10, 8, "other").status_code == 404
        assert app._image_route("0" * 64).status_code == 404
