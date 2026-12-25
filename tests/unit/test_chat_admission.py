"""Beta.2 fix16, fix19: whether chat is admitted in a run is ONE decision, made from records and from what the run is.

``scene.chat_admission.decide`` first says which of the build's two setups a run is (A: the 640 x 480 substream
with core monitoring, scene analysis and chat and no face recognition; B: the main stream with face recognition
too, on the head-window pipeline with track-once retention), then compares the run with the records OF THAT SETUP
that the build carries (``scene.chat_qualifications``). Shown here, with synthetic records only:

- a sound record admits exactly the run it measured: its own setup, build, model, device; never the other setup's
  run, and each difference has its own name, said of the setup whose approval is pending;
- a record that is incomplete, not approved, outside the predeclared limits, a hybrid of the two setups, filed twice
  or sharing its evidence with another record admits nothing, whatever its status says;
- what a run asked for is not what it loaded: ``confirm`` takes the admission back when a part did not load;
- an earlier record (Check 23, criteria chat-core-v1) is kept exactly as it was approved and is history: it admits
  nothing in this build and is never said to qualify it;
- no environment value or flag takes part; the build identity changes with any file of the runtime and does not
  change with the registry file, so that the commit that adds a record does not change what it names.

Synthetic records are supplied explicitly (tests/support/chat_approvals.py). Only the Check 23 tests read the
packaged registry.
"""

from __future__ import annotations

import ast
import dataclasses
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner"))

import sentinel  # noqa: E402
from chat_approvals import (  # noqa: E402
    FACE_ADMISSION,
    IDENTITY,
    LOADED_A,
    LOADED_B,
    MAIN_SIZE,
    PLATFORM,
    PROFILE,
    RID_A,
    RID_B,
    RUN_A,
    SET,
    both,
    facts_a,
    facts_b,
    record_a,
    record_b,
)
from sentinel.adapters import RESOURCE_PROFILES, STEP4_MAX_PEAK_BYTES, STEP4_TARGET_STEADY_BYTES  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.analyzer import SIDE_GRACE_S  # noqa: E402
from sentinel.scene.chat import CHAT_ADMISSION, ChatAdmission  # noqa: E402
from sentinel.scene.chat_qualifications import CHAT_QUALIFICATIONS  # noqa: E402
from sentinel.scene.models import LFM3_LLAMA_CPP_COMMIT  # noqa: E402

CHECK23 = "chatqual-obs-20261223t153101z"
CHECK24 = "chatqual-obs-20261224t151503z"
OLD_IDENTITY = "3cfc98a43fc201b503139434d8105944206733df29f43418474becb01b12e65f"
SETUPS = [(ca.SETUP_A, record_a, facts_a, RID_A), (ca.SETUP_B, record_b, facts_b, RID_B)]
IDS = ["setup A", "setup B"]


# ---------------------------------------------------------------- the two setups, and the limits


def test_the_build_defines_exactly_two_setups_and_they_share_nothing_that_identifies_a_run() -> None:
    assert list(ca.CHAT_PROFILES) == ["sub_core_chat", "main_face_chat"]
    a, b = ca.SETUP_A, ca.SETUP_B
    assert (a.letter, a.features, a.stream_profile, a.frame, a.face) == (
        "A", ("core", "scene", "chat"), "sub", (640, 480), None)
    assert (b.letter, b.features, b.stream_profile, b.frame) == (
        "B", ("core", "face", "scene", "chat"), "main_single", None)
    assert b.face is ca.MAIN_FACE and b.face.validation_run is True and b.face.track_once is True
    assert b.face.detection == "head_windows" and b.face.extras == () and b.face.display_labels == 0
    assert a.criteria_id == "chat-core-v2" and b.criteria_id == "chat-face-v1"
    assert ca.LEGACY_CRITERIA_ID == "chat-core-v1" and ca.LEGACY_CRITERIA_ID not in ca.CRITERIA_IDS
    # every pair of identifying values differs, so no value of one setup can stand for the other's
    for name in ("key", "letter", "criteria_id", "features", "stream_profile", "qualification_readiness",
                 "supported_readiness", "scope", "says", "history"):
        assert getattr(a, name) != getattr(b, name), name
    assert a.options == b.options == ("feature_controls", "live_preview")
    assert a.model_set == b.model_set == "lfm3-vl" and a.scene_layers == b.scene_layers == "25/25"
    # setup B's cases stay out of monitoring history: its face recognition is a validation run
    assert (a.history, b.history) == ("monitoring", "validation")
    assert "WITHOUT face recognition" in a.scope and "640x480" in a.scope
    assert "it approves chat only" in b.scope and "stay experimental" in b.scope
    assert "nothing in it is evidence of recognition accuracy" in b.scope


def test_the_limits_are_the_ones_already_decided_and_the_run_s_own_values_are_stated() -> None:
    import alpha_check

    assert ca.STEADY_LIMIT_BYTES == STEP4_TARGET_STEADY_BYTES == alpha_check.STEADY_LIMIT == 5_000_000_000
    assert ca.PEAK_LIMIT_BYTES == STEP4_MAX_PEAK_BYTES == alpha_check.PEAK_LIMIT == 5_400_000_000
    assert ca.MAX_CHAT_DELAY_MS == alpha_check.MAX_CHAT_DELAY_MS == 2000.0
    assert ca.GRACE_MS == alpha_check.GRACE_MS == round(SIDE_GRACE_S * 1000) == 1500
    assert (ca.MIN_DURATION_S, ca.MIN_ANSWERED, ca.MIN_PROCESSED_FPS, ca.MIN_GATE_SAMPLE_SHARE) == (
        1800.0, 100, 13.5, 0.9)  # Owner decision, 22 December 2026, before qualification.
    # Owner decision, 23 December 2026: stated by every record of this build's setups
    assert (ca.GUARD_PRESSURE_STOP_BYTES, ca.SWAP_RULE, ca.LOAD_EVERY_S, ca.LOAD_SPAN_S, ca.ENROLLMENTS) == (
        4_800_000_000, "strict", 6.0, 1500.0, 1)
    assert ca.CAPTURES == (("steady", 120.0), ("c10", 600.0), ("c20", 1200.0), ("end", 1790.0))


# ---------------------------------------------------------------- a sound record admits exactly its own run


@pytest.mark.parametrize(("setup", "record", "facts", "rid"), SETUPS, ids=IDS)
def test_a_sound_record_admits_the_run_it_measured_and_says_what_it_rests_on(setup, record, facts, rid) -> None:
    assert ca.record_problem(record()) is None
    decision = ca.decide(facts(), {rid: record()})
    assert decision.supported and (decision.state, decision.qualification_id, decision.difference, decision.profile) == (
        ca.SUPPORTED, rid, None, setup.key)
    assert decision.frame == record().stream_size and decision.criteria == setup.criteria_id
    admission = decision.admission
    assert isinstance(admission, ChatAdmission) and admission.admitted and admission.validation_allowed is False
    assert admission.reason == (f"admitted: chat qualification {rid} covers this build, model, device and setup "
                                f"{setup.letter}")
    assert admission.evidence.startswith(f"{rid}: {setup.criteria_id}, run {record().run_dir} of commit cccccccccccc; ")
    assert decision.summary() == {"state": "supported", "criteria": setup.criteria_id, "profile": setup.key,
                                  "qualification": rid}


def test_each_setup_is_admitted_only_by_its_own_record_in_every_registry() -> None:
    """A only, B only, both, neither: the four registries, and the two runs against each."""
    a, b = facts_a(), facts_b()
    only_a, only_b = {RID_A: record_a()}, {RID_B: record_b()}
    assert ca.decide(a, only_a).supported and not ca.decide(b, only_a).supported
    assert ca.decide(b, only_b).supported and not ca.decide(a, only_b).supported
    assert ca.decide(a, both()).qualification_id == RID_A and ca.decide(b, both()).qualification_id == RID_B
    assert ca.decide(a, both()).supported and ca.decide(b, both()).supported
    for run, setup in ((a, ca.SETUP_A), (b, ca.SETUP_B)):
        nothing = ca.decide(run, {})
        assert nothing.admission is CHAT_ADMISSION and not nothing.supported
        assert (nothing.state, nothing.qualification_id, nothing.difference, nothing.profile) == (
            ca.VALIDATION_ONLY, None, "no_qualification_record", setup.key)


