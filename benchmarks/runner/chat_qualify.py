#!/usr/bin/env python3
"""The predeclared reading of a chat qualification run (beta.2 fix16, fix19).

    chat_qualify.py read RUN_DIR --setup SETUP [--load chat-load.jsonl] [--launch launch.txt]
                                 [--database sentinel.db] [--core CORE_RUN_DIR] [--out REPORT]
    chat_qualify.py record REPORT --second-reading REPORT2 --audit AUDIT_JSON

Beta.2 fix19: a reading is of ONE of the build's two setups, named with ``--setup`` and judged against that setup's
own criteria (``sub_core_chat``, setup A, ``chat-core-v2``: the 640 x 480 substream, core monitoring, scene analysis
and chat, face recognition off; ``main_face_chat``, setup B, ``chat-face-v1``: the main stream with face recognition
too, on the head-window pipeline with track-once identity retention and one enrollment). The run's own starting
line, the launcher's record, the guard's result and every status capture must each say that it was that setup's
qualification run; evidence of the other setup, of an ordinary launch or of two runs mixed is not eligible, and
nothing of it is credited. The earlier criteria ``chat-core-v1`` are not read here: their records are history.

Operator tooling, not part of the runtime and not in the package: run it from a checkout of the build that the
candidate package was made from (``PYTHONPATH=src``), on the device or anywhere the run's folder was copied to. It
reads; it never writes into the run's folder, never touches the registry of records and admits nothing.

RUN_DIR is the guard's folder of ONE launch of ``bash start.sh --chat-qualification`` (``<records>/obs-.../guard``:
``result.json``, ``guard.jsonl``, ``run.jsonl`` and the four ``status-*.json`` the guard saved), with the question
load's record beside it (``alpha_load.py chat``'s ``chat-load.jsonl``; ``--load`` names it elsewhere), the
launcher's own ``launch.txt`` one folder up (``--launch``) and the run's own incident store beside the guard's folder
(``<records>/obs-.../db/sentinel.db``, where the launcher puts the run's ``--data-dir``; ``--database`` names a copy
of it kept elsewhere, and is refused when the run's own is there too and is another file).

Each item prints PASS, FAIL or MISSING; missing evidence never passes; DESCRIPTIVE lines are never judged. The last
line says ``chat-qualification: eligible for the maintainer's review`` or ``not eligible``, and the exit status is 0
only for the first. The items, each with where its limit comes from:

- **Execution.** The guard ended the run at its full duration and the runtime exited 0; nothing was left running;
  the run was the launcher's qualification run of this setup (a validation run under the strict swap rule, timed
  from readiness and never open-ended, with the setup's own readiness: ``core_chat_qualification`` for A,
  ``face_chat_windows_qualification`` for B, and all 25 layers on the GPU); it lasted exactly the launcher's
  qualification length, ``MIN_DURATION_S`` from readiness (owner criteria, 22 December 2026); the guard's strict
  stop was 4,800,000,000 B and its swap rule the strict one, with no other rule even asked for; the scene server
  was ready and fully on the GPU; every status capture shows scene analysis available, the video fresh and chat in
  its validation run.
- **What ran.** The starting line states what the run was (``chat_admission.facts``): the setup's features, stream
  and run options exactly, no notification channel, the reference file identity, an accepted scene resource
  profile and LFM3-VL-2B's model set, the device as it reports itself, and the SHA-256 of the build's own runtime
  files, which must be THIS checkout's (a reading by another build judges with another build's limits and names
  another build). For setup B also the face workload as the runtime set it up (the head-window stage, the identity
  rules and the retention rule as numbers, track-once, no experiment), and what loaded: the face stage with
  exactly one enrollment, the retention marker, the main stream with its working copy.
- **Every part stayed on.** At each of the four captures every part of the setup was requested on and running
  (scene analysis and chat; in setup B face recognition too, available, never turned off, with one enrollment in
  effect, the gallery unchanged and its worker's count of analysed frames growing); no feature was switched at any
  moment of the run (the runtime's own control lines and its count of applied changes); and the decoded picture
  had the setup's size at every capture. A part that was off between two captures and on again at both is found
  by the control lines, never missed.
- **The load's schedule.** One question every six seconds and never faster, of the stock two kinds only, for at
  least 1,500 s from its first accepted question, ended by the tool's own stop.
- **One run.** The guard's own record of the starting line says what the run's output says; the launcher's record
  was made for this folder, a little before the guard launched; every answered question's frame was ingested
  while this run ran. Evidence put together from two runs does not agree with itself.
- **Memory** (D80's reading, alpha_check: the guard's own samples, decimal bytes): every sample from 120 s after
  readiness at most 5,000,000,000, every sample of the run at most 5,400,000,000.
- **Monitoring first** (D80, D81): no scene job missed its deadline and no enrichment was skipped; the largest wait
  of a scene job behind a question at most 2,000 ms with the declared 1,500 ms grace (for periodic scans); no
  incident signal lost and no detector failure; the processed frame rate of every capture at least
  ``MIN_PROCESSED_FPS`` (step 4's window floor).
- **Incident interruption.** A real incident must interrupt a running question during this load. Periodic
  cancellations alone and the separate preemption check do not establish this. An unexercised case is MISSING.
  Since beta.2 fix17 the count is a lower bound that the evidence proves, or nothing. The worker's counts are
  those of the final status capture, so only what had ended by then is set against them:

  - *The four captures* are the launcher's (120 s ``steady``, 600 s ``c10``, 1,200 s ``c20``, 1,790 s ``end``),
    each saved, and each started at its offset from readiness. Three times are kept apart: the offset is
    scheduled from readiness; the guard records the start from the launch (``taken_after_launch_s``); and on the
    clock the load uses it is ``ready_mono_s - ready_after_s + taken_after_launch_s``. The counters in the
    document are older than that by the age it states itself (``runtime.status_age_s``), and the guard may take
    up to its fetch limit to have it. The final snapshot therefore lies in a window, with a margin for every
    stamp's rounding and for the wall clock the stated age rests on.
  - *The load is this run's own and alone.* Its record (``alpha_load.py`` since fix17) says, for each question,
    the status of the request that asked it, when the page's acceptance returned and when its final state was
    received, on the guard's clock. A record without these is MISSING: nothing is inferred from when a question
    was asked, or from how long an answer may take. The questions are one client's, in order, one at a time, none
    twice, on a page that first answered after this run's launch. A question refused when asked (while the
    runtime was starting, or busy) was never accepted; one accepted that later ended busy was. Chat's own count
    of accepted questions at the final capture must be exactly the questions the load had accepted and seen end
    before that window: one more is somebody else's question (which an incident may have ended instead), one
    fewer is not this run's load. A question accepted or still running in the window is refused, not guessed at.
    Questions asked after the window are left out of every count, and the reading says how many.
  - *The bound.* Each of the load's questions that ended, before the window, cancelled for a scene job is one of
    the questions the worker counted. With the declared grace only an incident's job ends a question at once, so
    at most ``side_preempted_after_grace`` of them were ended by a periodic check: at least their number less
    that count were ended for an incident. Only a bound of at least one passes. The counts of every capture must
    be counts, add up (incident plus periodic is the total) and never fall.
  The supervised walk that causes the incident is a separate, physical check and stays required: this reading
  shows that an incident's job ended one of the load's questions, never who or what caused the incident.
- **Stored scene reports** (beta.2 fix17). A job the scene worker took is not a report: the model can fail after
  that, and the answer can fail to reach the case. So the run's incident store is read, closed and as it is:
  every zone case in it (a restricted entry or a dwell: the cases whose own frame the runtime gives to the scene
  worker) must have, under its own ID, one opening observation and exactly one ``scene.report`` that is observed,
  on time and about that opening's own frame, and nothing else of the scene worker's (no failed, timed-out, skipped,
  second or late one). The cases must be this run's (its boot, one run, the cases its last status capture listed)
  and as many as the jobs the lane counted. Totals are never compared in place of that: one case without a report
  and another with two is two failures. A store that is missing is MISSING; one that is a link, is not SQLite of
  this build's schema, fails SQLite's own checks, has a write-ahead log or a rollback journal with anything in it
  (what is there is not in the database file, and reading it would mean writing), or changes while it is read,
  fails. The store is opened read-only and immutable: nothing is created beside it, migrated, repaired or
  checkpointed, and no case's text is printed or kept.
- **Real answers** (D80): at least ``MIN_ANSWERED`` questions answered (owner criteria, 22 December 2026), each naming the frame
  sent and its ages, marked historical exactly when it should be, 1 to 600 characters. No answer's text is read.
- **Chat's pressure gate**: it sampled through the run (at least ``MIN_GATE_SAMPLE_SHARE`` of its seconds)
  and every sample was readable. Whether it closes, cancels and re-admits under pressure is NOT shown by a run that
  never came under pressure: that is shown with scripted readings (tests), and the reading says so.
- **Nothing left the device**: no external notification was attempted in the run.

``--core CORE_RUN_DIR`` (optional): the guard's folder of a core-monitoring launch made the same day, for the
measured difference in the processed frame rate and in the guard's memory figures; DESCRIPTIVE only.

With ``--out REPORT`` (a new file, never overwritten) the reading is written as JSON, with the setup it judged,
the SHA-256 of every evidence file, of this reading's own program files and, under ``numbers.incident_store``, the
SHA-256 and size of the incident store that was read and how many cases and stored reports it held. A report holds
numbers, fixed labels and checksums only: the facts it keeps are a fixed list of the run's own (never a name, a
label, an identity's ID, a directory or an address), and a report in which one is found is not written.

``record REPORT --second-reading REPORT2 --audit AUDIT_JSON`` prints an eligible reading's record in the form
``scene/chat_qualifications.py`` takes, and only when the second reading is byte for byte the first (the reading
is deterministic: two readings of one run's evidence are one text) and the independent audit's own result names
this report, this run and this setup and holds nothing. It is printed as PENDING and without a decision: pasted as
it is, it admits nothing. The maintainer's own commit sets QUALIFIED and writes the decision; that commit changes
the registry file alone among the runtime's files. Nothing here can make a record that admits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha_check  # noqa: E402
import step5_check as s5  # noqa: E402

REPORT_SCHEMA = "sentinel-chat-qualification-report/2"  # beta.2 fix19: with the setup, and what a record of it names
AUDIT_SCHEMA = "sentinel-chat-qualification-audit/2"  # the independent audit's own result (kept outside this checkout)
CAPTURES_REQUIRED = 4  # the launcher's qualification run saves four; the last is named "end"
READER_FILES = ("chat_qualify.py", "alpha_check.py", "step5_check.py")  # this reading's own program, by checksum
# Beta.2 fix19. What the launcher's record must say of a qualification run (start.sh), beside the setup's own values:
LAUNCH_SAID = {"history": "validation", "chat_mode": "validation", "chat_qualification_run": "requested",
               "chat_qualification_run_s": "1800", "guard_swap_rule": "strict"}
# and what it must not say: an open-ended launch, a part left out, a diagnostic, the device-artifacts route
LAUNCH_NEVER = ("duration", "lighter_profile", "diagnostic", "route", "device_artifacts_record_sha256")
LAUNCH_FEATURES = ("core", "face", "chat")  # the launcher's names, in its order (scene analysis comes with chat)
FOLDER = re.compile(r"obs-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z")  # the launcher's records folder of a launch
FOLDER_AFTER_START_S = 180.0  # START was typed, memory was read again, and the folder was made: within this long
LAUNCH_AFTER_FOLDER_S = 300.0  # and the guard launched the runtime within this long of the folder being made
FACE_PARTS = ("state", "validation_run", "identities_enrolled")
# What a report may hold of the run's own statement of itself (chat_admission.facts): these keys and no other.
FACTS_KEPT = ("features", "stream_profile", "profile_id", "model_set", "device_artifacts", "code_identity",
              "platform", "options", "notification_channels", "face", "settings")
SETTING_NAME = re.compile(r"[a-z_]{1,40}\.[a-z_]{1,60}")  # a changed configuration value is named, never shown
PLATFORM_KEPT = ("device_model", "l4t", "kernel")
FACE_KEPT = ("validation_run", "admission_id", "detection", "stage", "thresholds", "retention", "track_once", "extras",
             "display_labels")
# What no report may hold: an identity's ID, an address with credentials or a camera URL, a home or media directory.
PERSONAL = re.compile(r"idn-[0-9a-f]{6,}|[A-Za-z][A-Za-z0-9+.-]*://[^/\s\"@]+@|rtsps?://|/(?:home|media|Users)/[^/\s\"]+")
CAPTURE_MAX_AGE_S = 5.0  # the runtime rebuilds its status twice a second: an older final capture is not the run's end
SAMPLE_MAX_GAP_S = 1.0  # the guard stops a run whose samples are more than 0.5 s apart; its record keeps every one
LOAD_MAX_OVER_S = 30.0  # the tool stops asking at its first slot after the span: within a question's length of it
LOAD_MAX_GAP_S = 30.0  # between two questions: the cadence plus one question that outlasted it (the scene server's
# own limit for a request is 20 s). A longer silence is a load that paused: the model was not asked through it.
CADENCE_SLACK_S = 0.01  # two stamps of the load's record, rounded to a millisecond each
ENROLLMENTS = 1  # setup B: exactly one enrollment (scene.chat_admission.ENROLLMENTS, kept equal by a test)
OPENED_BEFORE_ACCEPTANCE_S = 1.0  # a case's opening frame may be this much older than the question it then ended
VALIDATION_AVAILABLE = {"state": "available", "reason": alpha_check.VALIDATION_REASON}
SCOPE_NOTE = ("the pressure gate's closing, cancelling and re-admission are not exercised by a run that never came "
              "under pressure: they are shown with scripted readings only; answer accuracy is not judged")
# Beta.2 fix17: the run's own incident store, where start.sh puts the run's --data-dir, beside the guard's folder
STORE = ("db", "sentinel.db")
CASE_KINDS = ("zone.restricted_entry", "zone.dwell")  # the cases whose own frame the runtime gives the scene worker
REPORT_KIND, SKIPPED_KIND = "scene.report", "scene.job_skipped"  # scene.lane: all it ever stores for a case's job
ON_TIME = ".observed"  # how scene.lane ends the evidence ID of a report that met its deadline (late: ".observed.late")
SIDECARS = ("-wal", "-journal")  # what SQLite keeps beside a database that is open, or was not closed
SOURCE_KEYS = ("camera_id", "boot_id", "run_id", "stream_epoch", "frame_seq")  # contracts.FrameKey
# Beta.2 fix17, the load's interruption. The launcher's captures (start.sh: QUALIFY_CAPTURES), from readiness:
QUALIFY_CAPTURES = ((120.0, "steady"), (600.0, "c10"), (1200.0, "c20"), (1790.0, "end"))
# The guard starts a capture at its first pass at or after the offset, and stops the run if two passes are more than
# 0.5 s apart (limits.max_sample_gap_s): a start later than this after its offset is not that schedule.
CAPTURE_LATE_S = 1.0
CAPTURE_FETCH_S = 2.0  # step5_guard.STATUS_TIMEOUT_S: how long the guard lets a status fetch take (kept equal by a test)
# Beyond the age a status document states for itself: every stamp's rounding (a millisecond each), the wall clock
# that stated age rests on, and the worker counting a question it ended just after ending it.
CAPTURE_MARGIN_S = 1.0
STAMP_S = 0.002  # two stamps rounded to a millisecond each, compared: equal within this
ACCEPTED = 202  # the page's answer to a question chat accepted (scene.chat.ask); every other status refused it
LOAD_EVENTS_AFTER = ("stopped_asking", "page_gone")  # how alpha_load's record of a load that asked may end


def _admission():
    """The runtime's own limits and record form, from this checkout (PYTHONPATH=src)."""
    from sentinel.scene import chat_admission

    return chat_admission


