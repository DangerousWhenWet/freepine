import numpy as np
import pytest
import zxingcpp

from open_label.barcode.encode import BarcodeError, encode, snap_module

FORMATS = {"qr": zxingcpp.BarcodeFormat.QRCode, "datamatrix": zxingcpp.BarcodeFormat.DataMatrix}


def decode_matrix(modules: np.ndarray) -> list[tuple]:
    image = np.where(np.kron(np.pad(modules, 4), np.ones((4, 4), bool)), 0, 255).astype(np.uint8)
    return [(r.format, r.text) for r in zxingcpp.read_barcodes(image)]


@pytest.mark.parametrize("symbology", ["qr", "datamatrix"])
@pytest.mark.parametrize("data", ["PN:PN-0001", "0042", "Größe", "Größe 漢字", "x" * 300])
def test_encodes_and_decodes(symbology, data):
    symbol = encode(symbology, data)
    assert decode_matrix(symbol.modules) == [(FORMATS[symbology], data)]


def test_data_matrix_is_square():
    symbol = encode("datamatrix", "Größe 漢")
    assert symbol.rows == symbol.columns


def test_qr_uses_error_correction_m():
    assert encode("qr", "x" * 20).rows == 25  # level L would fit 20 bytes in version 1 (21)


def test_runs_rebuild_the_matrix():
    symbol = encode("qr", "PN:PN-0001")
    rebuilt = np.zeros_like(symbol.modules)
    for row, column, length in symbol.runs():
        rebuilt[row, column : column + length] = True
    assert (rebuilt == symbol.modules).all()


@pytest.mark.parametrize(
    ("symbology", "data", "message"),
    [
        ("qr", "", "no data"),
        ("ean13", "1", "Unknown symbology"),
        ("qr", "x" * 5000, "cannot encode"),
    ],
)
def test_errors(symbology, data, message):
    with pytest.raises(BarcodeError, match=message):
        encode(symbology, data)


@pytest.mark.parametrize(
    ("size", "dpi", "dots"),
    [(0.5, 180, 4), (0.5, 300, 6), (0.5, 203, 4), (0.1, 180, 1), (0.01, 600, 1)],
)
def test_module_snaps_to_whole_dots(size, dpi, dots):
    assert snap_module(size, dpi) * dpi / 25.4 == pytest.approx(dots)


def test_no_snapping_without_a_resolution():
    assert snap_module(0.37, None) == 0.37
