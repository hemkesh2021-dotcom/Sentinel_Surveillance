#!/bin/bash
# Sentinel personal beta: the manual launch (local only; see QUICKSTART.md). Run as yourself, from a plain SSH shell.
#   bash start.sh           checks, asks for the camera URL (hidden), and opens the camera ONLY after you type START
#   bash start.sh --check   checks only: no credentials, no sudo, no camera, no model; keeps no record outside a temporary directory
#   either, with --device-artifacts FILE   opt-in, experimental: this device's own files, identified by your record FILE
#   either, with --zone-overlay   a diagnostic for that launch only: the live view's pictures show what the zone rule
#                                 saw and decided, and the last holds (QUICKSTART.md, section 9)
#                           (record-artifacts.sh) instead of by the reference device's records. Every file the launch
#                           uses is checked whole against the record first. This device's resources are NOT validated
#                           (QUICKSTART.md, section 1).
#
# What a launch starts is what your configuration enables (<data dir>/config/live.yaml):
#   core monitoring         always: person detection and tracking, your zones, incidents on this device, the live
#                           view. It needs the detector engine and nothing else: no enrollment, no gallery passphrase,
#                           no face weights, no llama.cpp build, no scene model. It reads the camera's SUB stream.
#   face recognition        only with its adapter: your own enrollment, the face weights, the MAIN stream
#   visual chat             only with its adapter: the llama.cpp build and the scene model
# The two optional features are experimental validation-run features, exactly as in the build this package was made
# from. It validates and admits nothing. Snapshots and external notifications stay off.
#
# Before START this launcher changes nothing for core monitoring or face recognition: it closes no program, stops no
# desktop, drops no cache and never asks for sudo. If memory is short it says what is short and offers to wait, for a
# bounded time, with a fresh reading; the wait can be cancelled, and a cancelled, interrupted or disconnected launch
# opens no camera. Only visual chat keeps the accepted launcher's memory preparation (CLOSE, PREPARE), each on your
# typed word, never by itself. Memory is read again immediately before the camera is opened.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$HERE/lib/common.sh"
beta_load_paths "$HERE"

# ---- site block ----
MEMINFO=/proc/meminfo
RT=(env PYTHONDONTWRITEBYTECODE=1 "LD_PRELOAD=$L4T_LIBCUDA" PYTHONPATH=src "DEEPFACE_HOME=$DEEPFACE_HOME_DIR" "$RT_PY" -m sentinel.cli)
G=(env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$RT_PY" benchmarks/runner/step5_guard.py --step4-headroom)
HOSTPREP=(/usr/bin/env python3 -I -B "$PKG/lib/hostprep.py")
# ---- end of site block ----

PORTS='18090|18081'
DURATION_S=3600  # the guard's own maximum
# MemFree needed at launch and memory in use allowed at launch WITH VISUAL CHAT: the accepted launcher's numbers,
# unchanged. They come from one live capped LFM3 run on the reference device (a Jetson Orin Nano, 8 GB): it used
# 4,573,396,992 B of MemFree and rose by 3,472,433,152 B, which must fit under the guard's 4,800,000,000 B stop; plus
# 32 MiB for the pictures chat may hold in memory (arithmetic from array sizes, not a measurement). The guard remains
# the protection. Without visual chat the launch needs what the guard itself needs to start (lib/launch_gate.py asks
# the guard's own code): no figure of its own has been measured for core monitoring on any device.
HELD_PICTURES_BYTES=33554432
FLOOR=$((5647138816 + HELD_PICTURES_BYTES))
IN_USE_LIMIT=$((1327566848 - HELD_PICTURES_BYTES))
WAIT_MAX_S=300  # a wait for memory is bounded: after this long the launcher stops, with nothing started
WAIT_STEP_S=5   # while waiting, a fresh reading this often

CAMERA_STARTED=0; DM_STOPPED=0; KEEP_DESKTOP_DOWN=0; OBS=""; TMPCHECK=""
stop_now() { printf '\a'; echo "STOP: $*"; [ "$CAMERA_STARTED" = 1 ] || echo "The camera was not opened."; exit 1; }
# One figure of $MEMINFO in bytes, only from a line as the kernel writes it ("Key: <digits> kB"). Any other line gives
# nothing, never a number awk would make of it (0 for "abc" or a missing figure, 6300000 for "6300000abc").
meminfo() { awk -v k="$1:" '$1==k && NF==3 && $2 ~ /^[0-9]+$/ && $3=="kB" {print $2*1024}' "$MEMINFO"; }
# What happens to the desktop is written to the observation's desktop.txt as it happens, so that stop.sh can still
# say what to do after this window is lost.
desktop_note() { [ -z "$OBS" ] || echo "$1 utc=$(date -u +%FT%TZ)" >> "$OBS/desktop.txt"; }
restore_desktop() {
  [ "$DM_STOPPED" = 1 ] || return 0
  DM_STOPPED=0
  if [ "$KEEP_DESKTOP_DOWN" = 1 ]; then
    desktop_note "restart=left_stopped_something_still_running"
    echo "The desktop was left stopped because something of this run is still running. When it has stopped: sudo systemctl start display-manager"
    return 0
  fi
  echo "Restarting the desktop (sudo may ask your password)."
  if sudo systemctl start display-manager; then desktop_note "restart=ok"
  else desktop_note "restart=FAILED"; printf '\a'; echo "The desktop did NOT restart. Run: sudo systemctl start display-manager (bash $PKG/stop.sh repeats this advice)"; fi
}
on_exit() {
  local code=$?
  trap - EXIT INT HUP QUIT TSTP TERM
  unset SENTINEL_RTSP_URL SENTINEL_IDENTITY_PASSPHRASE
  restore_desktop
  [ -z "$TMPCHECK" ] || rm -rf -- "$TMPCHECK"
  exit "$code"
}
trap on_exit EXIT
# Until the camera is opened, an interrupt, a lost terminal or a termination ends the launch at once, with nothing
# started (the launch itself replaces these below, once START has been typed and the last reading has passed).
trap 'stop_now "interrupted before the camera was opened; nothing was started"' INT TERM
trap 'stop_now "the terminal was lost before the camera was opened; nothing was started"' HUP

MODE=launch; DEVICE_RECORD=""; ZONE_OVERLAY=0
USAGE="usage: bash start.sh [--check] [--device-artifacts FILE] [--zone-overlay]"
while [ $# -gt 0 ]; do
  case "$1" in
    --check) MODE=check; shift ;;
    --device-artifacts) [ $# -ge 2 ] && [ -n "$2" ] || { echo "$USAGE"; exit 2; }
                        DEVICE_RECORD="$2"; shift 2 ;;
    --zone-overlay) ZONE_OVERLAY=1; shift ;;  # a diagnostic for this launch only (QUICKSTART.md, section 9)
    *) echo "$USAGE"; exit 2 ;;
  esac
