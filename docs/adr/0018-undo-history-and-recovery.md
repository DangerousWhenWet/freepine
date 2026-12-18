# ADR-0018: Undo history limits, typing steps and crash recovery

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #17
- Refines: [ADR-0006](0006-deep-undo-and-redo.md)

## Context

ADR-0006 asks for effectively unlimited undo and leaves open the memory limit, whether
history survives a restart, how typing becomes undo steps, and crash recovery.

A command stores only what it changes: the old and new values of the changed fields, or
a copy of a removed element. Most commands are a few hundred bytes. Removed images keep
their bytes for undo, so image edits can be large.

## Decision

### Memory ceiling

- The history has no limit on the number of steps.
- The history has a memory ceiling of 200 MB, measured as the estimated size of the undo
  and redo commands. When a new step goes over the ceiling, the oldest undo steps are
  dropped first (first in, first out) until the history fits again.

### History ends with the document

- Closing a document or the app ends its history. History is not stored in the `.olabel`
  file or anywhere else. After a restart, undo starts with an empty history.
- Saving does not clear the history. The saved point is marked, so undo past a save makes
  the document modified again.

### Typing steps

A typing burst is one undo step. A burst ends when:

- the caret moves by a click or by the arrow keys,
- the formatting changes or a field (variable) is inserted,
- the user switches between typing and deleting,
- the user pauses for about 1 second, or
- focus leaves the text.

The same rule applies to text typed on the canvas and in the Properties panel. Other panel
fields (numbers, colours) make one step per field while the field has focus. Arrow-key
nudges less than 1.5 seconds apart make one step.

### Crash recovery

- A few seconds after each change, the app writes a recovery copy of the document (a
  complete `.olabel` package) to the app data folder. It never writes over the user's
  file.
- The recovery copy records the path of the original file, if any, and the time.
- It is deleted when the document is saved, or closed with "Don't save", and when the app
  exits normally.
- At start, if recovery copies remain from a session that did not exit normally, the app
  offers to restore or discard each one. A restored document is marked modified, keeps
  its original path for Save, and starts with an empty history.

## Consequences

- Commands need a size estimate. Image commands count their bytes.
- Recovery needs a per-user app data folder, shared with the local media library
  (ADR-0017).
- The panel's current rule (one step per focus session for text) changes to typing
  bursts.
- Undo after a restart is not possible. This is accepted: it is standard behaviour.
