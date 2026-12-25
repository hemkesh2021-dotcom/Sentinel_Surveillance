"""Synthetic people through the REAL runtime loop, for the beta.2 overlap tests (tests only; no camera, no model).

Adapted from a private preparation harness written for the accepted build (11e4484). Everything decided here is decided
by the source tree's own classes: DemoRuntime.step (the loop), PersonTracker, TrackTable, FaceWorker (its real thread),
window_stage.prepare / select (route B), LegacyDeepFaceBackend.window_faces / .faces / to_face_run,
association.associate, IdentityResolver (decide, best_match), ContinuityMonitor, RetentionLedger, EdgeCore._publish,
DemoRuntime's status rows (live.faces) and occupants view, and identity records.

Only MODEL OUTPUTS are synthetic, at these seams:
  1. person boxes and track numbers: TrackerBackend.track(image) -> RawTrack(track_id, pixel box, confidence).
     The track NUMBER is scripted too: Ultralytics/ByteTrack is not installed in this interpreter, so its assignment
     logic is not exercised; each scene states the tracker behaviour it assumes (numbers held, or exchanged).
  2. face detections: route B: the cached YuNet's detect(window image) -> rows (x, y, w, h, eyes, score) per head
     window; a plain run: DeepFace.represent(whole picture) -> items (facial_area, face_confidence, embedding).
  3. face embeddings: DeepFace.represent(...)'s "embedding": a synthetic 512-vector per synthetic person. The match /
     no-match decision is the real best_match()/decide() against a synthetic one-identity Enrollment ("synthetic-A"):
     person A's vector has cosine 0.993 to it, B's and C's about 0.1.
  Clocks: one injected FakeClock for everything. The face stage's latency is modelled by holding each real FaceWorker
  job until the fake clock has advanced its latency past its frame (``latency_s``, or per frame: ``latency_for``).
  ``clock_read_ns``, ``tracker_lag_ns`` and ``status_refresh_s`` let the clock behave like a real one (a reading
  advances it, the tracker's work takes time, the status a page reads is rebuilt at most that often).

Assumption inside seam 2 (a model of YuNet, not Sentinel logic): a face yields a row in a window when at least half of
its area lies inside that window; the row is the face's full box (it may reach past the window's edge).
"""

from __future__ import annotations

import dataclasses
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sentinel.config import parse_config
from sentinel.contracts import PixelFormat, ResizeTransform
from sentinel.demo_runtime import DemoRuntime, FaceRuntime
from sentinel.identity.continuity import iou as real_iou
from sentinel.identity.gallery import unit
from sentinel.identity.legacy_deepface import (
    DETECTION_DEEPFACE,
    DETECTOR_WEIGHTS,
    MODEL_WEIGHTS,
    LegacyDeepFaceBackend,
)
from sentinel.identity.matching import EnrolledIdentity, Enrollment
from sentinel.identity.window_stage import WindowSettings
from sentinel.identity.window_stage import prepare as prepare_windows
from sentinel.identity.worker import FaceWorker
from sentinel.incidents.service import IncidentService
from sentinel.media.capture import CapturedFrame, CaptureState, CaptureStatus, LatestFrame
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.storage.database import Database
from sentinel.tracking.tracker import PersonTracker, RawTrack

try:  # beta.2 E1: the runtime follows the sealed gallery (identity.follow); a tree before it reads the gallery once
    from sentinel.identity.follow import GalleryFollower
except ImportError:
    GalleryFollower = None  # type: ignore[assignment,misc]

HERE = Path(__file__).resolve().parent
A_ID = "synthetic-A"
A_LABEL = "synthetic-A-label"
MAIN_W, MAIN_H = 2304, 1296  # route B: the decoded picture
WORK_W, WORK_H = 640, 480  # the tracker's picture
SQUEEZE = ResizeTransform(output_width=WORK_W, output_height=WORK_H, scale_x=WORK_W / MAIN_W, scale_y=WORK_H / MAIN_H)
NS = 1_000_000_000


def vec(*head: float) -> tuple[float, ...]:
    return unit(tuple(head) + (0.0,) * (512 - len(head)))


EMBEDDING = {"A": vec(0.97, 0.1, 0.0, 0.05), "B": vec(0.1, 0.99, 0.0, 0.0), "C": vec(0.1, 0.0, 0.99, 0.0)}
ENROLLMENT = Enrollment(model_revision="synthetic", dimension=512,
                        identities=(EnrolledIdentity(identity_id=A_ID, prototypes=(vec(1.0),)),))

