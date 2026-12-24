"""The alpha chat check's run, made by the real runtime (D80), and the face + chat integration run's (session 103).

``build_run`` drives DemoRuntime with a threaded scene worker and chat in its validation run (and, with ``face``, a
threaded face worker in its validation run too) over simulated minutes, writing the guard's files as step5_guard writes
them and the chat load as alpha_load records it. Used by test_alpha_check and test_integration_check. With
``grounding`` (session 106) the grounding check's four questions are asked at alpha_load's G slots and recorded with
alpha_load's own G record function, their synthetic answers (never real ones) in grounding.jsonl.

With ``trial`` (beta.2 fix17) it is a chat qualification run in the launcher's own layout: the incident store is the
run's own (``<obs>/db/sentinel.db``, where ``start.sh`` puts ``--data-dir``), and the one person walks into a zone, so
that the real zone rule opens a real case through the real incident service, the case's own frame is given to the
scene worker, the worker ends the question that was running, and the scene report is stored as that case's
annotation. Nothing of it is a stand-in but the tracker's boxes and the model's text. A ``Trial`` can also make the
scene model fail for a case's job, or the store refuse the annotation: what the runtime then leaves is what a reading
must be able to tell from a sound run.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sentinel.cli import status_line
from sentinel.config import parse_config
from sentinel.contracts import NormalizedBox, PixelFormat, ResizeTransform, StreamIdentity
from sentinel.demo_runtime import DemoRuntime, FaceRuntime, SceneRuntime
from sentinel.identity.window_stage import WindowSettings
from sentinel.identity.association import FaceObservation
from sentinel.identity.legacy_deepface import FaceRun
from sentinel.identity.matching import EnrolledIdentity, Enrollment
from sentinel.identity.worker import FaceWorker
from sentinel.incidents.service import IncidentService
from sentinel.jobs import JobPurpose, WorkerOutcome
from sentinel.media.capture import CapturedFrame, CaptureState, CaptureStatus, LatestFrame
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.media.jpeg import EncodedJpeg
from sentinel.scene.analyzer import RecentImages, ThreadedSceneAnalyzer
from sentinel.scene import chat_admission as ca
from sentinel.scene.chat import CHAT_ADMISSION, ChatCancelled, ChatQuestion
from sentinel.status_page import CHAT_STARTING, build_status, read_store
from sentinel.storage.database import Database
from sentinel.tracking.tracker import PersonTracker, RawTrack

NOW = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)
REPORT = json.dumps({"persons_visible": 1, "fire_or_smoke": False, "threat": "low", "observations": ["a person"],
                     "uncertainty": "low", "summary": "A synthetic report."})
CAPTURES = ((60.0, "e1"), (180.0, "k1"), (300.0, "a"), (420.0, "e2"), (540.0, "k2"), (590.0, "end"))
HELD_AT_S = 42.0  # this question is held until the next periodic scene job (every 4 s) ends it after its grace
LOOPBACK = [{"family": "tcp", "port": 18081, "scope": "loopback"}, {"family": "tcp", "port": 18090, "scope": "loopback"}]
# Beta.2 fix17, a qualification run's two zones (normalized, as a configuration writes them) and where the one person
# stands (pixels on the 640x480 frame, as the tracker gives them): clear of both, in the doorway, at the desk.
ZONES = {
    "door": {"zone_id": "door", "rule": "restricted", "polygon": [[0.5, 0.0], [1.0, 0.0], [1.0, 1.0], [0.5, 1.0]],
             "min_duration_s": 0.5, "gap_tolerance_s": 1.0, "severity": "warning"},
    "desk": {"zone_id": "desk", "rule": "dwell", "polygon": [[0.0, 0.5], [0.45, 0.5], [0.45, 1.0], [0.0, 1.0]],
             "min_duration_s": 2.0, "gap_tolerance_s": 1.0, "severity": "info"},
}
CLEAR_PX = (0.3, 0.2, 0.6, 0.9)  # the person every other run of this module has: the picture's top left corner
STANDS_PX = {"door": (400.0, 100.0, 500.0, 400.0), "desk": (100.0, 300.0, 200.0, 440.0)}


@dataclass(frozen=True)
class Visit:
    """The person stands in ``zone`` from ``start_s`` until ``end_s`` (seconds from readiness)."""

    start_s: float
    end_s: float
    zone: str = "door"


@dataclass(frozen=True)
class Trial:
    """A chat qualification run's script (beta.2 fix17). ``database``: the run's own incident store, where the
    launcher puts it. ``boot_id``: the boot the runtime's clock reports (its frames, its cases and its starting line
    name the same one). ``visits``: when the person stands in a zone; the first, by default, begins half a second
    after the held question started, so the case it opens ends that question. ``model_fails``: the scene model's
    request fails for every case's job (the runtime stores the failure as the case's annotation).
    ``annotations_refused``: the store refuses every annotation, as a volume that takes no more writes does (the
    runtime counts it, says so in its status and carries on)."""

    database: Path
    boot_id: str = "fake-boot-1"  # FakeClock's own
    visits: tuple[Visit, ...] = (Visit(HELD_AT_S + 0.5, HELD_AT_S + 4.5),)
    model_fails: bool = False
    annotations_refused: bool = False
    # The question load, as the supervised trial runs it: one alpha_load client, started before the guard, a question
    # every 6 s, for ``load_for_s`` from its first accepted question (--for-s; None: until the run ends).
    load_for_s: float | None = 1500.0
    # Load slots (seconds from readiness) whose question runs until a scene job ends it: a case's job at once, a
    # periodic check's after its grace.
    held_at: tuple[float, ...] = (HELD_AT_S,)
    # Moments at which somebody else asks a question through the same chat, which then runs like a held one. The
    # load knows nothing of it and records nothing of it.
    manual_at: tuple[float, ...] = ()
    # Questions the load asked while the runtime was still starting (the page answers 503 until chat exists).
    startup_refusals: int = 0
    up_s: float = 5000.0  # the device's monotonic clock at readiness (the load's and the guard's clock)
    # Beta.2 fix19: which of the build's two setups the run is (scene.chat_admission.CHAT_PROFILES). Setup B adds
    # face recognition on the main stream: a face worker in its validation run with the head-window stage's
    # settings and track-once retention, one enrollment, and a decoded picture of ``main_size`` with its 640x480
    # working copy. ``switches``: features the operator turns off or on during the run, through the runtime's own
    # feature controls (seconds from readiness, the feature, on); the run's output then carries their control lines.
    setup: str = "sub_core_chat"
    main_size: tuple[int, int] = (2304, 1296)
    switches: tuple[tuple[float, str, bool], ...] = ()
    profile_id: str = "step4cand-lfm3cap-20261028T174508Z"  # the accepted scene profile of the capped LFM3 launch


class ModelFailed(Exception):
    """The scene model's request failed (a stand-in for llama-server's error): the worker's own error path."""


