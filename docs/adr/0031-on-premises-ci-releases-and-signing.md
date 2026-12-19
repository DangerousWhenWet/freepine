# ADR-0031: On-premises CI, releases and code signing

- Status: Accepted, partly superseded by [ADR-0032](0032-windows-build-runner.md)
- Date: 2026-12-19
- Source: decision issue #152
- Refines: [ADR-0030](0030-packaging-installers-and-updates.md)

## Context

ADR-0030 chooses PyInstaller, an Inno Setup installer for Windows, an AppImage for
Linux, signed releases and an opt-in update check. It leaves open where builds run,
how Windows packages are built and signed, and where releases are public.

The project has one maintainer, a Gitea server on their own hardware, and no Windows
machine that can be part of the build chain. Printer hardware is not always at hand.

## Decision

### Build infrastructure

- All builds, tests and signing run on premises, with Gitea Actions. Workflows are in
  `.gitea/workflows/`. Gitea Actions uses the GitHub Actions workflow syntax.
- An `act_runner` on the Linux runner host runs each job in a new container.
- No hosted CI service builds or signs OpenLabel.

### GitHub

- GitHub holds a public push mirror of the Gitea repository and the public
  releases. Gitea stays the main repository, with the issues and the CI.
- The update check (ADR-0030) reads the GitHub release list.

### Linux jobs

- Each push and pull request runs ruff and pytest in a Debian 13 container with
  Python 3.13. Postgres and MariaDB run as service containers, so the real-server SQL
  tests run too.
- The AppImage is built in a container with an old base system. Its `--self-test`
  runs in clean Ubuntu 24.04 and Debian 13 containers.
- Driver tests without hardware: a container with CUPS and the ptouch driver prints
  to a file. The test reads the raster that the driver makes and decodes the barcodes
  in it.
- No tests on printer hardware for now.

### Windows packages without Windows

- PyInstaller runs with a Windows Python under Wine, in a container. Inno Setup also
  runs under Wine. A spike checks this first with the native packages of OpenLabel
  (Skia, zint, pywebview with WebView2).
- The built program runs `--self-test` under Wine. This checks the package, not the
  WebView2 window.
- Before a release, the maintainer tests the installer on a real Windows 11. That
  machine is not part of the build chain.
- If the Wine build does not work, a Windows VM becomes a runner.

### Code signing

- Windows files are signed with a Certum Open Source Code Signing certificate on a
  Certum card, with `osslsigncode` and Certum's PKCS#11 library. Signatures get a
  timestamp, so they stay valid after the certificate expires.
- The card reader is on the virtualisation host. USB passthrough gives it to the Linux runner host,
  where `pcscd` serves it.
- A second runner, with the label `signing`, gives jobs the `pcscd` socket. Only the
  release workflow uses that label. The card PIN is a Gitea Actions secret.
- The checksum file of each release is signed with an Ed25519 key in minisign format.
  The app has the public key and uses it for the update check. The private key is a
  Gitea Actions secret, with a password.
- Until the card arrives, Windows files are not signed. Checksums are always signed.

### Release pipeline

1. The maintainer pushes a tag `vX.Y.Z` to Gitea.
2. The release workflow builds the AppImage, the Windows installer and portable zip,
   and the PyPI wheel and sdist. It signs the Windows files and the checksum file.
3. It makes a draft release on Gitea with all files.
4. The maintainer tests the files and publishes the draft.
5. When a Gitea release is published, a workflow copies it to a GitHub release.
   PyPI upload is a later step.

## Consequences

- No hosted service has the source before it is public, or the signing key.
- The runner has the Docker socket of the Linux runner host. A job can control that VM. This
  is acceptable for a one-person Gitea with no outside pull requests. Workflows from
  forks must never run on these runners.
- Windows builds depend on Wine. The spike decides whether that is reliable enough.
- The update check and the GitHub mirror make the project public. Commits in the
  mirror show their author names and email addresses.
