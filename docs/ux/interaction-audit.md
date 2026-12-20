# Phase 4 • Interaction audit (#280)

I tested OpenLabel at `905bc71` with `examples/part-label.olabel`. Start with
the two keyboard issues. They can change the document or discard work.
The six issues below are open for implementation. The priority order is
my recommendation. Open a capture to inspect the original pixels.

## 1. Protect the edit

### #282 • Put initial focus on Cancel

Modify the sample label, request New, and inspect the unsaved-changes question.
Focus starts on its container. Tab lands on Don’t save. Enter there discards the
edit. Escape safely dismisses the question. Preserve the separated visual groups and
put initial keyboard focus on Cancel. Check the same pattern in source removal and
recovery. Verify Tab, Shift+Tab, Escape, focus return and the affected name.

Keyboard order and visual separation solve different problems. Keep the
red action on the left. Give Cancel explicit focus when the question opens.
The first Tab currently puts the red button one Enter away from data loss.
I did not activate it. I checked Escape on the unsaved question. The SQL
editor is persistent and ignores Escape, so it needs a separate decision
about how to retain an unfinished query.

![First Tab highlights Don't save](interaction/key-Tab-first.png)

### #283 • Limit nudges to the canvas

Select part-number-text at X = 2.00 mm and focus Preview with the keyboard. Right
Arrow moves X to 2.10 mm while focus stays on Preview. Reproduced twice with Qt
Key_Right. LabelCanvas.handleKey treats buttons as canvas targets. Keep arrows on
focused controls, maintain deliberate canvas nudges after pointer selection and
preserve tab and numeric navigation. Check undo history.

| Before Right | After Right |
| --- | --- |
| ![X is 2.00](interaction/edge.png) | ![X is 2.10](interaction/key-Right-repeat.png) |

The inspector's X field is the easiest place to see the difference.
I initially saw a similar change on the Properties tab with a scripted
DOM event. A native key moved focus to Data and left X at 2.00.
Keep that as a passing control. Test real key events before extending
the shortcut guard. Do not suppress all shortcuts when a button has focus.

## 2. Make controls readable

### #284 • Explain the target of each icon

Select the text and inspect both run removal controls. Each exposes only the close
icon. On Data, the source refresh, delete and two field deletes have no aria-label,
aria-labelledby or title. Provide distinct accessible names with the affected run,
field or source. Include the media library bookmark. Keep tooltips. Check the
accessible names as well as keyboard focus.

The Data panel has three trash cans in this example. Use names such as
“Remove source Parts” and “Delete field Description”. The existing
“Bold for run 1” is a useful precedent. This was a DOM and source
inspection. Confirm final announcements with a screen reader.

![Data panel with three delete controls](interaction/datatab.png)

### #286 • Keep controls on one line

At 960 × 680 use Qt WebEngine page zoom 1.5 with part-number-text selected. At 640
CSS px the toolbar needs 677 px in 630 px and Snap and Inspector need 35 px in 30 px
buttons. The footer needs 705 px. Preserve single-line named controls and accessible
overflow at narrow widths. Recheck at 740 px unscaled and 1366 × 768 at 150%. Page
zoom is distinct from label zoom.

| 740 × 600 at 100% | 960 × 680 at 150% |
| --- | --- |
| ![Text controls fit at 740](interaction/selected.png) | ![Toolbar wraps at 640 CSS pixels](interaction/scaleplain.png) |

At 1366 × 768 and 150%, the 911 CSS px viewport had no horizontal
overflow in the measured bars. At 640 CSS px, collapse the lower priority
quick controls first. Retain the inspector toggle and keyboard access.
Keep the full properties in the inspector. Test long file names and translated
captions before choosing the breakpoint.

## 3. Show the actual canvas mode

### #285 • Make Fit reflect the view

At 960 × 680 fit the sample, wheel-pan, then enlarge to 1366 × 768. The view stays
fixed at 285% but the Fit button stays blue. Ctrl+0 restores 500%. In
label_canvas.js panBy changes mode but setView only reports scale changes. Report
mode changes even at unchanged scale. Verify wheel and middle drag, fit again,
resize, and expose Fit state to assistive technology.

The view origin changed from y = 230.94 to 46.94 CSS px on a 184 px pan.
After resize the mode was still fixed. The Fit icon still used the primary
color. At 1:1 the same icon changed to gray. A pressed state and a shape or
background change would make the mode clearer than color alone.

| Panned, then enlarged | After Ctrl+0 |
| --- | --- |
| ![Fixed zoom after resize](interaction/wide.png) | ![Fit restored](interaction/recover.png) |

## 4. Explain Alt before a precision edit

### #287 • State both effects of the modifier

The Snap tooltip says “hold Alt to pause”. When resizing a box, Alt also
moves the opposite edge. The canvas code explicitly handles centred scaling.
Keep the geometry and explain the interaction. To move just one edge without
snap, use the Snap toggle and release Alt.

I reset the sample text to X = 2 mm, width = 38 mm before each run.
I moved the right handle left by 10 mm with the pointer helper.

| Zoom | Modifier | Final X in mm | Width in mm |
| --- | --- | ---: | ---: |
| 285% | None | 2.0000 | 27.9628 |
| 285% | Alt | 12.0372 | 17.9257 |
| 500% | None | 2.0000 | 27.9894 |
| 500% | Alt | 12.0106 | 17.9788 |

| With Alt | Without Alt |
| --- | --- |
| ![Centre stays put](interaction/handle0.png) | ![Left edge stays put](interaction/handle1.png) |

## Checks to retain

- I selected the part number with a pointer, held Alt to bypass snap and
  dragged 5 mm. X changed from 2 to 7.0186 mm. Two Undo commands after
  a subsequent resize restored X = 2 and width = 38. Treat pointer motion
  as approximate. Use the inspector for exact dimensions.
- I selected X, typed 6 and pressed Enter. The document reported 6 mm.
  The input kept focus. The control did not send the keystroke to the canvas.
- Ctrl+wheel changed the reported zoom from 285% to 341%. Ctrl+0 restored
  Fit after a pan. Preview returned focus to the button that opened it.
- At 740 × 600 the title, quick controls and footer each measured 740 px
  without horizontal overflow. At 150% page zoom the Print action still
  ended inside the viewport at x = 599 of 640 CSS px.
- Keep the existing binding color distinction. I calculated contrast from the theme's
  sRGB values. White on `#244e83` gives 8.43:1. Ink `#20344d` on white gives
  12.65:1. Muted text `#50647d` on white gives 6.07:1. The focus color
  `#3478bd` against white gives 4.60:1. These are token pairs only.
  The keyboard ring and feedback still need a human check in high contrast mode.

| Resize | Numeric entry | Scaled print |
| --- | --- | --- |
| ![Narrower text box](interaction/resize.png) | ![Typed X value](interaction/key-6_Return-number.png) | ![Print at page zoom](interaction/scaleprint.png) |

## Method and limits

The harness opened the real editor view with scratch settings, a fake
printer and Qt WebEngine offscreen. I used the canvas pointer helper with
mouse compatibility events, DOM measurements and Qt Test keystrokes.
I did not measure operator speed, use a physical scanner,
submit a print job or test OS scaling. These are inspection results from
one engine, not a user trial. Large-run responsiveness stays in #191.

[Next study • Production printing](production.html)
