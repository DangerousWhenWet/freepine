# ADR-0029: Symbologies, GS1 and dot rounding

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #24
- Refines: [ADR-0007](0007-barcode-breadth-precision-and-gs1.md),
  [ADR-0014](0014-zint-encodes-barcodes.md)

## Context

ADR-0007 puts GS1 in scope for the first full release and asks for precise module sizes.
It leaves open which symbologies and application identifiers (AIs) are supported, and how
sizes round to printer dots. The editor supports QR Code and Data Matrix.

## Decision

### Symbologies at release

- 2D: QR Code and Data Matrix (done), PDF417 and Aztec.
- 1D: Code 128, Code 39, EAN-13, EAN-8, UPC-A, UPC-E and ITF-14.
- GS1: GS1-128, GS1 DataMatrix and GS1 QR Code.

### GS1 data

- The data of a GS1 barcode is a list of items. An item is an AI and a value. The value
  is text or a field.
- About 25 AIs have a name and checks for length and characters:
  00 (SSCC), 01 and 02 (GTIN), 10 (batch or lot), 11, 13, 15 and 17 (dates), 21
  (serial), 30 and 37 (counts), 310n (net weight in kg), 400 (order number), 410 to 414
  (GLN), 420 (ship-to postal code), and others of the same kind.
- Any other AI can be entered by its number. zint checks the complete data last.
- GTIN, SSCC and GLN: when the value is one digit short, OpenLabel adds the check digit.
  A full-length value must have the right check digit.
- GS1-128 shows the readable line, such as `(01) 09501101530003 (17) 270101`. The user
  can turn it off.
- A record with an invalid value is skipped and listed, as for other barcodes that
  cannot be encoded (ADR-0025).

### Rounding to printer dots

- The module size of a 2D symbol, and the narrow bar of a 1D symbol, is a whole number
  of dots, and at least 1 dot.
- Code 39 and ITF: the wide bar is a whole number of dots. The default ratio is 3:1.
- The bar height is a whole number of dots.
- The Properties panel shows the printed size, for example
  "Prints as 0.423 mm (3 dots at 180 dpi)".

### Final check at the printer resolution

The print dialog checks each barcode at the dpi of the chosen printer and shows a
warning (printing is still possible) when:

- a quiet zone is below the minimum of the symbology;
- the rounded barcode goes outside the printable area;
- the narrow bar of an EAN or UPC symbol is outside the GS1 range.

The quiet zone check uses the white space beside the bars, up to the label edge. 2D
symbols need 4 modules (QR Code), 2 (PDF417), 1 (Data Matrix) or none (Aztec) on each
side. 1D symbols need the zones of their standard on the left and the right. The check
does not look for other elements in the quiet zone. The printable-area check uses the
bars and the readable line, so a quiet zone can be in the printer margin. The GS1
range for EAN and UPC is 0.264 to 0.660 mm.

### Verification

Tests render every symbology at printer resolution and decode it with zxing-cpp,
including GS1 data.

### Later

- GS1 DataBar, composite symbols, GS1 Digital Link in QR Code, postal codes and
  MaxiCode.
- Bar width reduction per printer profile.

## Consequences

- Labels for retail and logistics can carry GTIN, lot, dates and serials in a checked
  form.
- Sizes on the label match the printer dots, so bars keep their ratios.