done
# a relative record path is this shell's: made absolute here, before anything changes the directory
case "$DEVICE_RECORD" in ""|/*) ;; *) DEVICE_RECORD="$PWD/$DEVICE_RECORD" ;; esac

# ---- checks, in both modes; none of them opens the camera or loads a model ----
[ "$(id -u)" != 0 ] || stop_now "run as your own user, without sudo"
[ -z "${SENTINEL_TELEGRAM_BOT_TOKEN:-}${SENTINEL_TELEGRAM_CHAT_ID:-}" ] || stop_now "unset the Telegram variables first (external notifications stay off)"
grep -q '^THP_enabled:[[:space:]]*1$' /proc/self/status || stop_now "transparent huge pages are disabled for this shell; the memory policy needs them enabled before launch (open a new plain SSH shell)"
beta_verify_package "$PKG"
# caches, settings and temporary files of everything started below: inside this installation, not under HOME. The
# runtime and the enrollment name the face weights' own place themselves (DEEPFACE_HOME in the site block above).
beta_local_env "$PKG"
[ -x "$RT_PY" ] || stop_now "the Python environment is not there ($VENV). Run: bash $PKG/setup-env.sh"
[ -e "$L4T_LIBCUDA" ] || stop_now "the L4T CUDA driver library is not at $L4T_LIBCUDA (bash $PKG/preflight.sh explains)"
[ -f "$CONFIG" ] || stop_now "your configuration is not at $CONFIG. Run install.sh again from the extracted archive: it writes the file when it is missing"

# ---- what this launch starts: what the configuration enables, as the runtime itself reads the file ----
cd "$APP" || stop_now "the package's application tree is not at $APP"
VALID="$("${RT[@]}" config validate "$CONFIG" 2>&1)" || { printf '%s\n' "$VALID"; stop_now "the configuration did not validate ($CONFIG)"; }
SCENE_LINE='  adapter llama-lfm2-vl-scene: enabled (enabled)'
FACE_LINE='  adapter legacy-deepface-facenet512-yunet: enabled (enabled for guarded --face-validation runs only (admission pending validation))'
HAS_FACE=0; HAS_CHAT=0
if grep -qxF "$SCENE_LINE" <<<"$VALID"; then HAS_CHAT=1; fi
if grep -qxF "$FACE_LINE" <<<"$VALID"; then HAS_FACE=1; fi
# An adapter that is in the file but is not one of the two as this package expects them is never silently left out:
# the tester asked for something, and a launch without it would not be the launch they configured.
OTHER="$(grep '^  adapter ' <<<"$VALID" | grep -vxF -e "$SCENE_LINE" -e "$FACE_LINE" | head -n 1)"
if [ -n "$OTHER" ]; then
  printf '%s\n' "$VALID"
  case "$OTHER" in
    *llama-lfm2-vl-scene:*) stop_now "the scene adapter is not enabled in $CONFIG (for core monitoring without visual chat, remove its line)" ;;
    *legacy-deepface-facenet512-yunet:*) stop_now "the face adapter is not as expected in $CONFIG (for core monitoring without face recognition, remove its line)" ;;
    *) stop_now "the configuration names an adapter this package does not start:$OTHER" ;;
  esac
fi
FEATURES=core; PROFILE="core monitoring"; NOT_SELECTED=""
if [ "$HAS_FACE" = 1 ]; then FEATURES="$FEATURES,face"; PROFILE="$PROFILE + face recognition"; else NOT_SELECTED="face recognition"; fi
if [ "$HAS_CHAT" = 1 ]; then FEATURES="$FEATURES,chat"; PROFILE="$PROFILE + visual chat"; else NOT_SELECTED="${NOT_SELECTED:+$NOT_SELECTED, }visual chat"; fi
ZONES="$(grep -c '^  zone ' <<<"$VALID" || true)"

python3 -I -B "$PKG/lib/beta.py" verify-assets --package "$PKG" --features "$FEATURES" \
  || stop_now "an asset is missing or is not the pinned file (above). bash $PKG/configure.sh shows every path"
if [ "$HAS_CHAT" = 1 ]; then
  # the llama.cpp build: its own version line names its commit ("version: ... (build N, commit 19cce6919)"); no model is loaded
  WANT="$(python3 -I -B "$PKG/lib/beta.py" asset --package "$PKG" llama_server commit)" || stop_now "the asset manifest names no llama.cpp commit"
  BUILT="$("$LLAMA_SERVER" --version 2>&1 | sed -n 's/^version: .*commit \([0-9a-f]\{7,40\}\)).*/\1/p' | head -n 1)"
  [ -n "$BUILT" ] && [ "${WANT#"$BUILT"}" != "$WANT" ] \
    || stop_now "$LLAMA_SERVER is not the llama.cpp build this package needs (it reports commit '${BUILT:-none}', the pinned one is ${WANT:0:12}). Run: bash $PKG/build-llama.sh"
