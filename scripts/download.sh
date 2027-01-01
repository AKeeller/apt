#!/usr/bin/env bash
set -euo pipefail

plan=$(mktemp)
partial=
cleanup() {
  rm -f -- "$plan"
  if [[ -n $partial ]]; then rm -f -- "$partial"; fi
}
trap cleanup EXIT

bash scripts/plan.sh > "$plan"

verify() {
  local file=$1
  if ! printf '%s  %s\n' "$digest" "$file" | sha256sum --check --status; then
    echo "SHA-256 mismatch for $filename" >&2
    return 1
  fi
  if [[ $(dpkg-deb -f "$file" Package) != "$name" ||
        $(dpkg-deb -f "$file" Version) != "$version" ||
        $(dpkg-deb -f "$file" Architecture) != "$arch" ]]; then
    echo "Debian metadata mismatch for $filename" >&2
    return 1
  fi
}

while IFS=$'\t' read -r name repository version arch digest; do
  filename="${name}_${version}_${arch}.deb"
  directory="build/downloads/$name/$version"
  target="$directory/$filename"
  mkdir -p "$directory"
  if [[ -f $target ]]; then
    if verify "$target"; then
      echo "Verified cached $filename"
      continue
    fi
    rm -f -- "$target"
  fi

  # Only rename a complete, verified file into the cache.
  echo "Downloading $filename"
  partial=$(mktemp "$directory/.download.XXXXXXXX")
  curl --fail --silent --show-error --location --proto '=https' --retry 3 \
    --connect-timeout 15 --max-time 300 --output "$partial" \
    "https://github.com/$repository/releases/download/v$version/$filename"
  verify "$partial"
  chmod 0644 "$partial"
  mv -fT "$partial" "$target"
  partial=
  echo "Verified $filename"
done < "$plan"
