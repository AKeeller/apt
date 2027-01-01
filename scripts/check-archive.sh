#!/usr/bin/env bash
set -euo pipefail

root=${1:?expected archive directory}
cmp keys/akeeller-archive-keyring.gpg "$root/akeeller-archive-keyring.gpg"
cd "$root/dists/stable"
awk '/^SHA256:/ {sha=1; next} /^[^ ]/ {sha=0} sha {print $1 "  " $3}' Release |
  sha256sum -c -
awk '/^Filename: / {file=$2} /^SHA256: / {print $2 "  " file}' main/binary-*/Packages |
  (cd ../.. && sha256sum -c -)
