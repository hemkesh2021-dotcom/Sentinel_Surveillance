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
from chat_runs import Trial, Visit, build_run

from sentinel.scene import chat_admission as ca

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks" / "runner"
PROFILE = "step4cand-lfm3cap-20261028T174508Z"
PLATFORM = {"device_model": "NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super", "l4t": "36.4.7",
            "kernel": "5.15.148-tegra"}
BOOT = "1b4460d8-15de-478e-9d16-93769eb5b2e1"
CAPTURES = ((120.0, "steady"), (600.0, "c10"), (1200.0, "c20"), (1790.0, "end"))  # start.sh --chat-qualification
LAUNCH = ("kind=live_observation_validates_nothing\nhistory=validation\nprepared_utc=2026-12-24T10:00:00Z\n"
          "camera_start_typed_utc=2026-12-24T10:00:05Z\npackage=sentinel-personal-beta-949da67-modxxxxxxx-r10\n"
          "features_configured=core,chat\nfeatures_launched=core,chat\nguard_readiness_required=core_chat\n"
          "on_device_admission_evidence=pending\nchat_mode=validation\nchat_qualification_run=requested\n"
          "chat_qualification_run_s=1800\nguard_swap_rule=strict\n")


@pytest.fixture(scope="module")
def mods():
    sys.path.insert(0, str(RUNNERS))
    try:
        yield type("Mods", (), {"load": importlib.import_module("alpha_load"),
                                "guard": importlib.import_module("step5_guard"),
                                "qualify": importlib.import_module("chat_qualify")})
    finally:
        sys.path.remove(str(RUNNERS))


def facts() -> dict[str, Any]:
    return {"features": ["core", "scene", "chat"], "stream_profile": "sub", "profile_id": PROFILE,
            "model_set": "lfm3-vl", "device_artifacts": False, "code_identity": ca.code_identity(),
            "platform": dict(PLATFORM)}


def edit_json(path: Path, change) -> None:
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document))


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
    built = build_run(mods, root, fps=2.0, duration=1800.0, captures_at=CAPTURES,
                      trial=Trial(obs / "db" / "sentinel.db", boot_id=BOOT, **script))
    guard_dir = obs / "guard"
    built.rename(guard_dir)
    (obs / "launch.txt").write_text(LAUNCH)
    restate(mods, guard_dir, lambda startup: startup.update(chat_admission={
        "state": "validation_run", "criteria": "chat-core-v1", "boot_id": BOOT, "facts": facts()}))
    edit_json(guard_dir / "result.json", lambda result: result.update(
        readiness={"required": "core_chat", "met": True, "reason": None, "starting_after_s": 60.0}))
    # SET BY THE TEST: the simulation steps twice a second; a device's processed rate is what a capture would hold
    every_status(guard_dir, lambda status: status["rates"].update(processed_fps=14.7, captured_fps=15.0))
    return obs


@pytest.fixture(scope="module")
def made(mods, tmp_path_factory) -> Path:
    """A sound qualification run: one case, opened while a question ran, with its scene report stored."""
    return trial_run(mods, tmp_path_factory.mktemp("qualification"))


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
    reading, _ = mods.qualify.read(obs / "guard", **options)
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
    result, facts = mods.qualify.read(run / "guard")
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
    assert len(judged) >= 20
    assert "DESCRIPTIVE the gate's closing, cancelling and re-admission under pressure" in text  # said, never passed
    report = tmp_path / "chat-qualification.json"
    assert mods.qualify.main(["read", str(run / "guard"), "--out", str(report)]) == 0
    out = capsys.readouterr().out
    assert "chat-qualification: eligible for the maintainer's review (chat-core-v1). This admits nothing" in out
    assert listing(run) == before  # the run's folder is read, never written
    document = json.loads(report.read_text())
    assert document["schema"] == "sentinel-chat-qualification-report/1" and document["eligible"] is True
    assert {name for name, _ in document["evidence_sha256"]} >= {
        "result.json", "guard.jsonl", "run.jsonl", "chat-load.jsonl", "status-end.json", "launch.txt"}
    assert mods.qualify.main(["read", str(run / "guard"), "--out", str(report)]) == 2  # never overwritten
    assert "refused" in capsys.readouterr().err and json.loads(report.read_text()) == document


