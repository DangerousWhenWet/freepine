# ADR-0036: A state file next to each label for counters and print history

- Status: Accepted
- Date: 2026-12-20
- Source: #230, format review #253
- Supersedes: the storage parts of [ADR-0026](0026-counters.md)

## Context

ADR-0026 writes the next counter values into the `.fpine` file after each accepted job.
That has three problems:

- Every print changes the label file. When labels are kept in Git, each print is a change
  to commit, and `freepine dump` diffs show print noise instead of design changes.
- Two app instances, or two computers on one shared folder, read the next value at
  different times. They can print the same number.
- A failed write after an accepted job is only a warning. After a restart, the same
  numbers print again.

There is also no record of what was printed. Production users need it for reprints and
for traceability.

The maintainer decided on 2026-12-20:

- Printing never writes the label file.
- Counters and the print history go into a separate file next to the label.
- The state file usually moves with the label (USB stick, Syncthing, Git). It must also
  work on a shared network folder where two computers print the same label at the same
  time.
- The history records each job in full.

## Decision

### The label gets a document ID

- `document.json` gets `document_id`: a random UUID, made when the label is created. It
  never changes, also not on Save.
- **Save As** always makes a new label: a new document ID and no history. To move a label
  with its history, move both files in the file manager.
- A file without `document_id` (made before this decision) gets one when it is opened. It
  is written at the next save. Until then, a print that needs the state file asks the
  user to save first.

### The state file

- Name: the label file name plus `-state`, in the same folder: `part-label.fpine` has
  `part-label.fpine-state`. It sorts next to the label.
- It is made at the first print of a saved label. An unsaved label has no state file: its
  counters stay in memory, as in ADR-0026, and it has no history.
- Format: UTF-8 JSON Lines. Each line is one JSON object, an event. Lines are only
  appended, never changed. The first line is a header:

  ```json
  {"type": "header", "format": "freepine-state", "format_version": 1, "document_id": "…"}
  ```

- `format_version` follows the rules of the label format (ADR-0015, ADR-0016). It stays 1
  until the first release.
- Readers ignore a last line that is not complete (a write that stopped). They ignore
  event types that they do not know.

### Events

| Event | Written | Contents |
| --- | --- | --- |
| `reserve` | before a job is sent | job ID, time, computer name, user name, and for each counter: variable ID, first and last number, step |
| `result` | after the print system answered, or did not answer in time | job ID, `submitted`, `voided` or `unknown`, the error text for the last two |
| `job` | with `result: submitted` | printer, printer profile, media, document hash, record numbers, copies, and for each label the resolved values and serial numbers |
| `test` | after a test print | time, printer; no numbers (ADR-0025) |
| `next` | when the user sets a counter in the Data panel | variable ID, new next value |

The document hash is the SHA-256 of the canonical `document.json` at print time. Events
that a later version adds (for example counter resets) are new types.

### Numbers

- The label keeps each counter's start, step and digits. `next` leaves the label model.
- The next value of a counter is computed from the state file: the larger of the start
  value, the last `next` event, and the last reserved number plus the step. Reserved
  numbers count also when their job has no `result`.
- A job reserves its numbers **before** it is sent:
  1. Take the lock (below), read the new lines of the state file, and compute the next
     values.
  2. Append the `reserve` event, flush it to disk, and release the lock.
  3. Send the job. Append `result` and, for an accepted job, `job`.
- If step 2 fails, the job is not sent. The dialog shows the error.
- A job that is not accepted gets `result: voided`. Its numbers are not used again: the
  next value never goes down (ADR-0026).
- If the app stops between `reserve` and `result`, the job's outcome is unknown. Its
  numbers stay used. The history shows the job as "unknown".
- The first number of a job stays editable in the print dialog. Numbers that were
  reserved before need **Print anyway**, as in ADR-0026.

### Lock

- A writer creates `part-label.fpine-state.lock` with exclusive create (`O_CREAT |
  O_EXCL`). It contains the computer name, the process ID, the user name and the time.
- The lock is held only while the writer reads the new lines and appends one event:
  normally less than a second.