fi
if [ "$HAS_FACE" = 1 ]; then
  [ -f "$IDENT/gallery.sealed" ] || stop_now "there is no enrollment at $IDENT. Enroll yourself first, with your recorded consent: QUICKSTART.md, 'Your own enrollment' (nobody else's gallery comes with this package). Core monitoring needs none: remove the face adapter's line from $CONFIG"
fi
if pgrep -u "$(id -u)" -x llama-server >/dev/null 2>&1; then stop_now "a llama-server is running: stop it first"; fi
if pgrep -u "$(id -u)" -f -- "-m sentinel\.cli run" >/dev/null 2>&1; then stop_now "a Sentinel runtime is running: stop it first (bash $PKG/stop.sh)"; fi
if ss -ltnH 2>/dev/null | awk '{print $4}' | grep -Eq ":($PORTS)\$"; then stop_now "port 18090 or 18081 is already in use"; fi

# ---- the opt-in device-artifacts route: this device's own files, each checked whole against your record ----
# Nothing here admits or measures anything. Without --device-artifacts none of it runs and the default admission
# below is the only one. A record covers only the features it names: a launch of another is refused by the check.
ROUTE=(); RUN_ROUTE=(); RECORD_SHA=""; ARTIFACTS=""; PLATFORM_STATE=""; PLATFORM_SAY=""
if [ -n "$DEVICE_RECORD" ]; then
  [ -f "$DEVICE_RECORD" ] || stop_now "there is no device-artifacts record at $DEVICE_RECORD. Make one with: bash $PKG/record-artifacts.sh"
  ARTIFACTS="$(python3 -I -B "$PKG/lib/artifacts.py" verify --package "$PKG" --record "$DEVICE_RECORD" --features "$FEATURES")" \
    || { printf '%s\n' "$ARTIFACTS"; stop_now "this device's files are not as the record says, or the record cannot be used (above). Nothing is bypassed: QUICKSTART.md, section 1"; }
  RECORD_SHA="$(sed -n 's/^device_artifacts_record_sha256=//p' <<<"$ARTIFACTS" | head -n 1)"
  PLATFORM_STATE="$(sed -n 's/^platform_preflight=\([a-z_]*\).*/\1/p' <<<"$ARTIFACTS" | head -n 1)"
  case "$PLATFORM_STATE" in
    verified_combination) PLATFORM_SAY="the verified combination" ;;
    not_verified_acknowledged) PLATFORM_SAY="NOT VERIFIED: nothing was ever run on this combination (you acknowledged that when the record was made)" ;;
    *) stop_now "the record's check did not report the platform's state" ;;
  esac
  [ "${#RECORD_SHA}" = 64 ] || stop_now "the record's check did not report the record's checksum"
  case "$(sed -n 's/^platform_facts=//p' <<<"$ARTIFACTS" | head -n 1)" in
    this_device) ;;
    test_fixture) PLATFORM_STATE="${PLATFORM_STATE}_test_fixture"; PLATFORM_SAY="TEST FIXTURE: the platform facts did not come from this device ($PLATFORM_SAY)" ;;
    *) stop_now "the record's check did not report where the platform facts came from" ;;
  esac
  ROUTE=(--device-artifacts "$DEVICE_RECORD")
fi

ADMIT="$(env -u SENTINEL_RTSP_URL -u SENTINEL_IDENTITY_PASSPHRASE PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$RT_PY" -B "$PKG/lib/admission_check.py" \
          "$CONFIG" "$IDENT" --engine "$ENGINE" --llama-server "$LLAMA_SERVER" --scene-model "$SCENE_MODEL" --scene-mmproj "$SCENE_MMPROJ" --weights-dir "$WEIGHTS_DIR" "${ROUTE[@]}" --features "$FEATURES")" \
  || { printf '%s\n' "$ADMIT"
       if [ -n "$DEVICE_RECORD" ]; then stop_now "an admission decision is not as the device-artifacts route expects (above). Nothing is bypassed: QUICKSTART.md, section 1"; fi
       stop_now "an admission decision is not as this package expects (above). The default admission admits only the reference device's own files, and nothing is bypassed here. On your own device: the opt-in device-artifacts route, QUICKSTART.md, section 1"; }
# The stream the selection reads, as the admission check read it from the configuration: main_single only with face
# recognition (the runtime refuses it otherwise); the substream for every other selection.
STREAM="$(sed -n 's/^stream_profile=//p' <<<"$ADMIT" | head -n 1)"
if [ "$HAS_FACE" = 1 ]; then WANT_STREAM=main_single; STREAM_NAME=MAIN; else WANT_STREAM=sub; STREAM_NAME=SUB; fi
[ "$STREAM" = "$WANT_STREAM" ] || { printf '%s\n' "$ADMIT"; stop_now "the stream profile is '$STREAM' in $CONFIG, and this selection ($PROFILE) reads '$WANT_STREAM': main_single is for face recognition only (QUICKSTART.md, section 7)"; }
if [ "$MODE" = check ]; then
  printf '%s\n' "$ADMIT"
  [ -z "$ARTIFACTS" ] || printf '%s\n' "$ARTIFACTS"
fi

# What a launch of the selection is given, and what the guard requires before it counts the run as ready. RUN_FACE and
# RUN_CHAT are the selection, except that the operator may leave visual chat out for one launch (below).
RUN_FACE="$HAS_FACE"; RUN_CHAT="$HAS_CHAT"
set_launch() {
  FLAGS=(--engine "$ENGINE" --workload-thp-disable --post-load-release)
  [ "$RUN_CHAT" != 1 ] || FLAGS+=(--scene --scene-model-set lfm3-vl --llama-server "$LLAMA_SERVER" --scene-model "$SCENE_MODEL" --scene-mmproj "$SCENE_MMPROJ")
  [ "$RUN_FACE" != 1 ] || FLAGS+=(--face --face-validation --identity-retention --identity-dir "$IDENT")
  [ "$RUN_CHAT" != 1 ] || FLAGS+=(--chat --chat-validation)
  FLAGS+=(--live-preview --feature-controls)
  [ "$ZONE_OVERLAY" != 1 ] || FLAGS+=(--zone-overlay)
  case "$RUN_FACE$RUN_CHAT" in
    11) READY=(--require-ready face_chat_windows --scene-layers 25/25) ;;
    10) READY=(--require-ready face_windows) ;;
    01) READY=(--require-ready core_chat --scene-layers 25/25) ;;
    *)  READY=(--require-ready core) ;;  # the detector loaded and the tracker was built; nothing else was started
  esac
}
set_launch

