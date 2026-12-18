"""Encode barcode data to a module matrix with zint (ADR-0014).

Encoding is separate from drawing: the result is a matrix of dark modules. The renderer
decides the module size in mm and snaps it to printer dots.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass

import numpy as np
import zint

# Symbologies offered in the document model. More follow in M7.
SYMBOLOGIES: dict[str, str] = {
    "qr": "QR Code",
    "datamatrix": "Data Matrix",
}

QR_ERROR_CORRECTION = {"L": 1, "M": 2, "Q": 3, "H": 4}  # zint option_1
DEFAULT_QUIET_ZONES = {"qr": 4, "datamatrix": 1}  # in modules, from ISO/IEC 18004 and 16022


class BarcodeError(ValueError):
    """The data cannot be encoded. The message is for the user."""


@dataclass(frozen=True)
class Symbol:
    symbology: str
    modules: np.ndarray  # bool, shape (rows, columns), True is dark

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
    symbology: str, data: str, *, error_correction: str = "M", allow_rectangle: bool = False
) -> Symbol:
    """Encode text. Text outside Latin-1 is encoded as UTF-8 with ECI 26.

    `error_correction` (L, M, Q, H) applies to QR Code. Data Matrix is square unless
    `allow_rectangle`; then zint can choose a rectangular ISO/IEC 16022 size (no DMRE).
    """
    if symbology not in SYMBOLOGIES:
        raise BarcodeError(f"Unknown symbology {symbology!r}.")
    if not data:
        raise BarcodeError("The barcode has no data.")
    symbol = zint.Symbol()
    symbol.warn_level = zint.WarningLevel.FAIL_ALL
    symbol.input_mode = zint.InputMode.UNICODE
    if any(ord(c) > 255 for c in data):
        symbol.eci = 26  # UTF-8
    if symbology == "qr":
        if error_correction not in QR_ERROR_CORRECTION:
            raise BarcodeError(f"Unknown error correction level {error_correction!r}.")
        symbol.symbology = zint.Symbology.QRCODE
        symbol.option_1 = QR_ERROR_CORRECTION[error_correction]
    else:
        symbol.symbology = zint.Symbology.DATAMATRIX
        if not allow_rectangle:
            symbol.option_3 = int(zint.DataMatrixOptions.SQUARE)
    try:
        symbol.encode(data)
    except RuntimeError as error:
        raise BarcodeError(f"{SYMBOLOGIES[symbology]} cannot encode the data: {error}") from error
    raw = np.array(symbol.encoded_data, dtype=np.uint8)[: symbol.rows]
    modules = np.unpackbits(raw, axis=1, bitorder="little")[:, : symbol.width].astype(bool)
    modules.flags.writeable = False
    return Symbol(symbology, modules)


def snap_module(module_size: float, dpi: float | None) -> float:
    """The module size in mm, rounded to a whole number of printer dots (at least one)."""
    if dpi is None:
        return module_size
    dots = max(1, round(module_size * dpi / 25.4))
    return dots * 25.4 / dpi
