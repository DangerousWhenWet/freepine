# CI setup

This guide sets up the on-premises CI of [ADR-0031](adr/0031-on-premises-ci-releases-and-signing.md).
Do part 1 now. Do part 3 when the project goes public, and part 4 when the Certum card
arrives.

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
 Gitea (gitea.example.com)  <── asks for jobs ──  act_runner (Linux runner host)
                                                 │ starts
                                                 ▼
                                    job container + service containers
```

## Part 1: the runner on the Linux runner host

The runner gets the Docker socket of the VM, so a job can control Docker on that VM.
This is acceptable because only you can push to this Gitea. Do not give outside users
write access while the runner is on this VM.

### 1. Check that Actions is on

- Gitea turns Actions on by default. If **Site Administration → Actions** is missing,
  add this to `app.ini` and restart Gitea:

  ```ini
  [actions]
  ENABLED = true
  ```

- The open-label repository already has Actions turned on
  (**Settings → Repository → Actions**).

### 2. Get a registration token

1. Open the repository, then **Settings → Actions → Runners**.
2. Click **Create new runner** and copy the token.

A repository runner takes jobs only from open-label. To share it with other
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
  # Only if Gitea uses a certificate from your own CA (see step 5):
  options: "-v /etc/ssl/private-ca.crt:/etc/ssl/private-ca.crt:ro -e NODE_EXTRA_CA_CERTS=/etc/ssl/private-ca.crt"
  valid_volumes:
    - /etc/ssl/private-ca.crt
```

A label is a name that a workflow asks for with `runs-on`. The part after the name
says how the runner runs the job: here in a Docker container with the image
`gitea/runner-images:ubuntu-latest`. The open-label workflow chooses its own image
with `container:`, but it still needs a runner with the `ubuntu-latest` label.

### 5. Your CA certificate (if needed)

A Gitea server that is only on a private network often has a
certificate from your own CA, and containers do not trust it. Your computer trusts it,
so the CA is already installed there.

1. Copy the CA certificate (PEM) to the Linux runner host as `/etc/ssl/private-ca.crt`.
2. Keep the `options` and `valid_volumes` lines of step 4. They give each job container
   the file. The workflow adds it to the trusted certificates in its first step.
3. The runner itself also needs it. That is in the `SSL_CERT_DIR` line of step 6.

If Gitea has a public certificate, skip this step and delete the `options` and
`valid_volumes` lines.

### 6. Start the runner

Make `~/act-runner/compose.yaml`:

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
      SSL_CERT_DIR: /etc/ssl/certs:/private-ca   # only with your own CA
    volumes:
      - ./config.yaml:/config.yaml
      - ./data:/data                             # keeps the registration
      - /var/run/docker.sock:/var/run/docker.sock
      - /etc/ssl/private-ca.crt:/private-ca/private-ca.crt:ro   # only with your own CA
```

Then:

```sh
docker compose up -d
docker compose logs -f runner     # look for "runner: linux-runner ... declared successfully"
```

In **Settings → Actions → Runners**, the runner shows as **Idle**. After the first
start, `data/.runner` holds the runner's own credentials. You can delete the token line
from `.env`.

### 7. Check

Push any commit, or re-run the latest workflow on the **Actions** tab. The `CI`
workflow installs OpenLabel, runs ruff, and runs pytest with Postgres and MariaDB. The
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
| `ci.yml` | Each push to `main` and each pull request | ruff, ruff format, pytest with Postgres and MariaDB |
| `release.yml` (later) | A tag `vX.Y.Z` | Packages, signatures, a draft release on Gitea |
| `publish.yml` (later) | A Gitea release is published | Copies the release to GitHub |

## Part 3: the GitHub mirror

Do this when you want the source to be public.

1. **Check the commit authors.** The mirror shows the author name and email address of
   every commit. Run `git log --format='%an <%ae>' | sort -u` in the repository. If an
   address must not be public, ask before you mirror: the history must be rewritten
   first.
2. Make an empty public repository on GitHub, for example `open-label`. Do not add a
   README or a license file there.
3. On GitHub, make a fine-grained personal access token: **Settings → Developer
   settings → Fine-grained tokens**. Give it access to only that repository, with
   **Contents: Read and write**. Note the expiry date: the mirror stops when the token
   expires.
4. In Gitea, open the repository, then **Settings → Repository → Mirror settings →
   Push mirror**:
   - Git remote repository URL: `https://github.com/YOUR-NAME/open-label.git`
   - Username: your GitHub name. Password: the token.
   - Turn on **Sync when commits are pushed**.
5. Click **Synchronize now** and check the GitHub repository.

The publish workflow needs a second token, with **Contents: Read and write**, as the
Gitea Actions secret `GITHUB_RELEASE_TOKEN` (**Settings → Actions → Secrets**).

## Part 4: the Certum card (later)

This part is a plan. Check the paths again when the card arrives, because Certum's
software changes.

1. **Host:** plug the card reader into the host. Open the Linux runner host, then
   **Hardware → Add → USB Device → Use USB Vendor/Device ID**, and choose the reader.
   The VM keeps the reader after a restart.
2. **Linux runner host:** install the smart card service and check that it sees the card:

   ```sh
   sudo apt install pcscd pcsc-tools
   pcsc_scan          # shows the reader and the card; Ctrl+C to stop
   ```

3. **Test by hand first.** Install Certum's proCertum CardManager for Linux. Then list
   the card objects with `pkcs11-tool` and Certum's PKCS#11 module. The PIN is locked
   after a few wrong tries, so test with care and outside CI.
4. **A second runner for signing**, in its own folder, for example
   `~/act-runner-signing`. Use the same steps as part 1, but with:
   - the label `signing:docker://debian:trixie`;
   - in `config.yaml`, `container.options` that also contain
     `-v /run/pcscd:/run/pcscd`, and `/run/pcscd` in `valid_volumes`.

   Only the release workflow asks for `signing`. Normal CI jobs never see the card.
   The pcsc-lite version in the job container must work with the `pcscd` of the VM.
   Use the same Debian release in both.
5. **Secrets** (**Settings → Actions → Secrets**): `CERTUM_PIN` for the card PIN.
   `MINISIGN_KEY` and `MINISIGN_PASSWORD` for the checksum signing key.

## Troubleshooting

| Problem | Likely cause |
| --- | --- |
| Jobs stay in **Waiting** | No runner with the label in `runs-on` is online. Check `docker compose logs runner`. |
| `x509: certificate signed by unknown authority` in the runner log | The runner does not trust your CA. Check step 5 and `SSL_CERT_DIR`. |
| Checkout fails with a certificate error | The job container does not trust your CA. Check the `options` and `valid_volumes` lines. |
| The runner registers again at each start | The `data` folder is not kept. Check the `./data:/data` volume. |
| Services cannot be reached | `container.network` is not empty. Set it to `""`. |
