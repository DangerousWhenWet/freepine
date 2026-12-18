# ADR-0023: OpenLabel makes the dots for black-only printers

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #70, test print in #70 (job PT-D600-10)
- Refines: [ADR-0019](0019-shapes-and-stacking-controls.md), [ADR-0021](0021-printer-profiles.md)

## Context

Many label printers print black dots only, at 180 to 300 dpi. Designs can have grey,
colour and opacity (ADR-0019). Before this decision, open-label sent vector PDF and the
driver turned grey into dots. On the PT-D600 with the Linux `ptouch` driver,
Ghostscript uses a coarse diagonal screen, and red came out lighter than intended. The
preview could not show the result.

A test label compared the driver's result with four methods that open-label can run
itself, at 10, 25, 50 and 75 % ink and red: a 4 x 4 and an 8 x 8 ordered (Bayer) dither,
a clustered-dot dither, and error diffusion. The clustered dots showed bands and error
diffusion showed streaks. The 8 x 8 ordered dither was the most even.

## Decision

- A printer profile can mark a printer as **black-only**. Built-in profiles do this
  for known printers; the PT-D600 is black-only.
- For a black-only printer, open-label draws each printer page itself, at the printer's
  resolution, without smoothing, and sends black and white dots only. The driver has
  nothing left to convert.
- Grey, colour and opacity become a pattern of dots: the colour's luminance, through an
  **8 x 8 ordered (Bayer) dither**. Pure black and pure white print as they are, with
  sharp edges.
- The dither pattern is aligned to the dot grid of the printer page, so touching grey
  areas join without a seam.
- The print dialog's preview shows the same dots.
- Printers that are not black-only get vector output as before: greyscale and colour
  printers do better with the original.

## Consequences

- What prints is what the preview shows, apart from the driver's page clipping, which
  the printable area (ADR-0021) already covers.
- Pixel snapping of thin lines and barcode bars (#81) builds on the same drawing step.
- The PDF for a black-only printer is an image, not vector text. Its size is small at
  these resolutions.

## Alternatives considered

- **Leave it to the driver.** Simple, but drivers differ, the result can be ugly, and
  the preview cannot show it.
- **Error diffusion.** Smoother tones in theory, but it showed streaks, and its pattern
  changes with the content around each area.
- **Clustered dots, or a 4 x 4 dither.** Clustered dots showed bands. A 4 x 4 dither has
  only 17 grey levels.
