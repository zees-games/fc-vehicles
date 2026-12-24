#!/bin/bash
# Publishes addons/fc_vehicles as the fc-vehicles pack.
#   GS_SITE=https://tmcdev.net bash tools/publish.sh VERSION --lock /tmp/fcv-lock.json --token-file ~/.config/gs/creator-token-dev [--dry-run]
# Give --lock a file outside the repo.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
V=${1:?usage: tools/publish.sh VERSION [publish_pack.sh flags]}; shift
# Every other addon folder is a linked dependency: leave it out by name.
EX=(); for d in "$HERE"/addons/*/; do n="$(basename "$d")"; [ "$n" = fc_vehicles ] || EX+=(--exclude-dir "$n"); done
"$HERE/../gs-cloud/tools/publish_pack.sh" publish --source "$HERE" --id fc-vehicles --version "$V" "${EX[@]}" "$@"