def _launch(path: Path) -> Any:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return s5.MISSING
    values: dict[str, str] = {}
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key not in values:
            values[key] = value
    return values


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _setup(r: s5.Reading, starting: Any, asked: str | None, ca: Any) -> Any:
    """The setup this reading judges: the one it was asked for (``--setup``), which the run's own starting line
    must state, as a validation run of exactly that setup. Returns the setup, or None when no setup this build
    defines was asked for (every item that needs one then fails)."""
    setup = ca.CHAT_PROFILES.get(asked) if isinstance(asked, str) else None
    decided = s5._get(starting, "chat_admission")
    said = {key: s5._get(decided, key) for key in ("state", "profile", "criteria")}
    r.item("the run states that it was a validation run of exactly the setup this reading was asked for",
           {"asked_for": asked if setup is not None else s5.MISSING, **said,
            "difference": decided.get("difference") if isinstance(decided, dict) else None},
           setup is not None and said == {"state": "validation_run", "profile": setup.key,
                                          "criteria": setup.criteria_id}
           and isinstance(decided, dict) and "difference" not in decided)
    return setup


def _launched(setup: Any) -> str:
    """The setup's features as the launcher writes them (scene analysis comes with chat there)."""
    return ",".join(name for name in LAUNCH_FEATURES if name in setup.features)


def _execution(r: s5.Reading, result: Any, launch: Any, starting: Any, captures: list[tuple[str, Any]],
               ca: Any, setup: Any) -> None:
    s5._supervision(r, result, "duration_stop", 0)
    wanted = setup.qualification_readiness if setup is not None else s5.MISSING
    layers = setup.scene_layers if setup is not None else s5.MISSING
    readiness, parameters = s5._get(result, "readiness"), s5._get(result, "parameters")
    r.item("the guard required this setup's qualification readiness, with every layer on the GPU, and it was met",
           {"readiness": readiness, "require_ready": s5._get(parameters, "require_ready"),
            "scene_layers": s5._get(parameters, "scene_layers"), "setup_requires": [wanted, layers]},
           isinstance(readiness, dict) and readiness.get("required") == wanted and readiness.get("met") is True
           and s5._get(parameters, "require_ready") == wanted and s5._get(parameters, "scene_layers") == layers)
    expected = ({**LAUNCH_SAID, "chat_setup": setup.key, "features_configured": _launched(setup),
                 "features_launched": _launched(setup), "guard_readiness_required": wanted}
                if setup is not None else LAUNCH_SAID)
    said = {key: launch.get(key, s5.MISSING) for key in expected} if isinstance(launch, dict) else s5.MISSING
    never = sorted(key for key in LAUNCH_NEVER if key in launch) if isinstance(launch, dict) else []
    r.item("the launcher's own record: this setup's chat qualification run, a timed validation run under the strict "
           "swap rule, with nothing left out and nothing beside it",
           said if not never else {"said": said, "also": never},
           setup is not None and isinstance(said, dict) and said == expected and not never)
    duration = s5._get(result, "parameters", "duration_s")
    # exactly the launcher's qualification length (the owner's criteria: at least that long): a longer run would
    # leave everything after the 1,790 s capture, which is read as the run's end, unjudged
    r.item(f"the run lasted at least {ca.MIN_DURATION_S:g} s from readiness (owner criteria), and exactly the "
           "launcher's qualification length, so that the last capture is the run's end", duration,
           isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration == ca.MIN_DURATION_S)
    timed = {"from_launch": s5._get(parameters, "from_launch"), "status_at": s5._get(parameters, "status_at"),
             "cues": s5._get(parameters, "cues")}
    r.item("the guard counted from readiness, with the four status captures and no cue",
           timed, timed == {"from_launch": False, "cues": [],
                            "status_at": [{"at_s": at, "name": name} for at, name in QUALIFY_CAPTURES]})
    limits = s5._get(result, "limits")
    rule = {"pressure_stop_bytes": s5._get(limits, "pressure_stop_bytes"),
            "swap_counters": s5._get(limits, "swap_counters"),
            # a run that was asked for another rule than the strict one says so here, whichever rule it then used
            "another_swap_rule_asked_for": isinstance(result, dict) and "swap_policy" in result}
    r.item(f"the guard's strict stop at {ca.GUARD_PRESSURE_STOP_BYTES:,} B and its strict swap rule, with no other "
           "rule asked for", rule,
           rule == {"pressure_stop_bytes": ca.GUARD_PRESSURE_STOP_BYTES, "swap_counters": "unchanged",
                    "another_swap_rule_asked_for": False})
    server = s5._get(starting, "scene_server")
    r.item(f"scene server ready, {layers if setup is not None else 'every'} layers, vision encoder on GPU; scene "
           "admitted", {"scene_server": server, "scene_problem": s5._get(starting, "scene_problem")},
           isinstance(server, dict) and server.get("state") == "ready" and server.get("problem") is None
           and server.get("layers") == layers and server.get("vision_on_gpu") is True
           and s5._get(starting, "scene_problem") is None)
    r.item("chat offered as a validation run (not admitted); the detector loaded",
           {"chat": s5._get(starting, "chat"), "detector_problem": s5._get(starting, "detector_problem")},
           s5._get(starting, "chat") == VALIDATION_AVAILABLE and s5._get(starting, "detector_problem") is None)
    names = [name for name, _ in captures]
    seen = [{"capture": name, "scene": s5._get(c, "components", "scene", "state"), "video": s5._get(c, "live", "video"),
             "chat_validation_run": s5._get(c, "components", "chat", "validation_run"),
             "chat": s5._get(c, "components", "chat", "state")} for name, c in captures]
    r.item(f"at least {CAPTURES_REQUIRED} status captures, the last named end; at each: scene analysis available, the "
           "video fresh, chat available in its validation run", seen if seen else s5.MISSING,
           len(seen) >= CAPTURES_REQUIRED and names[-1] == "end" and not s5._has_missing(seen) and all(
               s["scene"] == "available" and s["video"] == "fresh" and s["chat_validation_run"] is True
               and s["chat"] == "available" for s in seen))
    s5._listeners(r, result, {18081, 18090})
    s5._clean_stop(r, result)