def test_a_missing_approval_names_the_setup_that_is_pending_never_the_other_setup_s_record() -> None:
    """The defect of fix16 to fix18: a launch of setup B was told the first difference to setup A's record
    (features_face). The other setup's record is not this run's, and is not looked at."""
    pending_b = ca.decide(facts_b(), {RID_A: record_a()})
    assert not pending_b.supported and pending_b.admission.validation_allowed is True
    assert (pending_b.profile, pending_b.difference, pending_b.qualification_id) == (
        "main_face_chat", "no_record_for_setup", None)
    assert pending_b.admission.reason == ("not admitted: no approval of setup B is recorded in this build (its "
                                          "qualification is pending), so chat stays unavailable")
    assert RID_A not in pending_b.admission.reason and "features_face" not in ca.DIFFERENCES
    pending_a = ca.decide(facts_a(), {RID_B: record_b()})
    assert (pending_a.profile, pending_a.difference, pending_a.qualification_id) == (
        "sub_core_chat", "no_record_for_setup", None)
    assert "no approval of setup A is recorded" in pending_a.admission.reason
    assert pending_a.summary() == {"state": "validation_only", "criteria": "chat-core-v2", "profile": "sub_core_chat",
                                   "difference": "no_record_for_setup"}
    # with both records, each run is told its own setup's record and its own difference
    elsewhere = dataclasses.replace(PLATFORM, kernel="5.15.136-tegra")
    told = ca.decide(facts_b(platform=elsewhere), both())
    assert (told.qualification_id, told.difference, told.profile) == (RID_B, "platform", "main_face_chat")
    told = ca.decide(facts_a(code_identity="cd" * 32), both())
    assert (told.qualification_id, told.difference, told.profile) == (RID_A, "build", "sub_core_chat")
    broken = {RID_A: record_a(), RID_B: record_b(questions_answered=3)}
    told = ca.decide(facts_b(), broken)
    assert (told.qualification_id, told.difference) == (RID_B, "record_invalid") and not told.supported
    assert ca.decide(facts_a(), broken).supported  # the other setup's record is as sound as it was


@pytest.mark.parametrize(("change", "label"), [
    ({"device_artifacts": True}, "device_artifacts"),
    ({"features": ("core", "scene")}, "features"),
    ({"features": ("core", "chat")}, "features"),
    ({"features": ("core", "face", "chat")}, "features"),
    ({"stream_profile": "main_single"}, "stream_profile"),
])
def test_a_run_that_is_neither_setup_is_told_so_and_no_record_is_looked_at(change: dict, label: str) -> None:
    decision = ca.decide(facts_a(**change), both())
    assert not decision.supported and decision.admission.validation_allowed is True
    assert (decision.state, decision.qualification_id, decision.difference, decision.profile) == (
        ca.VALIDATION_ONLY, None, label, None)
    assert decision.admission.reason == ("not admitted: this run is neither of the two setups an approval can cover "
                                         f"({ca.NOT_A_SETUP[label]}), so chat stays unavailable")
    assert decision.summary() == {"state": "validation_only", "criteria": None, "profile": None, "difference": label}


def test_setup_b_s_features_on_the_substream_are_neither_setup() -> None:
    decision = ca.decide(facts_b(stream_profile="sub"), both())
    assert (decision.profile, decision.difference) == (None, "stream_profile") and not decision.supported


def changed_face(**values) -> ca.FaceFacts:
    return dataclasses.replace(ca.MAIN_FACE, **values)


@pytest.mark.parametrize(("facts", "change", "label"), [
    (facts_a, {"options": ("feature_controls", "live_preview", "snapshots")}, "options"),
    (facts_a, {"options": ("feature_controls", "live_preview", "zone_overlay")}, "options"),
    (facts_a, {"options": ("live_preview",)}, "options"),
    (facts_a, {"options": ()}, "options"),
    (facts_a, {"notification_channels": 1}, "notification_channels"),
    (facts_b, {"options": ("feature_controls", "live_preview", "snapshots")}, "options"),
    (facts_b, {"notification_channels": 2}, "notification_channels"),
    (facts_b, {"face": None}, "face_pipeline"),
    (facts_b, {"face": changed_face(validation_run=False)}, "face_validation"),
    (facts_b, {"face": changed_face(retention=(), track_once=False)}, "face_retention"),  # no --identity-retention
    (facts_b, {"face": changed_face(track_once=False)}, "face_retention"),
    (facts_b, {"face": changed_face(retention=ca.pairs({**dict(ca.MAIN_FACE.retention), "max_since_match_s": 120.0}))},
     "face_retention"),
    (facts_b, {"face": changed_face(detection="deepface", stage=())}, "face_pipeline"),
    (facts_b, {"face": changed_face(stage=ca.pairs({**dict(ca.MAIN_FACE.stage), "max_windows": 8}))}, "face_pipeline"),
    (facts_b, {"face": changed_face(thresholds=ca.pairs({**dict(ca.MAIN_FACE.thresholds), "match_threshold": 0.6}))},
     "face_pipeline"),
    (facts_b, {"face": changed_face(thresholds=ca.pairs({**dict(ca.MAIN_FACE.thresholds), "confirmations": 3}))},
     "face_pipeline"),
    (facts_b, {"face": changed_face(extras=("shadow",))}, "face_pipeline"),
    (facts_b, {"face": changed_face(extras=("capture_raw",))}, "face_pipeline"),
    (facts_b, {"face": changed_face(display_labels=1)}, "face_pipeline"),
    (facts_b, {"face": changed_face(admission_id="another-admission")}, "face_pipeline"),
])
def test_a_run_that_is_not_exactly_its_setup_is_not_admitted_whatever_the_records_say(facts, change, label) -> None:
    """What a record cannot repair: the run switches on something the setup was not measured with, or its face
    workload is not the setup's (no retention, a tuned threshold, an experiment, a display label)."""
    decision = ca.decide(facts(**change), both())
    setup = ca.SETUP_A if facts is facts_a else ca.SETUP_B
    assert not decision.supported and decision.admission.admitted is False
    assert (decision.qualification_id, decision.difference, decision.profile) == (None, label, setup.key)
    assert decision.admission.reason == (f"not admitted: this run is not exactly setup {setup.letter} "
                                         f"({ca.NOT_THE_SETUP[label]}), so chat stays unavailable")


@pytest.mark.parametrize(("setup", "record", "facts", "rid"), SETUPS, ids=IDS)
@pytest.mark.parametrize(("change", "label"), [
    ({"profile_id": "step4cand-lfm3-20261028T111716Z"}, "model"),
    ({"profile_id": None}, "model"),
    ({"model_set": "lfm2.5-vl"}, "model"),
    ({"code_identity": "cd" * 32}, "build"),
    ({"code_identity": None}, "build_unreadable"),
    ({"platform": dataclasses.replace(PLATFORM, device_model="NVIDIA Jetson Orin Nano Developer Kit")}, "platform"),
    ({"platform": dataclasses.replace(PLATFORM, l4t="36.4.4")}, "platform"),
    ({"platform": dataclasses.replace(PLATFORM, kernel="5.15.136-tegra")}, "platform"),
    ({"platform": dataclasses.replace(PLATFORM, l4t=None)}, "platform"),
    ({"platform": ca.PlatformFacts(None, None, None)}, "platform"),
])
def test_a_run_of_the_setup_that_the_record_did_not_measure_is_told_its_first_difference(
        setup, record, facts, rid, change: dict, label: str) -> None:
    decision = ca.decide(facts(**change), {rid: record()})
    assert not decision.supported and decision.admission.admitted is False
    assert decision.admission.validation_allowed is True  # the guarded validation run stays possible, apart
    assert (decision.state, decision.qualification_id, decision.difference, decision.profile) == (
        ca.VALIDATION_ONLY, rid, label, setup.key)
    assert decision.admission.reason == (f"not admitted: chat qualification {rid} of setup {setup.letter} does not "
                                         f"cover this run ({ca.NOT_COVERED[label]}), so chat stays unavailable")
    assert decision.summary()["difference"] == label


# ---------------------------------------------------------------- a record that is not sound admits nothing


