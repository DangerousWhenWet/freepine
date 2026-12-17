# Development

## Requirements

- Python 3.13 or later.
- Git.

## Set up

```sh
git clone REPOSITORY-URL
cd open-label
python3.13 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ".[dev]"
```

On Windows, use `.venv\Scripts\pip` and `.venv\Scripts\python` instead of the `.venv/bin/` paths.

## Run the checks

Run all checks before you open a pull request:

```sh
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

To fix lint and format problems automatically:

```sh
.venv/bin/ruff check --fix .
.venv/bin/ruff format .
```

## Layout

| Path | Contents |
| --- | --- |
| `src/open_label/` | Application package |
| `tests/` | pytest tests |
| `docs/adr/` | Architecture decision records |
| `docs/handoff/` | Frozen notes from the first design interview |
