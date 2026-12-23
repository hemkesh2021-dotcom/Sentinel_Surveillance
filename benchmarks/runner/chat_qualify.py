#!/usr/bin/env python3
"""The predeclared reading of a chat qualification run (beta.2 fix16; criteria ``chat-core-v1``).

    chat_qualify.py read RUN_DIR [--load chat-load.jsonl] [--launch launch.txt] [--database sentinel.db]
                                 [--core CORE_RUN_DIR] [--out REPORT]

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
  the run was the launcher's qualification run (a validation run under the strict swap rule, with the readiness
  ``core_chat``); it lasted at least ``MIN_DURATION_S`` from readiness (owner criteria, 22 December 2026); the scene server was
  ready and fully on the GPU; every status capture shows scene analysis available, the video fresh and chat in its
  validation run.
- **What ran.** The starting line states what the run was (``chat_admission.facts``): core monitoring with scene
  analysis and chat and no face recognition, the substream, the reference file identity, an accepted scene resource
  profile, the device as it reports itself, and the SHA-256 of the build's own runtime files, which must be THIS
  checkout's (a reading by another build judges with another build's limits and names another build).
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

With ``--out REPORT`` (a new file, never overwritten) the reading is written as JSON, with the SHA-256 of every
evidence file and, under ``numbers.incident_store``, the SHA-256 and size of the incident store that was read and
how many cases and stored reports it held (numbers only; the list of evidence files is as before, so what reads it
is undisturbed, and the record's checksum of the report now covers the store too), and an eligible run's record is
printed in the form ``scene/chat_qualifications.py`` takes. It is
printed as PENDING and without a decision: pasted as it is, it admits nothing. The maintainer's own commit sets
QUALIFIED and writes the decision; that commit changes the registry file alone among the runtime's files.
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

REPORT_SCHEMA = "sentinel-chat-qualification-report/1"
CAPTURES_REQUIRED = 4  # the launcher's qualification run saves four; the last is named "end"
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


def _execution(r: s5.Reading, result: Any, launch: Any, starting: Any, captures: list[tuple[str, Any]],
               ca: Any) -> None:
    s5._supervision(r, result, "duration_stop", 0)
    readiness = s5._get(result, "readiness")
    r.item("the guard required the validation run's readiness (core_chat) and it was met", readiness,
           isinstance(readiness, dict) and readiness.get("required") == "core_chat" and readiness.get("met") is True)
    said = ({key: launch.get(key) for key in ("history", "chat_mode", "chat_qualification_run", "guard_swap_rule",
                                              "features_launched")} if isinstance(launch, dict) else s5.MISSING)
    r.item("the launcher's own record: the chat qualification run, a validation run under the strict swap rule",
           said, isinstance(said, dict) and said == {
               "history": "validation", "chat_mode": "validation", "chat_qualification_run": "requested",
               "guard_swap_rule": "strict", "features_launched": "core,chat"})
    duration = s5._get(result, "parameters", "duration_s")
    r.item(f"the run lasted at least {ca.MIN_DURATION_S:g} s from readiness (owner criteria)", duration,
           isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration >= ca.MIN_DURATION_S)
    server = s5._get(starting, "scene_server")
    layers = s5.expected_layers(result)
    r.item(f"scene server ready, {layers} layers, vision encoder on GPU; scene admitted",
           {"scene_server": server, "scene_problem": s5._get(starting, "scene_problem")},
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


def _what_ran(r: s5.Reading, starting: Any, ca: Any) -> dict[str, Any]:
    """The run's own statement of what it was; returns the facts (empty when they cannot be read)."""
    decided = s5._get(starting, "chat_admission")
    facts = s5._get(decided, "facts")
    state = s5._get(decided, "state")
    r.item("the starting line states the decision of a validation run and what the run was",
           {"state": state, "criteria": s5._get(decided, "criteria"), "facts": isinstance(facts, dict)},
           state == "validation_run" and s5._get(decided, "criteria") == ca.CRITERIA_ID and isinstance(facts, dict))
    if not isinstance(facts, dict):
        return {}
    selection = {key: facts.get(key, s5.MISSING) for key in ("features", "stream_profile", "device_artifacts")}
    r.item("core monitoring with scene analysis and chat, no face recognition, the substream, the reference files",
           selection, selection == {"features": list(ca.QUALIFIED_FEATURES), "stream_profile": ca.QUALIFIED_STREAM,
                                    "device_artifacts": False})
    from sentinel.adapters import RESOURCE_PROFILES, accepted_profile_problem
    from sentinel.scene.models import DEFAULT_SCENE_MODEL_SET

    profile_id, model_set = facts.get("profile_id"), facts.get("model_set")
    problem = accepted_profile_problem(profile_id, RESOURCE_PROFILES) if isinstance(profile_id, str) else "not stated"
    r.item("an accepted scene resource profile, and the scene model set this reading knows the llama.cpp commit of",
           {"profile_id": profile_id if profile_id is not None else s5.MISSING,
            "model_set": model_set if model_set is not None else s5.MISSING, "problem": problem},
           problem is None and model_set == DEFAULT_SCENE_MODEL_SET)
    platform = facts.get("platform")
    r.item("the device as it reports itself: its model, its L4T release and its kernel",
           platform if isinstance(platform, dict) else s5.MISSING,
           isinstance(platform, dict) and all(isinstance(platform.get(key), str) and platform.get(key)
                                              for key in ("device_model", "l4t", "kernel")))
    identity = facts.get("code_identity")
    try:
        mine = ca.code_identity()
    except OSError:
        mine = None
    r.item("the build that ran is this checkout: the SHA-256 of the runtime's own files is the same",
           {"run": identity if identity is not None else s5.MISSING, "this_checkout": mine if mine else s5.MISSING},
           isinstance(identity, str) and bool(ca.HEX64.fullmatch(identity)) and identity == mine)
    return facts


