#!/usr/bin/env bash
# Only run as root inside a fresh, network-disabled test container.
set -euo pipefail
test -e /.dockerenv
test -f /snapshots/initial/quick-install.sh
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
name=akeeller-archive-keyring
key=/usr/share/keyrings/$name.gpg
source_file=/etc/apt/sources.list.d/akeeller.sources
mkdir /etc/apt/offline
echo 'Dir::Etc::sourcelist "-";
Dir::Etc::sourceparts "/etc/apt/offline";
APT::Get::Assume-Yes "true";' > /etc/apt/apt.conf.d/99fixture
ln -s "$source_file" /etc/apt/offline/akeeller.sources

# Run the copied commands as container root and supply local download bytes.
sudo() { "$@"; }
curl() {
  [[ $4 == https://apt.amoruso.dev/pool/* && $5 == -o ]] || return 1
  cp "/archive/${4#https://apt.amoruso.dev/}" "$6"
}
serve() { ln -sfn "/snapshots/$1" /archive; }
version() { dpkg-query -W -f='${Version}' "$1"; }
refresh() { source /archive/refresh-packages.sh; }
check_release() {
  cmp /archive/dists/stable/InRelease /var/lib/apt/lists/*_InRelease
}
reject() {
  if refresh > /tmp/rejection 2>&1; then
    echo "Unexpected acceptance of $1" >&2
    exit 1
  fi
  grep -Eim1 "$2" /tmp/rejection || { cat /tmp/rejection; exit 1; }
}

serve initial
if [[ $1 == recovery ]]; then
  dpkg -i /snapshots/expired/*.deb
  source /archive/add-source.sh
  reject "expired signing key" 'EXPKEYSIG|expired|not live'
  source /archive/install-key.sh
  refresh
  check_release
  test "$(version "$name")" = 1.1
  echo "Passed expired key recovery"
  exit 0
fi

test ! -e "$key"
test ! -e "$source_file"
source /archive/quick-install.sh
check_release
test "$(version example)" = 1.0.0
test "$(version "$name")" = 1.1
echo "Passed quick install"

serve rotated
reject "unknown signing subkey" 'NO_PUBKEY|missing key|no public key'
serve overlap
source /archive/upgrade-packages.sh
check_release
test "$(version "$name")" = 1.2
cmp "$key" "/archive/$name.gpg"
echo "Passed keyring upgrade under original signer"

serve rotated
refresh
check_release
# Replaying the original download must never replace a newer keyring.
serve initial
source /archive/install-key.sh
test "$(version "$name")" = 1.2
serve rotated
apt-cache policy example | grep -F 'file:/archive'
source /archive/remove-repository.sh
test ! -e "$key"
test ! -e "$source_file"
test "$(version example)" = 1.0.0
echo "Passed rotated signature and removal on $(dpkg --print-architecture)"