Box = tuple[float, float, float, float]  # normalized x1, y1, x2, y2


@dataclass(frozen=True)
class Det:
    """One synthetic detector+tracker output: a track number, a normalized box and who is really under it."""

    track_id: int
    box: Box
    owner: str  # "A", "B" or "A+B" (one box covering both): ground truth by construction, never given to the code
    confidence: float = 0.9


@dataclass(frozen=True)
class Face:
    owner: str  # "A" or "B"
    box: Box
    score: float = 0.95


@dataclass(frozen=True)
class Scene:
    dets: tuple[Det, ...] = ()
    faces: tuple[Face, ...] = ()


# ---------------------------------------------------------------- picture stand-ins (never pixels)


class Working:
    """The picture the tracker is handed (640x480); in a plain run also the whole picture the face stage copies."""

    shape = (WORK_H, WORK_W, 3)

    def __init__(self, scene: Scene) -> None:
        self.scene = scene

    def copy(self) -> "Working":
        return Working(self.scene)


class Region:
    """Route B: the decoded picture, or a rectangle cut from it, possibly scaled to a detector input size."""

    def __init__(self, scene: Scene, ox: int = 0, oy: int = 0, nw: int = MAIN_W, nh: int = MAIN_H,
                 iw: int | None = None, ih: int | None = None, whole: bool = True) -> None:
        self.scene, self.ox, self.oy, self.nw, self.nh = scene, ox, oy, nw, nh
        self.iw, self.ih = (nw if iw is None else iw), (nh if ih is None else ih)
        self.shape = (self.ih, self.iw, 3)
        self.whole = whole

    def __getitem__(self, key: Any) -> "Region":
        rows, cols = key
        return Region(self.scene, self.ox + cols.start, self.oy + rows.start, cols.stop - cols.start,
                      rows.stop - rows.start, whole=False)

    def copy(self) -> "Region":
        if self.whole:
            raise AssertionError("route B never copies the decoded picture whole")
        return Region(self.scene, self.ox, self.oy, self.nw, self.nh, self.iw, self.ih, whole=False)

    def setflags(self, write: bool) -> None:
        pass

    @property
    def nbytes(self) -> int:
        return self.shape[0] * self.shape[1] * 3


def fake_resize(image: Region, width: int, height: int) -> Region:
    return Region(image.scene, image.ox, image.oy, image.nw, image.nh, width, height, whole=False)


# ---------------------------------------------------------------- the fake DeepFace/OpenCV namespace (seams 2 and 3)


@dataclasses.dataclass
class _Area:  # deepface.models.Detector.FacialAreaRegion's fields
    x: int
    y: int
    w: int
    h: int
    left_eye: tuple | None = None
    right_eye: tuple | None = None
    confidence: float | None = None
    nose: tuple | None = None
    mouth_right: tuple | None = None
    mouth_left: tuple | None = None


class _Cut:
    shape = (80, 64, 3)

    def __init__(self, face: Face) -> None:
        self.face = face

    def __truediv__(self, other: Any) -> "_Cut":
        return self


class FakeYuNet:
    """cv2.FaceDetectorYN's three calls; rows come from the synthetic scene carried by the window picture."""

    def setInputSize(self, size: Any) -> None:  # noqa: N802
        pass

    def setScoreThreshold(self, value: Any) -> None:  # noqa: N802
        pass

    def detect(self, image: Region) -> tuple[int, list[list[float]]]:
        rows = []
        sx, sy = image.iw / image.nw, image.ih / image.nh
        for face in image.scene.faces:
            x1, y1, x2, y2 = face.box[0] * MAIN_W, face.box[1] * MAIN_H, face.box[2] * MAIN_W, face.box[3] * MAIN_H
            iw = min(x2, image.ox + image.nw) - max(x1, image.ox)
            ih = min(y2, image.oy + image.nh) - max(y1, image.oy)
            if iw <= 0 or ih <= 0 or iw * ih < 0.5 * (x2 - x1) * (y2 - y1):
                continue  # the modelling assumption: under half of the face is in this window: no row
            x, y, w, h = (x1 - image.ox) * sx, (y1 - image.oy) * sy, (x2 - x1) * sx, (y2 - y1) * sy
            rows.append([x, y, w, h, x + 0.3 * w, y + 0.4 * h, x + 0.7 * w, y + 0.4 * h, 0, 0, 0, 0, 0, 0, face.score])
        return 1, rows


