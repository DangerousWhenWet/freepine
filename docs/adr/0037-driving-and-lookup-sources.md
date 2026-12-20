# ADR-0037: One driving source and lookup sources

- Status: Accepted
- Date: 2026-12-20
- Source: #231, format review #253
- Refines: [ADR-0027](0027-first-data-manager.md) (joins were left out),
  [ADR-0028](0028-sql-sources.md) (parameter values)

## Context

A label can link several sources, but the program has no rule for them. The record count
follows the first source, and the value of a field in record *n* comes from row *n* of its
own source. Two sources are combined row by row, which is almost never what the user
wants (#249).

Production labels often combine two tables: a work order or a list of items to print,
and a parts list or a product table with descriptions, weights or certification data.
The maintainer decided on 2026-12-20: one source drives the records, and other sources are
lookups that join on a key.

Operator forms (#233) need the same join: an operator scans a part number, and the label
fills the other fields from the parts list.

## Decision

### Roles

- A source is either the **driving source** or a **lookup source**.
- The driving source gives the records: one record for each row. A label has at most one
  driving source.
- A lookup source gives one row for each record: the row whose **key column** equals the
  value of a **key field**.
- A label without a driving source has one record. Its fields come from counters, clock
  fields, fixed values, prompted fields (#233) and lookups.

### What the file stores

A lookup source has a `lookup` object. A source without it is the driving source.

```json
{"type": "csv", "id": "…", "name": "Parts", "path": "parts.csv",
 "lookup": {"key_column": "PN", "key_field": "f-partnumber", "ignore_case": false}}
```

- `key_column`: a column of this source.
- `key_field`: the ID of a field. Its value for the record is the key.
- `ignore_case`: compare keys without letter case. Default false.
- The model checks that at most one source has no `lookup`, that `key_field` exists, and
  that the lookups have no cycle (source B keyed by a field of C, and C by a field of B).
- Lookups can chain: B is keyed by a field of the driving source, C by a field of B. They
  are evaluated in dependency order.

### Matching

- Keys are compared as text after removing spaces at the start and the end. Values from
  SQL are already text (ADR-0028), so `1001` matches `1001`. `1001` does not match
  `1001.0`.
- **No match:** the fields of the lookup source are empty for that record. Empty values are
  missing data (ADR-0025): the editor shows "no match" for the current record, and the
  print dialog lists the records, so printing needs **Print anyway**.
- **Several matches:** the first row is used. The Data panel and preflight show the
  duplicate keys as a warning.
- A lookup source is read once per refresh and indexed by its key column.

### SQL parameters that take a field's value

- A SQL parameter (ADR-0028) can take its value from a field instead of a stored value:
  `{"name": "wo", "field": "f-workorder"}`. The value is passed as a parameter, never put
  into the query text.
- A driving source can use only fields that do not depend on its own records: prompted
  fields, fixed values and clock fields. Example: `WHERE work_order = :wo`, where `:wo` is a
  prompted field. The operator scans a work order, and its rows become the records.
- A lookup source can use a field of the driving source. Then it runs once for each
  distinct key in the job and keeps the results for that job. A job with more than 1,000
  distinct keys asks the user to use a key column instead (a lookup without parameters).
- In the editor, a parameter that takes a field's value uses the field's provisional value
  (ADR-0025).

### In the program

- The Data panel shows the driving source first. Each lookup source shows "Looks up
  *column* = *field*".
- Linking a second source makes it a lookup source. The panel asks for its key column and
  key field. A lookup without a key is incomplete: the label shows a problem and does not
  print.
- **Make driving source** changes the roles: the old driving source becomes a lookup and
  needs a key.
- The record count, the record selector, preview and preflight follow the driving source.
  Record selection (#250) selects rows of the driving source.
- Removing the driving source leaves a label with one record. Removing a source that is the
  key of other lookups asks first, as for fields.

### Existing files

- A file with one source: it is the driving source. Nothing changes.
- A file with several sources (possible before #249): the first is the driving source; the
  others are lookups without a key. They show a problem until the user chooses keys.

## Consequences

- The row-by-row combination of sources is gone.
- A label can combine a list of items with a product table without preparing a joined CSV.
- With prompted fields, a label can print from a scanned key without a driving source.
- A lookup with a SQL parameter can run many queries for one job. The 1,000-key limit
  keeps that bounded.
- XLSX sources (#125) get the same roles.

## Alternatives considered

- **Keep one source per label.** Simple, but users must join their tables before they
  print.
- **Joins in SQL only.** Works for one database, but not for a CSV list with a database
  table, or two CSV files.
- **A general join with several driving sources (a cross product or union).** Hard to
  explain, and rarely needed for labels.
- **Match keys as numbers when both look numeric.** `0012` and `12` would match. Text
  comparison is predictable. A value format can make keys the same if needed.
