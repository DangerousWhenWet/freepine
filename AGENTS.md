# Agent instructions

This file is for coding agents (Claude Code, Codex). `CLAUDE.md` imports it.

## Project

open-label: an open-source desktop label designer and printing tool. Read
[`README.md`](README.md) and [`docs/adr/`](docs/adr/README.md) first.

- ADRs in `docs/adr/` are the current decisions. They can change: propose a new ADR
  that supersedes the old one. Do not treat them as fixed.
- `docs/handoff/` is the frozen record of the first design interview. It contains
  proposals, not commitments.

## Tooling

- Python 3.13. Use `pip` and a virtual environment (`python3.13 -m venv .venv`). Do not use uv.
- License: Apache-2.0.
- Setup and commands: [`docs/development.md`](docs/development.md).
- Before a merge, all must pass: `.venv/bin/pytest`, `.venv/bin/ruff check .`,
  `.venv/bin/ruff format --check .`

## Version control and tracking

- Host: the maintainer's Gitea server (`origin`). Its address, the `tea` flags and
  other local details are in `AGENTS.local.md`. That file is not in git: read it if it
  exists, and ask the maintainer if it does not.
- Work is tracked in Gitea issues and milestones. Use `tea` with the flags from
  `AGENTS.local.md`.
- Tracked files must not name the maintainer's hosts, addresses, ports, server layout
  or private CA. A public mirror shows them. Put such details in `AGENTS.local.md`.
- Merges in the Gitea web UI use the templates in `.gitea/default_merge_message/`.
  Without them, Gitea adds a `Reviewed-on:` line with the server address.
- One branch and one PR per issue. The PR description says `Closes #N`.
- Run all tests before a merge. Merge only tested work: the local checks and the Gitea
  CI check `CI / test (pull_request)` must both pass.
- Doc-only changes can go directly to `main`.
- Commit messages: brief, one sentence. No `Co-Authored-By` or other agent trailers.
- Issue and PR numbers share one sequence.

## Writing style

Docs use plain technical English, close to Simplified Technical English: short
sentences, one idea each, active voice, no filler or marketing words.
