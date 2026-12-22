"""Whether chat is admitted in a run: one effective decision that every surface reads (beta.2 fix16; D74, D77).

D74: "concurrent scene and chat use is admitted only by a recorded ChatAdmission, after operator-run resource and
interference checks". Until fix16 that record was one constant, ``scene.chat.CHAT_ADMISSION`` (not admitted), and the
only way chat could ask the model was a guarded validation run (``--chat-validation``, D77). Whether chat was
"supported" was therefore not a decision the build could make about a run: it was text.

Here the record gets the form the repository's other admissions have (``adapters.ResourceProfile``,
``adapters.FaceAdmission``). A ``ChatQualification`` is static data in ``scene.chat_qualifications``, added only by a
separate, maintainer-approved commit, from ONE measured run that ONE predeclared reading judged
(``benchmarks/runner/chat_qualify.py``, criteria ``CRITERIA_ID``). Nothing at runtime creates, edits or accepts one,
and no flag, file or environment value of a run stands for one: a run is compared with the records the build carries,
by ``decide``, and that is all.

A record is specific. It names

- **the build**: the SHA-256 of this package's own runtime files (``code_identity``: every file of the package but
  the registry itself, so that the commit that adds a record does not change the build the record names), with the
  full commit of the tested build for the audit;
- **the model**: the accepted scene resource profile (D46) whose model files, llama.cpp build, launch flags and
  request the run uses, with the model's and the projector's SHA-256 and the llama.cpp commit repeated here and
  compared with that profile and with the scene model set;
- **the platform**: the device model, the L4T release and the kernel, as the device itself reports them;
- **the selected features**: core monitoring with scene analysis and chat and WITHOUT face recognition, on the
  camera's substream, with the default (reference) file identity, never the device-artifacts route.

``decide`` returns one ``ChatDecision``. A run that a record covers is admitted: ``sentinel run --scene --chat``
offers chat without ``--chat-validation``, says nothing of an experiment, and is a monitoring run like any other. A
run that no record covers is exactly what it was before fix16: chat is unavailable and says why, with the first
difference when the build does carry a record; and a guarded validation run (``--chat-validation``) may still ask the
model, says that it is one, and is kept apart. An explicit validation run stays a validation run on any build.

What a record does NOT say is part of it (``SCOPE``): answers are advisory text about one frame and their accuracy
is not established; chat's response to memory pressure is shown with scripted readings, not by pressing the device;
nothing is said of face recognition with chat, of another camera, model, device or build.

Portable: stdlib only; nothing here reads a model file or touches the camera.
"""

from __future__ import annotations

import functools
import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from ..adapters import (
    RESOURCE_PROFILES,
    STEP4_MAX_PEAK_BYTES,
    STEP4_MIN_WINDOW_FPS,
    STEP4_TARGET_STEADY_BYTES,
    ResourceProfile,
    accepted_profile_problem,
)
from .chat import CHAT_ADMISSION, ChatAdmission

# ---------------------------------------------------------------- the predeclared reading's identity and limits

CRITERIA_ID = "chat-core-v1"
# The features a qualification is for, exactly: one more (face recognition) or one fewer is another run.
CORE, FACE, SCENE, CHAT = "core", "face", "scene", "chat"
QUALIFIED_FEATURES = (CORE, SCENE, CHAT)
QUALIFIED_STREAM = "sub"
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
SCOPE = ("advisory answers about one frame: their accuracy is not established by this record; chat's response to "
         "memory pressure (no new question, a running one cancelled, re-admission) is shown with scripted readings "
         "and never by pressing the device; it covers core monitoring with scene analysis and chat WITHOUT face "
         "recognition, one camera substream at 640x480, this model, this llama.cpp build, this device and this "
         "build of Sentinel, and nothing else")

