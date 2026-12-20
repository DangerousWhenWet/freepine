# ADR-0044: Compact dialogs

- Status: Accepted
- Source: #225 and the maintainer's review of [the dialog study](../ux/dialogs.html)
- Related: [ADR-0034](0034-editor-theme.md) and [ADR-0035](0035-tool-rail.md)

## Context

The maintainer compared two layouts for each of six tasks. The
[dialog audit](../ux/dialog-audit.md) records the existing screens and
the problems at small window sizes. A and B refer to each task separately.

## Decision

Use a shared title row, a body that can scroll and an action row that stays
visible. Use the editor theme roles for text, focus, spacing and actions.
Retain visible captions, keyboard navigation and the existing permission
and print checks. Restore focus to the opener on close.

| Task | Selected layout | Behavior |
| --- | --- | --- |
| New label | A · Stock browser | Keep separate Roll, Tape and Sheet buttons. Pair each name with a distinct icon. Show the selected stock, proportions and size per label. |
| Preview / PDF | B · Side controls | Give the proof the remaining width. Group resolution, smoothing and record scope on the right. Keep Close and Save PDF visible. |
| Print | A · Job summary | Keep the printer, record scope and quantity beside the proof. Keep totals and actions visible. Put Calibrate beside the area warning. |
| Data | B · Query first | Put the query above connection details. Keep Test distinct from saving a source. |
| Confirmations | A · Separated actions | Separate destructive choices from the default action. Name the affected document, fields or source. |
| Updates | A · One panel | Show check status, release notes and update preferences together. Open the same dialog from any future application settings page. |

### Calibration

Include a worked illustration of a clipped scale. Highlight the first
complete block. Show the scale reading and the measured gap separately.
Numbered marks are 1 mm apart. Each step is 0.25 mm. In the example,
the first whole block is one step after 1 mm, so the reading is 1.25 mm.
The measured gap from the tape edge to that block is 1.50 mm.
Never prefill the operator's measurements from this example. Keep both
inputs for each edge. Preserve the current calibration calculations.

### Query results

Show a live text status with a distinct color and symbol. Report the
returned row count, including a successful zero, or explain the failure.
Indicate when the configured limit truncated the result. Clear stale
results on edits and failed tests. Keep the query and connection intact.

Let the user expand, page through and collapse the returned rows without
running the query again. Keep large tables bounded. Use a page of the
existing result at a time. Keep the header visible and allow horizontal
scrolling within the table. Do not persist results in the label.
The choice of table component is an implementation detail.

### Updates

Keep a direct Check for updates command. A future Settings page should
link to that same panel. Do not duplicate preferences or build a settings
window for this purpose. Opening the panel must not start a network
request. Follow [ADR-0030](0030-packaging-installers-and-updates.md)
for opt-in checks, approval and verification.

## Consequences

Test the action row at 740 × 600, 960 × 680 and 1366 × 768. Check long
captions, errors, scaling, keyboard focus and return from secondary views.
The simple print example does not specify the full job model. Extend A
with the record and quantity rules from [ADR-0039](0039-print-job-model.md)
and the form behavior from [ADR-0041](0041-prompted-fields-and-forms.md).
Keep the form first in the focus order. Operator mode needs its own review.

## Alternatives

The study retains the quick stock picker, wide proof, preview-first print
layout, connection-first query layout, grouped actions and separate
update settings for comparison. The selected layouts are the defaults.