BOTH_SETUPS = [
    ({"status": ca.QualificationStatus.PENDING}, "is pending, not qualified"),
    ({"status": ca.QualificationStatus.WITHDRAWN}, "is withdrawn, not qualified"),
    ({"criteria_passed": None}, "no recorded pass against chat-"),
    ({"criteria_passed": False}, "no recorded pass against chat-"),
    ({"criteria_id": "chat-core-v0"}, "no recorded pass against chat-"),
    ({"criteria_id": "chat-core-v1"}, "no recorded pass against chat-"),  # the earlier reading is not this one
    ({"profile": "another_setup"}, "names no setup that this build defines"),
    ({"profile": ""}, "names no setup that this build defines"),
    ({"options": ()}, "as this build defines it"),
    ({"options": ("feature_controls", "live_preview", "snapshots")}, "as this build defines it"),
    ({"model_set": "lfm2.5-vl"}, "as this build defines it"),
    ({"model_set": "no-such-set"}, "as this build defines it"),
    ({"code_identity": "xyz"}, "lacks its build identity or its full commit"),
    ({"tested_commit": "c" * 12}, "lacks its build identity or its full commit"),
    ({"profile_id": "provisional-demo-20261003T085010Z"}, "provisional"),
    ({"profile_id": "no-such-profile"}, "is not in the registry"),
    ({"llm_sha256": "0" * 64}, "names another model or projector than its resource profile"),
    ({"mmproj_sha256": "0" * 64}, "names another model or projector than its resource profile"),
    ({"llama_commit": "98dc1418e" + "0" * 31}, "names another llama.cpp build than its scene model set"),
    # the set's commit in full: its nine-character prefix followed by anything else is another build
    ({"llama_commit": "19cce6919" + "0" * 31}, "names another llama.cpp build than its scene model set"),
    ({"llama_commit": "19cce6919"}, "names another llama.cpp build than its scene model set"),
    ({"engine_sha256": ""}, "names another detector engine than its resource profile"),
    ({"engine_sha256": "0" * 64}, "names another detector engine than its resource profile"),
    ({"platform": ca.PlatformFacts("a Jetson", None, "5.15")}, "lacks the platform it was measured on"),
    ({"run_dir": ""}, "lacks its run or its boot ID"),
    ({"run_dir": "somewhere-else"}, "lacks its run or its boot ID"),
    ({"boot_id": "not-a-boot-id"}, "lacks its run or its boot ID"),
    ({"qualification_id": "chatqual-another-name"}, "is not filed under its own run's id"),
    ({"evidence_sha256": ()}, "lacks its evidence checksums"),
    ({"evidence_sha256": ((ca.SUMS_NAME, "e" * 64),)}, "lacks its evidence checksums"),
    ({"evidence_sha256": ((ca.REPORT_NAME, "short"),)}, "lacks its evidence checksums"),
    # fix16's two names alone: one reading, no second reading and no audit
    ({"evidence_sha256": ((ca.REPORT_NAME, "d" * 64), (ca.SUMS_NAME, "e" * 64))}, "lacks its evidence checksums"),
    ({"evidence_sha256": ((ca.REPORT_NAME, "d" * 64), (ca.SECOND_READING_NAME, "d" * 64), (ca.SUMS_NAME, "e" * 64))},
     "lacks its evidence checksums"),  # no audit
    ({"evidence_sha256": ((ca.REPORT_NAME, "d" * 64), (ca.SECOND_READING_NAME, "9" * 64), (ca.SUMS_NAME, "e" * 64),
                          (ca.AUDIT_NAME, "f" * 64))}, "its two readings are not the same"),
    ({"evidence_sha256": ((ca.REPORT_NAME, "d" * 64), (ca.SECOND_READING_NAME, "d" * 64), (ca.SUMS_NAME, "e" * 64),
                          (ca.AUDIT_NAME, "d" * 64))}, "repeats one checksum for different evidence"),
    ({"evidence_sha256": ((ca.REPORT_NAME, "d" * 64), (ca.REPORT_NAME, "d" * 64), (ca.SECOND_READING_NAME, "d" * 64),
                          (ca.SUMS_NAME, "e" * 64), (ca.AUDIT_NAME, "f" * 64))}, "lacks its evidence checksums"),
    ({"decision": ""}, "lacks the maintainer's decision or its stated limits"),
    # (the second review) blank is no decision either: the package's builder never counted it, the runtime did
    ({"decision": "  "}, "lacks the maintainer's decision or its stated limits"),
    ({"decision": "\n\t"}, "lacks the maintainer's decision or its stated limits"),
    ({"limitations": ()}, "lacks the maintainer's decision or its stated limits"),
    ({"limitations": (ca.LEGACY_SCOPE,)}, "lacks the maintainer's decision or its stated limits"),
    ({"status": "qualified"}, ", not qualified"),  # the status itself, never a text that reads like it
    ({"criteria_passed": 1}, "no recorded pass against chat-"),  # True, never a value that compares as true
    ({"stream_size": None}, "lacks the size of the picture"),
    ({"stream_size": (640,)}, "lacks the size of the picture"),
    ({"stream_size": (640.0, 480.0)}, "lacks the size of the picture"),
    # every measured value is checked again here, whatever criteria_passed says
    ({"duration_s": 1799.9}, "duration_s 1799.9 is not at least 1800.0"),
    ({"duration_s": None}, "lacks its recorded duration_s"),
    ({"steady_max_bytes": 5_000_000_001}, "steady_max_bytes 5000000001 is not at most 5000000000"),
    ({"peak_bytes": 5_400_000_001}, "peak_bytes 5400000001 is not at most 5400000000"),
    ({"scene_deadline_missed": 1}, "scene_deadline_missed 1 is not exactly 0"),
    ({"scene_enrichment_skipped": 1}, "scene_enrichment_skipped 1 is not exactly 0"),
    ({"chat_delay_max_ms": 2000.1}, "chat_delay_max_ms 2000.1 is not at most 2000.0"),
    ({"chat_grace_ms": 2500}, "chat_grace_ms 2500 is not exactly 1500"),
    ({"questions_answered": 99}, "questions_answered 99 is not at least 100"),
    ({"questions_cancelled_for_scene": 0}, "questions_cancelled_for_scene 0 is not at least 1"),  # never exercised
    ({"questions_cancelled_for_incident": None}, "lacks its recorded questions_cancelled_for_incident"),
    ({"questions_cancelled_for_incident": 0}, "questions_cancelled_for_incident 0 is not at least 1"),
    ({"questions_cancelled_for_incident": 13}, "inconsistent interruption counts"),
    ({"questions_cancelled_for_incident": 1.5}, "inconsistent interruption counts"),
    ({"signals_lost": 1}, "signals_lost 1 is not exactly 0"),
    ({"detector_failures": 2}, "detector_failures 2 is not exactly 0"),
    ({"gate_unreadable": 1}, "gate_unreadable 1 is not exactly 0"),
    ({"processed_fps_min": 13.4}, "processed_fps_min 13.4 is not at least 13.5"),
    ({"deliveries_attempted": 1}, "deliveries_attempted 1 is not exactly 0"),
    ({"guard_status": "guard_stop"}, "was not a run the guard ended at its full duration"),
    ({"gate_samples": 1000}, "lacks the pressure gate's samples for its duration"),
    ({"peak_bytes": True}, "lacks its recorded peak_bytes"),
    # (the review of 24 December 2026) a value that is no number of anything is no measured value: NaN compares
    # false with every limit, and so passed "at most" and "at least" alike
    ({"gate_samples": float("nan")}, "lacks the pressure gate's samples for its duration"),
    ({"gate_samples": float("inf")}, "lacks the pressure gate's samples for its duration"),
    ({"duration_s": float("nan")}, "lacks its recorded duration_s"),
    ({"peak_bytes": float("inf")}, "lacks its recorded peak_bytes"),
    ({"chat_delay_max_ms": float("nan")}, "lacks its recorded chat_delay_max_ms"),
    ({"steady_max_bytes": -1}, "lacks its recorded steady_max_bytes"),
    ({"questions_answered": -5}, "lacks its recorded questions_answered"),
    # (the second review) an integer beyond a float's range raised OverflowError out of the decision itself
    ({"peak_bytes": 10 ** 400}, "lacks its recorded peak_bytes"),
    ({"gate_samples": 10 ** 400}, "lacks the pressure gate's samples for its duration"),
    ({"captures": (("steady", 120.0, 14.9), ("c10", 600.0, float("nan")), ("c20", 1200.0, 14.6),
                   ("end", 1790.0, 14.8))}, "lacks its four status captures"),
    # and figures that cannot be one run's: a steady value above the run's peak, a load longer than the run
    ({"steady_max_bytes": 4_900_000_000, "peak_bytes": 4_000_000_000}, "figures that cannot be one run's"),
    ({"load_span_s": 1900.0}, "figures that cannot be one run's"),
    # beta.2 fix19: the guard's stop and rule, the load, the captures, and every part on throughout
    ({"guard_pressure_stop_bytes": None}, "lacks its recorded guard_pressure_stop_bytes"),
    ({"guard_pressure_stop_bytes": 5_000_000_000}, "guard_pressure_stop_bytes 5000000000 is not exactly 4800000000"),
    ({"swap_rule": ""}, "was not a run under the guard's strict swap rule"),
    ({"swap_rule": "one_page_in_supervised_core_trial"}, "was not a run under the guard's strict swap rule"),
    ({"load_every_s": 3.0}, "load_every_s 3.0 is not exactly 6.0"),
    ({"load_every_s": None}, "lacks its recorded load_every_s"),
    ({"load_span_s": 1499.9}, "load_span_s 1499.9 is not at least 1500.0"),
    ({"workloads_running_captures": 3}, "workloads_running_captures 3 is not exactly 4"),
    ({"workloads_running_captures": None}, "lacks its recorded workloads_running_captures"),
    ({"feature_changes": 1}, "feature_changes 1 is not exactly 0"),
    ({"feature_changes": None}, "lacks its recorded feature_changes"),
    ({"captures": ()}, "lacks its four status captures"),
    ({"captures": (("steady", 120.0, 14.9), ("c10", 600.0, 14.7), ("c20", 1200.0, 14.6))}, "lacks its four status captures"),
    ({"captures": (("steady", 120.0, 14.9), ("c10", 600.0, 14.7), ("c20", 1200.0, 14.6), ("end", 1500.0, 14.8))},
     "lacks its four status captures"),
    ({"captures": (("steady", 120.0, 14.9), ("c10", 600.0, 14.7), ("c20", 1200.0, 14.6), ("end", 1790.0, None))},
     "lacks its four status captures"),
    ({"captures": (("steady", 120.0, 14.9), ("c10", 600.0, 13.4), ("c20", 1200.0, 14.6), ("end", 1790.0, 14.8))},
     "at a capture is not at least 13.5"),
    ({"captures": (("steady", 120.0, 14.9), ("c10", 600.0, 14.7), ("c20", 1200.0, 14.2), ("end", 1790.0, 14.8))},
     "states another lowest frame rate than its captures"),
    ({"captures": 4}, "lacks its status captures"),
]