class FakeDeepFace:
    def __init__(self) -> None:
        self.detector = FakeYuNet()
        self.cache: dict = {"facial_recognition": {}, "face_detector": {}}
        self.ns = SimpleNamespace(
            tf=SimpleNamespace(config=SimpleNamespace(get_visible_devices=lambda kind: []), __version__="synthetic"),
            cv2=SimpleNamespace(__version__="synthetic", BORDER_CONSTANT=0, copyMakeBorder=self._border),
            numpy=SimpleNamespace(__version__="synthetic", zeros=lambda shape, dtype: "warmup", uint8="uint8"),
            tf_keras=SimpleNamespace(__version__="synthetic"), deepface=SimpleNamespace(__version__="0.0.99"),
            DeepFace=SimpleNamespace(build_model=self._build, represent=self.represent),
            detection=SimpleNamespace(extract_face=self.extract_face),
            modeling=SimpleNamespace(cached_models=self.cache), FacialAreaRegion=_Area)

    def _build(self, name: str) -> None:
        self.cache["facial_recognition"][name] = object()

    @staticmethod
    def _border(image: Any, top: int, bottom: int, left: int, right: int, kind: Any, value: Any) -> Any:
        return image  # the window picture itself; extract_face below takes the borders off again

    @staticmethod
    def extract_face(facial_area: Any, img: Region, align: Any, expand_percentage: Any, width_border: int,
                     height_border: int, detector_backend: Any) -> Any:
        x, y = facial_area.x - width_border, facial_area.y - height_border
        cx = img.ox + (x + facial_area.w / 2) * img.nw / img.iw
        cy = img.oy + (y + facial_area.h / 2) * img.nh / img.ih
        face = min(img.scene.faces, key=lambda f: ((f.box[0] + f.box[2]) / 2 * MAIN_W - cx) ** 2
                   + ((f.box[1] + f.box[3]) / 2 * MAIN_H - cy) ** 2)
        return SimpleNamespace(img=_Cut(face), facial_area=_Area(x=x, y=y, w=facial_area.w, h=facial_area.h))

    def represent(self, img_path: Any, model_name: str = "", enforce_detection: bool = True,
                  detector_backend: str = "", align: bool = True, expand_percentage: int = 0,
                  normalization: str = "base", **_: Any) -> Any:
        if detector_backend == "skip":  # route B: one embedding per cut face
            images = img_path if isinstance(img_path, list) else [img_path]
            out = [[{"embedding": list(EMBEDDING[cut.face.owner]), "facial_area": {}, "face_confidence": 0}]
                   for cut in images]
            return out[0] if len(images) == 1 else out
        fallback = [{"embedding": [0.0] * 511 + [1.0], "facial_area": {"x": 0, "y": 0, "w": WORK_W, "h": WORK_H},
                     "face_confidence": 0}]  # DeepFace's whole-picture stand-in when it finds no face
        if img_path == "warmup":
            self.cache["face_detector"]["yunet"] = SimpleNamespace(model=self.detector)
            return fallback
        faces = img_path.scene.faces  # a plain run: the whole 640x480 picture
        if not faces:
            return fallback
        return [{"embedding": list(EMBEDDING[f.owner]), "face_confidence": round(f.score, 2),
                 "facial_area": {"x": int(f.box[0] * WORK_W), "y": int(f.box[1] * WORK_H),
                                 "w": int((f.box[2] - f.box[0]) * WORK_W), "h": int((f.box[3] - f.box[1]) * WORK_H)}}
                for f in faces]


def loaded_backend(windows: bool) -> LegacyDeepFaceBackend:
    digests = {MODEL_WEIGHTS[0]: MODEL_WEIGHTS[1], DETECTOR_WEIGHTS[0]: DETECTOR_WEIGHTS[1]}
    backend = LegacyDeepFaceBackend(HERE / "no-weights-here", importer=lambda: FakeDeepFace().ns,
                                    sha256=lambda path: digests[path.name])  # no file is opened
    if windows:
        backend.select_window_detection()
    backend.load()
    return backend


# ---------------------------------------------------------------- the loop


