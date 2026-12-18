# ADR-0027: The first version of the data manager

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #23
- Refines: [ADR-0005](0005-central-variables-and-live-sources.md)

## Context

The document model has CSV sources, fields bound to columns, and counters (ADR-0026).
The user interface could not link a source or make a field from a column. This decision
sets the scope of the first data manager.

## Decision

### A Data panel

- The right side of the window has two tabs: **Properties** and **Data**.
- **Link CSV** adds a CSV source. Encoding and delimiter are detected, as before.
- Each source shows its file, the number of records and any problem. It has
  **Refresh** and **Remove**. Removing a source that fields use asks first, and removes
  those fields from the text and barcodes.

### Fields

- The Data panel lists all fields: column fields and counters (ADR-0026).
- **+ Field** chooses a column of a source. The field gets the column's name.
- A field can be renamed. A field that text or a barcode uses cannot be removed; the
  panel says where it is used.

### Value formats

A field can have one format. The formats are fixed:

- Text: as it is, UPPER CASE, lower case.
- Number: decimal places (0 to 6) and a thousands separator (none, `,`, `.`, space).
  A value that is not a number prints as it is.
- Date: `2026-12-18`, `18.12.2026` or `12/18/2026`. The data must hold ISO dates
  (`2026-12-18`, optionally with a time). Other values print as they are.

### Print date and time

- **Print date** and **Print time** are fields that every label can use. Their value
  is the time when the job is made. The editor shows the current time.
- They are added from **+ Field** like other fields, also without a source, and are
  stored as fields with `clock`. A print date can have a date preset. A print time is
  `HH:MM`. All labels of one job get the same time.

### Not in the first version

- Expressions and formulas, joins between sources, filters, and validation rules.
- XLSX sources. They can follow soon.
- SQL sources: decision #22.

## Consequences

- A user can make a label from a CSV file without editing the file format.
- The format set is small. Labels that need more use a column prepared in the data.
