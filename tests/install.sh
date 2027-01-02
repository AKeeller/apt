#!/usr/bin/env bash
# Run only inside a fresh distribution container launched by make test.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
name=${1:?expected package name}
expected=${2:?expected package version}
digest=${3:?expected package digest}
arch=$(dpkg --print-architecture)
trap 'echo "Install test failed for $name on line $LINENO: $BASH_COMMAND" >&2' ERR

hook() {
  if [[ -f /tests/packages/$name.sh ]]; then
    bash /tests/packages/"$name.sh" "$1" "$expected"
  fi
}

if [[ ${4:-} == production ]]; then
  # Exit 42 distinguishes distribution mirror/bootstrap failures from APT archive failures.
  apt-get -qq --error-on=any -o Acquire::Retries=2 update || exit 42
  apt-get -yqq --no-install-recommends install ca-certificates diffutils || exit 42
  dpkg -i /keyring.deb
  key=/usr/share/keyrings/akeeller-archive-keyring.gpg
  cmp "$key" /trusted.gpg
  origin=https://apt.amoruso.dev/
else
  key=/etc/apt/keyrings/akeeller.gpg
  install -Dm644 /archive/akeeller-archive-keyring.gpg "$key"
  origin=file:/archive
fi
cat >/etc/apt/sources.list.d/akeeller.sources <<SOURCE
Types: deb
URIs: $origin
Suites: stable
Components: main
Signed-By: $key
SOURCE

apt-get -qq --error-on=any -o Acquire::Retries=2 update
apt-cache policy "$name"
candidate=$(apt-cache policy "$name" | awk '/Candidate:/ {print $2}')
test "$candidate" = "$expected"
# Reject a same-version package from a distribution mirror or stale archive.
uri=$(apt-get --print-uris download "$name")
echo "$uri"
[[ $uri == "'${origin%/}/pool/"* ]]
[[ $uri == *"SHA256:$digest"* ]]

hook before
# Minimal images normally skip man pages. Exercise normal server unpacking.
apt-get -y -qq --no-install-recommends \
  -o 'Dpkg::Options::=--path-include=/usr/share/man/*' install "$name"
test "$(dpkg-query -W -f='${Status}' "$name")" = 'install ok installed'
test "$(dpkg-query -W -f='${Version}' "$name")" = "$expected"
test "$(dpkg-query -W -f='${Architecture}' "$name")" = "$arch"
apt-get check -qq
hook installed

apt-get -y -qq remove "$name"
status=$(dpkg-query -W -f='${db:Status-Status}' "$name" 2>/dev/null || true)
[[ -z $status || $status == config-files || $status == not-installed ]]
hook removed
apt-get -y -qq purge "$name"
status=$(dpkg-query -W -f='${db:Status-Status}' "$name" 2>/dev/null || true)
[[ -z $status || $status == not-installed ]]
echo "Passed $name $expected on $arch"