class SteppingClock(FakeClock):
    """A fake clock that can behave like a real one: readings on the loop thread advance it by ``read_ns``, work inside
    a step advances it, and ``advance`` moves to the next frame's arrival counted from the last frame's."""

    def __init__(self, *, read_ns: int = 0, **kw: Any) -> None:
        super().__init__(**kw)
        self._read_ns = read_ns
        self._frame_start = self._mono_ns
        self._loop = threading.get_ident()

    def monotonic_ns(self) -> int:
        if self._read_ns and threading.get_ident() == self._loop:
            super().advance(ns=self._read_ns)
        return self._mono_ns

    def advance(self, seconds: float = 0.0, *, ns: int = 0) -> None:  # "the next frame arrives"
        target = self._frame_start + round(seconds * NS) + ns
        if target < self._mono_ns:
            raise RuntimeError("a step took longer than the frame interval")
        super().advance(ns=target - self._mono_ns)
        self._frame_start = target

    def work(self, ns: int) -> None:  # time passing inside a step
        super().advance(ns=ns)

    def peek(self) -> int:
        return self._mono_ns


class ScriptedTracker:
    """Seam 1: the detector+tracker backend's output for the picture it is given."""

    def __init__(self, work: Any = None) -> None:
        self._work = work  # called once per frame: the tracker's own time

    def track(self, image: Working) -> list[RawTrack]:
        if self._work is not None:
            self._work()
        return [RawTrack(d.track_id, d.box[0] * WORK_W, d.box[1] * WORK_H, d.box[2] * WORK_W, d.box[3] * WORK_H,
                         d.confidence) for d in image.scene.dets]

    def reset(self) -> None:
        pass


class FakeCapture:
    def __init__(self, clock: FakeClock) -> None:
        self.stamper = FrameStamper("synthetic-cam", clock)
        self.stamper.connect()

    @property
    def connected(self) -> Any:
        return self.stamper.current_stream

    def status(self) -> CaptureStatus:
        return CaptureStatus(CaptureState.STREAMING, self.connected, 0, 1, 0, 0, None, None)

    def start(self) -> None:
        pass

    def stop(self, timeout_s: float) -> bool:
        return True


@dataclass
class Step:
    t: float
    mono_ns: int  # this frame's ingest time
    truth: dict[int, str]  # this frame's detections: track number -> who is really under it
    rows: list[dict[str, Any]]  # the runtime's live rows after this step (what the status is built from), with "owner"
    labels: dict[int, str | None]  # chat's occupants view: track -> the enrolment label it would say
    end_ns: int = 0  # the clock after this step: from here these rows hold, until the next step's end
    status_rows: list[dict[str, Any]] = field(default_factory=list)  # what a page request would read after this step
    face: dict[str, Any] = field(default_factory=dict)  # the status's face component after this step: state, problem
    tracked: int = 0  # people in the runtime's published state after this step (core monitoring's own output)


@dataclass
class Run:
    name: str
    mode: str
    fps: int
    latency_s: float
    steps: list[Step] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)
    counters: dict[str, int] = field(default_factory=dict)
    worker: dict[str, int] = field(default_factory=dict)
    origin_ns: int = 0
    policy: dict[str, Any] = field(default_factory=dict)  # components.face.policy of the status


