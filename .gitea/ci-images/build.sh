#!/bin/sh
# Build and push the CI images (#278). Run it where Docker is logged in to the registry.
#
# Usage: .gitea/ci-images/build.sh PREFIX [NAME...]
#   PREFIX  registry host and owner: the value of the Actions variable CI_IMAGES
#   NAME    test, package (default: both)
#
# The tag is NAME-<first 12 characters of the Dockerfile's SHA-256>, as ci.yml expects
# (tests/test_ci_images.py checks it). --pull takes the newest base image, so a rebuild
# also brings Debian's and Python's updates.
set -eu
prefix=$1
shift
here=$(dirname "$0")
[ $# -gt 0 ] || set -- test package
for name in "$@"; do
  file="$here/$name.Dockerfile"
  tag="$name-$(tr -d '\r' < "$file" | sha256sum | cut -c1-12)"
  docker build --pull -t "$prefix/open-label-ci:$tag" -f "$file" "$here"
  docker push "$prefix/open-label-ci:$tag"
  echo "pushed $prefix/open-label-ci:$tag"
done
