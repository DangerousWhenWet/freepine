"""Encode barcode data with zint (ADR-0014, ADR-0029).

Encoding is separate from drawing: the result is a list of dark bars and readable text in
module units. The renderer decides the module size in mm and snaps it to printer dots.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass

import numpy as np
import zint

# Symbologies offered in the document model.
SYMBOLOGIES: dict[str, str] = {
    "qr": "QR Code",
    "datamatrix": "Data Matrix",
    "pdf417": "PDF417",
    "aztec": "Aztec",
    "code128": "Code 128",
    "code39": "Code 39",
    "ean13": "EAN-13",
    "ean8": "EAN-8",
    "upca": "UPC-A",
    "upce": "UPC-E",
    "itf14": "ITF-14",
    "gs1_128": "GS1-128",
    "gs1_datamatrix": "GS1 DataMatrix",
    "gs1_qr": "GS1 QR Code",
}
GS1 = {"gs1_128", "gs1_datamatrix", "gs1_qr"}  # data in zint's bracket syntax
LINEAR = {
    "code128",
    "code39",
    "ean13",
    "ean8",
    "upca",
    "upce",
    "itf14",
    "gs1_128",
}  # 1D: bar height
WIDE_BARS = {"code39", "itf14"}  # narrow and wide bars: a wide-to-narrow ratio
ZINT_SYMBOLOGIES = {
    "qr": zint.Symbology.QRCODE,
    "datamatrix": zint.Symbology.DATAMATRIX,
    "pdf417": zint.Symbology.PDF417,
    "aztec": zint.Symbology.AZTEC,
    "code128": zint.Symbology.CODE128,
    "code39": zint.Symbology.CODE39,
    "ean13": zint.Symbology.EANX,
    "ean8": zint.Symbology.EANX,
    "upca": zint.Symbology.UPCA,
    "upce": zint.Symbology.UPCE,
    "itf14": zint.Symbology.ITF14,
    "gs1_128": zint.Symbology.GS1_128,
    "gs1_datamatrix": zint.Symbology.DATAMATRIX,
    "gs1_qr": zint.Symbology.QRCODE,
}
# Digits of the data without the check digit, which zint adds; the full length is checked.
DIGITS = {"ean13": 12, "ean8": 7, "upca": 11, "upce": 7, "itf14": 13}

QR_ERROR_CORRECTION = {"L": 1, "M": 2, "Q": 3, "H": 4}  # zint option_1
# Aztec: L 10 %, M 23 %, Q 36 %, H 50 % of the symbol for error correction (zint option_1)
AZTEC_ERROR_CORRECTION = {"L": 1, "M": 2, "Q": 3, "H": 4}
# In modules, from ISO/IEC 18004 and 16022. 1D symbols always include the quiet zones of
# their standard (zint BARCODE_QUIET_ZONES); the element's quiet zone adds to them.
# PDF417 from ISO/IEC 15438; Aztec needs none (ISO/IEC 24778), 1 helps readers.
DEFAULT_QUIET_ZONES = {
    "qr": 4,
    "datamatrix": 1,
    "pdf417": 2,
    "aztec": 1,
    "gs1_qr": 4,
    "gs1_datamatrix": 1,
} | dict.fromkeys(LINEAR, 0)


class BarcodeError(ValueError):
    """The data cannot be encoded. The message is for the user."""


@dataclass(frozen=True)
class Text:
    """Readable text of a 1D symbol, in module units. `y` is the baseline."""

    x: float
    y: float
    size: float  # font size: the em height in modules
    align: str  # "center", "left" or "right" of x
    text: str


@dataclass(frozen=True)
class Symbol:
    symbology: str
    modules: np.ndarray  # bool, shape (rows, columns), True is dark; one row for 1D
    bars: tuple[tuple[float, float, float, float], ...] = ()  # x, y, width, height
    texts: tuple[Text, ...] = ()
    size: tuple[float, float] | None = None  # width, height; None: the module matrix

    @property
    def width(self) -> float:
        return self.size[0] if self.size else float(self.columns)

    @property
    def height(self) -> float:
        return self.size[1] if self.size else float(self.rows)

    def rectangles(self) -> list[tuple[float, float, float, float]]:
        """Dark areas in module units: the bars of a 1D symbol, the runs of a 2D one."""
        if self.bars:
            return list(self.bars)
        return [(float(c), float(r), float(n), 1.0) for r, c, n in self.runs()]

    @property
    def rows(self) -> int:
        return int(self.modules.shape[0])

    @property
    def columns(self) -> int:
        return int(self.modules.shape[1])

    def runs(self) -> list[tuple[int, int, int]]:
        """Dark runs as (row, first column, length), for drawing with few rectangles."""
        result = []
        for row, line in enumerate(self.modules):
            padded = np.concatenate(([False], line, [False]))
            edges = np.flatnonzero(padded[1:] != padded[:-1])
            result += [
                (row, int(a), int(b - a)) for a, b in zip(edges[::2], edges[1::2], strict=True)
            ]
        return result


@functools.lru_cache(maxsize=256)
def encode(
    symbology: str,
    data: str,
    *,
    error_correction: str = "M",
    allow_rectangle: bool = False,
    bar_height: float = 50.0,
    show_text: bool = True,
    wide_ratio: float = 3.0,
    narrow_dots: int | None = None,
    data_columns: int = 0,
) -> Symbol:
    """Encode text. Text outside Latin-1 is encoded as UTF-8 with ECI 26.

    `error_correction` (L, M, Q, H) applies to QR Code. Data Matrix is square unless
    `allow_rectangle`; then zint can choose a rectangular ISO/IEC 16022 size (no DMRE).
    1D symbols: `bar_height` in modules, `show_text` for the readable line, and for
    Code 39 and ITF-14 the `wide_ratio`. With `narrow_dots` (the dots of one module), the
    wide bar is a whole number of dots. `error_correction` also applies to Aztec, and
    `data_columns` (0: automatic) to PDF417, whose rows are 3 modules high.
    """
    if symbology not in SYMBOLOGIES:
        raise BarcodeError(f"Unknown symbology {symbology!r}.")
    if not data:
        raise BarcodeError("The barcode has no data.")
    if symbology in LINEAR:
        return _encode_linear(symbology, data, bar_height, show_text, wide_ratio, narrow_dots)
    symbol = zint.Symbol()
    symbol.warn_level = zint.WarningLevel.FAIL_ALL
    if symbology in GS1:
        symbol.input_mode = _gs1_mode(data)
    else:
        symbol.input_mode = zint.InputMode.UNICODE
        if any(ord(c) > 255 for c in data):
            symbol.eci = 26  # UTF-8
    symbol.symbology = ZINT_SYMBOLOGIES[symbology]
    if symbology in ("qr", "aztec", "gs1_qr"):
        if error_correction not in QR_ERROR_CORRECTION:
            raise BarcodeError(f"Unknown error correction level {error_correction!r}.")
        symbol.option_1 = QR_ERROR_CORRECTION[error_correction]
    elif symbology == "pdf417":
        symbol.option_2 = data_columns
        symbol.scale = 0.5  # one vector unit per module
    else:  # Data Matrix
        if not allow_rectangle:
            symbol.option_3 = int(zint.DataMatrixOptions.SQUARE)
    _run_zint(symbol, symbology, data)
    raw = np.array(symbol.encoded_data, dtype=np.uint8)[: symbol.rows]
    modules = np.unpackbits(raw, axis=1, bitorder="little")[:, : symbol.width].astype(bool)
    modules.flags.writeable = False
    if symbology == "pdf417":  # rows taller than a module: draw from zint's vector
        symbol.buffer_vector()
        vector = symbol.vector
        bars = tuple(sorted((r.x, r.y, r.width, r.height) for r in vector.rectangles))
        return Symbol(symbology, modules, bars, (), (float(vector.width), float(vector.height)))
    return Symbol(symbology, modules)


def _gs1_mode(data: str) -> zint.InputMode:
    """GS1 data in brackets, `[01]…`, or as printed, `(01)…`."""
    if data.startswith("("):
        return zint.InputMode.GS1 | zint.InputMode.GS1PARENS
    return zint.InputMode.GS1


def _run_zint(symbol: zint.Symbol, symbology: str, data: str) -> None:
    try:
        symbol.encode(data)
    except RuntimeError as error:
        if symbology in GS1:
            from open_label.barcode.gs1 import zint_message

            raise BarcodeError(zint_message(str(error))) from error
        raise BarcodeError(f"{SYMBOLOGIES[symbology]} cannot encode the data: {error}") from error


def _check_digits(symbology: str, data: str) -> None:
    digits = DIGITS.get(symbology)
    if digits is None:
        return
    name = SYMBOLOGIES[symbology]
    if not data.isdigit() or not data.isascii():
        raise BarcodeError(f"{name} encodes digits only.")
    if len(data) not in (digits, digits + 1):
        raise BarcodeError(f"{name} needs {digits} digits, or {digits + 1} with the check digit.")


def _encode_linear(
    symbology: str,
    data: str,
    bar_height: float,
    show_text: bool,
    wide_ratio: float,
    narrow_dots: int | None,
) -> Symbol:
    _check_digits(symbology, data)
    symbol = zint.Symbol()
    symbol.symbology = ZINT_SYMBOLOGIES[symbology]
    symbol.warn_level = zint.WarningLevel.FAIL_ALL
    symbol.input_mode = _gs1_mode(data) if symbology in GS1 else zint.InputMode.UNICODE
    symbol.scale = 0.5  # one vector unit per module
    symbol.height = float(bar_height)
    symbol.show_hrt = show_text
    symbol.output_options = zint.OutputOptions.BARCODE_QUIET_ZONES
    if symbology == "upce" and len(data) in (7, 8) and data[0] not in "01":
        raise BarcodeError("UPC-E data starts with 0 or 1.")
    _run_zint(symbol, symbology, data)
    symbol.buffer_vector()
    vector = symbol.vector
    bars = sorted((r.x, r.y, r.width, r.height) for r in vector.rectangles)
    texts = [
        Text(s.x, s.y, s.fsize, {0: "center", 1: "left", 2: "right"}[s.halign], s.text)
        for s in vector.strings
    ]
    width, height = float(vector.width), float(vector.height)
    if symbology in WIDE_BARS:
        bars, texts, width = _wide_ratio(bars, texts, width, wide_ratio, narrow_dots)
    raw = np.array(symbol.encoded_data, dtype=np.uint8)[: symbol.rows]
    modules = np.unpackbits(raw, axis=1, bitorder="little")[:, : symbol.width].astype(bool)
    modules.flags.writeable = False
    return Symbol(symbology, modules, tuple(bars), tuple(texts), (width, height))


def _wide_ratio(
    bars: list[tuple[float, float, float, float]],
    texts: list[Text],
    width: float,
    ratio: float,
    narrow_dots: int | None,
) -> tuple[list[tuple[float, float, float, float]], list[Text], float]:
    """Redraw narrow and wide bars and spaces with the chosen ratio. zint draws Code 39
    at 2:1 and ITF-14 at 3:1. Other rectangles (the ITF-14 bearer box) follow."""
    wide = round(ratio * narrow_dots) / narrow_dots if narrow_dots else ratio
    heights = [h for _, _, w, h in bars if w <= 3]
    bar_height = max(set(heights), key=heights.count)
    elements = [b for b in bars if b[3] == bar_height and b[2] <= 3]
    others = [b for b in bars if b not in elements]
    start = elements[0][0]
    old_end = elements[-1][0] + elements[-1][2]
    x = start
    redrawn = []
    for index, (old_x, y, w, h) in enumerate(elements):
        new_w = 1.0 if w == 1 else wide
        redrawn.append((x, y, new_w, h))
        x += new_w
        if index + 1 < len(elements):
            gap = elements[index + 1][0] - (old_x + w)
            x += 1.0 if gap == 1 else wide
    delta = x - old_end
    for bx, by, bw, bh in others:
        if bx <= start and bx + bw >= old_end:  # spans the bars: a bearer
            redrawn.append((bx, by, bw + delta, bh))
        elif bx >= old_end:
            redrawn.append((bx + delta, by, bw, bh))
        else:
            redrawn.append((bx, by, bw, bh))
    scale = (x - start) / (old_end - start)
    moved = [Text(start + (t.x - start) * scale, t.y, t.size, t.align, t.text) for t in texts]
    return sorted(redrawn), moved, width + delta


def snap_module(module_size: float, dpi: float | None) -> float:
    """The module size in mm, rounded to a whole number of printer dots (at least one)."""
    if dpi is None:
        return module_size
    dots = max(1, round(module_size * dpi / 25.4))
    return dots * 25.4 / dpi
