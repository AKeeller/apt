#!/usr/bin/env bash
# Run only inside the disposable distribution containers launched by make test.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
expected=${1:?expected smarthealth version}
arch=$(dpkg --print-architecture)
trap 'echo "Install test failed on line $LINENO: $BASH_COMMAND" >&2' ERR

install -Dm644 /archive/akeeller-archive-keyring.gpg /etc/apt/keyrings/akeeller.gpg
cat >/etc/apt/sources.list.d/akeeller.sources <<'SOURCE'
Types: deb
URIs: file:/archive
Suites: stable
Components: main
Signed-By: /etc/apt/keyrings/akeeller.gpg
SOURCE

apt-get -qq --error-on=any -o Acquire::Retries=2 update
apt-cache policy smarthealth
candidate=$(apt-cache policy smarthealth | awk '/Candidate:/ {print $2}')
test "$candidate" = "$expected"

# Request only smarthealth so APT must resolve smartmontools itself.
test ! -e /usr/sbin/smartctl
# Minimal images exclude man pages by default. Exercise normal desktop/server unpacking.
apt-get -y -qq --no-install-recommends \
  -o 'Dpkg::Options::=--path-include=/usr/share/man/*' install smarthealth
test "$(dpkg-query -W -f='${Version}' smarthealth)" = "$expected"
test "$(dpkg-query -W -f='${Architecture}' smarthealth)" = "$arch"
test "$(dpkg-query -W -f='${Status}' smartmontools)" = 'install ok installed'
smartctl --version | sed -n '1p'
reported=$(smarthealth --version)
echo "$reported"
[[ $reported == "smarthealth $expected "* ]]

manpage=/usr/share/man/man1/smarthealth.1.gz
bash_file=/usr/share/bash-completion/completions/smarthealth
zsh_file=/usr/share/zsh/vendor-completions/_smarthealth
fish_file=/usr/share/fish/vendor_completions.d/smarthealth.fish
gzip -dc "$manpage" | grep -i '^\.TH SMARTHEALTH 1'
smarthealth completion bash | cmp - "$bash_file"
smarthealth completion zsh | cmp - "$zsh_file"
smarthealth completion fish | cmp - "$fish_file"

apt-get -y -qq remove smarthealth
for path in /usr/bin/smarthealth "$manpage" "$bash_file" "$zsh_file" "$fish_file"; do
  test ! -e "$path"
done
echo "Passed smarthealth $expected on $arch"
