# Make a release

A tag `vX.Y.Z` starts `.gitea/workflows/release.yml`. The workflow builds the files,
signs `SHA256SUMS`, and makes a draft release on Gitea. You check the draft and publish
it. The decisions are in [ADR-0031](adr/0031-on-premises-ci-releases-and-signing.md)
and [ADR-0033](adr/0033-release-signing-keys.md).

## Steps

1. Make sure that CI passes on `main`.
2. Set the version in `src/freepine/__init__.py`, for example
   `__version__ = "1.2.0"`, and merge that change. Use the normalized PEP 440 form:
   `1.2.0rc1` or `1.2.0b1` for a pre-release, not `1.2.0-rc1`.
3. Tag the merge commit on `main` and push the tag:

   ```sh
   git switch main && git pull
   git tag -a v1.2.0 -m "Freepine 1.2.0"
   git push origin v1.2.0
   ```

4. Wait for the workflow (**Actions** in Gitea). It takes about as long as the
   `package` job of CI, plus the uploads.
5. Open **Releases** in Gitea. The draft "Freepine 1.2.0" has the files. Check them:
   - Check the signature and the checksums as in
     [`release-keys.md`](release-keys.md#check-a-download). The trusted comment must
     show the version.
   - Start the AppImage on a desktop.
   - Install the Windows installer on a real Windows 11 (ADR-0031). Open a `.fpine`
     file from Explorer.
6. Write the release notes in the draft, then click **Publish**. The notes become public:
   do not name the Gitea server in them. The `Publish` workflow then copies the release to
   GitHub. If it fails, correct the cause and run the job again: an unfinished GitHub draft
   is replaced. If it does not start, open **Actions → Publish** in Gitea, choose **Run
   workflow** on `main`, and enter the tag.
7. Set the next development version, for example `1.3.0.dev0`, or
   `1.2.0rc2.dev0` after `1.2.0rc1`, and merge it.

## What the workflow does

| Job | What |
| --- | --- |
| `linux` | Checks that the tag is `v` plus `__version__`. Builds the PyInstaller folder and its self-test, the AppImage, the wheel and the sdist on Debian 12. |
| `appimage` | The AppImage's self-test on Ubuntu 24.04 and Debian 13. |
| `windows` | On the Windows runner: the PyInstaller folder and its self-test, the installer and the portable zip. Installs the installer, runs the self-test of the installed program, and uninstalls it. |
| `publish` | Writes `SHA256SUMS`, signs it as `SHA256SUMS.minisig`, and makes the draft release with all files. |

If the Actions variable `WINDOWS_SIGNING_SHA1` is set, the `windows` job signs
`Freepine.exe`, `freepine-cli.exe`, the installer and its uninstaller with Authenticode
([`ci-setup.md`](ci-setup.md), part 5). Until the Certum card arrives (issue #161), only
a self-signed test certificate exists. A plain release tag from `v1.0.0` on refuses it;
a 0.x tag accepts it (ADR-0051).

`publish.yml` copies each published release to GitHub. It stops when the files are not
signed or do not match `SHA256SUMS`, when the notes are missing or name the Gitea server,
or when the mirror does not have the tag at the same commit. A published GitHub release
is never changed: correct its notes on GitHub too.

`packaging/release.py` does the steps of the `publish` job. You can run them by hand;
`python packaging/release.py` shows the usage.

## Rules

- A tag in the form `vX.Y.Z` is a release. Any other tag, for example `v1.2.0rc1`, is a
  pre-release.
- A release must be signed. If the secret `MINISIGN_KEY` is not set, the job fails. A
  pre-release without the secret is not signed, and its notes say so. This lets you
  test the workflow before the keys exist.
- The job writes `MINISIGN_KEY` to a temporary file that only its user can read, and
  gives `MINISIGN_PASSWORD` to minisign on standard input. Then it checks the signature
  with the key's own public key, and checks the trusted comment
  `Freepine <version> <date>`.
- The build jobs install the pinned packages of `packaging/requirements/`, so the tag
  decides the versions. See "Pinned build packages" in
  [development.md](development.md).
- The automatic token of the job makes the release. No other token is necessary.
- If you run the workflow again for the same tag, its draft is replaced. A published
  release is never replaced: the job stops.
- To redo a tag before you publish, delete the draft first, then the tag, then tag
  again. The order is important: when you push a tag that has a draft release, Gitea
  publishes that draft at once. Then the new run stops, because the tag has a published
  release.

  ```sh
  git push origin :refs/tags/v1.2.0
  git tag -d v1.2.0
  ```

  Do not move a tag after you publish its release.
