#!/bin/bash
# Sentinel personal beta: remove what the installer made.
#
#   bash uninstall.sh [--keep-assets] [--yes] [--delete-data] [--preview]   from an installed package
#   bash uninstall.sh --prefix DIR [...the same options]                     from anywhere, the extracted archive included
#
# Removes only what the installer's own record (<prefix>/install-manifest.txt) names: the package, its Python
# environment, its model files and builds (unless --keep-assets), the libraries' caches and temporary files
# (<prefix>/cache and <prefix>/tmp, in both forms) and its two record files. Nothing else in the prefix. No sudo.
# Your data directory (configuration, the zones saved from the dashboard, the device-artifacts record, enrollment,
# run and build records), two choices:
#   - by default it is KEPT, unchanged, and its place is shown (for an upgrade or a reinstall);
#   - --delete-data also DELETES the Sentinel data in it, after showing every item it would delete and everything it
#     keeps (what Sentinel did not make), and only when you type DELETE (--yes never answers it). The items are found
#     by location; nothing is read or decrypted, so it needs neither the Python environment nor python3-cryptography.
#     Each is looked at again after it is deleted; anything left is reported and nothing of the app is removed then.
# --preview shows what either choice would remove or delete, and changes nothing.
# It refuses while anything from the installation is running. It can always be finished: it first leaves
# <prefix>/uninstall.sh, which removes whatever is still the installer's (kept assets, or the rest of an interrupted
# uninstall or of an interrupted deletion of your data, with --delete-data again) and then itself.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$HERE/lib/common.sh"
[ "$(id -u)" != 0 ] || beta_stop "run as your own user, without sudo"
PREFIX=""; REST=()
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) [ $# -ge 2 ] || beta_stop "--prefix needs a directory"; PREFIX="$2"; shift 2 ;;
    --keep-assets|--yes|--delete-data|--preview) REST+=("$1"); shift ;;
    *) echo "usage: bash uninstall.sh [--prefix DIR] [--keep-assets] [--yes] [--delete-data] [--preview]"; exit 2 ;;
  esac
done
if [ -z "$PREFIX" ]; then
  [ "$(basename "$HERE")" = package ] && [ -f "$(dirname "$HERE")/install-manifest.txt" ] \
    || beta_stop "this copy is not installed. Name the installation: bash uninstall.sh --prefix DIR"
  PREFIX="$(dirname "$HERE")"
fi
cd / && exec python3 -I -B "$HERE/lib/beta.py" uninstall --prefix "$PREFIX" "${REST[@]}"
