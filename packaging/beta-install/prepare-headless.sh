#!/bin/bash
# Sentinel personal beta: headless preparation, a separate step of its own (beta.2 O2). It is never part of a launch:
# start.sh closes no program, stops no desktop, drops no cache and never asks for sudo. Only visual chat needs a
# headless session (its memory figures were measured on the reference device with no desktop running); core
# monitoring and face recognition never need this step. For a Jetson whose owner decides to run it headless.
#   bash prepare-headless.sh            shows what it would change, then asks before each of its two steps
#   bash prepare-headless.sh --restore  starts the desktop again, only if this step stopped it, only when no run goes on
# Each privileged step runs only on its own typed word, and Enter skips it:
#   STOP-DESKTOP   sudo systemctl stop display-manager (nothing is disabled: it comes back at the next boot too)
#   DROP-CACHE     sync; sudo sysctl -w vm.drop_caches=1 (once; nothing to undo, the cache fills again by itself)
#   RESTORE        sudo systemctl start display-manager (--restore), only for a desktop this step stopped
# It closes no program, by name or otherwise, and signals no process. Before STOP-DESKTOP it lists the logged-in
# graphical sessions that would end with the desktop. Run it from a plain SSH shell, never from a terminal inside the
# desktop it would stop. What it did is recorded in <data dir>/observe/headless-preparation.txt as it happens.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$HERE/lib/common.sh"

# ---- site block ----
MEMINFO=/proc/meminfo
# ---- end of site block ----

stop_now() { printf '\a'; echo "STOP: $*"; exit 1; }
USAGE="usage: bash prepare-headless.sh [--restore]"
MODE=prepare
case "$#:${1:-}" in
  0:) ;;
  1:--restore) MODE=restore ;;
  *) echo "$USAGE"; exit 2 ;;
esac
[ "$(id -u)" != 0 ] || stop_now "run as your own user, without sudo (sudo is asked for each step itself)"
beta_load_paths "$HERE"
beta_verify_package "$PKG"
[ -t 0 ] && [ -t 1 ] || stop_now "run this in an interactive SSH shell: each step waits for your typed word"
RECORD="$OBS_ROOT/headless-preparation.txt"
trap 'stop_now "interrupted; nothing more was done (what was done is recorded in $RECORD)"' INT TERM HUP

meminfo() { awk -v k="$1:" '$1==k && NF==3 && $2 ~ /^[0-9]+$/ && $3=="kB" {print $2*1024}' "$MEMINFO"; }
memory() { echo "Memory now: MemFree $(meminfo MemFree || true) B, MemAvailable $(meminfo MemAvailable || true) B."; }
desktop() { local state; state="$(systemctl is-active display-manager 2>/dev/null | head -n 1)"; echo "${state:-unknown}"; }
note() {
  mkdir -p -m 700 "$OBS_ROOT" && touch "$RECORD" && chmod 600 "$RECORD" && echo "$1 utc=$(date -u +%FT%TZ)" >> "$RECORD" \
    || stop_now "could not write $RECORD"
}
# the last thing recorded about the desktop: whether this step stopped it and has not seen it back since
last_desktop() { grep -E '^desktop_(stopped_by_prepare_headless|restored|found_running) ' "$RECORD" 2>/dev/null | tail -n 1 | cut -d' ' -f1; }
run_going() {
  pgrep -u "$(id -u)" -f -- "-m sentinel\.cli run" >/dev/null 2>&1 || pgrep -u "$(id -u)" -x llama-server >/dev/null 2>&1
}

if [ "$MODE" = restore ]; then
  if [ "$(last_desktop)" != desktop_stopped_by_prepare_headless ]; then
    echo "This step has not stopped the desktop (nothing in $RECORD says so): nothing to restore."
    echo "It never starts a desktop it did not stop."
    exit 0
  fi
  STATE="$(desktop)"
  if [ "$STATE" = active ]; then
    note "desktop_found_running"
    echo "The desktop is running again already; nothing to do."
    exit 0
  fi
  # a desktop that starts while a run goes on can take the memory the run needs: the memory guard would stop it
  if run_going; then stop_now "a Sentinel run is still going: restore the desktop after its OBS_exit. Nothing was changed"; fi
  echo "The desktop (display-manager) is $STATE; this step stopped it ($(grep '^desktop_stopped_by_prepare_headless ' "$RECORD" | tail -n 1 | cut -d' ' -f2))."
  read -rp 'type RESTORE to start it again now (sudo systemctl start display-manager; sudo may ask your password), or press Enter to leave it stopped: ' A || A=""
  [ "$A" = RESTORE ] || { echo "Left as it is: the desktop stays stopped. bash $PKG/prepare-headless.sh --restore asks again."; exit 0; }
  sudo -v || stop_now "sudo was not authenticated; the desktop was left stopped"
  if sudo systemctl start display-manager; then
    note "desktop_restored"
    echo "The desktop was started again."
    exit 0
  fi
  note "desktop_restore_failed"
  printf '\a'
  echo "The desktop did NOT start. To recover it: sudo systemctl start display-manager (once more); if it fails again,"
  echo "journalctl -b -u display-manager says why. Nothing was disabled, so a reboot also starts it."
  echo "bash $PKG/prepare-headless.sh --restore can be run again: the stop is still recorded as not undone."
  exit 1
