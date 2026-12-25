"""Whether chat is admitted in a run: one effective decision that every surface reads (beta.2 fix16, fix19; D74, D77).

D74: "concurrent scene and chat use is admitted only by a recorded ChatAdmission, after operator-run resource and
interference checks". Until fix16 that record was one constant, ``scene.chat.CHAT_ADMISSION`` (not admitted), and the
only way chat could ask the model was a guarded validation run (``--chat-validation``, D77).

A ``ChatQualification`` is static data in ``scene.chat_qualifications``, added only by a separate,
maintainer-approved commit, from ONE measured run that TWO identical readings and one independent audit judged
(``benchmarks/runner/chat_qualify.py``). Nothing at runtime creates, edits or accepts one, and no flag, file,
environment value, page state or earlier record stands for one: a run is compared with the records the build carries,
by ``decide``, and that is all.

**Two setups, each approved by its own record (beta.2 fix19).** An approval is for exactly one of the two setups this
build defines (``CHAT_PROFILES``), and never for the other:

- **setup A** (``sub_core_chat``, criteria ``chat-core-v2``): one 640 x 480 substream; core monitoring, scene analysis
  and chat; face recognition off;
- **setup B** (``main_face_chat``, criteria ``chat-face-v1``): one main stream (``main_single``); core monitoring,
  face recognition, scene analysis and chat; the head-window face pipeline with track-once identity retention and one
  enrollment. Only CHAT is approved by such a record: face recognition and identity retention stay experimental
  validation-run features (``--face-validation``, ``--identity-retention``), and nothing in a record is evidence of
  recognition accuracy.

A record is specific. It names

- **the setup** (``profile``), with that setup's features, stream, run options and criteria, all four as the setup
  defines them: a record that mixes the two, or names neither, admits nothing;
- **the build**: the SHA-256 of this package's own runtime files (``code_identity``: every file of the package but
  the registry itself, so that the commit that adds a record does not change the build the record names), with the
  full commit of the tested build for the audit;
- **the model and the reference files**: the accepted scene resource profile (D46) whose model files, llama.cpp
  build, launch flags and request the run uses, with the model's and the projector's SHA-256 and the detector
  engine's SHA-256 repeated here and compared with that profile, the llama.cpp commit compared in full with the
  one the scene model set (LFM3-VL-2B) is pinned to, and, where the profile is one of this build's own registry,
  that profile's model and projector compared with the model set's own files; for setup B also the face admission
  and its two weight files;
- **the configuration**: every value of the run's configuration that the measured behaviour rests on is the one
  the setups were measured with (the timings of capture, freshness and scene analysis, the scene server's, the
  hazard and incident rules, and in setup B every identity rule): a run that changes one is another run;
- **the platform**: the device model, the L4T release and the kernel, as the device itself reports them;
- **the picture**: the size of the decoded picture the run read (setup A: 640 x 480, and nothing else);
- **the run and its reading**: the guard's limits and rule, the load, the four status captures, and that every part
  of the setup stayed on for the whole run.

``decide`` returns one ``ChatDecision``, in three steps that never borrow from one another:

1. *which setup the run is* (``setup_of``): by what the run selects, reads and switches on, as the runtime itself
   read them (``RunFacts``); a run that is neither is told so and is admitted by nothing;
2. *whether a record of THAT setup covers it* (``record_problem``, ``difference``): the record must be sound, of this
   build, model, device and setup. A record of the other setup is never looked at, so a missing approval always
   names the setup that is pending;
3. *whether what was loaded is that setup* (``confirm``, after the models have loaded): the detector, the scene
   server with every layer on the GPU, and for setup B the head-window face stage with track-once retention and
   exactly one enrollment. A part that did not load leaves chat unavailable, saying why.

And while the run goes on the runtime says whether the approved setup is in effect (``effect_problem``): until a
picture of the measured size has been read, and whenever the detector, the scene model or (setup B) face recognition
is turned off or not running, or the enrollment changed, the page does not say "Supported" and questions about the
picture wait, saying which (three of those states cannot end within a run, and are said as closed until the next
start: ``UNTIL_RESTART``). An approval is of the setup exactly, never of what is left of it.

A run that a record covers is admitted: ``sentinel run --scene --chat`` offers chat without ``--chat-validation``. A
run that no record covers is exactly what it was before fix16: chat is unavailable and says why; and a guarded
validation run (``--chat-validation``) may still ask the model, says that it is one, and is kept apart. An explicit
validation run stays a validation run on any build.

**Earlier records are history.** A record made under the earlier criteria (``chat-core-v1``, beta.2 fix16 to fix18)
names no setup and none of what fix19 binds. It is kept in the registry exactly as it was approved, for the build it
names, and admits nothing in this build; ``support_statement`` lists it as history and never as this build's.

**One extension, by the owner's decision of 25 December 2026 (beta.2).** A record names one build, and nothing
above lets its approval pass to another. The owner decided once that the approval of setup B's chat, measured on
24 December 2026 (``chatqual-obs-20261224t151503z``), also holds for ONE later build: the one that differs from the
measured build in the dashboard's two files and in the three files that hold and state this rule, and in nothing
else. That build was NOT retested live. ``EXTENSION_RULE`` is the decision as this build's code knows it (so it is
part of the build's identity, and a commit to the registry alone cannot widen it): the record, its setup, the
measured build's identity, and each of the five files with its SHA-256 in the measured build; four of them (the
dashboard's two, the status page and the command line) also with their SHA-256 in the extended build. The fifth is
this module, which cannot state its own checksum: that one value is the entry's. The entry is data beside the
records (``ChatExtension``, in ``scene.chat_qualifications``): it names the extended build's identity and every
changed file's SHA-256 before and after. ``extension_problem`` checks all of it, by whole checksums, against the files this build actually runs
from: each listed file is the file on disk, and this build's identity computed again with ONLY the listed files'
earlier checksums put back is exactly the identity the record measured. So no other file differs and none was
added or removed. A further change to any file of the runtime, a second extension, an entry for another record,
setup, build or file, a record that is not sound, and a run that differs from the measured one in anything but the
build are not covered: such a run is told ``build``, as before. The record is not edited and still names only
the build it measured. A decision that rests on the extension states it (``ChatDecision.extension``), and every
surface words it as the owner's extension, never as a measurement of this build. No option, file, environment
value or argument of a run takes part: ``sentinel run`` reads the entry from the build's own registry and the
files from the build's own folder.

Portable: stdlib only; nothing here reads a model file or touches the camera.
"""

from __future__ import annotations

import functools
import hashlib
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ..adapters import (
    FACE_ADMISSIONS,
    RESOURCE_PROFILES,
    STEP4_MAX_PEAK_BYTES,
    STEP4_MIN_WINDOW_FPS,
    STEP4_TARGET_STEADY_BYTES,
    FaceAdmission,
    ResourceProfile,
    accepted_profile_problem,
    face_admission_problem,
)
from .chat import CHAT_ADMISSION, ChatAdmission

# ---------------------------------------------------------------- the limits of a reading (both setups)

CORE, FACE, SCENE, CHAT = "core", "face", "scene", "chat"
# Decided before fix16, and only cited here:
STEADY_LIMIT_BYTES = STEP4_TARGET_STEADY_BYTES  # 5,000,000,000: every steady sample (guide ch. 12/22; D80's reading)
PEAK_LIMIT_BYTES = STEP4_MAX_PEAK_BYTES  # 5,400,000,000: every sample of the run (the same)
MAX_CHAT_DELAY_MS = 2000.0  # D80, largest allowed wait of a scene job behind a question
GRACE_MS = 1500  # D81, analyzer.SIDE_GRACE_S for periodic jobs only
# The owner selected these criteria on 22 December 2026, before the live run.
MIN_DURATION_S = 1800.0  # from readiness to the guard's stop: half an hour under sustained questions
MIN_ANSWERED = 100  # questions answered by the model in that run (alpha_load asks one every 6 s)
MIN_PROCESSED_FPS = STEP4_MIN_WINDOW_FPS  # 13.5: step 4's window floor, reused for every status capture
MIN_GATE_SAMPLE_SHARE = 0.9  # chat's pressure gate samples once a second: at least this share of the run's seconds
# Beta.2 fix19 (the owner's decision of 23 December 2026): what a record must also show of its run. They were the
# launcher's and the guard's own values in every earlier qualification run; now a record states them.
GUARD_PRESSURE_STOP_BYTES = 4_800_000_000  # the guard's strict stop (step5_guard --step4-headroom)
SWAP_RULE = "strict"  # any change of the system's swap counters stops the run; never the supervised trial
LOAD_EVERY_S = 6.0  # one client, one question every six seconds
LOAD_SPAN_S = 1500.0  # the load asks for this long from its first accepted question
CAPTURES = (("steady", 120.0), ("c10", 600.0), ("c20", 1200.0), ("end", 1790.0))  # the guard's, from readiness
ENROLLMENTS = 1  # setup B: exactly one enrollment in effect, at the start and at every capture

