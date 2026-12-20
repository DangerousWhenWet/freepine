# The container of the CI package job (#278): Debian 12 (glibc 2.36, so the package runs
# on newer systems too) and Python 3.13 with the system packages that the build needs.
# ci.yml names the image by the start of this file's SHA-256. After a change here, build
# and push a new image: .gitea/ci-images/build.sh (docs/ci-setup.md, "CI images").
FROM python:3.13-slim-bookworm

# git and node for the actions; objdump and file for the build; Skia; Qt WebEngine for
# the bundle and the self-test.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git nodejs binutils file \
      libgl1 libegl1 libfontconfig1 libglib2.0-0 \
      libnss3 libxkbcommon0 libxkbfile1 libxcomposite1 libxdamage1 libxfixes3 \
      libxrandr2 libxtst6 libasound2 libdbus-1-3 \
 && rm -rf /var/lib/apt/lists/*
