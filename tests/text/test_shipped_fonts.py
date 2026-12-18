"""Issue #102, ADR-0024: Noto Sans ships with the application and is the default."""

import skia

from open_label.document.model import LabelDocument, LiteralRun, Media, TextElement, TextStyle
from open_label.document.serialize import from_json, to_json
from open_label.text.fonts import DEFAULT_FAMILY, SHIPPED_FONTS, FontLibrary


def shipped_ids(library: FontLibrary) -> set[int]:
    return {t.uniqueID() for faces in library._shipped_faces().values() for t in faces}


def test_the_shipped_files_and_their_licence_are_there():
    files = sorted(p.name for p in (SHIPPED_FONTS / "noto-sans").iterdir())
    assert files == [
        "NotoSans-Bold.ttf",
        "NotoSans-BoldItalic.ttf",
        "NotoSans-Italic.ttf",
        "NotoSans-Regular.ttf",
        "OFL.txt",
    ]
    assert "SIL OPEN FONT LICENSE Version 1.1" in (SHIPPED_FONTS / "noto-sans/OFL.txt").read_text()


def test_the_shipped_family_works_without_installed_fonts():
    library = FontLibrary(skia.FontMgr.New_Custom_Empty())
    for weight, italic in [(400, False), (700, False), (400, True), (700, True)]:
        face = library.face(DEFAULT_FAMILY, weight, italic)
        assert face.family == "Noto Sans"
        assert (face.weight, face.italic) == (weight, italic)
        assert face.has_char("A")
    assert "Noto Sans" in library.families()


def test_a_style_between_shipped_weights_takes_the_nearest():
    library = FontLibrary(skia.FontMgr.New_Custom_Empty())
    assert library.face(DEFAULT_FAMILY, 600).weight == 700
    assert library.face(DEFAULT_FAMILY, 300).weight == 400
    assert library.face(DEFAULT_FAMILY, 800, italic=True).italic


def test_the_shipped_family_has_priority_over_an_installed_one():
    library = FontLibrary()
    assert library.face("noto sans").typeface.uniqueID() in shipped_ids(library)


def test_new_text_uses_noto_sans_and_old_documents_keep_their_family():
    assert TextStyle().family == "Noto Sans"
    text = TextElement(
        id="t", width=20, height=5, style=TextStyle(family="sans-serif"),
        runs=[LiteralRun(text="Old")],
    )  # fmt: skip
    stored = to_json(LabelDocument(media=Media(width=50, height=20), elements=[text]))
    assert from_json(stored).elements[0].style.family == "sans-serif"
