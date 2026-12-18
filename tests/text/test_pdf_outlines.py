"""Issue #105, ADR-0024: a face whose licence does not permit a PDF subset becomes outlines."""

import io

import numpy as np
import pypdf
import pypdfium2 as pdfium
import pytest
import skia

from open_label.document.model import LabelDocument, LiteralRun, Media, TextElement, TextStyle
from open_label.render.scene import build_scene
from open_label.render.skia_output import to_pdf
from open_label.text.embedding import (
    BITMAP_ONLY,
    EDITABLE,
    NO_SUBSETTING,
    PREVIEW_PRINT,
    RESTRICTED,
    pdf_refusal,
)
from open_label.text.fonts import FontLibrary

CASES = {  # family: (fsType, embedded as a font subset)
    "OL Installable": (0, True),
    "OL Print Only": (PREVIEW_PRINT, True),
    "OL Editable": (EDITABLE, True),
    "OL Restricted": (RESTRICTED, False),
    "OL No Subsets": (PREVIEW_PRINT | NO_SUBSETTING, False),
    "OL Bitmap Only": (EDITABLE | BITMAP_ONLY, False),
}


@pytest.mark.parametrize(("family", "case"), CASES.items())
def test_licence_flags_decide_pdf_subsets(family, case):
    flags, embedded = case
    assert (pdf_refusal(flags) is None) == embedded


@pytest.fixture
def library(tmp_path, font_maker):
    for i, (family, (flags, _)) in enumerate(CASES.items()):
        (tmp_path / f"{i}.ttf").write_bytes(font_maker(family, flags))
    return FontLibrary(skia.FontMgr.New_Custom_Directory(str(tmp_path)))


def pdf_for(family: str, library: FontLibrary) -> bytes:
    text = TextElement(
        id="t", x=2, y=2, width=46, height=10, style=TextStyle(family=family, size=20),
        runs=[LiteralRun(text="Hex bolt")],
    )  # fmt: skip
    document = LabelDocument(media=Media(width=50, height=14), elements=[text])
    return to_pdf(build_scene(document, None, library, 300), library)


def fonts_in(pdf: bytes) -> list[str]:
    page = pypdf.PdfReader(io.BytesIO(pdf)).pages[0]
    fonts = page["/Resources"].get("/Font", {})
    return [str(f.get_object()["/BaseFont"]) for f in fonts.values()]


def ink(pdf: bytes) -> float:
    bitmap = pdfium.PdfDocument(pdf)[0].render(scale=2, grayscale=True)
    pixels = np.frombuffer(bytes(bitmap.buffer), np.uint8).reshape(bitmap.height, bitmap.stride)
    return float((pixels[:, : bitmap.width] < 128).mean())


@pytest.mark.parametrize(("family", "case"), CASES.items())
def test_text_is_embedded_or_outlined_and_always_printed(family, case, library):
    _, embedded = case
    assert library.face(family).family == family
    pdf = pdf_for(family, library)
    names = fonts_in(pdf)
    if embedded:
        assert len(names) == 1 and family.replace(" ", "") in names[0]
        assert "Hex bolt" in pypdf.PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    else:
        assert names == []  # no font program in the file
    assert ink(pdf) == pytest.approx(ink(pdf_for("OL Installable", library)), rel=0.05)
