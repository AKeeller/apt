#!/usr/bin/env bash
# Build all snapshots inside the disposable builder. Only public files leave it.
set -euo pipefail
cd "$(mktemp -d)"
cp -R /source/{config,keyring,scripts,web} .
mkdir keys public packages
export GNUPGHOME="$PWD/gnupg"
mkdir -m 700 "$GNUPGHOME"

# A real native .deb with no mirror dependencies keeps APT fully offline.
arch=$(dpkg --print-architecture)
echo example > config/featured-package
mkdir -p example/DEBIAN build/downloads/example/1.0.0
cat > example/DEBIAN/control <<EOF
Package: example
Section: utils
Priority: optional
Version: 1.0.0
Architecture: $arch
Maintainer: Test <test@example.invalid>
Description: Offline APT lifecycle fixture
EOF
deb="build/downloads/example/1.0.0/example_1.0.0_${arch}.deb"
dpkg-deb --root-owner-group --build example "$deb"
cat > packages/example.json <<EOF
{"name":"example","version":"1.0.0","repository":"test/example",
 "architectures":{"$arch":"$(sha256sum "$deb" | cut -d' ' -f1)"}}
EOF

# Backdate only the fixture keys. Clients use their real clocks throughout.
past=$(( $(date +%s) - 7*86400 ))
generate=(gpg --batch --passphrase '')
"${generate[@]}" --faked-system-time "$past" --quick-generate-key 'Lifecycle fixture' ed25519 cert 1y
primary=$(gpg --with-colons --list-keys | awk -F: '$1=="fpr" {print $10}')
last_signer() {
  gpg --with-colons --list-keys | awk -F: '$1=="fpr" {print $10}' | tail -1
}
"${generate[@]}" --faked-system-time "$past" --quick-add-key "$primary" ed25519 sign 1d
old=$(last_signer)
echo "$old" > config/signing-subkey
key=keys/akeeller-archive-keyring.gpg
gpg --export "$primary" > "$key"
sed -i 's/^Version:.*/Version: 1.0/' keyring/control
bash scripts/build-keyring.sh /snapshots/expired

snapshot() {
  local stage=$1 version=$2 signer=$3
  echo "$signer" > config/signing-subkey
  sed -i "s/^Version:.*/Version: $version/" keyring/control
  gpg --export "$primary" > "$key"
  bash scripts/build.sh
  # Match the protected CI environment, even while two public subkeys coexist.
  APT_GPG_PRIVATE_KEY=$(gpg --armor --export-secret-subkeys "$signer!")
  export APT_GPG_PRIVATE_KEY
  bash scripts/sign-ci.sh
  unset APT_GPG_PRIVATE_KEY
  mv public "/snapshots/$stage"
  mkdir public
  python3 /source/tests/export-commands.py "/snapshots/$stage" "$signer"
}

"${generate[@]}" --quick-set-expire "$primary" 30d "$old"
snapshot initial 1.1 "$old"
"${generate[@]}" --quick-add-key "$primary" ed25519 sign 60d
new=$(last_signer)
test "$old" != "$new"
snapshot overlap 1.2 "$old"
snapshot rotated 1.2 "$new"
cmp /snapshots/{overlap,rotated}/pool/main/a/akeeller-archive-keyring/*.deb