fi

# ---- the preview: what each step would change ----
STATE="$(desktop)"
echo "=========================== HEADLESS PREPARATION ==========================="
echo "  A separate step: no launch runs it. start.sh needs it only for visual chat."
echo "  Nothing below happens unless you type its word; Enter skips it."
echo "============================================================================"
memory
DONE=""
if [ "$STATE" = active ]; then
  echo "The desktop (display-manager) is active. STOP-DESKTOP would end these logged-in graphical sessions:"
  if SESSIONS="$(loginctl list-sessions --no-legend 2>/dev/null)"; then
    FOUND=0
    while read -r ID _; do
      [ -n "$ID" ] || continue
      INFO="$(loginctl show-session "$ID" -p Name -p Type -p State -p Class 2>/dev/null)" || continue
      TYPE="$(sed -n 's/^Type=//p' <<<"$INFO")"
      case "$TYPE" in x11|wayland|mir) ;; *) continue ;; esac
      FOUND=1
      echo "  - session $ID of $(sed -n 's/^Name=//p' <<<"$INFO"): $TYPE, $(sed -n 's/^State=//p' <<<"$INFO")"
    done <<<"$SESSIONS"
    [ "$FOUND" = 1 ] || echo "  - none is logged in now (the login screen ends)"
  else
    echo "  - the sessions could not be listed (loginctl): assume that every graphical session on this device ends"
  fi
  echo "Every program open in them ends with them, and unsaved work in them is lost. A remote desktop (VNC or similar)"
  echo "started another way is not ended by this, and keeps its memory: close it yourself if it is not needed."
  case "${XDG_SESSION_TYPE:-}" in
    x11|wayland|mir) stop_now "this shell runs inside a desktop session, which STOP-DESKTOP would end with this shell. Use a plain SSH shell from another machine. Nothing was changed" ;;
  esac
  read -rp 'type STOP-DESKTOP to stop it now (sudo may ask your password), or press Enter to leave it running: ' A || A=""
  if [ "$A" = STOP-DESKTOP ]; then
    sudo -v || stop_now "sudo was not authenticated; nothing was changed"
    note "desktop_stop_requested"
    if sudo systemctl stop display-manager; then
      note "desktop_stopped_by_prepare_headless"
      DONE="the desktop was stopped"
    else
      note "desktop_stop_failed"
      stop_now "the desktop did not stop (above); nothing else was done. Its state now: $(desktop)"
    fi
  else
    echo "The desktop was left running. Visual chat cannot be launched while it runs."
  fi
else
  echo "The desktop (display-manager) is $STATE: no graphical session to end, nothing to stop."
fi
echo "DROP-CACHE releases the page cache once: sync; sudo sysctl -w vm.drop_caches=1. Programs keep their memory; there is"
echo "nothing to undo (the cache fills again as files are read)."
read -rp 'type DROP-CACHE to do that now (sudo may ask your password), or press Enter to skip it: ' A || A=""
if [ "$A" = DROP-CACHE ]; then
  sudo -v || stop_now "sudo was not authenticated; the page cache was left as it was${DONE:+ ($DONE before)}"
  sync && sudo sysctl -w vm.drop_caches=1 >/dev/null || stop_now "the page cache was not dropped${DONE:+ ($DONE before)}"
  note "page_cache_dropped"
  DONE="${DONE:+$DONE; }the page cache was dropped"
else
  echo "The page cache was left as it was."
fi
memory
echo "Done: ${DONE:-nothing was changed}. Now run start.sh: it reads memory again and says READY or NOT READY."
if [ "$(last_desktop)" = desktop_stopped_by_prepare_headless ]; then
  echo "To bring the desktop back afterwards (once the run has ended: OBS_exit): bash $PKG/prepare-headless.sh --restore"
fi
exit 0
