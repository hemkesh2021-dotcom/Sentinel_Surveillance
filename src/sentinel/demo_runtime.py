"""``sentinel run``: the demo runtime loop (D-1; demo only, not a backlog package).

It wires the existing components through their own contracts:

    CaptureWorker --LatestFrame--> loop thread: PersonTracker -> EdgeCore (zone and hazard rules)
        -> IncidentService.record() -> outbox rows -> OutboxLoop thread -> notifiers (Telegram)
    EdgeCore's scene lane <-> ThreadedSceneAnalyzer -> llama-server on 127.0.0.1 (optional)

What the loop keeps:

- **One capture owner, bounded hand-off, explicit frame ownership.** Only the
  CaptureWorker reads the camera. The loop takes each frame from the one-slot
  LatestFrame, so a slow loop skips frames instead of queueing them. The loop
  owns the taken image: the tracker uses it synchronously, RecentImages keeps
  a reference to the last IMAGES_KEPT frames only while scene analysis runs,
  and the loop drops its own reference before the next frame.
- **Epochs and staleness.** The loop passes ``capture.connected`` to EdgeCore,
  which decides freshness and what is current. A frame from an epoch that has
  already ended skips inference. PersonTracker resets per epoch and processes
  each frame once, in order. Scene outcomes are delivered on the loop thread,
  and late ones only annotate their own incident (D15, D35).
- **Durable incidents (D31).** Every zone observation and hazard candidate
  becomes an IncidentSignal and is acknowledged only after ``record()``
  returns. A failed ``record()`` keeps the signal, in order, and retries it at
  most once a second. ``record()`` deduplicates by observation ID, so a retry
  after a commit whose return was lost changes nothing.
- **A durable queue before the record (beta.2 S9, storage.spool).** With a
  queue (``sentinel run`` always opens one beside its incident database), an
  observation is committed to it before its record is attempted and removed
  only once the database holds it, so what waits survives an abrupt stop and
  is recorded at the next start, in arrival order, into the same run's
  database. One arrival order covers everything that waits: at most
  MAX_PENDING_SIGNALS are held in memory, always the oldest (with the frame
  each needs for its snapshot and enrichment); the rest wait in the queue
  alone and are read back as the head drains, so nothing overtakes. While the
  queue cannot take an observation (its bounds, a failing or full volume), the
  observation waits in memory only, if a memory slot is free and nothing waits
  behind the memory's part of the order; otherwise it is dropped, counted and
  shown as lost, with its time. Without a queue (a caller that passes none)
  the bounded memory is all there is, as before: beyond MAX_PENDING_SIGNALS
  new signals are dropped, counted and shown as lost durability.
  Every write's outcome, an idle one-page write check and the database
  volume's headroom are kept in memory (storage.write_health, R6), so the
  status says that records cannot be written without reading the database,
  and keeps the measured interruption once writes work again.
- **Enrichment (D35).** Evidence that names an incident is passed to
  ``annotate()``. A newly created zone incident asks the scene lane to enrich
  its own source frame while scene analysis runs.
- **Delivery (D32)** stays the OutboxWorker's: leased, at least once, with
  retries and ambiguity recorded in SQLite. OutboxLoop only runs it in its own
  thread.
- **Visible state.** ``snapshot()`` returns numbers and fixed labels, including
  every degradation reason. It never includes URLs, credentials, images or
  exception text.
- **Bounded shutdown.** Each component that the runtime started gets a bounded
  stop, and the result says which ones did not stop in time.

Not V2-29: there is no memory-pressure admission or degradation controller.
GPU components are loaded once at startup, behind the D27 guard and a
provisional MemFree precheck (U18 stays open). A component that fails is shown
unavailable; nothing is restarted or re-admitted at runtime (V2-19, V2-29).
Face recognition (V2-25 demo form, ``--face``; off by default): the 1 Hz FaceWorker analyses a private copy of a
processed live frame that has people, and EdgeCore applies each result to that frame's own people
(``on_face_outcome``); each tick, each result (with every person's vote and its frame time) and each identity
transition is kept as an opaque record (``drain_identity_records``). In a ``--face-validation`` run the records are
schema 3: each result's person also carries numbers for diagnosing a failed validation (its box and detector
confidence, its face's size and score, the vote's similarity; runtime.FaceDiagnostics), and each result the
diagnostic full-scale face pass's counts (D86; runtime.full_scale_numbers), never an image, embedding or name. With
``--face-comparison`` as well (D87, schema 4) the worker embeds, within a predeclared budget, one full-scale candidate
of an analysed frame after that frame's production result (identity.comparison), and each eligible person's outcome
becomes a "comparison" record: its kind, disposition, the candidate's score and width, and the best similarity to the
enrollment (runtime.ComparisonRecord), never a vote.
With ``--face-full-scale-detection`` instead (D88, validation runs only; schema 6 from D90, schema 5 before it) the
face adapter's detection stage is the full-scale candidate (legacy_deepface): the same capture, the same loaded
detector and recognition models, one detection and one embedding per analysed frame, and each result also carries the
candidate's own numbers (runtime.detection_numbers) and, per person, the position of the prototype behind the vote's
similarity and the assigned face's geometry (D90, runtime.face_geometry_numbers). Neither D86's pass nor D87's
comparison runs with it; everything after the faces (association, votes, identity state, retention, records' privacy)
is unchanged. The camera-side enrollment experiment (D91, identity.experiment) runs with it on the substream (on route B,
main_single, only the shadow comparison and the raw capture, with the head-window faces): ``--face-capture-gallery``
keeps the one person's compared faces in memory and writes a separate working gallery at the stop (a "capture" record,
numbers only), ``--face-capture-raw`` (route B only) seals those faces for the multi-pose builder instead, and
``--face-shadow-gallery`` compares each compared face with such a gallery read only, its similarity and the production
decision (schema 6's or 8's "shadow"); the original gallery alone votes and is never written.
The gallery is sealed (sentinel.identity.vault) and opened at startup with a passphrase the
operator types; startup refuses on a sealing error, and a missing or empty gallery leaves face recognition
unavailable without loading the model. The run then follows the gallery file (beta.2 E1, identity.follow): after a
revocation, a purge or another enrollment it shows nobody as recognized until it has loaded the gallery now on disk,
and from then on decides against that gallery alone (``_follow_gallery``). The face adapter needs its own admission record, which starts
PENDING_VALIDATION: only ``--face-validation`` runs may use it. Nothing here shows names, photos or embeddings.

Live view (D69, ``--live-preview``; off by default): the loop puts each frame it takes into RecentFrames (a
reference, before inference; the last RECENT_FRAMES_KEPT only). Since D75 the page's player receives continuous
pictures: LivePreview's encoder thread, which runs only while someone watches and at a lower OS priority, encodes the
newest live frame, bounded, and encodes less while incident signals wait to be recorded or snapshots are queued
(``_monitoring_backlog``). Nothing else reads the camera, and the loop never waits on a viewer; shutdown stops the
encoder (``stopped["live_view"]``).

Incident snapshots (D70, ``--snapshots``; off by default): when a zone ENTERED observation or a hazard candidate is
queued, the loop looks up the frame it came from, by identity, among the images it still holds (RecentFrames, and the
scene lane's RecentImages), and keeps that image with the observation until it is recorded (at most
MAX_PINNED_SNAPSHOT_FRAMES distinct frames). When ``record()`` creates an incident, the job goes to the
SnapshotWriter's thread; a frame that was gone is recorded as missing, never replaced by another. The loop never
encodes or writes a file.

Memory policies (D58; opt-in, off by default, see ``assemble``): this process
can disable transparent huge pages for itself before the detector loads, and
release each loaded model's files from the page cache after it settles. Both
use ``sentinel.memory_policy``, the code the profiler's workload runs, and a
resource profile admits scene analysis only when it measured the same policy.

Not thread-safe apart from ``snapshot()`` and ``request_stop()``: one loop thread calls ``step()``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import sqlite3
import threading
import time
from collections import Counter, OrderedDict, deque
from datetime import datetime, timezone
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

from .adapters import (
    FACE_ADAPTER_ID,
    FACE_ADMISSIONS,
    RESOURCE_PROFILES,
    FaceAdmission,
    face_admission_problem,
    STARTUP_HASH_LIMIT_BYTES,
    AdapterState,
    FileFacts,
    ResourceProfile,
    resolve,
)
from .alerts.outbox import Notifier, OutboxWorker
from .features import APPLIED, FEATURES, REFUSED, UNCHANGED, Change, FeatureControls
from .alerts.telegram import NotifierUnavailable, TelegramNotifier
from .config import STREAM_MAIN_SINGLE, WORKING_SIZE, CaptureConfig, NotificationsConfig, SentinelConfig
from .contracts import FrameKey, FrameRef, StreamIdentity, TrackStatus
from .device_artifacts import CHAT as CHAT_FEATURE
from .device_artifacts import FACE as FACE_FEATURE
from .device_artifacts import DeviceArtifacts, engine_problem, feature_problem, llama_problem, pinned_problem
from .identity.gallery import GalleryDocument, check_consent_date
from .identity.association import AssociationGeometry
from .identity.comparison import ComparisonPolicy, FullScaleComparator
from .identity.experiment import Capture as ExperimentCapture
from .identity.experiment import ExperimentRefused, RawCapture, Shadow, open_shadow, same_directory
from .identity.follow import UNREADABLE, Changed, Failed, GalleryFollower
from .identity.landmarks import marker as landmark_marker
from .identity.legacy_deepface import (
    DETECTION_DEEPFACE,
    DETECTION_FULL_SCALE,
    DETECTION_WINDOWS,
    FaceBackendError,
    static_difference,
)
from . import face_rows
from .identity.window_stage import MIN_FACE_INSIDE_FOR_WINDOWS, WindowSettings
from .identity.window_stage import prepare as prepare_windows
from .identity.vault import Secret, VaultError
from .identity.worker import FaceWorker
from .incidents.entries import presence_view
from .incidents.health import signal_from_detector_health
from .incidents import recovery
from .incidents.service import AnnotationOutcome, IncidentService, RecordOutcome
from .incidents.snapshots import (
    SNAPSHOT_DIR,
    STOP_TIMEOUT_S as SNAPSHOT_STOP_TIMEOUT_S,
    SnapshotDirectoryError,
    SnapshotJob,
    SnapshotPolicy,
    SnapshotStore,
    SnapshotWriter,
)
from .inference.legacy_ultralytics import LEGACY_ENGINE_SHA256
from .incidents.signals import IncidentSignal, signal_from_hazard, signal_from_zone
from .jobs import AnalysisJob, WorkerOutcome
from .identity.state import IdentityState
from .live_preview import LivePreview
from .live_state import Capability, LiveState
from .media.capture import (
    CapturedFrame,
    CaptureState,
    CaptureStatus,
    LatestFrame,
    SourceError,
    VideoSource,
    WorkingCopy,
)
from .media.clock import NS_PER_SECOND, Clock
from .media.health import assess_frame
from .media.jpeg import Encoder, encode_jpeg
from .media.opencv_source import area_resize
from .media.recent import RecentFrames
from .memory_policy import (
    DEFAULT_POLICY,
    RELEASE_POST_LOAD,
    RELEASE_SETTLE_S,
    THP_WORKLOAD_DISABLED,
    MemoryPolicy,
    disable_thp_for_this_process,
    read_thp_enabled,
    release_component_files,
    release_file_cache,
)
from .rules.detector_health import DetectorHealth, DetectorHealthObservation, DetectorHealthPolicy, HealthPhase
from .rules.zones import ZonePhase
from .identity.continuity import ContinuityPolicy
from .identity.retention import ESTABLISHED, NONE as NO_ASSOCIATION, RetentionPolicy, reported_numbers
from .coverage import CoverageLog
from .framing import FootTrail
from .history import RecentHistory
from .page_reads import ASSOCIATION, IDENTITY, PageReadLatency, page_read_record
from .runtime import (
    IDENTITY_COMPARISON_SCHEMA,
    IDENTITY_FULL_SCALE_SCHEMA,
    IDENTITY_GEOMETRY_SCHEMA,
    IDENTITY_LANDMARK_SCHEMA,
    IDENTITY_RECORD_SCHEMA,
    IDENTITY_WINDOWS_SCHEMA,
    CoreOutput,
    EdgeCore,
    association_record,
    break_record,
    tick_record,
)
from .scene.analyzer import IMAGES_KEPT, RecentImages, ThreadedSceneAnalyzer
from .scene.chat import CHAT_ADMISSION, ChatAdmission, ChatService
from .scene.chat_admission import (
    ENROLLMENTS,
    HOLD_REASON,
    approval_of,
    OPTION_NAMES,
    ChatDecision,
    ChatQualification,
    FaceFacts,
    LiveFacts,
    LoadedFacts,
    PlatformFacts,
    RunFacts,
    code_identity,
    effect_problem,
    pairs,
    read_platform,
    validation_summary,
)
from .scene.chat_admission import confirm as confirm_chat
from .scene.chat_admission import decide as decide_chat
from .scene.roi import PinnedFrames
from .scene.chat_gate import SAMPLE_INTERVAL_S as CHAT_GATE_SAMPLE_S, ChatGate, read_pressure
from .scene.llama_server import PROFILED_FLAGS, PROMPT_CACHE_FLAGS
from .scene.models import FALLBACK_SCENE_MODEL_SET, ROLLBACK_SCENE_MODEL_SET, SceneModelSet, scene_model_set
from .storage import write_health
from .storage.database import Database, DatabaseError
from .storage.spool import (
    CONFLICT_WITH_STORE,
    SPOOL_NAME,
    ObservationSpool,
    PutOutcome,
    SpoolPolicy,
    SpoolRefused,
    SpoolUnusable,
    run_of,
)
from .storage.write_health import RecordingHealth
from .tracking.diagnostic import (
    DiagnosticBounds,
    TrackerDiagnostics,
    bounded_line,
    frame_record,
    settings_problem,
    summary_record,
)
from .tracking.tracker import FrameOutcome, PersonTracker, TrackerError, TrackingResult, frame_counted_settings
from .zone_overlay import Renderer, ZoneOverlay, ZoneView
from .zone_overlay import render as render_zone_overlay

SCENE_ADAPTER_ID = "llama-lfm2-vl-scene"
DATABASE_NAME = "sentinel.db"
# Beta.2 E1: why face recognition is unavailable after the gallery changed during a run (components.face.problem)
GALLERY_CHANGED = "gallery_changed_loading"  # the gallery on disk is being loaded; nothing is shown meanwhile
GALLERY_NOT_LOADED = "gallery_changed_not_loaded"  # ...and could not be read; followed by the reason's fixed label
GALLERY_CHANGED_EXPERIMENT = "gallery_changed_experiment_run"  # an enrollment experiment was set up against the old one
MAX_PENDING_SIGNALS = 256
PENDING_DURABILITY = (
    f"rule observations waiting to be recorded are held in memory only (at most {MAX_PENDING_SIGNALS}); "
    "they are lost if the process stops abruptly: not a crash-safe spool"
)
# Beta.2 S9: the same limitation with the durable queue (storage.spool); the status says which one holds.
QUEUE_DURABILITY = (
    "rule observations are committed to a queue file beside the incident database before they are recorded, and "
    "what waits there is recorded at the next start after an abrupt stop; while that file cannot take them (its "
    f"limits, a full or read-only volume), at most {MAX_PENDING_SIGNALS} wait in memory only and are lost if the "
    "process stops: no protection for an observation that is not yet committed, or on a volume that refuses writes"
)
RECORD_RETRY_NS = NS_PER_SECOND
# Beta.2 S9: with a queue, what waits can be thousands of rows. One step records at most this many, within this
# long, so that a long backlog never holds the loop (a frame every 66 ms at 15 frames per second); the stop's last
# flush gets DRAIN_STOP_NS, and what it does not reach stays in the queue for the next start. Starting values.
DRAIN_STEP_ROWS = 32
DRAIN_STEP_NS = 20_000_000
DRAIN_STOP_NS = 2 * NS_PER_SECOND
REFILL_ROWS = 64  # how many waiting rows are read back from the queue at once
RATE_WINDOW_NS = 10 * NS_PER_SECOND
FACE_STOP_TIMEOUT_S = 2.0  # a DeepFace call cannot be interrupted; p99 989 ms in the replay profile
# Shutdown steps with no part of their own; each appears in "stopped" (as false) only when it raised.
SHUTDOWN_STEPS = ("status", "face_capture", "tracking_summary", "flush")
MAX_IDENTITY_RECORDS = 10_000  # identity records (ticks, results, transitions) per run; more are counted, not kept
MAX_PINNED_SNAPSHOT_FRAMES = 4  # distinct frames whose images wait with unrecorded observations (D70)
MAX_FACE_ROWS = 8  # D95: people listed in full with their recognition state on the status page (beta.2 F2: the rest briefly)
BRIEF_FACE_KEYS = ("track_id", "stream_epoch", "track_status", "state", "basis")  # beta.2 F2: a track past the bound


class Capture(Protocol):
    """The camera reader; CaptureWorker satisfies it."""

    @property
    def connected(self) -> StreamIdentity | None: ...

    def status(self) -> CaptureStatus: ...

    def start(self) -> None: ...

    def stop(self, timeout_s: float) -> bool: ...


class ServerHandle(Protocol):
    """A started scene server; LlamaServerProcess satisfies it."""

    def status(self) -> Any: ...

    def stop(self, grace_s: float) -> bool: ...


@dataclass(frozen=True)
class _Shot:
    """An observation's snapshot source: its frame's identity, and that frame's record and image while held."""

    key: FrameKey
    frame: FrameRef | None
    image: Any | None
    missing: str | None


@dataclass
class _Waiting:
    """One observation waiting to be recorded, in arrival order (``seq``). ``durable``: committed to the queue file
    (storage.spool); otherwise it exists in this process's memory only. ``enrich`` and ``shot``: the frame it may
    ask the scene lane about and its snapshot source, known only to the process that observed it (never queued)."""

    seq: int
    signal: IncidentSignal
    enrich: FrameKey | None
    shot: _Shot | None
    durable: bool


class RuntimeState(str, Enum):
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"


@dataclass
class FaceRuntime:
    worker: FaceWorker
    identities: int  # enrolled identities in the opened gallery (a count; IDs stay out of the status)
    validation_run: bool
    comparison: bool = False  # D87: the worker has a full-scale comparator (validation runs only)
    detection: str = DETECTION_DEEPFACE  # D88: DETECTION_FULL_SCALE when the candidate is selected
    shadow: Any = None  # D91: a working gallery compared read only (identity.experiment.Shadow)
    capture: Any = None  # D91: the capture of a working gallery, written at shutdown (identity.experiment.Capture)
    continuity: ContinuityPolicy | None = None  # D97: the continuity rule (--face-continuity, validation runs only)
    landmarks: bool = False  # session 90: the landmark diagnostic (--face-landmark-diagnostic, validation runs only)
    windows: WindowSettings | None = None  # route B: the head-window stage (main_single, validation runs only)
    # route B's shadow comparison (the multi-pose comparison): each track life's start and end recorded, so a reading
    # can replay both galleries with the runtime's own life boundaries; it decides nothing
    lives: bool = False
    retention: RetentionPolicy | None = None  # part 28: the track-retention rule (--identity-retention, validation runs)
    # beta.2 E1: follows the sealed gallery while the run lasts (identity.follow.GalleryFollower); None: read once
    gallery: GalleryFollower | None = None

    @property
    def experiment(self) -> str | None:
        return "shadow" if self.shadow is not None else "capture" if self.capture is not None else None


@dataclass
class SceneRuntime:
    analyzer: ThreadedSceneAnalyzer
    images: RecentImages
    server: ServerHandle | None = None


class OutboxLoop:
    """Runs ``OutboxWorker.run_once()`` in its own thread until stopped."""

    def __init__(self, worker: OutboxWorker, *, interval_s: float = 1.0, batch: int = 10) -> None:
        self.worker = worker
        self._interval_s = interval_s
        self._batch = batch
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._passes = 0
        self._problem: str | None = None

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("the outbox loop can be started once")
        self._thread = threading.Thread(target=self._run, name="sentinel-outbox", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float) -> bool:
        """False if a send is still running after ``timeout_s``; its lease then expires and it is retried."""
        self._stop.set()
        if self._thread is None:
            return True
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        thread = self._thread
        if thread is None:
            state = "not_started"
        elif thread.is_alive():
            state = "running"
        else:
            state = "stopped"
        with self._lock:
            return {"state": state, "passes": self._passes, "problem": self._problem,
                    "counters": dict(sorted(self.worker.counters.items()))}

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.worker.run_once(self._batch)
                problem = None
            except Exception as exc:  # noqa: BLE001 - a database error must not end delivery for good
                problem = f"outbox_error:{type(exc).__name__}"
            with self._lock:
                self._passes += 1
                self._problem = problem
            self._stop.wait(self._interval_s)


