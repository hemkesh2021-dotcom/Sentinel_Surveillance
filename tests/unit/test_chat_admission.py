"""Beta.2 fix16: whether chat is admitted in a run is ONE decision, made from records and from what the run is.

``scene.chat_admission.decide`` compares a run (its features, stream, scene profile and model set, the device as it
reports itself, and the SHA-256 of this build's own runtime files) with the chat qualification records the build
carries (``scene.chat_qualifications``). The owner-approved record and the empty-registry fallback are tested
separately. A sound record admits exactly the run it measured and nothing else, each difference by its own
name; a record that is incomplete, not approved or outside the predeclared limits admits nothing, whatever its
status says; no environment value or flag takes part; the build identity changes with any file of the runtime and
does not change with the registry file, so that the commit that adds a record does not change what it names.

Synthetic records are supplied explicitly. Only the check 23 test depends on the packaged registry.
"""

from __future__ import annotations

import dataclasses
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner"))

import sentinel  # noqa: E402
from sentinel.adapters import RESOURCE_PROFILES, STEP4_MAX_PEAK_BYTES, STEP4_TARGET_STEADY_BYTES  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.analyzer import SIDE_GRACE_S  # noqa: E402
from sentinel.scene.chat import CHAT_ADMISSION, ChatAdmission  # noqa: E402
from sentinel.scene.chat_qualifications import CHAT_QUALIFICATIONS  # noqa: E402
from sentinel.scene.models import LFM3_LLAMA_CPP_COMMIT, scene_model_set  # noqa: E402

PROFILE = "step4cand-lfm3cap-20261028T174508Z"  # the accepted scene profile of the capped LFM3 launch (D107)
SET = scene_model_set("lfm3-vl")
PLATFORM = ca.PlatformFacts("NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super", "36.4.7",
                            "5.15.148-tegra")
IDENTITY = "ab" * 32
RID = "chatqual-synthetic-0001"


def record(**changes) -> ca.ChatQualification:
    """A SYNTHETIC sound record: every value inside the limits, for a build whose identity is IDENTITY."""
    values = dict(
        qualification_id=RID, status=ca.QualificationStatus.QUALIFIED, code_identity=IDENTITY, tested_commit="c" * 40,
        profile_id=PROFILE, model_set="lfm3-vl", llm_sha256=SET.model.sha256, mmproj_sha256=SET.mmproj.sha256,
        llama_commit=LFM3_LLAMA_CPP_COMMIT, platform=PLATFORM, criteria_passed=True,
        run_dir="obs-20261224T100000Z", boot_id="1b4460d8-15de-478e-9d16-93769eb5b2e1",
        evidence_sha256=((ca.REPORT_NAME, "d" * 64), ("SHA256SUMS", "e" * 64)),
        duration_s=1800.0, guard_status="duration_stop", steady_max_bytes=3_900_000_000, peak_bytes=3_950_000_000,
        scene_deadline_missed=0, scene_enrichment_skipped=0, chat_delay_max_ms=1600.0, chat_grace_ms=1500,
        questions_answered=140, questions_cancelled_for_scene=12, questions_cancelled_for_incident=1,
        signals_lost=0, detector_failures=0,
        gate_samples=1790, gate_unreadable=0, processed_fps_min=14.6, deliveries_attempted=0,
        decision="SYNTHETIC: no maintainer decided anything; a test fixture")
    values.update(changes)
    return ca.ChatQualification(**values)


def facts(**changes) -> ca.RunFacts:
    values = dict(features=("core", "scene", "chat"), stream_profile="sub", profile_id=PROFILE, model_set="lfm3-vl",
                  device_artifacts=False, platform=PLATFORM, code_identity=IDENTITY)
    values.update(changes)
    return ca.RunFacts(**values)


# ---------------------------------------------------------------- this build


def test_check23_admits_exactly_the_measured_monitoring_profile() -> None:
    name = "chatqual-obs-20261223t153101z"
    assert list(ca.registry()) == [name]
    approved = CHAT_QUALIFICATIONS[name]
    assert ca.record_problem(approved) is None
    assert approved.tested_commit == "558ccc5f1c75a3de6da3c10295a7d3c6d2528184"
    assert dict(approved.evidence_sha256)[ca.REPORT_NAME] == (
        "1b1dfcde99bac2765f6df916e2dfbe7893f0c9a02a342f62a5a0ad5494e7438e")
    assert (approved.questions_answered, approved.questions_cancelled_for_incident) == (233, 1)
    actual = facts(code_identity=ca.code_identity())
    decision = ca.decide(actual)
    assert decision.supported and decision.qualification_id == name
    assert name in ca.support_statement()
    for change in [dict(features=(*actual.features, "face")), dict(stream_profile="main"),
                   dict(device_artifacts=True), dict(code_identity="0" * 64), dict(model_set="other"),
                   dict(platform=dataclasses.replace(PLATFORM, kernel="other"))]:
        assert not ca.decide(dataclasses.replace(actual, **change)).supported