class AnnotationsRefused(IncidentService):
    """An incident service whose store takes no annotation: every other write is the real one."""

    def annotate(self, evidence: Any, applicability: Any) -> Any:
        raise sqlite3.OperationalError("database or disk is full")



class Capture:
    def __init__(self, clock: FakeClock) -> None:
        self.stamper = FrameStamper("cam-1", clock)
        self.stamper.connect()

    @property
    def connected(self) -> StreamIdentity | None:
        return self.stamper.current_stream

    def status(self) -> CaptureStatus:
        return CaptureStatus(CaptureState.STREAMING, self.connected, 0, 1, 0, 0, None, None)

    def start(self) -> None:
        pass

    def stop(self, timeout_s: float) -> bool:
        return True


class Tracker:
    def __init__(self, box: tuple[float, float, float, float] = CLEAR_PX) -> None:
        self.box = box  # a trial moves it: the same person, somewhere else

    def load(self) -> None:
        pass

    def track(self, image: Any) -> list[RawTrack]:
        return [RawTrack(1, *self.box, 0.9)]

    def reset(self) -> None:
        pass


class Image:
    shape = (480, 640, 3)

    def copy(self) -> "Image":  # the face worker keeps a private copy of an offered frame
        return self


class Model:
    """The scene model's stand-in for chat: answers at once, except a question it is told to hold, which runs until a
    scene job's arrival aborts it (the real transport ends the request the same way)."""

    def __init__(self, answers: dict[str, tuple[str, bool]] | None = None) -> None:
        self.hold_next = False
        self.holding = threading.Event()
        self.answers = answers or {}  # session 106: synthetic answers by question (text, cut short)

    def __call__(self, question: ChatQuestion, image: Any, abort: Any = None,
                 max_tokens: Any = None) -> tuple[str, bool]:
        if not self.hold_next:
            return self.answers.get(question.question, ("A chair stands by the window.", False))
        self.hold_next = False
        self.holding.set()
        try:
            deadline = time.monotonic() + 10
            while abort is not None and abort.reason is None and time.monotonic() < deadline:
                time.sleep(0.002)
            raise ChatCancelled((abort.reason if abort is not None else None) or "cancelled")
        finally:
            self.holding.clear()


