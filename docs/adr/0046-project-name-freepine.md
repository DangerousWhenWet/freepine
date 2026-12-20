# ADR-0046: Project name Freepine

- Status: Accepted
- Source: Maintainer decision, 2026-12-20, in #328
- Research: [project-name.md](../project-name.md)

## Context

The working name was OpenLabel. Registered "ASAM OpenLABEL" marks cover software
classes, and commercial label apps use the name OpenLabel. A distinct name avoids
confusion and a later dispute. No release has been published yet, so a change now
costs little.

The research and the availability checks are in [project-name.md](../project-name.md).
The maintainer's WIPO search found no conflict for Freepine.

## Decision

- The program is **Freepine**. The UI, dialogs, messages and documents use that name.
- `freepine` is the command, the Python package and project, the repository and the
  format identifier.
- Document files use the extension `.fpine`. A label's state file is `….fpine-state`.
- The document's ZIP `mimetype` is `application/vnd.freepine+zip`. The format IDs in
  `document.json` and in the state file header are `freepine` and `freepine-state`.
- Environment variables start with `FREEPINE_`, for example `FREEPINE_DATA_DIR`.
- The data folder is `freepine`. The keyring service is `Freepine`.
- No compatibility with the old names: the program does not read the old extension,
  format IDs, data folder, environment variables or keyring entries.
- The Windows installer keeps its AppId GUID. It holds no name.

## Consequences

- Files, settings and saved passwords made with the pre-release builds do not carry
  over. Testers save again, or rename and re-create them.
- The format stays version 1 until the first release ([ADR-0016](0016-format-version-1-until-first-release.md)).
- The CI images are named `freepine-ci`.

## Alternatives

- **Keep OpenLabel.** Rejected: the registered marks and the existing apps.
- **Raftmark.** Rejected: a commercial software product uses the name.
- **Read the old names for a while.** Rejected: no release used them, so there is
  nothing to carry over.
