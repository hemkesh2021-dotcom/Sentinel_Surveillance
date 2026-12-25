#!/bin/bash
# Sentinel personal beta: download the files the asset manifest lists for the features you use, each checked against
# its size and SHA-256.
#
#   bash fetch-assets.sh                     core monitoring: the detector weights only (about 6.5 MB)
#   bash fetch-assets.sh --features LIST     also an optional feature's files: face (about 95 MB), chat (about 1.25 GB),
#                                            or both: --features face,chat. Core is always included
#   bash fetch-assets.sh --only ID           one file by its id in the manifest
#
# Into <prefix>/assets. A file that is already there and correct is kept; a file that is there and differs is never
# replaced or used; a download that does not match the manifest is deleted. Nothing is run or loaded. A file that is
# not downloaded now can be fetched later: this script only ever adds.
# The addresses and checksums are in manifest/assets.json (upstream source, revision, licence for each).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$HERE/lib/common.sh"
[ "$(id -u)" != 0 ] || beta_stop "run as your own user, without sudo"
beta_verify_package "$HERE"
beta_load_paths "$HERE"
beta_local_env "$HERE"
ONLY=(); WANTED=core
USAGE="usage: bash fetch-assets.sh [--features face|chat|face,chat | --only ID]"  # one selection, or none (core)
case "${1:-}" in
  "") [ $# -le 1 ] || { echo "$USAGE"; exit 2; } ;;  # nothing, or one empty argument: core; nothing may follow it
  --only) [ $# -ge 2 ] || beta_stop "--only needs an asset id"
          [ $# -eq 2 ] || { echo "$USAGE"; exit 2; }
          ONLY=(--only "$2") ;;
  --features) [ $# -ge 2 ] || beta_stop "--features needs a list: face, chat or face,chat (core is always included)"
              [ $# -eq 2 ] || { echo "$USAGE"; exit 2; }
              WANTED="core,$2" ;;
  *) echo "$USAGE"; exit 2 ;;
esac
python3 -I -B "$PKG/lib/beta.py" own --prefix "$PREFIX" assets || exit 1  # recorded before it is made
mkdir -p "$ASSETS" || exit 1
python3 -I -B "$PKG/lib/beta.py" fetch-assets --package "$PKG" --features "$WANTED" "${ONLY[@]}"; CODE=$?
if [ "$CODE" = 0 ]; then
  echo "Every file of the features asked for is in place and equals its checksum."
  echo "Next, for core monitoring: bash $PKG/guarded-build.sh engine   (visual chat also needs: bash $PKG/guarded-build.sh llama --jobs 2)"
fi
exit "$CODE"
