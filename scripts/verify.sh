#!/usr/bin/env bash
set -euo pipefail

suite=public/dists/stable
signatures=${1:-$suite}
subkey=$(cat config/signing-subkey)
# Trust only the committed keyring, independently of the user's GPG setup.
GNUPGHOME=$(mktemp -d)
export GNUPGHOME
trap 'rm -rf -- "$GNUPGHOME"' EXIT

verify_signature() {
  gpgv --keyring "$PWD/keys/akeeller-archive-keyring.gpg" --status-fd 1 "$@" |
    awk -v expected="$subkey" '
      $2 == "VALIDSIG" { count++; signer=$3 }
      END { if (count != 1 || signer != expected) {
        print "Expected one signature from " expected > "/dev/stderr"
        exit 1
      }}'
}

verify_signature "$signatures/Release.gpg" "$suite/Release"
verify_signature --output "$GNUPGHOME/Release" "$signatures/InRelease"
cmp "$GNUPGHOME/Release" "$suite/Release"
bash scripts/check-archive.sh public
echo "Verified both signatures and archive contents"
