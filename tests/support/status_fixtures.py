"""Stand-ins for the status-page tests: a runtime whose report the test sets, a live view on a FakeClock, and an
incident database with deliveries and a snapshot. Synthetic data only: the pictures are small generated JPEGs, never
camera frames."""

from __future__ import annotations

import base64
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sentinel.alerts.outbox import DeliveryResult, DeliveryStatus, OutboxWorker
from sentinel.config import FreshnessConfig, IncidentsConfig, NotificationsConfig
from sentinel.contracts import PixelFormat
from sentinel.incidents.service import IncidentService
from sentinel.incidents.signals import IncidentSignal, SignalPhase
from sentinel.incidents.snapshots import SNAPSHOT_DIR, SnapshotJob, SnapshotStore
from sentinel.live_preview import LivePreview
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.media.jpeg import EncodedJpeg
from sentinel.media.recent import RecentFrames
from sentinel.rules.scene_hazard import Severity
from sentinel.storage.database import Database

# An 8×8 grey JPEG (OpenCV, quality 50), so the browser has a real picture to decode and show.
PICTURE = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBk"
    "eFxlZ2P/wAALCAAIAAgBAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEG"
    "E1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJ"
    "ipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/ACv/2Q=="
)


def face_row(track: int, state: str, *, basis: str | None = None, vote_age_ms: int | None = None,
             reason: str | None = None, epoch: int = 1, status: str = "confirmed", predicted: bool = False,
             measured_ms: int = 40) -> dict[str, Any]:
    """One person's recognition state as DemoRuntime._face_rows reports it (D95); synthetic values only."""
    return {"track_id": track, "stream_epoch": epoch, "track_status": status, "predicted": predicted,
            "last_measured_age_ms": measured_ms, "state": state, "basis": basis, "vote_age_ms": vote_age_ms,
            "reason": reason or {"known": "2 consistent matches", "unknown": "consistent faces matched nobody",
                                 "uncertain": "contradictory face evidence"}.get(state, "no face visible")}


class Runtime:
    """The runtime stand-in: how old its last update is, whether the page's requests are answered, and its state.
    ``faces`` (a list of face_row()s) turns face recognition on, as a validation run (D92, D95)."""

    def __init__(self, *, degraded: list[str] | None = None, faces: list[dict[str, Any]] | None = None,
                 video: str = "fresh", controls: Any = None) -> None:
        self.controls = controls  # D99: a FeatureControls; its waiting changes are applied when the status is read
        self.answering = threading.Event()
        self.answering.set()
        self.lag_s = 0.0
        self.degraded = list(degraded or [])
        self.faces = faces
        self.face_problem: str | None = None  # beta.2 E1: why recognition is unavailable (the enrollment changed)
        self.video = video
        self.unanswered = 0  # page requests that arrived while the runtime was not answering
        self.served = 0
        self.arrivals: list[float] = []  # time.monotonic() of every request for the runtime's status

    def snapshot(self) -> dict[str, Any]:
        self.arrivals.append(time.monotonic())
        if not self.answering.is_set():
            self.unanswered += 1
            self.answering.wait(60.0)
        self.served += 1
        updated = datetime.now(timezone.utc) - timedelta(seconds=self.lag_s)
        snapshot = {"runtime": {"state": "running", "camera_id": "cam-1", "updated_utc": updated.isoformat()},
                    "degraded": list(self.degraded),
                    "components": {"capture": {"state": "streaming", "stream_epoch": 1},
                                   "detector": {"state": "available", "problem": None}},
                    "live": {"video": self.video, "detector": "available", "face_recognition": "disabled",
                             "scene_analysis": "disabled", "occupancy": "occupied", "people": 1, "confirmed_people": 1}}
        if self.faces is not None:
            from sentinel import face_rows
            from sentinel.demo_runtime import BRIEF_FACE_KEYS

            faces = sorted(self.faces, key=face_rows.order)  # as DemoRuntime._face_rows: known people first (F2)
            state = "available" if self.face_problem is None else "unavailable"
            snapshot["components"]["face"] = {"state": state, "problem": self.face_problem, "validation_run": True,
                                              "identities_enrolled": 1,
                                              "policy": {"confirmations": 2, "vote_ttl_s": 30.0, "fresh_window_s": 3.0}}
            snapshot["live"].update({"face_recognition": state, "people": len(faces),
                                     "confirmed_people": sum(f["track_status"] == "confirmed" for f in faces),
                                     "published_utc": updated.isoformat(), "faces": faces[:8],
                                     "faces_more": [{k: f[k] for k in BRIEF_FACE_KEYS} for f in faces[8:]],
                                     "faces_not_shown": max(0, len(faces) - 8)})
        if self.controls is not None:  # D99: the stand-in's loop applies each waiting change, then reports it
            for change in self.controls.take():
                self.controls.done(change, "applied")
            items = {}
            for name in ("face", "scene", "chat", "live_view", "snapshots"):
                on, switchable = self.controls.requested(name), self.controls.switchable(name)
                items[name] = {"requested": "on" if on else "off", "switchable": switchable,
                               "actual": "running" if on else "off",
                               "why": "running" if on else "turned_off" if switchable else "not_started",
                               "problem": None, "validation": "pending_validation" if name == "face" else None}
            snapshot["features"] = {"accepting": True, "items": items, **self.controls.view()}
        return snapshot