SUPPORTED, VALIDATION_ONLY = "supported", "validation_only"
HEX64, HEX40 = re.compile(r"[0-9a-f]{64}"), re.compile(r"[0-9a-f]{40}")
BOOT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
RECORD_ID = re.compile(r"chatqual-[a-z0-9][a-z0-9-]{2,60}")
REPORT_NAME = "chat-qualification.json"  # the reading's own report, whose SHA-256 every record carries

# Why no record covers a run: fixed labels, and what each says in a reason (never a path, a name or a value).
DIFFERENCES = {
    "device_artifacts": "it runs on the device-artifacts route, whose files are not the measured ones",
    "features_face": "face recognition is selected, and chat was measured without it",
    "features": "its features are not core monitoring with scene analysis and chat",
    "stream_profile": "it reads another camera stream than the measured substream",
    "model": "its scene model or llama.cpp build is not the measured one",
    "build": "this is another build of Sentinel than the one that was measured",
    "build_unreadable": "this build's own files could not be read to compare them",
    "platform": "this device or its system software is not the measured one",
    "record_invalid": "the record itself is not complete, so it admits nothing",
}


class QualificationStatus(str, Enum):
    PENDING = "pending"  # measured or planned, not approved: admits nothing
    QUALIFIED = "qualified"  # passed CRITERIA_ID and approved by the maintainer's own commit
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


@dataclass(frozen=True)
class ChatQualification:
    """One measured run of core monitoring with scene analysis and chat that passed ``criteria_id``, copied from the
    reading's own report (chat_qualify.py), with the maintainer's decision that approved it.

    Entries are static code. A record becomes QUALIFIED only through a separate, maintainer-approved commit that
    adds it with its run, its evidence checksums and the decision; ``record_problem`` checks every value again here,
    so a record that does not meet the limits admits nothing whatever its status says."""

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
    features: tuple[str, ...] = QUALIFIED_FEATURES
    stream_profile: str = QUALIFIED_STREAM
    # --- the run and its reading
    criteria_id: str = CRITERIA_ID
    criteria_passed: bool | None = None
    run_dir: str = ""  # the run's records folder (its name only)
    boot_id: str = ""
    evidence_sha256: tuple[tuple[str, str], ...] = ()  # (file, SHA-256): the reading's report and the run's seal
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
    limitations: tuple[str, ...] = field(default=(SCOPE,))
    note: str = ""


@dataclass(frozen=True)
class ChatDecision:
    """The one decision of a run: ``admission`` is what the chat service is given; ``state`` SUPPORTED or
    VALIDATION_ONLY; the record it rests on, or the first difference to the records the build carries."""

    admission: ChatAdmission
    state: str
    qualification_id: str | None = None
    difference: str | None = None  # a DIFFERENCES key, or "no_qualification_record"

    @property
    def supported(self) -> bool:
        return self.state == SUPPORTED and self.admission.admitted

    def summary(self) -> dict[str, Any]:
        """Fixed labels only, for the starting line, the status and the launcher."""
        out: dict[str, Any] = {"state": self.state, "criteria": CRITERIA_ID}
        if self.qualification_id is not None:
            out["qualification"] = self.qualification_id
        if self.difference is not None:
            out["difference"] = self.difference
        return out


# ---------------------------------------------------------------- what a run is: the build and the platform

REGISTRY_FILE = "scene/chat_qualifications.py"  # the one file that is not part of the build a record names
IDENTITY_SUFFIXES = (".py", ".js", ".css", ".gbnf")
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


@functools.lru_cache(maxsize=8)
def _identity_of(root: str) -> str:
    base = Path(root)
    digest = hashlib.sha256()
    names = sorted(path.relative_to(base).as_posix() for path in base.rglob("*")
                   if path.suffix in IDENTITY_SUFFIXES and "__pycache__" not in path.parts and path.is_file())
    if not names:
        raise OSError("no file of the package was found")
    for name in names:
        if name == REGISTRY_FILE:
            continue
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256((base / name).read_bytes()).hexdigest().encode()
                      + b"\n")
    return digest.hexdigest()