def _gate(r: s5.Reading, last: Any, result: Any, ca: Any) -> dict[str, Any]:
    gate = s5._get(last, "components", "chat", "gate")
    counters = s5._get(gate, "counters")
    samples = alpha_check._counter(counters, "samples")
    unreadable = alpha_check._counter(counters, "unreadable")
    duration = s5._get(result, "parameters", "duration_s")
    value = {"samples": samples, "unreadable": unreadable, "closed": alpha_check._counter(counters, "closed"),
             "cancel_requests": alpha_check._counter(counters, "cancel_requests")}
    r.item(f"chat's pressure gate sampled through the run (at least {ca.MIN_GATE_SAMPLE_SHARE:g} of its seconds) "
           "and every sample was readable", value,
           isinstance(samples, int) and isinstance(duration, (int, float)) and not isinstance(duration, bool)
           and samples >= ca.MIN_GATE_SAMPLE_SHARE * duration and unreadable == 0)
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
    attempted = (sum(totals.get(key, 0) for key in ("attempted", "delivered", "failed", "ambiguous"))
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
            cases.append({"id": case, "kind": kind, "boot": boot, "source": entered, "problem": problem})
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
        "stored_reports": len(cases) - unmatched}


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
    return type(value) in (int, float) and math.isfinite(value)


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
    return {**facts, "cancelled_for_a_scene_job": sum(x.get("reason") == alpha_check.CANCELLED_FOR_SCENE
                                                      for x in cancelled),
            "final_capture_window_after_readiness_s": [round(earliest - ready, 3), round(latest - ready, 3)]}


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