class World:
    """mode "retention": what the personal-beta launcher's face selection starts (start.sh): main_single (route B's head
    windows), --face-validation, --identity-retention (the continuity monitor and the retention ledger), --chat for the
    occupants view (no scene model here, so chat itself is unavailable). mode "plain": --face only: the substream's
    whole-picture face path, no continuity monitor, no ledger."""

    def __init__(self, name: str, mode: str, *, fps: int = 10, latency_s: float = 0.7, start_mono_ns: int = NS,
                 work: Path, clock_read_ns: int = 0, tracker_lag_ns: int = 0,
                 status_refresh_s: float = 0.0, latency_for: Any = None, gallery: Any = None, track_once: bool = False,
                 labels: dict[str, str] | None = None, config: dict[str, Any] | None = None,
                 capture: Any = None, gallery_retry_s: float | None = None, feature_controls: bool = False) -> None:
        """``gallery`` (beta.2 E1): (an IdentityStore, its Secret): the enrollment is read from that sealed gallery, as
        ``sentinel run --face`` reads it, and the runtime follows the gallery file where the tree can (GalleryFollower).
        ``labels``: identity.display_labels. ``config``: further configuration sections (zones). ``capture``: a D91
        capture experiment (identity.experiment) for the run."""
        assert mode in ("retention", "plain")
        self.run = Run(name, mode, fps, latency_s)
        self.retention = mode == "retention"
        self.dt_ns = NS // fps
        self.latency_ns = round(latency_s * NS)
        self.clock = SteppingClock(mono_ns=start_mono_ns, read_ns=clock_read_ns)
        self._tracker_lag_ns = tracker_lag_ns
        self.origin_ns = self.run.origin_ns = self.clock.monotonic_ns()
        self.config = parse_config({
            "config_version": 1, "camera": {"id": "synthetic-cam"},
            "identity": {"display_labels": {A_ID: A_LABEL} if labels is None else labels},
            **({"capture": {"stream_profile": "main_single"}} if self.retention else {}), **(config or {})})
        self.slot = LatestFrame()
        self.capture = FakeCapture(self.clock)
        base = Path(work)
        base.mkdir(parents=True, exist_ok=True)
        self.work = Path(tempfile.mkdtemp(prefix="db-", dir=base))  # removed again in close()
        self._latency_for = latency_for  # seconds of face-stage latency for a frame at this time (from the origin)
        self.db = Database.open(self.work / "sentinel.db")
        backend = loaded_backend(self.retention)
        self._gates: dict[int, threading.Event] = {}
        self._due: dict[int, int] = {}
        self._current: int | None = None
        self._lock = threading.Lock()
        identity = self.config.identity
        enrollment, enrolled, self.follower = ENROLLMENT, 1, None
        if gallery is not None:
            store, secret = gallery
            fingerprint = store.fingerprint() if hasattr(store, "fingerprint") else None  # before it is read
            document = store.load(secret)
            enrollment, enrolled = document.enrollment(), len(document.identities)
            if GalleryFollower is not None:
                self.follower = GalleryFollower(
                    store, secret, fingerprint, monotonic_ns=self.clock.monotonic_ns,
                    **({} if gallery_retry_s is None else {"retry_ns": round(gallery_retry_s * NS)}))
        followed = {} if self.follower is None else {"gallery": self.follower}
        if self.retention:
            settings = WindowSettings(head_fraction=identity.head_fraction)
            self.worker = FaceWorker(
                self._held(lambda frame, images: backend.window_faces(frame.key, images)), self.clock,
                interval_ns=identity.face_interval_ns, pending_max_age_ns=identity.face_pending_max_age_ns,
                prepare=lambda frame, persons, image: prepare_windows(frame, persons, image, resize=fake_resize,
                                                                       settings=settings))
            face = FaceRuntime(self.worker, enrolled, True, False, DETECTION_DEEPFACE, None, capture, None, False,
                               settings, lives=True, retention=dataclasses.replace(
                                   identity.retention_policy(), track_once=track_once), **followed)
        else:
            self.worker = FaceWorker(
                self._held(lambda frame, image: backend.faces(frame.key, frame.native_width, frame.native_height,
                                                               image)),
                self.clock, interval_ns=identity.face_interval_ns,
                pending_max_age_ns=identity.face_pending_max_age_ns)
            face = FaceRuntime(self.worker, enrolled, False, **followed)
        self.runtime = DemoRuntime(
            self.config, self.clock, capture=self.capture, slot=self.slot,
            incidents=IncidentService(self.db, self.clock, incidents=self.config.incidents,
                                      notifications=self.config.notifications),
            tracker=PersonTracker(ScriptedTracker(self._tracker_work)), face=face, enrollment=enrollment,
            status_refresh_s=status_refresh_s, chat=self.retention, feature_controls=feature_controls)
        self.runtime.start()
        self.owner: dict[int, str] = {}

    def _tracker_work(self) -> None:
        if self._tracker_lag_ns:
            self.clock.work(self._tracker_lag_ns)

    # the face stage's latency: the real worker thread computes, then waits for the fake clock
    def _gate(self, seq: int) -> threading.Event:
        with self._lock:
            return self._gates.setdefault(seq, threading.Event())

    def _held(self, analyze: Any) -> Any:
        def held(frame: Any, part: Any) -> Any:
            self._current = frame.frame_seq  # the job the worker thread is in now
            try:
                return analyze(frame, part)
            finally:
                if not self._gate(frame.frame_seq).wait(30):
                    raise RuntimeError("the harness never released this face job")
                self._current = None
        return held

    def _release_due(self) -> None:
        """Release every job whose latency has passed, then wait until the worker has finished whatever it may now
        finish: a released job it is in, or one it has just taken. A job still held (a longer latency) is left running,
        and the jobs behind it wait, as they do on a device."""
        now = self.clock.monotonic_ns()
        for seq in sorted(s for s, due in self._due.items() if due <= now):
            del self._due[seq]
            self._gate(seq).set()
        deadline = time.monotonic() + 10
        while True:
            # The fake clock must not run ahead of a queued job before the OS schedules its thread.
            with self.worker._condition:
                current, result = self._current, self.worker._result
                busy = self.worker._running or self.worker._pending is not None
            if current is not None:
                if not self._gate(current).is_set() or (result is not None and result.frame.frame_seq == current):
                    break  # held for longer, or finished and published
            elif not busy:
                break  # idle
            if time.monotonic() > deadline:
                raise RuntimeError("face worker did not settle")
            time.sleep(0.0005)

    def t(self, mono_ns: int) -> float:
        return round((mono_ns - self.origin_ns) / NS, 3)

    def frame(self, scene: Scene) -> None:
        self.clock.advance(ns=self.dt_ns)
        self._release_due()  # a result whose latency has passed is ready for this step, after the frame is handled
        if self.retention:
            ref = self.capture.stamper.stamp(native_width=MAIN_W, native_height=MAIN_H, pixel_format=PixelFormat.BGR,
                                             resize=SQUEEZE)
            self.slot.publish(CapturedFrame(ref, Working(scene), Region(scene)))
        else:
            ref = self.capture.stamper.stamp(native_width=WORK_W, native_height=WORK_H, pixel_format=PixelFormat.BGR)
            self.slot.publish(CapturedFrame(ref, Working(scene)))
        self.runtime.step(timeout_s=0)
        for det in scene.dets:
            self.owner[det.track_id] = det.owner
        records = self.runtime.drain_identity_records()
        for record in records:
            if record.get("identity") == "tick" and record.get("tick") == "offered":
                latency_ns = (self.latency_ns if self._latency_for is None
                              else round(self._latency_for(self.t(record["frame_mono_ns"])) * NS))
                self._due[record["frame_seq"]] = record["frame_mono_ns"] + latency_ns
        self.run.records += records
        end_ns = self.clock.peek()
        status = self.runtime.snapshot().get("live") or {}  # what a page request would read now
        status_rows = [{**row, "owner": self.owner.get(row["track_id"], "?")} for row in status.get("faces", [])]
        state = self.runtime._live  # the core's latest published state: what the next status is built from
        live_rows = [] if state is None else self.runtime._face_rows(state, self.retention, self.retention)["faces"]
        rows = [{**row, "owner": self.owner.get(row["track_id"], "?")} for row in live_rows]
        occupants = self.runtime.occupants() if self.retention else None
        labels = {p["track_id"]: p["label"] for p in (occupants or {}).get("people", [])}
        component = self.runtime.snapshot()["components"]["face"]
        self.run.steps.append(Step(self.t(ref.ingest_mono_ns), ref.ingest_mono_ns,
                                   {d.track_id: d.owner for d in scene.dets}, rows, labels, end_ns, status_rows,
                                   {"state": component.get("state"), "problem": component.get("problem")},
                                   0 if state is None else len(state.people)))

    def gallery_settled(self, timeout_s: float = 20.0) -> None:
        """Beta.2 E1: wait for a gallery load under way to end (its own thread; the loop never waits for it), so that
        the next frame's step finds its outcome. Without a follower, or with none under way, nothing happens."""
        if self.follower is not None and not self.follower.wait(timeout_s):
            raise RuntimeError("the gallery load did not end")

    def reconnect(self) -> None:
        """The camera's stream reconnects: a new stream epoch (media.frames.FrameStamper.connect)."""
        self.capture.stamper.connect()

    def close(self) -> Run:
        for seq in list(self._gates):
            self._gates[seq].set()
        face = self.runtime.snapshot()["components"]["face"]
        self.run.policy = dict(face.get("policy") or {})
        self.run.counters = dict(face.get("results", {}))
        self.run.worker = dict(face.get("worker", {}).get("counters", {}))
        self.runtime.shutdown()
        self.db.close()
        shutil.rmtree(self.work, ignore_errors=True)
        return self.run


def box_iou(a: Box, b: Box) -> float:
    """The source tree's own IoU (identity.continuity.iou) on two normalized boxes."""
    from sentinel.contracts import NormalizedBox
    return real_iou(NormalizedBox(x1=a[0], y1=a[1], x2=a[2], y2=a[3]), NormalizedBox(x1=b[0], y1=b[1], x2=b[2], y2=b[3]))
