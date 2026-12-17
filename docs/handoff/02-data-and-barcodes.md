# Data, counters and barcodes

## Confirmed workflows

1. Print a static bin label without configuring any data.
2. Link a CSV or XLSX file, drag a field onto the template, save, append a row externally and reopen. The new record should appear without rebuilding the binding.
3. Configure a SQL query and use its columns in exactly the same editor. Reopening refreshes the data. A missing source leaves the design editable with provisional values.
4. Select records for a batch or generate serial numbers with an internal counter. A database is optional.

## Proposed implementation

A source definition describes where to fetch data. A document variable gives a value an identity. Each binding refers to that identity. Use stable IDs so a rename preserves consumers. The manager should show affected consumers before a definition is removed.

For example, PartNumber can feed a plain text run, a Data Matrix payload and a table cell. Changing the mapped column affects all three. Bolding one occurrence affects only that occurrence. Resolve the record once per label so the output stays consistent. A counter referenced twice should emit the same serial in both locations.

Store references to credentials outside the template payload. Define trust and reconnection behavior for newly received templates before allowing automatic SQL execution. Decide ODBC support, workbook sheet selection, CSV dialect, leading zeros, SQL parameters, missing columns and null versus unavailable values.

## Barcode design

Prepare values, encode the symbol and draw its modules as separate operations. Changing the symbology should preserve the binding where compatible. QR and Data Matrix have priority. Candidate additional coverage includes Code 128, Code 39, EAN/UPC, ITF, PDF417 and Aztec. Final coverage depends on encoder tests.

GS1 support is confirmed for v1. Start evaluation with GS1-128 and GS1 DataMatrix. Allow identifiers such as GTIN, lot and serial to bind independently. Validate the structured fields and delegate separators and special symbol handling to a compatible encoder. Keep human-readable formatting separate from encoded bytes. Determine the exact GS1 profiles before release.

Test drag sizing against numeric controls at different printer resolutions. Check module alignment, quiet zones and actual decoded values. Repeat with long variable payloads. A successful screen preview alone cannot establish print quality.

## Still open

- Can provisional values ever print, and how is a test print distinguished?
- Do copies duplicate a serial or increment it? What persists across jobs, machines and template copies?
- When does a number become reserved or consumed? How should a partial job be retried?
- Which expressions, dates, transforms and validation rules belong in the initial data manager?
