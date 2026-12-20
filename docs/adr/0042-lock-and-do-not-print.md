# ADR-0042: Locked and do-not-print elements, and hiding while editing

- Status: Accepted
- Date: 2026-12-20
- Source: format review #253, layers panel #69

## Context

Three different needs are often called "lock and hide":

- An element that is easy to move by accident, such as a background frame or a logo.
- An element that is in the way while the user edits what is under it.
- An element that helps the design but must not print, such as a scan of pre-printed
  label stock to align against, or a note for other designers.

Conditional elements (ADR-0040) hide an element per record. A permanent "never print" could
be a condition that is always false, but that is hard to see and easy to break.

After the first release, a new key in the file needs a new format version (ADR-0015,
ADR-0016). The maintainer accepted these decisions on 2026-12-20.

## Decision

### Locked

- Every element has `locked`, default false. It is stored in the file, so that a designer
  can lock elements for other users of the label.
- A click on the canvas does not select a locked element: it selects the element below it.
  A selection rectangle and **Select all** leave locked elements out.
- A locked element can be selected in the layers panel (#69) and edited in the inspector.
  Then the canvas shows it as selected with a lock mark, without handles. The arrow keys do
  not move it. **Delete** removes it, because the user selected it on purpose.
- A locked group locks its children.
- **Lock** and **Unlock** are commands in the context menu, the inspector and the layers
  panel. They can be undone.

### Do not print

- Every element has `do_not_print`, default false. It is stored in the file.
- The editor shows the element with a "not printed" mark. Snapping uses it, so other
  elements can be aligned to it.
- Preview, PDF export, printing and the command line leave it out. Preflight does not check
  it.
- A group with `do_not_print` leaves out its children.
- An element prints when `do_not_print` is false and its `visible_when` (ADR-0040) is true.

### Hide while editing

- The layers panel has an eye button for each element. A hidden element is not drawn on the
  canvas and cannot be selected there.
- This is a view setting: it is not stored in the file, not part of undo, and it does not
  change printing. The preview and the output still show the element. A label opens with
  every element shown.
- The canvas shows a short note while any element is hidden ("2 elements hidden"), so that
  hidden elements are not forgotten.

### What the file stores

```json
{"type": "image", "id": "…", "locked": true, "do_not_print": true, …}
```

Both keys are left out when false.

### Details settled in the editor (#257)

- The context menu has **Lock**, **Unlock**, **Do not print** and **Print**. The inspector
  has a **Lock and print** section with **Locked** and **Do not print** checkboxes, and the
  condition (ADR-0040).
- On the canvas a locked element does not take clicks: they reach the element below. It
  is not dragged. Selected from the inspector, the layers panel or Python, it shows a dashed
  box labelled "Locked" without handles.
- An element that does not print has a dotted purple outline labelled "Not printed".
- There is no selection rectangle yet. When it comes, it leaves locked elements out.

### The layers panel (#69)

- **Layers** is the third inspector tab. It lists every element, the front first, with
  each group's children indented below it. A group can be folded.
- A click on a row selects the element. Shift or Ctrl adds it or takes it out.
- Each row has a print, a lock and an eye button. The print and lock buttons are undoable
  commands. A rule icon marks an element with a condition; its tooltip shows the condition.
- A row can be dragged onto another row. The upper half puts it in front of that row, the
  lower half behind it. The middle of a group row puts it inside the group, on top. One
  drag is one "Arrange" undo step.
- The status bar shows "N hidden while editing" and a **Show all** button. A hidden element
  leaves the selection.

## Consequences

- Two optional keys on every element, made before the format freezes.
- The canvas, the renderer and preflight check the flags. The layers panel (#69) gets lock,
  do-not-print and eye controls.
- A stock scan or a guide image can stay in the label without a risk of printing it.

## Alternatives considered

- **A stored "hidden" flag that also stops printing.** It mixes a view setting with output
  and surprises users who hide an element only to work under it.
- **Only conditions (ADR-0040) for elements that do not print.** Possible, but an always-false
  formula hides the intent.
- **Store the editor's hidden elements in the file.** Every hide would change the file and
  its diff.
