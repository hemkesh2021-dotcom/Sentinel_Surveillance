#!/bin/bash
# Sentinel personal beta: the manual launch (local only; see QUICKSTART.md). Run as yourself, from a plain SSH shell.
#   bash start.sh           checks, asks for the camera URL (hidden), and opens the camera ONLY after you type START
#   bash start.sh --until-stopped   open-ended strict monitoring: core monitoring, an approved chat setup, or the
#                                   experimental face + chat pair (never a qualification run)
#   bash start.sh --check   checks only: no credentials, no sudo, no camera, no model; keeps no record outside a temporary directory
#   either, with --device-artifacts FILE   opt-in, experimental: this device's own files, identified by your record FILE
#   either, with --zone-overlay   a diagnostic for that launch only: the live view's pictures show what the zone rule
#                                 saw and decided, and the last holds (QUICKSTART.md, section 9)
#                           (record-artifacts.sh) instead of by the reference device's records. Every file the launch
#                           uses is checked whole against the record first. This device's resources are NOT validated
#                           (QUICKSTART.md, section 1).
#   either, with --swap-in-trial  a SUPERVISED TRIAL for that launch only, and only for core monitoring alone: the memory
#                                 guard records one page swapped in, once in the run, as a warning instead of stopping
#                                 (a candidate, not validated; every other limit as before; QUICKSTART.md, section 9)
#
# What a launch starts is what your configuration enables (<data dir>/config/live.yaml):
#   core monitoring         always: person detection and tracking, your zones, incidents on this device, the live
#                           view. It needs the detector engine and nothing else: no enrollment, no gallery passphrase,
#                           no face weights, no llama.cpp build, no scene model. It reads the camera's SUB stream.
#   face recognition        only with its adapter: your own enrollment, the face weights, the MAIN stream
#   visual chat             only with its adapter: the llama.cpp build and the scene model
# Face recognition and identity retention are experimental validation-run features, exactly as in the build this
# package was made from, in every launch. Visual chat is one too, unless the build carries an approval of the very
# setup the launch is. This launcher validates and admits nothing. Snapshots and external notifications stay off.
#
# Visual chat, supported or a validation run (beta.2 fix16, fix19). Whether chat is admitted in a launch is ONE
# decision, the runtime's own (scene.chat_admission.decide; lib/admission_check.py asks it for exactly this launch).
# An approval is a chat qualification record of this very build, for exactly ONE of two setups, and never for the
# other:
#   setup A (sub_core_chat)    one 640 x 480 substream: core monitoring with visual chat, face recognition off
#   setup B (main_face_chat)   one main stream: core monitoring with face recognition and visual chat, on the
#                              head-window face pipeline with track-once identity retention and one enrollment.
#                              Its record approves CHAT only: face recognition and identity retention stay
#                              experimental (--face-validation and --identity-retention are still passed), and the
#                              run's cases stay in validation history.
# Only when the check says that a record of the launch's OWN setup covers this build, this model and llama.cpp
# build, this device and its system software does this launcher start chat without the validation flag, and say
# "Visual chat · Supported" before START with the record's id (setup A: a monitoring run whose cases the next core
# monitoring launch lists). In every other case chat is what it was: an experimental validation run, said as such
# and kept apart. A launch that is exactly its setup names the setup whose approval is pending for this build; a
# launch that is not its setup, or that an approval of this build does not cover, names what differs instead.
# Nothing typed here, no option, no file of the installation and no earlier record can force support: an earlier
# build's record is history.
# One exception, by the owner's decision of 25 December 2026: the runtime may extend the record that measured setup
# B on 24 December to ONE later build, the one that differs from the measured build in exactly the files its own
# rule lists by checksum (scene.chat_admission.EXTENSION_RULE). The check then prints chat_extension= beside
# chat_qualification=, and wherever this launcher would say "Visual chat · Supported" it says "Visual chat ·
# Supported by extension" and that this build was not retested live. Nothing typed here can ask for it, and any
# further change to a file of the runtime ends it.
#   bash start.sh --chat-qualification   the guarded run a record is made from, for the setup the configuration
#                           selects (A: the scene adapter alone; B: the face and the scene adapter): a VALIDATION
#                           RUN (also on a build that carries a record), 30 minutes from readiness under the strict
#                           swap rule, with the guard saving the runtime's status at four moments. Never
#                           --until-stopped, never --swap-in-trial. It qualifies nothing by itself:
#                           benchmarks/runner/chat_qualify.py reads its records, and a record enters a build only
#                           by the maintainer's own commit (QUICKSTART.md, section 9).
#
# Before START this launcher changes nothing, whatever the selection: it closes no program, stops no desktop, drops
# no cache and never asks for sudo (beta.2 O2). It reads memory and says READY or NOT READY, with each reading and the
# one that limits the launch. A passing shortage may be waited for, for a bounded time, with a fresh reading; the wait
# can be cancelled, and a cancelled, interrupted or disconnected launch opens no camera. Visual chat needs a headless
# session (its memory figures were measured with no desktop running): with a desktop running the launcher says so and
# names the one step for it, prepare-headless.sh, which is a separate step of its own, never part of a launch. A
# lighter profile is offered only when the package records it as validated on the target hardware and a fresh reading
# fits what it was validated with (manifest/profiles.json); the operator chooses it by typing LIGHTER, and is told what
# it leaves out. Memory is read again immediately before the camera is opened.
#
# READY is provisional (beta.2 doorway batch): it is one reading, not a reservation. The launcher names the start
# figure closest to its limit with the bytes to spare, says how much memory in use moved since its previous reading
# (a measurement; it warns when that movement is as large as what is to spare), keeps the start limits apart from
# the guard's stop limits for a run under way, and reads again on the word RECHECK at the URL prompt, before any
# address is typed. The final check at START, and the guard after it, decide. Nothing is retried for the operator,
# no address or passphrase is kept for a retry, and nothing on the device is closed, released, stopped or changed.
#
# The reading that decides is the guard's own, and it comes later (the independent review of 17 December 2026): the
# guard reads memory itself after START, once this launcher has started its helpers and the guard. The owner's two
# launches of 16 December passed this launcher's final check and were refused there, with 37,494,784 and 38,273,024
# bytes more in use than this launcher had read; what added them is not known. So READY says that the guard's
# reading comes later and alone decides; it says what this installation's own earlier launches measured between this
# launcher's final check and the guard's first reading (read from their records; no figure for it is defined
# anywhere) and warns when such a rise is as large as what is to spare; every figure of one block is from one
# reading of the memory; and when the guard refuses, the closing gives the reading the guard decided on, the
# condition it did not meet, and the measured difference to this launcher's readings, naming no cause.
#
# The guard's swap rule (beta.2 fix13). Two core-monitoring runs on the reference device were stopped by the guard on
# one page swapped in, with nothing swapped out and memory far from every limit. The rule that stopped them, "any
# change of the system's swap counters stops the run", is strict, and it stays the rule of every launch: this
# launcher passes the guard nothing else unless --swap-in-trial is given, and then only when the configuration
# selects core monitoring alone (with face recognition or visual chat selected the strict rule is used, and the
# launcher says so). Which rule a launch runs under is said before START, kept in launch.txt, and said again at the
# end with any warning the guard recorded and, after a guard stop, with the reading that stopped it. Nothing is
# restarted, and no rule is ever chosen for the operator.
#
# A launch with visual chat that is short of memory (beta.2 fix16). On 21 December 2026 the reference device was NOT
# READY right after its page cache had been released: this launcher's own verification had read the two model files
# back into the cache (MemFree does not count cached pages as free), and a virtual desktop that no display manager
# owns was running. Three things follow, and no limit is changed by any of them. The verification reads a large file
# past the page cache (lib/beta.py), so it no longer fills it. NOT READY says what holds the memory: the figure that
# limits most, the cache, the measured share of it that the two verified model files hold, every desktop process
# with its owner and resident memory, and the logins (lib/startup_aid.py; read only: the launcher ends none of them,
# and whether a desktop stays is its owner's decision). And where it can help, the operator may type RELEASE: the
# kernel is then told that the cached pages of exactly those two files are not needed, what was given back and what
# is left are measured and said, and memory is read again. Nothing else is touched, nothing is tried in its place
# when it fails, no system-wide cache is released, and READY still needs the camera's address and START.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$HERE/lib/common.sh"
beta_load_paths "$HERE"

# ---- site block ----
MEMINFO=/proc/meminfo
RT=(env PYTHONDONTWRITEBYTECODE=1 "LD_PRELOAD=$L4T_LIBCUDA" PYTHONPATH=src "DEEPFACE_HOME=$DEEPFACE_HOME_DIR" "$RT_PY" -m sentinel.cli)
G=(env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$RT_PY" benchmarks/runner/step5_guard.py --step4-headroom)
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
# Beta.2 fix16: the startup aid. It measures the two verified model files' share of the page cache and reads which
# desktop processes run and who is logged in; only on the operator's typed RELEASE does it advise the kernel that
# those two files' cached pages are not needed. Below RELEASE_WORTH_BYTES their share is said and no release offered.
PROCFS=/proc
AID=(python3 -I -B "$PKG/lib/startup_aid.py")
RELEASE_WORTH_BYTES=16777216

CAMERA_STARTED=0; OBS=""; TMPCHECK=""
stop_now() { printf '\a'; echo "STOP: $*"; [ "$CAMERA_STARTED" = 1 ] || echo "The camera was not opened."; exit 1; }
# One reading of the memory file ($MEMINFO), kept in MEMSNAP: every figure of one decision, and of the block that
# shows it, comes from that one reading (before, each figure opened the file again, and the guard's helper once
# more). snap takes the reading; meminfo gives one figure of it.
MEMSNAP=""
snap() { MEMSNAP="$(cat -- "$MEMINFO" 2>/dev/null)" || MEMSNAP=""; }
# One figure of the reading in bytes, only from a line as the kernel writes it ("Key: <digits> kB"). Any other line
# gives nothing, never a number awk would make of it (0 for "abc" or a missing figure, 6300000 for "6300000abc").
meminfo() { awk -v k="$1:" '$1==k && NF==3 && $2 ~ /^[0-9]+$/ && $3=="kB" {print $2*1024}' <<<"$MEMSNAP"; }
on_exit() {
  local code=$?
  trap - EXIT INT HUP QUIT TSTP TERM
  unset SENTINEL_RTSP_URL SENTINEL_IDENTITY_PASSPHRASE
  [ -z "$TMPCHECK" ] || rm -rf -- "$TMPCHECK"
  exit "$code"
}
trap on_exit EXIT
# Until the camera is opened, an interrupt, a lost terminal or a termination ends the launch at once, with nothing
# started (the launch itself replaces these below, once START has been typed and the last reading has passed).
trap 'stop_now "interrupted before the camera was opened; nothing was started"' INT TERM
trap 'stop_now "the terminal was lost before the camera was opened; nothing was started"' HUP

UNTIL_STOPPED=0
MODE=launch; DEVICE_RECORD=""; ZONE_OVERLAY=0; SWAP_TRIAL_ASKED=0
QUALIFY=0  # beta.2 fix16: 1 only by the exact option --chat-qualification, never from the environment
USAGE="usage: bash start.sh [--check] [--device-artifacts FILE] [--zone-overlay] [--swap-in-trial] [--chat-qualification | --until-stopped] or bash start.sh --position"
if [ "$#" = 1 ] && [ "$1" = --position ]; then MODE=position; shift; fi
while [ $# -gt 0 ]; do
  case "$1" in
    --check) MODE=check; shift ;;
    --until-stopped) UNTIL_STOPPED=1; shift ;;
    --chat-qualification) QUALIFY=1; shift ;;  # beta.2 fix16: the guarded validation run a chat record is made from
    --device-artifacts) [ $# -ge 2 ] && [ -n "$2" ] || { echo "$USAGE"; exit 2; }
                        DEVICE_RECORD="$2"; shift 2 ;;
    --zone-overlay) ZONE_OVERLAY=1; shift ;;  # a diagnostic for this launch only (QUICKSTART.md, section 9)
    --swap-in-trial) SWAP_TRIAL_ASKED=1; shift ;;  # the guard's supervised-trial swap rule, this launch only
    *) echo "$USAGE"; exit 2 ;;
  esac
done
if [ "$UNTIL_STOPPED" = 1 ] && [ "$QUALIFY$SWAP_TRIAL_ASKED$ZONE_OVERLAY" != 000 ]; then
  echo "--until-stopped requires the strict guard without a timed trial or diagnostic." >&2
  exit 2
fi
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
# A first reading of memory in use, as early as this launcher can take one: READY says how much the figure moved
# since (the checks below take a few seconds). A reading for that comparison only: it decides nothing.
# (beta.2 fix13: MemFree too, from the same reading; each figure is followed on its own, never through another)
mem_in_use() {
  local total available
  total="$(meminfo MemTotal)"; available="$(meminfo MemAvailable)"
  [[ "$total" =~ ^[0-9]{1,15}$ ]] && [[ "$available" =~ ^[0-9]{1,15}$ ]] && [ "$available" -le "$total" ] && echo $(( total - available ))
}
snap
MEM_PREV_IN_USE="$(mem_in_use || true)"; MEM_PREV_FREE="$(meminfo MemFree)"; MEM_PREV_S=$SECONDS

# Keep this installation's monitoring and camera positioning mutually exclusive. Lock the existing directory
# so an interrupted run never leaves behind a stale lock file. A view change survives an interrupted setup.
# The data directory itself, never its config folder: the runtime saves the dashboard's zones under its own
# exclusive lock on that folder (config.save_zones) and would wait for this launcher's lock until the run ended.
if [ "$MODE" != check ]; then
  exec 8<"$DATA_DIR" || stop_now "cannot open the installation's data directory"
  flock -n 8 || stop_now "this installation is already monitoring or positioning the camera"
  if [ "$MODE" = position ]; then
    cd "$APP" || stop_now "cannot find the verified application"
    exec env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$RT_PY" -m sentinel.ptz "$DATA_DIR/config"
    stop_now "could not start manual positioning"
  fi
  if [ -e "$DATA_DIR/config/ptz-position-pending" ] || [ -L "$DATA_DIR/config/ptz-position-pending" ]; then
    stop_now "confirm the original camera view with bash start.sh --position before starting monitoring"
  fi
fi

# ---- what this launch starts: what the configuration enables, as the runtime itself reads the file ----
cd "$APP" || stop_now "the package's application tree is not at $APP"
VALID="$("${RT[@]}" config validate "$CONFIG" 2>&1)" || { printf '%s\n' "$VALID"; stop_now "the configuration did not validate ($CONFIG), or the zones saved beside it did not: the lines above name the file and what to do"; }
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
# The memory guard's swap rule for this launch (beta.2 fix13): strict, unless the operator named the supervised trial
# AND the configuration selects core monitoring alone. Anything else is the strict rule, said as such (SWAP_NOT_TAKEN).
SWAP_TRIAL=one_page_in_supervised_core_trial
SWAP_RULE=strict; SWAP_NOT_TAKEN=""
if [ "$SWAP_TRIAL_ASKED" = 1 ]; then
  if [ "$FEATURES" = core ]; then SWAP_RULE="$SWAP_TRIAL"
  else SWAP_NOT_TAKEN="--swap-in-trial is for core monitoring alone, and this configuration also selects ${FEATURES#core,}: the strict rule is used"; fi
fi
# The two setups an approval of visual chat can be for (beta.2 fix19; scene.chat_admission.CHAT_PROFILES, kept equal
# by a test: this launcher imports nothing). A launch is one of them by what its configuration selects; whether it
# is that setup exactly, and whether a record covers it, is the runtime's decision (the admission check, below).
CHAT_SETUP=""; CHAT_SETUP_LETTER=""; CHAT_SETUP_SAYS=""
case "$FEATURES" in
  core,chat) CHAT_SETUP=sub_core_chat; CHAT_SETUP_LETTER=A
             CHAT_SETUP_SAYS="one 640 x 480 substream: core monitoring with visual chat, face recognition off" ;;
  core,face,chat) CHAT_SETUP=main_face_chat; CHAT_SETUP_LETTER=B
                  CHAT_SETUP_SAYS="one main stream: core monitoring with face recognition and visual chat" ;;
