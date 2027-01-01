#!/usr/bin/env bash
set -euo pipefail

suite=public/dists/stable
subkey=$(cat config/signing-subkey)
[[ $subkey =~ ^[0-9A-F]{40}$ ]] || { echo "Invalid signing subkey fingerprint" >&2; exit 1; }

# The exclamation mark forces GPG to use exactly the archive signing subkey.
signer=(gpg --no-options --local-user "$subkey!" --digest-algo SHA256)
stage=$(mktemp -d "$suite/.sign.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
"${signer[@]}" --output "$stage/InRelease" --clearsign "$suite/Release"
"${signer[@]}" --output "$stage/Release.gpg" --armor --detach-sign "$suite/Release"

bash scripts/verify.sh "$stage"
mv "$stage/Release.gpg" "$stage/InRelease" "$suite/"