@pytest.mark.parametrize(("setup", "record", "facts", "rid"), SETUPS, ids=IDS)
@pytest.mark.parametrize(("change", "says"), BOTH_SETUPS)
def test_a_record_that_is_incomplete_unapproved_or_outside_the_limits_admits_nothing(
        setup, record, facts, rid, change: dict, says: str) -> None:
    broken = record(**change)
    problem = ca.record_problem(broken)
    assert problem is not None and says in problem, problem
    decision = ca.decide(facts(), {rid: broken})
    assert not decision.supported and decision.profile == setup.key
    # a record that is filed under another setup, or under none, is not this run's at all: its approval is pending
    assert decision.difference == ("no_record_for_setup" if "profile" in change else "record_invalid")
    statement = ca.support_statement({rid: broken}, identity=IDENTITY)
    assert f"setup {setup.letter} ({setup.says}) is pending" in statement  # nothing is promised from it either
    assert "this build has no approved chat setup" in statement and "is approved for chat" not in statement


@pytest.mark.parametrize(("record", "change", "says"), [
    # setup A reads the 640 x 480 substream and nothing else; setup B a picture larger than the working copy
    (record_a, {"stream_size": (1920, 1080)}, "was measured with another picture than setup A reads"),
    (record_a, {"stream_size": (480, 640)}, "was measured with another picture than setup A reads"),
    (record_b, {"stream_size": (640, 480)}, "was measured with another picture than setup B reads"),
    (record_b, {"stream_size": (1920, 480)}, "was measured with another picture than setup B reads"),
    # setup A has no face workload; setup B's is the one its face admission pins
    (record_a, {"face_admission_id": FACE_ADMISSION.profile_id}, "names a face workload, and setup A has none"),
    (record_a, {"face_model_sha256": FACE_ADMISSION.model_weights.sha256}, "names a face workload, and setup A has none"),
    (record_a, {"face_enrolled": 1}, "names a face workload, and setup A has none"),
    (record_b, {"face_admission_id": ""}, "names another face admission than setup B measures"),
    (record_b, {"face_admission_id": PROFILE}, "names another face admission than setup B measures"),
    (record_b, {"face_model_sha256": "0" * 64}, "names other face weights than its face admission"),
    (record_b, {"face_detector_sha256": ""}, "names other face weights than its face admission"),
    (record_b, {"face_enrolled": None}, "lacks its recorded face_enrolled"),
    (record_b, {"face_enrolled": 0}, "face_enrolled 0 is not exactly 1"),
    (record_b, {"face_enrolled": 2}, "face_enrolled 2 is not exactly 1"),
])
def test_what_one_setup_requires_of_its_record_and_the_other_must_not_have(record, change: dict, says: str) -> None:
    problem = ca.record_problem(record(**change))
    assert problem is not None and says in problem, problem


def test_no_hybrid_of_the_two_setups_is_a_sound_record_and_none_admits_either_run() -> None:
    """Each identifying part of one setup put into the other's record, one at a time and all together: a record
    is one setup with every part of it, or it is nothing."""
    a, b = ca.SETUP_A, ca.SETUP_B
    parts = {"features": "features", "stream_profile": "stream_profile", "criteria_id": "criteria_id",
             "limitations": "scope", "profile": "key"}
    for record, own, other in ((record_a, a, b), (record_b, b, a)):
        for name, source in parts.items():
            value = getattr(other, source)
            hybrid = record(**{name: (value,) if name == "limitations" else value})
            assert ca.record_problem(hybrid) is not None, (own.letter, name)
            registry = {hybrid.qualification_id: hybrid}
            assert not ca.decide(facts_a(), registry).supported and not ca.decide(facts_b(), registry).supported
        everything = record(features=other.features, stream_profile=other.stream_profile, profile=other.key,
                            criteria_id=other.criteria_id, limitations=(other.scope,))
        assert ca.record_problem(everything) is not None  # still the first setup's picture and face fields
    # setup A's numbers filed for setup B (a copied record): the picture and the face workload are not B's
    copied = dataclasses.replace(record_a(), profile=b.key, features=b.features, stream_profile=b.stream_profile,
                                 criteria_id=b.criteria_id, limitations=(b.scope,))
    assert "names another face admission than setup B measures" in ca.record_problem(copied)


@pytest.mark.parametrize(("change"), [
    {"duration_s": 1800.0}, {"steady_max_bytes": 5_000_000_000, "peak_bytes": 5_000_000_000},
    {"peak_bytes": 5_400_000_000},
    {"chat_delay_max_ms": 2000.0}, {"questions_answered": 100}, {"questions_cancelled_for_scene": 1},
    {"gate_samples": 1620}, {"load_span_s": 1500.0},
    {"processed_fps_min": 13.5, "captures": (("steady", 120.0, 14.9), ("c10", 600.0, 13.5), ("c20", 1200.0, 14.6),
                                             ("end", 1790.0, 14.8))},
])
def test_a_value_exactly_at_its_limit_is_inside_it(change: dict) -> None:
    assert ca.record_problem(record_a(**change)) is None and ca.record_problem(record_b(**change)) is None


def test_a_record_states_one_setup_s_limits_and_one_model_s_files() -> None:
    """A record whose own text claims both setups, and one that names a real resource profile of ANOTHER model
    under this setup's model set, are not sound (the runtime refuses such a model pair before; the record itself,
    and what the build says of it, must not say otherwise)."""
    from sentinel.adapters import RESOURCE_PROFILES

    for record, setup, other in ((record_a, ca.SETUP_A, ca.SETUP_B), (record_b, ca.SETUP_B, ca.SETUP_A)):
        both_scopes = record(limitations=(setup.scope, other.scope))
        assert "states another setup's limits beside its own" in ca.record_problem(both_scopes)
        assert ca.record_problem(record(limitations=(setup.scope, "a further limit the maintainer wrote"))) is None
    lfm2 = RESOURCE_PROFILES["step4cand-demo-20261007T090339Z"]  # an accepted profile: of the LFM2 files
    mixed = record_a(profile_id=lfm2.profile_id, llm_sha256=lfm2.llm.sha256, mmproj_sha256=lfm2.mmproj.sha256,
                     engine_sha256=lfm2.engine_sha256)
    assert "measured another model than its scene model set" in ca.record_problem(mixed)
    assert not ca.decide(facts_a(profile_id=lfm2.profile_id), {RID_A: mixed}).supported
    statement = ca.support_statement({RID_A: mixed}, identity=IDENTITY)
    assert "is approved for chat" not in statement


def test_one_measured_run_is_one_record_shared_runs_and_checksums_admit_nothing() -> None:
    """A fabricated second approval made from the first one's evidence: the same run under two ids cannot be (the
    id is the run's), and two records that share a run or any checksum are both unsound."""
    assert ca.repeated(both()) == frozenset()
    same_run = {RID_A: record_a(), RID_B: record_b(run_dir=RUN_A)}
    assert ca.repeated(same_run) == {RID_A, RID_B}
    assert not ca.decide(facts_a(), same_run).supported and not ca.decide(facts_b(), same_run).supported
    assert ca.decide(facts_a(), same_run).difference == "record_invalid"
    report = dict(record_a().evidence_sha256)[ca.REPORT_NAME]
    copied = tuple((name, report if name in (ca.REPORT_NAME, ca.SECOND_READING_NAME) else digest)
                   for name, digest in record_b().evidence_sha256)
    same_report = {RID_A: record_a(), RID_B: record_b(evidence_sha256=copied)}
    assert ca.record_problem(same_report[RID_B]) is None  # sound by itself: only the registry shows the copy
    assert ca.repeated(same_report) == {RID_A, RID_B}
    assert not ca.decide(facts_a(), same_report).supported and not ca.decide(facts_b(), same_report).supported
    statement = ca.support_statement(same_report, identity=IDENTITY)
    assert "is approved for chat" not in statement and RID_A in statement.split("Kept as history")[1]


