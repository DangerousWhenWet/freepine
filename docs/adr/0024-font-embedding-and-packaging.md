# ADR-0024: Font embedding and packaging

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #19
- Refines: [ADR-0009](0009-hybrid-fonts.md)

## Context

ADR-0009 says: use system fonts, embed where permitted, show missing fonts, and ask
before printing with a substitute. It leaves the details open. Today the generic family
`sans-serif` gives a different font on Linux and on Windows, so the same label can lay
out differently. Fonts declare what their licence permits in the `fsType` field of the
OS/2 table.

## Decision

### A default font ships with the application

- open-label ships **Noto Sans** (regular, bold, italic, bold italic) under the SIL Open
  Font License 1.1. The font files and the licence are kept apart from the Apache-2.0
  code.
- New text uses Noto Sans. The shipped family has priority over an installed family of
  the same name, so a label lays out the same on every system.
- Existing documents that name `sans-serif` keep that name.

### Editable documents do not include fonts by default

- A label has an option **Include fonts in this file**. When it is on, open-label saves
  the complete font file of every face that the label uses, except the shipped faces.
- A face is included only when its `fsType` permits it: installable (no restriction
  bits) or editable (bit 3). A face that permits only preview and print (bit 2), that
  is restricted (bit 1), or that permits bitmaps only (bit 9) is not included. The
  application says which faces it left out, and why.
- An included face is used only when no installed face of that family is found.

### PDF output embeds subsets

- A vector PDF embeds a subset of each face, with only the glyphs it uses. Preview and
  print permits this.
- Text in a face that is restricted, that permits bitmaps only, or that does not permit
  subsetting (bit 8) becomes outlines.
- Black-only printers get dots (ADR-0023), with no font in the job.

### Missing fonts are shown

- When a family that the label names is not installed, not shipped and not included,
  open-label uses the default face in its place.
- The editor marks each text element that uses a substitute. The Properties panel shows
  the family as missing. The status bar shows how many families are missing.
- The print dialog lists each missing family as a problem, so printing needs **Print
  anyway**. This is the acknowledgement that ADR-0009 requires.

## Consequences

- The application is about 2 MB larger.
- A label that uses only the shipped font, or that includes its fonts, opens and prints
  the same everywhere.
- A user can share a label with a licensed font only when the licence permits it.

## Alternatives considered

- **No shipped font.** Smaller, but the default text differs between systems.
- **Always include fonts.** Files grow by megabytes, and many fonts do not permit it.
- **Include subsets in editable files.** Smaller, but new characters typed on another
  computer would have no glyphs.