def test_the_printed_record_admits_nothing_as_printed_and_exactly_this_run_once_a_maintainer_completes_it(
        mods, run: Path, tmp_path: Path, capsys) -> None:
    report = tmp_path / "chat-qualification.json"
    assert mods.qualify.main(["read", str(run / "guard"), "--out", str(report)]) == 0
    out = capsys.readouterr().out
    text = out[out.index("    \"chatqual-"):]
    assert "status=QualificationStatus.PENDING" in text and 'decision=""' in text and 'tested_commit=""' in text
    names = {"ChatQualification": ca.ChatQualification, "QualificationStatus": ca.QualificationStatus,
             "PlatformFacts": ca.PlatformFacts}
    printed = eval("{" + text + "}", names)  # noqa: S307 - the reading's own output, in this test only
    (rid, record), = printed.items()
    assert rid == "chatqual-obs-20261224t100000z" == record.qualification_id
    assert dict(record.evidence_sha256)[ca.REPORT_NAME] == mods.qualify._sha256(report)
    assert record.boot_id == BOOT and record.duration_s == 1800.0 and record.questions_cancelled_for_scene >= 1
    assert record.questions_cancelled_for_incident == 1
    assert record.questions_answered >= ca.MIN_ANSWERED and record.processed_fps_min == 14.7
    # as printed: no status, no commit, no decision. It admits nothing.
    assert "is pending, not qualified" in ca.record_problem(record)
    this_run = ca.RunFacts(("core", "scene", "chat"), "sub", PROFILE, "lfm3-vl", False,
                           ca.PlatformFacts(**PLATFORM), ca.code_identity())
    assert not ca.decide(this_run, {rid: record}).supported
    # SYNTHETIC completion, as a maintainer's commit would make it: then it admits exactly the run that was read
    import dataclasses

    approved = dataclasses.replace(record, status=ca.QualificationStatus.QUALIFIED, tested_commit="c" * 40,
                                   decision="SYNTHETIC: a test's stand-in for a maintainer's decision")
    assert ca.record_problem(approved) is None
    assert ca.decide(this_run, {rid: approved}).supported
    assert not ca.decide(dataclasses.replace(this_run, code_identity="0" * 64), {rid: approved}).supported
    assert not ca.decide(dataclasses.replace(this_run, features=("core", "face", "scene", "chat")),
                         {rid: approved}).supported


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
     "the guard required the validation run's readiness", "FAIL"),
    (lambda mods, run: (run / "launch.txt").unlink(), "the launcher's own record", "MISSING"),
    (lambda mods, run: (run / "launch.txt").write_text(LAUNCH.replace("history=validation", "history=monitoring")),
     "the launcher's own record", "FAIL"),
    (lambda mods, run: (run / "launch.txt").write_text(LAUNCH.replace("chat_qualification_run=requested\n", "")),
     "the launcher's own record", "FAIL"),
    (lambda mods, run: (run / "launch.txt").write_text(LAUNCH.replace("guard_swap_rule=strict",
                                                                      "guard_swap_rule=one_page_in_supervised_core_trial")),
     "the launcher's own record", "FAIL"),
    (lambda mods, run: (run / "guard/status-end.json").rename(run / "guard/status-late.json"),
     "status captures, the last named end", "MISSING"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s.pop("chat_admission")),
     "the starting line states the decision of a validation run", "MISSING"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"].update(state="supported")),
     "the starting line states the decision of a validation run", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        features=["core", "face", "scene", "chat"])), "no face recognition, the substream", "FAIL"),
    (lambda mods, run: restate(mods, run / "guard", lambda s: s["chat_admission"]["facts"].update(
        device_artifacts=True)), "no face recognition, the substream", "FAIL"),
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
    assert mods.qualify.main(["read", str(run / "guard")]) == 1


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
    assert line_for(text, "the launcher's own record").startswith("FAIL ")
    assert line_for(text, "real answers").startswith("PASS ")  # what it did show, it showed
    assert mods.qualify.main(["read", str(guard_dir)]) == 1
    out = capsys.readouterr().out
    assert "chat-qualification: not eligible (chat-core-v1); nothing is admitted" in out and "ChatQualification(" not in out