# A fresh memory reading against what a launch needs: gate 1 with visual chat, gate 0 without. Sets FREE, AVAIL, IN_USE
# and SHORT (empty when it fits; else what is short, with the reading). It reads; it changes nothing.
# It fails closed. SHORT is set first and is cleared only where every figure was read as a whole number of bytes and
# every comparison was made and passed: a figure that is missing or is not a whole number of kB (an awk that prints
# 7.9872e+09, a file cut short, another unit), and a total that is zero or below what is said to be free or
# available (the guard's own telemetry_invalid), are refusals, and so is any error on the way. The released launcher
# stopped on such a reading; a reading that is not understood never passes here either.
gate() {
  local k out code total
  SHORT="memory could not be read ($MEMINFO did not give MemTotal, MemFree and MemAvailable as whole numbers of kB, with MemFree and MemAvailable at most MemTotal)"
  total="$(meminfo MemTotal)"; FREE="$(meminfo MemFree)"; AVAIL="$(meminfo MemAvailable)"
  for k in "$total" "$FREE" "$AVAIL"; do [[ "$k" =~ ^[0-9]{1,15}$ ]] || return 0; done
  [ "$total" -gt 0 ] && [ "$FREE" -le "$total" ] && [ "$AVAIL" -le "$total" ] || return 0
  IN_USE=$(( total - AVAIL ))
  if [ "$1" = 1 ]; then
    if [ "$FREE" -lt "$FLOOR" ]; then SHORT="MemFree $FREE B is below the launch floor $FLOOR B: rerun start.sh (it offers PREPARE) after closing what is running"
    elif [ "$AVAIL" -lt 4000000000 ]; then SHORT="MemAvailable $AVAIL B is below 4,000,000,000 B: close what is running, then rerun start.sh"
    elif [ "$IN_USE" -ge "$IN_USE_LIMIT" ]; then SHORT="memory in use $IN_USE B is at or above $IN_USE_LIMIT B: the rise measured on the reference device would reach the guard's 4.8 GB stop; close what is running, then rerun start.sh"
    else SHORT=""
    fi
  else
    out="$(python3 -I -B "$PKG/lib/launch_gate.py" --app "$APP" --meminfo "$MEMINFO")"; code=$?
    case "$code" in
      0) SHORT="" ;;
      3) SHORT="$(sed -n 's/^guard_gate_short=//p' <<<"$out" | paste -sd '|' - | sed 's/|/; /g')"
         SHORT="${SHORT:-the memory guard would refuse to start} (the memory guard's own start conditions)" ;;
      *) SHORT="the memory guard's start conditions could not be read" ;;
    esac
  fi
}

if [ "$MODE" = check ]; then
  TMPCHECK="$(mktemp -d)" || stop_now "no temporary directory"
  CHECK_ENV=(env -u SENTINEL_RTSP_URL -u SENTINEL_IDENTITY_PASSPHRASE)
  [ "$HAS_FACE" != 1 ] || CHECK_ENV=(env -u SENTINEL_RTSP_URL SENTINEL_IDENTITY_PASSPHRASE=check-only-not-a-passphrase)
  LINE="$("${CHECK_ENV[@]}" "${RT[@]}" run "$CONFIG" --data-dir "$TMPCHECK/db" "${FLAGS[@]}" "${ROUTE[@]}" 2>&1 >/dev/null | tail -n 1)"
  echo "command_line_check=$LINE"
  [ "$LINE" = "run: rtsp_url_missing" ] || stop_now "the launch command was not accepted up to the camera URL check"
  echo "package=$(head -n 1 "$PKG/VERSION")"
  grep -m 1 '^application=' "$PKG/VERSION" || echo "application=not stated in $PKG/VERSION"
  echo "BETA_CHECK_PROFILE=$FEATURES ($PROFILE${NOT_SELECTED:+; not selected, and nothing of it is needed: $NOT_SELECTED}); camera stream: $STREAM_NAME; zones configured: $ZONES"
  [ "$ZONES" != 0 ] || echo "zones=none (people are detected and tracked; no zone alert can occur until you add a zone to $CONFIG)"
  [ "$ZONE_OVERLAY" != 1 ] || echo "diagnostic=zone_overlay (the live view's pictures show the zones, each person's box, the point the zone rule tested and what it decided; nothing is saved)"
  if [ "$HAS_CHAT" = 1 ]; then
    echo "memfree_bytes=$(meminfo MemFree) launch_floor_bytes=$FLOOR display_manager=$(systemctl is-active display-manager 2>/dev/null || true)"
  else
    gate 0
    echo "memfree_bytes=${FREE:-unread} memavailable_bytes=${AVAIL:-unread} launch_memory_now=$([ -z "$SHORT" ] && echo sufficient || echo "short: $SHORT")"
  fi
  # where this installation keeps the libraries' caches, settings and temporary files, as just exported
  sed -n 's/^\([A-Z_][A-Z_]*=..*\)$/local_env \1/p' <<<"$BETA_LOCAL_LINES" | grep -v '^local_env LOCAL_ENV_COUNT='
  echo "local_env_set_in_your_shell_and_not_used=${BETA_LOCAL_REPLACED:-none}"
  if [ -n "$DEVICE_RECORD" ]; then
    echo "BETA_CHECK_ROUTE=device_artifacts (opt-in, experimental validation runs only: this device's files equal its record; its resources are NOT validated, resource_validation=pending; platform $PLATFORM_STATE)"
  fi
  # What no check here can supply: a measured run of this selection on this device.
  echo "on_device_admission_evidence=pending (no run of this selection has been measured on this device; the memory limits are the reference device's and are limits, not evidence)"
  echo "BETA_CHECK=passed (no credentials asked, no sudo, the camera was not opened, no model was loaded)"
  exit 0