def code_identity(root: Path | None = None) -> str:
    """The SHA-256 over this package's own runtime files: each file's path and its own SHA-256, in the order of the
    paths; every ``.py``, ``.js``, ``.css`` and ``.gbnf`` file of the package but the registry of records itself.
    Two installations of one build have one identity; any change to a file of the runtime gives another. OSError
    when the files cannot be read (``facts`` then records None, which matches no record)."""
    return _identity_of(str((root or PACKAGE_ROOT).resolve()))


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


# ---------------------------------------------------------------- the records, and whether one covers a run


def registry() -> Mapping[str, ChatQualification]:
    """The records this build carries (scene.chat_qualifications). Read when asked, so that the registry's own
    module can name ``ChatQualification`` without a circular import."""
    from .chat_qualifications import CHAT_QUALIFICATIONS

    return CHAT_QUALIFICATIONS


def record_problem(record: ChatQualification, profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES
                   ) -> str | None:
    """None if ``record`` may admit a run it matches: QUALIFIED, complete, resting on an accepted scene profile whose
    model it names, and with every measured value inside the limits of CRITERIA_ID; else the first thing missing.
    The limits are checked here again, whatever ``criteria_passed`` says."""
    rid = record.qualification_id
    if not isinstance(rid, str) or not RECORD_ID.fullmatch(rid):
        return "the record has no usable id"
    if record.status is not QualificationStatus.QUALIFIED:
        return f"chat qualification {rid} is {getattr(record.status, 'value', 'of no known status')}, not qualified"
    if record.criteria_id != CRITERIA_ID or record.criteria_passed is not True:
        return f"chat qualification {rid} has no recorded pass against {CRITERIA_ID}"
    if tuple(record.features) != QUALIFIED_FEATURES or record.stream_profile != QUALIFIED_STREAM:
        return f"chat qualification {rid} is not for core monitoring with scene analysis and chat on the substream"
    if not HEX64.fullmatch(record.code_identity or "") or not HEX40.fullmatch(record.tested_commit or ""):
        return f"chat qualification {rid} lacks its build identity or its full commit"
    problem = accepted_profile_problem(record.profile_id, profiles)
    if problem is not None:
        return f"chat qualification {rid}: {problem}"
    profile = profiles[record.profile_id]
    if (profile.llm.sha256, profile.mmproj.sha256) != (record.llm_sha256, record.mmproj_sha256):
        return f"chat qualification {rid} names another model or projector than its resource profile"
    from .models import SCENE_MODEL_SETS  # here: models imports adapters, as this module does

    chosen = SCENE_MODEL_SETS.get(record.model_set)
    built = re.search(r"\b[0-9a-f]{7,40}\b", chosen.llama_build) if chosen is not None else None  # the set's commit
    if (chosen is None or built is None or not HEX40.fullmatch(record.llama_commit or "")
            or not record.llama_commit.startswith(built.group(0))):
        return f"chat qualification {rid} names another llama.cpp build than its scene model set"
    if not isinstance(record.platform, PlatformFacts) or not record.platform.complete():
        return f"chat qualification {rid} lacks the platform it was measured on"
    if not record.run_dir or not BOOT_ID.fullmatch(record.boot_id or ""):
        return f"chat qualification {rid} lacks its run or its boot ID"
    names = [name for name, _ in record.evidence_sha256]
    if REPORT_NAME not in names or any(not name or not HEX64.fullmatch(digest or "")
                                       for name, digest in record.evidence_sha256):
        return f"chat qualification {rid} lacks its evidence checksums ({REPORT_NAME} among them)"
    if not record.decision or SCOPE not in record.limitations:
        return f"chat qualification {rid} lacks the maintainer's decision or its stated limits"
    return _measured_problem(record)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _measured_problem(record: ChatQualification) -> str | None:
    rid = record.qualification_id
    checks = (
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
    )
    for name, relation, limit, holds in checks:
        value = getattr(record, name)
        if not _number(value):
            return f"chat qualification {rid} lacks its recorded {name}"
        if not holds(value):
            return f"chat qualification {rid} {name} {value} is not {relation} {limit}"
    incidents = record.questions_cancelled_for_incident
    scenes = record.questions_cancelled_for_scene
    if type(incidents) is not int or type(scenes) is not int or incidents > scenes:
        return f"chat qualification {rid} has inconsistent interruption counts"
    if record.guard_status != "duration_stop":
        return f"chat qualification {rid} was not a run the guard ended at its full duration"
    if not _number(record.gate_samples) or record.gate_samples < MIN_GATE_SAMPLE_SHARE * record.duration_s:  # type: ignore[operator]
        return f"chat qualification {rid} lacks the pressure gate's samples for its duration"
    return None