def read(run_dir: Path, *, load: Path | None = None, launch: Path | None = None,
         database: Path | None = None) -> tuple[s5.Reading, dict[str, Any]]:
    """The reading of one qualification run, and the numbers a record would carry (complete only when it passed).
    ``database``: a copy of the run's incident store kept elsewhere; without it, the run's own (STORE)."""
    ca = _admission()
    r = s5.Reading()
    result = s5._load(run_dir / "result.json")
    starting = alpha_check._starting(run_dir)
    captures = alpha_check._captures(run_dir, result)
    last = captures[-1][1] if captures else s5.MISSING
    _execution(r, result, _launch(launch if launch is not None else run_dir.parent / "launch.txt"), starting,
               captures, ca)
    facts = _what_ran(r, starting, ca)
    alpha_check._memory(r, run_dir, result)
    alpha_check._scene_deadlines(r, last)
    waits = alpha_check._chat_delay(r, last)
    asked_all = alpha_check._jsonl(load if load is not None else run_dir / "chat-load.jsonl")
    asked = [] if asked_all is s5.MISSING else [x for x in asked_all if "state" in x]
    worker = alpha_check._cancellation(r, last, asked)
    answered = alpha_check._answers(r, asked_all, asked)
    r.item(f"at least {ca.MIN_ANSWERED} questions answered by the model (owner criteria)",
           len(answered) if asked_all is not s5.MISSING else s5.MISSING, len(answered) >= ca.MIN_ANSWERED)
    alpha_check._monitoring(r, last)
    fps_min = _rates(r, captures, ca)
    gate = _gate(r, last, result, ca)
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
        if isinstance(s.get("t_mono"), (int, float)) and isinstance(s.get("pressure_bytes"), int)]
    steady = [p for t, p in pressures if isinstance(ready, float) and t - ready >= alpha_check.STEADY_FROM_S]
    scene_count, incident_count = _incident_interruptions(r, result, captures, asked_all)
    lane = s5._get(last, "components", "scene", "lane")
    lost = _enrichment_losses(r, lane, worker)
    unmatched, store = _stored_reports(r, run_dir, database, starting, last, lane)
    measured = {
        "duration_s": s5._get(result, "parameters", "duration_s"), "guard_status": s5._get(result, "status"),
        "steady_max_bytes": max(steady) if steady else None,
        "peak_bytes": max(p for _, p in pressures) if pressures else None,
        "scene_deadline_missed": lane.get("deadline_missed", 0) if isinstance(lane, dict) else None,
        # work lost on the way to the scene worker, and cases whose report is not in the store: 0 in a pass
        "scene_enrichment_skipped": None if lost is None or unmatched is None else lost + unmatched,
        "chat_delay_max_ms": s5._get(waits, "max_ever_ms"), "chat_grace_ms": s5._get(waits, "grace_ms"),
        # of the load's questions that ended before the final capture (None: the load is not bound to the run):
        # ended for a scene job, and of those at least this many for an incident (None: not shown)
        "questions_answered": len(answered), "questions_cancelled_for_scene": scene_count,
        "questions_cancelled_for_incident": incident_count,
        "signals_lost": s5._get(last, "components", "incidents", "signals_dropped"),
        "detector_failures": s5._get(last, "frames", "failed"),
        "gate_samples": gate["samples"], "gate_unreadable": gate["unreadable"],
        "processed_fps_min": fps_min, "deliveries_attempted": attempted,
    }
    measured = {key: (None if value is s5.MISSING else value) for key, value in measured.items()}
    boot = s5._get(starting, "chat_admission", "boot_id")  # the runtime's own statement of its boot
    return r, {"facts": facts, "measured": measured, "boot_id": boot if isinstance(boot, str) else None,
               "run_dir": run_dir.parent.name if run_dir.name == "guard" else run_dir.name,
               "incident_store": store}  # None when it could not be read: such a reading is never eligible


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
    files = sorted(path for path in run_dir.iterdir() if path.is_file() and (
        path.name in ("result.json", "guard.jsonl", "run.jsonl", "chat-load.jsonl", "viewer.jsonl")
        or re.fullmatch(r"status-[A-Za-z0-9_-]{1,40}\.json", path.name)))
    extra = [path for path in (load, launch if launch is not None else run_dir.parent / "launch.txt")
             if path is not None and path.is_file() and path not in files]
    return [(path.name, _sha256(path)) for path in [*files, *extra]]