class DemoRuntime:
    def __init__(
        self,
        config: SentinelConfig,
        clock: Clock,
        *,
        capture: Capture,
        slot: LatestFrame,
        incidents: IncidentService,
        outbox: OutboxLoop | None = None,
        tracker: PersonTracker | None = None,
        detector_problem: str | None = None,
        scene: SceneRuntime | None = None,
        scene_problem: str | None = None,
        face: FaceRuntime | None = None,
        face_problem: str | None = None,
        enrollment: Any = None,
        notifier_problems: Mapping[str, str] | None = None,
        tick_s: float = 0.25,
        status_refresh_s: float = 0.5,
        live_preview: bool = False,
        encode: Encoder = encode_jpeg,
        snapshots: SnapshotWriter | None = None,
        chat: bool = False,
        chat_run: Callable[..., Any] | None = None,
        chat_admission: ChatAdmission = CHAT_ADMISSION,
        chat_validation: bool = False,
        chat_decision: Mapping[str, Any] | None = None,
        chat_approval: ChatDecision | None = None,
        pressure: Callable[[], int | None] = read_pressure,
        feature_controls: bool = False,
        tracking_diagnostic: DiagnosticBounds | None = None,
        zone_overlay: bool = False,
        zone_render: Renderer = render_zone_overlay,
        recording: RecordingHealth | None = None,
        queue: ObservationSpool | None = None,
        queue_problem: str | None = None,
        queue_recovery: Mapping[str, Any] | None = None,
        drain_timer: Callable[[], int] = time.perf_counter_ns,
    ) -> None:
        if tracker is None and detector_problem is None:
            detector_problem = "detector_not_configured"
        # The tracking diagnostic (session 79): one bounded record per processed frame, in its own budget
        self._tracking = tracking_diagnostic
        self._tracking_bytes = 0
        self._tracking_max_line = 0
        self._tracking_problems: Counter[str] = Counter()
        self._config = config
        self._decoded_size: tuple[int, int] | None = None  # route B: the last decoded picture's size
        self._picture_size: tuple[int, int] | None = None  # beta.2 fix19: the last decoded picture's, on either stream
        self._clock = clock
        self._capture = capture
        self._slot = slot
        self._incidents = incidents
        self._outbox = outbox
        self._tracker = tracker
        self._detector_problem = detector_problem  # set at startup; never cleared
        self._scene = scene
        self._scene_problem = None if scene is not None else scene_problem
        self._face = face
        self._face_problem = None if face is not None else face_problem
        self._notifier_problems = dict(notifier_problems or {})
        self._tick_s = tick_s
        self._status_refresh_ns = round(status_refresh_s * NS_PER_SECOND)
        # The zone diagnostic (--zone-overlay; off by default; zone_overlay): the zone rules' decisions per frame, drawn
        # into the live view's picture of the same frame. Without it nothing of it exists and nothing here changes.
        if zone_overlay and not live_preview:
            raise ValueError("the zone diagnostic draws into the live view: it needs the live view")
        self._overlay = ZoneOverlay(config.zones, draw=zone_render) if zone_overlay else None
        # Beta.2 S3: the zones as saved, and each processed frame's published people with the point each zone's rule
        # tests, for the dashboard's own drawing (zone_overlay.ZoneView: numbers in memory, bounded; no decision, no
        # picture and no record changes)
        self._zone_view = ZoneView(config.zones, trail=FootTrail(clock))  # with the trail of measured foot points
        self._core = EdgeCore(
            config,
            clock,
            scene.analyzer if scene is not None else None,
            detector=Capability.AVAILABLE if tracker is not None else Capability.UNAVAILABLE,
            face_recognition=(Capability.AVAILABLE if face is not None
                              else Capability.UNAVAILABLE if face_problem is not None else Capability.DISABLED),
            enrollment=enrollment if face is not None else None,
            scene_problem=self._scene_problem,
            shadow=face.shadow if face is not None else None,
            capture=face.capture if face is not None else None,
            continuity=face.continuity if face is not None else None,
            record_lives=face.lives if face is not None else False,
            retention=face.retention if face is not None else None,
            zone_trace=self._overlay is not None,
        )
        self._identity_records: deque[dict[str, Any]] = deque()
        # A face validation run's records carry the diagnostic numbers (schema 3, D84 and D86), with the full-scale
        # comparison its records too (schema 4, D87), and with the full-scale detection candidate its own numbers
        # instead of D86's and, from D90, each face's geometry and prototype position (schema 6; D88's schema 5 is
        # read, never written); with the landmark diagnostic, schema 7 (session 90); other runs, schema 1.
        self._identity_schema = (
            IDENTITY_RECORD_SCHEMA if face is None or not face.validation_run
            else IDENTITY_WINDOWS_SCHEMA if face.windows is not None  # route B (main_single)
            else IDENTITY_GEOMETRY_SCHEMA if face.detection == DETECTION_FULL_SCALE
            else IDENTITY_COMPARISON_SCHEMA if face.comparison
            else IDENTITY_LANDMARK_SCHEMA if face.landmarks else IDENTITY_FULL_SCALE_SCHEMA)
        self._snapshots = snapshots
        # D74: chat reads frames only when it can be used (admitted, with the scene model); otherwise it keeps none.
        chat_allowed = chat_admission.admitted or (chat_validation and chat_admission.validation_allowed)
        chat_usable = chat and chat_allowed and scene is not None and chat_run is not None
        self._recent = (RecentFrames() if live_preview or snapshots is not None or chat_usable
                        else None)  # only when something reads it
        self._pinned: Counter[FrameKey] = Counter()  # D70: frames whose images wait with unrecorded observations
        overlay = self._overlay  # with the zone diagnostic, the live view takes frames only once their rules decided
        self._preview = (LivePreview(self._recent if overlay is None else overlay.frames, clock, config.freshness,
                                     lambda: capture.connected, encode=encode, pressure=self._monitoring_backlog,
                                     annotate=None if overlay is None else overlay.annotator)
                         if live_preview and self._recent is not None else None)
        self._chat: ChatService | None = None
        # Beta.2 fix16: what decided chat in this run (scene.chat_admission.ChatDecision.summary: fixed labels), when
        # assemble made the decision; reported with chat's status. None: as before (a runtime built with an
        # admission of its own, as tests do). Beta.2 fix19: a run with face recognition states it too, and a
        # validation run states which setup it is and whether an approval of that setup is recorded.
        self._chat_decision = None if chat_decision is None else dict(chat_decision)
        # Beta.2 fix19: the decision that admitted chat (None: nothing admitted it), for what is in effect now:
        # the approved setup is every part of it running on the measured picture (scene.chat_admission.LiveFacts)
        self._chat_approval = chat_approval if chat_approval is not None and chat_approval.supported else None
        # why the approved setup is not in effect now; None while it is. From the start: no picture has been read.
        # The live check, and with it chat's waiting, begins when the runtime starts (start()): until then chat's
        # availability is the decision's own, which is what the starting line states and the guard reads.
        self._chat_effect: str | None = "no_picture" if self._chat_approval is not None else None
        self._chat_effect_live = False
        self._chat_effect_seen = False  # the approved setup was in effect at some time of this run
        self._detector_answered = False  # the detector answered for the latest frame it was given, of this picture
        self._enrollment_changed = False  # kept once seen: an enrollment that changed does not change back in a run
        self._pins: PinnedFrames | None = None
        self._chat_gate: ChatGate | None = None  # D77: chat's pressure response, sampled on this loop at most once a second
        self._pressure = pressure
        self._next_gate_ns = 0
        if chat:  # D74: advisory, and unavailable (saying why) unless admitted (or validated, D77) and the scene model runs
            watching = clock.mono()
            recent = self._recent
            self._chat_gate = ChatGate() if chat_usable else None
            # part 28: the newest frame's pictures in one slot, and the frames viewers pin for a zoom or a scan
            # (scene.roi); only where chat can ask the model, and never while chat is turned off
            self._pins = PinnedFrames() if chat_usable else None
            self._chat = ChatService(
                enabled=True, admission=chat_admission, scene=scene.analyzer if scene is not None else None,
                latest=recent.latest if chat_usable and recent is not None else lambda: None, clock=clock,
                run=chat_run if chat_usable else None,
                assess=lambda frame: assess_frame(frame, capture.connected, clock.mono(), watching, config.freshness),
                stale_after_s=config.freshness.stale_after_s, gate=self._chat_gate, validation_run=chat_validation,
                pins=self._pins, encode=encode if chat_usable else None)
        # Part 28: what chat's recorded-fact answers read (chat_evidence): the runtime's own bounded history and its
        # current view of tracked people. Only with --chat; nothing else reads or changes them.
        self._history = RecentHistory(clock) if chat else None
        self._occupants: dict[str, Any] | None = None
        # D99: what the operator turned off at runtime (Features); everything this run started starts on
        self._face_on = True
        # Beta.2 E1: why identity output is suspended (the gallery on disk is not the one in effect, or cannot be used);
        # None: the gallery in effect is the one on disk
        self._gallery_problem: str | None = None
        self._snapshots_on = True
        self._controls = FeatureControls(clock, {
            "face": face is not None, "scene": scene is not None,
            "chat": self._chat is not None and self._chat.usable,
            "live_view": self._preview is not None, "snapshots": snapshots is not None,
        }) if feature_controls else None
        self._frames: OrderedDict[FrameKey, FrameRef] = OrderedDict()
        # The observations waiting to be recorded that are held in memory: always the oldest of the arrival order,
        # at most MAX_PENDING_SIGNALS. Beta.2 S9: with a queue, the rest wait in the queue file alone (_beyond()).
        self._pending: deque[_Waiting] = deque()
        self._queue = queue  # storage.spool; None: bounded memory only, as before
        self._queue_problem = queue_problem if queue is None else None  # why this run has no queue (a fixed label)
        self._queue_recovery = None if queue_recovery is None else dict(queue_recovery)  # earlier runs, at this start
        self._queue_replay = 0 if queue is None else queue.found_at_open  # rows an earlier process of this run left
        self._arrival = 0 if queue is None else queue.last_seq  # the latest arrival number given out
        self._queue_replay_through = self._arrival  # arrivals up to it were left by an earlier process of this run
        self._window_last = 0  # the largest arrival number that entered memory: the queue is read back above it
        self._durable_held = 0  # of the entries in memory, those committed to the queue
        self._drain_timer = drain_timer
        # one step's allowance [rows left, deadline]; the deadline is set when the step first records, never while
        # it waits for a frame; None outside a step
        self._drain_budget: list[Any] | None = None
        self._retry_at_ns = 0
        self._record_problem: str | None = None
        self._annotate_problem: str | None = None
        # R6: whether incident records can be written, from this loop's own write outcomes (and, from ``sentinel run``,
        # an idle probe and the volume's headroom: write_health.monitor); held here, so it is said without the database
        self._recording = recording if recording is not None else RecordingHealth(clock)
        self._last_frame_problem: str | None = None  # the latest tracker failure, until a frame succeeds
        # Beta.2 S11: periods in which the detector could not report on live frames, one health incident each
        self._health = DetectorHealth(DetectorHealthPolicy.from_config(config.freshness, config.incidents))
        # beta.2 doorway batch: fresh video and its interruptions, in memory, measured between processed frames with
        # the threshold after which the tracks expire and the zone rules call a gap a stall
        self._coverage = CoverageLog(clock, config.freshness.track_expiry_ns)
        self._live: LiveState | None = None
        self.counters: Counter[str] = Counter()
        self._samples: deque[tuple[int, int, int, int]] = deque()
        self._next_status_ns = 0
        self._state = RuntimeState.STARTING
        self._stop_asked = False  # set before any lock is taken (request_stop)
        self._stop = threading.Event()
        self._status_lock = threading.Lock()
        self._snapshot: dict[str, Any] = {}
        # part 28 (measurement only, --identity-retention runs): when a page first read an identity change
        self._page_reads = PageReadLatency() if face is not None and face.retention is not None else None
        self._shutdown: dict[str, Any] | None = None
        self._refresh_status(force=True)

    @property
    def core(self) -> EdgeCore:
        return self._core

    @property
    def preview(self) -> LivePreview | None:
        """The status page's live view (D69); None when it is off."""
        return self._preview

    def _monitoring_backlog(self) -> bool:
        """Whether monitoring work waits (D75: the live view then encodes less): incident signals not yet recorded, or
        snapshots queued. Read from the encoder's thread; both reads are single, thread-safe operations."""
        if self._pending or self._beyond():
            return True
        return self._snapshots is not None and self._snapshots.status().get("queued", 0) > 0

    @property
    def chat(self) -> ChatService | None:
        """The status page's chat (D74); None when it is off."""
        return self._chat

    @property
    def controls(self) -> FeatureControls | None:
        """The status page's feature controls (D99); None without --feature-controls."""
        return self._controls

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        """Start the threads this runtime owns: capture, scene worker, outbox, snapshot writer."""
        if self._snapshots is not None:
            self._snapshots.start()
        if self._scene is not None:
            self._scene.analyzer.start()
        if self._face is not None:
            self._face.worker.start()
        if self._outbox is not None:
            self._outbox.start()
        self._capture.start()
        self._state = RuntimeState.RUNNING
        self._chat_effect_live = True  # beta.2 fix19: from here the approved setup is checked against what runs
        self._refresh_status(force=True)

    @property
    def stop_requested(self) -> bool:
        return self._stop_asked or self._stop.is_set()

    def request_stop(self) -> None:
        """Safe from a signal handler, also from one that runs inside another call of it, and from another thread.

        Python runs a signal's handler between two bytecodes of the main thread, and that can be inside the handler of
        an earlier signal: one Ctrl-C can reach the runtime twice at once (directly in the launcher's process group,
        and again forwarded by its supervisor). threading.Event.set() holds the event's own lock, which is not
        reentrant, so a second set() inside the first waited for it forever and the runtime never stopped. A plain
        flag is set first, before any lock is taken, and a call that finds it set returns at once: a nested call
        either returns at once or runs to its end before the outer one takes a lock."""
        if self._stop_asked:
            return
        self._stop_asked = True
        self._stop.set()
        self._slot.close()

    def run(self) -> None:
        """Run the loop on this thread until request_stop()."""
        while not self._stop.is_set():
            self.step()

    def shutdown(self) -> dict[str, Any]:
        """Stop what this runtime started, each within its own bound; returns what stopped.

        Every step runs even when an earlier one raised. A step that raises counts as not stopped: under its part's
        name, or, for a step with no part of its own, under one of SHUTDOWN_STEPS (only then present). So
        ``all_stopped`` is false, and the rest of the stop (the final flush and the outbox among it) still happens."""
        failed: list[str] = []

        def attempt(part: str, action: Callable[[], Any], default: Any = None) -> Any:
            try:
                return action()
            except Exception:  # noqa: BLE001 - one part that fails must not skip the rest of the stop
                failed.append(part)
                return default

        if self._chat is not None:  # part 28: no picture stays held once the runtime stops; the stores close for
            self._chat.release_pictures()  # good, so a question still in flight below cannot fill them again

        def record() -> dict[str, Any]:
            stopped.update(dict.fromkeys(failed, False))  # a part that raised, whatever a later call of it returned
            # beta.2 S9: what waits in the queue file is not lost (the next start records it): said apart, below
            pending, dropped = len(self._pending) - self._durable_held, self.counters["signals_dropped"]
            summary = {"stopped": stopped, "all_stopped": all(stopped.values()), "signals_not_recorded": pending + dropped}
            if self._queue is not None or self._queue_problem is not None:  # only a run with a queue says it
                summary["signals_queued_at_stop"] = self._durable_held + self._beyond()
                summary["signals_kept_not_replayed"] = 0 if self._queue is None else self._queue.held
            if pending or dropped:  # beta.2 S9: said apart, only when something was not recorded
                recording = self._recording.view()["recording"]
                gaps = [*recording["loss_gaps"]]
                if recording["failing"] and recording["failing"]["lost"]:  # still failing at the stop: not ended
                    gaps.append(write_health.loss_gap(recording["failing"]))
                summary.update({
                    "signals_pending_at_stop": pending,  # waited in memory to the end: not written, and now gone
                    "signals_dropped": dropped,  # found the queue full: never held
                    "signal_loss_gaps": gaps, "signal_loss_gaps_omitted": recording["loss_gaps_omitted"]})
            return summary

        self._state = RuntimeState.STOPPING
        attempt("status", lambda: self._refresh_status(force=True))
        # beta.2 fix19: read for the last time just now, with every part still running. What this runtime stops
        # below (the scene server, the face worker) is no part of the approved setup that "was not in effect at
        # the run's end": the run's last line says what the run was while it ran.
        self._chat_effect_live = False
        capture = self._config.capture
        stopped: dict[str, bool] = {"capture": attempt(
            "capture", lambda: self._capture.stop(capture.open_timeout_s + capture.read_timeout_s + 1.0), False)}
        face = self._face
        if face is not None:
            if face.gallery is not None:  # E1: no further load starts; one under way ends by itself, unread
                attempt("face_worker", face.gallery.close)
            stopped["face_worker"] = attempt("face_worker", lambda: face.worker.stop(FACE_STOP_TIMEOUT_S), False)
            experiment = face.capture
            if experiment is not None:  # D91: after the worker stops (a result in flight is not applied, as in every
                # run); the working gallery is written or refused once, and its record is numbers only
                attempt("face_capture",
                        lambda: self._keep_record({**experiment.finish(), "schema": self._identity_schema}))
        if self._tracking is not None:  # the diagnostic's summary: what was kept, dropped and shortened
            attempt("tracking_summary", lambda: self._identity_records.append(summary_record(
                self.counters["tracking_records_kept"], self.counters["tracking_records_dropped"],
                self._tracking_bytes, self.counters["tracking_records_truncated"], self._tracking_max_line,
                self.counters["frames_processed"], dict(self._tracking_problems), self._tracking)))
        scene = self._scene
        if scene is not None:
            # Drop a waiting job; a running request ends when the server goes.
            attempt("scene_worker", lambda: scene.analyzer.stop(0.0))
            server = scene.server
            if server is not None:
                stopped["scene_server"] = attempt("scene_server", lambda: server.stop(10.0), False)
            stopped["scene_worker"] = attempt(
                "scene_worker", lambda: scene.analyzer.stop(self._config.scene_server.request_timeout_s + 1.0), False)
        preview = self._preview
        if preview is not None:  # D75: its encoder thread, if a viewer started it; waiting requests are answered
            stopped["live_view"] = attempt("live_view", lambda: preview.close(1.0), False)
        # beta.2 S11: an open detector-health period records what was measured up to the stop, then the last flush
        attempt("flush", lambda: self._note_health(self._health.stopped()))
        attempt("flush", lambda: self._flush(force=True))  # last chance for observations that are still waiting
        snapshots = self._snapshots
        if snapshots is not None:  # saves what is queued, including incidents the flush just created
            stopped["snapshots"] = attempt("snapshots", lambda: snapshots.stop(SNAPSHOT_STOP_TIMEOUT_S), False)
        outbox = self._outbox
        if outbox is not None:
            stopped["outbox"] = attempt(
                "outbox", lambda: outbox.stop(self._config.notifications.request_timeout_s + 2.0), False)
        self._shutdown = record()
        self._state = RuntimeState.STOPPED
        attempt("status", lambda: self._refresh_status(force=True))
        self._shutdown = record()  # again, in case that last refresh failed
        return dict(self._shutdown)

    # ------------------------------------------------------------ one step

    def step(self, timeout_s: float | None = None) -> None:
        if self._queue is not None:  # beta.2 S9: one allowance for all of this step's recording (_flush)
            self._drain_budget = [DRAIN_STEP_ROWS, None]  # its 20 ms run from the step's first record, not from here
        try:
            self._step(timeout_s)
        finally:
            self._drain_budget = None

    def _step(self, timeout_s: float | None) -> None:
        self._apply_features()
        self._follow_gallery()
        captured = self._slot.take(self._tick_s if timeout_s is None else timeout_s)
        connected = self._capture.connected
        evaluated = None  # the zone diagnostic: the frame its rules just decided on, offered once that is recorded
        if captured is None:
            output = self._core.tick(connected)
        else:
            output = self._on_frame(captured, connected)
            if self._overlay is not None and output.zone_frame is not None:
                evaluated = (output.zone_frame, captured.image)
            del captured  # the loop's reference to the image ends here (the diagnostic's, after _handle)
        self._handle(output)
        if evaluated is not None:  # its decisions were recorded in _handle: now its picture may be made
            self._overlay.frames.put(*evaluated)  # type: ignore[union-attr]
            del evaluated
        if self._scene is not None:
            for job_id, outcome in self._scene.analyzer.drain():
                self._handle(self._core.on_scene_outcome(job_id, outcome, self._capture.connected))
        if self._face is not None:
            result = self._face.worker.drain()
            if result is not None:
                self._handle(self._core.on_face_outcome(result.frame, result.persons, result.faces,
                                                        self._capture.connected, processing_ms=result.processing_ms,
                                                        error=result.error, full_scale=result.full_scale,
                                                        detection=result.detection, geometry=result.geometry,
                                                        landmarks=self._identity_schema == IDENTITY_LANDMARK_SCHEMA,
                                                        windows=result.windows))
            for comparison in self._face.worker.drain_comparisons():  # D87: after their frames' production results
                self._keep_record(self._core.on_face_comparison(comparison).record(self._identity_schema))
        if self._pending or self._beyond():
            self._handle(None)
        if self._queue is not None:
            self._queue.check()  # beta.2 S9: a small write check of the queue's file while one is owed or in doubt
        self._recording.probe_if_due(waiting=self._waiting())  # R6: only while nothing waits to be recorded
        self._observe_chat_gate()
        if self._chat is not None:  # part 28: held pictures and pinned frames end on time, whoever is or is not asking
            self._chat.expire_pictures()
        self._refresh_status()
        if self._page_reads is not None:  # part 28: what page requests read since the last step
            for item in self._page_reads.drain():
                self._keep_record(page_read_record(item, self._identity_schema))

    # ------------------------------------------------------------ beta.2 E1: the gallery changed during the run

    def _follow_gallery(self) -> None:
        """Before anything else in a step: is the gallery on disk still the one in effect (one ``lstat``)?

        **Changed** (a revocation, a purge, another enrollment): identity output stops in this step, before this
        step's frame or any face result is applied. Every vote and every current and retained label is dropped, the
        waiting face job is discarded, no further one is offered, a result still on its way is ignored, and what an
        enrollment experiment collected is discarded. The follower loads the gallery now on disk on its own thread.
        **Loaded:** recognition continues against that gallery alone, every track unresolved, and a result for a frame
        from before this moment is rejected whenever it arrives; when the gallery holds nobody or does not fit the
        loaded face pipeline, recognition stays unavailable and says which. **Failed** (it could not be read):
        recognition stays unavailable, with the reason, until a load succeeds. In a run with an enrollment experiment
        (validation runs) recognition stays unavailable for the rest of the run: the experiment was set up against the
        gallery that changed.

        Each event is published at once (a state without the earlier identities) and the status is rebuilt, so no
        page request reads a name the gallery no longer backs. Capture, detection, tracking, zones and incidents never
        wait for the load."""
        face = self._face
        if face is None or face.gallery is None:
            return
        event = face.gallery.poll()
        if event is None:
            return
        if isinstance(event, Changed):
            self._gallery_problem = GALLERY_CHANGED
            face.worker.discard_pending()
            if face.capture is not None:
                face.capture.abandon()
        elif isinstance(event, Failed):
            self._gallery_problem = f"{GALLERY_NOT_LOADED}:{event.label}"
        else:
            self._core.set_enrollment(event.enrollment)
            face.identities = event.identities
            self._gallery_problem = GALLERY_CHANGED_EXPERIMENT if face.experiment is not None else event.problem
        self._core.set_face_recognition(self._face_capability())
        self._handle(self._core.tick(self._capture.connected))
        self._refresh_status(force=True)

    def _face_capability(self) -> Capability:
        """What face recognition is now: off (the operator's, D99), unavailable (E1: no usable gallery in effect) or
        available."""
        if not self._face_on:
            return Capability.DISABLED
        return Capability.AVAILABLE if self._gallery_problem is None else Capability.UNAVAILABLE

    # ------------------------------------------------------------ D99: features turned on and off at runtime

    def _apply_features(self) -> None:
        """Apply the operator's waiting changes, in order, on this loop thread (the only place features change)."""
        if self._controls is None:
            return
        for change in self._controls.take():
            if self._state is not RuntimeState.RUNNING:
                self._controls.done(change, REFUSED)
                continue
            self._controls.done(change, APPLIED if self._set_feature(change) else UNCHANGED)
            self._refresh_status(force=True)

    def _set_feature(self, change: Change) -> bool:
        """Pause or resume one feature this run started; False if it already was so. Nothing loads or unloads."""
        name, on = change.feature, change.on
        if name == "face" and self._face is not None and on != self._face_on:
            self._face_on = on
            self._core.set_face_recognition(self._face_capability())  # E1: on is unavailable without a usable gallery
            if not on:
                self._face.worker.discard_pending()
            return True
        if name == "scene" and self._scene is not None and on != self._core.scene_on:
            self._core.set_scene_analysis(on)
            self._scene.analyzer.set_periodic_paused(not on)  # paused, no periodic job ends a question
            return True
        if name == "chat" and self._chat is not None and on == self._chat.operator_off:
            self._chat.set_operator_off(not on)
            return True
        if name == "live_view" and self._preview is not None and on == self._preview.paused:
            self._preview.set_paused(not on)
            return True
        if name == "snapshots" and self._snapshots is not None and on != self._snapshots_on:
            self._snapshots_on = on
            return True
        return False

    def drain_control_records(self) -> list[dict[str, Any]]:
        """D99: one line per change the loop applied (or found unchanged, or refused), in order."""
        return [] if self._controls is None else self._controls.drain_records()

    def _features_view(self) -> dict[str, Any]:
        """D99: each feature's requested and actual state, the actual one read from the component itself."""
        assert self._controls is not None
        return {"accepting": self._state is RuntimeState.RUNNING,
                "items": {name: self._feature_item(name) for name in FEATURES}, **self._controls.view()}

    def _feature_item(self, name: str) -> dict[str, Any]:
        controls = self._controls
        assert controls is not None
        item: dict[str, Any] = {"requested": "on" if controls.requested(name) else "off",
                                "switchable": controls.switchable(name), "problem": None, "validation": None}

        def state(actual: str, why: str, problem: str | None = None) -> dict[str, Any]:
            return {**item, "actual": actual, "why": why, "problem": problem}

        if name == "face" and self._face is not None:
            item["validation"] = "pending_validation"  # the face admission is PENDING_VALIDATION (D61, D92)
        if name == "chat" and self._chat is not None:
            # beta.2 fix16: an admitted chat rests on a qualification record of this build; said, never implied.
            # Beta.2 fix19: by the decision itself (never a label handed in), and only while the setup it approved
            # is in effect; with a part of it off or changed the item says that instead
            approved = (("qualified" if self._chat_effect is None else "not_in_effect")
                        if self._chat_approval is not None else None)
            item["validation"] = "validation_run" if self._chat.summary().get("validation_run") else (
                approved if self._chat.usable else "not_admitted")
        started = {"face": self._face, "scene": self._scene, "chat": self._chat, "live_view": self._preview,
                   "snapshots": self._snapshots}[name]
        if started is None:
            problem = {"face": self._face_problem, "scene": self._scene_problem}.get(name)
            return state("unavailable", "failed_at_start", problem) if problem else state("off", "not_started")
        if name == "chat" and not self._chat.usable:  # type: ignore[union-attr]
            return state("unavailable", "not_admitted", self._chat.availability()["reason"])  # type: ignore[union-attr]
        if controls.waiting(name):
            return state("starting" if controls.requested(name) else "stopping", "pending")
        if name == "face":
            if self._face_on:
                alive = self._face.worker.status()["state"] == "running"  # type: ignore[union-attr]
                return state("running", "running") if alive else state("error", "worker_stopped")
            return state("stopping", "finishing") if self._face.worker.busy else state("off", "turned_off")  # type: ignore[union-attr]
        if name == "scene":
            lane = self._core.lane
            if self._core.scene_on:
                problem = self._scene_status().get("problem")
                if problem == "worker_stopped":  # beta.2 fix16
                    return state("error", "scene_worker_stopped", problem)
                return state("error", "server_not_ready", problem) if problem else state("running", "running")
            return state("stopping", "finishing") if lane is not None and lane.in_flight else state("off", "turned_off")
        if name == "chat":
            if self._chat.operator_off:  # type: ignore[union-attr]
                return state("off", "turned_off")
            if self._chat.worker_lost:  # type: ignore[union-attr]  # beta.2 fix16: not "not admitted", and not "busy"
                return state("error", "scene_worker_stopped", self._chat.availability()["reason"])  # type: ignore[union-attr]
            available = self._chat.availability()  # type: ignore[union-attr]
            if available["state"] == "paused":
                # beta.2 fix19: an admitted chat that waits for its approved setup is not paused by the memory gate
                held = self._chat_effect is not None and available["reason"] == HOLD_REASON.get(self._chat_effect)
                return state("busy", "setup_not_in_effect" if held else "paused_by_gate", available["reason"])
            return state("running", "running") if available["state"] == "available" else \
                state("unavailable", "not_admitted", available["reason"])
        if name == "live_view":
            return state("off", "turned_off") if self._preview.paused else state("running", "running")  # type: ignore[union-attr]
        writer = self._snapshots.status()  # type: ignore[union-attr]
        if self._snapshots_on:
            return state("error", "writer_problem", writer.get("problem")) if writer.get("problem") else \
                state("running", "running")
        return state("stopping", "finishing") if writer.get("queued", 0) else state("off", "turned_off")

    def _observe_chat_gate(self) -> None:
        """D77: one pressure sample (and the scene deadline misses so far) for chat's gate, at most once a second; a
        cancellation it asks for ends the running question. Monitoring itself is never changed by it."""
        if self._chat_gate is None:
            return
        now = self._clock.monotonic_ns()
        if now < self._next_gate_ns:
            return
        self._next_gate_ns = now + round(CHAT_GATE_SAMPLE_S * NS_PER_SECOND)
        lane = self._core.lane
        misses = 0 if lane is None else lane.counters["deadline_missed"] + lane.counters["enrichment_skipped"]
        try:
            pressure = self._pressure()
        except Exception:  # noqa: BLE001 - an unreadable reading closes chat (the gate fails closed)
            pressure = None
        self._chat_gate.observe(now, pressure, misses)
        reason = self._chat_gate.take_cancel()
        if reason is not None and self._chat is not None:
            self._chat.abort_running(reason)

    def _on_frame(self, captured: CapturedFrame, connected: StreamIdentity | None) -> CoreOutput:
        frame = captured.frame
        self.counters["frames_taken"] += 1
        if captured.full is not None:  # route B: the decoded size, for the status (one geometry per epoch)
            self._decoded_size = (frame.native_width, frame.native_height)
        if self._chat_decision is not None:  # beta.2 fix19: an approval names the picture it was measured with,
            # so a run that states chat's decision (a qualification run among them) states the picture it reads
            size = (frame.native_width, frame.native_height)
            if size != self._picture_size:
                self._picture_size = size
                self._detector_answered = False  # not for a picture of this size
                # at once, before this frame is anybody's: a picture of another size than the approved one makes
                # an admitted chat wait from this very frame on, not from the next status refresh. (The measured
                # picture does not end a wait here: the detector has not answered for it yet; see below.)
                self._update_chat_effect()
        if self._recent is not None:
            self._recent.put(frame, captured.image)  # a reference; the preview judges freshness itself
        self._frames[frame.key] = frame
        while len(self._frames) > IMAGES_KEPT:
            self._frames.popitem(last=False)
        if self._scene is not None:
            self._scene.images.put(frame.key, captured.image)
        if self._tracker is None:
            return self._core.on_frame(frame, (), connected)
        if connected is None or frame.stream != connected:
            self.counters["frames_not_live"] += 1  # its epoch already ended: no inference
            return self._core.on_frame(frame, (), connected)
        result = self._tracker.process(frame, captured.image)
        if result.outcome is FrameOutcome.PROCESSED:
            self.counters["frames_processed"] += 1
            self._last_frame_problem = None
            self._detector_answered = True
            if self._chat_effect == "detector_unavailable":  # beta.2 fix19: all that an admitted chat waited for
                self._update_chat_effect()  # was this answer: checked again now, not at the next status refresh
            self._note_health(self._health.reported(frame))
            self._core.set_detector(Capability.AVAILABLE)
            output = self._core.on_frame(frame, result.persons, connected)
            # beta.2 S3: what the rules were given on this frame, and which of those tracks were detected on it
            self._zone_view.record(frame, output.state.people, frozenset(p.track_id for p in result.persons))
            if self._tracking is not None:
                self._keep_tracking(frame, result, output)
            if self._pins is not None and self._chat is not None and not self._chat.operator_off:
                # part 28: references to this frame's pictures (its working copy and, on route B, the decoded picture)
                # and the tracker's people on it, replacing the previous frame's: what a zoom or a scan may pin
                self._pins.latest(frame, captured.image, captured.full, result.persons)
            # D99: not offered while turned off; E1: nor while no usable gallery is in effect
            if self._face is not None and self._face_on and self._gallery_problem is None:
                # route B: the decoded picture the working copy was made from (the worker copies its windows only)
                picture = captured.image if captured.full is None else captured.full
                if self._face.retention is not None and self._face.retention.track_once:
                    # The core has already applied this frame's loss/jump/crossing, epoch and gallery changes.
                    held = {(p.stream_epoch, p.track_id) for p in output.state.people
                            if p.association is not None and p.status is TrackStatus.CONFIRMED and not p.predicted}
                    tracked = frozenset(p.key for p in result.persons if not p.predicted and
                                        (p.key.stream_epoch, p.track_id) in held)
                    tick = self._face.worker.consider(frame, result.persons, picture, tracked=tracked)
                else:
                    tick = self._face.worker.consider(frame, result.persons, picture)
                if tick is not None:
                    self._keep_record(tick_record(frame, result.persons, tick, self._identity_schema))
            return output
        if result.outcome is FrameOutcome.FAILED:
            self.counters["frames_failed"] += 1
            detail = f" ({result.error_type})" if result.error_type else ""
            self._last_frame_problem = f"{result.problem}{detail}"
            self._detector_answered = False
            if self._chat_effect is None:  # beta.2 fix19: an admitted chat waits from this frame on, not from the
                self._update_chat_effect()  # next status refresh (nothing happens in a run without an approval)
            self._note_health(self._health.failed(frame, self._last_frame_problem))
            self._core.set_detector(Capability.UNAVAILABLE)  # occupancy is unknown, never empty (D18)
            return self._core.on_frame(frame, (), connected)
        self.counters["frames_skipped"] += 1  # not asked about this frame: nothing for the detector's health
        return self._core.tick(connected)

    def _note_health(self, observations: list[DetectorHealthObservation]) -> None:
        """Beta.2 S11: a detector-health period's observations wait with the rules' others, in order, to be recorded.
        An opening carries its frame for the incident's snapshot, as a zone entry does; an end carries none."""
        for observation in observations:
            shot = observation.observed_source if observation.phase is HealthPhase.ENTERED else None
            self._enqueue(signal_from_detector_health(observation), None, shot)

    def _handle(self, output: CoreOutput | None) -> None:
        outputs = deque([output] if output is not None else [None])
        while outputs:
            current = outputs.popleft()
            if current is not None:
                self._live = current.state
                self._coverage.observe(current.state)  # beta.2 doorway batch: when the video was fresh, and when not
                if self._overlay is not None:  # the zone diagnostic: every step's decisions, a frame's with its frame
                    self._overlay.record(current.zone_frame, current.zone_trace, video=current.state.video.value,
                                         occupancy=current.state.occupancy.value,
                                         detector=current.state.detector.value)
                if current.face_result is not None:
                    self._keep_record(current.face_result.record(self._identity_schema))
                for life in current.track_lives:  # the lives this step began or ended, before its transitions
                    self._keep_record(life.record(self._identity_schema))
                for item in current.identity_breaks:  # D97: before the transitions they cause
                    self._keep_record(break_record(item, self._identity_schema))
                for transition in current.identity_transitions:
                    self._keep_record(transition.record(self._identity_schema))
                for change in current.identity_associations:  # part 28: track retention (only in those runs)
                    self._keep_record(association_record(change, self._identity_schema))
                if self._history is not None:  # part 28: the bounded history chat's recorded answers read
                    self._history.observe(current.state)
                    for transition in current.identity_transitions:
                        self._history.note_identity(transition.stream_epoch, transition.track_id,
                                                    transition.from_state, transition.to_state)
                    for change in current.identity_associations:
                        self._history.note_association(change.stream_epoch, change.track_id, change.from_state,
                                                       change.to_state, change.reason)
                if self._page_reads is not None:  # part 28: timed from here, where the live state holds them
                    known = IdentityState.KNOWN.value
                    for transition in current.identity_transitions:
                        self._page_reads.changed(
                            transition.stream_epoch, transition.track_id, IDENTITY, transition.to_state,
                            transition.mono_ns, holds=transition.to_state == known,
                            watch=transition.to_state == known and transition.from_state != known)
                    for change in current.identity_associations:
                        self._page_reads.changed(
                            change.stream_epoch, change.track_id, ASSOCIATION, change.to_state, change.mono_ns,
                            holds=change.to_state != NO_ASSOCIATION, watch=change.reason == ESTABLISHED)
                self._annotate(current)
                for zone in current.zones:
                    enrich = zone.last_source if zone.phase is ZonePhase.ENTERED else None
                    self._enqueue(signal_from_zone(zone), enrich, enrich)  # ENTERED can open: its frame is the shot
                for candidate in current.candidates:
                    self._enqueue(signal_from_hazard(candidate), None, candidate.last_source)
            for frame, incident_id in self._flush():
                outputs.append(self._core.request_enrichment(frame, incident_id, self._capture.connected))

    def _keep_record(self, record: dict[str, Any]) -> None:
        if self.counters["identity_records_kept"] >= MAX_IDENTITY_RECORDS:
            self.counters["identity_records_dropped"] += 1
            return
        self.counters["identity_records_kept"] += 1
        self._identity_records.append(record)

    def _keep_tracking(self, frame: FrameRef, result: TrackingResult, output: CoreOutput) -> None:
        """The frame's tracking record, shortened to its line bound and kept within the run's count and byte
        budgets; what was shortened or dropped is counted, never silent."""
        bounds = self._tracking
        assert bounds is not None
        started = time.perf_counter_ns()
        diagnostics = result.diagnostics
        if diagnostics is None:
            diagnostics = TrackerDiagnostics(None, problems=("no_backend_diagnostics",))
        current = [person.track_id for person in output.state.people]
        record = frame_record(frame, diagnostics, current, self.counters["frames_processed"], result.backend_ns,
                              bounds)
        record["ns"]["record"] = time.perf_counter_ns() - started
        record, line = bounded_line(record, bounds)
        for problem in record["problems"]:
            self._tracking_problems[problem] += 1
        size = len(line.encode())
        self._tracking_max_line = max(self._tracking_max_line, size)
        if self.counters["tracking_records_kept"] >= bounds.max_records \
                or self._tracking_bytes + size > bounds.max_bytes:
            self.counters["tracking_records_dropped"] += 1
            return
        if record["trunc"]:
            self.counters["tracking_records_truncated"] += 1
        self.counters["tracking_records_kept"] += 1
        self._tracking_bytes += size
        self._identity_records.append(record)

    def _tracking_status(self) -> dict[str, Any]:
        bounds = self._tracking
        assert bounds is not None
        return {"kept": self.counters["tracking_records_kept"], "dropped": self.counters["tracking_records_dropped"],
                "truncated_lines": self.counters["tracking_records_truncated"], "bytes": self._tracking_bytes,
                "max_line_bytes_seen": self._tracking_max_line, "limit": bounds.max_records,
                "byte_limit": bounds.max_bytes, "problems": dict(sorted(self._tracking_problems.items()))}

    def drain_identity_records(self) -> list[dict[str, Any]]:
        """Opaque identity records (ticks, results, transitions) since the last call, in order (loop thread)."""
        records = list(self._identity_records)
        self._identity_records.clear()
        return records

    def _annotate(self, output: CoreOutput) -> None:
        for routed in output.evidence:
            if routed.routing.annotates is None:
                continue
            try:
                result = self._incidents.annotate(routed.evidence, routed.routing.applicability)
            except Exception as exc:  # noqa: BLE001 - enrichment is history; core monitoring continues
                self.counters["annotations_failed"] += 1
                self._annotate_problem = f"annotate_failed:{type(exc).__name__}"
                self._recording.annotation_failed(exc)
                continue
            self.counters[f"annotation_{result.outcome.value}"] += 1
            if result.outcome is AnnotationOutcome.ANNOTATED:  # the only outcome that wrote something
                self._recording.annotation_stored()

    def _waiting(self) -> int:
        """How many observations wait to be recorded: those held in memory and those in the queue file alone."""
        return len(self._pending) + self._beyond()

    def _beyond(self) -> int:
        """Beta.2 S9: the waiting observations that are in the queue file alone, behind the ones held in memory."""
        return 0 if self._queue is None else max(self._queue.pending - self._durable_held, 0)

    def _enqueue(self, signal: IncidentSignal, enrich: FrameKey | None, source: FrameKey | None = None) -> None:
        """One arrival. Beta.2 S9: committed to the queue file first, when there is one and it takes it; it is then
        held in memory too only as the next of the arrival order (a free slot, nothing waiting behind memory's part).
        An observation the queue did not take waits in memory only on the same condition, and is otherwise lost."""
        queue = self._queue
        self._refill()  # older waiting rows first: memory always holds the head of the order
        seq = self._arrival + 1
        durable = False
        if queue is not None:
            try:
                outcome = queue.put(signal, seq)
            except SpoolRefused:
                self.counters["queue_refusals"] += 1
            else:
                if outcome is PutOutcome.IDENTICAL:  # this observation is already waiting: nothing to add
                    self.counters["signals_repeated"] += 1
                    return
                if outcome is PutOutcome.CONFLICT:  # its ID waits with other content: refused, never recorded
                    self.counters["signals_conflicting"] += 1
                    return
                durable = True
        self._arrival = seq
        next_in_order = len(self._pending) < MAX_PENDING_SIGNALS and not self._beyond_others(durable)
        if not next_in_order:
            if durable:
                return  # it waits in the queue file, and enters memory when the head has drained
            self.counters["signals_dropped"] += 1
            self._recording.observation_lost(signal.observed_utc)  # beta.2 S9: its own time, for the span shown
            return
        self._pending.append(_Waiting(seq, signal, enrich, self._shot(source), durable))
        self._window_last = seq
        self._durable_held += durable

    def _beyond_others(self, just_queued: bool) -> int:
        """The rows waiting in the queue file alone, not counting the arrival that was just committed to it."""
        return max(self._beyond() - (1 if just_queued else 0), 0)

    def _refill(self) -> None:
        """Beta.2 S9: memory takes the next waiting rows from the queue file, in arrival order, while it has room.
        A row read back has no frame of its own any more: it is recorded without a snapshot or an enrichment
        request (never with a newer frame's)."""
        queue = self._queue
        while queue is not None and self._beyond() and len(self._pending) < MAX_PENDING_SIGNALS:
            try:
                rows = queue.read(self._window_last, min(MAX_PENDING_SIGNALS - len(self._pending), REFILL_ROWS))
            except (sqlite3.Error, OSError):
                self.counters["queue_read_failures"] += 1
                return
            if not rows:
                return
            for row in rows:
                self._pending.append(_Waiting(row.seq, row.signal, None, None, True))
                self._window_last = row.seq
                self._durable_held += 1

    def _promote(self) -> None:
        """Beta.2 S9: observations that wait in memory only (the queue did not take them when they arrived) are
        committed to the queue once it takes writes again, under their own arrival numbers, oldest first."""
        queue = self._queue
        if queue is None or self._durable_held == len(self._pending) or not queue.accepting():
            return
        for entry in self._pending:
            if entry.durable:
                continue
            try:
                outcome = queue.put(entry.signal, entry.seq)
            except SpoolRefused:
                return
            if outcome is PutOutcome.QUEUED:
                entry.durable = True
                self._durable_held += 1
                self.counters["signals_queued_late"] += 1

    def _shot(self, source: FrameKey | None) -> _Shot | None:
        """D70: the image of exactly ``source``, if still held and within the bound; else why not."""
        if self._snapshots is None or source is None:
            return None
        if not self._snapshots_on:  # D99: turned off: recorded as missing, saying why; no image is held
            return _Shot(source, self._frames.get(source), None, "snapshots_off")
        held = self._recent.get(source) if self._recent is not None else None
        frame, image = held if held is not None else (self._frames.get(source), None)
        if image is None and self._scene is not None:
            image = self._scene.images.get(source)  # the scene lane holds its recent frames' images too
        if frame is None or image is None:
            return _Shot(source, frame, None, "frame_not_retained")
        if source not in self._pinned and len(self._pinned) >= MAX_PINNED_SNAPSHOT_FRAMES:
            return _Shot(source, frame, None, "too_many_waiting")
        self._pinned[source] += 1
        return _Shot(source, frame, image, None)

    def _unpin(self, shot: _Shot | None) -> None:
        if shot is not None and shot.image is not None:
            self._pinned[shot.key] -= 1
            if self._pinned[shot.key] <= 0:
                del self._pinned[shot.key]

    def _flush(self, *, force: bool = False) -> list[tuple[FrameRef, str]]:
        """Record waiting signals in order; returns enrichment requests for created incidents.

        After a failure, the next attempt waits RECORD_RETRY_NS unless ``force``. Beta.2 S9: with a queue, a row is
        removed from it only after ``record()`` returned for it, memory is topped up from it as the head drains, and
        one step records at most DRAIN_STEP_ROWS within DRAIN_STEP_NS, over all its calls of this (a call outside a
        step has that allowance to itself; ``force``, the stop's last flush: within DRAIN_STOP_NS, any number); what
        is left waits for the next step, or for the next start.
        """
        enrich: list[tuple[FrameRef, str]] = []
        if not force and self._clock.monotonic_ns() < self._retry_at_ns:
            self._recording.observations_held(self._waiting())  # R6: they wait past their step: recorded late
            return enrich
        queue = self._queue
        if not force and self._drain_budget is not None and self._drain_budget[0] <= 0:
            return enrich  # this step's allowance is used up
        self._promote()
        self._refill()
        budget = None  # [rows left, deadline]: this step's, or this call's own
        if queue is not None:
            budget = ([1 << 62, self._drain_timer() + DRAIN_STOP_NS] if force
                      else self._drain_budget if self._drain_budget is not None
                      else [DRAIN_STEP_ROWS, None])
            if budget[1] is None:  # the step's time starts when it first records (after the wait for its frame)
                budget[1] = self._drain_timer() + DRAIN_STEP_NS
        while self._pending:
            entry = self._pending[0]
            signal, source, shot = entry.signal, entry.enrich, entry.shot
            try:
                result = self._incidents.record(signal)
            except Exception as exc:  # noqa: BLE001 - kept and retried; record() deduplicates
                self.counters["record_failures"] += 1
                self._record_problem = f"record_failed:{type(exc).__name__}"
                self._retry_at_ns = self._clock.monotonic_ns() + RECORD_RETRY_NS
                self._recording.observation_failed(exc, waiting=self._waiting())
                break
            self._pending.popleft()  # acknowledged only now (D31)
            # beta.2 S9: stored under this ID, but not this observation (never from this build's own retries: a
            # reused ID). Nothing was written; the queued row is kept, out of the replay, and it is counted.
            conflict = result.outcome is RecordOutcome.DUPLICATE and getattr(result, "same", None) is False
            if entry.durable:
                self._durable_held -= 1
                if conflict:
                    queue.hold(entry.seq, CONFLICT_WITH_STORE)  # type: ignore[union-attr]
                else:
                    queue.acknowledge(entry.seq, signal.observation_id)  # type: ignore[union-attr]
                if self._queue_replay and entry.seq <= self._queue_replay_through:
                    self.counters["signals_replayed"] += 1
            if conflict:
                self.counters["signals_conflicting"] += 1
            self._recording.observation_acknowledged(stored=result.outcome is not RecordOutcome.DUPLICATE)
            self._unpin(shot)
            self._record_problem = None
            self.counters[f"record_{result.outcome.value}"] += 1
            if result.outcome is RecordOutcome.CREATED and shot is not None and self._snapshots is not None:
                job = SnapshotJob(result.incident_id, signal.observation_id, shot.key, shot.frame,  # type: ignore[arg-type]
                                  shot.image, shot.missing)
                if not self._snapshots.submit(job):
                    self.counters["snapshots_not_queued"] += 1
                del job
            if result.outcome is RecordOutcome.CREATED and source is not None and self._scene is not None:
                frame = self._frames.get(source)
                if frame is None:
                    self.counters["enrichment_frame_gone"] += 1
                else:
                    enrich.append((frame, result.incident_id))  # type: ignore[arg-type]
            if not self._pending:
                self._refill()
            if budget is not None:
                budget[0] -= 1
                if self._pending and (budget[0] <= 0 or self._drain_timer() >= budget[1]):
                    break  # the rest at the next step: a long backlog never holds the loop
        return enrich

    # ------------------------------------------------------------ status

    def snapshot(self) -> dict[str, Any]:
        """The latest status: numbers and fixed labels only. Thread-safe."""
        with self._status_lock:
            return self._snapshot

    @property
    def zone_overlay(self) -> ZoneOverlay | None:
        """The zone diagnostic (--zone-overlay), or None (the default)."""
        return self._overlay

    @property
    def zone_view(self) -> ZoneView:
        """Beta.2 S3: the zones as saved and the tested points per frame, for the status page. Thread-safe to read."""
        return self._zone_view

    @property
    def history(self) -> RecentHistory | None:
        """Part 28: the bounded history chat's recorded answers read (None without --chat). Thread-safe to read."""
        return self._history

    def occupants(self) -> dict[str, Any] | None:
        """Part 28: who is tracked now, for chat's "who is in the room" answer only (chat_evidence.who_answer): the
        tracks and their recognition state as last published, and an enrolment's display label where the operator
        configured one (identity.display_labels). Never part of the status. None until a state is published, and
        without --chat. Thread-safe."""
        with self._status_lock:
            return self._occupants

    def _occupants_view(self) -> dict[str, Any] | None:
        live = self._live
        if live is None or self._history is None:
            return None
        labels = self._config.identity.display_labels
        face = ("off" if self._face is None or not self._face_on
                else {"available": "available", "disabled": "off"}.get(live.face_recognition.value, "unavailable"))
        people = sorted(live.people, key=lambda p: face_rows.order({  # beta.2 F2: known people first, before the bound
            "state": p.identity.value, "basis": None if p.identity_basis is None else p.identity_basis.value,
            "association": None if p.association is None else {"state": p.association.state.value},
            "stream_epoch": p.stream_epoch, "track_id": p.track_id}))
        rows = []
        for person in people[:MAX_FACE_ROWS]:
            association = person.association
            identity_id = association.identity_id if association is not None else person.identity_id
            rows.append({
                "track_id": person.track_id, "stream_epoch": person.stream_epoch, "status": person.status.value,
                "identity": person.identity.value,
                "basis": None if person.identity_basis is None else person.identity_basis.value,
                "vote_age_ms": person.identity_vote_age_ms,
                "association": None if association is None else {
                    "state": association.state.value, "last_match_age_ms": association.last_match_age_ms},
                "label": labels.get(identity_id) if identity_id is not None else None})
        return {"published_utc": live.published_utc.isoformat(), "video": live.video.value,
                "last_frame_age_ms": live.last_frame_age_ms, "occupancy": live.occupancy.value,
                "occupancy_reason": live.occupancy_reason, "face_recognition": face, "people": rows,
                "omitted": len(people) - len(rows)}

    def page_snapshot(self) -> dict[str, Any]:
        """The latest status for a status page's own request (the page, or its update): the same status, and in an
        --identity-retention run the read is timed (page_reads; measurement only). Thread-safe."""
        with self._status_lock:
            if self._page_reads is not None:
                self._page_reads.read(self._clock.mono().ns)
            return self._snapshot

    def _refresh_status(self, *, force: bool = False) -> None:
        now = self._clock.mono()
        if not force and now.ns < self._next_status_ns:
            return
        self._next_status_ns = now.ns + self._status_refresh_ns
        self._update_chat_effect()
        slot = self._slot.counts()
        self._samples.append((now.ns, slot["published"], self.counters["frames_processed"], self.counters["frames_failed"]))
        while len(self._samples) > 2 and now.ns - self._samples[1][0] >= RATE_WINDOW_NS:
            self._samples.popleft()
        capture = self._capture.status()
        recording = self._recording.view()  # R6: "recording" and "volume", measured here, never read from the database
        waiting, queue = self._waiting(), self._queue_view()
        components = {
            "capture": self._capture_status(capture),
            "detector": self._detector_status(),
            "scene": self._scene_status(),
            "face": self._face_status(),
            "incidents": {
                "state": ("degraded" if waiting or self.counters["signals_dropped"]
                          or write_health.degraded(recording) or queue_degraded(queue) else "ok"),
                "pending_signals": waiting,  # every observation waiting to be recorded, wherever it waits
                "pending_limit": MAX_PENDING_SIGNALS,  # of them, how many memory holds at most
                "durability": PENDING_DURABILITY if self._queue is None else QUEUE_DURABILITY,
                "signals_dropped": self.counters["signals_dropped"],
                "problem": self._record_problem or write_health.problem(recording),
                "annotation_problem": self._annotate_problem,
                **({} if queue is None else {"queue": queue}),  # beta.2 S9: only a run with a queue says it
                **recording,
            },
            "notifications": self._notification_status(),
        }
        if self._snapshots is not None:  # only when enabled, as the preview
            components["snapshots"] = {**self._snapshots.status(), "pinned_frames": len(self._pinned),
                                       "not_queued": self.counters["snapshots_not_queued"]}
        if self._preview is not None:  # only when enabled: the output of a run without it is unchanged
            components["preview"] = self._preview.summary()
            if self._overlay is not None:  # the zone diagnostic, only when on: decisions by label (numbers only)
                components["preview"] = {**components["preview"], "zone_overlay": self._overlay.summary()}
        if self._chat is not None:  # only when enabled; availability and counters, never a question or an answer
            components["chat"] = self._chat.summary()
            if self._chat_decision is not None:  # beta.2 fix16: only where assemble decided
                components["chat"]["admission"] = self._chat_admission_view()
        snapshot = {
            "runtime": {
                "state": self._state.value,
                "camera_id": self._config.camera.id,
                "updated_utc": self._clock.utc_now().isoformat(),
                "shutdown": self._shutdown,
            },
            "components": components,
            "frames": {
                "captured": slot["published"],
                "replaced": slot["replaced"],
                "discarded": slot["discarded"],
                **{name: self.counters[f"frames_{name}"] for name in ("taken", "processed", "failed", "skipped", "not_live")},
            },
            "rates": self._rates(),
            "live": self._live_summary(),
            "records": {key: value for key, value in sorted(self.counters.items())
                        if key.startswith(("record_", "annotation_", "enrichment_"))},
            # Beta.2 incident analytics: what the zone rules hold now (the presences that entered and have not ended,
            # and the frame time decided up to), with how many observations still wait to be recorded. The status
            # page reads it with the stored cases (incidents.entries); it is not part of the status document.
            "zone_presence": presence_view(*self._core.zone_presences(), unrecorded=waiting),
            # Beta.2 S11: the detector-health period the rule follows, with its ID, likewise for the page only
            # (incidents.health.case_health); the status document carries components.detector.health instead
            "detector_health": {**self._health.held(), "unrecorded": waiting},
            # Beta.2 doorway batch: since when this runtime has watched, how long its video was fresh and every
            # interval it was not (coverage.CoverageLog; memory only), likewise for the page only: "no case" beside
            # an interruption is not "nobody was there"
            "coverage": self._coverage.view(),
            # and what the zones' threshold lines counted (rules.line): confirmed crossings each way and changes of
            # side that were not confirmed; empty without a line
            "zone_lines": self._core.zone_lines(),
        }
        if self._controls is not None:  # D99: only with --feature-controls, as every new output key
            snapshot["features"] = self._features_view()
        snapshot["degraded"] = degradation(snapshot)
        occupants = self._occupants_view()
        with self._status_lock:
            self._snapshot = snapshot
            self._occupants = occupants
            if self._page_reads is not None:  # under the swap's lock: a page read sees both or neither
                self._page_reads.published(self._clock.mono().ns)

    def _update_chat_effect(self) -> None:
        """Beta.2 fix19: whether the setup that admitted chat is in effect now (scene.chat_admission.effect_problem),
        read from this runtime's own state with every status refresh, and at once when the picture's size changes.
        The approval is of the setup exactly: while a picture of the approved size has not been read, the detector,
        the scene model or (setup B) face recognition is off or not running, or the enrollment changed, the status
        says which, the page does not say Supported, and chat WAITS until the setup is in effect again (a changed
        enrollment: until the next launch decides anew). Nothing here admits anything: without an admitting
        decision it does nothing."""
        approval = self._chat_approval
        if approval is None or self._chat is None or not self._chat_effect_live:
            return
        face = self._face
        gallery = face.gallery if face is not None else None
        scene = self._scene
        scene_running = scene is not None and not self._scene_worker_lost() and (
            scene.server is None or scene.server.status().state.value == "ready")
        # an enrollment that changed during the run is kept as that until the next start decides anew, whatever
        # the gallery holds afterwards (a second enrollment that was then removed again is still another gallery)
        if face is not None and ((gallery is not None and bool(gallery.changes)) or face.identities != ENROLLMENTS):
            self._enrollment_changed = True
        live = LiveFacts(
            frame=self._picture_size, scene_on=self._core.scene_on,
            # the detector ANSWERED for the latest frame it was given, of the picture being read now: a detector
            # that loaded and has not processed a frame yet (or fails on every one) has not shown to run
            detector_running=self._tracker is not None and self._detector_answered,
            scene_running=scene_running, face_on=self._face_on,
            face_running=(face is not None and self._gallery_problem is None
                          and face.worker.status()["state"] == "running"),
            identities=None if face is None else face.identities,
            gallery_changed=self._enrollment_changed)
        self._chat_effect = effect_problem(approval, live)
        self._chat_effect_seen = self._chat_effect_seen or self._chat_effect is None
        self._chat.set_hold(HOLD_REASON.get(self._chat_effect))  # type: ignore[arg-type]

    def chat_supported_summary(self) -> dict[str, Any] | None:
        """Beta.2 fix19, for the stop line of a run whose chat a record admitted (None for every other run): whether
        the approved setup was in effect at any time of the run, and what was not at its end (None: in effect).
        The decision at the start says what was admitted and loaded; only this says that it then ran as approved:
        a camera that delivered another picture than the measured one is admitted, loaded, and never in effect."""
        if self._chat_approval is None:
            return None
        return {"in_effect_seen": self._chat_effect_seen, "last": self._chat_effect}

    def _chat_admission_view(self) -> dict[str, Any]:
        """What decided chat in this run (fixed labels) and the size of the decoded picture being read (None until
        one was), and for an admitted run whether the approved setup is in effect now, with the label of what is
        not."""
        view = dict(self._chat_decision or {})
        view["picture"] = None if self._picture_size is None else list(self._picture_size)
        if self._chat_approval is not None:
            view["in_effect"] = self._chat_effect is None
            if self._chat_effect is not None:
                view["not_in_effect"] = self._chat_effect
        return view

    def _queue_view(self) -> dict[str, Any] | None:
        """Beta.2 S9: the durable queue as the status says it (numbers and fixed labels), or None for a run without
        one. What waits is said by where it waits: committed to the queue file (it survives an abrupt stop), or in
        memory only (it does not). ``earlier_runs``: what this start recorded of earlier runs' queues, or left."""
        queue = self._queue
        if queue is None and self._queue_problem is None:
            return None
        file = None if queue is None else queue.view()
        return {
            "state": "unavailable" if file is None else file["state"],
            "problem": self._queue_problem if file is None else file["problem"],
            "waiting_durable": self._durable_held + self._beyond(),
            "waiting_memory_only": len(self._pending) - self._durable_held,
            "found_at_start": self._queue_replay, "replayed": self.counters["signals_replayed"],
            "held": 0 if file is None else file["held"],
            "repeated": self.counters["signals_repeated"], "conflicting": self.counters["signals_conflicting"],
            "queued_late": self.counters["signals_queued_late"], "refused": self.counters["queue_refusals"],
            "data_bytes": None if file is None else file["data_bytes"],
            "log_bytes": None if file is None else file["log_bytes"],
            "data_limit_bytes": None if file is None else file["data_limit_bytes"],
            "log_limit_bytes": None if file is None else file["log_limit_bytes"],
            "earlier_runs": self._queue_recovery,
        }

    def _capture_status(self, status: CaptureStatus) -> dict[str, Any]:
        route_b = self._config.capture.stream_profile == STREAM_MAIN_SINGLE
        return {
            **({"stream": self._stream_status()} if route_b else {}),  # only then: evidence profiles are strict
            "state": status.state.value,
            "ready": status.state is CaptureState.STREAMING,
            "stream_epoch": status.stream.stream_epoch if status.stream is not None else None,
            "connects": status.connects,
            "reconnects": max(0, status.connects - 1),
            "open_failures": status.open_failures,
            "stream_ends": status.stream_ends,
            "retry_delay_s": status.retry_delay_s,
            "problem": status.problem,
        }

    def _stream_status(self) -> dict[str, Any]:
        """Route B: the profile, the working copy, the last decoded size, and the tracker's frame-counted settings at the
        measured processed rate (unchanged settings; their duration follows the rate)."""
        capture = self._config.capture
        fps = self._rates().get("processed_fps") if len(self._samples) > 1 else None
        return {"profile": capture.stream_profile, "decode_threads": capture.stream_decode_threads,
                "working": list(WORKING_SIZE), "decoded": None if self._decoded_size is None else list(self._decoded_size),
                "tracker_frame_counted": (frame_counted_settings(self._tracker.confirm_detections, fps)
                                          if self._tracker is not None else None)}

    def _detector_status(self) -> dict[str, Any]:
        if self._tracker is None:
            return {"state": Capability.UNAVAILABLE.value, "problem": self._detector_problem}
        state = Capability.UNAVAILABLE if self._last_frame_problem else Capability.AVAILABLE
        health = self._health.view()  # beta.2 S11: only once a frame has failed, so other runs' documents are unchanged
        return {"state": state.value, "problem": self._last_frame_problem,
                "counters": dict(sorted(self._tracker.counters.items())),
                **({"tracking": self._tracking_status()} if self._tracking is not None else {}),
                **({"health": health} if health is not None else {})}

    def _scene_worker_lost(self) -> bool:
        lost = getattr(self._scene.analyzer, "lost", None) if self._scene is not None else None
        return bool(lost()) if callable(lost) else False

    def _scene_status(self) -> dict[str, Any]:
        if self._scene is None:
            state = Capability.DISABLED if self._scene_problem is None else Capability.UNAVAILABLE
            return {"state": state.value, "problem": self._scene_problem}
        server = None
        problem = None
        if self._scene.server is not None:
            status = self._scene.server.status()
            server = {"state": status.state.value, "problem": status.problem, "layers": status.layers,
                      "vision_on_gpu": status.vision_on_gpu}
            if status.state.value != "ready":
                problem = f"server_{status.state.value}"
        if problem is None and self._scene_worker_lost():
            # beta.2 fix16: the worker's thread has ended and nothing restarts it; every scene job is refused from
            # then on. Before, scene analysis went on saying that it was available.
            problem = "worker_stopped"
        lane = self._core.lane
        paused = lane is not None and not self._core.scene_on  # D99: turned off in Features; the model stays loaded
        return {
            "state": (Capability.UNAVAILABLE if problem else Capability.DISABLED if paused
                      else Capability.AVAILABLE).value,
            "problem": problem,
            **({"paused": True} if paused else {}),
            "server": server,
            "worker": dict(sorted(self._scene.analyzer.counters.items())),
            "lane": {**dict(sorted(lane.counters.items())),
                     "enrichment_frame_gone": self.counters["enrichment_frame_gone"]} if lane is not None else {},
        }

    def _face_status(self) -> dict[str, Any]:
        if self._face is None:
            state = Capability.DISABLED if self._face_problem is None else Capability.UNAVAILABLE
            return {"state": state.value, "problem": self._face_problem}
        retention = self._core.retention_numbers  # part 28: the rule this core applies; None without track retention
        gallery = self._face.gallery
        return {
            "state": self._face_capability().value,
            "problem": self._gallery_problem,  # E1: why recognition is unavailable; None while it is not
            **({} if self._face_on else {"paused": True}),  # D99: turned off in Features; loaded, not analysing
            "validation_run": self._face.validation_run,
            **({"detection": self._face.detection} if self._face.detection != DETECTION_DEEPFACE else {}),
            **({"experiment": self._face.experiment} if self._face.experiment is not None else {}),
            "identities_enrolled": self._face.identities,
            # D95: the rule the page explains, as configured (numbers only; nothing here changes it)
            "policy": {"confirmations": self._config.identity.confirmations,
                       **({"track_once": True} if self._face.retention and self._face.retention.track_once else {}),
                       "vote_ttl_s": self._config.identity.vote_ttl_s,
                       "fresh_window_s": self._config.identity.face_result_max_age_s,
                       **({"continuity": self._face.continuity.numbers()} if self._face.continuity is not None
                          else {}),
                       # part 28: PROPOSED, a validation run's retention rule, with the monitor's values that decide its
                       # breaks (not as "continuity": that key means --face-continuity's rule, votes and all)
                       **({"retention": {**retention, "experimental": True, "values": "proposed"}}
                          if retention is not None else {})},
            "worker": self._face.worker.status(),
            "results": self._core.identity_counters,
            **({"comparison_results": dict(sorted(self._core.comparison_counters.items()))}
               if self._face.comparison else {}),
            "records": {"kept": self.counters["identity_records_kept"],
                        "dropped": self.counters["identity_records_dropped"], "limit": MAX_IDENTITY_RECORDS},
            # part 28, --identity-retention runs only: the page-read timing's counts (measurement only)
            **({"page_reads": self._page_reads.numbers()} if self._page_reads is not None else {}),
            # beta.2 E1, only once the gallery changed during this run: which gallery is in effect (the startup's is
            # 1), how often the one on disk was found changed, loads that failed, and whether one is under way
            **({"gallery": {"generation": gallery.generation, "changes": gallery.changes,
                            "load_failures": gallery.failures, "loading": gallery.loading}}
               if gallery is not None and gallery.changes else {}),
        }

    def _notification_status(self) -> dict[str, Any]:
        channels = {}
        for channel in self._config.notifications.channels:
            problem = self._notifier_problems.get(channel)
            channels[channel] = {"state": "unavailable" if problem else "available", "problem": problem}
        return {
            "channels": channels,
            "min_severity": self._config.notifications.min_severity,
            "worker": self._outbox.status() if self._outbox is not None else {"state": "not_configured"},
        }

    def _rates(self) -> dict[str, Any]:
        first, last = self._samples[0], self._samples[-1]
        span_s = (last[0] - first[0]) / NS_PER_SECOND
        if span_s <= 0:
            return {"window_s": 0.0, "captured_fps": None, "processed_fps": None, "failed_per_s": None}
        return {
            "window_s": round(span_s, 1),
            "captured_fps": round((last[1] - first[1]) / span_s, 2),
            "processed_fps": round((last[2] - first[2]) / span_s, 2),
            "failed_per_s": round((last[3] - first[3]) / span_s, 2),
        }

    def _live_summary(self) -> dict[str, Any] | None:
        live = self._live
        if live is None:
            return None
        report = live.scene_report
        return {
            "sequence": live.sequence,
            "video": live.video.value,
            "last_frame_age_ms": live.last_frame_age_ms,
            "detector": live.detector.value,
            "face_recognition": live.face_recognition.value,
            "scene_analysis": live.scene_analysis.value,
            "occupancy": live.occupancy.value,
            "occupancy_reason": live.occupancy_reason,
            "people": len(live.people),
            "confirmed_people": sum(1 for p in live.people if p.status is TrackStatus.CONFIRMED),
            "identity": {
                **{state.value: sum(1 for p in live.people if p.identity is state) for state in IdentityState},
                **{basis: sum(1 for p in live.people if p.identity_basis is not None and p.identity_basis.value == basis)
                   for basis in ("fresh", "retained")},
                **({"associations_retained": sum(1 for p in live.people if p.association is not None
                                                 and p.association.state.value == "retained")}
                   if self._face is not None and self._face.retention is not None else {}),  # part 28
            },
            "published_utc": live.published_utc.isoformat(),
            **(self._face_rows(live, self._face.continuity is not None or self._face.retention is not None,
                               self._face.retention is not None)
               if self._face is not None and self._face_on else {}),  # D99: no rows while turned off
            "scene": live.scene.value,
            "scene_reason": live.scene_reason,
            "scene_report": None if report is None else {
                "persons_visible": report.persons_visible,
                "fire_or_smoke": report.fire_or_smoke,
                "threat": report.threat.value,
                "uncertainty": report.uncertainty.value,
                "summary": report.summary,
            },
        }

    @staticmethod
    def _face_rows(live: LiveState, continuity: bool = False, retention: bool = False) -> dict[str, Any]:
        """D95: each current person's recognition state as the core derived it for this publication (identity.state):
        the track it lives on, KNOWN/UNKNOWN/UNCERTAIN/UNRESOLVED with its basis (fresh or retained) and the newest
        current vote's age. Numbers and fixed labels only: no identity ID (the status stays free of IDs, D61; with one
        enrolled identity KNOWN names it unambiguously). Bounded to MAX_FACE_ROWS (the rest counted). The page shows
        it; nothing here votes, retains, expires or changes a state. Part 28 (``retention``): each row also carries the
        track's established association, numbers and fixed labels only, and its most recent end while none stands."""
        people = sorted(live.people, key=lambda p: (p.stream_epoch, p.track_id))
        rows = sorted((
            {"track_id": p.track_id, "stream_epoch": p.stream_epoch, "track_status": p.status.value,
             "predicted": p.predicted, "last_measured_age_ms": p.last_measured_age_ms, "state": p.identity.value,
             "basis": None if p.identity_basis is None else p.identity_basis.value,
             "vote_age_ms": p.identity_vote_age_ms, "reason": p.identity_reason,
             **({"followed_ms": p.identity_followed_ms} if continuity else {}),  # D97
             **(_association_fields(p) if retention else {})}  # part 28
            for p in people), key=face_rows.order)  # beta.2 F2: known people first, before the bound
        return {
            "faces": rows[:MAX_FACE_ROWS],
            # beta.2 F2: every other track too, in the same order, with only what its badge needs (at most MAX_TRACKS)
            "faces_more": [{key: row[key] for key in BRIEF_FACE_KEYS if key in row}
                           | ({"association": {"state": row["association"]["state"]}}
                              if isinstance(row.get("association"), dict) else {})
                           for row in rows[MAX_FACE_ROWS:]],
            "faces_not_shown": max(0, len(rows) - MAX_FACE_ROWS),
        }


