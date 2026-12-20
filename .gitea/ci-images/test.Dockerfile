# The container of the CI test job (#278): Debian 13 and Python 3.13 with the system
# packages that the tests need, so a job does not install them each time.
# ci.yml names the image by the start of this file's SHA-256. After a change here, build
# and push a new image: .gitea/ci-images/build.sh (docs/ci-setup.md, "CI images").
FROM python:3.13-slim

# git and node for the actions; database clients; Skia and fonts; Ghostscript (dot
# test); CUPS and the ptouch driver (driver test); minisign (release test); Qt
# WebEngine (browser tests).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git nodejs postgresql-client mariadb-client \
      libgl1 libegl1 libfontconfig1 libglib2.0-0 fontconfig fonts-dejavu-core \
      ghostscript cups cups-client printer-driver-ptouch minisign \
      libnss3 libxkbcommon0 libxkbfile1 libxcomposite1 libxdamage1 libxfixes3 \
      libxrandr2 libxtst6 libasound2t64 \
 && rm -rf /var/lib/apt/lists/*
