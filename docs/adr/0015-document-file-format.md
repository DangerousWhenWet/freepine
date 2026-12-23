# ADR-0015: Document file format

- Status: Accepted (amended by [ADR-0016](0016-format-version-1-until-first-release.md))
- Date: 2026-12-17
- Source: decision issue #16
- Refines: [ADR-0001](0001-one-template-per-document.md), [ADR-0005](0005-central-variables-and-live-sources.md), [ADR-0009](0009-hybrid-fonts.md)

## Context

One file holds one label design (ADR-0001). A design can contain images, imported SVG and
embedded fonts (ADR-0009). It keeps references to data sources and refreshes them on open
(ADR-0005). Files are sent to other people and machines, and kept in version control.
A design file must never contain secrets such as database passwords.

## Decision

### Container

A document is one ZIP file with the extension `.fpine`.

| Entry | Contents |
| --- | --- |
| `mimetype` | First entry, stored uncompressed: `application/vnd.freepine+zip`. Lets tools identify the file without parsing it, as in ODF and EPUB. |
| `document.json` | The design: page and label geometry, elements, variables, data source references, counter definitions. |
| `assets/<sha256>.<ext>` | Images, SVG files and embedded fonts. The name is the content hash, so the same file is stored once. |
| `thumbnail.png` | Optional preview for file browsers. Never read as input. |

`document.json` lists each asset with its hash, media type, original file name and, for
fonts, the embedding permission (ADR-0009). Entries that are not in this table are
ignored on read and dropped on save.

### `document.json`

- UTF-8 JSON. Top level: `"format": "freepine"` and `"format_version": <integer>`.
- Units: millimetres for lengths, degrees for angles, points for font sizes.
- Elements have stable IDs that never change after creation. Children are stored in their
  parent; sibling order is stacking order. Geometry is parent-relative (ADR-0013: no skew,
  groups have scale 1).
- Canonical output, so that a small change gives a small diff: fixed key order, 2-space
  indentation, one property per line, numbers rounded to 0.0001 mm, no timestamps or
  machine-specific values that change on every save.

### Versions and migrations

- `format_version` is one integer. Every change to the stored structure increments it.
- The application contains one migration per step (N to N+1) and applies them in order
  when it opens an older file. It always writes the newest version.
- A file with a newer `format_version` than the application knows is not opened for
  editing. The message names the version that is needed.
- Migrations have tests with stored example files of every old version.

### Data sources and credentials

The file stores what to fetch, never how to authenticate:

- File sources (CSV, XLSX): the path relative to the document when possible, and the
  absolute path as a fallback. Sheet name, dialect and column settings.
- On Windows, looking for a file on a server connects to it and can send the login of the user.
  Freepine asks before it looks in a network folder that a label names, for data files and
  image folders, and keeps the answer on this computer (#419). There is no question for the
  shared folder of the label itself, or for a file that the user links.
- SQL sources: a **connection reference** (a stable connection ID and a display name), the
  query text and its parameters. Host, database and user belong to the connection, not to
  the document.
- Connections are defined once per user and machine, outside any document. Their secrets
  live in the operating system's credential store (Windows Credential Manager, macOS
  Keychain, Secret Service or KWallet on Linux), through the `keyring` package. The user
  enters a password once per machine, not once per print.
- Connections that need no stored secret also work: integrated or Kerberos login, ODBC
  data source names configured in the OS, PostgreSQL `.pgpass` and similar.
- A document whose connection is not configured on this machine opens normally, with
  provisional values (ADR-0005). The editor asks the user to set up that connection once.
- Details (trust before running SQL from a received file, shared machines, connection
  export) are decided in #22.

Counter state (the next serial number) is not stored in the document. Where it lives is
decided in #21.

### Writing and reading

- Save writes a temporary file in the same folder and renames it over the old file, so a
  crash never leaves a half-written document.
- Reading checks entry names (no absolute paths, no `..`), entry count and uncompressed
  sizes before extracting anything, and validates `document.json` against the model.

### Diffs and version control

A ZIP file is binary, so `git diff` does not show changes by itself. The application
provides a command that prints a document as canonical text:

```sh
freepine dump label.fpine   # document.json, then one line per asset: hash, type, size, name
```

Git uses it through a text conversion driver, documented in the user guide:

```
# .gitattributes
*.fpine diff=fpine

# git config
git config diff.fpine.textconv "freepine dump"
```

Because the JSON is canonical, the diff shows only what changed: a moved element is a
changed `x` and `y`; a replaced image is a changed hash.

## Consequences

- A design travels as one file, including its images and permitted fonts.
- The file is safe to send: it contains no passwords. Opening it on another machine needs
  a one-time connection setup, not a password per print.
- Version control works with readable diffs after a one-time Git setup. Merging two
  branches that changed the same `.fpine` file still needs a manual step.
- The model code must write canonical JSON and keep IDs stable.
- New work items: the `dump` command, the connection store (#22), migration tests.

## Alternatives considered

- **One JSON file with assets embedded as base64.** Diffs work without Git setup, but an
  image or font becomes a large unreadable block, and every change to it rewrites that block.
- **A folder (`label.fpine/` with `document.json` and `assets/`).** Diffs work without Git
  setup, but a folder is easy to break when it is emailed, attached or copied. Possible
  later as an additional "save as folder" form with the same contents.
- **SQLite.** Robust, but binary, and it adds a second storage format for the same data.
- **Passwords in the document, encrypted.** The key must be somewhere: either in the
  application (then it is not secret) or with the user (then it is a password per open).
  Rejected.