def test_empty_registry_still_requires_validation() -> None:
    decision = ca.decide(facts(code_identity=ca.code_identity()), {})
    assert decision.admission is CHAT_ADMISSION and not decision.supported
    assert (decision.state, decision.qualification_id, decision.difference) == (
        ca.VALIDATION_ONLY, None, "no_qualification_record")
    assert decision.summary() == {"state": "validation_only", "criteria": "chat-core-v1",
                                  "difference": "no_qualification_record"}
    assert "carries no chat qualification record" in ca.support_statement({})
    assert "only a guarded --chat-validation run may ask the model" in ca.support_statement({})


def test_the_limits_are_the_ones_already_decided_and_the_new_ones_are_few() -> None:
    import alpha_check

    assert ca.STEADY_LIMIT_BYTES == STEP4_TARGET_STEADY_BYTES == alpha_check.STEADY_LIMIT == 5_000_000_000
    assert ca.PEAK_LIMIT_BYTES == STEP4_MAX_PEAK_BYTES == alpha_check.PEAK_LIMIT == 5_400_000_000
    assert ca.MAX_CHAT_DELAY_MS == alpha_check.MAX_CHAT_DELAY_MS == 2000.0
    assert ca.GRACE_MS == alpha_check.GRACE_MS == round(SIDE_GRACE_S * 1000) == 1500
    assert (ca.MIN_DURATION_S, ca.MIN_ANSWERED, ca.MIN_PROCESSED_FPS, ca.MIN_GATE_SAMPLE_SHARE) == (
        1800.0, 100, 13.5, 0.9)  # Owner decision, 22 December 2026, before qualification.


# ---------------------------------------------------------------- a sound record admits exactly its own run


def test_a_sound_record_admits_the_run_it_measured_and_says_what_it_rests_on() -> None:
    assert ca.record_problem(record()) is None
    decision = ca.decide(facts(), {RID: record()})
    assert decision.supported and (decision.state, decision.qualification_id, decision.difference) == (
        ca.SUPPORTED, RID, None)
    admission = decision.admission
    assert isinstance(admission, ChatAdmission) and admission.admitted and admission.validation_allowed is False
    assert admission.reason == f"admitted: chat qualification {RID} covers this build, model, device and selection"
    assert admission.evidence.startswith(f"{RID}: chat-core-v1, run obs-20261224T100000Z of commit cccccccccccc; ")
    assert decision.summary() == {"state": "supported", "criteria": "chat-core-v1", "qualification": RID}
    statement = ca.support_statement({RID: record()})
    assert RID in statement and "L4T 36.4.7" in statement and "no face recognition" in statement
    assert "On that combination --chat needs no --chat-validation" in statement


