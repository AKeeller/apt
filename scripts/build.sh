#!/usr/bin/env bash
set -euo pipefail

# Keep the database and configuration inside the disposable container.
repo=$(mktemp -d)
mkdir "$repo/conf"
cp config/distributions "$repo/conf/"
bash scripts/plan.sh > "$repo/plan"

# Always build from this checkout, never from a cached standalone package.
bash scripts/build-keyring.sh "$repo/keyring"
packages=("$repo"/keyring/akeeller-archive-keyring_*_all.deb)
while IFS=$'\t' read -r name repository version arch digest; do
  file="build/downloads/$name/$version/${name}_${version}_${arch}.deb"
  printf '%s  %s\n' "$digest" "$file" | sha256sum --check
  packages+=("$file")
done < "$repo/plan"

reprepro -b "$repo" -C main includedeb stable "${packages[@]}"
reprepro -b "$repo" check stable
reprepro -b "$repo" checkpool
reprepro -b "$repo" list stable

# Prepare a complete replacement before touching the previous archive.
stage=$(mktemp -d public/.stage.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
cp -R "$repo/dists" "$repo/pool" "$stage/"
cp keys/akeeller-archive-keyring.gpg "$stage/"
bash scripts/check-archive.sh "$stage"
cmp "${packages[0]}" "$stage/pool/main/a/akeeller-archive-keyring/${packages[0]##*/}"
python3 scripts/generate-site.py "$stage" "$repo/plan"
for entry in dists pool akeeller-archive-keyring.gpg index.html style.css script.js favicon.svg; do
  rm -rf -- "public/$entry"
  mv "$stage/$entry" public/
done
echo "Unsigned archive ready in public/"
