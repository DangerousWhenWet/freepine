# ADR-0032: A Windows VM builds, tests and signs the Windows packages

- Status: Accepted
- Date: 2026-12-19
- Source: decision issue #152 (follow-up)
- Supersedes in part: [ADR-0031](0031-on-premises-ci-releases-and-signing.md), the
  sections "Windows packages without Windows" and "Code signing"

## Context

ADR-0031 builds the Windows packages on Linux under Wine and signs them on the Docker
VM. Wine adds risk: pywebview uses WebView2 through .NET, and a Wine build cannot test
the real program. The maintainer can add a small Windows VM to their own servers.

## Decision

### The Windows runner

- A Windows VM runs `act_runner` in host mode. Jobs run directly on the VM,
  not in containers. Its labels are `windows` and `windows-signing`.
- The VM has Python 3.13, Git, Node.js (for actions such as `actions/checkout`), Inno
  Setup 6 and the WebView2 runtime. Each job makes a new virtual environment.
- Edition: Windows 11 or Windows Server 2025 with the Desktop Experience. The
  maintainer chooses the licence. The final manual test before a release stays on a
  real Windows 11.

### Windows jobs

- Each push to `main` and each pull request also runs pytest on the Windows runner.
- The release builds the PyInstaller folder and the Inno Setup installer natively,
  installs the installer silently, and runs `--self-test` from the installed program.

### Code signing

- The Certum card reader is passed through to the Windows VM, not to the Linux runner
  host.
- Signing uses Microsoft `signtool` and Certum's Windows software (proCertum
  CardManager), the setup that Certum supports. Signatures get a timestamp.
- Order: sign `OpenLabel.exe`, build the installer from the signed folder, then sign
  the installer. All four steps run in one job on the Windows runner.
- Only the release workflow uses the label `windows-signing` and gets the PIN secret.
- The minisign signature of the checksum file is made on the Linux runner host, as in
  ADR-0031.

## Consequences

- No Wine. The Windows package is built and tested on Windows.
- The Windows VM needs a Windows licence, or an evaluation edition that is rebuilt
  when it expires.
- Host mode keeps files between jobs on the VM. Jobs must not depend on what earlier
  jobs left behind.
- Any job on the Windows runner can reach the card. Only workflows from this
  repository run there, and only the release workflow has the PIN.