@pytest.mark.parametrize(("change", "label"), [
    ({"features": ("core", "face", "scene", "chat")}, "features_face"),
    ({"features": ("core", "scene")}, "features"),
    ({"features": ("core", "chat")}, "features"),
    ({"device_artifacts": True}, "device_artifacts"),
    ({"stream_profile": "main_single"}, "stream_profile"),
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
def test_any_other_run_is_not_admitted_and_is_told_its_first_difference(change: dict, label: str) -> None:
    decision = ca.decide(facts(**change), {RID: record()})
    assert not decision.supported and decision.admission.admitted is False
    assert decision.admission.validation_allowed is True  # the guarded validation run stays possible, apart
    assert (decision.state, decision.qualification_id, decision.difference) == (ca.VALIDATION_ONLY, RID, label)
    assert decision.admission.reason == (f"not admitted: chat qualification {RID} does not cover this run "
                                         f"({ca.DIFFERENCES[label]}), so chat stays unavailable")
    assert decision.summary()["difference"] == label


# ---------------------------------------------------------------- a record that is not sound admits nothing


@pytest.mark.parametrize(("change", "says"), [
    ({"status": ca.QualificationStatus.PENDING}, "is pending, not qualified"),
    ({"status": ca.QualificationStatus.WITHDRAWN}, "is withdrawn, not qualified"),
    ({"criteria_passed": None}, "no recorded pass against chat-core-v1"),
    ({"criteria_passed": False}, "no recorded pass against chat-core-v1"),
    ({"criteria_id": "chat-core-v0"}, "no recorded pass against chat-core-v1"),
    ({"features": ("core", "face", "scene", "chat")}, "is not for core monitoring with scene analysis and chat"),
    ({"stream_profile": "main_single"}, "is not for core monitoring with scene analysis and chat"),
    ({"code_identity": "xyz"}, "lacks its build identity or its full commit"),
    ({"tested_commit": "c" * 12}, "lacks its build identity or its full commit"),
    ({"profile_id": "provisional-demo-20261003T085010Z"}, "provisional"),
    ({"profile_id": "no-such-profile"}, "is not in the registry"),
    ({"llm_sha256": "0" * 64}, "names another model or projector than its resource profile"),
    ({"llama_commit": "98dc1418e" + "0" * 31}, "names another llama.cpp build than its scene model set"),
    ({"model_set": "lfm2.5-vl"}, "names another llama.cpp build than its scene model set"),
    ({"model_set": "no-such-set"}, "names another llama.cpp build than its scene model set"),
    ({"platform": ca.PlatformFacts("a Jetson", None, "5.15")}, "lacks the platform it was measured on"),
    ({"run_dir": ""}, "lacks its run or its boot ID"),
    ({"boot_id": "not-a-boot-id"}, "lacks its run or its boot ID"),
    ({"evidence_sha256": ()}, "lacks its evidence checksums"),
    ({"evidence_sha256": (("SHA256SUMS", "e" * 64),)}, "lacks its evidence checksums"),
    ({"evidence_sha256": ((ca.REPORT_NAME, "short"),)}, "lacks its evidence checksums"),
    ({"decision": ""}, "lacks the maintainer's decision or its stated limits"),
    ({"limitations": ()}, "lacks the maintainer's decision or its stated limits"),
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
])
def test_a_record_that_is_incomplete_unapproved_or_outside_the_limits_admits_nothing(change: dict, says: str) -> None:
    broken = record(**change)
    problem = ca.record_problem(broken)
    assert problem is not None and says in problem, problem
    decision = ca.decide(facts(), {RID: broken})
    assert not decision.supported and decision.difference == "record_invalid"
    assert "the record itself is not complete, so it admits nothing" in decision.admission.reason
    assert "chat is not admitted" in ca.support_statement({RID: broken})  # nothing is promised from it either


@pytest.mark.parametrize(("change"), [
    {"duration_s": 1800.0}, {"steady_max_bytes": 5_000_000_000}, {"peak_bytes": 5_400_000_000},
    {"chat_delay_max_ms": 2000.0}, {"questions_answered": 100}, {"questions_cancelled_for_scene": 1},
    {"processed_fps_min": 13.5}, {"gate_samples": 1620},
])
def test_a_value_exactly_at_its_limit_is_inside_it(change: dict) -> None:
    assert ca.record_problem(record(**change)) is None


def test_a_record_filed_under_another_name_or_beside_a_sound_one_changes_nothing() -> None:
    assert not ca.decide(facts(), {"chatqual-another-name": record()}).supported  # the key is not the record's id
    other = record(qualification_id="chatqual-synthetic-0002", code_identity="ef" * 32)
    decision = ca.decide(facts(), {RID: record(), other.qualification_id: other})
    assert decision.supported and decision.qualification_id == RID
    decision = ca.decide(facts(code_identity="ef" * 32), {RID: record(), other.qualification_id: other})
    assert decision.supported and decision.qualification_id == "chatqual-synthetic-0002"
    decision = ca.decide(facts(code_identity="00" * 32), {RID: record(), other.qualification_id: other})
    assert not decision.supported and (decision.qualification_id, decision.difference) == (RID, "build")


def test_nothing_of_the_environment_takes_part_in_the_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SENTINEL_CHAT_ADMITTED", "SENTINEL_CHAT_QUALIFIED", "SENTINEL_CHAT", "CHAT_ADMISSION"):
        monkeypatch.setenv(name, "1")
    assert ca.decide(facts(code_identity=ca.code_identity()), {}).admission is CHAT_ADMISSION
    assert not ca.decide(facts(code_identity="00" * 32)).supported
    assert not ca.decide(facts(code_identity="00" * 32), {RID: record()}).supported
    fields = {f.name for f in dataclasses.fields(ca.RunFacts)}
    assert fields == {"features", "stream_profile", "profile_id", "model_set", "device_artifacts", "platform",
                      "code_identity"}  # what a run IS; nothing a run could merely claim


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
    assert ca.decide(facts(platform=unread), {RID: record()}).difference == "platform"
    nowhere = ca.read_platform(tmp_path / "no-such-root", kernel="6.8.0")
    assert (nowhere.device_model, nowhere.l4t) == (None, None) and not nowhere.complete()


def test_every_accepted_scene_profile_a_record_could_name_is_in_the_registry_it_checks() -> None:
    assert PROFILE in RESOURCE_PROFILES and RESOURCE_PROFILES[PROFILE].llm.sha256 == SET.model.sha256
    assert LFM3_LLAMA_CPP_COMMIT[:9] in SET.llama_build
