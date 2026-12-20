# Editor design studies

Open the HTML files locally in a browser. The studies run offline.
Keep the PNG files beside the Compact study.

- [First audit](editor-audit.html) records the editor at commit `4ed4485`.
  It includes the original Studio recommendation and 23 captures.
- [Compact study](compact.html) follows the maintainer's preference for Compact.
  It compares three control layouts. The label comes from two screenshots.
  The mockup does not edit documents or submit print jobs.

The studies include alternatives. See the [ADRs](../adr/README.md) for accepted decisions.

## Interaction and production studies (#280 and #281)

Read the [illustrated interaction audit](interaction-audit.md) for the
keyboard, canvas and scaling findings. Keep the `interaction` folder beside it.

Open the [production printing comparison](production.html) locally.
Use [the review guide](production-review.md) for sample inputs and the
layout trade-offs. The study runs without a printer. Copy your review
before closing the page. The selected layouts are in
[ADR-0045](../adr/0045-print-forms.md).

## Dialog study (#225)

Read the [dialog audit](dialog-audit.md) and open the
[interactive comparison](dialogs.html). Keep the `dialogs` and `workspace`
folders beside it. The study includes 26 original captures and six tasks.
Each task starts on the layout selected in [ADR-0044](../adr/0044-compact-dialogs.md).
The update scenarios for #156 run offline and simulate all checks.

## Workspace study (#212)

Open [the interactive study](workspace.html) locally. Keep the `workspace`
folder beside the HTML file. The inspector gallery shows the controls
from [ADR-0034](../adr/0034-editor-theme.md). The captures were made during
development. The footer in the comparison images shows the earlier checkout.

Use the same selection and record as you switch layouts. Start at 1366 × 768.
Repeat at 960 × 680. Compare each layout with the current editor.

1. Find the command to add a QR code. Check which commands look unavailable.
2. Select the QR code. Check its handles against the tape and rulers.
3. Switch records. Open Data. Hide and restore the inspector with F4.
4. Zoom in, fit the label again and find Preview. Check the footer for the version.

| Layout | Canvas at 960 × 680 | Question |
| --- | --- | --- |
| A · Command bar | 660 × 571 | Can you find the common tools in one row? |
| B · Tool rail | 606 × 571 | Does the separate tool column justify losing 54 pixels of width? |
| C · Menus | 660 × 610 | Is the extra height worth opening a menu to insert an element? |

The maintainer selected [B · Tool rail](../adr/0035-tool-rail.md). Open and reset the study to
see the target layout. Keep the 54 px rail fixed as the selection changes.
Keep record navigation below the canvas. Compare the running editor with
B at both sizes before accepting layout changes.

The study simulates two records. Inspector images are static. Preview
and Print do not produce output.

## Compare the original inspector layouts

Start with A at 1366 × 768. Repeat with B and C. Check each at 960 × 680.

1. Find the width, height and rotation of the selected text.
2. Locate the literal prefix and the field that follows it. Find the font size.
3. Open Data. Switch records. Check the part number and description.
4. Hide and reopen the inspector. Return to Properties.

Compare how often the eye must move between the label and the controls.
Check which commands require scrolling. The small viewport is a layout
proposal. It does not measure the current application's response to resizing.

## Tracking

Use the Editor UX and visual design milestone. See #194. Give each issue one
observable outcome, a test case and one pull request. Record design decisions
in a planning issue. Link the implementation issues from it.

| Issue | Acceptance check |
| --- | --- |
| #195 Restore access to Properties and Data in narrow windows | At 960, 1023 and 1024 CSS pixels, reopen both tabs with the keyboard and pointer. Preserve the selection. |
| #196 Keep Preview actions in view | At 740 × 600, reach Close and Save PDF without horizontal scrolling. |
| #197 Focus the new text literal | Add text, type M3 × 8 without another click and undo the change. |
| #198 Improve header contrast | Check normal text against its background at 4.5:1 or above. |
| #199 Show text overflow | Explain when a run exceeds its box. Distinguish this from the printable area. Keep the indicator off printed output. |
| #200 Identify provisional data beside the record selector | Open the example without its CSV. Restore the file and refresh. Check that the warning clears. |

The text inspector uses Compact B (#201). Put content and typography before position and size.
Compare the same document at both sizes. Check keyboard order and mixed
literal and variable runs. Keep direct editing of mixed runs separate from
initial focus on a new literal. See [ADR-0004](../adr/0004-direct-editing-and-persistent-properties-panel.md).

## Compact B text inspector (#201)

These captures show the first record of `examples/part-label.olabel` in Qt
WebEngine. Select the part number to compare its literal prefix and linked
field. Both versions include the Inspector button from #195.

| Window | Previous inspector | Compact B |
| --- | --- | --- |
| 1366 × 768 | [Before](text-inspector/before1366.png) | [After](text-inspector/after1366.png) |
| 960 × 680 | [Before](text-inspector/before960.png) | [After](text-inspector/after960.png) |

The linked field has a blue background and the label Field. Its value comes
from the current record. The first controls edit the content. Typography
follows. Position and size come next. At 960 × 680, scroll to see Name and ID.
