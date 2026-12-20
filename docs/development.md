# Development

## Requirements

- Python 3.13 or later.
- Git.

## Set up

```sh
git clone REPOSITORY-URL open-label
cd open-label
python3.13 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ".[dev]"
```

On Windows, use `.venv\Scripts\pip` and `.venv\Scripts\python` instead of the `.venv/bin/` paths.

### SQL sources

PostgreSQL (psycopg) and MySQL or MariaDB (PyMySQL) need no system packages. ODBC
(pyodbc) is part of the install on Windows. On Linux it is the optional extra `odbc`, and
it needs unixODBC:

```sh
sudo apt install unixodbc
.venv/bin/pip install -e ".[dev,odbc]"
```

Passwords are kept in the system keyring (`keyring`). The tests use a keyring in memory.

The tests use fake database connections. To also test against real servers, set these
variables, in the form `user:password@host:port/database`:

- `OPEN_LABEL_TEST_POSTGRES`
- `OPEN_LABEL_TEST_MYSQL`

`tests/servers/compose.yaml` starts PostgreSQL and MariaDB servers with sample data,
with Docker Compose. They listen on 127.0.0.1 only, and keep no data after they stop:

```sh
docker compose -f tests/servers/compose.yaml up -d --wait
OPEN_LABEL_TEST_POSTGRES=labels:labels@127.0.0.1:55432/stock \
OPEN_LABEL_TEST_MYSQL=labels:labels@127.0.0.1:53306/stock .venv/bin/pytest tests/data
docker compose -f tests/servers/compose.yaml down
```

| Server | Port | Sample data |
| --- | --- | --- |
| PostgreSQL 17 | 55432 | `tests/servers/postgres-init.sql` |
| MariaDB 11 | 53306 | `tests/servers/mariadb-init.sql` |

Both have the database `stock`, the user `labels` and the password `labels`. You can
also use them to try SQL sources in the app, with server `127.0.0.1`. The app keeps the
password in your system keyring.

### Windows

Tested on Windows 11 with Python 3.13 from winget.

1. Install Python 3.13, Git and the Microsoft Visual C++ runtime:

   ```powershell
   winget install --id Python.Python.3.13 -e
   winget install --id Git.Git -e
   winget install --id Microsoft.VCRedist.2015+.x64 -e
   ```

   Skia needs the Visual C++ runtime. Without it, `import skia` fails with
   "DLL load failed".
2. Create the virtual environment with the launcher: `py -3.13 -m venv .venv`.
3. Install as above, with `.venv\Scripts\pip`.

The desktop window uses Edge WebView2, which Windows 11 includes. The browser tests
are skipped on Windows, because PySide6 is installed on Linux only.

## Run the app

```sh
.venv/bin/python -m open_label            # desktop window
.venv/bin/python -m open_label --browser  # serve in the web browser, port 8080
.venv/bin/python -m open_label --browser --no-show  # serve only, open no browser
```

The `open-label` command does the same after installation. To open a document, give
its path, for example `open-label examples/part-label.olabel`.

The examples, built by `examples/build_examples.py`:

- `part-label.olabel`: the vertical-slice label on 12 mm tape.
- `part-label-24mm.olabel`: the same label on 24 mm tape, inside the printable band of the
  PT-D600 on Linux. Use it for test prints.