def _association_fields(person: Any) -> dict[str, Any]:
    """Part 28: a status row's retention block (live.faces[*].association) and most recent end: never the identity ID."""
    view, ended = person.association, person.association_ended
    return {
        "association": None if view is None else {
            "state": view.state.value, "last_match_age_ms": view.last_match_age_ms, "evidence": view.evidence.value,
            "evidence_age_ms": view.evidence_age_ms, "contradictions": view.contradictions,
            "contradiction_limit": view.contradiction_limit, "conflicts": view.conflicts,
            "conflict_limit": view.conflict_limit, "max_since_match_ms": view.max_since_match_ms},
        "association_ended": None if ended is None else {"reason": ended.reason.value, "age_ms": ended.age_ms},
    }


def degradation(snapshot: Mapping[str, Any]) -> list[str]:
    """Why the runtime is not fully working, as short fixed phrases (empty when it is)."""
    reasons = []
    components = snapshot["components"]
    capture = components["capture"]
    if not capture["ready"]:
        reasons.append(f"capture {capture['state']}" + (f" ({capture['problem']})" if capture["problem"] else ""))
    live = snapshot.get("live")
    if live is not None and live["video"] != "fresh":
        reasons.append(f"video {live['video']}")
    detector = components["detector"]
    if detector["state"] != "available":
        reasons.append(f"detector unavailable ({detector['problem']})")
    scene = components["scene"]
    if scene["state"] == "unavailable":
        reasons.append(f"scene analysis unavailable ({scene['problem']})")
    face = components.get("face", {})
    if face.get("state") == "unavailable":
        reasons.append(f"face recognition unavailable ({face['problem']})")
    incidents = components["incidents"]
    if incidents["pending_signals"]:
        reasons.append(f"{incidents['pending_signals']} rule observation(s) not yet recorded ({incidents['problem']})")
    if incidents["signals_dropped"]:
        reasons.append(f"{incidents['signals_dropped']} rule observation(s) lost: not recorded")
    reasons.extend(queue_reasons(incidents.get("queue")))  # beta.2 S9: the durable queue, only when it has something to say
    reasons.extend(write_health.reasons(incidents))  # R6: writes failing, or the database's volume low or read-only
    notifications = components["notifications"]
    for channel, state in notifications["channels"].items():
        if state["state"] != "available":
            reasons.append(f"{channel} unavailable ({state['problem']}); its alerts stay queued")
    snapshots = components.get("snapshots")
    if snapshots is not None and snapshots.get("problem"):
        reasons.append(f"snapshots: {snapshots['problem']}")
    if snapshots is not None and snapshot["runtime"]["state"] == "running" and snapshots.get("state") == "stopped":
        reasons.append("snapshot writer stopped")
    worker = notifications["worker"]
    if notifications["channels"] and worker.get("problem"):
        reasons.append(f"delivery worker problem ({worker['problem']})")
    if snapshot["runtime"]["state"] == "running" and notifications["channels"] and worker.get("state") == "stopped":
        reasons.append("delivery worker stopped")
    return reasons