fi

# ---- launch mode ----
[ -t 0 ] && [ -t 1 ] || stop_now "run this in an interactive SSH shell"
cat <<BOX

=========================== BEFORE YOU LAUNCH ===========================
  What opens the camera : only typing START at the last prompt below.
  What starts           : $PROFILE
BOX
[ -z "$NOT_SELECTED" ] || echo "  Not selected          : $NOT_SELECTED (nothing of it is needed)"
cat <<'BOX'
  How long              : at most 60 minutes after the models are ready
                          (1-2 min to load); it then stops by itself.
  Where to be           : anywhere; ordinary use, nothing is cued.
  To stop early         : Ctrl-C ONCE in this window, then wait for OBS_exit.
  Dashboard             : start the SSH tunnel first (QUICKSTART.md).
BOX
if [ "$HAS_FACE" = 1 ]; then
  cat <<'BOX'
  Validates nothing     : face results and identity retention are
                          experimental; this admits nothing.
BOX
else
  cat <<'BOX'
  Validates nothing     : this device's memory use and speed are not
                          validated; admission evidence is pending.
BOX
fi
cat <<'BOX'
=========================================================================

BOX
if [ -n "$DEVICE_RECORD" ]; then
  cat <<BOX
================ DEVICE-ARTIFACTS ROUTE (opt-in, experimental) ================
  Files         : this device's own files for this launch ($FEATURES);
                  each equals your record by SHA-256 (checked just now).
                  That is all the record shows.
  NOT validated : this device's memory use, speed and stability. Resource
                  validation is PENDING: nothing was measured on this device.
                  The memory gates and the guard's limits are the reference
                  device's; here they are limits, not evidence.
  Platform      : $PLATFORM_SAY
  Record        : $DEVICE_RECORD
===============================================================================

BOX
fi
if [ "$ZONE_OVERLAY" = 1 ]; then
  cat <<'BOX'
================= ZONE DIAGNOSTIC (opt-in, this launch only) =================
  Live view : every picture shows the zones, each person's box, the foot
              point the zone rule tested and what it decided (dwell
              counted, entered, kept, reset, or not counted and why),
              the frame's number and size, and the last two holds
              (where someone stood still): read them on your return.
  Saved     : nothing; pictures are made only while the dashboard shows
              them. launch.txt and the run's starting line note this.
===============================================================================

BOX
fi
[ "$ZONES" != 0 ] || echo "Zones: none configured. People are detected and tracked; no zone alert can occur until you add a zone to $CONFIG."

make_obs() {
  [ -z "$OBS" ] || return 0
  OBS="$OBS_ROOT/obs-$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p -m 700 "$OBS_ROOT" && chmod 700 "$OBS_ROOT" && mkdir -m 700 "$OBS" "$OBS/db" || stop_now "could not make $OBS"
  echo "observation folder: $OBS"
}

DONE=""  # what was done before START on the operator's typed word (only with visual chat): CLOSE, PREPARE
if [ "$HAS_CHAT" = 1 ]; then
  # ---- with visual chat: the accepted launcher's memory preparation, each step only on the operator's typed word ----
  make_obs
  # Would the same launch without visual chat fit as things are? Then it is offered at each preparation prompt,
  # before anything is closed, stopped or dropped: a launch that does not need the preparation is not made to go
  # through it first. It is offered, never chosen: only the typed word LIGHTER takes it, and only where it was offered.
  # Each prompt decides on a reading taken there: what CLOSE frees, or what is used up while a prompt waits, changes
  # what fits.
  lighter_now() { gate 0; LIGHTER_NOW=0; [ -n "$SHORT" ] || LIGHTER_NOW=1; }
  lighter_now
  offer_lighter() {
    [ "$LIGHTER_NOW" = 1 ] || return 0
    echo "Or type LIGHTER: the same launch without visual chat fits in memory as things are, and needs none of this. Not available in it: scene analysis and chat.$([ "$RUN_FACE" != 1 ] || echo ' Face recognition would still start.') Nothing is chosen for you."
  }
  go_lighter() { RUN_CHAT=0; set_launch; echo "This launch: without visual chat (your configuration is unchanged; the next launch asks again)."; }
  # optional processes: the memory limits were measured without them; closed only on your word
  "${HOSTPREP[@]}" scan --out "$OBS/optional-processes.json"; SCAN=$?
  case "$SCAN" in
    0) ;;
    3) echo "(Block names such as i-C, i-R or i-H printed above come from this helper's original package: here, rerun start.sh instead.)"
       offer_lighter
       read -rp 'type CLOSE to close the processes listed under "will be closed", or press Enter to stop without closing them: ' A
       if [ "$A" = LIGHTER ] && [ "$LIGHTER_NOW" = 1 ]; then go_lighter
       else
         [ "$A" = CLOSE ] || stop_now "nothing was closed: the run needs them closed"
         "${HOSTPREP[@]}" close --plan "$OBS/optional-processes.json" --record "$OBS/optional-processes-closed.txt" || stop_now "closing them failed (the reason is above)"
         DONE=CLOSE
       fi ;;
    *) stop_now "the process scan stopped (the reason is above); use a plain SSH shell, then rerun start.sh" ;;
  esac

  # memory preparation: the operator's own step, typed
  DM_STATE="$(systemctl is-active display-manager 2>/dev/null || true)"
  # (an unreadable MemFree asks for no preparation: the gate below refuses that reading)
  if [ "$RUN_CHAT" = 1 ] && { [ "$DM_STATE" = active ] || [ "$(meminfo MemFree)" -lt "$FLOOR" ] 2>/dev/null; }; then
    echo "Memory needs preparing: the desktop is $DM_STATE, MemFree is $(meminfo MemFree) B, the launch floor is $FLOOR B."
    echo "PREPARE stops the desktop (it restarts when this ends) and drops the page cache once: sync; sudo sysctl -w vm.drop_caches=1."
    INSIDE=""
    case "${XDG_SESSION_TYPE:-}" in x11|wayland)
      [ "$DM_STATE" != active ] || INSIDE="this shell runs inside the desktop that PREPARE would stop. Use a plain SSH shell from another machine, then rerun start.sh" ;;
    esac
    lighter_now  # a fresh reading for this prompt
    if [ -n "$INSIDE" ]; then
      # PREPARE cannot be done from here. The launch without visual chat needs no preparation: offered when it fits.
      [ "$LIGHTER_NOW" = 1 ] || stop_now "$INSIDE"
      echo "PREPARE cannot be done from here: $INSIDE."
      offer_lighter
      read -rp 'type LIGHTER to launch without visual chat this once, or press Enter to stop: ' A || A=""
      [ "$A" = LIGHTER ] || stop_now "$INSIDE"
      go_lighter
    else
      offer_lighter
      read -rp 'type PREPARE to do that now (sudo may ask your password), or press Enter to stop: ' A
      if [ "$A" = LIGHTER ] && [ "$LIGHTER_NOW" = 1 ]; then go_lighter
      else
        [ "$A" = PREPARE ] || stop_now "not prepared; the desktop and the page cache were left as they were"
        sudo -v || stop_now "sudo was not authenticated; the desktop and the page cache were left as they were"
        if [ "$DM_STATE" = active ]; then
          desktop_note "stopped_by_launcher"; DM_STOPPED=1
          sudo systemctl stop display-manager || stop_now "the desktop did not stop"
        fi
        sync && sudo sysctl -w vm.drop_caches=1 >/dev/null || stop_now "the page cache was not dropped"
        DONE="${DONE:+$DONE, }PREPARE"
      fi
    fi
  fi
  if [ "$RUN_CHAT" = 1 ]; then
    "${HOSTPREP[@]}" check --record "$OBS/optional-processes-check.txt" \
      || stop_now "not prepared: an optional process is still running or the desktop is not stopped (above); close it, then rerun start.sh"
  fi
