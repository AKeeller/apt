#!/usr/bin/env bash
set -euo pipefail

# Keep the database and configuration inside the disposable container.
repo=$(mktemp -d)
mkdir "$repo/conf"
cp config/distributions "$repo/conf/"
bash scripts/plan.sh > "$repo/plan"

packages=()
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
(
  cd "$stage/dists/stable"
  awk '/^SHA256:/ {sha=1; next} /^[^ ]/ {sha=0} sha {print $1 "  " $3}' Release |
    sha256sum --check
  awk '/^Filename: / {file=$2} /^SHA256: / {print $2 "  " file}' main/binary-*/Packages |
    (cd ../.. && sha256sum --check)
)
for entry in dists pool akeeller-archive-keyring.gpg; do
  rm -rf -- "public/$entry"
  mv "$stage/$entry" public/
done
echo "Unsigned archive ready in public/"
