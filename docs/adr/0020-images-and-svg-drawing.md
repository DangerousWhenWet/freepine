# ADR-0020: Images and SVG drawing

- Status: Proposed
- Date: 2026-12-18
- Source: issue #63
- Refines: [ADR-0003](0003-basic-shapes-and-imported-svg.md), [ADR-0008](0008-shared-physical-layout.md)

## Context

ADR-0003 imports SVG artwork as one scalable image. The editor canvas (Konva in the
browser) and the PDF and preview output (Skia) must show images the same way. Browsers
and Skia each have their own SVG renderer, and they differ in details. SVG can also refer
to other files and URLs.

## Decision

- Images are PNG, JPEG or SVG assets stored in the document (ADR-0015). An image fills
  its element box. Corner handles keep the aspect ratio; Shift frees it. Side handles
  stretch. "Restore aspect ratio" in the Properties panel resets the height.
- **Skia draws every image**, also for the editor canvas:
  - PDF, preview and print: Skia draws raster images directly, and SVG with its SVG
    module. SVG stays vector artwork in the PDF.
  - Editor canvas: raster images are shown as they are. SVG is shown as a PNG that Skia
    draws for the element's size (16 px per mm, at most 2048 px).
- **The browser never parses imported SVG.** The app serves SVG assets only as Skia PNGs.
- **SVG gets no external resources.** Skia gets no resource provider, so links to other
  files or URLs are not loaded. SVG files with entity declarations are refused.
- An SVG needs a size: `width` and `height`, or a `viewBox`.
- Limits: 32 MB a file, 50 megapixels for a raster image.

## Consequences

- The canvas, preview and print show the same SVG rendering, with Skia's SVG support
  and its limits. SVG text without fonts in the system, filters and scripts may draw
  differently from a web browser or not at all.
- At very high zoom, SVG on the canvas is a raster and can look soft. The output stays
  sharp.
