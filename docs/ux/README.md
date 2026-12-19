# Editor design studies

Open the HTML files locally in a browser. The studies run offline.
Keep the PNG files beside the Compact study.

- [First audit](editor-audit.html) records the editor at commit `4ed4485`.
  It includes the original Studio recommendation and 23 captures.
- [Compact study](compact.html) follows the maintainer's preference for Compact.
  It compares three control layouts. The label comes from two screenshots.
  The mockup does not edit documents or submit print jobs.

These studies are proposals. See the [ADRs](../adr/README.md) for accepted decisions.

## Compare the layouts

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

Use Compact B for the text inspector prototype (#201). Put content and typography before position and size.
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
