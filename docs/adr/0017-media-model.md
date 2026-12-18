# ADR-0017: Media model for tape, rolls and sheets

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #15
- Refines: [ADR-0001](0001-one-template-per-document.md), [ADR-0010](0010-broad-printer-support-in-phases.md), [ADR-0015](0015-document-file-format.md)

## Context

One document holds one label design (ADR-0001). The same design is printed on tape,
on die-cut rolls with one or more labels across, and on sheets of labels (ADR-0010).
Users reuse the same label stock for many designs.

## Decision

### Media is a grid of label slots

| Kind | Columns | Rows | Label length |
| --- | --- | --- | --- |
| Sheet | N | fixed | fixed |
| Roll (die-cut or continuous) | N (multi-across when N > 1) | unlimited | fixed |
| Tape | 1 | unlimited | fixed by default; "fit to content" later |

A media definition has: a name, its kind, the label width and height, the corner
radius, the number of columns, and for sheets the page size and the number of rows.
Placement on a sheet or across a roll uses the left and top margins and the horizontal
and vertical pitch (the distance from one label to the next: label size plus gap). All
lengths are in millimetres.

- Slot order is row by row (left to right, then down) by default. Column by column is an
  option of each media definition.
- A print job has a start slot and a set of skipped slots. The first UI offers "start at
  slot N" only. Because the skip set is in the model, "mark any slot as used" can come
  later without a format change.
- When a job has more labels than the free slots of a sheet, it continues on a new sheet
  at slot 1.
- Tape has a fixed label length by default: the length set in the document. A "fit to
  content" length is a later option.

The label size of the design is the slot size of its media.

### Where media definitions are stored

- **In the document.** Each document contains a full copy of its media definition, as
  it was when the document was saved. The document opens and prints the same on any
  machine, with or without that machine's library.
- **In a local media library.** open-label keeps a collection of media definitions for
  each user on the machine, in the user's application data folder. The user can save the
  media of a document to the library, and choose a library entry for a new document.
- open-label ships built-in definitions (common tapes, rolls and sheets) in the same
  format. They are read-only; the user copies one to change it.
- Each library entry has a stable ID. The copy in a document records the ID it came
  from. Changing a library entry does not change documents. The editor can show that a
  document's media differs from its library entry and offer to update the copy.

The printer's printable area and calibration offsets are not part of the media
definition. They belong to printer profiles (#25).

## Consequences

- The document model gets a media definition, and the label size comes from it. This
  changes format version 1 before the first release (ADR-0016).
- New work: the media model and its document field, the local media library with
  built-in definitions, sheet and roll imposition for print jobs, and the start-slot UI.
- Partly used sheets work from the first release ("start at slot N").

## Alternatives considered

- **Only a reference to a library entry in the document.** The document would depend on
  the library of each machine. Rejected: documents must be self-contained (ADR-0015).
- **Only a copy in the document, no library.** Every new design would need the media
  entered again. Rejected.
