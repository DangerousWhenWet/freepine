#!/bin/sh
# Download the two canvas libraries from the npm registry into vendor/ (not committed).
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
curl -sf https://registry.npmjs.org/konva/-/konva-10.14.0.tgz | tar xz -C "$tmp"
curl -sf https://registry.npmjs.org/fabric/-/fabric-7.4.0.tgz | tar xz -C "$tmp" --transform 's,^package,fabric,'
rm -rf vendor && mkdir -p vendor/fabric
cp -r "$tmp/package/lib" vendor/konva
cp "$tmp/fabric/dist/index.min.mjs" vendor/fabric/index.js
rm -rf "$tmp"