def _what_ran(r: s5.Reading, starting: Any, ca: Any, setup: Any) -> dict[str, Any]:
    """The run's own statement of what it was; returns the facts a report keeps (empty when they cannot be read)."""
    decided = s5._get(starting, "chat_admission")
    facts = s5._get(decided, "facts")
    if not isinstance(facts, dict):
        r.item("the starting line states what the run was", s5.MISSING, False)
        return {}
    wanted = ({"features": list(setup.features), "stream_profile": setup.stream_profile, "device_artifacts": False,
               "options": list(setup.options), "notification_channels": 0,
               "face": None if setup.face is None else setup.face.record(),
               "settings": []} if setup is not None else {})
    named = ("features", "stream_profile", "device_artifacts", "options", "notification_channels", "face", "settings")
    selection = {key: facts.get(key, s5.MISSING) for key in named}
    # judged on the line as it stands (anything more than the setup's own is another run); shown, and kept, by the
    # fixed list of keys alone: a line that carried a name, a label or a directory does not put it into a report
    shown = kept_facts(facts)
    beyond = sum(key not in FACTS_KEPT for key in facts) + (
        sum(key not in FACE_KEPT for key in facts["face"]) if isinstance(facts.get("face"), dict) else 0)
    r.item("the run is the setup exactly: its features, its stream, its run options, no notification channel, the "
           "reference files, no changed configuration value that the setup was measured with, and its face workload "
           "(none in setup A; in setup B the head-window stage, the identity rules and the retention rule as "
           "measured, track-once, no experiment)",
           {**{key: shown.get(key, s5.MISSING) for key in named}, "keys_beyond_the_setups": beyond},
           setup is not None and selection == wanted and beyond == 0)
    from sentinel.adapters import RESOURCE_PROFILES, accepted_profile_problem

    profile_id, model_set = facts.get("profile_id"), facts.get("model_set")
    accepted = isinstance(profile_id, str) and accepted_profile_problem(profile_id, RESOURCE_PROFILES) is None
    known = isinstance(profile_id, str) and profile_id in RESOURCE_PROFILES  # a name of the registry's, or not shown
    r.item("an accepted scene resource profile, and the setup's scene model set (LFM3-VL-2B), whose llama.cpp commit "
           "this reading knows",
           {"profile_id": (profile_id if known else "not a profile of this build") if profile_id is not None
            else s5.MISSING, "accepted": accepted,
            "model_set": (model_set if setup is not None and model_set == setup.model_set else "not the setup's")
            if model_set is not None else s5.MISSING},
           accepted and setup is not None and model_set == setup.model_set)
    platform = facts.get("platform")
    r.item("the device as it reports itself: its model, its L4T release and its kernel",
           {key: platform.get(key) for key in PLATFORM_KEPT} if isinstance(platform, dict) else s5.MISSING,
           isinstance(platform, dict) and set(platform) == set(PLATFORM_KEPT)
           and all(isinstance(platform.get(key), str) and platform.get(key) for key in PLATFORM_KEPT))
    identity = facts.get("code_identity")
    try:
        mine = ca.code_identity()
    except OSError:
        mine = None
    r.item("the build that ran is this checkout: the SHA-256 of the runtime's own files is the same",
           {"run": identity if identity is not None else s5.MISSING, "this_checkout": mine if mine else s5.MISSING},
           isinstance(identity, str) and bool(ca.HEX64.fullmatch(identity)) and identity == mine)
    return kept_facts(facts)


def kept_facts(facts: Any) -> dict[str, Any]:
    """Of a starting line's statement of the run, what a report keeps: a fixed list of keys, and under them
    numbers, fixed labels, checksums and the device's own names. Anything else a line holds is not copied."""
    if not isinstance(facts, dict):
        return {}
    out = {key: facts[key] for key in FACTS_KEPT if key in facts and key not in ("platform", "face", "settings")}
    if "settings" in facts:  # names of configuration keys only: anything else in that list is not copied
        listed = facts["settings"] if isinstance(facts["settings"], list) else [None]
        out["settings"] = [name if isinstance(name, str) and SETTING_NAME.fullmatch(name) else "not a setting's name"
                           for name in listed]
    if isinstance(facts.get("platform"), dict):
        out["platform"] = {key: facts["platform"].get(key) for key in PLATFORM_KEPT}
    if "face" in facts:
        face = facts["face"]
        out["face"] = {key: face[key] for key in FACE_KEPT if key in face} if isinstance(face, dict) else None
    return out


def _loaded(r: s5.Reading, starting: Any, setup: Any) -> None:
    """What the run loaded, by its own starting line: for setup A no face recognition at all; for setup B the
    head-window face stage with exactly one enrollment, the retention marker with its track-once flag, and the
    main stream with its working copy."""
    if setup is None:
        r.item("what loaded is the setup's", s5.MISSING, False)
        return
    if setup.face is None:
        started = sorted(key for key in ("face", "face_problem", "stream", "identity_retention", "identity_track_once")
                         if isinstance(starting, dict) and key in starting)
        r.item("no face recognition was started: no enrollment was read, and the substream was read as it is",
               started if isinstance(starting, dict) else s5.MISSING, isinstance(starting, dict) and not started)
        return
    stream, face = s5._get(starting, "stream"), s5._get(starting, "face")
    value = {"face": face, "face_problem": s5._get(starting, "face_problem"),
             "identity_retention": s5._get(starting, "identity_retention"),
             "identity_track_once": s5._get(starting, "identity_track_once"),
             "stream": {"profile": s5._get(stream, "profile"), "working": s5._get(stream, "working")}}
    wanted = {"face": {"validation_run": True, "identities_enrolled": ENROLLMENTS,
                       "detection": setup.face.detection, "stage": dict(setup.face.stage)},
              "face_problem": None, "identity_retention": dict(setup.face.retention), "identity_track_once": True,
              "stream": {"profile": setup.stream_profile, "working": [640, 480]}}
    count = face.get("identities_enrolled") if isinstance(face, dict) else None
    # shown as what it is against the setup's own values: a count, and for each part whether it is the pinned one
    r.item("face recognition loaded as the setup's: the head-window stage as pinned, a validation run with exactly "
           "one enrollment, the retention rule as measured with track-once, on the main stream with its 640 x 480 "
           "working copy",
           {"identities_enrolled": count if type(count) is int else s5.MISSING,
            **{f"{key}_as_the_setup_pins": value[key] == wanted[key] for key in wanted}}
           if not s5._has_missing({key: value[key] for key in ("face", "stream")}) else s5.MISSING, value == wanted)


def _sealed(r: s5.Reading, run_dir: Path, result: Any, captures: list[tuple[str, Any]], setup: Any) -> None:
    """Each status capture is this run's own: the very file the guard saved at that moment (by the SHA-256 the
    guard recorded of it; the guard's result is itself among the evidence checksums), and it states a validation
    run of exactly this setup. A capture of another launch, or one changed afterwards, is neither."""
    taken = {c.get("name"): c for c in s5._list(s5._get(result, "captures")) if isinstance(c, dict)}
    seen = []
    for name, capture in captures:
        path = run_dir / f"status-{name}.json"
        recorded = s5._get(taken.get(name), "sha256")
        stated = s5._get(capture, "components", "chat", "admission")
        said = [s5._get(stated, key) for key in ("state", "profile", "criteria")]
        seen.append({"capture": name,
                     "the_file_the_guard_saved": (path.is_file() and isinstance(recorded, str)
                                                  and _sha256(path) == recorded) if recorded is not s5.MISSING
                     else s5.MISSING,
                     "states": said, "states_a_difference": isinstance(stated, dict) and "difference" in stated})
    wanted = ["validation_run", setup.key, setup.criteria_id] if setup is not None else None
    r.item("each status capture is the file the guard saved at that moment (its SHA-256, as the guard recorded it) "
           "and states a validation run of exactly this setup", seen if seen else s5.MISSING,
           len(seen) == len(QUALIFY_CAPTURES) and all(
               entry["the_file_the_guard_saved"] is True and entry["states"] == wanted
               and entry["states_a_difference"] is False for entry in seen))


def _controls(run_dir: Path) -> Any:
    """The feature changes the runtime applied during the run, from its own output (one control line each)."""
    lines = alpha_check._jsonl(run_dir / "run.jsonl")
    if lines is s5.MISSING:
        return s5.MISSING
    return [line for line in lines if line.get("control") == "feature"]


def _workloads(r: s5.Reading, run_dir: Path, captures: list[tuple[str, Any]], launch: Any,
               setup: Any) -> dict[str, Any]:
    """Every part of the setup on and running at each capture, nothing switched between them, the picture the
    setup's, and in setup B one enrollment in effect throughout. Returns what a record states of it."""
    parts = () if setup is None else tuple(name for name in ("face", "scene", "chat") if name in setup.features)
    controls = _controls(run_dir)
    seen, running, pictures, enrolled, analysed = [], 0, [], [], []
    for name, capture in captures:
        items = s5._get(capture, "features", "items")
        states = {part: [s5._get(items, part, "requested"), s5._get(items, part, "actual")] for part in parts}
        scene, face = s5._get(capture, "components", "scene"), s5._get(capture, "components", "face")
        on = bool(parts) and all(state == ["on", "running"] for state in states.values()) and isinstance(
            scene, dict) and scene.get("state") == "available" and "paused" not in scene
        entry: dict[str, Any] = {"capture": name, **states}
        if setup is not None and setup.face is not None:
            policy = s5._get(face, "policy")
            retention = s5._get(policy, "retention")
            kept = ({key: retention.get(key, s5.MISSING) for key, _ in setup.face.retention}
                    if isinstance(retention, dict) else s5.MISSING)
            entry["face"] = {**{key: s5._get(face, key) for key in FACE_PARTS},
                             "paused": isinstance(face, dict) and "paused" in face,
                             "problem": s5._get(face, "problem"),
                             "gallery_changed": isinstance(face, dict) and "gallery" in face,
                             "track_once": s5._get(policy, "track_once"), "retention_as_measured":
                                 kept is not s5.MISSING and kept == dict(setup.face.retention),
                             "worker": s5._get(face, "worker", "state")}
            on = on and entry["face"] == {"state": "available", "validation_run": True,
                                          "identities_enrolled": ENROLLMENTS, "paused": False, "problem": None,
                                          "gallery_changed": False, "track_once": True,
                                          "retention_as_measured": True, "worker": "running"}
            enrolled.append(s5._get(face, "identities_enrolled"))
            # a tick is the face worker being given the camera's frame (only while recognition is on); with
            # track-once retention a followed, recognized person is not analysed again, so analyses need not grow
            analysed.append(alpha_check._counter(s5._get(face, "worker", "counters"), "ticks"))
        seen.append(entry)
        running += on
        pictures.append(s5._get(capture, "components", "chat", "admission", "picture"))
    last = captures[-1][1] if captures else s5.MISSING
    counters = s5._get(last, "features", "counters")
    applied = alpha_check._counter(counters, "applied")
    dropped = alpha_check._counter(counters, "records_dropped")
    changes = s5.MISSING if controls is s5.MISSING else sum(line.get("result") == "applied" for line in controls)
    r.item("every part of the setup was requested on and running at each of the four captures",
           seen if seen else s5.MISSING, len(seen) == len(QUALIFY_CAPTURES) and running == len(seen))
    r.item("no feature was switched during the run: no applied change in the run's own output, none counted at "
           "the last capture, and no record of one dropped",
           {"control_lines_applied": changes, "applied_at_the_last_capture": applied, "records_dropped": dropped},
           changes == 0 and applied == 0 and dropped == 0)
    size = pictures[0] if pictures else s5.MISSING
    sized = (isinstance(size, list) and len(size) == 2 and all(type(side) is int and side > 0 for side in size)
             and all(picture == size for picture in pictures))
    fits = sized and setup is not None and (tuple(size) == setup.frame if setup.frame is not None
                                            else size[0] > 640 and size[1] > 480)
    decoded = [s5._get(capture, "components", "capture", "stream", "decoded") for _, capture in captures]
    if setup is not None and setup.face is not None:
        fits = fits and all(picture == size for picture in decoded)
    r.item("the decoded picture at every capture is the setup's (setup A: 640 x 480; setup B: the main stream's own, "
           "larger than its working copy, the same throughout)",
           {"pictures": pictures if pictures else s5.MISSING,
            **({"stream_decoded": decoded} if setup is not None and setup.face is not None else {})}, bool(fits))
    stated = launch.get("enrollment", s5.MISSING) if isinstance(launch, dict) else s5.MISSING
    if setup is not None and setup.face is not None:
        grew = (len(analysed) == len(QUALIFY_CAPTURES) and all(type(n) is int for n in analysed)
                and analysed[0] > 0 and all(b > a for a, b in zip(analysed, analysed[1:])))
        completed = alpha_check._counter(s5._get(last, "components", "face", "worker", "counters"), "completed")
        r.item("one enrollment in effect at every capture, the gallery unchanged over the run by the launcher's own "
               "comparison, the face worker given the camera's frames from capture to capture, and at least one "
               "frame analysed for faces",
               {"identities_enrolled": enrolled if enrolled else s5.MISSING, "launcher_says_enrollment": stated,
                "face_worker_ticks": analysed if analysed else s5.MISSING, "frames_analysed": completed},
               enrolled == [ENROLLMENTS] * len(QUALIFY_CAPTURES) and stated == "unchanged" and grew
               and type(completed) is int and completed >= 1)
    else:
        r.item("the launcher read no enrollment for this launch", stated, stated == "not_used")
    return {"workloads_running_captures": running if seen else None,
            "feature_changes": None if changes is s5.MISSING or s5._has_missing([applied, dropped])
            or applied != changes or dropped != 0 else changes,
            "stream_size": list(size) if fits else None,
            "face_enrolled": (ENROLLMENTS if enrolled == [ENROLLMENTS] * len(QUALIFY_CAPTURES) else None)
            if setup is not None and setup.face is not None else None}