SUPPORTED, VALIDATION_ONLY = "supported", "validation_only"
HEX64, HEX40 = re.compile(r"[0-9a-f]{64}"), re.compile(r"[0-9a-f]{40}")
BOOT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
RECORD_ID = re.compile(r"chatqual-[a-z0-9][a-z0-9-]{2,60}")
EXTENSION_ID = re.compile(r"chatext-[a-z0-9][a-z0-9-]{2,70}")  # the owner's one extension of a record (below)
RUN_DIR = re.compile(r"obs-\d{8}T\d{6}Z")  # the launcher's records folder of one launch
REPORT_NAME = "chat-qualification.json"  # the reading's own report, whose SHA-256 every record carries
SECOND_READING_NAME = "chat-qualification-second-reading.json"  # the same evidence read again: byte for byte the same
AUDIT_NAME = "chat-qualification-audit.json"  # the independent audit's own result for this run and setup
SUMS_NAME = "SHA256SUMS"  # the seal over the run's evidence files
EVIDENCE_NAMES = (REPORT_NAME, SECOND_READING_NAME, SUMS_NAME, AUDIT_NAME)

# ---------------------------------------------------------------- the earlier reading: history only (fix16 to fix18)

LEGACY_CRITERIA_ID = "chat-core-v1"
LEGACY_FEATURES = (CORE, SCENE, CHAT)
LEGACY_STREAM = "sub"
# The words an earlier record carries as its stated limits. Never changed: they are part of what was approved.
LEGACY_SCOPE = ("advisory answers about one frame: their accuracy is not established by this record; chat's response to "
                "memory pressure (no new question, a running one cancelled, re-admission) is shown with scripted readings "
                "and never by pressing the device; it covers core monitoring with scene analysis and chat WITHOUT face "
                "recognition, one camera substream at 640x480, this model, this llama.cpp build, this device and this "
                "build of Sentinel, and nothing else")

# ---------------------------------------------------------------- the two setups


def pairs(values: Mapping[str, Any]) -> tuple[tuple[str, Any], ...]:
    """A mapping as a fixed, comparable value: its items in the order of their names."""
    return tuple(sorted(values.items(), key=lambda item: item[0]))


@dataclass(frozen=True)
class FaceFacts:
    """What a run's face workload is, as the runtime itself set it up (``demo_runtime.chat_face_facts``): never an
    operator's statement, and no identity, label or picture. Two runs with equal facts run one face pipeline."""

    validation_run: bool  # --face-validation: the face admission is PENDING_VALIDATION, so recognition is experimental
    admission_id: str | None  # the face adapter's resource profile, which keys its FaceAdmission (the weights' pins)
    detection: str  # "head_windows" on main_single; the whole-picture paths' names otherwise
    stage: tuple[tuple[str, Any], ...]  # identity.window_stage.WindowSettings.numbers(); () without the stage
    thresholds: tuple[tuple[str, Any], ...]  # the identity rules as configured (match, margin, quality, votes, cadence)
    retention: tuple[tuple[str, Any], ...]  # identity.retention.reported_numbers(); () without --identity-retention
    track_once: bool  # the name follows the measured ByteTrack track after its confirmation (main stream only)
    extras: tuple[str, ...]  # any comparison, candidate, continuity rule, experiment or diagnostic: another run
    display_labels: int  # configured display labels (a run that names anybody is another run)

    def record(self) -> dict[str, Any]:
        """For the starting line: fixed labels and numbers."""
        return {"validation_run": self.validation_run, "admission_id": self.admission_id, "detection": self.detection,
                "stage": dict(self.stage), "thresholds": dict(self.thresholds),
                "retention": dict(self.retention) if self.retention else None, "track_once": self.track_once,
                "extras": list(self.extras), "display_labels": self.display_labels}


FACE_STAGE = "head_windows"  # identity.window_stage.STAGE, the starting line's face.detection on main_single
# Setup B's face workload: the standard head-window pipeline with the existing track-once retention, as the package's
# launcher starts it and its admission check pins it (lib/admission_check.py THRESHOLDS and RETENTION; the guard's
# WINDOWS_FACE stage). Kept equal to the runtime's own defaults by a test. Nothing here tunes recognition.
MAIN_FACE = FaceFacts(
    validation_run=True,
    admission_id="step4cand-demo-20261007T090339Z",
    detection=FACE_STAGE,
    stage=pairs({"kind": FACE_STAGE, "side": 640, "margin": 0.5, "max_windows": 4, "head_fraction": 0.4,
                 "duplicate_iou": 0.3, "context": 0.5, "explained_share": 0.5}),
    thresholds=pairs({"match_threshold": 0.70, "margin": 0.05, "min_quality": 0.6, "confirmations": 2,
                      "vote_ttl_s": 30.0, "face_interval_s": 1.0, "min_face_inside": 0.6}),
    retention=pairs({"max_since_match_s": 300.0, "contradiction_votes": 10, "contradiction_span_s": 10.0,
                     "min_face_width_fraction": 0.03, "conflict_votes": 2, "conflict_window_s": 30.0,
                     "max_gap_s": 0.5, "overlap_iou": 0.3, "min_step_iou": 0.4}),
    track_once=True,
    extras=(),
    display_labels=0,
)

OPTION_NAMES = ("feature_controls", "live_preview", "snapshots", "zone_overlay")  # what a run may switch on beside
OPTIONS_MEASURED = ("feature_controls", "live_preview")  # what every qualification run has on, and nothing else
SUB_FRAME = (640, 480)  # setup A's picture: the camera's substream
SCENE_MODEL_SET = "lfm3-vl"  # LFM3-VL-2B (scene.models), with its own projector and llama.cpp build
SCENE_LAYERS = "25/25"  # that model with every layer on the GPU, as its server reports them
_COMMON_SCOPE = ("advisory answers about one frame: their accuracy is not established by this record; chat's response "
                 "to memory pressure (no new question, a running one cancelled, re-admission) is shown with scripted "
                 "readings and never by pressing the device; ")


@dataclass(frozen=True)
class ChatProfile:
    """One exactly defined setup that a qualification run measures and a record approves."""

    key: str  # the fixed label every surface uses
    letter: str  # as the owner's decision names it
    criteria_id: str  # the predeclared reading of this setup
    features: tuple[str, ...]
    stream_profile: str
    frame: tuple[int, int] | None  # the decoded picture's size where the setup fixes it; None: as the record measured
    options: tuple[str, ...]
    model_set: str
    scene_layers: str
    face: FaceFacts | None  # the face workload, exactly; None: no face recognition
    qualification_readiness: str  # the guard's --require-ready of this setup's qualification run
    supported_readiness: str  # and of an ordinary launch that a record admits
    history: str  # which history such a run's cases belong to
    says: str  # the setup in a clause
    scope: str  # what a record of it does and does not say: part of every such record

    @property
    def title(self) -> str:
        return f"setup {self.letter} ({self.says})"


SETUP_A = ChatProfile(
    key="sub_core_chat", letter="A", criteria_id="chat-core-v2", features=(CORE, SCENE, CHAT), stream_profile="sub",
    frame=SUB_FRAME, options=OPTIONS_MEASURED, model_set=SCENE_MODEL_SET, scene_layers=SCENE_LAYERS, face=None,
    qualification_readiness="core_chat_qualification", supported_readiness="core_chat_supported",
    history="monitoring",
    says="one 640 x 480 substream: core monitoring, scene analysis and chat, face recognition off",
    scope=(_COMMON_SCOPE + "it covers setup A exactly: core monitoring with scene analysis and chat WITHOUT face "
           "recognition, one camera substream at 640x480, this model, this llama.cpp build, this device and this "
           "build of Sentinel, and nothing else"))
SETUP_B = ChatProfile(
    key="main_face_chat", letter="B", criteria_id="chat-face-v1", features=(CORE, FACE, SCENE, CHAT),
    stream_profile="main_single", frame=None, options=OPTIONS_MEASURED, model_set=SCENE_MODEL_SET,
    scene_layers=SCENE_LAYERS, face=MAIN_FACE, qualification_readiness="face_chat_windows_qualification",
    supported_readiness="face_chat_windows_supported", history="validation",
    says=("one main stream: core monitoring, face recognition, scene analysis and chat, with the head-window face "
          "pipeline, track-once identity retention and one enrollment"),
    scope=(_COMMON_SCOPE + "it covers setup B exactly: chat beside core monitoring, scene analysis and face "
           "recognition on one camera main stream, with the head-window face pipeline, track-once identity retention "
           "and one enrollment, this model, this llama.cpp build, this device and this build of Sentinel, and nothing "
           "else; it approves chat only: face recognition and identity retention stay experimental, and nothing in it "
           "is evidence of recognition accuracy, false matches, crossings, occlusion, lost or reused tracks or "
           "revocation"))
CHAT_PROFILES: Mapping[str, ChatProfile] = MappingProxyType({SETUP_A.key: SETUP_A, SETUP_B.key: SETUP_B})
CRITERIA_IDS = tuple(profile.criteria_id for profile in CHAT_PROFILES.values())

