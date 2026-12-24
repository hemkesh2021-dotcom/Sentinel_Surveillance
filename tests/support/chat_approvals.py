"""SYNTHETIC chat approvals for tests (beta.2 fix19): records, run facts and loaded states of the two setups.

Nothing here was measured and no maintainer decided anything: every record says so in its ``decision``. A test
passes these explicitly (``decide(facts, records)``, ``assemble(..., chat_qualifications=records)``); nothing here
touches the build's own registry, and no test may add one of these to it.
"""

from __future__ import annotations

from typing import Any

from sentinel.adapters import FACE_ADMISSIONS, RESOURCE_PROFILES
from sentinel.scene import chat_admission as ca
from sentinel.scene.models import LFM3_LLAMA_CPP_COMMIT, scene_model_set

PROFILE = "step4cand-lfm3cap-20261028T174508Z"  # the accepted scene profile of the capped LFM3 launch (D107)
SET = scene_model_set("lfm3-vl")
PLATFORM = ca.PlatformFacts("NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super", "36.4.7",
                            "5.15.148-tegra")
IDENTITY = "ab" * 32  # a build that is not this checkout's: tests that mean this build pass ca.code_identity()
RUN_A, RUN_B = "obs-20261224T100000Z", "obs-20261224T120000Z"
RID_A, RID_B = ca.record_id_for(RUN_A), ca.record_id_for(RUN_B)
FACE_ADMISSION = FACE_ADMISSIONS[ca.MAIN_FACE.admission_id]
MAIN_SIZE = (2304, 1296)  # a main stream's picture: larger than the working copy both ways
CAPTURES = tuple((name, at, fps) for (name, at), fps in zip(ca.CAPTURES, (14.9, 14.7, 14.6, 14.8)))
DECISION = "SYNTHETIC: no maintainer decided anything; a test fixture"


def _record(setup: ca.ChatProfile, run_dir: str, digests: str, boot_id: str, **values: Any) -> dict[str, Any]:
    report, sums, audit = (digit * 64 for digit in digests)
    return dict(
        qualification_id=ca.record_id_for(run_dir), status=ca.QualificationStatus.QUALIFIED, code_identity=IDENTITY,
        tested_commit="c" * 40, profile_id=PROFILE, model_set="lfm3-vl", llm_sha256=SET.model.sha256,
        mmproj_sha256=SET.mmproj.sha256, llama_commit=LFM3_LLAMA_CPP_COMMIT, platform=PLATFORM,
        features=setup.features, stream_profile=setup.stream_profile, criteria_id=setup.criteria_id,
        criteria_passed=True, run_dir=run_dir, boot_id=boot_id,
        evidence_sha256=((ca.REPORT_NAME, report), (ca.SECOND_READING_NAME, report), (ca.SUMS_NAME, sums),
                         (ca.AUDIT_NAME, audit)),
        duration_s=1800.0, guard_status="duration_stop", steady_max_bytes=3_900_000_000, peak_bytes=3_950_000_000,
        scene_deadline_missed=0, scene_enrichment_skipped=0, chat_delay_max_ms=1600.0, chat_grace_ms=1500,
        questions_answered=140, questions_cancelled_for_scene=12, questions_cancelled_for_incident=1,
        signals_lost=0, detector_failures=0, gate_samples=1790, gate_unreadable=0, processed_fps_min=14.6,
        deliveries_attempted=0, decision=DECISION, limitations=(setup.scope,),
        profile=setup.key, options=setup.options, engine_sha256=RESOURCE_PROFILES[PROFILE].engine_sha256,
        guard_pressure_stop_bytes=4_800_000_000, swap_rule="strict", load_every_s=6.0, load_span_s=1500.2,
        captures=CAPTURES, workloads_running_captures=4, feature_changes=0, **values)


def record_a(**changes: Any) -> ca.ChatQualification:
    """A SYNTHETIC sound record of setup A, for a build whose identity is IDENTITY."""
    values = _record(ca.SETUP_A, RUN_A, "def", "1b4460d8-15de-478e-9d16-93769eb5b2e1", stream_size=ca.SUB_FRAME)
    values.update(changes)
    return ca.ChatQualification(**values)


def record_b(**changes: Any) -> ca.ChatQualification:
    """A SYNTHETIC sound record of setup B, for a build whose identity is IDENTITY."""
    values = _record(ca.SETUP_B, RUN_B, "123", "2c5571e9-26ef-489f-8e27-a487afc6c3f2", stream_size=MAIN_SIZE,
                     face_admission_id=FACE_ADMISSION.profile_id, face_model_sha256=FACE_ADMISSION.model_weights.sha256,
                     face_detector_sha256=FACE_ADMISSION.detector_weights.sha256, face_enrolled=1)
    values.update(changes)
    return ca.ChatQualification(**values)


def facts_a(**changes: Any) -> ca.RunFacts:
    values = dict(features=ca.SETUP_A.features, stream_profile="sub", profile_id=PROFILE, model_set="lfm3-vl",
                  device_artifacts=False, platform=PLATFORM, code_identity=IDENTITY, options=ca.OPTIONS_MEASURED,
                  notification_channels=0, face=None)
    values.update(changes)
    return ca.RunFacts(**values)


def facts_b(**changes: Any) -> ca.RunFacts:
    values = dict(features=ca.SETUP_B.features, stream_profile="main_single", profile_id=PROFILE, model_set="lfm3-vl",
                  device_artifacts=False, platform=PLATFORM, code_identity=IDENTITY, options=ca.OPTIONS_MEASURED,
                  notification_channels=0, face=ca.MAIN_FACE)
    values.update(changes)
    return ca.RunFacts(**values)


def both(**changes: Any) -> dict[str, ca.ChatQualification]:
    """A registry with one sound record of each setup (``changes`` go to both)."""
    return {RID_A: record_a(**changes), RID_B: record_b(**changes)}


LOADED_A = ca.LoadedFacts(detector=True, scene_layers="25/25", vision_on_gpu=True)
LOADED_B = ca.LoadedFacts(detector=True, scene_layers="25/25", vision_on_gpu=True, face=True,
                          face_detection="head_windows", track_once=True, identities=1)