def _utc(text: Any) -> float | None:
    """An ISO 8601 time as the tools write it, in seconds; None when it is none."""
    from datetime import datetime, timezone

    if not isinstance(text, str):
        return None
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)).timestamp()


def _one_run(r: s5.Reading, run_dir: Path, launch: Any, result: Any, starting: Any, answered: list[dict]) -> None:
    """The evidence is one run's: three records made by three programs (the runtime's output, the guard's result,
    the launcher's record) and the load's answers agree on what ran and when."""
    kept = s5._get(result, "run_output", "starting")
    said = s5._get(starting, "chat_admission")
    statement = ({**{key: said[key] for key in ("state", "criteria", "profile", "qualification", "difference",
                                               "approval", "boot_id") if key in said},
                  "code_identity": s5._get(said, "facts", "code_identity")} if isinstance(said, dict) else s5.MISSING)
    pairs = {"chat_admission": [s5._get(kept, "chat_admission"), statement],
             **{key: [s5._get(kept, key), s5._get(starting, key)]
                for key in ("scene_server", "face", "face_problem", "detector_problem")
                if key in ("scene_server", "detector_problem") or (isinstance(starting, dict) and key in starting)}}
    r.item("the guard's own record of the starting line says what the run's output says (its statement of chat's "
           "decision, its boot and build, the scene server, the face workload)",
           {key: "the same" if a == b else "different" for key, (a, b) in pairs.items()}
           if not s5._has_missing(pairs) else s5.MISSING, all(a == b for a, b in pairs.values()))
    folder = FOLDER.fullmatch(run_dir.parent.name if run_dir.name == "guard" else run_dir.name)
    made = _utc("{}-{}-{}T{}:{}:{}+00:00".format(*folder.groups())) if folder else None
    typed = _utc(launch.get("camera_start_typed_utc")) if isinstance(launch, dict) else None
    launched = _utc(s5._get(result, "child", "launched_utc"))
    exited = _utc(s5._get(result, "child", "exited_utc"))
    times = {"folder_made_after_start_was_typed_s": None if None in (made, typed) else round(made - typed, 3),
             "guard_launched_after_the_folder_s": None if None in (made, launched) else round(launched - made, 3)}
    r.item("the launcher's record is this folder's: START was typed, then the folder was made, then the guard "
           "launched the runtime", times if None not in times.values() else s5.MISSING,
           None not in times.values()
           and 0 <= times["folder_made_after_start_was_typed_s"] <= FOLDER_AFTER_START_S
           and -1.0 <= times["guard_launched_after_the_folder_s"] <= LAUNCH_AFTER_FOLDER_S)
    ingested = [_utc(x.get("ingest_utc")) for x in answered]
    outside = (s5.MISSING if None in (launched, exited) or not ingested or None in ingested
               else sum(not launched - 1.0 <= when <= exited + 1.0 for when in ingested))
    r.item("every answered question's frame was ingested while this run ran (between the guard's launch of the "
           "runtime and its exit)", {"answered": len(answered), "ingested_outside_the_run": outside}, outside == 0)


def _schedule(r: s5.Reading, lines: Any, ca: Any) -> tuple[float | None, float | None]:
    """The load's schedule: one client's question every six seconds and never faster, of the stock kinds, for at
    least the span from its first accepted question, ended by the tool's own stop. Returns (cadence, span)."""
    label = (f"the load's schedule: one question every {ca.LOAD_EVERY_S:g} s and never faster, of the stock two kinds, "
             f"without a silence longer than {LOAD_MAX_GAP_S:g} s, for at least {ca.LOAD_SPAN_S:g} s from its first "
             "accepted question, ended by the tool's own stop")
    if lines is s5.MISSING or not lines:
        r.item(label, s5.MISSING, False)
        return None, None
    questions = [x for x in lines[1:] if "event" not in x]
    asked = [x.get("asked_mono_s") for x in questions]
    stops = [x.get("mono_s") for x in lines if x.get("event") == "stopped_asking"]
    first = next((x.get("asked_mono_s") for x in questions if x.get("post_status") == ACCEPTED), None)
    every = lines[0].get("every_s")
    if not (all(_real(t) for t in asked) and len(asked) >= 2 and len(stops) == 1 and _real(stops[0])
            and _real(first) and _real(every)):
        r.item(label, {"every_s": every if _real(every) else s5.MISSING, "questions": len(questions),
                       "stopped_asking": len(stops), "first_accepted": first if _real(first) else s5.MISSING}, False)
        return (every if _real(every) else None), None
    gaps = [later - earlier for earlier, later in zip(asked, asked[1:])]
    on_time = sum(gap <= ca.LOAD_EVERY_S + 0.05 for gap in gaps) / len(gaps)
    span = round(stops[0] - first, 3)
    kinds = sorted({str(x.get("kind")) for x in questions})
    value = {"every_s": every, "kinds": kinds, "shortest_gap_s": round(min(gaps), 3),
             "longest_gap_s": round(max(gaps), 3),
             "share_of_gaps_at_the_cadence": round(on_time, 3), "span_from_first_acceptance_s": span}
    passed = (every == ca.LOAD_EVERY_S and set(kinds) <= {"short", "long"}
              and min(gaps) >= ca.LOAD_EVERY_S - CADENCE_SLACK_S and on_time >= 0.9
              and max(gaps) <= LOAD_MAX_GAP_S  # and never a silence: the load asked through the whole span
              and stops[0] - asked[-1] <= LOAD_MAX_GAP_S
              and ca.LOAD_SPAN_S <= span <= ca.LOAD_SPAN_S + LOAD_MAX_OVER_S)
    r.item(label, value, passed)
    return every, (span if passed else None)


def _guard_samples(r: s5.Reading, run_dir: Path, result: Any) -> None:
    """The guard's own samples cover the whole run: every line a sample, from before readiness to the stop, none
    further apart than the guard allows."""
    label = "the guard's memory samples cover the run: every line a sample, from readiness to the stop, without a gap"
    samples = alpha_check._jsonl(run_dir / "guard.jsonl")
    ready, duration = s5._get(result, "child", "ready_mono_s"), s5._get(result, "parameters", "duration_s")
    if samples is s5.MISSING or not samples or not (_real(ready) and _real(duration)):
        r.item(label, s5.MISSING, False)
        return
    times = sorted(s["t_mono"] for s in samples if _real(s.get("t_mono")) and type(s.get("pressure_bytes")) is int)
    inside = [t for t in times if ready <= t <= ready + duration]
    # the gaps are measured over the run with its two ends: from the last sample at or before readiness (or from
    # readiness itself) to the first inside, between the samples inside, and from the last inside to the stop
    before = [t for t in times if t <= ready]
    edges = [max(before[-1], ready - SAMPLE_MAX_GAP_S) if before else ready, *inside, ready + duration]
    largest = max((b - a for a, b in zip(edges, edges[1:])), default=None) if inside else None
    value = {"lines": len(samples), "samples": len(times), "first_after_readiness_s": round(times[0] - ready, 3)
             if times else s5.MISSING, "last_after_readiness_s": round(times[-1] - ready, 3) if times else s5.MISSING,
             "largest_gap_s": round(largest, 3) if largest is not None else s5.MISSING}
    r.item(label, value, len(times) == len(samples) and bool(inside) and times[0] <= ready
           and largest is not None and largest <= SAMPLE_MAX_GAP_S)


def _gate(r: s5.Reading, last: Any, result: Any, ca: Any, captures: list[tuple[str, Any]] = ()) -> dict[str, Any]:
    gate = s5._get(last, "components", "chat", "gate")
    counters = s5._get(gate, "counters")
    samples = alpha_check._counter(counters, "samples")
    unreadable = alpha_check._counter(counters, "unreadable")
    duration = s5._get(result, "parameters", "duration_s")
    value = {"samples": samples, "unreadable": unreadable, "closed": alpha_check._counter(counters, "closed"),
             "cancel_requests": alpha_check._counter(counters, "cancel_requests")}
    # Beta.2 fix19: the share holds in every stretch between two captures, not only over the whole: a gate that
    # stopped sampling for minutes cannot hide behind the samples it took before or after
    taken = [alpha_check._counter(s5._get(c, "components", "chat", "gate", "counters"), "samples") for _, c in captures]
    offsets = [0.0, *(at for at, _ in QUALIFY_CAPTURES)]
    spans = ([[name, taken[i] - (taken[i - 1] if i else 0), round(offsets[i + 1] - offsets[i], 3)]
              for i, (name, _) in enumerate(captures)]
             if len(taken) == len(QUALIFY_CAPTURES) and all(type(n) is int for n in taken) else s5.MISSING)
    value["between_captures"] = spans
    r.item(f"chat's pressure gate sampled through the run (at least {ca.MIN_GATE_SAMPLE_SHARE:g} of its seconds, "
           "over the run and in every stretch between two captures) and every sample was readable", value,
           isinstance(samples, int) and _real(duration)  # (a number beyond a float's range is no duration)
           and samples >= ca.MIN_GATE_SAMPLE_SHARE * duration and unreadable == 0 and spans is not s5.MISSING
           and all(count >= ca.MIN_GATE_SAMPLE_SHARE * seconds for _, count, seconds in spans))
    r.describe("the gate's closing, cancelling and re-admission under pressure", SCOPE_NOTE)
    return value