def difference(record: ChatQualification, facts: RunFacts) -> str | None:
    """None if ``facts`` is the run ``record`` measured, else the first difference (a DIFFERENCES key)."""
    if facts.device_artifacts:
        return "device_artifacts"
    if tuple(sorted(facts.features)) != tuple(sorted(record.features)):
        return "features_face" if FACE in facts.features else "features"
    if facts.stream_profile != record.stream_profile:
        return "stream_profile"
    if (facts.profile_id, facts.model_set) != (record.profile_id, record.model_set):
        return "model"
    if facts.code_identity is None:
        return "build_unreadable"
    if facts.code_identity != record.code_identity:
        return "build"
    if not facts.platform.complete() or facts.platform != record.platform:
        return "platform"
    return None


def decide(facts: RunFacts, records: Mapping[str, ChatQualification] | None = None,
           profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES) -> ChatDecision:
    """The decision for one run. With no record in the build it is the decision every build before fix16 had
    (``CHAT_ADMISSION`` itself: not admitted; a validation run may ask). With records: admitted by the first one
    that is sound and covers the run exactly; otherwise not admitted, naming the first record and its difference."""
    records = registry() if records is None else records
    if not records:
        return ChatDecision(CHAT_ADMISSION, VALIDATION_ONLY, None, "no_qualification_record")
    first: tuple[str, str] | None = None
    for rid in sorted(records):
        record = records[rid]
        why = "record_invalid" if record.qualification_id != rid or record_problem(record, profiles) is not None \
            else difference(record, facts)
        if why is None:
            return ChatDecision(ChatAdmission(
                admitted=True,
                reason=f"admitted: chat qualification {rid} covers this build, model, device and selection",
                evidence=(f"{rid}: {record.criteria_id}, run {record.run_dir} of commit {record.tested_commit[:12]}; "
                          f"{record.decision}"),
                validation_allowed=False), SUPPORTED, rid)
        if first is None:
            first = (rid, why)
    rid, why = first  # type: ignore[misc]  # records is not empty
    return ChatDecision(ChatAdmission(
        admitted=False,
        reason=f"not admitted: chat qualification {rid} does not cover this run ({DIFFERENCES[why]}), so chat stays "
               "unavailable",
        validation_allowed=True), VALIDATION_ONLY, rid, why)


def support_statement(records: Mapping[str, ChatQualification] | None = None,
                      profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES) -> str:
    """What this build can say about chat before any run is looked at (the command's help, the package's version
    text and its guides are checked against it): which combinations it carries a sound record for, or that it
    carries none."""
    records = registry() if records is None else records
    sound = [records[rid] for rid in sorted(records)
             if records[rid].qualification_id == rid and record_problem(records[rid], profiles) is None]
    if not sound:
        return ("this build carries no chat qualification record: chat is not admitted, stays unavailable and says "
                "why; only a guarded --chat-validation run may ask the model")
    named = "; ".join(f"{record.qualification_id} ({record.platform.device_model}, L4T {record.platform.l4t}, scene "
                      f"model set {record.model_set}, core monitoring with scene analysis and chat, no face "
                      "recognition)" for record in sound)
    return (f"this build is qualified for chat on exactly: {named}. On that combination --chat needs no "
            "--chat-validation; on any other, chat stays unavailable and says the first difference")
