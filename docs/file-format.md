# The `.fpine` file format

This page describes format version 1. The decision and its reasons are in
[ADR-0015](adr/0015-document-file-format.md). The model code is
`src/freepine/document/model.py`; it is the authority when this page and the code differ.

## Container

A `.fpine` file is a ZIP file with these entries:

| Entry | Contents |
| --- | --- |
| `mimetype` | First entry, stored uncompressed: `application/vnd.freepine+zip` |
| `document.json` | The design |
| `assets/<sha256>.<ext>` | Images, SVG files and fonts. `<ext>` is `png`, `jpg`, `svg`, `ttf` or `otf`. |
| `thumbnail.png` | Optional preview. Never read. |

freepine ignores other entries and does not write them back.

## `document.json`

Units: millimetres for lengths, degrees for angles, points for font sizes.

```json
{
  "format": "freepine",
  "format_version": 1,
  "document_id": "2f7c0a3e-1b2d-4c5e-8f90-123456789abc",
  "media": {
    "name": "",
    "kind": "roll",
    "width": 62.0,
    "height": 29.0,
    "corner_radius": 0.0,
    "columns": 1,
    "margin_left": 0.0,
    "margin_top": 0.0,
    "pitch_x": 62.0,
    "pitch_y": 29.0,
    "slot_order": "rows"
  },
  "sources": [],
  "variables": [],
  "elements": [],
  "assets": [],
  "guides": {
    "vertical": [],
    "horizontal": []
  },
  "include_fonts": false,
  "fonts": []
}
```