fi

# ---- Ready, or not yet: a fresh reading; nothing is closed, stopped, dropped or chosen for the operator ----
# Not ready: the operator may wait (bounded; cancelled by Enter, Ctrl-C or a lost terminal), or, when the selection
# has visual chat and only the launch without it fits, choose that launch for this once. Nothing is started here.
wait_for_memory() {  # $1: the gate to wait for. 0 when a fresh reading fits; 1 when cancelled, lost or out of time
  local deadline=$((SECONDS + WAIT_MAX_S)) answer code
  echo "Waiting for memory, at most $WAIT_MAX_S s, with a fresh reading every $WAIT_STEP_S s. Nothing is closed or changed. Press Enter to stop waiting."
  while [ "$SECONDS" -lt "$deadline" ]; do
    read -r -t "$WAIT_STEP_S" answer; code=$?
    if [ "$code" = 0 ]; then echo "The wait was cancelled."; return 1; fi
    if [ "$code" -le 128 ]; then echo "The terminal was lost while waiting."; return 1; fi  # end of input, not a timeout
    gate "$1"
    if [ -z "$SHORT" ]; then return 0; fi
    echo "  still short: $SHORT"
  done
  echo "Memory did not recover within $WAIT_MAX_S s."
  return 1
}
gate "$RUN_CHAT"
if [ -n "$SHORT" ]; then
  echo
  echo "NOT READY: $SHORT"
  NEED="$SHORT"; LIGHTER_FITS=0
  if [ "$RUN_CHAT" = 1 ]; then gate 0; [ -n "$SHORT" ] || LIGHTER_FITS=1; fi
  if [ -z "$DONE" ]; then echo "Nothing was started, closed or changed. What you can do yourself, in another shell: close programs you do not need."
  else echo "Nothing was started. (What you typed above was done: $DONE.) What you can do yourself, in another shell: close programs you do not need."; fi
  if [ "$LIGHTER_FITS" = 1 ]; then
    echo "A lighter launch fits now: the same without visual chat. Not available in it: scene analysis and chat."
    [ "$RUN_FACE" != 1 ] || echo "Face recognition would still start."
    echo "Its admission evidence on this device is pending, like the full selection's; nothing is chosen for you."
    read -rp "type LIGHTER to launch without visual chat this once, WAIT to wait for memory (at most $WAIT_MAX_S s), or press Enter to stop: " A || A=""
  else
    read -rp "type WAIT to wait for memory (at most $WAIT_MAX_S s; a fresh reading every $WAIT_STEP_S s), or press Enter to stop: " A || A=""
  fi
  case "$A" in
    LIGHTER) [ "$LIGHTER_FITS" = 1 ] || stop_now "not ready, and nothing lighter was offered: $NEED"
             # read again for the launch chosen: the reading that offered it was taken before the prompt waited
             gate 0; [ -z "$SHORT" ] || stop_now "not ready for the launch without visual chat either: $SHORT. Nothing was started"
             RUN_CHAT=0; set_launch
             echo "This launch: without visual chat (your configuration is unchanged; the next launch asks again)." ;;
    WAIT) wait_for_memory "$RUN_CHAT" || stop_now "not ready: $NEED. Nothing was started" ;;
    *) stop_now "not ready: $NEED. Nothing was started" ;;
  esac
fi
echo "READY: memory is sufficient for this launch on a fresh reading (MemFree $FREE B, MemAvailable $AVAIL B). It is read again immediately before the camera is opened."

read -rsp "camera $STREAM_NAME-stream URL (hidden, never saved): " SENTINEL_RTSP_URL; echo; export SENTINEL_RTSP_URL
if [ "$RUN_FACE" = 1 ]; then
  read -rsp 'gallery passphrase (hidden, never saved): ' SENTINEL_IDENTITY_PASSPHRASE; echo; export SENTINEL_IDENTITY_PASSPHRASE
  [ -n "$SENTINEL_IDENTITY_PASSPHRASE" ] || stop_now "the passphrase is empty"
