# ADR-0016: Format version 1 until the first release

- Status: Superseded by [ADR-0051](0051-0x-releases-are-pre-releases.md)
- Date: 2026-12-18
- Amends: [ADR-0015](0015-document-file-format.md) (section "Versions and migrations")

## Context

ADR-0015 increments `format_version` for every change to the stored structure and adds
one migration per step. Before the first release (milestone M5, static labels), no user
has `.fpine` files. The structure changes often in M2 to M4. A migration per change adds
code and tests that protect no real files.

## Decision

- Until the first release, `format_version` stays 1. A change to the stored structure
  changes version 1 directly, without a migration.
- The example files in `tests/data/format/v1/` are regenerated when version 1 changes.
- The first release freezes version 1. From then on, ADR-0015 applies without change:
  every change increments the version and adds a migration, and old example files are
  never changed.

## Consequences

- Files saved with development builds before the first release can stop opening after an
  update. This is accepted: there are no users yet.
- The migration code and its tests stay in place, so the rule can apply from the first
  release on.