def test_a_record_filed_under_another_name_or_beside_a_sound_one_changes_nothing() -> None:
    assert not ca.decide(facts_a(), {"chatqual-another-name": record_a()}).supported  # the key is not the record's id
    assert not ca.decide(facts_b(), {"chatqual-another-name": record_b()}).supported
    # a record of a setup and a record that is history never make one another unsound, and three records that
    # share one run are all three unsound
    history = ca.registry()[CHECK23]
    assert ca.repeated({RID_A: record_a(), CHECK23: history}) == frozenset()
    third = record_b(qualification_id="chatqual-obs-20261225t090000z", run_dir=RUN_A)
    assert ca.repeated({RID_A: record_a(), RID_B: record_b(run_dir=RUN_A), third.qualification_id: third}) == {
        RID_A, RID_B, third.qualification_id}
    other = record_a(qualification_id="chatqual-obs-20261225t090000z", run_dir="obs-20261225T090000Z",
                     code_identity="ef" * 32, boot_id="3d6682fa-37f0-49a0-9f38-b598b0d7d403",
                     evidence_sha256=((ca.REPORT_NAME, "4" * 64), (ca.SECOND_READING_NAME, "4" * 64),
                                      (ca.SUMS_NAME, "5" * 64), (ca.AUDIT_NAME, "6" * 64)))
    registry = {RID_A: record_a(), other.qualification_id: other}
    decision = ca.decide(facts_a(), registry)
    assert decision.supported and decision.qualification_id == RID_A
    decision = ca.decide(facts_a(code_identity="ef" * 32), registry)
    assert decision.supported and decision.qualification_id == other.qualification_id
    decision = ca.decide(facts_a(code_identity="00" * 32), registry)
    assert not decision.supported and (decision.qualification_id, decision.difference) == (RID_A, "build")
    # a withdrawn record that sorts first does not hide the sound record's own difference
    withdrawn = dataclasses.replace(other, qualification_id="chatqual-obs-20261222t090000z",
                                    run_dir="obs-20261222T090000Z", status=ca.QualificationStatus.WITHDRAWN,
                                    evidence_sha256=((ca.REPORT_NAME, "7" * 64), (ca.SECOND_READING_NAME, "7" * 64),
                                                     (ca.SUMS_NAME, "8" * 64), (ca.AUDIT_NAME, "9" * 64)))
    decision = ca.decide(facts_a(code_identity="00" * 32), {withdrawn.qualification_id: withdrawn, RID_A: record_a()})
    assert (decision.qualification_id, decision.difference) == (RID_A, "build")
    assert not ca.decide(facts_a(code_identity="ef" * 32), {withdrawn.qualification_id: withdrawn}).supported


def test_nothing_of_the_environment_takes_part_in_the_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SENTINEL_CHAT_ADMITTED", "SENTINEL_CHAT_QUALIFIED", "SENTINEL_CHAT", "CHAT_ADMISSION",
                 "SENTINEL_CHAT_PROFILE", "SENTINEL_CHAT_SETUP"):
        monkeypatch.setenv(name, "1")
    assert ca.decide(facts_a(code_identity=ca.code_identity()), {}).admission is CHAT_ADMISSION
    assert not ca.decide(facts_a(code_identity="00" * 32)).supported
    assert not ca.decide(facts_b(code_identity="00" * 32), both()).supported
    fields = {f.name for f in dataclasses.fields(ca.RunFacts)}
    assert fields == {"features", "stream_profile", "profile_id", "model_set", "device_artifacts", "platform",
                      "code_identity", "options", "notification_channels", "face", "settings"}  # what a run IS


@pytest.mark.parametrize(("setup", "record", "facts", "rid"), SETUPS, ids=IDS)
def test_a_run_whose_configuration_changes_a_measured_value_is_not_the_setup(setup, record, facts, rid) -> None:
    """(The review of 24 December 2026.) A scene deadline of two minutes makes "no missed scene deadline" empty;
    a face result accepted a minute late is another face pipeline. Such a run is not the setup, whatever the
    registry holds: no record is looked at, and the run says so."""
    for settings in (("scene.job_timeout_s",), ("identity.face_pending_max_age_s", "identity.face_result_max_age_s"),
                     ("capture.main_decode_threads",)):
        changed = facts(settings=settings)
        assert ca.setup_of(changed) == (setup, "settings")
        decision = ca.decide(changed, {rid: record()})
        assert not decision.supported and (decision.difference, decision.qualification_id) == ("settings", None)
        assert decision.admission.reason == (f"not admitted: this run is not exactly setup {setup.letter} "
                                             f"({ca.NOT_THE_SETUP['settings']}), so chat stays unavailable")
        assert ca.validation_summary(changed) == {"state": "validation_run", "criteria": None, "profile": None,
                                                  "difference": "settings"}
    assert ca.decide(facts(settings=()), {rid: record()}).supported


# ---------------------------------------------------------------- what was loaded, and what is in effect


def test_an_admission_is_taken_back_when_what_was_loaded_is_not_the_setup() -> None:
    """What a run asked for is not what it runs: the decision precedes loading, so ``confirm`` follows it."""
    a = ca.decide(facts_a(), both())
    b = ca.decide(facts_b(), both())
    assert ca.confirm(a, LOADED_A) is a and ca.confirm(b, LOADED_B) is b
    for decision, loaded, label in [
            (a, dataclasses.replace(LOADED_A, detector=False), "detector_not_loaded"),
            (a, dataclasses.replace(LOADED_A, scene_layers=None), "scene_not_loaded"),
            (a, dataclasses.replace(LOADED_A, scene_layers="24/25"), "scene_not_loaded"),
            (a, dataclasses.replace(LOADED_A, scene_layers="17/17"), "scene_not_loaded"),
            (a, dataclasses.replace(LOADED_A, vision_on_gpu=False), "scene_not_loaded"),
            (b, dataclasses.replace(LOADED_B, detector=False), "detector_not_loaded"),
            (b, dataclasses.replace(LOADED_B, scene_layers="24/25"), "scene_not_loaded"),
            (b, LOADED_A, "face_not_loaded"),  # face recognition asked for, and none loaded
            (b, dataclasses.replace(LOADED_B, face_detection="deepface"), "face_pipeline_not_loaded"),
            (b, dataclasses.replace(LOADED_B, track_once=False), "face_pipeline_not_loaded"),
            (b, dataclasses.replace(LOADED_B, identities=0), "enrollment_count"),
            (b, dataclasses.replace(LOADED_B, identities=2), "enrollment_count"),
            (b, dataclasses.replace(LOADED_B, identities=None), "enrollment_count"),
            # a face stage loaded in a run of the setup without one: not that setup (such a run selects none)
            (a, dataclasses.replace(LOADED_A, face=True), "face_pipeline_not_loaded")]:
        taken = ca.confirm(decision, loaded)
        assert not taken.supported and taken.admission.admitted is False and taken.admission.validation_allowed is True
        assert (taken.state, taken.difference, taken.profile, taken.qualification_id) == (
            ca.VALIDATION_ONLY, label, decision.profile, decision.qualification_id)
        assert ca.NOT_LOADED[label] in taken.admission.reason and "so chat stays unavailable" in taken.admission.reason
    refused = ca.decide(facts_b(), {RID_A: record_a()})
    assert ca.confirm(refused, LOADED_A) is refused  # nothing was admitted: nothing to take back


