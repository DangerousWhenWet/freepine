# ADR-0045: Print forms and record review

- Status: Accepted
- Source: Maintainer review of [the printing study](../ux/production.html) in #281
- Refines [ADR-0039](0039-print-job-model.md), [ADR-0041](0041-prompted-fields-and-forms.md)
  and [ADR-0044](0044-compact-dialogs.md)

## Context

The designer knows which information a label needs. A person printing a
label may type, choose a value, use a scanner or need no input at all.
The first study used a production line as an example. Its vocabulary
and tasks do not apply to all labels.

## Decision

Use one form definition from the label in both Print and Operator.
The designer sets the fields, captions, help, groups, order, input types,
defaults, validation, frequency and final Enter behavior in the Data panel.
Use field IDs for bindings. A caption can change without changing a binding.
Do not embed industry terms, a specific device, a fixed field count or a
sequence of business steps in the UI. Apply the input and safety rules in
ADR-0041. No field is required merely because it appeared in the study.

| Task | Selected layout | Implementation |
| --- | --- | --- |
| Print | A · Open job | Show the form first and the job controls beside it. Omit the form when there are no prompts. Keep actions and totals visible. |
| Records | A · Table first | Put selection before the proof. Give the compact issue list its own vertical scroll area. Keep it reachable by keyboard. |
| Operator | A · Three panes | Put the form, proof and job in one window. On narrow screens stack the proof and job beside the form. History preserves unfinished inputs. |
| Per label | A · Full context | Replace the current form in place. Retain job details, preview, label index, total and Stop. Use the designer's per-label fields for each step. |
| Preflight | B · By record | Show the original record number, check and result. Highlight every check other than OK and every result other than Print independently. |
| Data panel | A · Inline setup | Edit the selected field in place. Group by frequency. Match its order and selection to the form preview. |

Use text as well as color. Distinguish a zero quantity from an invalid
record that will be skipped. Distinguish both from a warning where a label
will still print. Retain the approval and skip rules from ADR-0025 and
ADR-0039. Neither a hidden warning nor a completed input bypasses them.

## Consequences

Test with unrelated designs, including one without prompts. Rename and
reorder inputs and check the preview, focus order and output bindings.
Check multiple per-label inputs, keyboard-only use, large error lists and
return from history. Exercise the three window sizes in ADR-0044.

The alternatives remain in the offline study. The maintainer preferred
visible job context over collapsed settings and the complete preflight
table over a list of exceptions. A separate field detail pane made it
harder to tell which field was being edited. Track implementation under
#237, #239 and #251.