def _rates(r: s5.Reading, captures: list[tuple[str, Any]], ca: Any) -> Any:
    rates = [[name, s5._get(c, "rates", "processed_fps")] for name, c in captures]
    numbers = [fps for _, fps in rates if isinstance(fps, (int, float)) and not isinstance(fps, bool)]
    r.item(f"processed frame rate at every capture at least {ca.MIN_PROCESSED_FPS:g} (step 4's window floor)",
           rates if rates else s5.MISSING,
           bool(rates) and len(numbers) == len(rates) and min(numbers) >= ca.MIN_PROCESSED_FPS)
    return min(numbers) if numbers and len(numbers) == len(rates) else None


def _deliveries(r: s5.Reading, last: Any, starting: Any) -> Any:
    totals = s5._get(last, "delivery", "totals")
    # beta.2 fix19: a queued notification is one that a configured channel was to send: counted too
    attempted = (sum(totals.get(key, 0) for key in ("attempted", "delivered", "failed", "ambiguous", "queued"))
                 if isinstance(totals, dict) else s5.MISSING)
    r.item("nothing left the device: no external notification was attempted in the run",
           {"totals": totals, "attempted": attempted, "notifier_problems": s5._get(starting, "notifier_problems")},
           attempted == 0)
    return attempted


class StoreProblem(Exception):
    """Why a file is not read as the run's settled incident store. ``label`` is fixed words: never a path, a name
    or anything a row holds. ``missing``: there is no such file (missing evidence, not contrary evidence)."""

    def __init__(self, label: str, *, missing: bool = False) -> None:
        super().__init__(label)
        self.label = label
        self.missing = missing


def _store_path(run_dir: Path, database: Path | None) -> Path:
    """The run's own store, or the copy named in its place. Two stores for one run are refused, never chosen
    between: the one named is taken only where the run's own is not there, or is that very file."""
    own = run_dir.parent.joinpath(*STORE)
    if database is None:
        return own
    try:
        if os.path.lexists(own) and not os.path.samefile(own, database):
            raise StoreProblem("two incident stores: the one named is not the run's own db/sentinel.db")
    except OSError:
        raise StoreProblem("two incident stores: the one named cannot be compared with the run's own") from None
    return database


def _settled(path: Path) -> tuple[int, int, int, int]:
    """The store as a closed file, by what identifies it (device, inode, size, time of last change): a regular
    file that is no link, in a folder that is none, with no write-ahead log or rollback journal holding anything.
    What such a file holds is not in the database file: it would have to be merged in, which is a write."""
    try:
        status = path.lstat()
        linked = stat.S_ISLNK(status.st_mode) or path.parent.is_symlink()
    except FileNotFoundError:
        raise StoreProblem("no incident store", missing=True) from None
    except OSError:
        raise StoreProblem("the incident store cannot be examined") from None
    if linked:
        raise StoreProblem("the incident store, or its folder, is a link")
    if not stat.S_ISREG(status.st_mode):
        raise StoreProblem("the incident store is not a file")
    for suffix in SIDECARS:
        try:
            beside = path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        except OSError:
            raise StoreProblem("the incident store's folder cannot be examined") from None
        if not stat.S_ISREG(beside.st_mode) or beside.st_size:
            raise StoreProblem(f"not settled: a {suffix} file beside the store holds what the database file does not")
    return status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns


def _source(document: Any, key: str) -> tuple | None:
    """A frame's identity from a stored payload (contracts.FrameKey), or None when it is not there in full."""
    source = document.get(key) if isinstance(document, dict) else None
    if not isinstance(source, dict) or any(key not in source for key in SOURCE_KEYS):
        return None
    return tuple(source[key] for key in SOURCE_KEYS)


def _opened(connection: sqlite3.Connection, case: str) -> float | None:
    """When a zone case opened, on the runtime's monotonic clock (the load's and the guard's), from its opening
    evidence; None when that does not say."""
    rows = connection.execute(
        "SELECT e.payload FROM incident_evidence e JOIN observations o ON o.observation_id = e.observation_id "
        "WHERE e.incident_id = ? AND o.incident_id = ? AND o.outcome = 'created'", (case, case)).fetchall()
    try:
        mono = json.loads(rows[0][0]).get("last_mono_ns") if len(rows) == 1 else None
    except (TypeError, ValueError, AttributeError):
        mono = None
    return round(mono / 1e9, 3) if type(mono) is int and _real(mono) else None


def _case(connection: sqlite3.Connection, case: str, kind: str) -> tuple[str | None, tuple | None]:
    """One zone case, by its own ID: (what is wrong with it, or None; the frame it opened on). A fixed label only."""
    created = connection.execute(
        "SELECT observation_id FROM observations WHERE incident_id = ? AND outcome = 'created'", (case,)).fetchall()
    if len(created) != 1:
        return ("no opening observation" if not created else "more than one opening observation"), None
    opening = connection.execute(
        "SELECT kind, phase, payload FROM incident_evidence WHERE incident_id = ? AND observation_id = ?",
        (case, created[0][0])).fetchall()
    if len(opening) != 1 or opening[0][:2] != (kind, "entered"):
        return "its opening observation has not exactly one entry of the case's kind as evidence", None
    try:
        entered = _source(json.loads(opening[0][2]), "last_source")
    except (TypeError, ValueError):
        entered = None
    if entered is None:
        return "its opening evidence does not name the frame it was observed on", None
    stored = connection.execute(
        "SELECT evidence_id, kind, status, payload FROM incident_annotations WHERE incident_id = ? "
        "AND kind IN (?, ?) ORDER BY annotation_seq", (case, REPORT_KIND, SKIPPED_KIND)).fetchall()
    if not stored:
        return "no scene report", entered
    if len(stored) > 1:
        return "more than one scene report or skipped job", entered
    evidence_id, what, status, payload = stored[0]
    if what == SKIPPED_KIND:
        return "its scene job was skipped", entered
    if status != "observed":
        return "its scene job failed or timed out", entered
    if not isinstance(evidence_id, str) or not evidence_id.endswith(ON_TIME):
        return "its scene report arrived after the job's deadline", entered
    try:
        report = json.loads(payload)
    except (TypeError, ValueError):
        report = None
    if not isinstance(report, dict) or (report.get("incident_id"), report.get("kind"), report.get("status")) != (
            case, REPORT_KIND, "observed") or not isinstance(report.get("value"), dict):
        return "its scene report's record is not that of an observed report for this case", entered
    if _source(report, "source") != entered:
        return "its scene report is about another frame than the one the case opened on", entered
    return None, entered


def read_store(path: Path) -> dict[str, Any]:
    """The zone cases of a closed incident store, read without changing it; StoreProblem when it cannot be.

    The file is hashed, opened read-only and immutable (SQLite then takes no lock, reads no log and creates
    nothing beside it), checked by SQLite itself, read, closed, and hashed again: the same file with the same
    content before and after, or nothing is concluded. Returns its SHA-256 and size, and per zone case, in the
    order they were opened: its ID, its kind, the boot of its latest observation, the frame it opened on and what
    is wrong with it (None: one opening observation and exactly one observed, on-time report about that frame)."""
    from sentinel.storage.database import SCHEMA_VERSION

    before = _settled(path)
    try:
        digest = _sha256(path)
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    except (OSError, sqlite3.Error):
        raise StoreProblem("the incident store cannot be opened for reading") from None
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise StoreProblem("the incident store fails SQLite's integrity check")
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise StoreProblem("the incident store holds rows of a case that it does not hold")
        if connection.execute("PRAGMA user_version").fetchone() != (SCHEMA_VERSION,):
            raise StoreProblem("the incident store is of another schema than this build's")
        cases = []
        for case, kind, boot in connection.execute(
                "SELECT incident_id, kind, last_boot_id FROM incidents WHERE kind IN (?, ?) ORDER BY rowid",
                CASE_KINDS).fetchall():
            problem, entered = _case(connection, case, kind)
            cases.append({"id": case, "kind": kind, "boot": boot, "source": entered, "problem": problem,
                          "opened_mono_s": _opened(connection, case)})
    except sqlite3.Error:
        raise StoreProblem("the incident store is not a readable SQLite database of this build") from None
    finally:
        connection.close()
    try:
        unchanged = _settled(path) == before and _sha256(path) == digest
    except OSError:
        unchanged = False
    if not unchanged:
        raise StoreProblem("the incident store changed while it was read")
    return {"sha256": digest, "bytes": before[2], "cases": cases}


def _stored_reports(r: s5.Reading, run_dir: Path, database: Path | None, starting: Any, last: Any,
                    lane: Any) -> tuple[int | None, dict[str, Any] | None]:
    """Beta.2 fix17: every zone case of the run with its scene report in the run's own incident store.

    Returns how many cases lack exactly that (None when the store could not be read), and what the report says
    of the store: its name, SHA-256, size and counts."""
    from sentinel.status_page import MAX_INCIDENTS

    label = ("each new zone case has its scene report in the run's incident store (one opening observation and "
             "exactly one observed, on-time scene.report about that frame, by the case's own ID)")
    named = "/".join(STORE) if database is None else database.name
    try:
        store = read_store(_store_path(run_dir, database))
    except StoreProblem as exc:
        r.item(label, {"store": s5.MISSING if exc.missing else named, "problem": exc.label}, False)
        return None, None
    cases = store["cases"]
    wrong = Counter(case["problem"] for case in cases if case["problem"] is not None)
    unmatched = sum(wrong.values())
    boot = s5._get(starting, "chat_admission", "boot_id")
    if any(case["boot"] != boot or (case["source"] is not None and case["source"][1] != boot) for case in cases):
        wrong["of another boot than the run's"] += 1
    if len({case["source"][:3] for case in cases if case["source"] is not None}) > 1:
        wrong["cases of more than one camera, boot or run in one store"] += 1
    # the run's own last look at this store: the cases its final status capture listed (the newest MAX_INCIDENTS)
    recent = s5._get(last, "incidents", "recent")
    listed = ({(x.get("incident_id"), x.get("kind")) for x in recent if isinstance(x, dict)
               and x.get("kind") in CASE_KINDS} if isinstance(recent, list) else s5.MISSING)
    stored = {(case["id"], case["kind"]) for case in cases}
    if listed is not s5.MISSING and not (listed <= stored if len(recent) >= MAX_INCIDENTS else listed == stored):
        wrong["not the cases the run's last status capture listed"] += 1
    submitted = lane.get("submitted_enrichment", 0) if isinstance(lane, dict) else s5.MISSING  # sparse: absent is 0
    if submitted is not s5.MISSING and (type(submitted) is not int or submitted != len(cases)):
        wrong["as many scene jobs submitted for cases as there are cases: not so"] += 1
    failing = s5._get(last, "components", "incidents", "annotation_problem")
    lost = s5._get(last, "components", "incidents", "recording", "totals", "annotations_lost")
    if failing is not s5.MISSING and lost is not s5.MISSING and (failing is not None or lost != 0):
        wrong["the runtime reported an annotation that was not stored"] += 1
    value = {"store": named, "sha256": store["sha256"], "zone_cases": len(cases) if cases else s5.MISSING,
             "with_their_report": len(cases) - unmatched, "submitted_enrichment": submitted,
             "listed_at_the_last_capture": len(listed) if listed is not s5.MISSING else s5.MISSING,
             "boot": boot if isinstance(boot, str) else s5.MISSING,
             "annotation_problem": failing, "annotations_lost": lost, "problems": dict(sorted(wrong.items()))}
    passed = bool(cases) and not wrong and not s5._has_missing(value)
    r.item(label, value, passed)
    # 0 only in a pass. Cases that each have their report in a store that is not shown to be this run's (another
    # boot, other cases than the run listed, another count than the lane's) are not counted as stored: unknown.
    return (unmatched if passed or unmatched else None), {
        "name": named, "sha256": store["sha256"], "bytes": store["bytes"], "zone_cases": len(cases),
        "stored_reports": len(cases) - unmatched,
        # when each case opened (the runtime's monotonic clock): for the question it interrupted, and never printed
        "opened_mono_s": [case["opened_mono_s"] for case in cases if passed]}


