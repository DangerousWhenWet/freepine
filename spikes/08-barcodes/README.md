# Spike #8: barcode encoder libraries

Issue: jbechen/open-label#8. Date: 2026-12-17. Result: [ADR-0014](../../docs/adr/0014-zint-encodes-barcodes.md) (proposed).

## Question

Which Python library encodes our barcodes? ADR-0007 asks for QR and Data Matrix first,
GS1 in v1, many 1-D and 2-D symbologies, and module-level control at printer resolution.
We draw the modules ourselves, so the library must give us the symbol structure, not only
an image.

## What was built

`evaluate.py` has one adapter per library. Each adapter returns the symbol as a module
matrix (1-D symbols as one row). The script renders the matrix with a quiet zone and
decodes it with the zxing-cpp reader, in HRI text mode, and compares the text and format.
It also feeds a GS1 element string with a wrong GTIN check digit to the two broad
libraries.

Test content: `PN-004217-A` for general symbols, and
`(01)09521234543213(10)ABC123(21)SN0001` for GS1 (a variable-length lot followed by a
serial, so an FNC1 separator is required).

## Results

| Symbology | zint | zxing-cpp | segno | python-barcode | ppf.datamatrix | pylibdmtx |
| --- | --- | --- | --- | --- | --- | --- |
| QR | ok | ok | ok | - | - | broken |
| Data Matrix | ok | ok | - | - | ok | broken |
| Code 128 | ok | ok | - | ok | - | broken |
| GS1-128 | ok | ok | - | **wrong data** | - | broken |
| GS1 DataMatrix | ok | ok | - | - | - | broken |
| GS1 QR | ok | ok | - | - | - | broken |
| EAN-13 | ok | ok | - | ok | - | broken |
| UPC-A | ok | ok | - | ok | - | broken |
| Code 39 | ok | ok | - | ok | - | broken |
| ITF-14 | ok | ok | - | ok | - | broken |
| PDF417 | ok | ok | - | - | - | broken |
| Aztec | ok | ok | - | - | - | broken |
| GS1 wrong check digit | **rejected** | accepted | | | | |

![Symbols encoded by zint, decoded by zxing-cpp](result-zint-symbols.png)

- **zint** (zint-bindings 1.2.2, Apache-2.0; zint C library BSD-3) encodes every case and
  rejects the bad check digit when `warn_level = FAIL_ALL`. Without that setting it only
  warns. It supports about 100 symbologies, including GS1 composite, DotCode, Han Xin,
  Micro QR, rMQR and postal codes. Encoding takes 0.03-0.1 ms per symbol.
- **zxing-cpp** (3.2.2, Apache-2.0) writes all cases, with `gs1=True` for GS1 content.
  It encoded the wrong check digit without an error. It is also the decoder we use in tests.
- **python-barcode** writes GS1-128 without the FNC1 separator after the variable-length
  lot. The scanner reads `(10)ABC12321SN0001`: the serial joins the lot. It gives no error.
- **pylibdmtx** does not import on Python 3.13 (`distutils` was removed in 3.12).
- **segno** and **ppf.datamatrix** work but cover one symbology each.
- Both zint-bindings and zxing-cpp publish wheels for Linux, Windows and macOS (x86-64 and
  ARM) for Python 3.13.

**Geometry beyond the module matrix.** zint's vector output (`buffer_vector()`) gives
rectangles with their real heights and the human-readable text with positions and size:

| Symbol | What the vector output adds |
| --- | --- |
| PDF417 | row heights (rows are 3 modules high, not 1) |
| EAN-13 | guard bars longer than data bars (110 vs 100 units); HRT split as `9` `521234` `543213` |
| GS1-128 | HRT `(01)09521234543213(10)ABC123` centred under the bars |

The matrix alone loses these. The editor can take bar geometry from zint and draw the
human-readable text with our own text engine (ADR-0011).

## Concerns

- zint-bindings' last release was January 2026. The bindings are thin (pybind11 over the
  zint C library). Mitigation: keep our own encoder interface, so zxing-cpp's writer can
  replace it, and be ready to build the bindings ourselves.
- `encoded_data` is zint's fixed C buffer (200 rows × 144 bytes, 1152 modules wide). Large
  symbols beyond that need the vector output.
- The binding exposes `row_height` as one float, not per row. The vector output has the
  per-row heights.
- zxing-cpp decodes zint's output (independent implementations). For zxing-cpp's own
  output the decoder is the same project, so that column is weaker evidence.

## Mistakes during the spike

The first run showed failures that came from the test harness, not the libraries: a wrong
`output_options` type for zint ITF-14, a wrong keyword for python-barcode Code 39, UPC-A
reported by the reader as EAN-13 with a leading 0 (same code), and ITF-14 bearer bars
from zxing-cpp cut into the first bar. All were fixed in `evaluate.py`; the table shows
the corrected run.

## Not tested

- Printing and scanning real labels at 180-600 dpi (module rounding to dots is M7 work).
- Structured Append, ECI and non-Latin content.
- GS1 Digital Link URIs in QR.
- Windows.

## Run

```sh
python3.13 -m venv /tmp/spike8 && /tmp/spike8/bin/pip install -r requirements.txt
/tmp/spike8/bin/python evaluate.py /tmp/spike8-out
```
