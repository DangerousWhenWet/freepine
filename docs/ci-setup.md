# CI setup

This guide sets up the on-premises CI of [ADR-0031](adr/0031-on-premises-ci-releases-and-signing.md).
Do part 1 now and part 4 when the Windows VM exists. Do part 3 when the project goes
public, and part 5 when the Certum card arrives.

## How it works

- Gitea Actions runs the workflows in `.gitea/workflows/`. A workflow is a YAML file. It
  says when it runs (for example on each push) and which steps its jobs do. The syntax is
  the same as GitHub Actions, so most GitHub Actions guides also apply.
- Gitea does not run jobs itself. A separate program, `act_runner`, asks Gitea for jobs
  and runs each job in a new Docker container. When the job ends, the container is
  deleted.
- A job can start helper containers, called services, for example the Postgres and
  MariaDB servers of the SQL tests.
- The results show on the **Actions** tab of the repository, and next to each commit and
  pull request.

```
 Gitea  <── asks for jobs ──  act_runner (Linux host)
                                                 │ starts
                                                 ▼
                                    job container + service containers
```

## Part 1: the Linux runner

The runner runs on a Linux host with Docker, for example a VM. It gets the Docker
socket of that host, so a job can control Docker there.
This is acceptable because only you can push to this Gitea. Do not give outside users
write access while the runner is on this host.

### 1. Check that Actions is on

- Gitea turns Actions on by default. If **Site Administration → Actions** is missing,
  add this to `app.ini` and restart Gitea:

  ```ini
  [actions]
  ENABLED = true
  ```

- The freepine repository already has Actions turned on
  (**Settings → Repository → Actions**).

### 2. Get a registration token

1. Open the repository, then **Settings → Actions → Runners**.
2. Click **Create new runner** and copy the token.

A repository runner takes jobs only from freepine. To share it with other
repositories later, make the token in **Site Administration → Actions → Runners**
instead.

### 3. Make a folder for the runner

On the Linux runner host:

```sh
mkdir -p ~/act-runner/data && cd ~/act-runner
docker run --rm --entrypoint act_runner gitea/act_runner:latest generate-config > config.yaml
printf 'RUNNER_TOKEN=%s\n' 'PASTE-THE-TOKEN-HERE' > .env
chmod 600 .env
```

### 4. Edit `config.yaml`

Change these keys. Leave the others as generated.

```yaml
runner:
  capacity: 2            # jobs at the same time
  labels:
    - "ubuntu-latest:docker://gitea/runner-images:ubuntu-latest"

container:
  network: ""            # a new network for each job, so services work
  # Only if Gitea uses a certificate from a private CA (see step 5):
  options: "-v /etc/ssl/private-ca.crt:/etc/ssl/private-ca.crt:ro -e NODE_EXTRA_CA_CERTS=/etc/ssl/private-ca.crt"
  valid_volumes:
    - /etc/ssl/private-ca.crt
```

A label is a name that a workflow asks for with `runs-on`. The part after the name
says how the runner runs the job: here in a Docker container with the image
`gitea/runner-images:ubuntu-latest`. The freepine workflow chooses its own image
with `container:`, but it still needs a runner with the `ubuntu-latest` label.

### 5. Your CA certificate (if needed)

A Gitea server that is only on a private network often has a certificate from a
private CA. Containers do not trust that CA.

1. Copy the CA certificate (PEM) to the Linux runner host as `/etc/ssl/private-ca.crt`.
2. Keep the `options` and `valid_volumes` lines of step 4. They give each job container
   the file and name it in `NODE_EXTRA_CA_CERTS`. The workflow adds that file to the
   trusted certificates in its first step.
3. The runner itself also needs it. That is in the `SSL_CERT_DIR` line of step 6.

If Gitea has a public certificate, skip this step and delete the `options` and
`valid_volumes` lines.

### 6. Start the runner

Make `~/act-runner/compose.yaml`. Replace `https://gitea.example.com` with the address
of your Gitea.

```yaml
services:
  runner:
    image: gitea/act_runner:latest   # pin a version tag when it works
    restart: unless-stopped
    environment:
      CONFIG_FILE: /config.yaml
      GITEA_INSTANCE_URL: https://gitea.example.com
      GITEA_RUNNER_REGISTRATION_TOKEN: ${RUNNER_TOKEN}
      GITEA_RUNNER_NAME: linux-runner
      SSL_CERT_DIR: /etc/ssl/certs:/private-ca   # only with a private CA
    volumes:
      - ./config.yaml:/config.yaml
      - ./data:/data                             # keeps the registration
      - /var/run/docker.sock:/var/run/docker.sock
      - /etc/ssl/private-ca.crt:/private-ca/private-ca.crt:ro   # only with a private CA
```

