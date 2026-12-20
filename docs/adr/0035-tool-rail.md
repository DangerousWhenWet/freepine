# ADR-0035: Tool rail workspace

- Status: Accepted
- Source: #194 and #212
- Reference: [Workspace study, layout B](../ux/workspace.html)

## Context

The maintainer chose B after comparing three layouts with the same label
and inspector. Creation tools stay in place when the selection changes.
The contextual toolbar can then show controls for the selected element.

## Decision

Use the study as the visual reference. Match its spacing, icons, grouping
and states at 1366 × 768 and 960 × 680.

- Keep File, Save, Undo, Redo, the document name, Preview / PDF and Print
  in the navy header. Give normal text at least 4.5:1 contrast.
- Use a fixed 54 px rail on the left. Group Select, then Text, Code,
  Image and Shape, then Arrange and Data.
- Show common selection controls in the second row. Keep Snap, Grid and
  Inspector on the right. Use the same commands as the inspector.
- Keep the [Compact B inspector](0034-editor-theme.md) on the right.
  Preserve the selection when the user toggles it with F4.
- Show media, selection, record navigation, zoom and build identity in
  the footer. Keep the record warning beside the record controls.

Extend the shared theme with roles for workspace surfaces and states.
Keep editor colors out of label content and output. Preserve keyboard
access and visible focus. Keep existing commands available even if the
study omits them.

## Consequences

The rail uses 54 px of canvas width. With the inspector open, the study
leaves 1012 × 659 px at the larger size and 606 × 571 px at the smaller
size, including rulers. Compare captures with the same sample and zoom.
Check reachability and focus in the running editor.

## Alternatives

A keeps more width but moves some commands into More at 960 px.
C adds 39 px of height but hides the creation tools in menus.
