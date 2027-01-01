#!/usr/bin/env bash
set -euo pipefail
expected=$2
manpage=/usr/share/man/man1/smarthealth.1.gz
bash_file=/usr/share/bash-completion/completions/smarthealth
zsh_file=/usr/share/zsh/vendor-completions/_smarthealth
fish_file=/usr/share/fish/vendor_completions.d/smarthealth.fish

case "$1" in
  before)
    # APT must pull in smartmontools as a dependency.
    test ! -e /usr/sbin/smartctl
    ;;
  installed)
    test "$(dpkg-query -W -f='${Status}' smartmontools)" = 'install ok installed'
    smartctl --version | sed -n '1p'
    reported=$(smarthealth --version)
    echo "$reported"
    [[ $reported == "smarthealth $expected "* ]]
    gzip -dc "$manpage" | grep -i '^\.TH SMARTHEALTH 1'
    smarthealth completion bash | cmp - "$bash_file"
    smarthealth completion zsh | cmp - "$zsh_file"
    smarthealth completion fish | cmp - "$fish_file"
    ;;
  removed)
    for path in /usr/bin/smarthealth "$manpage" "$bash_file" "$zsh_file" "$fish_file"; do
      test ! -e "$path"
    done
    ;;
  *) exit 1 ;;
esac