| Key | Contents |
| --- | --- |
| `document_id` | A random UUID made when the label is created (ADR-0036). It never changes, also not on Save. A file without one gets one when it is opened and keeps it from the next save. The state file names it |
| `media` | The label stock (ADR-0017). See [Media](#media) |
| `sources` | Data sources. `"type": "csv"`: `path` (relative to the document), `absolute_path`, `encoding`, `delimiter`, `has_header`. `"type": "xlsx"` (ADR-0052), a sheet of an Excel file: `path`, `absolute_path`, `sheet` (its name) and `has_header`. `"type": "sql"` (ADR-0028): `driver` (`sqlite`, `postgresql`, `mysql`, `odbc`), `path` and `absolute_path` for SQLite only, `host`, `port`, `database`, `user`, for ODBC `odbc_driver` and `options` (more `key=value;` pairs; without a host, `database` is a DSN), `query`, `parameters` (`name` and `value`, or `field`: a field ID whose value the parameter takes, without spaces at the start and the end, ADR-0037; `:name` in the query) and `row_limit` (100, 1000, 10000 or 100000). The password is never stored. Any source can have `lookup` (ADR-0037): `key_column`, `key_field` (a field ID) and `ignore_case`. A source without `lookup` drives the records; at most one source has none. A lookup gives each record the first row whose key column equals the key field's value, compared as text without spaces at the start and the end. A lookup without `key_column` or `key_field` is incomplete, and the label does not print. A lookup whose query has `field` parameters needs no key: it runs once for each set of values in a job, at most 1,000, and uses the first row. A driving source can take prompted fields: its records then come from the values of the print form. Lookups cannot depend on each other in a cycle. A file with several sources and no `lookup` keys opens with the first source driving and the others as lookups without a key |
| `variables` | `id`, `name`, `provisional` value, and optionally `source` and `column` (set together), or a `counter` (ADR-0026): `start`, `step` and `digits` (zero padding). The next number is in the [state file](#state-file). A file from before ADR-0036 can have `next`: it becomes the first `next` event of the state file, and the next save leaves it out. A counter has no source. A variable that is not a counter can have a `format` (ADR-0027): `{"kind": "text", "case": "as_is" | "upper" | "lower"}`, `{"kind": "number", "decimals": 0-6, "thousands": "" | "," | "." | " "}` or `{"kind": "date", "pattern": ...}`. The pattern is `yyyy-mm-dd`, `dd.mm.yyyy`, `mm/dd/yyyy`, `dd/mm/yyyy`, `dd mmm yyyy`, or a pattern with the codes of `format_date`, such as `%d %b %Y` (ADR-0052). A variable with `clock` (`"date"` or `"time"`) has the time the print job is made as its value. It has no source and is not a counter. Only a print date can have a format, and only a date format. A variable with a `prompt` (ADR-0041) gets its value when the label prints: see [Prompts](#prompts). It has no source, counter or clock. A computed field (ADR-0040) has an `expression`, `{"text": ..., "refs": {name: field ID}}`, and no source, counter, clock or prompt. It can have a `format`. The IDs in `refs` decide which fields the names mean; computed fields cannot use each other in a cycle. A field with a source or an `expression` can have `required` (`true`, left out when not set): a record where its value is empty is not printed. It cannot depend on an input that is asked for each label |
| `elements` | Elements in stacking order, back to front |
| `assets` | `sha256`, `media_type` and original file `name` of each asset |
| `guides` | Editor guide lines in mm from the label's top-left corner: `vertical` (x positions) and `horizontal` (y positions). Not printed |
| `include_fonts` | `true`: freepine saves the font faces that the label uses in the file, when their licence permits it (ADR-0024) |
| `fonts` | The included faces: `family`, `weight`, `italic`, `asset` (SHA-256 of a `font/ttf` or `font/otf` entry in `assets`) and `variation` (the design position of a variable font: a list of `tag` and `value`; empty for a static font). freepine uses an included face only when the family is not installed |
| `print` | Optional, left out when not set (ADR-0039, ADR-0041): `quantity_field` (a field ID: each record prints as many copies as its value), `filter` (the default filter of a job: a list of `field`, `op` and `value`; `op` is `equals`, `not_equals`, `contains`, `empty` or `not_empty`, and the last two have no value), `form` (field IDs in form order; a listed field that is not prompted is skipped) `print_when_complete` (`true`: Enter in the last valid input prints) and `per_label_output` (ADR-0049, for labels with inputs that are asked for each label: `each`, the same as not set, sends each label when it is complete; `together` holds the labels and sends one job after a review). The quantity field and filter fields cannot be asked for each label |

### Prompts

A prompt (ADR-0041) has `input` (`text`, `number`, `date`, `choice` or `checkbox`), `caption`
(empty: the field name), `help`, `group`, `required` (default `true`), `default` (an expression,
ADR-0040: `text` and `refs`, a map from the names in the text to field IDs), `remember` (use the
last value entered on this computer), `remember_by` (a field ID, only with `remember`: keep one
value for each value of that field, ADR-0049) and `per_label` (ask before each label). Keys for one input
type only, left out for the others:

| Key | Input | Contents |
| --- | --- | --- |
| `min`, `max` | `number`, `date` | A decimal number, or an ISO date such as `2026-12-20`. `min` is not larger than `max` |
| `decimals` | `number` | The most decimal places, 0 to 10 |
| `max_length` | `text` | 1 to 1000. Not set: 200 |
| `pattern` | `text` | A regular expression that the whole value must match, at most 200 characters |
| `choices` | `choice` | At least one `value`, each with an optional `caption`. Values differ |
| `on_value`, `off_value` | `checkbox` | The value when checked and when not. Not set: `true` and `false`. They differ |

Prompted fields appear in the order of `print.form`, then the others in the order of `variables`.

### Media

The document holds a full copy of its media definition. `width` and `height` are the
size of one label, which is the size of the design.

| Key | Contents |
| --- | --- |
| `name` | Name of the media, for the user |
| `library_id` | ID of the library entry this copy came from: `builtin:...` for built-in media, `user:...` for the user's own. Left out when none |
| `kind` | `tape`, `roll` (die-cut or continuous) or `sheet` |
| `width`, `height` | Label size. Tape: `height` is the tape width and `width` is the label length along the tape |
| `corner_radius` | Corner radius of die-cut labels. At most half the smaller side |
| `columns` | Labels across. Tape: always 1 |
| `rows` | Sheets only: rows on the page |
| `page` | Sheets only: page `width` and `height` |
| `margin_left`, `margin_top` | Position of the first label on the sheet or across the roll |
| `pitch_x`, `pitch_y` | Distance from one label to the next (label size plus gap). Not less than the label size |
| `slot_order` | `rows` (left to right, then down) or `columns` (top to bottom, then right) |

On a sheet, all labels must fit on the page. The printable area and calibration offsets
of a printer are not part of the media: they are in printer profiles (ADR-0021).

### Elements

All elements have `type`, `id`, an optional `name`, `x`, `y` and `rotation`, and an
optional `visible_when` (an expression, ADR-0040): the element prints only when it is true.
`locked` and `do_not_print` (ADR-0042) are left out when false. A locked group locks its
children; a group that does not print leaves out its children.
`x` and `y` are the position of the element's top-left corner in its parent. The element
rotates clockwise about that corner. Coordinates of a group's children are relative to
the group.

| `type` | Other keys |
| --- | --- |
| `text` | `width`, `height`, `style` (`family`, `size`, `weight`, `italic`, `color`), `align`, `vertical_align`, `wrap`, `runs`, `shrink_min` (points; shrink to fit, ADR-0047) |
| `barcode` | `symbology` (`qr`, `datamatrix`, `pdf417`, `aztec`, `code128`, `code39`, `ean13`, `ean8`, `upca`, `upce`, `itf14`, `gs1_128`, `gs1_datamatrix` or `gs1_qr`), `data`, `module_size` (the narrow bar of 1D symbols), `quiet_zone` (in modules, default 4; 1D symbols always include the quiet zones of their standard, and this adds to them), `error_correction` (QR and Aztec: `L`, `M`, `Q` or `H`, default `M`; for Aztec 10, 23, 36 or 50 %), `allow_rectangle` (Data Matrix, default `false`), `bar_height` (1D, mm, default 10), `show_text` (1D readable line, default `true`), `wide_ratio` (Code 39 and ITF-14, 2 to 3, default 3), `data_columns` (PDF417, 0 to 30, 0 is automatic) |
| `image` | `width`, `height`, `asset` (SHA-256 of an entry in `assets`) |
| `shape` | `shape` (`rectangle`, `ellipse` or `polygon`), `width`, `height`, `corner_radius` (rectangle), `sides` (polygon, 3 to 12), `fill`, `stroke` |
| `line` | `dx`, `dy` (the end point, relative to `x`, `y` before rotation), `stroke`, `start_arrow`, `end_arrow`, `arrow_size` |
| `group` | `children` |

A text run is `{"type": "literal", "text": ...}` or `{"type": "variable", "variable": <id>}`.
A run can have a `style` with the keys it changes. Barcode `data` uses the same two part
types, without `style`. A barcode's `x` and `y` are the top-left corner of its quiet zone.

GS1 barcodes can also have `{"type": "ai", "ai": "01"}` parts (2 to 4 digits). Each AI
part starts a GS1 element string, and the parts after it, up to the next AI part, are
its value. Freepine converts some values: a GTIN-8, -12 or -13 gets leading zeros, an
SSCC or GLN without its check digit gets one, an ISO date (`2027-01-31`) becomes
`YYMMDD`, and a decimal weight gets the decimals of its AI. Without AI parts, the text
is the GS1 data, such as `(01)09501101530003(17)270131`. Other symbologies encode an
AI part as `(01)`.

A shape's `fill` has `kind` (`none`, `solid` or `hatch`), `color`, `opacity` (0 to 1) and
`hatch`: `pattern` (`lines`, `cross` or `dots`), `angle`, `spacing` and `width` (line
width or dot diameter). A `stroke` has `width` (0: no outline), `color`, `opacity` and
`pattern` (`solid`, `dashed` or `dotted`). A shape's stroke lies inside its `width` and
`height`. A line's stroke is centred on the line. An arrowhead is `arrow_size` long and as
wide.

An `image` fills its `width` and `height`. Its asset is a PNG, JPEG or SVG image. SVG is
drawn without external resources (ADR-0020).

### Canonical form

freepine writes the same text for the same document: keys in a fixed order, 2-space
indentation, numbers rounded to 4 decimal places, and no keys whose value is empty
(`null`). Two saves of an unchanged document give identical files.

## State file

Counter numbers and the print history are not in the label. They are in the state file
next to it (ADR-0036): `part-label.fpine` has `part-label.fpine-state`. It is made at the
first print of a saved label.

- UTF-8 JSON Lines. Lines are only appended. Readers ignore a last line that is not
  complete, lines that are not JSON, and event types that they do not know.
- The first line is the header:
  `{"type": "header", "format": "freepine-state", "format_version": 1, "document_id": "…"}`.
  A file with another document ID belongs to another label and is not used.
- Events: `reserve` (before a job is sent: `job`, `time`, `computer`, `user`, and
  `counters`, each with `variable`, `first`, `last` and `step`), `result` (`job`, `outcome`
  `submitted`, `voided` or `unknown`, and `error` for the last two; `unknown` means that the
  print system did not answer, so the job can print), `job` (an accepted job: `time`, `printer`, `profile`, `print_job`, `media`, `document_hash`, `records`, `copies`, `start`, `label_count`, and `labels`: for each run of copies its `record`, `copies`, `values` and `serials`),
  `test` (`time`, `printer`), `next` (`variable`, `value`: set in the Data panel) and
  `note` (`text`, and `skipped`: how many damaged lines it explains).
- A counter's next value is the largest of its start, its last `next` event and its highest
  reserved number plus the step. Reserved numbers count also when their job has no result.
- Every job of a saved label is reserved before it is sent, also without counters. A
  label without a document ID must be saved before it prints. A test print writes a
  `test` event only to a state file that exists.
- For a per-label run, the `reserve` event includes a `series` object. Its `id` is
  shared by the run. The fields `number`, `total`, `record`, `copy` and `printer`
  identify the attempted label before the printer answers. Numbering starts at 1.
  Identical copies count as one label (ADR-0048).
  A job without this object stands alone.
- A reprint has its own `reserve` with no counters and `reprint_of` (the first job's ID),
  then `result` and `job`. It prints the stored values with the current design.
  `document_hash` is the SHA-256 of the canonical `document.json` of the open label: when
  it differs, the History view says "The label changed since this job."
- The `job` events hold the printed values, which can be personal or business data. Keep
  the state file with the same care as the data sources.
- In Git, commit `*.fpine-state` to keep the history with the label, or add it to
  `.gitignore` to keep only the design.
- A writer holds `part-label.fpine-state.lock`, made with exclusive create, while it reads
  the new lines and appends. The lock is JSON with `computer`, `user`, `pid`, `time` and
  `token`, a random text of its writer.
- A lock is stale when it is more than 60 seconds older than a new file in the same folder,
  and did not change for 2 seconds. The clock of the computer does not matter. A writer
  renames the stale lock, deletes it and writes a `note`.
- A writer checks the `token` before it writes and before it deletes the lock. If the lock is
  not its own, it starts again.
- After a `reserve`, the writer reads the file again. If another `reserve` for the same
  numbers came just before its own, it reserves again with the same `job`. The last `reserve`
  of a job is the valid one. All reserved numbers stay used.
- A line that is not JSON, or an event without its fields, is damaged. Freepine warns before it
  prints numbers. The next job writes a `note` with `skipped`, so the warning comes once.
- A writer that finds a last line without an end adds the end and a `note` with `skipped: 1`.
  Such a line is harmless: its job was not sent.

## Versions

The format version is 1. Until 1.0.0, a change to the stored structure
changes version 1 directly, without a migration (ADR-0051). From 1.0.0 on,
every change increments `format_version`. freepine then converts older files when it
opens them, and always writes the newest version. It never opens a file with a newer
version than it knows.

## Readable diffs in Git

`freepine dump FILE` prints `document.json` and one line per asset. To use it for
`git diff`, add this to `.gitattributes` in your repository:

```
*.fpine diff=fpine
```

Then run once:

```sh
git config diff.fpine.textconv "freepine dump"
```
