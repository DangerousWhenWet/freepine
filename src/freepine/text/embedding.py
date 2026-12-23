"""Fonts included in a label file (ADR-0024, issue #104).

A font declares what its licence permits in the `fsType` field of its OS/2 table. A
face is included only when it permits installable or editable embedding. The file of a
face is rebuilt from the typeface's tables, so a face from a font collection becomes a
single font.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING

import skia

from freepine.document.model import (
    Axis,
    ImageElement,
    IncludedFont,
    LabelDocument,
    StyleOverride,
    TextElement,
)
from freepine.text.fonts import GENERIC_FAMILIES, Face, FontLibrary

if TYPE_CHECKING:
    from freepine.document.container import DocumentPackage

RESTRICTED = 0x0002  # no embedding
PREVIEW_PRINT = 0x0004  # embedding for preview and print only
EDITABLE = 0x0008  # embedding for editing
NO_SUBSETTING = 0x0100
BITMAP_ONLY = 0x0200


def fs_type(typeface: skia.Typeface) -> int:
    """The fsType flags of a typeface. A font without an OS/2 table has none (0)."""
    os2 = typeface.getTableData(_tag("OS/2")) if _tag("OS/2") in typeface.getTableTags() else b""
    return struct.unpack(">H", os2[8:10])[0] if len(os2) >= 10 else 0


def include_refusal(flags: int) -> str | None:
    """Why a face with these fsType flags cannot be included in a label file, or None.
    When several usage bits are set, the least restrictive one applies."""
    if flags & BITMAP_ONLY:
        return "its licence permits embedding bitmaps only"
    usage = flags & 0x000F
    if usage == 0 or usage & EDITABLE:
        return None
    if usage & PREVIEW_PRINT:
        return "its licence permits embedding for preview and print only"
    return "its licence does not permit embedding"


def pdf_refusal(flags: int) -> str | None:
    """Why a face with these fsType flags cannot be embedded as a subset in a PDF, or
    None. Such text is drawn as outlines (ADR-0024)."""
    if flags & BITMAP_ONLY:
        return "its licence permits embedding bitmaps only"
    if flags & NO_SUBSETTING:
        return "its licence does not permit subsets"
    usage = flags & 0x000F
    if usage == 0 or usage & (EDITABLE | PREVIEW_PRINT):
        return None
    return "its licence does not permit embedding"


def _tag(name: str) -> int:
    return int.from_bytes(name.encode("latin-1"), "big")


def _checksum(data: bytes) -> int:
    padded = data + b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(padded) // 4}L", padded)) & 0xFFFFFFFF


def build_font(tables: dict[bytes, bytes]) -> bytes:
    """A font file (sfnt) from its tables, with correct checksums."""
    tables = dict(tables)
    if b"head" in tables:  # checkSumAdjustment is computed at the end
        head = bytearray(tables[b"head"])
        head[8:12] = b"\0\0\0\0"
        tables[b"head"] = bytes(head)
    cff = b"CFF " in tables or b"CFF2" in tables
    count = len(tables)
    power = 1 << (count.bit_length() - 1)
    header = struct.pack(
        ">4sHHHH",
        b"OTTO" if cff else b"\x00\x01\x00\x00",
        count,
        power * 16,
        power.bit_length() - 1,
        count * 16 - power * 16,
    )
    offset = len(header) + 16 * count
    records, body, head_at = b"", b"", None
    for tag in sorted(tables):
        data = tables[tag]
        if tag == b"head":
            head_at = offset + len(body)
        records += struct.pack(">4sLLL", tag, _checksum(data), offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    font = bytearray(header + records + body)
    if head_at is not None:
        adjustment = (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF
        font[head_at + 8 : head_at + 12] = struct.pack(">L", adjustment)
    return bytes(font)


def font_tables(typeface: skia.Typeface) -> dict[bytes, bytes]:
    return {t.to_bytes(4, "big"): typeface.getTableData(t) for t in typeface.getTableTags()}


def font_file(typeface: skia.Typeface) -> tuple[bytes, str]:
    """The typeface as a single font file, and its media type."""
    data = build_font(font_tables(typeface))
    return data, font_media_type(data)


def font_media_type(data: bytes) -> str:
    """font/otf for CFF outlines, font/ttf otherwise."""
    return "font/otf" if data[:4] == b"OTTO" else "font/ttf"


def variation(typeface: skia.Typeface) -> list[tuple[str, float]]:
    """The design position of a variable font instance: (axis tag, value) pairs."""
    position = typeface.getVariationDesignPosition() or []
    return [(c.axis.to_bytes(4, "big").decode("latin-1"), float(c.value)) for c in position]


def instance(typeface: skia.Typeface, axes: list[tuple[str, float]]) -> skia.Typeface:
    """The typeface at a design position. Without axes, the typeface itself."""
    if not axes:
        return typeface
    coordinates = skia.FontArguments.VariationPosition.Coordinates(
        [skia.FontArguments.VariationPosition.Coordinate(_tag(a), v) for a, v in axes]
    )
    arguments = skia.FontArguments()
    arguments.setVariationDesignPosition(skia.FontArguments.VariationPosition(coordinates))
    return typeface.makeClone(arguments) or typeface


# ---------------------------------------------------------------- the faces of a label


def used_styles(document: LabelDocument) -> list[tuple[str, int, bool]]:
    """(family, weight, italic) of every style that the label's text uses, in order."""
    found: dict[tuple[str, int, bool], None] = {}
    for element in document.walk():
        if not isinstance(element, TextElement):
            continue
        base = element.style
        overrides = [run.style or StyleOverride() for run in element.runs] or [StyleOverride()]
        for o in overrides:
            family = o.family if o.family is not None else base.family
            weight = o.weight if o.weight is not None else base.weight
            italic = o.italic if o.italic is not None else base.italic
            found[(family, weight, italic)] = None
    return list(found)