def record_text(numbers: dict[str, Any], evidence: tuple[tuple[str, str], ...]) -> str:
    """The entry ``scene/chat_qualifications.py`` takes, printed PENDING and without a decision: as printed it admits
    nothing. Only for the default scene model set, whose llama.cpp commit this checkout pins."""
    from sentinel.adapters import RESOURCE_PROFILES
    from sentinel.scene.models import LFM3_LLAMA_CPP_COMMIT

    facts, measured = numbers["facts"], numbers["measured"]
    profile = RESOURCE_PROFILES[facts["profile_id"]]
    platform = facts["platform"]
    rid = "chatqual-" + re.sub(r"[^a-z0-9]+", "-", str(numbers["run_dir"]).lower()).strip("-")
    lines = [
        f'    "{rid}": ChatQualification(',
        f'        qualification_id="{rid}",',
        "        status=QualificationStatus.PENDING,  # QUALIFIED only by the maintainer's own commit, with the decision",
        f'        code_identity="{facts["code_identity"]}",',
        '        tested_commit="",  # the full commit the tested package was built from (its VERSION: package_commit)',
        f'        profile_id="{facts["profile_id"]}",',
        f'        model_set="{facts["model_set"]}",',
        f'        llm_sha256="{profile.llm.sha256}",',
        f'        mmproj_sha256="{profile.mmproj.sha256}",',
        f'        llama_commit="{LFM3_LLAMA_CPP_COMMIT}",',
        f'        platform=PlatformFacts({platform["device_model"]!r}, {platform["l4t"]!r}, {platform["kernel"]!r}),',
        "        criteria_passed=True,  # the reading's own verdict: every item PASS",
        f'        run_dir="{numbers["run_dir"]}",',
        f'        boot_id="{numbers["boot_id"] or ""}",',
        "        evidence_sha256=(" + ", ".join(f'("{name}", "{digest}")' for name, digest in evidence) + "),",
        *[f"        {key}={value!r}," for key, value in measured.items()],
        '        decision="",  # the maintainer\'s decision, by its number and date',
        "    ),",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read a chat qualification run's saved evidence (it admits nothing).")
    commands = parser.add_subparsers(dest="command", required=True)
    reader = commands.add_parser("read")
    reader.add_argument("run_dir", type=Path, help="the guard's folder of the launch (<records>/obs-.../guard)")
    reader.add_argument("--load", type=Path, help="alpha_load's chat-load.jsonl, when it is not in RUN_DIR")
    reader.add_argument("--launch", type=Path, help="the launcher's launch.txt, when it is not one folder up")
    reader.add_argument("--database", type=Path, help="a copy of the run's incident store, when the run's own "
                                                      "(db/sentinel.db beside RUN_DIR) is not there")
    reader.add_argument("--core", type=Path, help="a core-monitoring launch's guard folder, for the difference")
    reader.add_argument("--out", type=Path, help="write the report here (a new file; never overwritten)")
    args = parser.parse_args(argv)
    if args.out is not None and (args.out.exists() or args.out.is_symlink()):
        print(f"chat-qualification: refused: {args.out} exists (a report is never overwritten)", file=sys.stderr)
        return 2
    reading, numbers = read(args.run_dir, load=args.load, launch=args.launch, database=args.database)
    if args.core is not None:
        describe_against_core(reading, args.run_dir, args.core)
    print("\n".join(reading.lines))
    ca = _admission()
    sums = evidence_sums(args.run_dir, args.load, args.launch) if args.run_dir.is_dir() else []
    if args.out is not None:
        report = {"schema": REPORT_SCHEMA, "criteria": ca.CRITERIA_ID, "eligible": reading.ok,
                  "lines": reading.lines, "numbers": numbers, "evidence_sha256": sums, "scope": ca.SCOPE}
        with args.out.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=1, sort_keys=True, default=lambda o: None)
            handle.write("\n")
        print(f"report written: {args.out} (SHA-256 {_sha256(args.out)})")
    if not reading.ok:
        print(f"chat-qualification: not eligible ({ca.CRITERIA_ID}); nothing is admitted, and nothing here can admit")
        return 1
    print(f"chat-qualification: eligible for the maintainer's review ({ca.CRITERIA_ID}). This admits nothing: a "
          "record enters a build only by the maintainer's own commit to scene/chat_qualifications.py")
    if args.out is None:
        print("(write the report with --out to have its checksum and the record's text printed)")
        return 0
    sums_text = "".join(f"{digest}  {name}\n" for name, digest in sums)
    evidence = ((ca.REPORT_NAME, _sha256(args.out)), ("SHA256SUMS", hashlib.sha256(sums_text.encode()).hexdigest()))
    print("The record, as the registry takes it (PENDING and without a decision: as printed it admits nothing):")
    print(record_text(numbers, evidence))
    return 0


if __name__ == "__main__":
    sys.exit(main())