def test_the_comparison_with_a_core_launch_is_described_and_never_judged(mods, run: Path, tmp_path: Path, capsys) -> None:
    core = tmp_path / "core" / "guard"
    shutil.copytree(run / "guard", core)
    every_status(core, lambda status: status["rates"].update(processed_fps=14.9))
    edit_json(core / "result.json", lambda r: r["guard"].update(peak_pressure_bytes=2_450_000_000))
    assert mods.qualify.main(["read", str(run / "guard"), "--core", str(core)]) == 0
    out = capsys.readouterr().out
    described = line_for(out, "measured difference, with chat less core")
    assert described.startswith("DESCRIPTIVE ") and '"processed_fps_min": -0.2' in described.replace("-0.19999999999999929", "-0.2")
    every_status(core, lambda status: status["rates"].update(processed_fps=30.0))  # a far better core changes nothing
    assert mods.qualify.main(["read", str(run / "guard"), "--core", str(core)]) == 0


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
    code = mods.qualify.main(["read", str(obs / "guard"), "--out", str(report)])
    out = capsys.readouterr().out
    return {"ok": ok, "text": text, "exit": code, "out": out, "report": json.loads(report.read_text())}


def refused(said: dict[str, Any]) -> None:
    """Not eligible, by read() and by the command: a nonzero exit, eligible false in the report, and no record."""
    assert said["ok"] is False, "the reading called this run eligible"
    assert said["exit"] == 1 and said["report"]["eligible"] is False
    assert "chat-qualification: not eligible (chat-core-v1); nothing is admitted" in said["out"]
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
    reading, numbers = mods.qualify.read(run / "guard", database=copy)
    item = line_for("\n".join(reading.lines), "scene report in the run's incident store")
    assert not reading.ok and item.startswith("FAIL ") and "two incident stores" in item
    assert numbers["incident_store"] is None
    assert mods.qualify.main(["read", str(run / "guard"), "--database", str(copy)]) == 1
    assert "two incident stores" in capsys.readouterr().out
    # the run's own store named itself: one store
    assert mods.qualify.read(run / "guard", database=store_of(run))[0].ok
    # the run's folder was copied without its store, which is kept elsewhere: that copy is read, and says its name
    shutil.rmtree(run / "db")
    reading, numbers = mods.qualify.read(run / "guard", database=copy)
    assert reading.ok and numbers["incident_store"]["name"] == "sentinel.db"
    assert numbers["incident_store"]["sha256"] == mods.qualify._sha256(copy)
    assert mods.qualify.main(["read", str(run / "guard"), "--database", str(copy)]) == 0
    assert not mods.qualify.read(run / "guard", database=tmp_path / "kept" / "none.db")[0].ok  # named, and not there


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
    assert "status=QualificationStatus.PENDING" in said["out"] and "QualificationStatus.QUALIFIED" not in said["out"]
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
    out = said["out"]
    record = out[out.index("    \"chatqual-"):]
    assert f'("{ca.REPORT_NAME}", "{mods.qualify._sha256(Path(tmp_path / "report-0.json"))}")' in record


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
                "cancelled": sum(x.get("state") == "cancelled" for x in before) if cancelled is ... else cancelled}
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
    assert "status=QualificationStatus.PENDING" in said["out"] and "QualificationStatus.QUALIFIED" not in said["out"]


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
    capture is no interruption of this reading's, and the one before it is still the one."""
    ready, records = ready_of(run), load_lines(run)
    assert records[-1]["event"] == "stopped_asking"
    late = [{**records[2], "asked_mono_s": ready + t, "accepted_mono_s": ready + t, "ended_mono_s": ready + t + 1.0}
            for t in (1794.0, 1800.0)]
    late[0].update(state="cancelled", reason=SCENE)
    write_load(run, [*records[:-1], *late])
    said = verdict(mods, run, tmp_path, capsys)
    assert said["ok"] and said["exit"] == 0
    assert '"asked_after_the_final_capture": 2' in line_for(said["text"], "the question load is this run's own")
    measured = said["report"]["numbers"]["measured"]
    assert (measured["questions_cancelled_for_scene"], measured["questions_cancelled_for_incident"]) == (1, 1)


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
