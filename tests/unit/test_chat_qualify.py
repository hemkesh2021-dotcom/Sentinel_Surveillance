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
"""

from __future__ import annotations

import importlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from chat_runs import build_run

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


@pytest.fixture(scope="module")
def made(mods, tmp_path_factory) -> Path:
    """<records>/obs-20261224T100000Z/{launch.txt, guard/...}: a sound qualification run."""
    root = tmp_path_factory.mktemp("qualification")
    built = build_run(mods, root, fps=2.0, duration=1800.0, captures_at=CAPTURES, interrupt_with_incident=True)
    obs = root / "obs-20261224T100000Z"
    obs.mkdir()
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


@pytest.fixture
def run(made: Path, tmp_path: Path) -> Path:
    copy = tmp_path / made.name
    shutil.copytree(made, copy)
    return copy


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
    cancel = next(row for row in load.read_text().splitlines() if json.loads(row).get("state") == "cancelled")
    with load.open("a") as sink:
        print(cancel, file=sink)
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "incident interruption").startswith("FAIL ")


def test_one_event_cannot_count_as_both_periodic_and_incident(mods, run: Path) -> None:
    edit_json(run / "guard/status-end.json",
              lambda s: s["components"]["scene"]["worker"].update(side_preempted_after_grace=1))
    ok, text = lines(mods, run)
    assert not ok and line_for(text, "incident interruption").startswith("FAIL ")


def test_mixed_cancellations_count_only_the_guaranteed_incident(mods) -> None:
    reading = mods.qualify.s5.Reading()
    worker = {"side_preempted": 3, "side_preempted_after_grace": 1, "side_preempted_for_incident": 2}
    seen = [{"asked_mono_s": 10.0}, {"asked_mono_s": 16.0}]
    assert mods.qualify._incident_interruptions(reading, worker, seen) == 1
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