class SimTimers:
    """The scene worker's grace timers on the simulated clock: the run fires each when its time has come."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.pending: list[dict[str, Any]] = []

    def __call__(self, delay_s: float, call: Any) -> Any:
        entry = {"due": self.clock.monotonic_ns() + round(delay_s * 1e9), "call": call, "cancelled": False}
        self.pending.append(entry)
        return lambda: entry.update(cancelled=True)

    def fire_due(self) -> int:
        now, fired = self.clock.monotonic_ns(), 0
        for entry in [e for e in self.pending if e["due"] <= now]:
            self.pending.remove(entry)
            if not entry["cancelled"]:
                entry["call"]()
                fired += 1
        return fired


STARTUP = {
    "memory_policy": {"thp": "workload_disabled", "model_file_release": "post_load"},
    "thp_scope": {"before_launch": {"runtime": 1}, "llama_ready": {"runtime": 1, "scene_server": 1},
                  "workload_verified": {"runtime": 0, "scene_server": 1}},
    "thp_disable": {"verified": True, "reason": None, "set_rc": 0, "thp_enabled": 0},
    "releases": {"scene": {"settle_s": 15.0, "files": {"llm": {"result": "returned_0"},
                                                       "mmproj": {"result": "returned_0"}}},
                 "detector": {"settle_s": 15.0, "files": {"engine": {"result": "returned_0"}}}},
    "scene_server": {"state": "ready", "problem": None, "layers": "17/17", "vision_on_gpu": True},
    "scene_problem": None, "detector_problem": None, "notifier_problems": {}, "status_page": "http://127.0.0.1:18090/",
}


# Session 103, the face + chat integration run: one seated person (pixels on the 640x480 frame) whose face, inside the
# head region, matches the one enrolled identity (synthetic 4-D embeddings).
PERSON_PX = (100.0, 100.0, 200.0, 400.0)
FACE_BOX = NormalizedBox(x1=0.19, y1=0.22, x2=0.28, y2=0.35)
ENROLLMENT = Enrollment(model_revision="synthetic", dimension=4,
                        identities=(EnrolledIdentity(identity_id="idn-00000000000a",
                                                     prototypes=((1.0, 0.0, 0.0, 0.0),)),))
FACE_RELEASES = {"files": {"facenet512_weights.h5": {"result": "returned_0"},
                           "face_detection_yunet_2023mar.onnx": {"result": "returned_0"}}}
FCI_CAPTURES = ((60.0, "c1"), (240.0, "c2"), (470.0, "end"))
# Beta.2 fix19, a qualification run (``trial``): the wall clock at readiness. The launcher's records folder of the
# tests (obs-20261224T100000Z) was made 70 s before, START was typed 5 s before that, and the guard launched the
# runtime 10 s after the folder was made, 60 s before readiness.
TRIAL_READY = datetime(2026, 12, 24, 10, 1, 10, tzinfo=timezone.utc)
TRIAL_PLATFORM = {"device_model": "NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super", "l4t": "36.4.7",
                  "kernel": "5.15.148-tegra"}


def reseal(guard_dir: Path) -> None:
    """SET BY A TEST: after a test changed a status capture to state another device reading (a frame rate, a
    counter, a part that is off), the guard's record of the capture is brought up to date, as if the guard had
    saved that file. A test of the seal itself leaves it stale on purpose."""
    path = guard_dir / "result.json"
    result = json.loads(path.read_text())
    for capture in result.get("captures", []):
        saved = guard_dir / f"status-{capture.get('name')}.json"
        if "sha256" in capture and saved.is_file():
            body = saved.read_bytes()
            capture.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
    path.write_text(json.dumps(result))


def trial_facts(trial: "Trial") -> dict[str, Any]:
    """What a qualification run of ``trial.setup`` states of itself (demo_runtime.chat_facts_record), for THIS
    checkout's build: the setup's own values, as the runtime would read them from the launcher's options."""
    setup = ca.CHAT_PROFILES[trial.setup]
    return {"features": list(setup.features), "stream_profile": setup.stream_profile, "profile_id": trial.profile_id,
            "model_set": setup.model_set, "device_artifacts": False, "code_identity": ca.code_identity(),
            "platform": dict(TRIAL_PLATFORM), "options": list(setup.options), "notification_channels": 0,
            "face": None if setup.face is None else setup.face.record(), "settings": []}