fi
case "$SENTINEL_RTSP_URL" in rtsp://*|rtsps://*) ;; *) stop_now "that is not an rtsp:// URL (it is not shown or saved)" ;; esac

fingerprint() { (cd "$IDENT" && sha256sum gallery.sealed audit.jsonl && stat -c '%a %s %Y %n' . gallery.sealed audit.jsonl inbox); }
PREPARED_UTC="$(date -u +%FT%TZ)"

echo
echo "===================== THE NEXT STEP OPENS THE CAMERA ====================="
if [ "$RUN_FACE$RUN_CHAT" = 11 ]; then
  echo "main-stream head-window recognition, experimental; your own enrollment; identity retention on a continuous track,"
  echo "experimental (PROPOSED values); live view on; capped LFM3 scene analysis; chat, experimental (a validation run;"
  echo "not admitted) with recorded-fact answers, follow-ups, refresh, zoom and scan; feature controls; no snapshots;"
  echo "no notifications."
else
  echo "core monitoring: person detection and tracking, your zones ($ZONES configured), incidents on this device, live"
  echo "view on, feature controls; no snapshots; no notifications."
  [ "$RUN_FACE" != 1 ] || echo "main-stream head-window recognition, experimental; your own enrollment; identity retention, experimental (PROPOSED values)."
  [ "$RUN_CHAT" != 1 ] || echo "capped LFM3 scene analysis; chat, experimental (a validation run; not admitted)."
  [ "$RUN_FACE" = 1 ] || echo "No face recognition: nobody is enrolled, compared or named, and no gallery is opened."
fi
[ "$RUN_CHAT" = "$HAS_CHAT" ] || echo "LIGHTER LAUNCH, as you chose: visual chat is left out this once."
[ -z "$DEVICE_RECORD" ] || echo "DEVICE-ARTIFACTS ROUTE: this device's own files, as recorded; this device's resources are NOT validated (pending)."
read -rp 'type START to open the camera now, or press Enter to stop without opening it: ' A || A=""
[ "$A" = START ] || stop_now "you did not type START"
START_UTC="$(date -u +%FT%TZ)"

# the memory again, on a fresh reading, immediately before the launch: a reading that no longer fits (a spike since
# Ready) opens no camera, and leaves no record folder behind. Only this run's own records are written after it.
gate "$RUN_CHAT"
[ -z "$SHORT" ] || stop_now "$SHORT"
make_obs
if [ "$RUN_FACE" = 1 ]; then fingerprint > "$OBS/identity-before.txt" || stop_now "the enrollment could not be read"; fi
{ echo "kind=live_observation_validates_nothing"; echo "prepared_utc=$PREPARED_UTC"; echo "camera_start_typed_utc=$START_UTC"; echo "package=$(head -n 1 "$PKG/VERSION")"
  echo "memfree_before_launch_bytes=$FREE"; echo "in_use_before_launch_bytes=$IN_USE"; echo "display_manager_stopped_by_launcher=$DM_STOPPED"; } > "$OBS/launch.txt"
if [ "$RUN_FACE$RUN_CHAT" != 11 ] || [ "$RUN_CHAT" != "$HAS_CHAT" ]; then  # said only when it is not the full selection, as configured
  { echo "features_configured=$FEATURES"; echo "features_launched=core$([ "$RUN_FACE" != 1 ] || echo ,face)$([ "$RUN_CHAT" != 1 ] || echo ,chat)"
    echo "guard_readiness_required=${READY[1]}"; echo "on_device_admission_evidence=pending"; } >> "$OBS/launch.txt"
fi
[ "$ZONE_OVERLAY" != 1 ] || echo "diagnostic=zone_overlay" >> "$OBS/launch.txt"
if [ -n "$DEVICE_RECORD" ]; then
  # The run reads its own copy of the record, kept with its records: exactly the bytes that were checked above.
  cp -- "$DEVICE_RECORD" "$OBS/device-artifacts.json" && chmod 600 "$OBS/device-artifacts.json" || stop_now "the record could not be copied into $OBS"
  [ "$(sha256sum "$OBS/device-artifacts.json" | cut -d' ' -f1)" = "$RECORD_SHA" ] || stop_now "the device-artifacts record changed after it was checked: rerun start.sh"
  RUN_ROUTE=(--device-artifacts "$OBS/device-artifacts.json")
  { echo "route=device_artifacts_experimental_validation_run"; echo "device_artifacts_record_sha256=$RECORD_SHA"; echo "artifact_verification=passed"
    echo "resource_validation=pending"; echo "platform_preflight=$PLATFORM_STATE"; } >> "$OBS/launch.txt"
fi

CAMERA_STARTED=1
trap '' HUP QUIT TSTP  # inherited: a lost terminal or a stray key must never separate the guard from the camera
trap ':' INT TERM      # this script keeps waiting for the guard; the guard and the runtime keep their own handling
LAUNCHED="core$([ "$RUN_FACE" != 1 ] || echo ,face)$([ "$RUN_CHAT" != 1 ] || echo ,chat)"
env -u SENTINEL_RTSP_URL -u SENTINEL_IDENTITY_PASSPHRASE /usr/bin/env python3 -I -B "$PKG/lib/features.py" "$OBS" "$LAUNCHED" & FEATURES_PID=$!
# which processes this run starts (they descend from its guard), recorded while it is alive: the only proof of
# ownership afterwards, since the runtime and the model server each start a session of their own
env -u SENTINEL_RTSP_URL -u SENTINEL_IDENTITY_PASSPHRASE /usr/bin/env python3 -I -B "$PKG/lib/beta.py" watch-run \
  --guard-pidfile "$OBS/guard.pid" --out "$OBS/guard" --record "$OBS/processes.txt" & WATCH=$!