esac
# The chat qualification run (beta.2 fix16, fix19): one setup, one rule, one file identity, and nothing optional
# beside it. What a record is made from must be what a record names; anything else is refused here, before anything
# starts. It is always timed (never --until-stopped: refused with the options, above) and always a validation run.
QUALIFY_S=1800  # from readiness to the guard's stop: scene.chat_admission.MIN_DURATION_S
QUALIFY_CAPTURES=(--status-at 120:steady --status-at 600:c10 --status-at 1200:c20 --status-at 1790:end)
if [ "$QUALIFY" = 1 ]; then
  [ -n "$CHAT_SETUP" ] || stop_now "--chat-qualification is for one of the two setups an approval can cover, and nothing else: core monitoring with visual chat (setup A: enable the scene adapter alone in $CONFIG), or core monitoring with face recognition and visual chat (setup B: enable the face and the scene adapter). This configuration selects: $FEATURES"
  [ "$SWAP_TRIAL_ASKED" != 1 ] || stop_now "--chat-qualification runs under the strict swap rule only: leave --swap-in-trial out"
  [ -z "$DEVICE_RECORD" ] || stop_now "--chat-qualification measures the reference files only: leave --device-artifacts out (a record made on that route would name files no build's records name)"
  [ "$ZONE_OVERLAY" != 1 ] || stop_now "--chat-qualification runs without the zone diagnostic: leave --zone-overlay out"
fi
ZONES="$(grep -c '^  zone ' <<<"$VALID" || true)"
# beta.2 S3: how many of them are enabled (a disabled zone has no rule), and whether they are the zones saved from the
# dashboard's editor (a file beside the configuration, read in place of its zones: list; the runtime says so)
ZONES_ON="$(grep -c '^  zone [^ ]*: [a-z]*, enabled, ' <<<"$VALID" || true)"
ZONES_SAVED="$(grep -m 1 '^  saved zones: ' <<<"$VALID" | sed 's/^  saved zones: the [0-9]* above are read from //' || true)"
ZONES_FILE="${CONFIG%.yaml}.zones.json"
zones_note() {  # $1: the line's opening. Said when no zone can alert, with what would change that.
  if [ "$ZONES_ON" != 0 ]; then return 0; fi
  if [ "$ZONES" != 0 ]; then
    echo "${1}none enabled: of the $ZONES configured, every one is disabled. People are detected and tracked; no zone alert can occur until one is enabled (Edit zones on the dashboard; it takes effect at the next launch)."
  elif [ -n "$ZONES_SAVED" ]; then
    echo "${1}none: the zones are read from $ZONES_FILE, which lists none. People are detected and tracked; no zone alert can occur until you draw one (Edit zones on the dashboard; it takes effect at the next launch), or delete that file to return to the zones: list of $CONFIG."
  fi
}

# Beta.2 fix16: when the llama-server path is the operator's own setting (LLAMA_SERVER in the settings file), a
# missing file or another build there is said as that, with what the installation's own place holds: built there and
# reporting the pinned commit, another commit, or nothing. Read only: no path is switched or written, and the advice
# to build is given only where no build of the pinned commit is at either place. Sets LLAMA_NOTE and LLAMA_ADVICE.
built_commit() { "$1" --version 2>&1 | sed -n 's/^version: .*commit \([0-9a-f]\{7,40\}\)).*/\1/p' | head -n 1; }
llama_path_note() {
  local own own_built
  LLAMA_NOTE=""; LLAMA_ADVICE=" Run: bash $PKG/build-llama.sh"
  grep -q '^LLAMA_SERVER=' "$SITE" 2>/dev/null || return 0  # the installation's own place: the advice stands as it is
  own="$ASSETS/$(python3 -I -B "$PKG/lib/beta.py" asset --package "$PKG" llama_server path 2>/dev/null)"
  LLAMA_NOTE=" That path is your own setting (LLAMA_SERVER in $SITE)."
  if [ "$own" -ef "$LLAMA_SERVER" ]; then return 0; fi
  if [ -f "$own" ] && [ -x "$own" ]; then
    own_built="$(built_commit "$own")"
    if [ -n "$own_built" ] && [ "${WANT#"$own_built"}" != "$WANT" ]; then
      LLAMA_NOTE+=" The installation's own build, $own, reports the pinned commit: to use it, remove the LLAMA_SERVER line from $SITE. No path is switched for you."
      LLAMA_ADVICE=" bash $PKG/configure.sh shows every path"
    else
      LLAMA_NOTE+=" The installation's own build, $own, reports commit '${own_built:-none}', which is not the pinned one either."
    fi
  else
    LLAMA_NOTE+=" The installation has no build of its own at $own."
  fi
}
WANT=""; LLAMA_NOTE=""; LLAMA_ADVICE=""
if ! python3 -I -B "$PKG/lib/beta.py" verify-assets --package "$PKG" --features "$FEATURES"; then
  if [ "$HAS_CHAT" = 1 ] && [ ! -f "$LLAMA_SERVER" ]; then
    WANT="$(python3 -I -B "$PKG/lib/beta.py" asset --package "$PKG" llama_server commit 2>/dev/null)" || WANT=""
    llama_path_note
    [ -z "$LLAMA_NOTE" ] || echo "llama-server: nothing is at $LLAMA_SERVER.$LLAMA_NOTE"
  fi
  stop_now "an asset is missing or is not the pinned file (above). bash $PKG/configure.sh shows every path"
fi
if [ "$HAS_CHAT" = 1 ]; then
  # the llama.cpp build: its own version line names its commit ("version: ... (build N, commit 19cce6919)"); no model is loaded
  WANT="$(python3 -I -B "$PKG/lib/beta.py" asset --package "$PKG" llama_server commit)" || stop_now "the asset manifest names no llama.cpp commit"
  BUILT="$(built_commit "$LLAMA_SERVER")"
  if [ -z "$BUILT" ] || [ "${WANT#"$BUILT"}" = "$WANT" ]; then
    llama_path_note
    [ -x "$LLAMA_SERVER" ] || LLAMA_NOTE=" It is not a program this account can run (no execute permission).$LLAMA_NOTE"
    stop_now "$LLAMA_SERVER is not the llama.cpp build this package needs (it reports commit '${BUILT:-none}', the pinned one is ${WANT:0:12}).$LLAMA_NOTE$LLAMA_ADVICE"
  fi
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

OVERLAY_ARG=(); [ "$ZONE_OVERLAY" != 1 ] || OVERLAY_ARG=(--zone-overlay)  # beta.2 fix19: the launch's own options
ADMIT="$(env -u SENTINEL_RTSP_URL -u SENTINEL_IDENTITY_PASSPHRASE PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$RT_PY" -B "$PKG/lib/admission_check.py" \
          "$CONFIG" "$IDENT" --engine "$ENGINE" --llama-server "$LLAMA_SERVER" --scene-model "$SCENE_MODEL" --scene-mmproj "$SCENE_MMPROJ" --weights-dir "$WEIGHTS_DIR" "${ROUTE[@]}" --features "$FEATURES" "${OVERLAY_ARG[@]}")" \
  || { printf '%s\n' "$ADMIT"
       if [ -n "$DEVICE_RECORD" ]; then stop_now "an admission decision is not as the device-artifacts route expects (above). Nothing is bypassed: QUICKSTART.md, section 1"; fi
       stop_now "an admission decision is not as this package expects (above). The default admission admits only the reference device's own files, and nothing is bypassed here. On your own device: the opt-in device-artifacts route, QUICKSTART.md, section 1"; }
# The stream the selection reads, as the admission check read it from the configuration: main_single only with face
# recognition (the runtime refuses it otherwise); the substream for every other selection.
STREAM="$(sed -n 's/^stream_profile=//p' <<<"$ADMIT" | head -n 1)"
if [ "$HAS_FACE" = 1 ]; then WANT_STREAM=main_single; STREAM_NAME=MAIN; else WANT_STREAM=sub; STREAM_NAME=SUB; fi
[ "$STREAM" = "$WANT_STREAM" ] || { printf '%s\n' "$ADMIT"; stop_now "the stream profile is '$STREAM' in $CONFIG, and this selection ($PROFILE) reads '$WANT_STREAM': main_single is for face recognition only (QUICKSTART.md, section 7)"; }
# Beta.2 fix16: chat's one decision for this launch, as the runtime itself makes it (the check above prints it from
# scene.chat_admission.decide over what this launch is). Beta.2 fix19: supported only when the check says ALL of:
# the decision is "supported"; chat is admitted and no validation run is allowed beside it; the setup it decided for
# is THIS launch's own setup (the one its configuration selects: a record of the other setup, or an answer that
# names no setup, supports nothing here); exactly one record, by its id; and no difference. And only on the
# reference file identity, without the zone diagnostic. Anything else, an incomplete or contradictory answer among
# it, is the validation run this launcher has always started. Nothing typed at this launcher takes part.
CHAT_SUPPORTED=0; CHAT_QUALIFICATION=""; CHAT_EXTENSION=""
if [ "$HAS_CHAT" = 1 ] && [ -n "$CHAT_SETUP" ] && [ -z "$DEVICE_RECORD" ] && [ "$ZONE_OVERLAY" != 1 ] \
   && grep -qxF 'chat_decision=supported' <<<"$ADMIT" && grep -qxF 'chat_admitted=True' <<<"$ADMIT" \
   && grep -qxF 'chat_validation_run_allowed=False' <<<"$ADMIT" \
   && [ "$(grep -c '^chat_admitted=' <<<"$ADMIT")" = 1 ] && [ "$(grep -c '^chat_validation_run_allowed=' <<<"$ADMIT")" = 1 ] \
   && grep -qxF "chat_setup=$CHAT_SETUP" <<<"$ADMIT" && [ "$(grep -c '^chat_setup=' <<<"$ADMIT")" = 1 ] \
   && [ "$(grep -c '^chat_qualification=' <<<"$ADMIT")" = 1 ] && [ "$(grep -c '^chat_decision=' <<<"$ADMIT")" = 1 ] \
   && ! grep -q '^chat_difference=' <<<"$ADMIT"; then
  CHAT_QUALIFICATION="$(sed -n 's/^chat_qualification=\(chatqual-[a-z0-9][a-z0-9-]\{2,60\}\)$/\1/p' <<<"$ADMIT" | head -n 1)"
  [ -z "$CHAT_QUALIFICATION" ] || CHAT_SUPPORTED=1
  # (25 December 2026) The decision may rest on the owner's one extension of that record to this build: the check
  # then says so in ONE line, with the extension's id. Said whole or not at all: a line that is not exactly an
  # extension's id, or more than one such line, supports nothing here.
  case "$(grep -c '^chat_extension=' <<<"$ADMIT")" in
    0) ;;
    1) CHAT_EXTENSION="$(sed -n 's/^chat_extension=\(chatext-[a-z0-9][a-z0-9-]\{2,70\}\)$/\1/p' <<<"$ADMIT" | head -n 1)"
       [ -n "$CHAT_EXTENSION" ] || CHAT_SUPPORTED=0 ;;
    *) CHAT_SUPPORTED=0 ;;
  esac
  [ "$CHAT_SUPPORTED" = 1 ] || CHAT_EXTENSION=""
fi
# Under what a supported chat runs, as every later line says it: a record of this very build, or the owner's
# extension of a record that measured an earlier build (then never without saying that this build was not retested)
CHAT_UNDER="qualification $CHAT_QUALIFICATION"
[ -z "$CHAT_EXTENSION" ] || CHAT_UNDER="the owner's extension $CHAT_EXTENSION of qualification $CHAT_QUALIFICATION (that record measured an earlier build; this build was not retested live)"
CHAT_DIFFERENCE="$(sed -n 's/^chat_difference=\([a-z_]\{1,40\}\)$/\1/p' <<<"$ADMIT" | head -n 1)"
# the names of the configuration values that are not the measured ones, when that is the difference (names only)
CHAT_SETTINGS="$(sed -n 's/^chat_settings=\([a-z_.,]\{1,400\}\)$/\1/p' <<<"$ADMIT" | head -n 1)"
# Why chat is not supported in this launch, said wherever it is not. NOT COVERED: the launch is not exactly its
# setup (the check's own chat_launch_not_a_setup line, whatever the registry holds: a run option, a changed
# setting, a face rule, the device-artifacts route), or an approval of THIS build does not cover this model or
# device. PENDING: the launch is its setup and this build carries no APPROVAL of it: no record of that setup, only
# one that is not an approval (pending, withdrawn or incomplete: record_invalid), or one that names another build
# (build: history here, as VERSION and the runtime say; build_unreadable: this build could not be compared). An
# approval of this build is never said to be pending, and a launch that no approval could cover is never said to
# wait for one. (scene.chat_admission.PENDING_DIFFERENCES is the runtime's same rule.)
CHAT_PENDING=""; CHAT_NOT_COVERED=""
CHAT_NOT_A_SETUP="$(sed -n 's/^chat_launch_not_a_setup=\([a-z_]\{1,40\}\)$/\1/p' <<<"$ADMIT" | head -n 1)"
if [ "$CHAT_SUPPORTED" != 1 ] && [ -n "$CHAT_SETUP" ]; then
  if [ -n "$CHAT_NOT_A_SETUP" ]; then
    CHAT_NOT_COVERED="$CHAT_NOT_A_SETUP${CHAT_SETTINGS:+ ($CHAT_SETTINGS)}"
  else
    case "$CHAT_DIFFERENCE" in
      ""|no_record_for_setup|record_invalid|build|build_unreadable) CHAT_PENDING="setup $CHAT_SETUP_LETTER ($CHAT_SETUP_SAYS)" ;;
      *) CHAT_NOT_COVERED="$CHAT_DIFFERENCE${CHAT_SETTINGS:+ ($CHAT_SETTINGS)}" ;;
    esac
  fi
fi
# The chat qualification run is made only of a launch that IS its setup, exactly, by the runtime's own account of
# what this launch is (the check's chat_launch_setup line, once, and no chat_launch_not_a_setup): a record of a
# setup can only be made from that setup. Refused here, before the camera, whatever the registry holds.
if [ "$QUALIFY" = 1 ]; then
  if ! grep -qxF "chat_launch_setup=$CHAT_SETUP" <<<"$ADMIT" || [ "$(grep -c '^chat_launch_setup=' <<<"$ADMIT")" != 1 ] \
     || grep -q '^chat_launch_not_a_setup=' <<<"$ADMIT"; then
    NOT_EXACT="$(sed -n 's/^chat_launch_not_a_setup=\([a-z_]\{1,40\}\)$/\1/p' <<<"$ADMIT" | head -n 1)"
    printf '%s\n' "$ADMIT"
    stop_now "--chat-qualification: this launch is not exactly setup $CHAT_SETUP_LETTER ($CHAT_SETUP_SAYS) as it is measured${NOT_EXACT:+: first difference: $NOT_EXACT}${CHAT_SETTINGS:+ ($CHAT_SETTINGS)}. A qualification run is made only of the setup itself: put the configuration back to the measured values (QUICKSTART.md, section 9)"
  fi
fi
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
  # Beta.2 fix16: how this launch runs chat. "supported": admitted by a qualification record of the launch's own
  # setup (decided above), so no validation flag. "validation": the guarded validation run, as before, also when
  # the operator asked for the qualification run. CHAT_MODE is what every later line of this launcher says and
  # records. Beta.2 fix19: face recognition does not change it (setup B: --face-validation and
  # --identity-retention are passed as in every face launch; the approval is of chat alone), and a launch that
  # leaves a part of its selection out is not the setup that was decided for.
  CHAT_MODE=none
  if [ "$RUN_CHAT" = 1 ]; then
    if [ "$CHAT_SUPPORTED" = 1 ] && [ "$RUN_FACE" = "$HAS_FACE" ] && [ "$QUALIFY" != 1 ]; then CHAT_MODE=supported; FLAGS+=(--chat)
    else CHAT_MODE=validation; FLAGS+=(--chat --chat-validation); fi
  fi
  FLAGS+=(--live-preview --feature-controls)
  [ "$ZONE_OVERLAY" != 1 ] || FLAGS+=(--zone-overlay)
  # What the guard requires before the run counts as ready: the setup's own requirement, admitted or as its
  # qualification run (neither can be met by the other setup's run, nor the admitted one by a validation run).
  case "$RUN_FACE$RUN_CHAT" in
    11) if [ "$CHAT_MODE" = supported ]; then READY=(--require-ready face_chat_windows_supported --scene-layers 25/25)
        elif [ "$QUALIFY" = 1 ]; then READY=(--require-ready face_chat_windows_qualification --scene-layers 25/25)
        else READY=(--require-ready face_chat_windows --scene-layers 25/25); fi ;;
    10) READY=(--require-ready face_windows) ;;
    01) if [ "$CHAT_MODE" = supported ]; then READY=(--require-ready core_chat_supported --scene-layers 25/25)
        elif [ "$QUALIFY" = 1 ]; then READY=(--require-ready core_chat_qualification --scene-layers 25/25)
        else READY=(--require-ready core_chat --scene-layers 25/25); fi ;;
    *)  READY=(--require-ready core) ;;  # the detector loaded and the tracker was built; nothing else was started
  esac
}
set_launch
# An open-ended launch is for ordinary sessions only: core monitoring, an approved chat setup (A, or B with its
# face recognition as the validation run it always is), or the experimental face and chat pair, which stays a
# validation run even without a clock limit. Both models, the reference files and the runtime's own decision.
if [ "$UNTIL_STOPPED" = 1 ]; then
  case "$RUN_FACE:$CHAT_MODE" in
    0:none|0:supported|1:supported) ;;
    1:validation) [ -z "$DEVICE_RECORD" ] || stop_now "the open-ended combined profile requires reference files" ;;
    *) stop_now "--until-stopped requires core, supported chat or the experimental face and chat pair" ;;
  esac