class Camera:
    """A live view over a real FrameStamper and RecentFrames on a FakeClock; the encoder returns ``picture``."""

    def __init__(self, picture: bytes = PICTURE, size: tuple[int, int] = (8, 8),
                 native: tuple[int, int] = (640, 480)) -> None:
        self.native = native  # the camera's own picture size; ``size`` is that of the picture sent (maybe a scaled copy)
        self.clock = FakeClock()
        self.stamper = FrameStamper("cam-1", self.clock)
        self.frames = RecentFrames()
        self.picture, self.size = picture, size
        self.preview = LivePreview(self.frames, self.clock, FreshnessConfig(), lambda: self.stamper.current_stream,
                                   encode=lambda *_, **__: EncodedJpeg(self.picture, *self.size))
        self.stamper.connect()
        self.frame()

    def frame(self, dt: float = 1 / 15) -> None:
        self.clock.advance(dt)
        frame = self.stamper.stamp(native_width=self.native[0], native_height=self.native[1],
                                   pixel_format=PixelFormat.BGR)
        self.frames.put(frame, object())

    def run(self, interval_s: float = 0.25) -> threading.Event:
        """Live video: a new frame every ``interval_s``, the fake clock keeping pace; set the event to stop."""
        stop = threading.Event()

        def tick() -> None:
            while not stop.wait(interval_s):
                self.frame(interval_s)

        threading.Thread(target=tick, name="fake-camera", daemon=True).start()
        return stop


class _Notifier:
    channel = "telegram"

    def __init__(self, results: list[DeliveryResult]) -> None:
        self.results = results

    def send(self, message: Any) -> DeliveryResult:
        return self.results.pop(0) if self.results else DeliveryResult(DeliveryStatus.SENT, "sent", provider_message_id="1")


def incident_store(path: Path, *, count: int = 3, long_titles: bool = False, snapshot: bytes | None = PICTURE,
                   acknowledge: bool = True) -> list[str]:
    """A database at ``path`` (sentinel.db) with ``count`` incidents, one delivered and one failed alert, the first
    acknowledged, and (unless ``snapshot`` is None) a saved snapshot of the first. Returns the incident IDs, oldest first."""
    clock = FakeClock(utc=datetime.now(timezone.utc) - timedelta(minutes=5))
    db = Database.open(path)
    settings = NotificationsConfig(channels=["telegram"])
    service = IncidentService(db, clock, incidents=IncidentsConfig(), notifications=settings)
    worker = OutboxWorker(db, clock, {"telegram": _Notifier([
        DeliveryResult(DeliveryStatus.SENT, "sent", provider_message_id="7"),
        DeliveryResult(DeliveryStatus.PERMANENT, "HTTP 400 for https://api.telegram.org/bot<redacted>/sendMessage" + "x" * 80),
    ])}, settings)
    ids = []
    for n in range(count):
        clock.advance(11.0)
        zone = f"zone-{n}"
        title = ("Unbroken" + "x" * 112) if long_titles and n else f"Person in restricted zone {zone!r}"
        signal = IncidentSignal(
            observation_id=f"zone-{zone}.entered", episode_id=f"zone-{zone}", camera_id="cam-1",
            kind="zone.restricted_entry", phase=SignalPhase.ENTERED, zone_id=zone, rule_revision="rev1",
            severity=Severity.CRITICAL if n == 1 else Severity.WARNING, title=title, observed_utc=clock.utc_now(),
            boot_id="boot-1", observed_mono_ns=clock.monotonic_ns(),
            reason="track 3 stayed in the zone for 1.0 s (at least 1.0 s)" + (" " + "y" * 150 if long_titles else ""),
            payload="{}", notifiable=True)
        ids.append(service.record(signal).incident_id)
        worker.run_once(limit=1)
    if acknowledge:
        service.acknowledge(ids[0], actor="operator:maintainer", reason="seen on the dashboard")
    if snapshot is not None:
        stamper = FrameStamper("cam-1", clock)
        stamper.connect()
        frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
        store = SnapshotStore(db, path.parent / SNAPSHOT_DIR, clock, None,
                              encode=lambda *_, **__: EncodedJpeg(snapshot, 8, 8),
                              disk_usage=lambda _: SimpleNamespace(total=10**11, free=5 * 10**10))
        store.open()
        store.save(SnapshotJob(incident_id=ids[0], observation_id="zone-zone-0.entered", key=frame.key, frame=frame,
                               image=object(), missing=None))
        store.close()
    db.close()
    return ids