def _matching_face(frame, image) -> FaceRun:
    return FaceRun((FaceObservation(frame=frame.key, box=FACE_BOX, quality=0.9, embedding=(0.97, 0.1, 0.0, 0.05)),),
                   1, 0)


def _settle(worker: FaceWorker | None) -> None:
    deadline = time.monotonic() + 5
    while worker is not None and (worker.status()["busy"] or worker.status()["waiting"]):
        assert time.monotonic() < deadline
        time.sleep(0.0005)


def _follow(runtime: DemoRuntime, status: int, document: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Follow an accepted question to its end, as alpha_load does (through the service directly)."""
    job = document.get("job")
    deadline = time.monotonic() + 10
    while job and document.get("state") in ("sending", "waiting", "answering") and time.monotonic() < deadline:
        time.sleep(0.002)
        status, document = runtime.chat.poll(job)
    return status, document


def build_run(mods, root: Path, *, fps: float = 4.0, duration: float = 600.0, pressure: Any = None,
              face: bool = False, live: bool = True, captures_at: tuple = CAPTURES,
              analyze: Any = _matching_face, grounding: dict[str, dict[str, Any]] | None = None,
              viewer: bool = False, trial: Trial | None = None) -> Path:
    """``face`` (session 103): face recognition in its validation run as well, one person in view, its identity records
    on stdout, and the guard's face_chat readiness recorded; ``live``: the live view and its viewer. ``grounding``
    (session 106): G's questions at alpha_load's slots, by ID: {"answer": synthetic text, "cut": bool} or
    {"hold": True} (held until the next scene job cancels it); grounding.jsonl written as alpha_load writes it, with the
    slots the run never reached as not asked. ``viewer`` (session 109, with ``live``): a viewer pulls the newest picture
    once a simulated second through the live view's own next_frame, as the dashboard's player does, so that the status
    page's live-view counters count it. ``trial`` (beta.2 fix17): a chat qualification run, as ``Trial`` says."""
    run = root / "run"
    run.mkdir()
    clock = FakeClock(utc=NOW) if trial is None else FakeClock(utc=TRIAL_READY, boot_id=trial.boot_id,
                                                               mono_ns=round(trial.up_s * 1e9))
    setup = None if trial is None else ca.CHAT_PROFILES[trial.setup]
    main = setup is not None and setup.face is not None  # setup B: the main stream, with face recognition
    face = face or main
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                           **({"zones": list(ZONES.values())} if trial is not None else {}),
                           **({"capture": {"stream_profile": "main_single"}} if main else {})})
    slot, capture = LatestFrame(), Capture(clock)
    images = RecentImages()
    timers = SimTimers(clock)

    def run_job(job: Any, image: Any) -> WorkerOutcome:
        if trial is not None and trial.model_fails and job.purpose is JobPurpose.ENRICHMENT:
            raise ModelFailed  # the worker's own error path: an error outcome for this job, and it carries on
        return WorkerOutcome.completed(job.job_id, REPORT)

    scene = SceneRuntime(ThreadedSceneAnalyzer(run_job, images, revision="1+lfm2-vl-1.6b-q4_0",
                                               now=clock.monotonic_ns, schedule=timers), images)
    db_path = root / "sentinel.db" if trial is None else trial.database
    db = Database.open(db_path)
    service = AnnotationsRefused if trial is not None and trial.annotations_refused else IncidentService
    stands = Tracker(PERSON_PX) if face else Tracker()
    g_slots = {g: (g, offset, question) for g, offset, question in mods.load.GROUNDING} if grounding is not None else {}
    model = Model({g_slots[g][2]: (spec["answer"], spec.get("cut", False)) for g, spec in (grounding or {}).items()
                   if "answer" in spec})
    worker = FaceWorker(analyze, clock) if face else None
    face_runtime = None
    if face:  # setup B: with the head-window stage's settings and track-once retention, as its launch has them
        face_runtime = FaceRuntime(worker, 1, True, **({"windows": WindowSettings(), "retention": replace(
            config.identity.retention_policy(), track_once=True)} if main else {}))
    # a qualification run states which setup it is (a validation run: nothing admits it), and has the feature
    # controls its launcher starts every run with
    statement = None if trial is None else {"state": "validation_run", "criteria": setup.criteria_id,
                                            "profile": setup.key, "approval": "pending"}
    runtime = DemoRuntime(config, clock, capture=capture, slot=slot,
                          incidents=service(db, clock, incidents=config.incidents,
                                            notifications=config.notifications),
                          tracker=PersonTracker(stands), scene=scene,
                          status_refresh_s=0.0, live_preview=live,
                          encode=lambda *a, **k: EncodedJpeg(b"\xff\xd8p\xff\xd9", 8, 8), chat=True, chat_run=model,
                          chat_admission=CHAT_ADMISSION, chat_validation=True, pressure=lambda: 3_000_000_000,
                          chat_decision=statement, feature_controls=trial is not None,
                          **({"face": face_runtime, "enrollment": ENROLLMENT} if face else {}))
    runtime.start()
    t0 = clock.monotonic_ns()
    ready = t0 / 1e9  # the clock's start (FakeClock's own: 1.0), the runtime's readiness on the guard's clock
    startup = {**STARTUP, "chat": runtime.chat.availability(),
               **({"live_preview": runtime.preview.bounds()} if live else {}),
               **({"face": {"validation_run": True, "identities_enrolled": 1}, "face_problem": None,
                   "releases": {**STARTUP["releases"], "face": FACE_RELEASES}} if face else {})}
    if trial is not None:  # as assemble states it for such a run (the runtime here is built directly)
        startup.update(
            scene_server={**STARTUP["scene_server"], "layers": setup.scene_layers},
            chat_admission={**statement, "boot_id": trial.boot_id, "facts": trial_facts(trial)},
            feature_controls={name: runtime.controls.switchable(name) for name in ("face", "scene", "chat",
                                                                                  "live_view", "snapshots")})
    if main:
        startup.update(
            face={"validation_run": True, "identities_enrolled": 1, "detection": setup.face.detection,
                  "stage": dict(setup.face.stage)},
            identity_retention=dict(setup.face.retention), identity_track_once=True,
            stream={"profile": "main_single", "decode_threads": 2, "working": [640, 480], "resize": "area",
                    "tracker_frame_counted": {"frames": {"bytetrack_lost_track": 30}}})
    lines = [json.dumps({"run": "starting", "startup": startup})]
    switches = [] if trial is None else sorted(trial.switches)
    refused_first = 0 if trial is None else trial.startup_refusals
    # the page's first answer to the load: at readiness, or, for a load started before the guard, while it started
    chat_lines = [json.dumps({"event": "started", "mono_s": ready - (6.0 * refused_first + 1.0 if refused_first else 0),
                              "questions": mods.load.QUESTIONS, "every_s": 6.0})]
    for k in range(refused_first, 0, -1):  # asked every 6 s; the page refuses each: the runtime is starting
        asked = ready - 6.0 * k
        chat_lines.append(json.dumps(mods.load._record(
            asked, "short" if k % 2 else "long", dict(CHAT_STARTING), 503, post_status=503, accepted_mono=None,
            ended_mono=asked + 0.004)))
    viewer_lines, pending, captures, next_status = [], list(captures_at), [], 0.0
    held = None  # (asked at, job, kind, G slot) of the question held until the next scene job ends it
    held_at = (HELD_AT_S,) if trial is None else trial.held_at
    for_s = None if trial is None else trial.load_for_s
    first, stopped = None, False  # the load's first accepted question, and whether it has stopped asking
    a0, g_pending, g_lines = None, sorted(g_slots.values(), key=lambda item: item[1]), []
    seen = None  # the newest picture the viewer was sent (stream epoch, frame)
    ended = 0  # questions the scene worker has ended for a scene job so far
    for n in range(1, int(duration * fps) + 1):
        t = n / fps
        clock.advance(ns=t0 + round(n * 1e9 / fps) - clock.monotonic_ns())
        if trial is not None:  # where the person stands on this frame
            zone = next((visit.zone for visit in trial.visits if visit.start_s <= t < visit.end_s), None)
            stands.box = CLEAR_PX if zone is None else STANDS_PX[zone]
        while switches and t >= switches[0][0]:  # the operator's own switch, through the runtime's feature controls
            _, feature, on = switches.pop(0)
            assert runtime.controls.request(feature, "on" if on else "off")[0] == 202
        if main:  # the main stream's decoded picture, with the 640x480 working copy the tracker and chat read
            wide, high = trial.main_size
            frame = capture.stamper.stamp(native_width=wide, native_height=high, pixel_format=PixelFormat.BGR,
                                          resize=ResizeTransform(output_width=640, output_height=480,
                                                                 scale_x=640 / wide, scale_y=480 / high))
            slot.publish(CapturedFrame(frame, Image(), Image()))
        else:
            frame = capture.stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
            slot.publish(CapturedFrame(frame, Image()))
        runtime.step(timeout_s=0)
        _settle(worker)  # the face worker's analysis (its own thread) ends before the loop goes on
        deadline = time.monotonic() + 5
        # The grace is over, or a case's job arrived (this step recorded the case and gave its frame to the worker):
        # the question ends before the simulated clock moves on.
        if timers.fire_due() or scene.analyzer.counters["side_preempted"] != ended:
            ended = scene.analyzer.counters["side_preempted"]
            while model.holding.is_set() and time.monotonic() < deadline:
                time.sleep(0.0005)
        while scene.analyzer.busy() and not model.holding.is_set() and time.monotonic() < deadline:
            time.sleep(0.0005)  # scene jobs finish at once here; only the held question stays running
        runtime.step(timeout_s=0)
        lines.extend(json.dumps(record) for record in runtime.drain_identity_records())
        lines.extend(json.dumps(record) for record in runtime.drain_control_records())  # as sentinel run prints them
        if held is not None and not model.holding.is_set():
            status, document = _follow(runtime, *runtime.chat.poll(held[1]))
            if held[2] is not None:  # the load's own question: it was accepted when asked, and ended now
                record = mods.load._record(held[0], mods.load.GROUNDING_KIND if held[3] else held[2], document,
                                           status, post_status=202, accepted_mono=held[0], ended_mono=ready + t)
                if held[3]:
                    record["g"] = held[3][0]
                    g_lines.append(json.dumps(mods.load._grounding_record(held[3], a0, held[0], held[2], document,
                                                                          status)))
                chat_lines.append(json.dumps(record))
            held = None
        if trial is not None and t in trial.manual_at:  # somebody else's question: asked, never recorded by the load
            model.hold_next = True
            status, document = runtime.chat.ask(ChatQuestion("Is anybody at the door?"))
            assert status == 202 and held is None, (status, document.get("reason"), held)
            deadline = time.monotonic() + 5
            while not model.holding.is_set() and time.monotonic() < deadline:
                time.sleep(0.0005)
            held = (ready + t, document["job"], None, None)
        asking = t % 6 == 0 and not stopped  # alpha_load's cadence: a question every 6 s, alternating
        if asking and for_s is not None and first is not None and ready + t - first >= for_s:
            chat_lines.append(json.dumps({"event": "stopped_asking", "mono_s": ready + t}))  # as --for-s ends it
            asking, stopped = False, True
        # every other run asks only while the scene worker is idle; a trial's load asks at every slot, as the tool does
        if asking and (trial is not None or not scene.analyzer.busy()):
            kind = "short" if (t // 6) % 2 else "long"
            g_slot = (g_pending.pop(0) if g_pending and a0 is not None and ready + t >= a0 + g_pending[0][1]
                      else None)
            hold = t in held_at or bool(g_slot and grounding[g_slot[0]].get("hold"))
            model.hold_next = hold and held is None
            status, document = runtime.chat.ask(ChatQuestion(g_slot[2] if g_slot else mods.load.QUESTIONS[kind]))
            if status != 202:
                model.hold_next = False  # a refused question never reaches the model: the next one is not held for it
            posted = status  # the status of the request that asked: the tool's post_status
            if status == 202 and first is None:
                first = ready + t  # --for-s counts from the first accepted question
            if status == 202 and a0 is None:
                a0 = ready + t  # A0: the first acceptance (the simulated clock does not move during the request)
            if hold and status == 202 and held is None:
                deadline = time.monotonic() + 5
                while not model.holding.is_set() and time.monotonic() < deadline:
                    time.sleep(0.0005)
                held = (ready + t, document["job"], kind if g_slot else "long", g_slot)  # as recorded before G
            else:
                status, document = _follow(runtime, status, document)
                record = mods.load._record(ready + t, mods.load.GROUNDING_KIND if g_slot else kind, document, status,
                                           post_status=posted, accepted_mono=ready + t if posted == 202 else None,
                                           ended_mono=ready + t)
                if g_slot:
                    record["g"] = g_slot[0]
                    g_lines.append(json.dumps(mods.load._grounding_record(g_slot, a0, ready + t, kind, document,
                                                                          status)))
                chat_lines.append(json.dumps(record))
        if live and viewer and n % int(fps) == 0:  # the dashboard's player: the newest picture newer than its last
            runtime.preview.encode_newest()
            answer = runtime.preview.next_frame(seen, wait_s=0.0)
            seen = answer.picture.order if answer.picture is not None else seen
        if live and n % int(fps) == 0:  # the viewer's tallies are written here; alpha_load's own on a real page
            viewer_lines.append(json.dumps({"second_mono_s": ready + t, "pictures": 14, "bytes": 14 * 30_000,
                                            "max_age_ms_when_sent": 180, "states": {}}))
        if t >= next_status:
            lines.append(json.dumps(status_line(runtime.snapshot())))
            next_status += 30.0
        while pending and t >= pending[0][0]:
            at, name = pending.pop(0)
            status = build_status(runtime.snapshot(), read_store(db_path), clock.utc_now(),
                                  runtime.preview.view() if live else None)
            body = json.dumps(status).encode()
            (run / f"status-{name}.json").write_bytes(body)
            # a trial's guard started this capture at its first pass after the offset (60 s to readiness, as
            # ``child`` says below); every other run keeps the figure its readings were made with. Beta.2 fix19:
            # the guard records the SHA-256 of what it saved (step5_guard.capture)
            captures.append({"name": name, "at_s": at, "status": "saved", "listeners": LOOPBACK,
                             "taken_after_launch_s": 70.0 + at if trial is None else round(60.0 + at + 0.104, 3),
                             **({} if trial is None else {"bytes": len(body),
                                                          "sha256": hashlib.sha256(body).hexdigest()})})
    shutdown = runtime.shutdown()
    lines.extend(json.dumps(record) for record in runtime.drain_identity_records())
    lines.append(json.dumps({"run": "stopped", "shutdown": shutdown, "database_closed": True,
                             "status": status_line(runtime.snapshot())}))
    db.close()
    (run / "run.jsonl").write_text("\n".join(lines) + "\n")
    (run / "chat-load.jsonl").write_text("\n".join(chat_lines) + "\n")
    if grounding is not None:  # as alpha_load writes it when it ends: the slots never reached, not asked
        why = mods.load.NOT_ASKED["never_accepted"] if a0 is None else mods.load.NOT_ASKED["page_gone"]
        g_lines += [json.dumps(mods.load._grounding_record(g_slot, a0, None, None, {}, None, state="not_asked",
                                                           reason=why)) for g_slot in g_pending]
        path = run / "grounding.jsonl"
        path.write_text("".join(line + "\n" for line in g_lines))
        path.chmod(0o600)
    if live:
        (run / "viewer.jsonl").write_text("\n".join(viewer_lines) + "\n")
    samples = (pressure or (lambda s: 3_900_000_000 if s > 30 else 4_400_000_000))
    (run / "guard.jsonl").write_text("".join(
        json.dumps({"t_mono": ready - 60 + k * 0.2, "pressure_bytes": samples(-60 + k * 0.2)}) + "\n"
        for k in range(int((duration + 60) / 0.2))))
    result = {
        "schema_version": 1, "mode": "step5_guard", "status": "duration_stop",
        "parameters": {"duration_s": duration, **({"require_ready": "face_chat"} if face else {})},
        "child": {"returncode": 0, "ready_after_s": 60.0, "ready_mono_s": ready},
        "guard": {"trigger": None, "peak_pressure_bytes": 4_400_000_000, "min_mem_free_bytes": 1_400_000_000,
                  "min_mem_available_bytes": 3_500_000_000},
        "stop": {"forced": False}, "cleanup_clear": True,
        "leftovers": {"llama_server_after_exit": 0, "llama_server_left": 0, "runtime_group_left": False,
                      "listeners_after": []},
        "captures": captures, "cues": [],
        "run_output": mods.guard.read_run_output(run / "run.jsonl"),
        **({"readiness": {"required": "face_chat", "met": True, "reason": None, "starting_after_s": 60.0}}
           if face else {}),
    }
    if trial is not None:  # as the guard writes them for the launcher's qualification run of this setup
        stamp = lambda seconds: (TRIAL_READY + timedelta(seconds=seconds)).isoformat()  # noqa: E731
        result.update(
            parameters={"duration_s": duration, "from_launch": False, "ready_timeout_s": 300.0, "stop_grace_s": 90.0,
                        "step4_headroom": True, "status_at": [{"at_s": at, "name": name} for at, name in captures_at],
                        "cues": [], "require_ready": setup.qualification_readiness,
                        "scene_layers": setup.scene_layers},
            limits={"pressure_stop_bytes": 4_800_000_000, "mem_free_floor_bytes": 1 << 30,
                    "mem_available_floor_bytes": 2 << 30, "swap_counters": "unchanged", "max_sample_gap_s": 0.5},
            child={"launched_utc": stamp(-60.0), "ready_after_s": 60.0, "ready_mono_s": ready, "returncode": 0,
                   "exited_utc": stamp(duration + 2.0), "ran_s": duration + 62.0},
            readiness={"required": setup.qualification_readiness, "met": True, "reason": None,
                       "starting_after_s": 60.0})
    (run / "result.json").write_text(json.dumps(result))
    return run