fi

# A fresh memory reading against what a launch needs: gate 1 with visual chat, gate 0 without. Sets FREE, AVAIL, IN_USE
# and SHORT (empty when it fits; else what is short, with the reading). It reads; it changes nothing.
# It fails closed. SHORT is set first and is cleared only where every figure was read as a whole number of bytes and
# every comparison was made and passed: a figure that is missing or is not a whole number of kB (an awk that prints
# 7.9872e+09, a file cut short, another unit), and a total that is zero or below what is said to be free or
# available (the guard's own telemetry_invalid), are refusals, and so is any error on the way. The released launcher
# stopped on such a reading; a reading that is not understood never passes here either.
# READINGS is set with SHORT: each reading the decision used, its limit, and whether it limits the launch, one per
# line ("what|reading B|limit|ok or LIMITING"); empty when the memory could not be read.
gate() {
  local k out code total short=()
  READINGS=""; MARGINS=""
  SHORT="memory could not be read ($MEMINFO did not give MemTotal, MemFree and MemAvailable as whole numbers of kB, with MemFree and MemAvailable at most MemTotal)"
  # one reading: the three figures below and the guard's helper all judge these same bytes. "$2" = same: the reading
  # just taken for another judgement of the same decision (beta.2 fix13: the lighter profile's), not a new one
  [ "${2:-}" = same ] || snap
  total="$(meminfo MemTotal)"; FREE="$(meminfo MemFree)"; AVAIL="$(meminfo MemAvailable)"
  for k in "$total" "$FREE" "$AVAIL"; do [[ "$k" =~ ^[0-9]{1,15}$ ]] || return 0; done
  [ "$total" -gt 0 ] && [ "$FREE" -le "$total" ] && [ "$AVAIL" -le "$total" ] || return 0
  IN_USE=$(( total - AVAIL ))
  if [ "$1" = 1 ]; then
    # with visual chat: the accepted launcher's three figures, each judged, so that every one that limits is named
    reading_line() { READINGS+="$1|$2 B|$3|$([ "$4" = 0 ] && echo ok || echo LIMITING)"$'\n'; }
    # (MARGINS: how far each figure is from its limit, "what|bytes"; negative: over it)
    MARGINS="MemFree|$(( FREE - FLOOR ))"$'\n'"MemAvailable|$(( AVAIL - 4000000000 ))"$'\n'"memory in use (MemTotal - MemAvailable)|$(( IN_USE_LIMIT - IN_USE ))"
    [ "$FREE" -ge "$FLOOR" ]; k=$?; reading_line "MemFree" "$FREE" "at least $FLOOR B" "$k"
    [ "$k" = 0 ] || short+=("MemFree $FREE B is below the launch floor $FLOOR B")
    [ "$AVAIL" -ge 4000000000 ]; k=$?; reading_line "MemAvailable" "$AVAIL" "at least 4000000000 B" "$k"
    [ "$k" = 0 ] || short+=("MemAvailable $AVAIL B is below 4,000,000,000 B")
    [ "$IN_USE" -lt "$IN_USE_LIMIT" ]; k=$?; reading_line "memory in use (MemTotal - MemAvailable)" "$IN_USE" "below $IN_USE_LIMIT B" "$k"
    [ "$k" = 0 ] || short+=("memory in use $IN_USE B is at or above $IN_USE_LIMIT B: the rise measured on the reference device would reach the guard's 4.8 GB stop")
    SHORT="$(printf '%s\n' "${short[@]}" | sed '/^$/d' | paste -sd '|' - | sed 's/|/; /g')"
  else
    out="$(python3 -I -B "$PKG/lib/launch_gate.py" --app "$APP" --meminfo <(printf '%s\n' "$MEMSNAP"))"; code=$?
    READINGS="$(sed -n 's/^guard_gate_reading=//p' <<<"$out" | sed 's/|\([0-9]*\)|/|\1 B|/; s/|\(at least\|below\) \([0-9]*\)|/|\1 \2 B|/; s/|limiting$/|LIMITING/')"
    MARGINS="$(sed -n 's/^guard_gate_margin=//p' <<<"$out")"
    STOP_LIMITS="$(sed -n 's/^guard_stop_limit=//p' <<<"$out" | sed 's/|/ /' | paste -sd '|' - | sed 's/|/; /g')"
    case "$code" in
      0) SHORT="" ;;
      3) SHORT="$(sed -n 's/^guard_gate_short=//p' <<<"$out" | paste -sd '|' - | sed 's/|/; /g')"
         SHORT="${SHORT:-the memory guard would refuse to start} (the memory guard's own start conditions)" ;;
      *) SHORT="the memory guard's start conditions could not be read"; READINGS=""; MARGINS="" ;;
    esac
  fi
}
# The start figure closest to its limit on the latest reading, from MARGINS and READINGS: sets TIGHT_WHAT (empty when
# nothing was read), TIGHT_MARGIN (bytes to spare; negative: over the limit), TIGHT_VALUE and TIGHT_LIMIT (as
# READINGS words them). It reads no memory and decides nothing.
tightest() {
  local what margin
  TIGHT_WHAT=""; TIGHT_MARGIN=""; TIGHT_VALUE=""; TIGHT_LIMIT=""
  while IFS='|' read -r what margin; do
    [[ "$margin" =~ ^-?[0-9]{1,15}$ ]] || continue
    if [ -z "$TIGHT_MARGIN" ] || [ "$margin" -lt "$TIGHT_MARGIN" ]; then TIGHT_WHAT="$what"; TIGHT_MARGIN="$margin"; fi
  done <<<"$MARGINS"
  [ -n "$TIGHT_WHAT" ] || return 0
  IFS='|' read -r what TIGHT_VALUE TIGHT_LIMIT margin < <(grep -F -m 1 "$TIGHT_WHAT|" <<<"$READINGS")
}
# The guard's own conditions for stopping a run that is under way (its constants, through lib/launch_gate.py): said
# beside the start limits so that the two are not taken for one another. Read once (it fills STOP_LIMITS in this
# shell, so call it as a command, never in a substitution); never judged by this launcher.
STOP_LIMITS=""
stop_limits() {
  [ -z "$STOP_LIMITS" ] || return 0
  STOP_LIMITS="$(python3 -I -B "$PKG/lib/launch_gate.py" --app "$APP" --meminfo "$MEMINFO" 2>/dev/null \
    | sed -n 's/^guard_stop_limit=//p' | sed 's/|/ /' | paste -sd '|' - | sed 's/|/; /g')"
  [ -n "$STOP_LIMITS" ] || STOP_LIMITS="not read"
}
# What READY means, said under it: one reading; the tightest start figure and what is to spare; how much memory in use
# moved since this launcher's previous reading, with a warning when that measured movement is as large as what is to
# spare; the start limits apart from the stop limits; and the recheck. Remembers the tightest figure for the final check.
say_provisional() {
  local moved elapsed spare few
  tightest
  echo "PROVISIONAL: this is one reading, not a reservation. Memory is read again at START, immediately before the camera would open (the final check), and the guard then decides for itself; a reading that no longer fits opens no camera."
  echo "The memory guard takes its own reading after START, once this launcher has started its helpers and the guard itself: later than every reading here, and it alone decides. RECHECK reads memory as it is now and cannot show what will have been added by then."
  [ -z "$TIGHT_WHAT" ] || echo "The tightest start figure: $TIGHT_WHAT is $TIGHT_VALUE, and this launch needs it $TIGHT_LIMIT: $TIGHT_MARGIN B to spare."
  elapsed=$(( SECONDS - MEM_PREV_S ))
  if [[ "$MEM_PREV_IN_USE" =~ ^[0-9]+$ ]] && [[ "${IN_USE:-}" =~ ^[0-9]+$ ]]; then
    moved=$(( IN_USE - MEM_PREV_IN_USE ))
    echo "Measured: memory in use moved by $moved B in the $elapsed s since this launcher's previous reading ($MEM_PREV_IN_USE B then, $IN_USE B now)."
    # (beta.2 fix13) a rise only, against memory in use's own margin: before, either direction against the tightest
    # figure's margin, which may be MemFree's
    spare="$(margin_of "memory in use (MemTotal - MemAvailable)")"
    if [ "$moved" -gt 0 ] && [[ "$spare" =~ ^[0-9]+$ ]] && [ "$moved" -ge "$spare" ]; then
      echo "WARNING (measured): that movement is as large as the $spare B now to spare. The final check may refuse this launch; if it does, nothing is opened and nothing is retried for you."
    fi
  fi
  if [[ "$MEM_PREV_FREE" =~ ^[0-9]+$ ]] && [[ "${FREE:-}" =~ ^[0-9]+$ ]]; then
    moved=$(( FREE - MEM_PREV_FREE ))
    echo "Measured: MemFree moved by $moved B in the same $elapsed s ($MEM_PREV_FREE B then, $FREE B now)."
    spare="$(margin_of MemFree)"
    if [ "$moved" -lt 0 ] && [[ "$spare" =~ ^[0-9]+$ ]] && [ "${moved#-}" -ge "$spare" ]; then
      echo "WARNING (measured): MemFree fell by ${moved#-} B, as much as the $spare B it has now to spare. The final check may refuse this launch; if it does, nothing is opened and nothing is retried for you."
    fi
  fi
  [[ "${IN_USE:-}" =~ ^[0-9]+$ ]] && { MEM_PREV_IN_USE="$IN_USE"; MEM_PREV_S=$SECONDS; }
  [[ "${FREE:-}" =~ ^[0-9]+$ ]] && MEM_PREV_FREE="$FREE"
  # what this installation's own earlier launches measured between this launcher's final check and the guard's first
  # reading, and a warning when the largest of those rises is as large as what is to spare now (for memory in use,
  # or for MemAvailable, which falls by the same bytes)
  earlier_rises
  if [ "$RISES_N" = 0 ]; then
    echo "No earlier launch of this installation is on record: how much memory in use rises between this launcher's final check and the guard's own reading has not been measured here."
  else
    echo "Measured in this installation's $RISES_N earlier launch$([ "$RISES_N" = 1 ] || echo es) on record: from this launcher's final check to the guard's own first reading, memory in use $([ "$RISE_MIN" -ge 0 ] && echo "rose by" || echo "changed by (a negative figure is a fall)") $RISE_MIN B$([ "$RISE_MIN" = "$RISE_MAX" ] || echo " to $RISE_MAX B")."
    spare="$(spare_for_a_rise)"
    if [[ "$spare" =~ ^[0-9]+$ ]] && [ "$RISE_MAX" -gt 0 ] && [ "$RISE_MAX" -ge "$spare" ]; then
      echo "WARNING (measured): a rise of $RISE_MAX B, as measured then, is as large as the $spare B now to spare: the guard would refuse this launch after START. Nothing is opened if it does, and nothing is retried for you."
    fi
  fi
  # MemFree on its own (beta.2 fix13): it is not memory in use, and a rise of the one is not a fall of the other
  if [ "$FALLS_N" = 0 ]; then
    [ "$RISES_N" = 0 ] || echo "MemFree's own movement between this launcher's final check and the guard's own reading is not on record for any earlier launch."
  else
    echo "Measured in this installation's $FALLS_N earlier launch$([ "$FALLS_N" = 1 ] || echo es) on record, MemFree on its own: from this launcher's final check to the guard's own first reading it $([ "$FALL_MIN" -ge 0 ] && echo "fell by" || echo "changed by (a negative figure is a rise)") $FALL_MIN B$([ "$FALL_MIN" = "$FALL_MAX" ] || echo " to $FALL_MAX B")."
    spare="$(margin_of MemFree)"
    if [[ "$spare" =~ ^[0-9]+$ ]] && [ "$FALL_MAX" -gt 0 ] && [ "$FALL_MAX" -ge "$spare" ]; then
      echo "WARNING (forecast from earlier launches): MemFree fell by up to $FALL_MAX B then, and it has $spare B to spare now: if it falls as much again, the guard would refuse this launch after START. Nothing is opened if it does, and nothing is retried for you."
    fi
  fi
  if [ "$RISES_N" != 0 ] || [ "$FALLS_N" != 0 ]; then
    # (beta.2 fix14) each figure by the count of launches that recorded THAT figure: before, the larger of the two
    # counts decided for both, so one MemFree record beside three of memory in use carried no caveat
    [ "$RISES_N" = 0 ] || [ "$RISES_N" -ge "$FEW_LAUNCHES" ] || echo "Few launches are on record for memory in use ($RISES_N): how much its rise varies from launch to launch is not known, so that figure is no bound."
    [ "$FALLS_N" = 0 ] || [ "$FALLS_N" -ge "$FEW_LAUNCHES" ] || echo "Few launches are on record for MemFree ($FALLS_N): how much its fall varies from launch to launch is not known, so that figure is no bound."
    echo "Those are forecasts from earlier launches, not the guard's reading: the guard decides on its own reading after START."
  fi
  READY_IN_USE="${IN_USE:-}"; READY_FREE="${FREE:-}"
  stop_limits
  echo "Start limits apply only before the camera is opened. Stop limits while it runs are other figures, the guard's own: $STOP_LIMITS."
  echo "To read memory again before you type the camera URL, type RECHECK at the URL prompt: nothing is closed, stopped or changed."
  READY_WHAT="$TIGHT_WHAT"; READY_VALUE="$TIGHT_VALUE"
}
# What this installation's earlier launches measured (lib/launch_gate.py --earlier-launches reads their records:
# this launcher's final reading and the guard's own first reading). Read once: sets RISES_N (how many launches
# recorded both), RISE_MIN and RISE_MAX (bytes). A measurement of this device; no figure for the rise is defined here.
# Beta.2 fix13: MemFree on its own as well (FALLS_N launches recorded it at both readings; FALL_MIN and FALL_MAX: how
# much it fell, negative when it rose). FEW_LAUNCHES: below this many launches on record, the launcher says that
# how much the figures vary is not known (a proposed figure: three).
RISES_N=""; RISE_MIN=""; RISE_MAX=""; READY_IN_USE=""; FINAL_IN_USE=""
FALLS_N=0; FALL_MIN=""; FALL_MAX=""; READY_FREE=""; FINAL_FREE=""; FEW_LAUNCHES=3
earlier_rises() {
  local out rise figure
  [ -z "$RISES_N" ] || return 0
  RISES_N=0; FALLS_N=0
  out="$(python3 -I -B "$PKG/lib/launch_gate.py" --app "$APP" --earlier-launches "$OBS_ROOT" 2>/dev/null)" || return 0
  while IFS='|' read -r _ _ rise _; do
    [[ "$rise" =~ ^-?[0-9]{1,15}$ ]] || continue
    RISES_N=$((RISES_N + 1))
    if [ -z "$RISE_MIN" ] || [ "$rise" -lt "$RISE_MIN" ]; then RISE_MIN="$rise"; fi
    if [ -z "$RISE_MAX" ] || [ "$rise" -gt "$RISE_MAX" ]; then RISE_MAX="$rise"; fi
  done < <(sed -n 's/^launch_rise=//p' <<<"$out")
  while IFS='|' read -r figure _ _ rise _; do
    [ "$figure" = MemFree ] && [[ "$rise" =~ ^-?[0-9]{1,15}$ ]] || continue
    FALLS_N=$((FALLS_N + 1))
    if [ -z "$FALL_MIN" ] || [ "$rise" -lt "$FALL_MIN" ]; then FALL_MIN="$rise"; fi
    if [ -z "$FALL_MAX" ] || [ "$rise" -gt "$FALL_MAX" ]; then FALL_MAX="$rise"; fi
  done < <(sed -n 's/^launch_move=//p' <<<"$out")
  return 0
}
# One start figure's bytes to spare on the latest reading (MARGINS), by its name; nothing when it was not read.
margin_of() {
  local what margin
  while IFS='|' read -r what margin; do
    if [ "$what" = "$1" ] && [[ "$margin" =~ ^-?[0-9]{1,15}$ ]]; then echo "$margin"; return 0; fi
  done <<<"$MARGINS"
  return 0
}
# The bytes to spare, on the latest reading, for a rise of memory in use: the smaller of the margins of memory in use
# and of MemAvailable (MARGINS); nothing when neither was read.
spare_for_a_rise() {
  local what margin spare=""
  while IFS='|' read -r what margin; do
    case "$what" in "memory in use (MemTotal - MemAvailable)"|MemAvailable) ;; *) continue ;; esac
    [[ "$margin" =~ ^-?[0-9]{1,15}$ ]] || continue
    if [ -z "$spare" ] || [ "$margin" -lt "$spare" ]; then spare="$margin"; fi
  done <<<"$MARGINS"
  [ -z "$spare" ] || echo "$spare"
}
# Said when the guard itself refused to start: its reading comes after this launcher has started it, so this
# launcher's READY and final check can both have passed. The reading the guard decided on and each start condition
# it did not meet, in the guard's own words (lib/launch_gate.py --judged reads the guard's record), and the measured
# difference to this launcher's readings. No cause is named: these readings do not show one.
say_guard_refusal() {
  local out label short sample used free
  out="$(python3 -I -B "$PKG/lib/launch_gate.py" --app "$APP" --judged "$OBS/guard/result.json" 2>/dev/null)" || true
  label="$(sed -n 's/^guard_refusal=//p' <<<"$out" | head -n 1)"
  case "$label" in
    initial_headroom_refused|memory_guard_already_met) ;;  # the guard's two memory conditions: READY was about these
    *)  # a refusal for another reason (its folder exists, a port is in use, a model server runs): READY said nothing of it
      echo "GUARD CHECK: the memory guard refused to start (${label:-its reason is not recorded}). That is not one of its memory conditions, and no memory reading decided it."
      echo "The camera was not opened. Nothing is retried for you, and the camera address you typed is not kept."
      return 0 ;;
  esac
  short="$(sed -n 's/^guard_refusal_short=//p' <<<"$out" | paste -sd '|' - | sed 's/|/; /g')"
  echo "GUARD CHECK: the provisional READY did not hold. The memory guard read memory itself, after this launcher had started it, and refused to start ($label)${short:+: $short}."
  sample="$(sed -n 's/^guard_refusal_sample=//p' <<<"$out" | head -n 1)"
  if [[ "$sample" =~ ^memfree_bytes=([0-9]+)\ memavailable_bytes=([0-9]+)\ in_use_bytes=([0-9]+)$ ]]; then
    used="${BASH_REMATCH[3]}"; free="${BASH_REMATCH[1]}"
    echo "The guard's reading: MemFree $free B, MemAvailable ${BASH_REMATCH[2]} B, memory in use $used B."
    if [[ "$FINAL_IN_USE" =~ ^[0-9]+$ ]]; then
      echo "Measured: memory in use was ${READY_IN_USE:-not read} B at READY, $FINAL_IN_USE B at this launcher's final check and $used B in the guard's reading: $([ "$used" -ge "$FINAL_IN_USE" ] && echo "$(( used - FINAL_IN_USE )) B more" || echo "$(( FINAL_IN_USE - used )) B less") than at the final check. These readings do not say what added it."
    fi
    if [[ "$FINAL_FREE" =~ ^[0-9]+$ ]]; then  # beta.2 fix13: MemFree's own readings, not inferred from memory in use
      echo "Measured: MemFree was ${READY_FREE:-not read} B at READY, $FINAL_FREE B at this launcher's final check and $free B in the guard's reading: $([ "$free" -le "$FINAL_FREE" ] && echo "$(( FINAL_FREE - free )) B less" || echo "$(( free - FINAL_FREE )) B more") than at the final check."
    fi
  fi
  echo "The camera was not opened. Nothing is retried for you, and the camera address you typed is not kept. Run start.sh again when memory allows."
}
# Said when the final check at START refuses: what the figure that was tightest at READY reads now, and that nothing
# is retried. The STOP line that follows names every condition that is not met, as the guard words it.
say_final_refusal() {
  local what now limit state
  [ -n "${READY_WHAT:-}" ] || return 0
  IFS='|' read -r what now limit state < <(grep -F -m 1 "$READY_WHAT|" <<<"$READINGS")
  if [[ "${now% B}" =~ ^[0-9]+$ ]] && [[ "${READY_VALUE% B}" =~ ^[0-9]+$ ]]; then
    echo "FINAL CHECK: the provisional READY no longer holds. $READY_WHAT was $READY_VALUE at READY and is $now now: it changed by $(( ${now% B} - ${READY_VALUE% B} )) B."
  else
    echo "FINAL CHECK: the provisional READY no longer holds."
  fi
  echo "Nothing is retried for you, and the camera address you typed is not kept. Run start.sh again when memory allows."
}
# The desktop, read only (systemctl is-active display-manager), and only for a launch with visual chat: it needs a
# headless session. Sets DESKTOP and HEADLESS_SHORT (empty when no desktop session runs).
desktop_gate() {
  DESKTOP="$(systemctl is-active display-manager 2>/dev/null | head -n 1)"; DESKTOP="${DESKTOP:-unknown}"
  case "$DESKTOP" in
    inactive|failed) HEADLESS_SHORT="" ;;
    *) HEADLESS_SHORT="visual chat needs a headless session, and the desktop (display-manager) is $DESKTOP" ;;
  esac
}
# Beta.2 fix16: what holds the memory that a launch with visual chat is short of, said under NOT READY. Read only: the
# aid measures the share of the page cache that the two model files verified above hold, and reads the device's
# desktop processes and logins. Sets MODEL_CACHE_BYTES (0 when not measured) and RELEASE_OFFER: 1 only when a typed
# RELEASE can help (MemFree is what is short, and the two files hold at least RELEASE_WORTH_BYTES of the cache).
MODEL_CACHE_BYTES=0; RELEASE_OFFER=0; MODEL_RELEASE=""
model_cache_measured() {  # sets MODEL_CACHE_BYTES and MODEL_CACHE_DETAIL; 0 when the two files' share was measured
  local out code n
  MODEL_CACHE_BYTES=0; MODEL_CACHE_DETAIL=""
  out="$("${AID[@]}" cache-measure "$SCENE_MODEL" "$SCENE_MMPROJ" 2>/dev/null)"; code=$?
  n="$(sed -n 's/^model_cache_bytes=//p' <<<"$out" | head -n 1)"
  if [ "$code" = 0 ] && [[ "$n" =~ ^[0-9]{1,15}$ ]] && grep -qx 'model_cache=measured' <<<"$out"; then
    MODEL_CACHE_BYTES="$n"; return 0
  fi
  MODEL_CACHE_DETAIL="$(sed -n 's/^model_cache_unreadable=\(.*\):\(.*\)$/\1: \2/p' <<<"$out" | paste -sd '|' - | sed 's/|/, /g')"
  MODEL_CACHE_DETAIL="${MODEL_CACHE_DETAIL:-no result was reported}"
  return 1
}
host_read() {  # sets HOST_N (a count, or unread), HOST_LIST (one process per line), LOGINS_N and LOGINS_LIST
  local out name kind display owner pid rss line
  out="$("${AID[@]}" host --proc "$PROCFS" 2>/dev/null)"
  HOST_N="$(sed -n 's/^desktop_processes=//p' <<<"$out" | head -n 1)"; [[ "$HOST_N" =~ ^[0-9]{1,6}$ ]] || HOST_N=unread
  LOGINS_N="$(sed -n 's/^logins=//p' <<<"$out" | head -n 1)"; [[ "$LOGINS_N" =~ ^[0-9]{1,6}$ ]] || LOGINS_N=unread
  HOST_LIST=""; HOST_SHORT=""
  while IFS='|' read -r name kind display owner pid rss; do
    [ -n "$name" ] || continue
    [[ "$rss" =~ ^[0-9]{1,15}$ ]] && rss="$rss B resident" || rss="resident memory not read"
    line="$name on display $display"
    [ "$kind" != virtual ] || line+=", a virtual desktop that no display manager owns"
    HOST_LIST+="${HOST_LIST:+; }$line (owner $owner, process $pid, $rss)"
    HOST_SHORT+="${HOST_SHORT:+; }$name on display $display, $([ "$kind" != virtual ] || echo "virtual, ")owner $owner, $rss"
  done < <(sed -n 's/^desktop_process=//p' <<<"$out")
  LOGINS_LIST="$(sed -n 's/^login=\([^|]*\)|\([^|]*\)|\(.*\)$/\1 on \2, \3/p' <<<"$out" | paste -sd '|' - | sed 's/|/; /g')"
}
what_holds_the_memory() {
  local short
  RELEASE_OFFER=0
  echo "What holds the memory (measured now, read only):"
  tightest
  if [ -n "$TIGHT_WHAT" ] && [ "${TIGHT_MARGIN#-}" != "$TIGHT_MARGIN" ]; then
    echo "  The figure that limits most: $TIGHT_WHAT, $TIGHT_VALUE; it needs $TIGHT_LIMIT, and is ${TIGHT_MARGIN#-} B short."
  fi
  short="$(margin_of MemFree)"
  if [[ "$short" =~ ^-[0-9]+$ ]]; then
    if [[ "${AVAIL:-}" =~ ^[0-9]+$ ]] && [[ "${FREE:-}" =~ ^[0-9]+$ ]] && [ "$AVAIL" -ge "$FREE" ]; then
      echo "  MemFree does not count the page cache: $((AVAIL - FREE)) B of this device's memory is cache or otherwise reclaimable (MemAvailable - MemFree, the same reading)."
    fi
  elif [ -n "$READINGS" ]; then
    echo "  MemFree is not what is short. The page cache counts as available, so giving any of it back would not change this figure."
  fi
  if model_cache_measured; then
    echo "  The two model files this launcher has just verified hold $MODEL_CACHE_BYTES B of the page cache (measured now; nothing was changed)."
    if [[ "$short" =~ ^-[0-9]+$ ]] && [ "$MODEL_CACHE_BYTES" -ge "$RELEASE_WORTH_BYTES" ]; then
      RELEASE_OFFER=1
      echo "  Giving that back can raise MemFree by at most $MODEL_CACHE_BYTES B; it is ${short#-} B short$([ "$MODEL_CACHE_BYTES" -ge "${short#-}" ] || echo ", so that alone would not be enough")."
    fi
  else
    echo "  The model files' share of the page cache could not be measured ($MODEL_CACHE_DETAIL); nothing was changed."
  fi
  host_read
  case "$HOST_N" in
    unread) echo "  Which desktop processes run on this device could not be read." ;;
    0) echo "  No X, VNC or compositor process is running on this device." ;;
    *) echo "  Also running on this device: $HOST_LIST."
       echo "  The launcher stops none of them and does not judge them: whether a desktop stays is its owner's decision." ;;
  esac
  if [ "$LOGINS_N" = unread ]; then echo "  Who is logged in could not be read."
  else echo "  Logged in: $LOGINS_N${LOGINS_LIST:+ ($LOGINS_LIST)}."; fi
}
# The operator typed RELEASE: the kernel is told that the cached pages of exactly the two verified model files are not
# needed (the aid: one advice per file, on a read-only descriptor), and what was given back and what is left are said
# as measured. A partial or failed release is said as that; nothing is tried in its place. Sets MODEL_RELEASE.
release_model_cache() {
  local out code detail
  RELEASE_FREE_BEFORE="${FREE:-unread}"
  out="$("${AID[@]}" cache-release "$SCENE_MODEL" "$SCENE_MMPROJ" 2>/dev/null)"; code=$?
  REL_RESULT="$(sed -n 's/^model_cache_release=//p' <<<"$out" | head -n 1)"
  REL_BYTES="$(sed -n 's/^model_cache_released_bytes=//p' <<<"$out" | head -n 1)"
  REL_LEFT="$(sed -n 's/^model_cache_left_bytes=//p' <<<"$out" | head -n 1)"
  [[ "$REL_BYTES" =~ ^[0-9]{1,15}$ ]] || REL_BYTES=unknown
  [[ "$REL_LEFT" =~ ^[0-9]{1,15}$ ]] || REL_LEFT=unknown
  case "$code:$REL_RESULT:$REL_BYTES:$REL_LEFT" in
    0:done:[0-9]*:0)
      echo "Released: $REL_BYTES B of the two model files' page cache. None of it is left in the cache." ;;
    0:partial:[0-9]*:[0-9]*)
      echo "Released: $REL_BYTES B of the two model files' page cache; $REL_LEFT B of them is still cached (the kernel keeps a page that is in use or not yet written to the disk). Nothing was forced." ;;
    *)
      detail="$(sed -n 's/^model_cache_advice_failed=\(.*\):\(.*\)$/\1: \2/p; s/^model_cache_unreadable=\(.*\):\(.*\)$/\1: \2/p' <<<"$out" | paste -sd '|' - | sed 's/|/, /g')"
      REL_RESULT=failed
      echo "The release did not work as asked (${detail:-no result was reported}): $REL_BYTES B was given back and $REL_LEFT B is still cached. Nothing else is tried in its place, and nothing else was touched." ;;
  esac
  MODEL_RELEASE="typed result=$REL_RESULT released_bytes=$REL_BYTES left_bytes=$REL_LEFT"
}
# A lighter profile instead of the selection, on a fresh reading (lib/launch_gate.py --lighter-for: offered only when
# the package's record validates it on the target hardware and the reading fits what it was validated with). Sets
# LIGHTER_ID (empty when none is offered), LIGHTER_FEATURES, LIGHTER_LEFT_OUT, LIGHTER_UNAVAILABLE, LIGHTER_STARTED,
# LIGHTER_VALIDATED and LIGHTER_WHY_NOT (why each profile considered is not offered, one per line).
lighter_gate() {
  local out
  # the latest reading (MEMSNAP), the one its decision shows, never a reading of its own (beta.2 fix13)
  out="$(python3 -I -B "$PKG/lib/launch_gate.py" --app "$APP" --meminfo <(printf '%s\n' "$MEMSNAP") --profiles "$PKG/manifest/profiles.json" \
          --lighter-for "$FEATURES" --desktop "${DESKTOP:-unknown}")"
  LIGHTER_ID="$(sed -n 's/^lighter_offer=//p' <<<"$out" | head -n 1)"; [ "$LIGHTER_ID" != none ] || LIGHTER_ID=""
  LIGHTER_FEATURES="$(sed -n 's/^lighter_offer_features=//p' <<<"$out" | head -n 1)"
  LIGHTER_LEFT_OUT="$(sed -n 's/^lighter_offer_left_out=//p' <<<"$out" | head -n 1)"
  LIGHTER_UNAVAILABLE="$(sed -n 's/^lighter_offer_unavailable=//p' <<<"$out" | head -n 1)"
  LIGHTER_STARTED="$(sed -n 's/^lighter_offer_started=//p' <<<"$out" | head -n 1)"
  LIGHTER_VALIDATED="$(sed -n 's/^lighter_offer_validated=//p' <<<"$out" | head -n 1)"
  LIGHTER_WHY_NOT="$(sed -n 's/^lighter_considered=\([^ ]*\) features=\([^ ]*\) eligible=no reason=/\1 (\2): /p; s/^lighter_considered=none reason=/the lighter profiles: /p' <<<"$out")"
  # what this launch would start is the selection without visual chat, and nothing else (face recognition, when it
  # is selected, keeps its main stream and its enrollment): a record naming anything else offers nothing
  if [ -n "$LIGHTER_ID" ] && [ "$LIGHTER_FEATURES" != "${FEATURES%,chat}" ]; then
    LIGHTER_WHY_NOT="${LIGHTER_WHY_NOT:+$LIGHTER_WHY_NOT$'\n'}$LIGHTER_ID ($LIGHTER_FEATURES): this launcher starts only the selection without visual chat (${FEATURES%,chat})"
    LIGHTER_ID=""
  fi
}
print_readings() {
  local what value limit state
  [ -n "$READINGS$HEADLESS_SHORT" ] || return 0
  echo "Readings, and what this launch needs:"
  while IFS='|' read -r what value limit state; do
    [ -n "$what" ] && printf '  %-42s %-16s needs %-24s %s\n' "$what" "$value" "$limit" "$state"
  done <<<"$READINGS"
  if [ "$RUN_CHAT" = 1 ]; then
    printf '  %-42s %-16s needs %-24s %s\n' "desktop session (display-manager)" "$DESKTOP" "none running" "$([ -z "$HEADLESS_SHORT" ] && echo ok || echo LIMITING)"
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
  echo "BETA_CHECK_PROFILE=$FEATURES ($PROFILE${NOT_SELECTED:+; not selected, and nothing of it is needed: $NOT_SELECTED}); camera stream: $STREAM_NAME; zones configured: $ZONES; zones enabled: $ZONES_ON"
  [ "$ZONES" != 0 ] || [ -n "$ZONES_SAVED" ] || echo "zones=none (people are detected and tracked; no zone alert can occur until you add a zone to $CONFIG)"
  zones_note "zones="
  [ -z "$ZONES_SAVED" ] || echo "zones_source=saved_file ($ZONES_SAVED)"
  [ "$ZONE_OVERLAY" != 1 ] || echo "diagnostic=zone_overlay (the live view's pictures show the zones, each person's box, the point the zone rule tested and what it decided; nothing is saved)"
  if [ "$SWAP_RULE" = strict ]; then
    echo "guard_swap_rule=strict (any change of the system's swap counters stops the run${SWAP_NOT_TAKEN:+; $SWAP_NOT_TAKEN})"
  else
    echo "guard_swap_rule=$SWAP_RULE (a supervised trial for this launch only, as asked: one page swapped in, once in the run, is a recorded warning; a candidate, not validated; every other limit stops the run as before; taken at the launch only with its warning on the terminal that is typed on, and a page is let pass only under live supervision: that terminal connected and the dashboard open in a visible tab)"
  fi
  if [ "$HAS_CHAT" = 1 ]; then
    # beta.2 fix16: how a launch of this selection would run chat, from the decision above (never from an option)
    if [ "$CHAT_MODE" = supported ] && [ -n "$CHAT_EXTENSION" ]; then
      echo "chat_support=supported_by_extension (Visual chat · Supported by extension: the owner's extension $CHAT_EXTENSION extends qualification $CHAT_QUALIFICATION, which measured an earlier build, to this build, for this model, device and setup $CHAT_SETUP_LETTER ($CHAT_SETUP_SAYS). This build was NOT retested live; VERSION lists the files that differ: chat starts without the validation flag$([ "$HAS_FACE" = 1 ] && echo "; face recognition and identity retention stay experimental, and the run's cases stay in validation history" || echo ", as a monitoring run"); answers stay advisory)"
    elif [ "$CHAT_MODE" = supported ]; then
      echo "chat_support=supported (Visual chat · Supported: qualification $CHAT_QUALIFICATION covers this build, model, device and setup $CHAT_SETUP_LETTER ($CHAT_SETUP_SAYS): chat starts without the validation flag$([ "$HAS_FACE" = 1 ] && echo "; face recognition and identity retention stay experimental, and the run's cases stay in validation history" || echo ", as a monitoring run"); answers stay advisory)"
    elif [ "$QUALIFY" = 1 ]; then
      echo "chat_support=validation_run (the chat qualification run of setup $CHAT_SETUP_LETTER, as asked: a validation run of $QUALIFY_S s under the strict swap rule; it qualifies nothing by itself)"
    else
      if [ -n "$CHAT_NOT_COVERED" ]; then
        echo "chat_support=validation_run (experimental: this launch is not covered by a chat qualification record of this build; first difference: $CHAT_NOT_COVERED; an approval covers setup $CHAT_SETUP_LETTER only exactly as it was measured, for this build, model and device)"
      else
        echo "chat_support=validation_run (experimental: no chat qualification record of this build covers this launch${CHAT_PENDING:+; pending: the approval of $CHAT_PENDING}${CHAT_DIFFERENCE:+; first difference: $CHAT_DIFFERENCE}; nothing typed here can change that)"
      fi
    fi
    snap
    echo "memfree_bytes=$(meminfo MemFree) launch_floor_bytes=$FLOOR display_manager=$(systemctl is-active display-manager 2>/dev/null || true)"
    desktop_gate
    echo "headless_session=$([ -z "$HEADLESS_SHORT" ] && echo yes || echo "no: $HEADLESS_SHORT; the separate step for it: bash $PKG/prepare-headless.sh")"
    # beta.2 fix16 (read only): the two verified model files' share of the page cache, the desktop processes, the logins
    if model_cache_measured; then echo "model_files_page_cache_bytes=$MODEL_CACHE_BYTES (the two model files this check has just verified; measured, nothing changed)"
    else echo "model_files_page_cache_bytes=not_measured ($MODEL_CACHE_DETAIL)"; fi
    host_read
    echo "desktop_processes=$HOST_N$([ -z "$HOST_SHORT" ] || echo " ($HOST_SHORT; read only: the launcher stops none)")"
    echo "logins=$LOGINS_N"
    lighter_gate
    echo "lighter_offer_now=${LIGHTER_ID:-none}$([ -z "$LIGHTER_ID" ] || echo " ($LIGHTER_FEATURES; validated: $LIGHTER_VALIDATED)")"
    [ -z "$LIGHTER_WHY_NOT" ] || sed 's/^/lighter_not_offered=/' <<<"$LIGHTER_WHY_NOT"
  else
    gate 0
    echo "memfree_bytes=${FREE:-unread} memavailable_bytes=${AVAIL:-unread} launch_memory_now=$([ -z "$SHORT" ] && echo sufficient || echo "short: $SHORT")"
    tightest
    [ -z "$TIGHT_WHAT" ] || echo "launch_memory_tightest=$TIGHT_WHAT is $TIGHT_VALUE; needs $TIGHT_LIMIT; margin $TIGHT_MARGIN B (a reading, not a reservation)"
  fi
  # where this installation keeps the libraries' caches, settings and temporary files, as just exported
  sed -n 's/^\([A-Z_][A-Z_]*=..*\)$/local_env \1/p' <<<"$BETA_LOCAL_LINES" | grep -v '^local_env LOCAL_ENV_COUNT='
  echo "local_env_set_in_your_shell_and_not_used=${BETA_LOCAL_REPLACED:-none}"
  if [ -n "$DEVICE_RECORD" ]; then
    echo "BETA_CHECK_ROUTE=device_artifacts (opt-in, experimental validation runs only: this device's files equal its record; its resources are NOT validated, resource_validation=pending; platform $PLATFORM_STATE)"
  fi
  # What no check here can supply: a measured run of this selection on this device. (Beta.2 fix16: but where the
  # runtime's own decision found a chat qualification record that covers this launch, that record is such a run.)
  if [ "$CHAT_MODE" = supported ] && [ -n "$CHAT_EXTENSION" ]; then
    echo "on_device_admission_evidence=chat_qualification_record_extended ($CHAT_QUALIFICATION: a measured run of an EARLIER build, on this model, device and setup $CHAT_SETUP_LETTER, extended to this build by the owner's decision $CHAT_EXTENSION; nothing was measured on this build; it covers chat in that setup and nothing else$([ "$HAS_FACE" != 1 ] || echo " (face recognition and identity retention: pending, experimental)"), and this check measured nothing)"
  elif [ "$CHAT_MODE" = supported ]; then
    echo "on_device_admission_evidence=chat_qualification_record ($CHAT_QUALIFICATION: a measured run of this build, model, device and setup $CHAT_SETUP_LETTER; it covers chat in that setup and nothing else$([ "$HAS_FACE" != 1 ] || echo " (face recognition and identity retention: pending, experimental)"), and this check measured nothing)"
  else
    echo "on_device_admission_evidence=pending (no run of this selection has been measured on this device; the memory limits are the reference device's and are limits, not evidence)"
  fi
  echo "BETA_CHECK=passed (no credentials asked, no sudo, the camera was not opened, no model was loaded)"
  exit 0
fi

# ---- launch mode ----
[ -t 0 ] && [ -t 1 ] || stop_now "run this in an interactive SSH shell"
# Beta.2 fix15 (the independent review of 20 December 2026, finding 3): the trial rule's warning is written on this
# launcher's standard error. The launch asks for a terminal on standard input and output only, so
# `start.sh --swap-in-trial 2>file` took the trial rule and its warning went into the file. For the trial rule all
# three streams must be THE SAME terminal, the one that is typed on: with standard error redirected, piped, or on
# another terminal, the strict rule is used and said (the guard checks the same again and decides for itself).
if [ "$SWAP_RULE" != strict ]; then
  TYPED_ON="$(tty 2>/dev/null || true)"; STREAMS=""
  if [ ! -t 2 ]; then STREAMS="standard error is not a terminal (it is redirected or piped)"
  elif [ -z "$TYPED_ON" ] || [ "${TYPED_ON#/dev/}" = "$TYPED_ON" ]; then STREAMS="the terminal that is typed on could not be named"
  elif [ "$(readlink "/proc/$$/fd/1" 2>/dev/null)" != "$TYPED_ON" ]; then STREAMS="standard output is another terminal than the one that is typed on"
  elif [ "$(readlink "/proc/$$/fd/2" 2>/dev/null)" != "$TYPED_ON" ]; then STREAMS="standard error is another terminal than the one that is typed on"
  fi
  if [ -n "$STREAMS" ]; then
    SWAP_RULE=strict
    SWAP_NOT_TAKEN="--swap-in-trial needs its warning on the terminal that is typed on, and $STREAMS: the strict rule is used"
  fi
fi
cat <<BOX

=========================== BEFORE YOU LAUNCH ===========================
  What opens the camera : only typing START at the last prompt below.
  What starts           : $PROFILE
BOX
[ -z "$NOT_SELECTED" ] || echo "  Not selected          : $NOT_SELECTED (nothing of it is needed)"
if [ "$QUALIFY" = 1 ]; then DURATION_S="$QUALIFY_S"; fi  # the qualification run's own length (beta.2 fix16)
if [ "$UNTIL_STOPPED" = 1 ]; then
  echo "  How long              : no time limit. Stop with Ctrl-C or stop.sh. The strict guard stays active."
else
  cat <<BOX
  How long              : at most $((DURATION_S / 60)) minutes after the models are ready
                          (1-2 min to load); it then stops by itself.
BOX
fi
cat <<BOX
  Where to be           : anywhere; ordinary use, nothing is cued.
  To stop early         : Ctrl-C ONCE in this window, then wait for OBS_exit.
  Dashboard             : start the SSH tunnel first (QUICKSTART.md).
BOX
if [ "$SWAP_RULE" = strict ]; then
  echo "  Guard's swap rule     : strict: any change of the system's swap"
  echo "                          counters stops the run."
else
  echo "  Guard's swap rule     : SUPERVISED TRIAL, as you asked (below)."
fi
if [ "$CHAT_MODE" = supported ]; then
  if [ -n "$CHAT_EXTENSION" ]; then
    cat <<BOX
  Chat                  : Visual chat · Supported by extension
                          The owner extended the approval that
                          qualification $CHAT_QUALIFICATION
                          measured on an EARLIER build to this build
                          (extension $CHAT_EXTENSION;
                          setup $CHAT_SETUP_LETTER: $CHAT_SETUP_SAYS).
                          THIS BUILD WAS NOT RETESTED LIVE.
BOX
  else
    cat <<BOX
  Chat                  : Visual chat · Supported
                          for this build, model and device by
                          qualification $CHAT_QUALIFICATION
                          (setup $CHAT_SETUP_LETTER: $CHAT_SETUP_SAYS).
BOX
  fi
  cat <<'BOX'
                          Decided before anything is loaded: the runtime
                          confirms it once the models have loaded, and
                          says so on the dashboard.
                          Answers are advisory and can be wrong.
BOX
  if [ "$HAS_FACE" = 1 ]; then
    cat <<'BOX'
  Experimental          : face recognition and identity retention stay
                          experimental validation features. The approval is
                          of chat alone: it says nothing of who is
                          recognized, and a displayed name is never an
                          access decision. This run's cases stay in
                          validation history.
BOX
  fi
  cat <<'BOX'
  Validates nothing else: no other setup, model, device or build is
                          covered, and nothing is measured by this launch.
BOX
elif [ "$QUALIFY" = 1 ]; then
  cat <<BOX
  CHAT QUALIFICATION RUN: a VALIDATION RUN, as you asked: $((QUALIFY_S / 60)) minutes from
                          readiness, strict swap rule, the runtime's status
                          saved at four moments. Start the question load
                          from another shell BEFORE you type START.
  Setup                 : $CHAT_SETUP_LETTER ($CHAT_SETUP_SAYS).
  Qualifies nothing     : its records are read afterwards by
                          benchmarks/runner/chat_qualify.py; a record enters
                          a build only by the maintainer's own commit.
BOX
  if [ "$HAS_FACE" = 1 ]; then
    cat <<'BOX'
  Experimental          : face recognition and identity retention are
                          experimental; this run qualifies chat only, and
                          nothing of recognition.
BOX
  fi
elif [ "$HAS_FACE" = 1 ]; then
  cat <<'BOX'
  Validates nothing     : face results and identity retention are
                          experimental; this admits nothing.
BOX
  [ -z "$CHAT_PENDING" ] || [ "$RUN_CHAT" != 1 ] || echo "  Chat                  : experimental validation run. Pending: the approval of $CHAT_PENDING for this build."
  [ -z "$CHAT_NOT_COVERED" ] || [ "$RUN_CHAT" != 1 ] || echo "  Chat                  : experimental validation run. This launch is not covered by an approval (first difference: $CHAT_NOT_COVERED)."
else
  cat <<'BOX'
  Validates nothing     : this device's memory use and speed are not
                          validated; admission evidence is pending.
BOX
  [ -z "$CHAT_PENDING" ] || [ "$RUN_CHAT" != 1 ] || echo "  Chat                  : experimental validation run. Pending: the approval of $CHAT_PENDING for this build."
  [ -z "$CHAT_NOT_COVERED" ] || [ "$RUN_CHAT" != 1 ] || echo "  Chat                  : experimental validation run. This launch is not covered by an approval (first difference: $CHAT_NOT_COVERED)."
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
[ -z "$SWAP_NOT_TAKEN" ] || echo "Swap rule: $SWAP_NOT_TAKEN."
if [ "$SWAP_RULE" != strict ]; then
  cat <<'BOX'
======= SUPERVISED TRIAL: the guard's swap rule (opt-in, this launch only) =======
  Rule      : one page swapped IN, once in this whole run, is a recorded
              WARNING and monitoring goes on; only with nothing swapped out,
              readings on time, and memory healthy in every reading so far.
  Unchanged : everything else stops the run as before: a second page, two at
              once, anything swapped out, memory pressure, the MemFree and
              MemAvailable floors, a late or missing reading. The start
              limits and the explicit START are unchanged.
  Supervised: a page is let pass ONLY while this terminal is connected AND
              the dashboard's System health is open in a visible browser
              tab (the page tells the guard so with every update). With
              output redirected, another terminal, a lost SSH session, or
              the dashboard closed or hidden, no page is let pass: the run
              is then stopped as under the strict rule.
  Warning   : written here at once and PROVISIONAL: the run goes on only
              if a visible dashboard tab acknowledges it within 6 s; the
              next line here says which.
  Status    : a CANDIDATE, not validated and never the default. Stay with
              the device. A warning shows on the dashboard (System health)
              and in the closing lines; nothing is restarted for you.
===================================================================================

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
[ "$ZONES" != 0 ] || [ -n "$ZONES_SAVED" ] || echo "Zones: none configured. People are detected and tracked; no zone alert can occur until you add a zone to $CONFIG, or draw one on the dashboard (Edit zones, above the live picture; it takes effect at the next launch)."
zones_note "Zones: "
[ -z "$ZONES_SAVED" ] || echo "Zones: the $ZONES configured are read from the dashboard's saved file, $ZONES_SAVED."

make_obs() {
  [ -z "$OBS" ] || return 0
  OBS="$OBS_ROOT/obs-$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p -m 700 "$OBS_ROOT" && chmod 700 "$OBS_ROOT" && mkdir -m 700 "$OBS" "$OBS/db" || stop_now "could not make $OBS"
  echo "observation folder: $OBS"
}

# ---- Ready, or not yet: read only. Nothing is closed, stopped, dropped or chosen for the operator (beta.2 O2) ----
# The launch as chosen now: the selection, or the lighter profile the operator typed LIGHTER for (LIGHTER_CHOSEN).
LIGHTER_CHOSEN=""; DESKTOP=""; HEADLESS_SHORT=""; READINGS=""
fits_now() {  # sets SHORT (empty when the launch as chosen fits on a fresh reading), READINGS and HEADLESS_SHORT
  if [ -n "$LIGHTER_CHOSEN" ]; then
    HEADLESS_SHORT=""; desktop_gate; HEADLESS_SHORT=""
    snap  # one reading for the lighter profile's judgement and the guard's start conditions below
    lighter_gate
    if [ "$LIGHTER_ID" != "$LIGHTER_CHOSEN" ]; then
      SHORT="the lighter profile $LIGHTER_CHOSEN no longer fits: $(grep -m 1 "^$LIGHTER_CHOSEN " <<<"$LIGHTER_WHY_NOT" | sed 's/^[^:]*: //')"
      [ "$SHORT" != "the lighter profile $LIGHTER_CHOSEN no longer fits: " ] || SHORT="the lighter profile $LIGHTER_CHOSEN is no longer offered"
      READINGS=""; return 0
    fi
    gate 0 same  # the same guard on every path, on the same reading, and the figures for the READY line and the record
    return 0
  fi
  gate "$RUN_CHAT"
  HEADLESS_SHORT=""
  if [ "$RUN_CHAT" = 1 ]; then
    desktop_gate
    [ -z "$HEADLESS_SHORT" ] || SHORT="$HEADLESS_SHORT${SHORT:+; $SHORT}"
  fi
}
wait_for_memory() {  # 0 when a fresh reading fits; 1 when cancelled, lost or out of time
  local deadline=$((SECONDS + WAIT_MAX_S)) answer code
  echo "Waiting for memory, at most $WAIT_MAX_S s, with a fresh reading every $WAIT_STEP_S s. Nothing is closed or changed. Press Enter to stop waiting."
  while [ "$SECONDS" -lt "$deadline" ]; do
    read -r -t "$WAIT_STEP_S" answer; code=$?
    if [ "$code" = 0 ]; then echo "The wait was cancelled."; return 1; fi
    if [ "$code" -le 128 ]; then echo "The terminal was lost while waiting."; return 1; fi  # end of input, not a timeout
    fits_now
    if [ -z "$SHORT" ]; then return 0; fi
    echo "  still short: $SHORT"
    # an active desktop is not a passing shortage: the wait ends at once and says the one step for it
    if [ -n "$HEADLESS_SHORT" ]; then echo "A wait cannot end this: $HEADLESS_SHORT."; return 1; fi
  done
  echo "Memory did not recover within $WAIT_MAX_S s."
  return 1
}
fits_now
if [ -n "$SHORT" ]; then
  echo
  echo "NOT READY: $SHORT"
  print_readings
  NEED="$SHORT"
  echo "Nothing was started, closed or changed."
  [ "$RUN_CHAT" != 1 ] || what_holds_the_memory  # beta.2 fix16: read only
  ACTIONS=""
  if [ -n "$HEADLESS_SHORT" ]; then
    # a blocker of its own: not a shortage that passes, so no wait is offered for it
    echo "The one step for the desktop: from a plain SSH shell (not inside the desktop), bash $PKG/prepare-headless.sh."
    echo "It is a separate step, never part of a launch: it shows which graphical sessions would end, and stops the desktop"
    echo "and drops the page cache only on your typed word for each. Then run start.sh again."
  else
    echo "What you can do yourself, in another shell: close programs you do not need. A passing shortage can be waited for."
    ACTIONS="WAIT"
    [ "$RELEASE_OFFER" != 1 ] || ACTIONS="RELEASE WAIT"  # beta.2 fix16: only where it can help, and only as a typed word
  fi
  LIGHTER_ID=""; LIGHTER_WHY_NOT=""
  if [ "$HAS_CHAT" = 1 ] && [ "$QUALIFY" = 1 ]; then
    echo "No lighter profile is offered: the chat qualification run is the selection with visual chat, or nothing."
  elif [ "$UNTIL_STOPPED$RUN_FACE" = 11 ]; then
    echo "The open-ended combined session needs both models. No lighter profile is offered."
  elif [ "$HAS_CHAT" = 1 ]; then
    lighter_gate
    if [ -n "$LIGHTER_ID" ]; then
      echo "A validated lighter profile fits now: $LIGHTER_ID, which starts $LIGHTER_STARTED and leaves out $LIGHTER_LEFT_OUT."
      echo "Not available in it: $LIGHTER_UNAVAILABLE. Validated: $LIGHTER_VALIDATED. Nothing is chosen for you; your configuration is not changed."
      ACTIONS="LIGHTER${ACTIONS:+ $ACTIONS}"
    else
      echo "No lighter profile is offered:"
      sed 's/^/  /' <<<"${LIGHTER_WHY_NOT:-no lighter profile is recorded for this selection}"
    fi
  fi
  RELEASE_WORDS="RELEASE to give back the page cache of the two verified model files ($MODEL_CACHE_BYTES B measured; nothing else is touched)"
  case "$ACTIONS" in
    "LIGHTER RELEASE WAIT") read -rp "type LIGHTER to launch $LIGHTER_ID this once, $RELEASE_WORDS, WAIT to wait for memory (at most $WAIT_MAX_S s), or press Enter to stop: " A || A="" ;;
    "RELEASE WAIT") read -rp "type $RELEASE_WORDS, WAIT to wait for memory (at most $WAIT_MAX_S s), or press Enter to stop: " A || A="" ;;
    "LIGHTER WAIT") read -rp "type LIGHTER to launch $LIGHTER_ID this once, WAIT to wait for memory (at most $WAIT_MAX_S s), or press Enter to stop: " A || A="" ;;
    LIGHTER) read -rp "type LIGHTER to launch $LIGHTER_ID this once, or press Enter to stop: " A || A="" ;;
    WAIT) read -rp "type WAIT to wait for memory (at most $WAIT_MAX_S s; a fresh reading every $WAIT_STEP_S s), or press Enter to stop: " A || A="" ;;
    *) stop_now "not ready: $NEED. Nothing was started" ;;
  esac
  # (beta.2 fix19) what was typed is compared whole, and taken only when that word was offered: before, a typed
  # line that itself held " LIGHTER:LIGHTER" entered the lighter branch where none was offered (a qualification
  # run among them), and the launch then went on without chat.
  offered() { case " $ACTIONS " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
  TYPED=none
  for WORD in LIGHTER RELEASE WAIT; do
    if [ "$A" = "$WORD" ] && offered "$WORD"; then TYPED="$WORD"; fi
  done
  [ "$TYPED" != LIGHTER ] || [ -n "$LIGHTER_ID" ] || TYPED=none
  case "$TYPED" in
    LIGHTER)
      # read again for the launch chosen: the reading that offered it was taken before the prompt waited
      LIGHTER_CHOSEN="$LIGHTER_ID"; fits_now
      [ -z "$SHORT" ] || stop_now "not ready for $LIGHTER_CHOSEN either: $SHORT. Nothing was started"
      RUN_CHAT=0; set_launch
      echo "This launch: $LIGHTER_CHOSEN, without $LIGHTER_LEFT_OUT (your configuration is unchanged; the next launch asks again)." ;;
    RELEASE)
      # beta.2 fix16: the two verified model files' cached pages, and nothing else; then a fresh reading decides
      release_model_cache
      fits_now
      echo "Read again after the release: MemFree is ${FREE:-unread} B (it was $RELEASE_FREE_BEFORE B)."
      if [ -n "$SHORT" ]; then
        echo "Still NOT READY: $SHORT"
        print_readings
        NEED="$SHORT"
        [ -z "$HEADLESS_SHORT" ] || stop_now "not ready: $NEED. Nothing was started"
        read -rp "type WAIT to wait for memory (at most $WAIT_MAX_S s; a fresh reading every $WAIT_STEP_S s), or press Enter to stop: " A || A=""
        [ "$A" = WAIT ] || stop_now "not ready: $NEED. Nothing was started"
        wait_for_memory || stop_now "not ready: $NEED. Nothing was started"
      fi ;;
    WAIT) wait_for_memory || stop_now "not ready: $NEED. Nothing was started" ;;
    *) stop_now "not ready: $NEED. Nothing was started" ;;
  esac
