#!/usr/bin/env bash
# Runs inside a disposable, offline builder with read-only inputs under /source.
set -euo pipefail
python3 /source/tests/site.py
cd "$(mktemp -d)"
cp -R /source/scripts /source/config .
ln -s /source/{build,keyring,packages,web} .
mkdir keys public
suite=public/dists/stable

export GNUPGHOME="$PWD/fixture"
mkdir -m 700 "$GNUPGHOME"
gpg --batch --passphrase '' --quick-generate-key 'CI fixture' ed25519 cert 1d
primary=$(gpg --with-colons --list-keys | awk -F: '$1=="fpr" {print $10}')
gpg --batch --passphrase '' --quick-add-key "$primary" ed25519 sign 1d
gpg --with-colons --list-keys | awk -F: '$1=="fpr" {print $10}' | tail -1 > config/signing-subkey
gpg --export "$primary" > keys/akeeller-archive-keyring.gpg
# The disposable key must be inside the .deb as well as at the archive root.
bash scripts/build.sh

export TMPDIR="$PWD/temp"
mkdir "$TMPDIR"
reject() {
  if bash scripts/sign-ci.sh >result.log 2>&1; then
    echo "Unexpected signing success" >&2
    exit 1
  fi
  grep -F "$1" result.log
  test ! -e "$suite/InRelease"
  test ! -e "$suite/Release.gpg"
  test -z "$(ls -A "$TMPDIR")"
}

unset APT_GPG_PRIVATE_KEY
reject "Missing apt-signing"
export APT_GPG_PRIVATE_KEY
APT_GPG_PRIVATE_KEY=$(gpg --armor --export-secret-keys "$primary")
reject "Expected only the configured signing subkey"
APT_GPG_PRIVATE_KEY=$(gpg --armor --export-secret-subkeys "$primary")
cp config/signing-subkey expected
echo "$primary" > config/signing-subkey
reject "Expected only the configured signing subkey"
mv expected config/signing-subkey
bash scripts/sign-ci.sh
unset APT_GPG_PRIVATE_KEY
test -z "$(ls -A "$TMPDIR")"
bash scripts/verify.sh

# Use APT itself to resolve the shared package from each signed index.
# Isolate the source and lists so host architecture and mirrors cannot mask gaps.
name=akeeller-archive-keyring
version=$(awk '$1 == "Version:" {print $2}' keyring/control)
package="public/pool/main/a/$name/${name}_${version}_all.deb"
dpkg-deb -x "$package" extracted
key="$PWD/extracted/usr/share/keyrings/$name.gpg"
cmp "$key" "keys/$name.gpg"
for arch in $(awk '/^Architectures:/ {for (i=2; i<=NF; i++) print $i}' config/distributions); do
  echo "deb [arch=$arch signed-by=$key] file:$PWD/public stable main" > fixture.list
  mkdir -p "lists-$arch/partial"
  options=(-o "APT::Architecture=$arch" -o "APT::Architectures::=$arch"
           -o "Dir::Etc::sourcelist=$PWD/fixture.list" -o Dir::Etc::sourceparts=-
           -o "Dir::State::lists=$PWD/lists-$arch" -o "Dir::Cache=$PWD/lists-$arch"
           -o APT::Sandbox::User=root)
  apt-get "${options[@]}" -qq --error-on=any update
  candidate=$(LC_ALL=C apt-cache "${options[@]}" policy "$name" | awk '/Candidate:/ {print $2}')
  test "$candidate" = "$version"
  uri=$(apt-get "${options[@]}" --print-uris download "$name")
  [[ $uri == "'file:$PWD/$package'"* ]]
  echo "APT resolved $name $candidate on $arch"
done
