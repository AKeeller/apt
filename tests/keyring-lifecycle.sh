#!/usr/bin/env bash
set -euo pipefail
snapshots=$(mktemp -d)
trap 'rm -rf -- "$snapshots"' EXIT
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/scripts:/source/scripts:ro" -v "$PWD/config:/source/config:ro" \
  -v "$PWD/keyring:/source/keyring:ro" -v "$PWD/web:/source/web:ro" \
  -v "$PWD/tests:/source/tests:ro" -v "$snapshots:/snapshots" \
  "$1" bash /source/tests/keyring-fixtures.sh
# Let the unprivileged APT download user traverse the public snapshots.
chmod 755 "$snapshots"
for image in debian:bookworm-slim debian:trixie-slim; do
  for scenario in rotation recovery; do
    echo "Testing $image ($scenario)"
    docker run --rm --network none -v "$snapshots:/snapshots:ro" \
      -v "$PWD/tests/keyring-client.sh:/client.sh:ro" "$image" bash /client.sh "$scenario"
  done
done