fi
READY_WHAT=""; READY_VALUE=""
echo "READY: memory is sufficient for this launch on a fresh reading (MemFree $FREE B, MemAvailable $AVAIL B). It is read again immediately before the camera is opened."
say_provisional

while :; do
  read -rsp "camera $STREAM_NAME-stream URL (hidden, never saved): " SENTINEL_RTSP_URL; echo
  [ "$SENTINEL_RTSP_URL" = RECHECK ] || break
  # the recheck: a fresh reading before any address is typed; one that no longer fits ends the launch here
  SENTINEL_RTSP_URL=""
  fits_now
  if [ -n "$SHORT" ]; then
    echo
    echo "NOT READY on the recheck: $SHORT"
    print_readings
    stop_now "not ready on the recheck. Nothing was started, closed or changed, and no camera address was typed"
  fi
  echo "READY: memory is sufficient for this launch on a fresh reading (MemFree $FREE B, MemAvailable $AVAIL B). It is read again immediately before the camera is opened."
  say_provisional
done
export SENTINEL_RTSP_URL
if [ "$RUN_FACE" = 1 ]; then
  read -rsp 'gallery passphrase (hidden, never saved): ' SENTINEL_IDENTITY_PASSPHRASE; echo; export SENTINEL_IDENTITY_PASSPHRASE
  [ -n "$SENTINEL_IDENTITY_PASSPHRASE" ] || stop_now "the passphrase is empty"
