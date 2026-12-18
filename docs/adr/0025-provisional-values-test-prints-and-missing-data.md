# ADR-0025: Provisional values, test prints and missing data

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #20
- Refines: [ADR-0005](0005-central-variables-and-live-sources.md)

## Context

A variable gets its value from a data source. When the source cannot be read, the
editor uses the variable's provisional value (ADR-0005). Before this decision, the print
dialog did not warn about provisional values or empty values: they printed as they were.
A barcode that cannot be encoded for a record printed without the barcode.

## Decision

- **Provisional values can print, after a confirmation.** The print dialog lists each
  variable that uses its provisional value, with the reason, for example: `"Part
  number" uses its provisional value "PN-0001": the source "parts" cannot be read.`
  Printing then needs **Print anyway**.
- **Empty values print blank, after a confirmation.** The print dialog lists each
  variable that is empty in a record that prints, with the record numbers, for example:
  `"Part number" is empty in records 3 and 7.` Printing then needs **Print anyway**.
- **A record whose barcode cannot be encoded is skipped.** The print dialog lists the
  barcode and the records. **Print anyway** prints the other records. A label without
  its barcode never prints. After printing, open-label says which records it skipped.
- **Test print.** The print dialog has a **Test print** button. It prints one label of
  the current record. It does not consume counter values, when counters exist (#21). It
  adds no mark to the label: on small labels, a mark covers content.

## Consequences

- Wrong data does not print without a warning, and offline test prints stay possible.
- A job can print fewer labels than the records selected. The result message says so.

## Later

- A **Required** setting for a variable, which skips a record where the value is
  empty. Not part of this decision.

## Alternatives considered

- **Block provisional values.** Safe, but it stops test prints when the source is
  offline.
- **Mark test prints.** Clear, but the mark covers content on small labels.
- **Print a label without the barcode that failed.** The label looks valid but does not
  scan.
