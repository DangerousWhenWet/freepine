"""Spike #8: evaluate Python barcode encoders.

Each adapter returns the symbol as a module matrix (2-D bool array, True = dark, no quiet
zone). 1-D symbols are one row. The matrix is rendered with a quiet zone and decoded with
the zxing-cpp reader. Usage: python evaluate.py OUTDIR
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import zxingcpp as zx
from PIL import Image

GS1 = "(01)09521234543213(10)ABC123(21)SN0001"
GS1_BAD = "(01)09521234543214(10)ABC123"  # wrong GTIN check digit

# name: (kind, content, expected decoded text in HRI mode, expected zxing format)
CASES = {
    "QR": ("qr", "PN-004217-A", "PN-004217-A", "QRCode"),
    "DataMatrix": ("dm", "PN-004217-A", "PN-004217-A", "DataMatrix"),
    "Code128": ("c128", "PN-004217-A", "PN-004217-A", "Code128"),
    "GS1-128": ("gs1_128", GS1, GS1, "Code128"),
    "GS1 DataMatrix": ("gs1_dm", GS1, GS1, "DataMatrix"),
    "GS1 QR": ("gs1_qr", GS1, GS1, "QRCode"),
    "EAN-13": ("ean13", "9521234543213", "9521234543213", "EAN13"),
    "UPC-A": ("upca", "036000291452", "036000291452", "UPCA"),
    "Code39": ("c39", "PN004217A", "PN004217A", "Code39"),
    "ITF-14": ("itf14", "15400141288763", "15400141288763", "ITF"),
    "PDF417": ("pdf417", "PN-004217-A rev C qty 100", "PN-004217-A rev C qty 100", "PDF417"),
    "Aztec": ("aztec", "PN-004217-A", "PN-004217-A", "Aztec"),
}


class Unsupported(Exception):
    pass


def brackets(hri: str) -> str:
    return hri.replace("(", "[").replace(")", "]")


# ---------------------------------------------------------------- zint
def zint_matrix(kind: str, content: str) -> np.ndarray:
    import zint

    sym = {
        "qr": "QRCODE",
        "dm": "DATAMATRIX",
        "c128": "CODE128",
        "gs1_128": "GS1_128",
        "gs1_dm": "DATAMATRIX",
        "gs1_qr": "QRCODE",
        "ean13": "EANX_CHK",
        "upca": "UPCA_CHK",
        "c39": "CODE39",
        "itf14": "ITF14",
        "pdf417": "PDF417",
        "aztec": "AZTEC",
    }[kind]
    s = zint.Symbol()
    s.symbology = getattr(zint.Symbology, sym)
    s.warn_level = zint.WarningLevel.FAIL_ALL  # turn GS1 and check-digit warnings into errors
    data = content
    if kind.startswith("gs1"):
        s.input_mode = zint.InputMode.GS1
        data = brackets(content)
    if kind == "itf14":
        data = content[:13]  # zint adds the check digit
    s.encode(data)
    raw = np.array(s.encoded_data, dtype=np.uint8)[: s.rows]
    bits = np.unpackbits(raw, axis=1, bitorder="little")[:, : s.width]
    return bits.astype(bool)


# ---------------------------------------------------------------- zxing-cpp writer
def zxing_matrix(kind: str, content: str) -> np.ndarray:
    fmt = {
        "qr": "QRCode",
        "dm": "DataMatrix",
        "c128": "Code128",
        "gs1_128": "Code128",
        "gs1_dm": "DataMatrix",
        "gs1_qr": "QRCode",
        "ean13": "EAN13",
        "upca": "UPCA",
        "c39": "Code39",
        "itf14": "ITF14",
        "pdf417": "PDF417",
        "aztec": "Aztec",
    }[kind]
    kw = {"gs1": True} if kind.startswith("gs1") else {}
    b = zx.create_barcode(content, getattr(zx.BarcodeFormat, fmt), **kw)
    one_d = kind in ("c128", "gs1_128", "ean13", "upca", "c39", "itf14")
    # With quiet zones off, ITF-14 bearer bars touch the first bar: keep them for 1-D and crop.
    img = np.array(b.to_image(scale=1, add_quiet_zones=one_d))
    m = img < 128
    if one_d:
        row = m[m.shape[0] // 2]
        if kind == "itf14":  # drop the vertical bearer bars: the dark run at each end of the row
            row = row.copy()
            a = int(np.argmin(row))
            b = len(row) - int(np.argmin(row[::-1]))
            row[:a] = False
            row[b:] = False
        dark = np.nonzero(row)[0]
        m = row[dark.min() : dark.max() + 1][None, :]
    return m


# ---------------------------------------------------------------- single-purpose libraries
def segno_matrix(kind: str, content: str) -> np.ndarray:
    import segno

    if kind != "qr":
        raise Unsupported
    return np.array(segno.make_qr(content, error="m").matrix, dtype=bool)


def python_barcode_matrix(kind: str, content: str) -> np.ndarray:
    import barcode

    name, data, kw = {
        "c128": ("code128", content, {}),
        "gs1_128": ("gs1_128", content.replace("(", "").replace(")", ""), {}),
        "ean13": ("ean13", content[:12], {}),
        "upca": ("upca", content[:11], {}),
        "c39": ("code39", content, {"add_checksum": False}),
        "itf14": ("itf", content, {}),
    }.get(kind, (None, None, None))
    if name is None:
        raise Unsupported
    code = barcode.get_barcode_class(name)(data, **kw)
    return np.array([[c == "1" for c in code.build()[0]]])


def ppf_matrix(kind: str, content: str) -> np.ndarray:
    from ppf.datamatrix import DataMatrix

    if kind != "dm":
        raise Unsupported
    return np.array(DataMatrix(content).matrix, dtype=bool)


def pylibdmtx_matrix(kind: str, content: str) -> np.ndarray:
    from pylibdmtx.pylibdmtx import encode

    if kind != "dm":
        raise Unsupported
    e = encode(content.encode())
    img = np.frombuffer(e.pixels, dtype=np.uint8).reshape(e.height, e.width, e.bpp // 8)[..., 0]
    dark = img < 128
    ys, xs = np.nonzero(dark)
    dark = dark[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    return dark[2::5, 2::5]  # libdmtx draws 5 px per module


LIBS = {
    "zint": zint_matrix,
    "zxing-cpp": zxing_matrix,
    "segno": segno_matrix,
    "python-barcode": python_barcode_matrix,
    "ppf.datamatrix": ppf_matrix,
    "pylibdmtx": pylibdmtx_matrix,
}


def render(m: np.ndarray, px: int = 4, quiet: int = 10) -> Image.Image:
    if m.shape[0] == 1:
        m = np.repeat(m, 30, axis=0)
    m = np.pad(m, quiet, constant_values=False)
    img = np.where(np.kron(m, np.ones((px, px), dtype=bool)), 0, 255).astype(np.uint8)
    return Image.fromarray(img)


def decode(img: Image.Image):
    rs = zx.read_barcodes(img, text_mode=zx.TextMode.HRI)
    return [(r.format.name, r.text, r.content_type.name) for r in rs]


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for lib, fn in LIBS.items():
        report[lib] = {}
        for case, (kind, content, expected, fmt) in CASES.items():
            try:
                t0 = time.perf_counter()
                m = fn(kind, content)
                ms = (time.perf_counter() - t0) * 1000
            except Unsupported:
                report[lib][case] = {"status": "unsupported"}
                continue
            except Exception as ex:
                report[lib][case] = {"status": "error", "error": repr(ex)[:160]}
                continue
            img = render(m)
            img.save(out / f"{lib}_{case.replace(' ', '_')}.png")
            got = decode(img)
            ok = any(t == expected and f == fmt for f, t, _ in got)
            if kind == "upca":  # readers report UPC-A as EAN-13 with a leading 0
                ok = ok or any(t == "0" + expected and f == "EAN13" for f, t, _ in got)
            report[lib][case] = {
                "status": "ok" if ok else "decode mismatch",
                "modules": list(m.shape),
                "encode_ms": round(ms, 3),
                "decoded": got,
            }
        # GS1 validation: a wrong check digit should be rejected
        if lib in ("zint", "zxing-cpp"):
            try:
                fn("gs1_dm", GS1_BAD)
                report[lib]["GS1 bad check digit"] = {"status": "accepted (no validation)"}
            except Exception as ex:
                report[lib]["GS1 bad check digit"] = {"status": "rejected", "error": repr(ex)[:160]}
    (out / "report.json").write_text(json.dumps(report, indent=1))
    cases = [*CASES, "GS1 bad check digit"]
    w = max(len(c) for c in cases)
    print(" " * w + "".join(f"{lib:>16s}" for lib in LIBS))
    for c in cases:
        row = [report[lib].get(c, {"status": "-"})["status"] for lib in LIBS]
        print(f"{c:{w}s}" + "".join(f"{s[:15]:>16s}" for s in row))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
