"""Beta.2 fix16: the predeclared reading of a chat qualification run (benchmarks/runner/chat_qualify.py).

The run folder is made by the real runtime (tests/support/chat_runs.build_run: DemoRuntime, a threaded scene worker,
chat in its validation run, one question held until a synthetic incident's scene job ends it) over thirty simulated minutes, with the
guard's files as step5_guard writes them, the four status captures the launcher's qualification run asks for, the
question load as alpha_load records it, and the launcher's own record beside it. What the simulation cannot give is
set by the test and said here: the processed frame rate (the simulation steps twice a second), and the starting
line's statement of what the run was. SYNTHETIC throughout: it shows the reading, and is evidence of nothing.

Shown: a sound run passes every item, and the record the reading prints admits nothing as printed (PENDING, no
decision) and admits exactly that run once a maintainer's status, commit and decision are in it; every item fails or
is MISSING when its evidence says so; a run shaped like the one of 21 December 2026 (425 s, 25 answers, no question
ended for a scene job) is not eligible, with the cancellation MISSING, never passed; nothing is written into the
run's folder and a report is never overwritten.

Beta.2 fix17 (the review of 23 December 2026; both findings were first shown failing against the reading as it was).
The run is now in the launcher's own layout, with its incident store beside the guard's folder, and its case is a
real one: the person walks into a restricted zone while a question runs, and the rule, the incident service, the
scene worker and the store do the rest. Finding 1: a case whose scene model failed, or whose report never reached
the store, cannot qualify, and neither can a missing, linked, corrupt, unsettled, changing or other run's store; one
case without a report and another with two is not two cases with reports; the whole observation is left exactly as it
was. Finding 2: the run of the review (somebody's own question ended by the incident; one of the load's ended by a
periodic check before the final status capture and another after it) is not eligible and is credited nothing; a
question at the final capture is refused, one after it left out; chat's accepted questions must be exactly the
load's; and a genuine incident with the load's normal startup refusals passes. Eligible runs print PENDING only.
"""

from __future__ import annotations

import importlib
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
from chat_runs import Trial, Visit, build_run, reseal

from sentinel.scene import chat_admission as ca

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks" / "runner"
PROFILE = "step4cand-lfm3cap-20261028T174508Z"
PLATFORM = {"device_model": "NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super", "l4t": "36.4.7",
            "kernel": "5.15.148-tegra"}
BOOT = "1b4460d8-15de-478e-9d16-93769eb5b2e1"
CAPTURES = ((120.0, "steady"), (600.0, "c10"), (1200.0, "c20"), (1790.0, "end"))  # start.sh --chat-qualification
A, B = "sub_core_chat", "main_face_chat"  # the build's two setups (scene.chat_admission.CHAT_PROFILES)
COMMIT = "c" * 40  # SYNTHETIC: the commit a tested package's VERSION would name


def launch_text(setup: str = A) -> str:
    """The launcher's own record of a qualification run of ``setup`` (start.sh), as it stands when the run has
    ended: START typed five seconds before the folder was made."""
    launched = "core,chat" if setup == A else "core,face,chat"
    readiness = ca.CHAT_PROFILES[setup].qualification_readiness
    return ("kind=live_observation_validates_nothing\nhistory=validation\nprepared_utc=2026-12-24T09:59:40Z\n"
            "camera_start_typed_utc=2026-12-24T09:59:55Z\npackage=sentinel-personal-beta-949da67-modxxxxxxx-r10\n"
            f"features_configured={launched}\nfeatures_launched={launched}\n"
            f"guard_readiness_required={readiness}\non_device_admission_evidence=pending\nchat_mode=validation\n"
            f"chat_setup={setup}\npackage_commit={COMMIT}\nchat_qualification_run=requested\n"
            "chat_qualification_run_s=1800\nguard_swap_rule=strict\n"
            f"enrollment={'not_used' if setup == A else 'unchanged'}\n")


LAUNCH = launch_text(A)


@pytest.fixture(scope="module")
def mods():
    sys.path.insert(0, str(RUNNERS))
    try:
        yield type("Mods", (), {"load": importlib.import_module("alpha_load"),
                                "guard": importlib.import_module("step5_guard"),
                                "qualify": importlib.import_module("chat_qualify")})
    finally:
        sys.path.remove(str(RUNNERS))


def facts(setup: str = A) -> dict[str, Any]:
    chosen = ca.CHAT_PROFILES[setup]
    return {"features": list(chosen.features), "stream_profile": chosen.stream_profile, "profile_id": PROFILE,
            "model_set": "lfm3-vl", "device_artifacts": False, "code_identity": ca.code_identity(),
            "platform": dict(PLATFORM), "options": list(chosen.options), "notification_channels": 0,
            "face": None if chosen.face is None else chosen.face.record(), "settings": []}


def edit_json(path: Path, change, *, sealed: bool = True) -> None:
    """Change one JSON file of a run. A status capture is then sealed again in the guard's record (as if the guard
    had saved that file: tests/support/chat_runs.reseal), so that a test changes one reading and nothing else;
    ``sealed=False`` leaves the guard's record as it was, for the tests of the seal itself."""
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document))
    if sealed and path.name.startswith("status-"):
        reseal(path.parent)


def restate(mods, guard_dir: Path, change) -> None:
    """Change the starting line's startup, in the run's own output and in the guard's reading of it."""
    lines = (guard_dir / "run.jsonl").read_text().splitlines()
    first = json.loads(lines[0])
    change(first["startup"])
    (guard_dir / "run.jsonl").write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
    edit_json(guard_dir / "result.json",
              lambda result: result.update(run_output=mods.guard.read_run_output(guard_dir / "run.jsonl")))


def every_status(guard_dir: Path, change) -> None:
    for path in sorted(guard_dir.glob("status-*.json")):
        edit_json(path, change)


def trial_run(mods, root: Path, **script: Any) -> Path:
    """<records>/obs-20261224T100000Z/{launch.txt, db/sentinel.db, guard/...}: a qualification run in the launcher's
    own layout (start.sh: the guard's folder, and the run's --data-dir beside it). The person walks into the
    restricted zone while a question runs: a real case, its frame to the scene worker, its report in the store."""
    obs = root / "obs-20261224T100000Z"
    (obs / "db").mkdir(parents=True)
    trial = Trial(obs / "db" / "sentinel.db", boot_id=BOOT, **script)
    built = build_run(mods, root, fps=2.0, duration=1800.0, captures_at=CAPTURES, trial=trial)
    guard_dir = obs / "guard"
    built.rename(guard_dir)
    (obs / "launch.txt").write_text(launch_text(trial.setup))
    # the run states which setup it was and what it was (tests/support/chat_runs.trial_facts), for this checkout
    assert json.loads((guard_dir / "run.jsonl").read_text().splitlines()[0])["startup"]["chat_admission"]["facts"] \
        == facts(trial.setup)
    # SET BY THE TEST: the simulation steps twice a second; a device's processed rate is what a capture would hold
    every_status(guard_dir, lambda status: status["rates"].update(processed_fps=14.7, captured_fps=15.0))
    return obs


@pytest.fixture(scope="module")
def made(mods, tmp_path_factory) -> Path:
    """A sound qualification run: one case, opened while a question ran, with its scene report stored."""
    return trial_run(mods, tmp_path_factory.mktemp("qualification"))


@pytest.fixture(scope="module")
def made_b(mods, tmp_path_factory) -> Path:
    """A sound qualification run of setup B: the main stream, face recognition in its validation run with the
    head-window stage's settings and track-once retention, one enrollment, and the same case and load."""
    return trial_run(mods, tmp_path_factory.mktemp("qualification-b"), setup=B)


@pytest.fixture(scope="module")
def made_model_failed(mods, tmp_path_factory) -> Path:
    """The same run, but the scene model's request failed for the case's job."""
    return trial_run(mods, tmp_path_factory.mktemp("model-failed"), model_fails=True)


@pytest.fixture(scope="module")
def made_annotations_refused(mods, tmp_path_factory) -> Path:
    """The same run, but the store took no annotation: the report was made and never stored."""
    return trial_run(mods, tmp_path_factory.mktemp("annotations-refused"), annotations_refused=True)


@pytest.fixture(scope="module")
def made_two_cases(mods, tmp_path_factory) -> Path:
    """A sound run with two cases: the restricted entry that ended a question, and later a dwell at the desk."""
    return trial_run(mods, tmp_path_factory.mktemp("two-cases"),
                     visits=(Visit(42.5, 46.5), Visit(600.5, 606.5, "desk")))


@pytest.fixture(scope="module")
def made_mixed(mods, tmp_path_factory) -> Path:
    """The run of the review's finding 2, made by the real runtime. Somebody asks a question of their own at 46 s
    and walks into the doorway: the case ends THAT question. The load's question of 60 s is ended by a periodic
    scene check after its grace, and so is its question of 1,794 s, after the final status capture (1,790 s). The
    load was left asking until the run's end. What the 1,790 s capture then holds: two questions ended for a scene
    job, one for an incident, one for a periodic check."""
    return trial_run(mods, tmp_path_factory.mktemp("mixed"), manual_at=(46.0,), visits=(Visit(46.5, 50.5),),
                     held_at=(60.0, 1794.0), load_for_s=None)


@pytest.fixture(scope="module")
def made_periodic_only(mods, tmp_path_factory) -> Path:
    """A case opens while no question runs (its report is stored), and the load's question of 60 s is ended by a
    periodic scene check: no incident ever interrupted a question."""
    return trial_run(mods, tmp_path_factory.mktemp("periodic-only"), visits=(Visit(100.5, 104.5),), held_at=(60.0,))


@pytest.fixture(scope="module")
def made_started_early(mods, tmp_path_factory) -> Path:
    """The sound run as the supervised trial is run: the load was started before the guard, and its first five
    questions were refused by a page whose runtime was still starting."""
    return trial_run(mods, tmp_path_factory.mktemp("started-early"), startup_refusals=5)


def fresh(made: Path, tmp_path: Path) -> Path:
    copy = tmp_path / made.name
    shutil.copytree(made, copy)
    return copy


@pytest.fixture
def run(made: Path, tmp_path: Path) -> Path:
    return fresh(made, tmp_path)


def lines(mods, obs: Path, **options) -> tuple[bool, str]:
    reading, _ = mods.qualify.read(obs / "guard", **{"setup": A, **options})
    return reading.ok, "\n".join(reading.lines)


def line_for(text: str, start: str) -> str:
    found = [line for line in text.splitlines() if start in line]
    assert len(found) == 1, (start, found)
    return found[0]


def listing(folder: Path) -> list[tuple[str, int]]:
    return sorted((str(path.relative_to(folder)), path.stat().st_size) for path in folder.rglob("*") if path.is_file())


@pytest.mark.parametrize(("group","name","value"), [
    ("worker", "image_not_retained", 1),
    ("worker", "image_not_retained", False),
    ("lane", "enrichment_replaced", 1),
    ("lane", "enrichment_frame_gone", 1),
    ("lane", "enrichment_skipped_paused", 1),
    ("lane", "enrichment_skipped", 1),
    ("lane", "submit_failed", 1),
    ("lane", "submitted_enrichment", 0),
    ("lane", "submitted_enrichment", True),
])
def test_missing_incident_work_denies_qualification(mods, run, group, name, value):
    edit_json(run / "guard/status-end.json", lambda s: s["components"]["scene"][group].update({name: value}))
    result, facts = mods.qualify.read(run / "guard", setup=A)
    assert not result.ok
    assert facts["measured"]["scene_enrichment_skipped"] != 0


def test_pre_submission_count_is_explicit_in_capture_and_required(mods, run):
    path = run / "guard/status-end.json"
    assert json.loads(path.read_text())["components"]["scene"]["lane"]["enrichment_frame_gone"] == 0
    edit_json(path, lambda s: s["components"]["scene"]["lane"].pop("enrichment_frame_gone"))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "incident source frames").startswith("MISSING ")


def test_periodic_cancellation_alone_cannot_qualify_chat(mods, run: Path) -> None:
    def periodic_only(capture: dict) -> None:
        worker = capture["components"]["scene"]["worker"]
        worker.pop("side_preempted_for_incident", None)
        worker["side_preempted_after_grace"] = worker["side_preempted"]

    every_status(run / "guard", periodic_only)
    ok, text = lines(mods, run)
    assert line_for(text, "cancellation verified").startswith("PASS ")
    assert not ok
    assert line_for(text, "incident interruption").startswith("MISSING ")


@pytest.mark.parametrize("count", [False, True, -1, 1.5, 2, "1", None])
def test_bad_or_unmatched_incident_counts_cannot_qualify_chat(mods, run: Path, count) -> None:
    edit_json(run / "guard/status-end.json",
              lambda s: s["components"]["scene"]["worker"].update(side_preempted_for_incident=count))
    assert not lines(mods, run)[0]


def test_a_cancellation_outside_the_load_cannot_cover_a_periodic_scan(mods, run: Path) -> None:
    edit_json(run / "guard/status-end.json",
              lambda s: s["components"]["scene"]["worker"].update(side_preempted=2, side_preempted_after_grace=1))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "incident interruption").startswith("MISSING ")


def test_a_duplicate_cancelled_question_is_not_a_second_interruption(mods, run: Path) -> None:
    load = run / "guard/chat-load.jsonl"
    records = load.read_text().splitlines()
    cancel = next(index for index, row in enumerate(records) if json.loads(row).get("state") == "cancelled")
    load.write_text("\n".join([*records[:cancel + 1], records[cancel], *records[cancel + 1:]]) + "\n")
    ok, text = lines(mods, run)
    item = line_for(text, "the question load is this run's own")
    assert not ok and item.startswith("FAIL ") and "repeated, out of order or overlap" in item
    assert line_for(text, "incident interruption").startswith("MISSING ")  # and no count is made from it


def test_one_event_cannot_count_as_both_periodic_and_incident(mods, run: Path) -> None:
    edit_json(run / "guard/status-end.json",
              lambda s: s["components"]["scene"]["worker"].update(side_preempted_after_grace=1))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "incident interruption").startswith("FAIL ")


def test_mixed_cancellations_count_only_the_guaranteed_incident(mods) -> None:
    """Three questions ended for a scene job, one of them after a periodic check's grace; the load saw two of the
    three cancelled: at least one of its two was an incident's, and no more than that is claimed."""
    reading = mods.qualify.s5.Reading()
    result, captures, load = evidence(mods, [asked(10.0, "cancelled"), asked(16.0, "cancelled"), asked(22.0)],
                                      worker=(3, 2, 1), accepted=3, cancelled=3)
    assert mods.qualify._incident_interruptions(reading, result, captures, load) == (2, 1)
    assert reading.ok


