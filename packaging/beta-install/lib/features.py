"""Prints, once, which features this observation run actually started with (from the runtime's own starting line in the
guard's run.jsonl). Standard library only; reads no secret; prints fixed labels and counts, never an identity ID.

usage: python3 -I -B features.py OBS_DIR [LAUNCHED]

LAUNCHED names what this launch was asked to start ("core", "core,face", "core,chat" or "core,face,chat"; everything
when it is not given, as before the argument existed). A feature the launch did not ask for is said to be not
selected, never unavailable: core monitoring without the two optional features is a complete launch, not a degraded one.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

WAIT_S = 420.0


def starting_line(run: Path) -> dict | None:
    try:
        lines = run.read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("run") == "starting":
            return record.get("startup") or {}
    return None


def main() -> int:
    obs = Path(sys.argv[1])
    run, result = obs / "guard" / "run.jsonl", obs / "guard" / "result.json"
    deadline = time.monotonic() + WAIT_S
    startup = None
    while time.monotonic() < deadline and startup is None and not result.exists():
        startup = starting_line(run)
        if startup is None:
            time.sleep(1.0)
    if startup is None:
        startup = starting_line(run)
    if startup is None:
        print("features: the runtime reported no starting line (still loading, or it stopped before starting)", flush=True)
        return 0
    say = lambda text: print("  " + text, flush=True)  # noqa: E731
    launched = sys.argv[2].split(",") if len(sys.argv) > 2 else ["core", "face", "chat"]
    with_face, with_chat = "face" in launched, "chat" in launched
    print("\nFeatures this run started with:", flush=True)
    detector = startup.get("detector_problem")
    if not (with_face and with_chat):  # said first when it is the launch's main part
        say("core monitoring (person detection and tracking, your zones, incidents on this device): "
            + (f"UNAVAILABLE ({detector})" if detector else "on"))
    face, problem = startup.get("face"), startup.get("face_problem")
    if not with_face:
        say("face recognition: not selected for this launch (nobody is enrolled, compared or named)")
    elif problem or not isinstance(face, dict):
        say(f"face recognition: UNAVAILABLE ({problem or 'not started'})")
    else:
        say(f"face recognition: on (main stream, {face.get('detection')}; EXPERIMENTAL: a validation run, admission "
            f"pending; identities enrolled: {face.get('identities_enrolled')})")
    server, problem = startup.get("scene_server"), startup.get("scene_problem")
    chat = startup.get("chat")
    # Beta.2 fix16: chat is "supported" only by the runtime's own starting line (chat_admission: the decision made
    # from a qualification record of the build), never by what this launch was asked to start
    decided = startup.get("chat_admission") if isinstance(startup.get("chat_admission"), dict) else {}
    supported = (decided.get("state") == "supported" and isinstance(decided.get("qualification"), str)
                 and isinstance(chat, dict) and chat.get("reason") == "ask about the picture the camera is showing now")
    if not with_chat:
        say("visual chat (scene analysis and chat): not selected for this launch")
    else:
        if problem or not isinstance(server, dict) or server.get("state") != "ready":
            say(f"scene analysis: UNAVAILABLE ({problem or 'the scene server is not ready'})")
        else:
            say(f"scene analysis: on (capped LFM3-VL, layers {server.get('layers')}, vision on GPU: {server.get('vision_on_gpu')})")
        if isinstance(chat, dict) and chat.get("state") == "available" and supported:
            # beta.2 fix16: the runtime's own statement that a chat qualification record of this build covers the run
            say(f"chat: on, supported for this build, model and device by qualification {decided.get('qualification')}"
                " (answers are advisory: one frame, described by the on-device scene model, and can be wrong)")
        elif isinstance(chat, dict) and chat.get("state") == "available":
            say(f"chat: on, EXPERIMENTAL ({chat.get('reason')})")
        else:
            say("chat: UNAVAILABLE (" + str((chat or {}).get("reason") if isinstance(chat, dict) else "not started") + ")")
    say("person detection: " + (f"UNAVAILABLE ({detector})" if detector else "on"))
    say("live view: " + ("on, in the dashboard (it shows its own live, stale or offline state; nothing is saved)"
                         if startup.get("live_preview") else "UNAVAILABLE"))
    if isinstance(startup.get("zone_overlay"), dict):  # only in a launch with --zone-overlay
        say("zone diagnostic: on, this launch only (each live-view picture shows the zones, each person's box, the "
            "foot point the zone rule tested and what it decided, and the last holds; nothing is saved)")
    controls = startup.get("feature_controls")
    say("feature controls: " + ("on (" + ", ".join(k for k, v in controls.items() if v) + "); the key is in db/control-key"
                                if isinstance(controls, dict) else "UNAVAILABLE"))
    retention = startup.get("identity_retention")
    if with_face and isinstance(retention, dict) and startup.get("identity_track_once") is True:
        # beta.2 owner trial: the run's starting line says the time bound is not in force (main-stream face runs)
        say("identity retention: on, EXPERIMENTAL (unvalidated; live retest pending): after a confirmed match the name "
            "follows the continuously measured ByteTrack track with no further face comparison and no time limit. A "
            "lost, crossed or ambiguous track, a new camera stream, turning recognition off or a change to enrollment "
            "clears it, and a fresh match is then required. A track can be wrong: never use a displayed name to grant "
            "access")
    elif with_face:
        say("identity retention: " + (
            f"on, EXPERIMENTAL (PROPOSED values, unvalidated): an established identity is kept on a continuously followed "
            f"track for at most {retention.get('max_since_match_s'):g} s after its last match, and says 'retained'"
            if isinstance(retention, dict) else "OFF (the run did not start with --identity-retention)"))
    if with_chat:
        say(("chat extras: " if supported else "chat extras, EXPERIMENTAL: ")
            + "recorded-fact answers, follow-ups, Analyse again, automatic refresh (off until "
            "started), zoom into a region and scan (held pictures: memory only, never saved)")
    say("incident snapshots: off; external notifications: none configured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
