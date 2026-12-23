"""#390: a narrow font that the font manager calls a style of its family, as Windows does
with Arial Narrow."""

import io
import sys

import pytest
import skia

from freepine.document import container
from freepine.document.container import DocumentPackage
from freepine.document.model import LabelDocument, LiteralRun, Media, TextElement, TextStyle
from freepine.text.embedding import register, update_package
from freepine.text.fonts import FontLibrary, _width_name

BASE = "OL Test Wide"
NARROW = f"{BASE} Narrow"
STYLES = [(narrow, bold) for narrow in (False, True) for bold in (False, True)]


class NamedStyles:
    """A style set with style names. Skia leaves them empty for fonts from a folder."""

    def __init__(self, styles):
        self.styles = styles
        self.count, self.createTypeface = styles.count, styles.createTypeface

    def getStyle(self, index):
        style, _ = self.styles.getStyle(index)
        names = ["Narrow"] * (style.width() == 3) + ["Bold"] * (style.weight() == 700)
        return style, " ".join(names) or "Regular"


class NamingManager:
    """The font manager of a folder, with the style names that Windows gives."""

    def __init__(self, folder):
        self.manager = skia.FontMgr.New_Custom_Directory(str(folder))

    def __getattr__(self, name):
        return getattr(self.manager, name)

    def matchFamily(self, family):
        return NamedStyles(self.manager.matchFamily(family))


def library(folder, make_font, styles=STYLES) -> FontLibrary:
    for number, (narrow, bold) in enumerate(styles):
        data = make_font(BASE, bold=bold, narrow=narrow)
        (folder / f"{number}.ttf").write_bytes(data)
    return FontLibrary(NamingManager(folder))


@pytest.fixture
def fonts(tmp_path, font_maker):
    return library(tmp_path, font_maker)


def style(face):
    found = face.typeface.fontStyle()
    return found.width(), found.weight()


@pytest.mark.parametrize(
    ("name", "width"),
    [
        ("Narrow", "Narrow"),
        ("Narrow Bold Italic", "Narrow"),
        ("SemiCondensed ExtraLight Italic", "SemiCondensed"),
        ("Semi Condensed Extra Bold", "Semi Condensed"),
        ("Bold Oblique", ""),
        ("Regular", ""),
    ],
)
def test_the_width_in_a_style_name(name, width):
    assert _width_name(name) == width


def test_the_manager_reports_one_family(fonts):
    manager = fonts._manager
    assert [manager.getFamilyName(i) for i in range(manager.countFamilies())] == [BASE]


@pytest.mark.parametrize("weight", [400, 700])
def test_a_narrow_family_uses_the_narrow_faces(fonts, weight):
    assert style(fonts.face(NARROW, weight)) == (3, weight)
    assert style(fonts.face(BASE, weight)) == (5, weight)
    assert fonts.face(NARROW, weight).family == NARROW
    assert fonts.substitute(NARROW) is None
    assert fonts.substitute(BASE) is None


def test_the_family_list_has_the_narrow_family(fonts):
    names = fonts.families()
    assert BASE in names and NARROW in names


def test_a_missing_family_still_gives_the_warning(fonts):
    assert fonts.substitute("No Such Font Narrow") == "Noto Sans"
    assert fonts.substitute(f"{BASE} Expanded") == "Noto Sans"


def test_included_narrow_faces_work_on_another_computer(fonts):
    elements = [
        TextElement(
            id=f"t{weight}-{len(family)}",
            width=40,
            height=6,
            style=TextStyle(family=family, weight=weight),
            runs=[LiteralRun(text="Hex bolt")],
        )
        for family in (BASE, NARROW)
        for weight in (400, 700)
    ]
    document = LabelDocument(
        media=Media(width=50, height=20), elements=elements, include_fonts=True
    )
    package = DocumentPackage(document)
    assert update_package(package, fonts) == []
    assert [(f.family, f.weight) for f in document.fonts] == [
        (BASE, 400),
        (BASE, 700),
        (NARROW, 400),
        (NARROW, 700),
    ]
    opened = container.read(io.BytesIO(container.to_bytes(package)))
    elsewhere = FontLibrary(skia.FontMgr.New_Custom_Empty())
    register(opened, elsewhere)
    for weight in (400, 700):
        assert style(elsewhere.face(NARROW, weight)) == (3, weight)
        assert style(elsewhere.face(BASE, weight)) == (5, weight)
    assert elsewhere.substitute(NARROW) is None
    before = sorted(a.sha256 for a in opened.document.assets)
    update_package(opened, elsewhere)  # saving again keeps the names and the files
    assert [f.family for f in opened.document.fonts] == [BASE, BASE, NARROW, NARROW]
    assert sorted(a.sha256 for a in opened.document.assets) == before


@pytest.mark.skipif(sys.platform != "win32", reason="Bahnschrift is part of Windows")
def test_a_width_of_an_installed_windows_family():
    fonts = FontLibrary()
    if "Bahnschrift" not in fonts.families():
        pytest.skip("Bahnschrift is not installed")
    assert fonts.substitute("Bahnschrift Condensed") is None
    assert fonts.face("Bahnschrift Condensed").typeface.fontStyle().width() < 5
    assert fonts.face("Bahnschrift").typeface.fontStyle().width() == 5
    assert "Bahnschrift Condensed" in fonts.families()