echo "Starting: the models load first (1-2 minutes), then the camera opens. The dashboard shows 'starting' until then."
echo "To stop early: Ctrl-C ONCE here. Nothing more appears until OBS_exit (up to about 2 minutes); press no other key."
echo "Start nothing else on this device until OBS_exit: extra memory use can trigger the guard's stop."
echo "Feature controls key, once the run is ready (it is deleted at the stop); from another SSH shell: cat $OBS/db/control-key"
# --earlier-runs: the dashboard also lists the incidents of this installation's earlier runs (each folder of
# $OBS_ROOT), read only, and every incident's page names the run that recorded it (beta.2 phase 2)
bash -c 'printf %s "$$" > "$1"; shift; exec "$@"' observe-guard "$OBS/guard.pid" \
  "${G[@]}" --out "$OBS/guard" "${READY[@]}" --duration-s "$DURATION_S" --ready-timeout-s 300 -- \
  "${RT[@]}" run "$CONFIG" --data-dir "$OBS/db" --earlier-runs "$OBS_ROOT" "${FLAGS[@]}" "${RUN_ROUTE[@]}" \
  > "$OBS/guard-console.log" 2>&1
GX=$?
trap '' INT TERM       # nothing cuts the report short
unset SENTINEL_RTSP_URL SENTINEL_IDENTITY_PASSPHRASE
kill "$FEATURES_PID" "$WATCH" 2>/dev/null; wait "$FEATURES_PID" "$WATCH" 2>/dev/null
rm -f -- "$OBS/guard.pid"

RESULT="$(python3 -I -B - "$OBS/guard/result.json" <<'PY'
import json, sys
try:
    r = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    print("status=no_result_written camera_opened=unknown clean=no"); sys.exit()
child = r.get("child") or {}
ready = r.get("readiness") or {}
guard = r.get("guard") or {}
status = r.get("status") or ""
no_start = ready.get("reason") == "no_starting_line"
during_loading = status == "operator_interrupt" and no_start and child.get("returncode") in (130, -2)
clean = r.get("cleanup_clear") is True and (during_loading or (
    status in ("operator_interrupt", "duration_stop") and child.get("returncode") == 0 and ready.get("met") is True))
opened = "no" if status.startswith("refused:") or no_start else "yes"
print(f"status={status} returncode={child.get('returncode')} ready={ready.get('met')} ready_reason={ready.get('reason')} "
      f"run_error={r.get('run_error_label')} memory_stop={(guard.get('trigger') or {}).get('stop')} "
      f"peak_pressure_bytes={guard.get('peak_pressure_bytes')} cleanup_clear={r.get('cleanup_clear')} camera_opened={opened} "
      f"clean={'yes' if clean else 'no'}")
PY
)"

# The guard is gone: nothing this run started may be left running without it (a refused guard started nothing).
# Only what this run's own record names, or a runtime whose arguments name this run's data directory, is signalled;
# any other process, whatever its name, is reported and left alone. This package's guard (changed after acceptance:
# VERSION) has already stopped the llama-server its own run started, and no other (QUICKSTART.md, 'Operating limits').
RESIDUE=none
case "$RESULT" in
  status=refused:*) ;;
  *)
    python3 -I -B "$PKG/lib/beta.py" after-guard --record "$OBS/processes.txt" --data-dir "$OBS/db" \
      --verdict "$OBS/after-guard.txt" --stop-script "$PKG/stop.sh" || echo "The check for leftover processes failed (above)."
    RESIDUE="$(sed -n 's/^RESIDUE=//p' "$OBS/after-guard.txt" 2>/dev/null | head -n 1)"; RESIDUE="${RESIDUE:-unknown}"
    [ "$RESIDUE" != still_running ] && [ "$RESIDUE" != unknown ] || KEEP_DESKTOP_DOWN=1 ;;
esac

if [ "$RUN_FACE" = 1 ]; then
  fingerprint > "$OBS/identity-after.txt" 2>/dev/null
  if cmp -s "$OBS/identity-before.txt" "$OBS/identity-after.txt"; then ENROLL=unchanged; else ENROLL=CHANGED; fi
else
  ENROLL=not_used  # no face recognition in this launch: no enrollment was read, and none is needed
fi
case "$RESULT" in *clean=yes) CODE=0 ;; *) CODE=1 ;; esac
case "$RESULT" in
  status=guard_stop*) ENDED_BY="the guard (a memory or sampling limit; see memory_stop above)" ;;
  status=operator_interrupt*) ENDED_BY="you (Ctrl-C or stop.sh)" ;;
  status=duration_stop*) ENDED_BY="the 60-minute limit" ;;
  status=readiness_refused*) ENDED_BY="the guard: the run did not become ready (see ready_reason above); it was stopped at once" ;;
  *) ENDED_BY="see status above" ;;
esac
echo
echo "Observation ended: $RESULT"
echo "ended_by=$ENDED_BY"
echo "runtime_after_guard=$RESIDUE"
echo "enrollment=$ENROLL"
[ -z "$DEVICE_RECORD" ] || echo "route=device artifacts (experimental validation run on this device's own files; resource_validation=pending: this run measured and validated nothing)"
if [ "$RUN_FACE" = 1 ]; then
  echo "records: $OBS (per-face numbers from the run are in guard/run.jsonl; no pictures; delete the folder when you no longer need it)"
else
  echo "records: $OBS (the incidents of this run are in db/sentinel.db, and the next launch's dashboard lists them under Earlier runs; no pictures; delete the folder when you no longer need it)"
fi
{ echo "$RESULT"; echo "ended_by=$ENDED_BY"; echo "runtime_after_guard=$RESIDUE"; echo "enrollment=$ENROLL"; echo "guard_exit=$GX"; } >> "$OBS/launch.txt"
[ "$ENROLL" != CHANGED ] || CODE=1
[ "$RESIDUE" = none ] || CODE=1
echo "OBS_exit=$CODE"
exit "$CODE"
