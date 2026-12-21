# ADR-0021: Printer profiles: printable area and calibration

- Status: Accepted. The editor display is superseded by [ADR-0022](0022-printable-area-in-the-editor.md)
- Date: 2026-12-18
- Source: decision issue #25, measurements in #7
- Refines: [ADR-0008](0008-shared-physical-layout.md), [ADR-0010](0010-broad-printer-support-in-phases.md), [ADR-0017](0017-media-model.md)

## Context

The design is in millimetres and is the same for every output (ADR-0008). The media
definition is in the document (ADR-0017). The printable area and the calibration
offsets depend on the printer and its driver, so they are not in the document.

Test prints on the Brother PT-D600 with 24 mm tape (#7) showed that drivers do not
agree and do not always report the truth:

- Windows, Brother driver: reports an 18.06 mm band, centred on the tape, and 2 mm
  that cannot print at each end. The print matched the report.
- Linux, CUPS with the `ptouch` driver (PT-P700 PPD): reports no margins. In fact
  only page x 0 to 17.2 mm prints, and page x 0 lands about 3.4 mm from the tape edge.
- Both: the scale along the tape was exact.

## Decision

### A printer profile holds the printable area and an offset

A printer profile applies to one print queue on one machine and one media size. For
tape, the media size is the tape width. It holds:

- the printable rectangle on the media, in millimetres,
- an x/y offset in millimetres.

The offset moves the content when the page for the printer is built. It never changes
the design. There is no scale correction; add one later if a printer needs it.

A driver quirk is an offset. Example: the Linux `ptouch` driver needs −3.4 mm across
the tape.

### Three sources, in layers

A higher layer overrides a lower one:

1. **Driver report.** What the driver reports (for example `GetDeviceCaps` on Windows,
   the PPD imageable area on CUPS).
2. **Built-in profile.** Shipped with freepine for known printer and driver
   combinations. Matched by printer model and driver name.
3. **User values.** Entered by the user, usually from a calibration print.

When no layer has data, freepine assumes the full label prints. The print dialog
says that the printable area is unknown and offers a calibration print.

### Storage

Printer profiles are in the user's application data folder, next to the media library.
They are never in the document: a document prints correctly on any machine with that
machine's profiles. Built-in profiles are read-only, in the same format.

### Calibration print

The print dialog offers a calibration label for the chosen printer and media. It has
numbered scales at the edges. The user reads where the printed edge falls ("the edge
is at 3") and enters the values. Calipers are not needed, but exact measurements can
be entered.

### Content outside the printable area

- **Editor.** Superseded by [ADR-0022](0022-printable-area-in-the-editor.md): a
  dashed line at the edge of the printable area, on by default. (Was: the canvas can
  shade the zones that do not print, off by default.)
- **Print dialog.** A pre-print check lists the elements that are partly or fully
  outside the printable area. The user can print anyway.
- **Tape ends.** Unprintable end margins are inside the label length. freepine does
  not add tape. An option to add tape so the whole design prints can come later.

## Consequences

- New work: the printer profile model and its local storage, built-in profiles for the
  PT-D600 on Linux and Windows, reading driver reports on each platform, the
  calibration label and the dialog to enter values, the pre-print check, and the
  canvas shading.
- The print pipeline builds each page from the design, the media definition and the
  printer profile, in this order.
- A built-in profile is a claim of compatibility. Add one only after a measured test
  print (ADR-0010).

## Windows details (#89)

- `printing/gdi.py` calls the Windows print API through `ctypes`. It adds no package.
  `printing/windows.py` holds the logic, and tests run it with a stand-in on every
  platform.
- Tape: the driver's paper that is as wide as the tape, in landscape, with
  `dmPaperLength` set to the label length. Device x is then design x. Other media: the
  driver's paper of the page size. A paper turned by 90 degrees is used only when no
  paper has the page's own orientation. Without one, a custom size (`DMPAPER_USER`), and
  the print dialog says so. For a roll, the custom size has the label's width across the
  print head, in portrait. Landscape turned wide labels on a roll printer (#384).
- The identity has the driver name as the model: Windows names no model.
- Each page is a Skia bitmap at the device resolution, sent with `StretchDIBits` in bands
  of 256 rows. The bitmap covers the physical page and starts at
  (-PHYSICALOFFSETX, -PHYSICALOFFSETY). Black-only printers get the dithered dots of
  ADR-0023; bands start on the dot grid.
- The dots go to the driver as a 1-bit bitmap (#369). The Brother PT-D600 driver
  halftones a 24-bit bitmap, also when it has only black and white pixels, and puts stray
  dots in the white areas. A test strip on the printer showed this. Monochrome, no-ICM
  and line-art settings in the DEVMODE did not help. 1-bit bitmaps and filled rectangles
  printed clean.
- CI prints an A4 sheet to "Microsoft Print to PDF" on the Windows runner and checks the
  PDF.

## Alternatives considered

- **Trust the driver only.** The Linux `ptouch` driver reports no margins and loses
  part of the page. Rejected.
- **Store offsets in the document.** A document would print wrong on another machine
  or printer. Rejected by ADR-0017.
- **A special code path for each driver quirk.** The Linux quirk is a plain offset, so
  one mechanism covers it. Rejected.