def _enrichment_losses(r: s5.Reading, lane: object, worker: object) -> int | None:
    """The lane can lose a request before, during or after submission.

    Most counters are sparse. The explicit runtime counter distinguishes a zero
    from an older status document that never reported a missing source.
    """
    label = "incident source frames available, enrichment submitted and no work lost"
    if not isinstance(lane, dict) or not isinstance(worker, dict) or "enrichment_frame_gone" not in lane:
        r.item(label, s5.MISSING, False)
        return None
    lost = {name: lane.get(name, 0) for name in ("enrichment_frame_gone", "enrichment_skipped",
                                                  "enrichment_skipped_paused", "enrichment_replaced",
                                                  "submit_failed")}
    lost["image_not_retained"] = worker.get("image_not_retained", 0)
    submitted = lane.get("submitted_enrichment", 0)
    count = worker.get("side_preempted_for_incident", 0)
    valid = (all(type(n) is int and n >= 0 for n in (*lost.values(), submitted, count))
             and 0 < submitted and count <= submitted)
    total = sum(lost.values()) if valid else None
    r.item(label, {**lost, "submitted_enrichment": submitted}, total == 0)
    return total


class LoadProblem(Exception):
    """Why the load's record is not read as this run's own questions, or a counter not as a count. ``label`` is
    fixed words; ``facts`` numbers that go with it; ``missing``: the evidence is not there (not contrary)."""

    def __init__(self, label: str, *, missing: bool = False, **facts: Any) -> None:
        super().__init__(label)
        self.label = label
        self.missing = missing
        self.facts = facts


def _real(value: Any) -> bool:
    """A time or an age as the tools write it: a finite number, never a JSON true or false."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int beyond a float's range (a JSON number may be one): no time, never an error
        return False


def _counts(group: Any, *names: str) -> list[int]:
    """Counters of a status document, which lists only those that have counted (absent is 0)."""
    if not isinstance(group, dict):
        raise LoadProblem("a status capture has no such counters", missing=True)
    values = [group.get(name, 0) for name in names]
    if any(type(value) is not int or value < 0 for value in values):
        raise LoadProblem("a counter of a status capture is not a count")
    return values


def final_window(result: Any, captures: list[tuple[str, Any]]) -> tuple[float, float, float]:
    """The launch, and the window in which the final capture's snapshot of the runtime's counters was taken, on the
    guard's clock (CLOCK_MONOTONIC, the load's too): (launch, earliest, latest). LoadProblem when the captures are
    not the qualification run's four, each saved and started at its offset from readiness."""
    ready, after = s5._get(result, "child", "ready_mono_s"), s5._get(result, "child", "ready_after_s")
    if not (_real(ready) and _real(after)):
        raise LoadProblem("the guard's result does not say when the run was ready on its clock", missing=True)
    taken = [entry for entry in s5._list(s5._get(result, "captures")) if isinstance(entry, dict)]
    if [(entry.get("at_s"), entry.get("name")) for entry in taken] != list(QUALIFY_CAPTURES) or [
            name for name, _ in captures] != [name for _, name in QUALIFY_CAPTURES]:
        raise LoadProblem("the status captures are not the qualification run's four (120 s steady, 600 s c10, "
                          "1200 s c20, 1790 s end)", missing=len(taken) < len(QUALIFY_CAPTURES))
    for entry in taken:
        started = entry.get("taken_after_launch_s")
        if entry.get("status") != "saved" or not _real(started):
            raise LoadProblem("a status capture was not saved, or its start was not recorded", missing=True)
        if not -STAMP_S <= started - after - entry["at_s"] <= CAPTURE_LATE_S:
            raise LoadProblem("a status capture was not started at its offset from readiness",
                              capture=entry["name"], after_readiness_s=round(started - after, 3))
    age = s5._get(captures[-1][1], "runtime", "status_age_s")
    if not _real(age) or age < 0:
        raise LoadProblem("the final status capture does not say how old the runtime's counters were",
                          missing=age is s5.MISSING or age is None)
    if age > CAPTURE_MAX_AGE_S:  # beta.2 fix19: counters "over the run" must be the run's end, not an earlier state
        raise LoadProblem("the final status capture's counters were older than the runtime ever leaves them: they "
                          "are not the run's end", status_age_s=round(age, 3))
    start = ready - after + taken[-1]["taken_after_launch_s"]
    return ready - after, start - age - CAPTURE_MARGIN_S, start + CAPTURE_FETCH_S + CAPTURE_MARGIN_S


def load_questions(lines: Any, launch: float) -> list[dict[str, Any]]:
    """The questions of the load's record, as one client asked them: validated, in order. LoadProblem when the
    record is not there, does not say when each question was accepted and ended, or is not one client's own on a
    page that first answered after ``launch``."""
    if lines is s5.MISSING or not lines:
        raise LoadProblem("no record of the question load", missing=True)
    first = lines[0]
    if first.get("event") != "started" or not _real(first.get("mono_s")):
        raise LoadProblem("the load's record does not begin with when its page first answered")
    if first["mono_s"] < launch - STAMP_S:
        raise LoadProblem("the load's page first answered before this run was launched: not this run's load")
    questions, events = [x for x in lines[1:] if "event" not in x], [x for x in lines[1:] if "event" in x]
    if any("state" not in x for x in questions):
        raise LoadProblem("a line of the load's record is neither an event nor a question")
    if len(events) > 1 or (events and (events[0] is not lines[-1] or events[0]["event"] not in LOAD_EVENTS_AFTER
                                      or not _real(events[0].get("mono_s")))):
        raise LoadProblem("the load's record has events other than its start and, last, its end")
    timed = [[x.get(key) for key in ("post_status", "accepted_mono_s", "ended_mono_s")] for x in questions]
    if any(post is None and ended is None for post, _, ended in timed):
        raise LoadProblem("the load's record does not say when each question was accepted and when it ended (it is "
                          "an earlier alpha_load's): nothing is inferred from when a question was asked", missing=True)
    asked_before, ended_before = None, first["mono_s"]
    for x, (post, accepted, ended) in zip(questions, timed):
        asked = x.get("asked_mono_s")
        if not (_real(asked) and type(post) is int and _real(ended) and (accepted is None or _real(accepted))):
            raise LoadProblem("a question's times or status in the load's record are not numbers")
        if (post == ACCEPTED) != (accepted is not None):
            raise LoadProblem("a question's acceptance and the time of it disagree in the load's record")
        if ended < asked - STAMP_S or (accepted is not None and not asked - STAMP_S <= accepted <= ended + STAMP_S):
            raise LoadProblem("a question was accepted or ended before it was asked, by the load's record")
        if (asked_before is not None and asked <= asked_before) or asked < ended_before - STAMP_S:
            raise LoadProblem("the load's questions are repeated, out of order or overlap: not one client's record")
        asked_before, ended_before = asked, ended
    if events and events[0]["mono_s"] < ended_before - STAMP_S:
        raise LoadProblem("the load's record ends before its last question did")
    return questions


def load_interruptions(result: Any, captures: list[tuple[str, Any]], lines: Any) -> dict[str, Any]:
    """Beta.2 fix17: what the load's record and the final status capture prove together. Returns the numbers: chat's
    accepted questions and the load's before the final capture's window; the load's questions that ended cancelled
    for a scene job before it; the worker's counts; how many questions were asked after it. LoadProblem when the
    load cannot be bound to the run and to that capture."""
    return _bound(result, captures, lines)[0]


def _bound(result: Any, captures: list[tuple[str, Any]], lines: Any) -> tuple[dict[str, Any], list[list[float]]]:
    """``load_interruptions``' numbers, and when each of the load's questions that ended cancelled for a scene job
    before the final capture was accepted and ended (the guard's clock): for the case that ended it."""
    launch, earliest, latest = final_window(result, captures)
    questions = load_questions(lines, launch)
    accepted = [x for x in questions if x["post_status"] == ACCEPTED]
    before = [x for x in accepted if x["ended_mono_s"] < earliest]
    after = [x for x in questions if x["asked_mono_s"] > latest]
    if len(before) + sum(x["asked_mono_s"] > latest for x in accepted) != len(accepted):
        raise LoadProblem("a question of the load's was being accepted, or was still running, while the final status "
                          "capture was taken: on which side of it chat and the scene worker counted it is not known")
    chat = [_counts(s5._get(capture, "components", "chat", "counters"), "accepted", "cancelled")
            for _, capture in captures]
    if any(later < earlier for one, other in zip(chat, chat[1:]) for earlier, later in zip(one, other)):
        raise LoadProblem("one of chat's counters fell from one status capture to the next")
    counted, ended = chat[-1]
    facts = {"accepted": {"chat": counted, "load": len(before)}, "asked_after_the_final_capture": len(after)}
    if counted > len(before):
        raise LoadProblem("chat accepted questions that the load did not ask (somebody else's, or another "
                          "client's): whose question an incident ended is then not known", **facts)
    if counted < len(before):
        raise LoadProblem("the load records more accepted questions before the final capture than chat had "
                          "counted: not this run's load", **facts)
    cancelled = [x for x in before if x.get("state") == "cancelled"]
    if ended < len(cancelled):
        raise LoadProblem("the load records more cancelled questions before the final capture than chat had counted",
                          **facts)
    ready = result["child"]["ready_mono_s"]
    for_scene = [x for x in cancelled if x.get("reason") == alpha_check.CANCELLED_FOR_SCENE]
    answered = alpha_check._counter(s5._get(captures[-1][1], "components", "chat", "counters"), "answered")
    said = sum(x.get("state") == "answered" for x in before)
    if type(answered) is not int or answered < said:  # beta.2 fix19: an answer the load records, chat counted
        raise LoadProblem("the load records more answered questions before the final capture than chat had counted",
                          **facts)
    return ({**facts, "cancelled_for_a_scene_job": len(for_scene),
             "final_capture_window_after_readiness_s": [round(earliest - ready, 3), round(latest - ready, 3)]},
            [[x["accepted_mono_s"], x["ended_mono_s"]] for x in for_scene])