fi
case "$SENTINEL_RTSP_URL" in rtsp://*|rtsps://*) ;; *) stop_now "that is not an rtsp:// URL (it is not shown or saved)" ;; esac

fingerprint() { (cd "$IDENT" && sha256sum gallery.sealed audit.jsonl && stat -c '%a %s %Y %n' . gallery.sealed audit.jsonl inbox); }
PREPARED_UTC="$(date -u +%FT%TZ)"

echo
echo "===================== THE NEXT STEP OPENS THE CAMERA ====================="
if [ "$RUN_FACE$RUN_CHAT" = 11 ] && [ "$CHAT_MODE" = supported ] && [ -n "$CHAT_EXTENSION" ]; then
  echo "main-stream head-window recognition, experimental; your own enrollment; identity retention on a continuous track,"
  echo "experimental (PROPOSED values); live view on; capped LFM3 scene analysis; Visual chat · Supported by extension for"
  echo "this model and device (setup $CHAT_SETUP_LETTER: the owner's extension $CHAT_EXTENSION"
  echo "of qualification $CHAT_QUALIFICATION, which measured an earlier build; THIS BUILD WAS NOT"
  echo "RETESTED LIVE) with recorded-fact answers, follow-ups, refresh, zoom and scan; its answers are advisory. The approval"
  echo "is of chat alone: face recognition and identity retention stay experimental, and this run's cases stay in"
  echo "validation history. Feature controls; no snapshots; no notifications."