# Why a run is not admitted: fixed labels, and what each says in a reason (never a path, a name or a value).
# First, why a run is neither setup (no record is then looked at):
NOT_A_SETUP = {
    "device_artifacts": "it runs on the device-artifacts route, whose files are not the measured ones",
    "features": "its features are neither setup's",
    "stream_profile": "it reads another camera stream than its features' setup measures",
}
# then, why a run that selects a setup's features on its stream is still not that setup:
NOT_THE_SETUP = {
    "options": "it switches on another set of run options than the measured one",
    "notification_channels": "it configures an external notification channel, and the setup was measured with none",
    "face_validation": "its face recognition is not the guarded validation run the setup measures",
    "face_retention": "its identity retention is off or is not the measured rule",
    "face_pipeline": "its face pipeline is not the measured head-window pipeline with its measured rules",
    "settings": "its configuration changes a timing, a limit or a rule that the setup was measured with",
}
# then, why a record of that setup does not cover it:
NOT_COVERED = {
    "no_record_for_setup": "no approval of this setup is recorded in this build",
    "model": "its scene model or llama.cpp build is not the measured one",
    "build": "this is another build of Sentinel than the one that was measured",
    "build_unreadable": "this build's own files could not be read to compare them",
    "platform": "this device or its system software is not the measured one",
    "record_invalid": "the record itself is not complete, so it admits nothing",
}
# and, after loading, why what was loaded is not the setup (``confirm``):
NOT_LOADED = {
    "detector_not_loaded": "the detector did not load",
    "scene_not_loaded": "the scene model is not running with every layer and its vision encoder on the GPU",
    "face_not_loaded": "face recognition did not load",
    "face_pipeline_not_loaded": "the head-window face stage with track-once retention is not what was loaded",
    "enrollment_count": "the gallery does not hold exactly one enrollment",
}
DIFFERENCES = {**NOT_A_SETUP, **NOT_THE_SETUP, **NOT_COVERED, **NOT_LOADED}
NO_RECORD = "no_qualification_record"  # a build that carries no record at all: the decision every build had
# While the run goes on, why the approved setup is not in effect now (``effect_problem``). An approval is of the
# setup exactly, so for every one of these chat's questions about the picture WAIT until the setup is in effect
# again (``HOLDS``: all of them): an admitted chat never asks the model about a picture in a run that is, for the
# moment, less than or other than what was measured, and the page says Supported only while none of them holds.
# (Answers from the run's own records and about what chat can do need no model and no picture: they are given as
# in any pause, and are no part of what a record approves.)
NOT_IN_EFFECT = {
    "no_picture": "no picture of the camera has been read yet, so the approved setup is not shown to be in effect",
    "frame_size": "the camera's picture is not the size this setup was approved with",
    "detector_unavailable": "the detector is not running, so this is not the whole approved setup",
    "enrollment_changed": ("the gallery changed or could not be read during this run, or its enrollment is not "
                           "the single one this setup was approved with"),
    "face_off": "face recognition is turned off, so this is not the whole approved setup",
    "face_unavailable": "face recognition is not running, so this is not the whole approved setup",
    "scene_off": "scene analysis is turned off, so this is not the whole approved setup",
    "scene_unavailable": "the scene model is not running, so this is not the whole approved setup",
}
HOLDS = tuple(NOT_IN_EFFECT)
# Three of them cannot end within a run, and are said as that: the runtime restarts nothing (a scene model or a
# face worker that stopped stays stopped), and it keeps a changed enrollment until its stop, whatever the gallery
# holds afterwards. They end only with the next start, which decides anew. The others end by themselves or by
# the operator (a picture arrives, the measured picture returns, the detector answers again, a part is turned on).
UNTIL_RESTART = ("enrollment_changed", "face_unavailable", "scene_unavailable")
HOLD_REASON = {key: (f"picture questions are closed until Sentinel is started again: {NOT_IN_EFFECT[key]}"
                     if key in UNTIL_RESTART else f"picture questions wait: {NOT_IN_EFFECT[key]}") for key in HOLDS}
# For a run that is exactly a setup and is not admitted: its approval is PENDING for this build when no approval of
# that setup names this build (no record of the setup, one that is not an approval, or a record of another build,
# which is history here). Any other difference is of a sound approval of this very build that does not cover the
# run (another model or device): that approval exists, and is never said to be pending.
BUILD_DIFFERENCES = ("build", "build_unreadable")  # the record is not shown to name this build
PENDING_DIFFERENCES = ("no_record_for_setup", "record_invalid", *BUILD_DIFFERENCES)
NOT_COVERING_DIFFERENCES = ("model", "platform")  # of a sound record of this build (``difference`` compares it first)


def approval_of(decided: ChatDecision | None) -> str:
    """What the records say of the approval of a run's own setup, for a run that IS exactly a setup and states it
    (a validation run; a run that is no setup states nothing of an approval): "recorded" (a record covers the
    run), "not_covering" (a sound approval of this very build exists for the setup and does not cover this run:
    ``decide`` reports a record of this build before any other, and ``difference`` compares the build first), or
    "pending" (no sound record of the setup names this build)."""
    if decided is not None and decided.supported:
        return "recorded"
    if decided is not None and decided.difference in NOT_COVERING_DIFFERENCES:
        return "not_covering"
    return "pending"


class QualificationStatus(str, Enum):
    PENDING = "pending"  # measured or planned, not approved: admits nothing
    QUALIFIED = "qualified"  # passed its criteria and approved by the maintainer's own commit
    WITHDRAWN = "withdrawn"  # kept as the record of what was once approved; admits nothing


@dataclass(frozen=True)
class PlatformFacts:
    """The device as it reports itself; None where it could not be read (which matches no record)."""

    device_model: str | None  # /proc/device-tree/model
    l4t: str | None  # /etc/nv_tegra_release, as "36.4.7"
    kernel: str | None  # uname -r

    def complete(self) -> bool:
        return all(isinstance(value, str) and value for value in (self.device_model, self.l4t, self.kernel))


@dataclass(frozen=True)
class RunFacts:
    """What a run is, for the decision: read by the runtime itself (demo_runtime.chat_run_facts), never supplied."""

    features: tuple[str, ...]
    stream_profile: str
    profile_id: str | None  # the accepted resource profile the run's scene adapter names
    model_set: str | None  # scene.models key
    device_artifacts: bool
    platform: PlatformFacts
    code_identity: str | None  # None: this build's own files could not be read
    # Beta.2 fix19: what also makes a run one setup or another
    options: tuple[str, ...] = ()  # of OPTION_NAMES, those the run switches on, in the order of their names
    notification_channels: int = 0  # configured external channels
    face: FaceFacts | None = None  # the face workload when face recognition is selected
    # the configuration keys ("section.key", sorted) whose value is not the one the setups were measured with
    # (demo_runtime.chat_settings: the defaults of every section the measured behaviour rests on). (): none.
    settings: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoadedFacts:
    """What a run actually loaded, read by the runtime once its models have loaded (``confirm``)."""

    detector: bool  # the detector loaded and the tracker was built
    scene_layers: str | None  # the scene server's own count of layers on the GPU once it is ready; None: not ready
    vision_on_gpu: bool
    face: bool = False  # the face backend loaded and its worker was built
    face_detection: str | None = None  # the stage in effect
    track_once: bool = False
    identities: int | None = None  # enrollments in the gallery that was opened


@dataclass(frozen=True)
class LiveFacts:
    """The run as it is now, read by the runtime with every status refresh (``effect_problem``)."""

    frame: tuple[int, int] | None  # the decoded picture's size; None until a picture was read
    scene_on: bool  # scene analysis not turned off in Features
    # Everything below defaults CLOSED: a caller that does not say a part is running has not shown that it is.
    detector_running: bool = False  # the detector answered for the latest frame
    scene_running: bool = False  # the scene server is ready and the scene worker is alive
    face_on: bool = False  # not turned off in Features
    face_running: bool = False  # loaded, its worker alive and its gallery usable
    identities: int | None = None  # enrollments in the gallery in effect
    gallery_changed: bool = False  # the gallery on disk was found changed during this run


