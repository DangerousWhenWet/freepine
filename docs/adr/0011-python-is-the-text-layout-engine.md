# ADR-0011: Python is the text layout engine

- Status: Accepted
- Date: 2026-12-17
- Source: spike #4, [`spikes/04-text-layout/`](../../spikes/04-text-layout/README.md)
- Refines: [ADR-0008](0008-shared-physical-layout.md)

## Context

ADR-0008 requires one engine for glyph placement and line breaks in the editor, preview,
PDF and printer output. The editor canvas runs in a browser. PDF and printer output are
made in Python. Spike #4 compared the two sides with the same fonts:

- The browser and Python shape glyphs almost identically (line widths within 5 µm).
- They break lines differently (Chromium breaks `PN-` / `004217`; UAX #14 does not).
- The browser rounds line heights to whole pixels.
- Windows (WebView2) and Linux (Qt WebEngine) use different Chromium versions.

Two independent engines therefore produce different labels. One must be the only engine.

## Decision

Python computes all text layout. The browser never lays out text for display or output.

- Shaping: HarfBuzz (uharfbuzz).
- Line breaking: UAX #14 (uniseg at first), with our own tailoring where labels need it.
- Fonts: Skia `FontMgr` for system font discovery and per-character fallback, with our
  own fallback preference order.
- Output: the layout produces positioned glyphs in millimetres. Skia draws them to PDF
  (text stays text, fonts embedded as subsets) and to raster images at device resolution.
- Editor display: the canvas draws glyph outlines (paths) at the positions from Python.
  The browser caches outlines per font and glyph.
- Editing in place: the browser captures keys and IME input in a hidden input element
  and sends edits to Python. Python returns glyphs, caret stops and selection rectangles.
  The browser can move the caret between known stops without a round trip.

## Consequences

- The core lays out, previews, exports and prints without a webview: batch jobs, a future
  CLI, and tests run headless.
- The same document gives the same glyph positions on Linux and Windows, independent of
  the webview version.
- The canvas library (#5) does not need good built-in text editing. It must draw paths,
  show an overlay caret and selection, and handle transforms.
- We must build: bidirectional text (UAX #9), caret movement and hit testing (including
  inside ligatures), alignment, overflow handling, vertical metrics policy and line-break
  tailoring. These are real work items.
- Each text change needs a round trip to Python. Measured layout time is 1.4 ms for label
  text and 19 ms for a 300-character paragraph with the naive spike algorithm. Typing
  latency through the websocket still needs a measurement in the editor.
- Raster output at 180-300 dpi may need hinting for even stems at small sizes, with linear
  advances so glyph positions do not change.

## Alternatives considered

- **Browser lays out, Python follows.** Rejected: measured differences in line breaks and
  line heights, output depends on the webview version, and every PDF or print needs a
  browser.
- **CanvasKit (Skia's paragraph engine in WebAssembly) as the only engine.** Consistent
  across platforms and has a rich editing API, but every PDF, print and batch job would
  need a browser, and it adds several MB of WebAssembly. Not measured.
- **skia-python `textlayout.Paragraph` in Python.** The binding exposes no glyph
  positions, caret or hit-testing methods. Usable only if we extend the binding.