# ---------------------------------------------------------------- assembly (device side)


class StartupRefused(Exception):
    """``sentinel run`` cannot start; the label says why. Nothing it started is left running."""

    def __init__(self, label: str) -> None:
        super().__init__(label)
        self.label = label


@dataclass(frozen=True)
class SceneOptions:
    binary: Path
    model: Path
    mmproj: Path
    ready_timeout_s: float = 180.0
    min_free_bytes: int = 3_000_000_000  # demo_profile's precheck before llama-server (V2-01)
    # D58: the server keeps the system THP setting: no spawn from a process with THP disabled, and its own THP_enabled
    # must read 1 when ready. assemble() sets it with the THP policy; LlamaServerProcess enforces it.
    require_system_thp: bool = False
    # Session 115: the scene model set (scene.models) that model and mmproj must be, for scene and chat alike. This
    # default is the accepted profile's; `sentinel run` selects --scene-model-set (default lfm2.5-vl).
    model_set: str = ROLLBACK_SCENE_MODEL_SET


@dataclass(frozen=True)
class FaceOptions:
    """``--face``: the sealed gallery's directory and the passphrase typed at startup (never printed: Secret)."""

    identity_dir: Path
    secret: Secret
    validation_run: bool = False  # --face-validation: the only way to use a PENDING_VALIDATION admission
    comparison: bool = False  # --face-comparison (D87): the full-scale comparison; validation runs only
    detection: str = DETECTION_DEEPFACE  # --face-full-scale-detection (D88): DETECTION_FULL_SCALE; validation runs only
    # D91, the camera-side enrollment experiment (validation runs with the candidate; on route B with its head-window
    # stage, only the shadow comparison and the raw capture; one of the two):
    shadow_dir: Path | None = None  # --face-shadow-gallery: a working gallery compared read only, never voting
    capture_dir: Path | None = None  # --face-capture-gallery (or --face-capture-raw): where the capture is written
    capture_raw: bool = False  # --face-capture-raw (route B only): a sealed raw capture for the offline builder
    capture_consent_date: str | None = None  # --face-capture-consent-date, the enrolled person's, for that gallery
    continuity: bool = False  # --face-continuity (D97): the continuity rule; validation runs, production detection only
    retention: bool = False  # --identity-retention (part 28, PROPOSED): track retention; validation runs, plain rules
    # --tracking-diagnostic (session 79): the detector backend's per-frame reading, recorded; validation runs with
    # production detection and the plain identity rules only; nothing it reads changes
    tracking_diagnostic: bool = False
    # --face-landmark-diagnostic (session 90): D86's native pass keeps each candidate's landmarks and the records carry
    # derived numbers per person (schema 7); validation runs with production detection and the plain rules only
    landmark_diagnostic: bool = False
    weights_dir: Path | None = None  # DeepFace's weights; None: ~/.deepface/weights
    min_free_bytes: int = 1_500_000_000  # the detector's provisional precheck, reused (U18 open)