@dataclass(frozen=True)
class ChatQualification:
    """One measured run of one setup that passed its ``criteria_id``, copied from the reading's own report
    (chat_qualify.py), with the maintainer's decision that approved it.

    Entries are static code. A record becomes QUALIFIED only through a separate, maintainer-approved commit that
    adds it with its run, its evidence checksums and the decision; ``record_problem`` checks every value again here,
    so a record that does not meet the limits admits nothing whatever its status says.

    The defaults of ``features``, ``stream_profile``, ``criteria_id`` and ``limitations`` are the earlier reading's
    (``LEGACY_*``) and are never changed: an earlier record states none of them and must keep meaning what was
    approved. A record of this build's setups states its ``profile`` and all four."""

    qualification_id: str
    status: QualificationStatus
    # --- what it is specific to
    code_identity: str  # code_identity() of the tested build
    tested_commit: str  # the full commit the tested package was built from (for the audit; not compared at runtime)
    profile_id: str  # adapters.RESOURCE_PROFILES: the accepted scene profile the run used
    model_set: str  # scene.models key
    llm_sha256: str  # equal to that profile's
    mmproj_sha256: str
    llama_commit: str  # equal to the model set's pinned llama.cpp commit
    platform: PlatformFacts
    features: tuple[str, ...] = LEGACY_FEATURES
    stream_profile: str = LEGACY_STREAM
    # --- the run and its reading
    criteria_id: str = LEGACY_CRITERIA_ID
    criteria_passed: bool | None = None
    run_dir: str = ""  # the run's records folder (its name only)
    boot_id: str = ""
    evidence_sha256: tuple[tuple[str, str], ...] = ()  # (file, SHA-256): EVIDENCE_NAMES
    # --- what the reading measured (numbers only), checked again in record_problem
    duration_s: float | None = None  # from readiness to the guard's stop
    guard_status: str | None = None  # the guard's own: "duration_stop"
    steady_max_bytes: int | None = None  # MemTotal - MemAvailable, every sample from 120 s after readiness
    peak_bytes: int | None = None  # every sample of the run
    scene_deadline_missed: int | None = None
    scene_enrichment_skipped: int | None = None
    chat_delay_max_ms: float | None = None  # the largest wait of a scene job behind a question
    chat_grace_ms: int | None = None
    questions_answered: int | None = None
    questions_cancelled_for_scene: int | None = None  # a scene job ended a running question: never 0 in a pass
    questions_cancelled_for_incident: int | None = None  # a subset, excluding periodic scans
    signals_lost: int | None = None
    detector_failures: int | None = None
    gate_samples: int | None = None  # chat's pressure gate
    gate_unreadable: int | None = None  # samples whose pressure could not be read
    processed_fps_min: float | None = None  # the lowest processed rate of any status capture
    deliveries_attempted: int | None = None  # external notifications attempted in the run: none
    # --- the approval and its limits
    decision: str = ""  # the maintainer's decision, by its number and date
    limitations: tuple[str, ...] = field(default=(LEGACY_SCOPE,))
    note: str = ""
    # --- beta.2 fix19: what a record of one of this build's setups also names (an earlier record names none of it)
    profile: str = ""  # CHAT_PROFILES key; "": an earlier record, kept as history
    options: tuple[str, ...] = ()  # the run options that were on
    stream_size: tuple[int, int] | None = None  # the decoded picture's size at every capture
    engine_sha256: str = ""  # the detector engine: equal to the scene profile's
    face_admission_id: str = ""  # setup B: the face admission, and its two weight files
    face_model_sha256: str = ""
    face_detector_sha256: str = ""
    guard_pressure_stop_bytes: int | None = None  # the guard's strict stop in force
    swap_rule: str = ""  # the guard's swap rule in force
    load_every_s: float | None = None  # the load's cadence
    load_span_s: float | None = None  # from its first accepted question to its last question
    captures: tuple[tuple[str, float, float], ...] = ()  # (name, seconds from readiness, processed fps)
    workloads_running_captures: int | None = None  # captures at which every part of the setup was running
    feature_changes: int | None = None  # parts of the setup turned off or on during the run
    face_enrolled: int | None = None  # setup B: enrollments in effect, the same at the start and at every capture


class ExtensionStatus(str, Enum):
    APPROVED = "approved"  # the owner's decision, added by the maintainer's own commit
    WITHDRAWN = "withdrawn"  # kept as the record of what was once decided; extends nothing


@dataclass(frozen=True)
class ChatExtension:
    """The owner's ONE extension of a measured record to ONE later build (beta.2; decided on 25 December 2026).

    Static data beside the records, added by a commit that changes the registry file alone among the runtime's
    files. It is NOT a record of a run: nothing was measured on the build it names, and it says so
    (``not_retested``). It leaves its record exactly as it is. ``extension_problem`` checks every value of it
    again, against ``EXTENSION_RULE`` and against the files this build runs from, so an entry that is not exactly
    the decision extends nothing, whatever its status says."""

    extension_id: str
    status: ExtensionStatus
    source: str  # the measured record it extends, by its qualification_id: that entry is not touched
    profile: str  # that record's setup (a CHAT_PROFILES key)
    measured_identity: str  # that record's code_identity: the build that was measured
    extended_identity: str  # code_identity() of the ONE build this extension is for
    extended_commit: str  # the full commit whose runtime files have that identity (for the audit; not compared)
    # every file of the runtime that differs between the two builds, in the order of the paths:
    files: tuple[tuple[str, str, str], ...]  # (path, SHA-256 in the measured build, SHA-256 in the extended build)
    approved_on: str  # the day of the owner's decision, as "2026-12-25"
    decision: str  # the decision, by its day and in the owner's words
    not_retested: str  # what the decision did not measure again: said wherever the extension is named


@dataclass(frozen=True)
class ExtensionRule:
    """What this build's CODE knows of the one extension it may apply. It is in a file of the runtime, so it is part
    of the build's identity: an entry in the registry that says anything else extends nothing."""

    source: str  # the one measured record
    profile: str  # its setup
    approved_on: str  # the day of the owner's decision
    measured_identity: str  # the build that record measured
    fixed: tuple[tuple[str, str, str], ...]  # (path, SHA-256 as measured, SHA-256 as extended): both fixed here
    own: tuple[tuple[str, str], ...]  # (path, SHA-256 as measured): the file that holds this rule, and no other

    @property
    def paths(self) -> tuple[str, ...]:
        """The closed list: every file that may differ between the two builds, and each of them does."""
        return tuple(sorted([path for path, _, _ in self.fixed] + [path for path, _ in self.own]))


# The owner's decision of 25 December 2026, exactly. Four files are fixed on BOTH sides. The dashboard's two: as
# the run of 24 December was measured with them (commit 7c0fa5c) and as published in f019c281 (the zone editor's
# layout, and the end of a conversation releasing the page's scrolling). The status page and the command line: as
# measured, and as they say the extension (the page's own words for it, and the help of --chat). The fifth is this
# module, which holds the rule: a file cannot state its own checksum, so its checksum in the extended build is the
# ONE value of the five that only the entry states, and the build's identity, which the entry must name, covers
# it. So an entry can never extend the record to a build with another dashboard, page or command line, whatever
# it says. Nothing here is a pattern.
EXTENSION_RULE = ExtensionRule(
    source="chatqual-obs-20261224t151503z",
    profile=SETUP_B.key,
    approved_on="2026-12-25",
    measured_identity="10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e",
    fixed=(
        ("cli.py", "dc676f84f715803a9a98518eb1a8b3e4fd28f8b6d5a777cffd3d33310a1a94e2",
         "9f1a3ccd5a61a132af56790626a1bbaba34ef15a282c7b79b81e346af8ef4f37"),
        ("status_page.py", "810d182856d83e9d18410de09272cd92e87eb1d8a22f30bdced5498b6156c1a4",
         "53a5c624858e0057d4a83e152f13921c141c1bd3d572fa8629dcea54c6a36f2c"),
        ("web/dashboard.css", "c7f1b845d590312062916df40c20813f1a0a87404f2bada06d64bf0c2c1ff137",
         "7bc58fafbcdf90525648f9b528004d6d868ff71f920b7fd750dad0cf0a9d0b52"),
        ("web/dashboard.js", "16abaf617c043f6b53d635a3c10de22e08760f5480c5773b781e6913a6103a75",
         "e273d57b3bff90a5e35720799ae4d9eac91484e657181a92b73dae7bfa7be634"),
    ),
    own=(
        ("scene/chat_admission.py", "f3d3284bfb6d7cca096bf3563fc5e7894096a70f84e8edf2808d2aadac7d19a0"),
    ),
)


@dataclass(frozen=True)
class ChatDecision:
    """The one decision of a run: ``admission`` is what the chat service is given; ``state`` SUPPORTED or
    VALIDATION_ONLY; the setup the run is; the record it rests on, or why none covers it."""

    admission: ChatAdmission
    state: str
    qualification_id: str | None = None
    difference: str | None = None  # a DIFFERENCES key, or NO_RECORD
    profile: str | None = None  # CHAT_PROFILES key: the setup this run is (and whose approval is pending when not admitted)
    frame: tuple[int, int] | None = None  # admitted: the decoded picture's size the record measured
    # admitted by the owner's extension of that record to this build (its id): never a measurement of this build
    extension: str | None = None

    @property
    def supported(self) -> bool:
        return self.state == SUPPORTED and self.admission.admitted and self.profile in CHAT_PROFILES

    @property
    def criteria(self) -> str | None:
        """The reading of the run's own setup; None for a run that is neither."""
        return CHAT_PROFILES[self.profile].criteria_id if self.profile in CHAT_PROFILES else None

    def summary(self) -> dict[str, Any]:
        """Fixed labels only, for the starting line, the status and the launcher."""
        out: dict[str, Any] = {"state": self.state, "criteria": self.criteria, "profile": self.profile}
        if self.qualification_id is not None:
            out["qualification"] = self.qualification_id
        if self.extension is not None:
            out["extension"] = self.extension
        if self.difference is not None:
            out["difference"] = self.difference
        return out


# ---------------------------------------------------------------- what a run is: the build and the platform

REGISTRY_FILE = "scene/chat_qualifications.py"  # the one file that is not part of the build a record names
IDENTITY_SUFFIXES = (".py", ".js", ".css", ".gbnf")
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


