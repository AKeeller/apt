#!/usr/bin/env bash
set -euo pipefail

# Print one tab-separated row per pinned package and architecture.
shopt -s nullglob
manifests=(packages/*.json)
if (( ${#manifests[@]} == 0 )); then
  echo "No package manifests found in packages/" >&2
  exit 1
fi

# Check every manifest before making network requests.
supported=$(awk '/^Architectures:/ {for (i=2; i<=NF; i++) print $i}' config/distributions | jq -Rsc 'split("\n") - [""]')
for manifest in "${manifests[@]}"; do
  jq -ers --arg filename "$(basename "$manifest" .json)" --argjson supported "$supported" \
    -f scripts/manifest.jq "$manifest"
done
