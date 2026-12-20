# Agent instructions

This file is for coding agents (Claude Code, Codex). `CLAUDE.md` imports it.

## Project

Freepine: an open-source desktop label designer and printing tool. Read
[`README.md`](README.md) and [`docs/adr/`](docs/adr/README.md) first.

- ADRs in `docs/adr/` are the current decisions. They can change: propose a new ADR
  that supersedes the old one. Do not treat them as fixed.
- `docs/handoff/` is the frozen record of the first design interview. It contains
  proposals, not commitments.
- The `.fpine` format version stays 1 until the first release (ADR-0016).
- The program's name in the UI, dialogs and messages is "Freepine" (ADR-0046). Use `freepine`
  only for the command, the repository, the package and the file-format identifiers.

## Tooling

- Python 3.13. Use `pip` and a virtual environment (`python3.13 -m venv .venv`). Do not use uv.
- License: Apache-2.0.
- Setup and commands: [`docs/development.md`](docs/development.md).
- Before a merge, all must pass: `.venv/bin/pytest -n auto --dist loadgroup`,
  `.venv/bin/ruff check .`, `.venv/bin/ruff format --check .`
- Do not add GPL or AGPL dependencies to the shipped program. Use PySide6 (LGPL), not
  PyQt6. PyMuPDF (AGPL) is allowed in tests only.
- Ask the maintainer about any question on licences or redistributable files.

## Version control and tracking

- Host: the maintainer's Gitea server (`origin`). Its address, the `tea` flags and
  other local details are in `AGENTS.local.md`. That file is not in git: read it if it
  exists, and ask the maintainer if it does not.
- Work is tracked in Gitea issues and milestones. Use `tea` with the flags from
  `AGENTS.local.md`.
- Tracked files must not name the maintainer's hosts, addresses, ports, server layout,
  hypervisor, private CA or hardware serial numbers. A public mirror shows them. Put
  such details in `AGENTS.local.md`. Grep new text for them before each commit.
- Commit as `Jeremy Bechen <jbechen@protonmail.com>`. No other name or email can go
  into the history.
- Merges in the Gitea web UI use the templates in `.gitea/default_merge_message/`.
  Without them, Gitea adds a `Reviewed-on:` line with the server address.
- Usually one branch and one PR per issue. Small or closely related issues can share
  one PR, for example visual polish or two bugs in the same function. The PR
  description has a `Closes #N` line for each issue.
- Run all tests before a merge. Merge only tested work: the local checks and the Gitea
  CI check `CI / test (pull_request)` must both pass.
- Doc-only changes can go directly to `main`.
- Commit messages: brief, one sentence. No `Co-Authored-By` or other agent trailers.
  This rule applies even if your tools add a trailer by default.
- Issue and PR numbers share one sequence.

### What agents can do without asking

- Create branches, commit and push branches.
- Open PRs, and merge their own PRs when the checks pass (see "Merge a PR").
- Create, edit, label, comment on and close issues. Set milestones.
- Commit doc-only changes directly to `main`.

### Ask the maintainer first

- Push, move or delete a tag. A `v*` tag starts the release workflow and makes a
  draft release.
- Rewrite history or force push. Force push is off.
- Change Gitea settings: Actions variables and secrets, branch protection, runners,
  mirrors, new repositories.
- Change the maintainer's servers or CI runners. Write the steps for the maintainer
  instead.
- Download files.

### Merge a PR

1. Run the local checks. If you pipe pytest output, use `set -o pipefail`, or a failure
   can be hidden.
2. Gitea CI runs only on PRs and on pushes to `main`, not on branch pushes. Open the PR
   to start CI.
3. Wait until the combined commit status is `success`
   (`tea api ... /repos/<owner>/<repo>/commits/<sha>/status`). It includes every job
   that ran for the PR, not only the required check.
4. If `main` moved, do not update the branch and run CI again only for that. Update it
   only when Gitea reports a conflict, or when `main` changed the same code. CI on
   `main` runs after each merge: if it fails, fix it first, before other work.
5. Merge with `tea pr merge ... --style merge --title "Merge PR #N: <PR title>" N`.
6. Make sure that the merge message has no `Reviewed-on:` line and no host name.
7. Delete the branch. Make sure that `Closes #N` closed the issue.

### More than one agent

- Each agent works in its own clone or `git worktree`. Do not share a working tree:
  a branch switch by one agent changes the files of the other.
- All agents use the maintainer's Gitea account, so Gitea cannot tell them apart.
  - Codex branches start with `codex/`, for example `codex/191-large-runs`.
  - Before you start an issue, comment "Taken by <agent>" on it. Do not start an issue
    that another agent took.
- Keep changes to shared files small: `pyproject.toml`, `tests/`,
  `docs/development.md`, `.gitea/workflows/ci.yml`, `AGENTS.md`.

## Testing and local machines

- Tests must never touch the real OS keyring.
- When you run the program by hand, set `FREEPINE_DATA_DIR` to a scratch folder.
- Stop only the processes and containers that you started.
- Synthetic UI tests must send mouse compatibility events after pointer events. Konva
  listens to `window` mouse events.
- No printer hardware tests in CI. Do not plan test prints unless the maintainer says a
  printer is available.
- Never read `~/.config/tea/config.yml`.
- Never ask for, or print, tokens, the signing card PIN, or minisign keys or
  passphrases.

## CI and releases

- All builds, tests and signing run on the maintainer's own Gitea Actions runners. Do
  not propose hosted CI or cloud signing.
- Release steps: [`docs/release.md`](docs/release.md). Runner setup:
  [`docs/ci-setup.md`](docs/ci-setup.md).

## Writing style

Docs use plain technical English, close to Simplified Technical English: short
sentences, one idea each, active voice, no filler or marketing words.
