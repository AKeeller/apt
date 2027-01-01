#!/usr/bin/env bash
# The protected signing step receives one unencrypted signing subkey.
set -euo pipefail
set +x
: "${APT_GPG_PRIVATE_KEY:?Missing apt-signing environment secret}"
# Keep the armored key out of child process environments.
export -n APT_GPG_PRIVATE_KEY

GNUPGHOME=$(mktemp -d)
export GNUPGHOME
cleanup() {
  gpgconf --kill gpg-agent || true
  rm -rf -- "$GNUPGHOME"
}
trap cleanup EXIT

printf '%s\n' "$APT_GPG_PRIVATE_KEY" | gpg --no-options --batch --import
unset APT_GPG_PRIVATE_KEY

# GPG marks an unavailable primary key with # and a local secret subkey with +.
gpg --no-options --batch --with-colons --list-secret-keys |
  awk -F: -v expected="$(cat config/signing-subkey)" '
    $1 == "sec" { primaries++; if ($15 != "#") invalid=1 }
    $1 == "ssb" { subkeys++; if ($15 != "+") invalid=1; next_fpr=1 }
    $1 == "fpr" && next_fpr { signer=$10; next_fpr=0 }
    END {
      if (invalid || primaries != 1 || subkeys != 1 || signer != expected) {
        print "Expected only the configured signing subkey. Check the CI export." > "/dev/stderr"
        exit 1
      }
    }'

bash scripts/sign.sh
