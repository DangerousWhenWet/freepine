# ADR-0033: Release signing keys: two minisign keys, stored offline

- Status: Accepted
- Date: 2026-12-19
- Source: follow-up to ADR-0030 and ADR-0031

## Context

ADR-0031 signs the checksum file of each release with an Ed25519 key in minisign
format. The update check (ADR-0030) trusts only the public keys that are built into
the installed program. That has two risks:

- **Lost key.** Installed copies cannot check releases that a new key signed. Each user
  must update by hand once.
- **Leaked key.** Someone can sign a false release. minisign has no revocation.

A Certum certificate does not have this problem: trust comes from Certum, which can
issue a new certificate. Trust in a minisign key comes only from the maintainer.

The project has one maintainer, no password manager on a server, and no hardware
security module. The release workflow must sign without a person.

### Why minisign and not OpenPGP

- The update check must verify the signature itself, on systems without GPG. A minisign
  signature is Ed25519 in a small, documented format. The `cryptography` package,
  which OpenLabel already ships, can check it in a few lines.
- A minisign public key is one line. It fits in the source code.
- OpenPGP has many algorithms, packet types, keyrings, subkeys and expiry dates. The
  project needs none of them.
- Sigstore needs public services and an identity provider (ADR-0031: the build chain
  stays on-premises). It is also hard to check offline in the program.
- OpenPGP is still the right tool for an apt or rpm repository. If the project
  publishes one, that repository gets its own OpenPGP key. minisign stays for releases.

## Decision

### Two keys, numbered

- There are always two keys: the **signing key** and the **standby key**. Keys get
  numbers in order: key 1 signs, key 2 is the standby key.
- Each program version trusts the public keys of both. A release is valid when a
  trusted key signed its checksum file.
- The signing key is in the Gitea Actions secrets of the repository, for the release
  workflow.
- The standby key is never on a server or in CI. It exists only in the offline
  backups.
- Each key has its own passphrase: at least six diceware words.

### Storage

- Two USB sticks and one paper printout. Each holds both key files. They are in two
  different places, for example one at home and one with family.
- The passphrases are on paper in a sealed envelope, and not in the same place as the
  key files. The maintainer also learns them by heart.
- A key file without its passphrase is safe to lose: minisign encrypts it with the
  passphrase.
- After the keys are made and copied, the computer that made them deletes them.

### Rotation

There is no fixed schedule. A key changes for a reason:

- **The signing key leaked, or might have:**
  1. Sign the next release with the standby key. Installed copies trust it already.
  2. That release removes the old public key and adds a new standby key: key 3.
  3. The release notes say that the key changed and why.
- **The signing key is lost but did not leak** (for example, the Gitea server is lost):
  restore it from a backup. No rotation is needed.
- **The standby key was used:** make the next standby key at once, so that two keys
  are trusted again.
- **A backup is lost:** if both passphrases are safe, make a new backup. If not, treat
  the keys as leaked.

### What a signature covers

- The release workflow signs `SHA256SUMS`. The trusted comment (signed together with
  the file) is `OpenLabel <version> <date>`, for example
  `OpenLabel 1.2.0 2027-01-15`.
- The update check accepts a release only when the trusted comment names the version
  it offers. So nobody can offer an old, validly signed release as a new one.
- On Windows the installer must also have a valid Authenticode signature (ADR-0032).
  A leaked minisign key alone is not enough there.

### Where the public keys are

- In the source, for the update check (issue #156).
- In [`docs/release-keys.md`](../release-keys.md), for people who check a download by
  hand. The GitHub mirror makes this file public.

## Consequences

- A leaked or lost signing key does not break updates for installed copies.
- The maintainer keeps two USB sticks, one printout and one envelope, and checks them
  once a year.
- The signing key and its passphrase are together in Gitea. Anyone with push access can
  write a workflow that reads the secrets: Gitea Actions gives the secrets to every
  workflow in the repository. Only trusted people and agents get push access. A
  change to `.gitea/workflows/` gets a careful review.
- The release workflow must give the passphrase to minisign without a terminal, or
  sign in Python. Issue #160 chooses how.