Then:

```sh
docker compose up -d
docker compose logs -f runner     # look for "runner: linux-runner ... declared successfully"
```

In **Settings → Actions → Runners**, the runner shows as **Idle**. After the first
start, `data/.runner` holds the runner's own credentials. You can delete the token line
from `.env`.

### 6b. Or: in the compose file of Gitea

If Gitea runs in Docker Compose on the same host, add the runner to that compose file
instead of making `~/act-runner/compose.yaml`. Keep `config.yaml` and `data` in a
`runner` folder next to it, and put `RUNNER_TOKEN=...` in the `.env` file of that
compose project.

```yaml
  runner:
    image: gitea/act_runner:latest
    restart: unless-stopped
    depends_on:
      - gitea                                    # the name of your Gitea service
    environment:
      CONFIG_FILE: /config.yaml
      GITEA_INSTANCE_URL: https://gitea.example.com
      GITEA_RUNNER_REGISTRATION_TOKEN: ${RUNNER_TOKEN}
      GITEA_RUNNER_NAME: linux-runner
      SSL_CERT_DIR: /etc/ssl/certs:/private-ca
    volumes:
      - ./runner/config.yaml:/config.yaml
      - ./runner/data:/data
      - /var/run/docker.sock:/var/run/docker.sock
      - /etc/ssl/private-ca.crt:/private-ca/private-ca.crt:ro
```

Use the address of Gitea that your computers use, not the address of the Gitea container
on the compose network. The job containers run on networks of their own, and they
reach Gitea through the address that the runner gives them.

Start only the new service: `docker compose up -d runner`. Gitea keeps running.

### 7. CI images