@functools.lru_cache(maxsize=8)
def _files_of(root: str) -> tuple[tuple[str, str], ...]:
    base = Path(root)
    names = sorted(path.relative_to(base).as_posix() for path in base.rglob("*")
                   if path.suffix in IDENTITY_SUFFIXES and "__pycache__" not in path.parts and path.is_file())
    if not names:
        raise OSError("no file of the package was found")
    return tuple((name, hashlib.sha256((base / name).read_bytes()).hexdigest()) for name in names
                 if name != REGISTRY_FILE)


def identity_of(files: tuple[tuple[str, str], ...]) -> str:
    """The identity of a build whose runtime files are ``files``: each (path, SHA-256), in the order given."""
    digest = hashlib.sha256()
    for name, checksum in files:
        digest.update(name.encode("utf-8") + b"\0" + checksum.encode() + b"\n")
    return digest.hexdigest()


@functools.lru_cache(maxsize=8)
def _identity_of(root: str) -> str:
    return identity_of(_files_of(root))


def code_identity(root: Path | None = None) -> str:
    """The SHA-256 over this package's own runtime files: each file's path and its own SHA-256, in the order of the
    paths; every ``.py``, ``.js``, ``.css`` and ``.gbnf`` file of the package but the registry of records itself.
    Two installations of one build have one identity; any change to a file of the runtime gives another. OSError
    when the files cannot be read (``facts`` then records None, which matches no record)."""
    return _identity_of(str((root or PACKAGE_ROOT).resolve()))


def runtime_files(root: Path | None = None) -> tuple[tuple[str, str], ...]:
    """Every file ``code_identity`` covers, as (path, SHA-256), read from disk in the order of the paths: what
    this build actually runs from. OSError when the files cannot be read."""
    return _files_of(str((root or PACKAGE_ROOT).resolve()))


def read_platform(root: Path = Path("/"), *, kernel: str | None = None) -> PlatformFacts:
    """The device model, the L4T release and the kernel as this device reports them; None for what cannot be read
    (a machine that is no Jetson has no device model here, and matches no record)."""

    def text(relative: str) -> str | None:
        try:
            return (root / relative).read_text(encoding="utf-8", errors="replace").replace("\0", "").strip() or None
        except OSError:
            return None

    release = re.search(r"^# R(\d+) \(release\), REVISION: ([0-9.]+)", text("etc/nv_tegra_release") or "", re.M)
    if kernel is None:
        try:
            kernel = os.uname().release
        except (AttributeError, OSError):
            kernel = None
    return PlatformFacts(text("proc/device-tree/model"), f"{release.group(1)}.{release.group(2)}" if release else None,
                         kernel or None)


# ---------------------------------------------------------------- the records, and whether one is sound


def registry() -> Mapping[str, ChatQualification]:
    """The records this build carries (scene.chat_qualifications). Read when asked, so that the registry's own
    module can name ``ChatQualification`` without a circular import."""
    from .chat_qualifications import CHAT_QUALIFICATIONS

    return CHAT_QUALIFICATIONS


def registry_extensions() -> Mapping[str, ChatExtension]:
    """The extension this build carries beside its records (scene.chat_qualifications): one, or none."""
    from .chat_qualifications import CHAT_EXTENSIONS

    return CHAT_EXTENSIONS


def extension_id_for(source: str, approved_on: str) -> str:
    """The one id the extension of the record ``source`` decided on ``approved_on`` has: it cannot be filed twice."""
    return ("chatext-" + re.sub(r"^chatqual-", "", str(source)) + "-"
            + re.sub(r"[^0-9]+", "", str(approved_on)))


def record_id_for(run_dir: str) -> str:
    """The one id a record of the run ``run_dir`` has (the reading prints it): a record cannot be filed twice."""
    return "chatqual-" + re.sub(r"[^a-z0-9]+", "-", str(run_dir).lower()).strip("-")


def is_history(record: ChatQualification) -> bool:
    """An earlier record: made under the earlier criteria, naming no setup. Kept; it admits nothing here."""
    return record.profile == "" and record.criteria_id == LEGACY_CRITERIA_ID


def repeated(records: Mapping[str, ChatQualification]) -> frozenset[str]:
    """The ids of records that share a run or an evidence checksum with another record: one measured run is one
    record, so none of them is sound (the same numbers filed for both setups, or one run under two ids)."""
    seen: dict[tuple[str, str], str] = {}
    shared: set[str] = set()
    for rid in sorted(records):
        record = records[rid]
        marks = [("run", record.run_dir)] if record.run_dir else []
        try:
            marks += [("sha256", digest) for digest in {digest for _, digest in record.evidence_sha256}]
        except (TypeError, ValueError):
            marks += [("unreadable", rid)]
        for mark in marks:
            other = seen.setdefault(mark, rid)
            if other != rid:
                shared.update((rid, other))
    return frozenset(shared)


def record_problem(record: ChatQualification, profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES,
                   face_admissions: Mapping[str, FaceAdmission] = FACE_ADMISSIONS) -> str | None:
    """None if ``record`` may admit a run of its setup that it matches: QUALIFIED, of one of this build's two setups
    with every part of that setup as the setup defines it, complete, resting on an accepted scene profile whose
    model and engine it names (and for setup B the face admission whose weights it names), read twice and audited,
    and with every measured value inside the limits; else the first thing missing. The limits are checked here
    again, whatever ``criteria_passed`` says."""
    rid = record.qualification_id
    if not isinstance(rid, str) or not RECORD_ID.fullmatch(rid):
        return "the record has no usable id"
    if record.status is not QualificationStatus.QUALIFIED:
        return f"chat qualification {rid} is {getattr(record.status, 'value', 'of no known status')}, not qualified"
    setup = CHAT_PROFILES.get(record.profile) if isinstance(record.profile, str) else None
    if setup is None:
        if is_history(record):
            return (f"chat qualification {rid} was made under the earlier criteria {LEGACY_CRITERIA_ID} and names no "
                    "setup: it is kept as history and admits nothing in this build")
        return f"chat qualification {rid} names no setup that this build defines"
    if record.criteria_id != setup.criteria_id or record.criteria_passed is not True:
        return f"chat qualification {rid} has no recorded pass against {setup.criteria_id}"
    if (tuple(record.features), record.stream_profile, tuple(record.options), record.model_set) != (
            setup.features, setup.stream_profile, setup.options, setup.model_set):
        return f"chat qualification {rid} is not for setup {setup.letter} as this build defines it"
    if not HEX64.fullmatch(record.code_identity or "") or not HEX40.fullmatch(record.tested_commit or ""):
        return f"chat qualification {rid} lacks its build identity or its full commit"
    problem = accepted_profile_problem(record.profile_id, profiles)
    if problem is not None:
        return f"chat qualification {rid}: {problem}"
    profile = profiles[record.profile_id]
    if (profile.llm.sha256, profile.mmproj.sha256) != (record.llm_sha256, record.mmproj_sha256):
        return f"chat qualification {rid} names another model or projector than its resource profile"
    from .models import SCENE_MODEL_SETS  # here: models imports adapters, as this module does

    from .models import LFM3_LLAMA_CPP_COMMIT

    chosen = SCENE_MODEL_SETS.get(record.model_set)
    # the set both setups use is pinned to one llama.cpp commit: the record names it in full, not by a prefix
    if chosen is None or record.model_set != SCENE_MODEL_SET or record.llama_commit != LFM3_LLAMA_CPP_COMMIT:
        return f"chat qualification {rid} names another llama.cpp build than its scene model set"
    # a profile of this build's own registry measured the set's own files, or the record mixes two models
    if RESOURCE_PROFILES.get(record.profile_id) is profile and (profile.llm.sha256, profile.mmproj.sha256) != (
            chosen.model.sha256, chosen.mmproj.sha256):
        return f"chat qualification {rid} names a resource profile that measured another model than its scene model set"
    if not HEX64.fullmatch(record.engine_sha256 or "") or record.engine_sha256 != profile.engine_sha256:
        return f"chat qualification {rid} names another detector engine than its resource profile"
    problem = _face_files_problem(record, setup, profiles, face_admissions)
    if problem is not None:
        return problem
    if not isinstance(record.platform, PlatformFacts) or not record.platform.complete():
        return f"chat qualification {rid} lacks the platform it was measured on"
    if not RUN_DIR.fullmatch(record.run_dir or "") or not BOOT_ID.fullmatch(record.boot_id or ""):
        return f"chat qualification {rid} lacks its run or its boot ID"
    if rid != record_id_for(record.run_dir):
        return f"chat qualification {rid} is not filed under its own run's id"
    problem = _evidence_problem(record)
    if problem is not None:
        return problem
    if not isinstance(record.decision, str) or not record.decision.strip() or setup.scope not in record.limitations:
        return f"chat qualification {rid} lacks the maintainer's decision or its stated limits"
    if any(other.scope in record.limitations for other in CHAT_PROFILES.values() if other is not setup):
        return f"chat qualification {rid} states another setup's limits beside its own"
    size = record.stream_size
    if not (isinstance(size, tuple) and len(size) == 2 and all(type(side) is int and side > 0 for side in size)):
        return f"chat qualification {rid} lacks the size of the picture it was measured with"
    if (setup.frame is not None and size != setup.frame) or (
            setup.frame is None and not (size[0] > SUB_FRAME[0] and size[1] > SUB_FRAME[1])):
        return f"chat qualification {rid} was measured with another picture than setup {setup.letter} reads"
    return _measured_problem(record, setup)