@dataclass(frozen=True)
class Candidate:
    """A face that the label uses, and why it is not included (None: it is)."""

    family: str
    face: Face
    refusal: str | None

    @property
    def name(self) -> str:
        style = self.face.typeface.fontStyle()
        weight = {400: "", 700: " Bold"}.get(style.weight(), f" {style.weight()}")
        return f"{self.face.family}{weight}{' Italic' if self.face.italic else ''}"


def candidates(document: LabelDocument, fonts: FontLibrary) -> list[Candidate]:
    """The faces that "Include fonts in this file" concerns: the faces of the families
    that the label names. Shipped faces, generic families and missing families are left
    out: they are not in question."""
    seen: dict[int, Candidate] = {}
    for family, weight, italic in used_styles(document):
        if family.casefold() in GENERIC_FAMILIES or fonts.substitute(family) is not None:
            continue
        face = fonts.face(family, weight, italic)
        if fonts.is_shipped(face) or face.typeface.uniqueID() in seen:
            continue
        refusal = include_refusal(fs_type(face.typeface))
        seen[face.typeface.uniqueID()] = Candidate(family, face, refusal)
    return list(seen.values())


def update_package(package: DocumentPackage, fonts: FontLibrary) -> list[Candidate]:
    """Make the package's included fonts match the document's choice. Return the faces
    that were left out because of their licence."""
    document = package.document
    old = {f.asset for f in document.fonts}
    included: list[IncludedFont] = []
    refused: list[Candidate] = []
    if document.include_fonts:
        for candidate in candidates(document, fonts):
            if candidate.refusal is not None:
                refused.append(candidate)
                continue
            typeface = candidate.face.typeface
            data, media_type = fonts.included_data(typeface) or font_file(typeface)
            asset = package.add_asset(data, media_type, f"{candidate.name}.{media_type[5:]}")
            included.append(
                IncludedFont(
                    family=candidate.face.family,
                    weight=candidate.face.weight,
                    italic=candidate.face.italic,
                    asset=asset.sha256,
                    variation=[Axis(tag=a, value=v) for a, v in variation(typeface)],
                )
            )
    document.fonts = included
    kept = {f.asset for f in included}
    for digest in old - kept:
        if not _used_elsewhere(document, digest):
            document.assets = [a for a in document.assets if a.sha256 != digest]
            package.assets.pop(digest, None)
    return refused


def _used_elsewhere(document: LabelDocument, digest: str) -> bool:
    return any(isinstance(e, ImageElement) and digest in e.assets() for e in document.walk())


def register(package: DocumentPackage, fonts: FontLibrary) -> None:
    """Make the fonts included in a package available to the library."""
    for font in package.document.fonts:
        data = package.assets.get(font.asset)
        if data is not None:
            fonts.add_included(data, [(a.tag, a.value) for a in font.variation], font.family)