def test_a_sound_run_passes_every_item_and_nothing_is_written_into_its_folder(mods, run: Path, tmp_path: Path,
                                                                             capsys) -> None:
    before = listing(run)
    ok, text = lines(mods, run)
    judged = [line for line in text.splitlines() if not line.startswith("DESCRIPTIVE")]
    assert ok and judged and all(line.startswith("PASS ") for line in judged), text
    assert len(judged) >= 30
    assert "DESCRIPTIVE the gate's closing, cancelling and re-admission under pressure" in text  # said, never passed
    report = tmp_path / "chat-qualification.json"
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--out", str(report)]) == 0
    out = capsys.readouterr().out
    assert "chat-qualification: eligible for the maintainer's review (chat-core-v2). This admits nothing" in out
    assert "ChatQualification(" not in out  # a reading prints no record: that needs its second reading and the audit
    assert listing(run) == before  # the run's folder is read, never written
    document = json.loads(report.read_text())
    assert document["schema"] == "sentinel-chat-qualification-report/2" and document["eligible"] is True
    assert (document["criteria"], document["numbers"]["setup"], document["scope"]) == (
        "chat-core-v2", A, ca.SETUP_A.scope)
    assert {name for name, _ in document["evidence_sha256"]} >= {
        "result.json", "guard.jsonl", "run.jsonl", "chat-load.jsonl", "status-end.json", "launch.txt"}
    # which reader made it is in the report: this checkout's own program files, by checksum
    assert document["numbers"]["reader"] == [[name, mods.qualify._sha256(RUNNERS / name)]
                                             for name in ("chat_qualify.py", "alpha_check.py", "step5_check.py")]
    assert document["numbers"]["tested_commit"] == COMMIT and document["numbers"]["stream_size"] == [640, 480]
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--out", str(report)]) == 2  # never overwritten
    assert "refused" in capsys.readouterr().err and json.loads(report.read_text()) == document


def audited(mods, report: Path, **changes: Any) -> dict[str, Any]:
    """SYNTHETIC: what the independent audit (kept outside this checkout) writes when it holds nothing of a report."""
    numbers = json.loads(report.read_text())["numbers"]
    return {"schema": mods.qualify.AUDIT_SCHEMA, "hold": [], "setup": numbers["setup"], "run_dir": numbers["run_dir"],
            "qualification_report_sha256": mods.qualify._sha256(report), "second_reading": "byte-identical",
            "runtime_fingerprint": numbers["facts"]["code_identity"], **changes}


def recorded(mods, obs: Path, tmp_path: Path, capsys, setup: str = A) -> tuple[str, Path, Path, Path]:
    """Two readings of one run and the audit's result, then the record the reading prints from them."""
    first, second, audit = (tmp_path / name for name in ("first.json", "second.json", "audit.json"))
    for report in (first, second):
        assert mods.qualify.main(["read", str(obs / "guard"), "--setup", setup, "--out", str(report)]) == 0
    assert first.read_bytes() == second.read_bytes()  # the reading is deterministic
    audit.write_text(json.dumps(audited(mods, first)))
    capsys.readouterr()
    assert mods.qualify.main(["record", str(first), "--second-reading", str(second), "--audit", str(audit)]) == 0
    out = capsys.readouterr().out
    return out[out.index("    \"chatqual-"):], first, second, audit


def printed(text: str) -> tuple[str, ca.ChatQualification]:
    names = {"ChatQualification": ca.ChatQualification, "QualificationStatus": ca.QualificationStatus,
             "PlatformFacts": ca.PlatformFacts}
    (rid, record), = eval("{" + text + "}", names).items()  # noqa: S307 - the reading's own output, in this test only
    return rid, record


def test_the_printed_record_admits_nothing_as_printed_and_exactly_this_run_once_a_maintainer_completes_it(
        mods, run: Path, tmp_path: Path, capsys) -> None:
    import dataclasses

    text, first, second, audit = recorded(mods, run, tmp_path, capsys)
    assert "status=QualificationStatus.PENDING" in text and 'decision=""' in text
    assert f'tested_commit="{COMMIT}"' in text  # from the launcher's own record of the tested package
    rid, record = printed(text)
    assert rid == "chatqual-obs-20261224t100000z" == record.qualification_id == ca.record_id_for(record.run_dir)
    assert dict(record.evidence_sha256) == {
        ca.REPORT_NAME: mods.qualify._sha256(first), ca.SECOND_READING_NAME: mods.qualify._sha256(second),
        ca.SUMS_NAME: dict(record.evidence_sha256)[ca.SUMS_NAME], ca.AUDIT_NAME: mods.qualify._sha256(audit)}
    assert record.boot_id == BOOT and record.duration_s == 1800.0 and record.questions_cancelled_for_scene >= 1
    assert record.questions_cancelled_for_incident == 1
    assert record.questions_answered >= ca.MIN_ANSWERED and record.processed_fps_min == 14.7
    # everything that says which setup it is for is written out, never left to a default
    for stated in ('profile="sub_core_chat"', "features=('core', 'scene', 'chat')", 'stream_profile="sub"',
                   "options=('feature_controls', 'live_preview')", 'criteria_id="chat-core-v2"', "limitations=("):
        assert stated in text, stated
    assert (record.profile, record.features, record.stream_profile, record.criteria_id, record.limitations) == (
        A, ca.SETUP_A.features, "sub", "chat-core-v2", (ca.SETUP_A.scope,))
    assert record.stream_size == (640, 480) and record.face_admission_id == "" and record.face_enrolled is None
    assert (record.guard_pressure_stop_bytes, record.swap_rule, record.load_every_s, record.feature_changes,
            record.workloads_running_captures) == (4_800_000_000, "strict", 6.0, 0, 4)
    assert record.load_span_s >= 1500.0 and [name for name, _, _ in record.captures] == ["steady", "c10", "c20", "end"]
    # as printed: no status, no decision. It admits nothing.
    assert "is pending, not qualified" in ca.record_problem(record)
    this_run = ca.RunFacts(ca.SETUP_A.features, "sub", PROFILE, "lfm3-vl", False, ca.PlatformFacts(**PLATFORM),
                           ca.code_identity(), options=ca.OPTIONS_MEASURED)
    assert not ca.decide(this_run, {rid: record}).supported
    # SYNTHETIC completion, as a maintainer's commit would make it: then it admits exactly the run that was read
    approved = dataclasses.replace(record, status=ca.QualificationStatus.QUALIFIED,
                                   decision="SYNTHETIC: a test's stand-in for a maintainer's decision")
    assert ca.record_problem(approved) is None
    assert ca.decide(this_run, {rid: approved}).supported
    assert not ca.decide(dataclasses.replace(this_run, code_identity="0" * 64), {rid: approved}).supported
    # and never the other setup's run: a record of setup A's evidence is setup A's
    that_setup = dataclasses.replace(this_run, features=ca.SETUP_B.features, stream_profile="main_single",
                                     face=ca.MAIN_FACE)
    pending = ca.decide(that_setup, {rid: approved})
    assert not pending.supported and (pending.profile, pending.difference) == (B, "no_record_for_setup")


@pytest.mark.parametrize("why", ["different", "the same file", "audit holds", "audit of another report",
                                 "audit of another setup", "audit of another run", "audit without the second reading",
                                 "audit of another build", "not an audit", "not eligible"])
def test_no_record_is_printed_without_two_identical_readings_and_an_audit_that_agrees(mods, run: Path, tmp_path: Path,
                                                                                    capsys, why: str) -> None:
    """Two independent reports and one audit must agree. The reading proposes a record only when they do, and then
    PENDING only: a second reading that differs, a reading given twice, or an audit that holds something, names
    another report, run, setup or build, or was made without the second reading prints no record at all."""
    first, second, audit = (tmp_path / name for name in ("first.json", "second.json", "audit.json"))
    if why == "not eligible":
        (run / "guard/status-end.json").write_text((run / "guard/status-end.json").read_text().replace(
            '"deadline_missed": 0', '"deadline_missed": 2'))
        edit_json(run / "guard/status-end.json", lambda s: s["components"]["scene"]["lane"].update(deadline_missed=2))
    for report in (first, second):
        assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--out", str(report)]) == (
            1 if why == "not eligible" else 0)
    document = audited(mods, first)
    if why == "different":
        second.write_text(second.read_text().replace('"eligible": true', '"eligible": true '))
    change = {"audit holds": {"hold": ["Evidence file mismatch"]}, "audit of another report":
              {"qualification_report_sha256": "0" * 64}, "audit of another setup": {"setup": B},
              "audit of another run": {"run_dir": "obs-20261225T100000Z"},
              "audit without the second reading": {"second_reading": "not supplied"},
              "audit of another build": {"runtime_fingerprint": "0" * 64},
              "not an audit": {"schema": "sentinel-chat-qualification-audit/1"}}.get(why, {})
    audit.write_text(json.dumps({**document, **change}))
    capsys.readouterr()
    command = ["record", str(first), "--second-reading", str(first if why == "the same file" else second),
               "--audit", str(audit)]
    assert mods.qualify.main(command) == 1
    said = capsys.readouterr()
    assert "ChatQualification(" not in said.out and "PENDING" not in said.out
    assert "chat-qualification: no record:" in said.err and "nothing here can admit" in said.err


def drop_cancellation(run: Path) -> None:
    load = run / "guard" / "chat-load.jsonl"
    kept = [line for line in load.read_text().splitlines() if json.loads(line).get("state") != "cancelled"]
    load.write_text("\n".join(kept) + "\n")

    def no_preemption(status: dict) -> None:
        worker = status["components"]["scene"]["worker"]
        for key in ("side_preempted", "side_preempted_after_grace"):
            worker.pop(key, None)

    every_status(run / "guard", no_preemption)


@pytest.mark.parametrize(("change", "item", "label"), [
    (lambda mods, run: edit_json(run / "guard/result.json", lambda r: r["parameters"].update(duration_s=1799.0)),
     "the run lasted at least 1800 s", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/result.json", lambda r: r.update(status="guard_stop")),
     "supervision status and runtime exit", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/result.json", lambda r: r["readiness"].update(required="core")),
     "the guard required this setup's qualification readiness", "FAIL"),
    (lambda mods, run: (run / "launch.txt").unlink(), "the launcher's own record", "MISSING"),
    (lambda mods, run: (run / "launch.txt").write_text(LAUNCH.replace("history=validation", "history=monitoring")),
     "the launcher's own record", "FAIL"),
    (lambda mods, run: (run / "launch.txt").write_text(LAUNCH.replace("chat_qualification_run=requested\n", "")),
     "the launcher's own record", "MISSING"),  # a line that is not there is missing evidence, never contrary
    (lambda mods, run: (run / "launch.txt").write_text(LAUNCH.replace("guard_swap_rule=strict",
                                                                      "guard_swap_rule=one_page_in_supervised_core_trial")),
     "the launcher's own record", "FAIL"),
    (lambda mods, run: (run / "guard/status-end.json").rename(run / "guard/status-late.json"),
     "status captures, the last named end", "MISSING"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s.pop("chat_admission")),
     "the run states that it was a validation run of exactly the setup", "MISSING"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"].update(state="supported")),
     "the run states that it was a validation run of exactly the setup", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        features=["core", "face", "scene", "chat"])), "the run is the setup exactly", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        device_artifacts=True)), "the run is the setup exactly", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        profile_id="provisional-demo-20261003T085010Z")), "an accepted scene resource profile", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        model_set="lfm2.5-vl")), "an accepted scene resource profile", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"]["platform"].update(
        l4t=None)), "the device as it reports itself", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        code_identity="0" * 64)), "the build that ran is this checkout", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        code_identity=None)), "the build that ran is this checkout", "MISSING"),
    (lambda mods, run: drop_cancellation(run), "cancellation verified", "MISSING"),
    (lambda mods, run: (run / "guard/chat-load.jsonl").unlink(), "real answers", "MISSING"),
    (lambda mods, run: every_status(run / "guard", lambda s: s["rates"].update(processed_fps=13.4)),
     "processed frame rate at every capture", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-c10.json", lambda s: s["rates"].update(processed_fps=None)),
     "processed frame rate at every capture", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-end.json",
                                 lambda s: s["components"]["chat"]["gate"]["counters"].update(unreadable=1)),
     "chat's pressure gate sampled through the run", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-end.json",
                                 lambda s: s["components"]["chat"]["gate"]["counters"].update(samples=900)),
     "chat's pressure gate sampled through the run", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-end.json", lambda s: s["delivery"]["totals"].update(attempted=1)),
     "nothing left the device", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-end.json", lambda s: s["delivery"]["totals"].update(delivered=1)),
     "nothing left the device", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-end.json",
                                 lambda s: s["components"]["scene"]["lane"].update(deadline_missed=1)),
     "scene deadlines", "FAIL"),
    (lambda mods, run: edit_json(run / "guard/status-end.json",
                                 lambda s: s["components"]["incidents"].update(signals_dropped=1)),
     "monitoring kept first", "FAIL"),
])
def test_each_item_fails_or_is_missing_when_its_evidence_says_so(mods, run: Path, change, item: str,
                                                                 label: str) -> None:
    change(mods, run)
    ok, text = lines(mods, run)
    assert not ok and line_for(text, item).startswith(label + " "), line_for(text, item)
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A]) == 1


def test_a_peak_above_the_limit_fails_and_fewer_answers_than_asked_for_fail(mods, run: Path) -> None:
    guard_dir = run / "guard"
    samples = [json.loads(line) for line in (guard_dir / "guard.jsonl").read_text().splitlines()]
    samples[len(samples) // 2]["pressure_bytes"] = 5_400_000_001
    (guard_dir / "guard.jsonl").write_text("".join(json.dumps(sample) + "\n" for sample in samples))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "memory: steady samples").startswith("FAIL ")
    load = guard_dir / "chat-load.jsonl"
    kept, answered = [], 0
    for line in load.read_text().splitlines():
        answered += json.loads(line).get("state") == "answered"
        if json.loads(line).get("state") != "answered" or answered <= 99:
            kept.append(line)
    load.write_text("\n".join(kept) + "\n")
    _, text = lines(mods, run)
    assert line_for(text, "at least 100 questions answered").startswith("FAIL ")