@dataclass(frozen=True)
class RunOptions:
    data_dir: Path
    engine: Path
    min_free_bytes: int = 1_500_000_000  # the track probe's provisional guard (U18 open)
    scene: SceneOptions | None = None  # None: scene analysis disabled (the default)
    face: FaceOptions | None = None  # None: face recognition disabled (the default)
    memory_policy: MemoryPolicy = DEFAULT_POLICY  # D58: opt-in; the default changes nothing
    live_preview: bool = False  # D69: the status page's live view; off by default
    snapshots: SnapshotPolicy | None = None  # D70: incident snapshots under data_dir/snapshots; None: off (default)
    chat: bool = False  # D74: advisory chat on the status page; off by default, and unavailable unless admitted
    chat_validation: bool = False  # D77: --chat-validation: chat may ask the model in this guarded run, not admitted
    feature_controls: bool = False  # D99: --feature-controls: the page may pause and resume what this run started
    zone_overlay: bool = False  # beta.2: --zone-overlay: the live view draws the zone rules' decisions; off by default
    # Session 116, part 41: --device-artifacts: this device's own files, identified by a record instead of by the
    # reference device's. For a run of the detector and tracker alone (beta.2 core monitoring), a --face-validation
    # run, or scene analysis with chat as a --chat-validation run; never beyond the features the record names. It
    # admits nothing and measures nothing (device_artifacts).
    device_artifacts: DeviceArtifacts | None = None
    # Beta.2 S9: the durable queue's bounds (None: storage.spool's own), and the catalog of this run's own history
    # (cli.earlier_runs_records; None: no earlier run is looked at), whose waiting observations this start records
    # into their own runs' databases (incidents.recovery).
    queue_policy: SpoolPolicy | None = None
    earlier_runs: Any = None


@dataclass(frozen=True)
class MemoryOps:
    """How the D58 policies act on this process; tests pass fakes, never the real calls in a test process."""

    disable_thp: Callable[[], dict[str, Any]] = disable_thp_for_this_process  # this process alone, verified
    thp_enabled: Callable[[int | str | None], int | None] = read_thp_enabled  # read-only, /proc/<pid>/status
    release: Callable[[Path], dict[str, Any]] = release_file_cache  # posix_fadvise(DONTNEED) on one file
    sleep: Callable[[float], None] = time.sleep


def environment_notifiers(
    config: NotificationsConfig, environ: Mapping[str, str] | None = None
) -> tuple[dict[str, Notifier], dict[str, str]]:
    """Notifiers for the listed channels; a channel without credentials is unavailable and its rows wait."""
    notifiers: dict[str, Notifier] = {}
    problems: dict[str, str] = {}
    if "telegram" in config.channels:
        try:
            notifiers["telegram"] = TelegramNotifier.from_environment(
                timeout_s=config.request_timeout_s, environ=None if environ is None else dict(environ)
            )
        except NotifierUnavailable:
            problems["telegram"] = "credentials_missing"
    return notifiers, problems