def _incident_interruptions(r: s5.Reading, result: Any, captures: list[tuple[str, Any]],
                            lines: Any) -> tuple[int | None, int | None]:
    """The load bound to the run, and a lower bound on its questions that the worker ended for an incident.

    Returns (the load's questions cancelled for a scene job before the final capture, that bound); each None
    unless established. The bound is never a count of what might have been: of the load's questions that ended
    cancelled for a scene job before the final capture, at most the worker's periodic count were not an incident's.
    """
    bound_label = ("the question load is this run's own and alone: each question's acceptance and end on the guard's "
                   "clock, the four status captures on schedule, and chat's accepted questions exactly the load's "
                   "before the final capture")
    label = "incident interruption of a running question observed by the load"
    try:
        facts = load_interruptions(result, captures, lines)
    except LoadProblem as exc:
        facts = None
        r.item(bound_label, {"problem": exc.label, **exc.facts, **({"load": s5.MISSING} if exc.missing else {})},
               False)
    else:
        r.item(bound_label, facts, True)
    try:  # with the required positive grace only incident work can end a question at once
        worker = [_counts(s5._get(capture, "components", "scene", "worker"), "side_preempted",
                          "side_preempted_for_incident", "side_preempted_after_grace") for _, capture in captures]
    except LoadProblem as exc:
        r.item(label, {"problem": exc.label, **({"worker": s5.MISSING} if exc.missing else {})}, False)
        return None, None
    if not worker or any(incident + periodic != total for total, incident, periodic in worker):
        r.item(label, "the worker's counts do not add up: incident and periodic are not the total"
               if worker else s5.MISSING, False)
        return None, None
    if any(later < earlier for one, other in zip(worker, worker[1:]) for earlier, later in zip(one, other)):
        r.item(label, "one of the worker's counts fell from one status capture to the next", False)
        return None, None
    total, incident, periodic = worker[-1]
    if facts is None:  # nothing ties the load's cancellations to these counts
        r.item(label, s5.MISSING, False)
        return None, None
    cancelled = facts["cancelled_for_a_scene_job"]
    if cancelled > total:
        r.item(label, "more cancellations in the load than the worker recorded", False)
        return None, None
    confirmed = cancelled - periodic
    r.item(label, {"at_least": confirmed if confirmed > 0 else s5.MISSING,
                   "the_loads_questions_ended_for_a_scene_job": cancelled,
                   "worker": {"ended": total, "for_an_incident": incident, "after_a_periodic_checks_grace": periodic}},
           confirmed > 0)
    return cancelled, confirmed if confirmed > 0 else None


def _in_flight(r: s5.Reading, result: Any, captures: list[tuple[str, Any]], lines: Any, store: Any) -> int | None:
    """Beta.2 fix19: an incident's own case opened while one of the load's questions that were ended for a scene
    job was running. The count above is a bound from totals; this ties it to a case of this run's store: a
    question that was already over, or a case that opened at another time, interrupts nothing. Returns how many
    such questions there are (None when it cannot be told)."""
    label = ("a zone case of this run's store opened while one of the load's questions that were ended for a scene "
             "job was running (the window in which an incident's own interruption falls)")
    try:
        ended = _bound(result, captures, lines)[1]
    except LoadProblem:
        r.item(label, s5.MISSING, False)
        return None
    opened = [t for t in (store or {}).get("opened_mono_s", []) if _real(t)]
    if not ended or not opened:
        r.item(label, s5.MISSING, False)
        return None
    crossed = sum(any(accepted - OPENED_BEFORE_ACCEPTANCE_S <= t <= over for t in opened) for accepted, over in ended)
    # (how many of those questions had a case open in their window: a periodic check's cancellation may be among
    # them, so the number credited is never more than the worker's own bound, taken where this is used)
    r.item(label, {"questions_ended_for_a_scene_job": len(ended), "cases_with_an_opening_time": len(opened),
                   "of_them_with_a_case_opened_in_their_window": crossed if crossed else s5.MISSING}, crossed >= 1)
    return crossed if crossed else None


def reader_sums() -> list[list[str]]:
    """This reading's own program files, by name and SHA-256: which reader made a report is then in the report."""
    here = Path(__file__).resolve().parent
    return [[name, _sha256(here / name)] for name in READER_FILES]


def read(run_dir: Path, *, setup: str | None = None, load: Path | None = None, launch: Path | None = None,
         database: Path | None = None) -> tuple[s5.Reading, dict[str, Any]]:
    """The reading of one qualification run of ``setup`` (a scene.chat_admission.CHAT_PROFILES key), and the numbers
    a record would carry (complete only when it passed). ``database``: a copy of the run's incident store kept
    elsewhere; without it, the run's own (STORE)."""
    ca = _admission()
    r = s5.Reading()
    # the folder itself, however it was typed: "guard" or "." from inside the run's folder is that run's folder too
    # (its name is judged against the launcher's record, and the report carries it)
    run_dir = run_dir.resolve()
    result = s5._load(run_dir / "result.json")
    starting = alpha_check._starting(run_dir)
    captures = alpha_check._captures(run_dir, result)
    last = captures[-1][1] if captures else s5.MISSING
    said = _launch(launch if launch is not None else run_dir.parent / "launch.txt")
    judged = _setup(r, starting, setup, ca)
    _execution(r, result, said, starting, captures, ca, judged)
    facts = _what_ran(r, starting, ca, judged)
    _loaded(r, starting, judged)
    _sealed(r, run_dir, result, captures, judged)
    stayed = _workloads(r, run_dir, captures, said, judged)
    try:
        alpha_check._memory(r, run_dir, result)
    except OverflowError:  # a sample's time beyond a float's range is no sample of a guard: MISSING, never raised
        r.item("memory: steady samples at most 5,000,000,000 B, every sample at most 5,400,000,000 B", s5.MISSING,
               False)
    _guard_samples(r, run_dir, result)
    alpha_check._scene_deadlines(r, last)
    waits = alpha_check._chat_delay(r, last)
    own = run_dir / "chat-load.jsonl"
    if load is not None and os.path.lexists(own) and not (own.is_file() and load.is_file()
                                                           and os.path.samefile(own, load)):
        # two records of one load are refused, never chosen between (as two incident stores are)
        r.item("one record of the question load", {"problem": "the load's record named is not the one in the run's "
                                                              "own folder"}, False)
    asked_all = alpha_check._jsonl(load if load is not None else own)
    asked = [] if asked_all is s5.MISSING else [x for x in asked_all if "state" in x]
    worker = alpha_check._cancellation(r, last, asked)
    answered = alpha_check._answers(r, asked_all, asked)
    r.item(f"at least {ca.MIN_ANSWERED} questions answered by the model (owner criteria)",
           len(answered) if asked_all is not s5.MISSING else s5.MISSING, len(answered) >= ca.MIN_ANSWERED)
    every, span = _schedule(r, asked_all, ca)
    _one_run(r, run_dir, said, result, starting, answered)
    alpha_check._monitoring(r, last)
    fps_min = _rates(r, captures, ca)
    gate = _gate(r, last, result, ca, captures)
    attempted = _deliveries(r, last, starting)
    alpha_check._no_userinfo(r, run_dir)
    # Descriptive only.
    r.describe("guard peak pressure, min MemFree, min MemAvailable (B)",
               [s5._get(result, "guard", key) for key in s5.GUARD_FIGURES])
    counters = s5._get(last, "components", "chat", "counters")
    r.describe("chat's own counters at the last capture (fixed-text and recorded-fact answers among them)", counters)
    alpha_check._chat_described(r, asked, answered, waits, worker, last)
    samples = alpha_check._jsonl(run_dir / "guard.jsonl")
    ready = s5._get(result, "child", "ready_mono_s")
    pressures = [] if samples is s5.MISSING else [
        (s.get("t_mono"), s.get("pressure_bytes")) for s in samples
        if _real(s.get("t_mono")) and isinstance(s.get("pressure_bytes"), int)]
    steady = [p for t, p in pressures if isinstance(ready, float) and t - ready >= alpha_check.STEADY_FROM_S]
    scene_count, incident_count = _incident_interruptions(r, result, captures, asked_all)
    lane = s5._get(last, "components", "scene", "lane")
    lost = _enrichment_losses(r, lane, worker)
    unmatched, store = _stored_reports(r, run_dir, database, starting, last, lane)
    crossed = _in_flight(r, result, captures, asked_all, store)
    package = said.get("package_commit") if isinstance(said, dict) else None
    r.item("the launcher's record names the commit the tested package was built from",
           package if isinstance(package, str) and ca.HEX40.fullmatch(package) else s5.MISSING,
           isinstance(package, str) and bool(ca.HEX40.fullmatch(package)))
    rates = [[name, at, s5._get(c, "rates", "processed_fps")] for (at, name), (_, c) in zip(QUALIFY_CAPTURES, captures)]
    measured = {
        "duration_s": s5._get(result, "parameters", "duration_s"), "guard_status": s5._get(result, "status"),
        "steady_max_bytes": max(steady) if steady else None,
        "peak_bytes": max(p for _, p in pressures) if pressures else None,
        "scene_deadline_missed": lane.get("deadline_missed", 0) if isinstance(lane, dict) else None,
        # work lost on the way to the scene worker, and cases whose report is not in the store: 0 in a pass
        "scene_enrichment_skipped": None if lost is None or unmatched is None else lost + unmatched,
        "chat_delay_max_ms": s5._get(waits, "max_ever_ms"), "chat_grace_ms": s5._get(waits, "grace_ms"),
        # of the load's questions that ended before the final capture (None: the load is not bound to the run):
        # ended for a scene job, and of those at least this many for an incident (None: not shown, or no case of
        # the store opened while one of them ran)
        "questions_answered": len(answered), "questions_cancelled_for_scene": scene_count,
        "questions_cancelled_for_incident": None if crossed is None or incident_count is None
        else min(incident_count, crossed),
        "signals_lost": s5._get(last, "components", "incidents", "signals_dropped"),
        "detector_failures": s5._get(last, "frames", "failed"),
        "gate_samples": gate["samples"], "gate_unreadable": gate["unreadable"],
        "processed_fps_min": fps_min, "deliveries_attempted": attempted,
        # beta.2 fix19: the guard's stop and rule, the load's schedule, the captures, and every part on throughout
        "guard_pressure_stop_bytes": s5._get(result, "limits", "pressure_stop_bytes"),
        "swap_rule": "strict" if s5._get(result, "limits", "swap_counters") == "unchanged" and isinstance(
            result, dict) and "swap_policy" not in result else None,
        "load_every_s": every, "load_span_s": span,
        "captures": rates if len(rates) == len(QUALIFY_CAPTURES) and not s5._has_missing(rates) else None,
        "workloads_running_captures": stayed["workloads_running_captures"],
        "feature_changes": stayed["feature_changes"], "face_enrolled": stayed["face_enrolled"],
    }
    measured = {key: (None if value is s5.MISSING else value) for key, value in measured.items()}
    boot = s5._get(starting, "chat_admission", "boot_id")  # the runtime's own statement of its boot
    return r, {"setup": judged.key if judged is not None else None,
               "criteria": judged.criteria_id if judged is not None else None,
               "facts": facts, "measured": measured, "boot_id": boot if isinstance(boot, str) else None,
               "run_dir": run_dir.parent.name if run_dir.name == "guard" else run_dir.name,
               "stream_size": stayed["stream_size"],
               "tested_commit": package if isinstance(package, str) and ca.HEX40.fullmatch(package) else None,
               "reader": reader_sums(),
               # None when it could not be read: such a reading is never eligible
               "incident_store": None if store is None else {key: value for key, value in store.items()
                                                             if key != "opened_mono_s"}}