def _face_files_problem(record: ChatQualification, setup: ChatProfile, profiles: Mapping[str, ResourceProfile],
                        face_admissions: Mapping[str, FaceAdmission]) -> str | None:
    rid = record.qualification_id
    named = (record.face_admission_id, record.face_model_sha256, record.face_detector_sha256)
    if setup.face is None:
        if any(named) or record.face_enrolled is not None:
            return f"chat qualification {rid} names a face workload, and setup {setup.letter} has none"
        return None
    if record.face_admission_id != setup.face.admission_id:
        return f"chat qualification {rid} names another face admission than setup {setup.letter} measures"
    problem = face_admission_problem(record.face_admission_id, validation_run=True, profiles=profiles,
                                     admissions=face_admissions)
    if problem is not None:
        return f"chat qualification {rid}: {problem}"
    admission = face_admissions[record.face_admission_id]
    if (admission.model_weights.sha256, admission.detector_weights.sha256) != (
            record.face_model_sha256, record.face_detector_sha256) or not HEX64.fullmatch(record.face_model_sha256 or ""):
        return f"chat qualification {rid} names other face weights than its face admission"
    return None


def _evidence_problem(record: ChatQualification) -> str | None:
    rid = record.qualification_id
    try:
        names = [name for name, _ in record.evidence_sha256]
        sums = dict(record.evidence_sha256)
    except (TypeError, ValueError):
        return f"chat qualification {rid} lacks its evidence checksums"
    if sorted(names) != sorted(EVIDENCE_NAMES) or any(not HEX64.fullmatch(digest or "") for digest in sums.values()):
        return (f"chat qualification {rid} lacks its evidence checksums (the report, its second reading, the seal and "
                "the audit, each once)")
    if sums[SECOND_READING_NAME] != sums[REPORT_NAME]:
        return f"chat qualification {rid}: its two readings are not the same, byte for byte"
    if len({sums[REPORT_NAME], sums[SUMS_NAME], sums[AUDIT_NAME]}) != 3:
        return f"chat qualification {rid} repeats one checksum for different evidence"
    return None


def _number(value: object) -> bool:
    """A finite number: never a truth value, never NaN or an infinity (which every comparison lets through)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int beyond a float's range is no measured figure: refused, never raised
        return False


def _measured_problem(record: ChatQualification, setup: ChatProfile) -> str | None:
    rid = record.qualification_id
    checks = [
        ("duration_s", "at least", MIN_DURATION_S, lambda v: v >= MIN_DURATION_S),
        ("steady_max_bytes", "at most", STEADY_LIMIT_BYTES, lambda v: v <= STEADY_LIMIT_BYTES),
        ("peak_bytes", "at most", PEAK_LIMIT_BYTES, lambda v: v <= PEAK_LIMIT_BYTES),
        ("scene_deadline_missed", "exactly", 0, lambda v: v == 0),
        ("scene_enrichment_skipped", "exactly", 0, lambda v: v == 0),
        ("chat_delay_max_ms", "at most", MAX_CHAT_DELAY_MS, lambda v: v <= MAX_CHAT_DELAY_MS),
        ("chat_grace_ms", "exactly", GRACE_MS, lambda v: v == GRACE_MS),
        ("questions_answered", "at least", MIN_ANSWERED, lambda v: v >= MIN_ANSWERED),
        ("questions_cancelled_for_scene", "at least", 1, lambda v: v >= 1),
        ("questions_cancelled_for_incident", "at least", 1, lambda v: v >= 1),
        ("signals_lost", "exactly", 0, lambda v: v == 0),
        ("detector_failures", "exactly", 0, lambda v: v == 0),
        ("gate_unreadable", "exactly", 0, lambda v: v == 0),
        ("processed_fps_min", "at least", MIN_PROCESSED_FPS, lambda v: v >= MIN_PROCESSED_FPS),
        ("deliveries_attempted", "exactly", 0, lambda v: v == 0),
        ("guard_pressure_stop_bytes", "exactly", GUARD_PRESSURE_STOP_BYTES, lambda v: v == GUARD_PRESSURE_STOP_BYTES),
        ("load_every_s", "exactly", LOAD_EVERY_S, lambda v: v == LOAD_EVERY_S),
        ("load_span_s", "at least", LOAD_SPAN_S, lambda v: v >= LOAD_SPAN_S),
        ("workloads_running_captures", "exactly", len(CAPTURES), lambda v: v == len(CAPTURES)),
        ("feature_changes", "exactly", 0, lambda v: v == 0),
    ]
    if setup.face is not None:
        checks.append(("face_enrolled", "exactly", ENROLLMENTS, lambda v: v == ENROLLMENTS))
    for name, relation, limit, holds in checks:
        value = getattr(record, name)
        if not _number(value) or value < 0:
            return f"chat qualification {rid} lacks its recorded {name}"
        if not holds(value):
            return f"chat qualification {rid} {name} {value} is not {relation} {limit}"
    if record.steady_max_bytes > record.peak_bytes or record.load_span_s > record.duration_s:  # type: ignore[operator]
        return f"chat qualification {rid} states figures that cannot be one run's (a steady value above its peak, or a load longer than the run)"
    incidents = record.questions_cancelled_for_incident
    scenes = record.questions_cancelled_for_scene
    if type(incidents) is not int or type(scenes) is not int or incidents > scenes:
        return f"chat qualification {rid} has inconsistent interruption counts"
    if record.guard_status != "duration_stop":
        return f"chat qualification {rid} was not a run the guard ended at its full duration"
    if record.swap_rule != SWAP_RULE:
        return f"chat qualification {rid} was not a run under the guard's strict swap rule"
    if not _number(record.gate_samples) or not (
            record.gate_samples >= MIN_GATE_SAMPLE_SHARE * record.duration_s):  # type: ignore[operator]
        return f"chat qualification {rid} lacks the pressure gate's samples for its duration"
    return _captures_problem(record)


def _captures_problem(record: ChatQualification) -> str | None:
    """The four status captures, each at its moment and each at least at the floor: the lowest rate is one of them."""
    rid = record.qualification_id
    try:
        taken = [(name, at) for name, at, _ in record.captures]
        rates = [fps for _, _, fps in record.captures]
    except (TypeError, ValueError):
        return f"chat qualification {rid} lacks its status captures"
    if taken != list(CAPTURES) or not all(_number(fps) for fps in rates):
        return f"chat qualification {rid} lacks its four status captures (120, 600, 1200 and 1790 s from readiness)"
    if not all(fps >= MIN_PROCESSED_FPS for fps in rates):  # each one: a comparison of the lowest alone can miss one
        return f"chat qualification {rid} processed frame rate {min(rates)} at a capture is not at least {MIN_PROCESSED_FPS}"
    if min(rates) != record.processed_fps_min:
        return f"chat qualification {rid} states another lowest frame rate than its captures"
    return None


# ---------------------------------------------------------------- which setup a run is, and whether a record covers it


def setup_of(facts: RunFacts) -> tuple[ChatProfile | None, str | None]:
    """(the setup whose features ``facts`` selects on that setup's stream, why the run is nevertheless not exactly
    it), or (None, why it is neither setup). (setup, None): the run is that setup, exactly."""
    if facts.device_artifacts:
        return None, "device_artifacts"
    selected = tuple(sorted(facts.features))
    setup = next((p for p in CHAT_PROFILES.values() if tuple(sorted(p.features)) == selected), None)
    if setup is None:
        return None, "features"
    if facts.stream_profile != setup.stream_profile:
        return None, "stream_profile"
    if tuple(facts.options) != setup.options:
        return setup, "options"
    if facts.notification_channels != 0:
        return setup, "notification_channels"
    if setup.face is not None or facts.face is not None:
        why = _face_difference(setup.face, facts.face)
        if why is not None:
            return setup, why
    if tuple(facts.settings):
        return setup, "settings"
    return setup, None


def _face_difference(measured: FaceFacts | None, face: FaceFacts | None) -> str | None:
    if measured is None or face is None:
        return "face_pipeline"  # a face workload where the setup has none, or none where it has one
    if face.validation_run is not measured.validation_run:
        return "face_validation"
    if (face.retention, face.track_once) != (measured.retention, measured.track_once):
        return "face_retention"
    return None if face == measured else "face_pipeline"


def difference(record: ChatQualification, facts: RunFacts) -> str | None:
    """None if ``facts``, a run of the record's own setup, is the run ``record`` measured; else the first
    difference (a NOT_COVERED key). The build is compared FIRST: "model" and "platform" are therefore said only of
    a record that names this very build (an approval of this build that does not cover the run), and a record of
    another build is "build" whatever else differs (history here: PENDING_DIFFERENCES, ``approval_of``)."""
    if facts.code_identity is None:
        return "build_unreadable"
    if facts.code_identity != record.code_identity:
        return "build"
    if (facts.profile_id, facts.model_set) != (record.profile_id, record.model_set):
        return "model"
    if not facts.platform.complete() or facts.platform != record.platform:
        return "platform"
    return None


def extension_problem(extension: ChatExtension, record: ChatQualification | None, identity: str | None,
                      files: tuple[tuple[str, str], ...] | None) -> str | None:
    """None if ``extension`` is exactly the one extension this build's rule knows AND extends ``record`` to the
    build ``identity`` whose runtime files are ``files``; else the first thing that is not so (it then extends
    nothing). ``record``: the measured record it names, as the registry holds it; the caller has found it sound
    (``record_problem``), filed once and under its own id. ``identity`` and ``files``: this build's, as read from
    its own folder (``code_identity``, ``runtime_files``); None when they could not be read.

    Every comparison is of whole values. The entry must be approved, name the rule's record, setup, measured
    build and day, be filed under the one id that gives, and list exactly the rule's files with the rule's
    checksums. The record must name the measured build. The build must be the one the entry names. And the files:
    each listed file must be, on disk, the file the entry says the extended build has, and the build's identity
    computed again with only the listed files' earlier checksums put back must be the measured build's. That last
    line is what shows that no other file differs, and that none was added or removed."""
    try:
        return _extension_problem(extension, record, identity, files)
    except (AttributeError, TypeError, ValueError):  # not written as an extension is: refused, never raised
        return "the extension is not written as an extension is"


def _extension_problem(extension: ChatExtension, record: ChatQualification | None, identity: str | None,
                       files: tuple[tuple[str, str], ...] | None) -> str | None:
    rule = EXTENSION_RULE
    eid = extension.extension_id
    if not isinstance(extension, ChatExtension) or not isinstance(eid, str) or not EXTENSION_ID.fullmatch(eid):
        return "the extension has no usable id"
    if extension.status is not ExtensionStatus.APPROVED:
        return f"chat extension {eid} is {getattr(extension.status, 'value', 'of no known status')}, not approved"
    if (extension.source, extension.profile, extension.approved_on, extension.measured_identity) != (
            rule.source, rule.profile, rule.approved_on, rule.measured_identity):
        return (f"chat extension {eid} is not the one this build's rule knows (another record, setup, measured "
                "build or day of decision)")
    if eid != extension_id_for(extension.source, extension.approved_on):
        return f"chat extension {eid} is not filed under its own id"
    if (not HEX64.fullmatch(extension.extended_identity or "")
            or not HEX40.fullmatch(extension.extended_commit or "")
            or extension.extended_identity == extension.measured_identity):
        return f"chat extension {eid} lacks the build it is for or that build's full commit"
    if (not all(isinstance(said, str) and said.strip() for said in (extension.decision, extension.not_retested))
            or extension.approved_on not in extension.decision):
        return f"chat extension {eid} lacks the owner's decision with its day, or what was not retested"
    listed = tuple((path, before, after) for path, before, after in extension.files)
    if tuple(path for path, _, _ in listed) != rule.paths:
        return f"chat extension {eid} does not list exactly the files this build's rule names"
    if any(not HEX64.fullmatch(before or "") or not HEX64.fullmatch(after or "") or before == after
           for _, before, after in listed):
        return f"chat extension {eid} lacks a listed file's checksum before or after the change"
    both_sides = {path: (before, after) for path, before, after in rule.fixed}
    measured = dict(rule.own)
    for path, before, after in listed:
        if (path in both_sides and (before, after) != both_sides[path]) or (
                path in measured and before != measured[path]):
            return f"chat extension {eid} states another checksum of {path} than this build's rule"
    if (record is None or record.qualification_id != extension.source or record.profile != extension.profile
            or record.code_identity != extension.measured_identity):
        return f"chat extension {eid} does not extend its record as the registry holds it"
    if identity is None or files is None:
        return f"chat extension {eid}: this build's own files could not be read to compare them"
    if identity != extension.extended_identity:
        return f"chat extension {eid} names another build than this one"
    files = tuple((path, checksum) for path, checksum in files)
    actual = dict(files)
    if len(actual) != len(files) or identity_of(files) != identity:
        return f"chat extension {eid}: the files read are not the build that was identified"
    for path, _, after in listed:
        if actual.get(path) != after:
            return f"chat extension {eid}: {path} is not the file the extension names for this build"
    earlier = {path: before for path, before, _ in listed}
    as_measured = tuple((path, earlier.get(path, checksum)) for path, checksum in files)
    if identity_of(as_measured) != extension.measured_identity:
        return f"chat extension {eid}: this build differs from the measured build in more than the listed files"
    return None


def _extension_for(extendable: list[str], records: Mapping[str, ChatQualification],
                   extensions: Mapping[str, ChatExtension], identity: str | None,
                   files: tuple[tuple[str, str], ...] | None) -> tuple[ChatExtension, ChatQualification] | None:
    """(the extension, the record it extends) when the registry's ONE extension extends one of ``extendable`` to
    this build; else None. ``extendable``: the ids of sound records of one setup, each filed once and under its own
    id. A registry with more than one extension applies none: this build's rule knows one."""
    try:
        entries = list(extensions.items())
    except (AttributeError, TypeError):
        return None
    if len(entries) != 1:
        return None
    key, extension = entries[0]
    source = getattr(extension, "source", None)
    if not isinstance(key, str) or getattr(extension, "extension_id", None) != key or source not in extendable:
        return None
    if files is None:
        try:
            files = runtime_files()
        except OSError:
            return None
    record = records[source]
    return (extension, record) if extension_problem(extension, record, identity, files) is None else None