def test_the_approved_setup_is_in_effect_only_while_every_part_of_it_is_and_another_setup_makes_chat_wait() -> None:
    a = ca.decide(facts_a(), both())
    b = ca.decide(facts_b(), both())
    live_a = ca.LiveFacts(frame=(640, 480), scene_on=True, detector_running=True, scene_running=True)
    live_b = ca.LiveFacts(frame=MAIN_SIZE, scene_on=True, detector_running=True, scene_running=True, face_on=True,
                          face_running=True, identities=1)
    assert ca.effect_problem(a, live_a) is None and ca.effect_problem(b, live_b) is None
    # (the review of 24 December 2026) what a caller does not say is running has not been shown to run: every part
    # defaults closed, and a setup whose measured picture has not been seen in this run is not in effect yet
    assert ca.effect_problem(a, ca.LiveFacts(frame=(640, 480), scene_on=True)) == "detector_unavailable"
    assert ca.effect_problem(b, ca.LiveFacts(frame=MAIN_SIZE, scene_on=True, detector_running=True,
                                             scene_running=True)) == "enrollment_changed"
    assert ca.effect_problem(b, ca.LiveFacts(frame=MAIN_SIZE, scene_on=True, detector_running=True,
                                             scene_running=True, identities=1)) == "face_off"
    for decision, live, label in [
            (a, dataclasses.replace(live_a, frame=None), "no_picture"),
            (b, dataclasses.replace(live_b, frame=None), "no_picture"),
            (a, dataclasses.replace(live_a, detector_running=False), "detector_unavailable"),
            (b, dataclasses.replace(live_b, detector_running=False), "detector_unavailable"),
            (a, dataclasses.replace(live_a, scene_running=False), "scene_unavailable"),  # the scene server is gone
            (b, dataclasses.replace(live_b, scene_running=False), "scene_unavailable"),
            (b, dataclasses.replace(live_b, identities=None), "enrollment_changed"),
            (a, dataclasses.replace(live_a, frame=(1920, 1080)), "frame_size"),  # the main stream under "sub"
            (a, dataclasses.replace(live_a, scene_on=False), "scene_off"),
            (b, dataclasses.replace(live_b, frame=(1920, 1080)), "frame_size"),
            (b, dataclasses.replace(live_b, scene_on=False), "scene_off"),
            (b, dataclasses.replace(live_b, face_on=False), "face_off"),
            (b, dataclasses.replace(live_b, face_running=False), "face_unavailable"),
            (b, dataclasses.replace(live_b, identities=2), "enrollment_changed"),
            (b, dataclasses.replace(live_b, identities=0), "enrollment_changed"),
            (b, dataclasses.replace(live_b, gallery_changed=True), "enrollment_changed")]:
        assert ca.effect_problem(decision, live) == label
    # an approval is of the setup exactly: chat waits for every one of these, never only says so
    assert set(ca.HOLDS) == set(ca.NOT_IN_EFFECT) == set(ca.HOLD_REASON) == {
        "no_picture", "frame_size", "detector_unavailable", "enrollment_changed", "face_off", "face_unavailable",
        "scene_off", "scene_unavailable"}
    # each is said as a wait of the questions about the picture, but the three that cannot end within a run (the
    # runtime keeps a changed enrollment until its stop, and restarts neither a scene model nor a face worker that
    # stopped): those are said as closed until the next start
    assert ca.UNTIL_RESTART == ("enrollment_changed", "face_unavailable", "scene_unavailable")
    for key, reason in ca.HOLD_REASON.items():
        if key in ca.UNTIL_RESTART:
            assert reason == f"picture questions are closed until Sentinel is started again: {ca.NOT_IN_EFFECT[key]}"
        else:
            assert reason == f"picture questions wait: {ca.NOT_IN_EFFECT[key]}"
    assert "could not be read" in ca.NOT_IN_EFFECT["enrollment_changed"]  # a gallery the follower could not look at
    # another picture and another enrollment come before a part that is merely off: chat waits for them
    assert ca.effect_problem(b, dataclasses.replace(live_b, face_on=False, identities=2)) == "enrollment_changed"
    refused = ca.decide(facts_b(), {RID_A: record_a()})
    assert ca.effect_problem(refused, dataclasses.replace(live_b, identities=5)) is None  # nothing is in effect


def test_an_approval_is_pending_only_where_none_names_this_build_and_never_where_one_exists() -> None:
    """The third review: "its approval for this build is pending" was said of every run that no record covered,
    also where a sound approval of this very build exists and does not cover the device; and the launcher said
    "not covered by an approval" of a record that names another build, which is history here. One rule for the
    runtime, the page and the launcher (start.sh mirrors PENDING_DIFFERENCES)."""
    assert ca.PENDING_DIFFERENCES == ("no_record_for_setup", "record_invalid", "build", "build_unreadable")
    assert ca.approval_of(None) == "pending"
    assert ca.approval_of(ca.decide(facts_a(), {})) == "pending"  # an empty registry
    assert ca.approval_of(ca.decide(facts_a(), {RID_B: record_b()})) == "pending"  # only the other setup's
    assert ca.approval_of(ca.decide(facts_a(), {RID_A: record_a(status=ca.QualificationStatus.PENDING)})) == "pending"
    earlier = ca.decide(facts_a(), {RID_A: record_a(code_identity="0" * 64)})
    assert (earlier.difference, ca.approval_of(earlier)) == ("build", "pending")  # history: no approval of THIS build
    covered = ca.decide(facts_a(), both())
    assert covered.supported and ca.approval_of(covered) == "recorded"
    elsewhere = ca.decide(facts_a(platform=dataclasses.replace(PLATFORM, kernel="5.15.999-another")), both())
    assert (elsewhere.difference, ca.approval_of(elsewhere)) == ("platform", "not_covering")
    for difference in ca.NOT_COVERED:  # every difference of a record is one or the other, and none is both
        assert (difference in ca.PENDING_DIFFERENCES) is (difference not in ca.NOT_COVERING_DIFFERENCES), difference
    assert ca.NOT_COVERING_DIFFERENCES == ("model", "platform") and ca.BUILD_DIFFERENCES == ("build", "build_unreadable")


def another_record_a(run: str, digests: str, **changes: Any) -> tuple[str, ca.ChatQualification]:
    """A second SYNTHETIC sound record of setup A: another run, its own id and its own evidence checksums."""
    import chat_approvals

    values = chat_approvals._record(ca.SETUP_A, run, digests, "7c1d2a90-3f5e-4b6a-8c9d-0e1f2a3b4c5d",
                                    stream_size=ca.SUB_FRAME)
    values.update(changes)
    return ca.record_id_for(run), ca.ChatQualification(**values)


def test_what_is_said_of_an_approval_is_what_the_registry_holds_whatever_else_differs_and_whatever_the_ids() -> None:
    """The fourth review: the label rested on the first difference of the first sound record, and that did not
    establish which build the record names. The model was compared before the build, so a record of ANOTHER build
    read as "an approval of this build exists and does not cover this run" as soon as the run's scene profile also
    differed. And of two sound records the one with the smaller id was reported: an earlier build's record hid an
    approval of this very build that does not cover the device, which was then said to be pending."""
    # (a) one sound record of another build; the run also uses another accepted scene profile
    other_profile = next(name for name in sorted(RESOURCE_PROFILES) if name != PROFILE)
    earlier = {RID_A: record_a(code_identity="0" * 64)}
    for facts in (facts_a(), facts_a(profile_id=other_profile), facts_a(model_set="another-set"),
                  facts_a(platform=dataclasses.replace(PLATFORM, kernel="5.15.999-another"))):
        decided = ca.decide(facts, earlier)
        assert (decided.supported, decided.difference, ca.approval_of(decided)) == (False, "build", "pending")
    # a build that cannot be read is compared with nothing: never "an approval of this build exists"
    unreadable = ca.decide(facts_a(code_identity=None, profile_id=other_profile), both())
    assert (unreadable.difference, ca.approval_of(unreadable)) == ("build_unreadable", "pending")
    # (b) two sound records of setup A: one of an earlier build, one of THIS build measured on another device.
    # Whichever id sorts first, the record of this build is the one reported
    elsewhere = dataclasses.replace(PLATFORM, device_model="another device")
    for old_run, new_run in (("obs-20261201T100000Z", "obs-20261226T100000Z"),
                             ("obs-20261226T100000Z", "obs-20261201T100000Z")):
        old_id, old = another_record_a(old_run, "123", code_identity="0" * 64)
        new_id, new = another_record_a(new_run, "456", platform=elsewhere)
        records = {old_id: old, new_id: new}
        assert ca.record_problem(old) is None and ca.record_problem(new) is None and not ca.repeated(records)
        decided = ca.decide(facts_a(), records)
        assert (decided.supported, decided.difference, decided.qualification_id) == (False, "platform", new_id)
        assert ca.approval_of(decided) == "not_covering"
        assert f"chat qualification {new_id} of setup A does not cover this run" in decided.admission.reason
        # and the same registry on the device that was measured: admitted by the record of this build
        covered = ca.decide(facts_a(platform=elsewhere), records)
        assert covered.supported and covered.qualification_id == new_id


# ---------------------------------------------------------------- what the build says of itself


