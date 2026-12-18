# ADR-0006: Deep undo and redo

- Status: Accepted (refined by [ADR-0018](0018-undo-history-and-recovery.md))
- Date: 2026-12-17
- Source: design interview, [handoff decision log](../handoff/00-decisions.md)

## Decision

Use reversible commands for document edits. Aim for effectively unlimited undo during editing. A user should be able to undo a group transformation in one step. History retention, disk storage and memory limits remain open.
