#!/usr/bin/env bash
# Exercise the exact builder in a scratch directory without changing the host.
set -euo pipefail

source_dir=$PWD
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir config
cp "$source_dir/config/signing-subkey" config/
ln -s "$source_dir/keyring" keyring
ln -s "$source_dir/keys" keys

name=akeeller-archive-keyring
version=$(awk '$1 == "Version:" {print $2}' keyring/control)
deb="build/keyring/${name}_${version}_all.deb"
bash "$source_dir/scripts/build-keyring.sh"
mv "$deb" first.deb
bash "$source_dir/scripts/build-keyring.sh"
cmp first.deb "$deb"

dpkg-deb --raw-extract "$deb" unpacked
cmp keyring/control unpacked/DEBIAN/control
key="unpacked/usr/share/keyrings/$name.gpg"
cmp "keys/$name.gpg" "$key"
test "$(stat -c %a "$key")" = 644
# Reject maintainer scripts, symlinks and other unexpected payloads.
test "$(find unpacked ! -type d | sort)" = "$(printf '%s\n' unpacked/DEBIAN/control "$key")"

mv "$deb" second.deb
printf '%040d\n' 0 > config/signing-subkey
if bash "$source_dir/scripts/build-keyring.sh" > invalid.log 2>&1 || test -e "$deb"; then
  echo "Unexpected package with an unknown signing fingerprint" >&2
  exit 1
fi
echo "Verified reproducibility, package contents and rejection of an unknown signer"
