"""Fonts: Skia finds and loads them; HarfBuzz shapes with the same typeface (ADR-0011).

HarfBuzz reads the font tables from the Skia typeface, so shaping, outlines and PDF output
always use the same font data.
"""

from __future__ import annotations

import re
import sys
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import skia
import uharfbuzz as hb

OUTLINE_EM = 1000  # glyph outlines are given for a 1000-unit em

SHIPPED_FONTS = Path(__file__).resolve().parent.parent / "fonts"
DEFAULT_FAMILY = "Noto Sans"  # shipped with the application (ADR-0024)
# Generic names stand for a font chosen by the system; they are never missing.
GENERIC_FAMILIES = frozenset(
    {"sans-serif", "serif", "monospace", "cursive", "fantasy", "system-ui"}
)


NORMAL_WIDTH = skia.FontStyle().width()
# The words for weight and slant in a style name. The rest names the width: "Narrow Bold".
_WEIGHT_OR_SLANT = re.compile(
    r"\b(?:(?:semi|demi|extra|ultra)[ -]?)?(?:thin|light|bold|black|heavy)\b"
    r"|\b(?:regular|normal|roman|book|medium|demi|italic|oblique|upright)\b",
    re.IGNORECASE,
)


@dataclass(eq=False)
class Face:
    """One loaded font face. `key` is unique within the process."""

    key: str
    typeface: skia.Typeface
    hb_font: hb.Font
    upem: int
    ascender: float  # in em, positive up
    descender: float  # in em, positive down
    line_gap: float  # in em
    _outlines: dict[int, str] = field(default_factory=dict, repr=False)
    _tables: dict[str, bytes] = field(default_factory=dict, repr=False)
    # The family with its width, for example "Arial Narrow", when the font manager calls
    # it a style of "Arial" (#390).
    width_family: str | None = None

    @property
    def family(self) -> str:
        return self.width_family or self.typeface.getFamilyName()

    @property
    def weight(self) -> int:
        return self.typeface.fontStyle().weight()

    @property
    def italic(self) -> bool:
        return self.typeface.fontStyle().slant() != skia.FontStyle.kUpright_Slant

    def has_char(self, char: str) -> bool:
        return self.typeface.unicharToGlyph(ord(char)) != 0

    def outline(self, gid: int) -> str:
        """SVG path data of a glyph for a 1000-unit em, y down, origin on the baseline."""
        path = self._outlines.get(gid)
        if path is None:
            path = self._outlines[gid] = _svg_path(self._outline_font().getPath(gid))
        return path

    def _outline_font(self) -> skia.Font:
        font = skia.Font(self.typeface, OUTLINE_EM)
        font.setHinting(skia.FontHinting.kNone)
        font.setLinearMetrics(True)
        return font


def _fmt(value: float) -> str:
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def _svg_path(path: skia.Path | None) -> str:
    if path is None:
        return ""
    out: list[str] = []
    for verb, points in path:
        if verb == skia.Path.kMove_Verb:
            out.append(f"M{_fmt(points[0].x())} {_fmt(points[0].y())}")
        elif verb == skia.Path.kLine_Verb:
            out.append(f"L{_fmt(points[1].x())} {_fmt(points[1].y())}")
        elif verb == skia.Path.kQuad_Verb:
            p1, p2 = points[1], points[2]
            out.append(f"Q{_fmt(p1.x())} {_fmt(p1.y())} {_fmt(p2.x())} {_fmt(p2.y())}")
        elif verb == skia.Path.kCubic_Verb:
            p1, p2, p3 = points[1], points[2], points[3]
            out.append(
                f"C{_fmt(p1.x())} {_fmt(p1.y())} {_fmt(p2.x())} {_fmt(p2.y())} "
                f"{_fmt(p3.x())} {_fmt(p3.y())}"
            )
        elif verb == skia.Path.kConic_Verb:  # not in TrueType or CFF; approximate
            p1, p2 = points[1], points[2]
            out.append(f"Q{_fmt(p1.x())} {_fmt(p1.y())} {_fmt(p2.x())} {_fmt(p2.y())}")
        elif verb == skia.Path.kClose_Verb:
            out.append("Z")
    return "".join(out)


def _tag(tag: str | bytes | int) -> int:
    if isinstance(tag, int):
        return tag
    raw = tag.encode("latin-1") if isinstance(tag, str) else tag
    return int.from_bytes(raw.ljust(4, b" ")[:4], "big")


def _style(weight: int, italic: bool) -> skia.FontStyle:
    slant = skia.FontStyle.kItalic_Slant if italic else skia.FontStyle.kUpright_Slant
    return skia.FontStyle(weight, NORMAL_WIDTH, slant)


def _width_name(style_name: str) -> str:
    """ "Narrow" for the style name "Narrow Bold". Empty when it names no width."""
    return " ".join(_WEIGHT_OR_SLANT.sub(" ", style_name).split())


