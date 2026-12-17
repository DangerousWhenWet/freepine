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

## Run the app

```sh
.venv/bin/python -m open_label            # desktop window
.venv/bin/python -m open_label --browser  # serve in the web browser, port 8080
```

The `open-label` command does the same after installation.

Both modes listen on 127.0.0.1 only.

The desktop window uses pywebview:

- Linux: Qt WebEngine through PySide6. PySide6 is LGPL. Do not use PyQt6: it is GPL,
  and the app is Apache-2.0. The pip wheels include Qt. A minimal system can need
  extra X11 libraries, for example `libxcb-cursor0`.
- Windows: Edge WebView2, the pywebview default.

The window starts a local NiceGUI server on a free port. Browser mode is faster to
restart and gives access to the browser developer tools.

UI tests use the NiceGUI simulated user (`nicegui.testing.user_simulation`). They
do not open a window or a browser.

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
| `src/open_label/app.py` | NiceGUI page and window startup |
| `tests/` | pytest tests |
| `docs/adr/` | Architecture decision records |
| `docs/handoff/` | Frozen notes from the first design interview |