def extension_says(extension: ChatExtension) -> str:
    """What is said wherever chat is supported by ``extension`` (ids, a day and file names; no value of a run):
    that it is the owner's decision and no measurement of this build, and which files differ."""
    names = ", ".join(path for path, _, _ in extension.files)
    return (f"the owner's decision of {extension.approved_on} ({extension.extension_id}) extends chat qualification "
            f"{extension.source}, which measured an earlier build of Sentinel, to this build; this build differs from "
            f"the measured one in {len(extension.files)} files ({names}) and was not retested live")


def _refused(reason: str, difference_: str, setup: ChatProfile | None, rid: str | None = None) -> ChatDecision:
    return ChatDecision(ChatAdmission(admitted=False, reason=reason, validation_allowed=True), VALIDATION_ONLY, rid,
                        difference_, None if setup is None else setup.key)


def decide(facts: RunFacts, records: Mapping[str, ChatQualification] | None = None,
           profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES,
           face_admissions: Mapping[str, FaceAdmission] = FACE_ADMISSIONS, *,
           extensions: Mapping[str, ChatExtension] | None = None,
           files: tuple[tuple[str, str], ...] | None = None) -> ChatDecision:
    """The decision for one run, before anything is loaded (``confirm`` follows once the models have loaded).

    With no record in the build it is the decision every build before fix16 had (``CHAT_ADMISSION`` itself: not
    admitted; a validation run may ask). With records: admitted by the first record of the run's OWN setup that is
    sound and covers the run exactly; otherwise not admitted, naming the setup whose approval is pending and why.

    Beta.2, the owner's decision of 25 December 2026: when no record covers the run and a sound record of its
    setup differs from it in the BUILD ALONE, the one extension the registry holds may extend that record to this
    build (``extension_problem``: every checksum, against the files this build runs from). The decision then
    states the extension beside the record. ``extensions`` and ``files`` are for tests, as ``records`` is (None:
    the build's own registry, and its own files as read from its folder); no run supplies either. The build's own
    extension is read only together with the build's own records: a caller that supplies records supplies the
    extension too, or there is none."""
    if extensions is None:
        extensions = registry_extensions() if records is None else {}
    records = registry() if records is None else records
    setup, why = setup_of(facts)
    if not records:
        return ChatDecision(CHAT_ADMISSION, VALIDATION_ONLY, None, NO_RECORD, None if setup is None else setup.key)
    if setup is None:
        return _refused(f"not admitted: this run is neither of the two setups an approval can cover "
                        f"({NOT_A_SETUP[why]}), so chat stays unavailable", why, None)  # type: ignore[index]
    if why is not None:
        return _refused(f"not admitted: this run is not exactly setup {setup.letter} ({NOT_THE_SETUP[why]}), so "
                        "chat stays unavailable", why, setup)
    shared = repeated(records)
    sound: tuple[str, str] | None = None
    unsound: str | None = None
    extendable: list[str] = []  # sound records of this setup that differ from the run in the build alone
    for rid in sorted(records):
        record = records[rid]
        if record.profile != setup.key:  # another setup's record, or an earlier one: never this run's
            continue
        if record.qualification_id != rid or rid in shared or record_problem(record, profiles, face_admissions):
            unsound = unsound or rid
            continue
        differs = difference(record, facts)
        if differs is None:
            return ChatDecision(ChatAdmission(
                admitted=True,
                reason=f"admitted: chat qualification {rid} covers this build, model, device and setup {setup.letter}",
                evidence=(f"{rid}: {record.criteria_id}, run {record.run_dir} of commit {record.tested_commit[:12]}; "
                          f"{record.decision}"),
                validation_allowed=False), SUPPORTED, rid, None, setup.key, record.stream_size)
        # which sound record's difference is reported: one of THIS build (its model or device differs) before one
        # of another build, whatever their ids' order. So "build" is reported only when no sound record of the
        # setup names this build, and what is said of the approval (pending, or existing and not covering) is
        # what the registry holds
        if sound is None or (sound[1] in BUILD_DIFFERENCES and differs not in BUILD_DIFFERENCES):
            sound = (rid, differs)
        if differs == "build" and difference(record, replace(facts, code_identity=record.code_identity)) is None:
            extendable.append(rid)
    extended = _extension_for(extendable, records, extensions, facts.code_identity, files)
    if extended is not None:  # the owner's one extension of a measured record to this very build
        extension, record = extended
        rid = record.qualification_id
        return ChatDecision(ChatAdmission(
            admitted=True,
            reason=(f"admitted: chat extension {extension.extension_id} extends chat qualification {rid} of setup "
                    f"{setup.letter} to this build, for this model and device; this build was not retested live"),
            evidence=(f"{extension.extension_id}: {extension.decision}; it extends {rid}: {record.criteria_id}, run "
                      f"{record.run_dir} of commit {record.tested_commit[:12]}; {record.decision}"),
            validation_allowed=False), SUPPORTED, rid, None, setup.key, record.stream_size, extension.extension_id)
    if sound is not None:  # a sound record of this setup, for another build, model or device
        rid, differs = sound
        return _refused(f"not admitted: chat qualification {rid} of setup {setup.letter} does not cover this run "
                        f"({NOT_COVERED[differs]}), so chat stays unavailable", differs, setup, rid)
    if unsound is not None:
        return _refused(f"not admitted: chat qualification {unsound} of setup {setup.letter} does not cover this run "
                        f"({NOT_COVERED['record_invalid']}), so chat stays unavailable", "record_invalid", setup,
                        unsound)
    return _refused(f"not admitted: no approval of setup {setup.letter} is recorded in this build (its qualification "
                    "is pending), so chat stays unavailable", "no_record_for_setup", setup)