def _closest(faces: list[skia.Typeface] | None, weight: int, italic: bool) -> skia.Typeface | None:
    """The face closest to the style: nearest to the normal width first, then the same
    slant, then the nearest weight."""
    if not faces:
        return None

    def distance(typeface: skia.Typeface) -> tuple[int, bool, int]:
        style = typeface.fontStyle()
        slanted = style.slant() != skia.FontStyle.kUpright_Slant
        return (abs(style.width() - NORMAL_WIDTH), slanted != italic, abs(style.weight() - weight))

    return min(faces, key=distance)


class FontLibrary:
    """Finds faces by family and style, and fallback faces for characters. Thread-safe."""

    def __init__(self, manager: skia.FontMgr | None = None) -> None:
        self._manager = manager or skia.FontMgr()
        self._faces: dict[int, Face] = {}  # by Skia typeface unique ID
        self._matches: dict[tuple[str, int, bool], Face] = {}
        self._fallbacks: dict[tuple[str, str], Face | None] = {}
        self._by_key: dict[str, Face] = {}
        self._lock = threading.RLock()
        self._shipped: dict[str, list[skia.Typeface]] | None = None
        # Faces included in label files (ADR-0024), by family; their file and media type
        self._included: dict[str, list[skia.Typeface]] = {}
        self._included_data: dict[int, tuple[bytes, str]] = {}
        # Fontconfig lists the width variants as families of their own. To look for them
        # there again takes seconds with many fonts (#390).
        self._list_widths = manager is not None or sys.platform != "linux"
        self._width_families: set[str] | None = None

    def _shipped_faces(self) -> dict[str, list[skia.Typeface]]:
        """The shipped typefaces by family name, case folded (ADR-0024)."""
        if self._shipped is None:
            shipped: dict[str, list[skia.Typeface]] = {}
            for path in sorted(SHIPPED_FONTS.glob("*/*.ttf")):
                typeface = skia.Typeface.MakeFromFile(str(path))
                if typeface is not None:
                    shipped.setdefault(typeface.getFamilyName().casefold(), []).append(typeface)
            self._shipped = shipped
        return self._shipped

    def _shipped_match(self, family: str, weight: int, italic: bool) -> skia.Typeface | None:
        return _closest(self._shipped_faces().get(family.casefold()), weight, italic)

    def is_shipped(self, face: Face) -> bool:
        ids = {t.uniqueID() for faces in self._shipped_faces().values() for t in faces}
        return face.typeface.uniqueID() in ids

    def add_included(
        self,
        data: bytes,
        axes: list[tuple[str, float]] | None = None,
        family: str | None = None,
    ) -> None:
        """Make a face from a label file available. It is used for its family only when
        no installed face of that family is found. `family` is the name in the label file:
        systems do not agree on the family of a narrow font (#390)."""
        from freepine.text.embedding import font_media_type, instance

        typeface = skia.Typeface.MakeFromData(skia.Data.MakeWithCopy(data))
        if typeface is None:
            return
        typeface = instance(typeface, axes or [])
        with self._lock:
            family = family or typeface.getFamilyName()
            known = self._included.setdefault(family.casefold(), [])
            if any(t.fontStyle() == typeface.fontStyle() for t in known):
                return  # the same face from another file
            known.append(typeface)
            self._load(typeface, family)
            self._included_data[typeface.uniqueID()] = (data, font_media_type(data))
            self._matches.clear()  # a family that was missing may now be found

    def included_data(self, typeface: skia.Typeface) -> tuple[bytes, str] | None:
        """The file of an included face, as it was stored."""
        return self._included_data.get(typeface.uniqueID())

    def _width_styles(self, family: str) -> list[tuple[str, skia.Typeface]]:
        """The installed faces of a family that are not of normal width, each with the
        name of its width."""
        styles = self._manager.matchFamily(family)
        found = []
        for index in range(styles.count() if styles is not None else 0):
            style, style_name = styles.getStyle(index)
            name = _width_name(style_name) if style.width() != NORMAL_WIDTH else ""
            typeface = styles.createTypeface(index) if name else None
            # Fontconfig can answer with a similar family.
            if typeface and typeface.getFamilyName().casefold() == family.casefold():
                found.append((name, typeface))
        return found

    def _width_match(self, family: str, weight: int, italic: bool) -> Face | None:
        """The face for a family plus a width, for example "Arial Narrow", when the font
        manager has it as a style of "Arial" (#390)."""
        words = family.split()
        for count in range(len(words) - 1, 0, -1):
            wanted = " ".join(words[count:]).casefold()
            styles = self._width_styles(" ".join(words[:count]))
            matches = {t.uniqueID(): (n, t) for n, t in styles if n.casefold() == wanted}
            typeface = _closest([t for _, t in matches.values()], weight, italic)
            if typeface is not None:
                name = matches[typeface.uniqueID()][0]
                return self._load(typeface, f"{typeface.getFamilyName()} {name}")
        return None

    def face(self, family: str, weight: int = 400, italic: bool = False) -> Face:
        """The best face for a family and style. A shipped family has priority over an
        installed one. An unknown family gives the default face."""
        cache_key = (family, weight, italic)
        with self._lock:
            found = self._matches.get(cache_key)
            if found is None:
                style = _style(weight, italic)
                typeface = self._shipped_match(family, weight, italic)
                if typeface is None:
                    typeface = self._manager.matchFamilyStyle(family, style)
                    if typeface is None or typeface.getFamilyName().casefold() != family.casefold():
                        found = self._width_match(family, weight, italic)
                        if found is not None:
                            self._matches[cache_key] = found
                            return found
                if typeface is None:  # included in an open label file
                    typeface = _closest(self._included.get(family.casefold()), weight, italic)
                if typeface is None:  # not installed: the shipped default (ADR-0024)
                    typeface = self._shipped_match(DEFAULT_FAMILY, weight, italic)
                if typeface is None:
                    typeface = self._manager.legacyMakeTypeface("", style)
                found = self._matches[cache_key] = self._load(typeface)
            return found

    def substitute(self, family: str) -> str | None:
        """None when the family is available. Otherwise the family used in its place: a
        similar font that the system offers, or the default family (ADR-0024)."""
        if family.casefold() in GENERIC_FAMILIES:
            return None
        face = self.face(family)
        names = {face.family.casefold(), face.typeface.getFamilyName().casefold()}
        return None if family.casefold() in names else face.family

    def families(self) -> list[str]:
        """The installed font family names, sorted, without duplicates. A width that is
        a style of its family has its own name, for example "Arial Narrow"."""
        with self._lock:
            names = {self._manager.getFamilyName(i) for i in range(self._manager.countFamilies())}
            if self._width_families is None:
                self._width_families = {
                    f"{typeface.getFamilyName()} {width}"
                    for name in (names if self._list_widths else ())
                    for width, typeface in self._width_styles(name)
                }
            names |= self._width_families
            names |= {faces[0].getFamilyName() for faces in self._shipped_faces().values()}
        return sorted((n for n in names if n and not n.startswith(".")), key=str.casefold)

    def fallback(self, face: Face, char: str) -> Face | None:
        """A face that has `char`, close to the style of `face`. None if there is none."""
        cache_key = (face.key, char)
        with self._lock:
            if cache_key not in self._fallbacks:
                typeface = self._manager.matchFamilyStyleCharacter(
                    face.typeface.getFamilyName(), face.typeface.fontStyle(), [], ord(char)
                )
                self._fallbacks[cache_key] = self._load(typeface) if typeface else None
            return self._fallbacks[cache_key]

    def by_key(self, key: str) -> Face:
        return self._by_key[key]

    def _load(self, typeface: skia.Typeface, family: str | None = None) -> Face:
        """The face of a typeface. `family` is its name when it includes the width."""
        existing = self._faces.get(typeface.uniqueID())
        if existing is not None:
            existing.width_family = existing.width_family or family
            return existing

        # HarfBuzz keeps pointers into the returned bytes without holding a reference
        # (uharfbuzz 0.57). Keep every table alive as long as the face exists.
        tables: dict[str, bytes] = {}

        def table(_face: hb.Face, tag: str, _data: object) -> bytes:
            data = tables.get(tag)
            if data is None:
                data = tables[tag] = typeface.getTableData(_tag(tag)) or b""
            return data

        hb_face = hb.Face.create_for_tables(table, None)
        upem = typeface.getUnitsPerEm()
        hb_face.upem = upem
        hb_font = hb.Font(hb_face)
        extents = hb_font.get_font_extents("ltr")
        face = Face(
            key=f"f{len(self._faces)}",
            typeface=typeface,
            hb_font=hb_font,
            upem=upem,
            ascender=extents.ascender / upem,
            descender=-extents.descender / upem,
            line_gap=extents.line_gap / upem,
            _tables=tables,
            width_family=family,
        )
        self._faces[typeface.uniqueID()] = face
        self._by_key[face.key] = face
        return face

    def itemize(self, text: str, face: Face) -> list[tuple[int, int, Face]]:
        """Split text into (start, end, face) pieces so each character has a glyph.

        Combining marks and joiners stay with the character before them.
        """
        pieces: list[tuple[int, int, Face]] = []
        for index, char in enumerate(text):
            use = face
            if pieces and _attaches(char):
                use = pieces[-1][2]
            elif not face.has_char(char) and not char.isspace():
                use = self.fallback(face, char) or face
            if pieces and pieces[-1][2] is use:
                pieces[-1] = (pieces[-1][0], index + 1, use)
            else:
                pieces.append((index, index + 1, use))
        return pieces


def _attaches(char: str) -> bool:
    return unicodedata.category(char) in {"Mn", "Me", "Mc"} or char in "‌‍️"


_default: FontLibrary | None = None


def default_library() -> FontLibrary:
    """The process-wide font library."""
    global _default
    if _default is None:
        _default = FontLibrary()
    return _default