def test_the_statement_names_each_setup_as_approved_or_pending_for_this_build_only() -> None:
    nothing = ca.support_statement({}, identity=IDENTITY)
    assert nothing.startswith("this build has no approved chat setup: setup A (") and "Kept as history" not in nothing
    assert f"setup A ({ca.SETUP_A.says}) is pending: no record of this build approves it" in nothing
    assert f"setup B ({ca.SETUP_B.says}) is pending: no record of this build approves it" in nothing
    assert "only a guarded --chat-validation run may ask the model" in nothing
    only_a = ca.support_statement({RID_A: record_a()}, identity=IDENTITY)
    assert only_a.startswith("this build's chat approvals, each for exactly one setup: ")
    assert f"setup A ({ca.SETUP_A.says}) is approved for chat by {RID_A} (" in only_a and "L4T 36.4.7" in only_a
    assert f"setup B ({ca.SETUP_B.says}) is pending" in only_a and RID_B not in only_a
    only_b = ca.support_statement({RID_B: record_b()}, identity=IDENTITY)
    assert f"setup B ({ca.SETUP_B.says}) is approved for chat by {RID_B} (" in only_b
    assert f"setup A ({ca.SETUP_A.says}) is pending" in only_b
    all_of_it = ca.support_statement(both(), identity=IDENTITY)
    assert ") is pending:" not in all_of_it and RID_A in all_of_it and RID_B in all_of_it
    assert "On an approved setup --chat needs no --chat-validation" in all_of_it


def test_a_record_of_another_build_is_history_and_never_said_to_qualify_this_one() -> None:
    """The stale assumption of fix16 to fix18: every sound record was said to qualify "this build", whichever build
    it named. A record is this build's only when it names this build's own identity."""
    statement = ca.support_statement(both(), identity="cd" * 32)  # sound records, of another build
    assert statement.startswith("this build has no approved chat setup: ")
    assert "is approved for chat" not in statement and "this build's chat approvals" not in statement
    assert f"Kept as history, admitting nothing in this build: {RID_A}, {RID_B} (" in statement
    assert not ca.decide(facts_a(code_identity="cd" * 32), both()).supported
    here = ca.code_identity()
    assert "is approved for chat" not in ca.support_statement(both())  # the default: this build's own identity
    mine = ca.support_statement(both(code_identity=here))
    assert f"is approved for chat by {RID_A}" in mine and f"is approved for chat by {RID_B}" in mine


# ---------------------------------------------------------------- the earlier record: kept, and history


def test_check_23_is_kept_exactly_as_it_was_approved_and_is_history_in_this_build() -> None:
    """Check 23 (criteria chat-core-v1) approved core monitoring with chat on the substream for the build
    3cfc98a4... and nothing else. It stays in the registry as it was; it admits nothing here, even for a run that
    names its build, and the build is never said to be qualified by it."""
    assert list(ca.registry()) == [CHECK23, CHECK24]
    approved = CHAT_QUALIFICATIONS[CHECK23]
    assert approved.status is ca.QualificationStatus.QUALIFIED and approved.code_identity == OLD_IDENTITY
    assert approved.tested_commit == "558ccc5f1c75a3de6da3c10295a7d3c6d2528184"
    assert dict(approved.evidence_sha256) == {
        ca.REPORT_NAME: "1b1dfcde99bac2765f6df916e2dfbe7893f0c9a02a342f62a5a0ad5494e7438e",
        "SHA256SUMS": "f03992ef3b3758d46495b384c7a0665440a53706f27db1b7907e7b3e69ca8cf0"}
    assert (approved.questions_answered, approved.questions_cancelled_for_incident, approved.duration_s) == (
        233, 1, 1800.0)
    assert approved.decision == "Check 23, 2026-12-23. Maintainer approved the uncued incident interruption for beta.2."
    # what it never stated keeps the meaning it had when it was approved
    assert (approved.criteria_id, approved.features, approved.stream_profile, approved.limitations, approved.profile) == (
        "chat-core-v1", ("core", "scene", "chat"), "sub", (ca.LEGACY_SCOPE,), "")
    assert "WITHOUT face recognition, one camera substream at 640x480" in ca.LEGACY_SCOPE
    assert ca.is_history(approved)
    problem = ca.record_problem(approved)
    assert problem == (f"chat qualification {CHECK23} was made under the earlier criteria chat-core-v1 and names no "
                       "setup: it is kept as history and admits nothing in this build")
    here = ca.code_identity()
    assert here != OLD_IDENTITY  # the runtime's files changed with fix19: another build than the one it names
    for run in (facts_a(code_identity=here), facts_a(code_identity=OLD_IDENTITY), facts_b(code_identity=here),
                facts_b(code_identity=OLD_IDENTITY)):
        decision = ca.decide(run, {CHECK23: approved})
        assert not decision.supported and decision.difference == "no_record_for_setup"
        assert decision.qualification_id is None and CHECK23 not in decision.admission.reason
    statement = ca.support_statement({CHECK23: approved})
    assert statement.startswith("this build has no approved chat setup: ")
    assert f"Kept as history, admitting nothing in this build: {CHECK23} (" in statement
    assert "is approved for chat" not in statement
    assert ca.support_statement({CHECK23: approved}, identity=OLD_IDENTITY) == statement  # nor would naming its build make it current


def test_24_december_approves_only_chat_on_the_earlier_measured_dashboard() -> None:
    record = ca.registry()[CHECK24]
    here = ca.code_identity()
    assert record.code_identity != here
    assert record.code_identity == "10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e"
    assert record.tested_commit == "7c0fa5cc75020b6b2f54d5214bd04d8d9ae3dbcc"
    assert record.status is ca.QualificationStatus.QUALIFIED and ca.record_problem(record) is None
    assert record.profile == ca.SETUP_B.key and record.criteria_id == "chat-face-v1"
    assert record.stream_size == (2304, 1296) and record.face_enrolled == 1
    assert (record.questions_answered, record.questions_cancelled_for_incident, record.duration_s) == (201, 2, 1800.0)
    report = "13d5003423166041c114a95a5b99ccd761adcd310f3b3ea238894f48ce95dcdf"
    assert dict(record.evidence_sha256) == {
        ca.REPORT_NAME: report,
        "chat-qualification-second-reading.json": report,
        "SHA256SUMS": "279baf7719fe31688cac3c31b3fb65079055061e20711094b02882bffd52bf74",
        "chat-qualification-audit.json": "14a6b52ffd6dfea4c865d6dc0a77ef015af027a7a8ac80605f12ac54bf99eef9",
    }
    assert "timing deviations" in record.decision and "Three cued long requests completed normally" in record.note
    assert "face recognition and identity retention stay experimental" in record.limitations[0]
    assert not ca.decide(facts_b(code_identity=OLD_IDENTITY)).supported
    a = ca.decide(facts_a(code_identity=here, platform=record.platform))
    assert not a.supported and a.difference == "no_record_for_setup" and a.qualification_id is None
    # By itself the record does not cover this build: it names the build that was measured, and nothing else.
    alone = ca.decide(facts_b(code_identity=here, platform=record.platform), extensions={})
    assert not alone.supported and alone.difference == "build" and alone.qualification_id == CHECK24
    assert not ca.decide(facts_b(code_identity=here, platform=record.platform), dict(ca.registry())).supported
    # (25 December 2026) The owner extended its approval once, to this build: the decision rests on that extension
    # and states it, and the build's own statement says so and never that a record approves this build.
    b = ca.decide(facts_b(code_identity=here, platform=record.platform))
    assert b.supported and b.qualification_id == CHECK24 and b.extension == "chatext-obs-20261224t151503z-20261225"
    current, history = ca.support_statement().split("Kept as history")
    assert CHECK23 in history and CHECK24 not in history and CHECK23 not in current
    assert f"is supported for chat by the owner-approved extension chatext-obs-20261224t151503z-20261225 of {CHECK24}" in current
    assert current.count("is pending:") == 1 and "is approved for chat by" not in current
    assert "was not retested live" in current
    # The exact measured runtime still qualifies, the ordinary way. Its approval cannot transfer by itself.
    measured = ca.decide(facts_b(code_identity=record.code_identity, platform=record.platform))
    assert measured.supported and measured.qualification_id == CHECK24 and measured.extension is None
    current, history = ca.support_statement(identity=record.code_identity).split("Kept as history")
    assert f"is approved for chat by {CHECK24}" in current and CHECK23 not in current
    assert CHECK23 in history and CHECK24 not in history


