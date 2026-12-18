"""Fonts that a label names but that are not available (ADR-0024, issue #103)."""

from __future__ import annotations

from open_label.document.model import LabelDocument, TextElement
from open_label.text.fonts import FontLibrary


def text_families(element: TextElement) -> list[str]:
    """The families that a text element names: its style, then its runs, in order."""
    names = [element.style.family]
    names += [run.style.family for run in element.runs if run.style and run.style.family]
    return list(dict.fromkeys(names))


def missing_in(element: TextElement, fonts: FontLibrary) -> list[tuple[str, str]]:
    """(missing family, family used instead) for each family the element names."""
    pairs = []
    for family in text_families(element):
        used = fonts.substitute(family)
        if used is not None:
            pairs.append((family, used))
    return pairs


def missing_fonts(document: LabelDocument, fonts: FontLibrary) -> dict[str, str]:
    """Each missing family of the label, with the family used instead."""
    found: dict[str, str] = {}
    for element in document.walk():
        if isinstance(element, TextElement):
            found.update(missing_in(element, fonts))
    return found


def missing_message(missing: dict[str, str]) -> str:
    """One line for the status bar."""
    parts = [f'"{family}" ({used} is used)' for family, used in sorted(missing.items())]
    noun = "Font" if len(parts) == 1 else "Fonts"
    return f"{noun} not installed: {', '.join(parts)}."