def test_a_run_shaped_like_the_one_of_21_december_is_a_baseline_not_a_qualification(mods, run: Path, capsys) -> None:
    """425 s, 25 accepted questions all answered, no question ended for a scene job, on another build: not eligible,
    with the cancellation MISSING (never exercised is never passed)."""
    guard_dir = run / "guard"
    edit_json(guard_dir / "result.json", lambda r: r["parameters"].update(duration_s=425.0))
    drop_cancellation(run)
    load = guard_dir / "chat-load.jsonl"
    kept, answered = [], 0
    for line in load.read_text().splitlines():
        answered += json.loads(line).get("state") == "answered"
        if json.loads(line).get("state") != "answered" or answered <= 25:
            kept.append(line)
    load.write_text("\n".join(kept) + "\n")
    restate(mods, guard_dir, lambda s: s["chat_admission"]["facts"].update(code_identity="a2" * 32))  # another build
    (run / "launch.txt").write_text(LAUNCH.replace("chat_qualification_run=requested\nchat_qualification_run_s=1800\n", "")
                                    .replace("chat_mode=validation\n", ""))
    ok, text = lines(mods, run)
    assert not ok
    assert line_for(text, "cancellation verified").startswith("MISSING ")
    assert line_for(text, "the run lasted at least 1800 s").startswith("FAIL ")
    assert line_for(text, "at least 100 questions answered").startswith("FAIL ")
    assert line_for(text, "the build that ran is this checkout").startswith("FAIL ")
    assert line_for(text, "the launcher's own record").startswith("MISSING ")  # an ordinary launch says none of it
    assert line_for(text, "real answers").startswith("PASS ")  # what it did show, it showed
    assert mods.qualify.main(["read", str(guard_dir), "--setup", A]) == 1
    out = capsys.readouterr().out
    assert "chat-qualification: not eligible (chat-core-v2); nothing is admitted" in out and "ChatQualification(" not in out


def test_the_comparison_with_a_core_launch_is_described_and_never_judged(mods, run: Path, tmp_path: Path, capsys) -> None:
    core = tmp_path / "core" / "guard"
    shutil.copytree(run / "guard", core)
    every_status(core, lambda status: status["rates"].update(processed_fps=14.9))
    edit_json(core / "result.json", lambda r: r["guard"].update(peak_pressure_bytes=2_450_000_000))
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--core", str(core)]) == 0
    out = capsys.readouterr().out
    described = line_for(out, "measured difference, with chat less core")
    assert described.startswith("DESCRIPTIVE ") and '"processed_fps_min": -0.2' in described.replace("-0.19999999999999929", "-0.2")
    every_status(core, lambda status: status["rates"].update(processed_fps=30.0))  # a far better core changes nothing
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--core", str(core)]) == 0


# ---------------------------------------------------------------- beta.2 fix17, finding 1: the stored scene reports
#
# The review of 23 December 2026: the reading took a SUBMITTED job for a stored report. The lane counts a job when the
# worker takes it; whether the model then answered, and whether the answer reached the case in SQLite, was never
# read. Each run below is made by the real runtime, with one thing wrong, and differs from the sound run in nothing a
# status counter of that reading shows.


def store_of(obs: Path) -> Path:
    return obs / "db" / "sentinel.db"


def rows(obs: Path, query: str) -> list[tuple]:
    connection = sqlite3.connect(store_of(obs).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        return connection.execute(query).fetchall()
    finally:
        connection.close()


def edit_store(obs: Path, *changes: Any) -> None:
    """A test's stand-in for what a faulty run would have left in its store: changed (a statement, or a function
    given the connection), then closed, nothing beside it but the lock file the run left."""
    path = store_of(obs)
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        for change in changes:
            change(connection) if callable(change) else connection.execute(change)
    finally:
        connection.close()
    assert sorted(item.name for item in path.parent.iterdir()) == ["sentinel.db", "sentinel.db.lock"]


def another_frame(connection: sqlite3.Connection) -> None:
    """The stored report names the frame after the one the case opened on."""
    (payload,), = connection.execute("SELECT payload FROM incident_annotations").fetchall()
    document = json.loads(payload)
    document["source"]["frame_seq"] += 1
    connection.execute("UPDATE incident_annotations SET payload = ?", (json.dumps(document),))


AGAIN = ("INSERT INTO incident_annotations (evidence_id, incident_id, kind, status, producer, producer_revision, "
         "applicability, observed_utc, recorded_utc, payload) SELECT replace(evidence_id, '.observed', '-2.observed'), "
         "incident_id, kind, status, producer, producer_revision, applicability, observed_utc, recorded_utc, payload "
         "FROM incident_annotations")
SKIPPED_TOO = ("INSERT INTO incident_annotations (evidence_id, incident_id, kind, status, producer, "
               "producer_revision, applicability, observed_utc, recorded_utc, payload) SELECT "
               "replace(evidence_id, '.observed', '-0.unavailable.late'), incident_id, 'scene.job_skipped', "
               "'unavailable', producer, producer_revision, 'expired', observed_utc, recorded_utc, '{}' "
               "FROM incident_annotations")


def verdict(mods, obs: Path, tmp_path: Path, capsys) -> dict[str, Any]:
    """The reading by read() and by the command, with a report asked for."""
    ok, text = lines(mods, obs)
    report = tmp_path / f"report-{len(list(tmp_path.glob('report-*.json')))}.json"
    capsys.readouterr()
    code = mods.qualify.main(["read", str(obs / "guard"), "--setup", A, "--out", str(report)])
    out = capsys.readouterr().out
    return {"ok": ok, "text": text, "exit": code, "out": out, "report": json.loads(report.read_text())}


def refused(said: dict[str, Any]) -> None:
    """Not eligible, by read() and by the command: a nonzero exit, eligible false in the report, and no record."""
    assert said["ok"] is False, "the reading called this run eligible"
    assert said["exit"] == 1 and said["report"]["eligible"] is False
    assert "chat-qualification: not eligible (chat-core-v2); nothing is admitted" in said["out"]
    assert "ChatQualification(" not in said["out"] and "PENDING" not in said["out"]


def manifest(folder: Path) -> list[tuple]:
    """Every file and folder under ``folder``: its name, kind, size, permissions, time of last change and, for a
    file, its SHA-256. A file made and removed again changes its folder's time."""
    import hashlib

    out = []
    for path in sorted([folder, *folder.rglob("*")]):
        status = path.lstat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() and not path.is_symlink() else None
        out.append((str(path.relative_to(folder)), status.st_mode, None if path.is_dir() else status.st_size,
                    status.st_mtime_ns, digest))
    return out


def test_the_sound_run_stored_one_case_with_its_opening_and_its_scene_report(made: Path) -> None:
    """The fixture itself: what the runtime left is a real case, not a stand-in (SYNTHETIC people and text)."""
    (case, kind, boot), = rows(made, "SELECT incident_id, kind, last_boot_id FROM incidents")
    assert kind == "zone.restricted_entry" and boot == BOOT
    assert rows(made, "SELECT outcome, incident_id FROM observations ORDER BY rowid") == [
        ("created", case), ("ended_noted", case)]
    (opening,), = rows(made, "SELECT payload FROM incident_evidence WHERE phase = 'entered'")
    (stored, status, report), = rows(made, "SELECT incident_id, status, payload FROM incident_annotations "
                                           "WHERE kind = 'scene.report'")
    assert (stored, status) == (case, "observed")
    assert json.loads(report)["source"] == json.loads(opening)["last_source"]  # the case's own frame, no other
    worker = json.loads((made / "guard/status-end.json").read_text())["components"]["scene"]["worker"]
    assert worker["side_preempted_for_incident"] == 1 and worker["side_preempted"] == 1


def test_a_case_whose_scene_model_failed_cannot_qualify(mods, made_model_failed: Path, tmp_path: Path,
                                                        capsys) -> None:
    obs = fresh(made_model_failed, tmp_path)
    # what the run left: the job was submitted and counted, nothing was lost on the way, and the model failed
    lane = json.loads((obs / "guard/status-end.json").read_text())["components"]["scene"]["lane"]
    assert lane["submitted_enrichment"] == 1 and lane["enrichment_frame_gone"] == 0
    assert rows(obs, "SELECT kind, status FROM incident_annotations") == [("scene.report", "error")]
    said = verdict(mods, obs, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "scene report in the run's incident store").startswith("FAIL ")


def test_a_case_whose_scene_report_never_reached_the_store_cannot_qualify(mods, made_annotations_refused: Path,
                                                                           tmp_path: Path, capsys) -> None:
    obs = fresh(made_annotations_refused, tmp_path)
    lane = json.loads((obs / "guard/status-end.json").read_text())["components"]["scene"]["lane"]
    assert lane["submitted_enrichment"] == 1 and lane["enrichment_frame_gone"] == 0
    assert rows(obs, "SELECT count(*) FROM incidents") == [(1,)]
    assert rows(obs, "SELECT count(*) FROM incident_annotations") == [(0,)]
    said = verdict(mods, obs, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "scene report in the run's incident store").startswith("FAIL ")


def test_a_run_without_its_incident_store_cannot_qualify(mods, run: Path, tmp_path: Path, capsys) -> None:
    shutil.rmtree(run / "db")
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "scene report in the run's incident store").startswith("MISSING ")


def test_totals_cannot_hide_a_missing_report_on_one_case_and_two_on_another(mods, made_two_cases: Path,
                                                                           tmp_path: Path, capsys) -> None:
    obs = fresh(made_two_cases, tmp_path)
    (first,), (second,) = rows(obs, "SELECT incident_id FROM incidents ORDER BY rowid")
    edit_store(obs, f"UPDATE incident_annotations SET incident_id = '{second}' WHERE incident_id = '{first}'")
    # two cases, two submitted jobs, two observed reports: every total agrees
    assert rows(obs, "SELECT count(*) FROM incidents") == [(2,)]
    assert rows(obs, "SELECT count(*) FROM incident_annotations WHERE kind='scene.report' AND status='observed'") \
        == [(2,)]
    said = verdict(mods, obs, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "scene report in the run's incident store").startswith("FAIL ")


@pytest.mark.parametrize(("change", "problem"), [
    ("DELETE FROM incident_annotations", "no scene report"),
    (AGAIN, "more than one scene report or skipped job"),
    (SKIPPED_TOO, "more than one scene report or skipped job"),
    ("UPDATE incident_annotations SET status = 'timeout', evidence_id = replace(evidence_id, 'observed', 'timeout')",
     "its scene job failed or timed out"),
    ("UPDATE incident_annotations SET kind = 'scene.job_skipped', status = 'unavailable'",
     "its scene job was skipped"),
    ("UPDATE incident_annotations SET evidence_id = evidence_id || '.late'",
     "its scene report arrived after the job's deadline"),
    (another_frame, "its scene report is about another frame than the one the case opened on"),
    ("UPDATE incident_annotations SET payload = replace(payload, incident_id, 'inc-of-another-case')",
     "its scene report's record is not that of an observed report for this case"),
    ("UPDATE incident_annotations SET payload = 'not json'",
     "its scene report's record is not that of an observed report for this case"),
    ("UPDATE observations SET outcome = 'joined' WHERE outcome = 'created'", "no opening observation"),
    ("INSERT INTO observations SELECT observation_id || '.again', incident_id, outcome, recorded_utc "
     "FROM observations WHERE outcome = 'created'", "more than one opening observation"),
    ("DELETE FROM incident_evidence WHERE phase = 'entered'",
     "its opening observation has not exactly one entry of the case's kind as evidence"),
    ("UPDATE incident_evidence SET payload = '{}' WHERE phase = 'entered'",
     "its opening evidence does not name the frame it was observed on"),
    ("UPDATE incidents SET last_boot_id = '00000000-0000-4000-8000-000000000000'", "of another boot than the run's"),
])
def test_a_case_without_exactly_one_opening_and_one_observed_report_cannot_qualify(mods, run: Path, tmp_path: Path,
                                                                                  capsys, change, problem) -> None:
    edit_store(run, change)
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    item = line_for(said["text"], "scene report in the run's incident store")
    assert item.startswith("FAIL ") and f'"{problem}": 1' in item, item
    assert said["report"]["numbers"]["measured"]["scene_enrichment_skipped"] != 0


def test_the_cases_must_be_the_runs_own_and_as_many_as_the_jobs_the_lane_counted(mods, run: Path) -> None:
    edit_json(run / "guard/status-end.json",
              lambda s: s["incidents"]["recent"][0].update(incident_id="inc-20261224T100043Z-0123456789ab"))
    ok, text = lines(mods, run)
    assert not ok and "not the cases the run's last status capture listed" in line_for(
        text, "scene report in the run's incident store")


@pytest.mark.parametrize(("where", "change", "problem"), [
    (("components", "scene", "lane"), {"submitted_enrichment": 2},
     "as many scene jobs submitted for cases as there are cases: not so"),
    (("components", "incidents"), {"annotation_problem": "annotate_failed:OperationalError"},
     "the runtime reported an annotation that was not stored"),
    (("components", "incidents", "recording", "totals"), {"annotations_lost": 1},
     "the runtime reported an annotation that was not stored"),
])
def test_a_complete_store_does_not_cover_counters_that_say_otherwise(mods, run: Path, where, change,
                                                                    problem) -> None:
    def changed(status: dict) -> None:
        for key in where:
            status = status[key]
        status.update(change)

    edit_json(run / "guard/status-end.json", changed)
    ok, text = lines(mods, run)
    item = line_for(text, "scene report in the run's incident store")
    assert not ok and item.startswith("FAIL ") and problem in item


def test_a_store_without_a_zone_case_shows_nothing_and_is_missing_never_passed(mods, run: Path, tmp_path: Path,
                                                                              capsys) -> None:
    edit_store(run, "DELETE FROM incident_annotations", "DELETE FROM incident_evidence",
               "DELETE FROM incident_transitions", "DELETE FROM observations", "DELETE FROM incidents")
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "scene report in the run's incident store").startswith("MISSING ")


def garbage(store: Path) -> None:
    store.write_bytes(b"this is not a database " * 400)


def cut_short(store: Path) -> None:
    store.write_bytes(store.read_bytes()[:5000])  # the first page whole, the second cut


def linked(store: Path) -> None:
    kept = store.parent.parent / "elsewhere.db"
    store.rename(kept)
    store.symlink_to(kept)


def folder_linked(store: Path) -> None:
    kept = store.parent.parent / "elsewhere"
    store.parent.rename(kept)
    store.parent.symlink_to(kept, target_is_directory=True)


def a_folder(store: Path) -> None:
    store.unlink()
    store.mkdir()


def older_schema(store: Path) -> None:
    connection = sqlite3.connect(store, isolation_level=None)
    connection.execute("PRAGMA user_version = 4")
    connection.close()


def orphaned(store: Path) -> None:
    connection = sqlite3.connect(store, isolation_level=None)  # foreign keys are not enforced on this connection
    connection.execute("UPDATE incident_annotations SET incident_id = 'inc-that-is-not-here'")
    connection.close()