@dataclass
class Devices:
    """How the device-side parts are made; tests pass fakes."""

    capture_source: Callable[[CaptureConfig], VideoSource]
    # has load(), track(), reset(); with device artifacts it is also given expected_sha256=, the recorded engine's
    tracker_backend: Callable[..., Any]
    scene_server: Callable[[SceneOptions, int], Any]  # has start(ready_timeout_s), status(), stop(grace_s)
    # (port, request timeout, the selected scene model set: its request name and template arguments) -> the scene
    # job (LlamaSceneRequest)
    scene_request: Callable[[int, float, SceneModelSet], Callable[[AnalysisJob, Any], WorkerOutcome]]
    meminfo: Callable[[], dict[str, int] | None]
    notifiers: Callable[[NotificationsConfig], tuple[dict[str, Notifier], dict[str, str]]] = environment_notifiers
    memory: MemoryOps = field(default_factory=MemoryOps)  # D58; used only when a policy is selected
    face_backend: Callable[[Path | None], Any] | None = None  # has load(), compatibility(), faces(), weight_files
    identity_store: Callable[[Path], Any] | None = None  # has exists(), load(secret)
    encode: Encoder = encode_jpeg  # D69/D70 pictures; cv2 is imported only when it runs
    # Route B: the working copy and a scaled window, (image, width, height) -> a new array; cv2 imported only when it runs
    resize: Callable[[Any, int, int], Any] = area_resize
    zone_render: Renderer = render_zone_overlay  # the zone diagnostic's drawer; cv2 is imported only when it runs
    # D74: a question on the scene worker (LlamaChatRequest), with the same three arguments as scene_request
    chat_request: Callable[[int, float, SceneModelSet], Any] | None = None
    volume: Callable[[Path], Any] = os.statvfs  # beta.2 S9: the volume's free space, for the queue's reserve rule


@dataclass
class Assembly:
    runtime: DemoRuntime
    database: Database
    startup: dict[str, Any] = field(default_factory=dict)
    queue: ObservationSpool | None = None  # beta.2 S9: the durable queue beside the database (the loop's alone)

    def close(self, shutdown: Mapping[str, Any]) -> bool:
        """Close the database unless a thread that uses it is still running. The queue is closed first, whatever
        that says (only the loop used it, and the loop has ended): what waits in it stays for the next start, and an
        empty one leaves no file."""
        if self.queue is not None:
            self.queue.close()
        if not shutdown["stopped"].get("outbox", True) or not shutdown["stopped"].get("snapshots", True):
            return False
        self.database.close()
        return True


def _stored(database: Database, observation_id: str) -> bool:
    """Beta.2 S9: whether the incident database holds this observation ID (the queue's witness of its database)."""
    with database.read() as connection:
        return connection.execute("SELECT 1 FROM observations WHERE observation_id = ?",
                                  (observation_id,)).fetchone() is not None


def queue_degraded(queue: Mapping[str, Any] | None) -> bool:
    """Beta.2 S9: whether the durable queue makes the incidents component read degraded: it takes no new
    observation, keeps rows it will never replay, or an earlier run's queue still holds something."""
    if queue is None:
        return False
    earlier = queue.get("earlier_runs") or {}
    return bool(queue["state"] != "accepting" or queue["held"] or queue["waiting_memory_only"]
                or earlier.get("problem")
                or any(run["state"] not in recovery.SETTLED for run in earlier.get("runs") or ()))


def queue_reasons(queue: Mapping[str, Any] | None) -> list[str]:
    """Beta.2 S9: why the durable queue is not fully working, as short fixed phrases with their numbers."""
    if queue is None:
        return []
    found = []
    if queue["state"] != "accepting":
        found.append(f"observation queue {'unavailable' if queue['state'] == 'unavailable' else 'not taking new rows'} "
                     f"({queue['problem']}): new rule observations wait in memory only")
    if queue["waiting_memory_only"]:
        found.append(f"{queue['waiting_memory_only']} waiting rule observation(s) are in memory only: lost if the "
                     "process stops")
    if queue["held"]:
        found.append(f"{queue['held']} queued rule observation(s) kept and not recorded (not replayable)")
    earlier = queue.get("earlier_runs") or {}
    unfinished = [run for run in earlier.get("runs") or () if run["state"] not in recovery.SETTLED]
    if unfinished or earlier.get("problem"):
        found.append(f"{len(unfinished)} earlier run(s) still hold waiting rule observations "
                     f"({earlier.get('remaining') or 0} waiting, {earlier.get('held') or 0} kept)")
    return found


def memfree_problem(meminfo: Callable[[], dict[str, int] | None], min_free_bytes: int) -> tuple[str | None, Any]:
    before = meminfo()
    if before is not None and before["MemFree"] < min_free_bytes:
        return "memfree_below_minimum", before
    return None, before


def post_load_release(ops: MemoryOps, component: str, files: Mapping[str, Path]) -> dict[str, Any]:
    """D58: after the component's load, wait the profiler's settle, then release its eligible model files with
    sentinel.memory_policy's call and rule. Startup is refused unless every call returned 0."""
    ops.sleep(RELEASE_SETTLE_S)
    record = release_component_files(component, files, release=ops.release)
    if not record["verified"]:
        raise StartupRefused(f"post_load_release_failed:{component}:{record['problem']}")
    return {"settle_s": RELEASE_SETTLE_S,  # numbers and fixed labels only: no file names or paths
            "files": {role: {key: item.get(key) for key in ("result", "returncode", "error", "bytes", "elapsed_s")}
                      for role, item in record["files"].items()}}


def file_facts(path: Path) -> FileFacts | None:
    """Name, size and modification time, as demo_profile.py records them; metadata only, nothing is read."""
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    mtime = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
    return FileFacts(Path(path).name, stat.st_size, mtime)


def _sha256(path: Path) -> str | None:
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def _identity_problem(label: str, path: Path, recorded: FileFacts, source: str = "profiled") -> str | None:
    """Hash files up to STARTUP_HASH_LIMIT_BYTES; compare larger ones by name, size and mtime only. ``source`` names
    where ``recorded`` comes from: the accepted profile ("profiled"), or a device-artifacts record ("recorded")."""
    actual = file_facts(path)
    if actual is None:
        return f"{label} {Path(path).name} is missing"
    if actual.name != recorded.name:
        return f"{label} {actual.name} is not the {source} {recorded.name}"
    if recorded.bytes <= STARTUP_HASH_LIMIT_BYTES and recorded.sha256:
        if actual.bytes != recorded.bytes or _sha256(path) != recorded.sha256:
            return f"{label} {actual.name} does not have the {source} SHA-256"
        return None
    if (actual.bytes, actual.mtime_utc) != (recorded.bytes, recorded.mtime_utc):
        return (f"{label} {actual.name} ({actual.bytes} B, {actual.mtime_utc}) is not the {source} "
                f"{recorded.name} ({recorded.bytes} B, {recorded.mtime_utc})")
    return None


def _metadata_problem(label: str, path: Path, recorded: FileFacts, source: str) -> str | None:
    """A model file by name, size and modification time only (never hashed at startup: U18)."""
    actual = file_facts(path)
    if actual is None:
        return f"{label} {Path(path).name} is missing"
    if (actual.name, actual.bytes, actual.mtime_utc) != (recorded.name, recorded.bytes, recorded.mtime_utc):
        return (f"{label} {actual.name} ({actual.bytes} B, {actual.mtime_utc}) is not the {source} "
                f"{recorded.name} ({recorded.bytes} B, {recorded.mtime_utc})")
    return None


def device_scene_problem(profile: ResourceProfile, scene: SceneOptions, artifacts: DeviceArtifacts) -> str | None:
    """Session 116, part 41: the scene files of a ``--device-artifacts`` run. None when the record is one this build
    can use (the pinned llama.cpp commit and options, built by the package's step, with the accepted profile's build
    layout; the selected set's pinned model and projector by SHA-256) and the files given are the recorded ones, by
    the default path's own rule: llama-server and the libraries up to STARTUP_HASH_LIMIT_BYTES by SHA-256, larger
    libraries and the model files by name, size and modification time. Else the first difference."""
    chosen = scene_model_set(scene.model_set)
    problem = (llama_problem(artifacts, model_set=chosen.key,
                             library_names=tuple(library.name for library in profile.llama_libraries))
               or pinned_problem(artifacts, "scene_model", chosen.model, "scene model")
               or pinned_problem(artifacts, "scene_mmproj", chosen.mmproj, "scene projector"))
    if problem is not None:
        return f"device artifacts: {problem}"
    problem = _identity_problem("llama-server", scene.binary, artifacts.files["llama_server"], "recorded")
    if problem is not None:
        return problem
    for library in artifacts.libraries:
        problem = _identity_problem("llama.cpp library", Path(scene.binary).parent / library.name, library, "recorded")
        if problem is not None:
            return problem
    for label, path, role in (("scene model", scene.model, "scene_model"),
                              ("scene projector", scene.mmproj, "scene_mmproj")):
        problem = _metadata_problem(label, path, artifacts.files[role], "recorded")
        if problem is not None:
            return problem
    return None


def device_engine_problem(engine: Path, artifacts: DeviceArtifacts) -> str | None:
    """Session 116, part 41: None when the record's detector engine was exported by the package's step with the
    pinned settings and ``engine`` is that file (the detector checks its SHA-256 again when it loads)."""
    problem = engine_problem(artifacts)
    if problem is not None:
        return f"device artifacts: {problem}"
    return _identity_problem("detector engine", engine, artifacts.files["detector_engine"], "recorded")


def profile_mismatch(
    profile: ResourceProfile, config: SentinelConfig, scene: SceneOptions, *, engine_sha256: str = LEGACY_ENGINE_SHA256,
    policy: MemoryPolicy = DEFAULT_POLICY, artifacts: DeviceArtifacts | None = None,
) -> str | None:
    """None if the selected runtime configuration is the one ``profile`` measured, else the first difference.

    Startup checks, in order: the memory policy (D58: THP and model-file release); the server flags; the scene
    interval; the request fingerprint; the llama-server binary and every build library up to
    STARTUP_HASH_LIMIT_BYTES by SHA-256; larger libraries (libggml-cuda) and the
    model files by name, size and modification time only; the detector engine's
    pin. Large files are not hashed here: that would fill the page cache just
    before the MemFree precheck (U18). Metadata checks do not detect a same-size
    replacement that keeps its modification time (STARTUP_IDENTITY_LIMITATION);
    the step-4 identity snapshot and acceptance rehashing cover the measured run.

    ``artifacts`` (session 116, part 41; validation runs only, see assemble): the configuration checks are the same,
    and the files are compared with the device's own record instead of the profile's (device_scene_problem). The
    profile then names the configuration that is run; it did not measure those files, and the detector engine is
    the record's, checked by assemble.
    """
    if profile.memory_policy != policy:
        return (f"resource profile {profile.profile_id} measured memory policy ({profile.memory_policy.describe()}), "
                f"not the runtime's ({policy.describe()})")
    expected = PROFILED_FLAGS + PROMPT_CACHE_FLAGS + scene_model_set(scene.model_set).server_flags  # the set's own
    if tuple(profile.llama_flags) != expected:
        return (f"resource profile {profile.profile_id} measured llama-server flags {' '.join(profile.llama_flags)}, "
                f"not the runtime's {' '.join(expected)}")
    if profile.scene_interval_s != config.scene.interval_s:
        return (f"resource profile {profile.profile_id} measured a {profile.scene_interval_s:g} s scene interval, "
                f"not the configured {config.scene.interval_s:g} s")
    # The request the runtime sends names the selected set's model (session 115); for the accepted profile's own set
    # this is SCENE_REQUEST_SHA256, the request that profile measured.
    if profile.scene_request_sha256 != scene_model_set(scene.model_set).scene_request_sha256:
        return f"resource profile {profile.profile_id} measured another scene request than the runtime sends"
    if profile.llama_server is None:
        return f"resource profile {profile.profile_id} lacks the llama-server identity"
    if artifacts is not None:  # part 41: the device's own files by its record; the profile's engine pin as below
        return device_scene_problem(profile, scene, artifacts) or _engine_pin_problem(profile, engine_sha256)
    problem = _identity_problem("llama-server", scene.binary, profile.llama_server)
    if problem is not None:
        return problem
    for library in profile.llama_libraries:
        problem = _identity_problem("llama.cpp library", Path(scene.binary).parent / library.name, library)
        if problem is not None:
            return problem
    for label, path, recorded in (("scene model", scene.model, profile.llm),
                                  ("scene projector", scene.mmproj, profile.mmproj)):
        actual = file_facts(path)
        if actual is None:
            return f"{label} {Path(path).name} is missing"
        if (actual.name, actual.bytes, actual.mtime_utc) != (recorded.name, recorded.bytes, recorded.mtime_utc):
            return (f"{label} {actual.name} ({actual.bytes} B, {actual.mtime_utc}) is not the profiled "
                    f"{recorded.name} ({recorded.bytes} B, {recorded.mtime_utc})")
    return _engine_pin_problem(profile, engine_sha256)


def _engine_pin_problem(profile: ResourceProfile, engine_sha256: str) -> str | None:
    if profile.engine_sha256 != engine_sha256:
        return f"resource profile {profile.profile_id} measured another detector engine than the pinned one"
    return None


def scene_admission(
    config: SentinelConfig,
    scene: SceneOptions,
    *,
    profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES,
    policy: MemoryPolicy = DEFAULT_POLICY,
    artifacts: DeviceArtifacts | None = None,
) -> tuple[str | None, str | None]:
    """(problem, producer revision) for ``--scene``: an enabled scene adapter whose resource
    profile is ACCEPTED (step-4 evidence, D46) and matches the selected configuration, memory policy included.

    Session 115: a declared model_revision must be the selected scene model set's (it is every scene evidence
    record's producer revision), and a set that no accepted profile measured is refused here, before the profile
    check, with the reason (D46, kept unchanged: there is no way around it).

    ``artifacts`` (session 116, part 41): every rule above applies unchanged; only the files' identity is taken from
    the device's own record (profile_mismatch). That is not an admission of those files by a measured profile:
    assemble passes a record only in a --face-validation run, and the starting line says resource validation is
    pending."""
    statuses = [s for s in resolve(config.adapters, profiles=profiles) if s.manifest.adapter_id == SCENE_ADAPTER_ID]
    if not statuses:
        return f"no {SCENE_ADAPTER_ID} adapter in the configuration", None
    status = statuses[0]
    if status.state is not AdapterState.ENABLED:
        return f"{SCENE_ADAPTER_ID} {status.state.value}: {status.reason}", None
    try:
        chosen = scene_model_set(scene.model_set)
    except ValueError as exc:
        return f"{SCENE_ADAPTER_ID}: {exc}", None
    if status.manifest.model_revision is not None and status.manifest.model_revision != chosen.model_revision:
        return (f"{SCENE_ADAPTER_ID}: the manifest declares model_revision {status.manifest.model_revision}, not "
                f"{chosen.model_revision} (scene model set {chosen.key})"), None
    if not chosen.profiled:
        return (f"{SCENE_ADAPTER_ID}: scene model set {chosen.key} has no accepted resource profile (D46): it needs a "
                f"step-4 profile run that measures it and the maintainer's acceptance; no other set is substituted "
                f"(--scene-model-set {FALLBACK_SCENE_MODEL_SET} selects the explicit fallback, "
                f"{ROLLBACK_SCENE_MODEL_SET} the rollback, each admitted only by its own accepted profile)"), None
    profile = profiles[status.manifest.resource_profile_id]  # type: ignore[index]  # resolve() checked it
    problem = profile_mismatch(profile, config, scene, policy=policy, artifacts=artifacts)
    if problem is not None:
        return f"{SCENE_ADAPTER_ID}: {problem}", None
    return None, status.manifest.producer_revision


def face_admission(
    config: SentinelConfig,
    face: FaceOptions,
    *,
    profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES,
    admissions: Mapping[str, FaceAdmission] = FACE_ADMISSIONS,
    policy: MemoryPolicy = DEFAULT_POLICY,
    weights_dir: Path,
    artifacts: DeviceArtifacts | None = None,
) -> str | None:
    """None if ``--face`` may run: an enabled face adapter whose face admission record allows this run (PENDING_VALIDATION
    only with --face-validation), on the memory policy its profile measured, at the measured cadence, with the
    measured weights (SHA-256 up to STARTUP_HASH_LIMIT_BYTES, else name, size and modification time).

    ``artifacts`` (session 116, part 41): the same rules; the weights must be the pinned ones by SHA-256 in the
    device's own record, and the files are compared with that record (its modification times are this device's)."""
    statuses = [s for s in resolve(config.adapters, profiles=profiles, face_admissions=admissions)
                if s.manifest.adapter_id == FACE_ADAPTER_ID]
    if not statuses:
        return f"no {FACE_ADAPTER_ID} adapter in the configuration"
    status = statuses[0]
    if status.state is not AdapterState.ENABLED:
        return f"{FACE_ADAPTER_ID} {status.state.value}: {status.reason}"
    profile_id = status.manifest.resource_profile_id
    problem = face_admission_problem(profile_id, validation_run=face.validation_run, profiles=profiles,
                                     admissions=admissions)
    if problem is not None:
        return f"{FACE_ADAPTER_ID}: {problem}"
    profile, admission = profiles[profile_id], admissions[profile_id]  # type: ignore[index]  # checked above
    if profile.memory_policy != policy:
        return (f"{FACE_ADAPTER_ID}: resource profile {profile_id} measured memory policy "
                f"({profile.memory_policy.describe()}), not the runtime's ({policy.describe()})")
    if abs(config.identity.face_interval_s * admission.face_hz - 1.0) > 1e-9:
        return (f"{FACE_ADAPTER_ID}: the face admission measured {admission.face_hz:g} Hz, not the configured "
                f"{config.identity.face_interval_s:g} s interval")
    for label, recorded, role in (("face model weights", admission.model_weights, "face_model_weights"),
                                  ("face detector weights", admission.detector_weights, "face_detector_weights")):
        source = "profiled"
        if artifacts is not None:
            problem = pinned_problem(artifacts, role, recorded, label)
            if problem is not None:
                return f"{FACE_ADAPTER_ID}: device artifacts: {problem}"
            recorded, source = artifacts.files[role], "recorded"
        problem = _identity_problem(label, Path(weights_dir) / recorded.name, recorded, source)
        if problem is not None:
            return f"{FACE_ADAPTER_ID}: {problem}"
    return None


# Beta.2 fix19: the sections of the configuration whose values the measured behaviour of a chat setup rests on (the
# timings of capture, freshness and scene analysis, the scene server's, the hazard and incident rules, and with face
# recognition every identity rule). A run is a setup exactly only with each of them at the value the setups were
# measured with: the configuration's own default. What a run's facts state elsewhere is left out here: the stream
# profile, the scene interval (the accepted resource profile's own, checked by the scene admission), the display
# labels (counted in the face facts) and the notification channels (counted). The camera's id, the zones and the
# adapters are the site's own.
CHAT_SETTINGS_SECTIONS = ("capture", "freshness", "scene", "scene_server", "hazard", "incidents")
CHAT_SETTINGS_WITH_FACE = ("identity",)
CHAT_SETTINGS_STATED_ELSEWHERE = {"capture": ("stream_profile",), "scene": ("interval_s",),
                                  "identity": ("display_labels",)}


def chat_settings(config: SentinelConfig, *, face: bool) -> tuple[str, ...]:
    """The configuration keys ("section.key", sorted) whose value is not the one the chat setups were measured
    with. Names only, never a value. (): none, the only case in which a run can be a setup exactly."""
    changed: list[str] = []
    for name in (*CHAT_SETTINGS_SECTIONS, *(CHAT_SETTINGS_WITH_FACE if face else ())):
        section = getattr(config, name)
        ours, measured = section.model_dump(), type(section)().model_dump()
        changed += [f"{name}.{key}" for key in ours
                    if key not in CHAT_SETTINGS_STATED_ELSEWHERE.get(name, ()) and ours[key] != measured[key]]
    return tuple(sorted(changed))


