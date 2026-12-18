# ADR-0014: zint encodes barcodes

- Status: Accepted
- Date: 2026-12-17
- Source: spike #8, [`spikes/08-barcodes/`](../../spikes/08-barcodes/README.md)
- Refines: [ADR-0007](0007-barcode-breadth-precision-and-gs1.md)

## Context

ADR-0007 asks for QR and Data Matrix first, GS1 in v1, broad symbology coverage and
module-level control at printer resolution. Spike #8 encoded 12 symbologies with six
Python libraries and decoded the results with zxing-cpp.

## Decision

Use the zint library (Python package `zint-bindings`) to encode barcodes.

- Encoding gives the module matrix and zint's vector geometry (bar rectangles with real
  heights, guard bars, human-readable text positions). Our renderer draws modules in mm
  and snaps them to printer dots. Our text engine draws the human-readable text.
- GS1 content uses zint's GS1 input mode with `warn_level = FAIL_ALL`, so invalid element
  strings and check digits are errors. Our own GS1 field layer validates first, to give
  field-level messages in the editor.
- The encoder sits behind our own interface (one encoder strategy, as proposed in the
  handoff notes), so another library can replace it.
- zxing-cpp is a test dependency: every encoder test decodes the drawn symbol.

## Consequences

- One library covers all symbologies in scope and many more (about 100).
- zint-bindings had no release in the 11 months before this decision. If it stops working
  with a new Python version, we can build the bindings ourselves or switch the encoder to
  zxing-cpp's writer. zxing-cpp does not check GS1 check digits; our GS1 layer would
  have to.
- zint's `encoded_data` buffer limits symbols to 1152 modules wide; very large symbols use
  the vector output.

## Alternatives considered

- **zxing-cpp writer.** Same coverage in our tests and actively maintained, but it
  accepted an invalid GS1 check digit. Kept as the test decoder and the fallback encoder.
- **segno, ppf.datamatrix, python-barcode.** One symbology family each. python-barcode
  produced wrong GS1-128 data without an error.
- **pylibdmtx.** Does not import on Python 3.12 or later.
- **treepoem (BWIPP).** Needs Ghostscript, which is AGPL.