Both modes listen on 127.0.0.1 only, and only the window of this launch can use the
server (#229):

- Each launch makes a random token. The window opens `/?token=…`; the server sets a cookie
  and removes the token from the address. Requests without the cookie get 403.
- The Host header must be the server's own loopback address and port, and Socket.IO accepts
  only the app's own origin. This stops web pages that use DNS rebinding.
- Browser mode prints the address with the token, for example
  `OpenLabel is at http://127.0.0.1:8080/?token=…`, and opens it. With `--no-show`, open the
  printed address. `http://127.0.0.1:8080/` alone gets 403.
- Tests set `OPEN_LABEL_UI_TOKEN` to a fixed token.

The desktop window uses pywebview:

- Linux: Qt WebEngine through PySide6. PySide6 is LGPL. Do not use PyQt6: it is GPL,
  and the app is Apache-2.0. The pip wheels include Qt. A minimal system can need
  extra X11 libraries, for example `libxcb-cursor0`.
- Windows: Edge WebView2, the pywebview default.

The window starts a local NiceGUI server on a free port. Browser mode is faster to
restart and gives access to the browser developer tools.

### App data folder

The app keeps per-user data, such as crash recovery copies, in an app data folder:

- Linux: `$XDG_DATA_HOME/open-label`, or `~/.local/share/open-label`.
- Windows: `%LOCALAPPDATA%\open-label`.
- macOS: `~/Library/Application Support/open-label`.

Set `OPEN_LABEL_DATA_DIR` to use another folder. The tests set it to a temporary folder.

Recovery copies are in `recovery/`. Each running app writes one copy (`<id>.olabel`
and `<id>.json`) a few seconds after a change. It removes the copy when the document
has no unsaved changes, and when the user chooses "Don't save". If the app stops while
changes are not saved, the copy stays. The next start offers to restore it.

UI tests use the NiceGUI simulated user (`nicegui.testing.user_simulation`). They
do not open a window or a browser.

### Update check

`src/open_label/updates.py` finds a newer release, checks the signed `SHA256SUMS` and
downloads the package (ADR-0030, ADR-0033). It reads a release list in the format of the
Gitea and GitHub API: `https://SERVER/api/v1/repos/OWNER/REPO/releases` on Gitea,
`https://api.github.com/repos/OWNER/REPO/releases` on GitHub. Only HTTPS is used. The
system's certificate store is used, through truststore.

There is no default release address yet: it will be the GitHub mirror (#184). To try the
check against a server, set `OPEN_LABEL_UPDATE_URL` to its release list, or set
`releases_url` in `update-settings.json` in the app data folder. The environment
variable wins.

The check trusts a release only when one of the two public keys in `TRUSTED_KEYS`
signed `SHA256SUMS`, and the signed comment names the offered version. The keys are the
same as in [release-keys.md](release-keys.md). Change both places together.
`tests/fixtures/release-0.0.1rc1/` holds a checksum file that the release workflow signed
with key 1.

`src/open_label/update_install.py` installs a checked update:

- Windows, installed with the installer (`unins000.exe` is in the program folder): the
  new installer must have a valid Authenticode signature (WinVerifyTrust). It runs with
  `/SILENT /CLOSEAPPLICATIONS`, in the same mode as the running copy (`/CURRENTUSER`, or
  `/ALLUSERS` under Program Files), and with `/relaunch=1`, which starts OpenLabel again
  at the end (`open-label.iss`). The app quits after it starts the installer.
- Linux, run as an AppImage (`$APPIMAGE`): the new AppImage is downloaded into the same
  folder and replaces the old file, under the same name, after all checks.
- The portable zip, a Python install and other copies do not update themselves. The
  user gets the link to the release page.

The installer signed with the test certificate (issue #186) is valid only on machines that
trust that certificate.

## Change the file format

The format is described in [`file-format.md`](file-format.md).

Until the first release, the format stays at version 1 (ADR-0016). To change the stored
structure, change the model, regenerate the files in `tests/data/format/v1/` and update
`docs/file-format.md`.

After the first release:

1. Increment `FORMAT_VERSION` in `src/open_label/document/model.py`.
2. Add a migration from the old version to `MIGRATIONS` in `serialize.py`.
3. Keep the example files in `tests/data/format/`. Add examples of the new version in a
   new `vN/` folder. Update the `.expected.json` files of all versions to the new output.
4. Update `docs/file-format.md`.

Never change or delete a `.olabel` example of a released version: it shows that old files
still open.

## Run the checks

Run all checks before you open a pull request:

```sh
.venv/bin/pytest -n auto --dist loadgroup
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

`-n auto` runs the tests in parallel, one process per CPU (pytest-xdist). Tests that
share one resource, such as the driver test queue, have the same `xdist_group` mark and
run in one process. Without `-n`, the tests run one after the other.

The tests in `tests/browser/` start the app in browser mode and drive the canvas in Qt
WebEngine, offscreen, with synthetic pointer events. They need PySide6 with Qt
WebEngine, which Linux installs with pywebview. Without it, pytest skips them. They run
in one xdist group (`BROWSER_GROUPS` in `tests/browser/conftest.py`): more WebEngine
processes at once delay their events on a busy runner, and the tests time out. They see
no printers (`CUPS_SERVER` points nowhere), as in CI. A step `{"width": N}` in
`run_steps` resizes the window and loads the page again, so one browser can test several
widths. Where you can, wait for a state (`SETTLE` in `test_canvas_browser.py`), not for
a fixed time.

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
| `src/open_label/document/` | Document model, canonical JSON, `.olabel` files, migrations |
| `src/open_label/data/` | Data sources (CSV), source paths, live variable values |
| `src/open_label/editing/` | Reversible edit commands, the undo history, new elements, copy and paste |
| `src/open_label/session.py` | An open document: file path, save, data refresh |
| `src/open_label/text/` | Fonts (Skia) and text layout (HarfBuzz, UAX #14), in mm |
| `src/open_label/barcode/` | Barcode encoding (zint) and module snapping to printer dots |
| `src/open_label/render/` | The vector scene, shape geometry, images, canvas data, PDF and PNG output (Skia) |
| `src/open_label/printing/` | Printer profiles (printable area, offsets, built-in profiles in `builtin_profiles.json`), driver reports, printer pages and the placement of labels in the slots of sheets and rolls (`compose.py`) print jobs through CUPS (`jobs.py`), and the print job planner (`planner.py`): records, copies, counter numbers, job time, checks and submission, without NiceGUI (ADR-0039) |
| `src/open_label/files.py` | Open and save: native dialogs, or upload and download in a browser |
| `src/open_label/recovery.py` | Crash recovery copies in the app data folder |
| `src/open_label/window_guard.py` | Runs in the desktop window process. Cancels a window close while there are unsaved changes, so the app can ask first. Closes the window when the app process ends |
| `src/open_label/properties.py` | Properties panel: fields for the selection or the label, as commands |
| `src/open_label/preview.py` | Preview dialog (raster at printer dots) and PDF saving |
| `src/open_label/media/library.py` | Media library: built-in media (`builtin_media.json`) and the user's media (`media-library.json` in the app data folder) |
| `src/open_label/media_dialog.py` | New label dialog (choose the media) and the name dialog for saving media to the library |
| `src/open_label/calibration_dialog.py` | Calibrate dialog: print the calibration label (`printing/calibration.py`), enter its readings, save or reset your printer values |
| `src/open_label/print_dialog.py` | Print dialog, a view on the planner: printer, records, copies, start slot on sheets, preview (the first page for sheets) with the zones that do not print, the pre-print check (`printing/check.py`) |
| `src/open_label/canvas/` | The Konva canvas element; vendored Konva in `vendor/` |
| `examples/` | Example documents. `build_examples.py` writes them again. |
| `tests/` | pytest tests |
| `tests/browser/` | Canvas tests in a real browser engine; `driver.py` runs the JavaScript steps |
| `tests/data/format/vN/` | Example files of each format version, for migration tests |
| `docs/adr/` | Architecture decision records |
| `docs/handoff/` | Frozen notes from the first design interview |

## CI

Gitea Actions runs on each push to `main` and each pull request. The workflows are in
`.gitea/workflows/`. [`ci-setup.md`](ci-setup.md) describes the runner setup. A tag
`vX.Y.Z` makes a draft release: see [`release.md`](release.md).

The `test` job (ruff and pytest on Linux) always runs. It is the required check. The
package jobs (`package`, `appimage`, `windows`) take longer and use the one Windows
runner. They run on each push to `main`, and on a pull request only when it changes
`packaging/`, `.gitea/workflows/`, `pyproject.toml` or the self-test. The `changes` job
decides this from the changed files. Other pull requests get the package jobs after the
merge, on `main`.

### Driver test

`tests/printing/driver/` prints a label through CUPS and the real ptouch driver without a
printer. `setup-queue.sh` makes a queue that looks like a USB PT-D600, but writes each
job to a file. The test decodes the PT raster in that file, reads the barcodes back with
zxing-cpp, and compares the dots with the design. It runs in CI. Locally it is skipped,
because the script replaces the CUPS `usb` backend: run it only in a throwaway container.

```sh
docker run --rm -it -v "$PWD":/src:ro python:3.13-slim bash
# in the container:
apt-get update && apt-get install -y cups cups-client printer-driver-ptouch ghostscript \
  libgl1 libegl1 libfontconfig1 libglib2.0-0 fontconfig
cp -r /src /work && cd /work && tests/printing/driver/setup-queue.sh
python -m venv /venv && /venv/bin/pip install -e ".[dev]"
OPEN_LABEL_TEST_PTOUCH_QUEUE=PT-D600-test /venv/bin/pytest tests/printing/driver
```

## Build a package

PyInstaller builds OpenLabel as a folder that runs without Python (ADR-0030):

```sh
.venv/bin/pip install -e ".[build]"
.venv/bin/python packaging/build.py
```

For the exact packages of the CI build, install from the pinned files instead (see
"Pinned build packages").

The result is `dist/open-label/` (`dist/OpenLabel/` on Windows). The script then runs
`open-label --self-test`, which checks the package without a window: the native
libraries, the shipped fonts, the data files, a test label rendered to PDF and PNG in
`build/self-test/`, and a page in a hidden window of the web engine: Qt WebEngine on
Linux, WebView2 on Windows. The Windows program has no console: it writes its report to
`self-test.txt` in that folder, and the script prints it.

PyInstaller needs a Python built with its shared library. The official Python
installers and the `python` Docker images have it. A Python built from source without
`--enable-shared` does not. On Linux, PyInstaller also needs `objdump` (the `binutils`
package), and the Qt WebEngine libraries of the CI workflow must be installed.

### Third-party notices

The build puts `LICENSE.txt` and `THIRD-PARTY-NOTICES.txt` in the folder, so every
package has them. `packaging/notices.py` writes the notices from the files that
PyInstaller collects. It traces each file to its component:

- a Python distribution, through its installed metadata;
- Python itself;
- a library that a wheel bundles, a known file such as the Microsoft runtime DLLs, or a
  part of OpenLabel from others (Konva, Noto Sans): see the tables in `notices.py`;
- on Linux, a Debian package, through `dpkg`.

The build stops when a file has no component, when a component has no licence text, or
when a component is GPL without an exception. To fix it, add the component to
`notices.py` and its text to `packaging/licenses/`. Ask the maintainer about any new
licence.

LGPL Python packages (psycopg, PySide6, Shiboken) are plain `.py` files in the folder,
not in PyInstaller's archive, so that a user can replace them. PyInstaller, docutils
and GNU readline are GPL and are excluded.

### Windows installer

On Windows, after `build.py`, with [Inno Setup](https://jrsoftware.org/isinfo.php) 6
or later:

```bat
.venv\Scripts\python packaging\installer.py
.venv\Scripts\python packaging\installer.py --test
.venv\Scripts\python packaging\installer.py --fast  # quicker, larger: CI uses it
```

The first command makes `dist\OpenLabel-<version>-setup.exe` and the portable
`dist\OpenLabel-<version>-windows-x64.zip`. The second installs the installer silently
for the current user, checks the files, the Start menu entry and the `.olabel`
association, runs the self-test of the installed program, and uninstalls it.

The installer (`packaging/open-label.iss`):

- Installs for the current user by default, without administrator rights. The first
  page offers an install for all users. The command line options `/CURRENTUSER` and
  `/ALLUSERS` choose without the page.
- Adds a Start menu entry, an optional desktop icon, and the `.olabel` association.
- Contains Microsoft's WebView2 bootstrapper and runs it only if the WebView2 runtime is
  missing. The bootstrapper downloads the runtime from Microsoft. `installer.py`
  downloads the bootstrapper once to `build/tools/` and checks its Microsoft signature.
- Leaves the user's data and settings when it uninstalls.

The Visual C++ runtime DLLs are in the package folder, as PyInstaller copies them.
`packaging/icon.py` makes the Windows icon from the app's PNG icon.

### AppImage

```sh
.venv/bin/python packaging/appimage.py
```

This wraps `dist/open-label/` as `dist/OpenLabel-<version>-x86_64.AppImage`. The script
downloads `appimagetool` and the AppImage runtime once to `build/tools/` and checks
their SHA-256. CI builds the AppImage on Debian 12 (glibc 2.36), so it runs on newer
systems, and runs its self-test on Ubuntu 24.04 and Debian 13.

The AppImage uses the graphics and desktop libraries of the system: Mesa (EGL, GBM),
Wayland and X11 client libraries, NSS, ALSA and D-Bus. Desktop installations have them.
Without FUSE, run it with `APPIMAGE_EXTRACT_AND_RUN=1` or `--appimage-extract-and-run`.

### Pinned build packages

The package builds in CI and in the release do not install from the version ranges in
`pyproject.toml`. They install from `packaging/requirements/linux.txt` or
`windows.txt`. These files pin every package of the build with the hash of its file:
pip, setuptools, OpenLabel's dependencies and the `[build]` extra, with all their
dependencies. So a tag decides the versions, and two builds of one commit install the
same packages. The test job still installs from the ranges, so it finds problems with
new versions early.

```sh
.venv/bin/python packaging/lock.py install  # the pins, then OpenLabel without dependencies
.venv/bin/python packaging/lock.py check    # the installed packages are exactly the pins
```

`install` builds the packages that have no wheel with the pinned setuptools
(`--no-build-isolation`), and the release builds the sdist and wheel of OpenLabel the
same way. `check` also fails when a package is installed that is not pinned.

pip resolves for the system and Python it runs on. Each file is made on its platform:
Linux in the `python:3.13-slim-bookworm` image of the builds, Windows on the Windows
runner. To refresh the versions:

1. Run the workflow **Lock build packages** (Actions, `lock.yml`) on a branch. Each job
   runs `packaging/lock.py update`, which takes the newest versions in the ranges of
   `pyproject.toml`. It prints its file in the log and uploads it.
2. Commit both files in a PR. CI builds with them.
3. Check `THIRD-PARTY-NOTICES.txt` of the new build for new components.

On Linux you can also run `update` in the same image:

```sh
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/src -w /src \
  python:3.13-slim-bookworm \
  sh -c "python -m venv /tmp/v && /tmp/v/bin/python packaging/lock.py update"
```