def validation_summary(facts: RunFacts) -> dict[str, Any]:
    """What a guarded validation run states of itself (fixed labels): that it is one, and which setup it is,
    exactly (the setup whose reading judges it), or why it is neither. It is admitted by nothing."""
    setup, why = setup_of(facts)
    exact = setup is not None and why is None
    out: dict[str, Any] = {"state": "validation_run", "criteria": setup.criteria_id if exact else None,  # type: ignore[union-attr]
                           "profile": setup.key if exact else None}  # type: ignore[union-attr]
    if why is not None:
        out["difference"] = why
    return out


def loaded_difference(setup: ChatProfile, loaded: LoadedFacts) -> str | None:
    """None if what the run loaded is ``setup``; else the first part that is not (a NOT_LOADED key)."""
    if not loaded.detector:
        return "detector_not_loaded"
    if loaded.scene_layers != setup.scene_layers or loaded.vision_on_gpu is not True:
        return "scene_not_loaded"
    if setup.face is None:
        return "face_pipeline_not_loaded" if loaded.face else None  # never: such a run selects no face recognition
    if not loaded.face:
        return "face_not_loaded"
    if loaded.face_detection != setup.face.detection or loaded.track_once is not setup.face.track_once:
        return "face_pipeline_not_loaded"
    if loaded.identities != ENROLLMENTS:
        return "enrollment_count"
    return None


def confirm(decision: ChatDecision, loaded: LoadedFacts) -> ChatDecision:
    """``decision`` once the models have loaded: unchanged unless it admitted a run whose loaded parts are not its
    setup's. Such a run is not admitted: what was asked for is not what runs."""
    if not decision.supported:
        return decision
    setup = CHAT_PROFILES[decision.profile]  # type: ignore[index]  # supported: a setup's key
    why = loaded_difference(setup, loaded)
    if why is None:
        return decision
    return _refused(f"not admitted: chat qualification {decision.qualification_id} of setup {setup.letter} covers "
                    f"that setup as loaded, and here {NOT_LOADED[why]}, so chat stays unavailable", why, setup,
                    decision.qualification_id)


def effect_problem(decision: ChatDecision, live: LiveFacts) -> str | None:
    """None while the setup ``decision`` admitted is in effect; else what is not (a NOT_IN_EFFECT key). The page
    says "Supported" only while this is None; for a HOLDS key picture questions wait until it is None again.
    Three of them cannot become None again within a run (UNTIL_RESTART): the runtime keeps ``gallery_changed``
    once it was true, and restarts nothing that stopped."""
    if not decision.supported:
        return None
    setup = CHAT_PROFILES[decision.profile]  # type: ignore[index]
    if live.frame is None:
        return "no_picture"  # the picture the record measured has not been seen in this run
    if decision.frame is None or tuple(live.frame) != tuple(decision.frame):
        return "frame_size"
    if live.detector_running is not True:
        return "detector_unavailable"
    if setup.face is not None:
        if live.gallery_changed or live.identities != ENROLLMENTS:
            return "enrollment_changed"
        if live.face_on is not True:
            return "face_off"
        if live.face_running is not True:
            return "face_unavailable"
    if live.scene_on is not True:
        return "scene_off"
    if live.scene_running is not True:
        return "scene_unavailable"
    return None


def support_statement(records: Mapping[str, ChatQualification] | None = None,
                      profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES, *,
                      identity: str | None = None,
                      face_admissions: Mapping[str, FaceAdmission] = FACE_ADMISSIONS,
                      extensions: Mapping[str, ChatExtension] | None = None,
                      files: tuple[tuple[str, str], ...] | None = None) -> str:
    """What THIS build can say about chat before any run is looked at (the package's version text and its guides
    are checked against it): for each of the two setups, the sound record of this very build that approves it, or
    that its approval is pending; then the records it only keeps as history. A record of another build is never
    said to qualify this one. ``identity``: this build's (None: computed; unreadable files approve nothing).

    Beta.2, the owner's decision of 25 December 2026: a setup that no record of this build approves and that the
    registry's one extension extends to this build (``extension_problem``, against this build's own files) is said
    as exactly that: supported by the owner's extension of a record of another build, and not retested live.
    (As in ``decide``: the build's own extension is read only together with the build's own records.)"""
    if extensions is None:
        extensions = registry_extensions() if records is None else {}
    records = registry() if records is None else records
    if identity is None:
        try:
            identity = code_identity()
        except OSError:
            identity = ""
    shared = repeated(records)
    parts, current = [], set()
    applied: list[str] = []  # the extension, where it supports a setup in this build
    for setup in CHAT_PROFILES.values():
        of_setup = [rid for rid in sorted(records)
                    if records[rid].profile == setup.key and records[rid].qualification_id == rid
                    and rid not in shared and record_problem(records[rid], profiles, face_admissions) is None]
        approved = [rid for rid in of_setup if records[rid].code_identity == identity]
        current.update(approved)
        extended = None if approved else _extension_for(of_setup, records, extensions, identity or None, files)
        if extended is not None:
            extension, record = extended
            current.add(record.qualification_id)
            applied.append(extension.extension_id)
            parts.append(f"setup {setup.letter} ({setup.says}) is supported for chat by the owner-approved extension "
                         f"{extension.extension_id} of {record.qualification_id} ({record.platform.device_model}, L4T "
                         f"{record.platform.l4t}, scene model set {record.model_set}): that record measured another "
                         f"build of Sentinel (commit {record.tested_commit[:12]}), this build differs from it in the "
                         f"{len(extension.files)} files the extension lists "
                         f"({', '.join(path for path, _, _ in extension.files)}) and was not retested live")
        elif approved:
            record = records[approved[0]]
            parts.append(f"setup {setup.letter} ({setup.says}) is approved for chat by {', '.join(approved)} "
                         f"({record.platform.device_model}, L4T {record.platform.l4t}, scene model set "
                         f"{record.model_set})")
        else:
            parts.append(f"setup {setup.letter} ({setup.says}) is pending: no record of this build approves it")
    history = [rid for rid in sorted(records) if rid not in current]
    try:
        unused = sorted(str(key) for key in extensions if key not in applied)
    except TypeError:
        unused = []
    kept = ("" if not history and not unused else
            f". Kept as history, admitting nothing in this build: {', '.join(history + unused)} (earlier records, of "
            "another build or criteria, or not sound" + ("; an extension that is not this build's extends nothing"
                                                         if unused else "") + ")")
    if not current:
        return ("this build has no approved chat setup: " + "; ".join(parts) + kept + ". Chat is not admitted, stays "
                "unavailable and says why; only a guarded --chat-validation run may ask the model")
    return ("this build's chat approvals, each for exactly one setup: " + "; ".join(parts) + kept + ". On an approved "
            "setup --chat needs no --chat-validation; on any other run chat stays unavailable and says which setup "
            "is pending or what differs" + (". A setup supported by extension is said as that wherever chat is said "
                                            "to be supported: it is the owner's decision, and no measurement of "
                                            "this build" if applied else ""))


SETUPS_HELP = ("; ".join(f"setup {setup.letter}: {setup.says}" for setup in CHAT_PROFILES.values())
               + ". Which of them this build approves is decided at the start of each run and said in its starting "
               "line; the personal-beta package says it in its VERSION and its launcher's --check")
