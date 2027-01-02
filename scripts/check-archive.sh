#!/usr/bin/env bash
set -euo pipefail

root=${1:?expected archive directory}
cmp keys/akeeller-archive-keyring.gpg "$root/akeeller-archive-keyring.gpg"
# Every configured architecture must reference the same locally built package.
name=akeeller-archive-keyring
version=$(awk '$1 == "Version:" {print $2}' keyring/control)
file="pool/main/a/$name/${name}_${version}_all.deb"
digest=$(sha256sum "$root/$file" | awk '{print $1}')
for arch in $(awk '/^Architectures:/ {for (i=2; i<=NF; i++) print $i}' config/distributions); do
  awk -v name="$name" -v version="$version" -v file="$file" -v digest="$digest" '
    BEGIN { RS=""; FS="\n" }
    {
      split("", fields)
      for (i=1; i<=NF; i++) {
        key=$i
        sub(/:.*/, "", key)
        fields[key]=substr($i, length(key)+3)
      }
      if (fields["Package"] == name) {
        count++
        if (fields["Version"] != version || fields["Architecture"] != "all" ||
            fields["Filename"] != file || fields["SHA256"] != digest) bad=1
      }
    }
    END { if (count != 1 || bad) {
      print "Missing or inconsistent " name " in " FILENAME > "/dev/stderr"
      exit 1
    }}' "$root/dists/stable/main/binary-$arch/Packages"
done
cd "$root/dists/stable"
awk '/^SHA256:/ {sha=1; next} /^[^ ]/ {sha=0} sha {print $1 "  " $3}' Release |
  sha256sum -c -
awk '/^Filename: / {file=$2} /^SHA256: / {print $2 "  " file}' main/binary-*/Packages |
  (cd ../.. && sha256sum -c -)
