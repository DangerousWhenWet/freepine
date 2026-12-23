# ADR-0051: 0.x releases are pre-releases, and 1.0.0 freezes the file format

- Status: Accepted
- Date: 2026-12-23
- Supersedes: [ADR-0016](0016-format-version-1-until-first-release.md)
- Refines: [ADR-0015](0015-document-file-format.md),
  [ADR-0030](0030-packaging-installers-and-updates.md) and
  [ADR-0032](0032-windows-build-runner.md)

## Context

ADR-0016 keeps the format version at 1 "until the first release". It does not say which
version that is. Tables, Excel sources and images chosen by data come after 0.1.0, and they
change the file.

The release workflow accepts the self-signed test certificate only for a tag with a suffix,
such as `v0.1.0rc2`. The Certum card is not here yet, so it refuses `v0.1.0`.

## Decision

- A version below 1.0.0 is a pre-release, with or without a suffix.
- **Format.** Until 1.0.0, `format_version` stays 1, and a change to the stored structure
  changes version 1 directly. The example files in `tests/data/format/v1/` are regenerated.
  1.0.0 freezes version 1. From then on, ADR-0015 applies: every change increments the
  version and adds a migration, and old example files are never changed.
- If it costs little, a 0.x change keeps older files readable, for example with an optional
  key. The release notes say when older files do not open.
- **Windows signature.** A 0.x release can have the self-signed test certificate. A plain
  version from 1.0.0 on needs a trusted one.
- **Checksum signature.** Every plain version, also 0.x, needs the minisign signature.
- **Publishing.** Gitea and GitHub show a 0.x release as a pre-release.
- **Update check.** A 0.x version offers a newer 0.x version without **Include
  pre-releases**. It offers versions with a suffix only with that setting, or when the
  current version has a suffix.

## Consequences

- A label saved with one 0.x version can fail to open in a later one. The README and the
  release notes say so.
- An older 0.x version can refuse a file from a newer one with a general error, because both
  files have version 1.
- With the test certificate, Windows shows a warning, and the updater on Windows refuses the
  installer. Users download it by hand until a release has a trusted signature.

## Alternatives considered

- **Freeze the format at 0.1.0.** Safe for files, but each large 0.x feature then needs a
  migration for a format that is still in design.
- **Publish only release candidates until the card arrives.** No rule changes, but the
  0.1.0 release then depends on a delivery.