@pytest.mark.parametrize(("change", "problem"), [
    (garbage, "not a readable SQLite database of this build"),
    (cut_short, "the incident store"),  # SQLite's own check or its refusal to read it, whichever it meets first
    (linked, "the incident store, or its folder, is a link"),
    (folder_linked, "the incident store, or its folder, is a link"),
    (a_folder, "the incident store is not a file"),
    (older_schema, "the incident store is of another schema than this build's"),
    (orphaned, "the incident store holds rows of a case that it does not hold"),
    (lambda store: store.with_name("sentinel.db-wal").write_bytes(b"frames that were never merged"),
     "not settled: a -wal file beside the store holds what the database file does not"),
    (lambda store: store.with_name("sentinel.db-journal").write_bytes(b"a transaction that never ended"),
     "not settled: a -journal file beside the store holds what the database file does not"),
    (lambda store: store.with_name("sentinel.db-wal").symlink_to(store), "not settled: a -wal file"),
])
def test_an_invalid_or_unsettled_store_fails_and_is_left_exactly_as_it_was(mods, run: Path, tmp_path: Path, capsys,
                                                                         change, problem) -> None:
    change(store_of(run))
    before = manifest(run)
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    item = line_for(said["text"], "scene report in the run's incident store")
    assert item.startswith("FAIL ") and problem in item, item
    assert said["report"]["numbers"]["incident_store"] is None
    assert said["report"]["numbers"]["measured"]["scene_enrichment_skipped"] is None
    assert manifest(run) == before  # nothing merged, repaired, created or removed


def test_an_empty_log_left_beside_a_closed_store_is_nothing_unmerged(mods, run: Path) -> None:
    store_of(run).with_name("sentinel.db-wal").write_bytes(b"")
    before = manifest(run)
    assert lines(mods, run)[0] and manifest(run) == before