def test_the_registry_file_is_data_only() -> None:
    """The one file outside the build's identity must not be able to decide anything: a docstring, its imports and
    one mapping of string keys to ChatQualification(...) calls with literal arguments, each key once. (25 December
    2026: and a second mapping, of the owner's one extension, held to the same form: ``extension_mapping_is_data``.)"""
    source = Path(sentinel.__file__).resolve().parent / ca.REGISTRY_FILE
    tree = ast.parse(source.read_text(encoding="utf-8"))
    body = list(tree.body)
    assert isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)  # the docstring
    imports = [node for node in body[1:] if isinstance(node, ast.ImportFrom)]
    assert [(node.module, node.level, sorted(alias.name for alias in node.names)) for node in imports] == [
        ("__future__", 0, ["annotations"]), ("collections.abc", 0, ["Mapping"]), ("types", 0, ["MappingProxyType"]),
        ("chat_admission", 1, ["ChatExtension", "ChatQualification", "ExtensionStatus", "PlatformFacts",
                               "QualificationStatus"])]
    assignment, extensions = [node for node in body[1:] if not isinstance(node, ast.ImportFrom)]
    extension_mapping_is_data(extensions)
    assert isinstance(assignment, ast.AnnAssign) and assignment.target.id == "CHAT_QUALIFICATIONS"
    call = assignment.value
    assert isinstance(call, ast.Call) and call.func.id == "MappingProxyType" and len(call.args) == 1
    entries = call.args[0]
    assert isinstance(entries, ast.Dict)
    keys = [key.value for key in entries.keys]
    assert keys == list(CHAT_QUALIFICATIONS) and len(set(keys)) == len(keys)  # a repeated key would hide an entry
    allowed = {"ChatQualification", "PlatformFacts", "QualificationStatus"}
    for key, value in zip(keys, entries.values):
        assert isinstance(value, ast.Call) and value.func.id == "ChatQualification" and not value.args
        assert next(k.value.value for k in value.keywords if k.arg == "qualification_id") == key
        stated = {k.arg for k in value.keywords}
        if "profile" in stated:
            # a record of this build's kind states which setup it is for in full: nothing of it is left to a default
            # (the defaults of features and stream are the earlier form's, which are also setup A's)
            assert {"profile", "features", "stream_profile", "options", "criteria_id", "limitations", "stream_size",
                    "engine_sha256", "guard_pressure_stop_bytes", "swap_rule", "captures"} <= stated, key
        for node in ast.walk(value):
            assert isinstance(node, (ast.Call, ast.keyword, ast.Constant, ast.Tuple, ast.Name, ast.Attribute, ast.Load,
                                     ast.UnaryOp, ast.USub)), ast.dump(node)
            if isinstance(node, ast.Name):
                assert node.id in allowed, node.id  # no function, no module, no value computed from the build
            if isinstance(node, ast.Attribute):
                assert isinstance(node.value, ast.Name) and node.value.id == "QualificationStatus"


def extension_mapping_is_data(assignment: ast.AST) -> None:
    """The registry's second mapping (the owner's decision of 25 December 2026): CHAT_EXTENSIONS, string keys to
    ChatExtension(...) calls whose every argument is given by name as a literal (texts, and tuples of texts), with
    the status as ExtensionStatus.<NAME>. No name, call or expression that could compute anything from the build."""
    from sentinel.scene.chat_qualifications import CHAT_EXTENSIONS

    assert isinstance(assignment, ast.AnnAssign) and assignment.target.id == "CHAT_EXTENSIONS"
    call = assignment.value
    assert isinstance(call, ast.Call) and call.func.id == "MappingProxyType" and len(call.args) == 1
    entries = call.args[0]
    assert isinstance(entries, ast.Dict)
    keys = [key.value for key in entries.keys]
    assert keys == list(CHAT_EXTENSIONS) and len(set(keys)) == len(keys) and len(keys) <= 1  # the rule knows one
    fields = {field.name for field in dataclasses.fields(ca.ChatExtension)}
    for key, value in zip(keys, entries.values):
        assert ca.EXTENSION_ID.fullmatch(key) and not ca.RECORD_ID.fullmatch(key)
        assert isinstance(value, ast.Call) and value.func.id == "ChatExtension" and not value.args
        assert {k.arg for k in value.keywords} == fields  # nothing of an extension is left to a default
        assert next(k.value.value for k in value.keywords if k.arg == "extension_id") == key
        for keyword in value.keywords:
            if keyword.arg == "status":
                status = keyword.value
                assert isinstance(status, ast.Attribute) and isinstance(status.value, ast.Name)
                assert status.value.id == "ExtensionStatus"
                continue
            for node in ast.walk(keyword.value):
                assert isinstance(node, (ast.Constant, ast.Tuple, ast.Load)), (keyword.arg, ast.dump(node))
                assert not isinstance(node, ast.Constant) or isinstance(node.value, str), keyword.arg


# ---------------------------------------------------------------- the build identity


def copy_of_the_package(tmp_path: Path) -> Path:
    target = tmp_path / "sentinel"
    shutil.copytree(Path(sentinel.__file__).resolve().parent, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def test_the_build_identity_is_the_same_for_two_copies_and_changes_with_any_runtime_file(tmp_path: Path) -> None:
    here = ca.code_identity()
    assert ca.HEX64.fullmatch(here) and ca.code_identity() == here
    copy = copy_of_the_package(tmp_path / "a")
    assert ca.code_identity(copy) == here  # another place, the same files: one build
    for name, change in (("scene/chat.py", "\n# a comment\n"), ("web/dashboard.js", "\n// a comment\n"),
                         ("web/dashboard.css", "\n/* a comment */\n"), ("scene/chat_admission.py", "\n# x\n"),
                         ("scene/scene_report.gbnf", "\n# x\n")):
        changed = copy_of_the_package(tmp_path / name.replace("/", "_"))
        with (changed / name).open("a", encoding="utf-8") as handle:
            handle.write(change)
        assert ca.code_identity(changed) != here, name
    added = copy_of_the_package(tmp_path / "added")
    (added / "scene" / "extra.py").write_text("X = 1\n")
    assert ca.code_identity(added) != here
    removed = copy_of_the_package(tmp_path / "removed")
    (removed / "scene" / "chat_budget.py").unlink()
    assert ca.code_identity(removed) != here


def test_the_registry_file_and_files_that_are_not_the_runtimes_do_not_change_the_identity(tmp_path: Path) -> None:
    here = ca.code_identity()
    copy = copy_of_the_package(tmp_path)
    with (copy / ca.REGISTRY_FILE).open("a", encoding="utf-8") as handle:
        handle.write("\n# a record was added here\nEXTRA = 1\n")
    assert ca.code_identity(copy) == here  # the commit that adds a record does not change the build it names
    (copy / "scene" / "__pycache__").mkdir(exist_ok=True)
    (copy / "scene" / "__pycache__" / "chat.cpython-310.pyc").write_bytes(b"\0compiled")
    (copy / "NOTES.md").write_text("not a file of the runtime\n")
    assert ca.code_identity(copy) == here
    with pytest.raises(OSError):
        ca.code_identity(tmp_path / "nothing-here")
    assert (ca.REGISTRY_FILE, ca.IDENTITY_SUFFIXES) == ("scene/chat_qualifications.py", (".py", ".js", ".css", ".gbnf"))


def test_the_platform_is_read_from_the_device_and_what_cannot_be_read_matches_no_record(tmp_path: Path) -> None:
    (tmp_path / "proc" / "device-tree").mkdir(parents=True)
    (tmp_path / "etc").mkdir()
    (tmp_path / "proc" / "device-tree" / "model").write_bytes(
        b"NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super\0")
    (tmp_path / "etc" / "nv_tegra_release").write_text(
        "# R36 (release), REVISION: 4.7, GCID: 42132812, BOARD: generic, EABI: aarch64, DATE: Thu Sep 18 2025\n")
    assert ca.read_platform(tmp_path, kernel="5.15.148-tegra") == PLATFORM
    (tmp_path / "etc" / "nv_tegra_release").write_text("something else\n")
    unread = ca.read_platform(tmp_path, kernel="5.15.148-tegra")
    assert unread.l4t is None and not unread.complete()
    assert ca.decide(facts_a(platform=unread), {RID_A: record_a()}).difference == "platform"
    nowhere = ca.read_platform(tmp_path / "no-such-root", kernel="6.8.0")
    assert (nowhere.device_model, nowhere.l4t) == (None, None) and not nowhere.complete()


def test_every_file_a_record_could_name_is_in_the_registries_it_checks() -> None:
    assert PROFILE in RESOURCE_PROFILES and RESOURCE_PROFILES[PROFILE].llm.sha256 == SET.model.sha256
    assert LFM3_LLAMA_CPP_COMMIT[:9] in SET.llama_build and SET.key == ca.SCENE_MODEL_SET
    assert ca.HEX64.fullmatch(RESOURCE_PROFILES[PROFILE].engine_sha256)
    assert FACE_ADMISSION.profile_id == ca.MAIN_FACE.admission_id
    assert ca.HEX64.fullmatch(FACE_ADMISSION.model_weights.sha256) and ca.HEX64.fullmatch(
        FACE_ADMISSION.detector_weights.sha256)
    assert ca.record_id_for("obs-20261224T100000Z") == "chatqual-obs-20261224t100000z" == RID_A