elif [ "$RUN_FACE$RUN_CHAT" = 11 ] && [ "$CHAT_MODE" = supported ]; then
  echo "main-stream head-window recognition, experimental; your own enrollment; identity retention on a continuous track,"
  echo "experimental (PROPOSED values); live view on; capped LFM3 scene analysis; Visual chat · Supported for this build,"
  echo "model and device (setup $CHAT_SETUP_LETTER, qualification $CHAT_QUALIFICATION) with recorded-fact answers, follow-ups, refresh,"
  echo "zoom and scan; its answers are advisory. The approval is of chat alone: face recognition and identity retention"
  echo "stay experimental, and this run's cases stay in validation history. Feature controls; no snapshots; no notifications."
elif [ "$RUN_FACE$RUN_CHAT" = 11 ]; then
  echo "main-stream head-window recognition, experimental; your own enrollment; identity retention on a continuous track,"
  echo "experimental (PROPOSED values); live view on; capped LFM3 scene analysis; chat, experimental (a validation run;"
  echo "not admitted) with recorded-fact answers, follow-ups, refresh, zoom and scan; feature controls; no snapshots;"
  echo "no notifications."
  [ "$QUALIFY" != 1 ] || echo "THE CHAT QUALIFICATION RUN of setup $CHAT_SETUP_LETTER, as you asked: $((QUALIFY_S / 60)) minutes from readiness; it qualifies nothing by itself."
else
  echo "core monitoring: person detection and tracking, your zones ($ZONES configured, $ZONES_ON enabled), incidents on this device, live"
  echo "view on, feature controls; no snapshots; no notifications."
  [ "$RUN_FACE" != 1 ] || echo "main-stream head-window recognition, experimental; your own enrollment; identity retention, experimental (PROPOSED values)."
  if [ "$RUN_CHAT" = 1 ] && [ "$CHAT_MODE" = supported ] && [ -n "$CHAT_EXTENSION" ]; then
    echo "capped LFM3 scene analysis; Visual chat · Supported by extension for this model and device (setup $CHAT_SETUP_LETTER:"
    echo "the owner's extension $CHAT_EXTENSION of qualification $CHAT_QUALIFICATION,"
    echo "which measured an earlier build; THIS BUILD WAS NOT RETESTED LIVE); its answers are advisory. A monitoring run:"
    echo "its cases are listed by the next core monitoring launch."
  elif [ "$RUN_CHAT" = 1 ] && [ "$CHAT_MODE" = supported ]; then
    echo "capped LFM3 scene analysis; Visual chat · Supported for this build, model and device (setup $CHAT_SETUP_LETTER,"
    echo "qualification $CHAT_QUALIFICATION); its answers are advisory. A monitoring run: its cases are listed by the next"
    echo "core monitoring launch."
  elif [ "$RUN_CHAT" = 1 ]; then
    echo "capped LFM3 scene analysis; chat, experimental (a validation run; not admitted)."
    [ "$QUALIFY" != 1 ] || echo "THE CHAT QUALIFICATION RUN of setup $CHAT_SETUP_LETTER, as you asked: $((QUALIFY_S / 60)) minutes from readiness; it qualifies nothing by itself."
  fi
  [ "$RUN_FACE" = 1 ] || echo "No face recognition: nobody is enrolled, compared or named, and no gallery is opened."
fi
[ -z "$LIGHTER_CHOSEN" ] || echo "LIGHTER LAUNCH, as you chose: $LIGHTER_CHOSEN; $LIGHTER_LEFT_OUT is left out this once."
[ -z "$DEVICE_RECORD" ] || echo "DEVICE-ARTIFACTS ROUTE: this device's own files, as recorded; this device's resources are NOT validated (pending)."
read -rp 'type START to open the camera now, or press Enter to stop without opening it: ' A || A=""
[ "$A" = START ] || stop_now "you did not type START"
START_UTC="$(date -u +%FT%TZ)"

# the memory again, on a fresh reading, immediately before the launch: a reading that no longer fits (a spike since
# Ready) opens no camera, and leaves no record folder behind. Only this run's own records are written after it.
fits_now
if [ -n "$SHORT" ]; then
  say_final_refusal
  stop_now "$SHORT"
fi
FINAL_IN_USE="${IN_USE:-}"; FINAL_FREE="${FREE:-}"  # this launcher's last reading; the guard takes its own after it is started
make_obs
if [ "$RUN_FACE" = 1 ]; then fingerprint > "$OBS/identity-before.txt" || stop_now "the enrollment could not be read"; fi
# review R7: which history this run's cases belong to (the runtime lists the earlier runs of its own history only):
# a run with face recognition or visual chat is a validation run, kept apart from core monitoring's history
# (beta.2 fix16: but for chat that a qualification record admits, started without the validation flag: such a run
# is a monitoring run, and its cases are listed by the next core monitoring launch, as the runtime itself reads them)
# (beta.2 fix19: only WITHOUT face recognition, setup A. A run with face recognition is a validation run whatever
# admits its chat: setup B's cases never enter core monitoring's history)
if [ "$RUN_FACE$RUN_CHAT" = 00 ] || { [ "$RUN_FACE" = 0 ] && [ "$CHAT_MODE" = supported ]; }; then HISTORY=monitoring; else HISTORY=validation; fi
{ echo "kind=live_observation_validates_nothing"; echo "history=$HISTORY"; echo "prepared_utc=$PREPARED_UTC"; echo "camera_start_typed_utc=$START_UTC"; echo "package=$(head -n 1 "$PKG/VERSION")"
  echo "memfree_before_launch_bytes=$FREE"; echo "in_use_before_launch_bytes=$IN_USE"; echo "memavailable_before_launch_bytes=$AVAIL"
  echo "display_manager_stopped_by_launcher=0"
  echo "zones_configured=$ZONES"; echo "zones_enabled=$ZONES_ON"; echo "zones_source=$([ -n "$ZONES_SAVED" ] && echo saved_file || echo configuration)"; } > "$OBS/launch.txt"
# (beta.2 fix19: and for the full selection when its chat is admitted or it is the qualification run: a reading
# of such a run needs what was launched and what the guard required, as the launch itself recorded them)
if [ "$RUN_FACE$RUN_CHAT" != 11 ] || [ "$RUN_CHAT" != "$HAS_CHAT" ] || [ "$CHAT_MODE" = supported ] || [ "$QUALIFY" = 1 ]; then  # said only when it is not the full selection, as configured
  { echo "features_configured=$FEATURES"; echo "features_launched=core$([ "$RUN_FACE" != 1 ] || echo ,face)$([ "$RUN_CHAT" != 1 ] || echo ,chat)"
    echo "guard_readiness_required=${READY[1]}"
    # beta.2 fix16: with chat admitted, the evidence is the build's own record, named; in every other launch, pending
    if [ "$CHAT_MODE" = supported ] && [ -n "$CHAT_EXTENSION" ]; then echo "on_device_admission_evidence=chat_qualification_record_extended"
    elif [ "$CHAT_MODE" = supported ]; then echo "on_device_admission_evidence=chat_qualification_record"
    else echo "on_device_admission_evidence=pending"; fi; } >> "$OBS/launch.txt"
fi
# beta.2 fix16: how chat ran in this launch, said only where it is not the plain validation run this launcher has
# always started (whose record is unchanged): by which record it was admitted, or that it was the qualification run
if [ "$RUN_CHAT" = 1 ] && { [ "$CHAT_MODE" = supported ] || [ "$QUALIFY" = 1 ]; }; then
  { echo "chat_mode=$CHAT_MODE"
    echo "chat_setup=$CHAT_SETUP"  # beta.2 fix19: which of the two setups this launch is (never the other's record)
    # and the commit this package was built from, as its own VERSION says it: a reading of the run names it
    echo "package_commit=$(sed -n 's/^package_commit=\([0-9a-f]\{40\}\)$/\1/p' "$PKG/VERSION" 2>/dev/null | head -n 1)"
    [ "$CHAT_MODE" != supported ] || echo "chat_qualification=$CHAT_QUALIFICATION"
    # (25 December 2026) and the owner's extension the admission rests on, when it does: no run of a measured build
    [ "$CHAT_MODE" != supported ] || [ -z "$CHAT_EXTENSION" ] || echo "chat_extension=$CHAT_EXTENSION"
    [ "$QUALIFY" != 1 ] || { echo "chat_qualification_run=requested"; echo "chat_qualification_run_s=$QUALIFY_S"; }; } >> "$OBS/launch.txt"
