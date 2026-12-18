# Spike #4: one text layout engine

Issue: jbechen/open-label#4. Date: 2026-12-17. Result: [ADR-0011](../../docs/adr/0011-python-is-the-text-layout-engine.md) (proposed).

## Question

ADR-0008 requires one engine for glyph placement and line breaks in the editor, the
preview, PDF and printer output. Which side owns text layout: Python or the browser?

## What was built

- `layout.py`: a minimal layout engine in Python. HarfBuzz (uharfbuzz) shapes each style
  run. uniseg gives UAX #14 line-break opportunities. Greedy line filling. Output:
  positioned glyphs in mm, line baselines, caret stops.
- `render.py`: draws the positioned glyphs with Skia (skia-python) to a PDF at actual size,
  to PNG at 180 dpi without anti-aliasing (PT-P300BT resolution) and at 1440 dpi, and
  writes the glyph outlines as SVG paths (what a browser canvas would draw).
- `check_pdf.py`: reads glyph IDs and origins back from the PDF and compares them with
  the layout.
- `browser_compare.py`: lays out the same text with the browser's own engine in Qt
  WebEngine (our Linux webview), with the same font files, and records line breaks,
  line widths and line positions. `compare.py` prints the differences.
- `perf.py`: layout timing.
- `cases.py`: test cases. Mixed bold and regular runs, kerning and ligatures, 6 pt and
  14 pt, Arabic (RTL), Devanagari.

## Results

![Rendered cases: 1440 dpi left, 180 dpi aliased right](result-sheet.png)

**Python path is self-consistent.** Every glyph in the PDF is within 0.05 µm of the
layout position (float rounding). Fonts are embedded as subsets. The PDF for six cases
is 35 KB. Ligatures, Arabic joining and Devanagari conjuncts shape correctly.

**The browser engine does not match the Python engine:**

| Case | Line breaks | Max line width difference | Line pitch (py / browser) |
| --- | --- | --- | --- |
| mixed 9 pt | **different** | - | 4.324 / 4.350 mm |
| kerning, ligatures 8 pt | same | 4.1 µm | 3.844 / 3.850 mm |
| 6 pt | same | 1.7 µm | 2.883 / 2.850 mm |
| 14 pt | same | 4.8 µm | - |
| Arabic 10 pt | same | 2.9 µm | - |
| Devanagari 10 pt | same | 3.0 µm | - |

- Widths agree closely because Chromium also shapes with HarfBuzz.
- Line breaks differ: Chromium breaks `PN-` / `004217-A`. UAX #14 (LB25) does not allow
  a break between a hyphen and a digit, so the Python layout keeps the part number
  together. Break rules differ between engines and between Chromium versions.
- Line pitch differs by up to 0.03 mm, because the browser rounds line boxes to whole
  CSS pixels. At normal zoom the rounding is larger (measured at 20 px/mm).
- Windows uses WebView2 and Linux uses Qt WebEngine. They ship different Chromium
  versions, so browser layout can also differ between platforms.

**Python layout is fast enough** (naive algorithm, reshapes each candidate line):

| Work | Time |
| --- | --- |
| 25-character label text, one layout | 1.4 ms |
| 301-character paragraph, one layout | 19 ms |
| 1000 records of the label text | 1.4 s |

Shaping each run once and summing cluster advances removes most of the reshaping.

**Font discovery and fallback:** Skia `FontMgr` lists system fonts (fontconfig on Linux,
DirectWrite on Windows) and finds a fallback font per character. On this machine it
picked DejaVu Sans for Arabic and FreeSans for Devanagari, not Noto. We need our own
fallback preference order to get the same result on every machine.

**180 dpi output:** 6 pt text is legible but stem widths vary between 1 and 2 dots
(no hinting). Hinting for raster output only, with linear advances, can improve this
without moving glyphs. Follow-up for the printing work.

![6 pt at 180 dpi, enlarged 6x](result-6pt-180dpi.png)

## Not tested

- Mixed-direction text (UAX #9 bidi). The spike lays out one direction per run and does
  not align RTL paragraphs to the right. python-bidi (LGPL) or our own UAX #9 code are
  candidates.
- In-place editing: caret movement, selection, hit testing, IME. The spike only outputs
  caret stops per glyph cluster (ligatures need sub-cluster carets).
- Round-trip latency of a keystroke through the NiceGUI websocket.
- CanvasKit (Skia's paragraph engine compiled to WebAssembly). Not measured.
- skia-python's `textlayout.Paragraph` (SkParagraph) binding: it lacks glyph positions,
  caret and hit-testing methods, so it cannot serve the editor without extending the
  binding.
- Windows.

## Run

```sh
python3.13 -m venv /tmp/spike4 && /tmp/spike4/bin/pip install -r requirements.txt
/tmp/spike4/bin/python render.py /tmp/spike4-out
/tmp/spike4/bin/python check_pdf.py /tmp/spike4-out
/tmp/spike4/bin/python compare.py /tmp/spike4-out   # after browser_compare.py
```

`browser_compare.py` needs PySide6: run it with the project venv and
`QT_QPA_PLATFORM=offscreen`. It reads `cases_browser.json`, which this command writes:

```sh
/tmp/spike4/bin/python -c "import json; from cases import CASES; json.dump({n: {'width': w, 'runs': [{'text': r.text, 'font': r.style.font_path, 'size': r.style.size_pt, 'dir': r.style.direction} for r in runs]} for n, (runs, w) in CASES.items()}, open('/tmp/spike4-out/cases_browser.json', 'w'), ensure_ascii=False)"
QT_QPA_PLATFORM=offscreen ../../.venv/bin/python browser_compare.py /tmp/spike4-out
```

Fonts are Debian paths (`fonts-noto-core`, `fonts-dejavu-core`); edit `cases.py` elsewhere.
