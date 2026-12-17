# Rendering, printing and next session

## Confirmed architecture

One editable template can generate many rendered instances. Resolve the selected data and fonts, lay out each instance in physical units, and generate a vector scene. Preview, PDF and printer output share the resulting geometry. The scene is derived from the editable document. Keep editor handles and guides out of production output.

Use one authoritative layout engine for glyph placement, measurement and line breaks. System fonts are the default. Support authorized embedding and visible substitution. On a second machine with a missing font, allow editing, identify affected text and require acknowledgement before printing a substitute. PDF subsetting and embedding in an editable document need separate policy checks.

Start with system printer drivers on Windows and Linux. Plan for direct thermal languages later. Include continuous rolls, die-cut rolls and sheets. A sheet layout repeats instances of one design.

## Proposed print job flow

1. Query printer capabilities, resolution, stock sizes and printable margins. Flag missing information.
2. Select records, copies, orientation, stock and starting position. Preview counter values without advancing persistent state.
3. Resolve values for each instance. Check missing fields, substituted fonts, overflow, clipping and barcode dimensions before submission.
4. Place instances on the media. Preserve physical dimensions and avoid automatic fit-to-page scaling. Convert millimeters to dots using mm × DPI / 25.4. Quantize barcode modules consistently and recheck the final extent.
5. Send supported vector output or rasterize at device resolution. Consider per-printer and media calibration profiles so offsets do not contaminate the template.
6. Distinguish driver acceptance from confirmed physical output. Agree on retry semantics before implementing persistent serial allocation.

## Proposed verification

- Compare a known-size rectangle and baseline positions in preview, PDF and measured output on a thermal roll and a sheet printer.
- Test 203, 300 and 600 DPI targets. Scan printed symbols and compare decoded payloads with the selected records.
- Open a saved template on Debian and Windows with and without its font. Check wrapping, substitution warnings and overflow.
- Simulate an unavailable data source, exhausted sheet, cancelled batch and an uncertain printer result. Document how counters behave in each case.

## Interview handoff

The last approved decision was driver-first printing followed by optional native adapters. Begin with a sheet of 30 labels where slots 1–4 and 7 are used. Should the operator be able to mark arbitrary used slots? Determine fill order, margins, pitch, gaps and spillover to the next sheet. Then cover roll setup, calibration and serial retry rules.

Future checkpoints include persistence and migrations, font and rendering libraries, packaging, testing, license selection, automation and release milestones. A useful first prototype would take one bound mixed-format text box and one barcode through CSV refresh, preview and actual-size PDF output. This is a suggested experiment.
