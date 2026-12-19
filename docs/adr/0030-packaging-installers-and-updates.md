# ADR-0030: Packaging, installers and updates

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #26

## Context

The product goals make Windows and Linux first-class targets and macOS desirable. The
app is Python with native libraries (Skia, zint, pywebview and its web view). Users must
not need Python. Printer support must be verified before OpenLabel claims it (ADR-0010).

## Decision

### Packaging

- PyInstaller builds the app as a folder (`--onedir`), not as one file. One file
  unpacks to a temporary folder at each start, which is slow and confuses virus
  scanners.
- The app gets a `--self-test` option. It opens an example document, renders it,
  writes a PDF and exits with a status. CI runs it on each built package. It checks
  that the native libraries and fonts are in the package.
- PyPI also gets a wheel and an sdist, for users who have Python.

### Windows

- An Inno Setup installer (`.exe`). By default it installs for the current user and
  needs no administrator rights. An option installs for all users.
- A portable zip of the same folder.
- Supported: Windows 11. Windows 10 is out of support and is not tested.
- pywebview uses the WebView2 runtime. Windows 11 includes it.

### Linux

- An AppImage. It is built on an old base system, so it runs on newer distributions.
- Flatpak is deferred. It needs extra permissions for CUPS and USB printers.
- Distribution packages are left to packagers.

### macOS

- Deferred. macOS may run only on Apple hardware, also in a virtual machine, and
  signing needs an Apple Developer account. It is reopened when a Mac or a hosted
  macOS runner is available.

### Code signing

- Releases are signed as early as possible: Windows installers and executables with
  Authenticode, and the checksum files of all packages with a key of the project.
- The signing service is chosen in a separate decision, with the CI design.
- Until then, releases publish SHA-256 checksums.

### Updates

- The app does not check for updates unless the user turns the check on. A manual
  "Check for updates" is always available and goes online only when it is used.
- When the check is on, the app looks at most once a day. It reads the release list
  over HTTPS and sends nothing about the user or the documents.
- When a new version exists, the app shows it with a link to the release notes. It
  downloads and installs only after the user approves.
- Before it installs, the app verifies the download against the signed checksum
  file, with a public key built into the app. On Windows it also checks the
  Authenticode signature. On Linux it puts the new AppImage next to the old one and
  replaces the old one only after the check.
- No automatic installs and no telemetry.

### Test matrix and support levels

- Automated tests run on Windows 11 and on Linux (Ubuntu 24.04 LTS and Debian 13).
- Each package is installed on a clean system and runs `--self-test`.
- Printers have three support levels:
  - Verified: tested on real hardware by the project, with the OS and driver named.
  - Expected to work: any printer with a working OS driver.
  - Reported: confirmed by users, with the OS and driver named.
- A release lists the verified combinations. A printer is listed as verified only
  after a print test on that release.

## Consequences

- Users install OpenLabel like other desktop apps, without Python.
- The update check respects privacy, and the user stays in control of installs.
- A CI system with a Linux and a Windows runner is needed. It is decided next, with
  code signing and the public release location.