fi
[ -z "$LIGHTER_CHOSEN" ] || { echo "lighter_profile=$LIGHTER_CHOSEN"; echo "lighter_profile_validated=$LIGHTER_VALIDATED"; } >> "$OBS/launch.txt"
[ -z "$MODEL_RELEASE" ] || echo "model_cache_release=$MODEL_RELEASE" >> "$OBS/launch.txt"  # beta.2 fix16: only when RELEASE was typed
[ "$ZONE_OVERLAY" != 1 ] || echo "diagnostic=zone_overlay" >> "$OBS/launch.txt"
echo "guard_swap_rule=$SWAP_RULE" >> "$OBS/launch.txt"
TIME_ARGS=(--duration-s "$DURATION_S")
if [ "$UNTIL_STOPPED" = 1 ]; then
  TIME_ARGS=(--until-stopped)
  echo "duration=until_stopped" >> "$OBS/launch.txt"
fi
SWAP_ARGS=(); NOTICE_ARGS=()
if [ "$SWAP_RULE" != strict ]; then  # the guard is told the rule by name, and the runtime where the guard's notice is
  # (beta.2 fix14) and where the operator reads: this launcher's own stderr, by its place in /proc. The guard's
  # output goes to guard-console.log, so a warning written there reached nobody until the closing lines; the guard
  # writes its one warning line here at once, and takes the trial rule only if it can (else the strict rule).
  # (beta.2 fix15) and the terminal that is typed on, so that the guard takes the rule only when the two are one
  SWAP_ARGS=(--swap-policy "$SWAP_RULE" --operator-notice "/proc/$$/fd/2" --operator-input "/proc/$$/fd/0"); NOTICE_ARGS=(--guard-notice "$OBS/guard/swap-notice.json")
fi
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
[ "$SWAP_RULE" = strict ] || echo "Supervised trial swap rule: the memory guard lets a page pass only while this terminal is connected and the dashboard's System health is open in a visible browser tab. If it does, it writes a SWAP WARNING on this terminal at once, PROVISIONAL until that tab acknowledges it; the line after it says which. Keep the dashboard open and in front."
echo "Feature controls key, once the run is ready (it is deleted at the stop); from another SSH shell: cat $OBS/db/control-key"
# --earlier-runs: the dashboard also lists the incidents of this installation's earlier runs (each folder of
# $OBS_ROOT), read only, and every incident's page names the run that recorded it (beta.2 phase 2)
# (beta.2 fix16) the chat qualification run alone has the guard save the runtime's status at four moments, the last
# just before its stop: the reading's counters are the runtime's own at those moments, never an operator's copy
CAPTURE_ARGS=(); [ "$QUALIFY" != 1 ] || CAPTURE_ARGS=("${QUALIFY_CAPTURES[@]}")
bash -c 'printf %s "$$" > "$1"; shift; exec "$@"' observe-guard "$OBS/guard.pid" \
  "${G[@]}" --out "$OBS/guard" "${READY[@]}" "${SWAP_ARGS[@]}" "${CAPTURE_ARGS[@]}" "${TIME_ARGS[@]}" --ready-timeout-s 300 -- \
  "${RT[@]}" run "$CONFIG" --data-dir "$OBS/db" --earlier-runs "$OBS_ROOT" "${FLAGS[@]}" "${RUN_ROUTE[@]}" "${NOTICE_ARGS[@]}" \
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
    r = None
if not isinstance(r, dict):  # (beta.2 fix14) no record, half a record, or not a record: said as that, nothing made up
    print("status=no_result_written camera_opened=unknown clean=no"); sys.exit()
part = lambda name: r.get(name) if isinstance(r.get(name), dict) else {}
child, ready, guard = part("child"), part("readiness"), part("guard")
status = r.get("status") if isinstance(r.get("status"), str) else ""
no_start = ready.get("reason") == "no_starting_line"
during_loading = status == "operator_interrupt" and no_start and child.get("returncode") in (130, -2)
clean = r.get("cleanup_clear") is True and (during_loading or (
    status in ("operator_interrupt", "duration_stop") and child.get("returncode") == 0 and ready.get("met") is True))
opened = "no" if status.startswith("refused:") or no_start else "yes"
policy = r.get("swap_policy") if isinstance(r.get("swap_policy"), dict) else None
swap = "" if policy is None else (f"swap_rule={policy.get('selected')} "
                                  f"swap_warnings={len(policy.get('warnings') or [])} ")
# (beta.2 fix14) memory_stop names the guard's condition only when the guard's own stop ended the run (the stop was
# requested by the guard). A condition the guard first read after another stop had been asked for, or when the
# runtime had ended by itself, stopped nothing: it is named apart, and only when there is one.
stop = part("stop")
label = guard["trigger"].get("stop") if isinstance(guard.get("trigger"), dict) else None
label = label if isinstance(label, str) and label.replace("_", "").isalnum() else None
by_guard = stop.get("requested_by") == "guard_stop"
apart = "" if not label or by_guard else f"guard_condition_not_the_stop={label} "
print(f"status={status} returncode={child.get('returncode')} ready={ready.get('met')} ready_reason={ready.get('reason')} "
      f"run_error={r.get('run_error_label')} memory_stop={label if by_guard else None} "
      f"peak_pressure_bytes={guard.get('peak_pressure_bytes')} {swap}{apart}cleanup_clear={r.get('cleanup_clear')} camera_opened={opened} "
      f"clean={'yes' if clean else 'no'}")
PY
)"
# What the guard recorded of its swap rule, and the reading that stopped a run it stopped (beta.2 fix13): read from
# its own result.json, numbers and fixed words only. Said for every guard stop, under either rule; the trial rule's
# warning and the reason it did not let a change pass are said only for a launch under that rule.
GUARD_SAID="$(python3 -I -B - "$OBS/guard/result.json" <<'PY'
import json, sys
try:
    r = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit()
if not isinstance(r, dict):
    sys.exit()
whole = lambda value: isinstance(value, int) and not isinstance(value, bool)
guard = r.get("guard") if isinstance(r.get("guard"), dict) else {}
policy = r.get("swap_policy") if isinstance(r.get("swap_policy"), dict) else None
baseline = r.get("baseline") if isinstance(r.get("baseline"), dict) else {}
stop = r.get("stop") if isinstance(r.get("stop"), dict) else {}
WHY_NOT = {
    "allowance_already_used": "the one page of this run had already been let pass",
    "more_than_one_page": "more than one page was swapped in at once",
    "count_fell": "the count fell",
    "count_fell_after_the_allowed_page": "the count fell after the page that had been let pass",
    "samples_not_timely": "the readings before and at it were not within the sampling limit of one another",
    "no_sample_before_it_showed_the_baseline": "no reading before it showed the count this run began with",
    "another_stop_condition_in_the_same_sample": "another stop condition held in the same reading",
    "pressure_not_healthy": "memory in use had not stayed within the healthy range in this run",
    "mem_free_not_healthy": "MemFree had not stayed within the healthy range in this run",
    "mem_available_not_healthy": "MemAvailable had not stayed within the healthy range in this run",
    "memory_not_read": "memory had not been read",
    "warning_not_delivered": ("the warning of the page that had been let pass could be written neither to this "
                              "terminal nor to the dashboard's notice, so the allowance was taken back"),
    # beta.2 fix15: why the warning of the page that had been let pass was not delivered (the allowance was taken back)
    "warning_not_written_to_the_terminal": ("the warning of the page that had been let pass could not be written on "
                                            "this terminal, so the allowance was taken back"),
    "warning_notice_not_written": ("the warning of the page that had been let pass could not be put into the "
                                   "dashboard's notice, so the allowance was taken back"),
    "warning_not_written_in_time": ("the warning of the page that had been let pass was not written within 2 s, so "
                                    "the allowance was taken back"),
    "warning_not_acknowledged": ("no visible dashboard tab acknowledged the warning of the page that had been let "
                                 "pass within 6 s, so the allowance was taken back"),
}
# beta.2 fix15: why the guard did not see live supervision when a page was swapped in (no allowance was given), and why
# it did not take the trial rule at the start (the labels of step5_guard.SUPERVISION_WORDS)
UNSEEN = {
    "not_checked_yet": "the guard had not checked yet",
    "supervision_check_stalled": "the guard's own check was late",
    "operator_stream_not_open": "this terminal was not open to the guard",
    "operator_stream_not_a_terminal": "the launcher's standard error was not a terminal",
    "operator_stream_is_not_the_terminal_typed_on": "the launcher's standard error was not the terminal that was typed on",
    "operator_input_not_readable": "the terminal that was typed on could not be read",
    "operator_terminal_hung_up": "this terminal was disconnected",
    "operator_terminal_check_failed": "this terminal could not be checked",
    "dashboard_not_seen": "no visible dashboard tab had acknowledged the guard's notice",
    "dashboard_seen_too_long_ago": "no visible dashboard tab had acknowledged the guard's notice for 6 s",
    "dashboard_acknowledgement_not_of_this_notice": "the dashboard's acknowledgement was not of this run's notice",
    "notice_not_written": "the dashboard's notice could not be written",
    "operator_stream_not_writable": "this terminal could not be written to",
}

def why_not(label):
    label = str(label)
    if label.startswith("supervision_not_live:"):
        return ("nobody was shown to be supervising when the page was swapped in ("
                + UNSEEN.get(label.partition(":")[2], "why is not recorded") + "), so no page was let pass")
    return WHY_NOT.get(label, "for a reason this launcher does not know")
params = r.get("parameters") if isinstance(r.get("parameters"), dict) else {}
limit = "the 30-minute limit" if params.get("duration_s") == 1800 else "the 60-minute limit"
WHO = {"operator_interrupt": "you (Ctrl-C or stop.sh)", "duration_elapsed": limit,
       "ready_timeout": "the guard, because the run did not become ready in time",
       "readiness_refused": "the guard, because the run did not become ready"}
number = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)

def memory(sample):
    if not isinstance(sample, dict) or not all(whole(sample.get(key)) for key in ("MemFree", "MemAvailable", "pressure_bytes")):
        return ""
    return (f" Memory at that reading: MemAvailable {sample['MemAvailable']} B, MemFree {sample['MemFree']} B, "
            f"memory in use {sample['pressure_bytes']} B.")

if policy is not None:
    selected = policy.get("selected")
    if selected == "one_page_in_supervised_core_trial":
        print("guard_swap_rule=SUPERVISED TRIAL (a candidate, not validated): one page swapped in, once in the run, is a "
              "recorded warning; everything else stops the run as under the strict rule.")
    elif policy.get("fallback"):
        fallback = str(policy.get("fallback"))[:60]
        print("guard_swap_rule=strict (the supervised trial was asked for and not taken by the guard: "
              f"{fallback}{': ' + UNSEEN[fallback] if fallback in UNSEEN else ''})")
    for warning in (policy.get("warnings") or [])[:4]:
        counts = warning.get("pswpin") if isinstance(warning, dict) else None
        if not isinstance(counts, dict) or not all(whole(counts.get(key)) for key in ("baseline", "value")):
            continue
        after = warning.get("after_launch_s")
        when = f"{after:g} s after the launch" if isinstance(after, (int, float)) and not isinstance(after, bool) else "during the run"
        # (beta.2 fix14) a page let pass while the run was already being stopped says so, and so does a warning
        # that could not be written to this terminal or to the dashboard's notice when it happened
        late = WHO.get(warning.get("after_stop_request"))
        late = f", while the run was already being stopped by {late}" if late else ""
        reached = warning.get("delivered") if isinstance(warning.get("delivered"), dict) else {}
        missed = [what for key, what in (("operator", "written to this terminal"), ("notice", "put into the dashboard's notice"))
                  if reached.get(key) is not True]
        missed = (" When it happened it could not be " + " or ".join(missed) + ".") if reached and missed else ""
        # beta.2 fix15: what became of the warning, from the guard's own record: acknowledged by a visible dashboard
        # tab (the run went on), withdrawn with why (the run was stopped), or still waiting when the run ended
        verdict = warning.get("verdict")
        if verdict == "acknowledged":
            became = "A visible dashboard tab acknowledged the warning, and under the trial rule the run went on."
        elif isinstance(verdict, str):
            became = ("The warning was NOT delivered and the allowance was withdrawn ("
                      + WHY_NOT.get(verdict, "for a reason this launcher does not know").partition(", so ")[0]
                      + "): the run was stopped as under the strict rule.")
        elif "verdict" in warning:
            became = ("The warning was still waiting for a visible dashboard tab's acknowledgement when the run "
                      "ended.")
        else:  # a record of a build before fix15
            became = "Under the trial rule the run went on."
        print(f"SWAP WARNING (supervised trial rule): one page was swapped in {when}{late} (swap-in count "
              f"{counts['baseline']} to {counts['value']}; nothing swapped out).{memory(warning.get('sample'))} "
              f"The strict rule would have stopped monitoring there. {became} "
              f"The counters are the whole system's: whose page moved is not known.{missed}")
trigger = guard.get("trigger") if isinstance(guard.get("trigger"), dict) else None
if trigger is not None:
    conditions = [item for item in trigger.get("conditions") or [] if isinstance(item, dict)]
    after = stop.get("requested_at_s")
    when = f"{after:g} s after the launch" if isinstance(after, (int, float)) and not isinstance(after, bool) else "during the run"
    said = []
    for item in conditions[:4]:
        field, value, threshold = item.get("field"), item.get("value"), item.get("threshold")
        if item.get("stop") == "swap_counter_change" and field in ("pswpin", "pswpout") and whole(value):
            began = baseline.get(field)
            what = "swapped in" if field == "pswpin" else "swapped out"
            if whole(began):
                said.append(f"the system's count of pages {what} ({field}) was {began} when this run began and read "
                            f"{value}: a change of {value - began:+d}")
            else:
                said.append(f"the system's count of pages {what} ({field}) changed to {value}")
        elif isinstance(item.get("condition"), str) and all(32 <= ord(ch) < 127 for ch in item["condition"]):
            said.append(item["condition"][:80] + (f" (read {value})" if whole(value) or isinstance(value, float) else ""))
    # (beta.2 fix14) Who asked for the stop is the guard's own record (stop.requested_by), and whether its condition
    # came after that request is its own flag (guard.trigger_after_stop_request). "GUARD STOP" is said only for a
    # stop the guard asked for. Before, a condition first read while the run was shutting down after the operator's
    # own Ctrl-C was said as "GUARD STOP: the memory guard stopped monitoring ...", with the time of the Ctrl-C.
    requested_by, read_at = stop.get("requested_by"), guard.get("trigger_after_launch_s")
    what = "; ".join(said) if said else "a condition this launcher cannot word (it is in guard/result.json)"
    read = f"{read_at:g} s after the launch" if number(read_at) else "at a time its record does not give"
    by_guard = requested_by == "guard_stop"
    trial = policy is not None and policy.get("selected") == "one_page_in_supervised_core_trial"
    if by_guard:
        print(f"GUARD STOP: the memory guard stopped monitoring {when}: {what}." + memory(trigger.get("sample")))
        later = stop.get("interrupt_after_request_s")
        if number(later):
            print(f"A stop was also asked for by you (Ctrl-C or stop.sh), {later:g} s after the launch: the guard's "
                  "stop was the first and is what ended this run.")
    elif requested_by in WHO and guard.get("trigger_after_stop_request") is True:
        print(f"GUARD CONDITION DURING SHUTDOWN (not what stopped this run): the stop was asked for by "
              f"{WHO[requested_by]}, {when}; {read}, while the run was shutting down, the memory guard read: {what}."
              + memory(trigger.get("sample")) + " The guard stopped nothing for it: the run was already being stopped.")
    else:
        print("GUARD CONDITION AT THE END (not what stopped this run): no stop had been asked for by the guard"
              + (f" (the stop was asked for by {WHO[requested_by]}, {when})" if requested_by in WHO else
                 ": the runtime ended by itself")
              + f"; {read} the memory guard read: {what}." + memory(trigger.get("sample")))
    if trigger.get("stop") == "swap_counter_change" and not trial:
        print(("That is the guard's strict swap rule, the default: any change of those counters stops the run, whatever "
               "the memory reading." if by_guard else
               "Under the guard's strict swap rule, the default, such a change stops a run that is going on.")
              + " The counters are the whole system's: whose page moved is not known.")
    if trial and policy.get("not_applied"):
        why = why_not(policy["not_applied"]) if (policy["not_applied"] in WHY_NOT or str(policy["not_applied"]).startswith("supervision_not_live:")) else "a condition of the trial rule was not met"
        print(f"The trial rule did not let this change pass: {why}."
              + (" It stopped the run as the strict rule does." if by_guard else ""))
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
    RESIDUE="$(sed -n 's/^RESIDUE=//p' "$OBS/after-guard.txt" 2>/dev/null | head -n 1)"; RESIDUE="${RESIDUE:-unknown}" ;;