def test_a_store_that_changes_while_it_is_read_is_not_a_snapshot(mods, run: Path, tmp_path: Path, capsys,
                                                               monkeypatch) -> None:
    store, opened = store_of(run), sqlite3.connect

    def while_a_writer_is_at_work(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = opened(*args, **kwargs)
        with store.open("ab") as handle:  # another process appends a page while the reading holds the file open
            handle.write(b"\0" * 4096)
        return connection

    monkeypatch.setattr(mods.qualify.sqlite3, "connect", while_a_writer_is_at_work)
    ok, text = lines(mods, run)
    monkeypatch.undo()
    item = line_for(text, "scene report in the run's incident store")
    assert not ok and item.startswith("FAIL ") and "the incident store changed while it was read" in item


def test_a_named_copy_of_the_store_is_read_only_where_the_runs_own_is_not_another_file(mods, run: Path,
                                                                                    tmp_path: Path, capsys) -> None:
    copy = tmp_path / "kept" / "sentinel.db"
    copy.parent.mkdir()
    shutil.copy2(store_of(run), copy)
    # the run's own store is there, and the one named is another file: two stores, and none is chosen
    reading, numbers = mods.qualify.read(run / "guard", setup=A, database=copy)
    item = line_for("\n".join(reading.lines), "scene report in the run's incident store")
    assert not reading.ok and item.startswith("FAIL ") and "two incident stores" in item
    assert numbers["incident_store"] is None
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--database", str(copy)]) == 1
    assert "two incident stores" in capsys.readouterr().out
    # the run's own store named itself: one store
    assert mods.qualify.read(run / "guard", setup=A, database=store_of(run))[0].ok
    # the run's folder was copied without its store, which is kept elsewhere: that copy is read, and says its name
    shutil.rmtree(run / "db")
    reading, numbers = mods.qualify.read(run / "guard", setup=A, database=copy)
    assert reading.ok and numbers["incident_store"]["name"] == "sentinel.db"
    assert numbers["incident_store"]["sha256"] == mods.qualify._sha256(copy)
    assert mods.qualify.main(["read", str(run / "guard"), "--setup", A, "--database", str(copy)]) == 0
    assert not mods.qualify.read(run / "guard", setup=A, database=tmp_path / "kept" / "none.db")[0].ok  # named, and not there


def test_two_cases_each_with_its_own_report_pass_and_the_report_names_the_store(mods, made_two_cases: Path,
                                                                              tmp_path: Path, capsys) -> None:
    obs = fresh(made_two_cases, tmp_path)
    assert rows(obs, "SELECT kind FROM incidents ORDER BY rowid") == [("zone.restricted_entry",), ("zone.dwell",)]
    assert rows(obs, "SELECT count(*), count(DISTINCT incident_id) FROM incident_annotations WHERE "
                     "kind = 'scene.report' AND status = 'observed'") == [(2, 2)]
    before = manifest(obs)
    said = verdict(mods, obs, tmp_path, capsys)
    judged = [line for line in said["text"].splitlines() if not line.startswith("DESCRIPTIVE")]
    assert said["ok"] and all(line.startswith("PASS ") for line in judged), said["text"]
    assert said["exit"] == 0 and said["report"]["eligible"] is True
    store = said["report"]["numbers"]["incident_store"]
    assert store == {"name": "db/sentinel.db", "sha256": mods.qualify._sha256(store_of(obs)),
                     "bytes": store_of(obs).stat().st_size, "zone_cases": 2, "stored_reports": 2}
    measured = said["report"]["numbers"]["measured"]
    # one of the two cases ended a question; the other came while none ran
    assert measured["questions_cancelled_for_incident"] == 1 and measured["scene_enrichment_skipped"] == 0
    assert "eligible for the maintainer's review (chat-core-v2)" in said["out"]
    assert "ChatQualification(" not in said["out"] and "QualificationStatus.QUALIFIED" not in said["out"]
    assert manifest(obs) == before


def test_the_reading_leaves_the_whole_observation_as_it_was_and_binds_the_store_into_its_report(
        mods, run: Path, tmp_path: Path, capsys) -> None:
    before = manifest(run)
    assert [name for name, *_ in before if name.startswith("db")] == ["db", "db/sentinel.db", "db/sentinel.db.lock"]
    said = verdict(mods, run, tmp_path, capsys)
    assert said["ok"] and said["exit"] == 0
    assert manifest(run) == before  # no log, index or journal made beside the store; no time of change moved
    document = said["report"]
    store = document["numbers"]["incident_store"]
    assert store["sha256"] == mods.qualify._sha256(store_of(run)) and (store["zone_cases"], store["stored_reports"]) \
        == (1, 1)
    # what reads the evidence list finds it as before: bare file names of the guard's folder and the launcher's
    # record, the store not among them (it is in a folder of its own, and the report names it apart)
    names = [name for name, _ in document["evidence_sha256"]]
    assert all(Path(name).name == name for name in names) and not any("sentinel.db" in name for name in names)
    assert set(names) >= {"launch.txt", "result.json", "run.jsonl", "guard.jsonl", "status-end.json",
                          "chat-load.jsonl"}
    text = json.dumps(document)
    # numbers and fixed labels only: no case's ID, no report's words, no frame's identity
    (case,), = rows(run, "SELECT incident_id FROM incidents")
    assert "A synthetic report." not in text and case not in text and not re.search(r"run-[0-9a-f]{32}", text)
    assert "ChatQualification(" not in said["out"]  # a reading prints no record (the record command does)


# ---------------------------------------------------------------- beta.2 fix17, finding 2: the load's interruption
#
# The review of 23 December 2026: the reading subtracted the worker's periodic count at the final status capture
# (1,790 s) from every cancelled question in the load's record, whenever it was asked. A question ended by a periodic
# check AFTER that capture is in the load and not in the count it was set against, so it was credited as an
# incident's; and nothing showed that the question an incident did end was the load's and not somebody's own.


READY = 7000.0  # the synthetic evidence below: the guard's clock at readiness, 60 s after the launch
SCENE = "a scene job is waiting: monitoring comes first"


def asked(t: float, state: str = "answered", *, post: int = 202, took: float = 1.5, reason: str | None = None,
          **changes: Any) -> dict[str, Any]:
    """A question of the load's record, asked ``t`` s after readiness: the times and labels alpha_load writes."""
    at = READY + t
    return {"asked_mono_s": at, "kind": "long", "http_status": 200 if post == 202 else post, "state": state,
            "reason": SCENE if state == "cancelled" and reason is None else reason, "post_status": post,
            "accepted_mono_s": round(at + 0.012, 3) if post == 202 else None,
            "ended_mono_s": round(at + (took if post == 202 else 0.012), 3), **changes}


def evidence(mods, questions: list[dict[str, Any]], *, worker: tuple[int, int, int] = (1, 1, 0),
             accepted: Any = ..., cancelled: Any = ..., late_s: float = 0.104, age_s: float = 0.0,
             started: float = -30.0, end: dict[str, Any] | None = None) -> tuple[dict, list, list]:
    """SYNTHETIC evidence for the reading's own arithmetic, in the forms the guard, the status page and alpha_load
    write: the guard's result with the launcher's four captures, the four status documents (all with the same
    counts: the worker's total, incident and periodic; chat's accepted and cancelled), and the load's record.
    ``accepted`` and ``cancelled`` default to the load's own before the final capture."""
    edge = READY + 1790.0 + late_s - age_s - 1.0  # where the final capture's window begins
    before = [x for x in questions if x.get("post_status") == 202 and isinstance(x.get("ended_mono_s"), float)
              and x["ended_mono_s"] < edge]
    counters = {"accepted": len(before) if accepted is ... else accepted,
                "cancelled": sum(x.get("state") == "cancelled" for x in before) if cancelled is ... else cancelled,
                "answered": sum(x.get("state") == "answered" for x in before)}
    status = {"runtime": {"status_age_s": age_s}, "components": {
        "scene": {"worker": {"side_preempted": worker[0], "side_preempted_for_incident": worker[1],
                             "side_preempted_after_grace": worker[2]}},
        "chat": {"counters": counters}}}
    result = {"child": {"ready_mono_s": READY, "ready_after_s": 60.0},
              "captures": [{"name": name, "at_s": at, "status": "saved", "taken_after_launch_s": 60.0 + at + late_s}
                           for at, name in CAPTURES]}
    captures = [(name, json.loads(json.dumps(status))) for _, name in CAPTURES]
    record = [{"event": "started", "mono_s": READY + started, "every_s": 6.0}, *questions]
    return result, captures, record if end is None else [*record, end]


def said_of(mods, result: dict, captures: list, record: list) -> tuple[str, dict[str, Any]]:
    """("ok", numbers) or (the problem's words, its numbers), from the reading's own arithmetic."""
    try:
        return "ok", mods.qualify.load_interruptions(result, captures, record)
    except mods.qualify.LoadProblem as problem:
        return problem.label, {**problem.facts, "missing": problem.missing}


def load_lines(obs: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (obs / "guard/chat-load.jsonl").read_text().splitlines()]


def write_load(obs: Path, records: list[dict[str, Any]]) -> None:
    (obs / "guard/chat-load.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))


def counted(obs: Path, capture: str = "end") -> dict[str, Any]:
    status = json.loads((obs / f"guard/status-{capture}.json").read_text())
    worker, chat = status["components"]["scene"]["worker"], status["components"]["chat"]["counters"]
    return {"ended": worker.get("side_preempted", 0), "for_an_incident": worker.get("side_preempted_for_incident", 0),
            "after_grace": worker.get("side_preempted_after_grace", 0), "accepted": chat.get("accepted", 0)}


def ready_of(obs: Path) -> float:
    return json.loads((obs / "guard/result.json").read_text())["child"]["ready_mono_s"]


def test_the_reviews_mixed_case_is_not_eligible_and_no_interruption_is_credited(mods, made_mixed: Path,
                                                                             tmp_path: Path, capsys) -> None:
    obs = fresh(made_mixed, tmp_path)
    ready = ready_of(obs)
    # What the run left. The final capture: two questions ended for a scene job, one of them for an incident.
    assert counted(obs) == {"ended": 2, "for_an_incident": 1, "after_grace": 1, "accepted": 298}
    # The load: two cancelled questions, asked 60 s and 1,794 s after readiness; the second after that capture.
    cancelled = [(x["asked_mono_s"] - ready, x["ended_mono_s"] - ready) for x in load_lines(obs)
                 if x.get("state") == "cancelled"]
    assert cancelled == [(60.0, 62.0), (1794.0, 1798.0)]
    # It asked 297 of the 298 questions chat had accepted by then: the other one was somebody's own, and it is
    # the one the incident ended (the case's own time lies in no question of the load's).
    assert sum(x.get("post_status") == 202 and x["asked_mono_s"] - ready < 1790 for x in load_lines(obs)) == 297
    said = verdict(mods, obs, tmp_path, capsys)
    refused(said)
    measured = said["report"]["numbers"]["measured"]
    assert measured["questions_cancelled_for_incident"] is None  # not 1, and not 0: nothing is established
    assert line_for(said["text"], "incident interruption").startswith("MISSING ")
    item = line_for(said["text"], "the question load is this run's own")
    assert item.startswith("FAIL ") and "chat accepted questions that the load did not ask" in item
    assert '"chat": 298' in item and '"load": 297' in item


def test_a_question_ended_by_a_periodic_check_is_never_an_incidents(mods, made_periodic_only: Path, tmp_path: Path,
                                                                    capsys) -> None:
    obs = fresh(made_periodic_only, tmp_path)
    assert counted(obs) == {"ended": 1, "for_an_incident": 0, "after_grace": 1, "accepted": 250}
    said = verdict(mods, obs, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "cancellation verified").startswith("PASS ")  # a scene job did end a question
    assert line_for(said["text"], "scene report in the run's incident store").startswith("PASS ")
    assert line_for(said["text"], "the question load is this run's own").startswith("PASS ")
    assert line_for(said["text"], "incident interruption").startswith("MISSING ")
    assert said["report"]["numbers"]["measured"]["questions_cancelled_for_incident"] is None


def test_a_genuine_incident_with_the_loads_normal_startup_refusals_is_eligible(mods, made_started_early: Path,
                                                                             tmp_path: Path, capsys) -> None:
    obs = fresh(made_started_early, tmp_path)
    ready, records = ready_of(obs), load_lines(obs)
    early = [x for x in records if "state" in x and x["asked_mono_s"] < ready]
    assert len(early) == 5 and all((x["post_status"], x["state"], x["accepted_mono_s"]) == (503, "unavailable", None)
                                   for x in early)
    assert records[0]["event"] == "started" and records[0]["mono_s"] < ready - 30  # the page answered while starting
    assert records[-1] == {"event": "stopped_asking", "mono_s": ready + 1506.0}  # --for-s 1500 from the first accepted
    said = verdict(mods, obs, tmp_path, capsys)
    judged = [line for line in said["text"].splitlines() if not line.startswith("DESCRIPTIVE")]
    assert said["ok"] and all(line.startswith("PASS ") for line in judged), said["text"]
    assert said["exit"] == 0 and said["report"]["eligible"] is True
    measured = said["report"]["numbers"]["measured"]
    assert (measured["questions_cancelled_for_incident"], measured["questions_cancelled_for_scene"]) == (1, 1)
    assert "eligible for the maintainer's review (chat-core-v2)" in said["out"]
    assert "ChatQualification(" not in said["out"] and "QualificationStatus.QUALIFIED" not in said["out"]


def test_somebody_elses_question_in_the_run_cannot_be_told_from_the_loads(mods, run: Path, tmp_path: Path,
                                                                        capsys) -> None:
    """The sound run, but chat had accepted one question more than the load asked: whose question the incident
    ended is then not known, whatever the counts say."""
    every_status(run / "guard", lambda s: s["components"]["chat"]["counters"].update(
        accepted=s["components"]["chat"]["counters"]["accepted"] + 1))
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    item = line_for(said["text"], "the question load is this run's own")
    assert item.startswith("FAIL ") and "chat accepted questions that the load did not ask" in item
    assert line_for(said["text"], "incident interruption").startswith("MISSING ")
    assert said["report"]["numbers"]["measured"]["questions_cancelled_for_incident"] is None


# ---- the reading's own arithmetic, on synthetic evidence in the tools' forms (no runtime: every number is chosen)


def test_the_fetch_limit_the_window_allows_is_the_guards_own(mods) -> None:
    assert mods.qualify.CAPTURE_FETCH_S == mods.guard.STATUS_TIMEOUT_S
    assert mods.qualify.QUALIFY_CAPTURES == CAPTURES and mods.qualify.ACCEPTED == 202
    start = (RUNNERS.parents[1] / "packaging/beta-install/start.sh").read_text()
    assert "QUALIFY_CAPTURES=(--status-at 120:steady --status-at 600:c10 --status-at 1200:c20 --status-at 1790:end)" \
        in start


def test_the_reviews_numbers_credit_nothing_even_with_no_question_of_somebody_elses(mods) -> None:
    """The subtraction by itself, apart from whose question the incident ended: one of the load's questions ended
    by a periodic check before the final capture, a second by one at 1,795 s, and a 1,790 s snapshot of one
    incident, one periodic, two in all. Only the first is set against that snapshot: one less one."""
    questions = [asked(6.0), asked(60.0, "cancelled", took=2.0), asked(66.0),
                 asked(1793.5, "cancelled", took=1.5), asked(1799.5)]  # the second ended at 1,795.0 s
    result, captures, record = evidence(mods, questions, worker=(2, 1, 1))
    label, numbers = said_of(mods, result, captures, record)
    assert label == "ok" and numbers["cancelled_for_a_scene_job"] == 1 and numbers["asked_after_the_final_capture"] == 2
    assert numbers["accepted"] == {"chat": 3, "load": 3}
    assert numbers["final_capture_window_after_readiness_s"] == [1789.104, 1793.104]
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (1, None)
    assert not reading.ok and line_for("\n".join(reading.lines), "incident interruption").startswith("MISSING ")
    # what the reading did until fix17: both cancelled questions against the one periodic check of the snapshot
    assert sum(x["state"] == "cancelled" for x in questions) - 1 == 1


def test_a_real_interruption_among_periodic_ones_is_a_lower_bound_and_passes(mods) -> None:
    questions = [asked(6.0 * n, "cancelled" if n in (4, 9, 15) else "answered") for n in range(1, 251)]
    result, captures, record = evidence(mods, questions, worker=(3, 1, 2),
                                        end={"event": "stopped_asking", "mono_s": READY + 1506.0})
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (3, 1)
    assert reading.ok and all(line.startswith("PASS ") for line in reading.lines)


@pytest.mark.parametrize(("questions", "problem"), [
    # ended inside the window: was it cancelled before the snapshot, or after?
    ([asked(1786.0, "cancelled", took=3.5)], "was being accepted, or was still running"),
    # accepted before the window and ended after it
    ([asked(1786.0, "cancelled", took=9.0)], "was being accepted, or was still running"),
    ([asked(1786.0, took=9.0)], "was being accepted, or was still running"),  # whatever it ended as
    # asked inside the window: was its acceptance counted?
    ([asked(1791.0)], "was being accepted, or was still running"),
    # ended exactly where the window begins (1,790.104 s less the margin): not provably before
    ([asked(1787.604, took=1.5)], "was being accepted, or was still running"),
    # asked exactly where the window ends (the fetch limit and the margin after the capture's start)
    ([asked(1793.104)], "was being accepted, or was still running"),
])
def test_a_question_at_the_final_capture_is_refused_not_guessed_at(mods, questions, problem) -> None:
    result, captures, record = evidence(mods, [asked(6.0, "cancelled"), *questions], accepted=1, cancelled=1)
    label, _ = said_of(mods, result, captures, record)
    assert problem in label
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (None, None)
    assert not reading.ok


def test_questions_clear_of_the_final_capture_on_either_side_are_counted_or_left_out(mods) -> None:
    questions = [asked(6.0, "cancelled"),
                 asked(1787.6, took=1.5),  # ended a millisecond before the window: counted
                 asked(1790.0, "busy", post=429),  # refused in the window: never accepted, changes no count
                 asked(1793.106),  # asked a rounding step after the window: left out
                 asked(1799.2, "cancelled")]  # cancelled after the capture: never set against its counts
    result, captures, record = evidence(mods, questions)
    label, numbers = said_of(mods, result, captures, record)
    assert label == "ok" and numbers["accepted"] == {"chat": 2, "load": 2}
    assert numbers["cancelled_for_a_scene_job"] == 1 and numbers["asked_after_the_final_capture"] == 2
    # a status that says it is older moves the window's beginning back by as much: the same question is then at it
    result, captures, record = evidence(mods, questions, age_s=0.4)
    assert "was being accepted, or was still running" in said_of(mods, result, captures, record)[0]


def test_refusals_are_not_acceptances_and_an_accepted_question_that_ended_busy_is_one(mods) -> None:
    """Before readiness the page refuses (503: the runtime is starting); a question asked too soon is refused at
    once (429); a question that was accepted and could not start ends busy when followed (202, then busy)."""
    questions = [asked(-18.0, "unavailable", post=503, reason="the runtime is starting"),
                 asked(-12.0, "unavailable", post=503, reason="the runtime is starting"),
                 asked(-6.0, "unavailable", post=503, reason="the runtime is starting"),
                 asked(6.0), asked(12.0, "busy", post=429, reason="one question every 4 s"),
                 asked(18.0, "busy", took=5.5, reason="the scene model stayed busy; monitoring comes first"),
                 asked(24.0, "cancelled"), asked(30.0, "no_fresh_frame", post=409), asked(36.0, "unreadable", post=403)]
    result, captures, record = evidence(mods, questions)
    label, numbers = said_of(mods, result, captures, record)
    assert label == "ok" and numbers["accepted"] == {"chat": 3, "load": 3}  # 6 s, 18 s and 24 s
    assert numbers["cancelled_for_a_scene_job"] == 1
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (1, 1) and reading.ok
    # the same record read as if the refusal at once had been an acceptance: one more than chat counted
    record[5] = {**record[5], "post_status": 202, "accepted_mono_s": record[5]["asked_mono_s"]}
    label, numbers = said_of(mods, result, captures, record)
    assert "more accepted questions before the final capture than chat had counted" in label
    assert (numbers["accepted"], numbers["missing"]) == ({"chat": 3, "load": 4}, False)


@pytest.mark.parametrize(("accepted", "problem"), [
    (3, "chat accepted questions that the load did not ask"),
    (1, "the load records more accepted questions before the final capture than chat had counted"),
    (True, "a counter of a status capture is not a count"),
    (-1, "a counter of a status capture is not a count"),
    (2.0, "a counter of a status capture is not a count"),
    ("2", "a counter of a status capture is not a count"),
    (None, "a counter of a status capture is not a count"),
])
def test_chats_accepted_count_must_be_exactly_the_loads(mods, accepted, problem) -> None:
    result, captures, record = evidence(mods, [asked(6.0, "cancelled"), asked(12.0)], accepted=accepted)
    assert problem in said_of(mods, result, captures, record)[0]
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (None, None)
    text = "\n".join(reading.lines)
    assert line_for(text, "the question load is this run's own").startswith("FAIL ")
    assert line_for(text, "incident interruption").startswith("MISSING ")


def old_form(question: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in question.items() if key not in ("post_status", "accepted_mono_s",
                                                                        "ended_mono_s")}


@pytest.mark.parametrize(("change", "problem", "missing"), [
    (old_form, "does not say when each question was accepted and when it ended", True),  # an earlier alpha_load's
    (lambda q: {**q, "post_status": None, "accepted_mono_s": None, "ended_mono_s": None},
     "does not say when each question was accepted and when it ended", True),  # made without them: nulls
    (lambda q: {**q, "ended_mono_s": None}, "are not numbers", False),
    (lambda q: {**q, "post_status": True}, "are not numbers", False),
    (lambda q: {**q, "post_status": "202"}, "are not numbers", False),
    (lambda q: {**q, "ended_mono_s": float("nan")}, "are not numbers", False),
    (lambda q: {**q, "accepted_mono_s": float("inf")}, "are not numbers", False),
    (lambda q: {**q, "asked_mono_s": None}, "are not numbers", False),
    (lambda q: {**q, "accepted_mono_s": None}, "acceptance and the time of it disagree", False),
    (lambda q: {**q, "post_status": 429}, "acceptance and the time of it disagree", False),
    (lambda q: {**q, "ended_mono_s": q["asked_mono_s"] - 0.5}, "accepted or ended before it was asked", False),
    (lambda q: {**q, "accepted_mono_s": q["asked_mono_s"] - 0.5}, "accepted or ended before it was asked", False),
    (lambda q: {**q, "accepted_mono_s": q["ended_mono_s"] + 0.5}, "accepted or ended before it was asked", False),
    (lambda q: {key: value for key, value in q.items() if key != "state"}, "neither an event nor a question", False),
])
def test_a_question_without_its_times_or_with_impossible_ones_proves_nothing(mods, change, problem, missing) -> None:
    questions = [asked(6.0), change(asked(12.0, "cancelled")), asked(18.0)]
    result, captures, record = evidence(mods, questions, accepted=3, cancelled=1)
    label, numbers = said_of(mods, result, captures, record)
    assert problem in label and numbers["missing"] is missing
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (None, None)
    text = "\n".join(reading.lines)
    assert line_for(text, "the question load is this run's own").startswith("MISSING " if missing else "FAIL ")
    assert line_for(text, "incident interruption").startswith("MISSING ")


@pytest.mark.parametrize(("questions", "problem"), [
    ([asked(6.0, "cancelled"), asked(6.0, "cancelled")], "repeated, out of order or overlap"),  # the same one twice
    ([asked(12.0, "cancelled"), asked(6.0)], "repeated, out of order or overlap"),
    ([asked(6.0, "cancelled", took=8.0), asked(12.0)], "repeated, out of order or overlap"),  # asked while one ran
])
def test_the_record_must_be_one_clients_questions_in_order_and_one_at_a_time(mods, questions, problem) -> None:
    result, captures, record = evidence(mods, questions, accepted=2, cancelled=1)
    assert problem in said_of(mods, result, captures, record)[0]


@pytest.mark.parametrize(("record", "problem", "missing"), [
    (lambda r: r[1:], "does not begin with when its page first answered", False),
    (lambda r: [], "no record of the question load", True),
    (lambda r: [{"event": "page_never_answered"}], "does not begin with when its page first answered", False),
    (lambda r: [{**r[0], "mono_s": READY - 60.5}, *r[1:]], "first answered before this run was launched", False),
    (lambda r: [{**r[0], "mono_s": None}, *r[1:]], "does not begin with when its page first answered", False),
    (lambda r: [*r, {"event": "started", "mono_s": READY + 40.0}], "events other than its start and, last, its end",
     False),
    (lambda r: [r[0], {"event": "stopped_asking", "mono_s": READY + 3.0}, *r[1:]],
     "events other than its start and, last, its end", False),
    (lambda r: [*r, {"event": "stopped_asking", "mono_s": READY + 30.0}, {"event": "page_gone", "mono_s": READY + 50.0}],
     "events other than its start and, last, its end", False),
    (lambda r: [*r, {"event": "stopped_asking"}], "events other than its start and, last, its end", False),
    (lambda r: [*r, {"event": "stopped_asking", "mono_s": READY + 7.0}], "ends before its last question did", False),
])
def test_a_record_that_is_not_one_load_of_this_run_binds_nothing(mods, record, problem, missing) -> None:
    result, captures, sound = evidence(mods, [asked(6.0, "cancelled"), asked(12.0)])
    assert said_of(mods, result, captures, sound)[0] == "ok"
    label, numbers = said_of(mods, result, captures, record(sound))
    assert problem in label and numbers["missing"] is missing
    assert said_of(mods, result, captures, s5_missing(mods))[1]["missing"] is True  # no file at all


def s5_missing(mods) -> Any:
    return mods.qualify.s5.MISSING


@pytest.mark.parametrize(("change", "problem", "missing"), [
    (lambda r, c: r["captures"].pop(1), "are not the qualification run's four", True),
    (lambda r, c: r["captures"][0].update(name="start"), "are not the qualification run's four", False),
    (lambda r, c: r["captures"][3].update(at_s=1795.0), "are not the qualification run's four", False),
    (lambda r, c: r["captures"].reverse(), "are not the qualification run's four", False),
    (lambda r, c: c.pop(), "are not the qualification run's four", False),
    (lambda r, c: r["captures"][2].update(status="unavailable:URLError"), "was not saved", True),
    (lambda r, c: r["captures"][3].pop("taken_after_launch_s"), "was not saved, or its start was not recorded", True),
    # ten seconds after its offset (what the synthetic run said until fix17): not the schedule's capture
    (lambda r, c: r["captures"][3].update(taken_after_launch_s=70.0 + 1790.0), "not started at its offset", False),
    (lambda r, c: r["captures"][3].update(taken_after_launch_s=60.0 + 1790.0 + 1.01), "not started at its offset",
     False),
    # before its offset: the offset counted from the launch, say, and not from readiness
    (lambda r, c: r["captures"][0].update(taken_after_launch_s=120.0), "not started at its offset", False),
    (lambda r, c: r["child"].pop("ready_after_s"), "does not say when the run was ready on its clock", True),
    (lambda r, c: r["child"].update(ready_mono_s=None), "does not say when the run was ready on its clock", True),
    (lambda r, c: c[3][1]["runtime"].pop("status_age_s"), "does not say how old the runtime's counters were", True),
    (lambda r, c: c[3][1]["runtime"].update(status_age_s=None), "does not say how old the runtime's counters were",
     True),
    (lambda r, c: c[3][1]["runtime"].update(status_age_s=-0.3), "does not say how old the runtime's counters were",
     False),
    (lambda r, c: c[1][1]["components"]["chat"]["counters"].update(accepted=5),
     "one of chat's counters fell from one status capture to the next", False),
    (lambda r, c: c[3][1]["components"].pop("chat"), "a status capture has no such counters", True),
])
def test_the_four_captures_must_be_the_launchers_and_on_schedule(mods, change, problem, missing) -> None:
    result, captures, record = evidence(mods, [asked(6.0, "cancelled"), asked(12.0)])
    change(result, captures)
    label, numbers = said_of(mods, result, captures, record)
    assert problem in label and numbers["missing"] is missing, label


def test_a_capture_started_within_the_guards_own_step_after_its_offset_is_on_schedule(mods) -> None:
    for late in (0.0, 0.2, 0.999):
        result, captures, record = evidence(mods, [asked(6.0, "cancelled"), asked(12.0)], late_s=late)
        label, numbers = said_of(mods, result, captures, record)
        assert label == "ok" and numbers["final_capture_window_after_readiness_s"] == [
            round(1790.0 + late - 1.0, 3), round(1790.0 + late + 3.0, 3)]


@pytest.mark.parametrize(("worker", "cancelled", "said"), [
    ((1, 1, 1), 1, "FAIL "),  # one question ended cannot have been ended both ways
    ((2, 0, 1), 1, "FAIL "),
    ((1, True, 0), 1, "FAIL "),
    ((1, -1, 2), 1, "FAIL "),
    ((1.0, 1.0, 0), 1, "FAIL "),
    ((0, 0, 0), 1, "FAIL "),  # the load saw a question cancelled for a scene job that the worker never ended
    ((1, 0, 1), 1, "MISSING "),  # periodic only
    ((2, 1, 1), 1, "MISSING "),  # the incident's question is not shown to be the load's
    ((2, 1, 1), 2, "PASS "),
])
def test_the_workers_counts_must_be_counts_that_add_up(mods, worker, cancelled, said) -> None:
    questions = [asked(6.0 * n, "cancelled" if n <= cancelled else "answered") for n in range(1, 6)]
    result, captures, record = evidence(mods, questions, worker=worker)
    reading = mods.qualify.s5.Reading()
    scene, incident = mods.qualify._incident_interruptions(reading, result, captures, record)
    assert line_for("\n".join(reading.lines), "incident interruption").startswith(said)
    assert (incident is not None) == (said == "PASS ") and (incident is None or incident == cancelled - worker[2])


def test_a_workers_count_that_falls_between_captures_is_not_one_runs(mods) -> None:
    result, captures, record = evidence(mods, [asked(6.0, "cancelled"), asked(12.0)])
    captures[1][1]["components"]["scene"]["worker"].update(side_preempted=2, side_preempted_for_incident=2)
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (None, None)
    assert "fell from one status capture to the next" in line_for("\n".join(reading.lines), "incident interruption")


def test_counters_that_have_not_counted_are_absent_and_read_as_zero(mods) -> None:
    result, captures, record = evidence(mods, [asked(6.0, "cancelled"), asked(12.0)])
    for _, capture in captures:  # as the runtime writes them: only those that counted
        del capture["components"]["scene"]["worker"]["side_preempted_after_grace"]
    reading = mods.qualify.s5.Reading()
    assert mods.qualify._incident_interruptions(reading, result, captures, record) == (1, 1) and reading.ok
    # chat's cancelled count is likewise absent until a question is cancelled: then the load's one is one too many
    for _, capture in captures:
        del capture["components"]["chat"]["counters"]["cancelled"]
    assert "more cancelled questions before the final capture than chat had counted" in said_of(
        mods, result, captures, record)[0]


# ---- and on the runs the real runtime made


def test_a_load_left_asking_after_the_final_capture_adds_nothing_and_breaks_nothing(mods, run: Path, tmp_path: Path,
                                                                                  capsys) -> None:
    """The sound run, with the load left asking to the end of the run: a question cancelled after the final
    capture is no interruption of this reading's, and the one before it is still the one. Beta.2 fix19: but such
    a load is not the qualification's schedule (1,500 s from the first accepted question, ended by the tool's own
    stop), so the run is not eligible for that, and for nothing else."""
    ready, records = ready_of(run), load_lines(run)
    assert records[-1]["event"] == "stopped_asking"
    late = [{**records[2], "asked_mono_s": ready + t, "accepted_mono_s": ready + t, "ended_mono_s": ready + t + 1.0}
            for t in (1794.0, 1800.0)]
    late[0].update(state="cancelled", reason=SCENE)
    write_load(run, [*records[:-1], *late])
    said = verdict(mods, run, tmp_path, capsys)
    assert '"asked_after_the_final_capture": 2' in line_for(said["text"], "the question load is this run's own")
    assert line_for(said["text"], "the question load is this run's own").startswith("PASS ")
    assert line_for(said["text"], "incident interruption of a running question").startswith("PASS ")
    measured = said["report"]["numbers"]["measured"]
    assert (measured["questions_cancelled_for_scene"], measured["questions_cancelled_for_incident"]) == (1, 1)
    failed = [line for line in said["text"].splitlines() if line.startswith(("FAIL ", "MISSING "))]
    assert len(failed) == 1 and failed[0].startswith("FAIL the load's schedule: "), failed
    assert not said["ok"] and said["exit"] == 1 and measured["load_span_s"] is None


def test_a_load_recorded_by_an_earlier_alpha_load_is_missing_evidence_by_the_command_too(mods, run: Path,
                                                                                       tmp_path: Path, capsys) -> None:
    write_load(run, [old_form(record) for record in load_lines(run)])
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    assert line_for(said["text"], "the question load is this run's own").startswith("MISSING ")
    assert line_for(said["text"], "incident interruption").startswith("MISSING ")
    measured = said["report"]["numbers"]["measured"]
    assert measured["questions_cancelled_for_scene"] is None and measured["questions_cancelled_for_incident"] is None


def test_a_capture_that_was_not_taken_on_schedule_binds_nothing(mods, run: Path, tmp_path: Path, capsys) -> None:
    edit_json(run / "guard/result.json", lambda r: r["captures"][3].update(taken_after_launch_s=1860.0))
    said = verdict(mods, run, tmp_path, capsys)
    refused(said)
    item = line_for(said["text"], "the question load is this run's own")
    assert item.startswith("FAIL ") and "not started at its offset from readiness" in item


def test_the_sound_runs_load_is_bound_to_the_run_and_its_one_interruption_is_the_incidents(mods, run: Path) -> None:
    ok, text = lines(mods, run)
    bound = line_for(text, "the question load is this run's own")
    assert ok and bound.startswith("PASS ") and '"accepted": {"chat": 250, "load": 250}' in bound
    assert '"asked_after_the_final_capture": 0' in bound
    assert '"final_capture_window_after_readiness_s": [1789.104, 1793.104]' in bound
    item = line_for(text, "incident interruption")
    assert item.startswith("PASS ") and '"at_least": 1' in item and '"for_an_incident": 1' in item


# ---------------------------------------------------------------- beta.2 fix19: two setups, each read as itself
#
# A reading is of one setup, named when it is asked for. Setup B's run is made by the real runtime too: the main
# stream's picture with its working copy, a face worker in its validation run with the head-window stage's settings
# and track-once retention, one enrollment, the runtime's own feature controls. Everything below was first shown
# failing against the reading as it was (it knew one setup, and read neither the guard's rule, the load's
# schedule, the control lines nor the picture).


@pytest.fixture
def run_b(made_b: Path, tmp_path: Path) -> Path:
    return fresh(made_b, tmp_path)


def test_setup_b_s_sound_run_passes_every_item_of_its_own_reading_and_prints_its_own_record(
        mods, run_b: Path, tmp_path: Path, capsys) -> None:
    import dataclasses

    ok, text = lines(mods, run_b, setup=B)
    judged = [line for line in text.splitlines() if not line.startswith("DESCRIPTIVE")]
    assert ok and all(line.startswith("PASS ") for line in judged), text
    for item in ("face recognition loaded as the setup's", "every part of the setup was requested on and running",
                 "no feature was switched during the run", "the decoded picture at every capture is the setup's",
                 "one enrollment in effect at every capture", "the guard's strict stop at 4,800,000,000 B",
                 "the load's schedule", "a zone case of this run's store opened while"):
        assert line_for(text, item).startswith("PASS "), item
    first = json.loads((run_b / "guard/status-steady.json").read_text())
    assert first["components"]["face"]["policy"]["track_once"] is True  # the runtime's own status, not a stand-in
    assert first["components"]["capture"]["stream"]["decoded"] == [2304, 1296]
    assert first["features"]["items"]["face"] | {"requested": "on", "actual": "running"} == first["features"]["items"]["face"]
    record_text, first_report, _, _ = recorded(mods, run_b, tmp_path, capsys, setup=B)
    document = json.loads(first_report.read_text())
    assert (document["criteria"], document["numbers"]["setup"], document["scope"]) == ("chat-face-v1", B, ca.SETUP_B.scope)
    assert document["numbers"]["stream_size"] == [2304, 1296] and document["numbers"]["measured"]["face_enrolled"] == 1
    rid, record = printed(record_text)
    assert (record.profile, record.features, record.stream_profile, record.criteria_id, record.limitations) == (
        B, ca.SETUP_B.features, "main_single", "chat-face-v1", (ca.SETUP_B.scope,))
    assert record.stream_size == (2304, 1296) and record.face_enrolled == 1
    assert record.face_admission_id == ca.MAIN_FACE.admission_id and ca.HEX64.fullmatch(record.face_model_sha256)
    approved = dataclasses.replace(record, status=ca.QualificationStatus.QUALIFIED, decision="SYNTHETIC")
    assert ca.record_problem(approved) is None
    b_run = ca.RunFacts(ca.SETUP_B.features, "main_single", PROFILE, "lfm3-vl", False, ca.PlatformFacts(**PLATFORM),
                        ca.code_identity(), options=ca.OPTIONS_MEASURED, face=ca.MAIN_FACE)
    assert ca.decide(b_run, {rid: approved}).supported
    a_run = dataclasses.replace(b_run, features=ca.SETUP_A.features, stream_profile="sub", face=None)
    assert not ca.decide(a_run, {rid: approved}).supported  # setup B's evidence approves setup B, and nothing else


def test_no_personal_detail_of_setup_b_s_run_reaches_the_report_or_the_record(mods, run_b: Path, tmp_path: Path,
                                                                             capsys) -> None:
    """The run's own output holds the enrolled identity's opaque ID on every identity record; nothing of it, no
    label, no directory and no address is in a report, and a starting line that carried more than the fixed list of
    facts leaves the rest behind."""
    output = (run_b / "guard/run.jsonl").read_text().splitlines()
    # as a face run's output holds them: an identity record with the enrolled identity's opaque ID and a label
    output.insert(1, json.dumps({"identity": {"schema": 8, "track_id": 1, "identity_id": "idn-00000000000a",
                                              "label": "Asha", "state": "known"}}))
    (run_b / "guard/run.jsonl").write_text("\n".join(output) + "\n")
    assert "idn-00000000000a" in (run_b / "guard/run.jsonl").read_text()  # the evidence itself does hold it
    restate(mods, run_b / "guard", lambda s: s["chat_admission"]["facts"].update(
        display_label="Asha", identity_dir="/home/someone/ids"))
    restate(mods, run_b / "guard", lambda s: s["chat_admission"]["facts"]["face"].update(label="Asha"))
    report = tmp_path / "report.json"
    mods.qualify.main(["read", str(run_b / "guard"), "--setup", B, "--out", str(report)])
    text = report.read_text() + capsys.readouterr().out
    assert "idn-" not in text and "Asha" not in text and "/home/" not in text and "identity_dir" not in text
    assert mods.qualify.personal(report.read_text()) == 0
    facts_kept = json.loads(report.read_text())["numbers"]["facts"]
    assert set(facts_kept) == set(mods.qualify.FACTS_KEPT) and set(facts_kept["face"]) == set(mods.qualify.FACE_KEPT)
    # and a reading that would hold one is refused, never written
    for leaked in ('"idn-0123456789ab"', '"rtsp://camera.invalid/main"', '"/home/someone/sentinel"',
                   '"http://user:secret@camera.invalid/"'):
        assert mods.qualify.personal(leaked) == 1, leaked
    assert mods.qualify.personal(json.dumps({"path": "db/sentinel.db", "id": "chatqual-obs-20261224t100000z"})) == 0


@pytest.mark.parametrize(("made_as", "read_as"), [(A, B), (B, A)])
def test_one_setup_s_run_is_never_eligible_as_the_other_s(mods, made: Path, made_b: Path, tmp_path: Path, capsys,
                                                         made_as: str, read_as: str) -> None:
    """Swapped evidence: a sound run of one setup, asked to be read as the other. Its own statement, its launcher's
    record, its guard's requirement and its facts each say which run it was."""
    obs = fresh(made if made_as == A else made_b, tmp_path)
    ok, text = lines(mods, obs, setup=read_as)
    assert not ok
    for item in ("the run states that it was a validation run of exactly the setup",
                 "the guard required this setup's qualification readiness", "the launcher's own record",
                 "the run is the setup exactly"):
        assert line_for(text, item).startswith("FAIL "), item
    report = tmp_path / "report.json"
    assert mods.qualify.main(["read", str(obs / "guard"), "--setup", read_as, "--out", str(report)]) == 1
    assert json.loads(report.read_text())["eligible"] is False
    assert mods.qualify.main(["record", str(report), "--second-reading", str(report), "--audit", str(report)]) == 1
    assert "ChatQualification(" not in capsys.readouterr().out


def test_a_reading_must_be_asked_for_a_setup_this_build_defines(mods, run: Path, capsys) -> None:
    for asked_for in ("chat-core-v1", "core_chat", "", "sub_core_chat "):
        ok, text = lines(mods, run, setup=asked_for)
        assert not ok and line_for(text, "the run states that it was a validation run").startswith("MISSING ")
    with pytest.raises(SystemExit):
        mods.qualify.main(["read", str(run / "guard")])  # no setup named: nothing is read
    assert "--setup" in capsys.readouterr().err


@pytest.mark.parametrize(("source", "target", "names", "items"), [
    # the other setup's run, file by file, in an otherwise sound run of setup B
    (A, B, ("run.jsonl",), ("the guard's own record of the starting line", "the run states that it was")),
    (A, B, ("result.json",), ("the guard's own record of the starting line", "the guard required this setup's")),
    (A, B, ("status-c10.json",), ("every part of the setup was requested on and running", "the decoded picture")),
    (A, B, ("status-end.json",), ("every part of the setup was requested on and running",)),
    (B, A, ("status-c20.json",), ("the decoded picture at every capture is the setup's",)),
    (B, A, ("run.jsonl",), ("the guard's own record of the starting line",)),
])
def test_evidence_put_together_from_two_runs_does_not_agree_with_itself(mods, made: Path, made_b: Path,
                                                                       tmp_path: Path, source, target, names,
                                                                       items) -> None:
    obs = fresh(made if target == A else made_b, tmp_path)
    other = made if source == A else made_b
    for name in names:
        shutil.copy2(other / "guard" / name, obs / "guard" / name)
    ok, text = lines(mods, obs, setup=target)
    assert not ok
    for item in items:
        assert not line_for(text, item).startswith("PASS "), (item, line_for(text, item))


def test_a_run_folder_named_relatively_is_read_as_the_same_folder(mods, run: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """The second review: the folder's name (the run's id, judged against the launcher's record) was taken from the
    path as it was typed. From inside the run's folder, ``guard`` has no parent to name: the item read MISSING and
    a sound run was not eligible, by how its path was written. The folder is resolved once."""
    whole = mods.qualify.read(run / "guard", setup=A)
    assert whole[0].ok, "\n".join(whole[0].lines)
    for inside, typed in ((run, Path("guard")), (run / "guard", Path(".")), (run.parent, Path(run.name) / "guard")):
        monkeypatch.chdir(inside)
        reading, numbers = mods.qualify.read(typed, setup=A)
        text = "\n".join(reading.lines)
        assert reading.ok, (str(typed), text)
        assert line_for(text, "the launcher's record is this folder's").startswith("PASS "), str(typed)
        assert numbers["run_dir"] == whole[1]["run_dir"] == run.name, str(typed)


def test_the_report_of_a_run_is_the_same_however_its_folder_was_typed(mods, run: Path, tmp_path: Path,
                                                                       monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """The third review: ``read`` resolved the folder and the command did not. From inside the guard's folder the
    reading judged the launcher's record beside it, and the report's checksum list looked for that record in the
    guard's folder, found none and left it out: a record's checksums that do not bind the launcher's record, and
    two readings of one run that differ by how the path was written (so ``record`` refused them)."""
    reports = []
    for index, (inside, typed) in enumerate(((tmp_path, run / "guard"), (run, Path("guard")), (run / "guard", Path(".")),
                                             (run.parent, Path(run.name) / "guard"))):
        monkeypatch.chdir(inside)
        out = tmp_path / f"reading-{index}.json"
        assert mods.qualify.main(["read", str(typed), "--setup", A, "--out", str(out)]) == 0, capsys.readouterr().out
        reports.append(out.read_bytes())
    capsys.readouterr()
    assert reports[0] == reports[1] == reports[2] == reports[3]  # byte for byte: a reading is deterministic
    named = [name for name, _ in json.loads(reports[0])["evidence_sha256"]]
    assert "launch.txt" in named and "result.json" in named


def test_a_report_is_never_written_into_the_run_s_own_folder(mods, run: Path, monkeypatch: pytest.MonkeyPatch,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    """The fourth review: "it never writes into the run's folder" was a statement, and only an existing file was
    refused. Typed from inside the guard's folder (which is now a supported way to name the run), a bare --out
    name put the report among the evidence."""
    before = listing(run)
    for inside, typed, out in ((run / "guard", ".", "chat-qualification.json"), (run, "guard", "report.json"),
                               (run.parent, str(Path(run.name) / "guard"), str(Path(run.name) / "guard" / "r.json")),
                               (run.parent, str(run / "guard"), str(run / "notes" / "r.json"))):
        monkeypatch.chdir(inside)
        assert mods.qualify.main(["read", typed, "--setup", A, "--out", out]) == 2, (typed, out)
        said = capsys.readouterr()
        assert "refused: the report would be written into the run's own folder" in said.err and said.out == ""
    assert listing(run) == before  # nothing was read into a report, and nothing was written


def test_a_number_no_float_can_hold_is_no_duration_and_no_case_time_and_never_a_traceback(mods, run: Path) -> None:
    """The fourth review: two places still multiplied or divided an integer of any size as a float, and the
    reading ended in a traceback in place of its "not eligible" lines."""
    edit_json(run / "guard" / "result.json", lambda r: r["parameters"].__setitem__("duration_s", 10 ** 400))
    ok, text = lines(mods, run)
    assert not ok
    assert not line_for(text, "chat's pressure gate sampled through the run").startswith("PASS ")


def test_a_launch_record_or_a_load_of_another_run_is_not_this_run_s(mods, run: Path, tmp_path: Path) -> None:
    # the launcher's record of a launch made on another day, named in place of the run's own
    elsewhere = tmp_path / "launch.txt"
    elsewhere.write_text(LAUNCH.replace("2026-12-24T09:59:55Z", "2026-12-23T09:59:55Z"))
    ok, text = lines(mods, run, launch=elsewhere)
    assert not ok and line_for(text, "the launcher's record is this folder's").startswith("FAIL ")
    ok, text = lines(mods, run, launch=tmp_path / "none.txt")
    assert not ok and line_for(text, "the launcher's record is this folder's").startswith("MISSING ")
    # the folder renamed (its name is the run's id): the launcher's record and the guard's times are another folder's
    renamed = run.with_name("obs-20270101T000000Z")
    shutil.copytree(run, renamed)
    ok, text = lines(mods, renamed)
    assert not ok and line_for(text, "the launcher's record is this folder's").startswith("FAIL ")
    # a load whose answers were given about frames of another day
    records = load_lines(run)
    write_load(run, [{**record, "ingest_utc": record["ingest_utc"].replace("2026-12-24", "2026-12-21")}
                     if record.get("ingest_utc") else record for record in records])
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "every answered question's frame was ingested while this run ran").startswith("FAIL ")
    # two records of one load: the one named is not the one in the run's own folder
    write_load(run, records)
    other = tmp_path / "chat-load.jsonl"
    other.write_text((run / "guard/chat-load.jsonl").read_text().replace('"kind": "short"', '"kind": "long"', 1))
    ok, text = lines(mods, run, load=other)
    assert not ok and line_for(text, "one record of the question load").startswith("FAIL ")
    names = [name for name, _ in mods.qualify.evidence_sums(run / "guard", other, None)]
    assert names.count("chat-load.jsonl") == 1 and len(names) == len(set(names))


@pytest.mark.parametrize(("setup", "switches", "expected"), [
    (A, ((700.0, "scene", False), (1100.0, "scene", True)), 2),  # off and on again between two captures
    (A, ((700.0, "chat", False), (900.0, "chat", True)), 2),
    (B, ((700.0, "face", False), (1100.0, "face", True)), 2),  # the face workload, off for 400 s of the run
    (B, ((130.0, "live_view", False),), 1),  # nothing of the setup's parts: still a switch, still not the measured run
], ids=["scene off and on", "chat off and on", "face off and on", "the live view off"])
def test_a_part_switched_off_and_on_between_two_captures_is_found_and_the_run_is_not_eligible(
        mods, tmp_path: Path, setup: str, switches, expected: int) -> None:
    """The false pass: every one of the four captures shows every part on and running, and a reading that looked
    at the captures alone would pass. The runtime's own control lines say what happened between them."""
    obs = trial_run(mods, tmp_path, setup=setup, switches=switches, visits=(), held_at=())  # the switches alone
    if (switches[0][1], len(switches)) != ("live_view", 1):
        for name in ("steady", "c10", "c20", "end"):
            items = json.loads((obs / f"guard/status-{name}.json").read_text())["features"]["items"]
            assert items[switches[0][1]]["actual"] == "running", name  # on at every capture
    ok, text = lines(mods, obs, setup=setup)
    item = line_for(text, "no feature was switched during the run")
    assert not ok and item.startswith("FAIL ") and f'"control_lines_applied": {expected}' in item
    reading, numbers = mods.qualify.read(obs / "guard", setup=setup)
    assert numbers["measured"]["feature_changes"] in (None, expected) and numbers["measured"]["feature_changes"] != 0


def test_a_part_that_is_off_or_changed_at_a_capture_is_not_the_setup_running(mods, run_b: Path) -> None:
    for name, change, item in (
            ("c10", lambda s: s["features"]["items"]["face"].update(actual="off"), "every part of the setup"),
            ("c20", lambda s: s["components"]["face"].update(paused=True), "every part of the setup"),
            ("c20", lambda s: s["components"]["scene"].update(paused=True), "every part of the setup"),
            ("end", lambda s: s["components"]["face"].update(identities_enrolled=2), "every part of the setup"),
            ("end", lambda s: s["components"]["face"].update(gallery={"generation": 2, "changes": 1}),
             "every part of the setup"),
            ("c10", lambda s: s["components"]["face"]["policy"].pop("track_once"), "every part of the setup"),
            ("c10", lambda s: s["components"]["face"]["policy"]["retention"].update(max_since_match_s=120.0),
             "every part of the setup"),
            ("end", lambda s: s["components"]["face"]["worker"]["counters"].update(ticks=1), "one enrollment in effect"),
            ("end", lambda s: s["components"]["face"]["worker"]["counters"].pop("completed", None),
             "one enrollment in effect"),
            ("c20", lambda s: s["components"]["chat"]["admission"].update(picture=[1920, 1080]), "the decoded picture"),
            ("end", lambda s: s["components"]["capture"]["stream"].update(decoded=[1920, 1080]), "the decoded picture"),
            ("end", lambda s: s["features"]["counters"].update(applied=1), "no feature was switched"),
            ("end", lambda s: s["features"]["counters"].update(records_dropped=1), "no feature was switched")):
        obs = run_b.with_name(f"{name}-{abs(hash(item + str(change.__code__.co_consts))) % 10**8}")
        shutil.copytree(run_b, obs / "obs-20261224T100000Z")
        obs = obs / "obs-20261224T100000Z"
        edit_json(obs / f"guard/status-{name}.json", change)
        ok, text = lines(mods, obs, setup=B)
        assert not ok and not line_for(text, item).startswith("PASS "), (name, item)


def test_setup_b_needs_its_loaded_face_stage_its_retention_marker_and_an_unchanged_enrollment(mods, run_b: Path) -> None:
    for change, item in (
            (lambda s: s["face"].update(identities_enrolled=2), "face recognition loaded as the setup's"),
            (lambda s: s["face"].update(identities_enrolled=0), "face recognition loaded as the setup's"),
            (lambda s: s["face"].update(detection="deepface"), "face recognition loaded as the setup's"),
            (lambda s: s.pop("identity_retention"), "face recognition loaded as the setup's"),
            (lambda s: s.update(identity_track_once=False), "face recognition loaded as the setup's"),
            (lambda s: s.update(face_problem="weights_hash_mismatch"), "face recognition loaded as the setup's"),
            (lambda s: s["chat_admission"]["facts"]["face"].update(retention=None, track_once=False),
             "the run is the setup exactly"),
            (lambda s: s["chat_admission"]["facts"]["face"]["thresholds"].update(match_threshold=0.6),
             "the run is the setup exactly"),
            (lambda s: s["chat_admission"]["facts"]["face"].update(extras=["shadow"]), "the run is the setup exactly"),
            (lambda s: s["chat_admission"]["facts"]["face"].update(display_labels=1), "the run is the setup exactly"),
            (lambda s: s["chat_admission"]["facts"].update(notification_channels=1), "the run is the setup exactly"),
            (lambda s: s["chat_admission"]["facts"].update(options=["feature_controls", "live_preview", "snapshots"]),
             "the run is the setup exactly"),
            (lambda s: s["scene_server"].update(layers="24/25"), "scene server ready")):
        obs = run_b.with_name(f"loaded-{abs(hash(str(change.__code__.co_consts) + item)) % 10**8}") / run_b.name
        shutil.copytree(run_b, obs)
        restate(mods, obs / "guard", change)
        ok, text = lines(mods, obs, setup=B)
        assert not ok and not line_for(text, item).startswith("PASS "), item
    for stated in ("changed_by_identity_commands", "CHANGED", "not_used"):
        (run_b / "launch.txt").write_text(launch_text(B).replace("enrollment=unchanged", f"enrollment={stated}"))
        ok, text = lines(mods, run_b, setup=B)
        assert not ok and line_for(text, "one enrollment in effect at every capture").startswith("FAIL "), stated
    (run_b / "launch.txt").write_text(launch_text(B).replace("enrollment=unchanged\n", ""))
    assert line_for(lines(mods, run_b, setup=B)[1], "one enrollment in effect at every capture").startswith("MISSING ")


@pytest.mark.parametrize(("change", "item", "label"), [
    # the guard's rule, its clock and its requirement: a relaxed or open-ended run is not a qualification run
    (lambda r: r["limits"].update(pressure_stop_bytes=5_400_000_000), "the guard's strict stop", "FAIL"),
    (lambda r: r["limits"].update(swap_counters="one_page_in_once_then_unchanged"), "the guard's strict stop", "FAIL"),
    (lambda r: r.update(swap_policy={"requested": "one_page_in_supervised_core_trial", "selected": "strict",
                                     "fallback": "not_a_core_only_run"}), "the guard's strict stop", "FAIL"),
    (lambda r: r.pop("limits"), "the guard's strict stop", "MISSING"),
    (lambda r: r["parameters"].update(from_launch=True), "the guard counted from readiness", "FAIL"),
    (lambda r: r["parameters"].update(duration_s=None), "the run lasted at least 1800 s", "FAIL"),  # until stopped
    (lambda r: r["parameters"].update(status_at=[]), "the guard counted from readiness", "FAIL"),
    (lambda r: r["parameters"].update(cues=[{"at_s": 100.0, "name": "walk"}]), "the guard counted from readiness", "FAIL"),
    (lambda r: r["parameters"].update(scene_layers="17/17"), "the guard required this setup's", "FAIL"),
    (lambda r: r["parameters"].pop("scene_layers"), "the guard required this setup's", "MISSING"),
    (lambda r: r["parameters"].update(require_ready="core_chat_supported"), "the guard required this setup's", "FAIL"),
    (lambda r: r["readiness"].update(required="face_chat_windows"), "the guard required this setup's", "FAIL"),
    (lambda r: r["readiness"].update(met=False), "the guard required this setup's", "FAIL"),
    (lambda r: r["child"].update(exited_utc="2026-12-24T10:05:00+00:00"), "every answered question's frame", "FAIL"),
    (lambda r: r["child"].pop("launched_utc"), "the launcher's record is this folder's", "MISSING"),
])
def test_a_run_under_another_guard_rule_clock_or_requirement_is_no_qualification_run(mods, run: Path, change,
                                                                                   item: str, label: str) -> None:
    edit_json(run / "guard/result.json", change)
    ok, text = lines(mods, run)
    assert not ok and line_for(text, item).startswith(label + " "), line_for(text, item)


@pytest.mark.parametrize(("line", "label"), [
    ("duration=until_stopped\n", "FAIL"), ("lighter_profile=core-face\n", "FAIL"), ("diagnostic=zone_overlay\n", "FAIL"),
    ("route=device_artifacts_experimental_validation_run\n", "FAIL"),
])
def test_a_launch_that_was_open_ended_lighter_diagnostic_or_on_another_route_is_no_qualification_run(
        mods, run: Path, line: str, label: str) -> None:
    (run / "launch.txt").write_text(LAUNCH + line)
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "the launcher's own record").startswith(label + " ")


@pytest.mark.parametrize(("change", "says"), [
    (lambda records: [{**records[0], "every_s": 4.0}, *records[1:]], '"every_s": 4.0'),
    (lambda records: [records[0], *[{**r, "asked_mono_s": records[1]["asked_mono_s"] + 4.2 * i,
                                     "accepted_mono_s": None if r.get("accepted_mono_s") is None
                                     else records[1]["asked_mono_s"] + 4.2 * i,
                                     "ended_mono_s": records[1]["asked_mono_s"] + 4.2 * i + 0.5}
                                    for i, r in enumerate(records[1:-1])], records[-1]], '"shortest_gap_s": 4.2'),
    (lambda records: [*records[:120], {"event": "stopped_asking", "mono_s": records[119]["asked_mono_s"] + 6.0}],
     '"span_from_first_acceptance_s": 71'),
    (lambda records: [records[0], {**records[1], "kind": "grounding"}, *records[2:]], '"grounding"'),
    (lambda records: records[:-1], '"stopped_asking": 0'),
])
def test_the_load_must_be_the_approved_schedule(mods, run: Path, change, says: str) -> None:
    write_load(run, change(load_lines(run)))
    ok, text = lines(mods, run)
    item = line_for(text, "the load's schedule")
    assert not ok and item.startswith("FAIL ") and says in item, item


def test_the_sound_load_is_one_question_every_six_seconds_for_1500_s_from_its_first_acceptance(mods, run: Path) -> None:
    item = line_for(lines(mods, run)[1], "the load's schedule")
    assert item.startswith("PASS ") and '"every_s": 6.0' in item and '"shortest_gap_s": 6.0' in item
    assert '"span_from_first_acceptance_s": 1500.0' in item and '"kinds": ["long", "short"]' in item
    _, numbers = mods.qualify.read(run / "guard", setup=A)
    assert (numbers["measured"]["load_every_s"], numbers["measured"]["load_span_s"]) == (6.0, 1500.0)


def test_the_pressure_gate_must_have_sampled_in_every_stretch_between_two_captures(mods, run: Path) -> None:
    """Coverage against the wrong base: 1,700 samples by the end hide a gate that took none for ten minutes."""
    edit_json(run / "guard/status-c10.json",
              lambda s: s["components"]["chat"]["gate"]["counters"].update(samples=130))
    edit_json(run / "guard/status-c20.json",
              lambda s: s["components"]["chat"]["gate"]["counters"].update(samples=140))  # 10 samples in 600 s
    ok, text = lines(mods, run)
    item = line_for(text, "chat's pressure gate sampled through the run")
    assert not ok and item.startswith("FAIL ") and '["c20", 10, 600.0]' in item


def test_a_final_capture_that_is_not_the_run_s_end_binds_nothing(mods, run: Path) -> None:
    edit_json(run / "guard/status-end.json", lambda s: s["runtime"].update(status_age_s=200.0))
    ok, text = lines(mods, run)
    item = line_for(text, "the question load is this run's own")
    assert not ok and item.startswith("FAIL ") and "they are not the run's end" in item
    assert line_for(text, "incident interruption of a running question").startswith("MISSING ")


def test_the_guard_s_samples_must_cover_the_whole_run(mods, run: Path) -> None:
    path = run / "guard/guard.jsonl"
    samples = [json.loads(line) for line in path.read_text().splitlines()]
    ready = ready_of(run)
    for kept, says in (([s for s in samples if not ready + 700 < s["t_mono"] < ready + 760], '"largest_gap_s": 60'),
                       ([s for s in samples if s["t_mono"] < ready + 130], '"last_after_readiness_s": 129'),
                       ([*samples[:500], {"t_mono": "soon"}, *samples[500:]], '"lines": ')):
        path.write_text("".join(json.dumps(sample) + "\n" for sample in kept))
        ok, text = lines(mods, run)
        item = line_for(text, "the guard's memory samples cover the run")
        assert not ok and item.startswith("FAIL ") and says in item, item


def test_an_interruption_counts_only_when_a_case_of_the_store_opened_while_that_question_ran(mods, run: Path) -> None:
    """Never an out-of-window event: the worker's count says that an incident's job ended a question; the store
    must hold the case that opened while one of the load's cancelled questions was running."""
    item = line_for(lines(mods, run)[1], "a zone case of this run's store opened while")
    assert item.startswith("PASS ") and '"of_them_with_a_case_opened_in_their_window": 1' in item
    # the case's opening moved ten minutes on (its frame and its report with it stay consistent): nothing ran then
    def later(connection: sqlite3.Connection) -> None:
        (observation, payload), = connection.execute(
            "SELECT observation_id, payload FROM incident_evidence WHERE phase = 'entered'").fetchall()
        document = json.loads(payload)
        document["last_mono_ns"] += 600 * 10**9
        connection.execute("UPDATE incident_evidence SET payload = ? WHERE observation_id = ?",
                           (json.dumps(document), observation))

    edit_store(run, later)
    reading, numbers = mods.qualify.read(run / "guard", setup=A)
    text = "\n".join(reading.lines)
    assert not reading.ok and line_for(text, "a zone case of this run's store opened while").startswith("MISSING ")
    assert line_for(text, "incident interruption of a running question").startswith("PASS ")  # the bound alone holds
    assert numbers["measured"]["questions_cancelled_for_incident"] is None  # and is credited nothing


def test_chat_must_have_counted_every_answer_the_load_records(mods, run: Path) -> None:
    every_status(run / "guard", lambda s: s["components"]["chat"]["counters"].update(answered=50))
    ok, text = lines(mods, run)
    item = line_for(text, "the question load is this run's own")
    assert not ok and item.startswith("FAIL ") and "more answered questions before the final capture" in item


def test_a_queued_notification_is_one_that_was_to_leave_the_device(mods, run: Path) -> None:
    edit_json(run / "guard/status-end.json", lambda s: s["delivery"]["totals"].update(queued=1))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "nothing left the device").startswith("FAIL ")


def test_the_reading_s_pins_are_the_runtime_s_and_the_launcher_s(mods) -> None:
    q = mods.qualify
    assert q.ENROLLMENTS == ca.ENROLLMENTS == 1 and q.QUALIFY_CAPTURES == tuple((at, name) for name, at in ca.CAPTURES)
    assert q.LAUNCH_SAID["chat_qualification_run_s"] == f"{ca.MIN_DURATION_S:g}"
    assert q._launched(ca.SETUP_A) == "core,chat" and q._launched(ca.SETUP_B) == "core,face,chat"
    start = (RUNNERS.parents[1] / "packaging/beta-install/start.sh").read_text()
    for said in ("QUALIFY_S=1800", "--status-at 120:steady --status-at 600:c10 --status-at 1200:c20 --status-at 1790:end",
                 'echo "chat_setup=$CHAT_SETUP"', 'echo "package_commit=', "CHAT_SETUP=sub_core_chat; CHAT_SETUP_LETTER=A",
                 "CHAT_SETUP=main_face_chat; CHAT_SETUP_LETTER=B", "--require-ready face_chat_windows_qualification",
                 "--require-ready face_chat_windows_supported", "--require-ready core_chat_supported",
                 "--require-ready core_chat_qualification"):
        assert said in start, said
    assert q.REPORT_SCHEMA.endswith("/2") and q.AUDIT_SCHEMA.endswith("/2")
    assert (ca.SETUP_A.qualification_readiness, ca.SETUP_B.qualification_readiness) == (
        "core_chat_qualification", "face_chat_windows_qualification")


# ---------------------------------------------------------------- the review of 24 December 2026: more false passes


@pytest.mark.parametrize("setup", [A, B])
def test_each_status_capture_must_be_the_file_the_guard_saved_and_state_this_setup(mods, made: Path, made_b: Path,
                                                                                   tmp_path: Path, setup: str) -> None:
    """The three middle captures were tied to their run by nothing: a capture of another launch of the same setup,
    with a better frame rate, read as this run's. The guard now records the SHA-256 of each capture it saves (its
    result is among the evidence), and the reading requires each status file to be that file and to state a
    validation run of exactly this setup."""
    obs = fresh(made if setup == A else made_b, tmp_path)
    item = "each status capture is the file the guard saved"
    assert line_for(lines(mods, obs, setup=setup)[1], item).startswith("PASS ")
    result = json.loads((obs / "guard/result.json").read_text())
    assert all(len(capture["sha256"]) == 64 for capture in result["captures"])
    # this run's own capture said 12.9 at ten minutes; another launch's file, which says 14.9, is put in its place
    edit_json(obs / "guard/status-c10.json", lambda s: s["rates"].update(processed_fps=14.9), sealed=False)
    ok, text = lines(mods, obs, setup=setup)
    assert not ok and line_for(text, item).startswith("FAIL ")
    assert re.search(r'"capture": "c10", "states": \[[^\]]*\], "states_a_difference": false, '
                     r'"the_file_the_guard_saved": false', line_for(text, item))
    assert line_for(text, item).count('"the_file_the_guard_saved": true') == 3  # the other three are the guard's
    assert line_for(text, "processed frame rate at every capture").startswith("PASS ")  # which alone would have passed
    # a capture the guard did save, which states another run than a validation run of this setup
    other = fresh(made if setup == A else made_b, tmp_path / "other")
    edit_json(other / "guard/status-c20.json", lambda s: s["components"]["chat"]["admission"].update(
        profile=None, criteria=None, difference="settings"))
    ok, text = lines(mods, other, setup=setup)
    assert not ok and line_for(text, item).startswith("FAIL ") and '"states_a_difference": true' in line_for(text, item)
    # a guard result that seals nothing (an earlier guard's) is missing evidence
    unsealed = fresh(made if setup == A else made_b, tmp_path / "unsealed")
    edit_json(unsealed / "guard/result.json", lambda r: [capture.pop("sha256") for capture in r["captures"]])
    ok, text = lines(mods, unsealed, setup=setup)
    assert not ok and line_for(text, item).startswith("MISSING ")


def test_a_load_that_fell_silent_for_minutes_is_not_the_approved_schedule(mods, run: Path) -> None:
    """Nine gaps in ten at the cadence passed, with no bound on the tenth: a client suspended for five minutes read
    as "one question every 6 s for 1,500 s"."""
    item = "the load's schedule"
    assert '"longest_gap_s": 6.' in line_for(lines(mods, run)[1], item)
    records = load_lines(run)
    questions = [index for index, record in enumerate(records) if "state" in record]
    silent = set(questions[120:170])  # fifty questions that were never asked: 300 s of silence
    write_load(run, [record for index, record in enumerate(records) if index not in silent])
    ok, text = lines(mods, run)
    said = line_for(text, item)
    assert not ok and said.startswith("FAIL ") and '"longest_gap_s": 306.0' in said
    assert '"share_of_gaps_at_the_cadence": 0.99' in said  # the share alone still read as on schedule


def test_a_run_longer_than_the_launcher_s_qualification_length_is_not_judged_to_its_end(mods, run: Path) -> None:
    edit_json(run / "guard/result.json", lambda r: r["parameters"].update(duration_s=1950.0))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "the run lasted at least 1800 s").startswith("FAIL ")


def test_the_guard_s_samples_must_cover_the_run_s_first_and_last_minutes_too(mods, run: Path) -> None:
    """A sample before readiness and one after the stop met the two ends, with the first and the last five
    minutes of the run unsampled."""
    path = run / "guard/guard.jsonl"
    samples = [json.loads(line) for line in path.read_text().splitlines()]
    ready = ready_of(run)
    item = "the guard's memory samples cover the run"
    for name, keep in (("the first minutes", lambda t: t < ready or t >= ready + 300.0),
                       ("the last minutes", lambda t: t <= ready + 1500.0)):
        path.write_text("".join(json.dumps(sample) + "\n" for sample in samples if keep(sample["t_mono"])))
        ok, text = lines(mods, run)
        assert not ok and line_for(text, item).startswith("FAIL "), name
        assert '"largest_gap_s": 30' in line_for(text, item), name  # 300 s, said
    path.write_text("".join(json.dumps(sample) + "\n" for sample in samples))
    assert line_for(lines(mods, run)[1], item).startswith("PASS ")


@pytest.mark.parametrize("setup", [A, B])
def test_a_run_whose_configuration_changed_a_measured_value_is_not_the_setup_s_run(mods, made: Path, made_b: Path,
                                                                                  tmp_path: Path, capsys,
                                                                                  setup: str) -> None:
    """A scene deadline of two minutes makes "no missed scene deadline" empty. The run states the names of the
    configuration values it changed; the reading requires that it changed none, and keeps names only."""
    obs = fresh(made if setup == A else made_b, tmp_path)
    assert json.loads((obs / "guard/run.jsonl").read_text().splitlines()[0])["startup"]["chat_admission"]["facts"][
        "settings"] == []
    restate(mods, obs / "guard", lambda startup: startup["chat_admission"]["facts"].update(
        settings=["scene.job_timeout_s", "/home/asha/config.yaml"]))
    report = tmp_path / "report.json"
    assert mods.qualify.main(["read", str(obs / "guard"), "--setup", setup, "--out", str(report)]) == 1
    out = capsys.readouterr().out
    assert line_for(out, "the run is the setup exactly").startswith("FAIL ")
    assert '"settings": ["scene.job_timeout_s", "not a setting\'s name"]' in line_for(out, "the run is the setup exactly")
    assert "/home/asha" not in out + report.read_text()
    missing = fresh(made if setup == A else made_b, tmp_path / "missing")
    restate(mods, missing / "guard", lambda startup: startup["chat_admission"]["facts"].pop("settings"))
    ok, text = lines(mods, missing, setup=setup)
    assert not ok and line_for(text, "the run is the setup exactly").startswith(("FAIL ", "MISSING "))
