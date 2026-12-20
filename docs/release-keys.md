# Release keys

Each OpenLabel release has a file `SHA256SUMS` with the SHA-256 checksum of every
download, and a signature `SHA256SUMS.minisig`. The signature is made with
[minisign](https://jedisct1.github.io/minisign/) (Ed25519). The decision and the
rotation rules are in [ADR-0033](adr/0033-release-signing-keys.md).

## Public keys

| Key | Role | Public key |
| --- | --- | --- |
| 1 (ID `5A89DC2C502A6657`) | Signs releases | `RWRXZipQLNyJWhhLQSeU/wuTtauiRJCuGF3LTKn25pfyBroY9JCEnH1a` |
| 2 (ID `595EFC1750EE5952`) | Standby | `RWRSWe5QF/xeWY1x7BkeB7P4YrHG4UOO2BTBPTf3uWBs7JMfxdAIUAfe` |

The update check in OpenLabel has the same keys built in. A release is valid when one of
the keys in this table signed it.

## Check a download

Download the file, `SHA256SUMS` and `SHA256SUMS.minisig` into one folder. Then:

```sh
minisign -V -m SHA256SUMS -P PUBLIC-KEY-FROM-THE-TABLE
sha256sum --check --ignore-missing SHA256SUMS
```

The first command shows `Signature and comment signature verified` and the trusted
comment, for example `OpenLabel 1.2.0 2027-01-15`. The version must be the one you
downloaded. The second command shows `OK` for your file. On Windows, use the minisign
release for Windows and compare the output of `Get-FileHash FILE` with the line in
`SHA256SUMS`.

## For the maintainer

### Make the keys

Do this once, on a computer that you trust. You make two keys: key 1 signs, key 2 is the
standby key.

1. Install minisign (`sudo apt install minisign` on Debian and Ubuntu).
2. Make a passphrase for each key: at least six diceware words. Write each one on paper.
3. Make the keys in a new folder, outside any repository:

   ```sh
   mkdir ~/openlabel-keys && cd ~/openlabel-keys
   minisign -G -p release-key-1.pub -s release-key-1.key   # asks for passphrase 1
   minisign -G -p release-key-2.pub -s release-key-2.key   # asks for passphrase 2
   ```

4. Test each key with its passphrase:

   ```sh
   echo test > test.txt
   minisign -S -s release-key-1.key -m test.txt -t "test"
   minisign -V -p release-key-1.pub -m test.txt
   ```

   Do the same for key 2. Then delete `test.txt` and `test.txt.minisig`.

### Store them

1. Copy the folder to two USB sticks.
2. Print both `.key` files and both `.pub` files: `cat release-key-*.key release-key-*.pub`.
   Each file is two short lines. Write "OpenLabel release keys" and the date on the
   page.
3. Put the passphrases in a sealed envelope. Keep it in a different place from the
   USB sticks and the printout.
4. Put one USB stick at home, and the other USB stick and the printout in a second
   place, for example with family.
5. Give the signing key to CI. In Gitea, open the repository, then **Settings →
   Actions → Secrets**:
   - `MINISIGN_KEY`: the full contents of `release-key-1.key` (both lines).
   - `MINISIGN_PASSWORD`: passphrase 1.

   Never put key 2 in Gitea.
6. Give the two `.pub` lines to the developer, for the table above and for the update
   check. Public keys are not secret.
7. Delete the folder from the computer: `rm -r ~/openlabel-keys`. On an SSD, deletion
   is not reliable. That is acceptable, because the files are encrypted with the
   passphrases.

Once a year, check that both USB sticks still read, and that you remember the
passphrases.

### Rotate

Follow the rules in ADR-0033. If key 1 leaked, or might have:

1. In the Gitea secrets, replace `MINISIGN_KEY` and `MINISIGN_PASSWORD` with key 2 and
   passphrase 2. Take them from a backup.
2. Make key 3 as above, with a new passphrase, and add it to the backups.
3. The next release removes key 1 and adds key 3, in this file and in the update check
   (`TRUSTED_KEYS` in `src/open_label/updates.py`).
   Its release notes say that the key changed and why.
4. Destroy the copies of key 1.