esac

if [ "$RUN_FACE" = 1 ]; then
  fingerprint > "$OBS/identity-after.txt" 2>/dev/null
  if cmp -s "$OBS/identity-before.txt" "$OBS/identity-after.txt"; then
    ENROLL=unchanged
  else
    # beta.2 E1: identity.sh may revoke, purge or enrol while a launch runs, and the run follows it. Such a change is
    # said as such (the audit log grew by the identity commands' own lines only, its earlier lines as they were, and
    # no permission in the folder changed, which those commands never do); any other change is still CHANGED, and
    # fails the run's exit
    ENROLL="$(python3 -I -B "$PKG/lib/beta.py" enrollment-change --identity "$IDENT" --before "$OBS/identity-before.txt" --after "$OBS/identity-after.txt" 2>/dev/null | head -n 1)"
    case "$ENROLL" in "changed_by_identity_commands ("*")") ;; *) ENROLL=CHANGED ;; esac
  fi
else
  ENROLL=not_used  # no face recognition in this launch: no enrollment was read, and none is needed
fi
case "$RESULT" in *clean=yes) CODE=0 ;; *) CODE=1 ;; esac
case "$RESULT" in
  status=guard_stop*) ENDED_BY="the guard (a memory or sampling limit; see memory_stop above)" ;;
  status=operator_interrupt*) ENDED_BY="you (Ctrl-C or stop.sh)" ;;
  status=duration_stop*) ENDED_BY="the $((DURATION_S / 60))-minute limit" ;;
  status=readiness_refused*) ENDED_BY="the guard: the run did not become ready (see ready_reason above); it was stopped at once" ;;
  *) ENDED_BY="see status above" ;;
esac
echo
echo "Observation ended: $RESULT"
echo "ended_by=$ENDED_BY"
[ -z "$GUARD_SAID" ] || echo "$GUARD_SAID"
case "$RESULT" in status=refused:*) say_guard_refusal ;; esac
echo "runtime_after_guard=$RESIDUE"
echo "enrollment=$ENROLL"
case "$ENROLL" in changed_by_identity_commands*) echo "  an identity command (identity.sh) changed the enrollment during this run, as QUICKSTART allows; the run followed it" ;; esac
# beta.2 S9: the rule observations the runtime could not record, from its own stop line (guard/run.jsonl): those still
# waiting in memory at the stop apart from those dropped at the queue's bound, and when; counted, never turned into
# visits. Nothing is said when nothing was lost (or when the runtime wrote no stop line: then nothing is known).
NOT_RECORDED="$(python3 -I -B - "$OBS/guard/run.jsonl" <<'PY'
import json, sys
from datetime import datetime, timezone

def clock(stamp):
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return "an unknown time"
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.strftime("%H:%M:%S UTC")

stop = None
try:
    with open(sys.argv[1], errors="replace") as lines:
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("run") == "stopped" and isinstance(item.get("shutdown"), dict):
                stop = item["shutdown"]
except OSError:
    sys.exit()
total = (stop or {}).get("signals_not_recorded")
if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
    sys.exit()
pending, dropped = stop.get("signals_pending_at_stop"), stop.get("signals_dropped")
if isinstance(pending, int) and isinstance(dropped, int):
    print(f"rule_observations_not_recorded={total} ({pending} waiting in memory at the stop, never written; "
          f"{dropped} dropped at the queue's bound; none of them is recorded anywhere)")
else:  # an earlier build's stop line: the total only
    print(f"rule_observations_not_recorded={total} (none of them is recorded anywhere)")
parts = []
for gap in stop.get("signal_loss_gaps") or []:
    if not isinstance(gap, dict):
        continue
    first, last = gap.get("lost_first_observed_utc"), gap.get("lost_last_observed_utc")
    observed = ("" if not first else f", observed at {clock(first)}" if first == last
                else f", observed from {clock(first)} to {clock(last)}")
    what = "incident records could not be written" if not parts else "they could not be written"
    until = clock(gap.get("resumed_utc")) if gap.get("resumed_utc") else "the stop"
    parts.append(f"{gap.get('lost')} while {what} from {clock(gap.get('began_utc'))} to {until}{observed}")
omitted = stop.get("signal_loss_gaps_omitted") or 0
if parts:
    print(f"  {dropped} dropped: " + "; ".join(parts)
          + (f"; and {omitted} earlier interruption(s) not listed" if omitted else ""))
PY
)"
[ -z "$NOT_RECORDED" ] || echo "$NOT_RECORDED"
# beta.2 S9, durable replay: from the runtime's own starting and stop lines, what stayed committed to this run's
# queue file at the stop (not lost: the next launch of this kind records it into this run's records), rows kept and
# never replayed, a run that had no queue, and what this start recorded of earlier runs' queues or left in them.
# Nothing is said when there is nothing of it.
QUEUE_SAID="$(python3 -I -B - "$OBS/guard/run.jsonl" <<'PY'
import json, sys

start = stop = None
try:
    with open(sys.argv[1], errors="replace") as lines:
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            if item.get("run") == "starting" and isinstance(item.get("startup"), dict):
                start = item["startup"]
            if item.get("run") == "stopped" and isinstance(item.get("shutdown"), dict):
                stop = item["shutdown"]
except OSError:
    sys.exit()

def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

queued = count((stop or {}).get("signals_queued_at_stop"))
kept = count((stop or {}).get("signals_kept_not_replayed"))
if queued:
    print(f"rule_observations_queued={queued} (committed to this run's queue file at the stop: not lost; the next "
          "launch of this kind records them into this run's records, in the order they arrived)")
if kept:
    print(f"rule_observations_kept_not_replayed={kept} (in this run's queue file: an ID already recorded with other "
          "content, or a row that could not be read; never replayed)")
queue = (start or {}).get("observation_queue")
if isinstance(queue, dict):
    if queue.get("state") == "unavailable":
        print(f"observation_queue=unavailable ({queue.get('problem')}: the file at its place was left as it is; "
              "waiting observations were held in memory only)")
    earlier = queue.get("earlier_runs")
    if isinstance(earlier, dict):
        recorded = count(earlier.get("replayed"))
        if recorded:
            print(f"earlier_runs_observations_recorded={recorded} (rule observations that earlier runs had left "
                  "waiting, recorded at this start into those runs' own records)")
        left = [run for run in earlier.get("runs") or []
                if isinstance(run, dict) and run.get("state") not in ("recovered", "rows_kept")]
        if left:
            print(f"earlier_runs_queues_left={len(left)} ("
                  + "; ".join(f"{run.get('run')}: {run.get('state')}" for run in left[:8])
                  + "; kept as they are, and the next launch of this kind looks again)")
PY
)"
[ -z "$QUEUE_SAID" ] || echo "$QUEUE_SAID"
[ -z "$DEVICE_RECORD" ] || echo "route=device artifacts (experimental validation run on this device's own files; resource_validation=pending: this run measured and validated nothing)"
# (the run's folder is printed as a shell word: a data directory's path may hold a space)
OBS_GUARD_WORD="$(printf '%q' "$OBS/guard")"
QUALIFY_SAID="CHAT QUALIFICATION RUN: nothing is qualified by this launch. To read it (QUICKSTART.md, section 9), from a clean checkout of the commit this package was built from (its VERSION: package_commit), with the closed incident store beside guard and the load's record kept outside it: PYTHONPATH=src python3 benchmarks/runner/chat_qualify.py read $OBS_GUARD_WORD --setup $CHAT_SETUP --load <trial>/chat-load.jsonl --out <trial>/chat-qualification.json, and once more into a second file: the two readings must be byte for byte the same. A reading says PASS, FAIL or MISSING for each predeclared item of setup $CHAT_SETUP_LETTER; missing evidence never passes; one reading alone yields no record. Only with both readings and the independent audit's own result does 'chat_qualify.py record' print an entry, as PENDING: nothing but the maintainer's own commit approves it."
# Beta.2 fix19: "supported" before START is the decision made before anything loaded. What the run then was is said
# from the run's own records, and only what they show:
#   yes            the guard's record says the run became ready as the approved setup (the runtime confirmed the
#                  approval once the models had loaded), AND the runtime's own stop line says that the approved
#                  setup was in effect at some time of the run (a picture of the measured size read, every part
#                  running). Only then did chat run as supported.
#   not_in_effect  ready as the approved setup, and by the stop line never in effect (a camera that delivers another
#                  picture than the measured one is admitted, loaded, and waits for the whole run).
#   no             the run started and did not become ready as the approved setup (the guard's own reason).
#   not_started    the guard refused the launch: nothing ran.
#   unknown        no guard record, or no stop line: nothing is said either way.
CHAT_IN_EFFECT="$(python3 -I -B - "$OBS/guard/run.jsonl" <<'PY'
import json, sys
said = "unknown"
try:
    with open(sys.argv[1], encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("run") == "stopped":
                summary = record.get("chat_supported")
                seen = summary.get("in_effect_seen") if isinstance(summary, dict) else None
                said = "yes" if seen is True else "no" if seen is False else "unknown"
except OSError:
    pass
print(said)
PY
)" || CHAT_IN_EFFECT=unknown
READY_SAID="$(sed -n 's/.*\(ready=[A-Za-z]* ready_reason=[^ ]*\).*/\1/p' <<<"$RESULT" | head -n 1)"
CHAT_CONFIRMED=unknown
if [ "$CHAT_MODE" = supported ]; then
  case " $RESULT " in
    *" status=refused:"*) CHAT_CONFIRMED=not_started ;;
    *" ready=True "*) case "$CHAT_IN_EFFECT" in yes) CHAT_CONFIRMED=yes ;; no) CHAT_CONFIRMED=not_in_effect ;; esac ;;
    *" ready=False "*) CHAT_CONFIRMED=no ;;
  esac
fi
case "$CHAT_CONFIRMED" in
  no) NOT_CONFIRMED_SAID="chat was STARTED as supported under $CHAT_UNDER (setup $CHAT_SETUP_LETTER), and this run did not become ready as that approved setup (the guard's record: ${READY_SAID:-no readiness recorded}): the runtime confirms an approval only after the models have loaded. Nothing ran as supported." ;;
  not_in_effect) NOT_CONFIRMED_SAID="chat was admitted under $CHAT_UNDER (setup $CHAT_SETUP_LETTER), and by the runtime's own stop line the approved setup was never in effect in this run (the dashboard said which part was not: the camera's picture, the detector, the scene model$([ "$RUN_FACE" != 1 ] || printf '%s' ", face recognition or the enrollment")). Chat waited: nothing was answered as supported." ;;
  not_started) NOT_CONFIRMED_SAID="visual chat did not run: the launch was refused before the runtime started (above)." ;;
  *) NOT_CONFIRMED_SAID="chat was decided as supported under $CHAT_UNDER (setup $CHAT_SETUP_LETTER) before START. This run left no record that says whether it then ran as that approved setup (no guard result, or no stop line of the runtime): nothing is said of it either way." ;;
esac
if [ "$CHAT_MODE" = supported ] && [ "$CHAT_CONFIRMED" = not_started ]; then
  # (beta.2 fix19) refused before the runtime started: nothing ran, so nothing is said of a run's records
  echo "records: $OBS (the launcher's and the guard's own records of a launch that was refused before the runtime started: nothing ran and no incident was recorded; delete the folder when you no longer need it)"
  echo "$NOT_CONFIRMED_SAID"
elif [ "$RUN_FACE" = 1 ]; then
  echo "records: $OBS (per-face numbers from the run are in guard/run.jsonl; a validation run: its incidents are listed only by a later launch with face recognition or visual chat, never in core monitoring's history; no pictures; delete the folder when you no longer need it)"
  if [ "$CHAT_MODE" = supported ] && [ "$CHAT_CONFIRMED" = yes ]; then
    echo "chat ran as supported under $CHAT_UNDER (setup $CHAT_SETUP_LETTER). Face recognition and identity retention were experimental, so this was a validation run and its cases stay out of core monitoring's history."
  elif [ "$CHAT_MODE" = supported ]; then
    echo "$NOT_CONFIRMED_SAID"
  fi
  [ "$QUALIFY" != 1 ] || echo "$QUALIFY_SAID"
elif [ "$HISTORY" = validation ]; then
  echo "records: $OBS (the incidents of this run are in db/sentinel.db; a validation run: they are listed only by a later launch with face recognition or visual chat, never in core monitoring's history; no pictures; delete the folder when you no longer need it)"
  [ "$QUALIFY" != 1 ] || echo "$QUALIFY_SAID"
elif [ "$CHAT_MODE" = supported ] && [ "$CHAT_CONFIRMED" = yes ]; then
  echo "records: $OBS (the incidents of this run are in db/sentinel.db, and the next core monitoring launch's dashboard lists them under Earlier runs: chat ran as supported under $CHAT_UNDER, so this was a monitoring run; no pictures; delete the folder when you no longer need it)"
elif [ "$CHAT_MODE" = supported ]; then
  echo "records: $OBS (whatever this run recorded is in db/sentinel.db, and the next core monitoring launch's dashboard lists it under Earlier runs; no pictures; delete the folder when you no longer need it)"
  echo "$NOT_CONFIRMED_SAID"
else
  echo "records: $OBS (the incidents of this run are in db/sentinel.db, and the next core monitoring launch's dashboard lists them under Earlier runs; no pictures; delete the folder when you no longer need it)"
fi
[ -z "$MODEL_RELEASE" ] || echo "The model files' page cache that was released refills by itself when they are next read: nothing is to be restored."
{ echo "$RESULT"; echo "ended_by=$ENDED_BY"; echo "runtime_after_guard=$RESIDUE"; echo "enrollment=${ENROLL%% *}"; echo "guard_exit=$GX"; } >> "$OBS/launch.txt"
# (beta.2 fix19) chat_mode=supported above was written before the run: what the run then was is said here, from the
# guard's own record and the runtime's own stop line (yes, not_in_effect, no, not_started or unknown: see above)
[ "$CHAT_MODE" != supported ] || echo "chat_supported_confirmed=$CHAT_CONFIRMED" >> "$OBS/launch.txt"
if [ "$SWAP_RULE" != strict ]; then
  # (beta.2 fix14) the count is the guard's own record's (swap_warnings= in the result line above); when that record
  # could not be read, or says nothing of a swap rule, the count is not known. Before, a record that could not be
  # read was written here as guard_swap_warnings=0.
  SWAP_WARNINGS="$(sed -n 's/.* swap_warnings=\([0-9][0-9]*\) .*/\1/p' <<<"$RESULT" | head -n 1)"
  echo "guard_swap_warnings=${SWAP_WARNINGS:-unknown}" >> "$OBS/launch.txt"
  [ -n "$SWAP_WARNINGS" ] || echo "guard_swap_warnings=unknown: this launch asked for the supervised trial swap rule, and the guard's record of the run says nothing readable of it. Whether a page was let pass is NOT KNOWN from it; see $OBS/guard-console.log and $OBS/guard/swap-notice.json."
fi
[ -z "$NOT_RECORDED" ] || { NOT_RECORDED_LINE="${NOT_RECORDED%%$'\n'*}"; echo "${NOT_RECORDED_LINE%% *}" >> "$OBS/launch.txt"; }
[ -z "$QUEUE_SAID" ] || while IFS= read -r QUEUE_LINE; do echo "${QUEUE_LINE%% *}" >> "$OBS/launch.txt"; done <<< "$QUEUE_SAID"
case "$ENROLL" in changed_by_identity_commands*) ENROLL_SAID="${ENROLL#*(}"; echo "enrollment_commands=${ENROLL_SAID%)}" >> "$OBS/launch.txt" ;; esac
[ "$ENROLL" != CHANGED ] || CODE=1
# what the separate headless step recorded: a desktop it stopped (or asked to stop: an interrupted stop or one
# reported as failed counts too) is brought back by the same step, not by this launcher; said only while the desktop
# is not running (after a reboot it is running again, whatever the record says)
if headless_stop_ours "$OBS_ROOT/headless-preparation.txt"; then
  case "$(systemctl is-active display-manager 2>/dev/null | head -n 1)" in
    inactive|failed) echo "The desktop is still stopped by prepare-headless.sh. To bring it back once nothing of this run is left: bash $PKG/prepare-headless.sh --restore" ;;
  esac
fi
[ "$RESIDUE" = none ] || CODE=1
echo "OBS_exit=$CODE"
exit "$CODE"