def chat_run_facts(config: SentinelConfig, options: RunOptions, *, platform: PlatformFacts | None = None,
                   profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES) -> RunFacts:
    """Beta.2 fix16: what this run is, for chat's one decision (scene.chat_admission.decide). Everything is read
    here, from the configuration, the options as parsed, the device and this build's own files; nothing of it can be
    stated by a flag or a file of the run. ``platform``: tests only (None: the device is read)."""
    features = ["core"]
    if options.face is not None:
        features.append("face")
    if options.scene is not None:
        features.append("scene")
    if options.chat:
        features.append("chat")
    adapters = resolve(config.adapters, profiles=profiles)
    scene = [s for s in adapters if s.manifest.adapter_id == SCENE_ADAPTER_ID]
    try:
        identity: str | None = code_identity()
    except OSError:
        identity = None  # this build's own files cannot be read: it then matches no record
    # Beta.2 fix19: what also makes a run one setup or another: what it switches on beside its features, whether
    # anything could leave the device, and what its face workload is
    switched = {"feature_controls": options.feature_controls, "live_preview": options.live_preview,
                "snapshots": options.snapshots is not None, "zone_overlay": options.zone_overlay}
    face_adapter = [s for s in adapters if s.manifest.adapter_id == FACE_ADAPTER_ID]
    return RunFacts(settings=chat_settings(config, face=options.face is not None),
                    features=tuple(features), stream_profile=config.capture.stream_profile,
                    profile_id=scene[0].manifest.resource_profile_id if scene else None,
                    model_set=None if options.scene is None else options.scene.model_set,
                    device_artifacts=options.device_artifacts is not None,
                    platform=read_platform() if platform is None else platform, code_identity=identity,
                    options=tuple(name for name in OPTION_NAMES if switched[name]),
                    notification_channels=len(config.notifications.channels),
                    face=None if options.face is None else chat_face_facts(
                        config, options.face,
                        admission_id=face_adapter[0].manifest.resource_profile_id if face_adapter else None))


def chat_face_facts(config: SentinelConfig, face: FaceOptions, *, admission_id: str | None) -> FaceFacts:
    """Beta.2 fix19: what this run's face workload is, for chat's decision: the stage, the identity rules and the
    retention rule as this run configures them, and every option that makes it another run than the plain one.
    Numbers and fixed labels; no identity, label or directory."""
    identity, route_b = config.identity, config.capture.stream_profile == STREAM_MAIN_SINGLE
    extras = {"comparison": face.comparison, "full_scale": face.detection == DETECTION_FULL_SCALE,
              "continuity": face.continuity, "tracking_diagnostic": face.tracking_diagnostic,
              "landmark_diagnostic": face.landmark_diagnostic, "shadow": face.shadow_dir is not None,
              "capture": face.capture_dir is not None, "capture_raw": face.capture_raw}
    return FaceFacts(
        validation_run=face.validation_run, admission_id=admission_id,
        detection=DETECTION_WINDOWS if route_b else face.detection,
        stage=pairs(WindowSettings(head_fraction=identity.head_fraction).numbers()) if route_b else (),
        thresholds=pairs({"match_threshold": identity.match_threshold, "margin": identity.margin,
                          "min_quality": identity.min_quality, "confirmations": identity.confirmations,
                          "vote_ttl_s": identity.vote_ttl_s, "face_interval_s": identity.face_interval_s,
                          "min_face_inside": identity.min_face_inside}),
        retention=(pairs(reported_numbers(identity.retention_policy(), identity.continuity_policy()))
                   if face.retention else ()),
        track_once=bool(face.retention and route_b),
        extras=tuple(sorted(name for name, on in extras.items() if on)),
        display_labels=len(identity.display_labels))


def chat_facts_record(facts: RunFacts) -> dict[str, Any]:
    """``facts`` as the starting line states them (fixed labels, numbers, checksums and the device's own names): what
    a chat qualification would have to name for this run (benchmarks/runner/chat_qualify.py reads it)."""
    return {"features": list(facts.features), "stream_profile": facts.stream_profile, "profile_id": facts.profile_id,
            "model_set": facts.model_set, "device_artifacts": facts.device_artifacts,
            "code_identity": facts.code_identity,
            "platform": {"device_model": facts.platform.device_model, "l4t": facts.platform.l4t,
                         "kernel": facts.platform.kernel},
            "options": list(facts.options), "notification_channels": facts.notification_channels,
            "face": None if facts.face is None else facts.face.record(),
            "settings": list(facts.settings)}  # the names of bound configuration values that were changed: [] in a setup


def _chat_statement(facts: RunFacts | None, decision: ChatDecision | None,
                    recorded: ChatDecision | None) -> dict[str, Any] | None:
    """What a run states of chat's decision, in its starting line and its status (fixed labels only): the decision's
    own summary; or, for a validation run (``decision`` None), that it is one, of which setup, and what this build
    records of that setup's approval (``recorded``: what the records say of the run, which admits nothing here):
    recorded, pending, or recorded for this build and not covering this run. None without chat."""
    if facts is None:
        return None
    if decision is not None:
        return decision.summary()
    summary = validation_summary(facts)
    if summary["profile"] is None:  # neither setup, or not exactly one: no approval could cover it, and none is
        return summary              # said to be pending for it (the difference it states says why)
    return {**summary, "approval": approval_of(recorded)}


def _weights_dir(backend: Any, requested: Path | None) -> Path:
    files = getattr(backend, "weight_files", None)
    if files:
        return Path(next(iter(files.values()))).parent
    from .identity.legacy_deepface import default_weights_dir

    return default_weights_dir() if requested is None else Path(requested)


def _experiment_options(face: FaceOptions, route_b: bool = False) -> None:
    """D91's refusals that need nothing opened: one experiment at a time, only in a validation run (on the substream
    with the full-scale detection candidate; on route B with its own head-window stage, the candidate refused there,
    and only the shadow comparison and the raw capture), never in the original gallery's directory, and a capture's
    consent date. A raw capture runs on route B only, the gallery capture on the substream only."""
    if face.capture_raw and face.capture_dir is None:
        raise StartupRefused("face_capture_raw_needs_directory: a raw capture needs its directory")
    if face.shadow_dir is None and face.capture_dir is None:
        return
    if face.shadow_dir is not None and face.capture_dir is not None:
        raise StartupRefused("face_experiment_one_kind: a capture and a shadow comparison are separate runs")
    if route_b:
        if not face.validation_run:
            raise StartupRefused("face_experiment_needs_validation: the enrollment experiment runs only in validation "
                                 "runs")
        if face.capture_dir is not None and not face.capture_raw:  # the multi-pose comparison needs only these two
            raise StartupRefused("face_capture_gallery_substream_only: on main_single only the raw capture and the "
                                 "shadow comparison run; the gallery capture runs with the full-scale candidate on the "
                                 "substream")
    else:
        if face.capture_raw:
            raise StartupRefused("face_capture_raw_route_b_only: the raw capture is for main_single validation runs")
        if not face.validation_run or face.detection != DETECTION_FULL_SCALE:
            raise StartupRefused("face_experiment_needs_candidate: the enrollment experiment runs only in validation "
                                 "runs with --face-full-scale-detection")
    directory = face.shadow_dir if face.shadow_dir is not None else face.capture_dir
    if same_directory(directory, face.identity_dir):
        raise StartupRefused("face_experiment_same_gallery: the working gallery is never the original's directory")
    if face.capture_dir is not None:
        try:
            check_consent_date(face.capture_consent_date)  # the gallery's own form, before the capture collects
        except ValueError:
            raise StartupRefused("face_capture_consent_date: the enrolled person's consent date (YYYY-MM-DD) is "
                                 "needed for a capture") from None


def _experiment(face: FaceOptions | None, gallery: GalleryDocument | None, devices: Devices,
                match_threshold: float) -> tuple[Shadow | None, ExperimentCapture | RawCapture | None]:
    """D91: the working gallery opened read only (shadow), or the capture prepared; refused, with nothing written,
    when the original has no identity or the working gallery does not fit (identity.experiment)."""
    if face is None or (face.shadow_dir is None and face.capture_dir is None):
        return None, None
    if gallery is None:
        raise StartupRefused("face_experiment_needs_enrollment: no usable original gallery to compare with")
    try:
        if face.shadow_dir is not None:
            return open_shadow(devices.identity_store(face.shadow_dir), face.secret, gallery), None
        if face.capture_raw:  # the multi-pose comparison's raw capture (route B; _experiment_options checked)
            return None, RawCapture(devices.identity_store(face.capture_dir), face.secret, gallery,
                                    str(face.capture_consent_date))
        return None, ExperimentCapture(devices.identity_store(face.capture_dir), face.secret, gallery,
                                       str(face.capture_consent_date), match_threshold)
    except ExperimentRefused as exc:
        raise StartupRefused(exc.label) from None


def open_gallery(store: Any, secret: Secret) -> tuple[GalleryDocument | None, str | None]:
    """(document, face problem): a missing or empty gallery or a pinned-field mismatch leaves face recognition
    unavailable (nothing to load). A sealing error (wrong passphrase, tampering, permissions) raises StartupRefused."""
    if not store.exists():
        return None, "no_identities_enrolled"
    try:
        document = store.load(secret)
    except VaultError as exc:
        raise StartupRefused(f"identity_gallery: {exc.label}") from None
    if not document.identities:
        return None, "no_identities_enrolled"
    field_name = static_difference(document.compatibility)
    if field_name is not None:
        return None, f"gallery_incompatible:{field_name}"
    return document, None


