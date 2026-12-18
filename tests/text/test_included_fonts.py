"""Issue #104, ADR-0024: fonts included in the label file."""

import io

import pytest
import skia

from open_label.document import container
from open_label.document.container import DocumentPackage
from open_label.document.model import (
    LabelDocument,
    LiteralRun,
    Media,
    StyleOverride,
    TextElement,
    TextStyle,
)
from open_label.text.embedding import (
    BITMAP_ONLY,
    EDITABLE,
    PREVIEW_PRINT,
    RESTRICTED,
    _checksum,
    candidates,
    font_file,
    fs_type,
    include_refusal,
    register,
    update_package,
    variation,
)
from open_label.text.fonts import FontLibrary

FREE, PRINT_ONLY, LOCKED = "OL Test Free", "OL Test Print Only", "OL Test Restricted"


@pytest.mark.parametrize(
    ("flags", "allowed"),
    [
        (0, True),  # installable
        (EDITABLE, True),
        (PREVIEW_PRINT | EDITABLE, True),  # the least restrictive bit applies
        (PREVIEW_PRINT, False),
        (RESTRICTED, False),
        (EDITABLE | BITMAP_ONLY, False),
    ],
)
def test_licence_flags_decide_inclusion(flags, allowed):
    assert (include_refusal(flags) is None) == allowed


def test_a_rebuilt_font_file_is_valid_and_complete():
    typeface = FontLibrary().face("Noto Sans").typeface
    data, media_type = font_file(typeface)
    assert media_type == "font/ttf"
    assert _checksum(data) == 0xB1B0AFBA  # the head checksum adjustment is right
    again = skia.Typeface.MakeFromData(skia.Data.MakeWithCopy(data))
    assert again.getFamilyName() == "Noto Sans"
    assert again.countGlyphs() == typeface.countGlyphs()
    assert variation(again) == []  # a static font


@pytest.fixture
def installed(tmp_path, font_maker):
    make_font = font_maker
    """A font library whose installed fonts are three test families."""
    (tmp_path / "free.ttf").write_bytes(make_font(FREE))
    (tmp_path / "free-bold.ttf").write_bytes(make_font(FREE, bold=True))
    (tmp_path / "print.ttf").write_bytes(make_font(PRINT_ONLY, PREVIEW_PRINT))
    (tmp_path / "locked.ttf").write_bytes(make_font(LOCKED, RESTRICTED))
    return FontLibrary(skia.FontMgr.New_Custom_Directory(str(tmp_path)))


def label(*families: str) -> LabelDocument:
    elements = [
        TextElement(
            id=f"t{i}",
            width=40,
            height=6,
            style=TextStyle(family=family),
            runs=[
                LiteralRun(text="Hex "),
                LiteralRun(text="bolt", style=StyleOverride(weight=700)),
            ],
        )
        for i, family in enumerate(families)
    ]
    return LabelDocument(media=Media(width=50, height=20), elements=elements, include_fonts=True)


def test_the_test_fonts_are_installed_with_their_flags(installed):
    assert fs_type(installed.face(FREE).typeface) == 0
    assert fs_type(installed.face(PRINT_ONLY).typeface) == PREVIEW_PRINT


def test_saving_includes_permitted_faces_and_lists_the_others(installed):
    document = label(FREE, PRINT_ONLY, LOCKED, "Noto Sans", "sans-serif", "No Such Font 7f3a")
    package = DocumentPackage(document)
    refused = update_package(package, installed)

    assert [(f.family, f.weight, f.italic) for f in document.fonts] == [
        (FREE, 400, False),
        (FREE, 700, False),
    ]
    assert [a.media_type for a in document.assets] == ["font/ttf", "font/ttf"]
    assert {(c.face.family, c.refusal) for c in refused} == {
        (PRINT_ONLY, "its licence permits embedding for preview and print only"),
        (LOCKED, "its licence does not permit embedding"),
    }
    assert sorted(c.name for c in candidates(document, installed)) == [
        f"{FREE}",
        f"{FREE} Bold",
        f"{PRINT_ONLY}",
        f"{LOCKED}",
    ]  # the shipped, generic and missing families are not in question


def test_an_included_font_is_used_where_it_is_not_installed(installed):
    package = DocumentPackage(label(FREE))
    update_package(package, installed)
    stored = container.to_bytes(package)

    elsewhere = FontLibrary(skia.FontMgr.New_Custom_Empty())
    assert elsewhere.substitute(FREE) == "Noto Sans"  # not installed here
    opened = container.read(io.BytesIO(stored))
    register(opened, elsewhere)
    assert elsewhere.substitute(FREE) is None
    assert elsewhere.face(FREE, 700).weight == 700
    assert not elsewhere.is_shipped(elsewhere.face(FREE))

    # Saving again on this computer keeps the same font files.
    before = sorted(a.sha256 for a in opened.document.assets)
    update_package(opened, elsewhere)
    assert sorted(a.sha256 for a in opened.document.assets) == before


def test_an_installed_family_has_priority_over_an_included_one(installed, font_maker):
    library = installed
    library.add_included(font_maker(FREE))  # a second copy, as if from a file
    assert library.included_data(library.face(FREE).typeface) is None  # the installed one


def test_turning_the_option_off_removes_the_fonts(installed):
    package = DocumentPackage(label(FREE))
    update_package(package, installed)
    package.document.include_fonts = False
    assert update_package(package, installed) == []
    assert package.document.fonts == []
    assert package.document.assets == [] and package.assets == {}


def test_a_session_saves_the_fonts_and_reports_what_it_left_out(installed, tmp_path, monkeypatch):
    from open_label import session as session_module
    from open_label.session import DocumentSession

    monkeypatch.setattr(session_module, "default_library", lambda: installed)
    session = DocumentSession(DocumentPackage(label(FREE, PRINT_ONLY)))
    session.save(tmp_path / "with-fonts.olabel")
    assert [c.face.family for c in session.left_out] == [PRINT_ONLY]
    stored = container.load(tmp_path / "with-fonts.olabel").document
    assert [f.family for f in stored.fonts] == [FREE, FREE]


async def test_the_option_in_the_label_panel(installed, tmp_path, monkeypatch):
    from nicegui.testing import user_simulation

    from open_label import app
    from open_label import properties as properties_module

    monkeypatch.setattr(properties_module, "default_library", lambda: installed)
    path = tmp_path / "label.olabel"
    container.save(
        DocumentPackage(label(FREE, PRINT_ONLY).model_copy(update={"include_fonts": False})), path
    )
    app.set_document(path)
    try:
        async with user_simulation(root=app.root) as user:
            await user.open("/")
            await user.should_not_see(marker="include-fonts-note")
            (box,) = user.find(marker="include-fonts").elements
            box.value = True
            document = app._current_session().document
            assert document.include_fonts
            (note,) = user.find(marker="include-fonts-note").elements
            assert note.text == (
                f"Saved in the file: {FREE}, {FREE} Bold. Not saved: {PRINT_ONLY}, because "
                "its licence permits embedding for preview and print only."
            )
            app._current_session().history.undo()
            assert not document.include_fonts
            await user.should_not_see(marker="include-fonts-note")
    finally:
        app.set_document(None)