- A writer that finds the lock retries for 10 seconds. A lock file older than 60 seconds
  is stale: it is removed, and the removal is written to the history as a note.
- The age is the difference to a new file in the same folder, not to the clock of the computer.
  The lock must also stay the same for 2 seconds (#405).
- The lock has a random token. A writer checks it before it writes and before it deletes the
  lock, and starts again when it lost the lock, for example after the computer slept.
- A writer can also sleep between that check and its write. So it reads its reservation back.
  When another writer reserved the same numbers just before it, it reserves again. When the
  user chose the first number, the job stops with a message instead.
- Readers do not lock. They read complete lines only.
- Exclusive create works on local disks and on SMB 2 or later. NFS before version 4 does
  not guarantee it. The documentation says so.

### Missing or wrong state file

- **Missing, and the label has counters:** before the first print, the print dialog asks
  "No print history found for this label (part-label.fpine-state). Numbers start at
  1001." Printing needs **Print anyway**. Then the state file is made. A label without
  counters starts a new state file without a question.
- **Another document ID:** the state file belongs to another label (for example a copy
  renamed in the file manager). The app does not use it and does not print numbers. The
  message names both IDs and the two ways out: rename the file, or choose **Start new
  history**, which renames the old file to `….fpine-state.old` first.
- **Damaged lines, and the label has counters:** used numbers can be missing. The dialog says how
  many lines are damaged and which number is next, and printing needs **Print anyway**. The next
  job writes a note, so that the same lines do not warn again. A last line that a stopped write
  left incomplete gives no warning, because its job was not sent (#406).
- **Newer `format_version`:** the app does not print numbers or write to it. It says which
  version is needed.

### Print history

- The **History** view lists the jobs of the label: time, computer, printer, records,
  number range and result: **Sent**, **Failed** or **Unknown**. "Sent" means that the print
  system took the job, not that the printer finished it. "Unknown" means that the print system
  did not answer in time, or that the app stopped before the answer: the job can print (#407).
- **Reprint** sends a job again with its stored values and serial numbers. It uses no new
  numbers and gets its own `reserve`, `result` and `job` events, marked as a reprint of
  the first job.
- A reprint uses the current design. If the document hash differs from the job's, the
  dialog says "The label changed since this job" before it prints.
- The history can hold personal or business data: the resolved values. The state file is
  stored with the same care as the data sources.

### Other parts of the program

- The print dialog, operator mode and the command line use the same state file code, in
  the print job planner (#235).
- Undo history and recovery copies no longer contain counter values.

### Git

- The development docs explain both choices: commit `*.fpine-state` to keep the history
  with the label, or add it to `.gitignore` to keep only the design in Git.
- The state file changes on each print. The label file does not.

## Consequences

- Printing does not change the label file. Diffs of labels show design changes only.
- Two instances or two computers cannot print the same number, if the shared folder
  supports exclusive create.
- A failed write before a job stops the job. A failed write after it cannot reuse
  numbers.
- A saved label gets a second file at its first print. Users who move labels by hand must
  move both files. The question for a missing state file makes a forgotten file visible.
- The state file grows with each job. A label with very large jobs can have a large file.
  Archiving old history is left for later.
- Save As starts again at the start values. To continue the numbers in a copy, the user
  sets the first number in the print dialog or the next value in the Data panel.

## Alternatives considered

- **Keep the next values in the label file (ADR-0026).** Rejected: print noise in Git, and
  duplicate numbers with two instances.
- **SQLite as the state file.** Transactions and locks are good on a local disk, but SQLite
  warns that its locking is not reliable on network file systems. The state file must
  work on a shared folder.
- **A per-user ledger in the app data folder.** Does not move with the label, and two
  computers cannot share it.
- **A shared database (PostgreSQL).** Needs a server. It can come later as another
  backend for the same events.
- **Keep a copy of each design in the state file, for exact reprints of old designs.** The
  maintainer chose the current design with a warning: simpler, and a smaller file.
- **Save As can continue the label and mark the old state file as moved.** The maintainer
  chose that Save As always makes a new label.