def assemble(
    config: SentinelConfig,
    options: RunOptions,
    devices: Devices,
    clock: Clock,
    *,
    profiles: Mapping[str, ResourceProfile] = RESOURCE_PROFILES,
    face_admissions: Mapping[str, FaceAdmission] = FACE_ADMISSIONS,
    chat_qualifications: Mapping[str, ChatQualification] | None = None,
    chat_platform: PlatformFacts | None = None,
) -> Assembly:
    """Check, open and load everything ``sentinel run`` needs, then build the runtime (not started).

    Beta.2 fix16: whether chat is admitted in this run is decided here, once (scene.chat_admission.decide), from
    what the run is (chat_run_facts) and the qualification records this build carries. ``chat_qualifications`` and
    ``chat_platform`` are for tests, as ``profiles`` is: ``sentinel run`` has no option, file or environment value
    that changes either, and None means the build's own registry and the device as it reports itself. A run started
    with ``--chat-validation`` is a validation run on any build (D77): no record admits anything in it; it only
    says which setup it is and whether an approval of that setup is recorded.

    Beta.2 fix19: the decision is for one of the build's two setups, by a record of that setup alone, and a run
    with face recognition states it like any other. It is made before anything loads, so it is confirmed once
    everything has (scene.chat_admission.confirm): a detector, a scene server or, in setup B, a face stage or an
    enrollment that is not the setup's takes the admission back, and chat is then unavailable and says why.

    Refusals (StartupRefused) happen before any model is loaded: a missing or
    invalid stream URL, a scene request without an accepted, matching combined
    profile (D46; checked before the database opens or llama-server starts), a
    database another process owns. ``profiles`` is the static registry; tests
    pass synthetic fixtures, and ``sentinel run`` has no option to change it. Model failures do not refuse: that component
    is unavailable, with its reason, and core monitoring runs without it. The one exception (session 80): a
    ``--tracking-diagnostic`` run refuses (``tracking_diagnostic_not_ready:<reason>``) when its detector cannot load
    with the diagnostic's hooks or the tracker's settings are not complete, since such a run exists for the diagnostic
    alone; the refusal is cleaned up like every other.

    Memory policies (D58, ``options.memory_policy``; the default does none of this), in the profiler's order:

    - THP ``workload_disabled``: this process's own THP_enabled must read 1 before anything starts (refused before
      the database opens). The scene server is spawned first and must keep the system setting; THP_enabled must
      read 1 in both processes once it is ready. Then, before the detector's load (its D27 cuInit and any model
      library), this process disables THP for itself (sentinel.memory_policy, verified three ways), and
      THP_enabled must read 0 here and 1 in the scene server.
    - Model-file release ``post_load``: each loaded component's files are released after RELEASE_SETTLE_S, the
      scene's before the THP disable and the detector's after its load, every call returning 0.

    A policy that cannot be established refuses startup, after its models were loaded; the scene server is then
    stopped and the database closed (nothing it started keeps running).
    """
    from .media.capture import CaptureWorker
    from .media.frames import FrameStamper

    policy = options.memory_policy
    thp_off = policy.thp == THP_WORKLOAD_DISABLED
    releasing = policy.model_file_release == RELEASE_POST_LOAD
    ops = devices.memory
    try:
        source = devices.capture_source(config.capture)  # the URL is checked before any model loads
    except SourceError as exc:
        raise StartupRefused(exc.reason) from None
    # Session 116, part 41: a device-artifacts record's engine must be the package's own export and the file given;
    # refused here, before anything opens or loads. Beta.2: a record identifies the detector engine for a run of the
    # detector and tracker alone (core monitoring: no face, no scene, no chat). Every optional feature on a record
    # is still an experimental validation run: face recognition only with --face-validation, scene analysis only in
    # such a run or with chat as a --chat-validation run. And never more than the record names: a record made for
    # core monitoring identifies no face weights, no llama.cpp build and no scene model, whatever is on the device.
    artifacts = options.device_artifacts
    if artifacts is not None:
        face_validation = options.face is not None and options.face.validation_run
        core_only = options.face is None and options.scene is None and not options.chat
        chat_validation = (options.face is None and options.scene is not None and options.chat
                           and options.chat_validation)
        if not (face_validation or core_only or chat_validation):
            raise StartupRefused("device_artifacts_needs_validation: a device-artifacts record identifies this "
                                 "device's own files for a run of the detector and tracker alone, for --face "
                                 "--face-validation runs, or for --scene --chat --chat-validation; it admits nothing")
        for feature, asked in ((FACE_FEATURE, options.face is not None), (CHAT_FEATURE, options.scene is not None)):
            problem = feature_problem(artifacts, feature) if asked else None
            if problem is not None:
                raise StartupRefused(f"device_artifacts_profile: {problem}")
        problem = device_engine_problem(options.engine, artifacts)
        if problem is not None:
            raise StartupRefused(f"device_artifacts_refused: {problem}")
    revision = None
    if options.scene is not None:
        if artifacts is None:  # the default path's own call, as it has always been made
            problem, revision = scene_admission(config, options.scene, profiles=profiles, policy=policy)
        else:
            problem, revision = scene_admission(config, options.scene, profiles=profiles, policy=policy,
                                                artifacts=artifacts)
        if problem is not None:
            raise StartupRefused(f"scene_not_admitted: {problem}")
    # Beta.2 fix16: chat's one decision. Beta.2 fix19: by a record of the run's own setup; a validation run is
    # admitted by none (chat_decision stays None, and CHAT_ADMISSION is what its chat service is given), and what
    # the records would say of it is kept only to state whether an approval of its setup is recorded.
    chat_facts = chat_run_facts(config, options, platform=chat_platform, profiles=profiles) if options.chat else None
    chat_recorded = (decide_chat(chat_facts, chat_qualifications, profiles, face_admissions)
                     if chat_facts is not None else None)
    chat_decision = None if options.chat_validation else chat_recorded
    gallery: GalleryDocument | None = None
    face_problem: str | None = None
    face_backend = None
    face_weights: Path | None = None
    # Route B (session 116, part 15): PROPOSED, so only in face validation runs until one passes on it
    route_b = config.capture.stream_profile == STREAM_MAIN_SINGLE
    if route_b and (options.face is None or not options.face.validation_run):
        raise StartupRefused("stream_profile_needs_validation: main_single is for --face --face-validation runs until a "
                             "validation run passes on it; the substream profile (sub) is the default and the rollback")
    if route_b and config.identity.min_face_inside < MIN_FACE_INSIDE_FOR_WINDOWS:
        raise StartupRefused("stream_profile_geometry: main_single's head-window margin covers every candidate face only "
                             f"for identity.min_face_inside >= {MIN_FACE_INSIDE_FOR_WINDOWS} (identity.window_stage)")
    if options.face is not None:
        if devices.face_backend is None or devices.identity_store is None:
            raise StartupRefused("face_not_admitted: no face backend on this runtime")
        if options.face.comparison and not options.face.validation_run:
            raise StartupRefused("face_comparison_needs_validation: --face-comparison is for --face-validation runs")
        candidate = options.face.detection == DETECTION_FULL_SCALE
        if options.face.detection not in (DETECTION_DEEPFACE, DETECTION_FULL_SCALE):
            raise StartupRefused(f"face_detection_unknown: {options.face.detection!r}")
        if candidate and not options.face.validation_run:
            raise StartupRefused("face_detection_needs_validation: the full-scale detection candidate is for "
                                 "--face-validation runs")
        if candidate and options.face.comparison:
            raise StartupRefused("face_detection_excludes_comparison: the full-scale detection candidate replaces the "
                                 "detection the comparison compares with")
        if options.face.continuity and not options.face.validation_run:  # D97: PROPOSED; never in another run
            raise StartupRefused("face_continuity_needs_validation: the continuity rule is for --face-validation runs")
        if options.face.continuity and (candidate or options.face.comparison or options.face.shadow_dir is not None
                                        or options.face.capture_dir is not None):
            raise StartupRefused("face_continuity_production_only: the continuity rule runs with production detection "
                                 "and no comparison or experiment")
        if options.face.tracking_diagnostic and not options.face.validation_run:
            raise StartupRefused("tracking_diagnostic_needs_validation: the tracking diagnostic is for "
                                 "--face-validation runs")
        if options.face.tracking_diagnostic and (candidate or options.face.comparison or options.face.continuity
                                                 or options.face.shadow_dir is not None
                                                 or options.face.capture_dir is not None):
            raise StartupRefused("tracking_diagnostic_plain_only: the tracking diagnostic runs with production "
                                 "detection and the plain identity rules: no candidate, comparison, experiment or "
                                 "continuity rule")
        if options.face.landmark_diagnostic and not options.face.validation_run:
            raise StartupRefused("landmark_diagnostic_needs_validation: the landmark diagnostic is for "
                                 "--face-validation runs")
        if options.face.landmark_diagnostic and (candidate or options.face.comparison or options.face.continuity
                                                 or options.face.tracking_diagnostic
                                                 or options.face.shadow_dir is not None
                                                 or options.face.capture_dir is not None):
            raise StartupRefused("landmark_diagnostic_plain_only: the landmark diagnostic runs with production "
                                 "detection and the plain identity rules: no candidate, comparison, experiment, "
                                 "continuity rule or tracking diagnostic")
        if options.face.retention and not options.face.validation_run:  # part 28: PROPOSED; never in another run
            raise StartupRefused("identity_retention_needs_validation: track retention is for --face-validation runs")
        if options.face.retention and (candidate or options.face.comparison or options.face.continuity
                                       or options.face.tracking_diagnostic or options.face.landmark_diagnostic
                                       or options.face.shadow_dir is not None or options.face.capture_dir is not None):
            raise StartupRefused("identity_retention_plain_only: track retention runs with the plain identity rules and "
                                 "no candidate, comparison, experiment, continuity rule or diagnostic")
        _experiment_options(options.face, route_b)  # D91: before anything loads
        if route_b and (candidate or options.face.comparison or options.face.continuity
                        or options.face.tracking_diagnostic or options.face.landmark_diagnostic):
            # D91's capture and shadow comparison run here on the head-window stage's own faces (validation runs).
            # Track retention (part 28) is not refused here: it is exactly the mode a validation run on the head-window
            # path asks for, and it changes no detection, threshold or confirmation (its continuity breaks drop votes as
            # D97's do); it is refused above with everything else that would change them.
            raise StartupRefused("stream_profile_plain_only: main_single runs its head-window face stage with the plain "
                                 "identity rules: no candidate, comparison, continuity rule or diagnostic")
        face_backend = devices.face_backend(options.face.weights_dir)
        if route_b and not hasattr(face_backend, "select_window_detection"):
            raise StartupRefused("stream_profile_unavailable: this face backend has no head-window face stage")
        if options.face.comparison and not hasattr(face_backend, "enable_comparison"):
            raise StartupRefused("face_comparison_unavailable: this face backend has no full-scale comparison")
        if candidate and not hasattr(face_backend, "select_full_scale_detection"):
            raise StartupRefused("face_detection_unavailable: this face backend has no full-scale detection candidate")
        if options.face.landmark_diagnostic and not (hasattr(face_backend, "enable_full_scale")
                                                     and hasattr(face_backend, "enable_landmarks")):
            raise StartupRefused("landmark_diagnostic_unavailable: this face backend has no native-scale landmark pass")
        face_weights = _weights_dir(face_backend, options.face.weights_dir)
        if artifacts is None:  # the default path's own call, as it has always been made
            problem = face_admission(config, options.face, profiles=profiles, admissions=face_admissions,
                                     policy=policy, weights_dir=face_weights)
        else:
            problem = face_admission(config, options.face, profiles=profiles, admissions=face_admissions,
                                     policy=policy, weights_dir=face_weights, artifacts=artifacts)
        if problem is not None:
            raise StartupRefused(f"face_not_admitted: {problem}")
        gallery_store = devices.identity_store(options.face.identity_dir)
        # Beta.2 E1: which gallery file is about to be read, taken first: a change between this and the read is then
        # found by the run's first step, never missed. A stand-in store without a fingerprint is read once, as before.
        gallery_fingerprint = getattr(gallery_store, "fingerprint", None)
        if gallery_fingerprint is not None:
            try:
                gallery_in_effect = gallery_fingerprint()
            except OSError:
                gallery_in_effect = UNREADABLE
        gallery, face_problem = open_gallery(gallery_store, options.face.secret)
        shadow, experiment_capture = _experiment(options.face, gallery, devices, config.identity.match_threshold)
    startup: dict[str, Any] = {"memory_policy": policy.labels()}
    if artifacts is not None:  # part 41: said in the run's own first line: files identified, nothing validated
        startup["device_artifacts"] = artifacts.startup_entry(scene=options.scene is not None,
                                                              face=options.face is not None)
    if thp_off:
        before_launch = {"runtime": ops.thp_enabled("self")}
        startup["thp_scope"] = {"before_launch": before_launch}
        if before_launch["runtime"] != 1:  # a scene server would inherit it, and it would not be this policy's state
            raise StartupRefused("thp_enabled_not_1_before_launch")
    try:
        database = Database.open(options.data_dir / DATABASE_NAME)
    except DatabaseError as exc:
        raise StartupRefused(f"database: {exc}") from None
    except write_health.STORAGE_ERRORS as exc:  # R6: a read-only or full volume, a folder it may not write; by cause
        raise StartupRefused(f"database_unusable:{write_health.cause_of(exc)}") from None
    if database.upgrade is not None:  # beta.2 E16, only then: an earlier build's database, and where its copy is
        startup["database_upgrade"] = database.upgrade.report()
    server = None
    store = None
    queue = None
    try:
        # Beta.2 S9: the durable queue beside this run's database (its writer lock is held). A file there that is not
        # this run's usable queue is left as it is, and the run keeps waiting observations in memory only, saying so.
        queue_problem = None
        try:
            queue = ObservationSpool.open(options.data_dir / SPOOL_NAME, run=run_of(options.data_dir), clock=clock,
                                          policy=options.queue_policy, statvfs=devices.volume,
                                          parameters=recovery.service_parameters(config),
                                          store_holds=lambda observation_id: _stored(database, observation_id))
        except SpoolUnusable as exc:
            queue_problem = exc.label
        startup["observation_queue"] = {"state": "unavailable" if queue is None else "open", "problem": queue_problem,
                                        "found_at_start": 0 if queue is None else queue.found_at_open,
                                        "earlier_runs": None}
        snapshots = None
        if options.snapshots is not None:  # D70: checked before any model loads
            store = SnapshotStore(database, options.data_dir / SNAPSHOT_DIR, clock, options.snapshots,
                                  encode=devices.encode)
            try:
                startup["snapshots"] = {**store.open(), "policy": options.snapshots.describe()}
            except SnapshotDirectoryError as exc:
                raise StartupRefused(f"snapshots: {exc.label}") from None
            snapshots = SnapshotWriter(store, clock)
        notifiers, notifier_problems = devices.notifiers(config.notifications)
        incidents = IncidentService(database, clock, incidents=config.incidents, notifications=config.notifications)
        outbox = OutboxLoop(OutboxWorker(database, clock, notifiers, config.notifications))

        scene = None
        scene_problem = None
        scene_loaded: tuple[str | None, bool] = (None, False)  # beta.2 fix19: its layers and vision encoder, once ready
        # Session 115: the set scene_admission checked; scene and chat requests carry its model's name. Which model a
        # run used reaches its evidence through the manifest's model_revision (the producer revision), not this line.
        scene_set = None if options.scene is None else scene_model_set(options.scene.model_set)
        if options.scene is not None and scene_set is not None:
            scene_problem, memory = memfree_problem(devices.meminfo, options.scene.min_free_bytes)
            startup["scene_memory_before"] = memory
            if scene_problem is None:
                scene_options = dataclasses.replace(options.scene, require_system_thp=True) if thp_off else options.scene
                server = devices.scene_server(scene_options, config.scene_server.port)
                status = server.start(options.scene.ready_timeout_s)
                startup["scene_server"] = {"state": status.state.value, "problem": status.problem,
                                           "layers": status.layers, "vision_on_gpu": status.vision_on_gpu}
                if status.state.value == "ready":
                    if thp_off:
                        ready = {"runtime": ops.thp_enabled("self"),
                                 "scene_server": ops.thp_enabled(getattr(server, "pid", None))}
                        startup["thp_scope"]["llama_ready"] = ready
                        if ready != {"runtime": 1, "scene_server": 1}:
                            raise StartupRefused("thp_scope_not_verified:llama_ready")
                    if releasing:  # D58: after the server's load and settle, before the THP disable
                        startup["releases"] = {"scene": post_load_release(
                            ops, "scene", {"llm": options.scene.model, "mmproj": options.scene.mmproj})}
                    images = RecentImages()
                    run_job = devices.scene_request(config.scene_server.port, config.scene_server.request_timeout_s,
                                                    scene_set)  # its request name and template arguments
                    # The lane's interval gives chat's questions their windows before the next periodic job (session 114).
                    analyzer = ThreadedSceneAnalyzer(run_job, images, revision=revision or "unknown",
                                                     periodic_interval_s=config.scene.interval_s)
                    scene = SceneRuntime(analyzer, images, server)
                    scene_loaded = (status.layers, status.vision_on_gpu is True)
                else:
                    scene_problem = f"server_{status.state.value}:{status.problem}"
                    server = None

        if thp_off:  # D58: after any scene server was spawned; before cuInit and any model library (backend.load)
            record = ops.disable_thp()
            startup["thp_disable"] = {key: record.get(key) for key in (
                "t_mono", "model_modules_loaded", "set_rc", "set_errno", "get_value", "thp_enabled",
                "anon_huge_pages_bytes", "verified", "reason")}
            if record.get("verified") is not True:
                raise StartupRefused(f"thp_disable_not_verified:{record.get('reason')}")
            verified = {"runtime": ops.thp_enabled("self"),
                        **({"scene_server": ops.thp_enabled(getattr(server, "pid", None))} if server is not None else {})}
            startup["thp_scope"]["workload_verified"] = verified
            if verified["runtime"] != 0 or verified.get("scene_server", 1) != 1:
                raise StartupRefused("thp_scope_not_verified:workload_verified")

        tracker = None
        detector_problem, memory = memfree_problem(devices.meminfo, options.min_free_bytes)
        startup["detector_memory_before"] = memory
        tracking = DiagnosticBounds() if options.face is not None and options.face.tracking_diagnostic else None
        tracking_settings = None
        if tracking is not None and detector_problem is not None:  # session 80: no detector, no diagnostic, no run
            raise StartupRefused(f"tracking_diagnostic_not_ready:{detector_problem}")
        if detector_problem is None:
            if artifacts is None:
                backend = devices.tracker_backend(options.engine)
            else:  # part 41: the detector's own pin is then the recorded engine's SHA-256, checked again at its load
                backend = devices.tracker_backend(options.engine,
                                                  expected_sha256=artifacts.files["detector_engine"].sha256)
            if tracking is not None:  # before load(): the backend verifies what it reads while loading
                if not callable(getattr(backend, "enable_diagnostic", None)):
                    raise StartupRefused("tracking_diagnostic_unavailable: this detector backend has no diagnostic")
                backend.enable_diagnostic(tracking.shadow_conf)
            try:
                backend.load()  # the D27 guard and the engine pin run first
            except TrackerError as exc:
                detector_problem = exc.label + (f" ({exc.error_type})" if exc.error_type else "")
                if tracking is not None:  # session 80: a diagnostic run never starts without its detector and hooks
                    raise StartupRefused(f"tracking_diagnostic_not_ready:{detector_problem}") from None
            else:
                if tracking is not None:  # the marker must carry the tracker's settings, complete, before T0
                    tracking_settings = backend.diagnostic_settings()
                    problem = settings_problem(tracking_settings)
                    if problem is not None:
                        raise StartupRefused(f"tracking_diagnostic_not_ready:{problem}")
                tracker = PersonTracker(backend, diagnostics=tracking is not None)
                if releasing:  # D58: after the detector's load and settle
                    startup.setdefault("releases", {})["detector"] = post_load_release(
                        ops, "detector", {"engine": options.engine})
        startup["detector_problem"] = detector_problem
        startup["scene_problem"] = scene_problem
        startup["notifier_problems"] = notifier_problems

        face = None
        if options.face is not None:
            startup["face"] = {"validation_run": options.face.validation_run,
                               "identities_enrolled": 0 if gallery is None else len(gallery.identities),
                               **({"comparison": True} if options.face.comparison else {}),
                               **({"detection": DETECTION_FULL_SCALE}
                                  if options.face.detection == DETECTION_FULL_SCALE else {}),
                               # route B: the head-window stage and its settings (a reader of the substream's runs
                               # refuses it, never reads it as that path's evidence)
                               **({"detection": DETECTION_WINDOWS,
                                   "stage": WindowSettings(head_fraction=config.identity.head_fraction).numbers()}
                                  if route_b else {}),
                               **({"shadow": True} if options.face.shadow_dir is not None else {}),
                               # route B: which working gallery is compared (a digest of its prototypes, never a value),
                               # so the multi-pose reading can tie the run to the frozen candidate
                               **({"shadow_digest": shadow.digest, "lives": True}
                                  if route_b and shadow is not None else {}),
                               **({"capture": True} if options.face.capture_dir is not None else {}),
                               **({"capture_raw": True} if options.face.capture_raw else {}),
                               **({"continuity": config.identity.continuity_policy().numbers()}
                                  if options.face.continuity else {}),
                               # session 79: the marker that keeps such a run out of F2's reading, with the bounds
                               # and the tracker's settings as the loaded objects hold them
                               **({"tracking_diagnostic": {**tracking.numbers(), "tracker": tracking_settings}}
                                  if tracking is not None else {}),
                               # session 90: the marker that keeps such a run out of F2's reading, with its pinned values
                               **({"landmark_diagnostic": landmark_marker()}
                                  if options.face.landmark_diagnostic else {})}
            if options.face.retention:  # part 28: at the top level, so the guard's exact comparisons of the face entry
                # (FACE_CHAT_FACE, WINDOWS_FACE) still hold; every reading that must refuse a non-plain run reads this
                # marker in the runtime's own starting line (benchmarks/runner/face_check.read_records)
                startup["identity_retention"] = reported_numbers(config.identity.retention_policy(),
                                                                 config.identity.continuity_policy())
                if route_b:
                    # Beta.2 owner trial: on the main stream the name follows the confirmed, measured track and the
                    # marker's time bound (max_since_match_s) is not in force. The run's own record says so, beside
                    # the marker (which stays exact: the launcher's admission check compares it).
                    startup["identity_track_once"] = True
            if face_problem is None and gallery is not None:
                face_problem, memory = memfree_problem(devices.meminfo, options.face.min_free_bytes)
                startup["face_memory_before"] = memory
            if face_problem is None and gallery is not None:
                if options.face.detection == DETECTION_FULL_SCALE:  # D88: assemble() refuses it outside validation
                    face_backend.select_full_scale_detection()  # replaces the detection; no D86 pass repeats it
                elif route_b:  # the head windows replace the whole-picture path; D86's whole-frame pass never runs
                    face_backend.select_window_detection()
                elif options.face.validation_run and hasattr(face_backend, "enable_full_scale"):
                    face_backend.enable_full_scale()  # D86: the diagnostic full-scale pass, validation runs only
                    if options.face.landmark_diagnostic:  # session 90: assemble() refused it anywhere else
                        face_backend.enable_landmarks()
                if options.face.comparison:  # D87: assemble() refuses it outside a validation run
                    face_backend.enable_comparison()
                try:
                    face_backend.load()  # the weights' SHA-256, the CPU pin and the DeepFace version first
                except FaceBackendError as exc:
                    face_problem = exc.label + (f" ({exc.error_type})" if exc.error_type else "")
                else:
                    difference = face_backend.compatibility().first_difference(gallery.compatibility)
                    if difference is not None:
                        face_problem = f"gallery_incompatible:{difference}"
                    elif releasing:  # D58: after the face model's load and settle, as the profile released it
                        startup.setdefault("releases", {})["face"] = post_load_release(
                            ops, "face", face_backend.weight_files)
            if face_problem is None and gallery is not None:
                backend = face_backend
                comparator = None
                if options.face.comparison:
                    comparator = FullScaleComparator(
                        lambda frame, image, row: backend.embed_full_scale(frame.native_width, frame.native_height,
                                                                           image, row),
                        AssociationGeometry(config.identity.head_fraction, config.identity.min_face_inside),
                        ComparisonPolicy(max_frame_age_ns=config.identity.face_result_max_age_ns))
                windows = (WindowSettings(head_fraction=config.identity.head_fraction,
                                          min_inside=config.identity.min_face_inside) if route_b else None)
                if windows is None:
                    worker = FaceWorker(
                        lambda frame, image: backend.faces(frame.key, frame.native_width, frame.native_height, image),
                        clock, interval_ns=config.identity.face_interval_ns,
                        pending_max_age_ns=config.identity.face_pending_max_age_ns, comparator=comparator)
                else:  # route B: the offer copies the frame's head windows only; the worker analyses those
                    resize, settings = devices.resize, windows
                    worker = FaceWorker(
                        lambda frame, images: backend.window_faces(frame.key, images),
                        clock, interval_ns=config.identity.face_interval_ns,
                        pending_max_age_ns=config.identity.face_pending_max_age_ns,
                        prepare=lambda frame, persons, image: prepare_windows(frame, persons, image, resize=resize,
                                                                               settings=settings))
                follower = None
                if gallery_fingerprint is not None:  # E1: the run follows the gallery; its loads check what startup did
                    def usable(document: GalleryDocument) -> str | None:
                        difference = (static_difference(document.compatibility)
                                      or backend.compatibility().first_difference(document.compatibility))
                        return None if difference is None else f"gallery_incompatible:{difference}"

                    follower = GalleryFollower(gallery_store, options.face.secret, gallery_in_effect, usable=usable,
                                               monotonic_ns=clock.monotonic_ns)
                face = FaceRuntime(worker, len(gallery.identities), options.face.validation_run,
                                   comparator is not None, options.face.detection, shadow, experiment_capture,
                                   config.identity.continuity_policy() if options.face.continuity else None,
                                   options.face.landmark_diagnostic, windows,
                                   lives=route_b and shadow is not None,
                                   retention=(replace(config.identity.retention_policy(), track_once=route_b)
                                              if options.face.retention else None),
                                   gallery=follower)
            startup["face_problem"] = face_problem

        slot = LatestFrame()
        capture = CaptureWorker(source, FrameStamper(config.camera.id, clock), slot, config.capture,
                                working=WorkingCopy(*WORKING_SIZE, devices.resize) if route_b else None)
        if route_b:  # only then, as every new output key (evidence profiles are strict)
            startup["stream"] = {
                "profile": config.capture.stream_profile, "decode_threads": config.capture.stream_decode_threads,
                "working": list(WORKING_SIZE), "resize": "area",
                # unchanged tracker settings that count processed frames: at a processed rate above the substream's
                # 15 fps they last proportionally less (the measured rate and durations: the status, capture.stream)
                "tracker_frame_counted": frame_counted_settings(tracker.confirm_detections, None)
                if tracker is not None else None}
        # Beta.2 S9: what earlier runs of this history left waiting is recorded into their own databases (bounded;
        # never fatal). Last of all: nothing below refuses the launch, so what was recorded is always said, in this
        # run's starting line and its status; a launch that is refused leaves those queues for one that starts.
        earlier = None
        if options.earlier_runs is not None:
            try:
                earlier = recovery.recover_earlier(options.earlier_runs, clock=clock)
            except Exception as exc:  # noqa: BLE001 - a launch never fails for an earlier run's records
                earlier = {"problem": f"recovery_failed:{type(exc).__name__}", "runs": [], "replayed": 0,
                           "duplicates": 0, "held": 0, "remaining": 0}
            startup["observation_queue"]["earlier_runs"] = earlier
        if chat_decision is not None and chat_decision.supported:
            # Beta.2 fix19: what was asked for is not what runs until it has loaded. The decision above read the
            # run's options and configuration; here it meets the detector, the scene server and the face workload
            # as they loaded, and an admission of a setup that did not load as itself is taken back.
            chat_decision = confirm_chat(chat_decision, LoadedFacts(
                detector=tracker is not None, scene_layers=scene_loaded[0] if scene is not None else None,
                vision_on_gpu=scene_loaded[1], face=face is not None,
                face_detection=(None if face is None else DETECTION_WINDOWS if face.windows is not None
                                else face.detection),
                track_once=face is not None and face.retention is not None and face.retention.track_once,
                identities=None if face is None else face.identities))
        runtime = DemoRuntime(
            config, clock, capture=capture, slot=slot, incidents=incidents, outbox=outbox,
            tracker=tracker, detector_problem=detector_problem, scene=scene, scene_problem=scene_problem,
            face=face, face_problem=face_problem, enrollment=None if gallery is None else gallery.enrollment(),
            notifier_problems=notifier_problems, live_preview=options.live_preview, encode=devices.encode,
            snapshots=snapshots, chat=options.chat, chat_validation=options.chat_validation,
            chat_admission=CHAT_ADMISSION if chat_decision is None else chat_decision.admission,
            chat_decision=_chat_statement(chat_facts, chat_decision, chat_recorded),
            chat_approval=chat_decision,
            feature_controls=options.feature_controls,
            zone_overlay=options.zone_overlay, zone_render=devices.zone_render,
            chat_run=(devices.chat_request(config.scene_server.port, config.scene_server.request_timeout_s,
                                           scene_set)  # the scene requests' set: one model for both
                      if options.chat and scene is not None and scene_set is not None
                      and devices.chat_request is not None else None),
            tracking_diagnostic=tracking,
            recording=write_health.monitor(database, clock),  # R6: the idle write check and the volume's headroom
            queue=queue, queue_problem=queue_problem, queue_recovery=earlier,  # beta.2 S9
        )
        if runtime.preview is not None:  # only when enabled, as every new output key (evidence profiles are strict)
            startup["live_preview"] = runtime.preview.bounds()
        if runtime.zone_overlay is not None:  # the zone diagnostic, only when on: the pictures are annotated
            startup["zone_overlay"] = runtime.zone_overlay.bounds()
        if runtime.chat is not None:
            startup["chat"] = runtime.chat.availability()
            if chat_facts is not None:
                # beta.2 fix16: what decided chat here (a validation run says that it is one), and what this run is,
                # as a qualification would have to name it. Beta.2 fix19: in a run with face recognition too (its
                # face workload among the facts), with the setup the run is
                startup["chat_admission"] = {
                    **(_chat_statement(chat_facts, chat_decision, chat_recorded) or {}),
                    "boot_id": clock.boot_id,  # which boot this run was: a record names its run's
                    "facts": chat_facts_record(chat_facts)}
        if runtime.controls is not None:  # D99: which features this run can pause and resume (never the key)
            startup["feature_controls"] = {name: runtime.controls.switchable(name) for name in FEATURES}
    except BaseException as exc:
        if server is not None:
            server.stop(10.0)
        if store is not None:
            store.close()
        if queue is not None:
            queue.close()  # what waits in it stays; an empty one leaves no file
        database.close()
        if "observation_queue" in startup:  # beta.2 S9: likewise what this start recorded for earlier runs
            exc.observation_queue = startup["observation_queue"]  # type: ignore[attr-defined]
        if "database_upgrade" in startup:  # beta.2 E16: the refusal or interruption carries it; the next start cannot
            exc.database_upgrade = startup["database_upgrade"]  # type: ignore[attr-defined]
        raise
    return Assembly(runtime, database, startup, queue)
