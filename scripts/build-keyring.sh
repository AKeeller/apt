#!/usr/bin/env bash
set -euo pipefail
umask 022

name=akeeller-archive-keyring
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"
root="$work/package"
install -Dm644 keyring/control "$root/DEBIAN/control"

# Export only the public certificate containing the configured signer.
# Keep every subkey on that certificate so rotations can overlap.
key="$root/usr/share/keyrings/$name.gpg"
mkdir -p "$(dirname "$key")"
signer=$(cat config/signing-subkey)
[[ $signer =~ ^[0-9A-F]{40}$ ]] || { echo "Invalid signing fingerprint" >&2; exit 1; }
gpg --batch --no-autostart --import "keys/$name.gpg"
gpg --batch --no-autostart --export "$signer" > "$key"
test -s "$key"
cmp "keys/$name.gpg" "$key"

# Cap all package timestamps at 2027-01-01 UTC for repeatable builds.
export SOURCE_DATE_EPOCH=1798761600
output=${1:-build/keyring}
mkdir -p "$output"
dpkg-deb --root-owner-group --build "$root" "$output"
