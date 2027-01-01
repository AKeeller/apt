#!/usr/bin/env bash
# Read the validated plan once, then isolate each installation from the others.
set -euo pipefail
plan=$(cat)
failed=0
tested=0
for image in "$@"; do
  arch=$(docker run --rm --network none "$image" dpkg --print-architecture)
  count=0
  while IFS=$'\t' read -r name repository version target digest; do
    [[ $target == "$arch" ]] || continue
    echo "Testing $name $version on $image ($arch)"
    count=$((count + 1))
    tested=$((tested + 1))
    docker run --rm -v "$PWD/public:/archive:ro" -v "$PWD/tests:/tests:ro" \
      "$image" bash /tests/install.sh "$name" "$version" "$digest" || failed=1
  done <<< "$plan"
  if (( count == 0 )); then
    echo "Skipping $image: no packages for $arch"
  fi
done
if (( tested == 0 )); then
  echo "No compatible package and image pairs were tested" >&2
  exit 1
fi
exit "$failed"