def describe_against_core(r: s5.Reading, run_dir: Path, core_dir: Path) -> None:
    """The measured difference to a core-monitoring launch: DESCRIPTIVE only, never judged."""
    def figures(folder: Path) -> dict[str, Any]:
        result = s5._load(folder / "result.json")
        captures = alpha_check._captures(folder, result)
        rates = [s5._get(c, "rates", "processed_fps") for _, c in captures]
        numbers = [fps for fps in rates if isinstance(fps, (int, float)) and not isinstance(fps, bool)]
        return {"processed_fps_min": min(numbers) if numbers else None,
                **{key: s5._get(result, "guard", key) for key in s5.GUARD_FIGURES}}

    with_chat, core = figures(run_dir), figures(core_dir)
    r.describe("this run, and the core-monitoring launch it is compared with (processed fps; guard figures, B)",
               {"with_chat": with_chat, "core": core})
    difference = {key: (with_chat[key] - core[key]) if all(
        isinstance(side[key], (int, float)) and not isinstance(side[key], bool) for side in (with_chat, core))
        else None for key in with_chat}
    r.describe("measured difference, with chat less core (two launches of one day; no cause is established by it)",
               difference)


def evidence_sums(run_dir: Path, load: Path | None, launch: Path | None) -> list[tuple[str, str]]:
    """The run's evidence files by name and SHA-256, each name once: a second file under a listed name (another
    load's record beside the run's own) is not listed twice; ``read`` has already refused such a reading."""
    files = sorted(path for path in run_dir.iterdir() if path.is_file() and (
        path.name in ("result.json", "guard.jsonl", "run.jsonl", "chat-load.jsonl", "viewer.jsonl")
        or re.fullmatch(r"status-[A-Za-z0-9_-]{1,40}\.json", path.name)))
    names = {path.name for path in files}
    extra = [path for path in (load, launch if launch is not None else run_dir.parent / "launch.txt")
             if path is not None and path.is_file() and path.name not in names]
    return [(path.name, _sha256(path)) for path in [*files, *extra]]


def record_text(numbers: dict[str, Any], evidence: tuple[tuple[str, str], ...]) -> str:
    """The entry ``scene/chat_qualifications.py`` takes, printed PENDING and without a decision: as printed it admits
    nothing. Every value that says which setup it is for is written out (its setup, features, stream, run options,
    criteria and stated limits): nothing of it is left to a default."""
    from sentinel.adapters import FACE_ADMISSIONS, RESOURCE_PROFILES
    from sentinel.scene.models import LFM3_LLAMA_CPP_COMMIT

    ca = _admission()
    setup = ca.CHAT_PROFILES[numbers["setup"]]
    facts, measured = numbers["facts"], numbers["measured"]
    profile = RESOURCE_PROFILES[facts["profile_id"]]
    platform = facts["platform"]
    rid = ca.record_id_for(numbers["run_dir"])
    face = []
    if setup.face is not None:
        admission = FACE_ADMISSIONS[setup.face.admission_id]
        face = [f'        face_admission_id="{admission.profile_id}",',
                f'        face_model_sha256="{admission.model_weights.sha256}",',
                f'        face_detector_sha256="{admission.detector_weights.sha256}",']
    values = {key: value for key, value in measured.items() if key != "captures"
              and (key != "face_enrolled" or setup.face is not None)}
    captures = tuple((name, at, fps) for name, at, fps in measured["captures"])
    lines = [
        f'    "{rid}": ChatQualification(',
        f'        qualification_id="{rid}",',
        "        status=QualificationStatus.PENDING,  # QUALIFIED only by the maintainer's own commit, with the decision",
        f'        profile="{setup.key}",  # setup {setup.letter}',
        f"        features={setup.features!r},",
        f'        stream_profile="{setup.stream_profile}",',
        f"        options={setup.options!r},",
        f'        criteria_id="{setup.criteria_id}",',
        f'        code_identity="{facts["code_identity"]}",',
        f'        tested_commit="{numbers["tested_commit"]}",  # the launcher\'s record of the tested package',
        f'        profile_id="{facts["profile_id"]}",',
        f'        model_set="{facts["model_set"]}",',
        f'        llm_sha256="{profile.llm.sha256}",',
        f'        mmproj_sha256="{profile.mmproj.sha256}",',
        f'        llama_commit="{LFM3_LLAMA_CPP_COMMIT}",',
        f'        engine_sha256="{profile.engine_sha256}",',
        *face,
        f'        platform=PlatformFacts({platform["device_model"]!r}, {platform["l4t"]!r}, {platform["kernel"]!r}),',
        f"        stream_size={tuple(numbers['stream_size'])!r},",
        "        criteria_passed=True,  # the reading's own verdict: every item PASS",
        f'        run_dir="{numbers["run_dir"]}",',
        f'        boot_id="{numbers["boot_id"] or ""}",',
        "        evidence_sha256=(" + ", ".join(f'("{name}", "{digest}")' for name, digest in evidence) + "),",
        *[f"        {key}={value!r}," for key, value in values.items()],
        f"        captures={captures!r},",
        '        decision="",  # the maintainer\'s decision, by its number and date',
        f"        limitations=({setup.scope!r},),",
        "    ),",
    ]
    return "\n".join(lines)


def personal(text: str) -> int:
    """How many places of ``text`` hold what no report may hold (PERSONAL)."""
    return len(PERSONAL.findall(text))


def _record(args: argparse.Namespace) -> int:
    """``record``: the PENDING entry of an eligible reading whose second reading is the same and whose audit agrees."""
    ca = _admission()

    def refused(why: str) -> int:
        print(f"chat-qualification: no record: {why}. Nothing is admitted, and nothing here can admit",
              file=sys.stderr)
        return 1

    try:
        first, second = args.report.read_bytes(), args.second_reading.read_bytes()
        report, audit = json.loads(first), json.loads(args.audit.read_bytes())
    except (OSError, ValueError):
        return refused("the report, its second reading or the audit's result cannot be read")
    if args.report.resolve() == args.second_reading.resolve() or os.path.samefile(args.report, args.second_reading):
        return refused("the second reading is the report itself, not a second reading")
    if first != second:
        return refused("the two readings differ: a reading is deterministic, so they are not readings of one "
                       "run's evidence by one reader")
    numbers = report.get("numbers") if isinstance(report, dict) else None
    if not (isinstance(numbers, dict) and report.get("schema") == REPORT_SCHEMA and report.get("eligible") is True
            and numbers.get("setup") in ca.CHAT_PROFILES
            and report.get("criteria") == ca.CHAT_PROFILES[numbers["setup"]].criteria_id):
        return refused("the report is not an eligible reading of one of this build's setups")
    if report.get("reader") != reader_sums() and numbers.get("reader") != reader_sums():
        return refused("the report was not made by this checkout's reading")
    digest = hashlib.sha256(first).hexdigest()
    agreed = (isinstance(audit, dict) and audit.get("schema") == AUDIT_SCHEMA and audit.get("hold") == []
              and audit.get("setup") == numbers["setup"] and audit.get("run_dir") == numbers.get("run_dir")
              and audit.get("qualification_report_sha256") == digest
              and audit.get("second_reading") == "byte-identical"
              and audit.get("runtime_fingerprint") == (numbers.get("facts") or {}).get("code_identity"))
    if not agreed:
        return refused("the independent audit's result does not name this report, this run and this setup, holds "
                       "something, or was made without the second reading")
    sums_text = "".join(f"{value}  {name}\n" for name, value in report["evidence_sha256"])
    evidence = ((ca.REPORT_NAME, digest), (ca.SECOND_READING_NAME, hashlib.sha256(second).hexdigest()),
                (ca.SUMS_NAME, hashlib.sha256(sums_text.encode()).hexdigest()),
                (ca.AUDIT_NAME, _sha256(args.audit)))
    print("The record, as the registry takes it (PENDING and without a decision: as printed it admits nothing):")
    print(record_text(numbers, evidence))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read a chat qualification run's saved evidence (it admits nothing).")
    commands = parser.add_subparsers(dest="command", required=True)
    reader = commands.add_parser("read")
    reader.add_argument("run_dir", type=Path, help="the guard's folder of the launch (<records>/obs-.../guard)")
    reader.add_argument("--setup", required=True, help="which of the build's two setups the run is read as "
                                                       "(sub_core_chat: setup A; main_face_chat: setup B)")
    reader.add_argument("--load", type=Path, help="alpha_load's chat-load.jsonl, when it is not in RUN_DIR")
    reader.add_argument("--launch", type=Path, help="the launcher's launch.txt, when it is not one folder up")
    reader.add_argument("--database", type=Path, help="a copy of the run's incident store, when the run's own "
                                                      "(db/sentinel.db beside RUN_DIR) is not there")
    reader.add_argument("--core", type=Path, help="a core-monitoring launch's guard folder, for the difference")
    reader.add_argument("--out", type=Path, help="write the report here (a new file; never overwritten)")
    recorder = commands.add_parser("record")
    recorder.add_argument("report", type=Path, help="an eligible reading's report (read ... --out)")
    recorder.add_argument("--second-reading", type=Path, required=True,
                          help="a second reading of the same evidence, written to another file: byte for byte the same")
    recorder.add_argument("--audit", type=Path, required=True,
                          help="the independent audit's own result for this report (its JSON output)")
    args = parser.parse_args(argv)
    if args.command == "record":
        return _record(args)
    if args.out is not None and (args.out.exists() or args.out.is_symlink()):
        print(f"chat-qualification: refused: {args.out} exists (a report is never overwritten)", file=sys.stderr)
        return 2
    ca = _admission()
    # the folder itself, however it was typed, for the reading AND for the report's checksum list: "guard" or "."
    # from inside the run's folder names the same run, with the same launcher's record beside it
    run_dir = args.run_dir.resolve()
    if args.out is not None:  # "it never writes into the run's folder": nor a report, typed from inside it
        launch_folder = run_dir.parent if run_dir.name == "guard" else run_dir
        target = args.out.resolve().parent
        if target == launch_folder or launch_folder in target.parents:
            print("chat-qualification: refused: the report would be written into the run's own folder, which is "
                  "evidence and is only read; name a folder outside it", file=sys.stderr)
            return 2
    reading, numbers = read(run_dir, setup=args.setup, load=args.load, launch=args.launch, database=args.database)
    if args.core is not None:
        describe_against_core(reading, run_dir, args.core)
    print("\n".join(reading.lines))
    criteria = numbers["criteria"] or "no setup this build defines"
    sums = evidence_sums(run_dir, args.load, args.launch) if run_dir.is_dir() else []
    if args.out is not None:
        setup = ca.CHAT_PROFILES.get(numbers["setup"])
        report = {"schema": REPORT_SCHEMA, "criteria": numbers["criteria"], "eligible": reading.ok,
                  "lines": reading.lines, "numbers": numbers, "evidence_sha256": sums,
                  "scope": setup.scope if setup is not None else None}
        text = json.dumps(report, indent=1, sort_keys=True, default=lambda o: None) + "\n"
        if personal(text):  # an identity's ID, an address, a home directory: no report holds one
            print("chat-qualification: refused: the reading holds what no report may hold (an identity's ID, an "
                  "address or a private directory); no report was written", file=sys.stderr)
            return 2
        with args.out.open("x", encoding="utf-8") as handle:
            handle.write(text)
        print(f"report written: {args.out} (SHA-256 {_sha256(args.out)})")
    if not reading.ok:
        print(f"chat-qualification: not eligible ({criteria}); nothing is admitted, and nothing here can admit")
        return 1
    print(f"chat-qualification: eligible for the maintainer's review ({criteria}). This admits nothing: a record "
          "enters a build only by the maintainer's own commit to scene/chat_qualifications.py")
    print("(next: a second reading into another file, the independent audit of this run, and then "
          "`chat_qualify.py record REPORT --second-reading REPORT2 --audit AUDIT_JSON` prints the PENDING record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