The `test` and `package` jobs run in images that already have their Debian packages
(#278). The Dockerfiles are in `.gitea/ci-images/`. The images go to the container
registry of Gitea, under your user. `ci.yml` names each image by the start of its
Dockerfile's SHA-256, and `tests/test_ci_images.py` fails when a Dockerfile and
`ci.yml` do not match.

Once:

1. Docker on the runner host must trust Gitea's certificate. With a private CA:

   ```sh
   sudo mkdir -p /etc/docker/certs.d/gitea.example.com
   sudo cp /path/to/your-ca.crt /etc/docker/certs.d/gitea.example.com/ca.crt
   ```

   Docker reads this folder at each pull. No restart is needed.
2. In Gitea, **Settings → Actions → Variables** of the repository: add `CI_IMAGES`
   with the registry host and your user, for example `gitea.example.com/you`.
3. Packages of a public user are public, so jobs pull them without a login. For a
   private user, give the runner a login instead.

To build and push the images, when a Dockerfile changes, and from time to time for
Debian's updates:

1. Make a Gitea access token with the scope **package: Read and Write**
   (**Settings → Applications**).
2. On the runner host, in a checkout of the repository:

   ```sh
   docker login gitea.example.com        # your user; the token as the password
   .gitea/ci-images/build.sh gitea.example.com/you
   docker logout gitea.example.com
   ```

3. A changed Dockerfile has a new tag. `build.sh` prints it. Put it in `ci.yml`.

A rebuild of an unchanged Dockerfile keeps its tag: jobs then pull the newer image.

### 8. Check

Push any commit, or re-run the latest workflow on the **Actions** tab. The `CI`
workflow installs Freepine, runs ruff, and runs pytest with Postgres and MariaDB. The
first run is slow because it downloads the images and the Python packages.

If a job fails, open it on the Actions tab. Each step has its own log.

### Notes

- Jobs download actions such as `actions/checkout` from github.com. The jobs still run
  on your VM. To remove even that download, mirror the action repositories into Gitea
  and set `DEFAULT_ACTIONS_URL = self` in the `[actions]` section of `app.ini`.
- To stop the runner: `docker compose down` in `~/act-runner`. Jobs then wait in the
  queue.

## Part 2: what the workflows do

| Workflow | When | What |
| --- | --- | --- |
| `ci.yml`, job `test` (required) | Each push to `main` and each pull request | ruff, ruff format, pytest with Postgres and MariaDB, and the driver test: CUPS and the ptouch driver print to a file |
| `ci.yml`, job `package` | The same | The PyInstaller folder, its self-test, and the AppImage on Debian 12. The AppImage is kept as an artifact for 1 day |
| `ci.yml`, job `appimage` | After `package` | The AppImage's self-test on Ubuntu 24.04 and Debian 13 |
| `ci.yml`, job `windows` | Each push to `main` and each pull request | pytest, the PyInstaller folder and its self-test, the installer and the portable zip on the Windows runner. Then it installs the installer for the runner user, runs the self-test of the installed program, and uninstalls it. The installer and the zip are kept for 1 day. CI installers use fast compression; release installers the maximum. The venv is kept between runs while the pins stay the same (`packaging/ci_venv.py`) |
| `release.yml` | A tag `vX.Y.Z` | The AppImage, wheel and sdist on the Linux runner, the installer and the zip on the Windows VM, `SHA256SUMS` signed with minisign, and a draft release on Gitea ([`release.md`](release.md)) |
| `publish.yml` | A Gitea release is published or edited, or by hand with a tag | Checks the signature and the checksums, and copies the release with its files to GitHub ([`release.md`](release.md)) |

Each run with the package jobs stores about 360 MB on the Gitea server. When that disk is
full, Gitea cannot save anything and logins fail with error 500. Gitea removes expired
artifacts once a day. If many runs a day are normal, put `[storage.actions_artifacts]` on
a disk that Gitea's database does not use.

A new push to a branch or PR cancels the run of `ci.yml` that is still running for it.
On `main`, only the newest commit of a quick series of merges gets the package jobs.

## Part 3: the GitHub mirror

Do this when you want the source to be public.

1. **Check the commit authors.** The mirror shows the author name and email address of
   every commit. Run `git log --format='%an <%ae>' | sort -u` in the repository. If an
   address must not be public, ask before you mirror: the history must be rewritten
   first.
2. Make an empty public repository on GitHub, for example `freepine`. Do not add a
   README or a license file there.
3. On GitHub, make a fine-grained personal access token: **Settings → Developer
   settings → Fine-grained tokens**. Give it access to only that repository, with
   **Contents: Read and write**. Note the expiry date: the mirror stops when the token
   expires.
4. In Gitea, open the repository, then **Settings → Repository → Mirror settings →
   Push mirror**:
   - Git remote repository URL: `https://github.com/YOUR-NAME/freepine.git`
   - Username: your GitHub name. Password: the token.
   - Turn on **Sync when commits are pushed**.
5. Click **Synchronize now** and check the GitHub repository.

The publish workflow needs a second token, with **Contents: Read and write**, as the
Gitea Actions secret `MIRROR_RELEASE_TOKEN` (**Settings → Actions → Secrets**). Gitea
does not accept secret names that start with `GITHUB_`.

## Part 4: the Windows runner

[ADR-0032](adr/0032-windows-build-runner.md): a small Windows VM builds, tests and
signs the Windows packages. Here `act_runner` runs in host mode: jobs run directly on
the VM, not in containers.

### 1. The VM

Make a VM with these settings. The names are those of QEMU/KVM; other hypervisors
have the same options under other names.

- **System:** machine `q35`, BIOS `OVMF (UEFI)`, an EFI disk, and **Add TPM** (v2.0).
  Windows 11 needs the TPM and Secure Boot.
- **Hardware:** 4 cores (2 work, but pytest then has only 2 workers), 4 to 6 GB of memory, a 64 GB disk on VirtIO SCSI, and a
  VirtIO network card.
- A second CD drive with the `virtio-win` driver ISO. Windows setup needs it to see
  the disk: choose **Load driver** and the `vioscsi` folder.

After setup, install the VirtIO guest tools from the same ISO, and the QEMU guest
agent.

**Licence.** Every Windows installation needs a licence. These are the choices:

- A Windows 11 Pro licence that you do not use elsewhere. A retail licence can move
  to a new machine; a licence that came with a PC cannot.
- Windows 11 Enterprise evaluation, from the Microsoft Evaluation Center: 90 days,
  then you install it again.
- Windows Server 2025 evaluation, with the Desktop Experience: 180 days. It can be
  extended with `slmgr /rearm`; `slmgr /dlv` shows how many times are left. Install
  the WebView2 runtime on Server.

Keep notes of the steps in this part, so an evaluation VM is quick to install again.
The final test before a release stays on a real Windows 11.

### 2. Software

Install, for all users:

- Python 3.13 from python.org: select **Add python.exe to PATH**.
- Git for Windows: select **Use the native Windows Secure Channel library**, so Git
  trusts the certificates that Windows trusts.
- Node.js LTS. Actions such as `actions/checkout` are JavaScript programs.
- The Microsoft Visual C++ runtime (`winget install --id Microsoft.VCRedist.2015+.x64 -e`).
  Skia needs it. PyInstaller copies its DLLs into the package, so users do not need it.
- Inno Setup 6. Add `C:\Program Files (x86)\Inno Setup 6` to the system `PATH`. It is
  free for non-commercial use. Its author asks commercial users (more than USD 5000 a
  year, donations included) to buy a licence. Check this again if the project gets
  donations.

If Gitea uses a certificate from a private CA, import the CA certificate into **Local
Computer → Trusted Root Certification Authorities**. Also set the system environment
variable `NODE_EXTRA_CA_CERTS` to the path of the CA certificate as a PEM file.

### 3. A user for the runner

Make a local standard user, for example `runner`. The runner runs as this user in a
logged-in session. Card software and windows that tests open work best in a session.

- Use Sysinternals **Autologon** to log in `runner` at each start.
- Lock the screen after login if other people can see the VM console.

### 4. Install and register `act_runner`

As `runner`, in PowerShell:

```powershell
mkdir C:\act-runner; cd C:\act-runner
# Download act_runner-<version>-windows-amd64.exe from https://dl.gitea.com/act_runner/
# and save it as C:\act-runner\act_runner.exe
.\act_runner.exe generate-config > config.yaml
.\act_runner.exe register --no-interactive --instance https://gitea.example.com `
  --token PASTE-THE-TOKEN-HERE --name windows-runner --labels "windows:host,windows-signing:host"
```

Get the token as in part 1, step 2. In `config.yaml`, set `runner.capacity: 1`, so
only one job uses the VM at a time.

### 5. Start the runner at login

Use Task Scheduler: **Create Task**, run as `runner`, trigger **At log on** of
`runner`, action `C:\act-runner\act_runner.exe daemon --config config.yaml`, start in
`C:\act-runner`. Clear **Stop the task if it runs longer than**.

Restart the VM. The runner shows as **Idle** in **Settings → Actions → Runners**.

### 6. Defender exclusions

Microsoft Defender scans each file that is written or opened. A Windows job writes and
reads thousands of files: pip unpacks packages, PyInstaller collects the program's files,
Inno Setup compresses them, and the installer test copies them again. Exclude the
folders that only the builds use. Keep real-time protection on for the rest of the VM.

| Folder | What is in it |
| --- | --- |
| `C:\Users\runner\.cache\act` | The job folders: checkout, `build`, `dist`, the test installation |
| `C:\Users\runner\AppData\Local\freepine-ci` | The venvs that the `windows` job reuses (`packaging/ci_venv.py`) |
| `C:\Users\runner\AppData\Local\pip\Cache` | pip's download cache |
| `C:\Program Files\Python313` | Python and its standard library |

As an administrator (the `runner` user is a standard user), in PowerShell:

```powershell
Add-MpPreference -ExclusionPath `
  "C:\Users\runner\.cache\act", `
  "C:\Users\runner\AppData\Local\freepine-ci", `
  "C:\Users\runner\AppData\Local\pip\Cache", `
  "C:\Program Files\Python313"
Get-MpPreference | Select-Object -ExpandProperty ExclusionPath
```

A folder does not have to exist yet. The same list is in **Windows Security → Virus &
threat protection → Manage settings → Exclusions**. No restart is needed.

What this costs: Defender does not scan files in these folders. The jobs check what
they download into them: pip installs the pinned packages only with the hashes in the
lock file (`--require-hashes`), and `installer.py` checks the Microsoft signature of the
WebView2 bootstrapper. The test tools (the `dev` extra) come from PyPI without hashes, as
before. Do not exclude whole drives, the user profile or `Downloads`.

Compare the step times of a `windows` job before and after the change.

## Part 5: the Certum card (later)

This part is a plan. Check it again when the card arrives.

1. **Host:** plug the card reader into the host of the Windows VM. Pass it through to
   the VM by its USB vendor and device ID, not by its port, so that it survives a
   replug. A VM with a USB device cannot move to another host while it runs.
2. **Windows VM:** install proCertum CardManager from Certum and the Windows SDK
   signing tools (`signtool.exe`). Install the certificate from the card into the
   `runner` user's personal store, as Certum describes.
3. **Test by hand first,** as `runner`:

   ```powershell
   signtool sign /fd SHA256 /tr http://time.certum.pl /td SHA256 /sha1 CERT-THUMBPRINT some.exe
   signtool verify /pa some.exe
   ```

   The card locks after a few wrong PINs. Test with care, outside CI.
4. **Secrets** (**Settings → Actions → Secrets**): `CERTUM_PIN` for the card PIN, if
   the card software can take it without a prompt. The checksum signing key
   (`MINISIGN_KEY`, `MINISIGN_PASSWORD`) is separate: see
   [`release-keys.md`](release-keys.md).

### Rehearse with a self-signed certificate (now)

The release workflow can sign before the card arrives. Windows trusts a self-signed
certificate only on the VM where you add it, so these files are for tests only. A
release tag from `v1.0.0` on refuses a self-signed certificate. A 0.x tag, or a tag with a
suffix such as `rc1`, accepts it (ADR-0051).

1. Install the Windows SDK signing tools: run the Windows SDK installer from Microsoft
   and select only **Windows SDK Signing Tools for Desktop Apps**. The workflow finds
   `signtool.exe` in `C:\Program Files (x86)\Windows Kits\10\bin\`.
2. Sign in to the VM as `runner`. In PowerShell, make a code signing certificate in the
   user's store:

   ```powershell
   $cert = New-SelfSignedCertificate -Type CodeSigningCert `
     -Subject "CN=Freepine Test Signing" -CertStoreLocation Cert:\CurrentUser\My
   Export-Certificate -Cert $cert -FilePath C:\Users\Public\test-signing.cer
   $cert.Thumbprint
   ```

   Then trust it on this VM only. In a PowerShell **as administrator** (the user's
   own root store asks for confirmation in a window; the machine store does not):

   ```powershell
   Import-Certificate -FilePath C:\Users\Public\test-signing.cer `
     -CertStoreLocation Cert:\LocalMachine\Root
   ```

3. Test by hand, as `runner`, with any program:

   ```powershell
   $signtool = (Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin\10.*\x64\signtool.exe" | Select-Object -Last 1).FullName
   Copy-Item C:\Windows\System32\notepad.exe $env:TEMP\test.exe
   & $signtool sign /fd SHA256 /tr http://time.certum.pl /td SHA256 /sha1 THUMBPRINT $env:TEMP\test.exe
   & $signtool verify /pa /v $env:TEMP\test.exe
   ```

4. In Gitea, open the repository, then **Settings → Actions → Variables**. Add the
   variable `WINDOWS_SIGNING_SHA1` with the thumbprint. A thumbprint is not secret.
5. Push a pre-release tag ([`release.md`](release.md)). The `windows` job signs
   `Freepine.exe`, `freepine-cli.exe`, the installer and its uninstaller, and checks each
   signature and its timestamp. Remove the variable to build unsigned files again.
6. When the card arrives, change the variable to the thumbprint of the Certum
   certificate. The PIN is the one part that this rehearsal cannot test.

## Troubleshooting

| Problem | Likely cause |
| --- | --- |
| Jobs stay in **Waiting** | No runner with the label in `runs-on` is online. Check `docker compose logs runner`. |
| `x509: certificate signed by unknown authority` in the runner log | The runner does not trust your CA. Check step 5 and `SSL_CERT_DIR`. |
| Checkout fails with a certificate error | The job container does not trust your CA. Check the `options` and `valid_volumes` lines. |
| The runner registers again at each start | The `data` folder is not kept. Check the `./data:/data` volume. |
| Services cannot be reached | `container.network` is not empty. Set it to `""`. |
| The release upload fails with HTTP 413 | A file is too large for Gitea or for a reverse proxy in front of it. The AppImage is about 240 MB. Increase `MAX_SIZE` (in MB) in the `[attachment]` section of `app.ini`, and the body size limit of the proxy (for nginx, `client_max_body_size`). |
| The release upload fails with HTTP 400 for a file type | `ALLOWED_TYPES` in the `[repository.release]` section of `app.ini` does not have the extension. Leave it empty to allow all types. |
