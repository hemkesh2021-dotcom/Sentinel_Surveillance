"""D-1 `sentinel run`: the demo runtime wiring, with fake capture, detector, scene worker and notifier.

No camera, model, llama-server or Telegram is used. A real SQLite database,
IncidentService, OutboxWorker, EdgeCore, PersonTracker and ThreadedSceneAnalyzer
are wired as `sentinel run` wires them.
"""

from __future__ import annotations

import dataclasses
import gc
import json
import os
import random
import signal
import sqlite3
import threading
import time
import weakref
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sentinel.alerts.outbox import DeliveryResult, DeliveryStatus, OutboxWorker
from sentinel.cli import main
from sentinel.config import CaptureConfig, parse_config
from sentinel.contracts import PixelFormat, ResizeTransform
from sentinel.demo_runtime import (
    MAX_PENDING_SIGNALS,
    DemoRuntime,
    Devices,
    OutboxLoop,
    RunOptions,
    SceneOptions,
    SceneRuntime,
    StartupRefused,
    assemble,
    environment_notifiers,
)
from sentinel.incidents.service import IncidentService
from sentinel.incidents.snapshots import SnapshotPolicy, SnapshotStore, SnapshotWriter
from sentinel.incidents.signals import IncidentSignal, SignalPhase
from sentinel.jobs import OutcomeKind, WorkerOutcome
from sentinel.live_state import Capability, Occupancy, SceneStatus
from sentinel.media.capture import CapturedFrame, CaptureState, CaptureStatus, DecodedFrame, LatestFrame, SourceError
from sentinel.media.clock import FakeClock, SystemClock
from sentinel.media.frames import FrameStamper
from sentinel.media.jpeg import EncodedJpeg
from sentinel.rules.scene_hazard import Severity
from sentinel.rules.zones import ZoneObservation
from sentinel.scene.analyzer import RecentImages, ThreadedSceneAnalyzer
from sentinel.scene.chat import CHAT_ADMISSION, PICTURE_KEEP_S, ChatAdmission, ChatQuestion
from sentinel.scene.roi import PIN_KEEP_S
from sentinel.status_page import build_status, read_incident, read_store, render_incident_html
from sentinel.storage.database import Database
from sentinel.tracking.tracker import PersonTracker, RawTrack, TrackerError

T0 = datetime(2026, 10, 4, 6, 0, tzinfo=timezone.utc)
FRAME_S = 1 / 15
IMAGE = SimpleNamespace(shape=(480, 640, 3))
PERSON = [RawTrack(1, 100.0, 100.0, 200.0, 400.0, 0.9)]
FAKE_TOKEN = "123456789:FAKE-test-token-not-real"
FAKE_URL = "rtsp://admin:hunter2@192.0.2.10:554/cam/realmonitor?channel=1&subtype=1"
REPORT = json.dumps({"persons_visible": 1, "fire_or_smoke": False, "threat": "low", "observations": ["one person"],
                     "uncertainty": "low", "summary": "One person stands in the room."})
ZONE = {"zone_id": "yard", "rule": "restricted", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
        "min_duration_s": 0.2, "gap_tolerance_s": 1.0, "severity": "warning"}


def make_config(**sections: Any):
    data: dict[str, Any] = {"config_version": 1, "camera": {"id": "cam-1"}, "zones": [ZONE],
                            "notifications": {"channels": ["telegram"], "request_timeout_s": 0.2}}
    data.update(sections)
    return parse_config(data)


class FakeCapture:
    """The Capture protocol over a real FrameStamper and LatestFrame, driven by the test."""

    def __init__(self, clock: FakeClock, slot: LatestFrame) -> None:
        self.clock = clock
        self.slot = slot
        self.stamper = FrameStamper("cam-1", clock)
        self.connects = self.ends = 0
        self.started = False
        self.stop_timeouts: list[float] = []
        self.problem: str | None = None

    @property
    def connected(self):
        return self.stamper.current_stream

    def status(self) -> CaptureStatus:
        stream = self.connected
        return CaptureStatus(CaptureState.STREAMING if stream else CaptureState.WAITING, stream, 0,
                             self.connects, 0, self.ends, None if stream else 1.0, self.problem)

    def connect(self) -> None:
        self.stamper.connect()
        self.connects += 1

    def disconnect(self) -> None:
        self.stamper.disconnect()
        self.slot.discard()
        self.ends += 1
        self.problem = "no_frame"

    def publish(self, dt: float = FRAME_S, image: Any = None):
        self.clock.advance(dt)
        frame = self.stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
        self.slot.publish(CapturedFrame(frame, IMAGE if image is None else image))
        return frame

    def start(self) -> None:
        self.started = True

    def stop(self, timeout_s: float) -> bool:
        self.stop_timeouts.append(timeout_s)
        return True


class FakeBackend:
    def __init__(self) -> None:
        self.script: deque[object] = deque()
        self.calls = self.resets = self.loads = 0
        self.load_error: Exception | None = None

    def load(self) -> None:
        self.loads += 1
        if self.load_error is not None:
            raise self.load_error

    def track(self, image: object) -> list[RawTrack]:
        self.calls += 1
        item = self.script.popleft() if self.script else []
        if isinstance(item, Exception):
            raise item
        return list(item)  # type: ignore[call-overload]

    def reset(self) -> None:
        self.resets += 1


class FakeNotifier:
    channel = "telegram"

    def __init__(self, results: list[object] | None = None, *, block: threading.Event | None = None) -> None:
        self.results = deque(results or [])
        self.sent: list[Any] = []
        self.block = block

    def send(self, message):
        self.sent.append(message)
        if self.block is not None:
            self.block.wait(10)
        result = self.results.popleft() if self.results else DeliveryResult(
            DeliveryStatus.SENT, "sent", provider_message_id=str(len(self.sent)))
        if isinstance(result, Exception):
            raise result
        return result


class FlakyIncidents:
    """IncidentService that fails before (nothing stored) or after (stored, return lost) record()."""

    def __init__(self, inner: IncidentService, *, before: int = 0, after: int = 0) -> None:
        self.inner, self.before, self.after = inner, before, after

    def record(self, signal):
        if self.before:
            self.before -= 1
            raise sqlite3.OperationalError("database is locked")
        result = self.inner.record(signal)
        if self.after:
            self.after -= 1
            raise sqlite3.OperationalError("disk I/O error after commit")
        return result

    def annotate(self, evidence, applicability):
        return self.inner.annotate(evidence, applicability)


class Harness:
    def __init__(self, tmp_path: Path, *, config=None, notifier: FakeNotifier | None = None, tracker: bool = True,
                 detector_problem: str | None = None, scene: SceneRuntime | None = None,
                 scene_problem: str | None = None, notifier_problems: dict[str, str] | None = None,
                 flaky: dict[str, int] | None = None, live_preview: bool = False, picture_bytes: int = 0,
                 snapshots: bool = False, chat: bool = False, chat_run: Any = None,
                 chat_admission: ChatAdmission = CHAT_ADMISSION, chat_validation: bool = False,
                 pressure: Any = lambda: 2_000_000_000, feature_controls: bool = False, zone_overlay: bool = False,
                 zone_render: Any = None, recording: Any = None, queue: bool = False) -> None:
        self.clock = FakeClock(utc=T0)
        self.config = config or make_config()
        self.db = Database.open(tmp_path / "sentinel.db")
        # Beta.2 S9: the durable queue beside the database, as `sentinel run` opens it (off: bounded memory only, as
        # every test here that does not ask for it); the volume's free space is a given reading, never this machine's
        self.queue = None
        if queue:
            from sentinel.storage.spool import SPOOL_NAME, ObservationSpool, run_of

            self.queue = ObservationSpool.open(
                tmp_path / SPOOL_NAME, run=run_of(tmp_path), clock=self.clock,
                statvfs=lambda path: SimpleNamespace(f_bavail=10**7, f_blocks=2 * 10**7, f_frsize=4096, f_flag=0))
        self.slot = LatestFrame()
        self.capture = FakeCapture(self.clock, self.slot)
        self.backend = FakeBackend()
        self.notifier = notifier if notifier is not None else FakeNotifier()
        service = IncidentService(self.db, self.clock, incidents=self.config.incidents,
                                  notifications=self.config.notifications)
        self.incidents = FlakyIncidents(service, **flaky) if flaky else service
        notifiers = {} if notifier_problems else {"telegram": self.notifier}
        self.worker = OutboxWorker(self.db, self.clock, notifiers, self.config.notifications, rng=random.Random(7))
        self.outbox = OutboxLoop(self.worker, interval_s=0.05)
        self.writer = None
        if snapshots:
            store = SnapshotStore(self.db, tmp_path / "snapshots", self.clock, encode=label_encode,
                                  disk_usage=lambda path: SimpleNamespace(total=10**11, free=5 * 10**10))
            store.open()
            self.writer = SnapshotWriter(store, self.clock)
        self.runtime = DemoRuntime(
            self.config, self.clock, capture=self.capture, slot=self.slot, incidents=self.incidents,  # type: ignore[arg-type]
            outbox=self.outbox, tracker=PersonTracker(self.backend) if tracker else None,
            detector_problem=detector_problem, scene=scene, scene_problem=scene_problem,
            notifier_problems=notifier_problems, status_refresh_s=0.0, live_preview=live_preview,
            encode=lambda image, fmt, **kw: label_encode(image, fmt, picture_bytes=picture_bytes, **kw),
            snapshots=self.writer, chat=chat, chat_run=chat_run, chat_admission=chat_admission,
            chat_validation=chat_validation, pressure=pressure,  # never this machine's own memory
            feature_controls=feature_controls, zone_overlay=zone_overlay,
            **({"zone_render": zone_render} if zone_render is not None else {}),
            # R6: what `sentinel run` gives its runtime is write_health.monitor(database, clock); None: real outcomes only
            **({"recording": recording(self.db, self.clock)} if recording is not None else {}),
            **({"queue": self.queue} if self.queue is not None else {}),
        )
        self.capture.connect()

    def frame(self, persons: list[RawTrack] | Exception = PERSON, dt: float = FRAME_S, image: Any = None):
        self.backend.script.append(persons)
        frame = self.capture.publish(dt, image)
        self.runtime.step(timeout_s=0)
        return frame

    def idle(self, seconds: float) -> None:
        self.clock.advance(seconds)
        self.runtime.step(timeout_s=0)

    def until_incident(self, limit: int = 30) -> None:
        for _ in range(limit):
            self.frame()
            if self.outbox_rows():
                return
        raise AssertionError("no incident was opened")

    def rows(self, sql: str) -> list[tuple]:
        with self.db.read() as c:
            return c.execute(sql).fetchall()

    def outbox_rows(self) -> list[tuple]:
        return self.rows("SELECT incident_id, status, attempts, ambiguous FROM outbox ORDER BY outbox_id")

    def live(self) -> dict[str, Any]:
        return self.runtime.snapshot()["live"]


def label_encode(image: Any, pixel_format: PixelFormat, *, max_width: int, max_height: int, quality: int,
                 picture_bytes: int = 0, annotate: Any = None) -> EncodedJpeg:
    """A fake encoder: the JPEG's bytes name the image it was given (cv2 is never needed). With the zone diagnostic,
    it hands the image to the drawing first, as the device encoder hands its scaled copy."""
    if annotate is not None:
        image = annotate(image)
    label = getattr(image, "label", "image").encode()
    return EncodedJpeg(b"\xff\xd8" + label.ljust(max(0, picture_bytes - 4), b"\0") + b"\xff\xd9", 640, 480)


def wait_for(predicate, timeout_s: float = 3.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.005)


# ---------------------------------------------------------------- end to end


# The beta.2 rehearsal's doorway (r10, Run B, 2026-11-23): a small zone near the bottom of the picture.
DOORWAY = {"zone_id": "Doorway", "rule": "restricted",
           "polygon": [[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], [0.41, 0.967]], "min_duration_s": 1.0}


def standing(x: float, y: float) -> list[RawTrack]:
    """One person (tracker ID 1) whose box's bottom centre, the zone rule's point, is (x, y) of the 640 x 480 picture."""
    return [RawTrack(1, x * 640 - 20, y * 480 - 240, x * 640 + 20, y * 480, 0.9)]


class Drawn:
    """The zone diagnostic's drawer, without cv2: keeps the plan of each picture it is asked to draw."""

    def __init__(self) -> None:
        self.plans: list[Any] = []

    def __call__(self, image: Any, plan: Any) -> Any:
        self.plans.append(plan)
        return image


def diagnosed(tmp_path: Path, on: bool = True) -> tuple[Harness, Drawn]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    drawn = Drawn()
    harness = Harness(tmp_path, config=make_config(zones=[DOORWAY]), live_preview=True, zone_overlay=on,
                      zone_render=drawn)
    return harness, drawn


def line_of(lines: Any, start: str) -> str:
    [found] = [line for line in lines if line.startswith(start)]
    return found


def picture_plan(h: Harness, drawn: Drawn, frame: FrameRef) -> Any:
    """The live view's picture now: of ``frame``, the newest frame the rules decided on, drawn from its decisions."""
    view = h.runtime.preview.view(with_picture=True)
    assert view["picture"] is not None, view
    assert (view["picture"]["stream_epoch"], view["picture"]["frame_seq"]) == (frame.stream_epoch, frame.frame_seq)
    plan = drawn.plans[-1]
    assert plan.lines[0].endswith(f"frame {frame.stream_epoch}-{frame.frame_seq}  640x480")
    return plan


@pytest.mark.parametrize("feet", [0.98, 0.935])
def test_the_zone_diagnostic_draws_each_frame_s_own_decisions_and_changes_no_outcome(tmp_path, feet: float) -> None:
    """The doorway for 3 s, feet below the zone (y 0.98, as a box reaching the picture's bottom gives) or on its tiles
    (0.935). Every live-view picture is of the newest frame the rules decided on and shows that frame's decision at the
    rule's own point; the incidents are exactly a run's without the diagnostic: none, or one entry after 1.0 s."""
    outcomes = {}
    for on in (False, True):
        h, drawn = diagnosed(tmp_path / f"overlay-{on}", on)
        labels = []
        for _ in range(43):  # 3 s at 14 frames a second
            frame = h.frame(standing(0.45, feet), dt=0.07)
            if on:
                plan = picture_plan(h, drawn, frame)
                assert plan.points[0][0] == (288, int(feet * 480))  # the rule's point, in this picture's pixels
                labels.append(line_of(plan.lines, "#1 "))
        outcomes[on] = h.rows("SELECT kind, zone_id, status FROM incidents")
        preview = h.runtime.snapshot()["components"]["preview"]
        if not on:
            assert h.runtime.zone_overlay is None and "zone_overlay" not in preview
            continue
        counts = preview["zone_overlay"]["decisions"]
        assert labels[0].endswith("not counted: track not confirmed (foot "
                                  + ("out of Doorway)" if feet > 0.96 else "in Doorway)"))
        if feet > 0.96:
            assert all(line.endswith("OUT of Doorway") for line in labels[1:]) and counts == {"not_confirmed": 1,
                                                                                            "outside": 42}
        else:
            entered = [line for line in labels if "ENTERED Doorway after 1.05 s" in line]
            assert len(entered) == 1 and labels.index(entered[0]) == 16 and counts["entered"] == 1
            assert "IN Doorway: dwell 0.70 of 1.00 s" in labels[11]
    assert outcomes[True] == outcomes[False] == ([] if feet > 0.96 else [("zone.restricted_entry", "Doorway", "open")])


def test_the_zone_diagnostic_shows_an_interruption_kept_or_reset(tmp_path) -> None:
    """Unseen for 0.49 s during the dwell (under the 1.0 s gap tolerance): every picture meanwhile says the dwell is
    kept (0.35 s: the first detection was tentative, not counted), and the entry comes once, across the interruption.
    Unseen for 1.26 s: the picture when the track expires says the dwell was reset, and the return starts it again."""
    h, drawn = diagnosed(tmp_path / "short")
    for _ in range(7):
        h.frame(standing(0.45, 0.935), dt=0.07)
    for _ in range(7):
        frame = h.frame([], dt=0.07)
        assert "not detected on this frame: dwell 0.35 s kept" in line_of(picture_plan(h, drawn, frame).lines, "#1 ")
    for _ in range(10):
        h.frame(standing(0.45, 0.935), dt=0.07)
    assert len(h.rows("SELECT incident_id FROM incidents")) == 1
    h, drawn = diagnosed(tmp_path / "long")
    for _ in range(7):
        h.frame(standing(0.45, 0.935), dt=0.07)
    texts = []
    for _ in range(18):
        frame = h.frame([], dt=0.07)
        lines = picture_plan(h, drawn, frame).lines
        texts += [line for line in lines if line.startswith("#")]  # this frame's own decisions
    assert sum("dwell RESET in Doorway after 0.35 s: track expired" in text for text in texts) == 1
    assert "dwell RESET in Doorway after 0.35 s: track expired" in line_of(lines, "recent (")  # and still listed
    for _ in range(4):
        frame = h.frame(standing(0.45, 0.935), dt=0.07)
    assert "IN Doorway: dwell" in line_of(picture_plan(h, drawn, frame).lines, "#1 ")  # counted again
    assert h.rows("SELECT incident_id FROM incidents") == []  # 0.35 s, then 0.14 s: no entry yet
    assert h.runtime.snapshot()["components"]["preview"]["zone_overlay"]["decisions"]["reset"] == 1


def test_the_live_view_takes_a_frame_only_once_its_zone_decisions_are_recorded(tmp_path) -> None:
    """With the diagnostic, the live view's frames come from a holder the loop fills after a frame's decisions are
    recorded: an encode made while the next frame is being inferred (as the encoder thread does) finds the previous
    frame, decided, never one without decisions (zone_overlay_missing). Without the diagnostic the live view keeps
    taking each frame before inference, as before."""
    h, drawn = diagnosed(tmp_path / "on")
    outcomes: list[str] = []
    track = h.backend.track

    def track_and_encode(image: Any) -> Any:
        outcomes.append(h.runtime.preview.encode_newest())  # the encoder thread's step, during inference
        return track(image)

    h.backend.track = track_and_encode  # type: ignore[method-assign]
    for _ in range(10):
        h.frame(standing(0.45, 0.935), dt=0.07)
    assert outcomes[0] == "no_frame" and set(outcomes[1:]) == {"encoded"}, outcomes
    assert h.runtime.preview.summary()["problem"] is None and len(drawn.plans) == 9
    assert h.runtime.preview._frames is h.runtime.zone_overlay.frames  # type: ignore[union-attr]
    plain, _ = diagnosed(tmp_path / "off", on=False)
    assert plain.runtime.preview._frames is plain.runtime._recent


@pytest.mark.parametrize("diagnostic", [False, True])
def test_the_zone_view_holds_each_processed_frame_s_people_with_the_point_the_rule_tested(tmp_path, diagnostic) -> None:
    """Beta.2 S3: for the dashboard's own drawing, the runtime keeps, per frame the tracker processed, the people it
    published and, for each, the point each zone's rule tests and whether it is in the zone: the rule's own numbers
    (with the diagnostic on, its drawing of the same frame has the same point and the same verdict). A frame that was
    not processed has none of its own. Nothing else of the run changes: the same incidents with or without a reader."""
    h, drawn = diagnosed(tmp_path, on=diagnostic)
    view = h.runtime.zone_view
    assert [zone["zone_id"] for zone in view.saved()] == ["Doorway"] and view.marks() is None
    seen = []
    for index in range(22):  # 1.26 s on the doorway's tiles (an entry after 1.0 s), then the feet below it
        feet = (0.45, 0.935) if index < 18 else (0.45, 0.98)
        frame = h.frame(standing(*feet), dt=0.07)
        marks = view.marks(frame)
        assert marks["own"] is True and marks["frame"] == f"{frame.stream_epoch}-{frame.frame_seq}"
        [person] = marks["people"]
        [tested] = person["zones"]
        assert tested["zone_id"] == "Doorway" and tested["point"] == person["foot"]
        assert tested["point"][0] == pytest.approx(0.45) and tested["point"][1] == pytest.approx(feet[1])
        assert tested["inside"] is (index < 18) and person["counted"] is (index > 0)  # tentative on its first frame
        seen.append(tested["inside"])
        if diagnostic:  # the diagnostic's picture of the same frame: the same point, in the picture's pixels
            plan = picture_plan(h, drawn, frame)
            assert plan.points[0][0] == (int(tested["point"][0] * 640), int(tested["point"][1] * 480))
            assert ("OUT of Doorway" in line_of(plan.lines, "#1 ")) is (index >= 18)
    assert seen == [True] * 18 + [False] * 4
    assert h.rows("SELECT kind, zone_id, status FROM incidents") == [("zone.restricted_entry", "Doorway", "open")]
    # a frame the tracker failed on is not a frame with people: a picture of it gets the last result, named as earlier
    failed = h.frame(RuntimeError("inference failed"), dt=0.07)
    marks = view.marks(failed)
    assert marks["own"] is False and marks["frame"] == f"{frame.stream_epoch}-{frame.frame_seq}" and marks["lag_ms"] == 70
    assert "zone_view" not in json.dumps(h.runtime.snapshot())  # the status document is as it was


def test_a_person_in_a_zone_opens_one_incident_and_one_alert_is_delivered(tmp_path) -> None:
    h = Harness(tmp_path)
    h.until_incident()
    for _ in range(20):  # the person stays: same episode, no new incident or alert
        h.frame()
    rows = h.outbox_rows()
    assert len(rows) == 1 and rows[0][1:] == ("pending", 0, 0)
    assert h.live()["occupancy"] == "occupied"
    assert h.worker.run_once() == [(1, "sent")]
    assert h.worker.run_once() == []  # nothing is sent twice
    assert h.outbox_rows()[0][1:] == ("sent", 1, 0)
    (message,) = h.notifier.sent
    assert rows[0][0] in message.text
    assert h.rows("SELECT count(*) FROM incidents") == [(1,)]
    records = h.runtime.snapshot()["records"]
    assert records["record_created"] == 1


def test_nobody_on_fresh_video_reads_empty_and_creates_nothing(tmp_path) -> None:
    h = Harness(tmp_path)
    for _ in range(10):
        h.frame([])
    assert h.live()["occupancy"] == Occupancy.EMPTY.value
    assert h.outbox_rows() == []
    assert h.runtime.snapshot()["degraded"] == []


# ---------------------------------------------------------------- zone entries on the overview (beta.2 analytics)


def overview_case(h: Harness, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """The one case as the dashboard's overview states it: the runtime's status first, then the database (the status
    page's own order)."""
    snapshot = h.runtime.snapshot() if snapshot is None else snapshot
    status = build_status(snapshot, read_store(h.db.path, presence=snapshot.get("zone_presence")), h.clock.utc_now())
    assert "zone_presence" not in status  # the rules' presence facts are not part of the status document
    [case] = status["incidents"]["recent"]
    return case


def test_the_overview_follows_an_entry_from_the_rule_firing_to_the_departure(tmp_path) -> None:
    """A person stands in the doorway and walks out. The case is on the overview, at the zone's own severity, from the
    step that recorded the entry, as "in the zone now" with its measured time so far; the time grows while they stay;
    when they are measured outside it, the same entry says how long they were in the zone and that they left. One
    entry throughout, and no call for review at any moment."""
    h = Harness(tmp_path, config=make_config(zones=[{**DOORWAY, "severity": "critical"}]))
    before_entry = h.runtime.snapshot()
    states = []
    for _ in range(20):  # 1.4 s at about 14 frames a second
        h.frame(standing(0.45, 0.935), dt=0.07)
        if h.rows("SELECT 1 FROM incidents"):
            states.append(overview_case(h))
    first = states[0]
    assert (first["severity"], first["status"], first["zone_id"]) == ("critical", "open", "Doorway")
    assert first["entries"]["episodes"] == 1 and first["entries"]["review"] is None
    [entry] = first["entries"]["shown"]
    assert (entry["state"], entry["cause"], entry["unseen_ms"]) == ("present", None, 0)  # measured on this frame
    assert 1000 <= entry["dwell_ms"] < 1100
    dwells = [state["entries"]["shown"][0]["dwell_ms"] for state in states]
    assert dwells == sorted(dwells) and dwells[-1] - dwells[0] == 70 * (len(states) - 1)  # measured, frame by frame
    assert all(state["entries"]["shown"][0]["state"] == "present" for state in states)
    # a page that pairs an older status (from before the entry) with the database of now claims nothing more than
    # that no departure is recorded yet: never "in the zone" from a guess, never an unknown departure
    stale = overview_case(h, before_entry)["entries"]
    assert (stale["shown"][0]["state"], stale["review"]) == ("no_end_yet", None)
    stepping_out = []
    # steps out of the doorway, away from the camera, and stands there: measured clear of the zone (0.06 of the
    # picture from its edge) for longer than the gap tolerance, the box a step from where it was (a box that changed
    # place across the picture between two frames, as this scene had it, is a jump and proves no departure)
    for _ in range(20):
        h.frame(standing(0.45, 0.85), dt=0.07)
        stepping_out.append(overview_case(h)["entries"]["shown"][0])
    held = [entry for entry in stepping_out if entry["state"] == "present"]  # kept for the gap tolerance, and it says
    assert [entry["unseen_ms"] for entry in held] == [70 * n for n in range(1, len(held) + 1)] and len(held) == 14
    assert {entry["dwell_ms"] for entry in held} == {dwells[-1]}  # no time in the zone is added while outside it
    left = overview_case(h)
    assert left["entries"]["episodes"] == 1 and left["entries"]["review"] is None
    [entry] = left["entries"]["shown"]
    assert (entry["state"], entry["cause"], entry["dwell_ms"]) == ("left", None, dwells[-1])
    assert h.runtime.snapshot()["zone_presence"]["present"] == {}
    assert h.rows("SELECT phase, reason FROM incident_evidence ORDER BY evidence_seq")[1] == (
        "ended", "presence in zone 'Doorway' ended: left the zone")
    assert len(h.outbox_rows()) == 1  # the existing policy: one alert for the case, none for its end


def test_an_end_that_is_still_waiting_to_be_recorded_is_not_an_unknown_departure(tmp_path) -> None:
    """The database refuses writes for a moment just as the person leaves: the rule no longer holds the presence and
    its end is not stored yet. The overview keeps "no departure recorded yet" (the runtime says an observation is
    waiting) and calls for no review; once the end is recorded it says the person left."""
    h = Harness(tmp_path, config=make_config(zones=[DOORWAY]), flaky={"before": 0})
    for _ in range(20):
        h.frame(standing(0.45, 0.935), dt=0.07)
    assert overview_case(h)["entries"]["shown"][0]["state"] == "present"
    h.incidents.before = 1000  # every write fails from here
    seen = []
    for _ in range(20):
        h.frame(standing(0.45, 0.85), dt=0.07)  # a step out of the doorway, as in the test above
        seen.append(overview_case(h)["entries"])
    waiting = h.runtime.snapshot()
    assert waiting["zone_presence"]["present"] == {} and waiting["zone_presence"]["unrecorded"] == 1
    assert waiting["components"]["incidents"]["pending_signals"] == 1
    assert {entries["shown"][0]["state"] for entries in seen} == {"present", "no_end_yet"}
    assert all(entries["review"] is None for entries in seen)
    h.incidents.before = 0
    h.idle(2.0)  # past the retry delay: the waiting end is recorded
    assert overview_case(h)["entries"]["shown"][0]["state"] == "left"


def test_a_video_stall_during_a_visit_leaves_the_departure_unknown_and_asks(tmp_path) -> None:
    """Coverage is lost while a person is in the doorway: no frame arrives any more. Their track ends when it expires,
    recorded as a stall, not as a detector that lost them. The entry stays with its measured time as a lower bound,
    the overview says the departure was not observed because video was lost, and the open case asks whether they
    left."""
    h = Harness(tmp_path, config=make_config(zones=[DOORWAY]))
    for _ in range(30):  # 2.1 s in the zone
        h.frame(standing(0.45, 0.935), dt=0.07)
    measured = overview_case(h)["entries"]["shown"][0]
    assert measured["state"] == "present"
    for _ in range(8):  # 2 s without a frame
        h.idle(0.25)
    case = overview_case(h)
    [entry] = case["entries"]["shown"]
    assert (entry["state"], entry["cause"], entry["dwell_ms"]) == ("departure_unknown", "video_lost", measured["dwell_ms"])
    assert case["entries"]["review"] == {"question": "departure_unknown", "entries": 1, "cause": "video_lost",
                                         "last_in_zone_utc": entry["last_in_zone_utc"]}
    assert h.rows("SELECT reason FROM incident_evidence WHERE phase = 'ended'") == [
        ("presence in zone 'Doorway' ended: no frame arrived after its last detection (video stalled)",)]
    assert len(h.outbox_rows()) == 1  # nothing more is notified for the unknown departure


def test_the_runtime_reports_what_its_video_covered_whether_or_not_anyone_was_there(tmp_path) -> None:
    """Beta.2 doorway batch (zero-case blind spots): nobody is detected, frames stop for five seconds and return. The
    runtime's own snapshot says since when it has watched, for how long its video was fresh, and the interruption
    with its length and worst state; the status document's components are as they were (no new key)."""
    h = Harness(tmp_path, config=make_config(zones=[DOORWAY]))
    for _ in range(30):
        h.frame([], dt=0.07)
    first = h.runtime.snapshot()["coverage"]
    assert first["gaps_total"] == 0 and first["lasting"] is None and first["state"] == "fresh"
    assert first["startup_ms"] is not None and first["fresh_ms"] > 1900
    for _ in range(20):  # 5 s without a frame: stale after 2 s
        h.idle(0.25)
    during = h.runtime.snapshot()["coverage"]
    assert during["gaps_total"] == 1 and during["lasting"]["worst"] == "stale" and during["gaps"] == []
    # measured from the last frame, not from the moment the state turned stale (the review of 17 December 2026,
    # finding 4; this pinned 2.5 to 3.3 s, and 2.9 to 3.4 s below)
    assert 4900 <= during["lasting"]["ms"] <= 5100 and during["stall_after_ms"] == 1000
    for _ in range(10):
        h.frame([], dt=0.07)
    after = h.runtime.snapshot()["coverage"]
    assert after["lasting"] is None and after["gaps_total"] == 1
    [gap] = after["gaps"]
    assert gap["worst"] == "stale" and 5000 <= gap["ms"] <= 5200 and after["gap_ms_total"] == gap["ms"]
    assert after["watched_ms"] - (after["startup_ms"] + after["fresh_ms"] + after["gap_ms_total"]) in range(0, 3)
    assert not h.rows("SELECT 1 FROM incidents")  # and no case: the figures are there all the same
    assert "coverage" not in h.runtime.snapshot()["components"]


# ---------------------------------------------------------------- reconnect and epochs


def test_a_reconnect_starts_a_new_epoch_resets_tracking_and_ends_the_zone_episode(tmp_path) -> None:
    h = Harness(tmp_path)
    h.until_incident()
    resets = h.backend.resets
    h.capture.disconnect()
    h.idle(0.5)
    assert h.runtime.snapshot()["components"]["capture"]["ready"] is False
    assert any(reason.startswith("capture waiting") for reason in h.runtime.snapshot()["degraded"])
    h.capture.connect()
    h.frame()
    assert h.backend.resets == resets + 1  # one tracker state per epoch
    snapshot = h.runtime.snapshot()
    assert snapshot["components"]["capture"]["stream_epoch"] == 2
    assert snapshot["components"]["capture"]["reconnects"] == 1
    phases = [r[0] for r in h.rows("SELECT phase FROM incident_evidence ORDER BY evidence_seq")]
    assert phases[0] == "entered" and "ended" in phases  # the outage ended the old episode


def test_a_frame_from_an_epoch_that_already_ended_gets_no_inference(tmp_path) -> None:
    h = Harness(tmp_path)
    h.frame([])
    h.backend.script.append(PERSON)
    h.capture.publish()  # stamped in epoch 1 ...
    h.capture.stamper.connect()  # ... but epoch 2 started before the loop took it
    calls = h.backend.calls
    h.runtime.step(timeout_s=0)
    assert h.backend.calls == calls
    assert h.runtime.snapshot()["frames"]["not_live"] == 1
    assert h.live()["people"] == 0


# ---------------------------------------------------------------- stale evidence


def test_a_stall_withdraws_people_and_occupancy_instead_of_freezing_them(tmp_path) -> None:
    h = Harness(tmp_path)
    for _ in range(5):
        h.frame()
    assert h.live()["people"] == 1
    h.idle(2.5)  # past stale_after_s without frames; the stream is still "connected"
    live = h.live()
    assert (live["video"], live["occupancy"], live["people"]) == ("stale", "unknown", 0)
    assert "video stale" in h.runtime.snapshot()["degraded"]


def test_a_late_scene_result_only_annotates_its_incident(tmp_path) -> None:
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images))
    h.runtime.start()
    try:
        h.frame()
        wait_for(lambda: analyzer.counters["delivered"] >= 1)
        h.frame()  # the periodic report arrives on time and becomes current
        assert h.live()["scene"] == SceneStatus.REPORTED.value
        h.until_incident()  # the new incident requests enrichment of its own frame
        wait_for(lambda: analyzer.counters["delivered"] >= 2)
        h.idle(9.0)  # the enrichment job's deadline passes before its outcome is collected
        h.runtime.step(timeout_s=0)
    finally:
        h.runtime.shutdown()
    annotations = h.rows("SELECT evidence_id, status, applicability FROM incident_annotations ORDER BY annotation_seq")
    assert [a[1] for a in annotations] == ["timeout", "observed"]
    late = annotations[1]
    assert late[0].endswith(".observed.late") and late[2] != "current"
    live = h.live()
    assert live["scene"] != SceneStatus.REPORTED.value  # a late report is history, never current
    assert len(h.outbox_rows()) == 1  # enrichment never notifies
    assert h.rows("SELECT status, severity FROM incidents") == [("open", "warning")]


def test_the_incident_page_shows_the_runtime_s_own_evidence_chain(tmp_path) -> None:
    """D-2's incident detail on what the real wiring stored: rule source, late scene result, alert attempt."""
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images))
    h.runtime.start()
    try:
        first = h.frame()
        wait_for(lambda: analyzer.counters["delivered"] >= 1)
        h.until_incident()
        wait_for(lambda: analyzer.counters["delivered"] >= 2)
        h.idle(9.0)  # the enrichment result is collected after its deadline: history only
        h.runtime.step(timeout_s=0)
        wait_for(lambda: h.outbox_rows()[0][1] == "sent")
        (incident_id,) = [row[0] for row in h.rows("SELECT incident_id FROM incidents")]
        detail = read_incident(tmp_path / "sentinel.db", incident_id)  # read only, while the runtime owns writes
    finally:
        h.runtime.shutdown()
    assert detail["state"] == "available"
    entered = detail["evidence"]["shown"][0]
    assert entered["phase"] == "entered" and entered["kind"] == "zone.restricted_entry"
    assert entered["source"]["track_id"] is not None and entered["source"]["in_zone_s"] >= 0.2
    assert entered["source"]["first_frame_seq"] <= entered["source"]["last_frame_seq"]
    assert entered["source"]["stream_epoch"] == first.stream_epoch  # no reconnect in this run
    # Collected after 9 s without frames: the video is stale, so neither could be current; both are history here.
    timeout, late = detail["annotations"]["shown"]
    assert [(a["status"], a["applicability"], a["recorded_after_source_s"]) for a in (timeout, late)] == [
        ("timeout", "no_live_stream", 9.0), ("observed", "no_live_stream", 9.0)]
    assert late["details"]["reason"] == "scene report arrived after the job deadline"
    assert late["details"]["report"]["summary"] == "One person stands in the room."
    (alert,) = detail["deliveries"]["shown"]
    assert (alert["state"], alert["attempts"], alert["provider_confirmed"]) == ("delivered", 1, True)
    assert [a["outcome"] for a in alert["attempt_log"]["shown"]] == ["sent"]
    assert [t["to_status"] for t in detail["transitions"]["shown"]] == ["open"]
    text = render_incident_html(detail)
    assert "One person stands in the room." in text and FAKE_URL not in text and FAKE_TOKEN not in text


# ---------------------------------------------------------------- dependency failures


def test_a_failing_detector_makes_occupancy_unknown_and_recovers(tmp_path) -> None:
    h = Harness(tmp_path)
    h.frame([])
    h.frame(RuntimeError("CUDA error: an illegal memory access"))
    snapshot = h.runtime.snapshot()
    assert snapshot["live"]["occupancy"] == "unknown"  # never "empty" without a working detector
    assert snapshot["components"]["detector"] == {
        **snapshot["components"]["detector"], "state": "unavailable", "problem": "backend_error (RuntimeError)"}
    assert "detector unavailable (backend_error (RuntimeError))" in snapshot["degraded"]
    assert "illegal memory" not in json.dumps(snapshot)
    h.frame([])
    h.frame([])
    assert h.runtime.snapshot()["components"]["detector"]["state"] == "available"
    assert h.live()["occupancy"] == "empty"


def test_a_detector_that_never_loaded_is_unavailable_with_its_reason(tmp_path) -> None:
    h = Harness(tmp_path, tracker=False, detector_problem="libcuda_not_l4t")
    for _ in range(5):
        h.frame()
    snapshot = h.runtime.snapshot()
    assert snapshot["components"]["detector"] == {"state": "unavailable", "problem": "libcuda_not_l4t"}
    assert snapshot["live"]["occupancy"] == "unknown" and snapshot["live"]["detector"] == "unavailable"
    assert h.outbox_rows() == []


def test_unavailable_scene_analysis_is_shown_as_such_not_as_disabled(tmp_path) -> None:
    h = Harness(tmp_path, scene_problem="server_failed:not_fully_offloaded")
    h.frame([])
    snapshot = h.runtime.snapshot()
    assert snapshot["live"]["scene_analysis"] == Capability.UNAVAILABLE.value
    assert snapshot["live"]["scene_reason"] == "scene analysis unavailable: server_failed:not_fully_offloaded"
    assert "scene analysis unavailable (server_failed:not_fully_offloaded)" in snapshot["degraded"]
    default = Harness(tmp_path / "default")
    default.frame([])
    assert default.live()["scene_analysis"] == Capability.DISABLED.value
    assert default.runtime.snapshot()["components"]["scene"] == {"state": "disabled", "problem": None}


def test_a_failed_record_keeps_the_observation_and_retries_it_once_a_second(tmp_path) -> None:
    h = Harness(tmp_path, flaky={"before": 2})
    for _ in range(6):
        h.frame()
    snapshot = h.runtime.snapshot()
    assert snapshot["components"]["incidents"]["pending_signals"] == 1
    assert snapshot["components"]["incidents"]["problem"] == "record_failed:OperationalError"
    assert h.outbox_rows() == []
    h.frame(dt=1.0)  # second failure, after the retry wait
    assert h.outbox_rows() == []
    h.frame(dt=1.0)
    assert len(h.outbox_rows()) == 1
    incidents = h.runtime.snapshot()["components"]["incidents"]
    assert incidents == {**incidents, "state": "ok", "pending_signals": 0, "signals_dropped": 0, "problem": None,
                         "annotation_problem": None, "pending_limit": 256}
    assert incidents["durability"].endswith("not a crash-safe spool")


def test_a_retry_after_a_commit_whose_return_was_lost_is_a_duplicate(tmp_path) -> None:
    h = Harness(tmp_path, flaky={"after": 1})
    for _ in range(6):
        h.frame()
    assert len(h.outbox_rows()) == 1  # committed, but not acknowledged
    assert h.runtime.snapshot()["components"]["incidents"]["pending_signals"] == 1
    h.frame(dt=1.0)
    assert len(h.outbox_rows()) == 1 and h.rows("SELECT count(*) FROM incidents") == [(1,)]
    records = h.runtime.snapshot()["records"]
    assert records["record_duplicate"] == 1 and records.get("record_created") is None


def test_observations_beyond_the_bound_are_counted_as_lost_not_hidden(tmp_path) -> None:
    h = Harness(tmp_path, flaky={"before": 10**6})
    for _ in range(MAX_PENDING_SIGNALS + 5):
        # beta.2 S9: a dropped signal is read for its own observation time only
        h.runtime._enqueue(SimpleNamespace(observed_utc=T0), None)  # type: ignore[arg-type]
    snapshot_dropped = h.runtime.counters["signals_dropped"]
    assert snapshot_dropped == 5
    h.idle(0.0)
    assert "5 rule observation(s) lost: not recorded" in h.runtime.snapshot()["degraded"]


def test_a_channel_without_credentials_keeps_its_alert_queued(tmp_path) -> None:
    h = Harness(tmp_path, notifier_problems={"telegram": "credentials_missing"})
    h.until_incident()
    assert h.worker.run_once() == []
    assert h.outbox_rows()[0][1:] == ("pending", 0, 0)
    assert "telegram unavailable (credentials_missing); its alerts stay queued" in h.runtime.snapshot()["degraded"]
    notifiers, problems = environment_notifiers(h.config.notifications, {})
    assert (notifiers, problems) == ({}, {"telegram": "credentials_missing"})
    notifiers, problems = environment_notifiers(
        h.config.notifications, {"SENTINEL_TELEGRAM_BOT_TOKEN": FAKE_TOKEN, "SENTINEL_TELEGRAM_CHAT_ID": "42"})
    assert list(notifiers) == ["telegram"] and problems == {} and FAKE_TOKEN not in repr(notifiers)


# ---------------------------------------------------------------- duplicate delivery attempts


def test_an_ambiguous_timeout_is_retried_flagged_and_never_counted_as_delivered(tmp_path) -> None:
    timeout = DeliveryResult(DeliveryStatus.RETRY, "timeout after sending; Telegram may have delivered the message",
                             ambiguous=True)
    h = Harness(tmp_path, notifier=FakeNotifier([timeout, RuntimeError("socket text with a token")]))
    h.until_incident()
    assert h.worker.run_once() == [(1, "retry")]
    assert h.outbox_rows()[0][1:] == ("pending", 1, 1)
    h.idle(30.0)
    assert h.worker.run_once() == [(1, "retry")]  # a notifier bug is a retry, never a crash
    h.idle(60.0)
    assert h.worker.run_once() == [(1, "sent")]
    assert h.outbox_rows()[0][1:] == ("sent", 3, 1)
    incident = h.outbox_rows()[0][0]
    assert [incident in m.text for m in h.notifier.sent] == [True, True, True]  # a repeat is recognisable
    outcomes = [r[0] for r in h.rows("SELECT outcome FROM delivery_attempts ORDER BY attempt_seq")]
    assert outcomes == ["retry (ambiguous)", "retry (ambiguous)", "sent"]
    assert "token" not in json.dumps(h.rows("SELECT detail FROM delivery_attempts"))


def test_a_lease_left_by_a_dead_worker_is_retried_as_ambiguous(tmp_path) -> None:
    h = Harness(tmp_path)
    h.until_incident()
    dead = OutboxWorker(h.db, h.clock, {"telegram": h.notifier}, h.config.notifications, worker_id="dead")
    assert len(dead.lease(10)) == 1  # leased, then the worker "dies" without an outcome
    assert h.worker.run_once() == []  # still leased
    h.idle(61.0)
    assert h.worker.run_once() == [(1, "sent")]
    assert h.outbox_rows()[0][1:] == ("sent", 2, 1)
    assert [r[0] for r in h.rows("SELECT outcome FROM delivery_attempts ORDER BY attempt_seq")] == ["abandoned", "sent"]


# ---------------------------------------------------------------- shutdown


def test_shutdown_stops_every_owned_component_within_its_bound(tmp_path) -> None:
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.failed(job.job_id, OutcomeKind.ERROR, "x"),
                                     images, revision="1")
    server = SimpleNamespace(stops=[], status=lambda: SimpleNamespace(
        state=SimpleNamespace(value="ready"), problem=None, layers="17/17", vision_on_gpu=True))
    server.stop = lambda grace: server.stops.append(grace) or True
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images, server))
    h.runtime.start()
    assert h.capture.started and h.outbox.status()["state"] == "running"
    h.until_incident()
    h.runtime.request_stop()
    assert h.runtime.stop_requested
    started = time.monotonic()
    result = h.runtime.shutdown()
    assert time.monotonic() - started < 3.0
    assert result["all_stopped"] and set(result["stopped"]) == {"capture", "scene_server", "scene_worker", "outbox"}
    assert h.capture.stop_timeouts == [16.0] and server.stops == [10.0]
    assert h.outbox.status()["state"] == "stopped"
    assert h.runtime.snapshot()["runtime"]["state"] == "stopped"


def test_shutdown_reports_a_send_that_outlasts_its_bound_and_keeps_the_database_open(tmp_path) -> None:
    release = threading.Event()
    h = Harness(tmp_path, notifier=FakeNotifier(block=release))
    h.until_incident()
    h.runtime.start()
    wait_for(lambda: h.notifier.sent)
    result = h.runtime.shutdown()
    try:
        assert result["stopped"]["outbox"] is False and result["all_stopped"] is False
        from sentinel.demo_runtime import Assembly

        assert Assembly(h.runtime, h.db).close(result) is False  # the sender still uses the connection
    finally:
        release.set()
        wait_for(lambda: h.outbox.status()["state"] == "stopped")
        h.db.close()


def test_shutdown_records_observations_that_were_still_waiting(tmp_path) -> None:
    h = Harness(tmp_path, flaky={"before": 1})
    for _ in range(6):
        h.frame()
    assert h.outbox_rows() == []
    result = h.runtime.shutdown()  # no wait for the retry timer
    assert result["signals_not_recorded"] == 0
    assert len(h.outbox_rows()) == 1


def test_a_part_that_raises_while_stopping_is_reported_and_every_later_step_still_runs(tmp_path) -> None:
    h = Harness(tmp_path, flaky={"before": 1})
    h.runtime.start()
    for _ in range(6):
        h.frame()
    assert h.outbox_rows() == []  # a signal still waits to be recorded

    def broken(timeout_s: float) -> bool:
        raise RuntimeError("synthetic")

    h.capture.stop = broken  # the first step of the stop
    result = h.runtime.shutdown()
    assert result["stopped"] == {"capture": False, "outbox": True} and result["all_stopped"] is False
    assert result["signals_not_recorded"] == 0 and len(h.outbox_rows()) == 1  # the final flush still ran
    assert h.outbox.status()["state"] == "stopped" and h.runtime.snapshot()["runtime"]["state"] == "stopped"


def test_the_evidence_profile_names_every_shutdown_step_that_can_be_reported(tmp_path, monkeypatch) -> None:
    from sentinel.demo_runtime import SHUTDOWN_STEPS

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence

    stopped = {"capture": True, **dict.fromkeys(SHUTDOWN_STEPS, False)}
    (tmp_path / "run.jsonl").write_text(json.dumps({"run": "stopped", "shutdown": {
        "stopped": stopped, "all_stopped": False, "signals_not_recorded": 0}, "database_closed": True}) + "\n")
    assert face_evidence.read(tmp_path / "run.jsonl", "f2").nonconforming == []  # a failed step is the reason shown


class ThreadedSource:
    """A VideoSource for the real CaptureWorker: a few frames per connection, then the stream ends."""

    def __init__(self, frames_per_connection: int = 6, *, on_read=None) -> None:
        self.per_connection = frames_per_connection
        self.left = 0
        self.opens = self.closes = self.reads = 0
        self.on_read = on_read

    def open(self) -> None:
        self.opens += 1
        self.left = self.per_connection

    def read(self):
        self.reads += 1
        if self.on_read is not None:
            self.on_read(self.reads)
        time.sleep(1 / 120)
        if self.left == 0:
            return None
        self.left -= 1
        return DecodedFrame(IMAGE, 640, 480, PixelFormat.BGR)

    def close(self) -> None:
        self.closes += 1


def fake_devices(source: Any, backend: FakeBackend | None = None, *, server: Any = None, memfree: float = 7e9,
                 calls: list[str] | None = None) -> Devices:
    calls = calls if calls is not None else []
    backend = backend or FakeBackend()

    def tracker_backend(engine: Path) -> FakeBackend:
        calls.append("tracker")
        return backend

    def scene_server(options: SceneOptions, port: int) -> Any:
        calls.append("scene_server")
        return server

    def capture_source(config: CaptureConfig) -> Any:
        if isinstance(source, Exception):
            raise source
        return source

    return Devices(
        capture_source=capture_source,
        tracker_backend=tracker_backend,
        scene_server=scene_server,
        scene_request=lambda port, timeout, model: (lambda job, image: WorkerOutcome.completed(job.job_id, REPORT)),
        meminfo=lambda: {"MemFree": int(memfree), "MemAvailable": 7_000_000_000},
        notifiers=lambda config: ({}, {}),
    )


def test_the_real_capture_worker_reconnects_and_the_runtime_stops_cleanly(tmp_path) -> None:
    config = make_config(capture={"reconnect_initial_s": 0.05, "reconnect_max_s": 0.1, "read_timeout_s": 0.5,
                                  "open_timeout_s": 0.5})
    source = ThreadedSource()
    backend = FakeBackend()
    assembly = assemble(config, RunOptions(tmp_path, tmp_path / "x.engine"), fake_devices(source, backend), SystemClock())
    runtime = assembly.runtime
    runtime.start()
    loop = threading.Thread(target=runtime.run)
    loop.start()
    try:
        wait_for(lambda: runtime.snapshot()["components"]["capture"]["connects"] >= 3, timeout_s=5.0)
    finally:
        runtime.request_stop()
        loop.join(2.0)
        started = time.monotonic()
        result = runtime.shutdown()
        elapsed = time.monotonic() - started
        assert assembly.close(result) is True
    assert not loop.is_alive() and elapsed < 3.0 and result["all_stopped"]
    assert source.opens == source.closes  # the one reader closed every connection it opened
    assert backend.resets >= 2  # tracker reset for each new epoch it processed
    assert runtime.snapshot()["frames"]["processed"] >= 1


# ---------------------------------------------------------------- startup


def test_a_missing_stream_url_refuses_before_any_database_or_model(tmp_path) -> None:
    calls: list[str] = []
    with pytest.raises(StartupRefused) as refused:
        assemble(make_config(), RunOptions(tmp_path / "data", tmp_path / "x.engine"),
                 fake_devices(SourceError("rtsp_url_missing"), calls=calls), FakeClock())
    assert refused.value.label == "rtsp_url_missing"
    assert calls == [] and not (tmp_path / "data").exists()


def test_scene_analysis_is_off_by_default_and_refused_unless_admitted(tmp_path) -> None:
    calls: list[str] = []
    scene = SceneOptions(Path("llama-server"), Path("m"), Path("p"))
    with pytest.raises(StartupRefused) as refused:
        assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine", scene=scene),
                 fake_devices(ThreadedSource(), calls=calls), FakeClock())
    assert refused.value.label == "scene_not_admitted: no llama-lfm2-vl-scene adapter in the configuration"
    assert calls == []
    unprofiled = make_config(adapters=[scene_manifest(resource_profile_id=None)])
    with pytest.raises(StartupRefused, match="names no resource_profile_id"):
        assemble(unprofiled, RunOptions(tmp_path, tmp_path / "x.engine", scene=scene),
                 fake_devices(ThreadedSource(), calls=calls), FakeClock())
    assembly = assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine"),
                        fake_devices(ThreadedSource(), calls=calls), FakeClock())
    assert calls == ["tracker"]
    assert assembly.runtime.snapshot()["components"]["scene"]["state"] == "disabled"
    assembly.database.close()


def scene_manifest(**overrides: Any) -> dict[str, Any]:
    manifest = {"adapter_id": "llama-lfm2-vl-scene", "contract_version": 1, "implementation_revision": "1",
                "enabled": True, "input_kinds": ["frame"], "output_kinds": ["scene.report"],
                "model_revision": "lfm2-vl-1.6b-q4_0", "resource_profile_id": "provisional-demo-20261003T085010Z",
                "timeout_ms": 8000}
    manifest.update(overrides)
    return manifest


def ready_server(state: str = "ready", problem: str | None = None) -> Any:
    status = SimpleNamespace(state=SimpleNamespace(value=state), problem=problem, layers="17/17", vision_on_gpu=True)
    server = SimpleNamespace(started=[], stopped=[], status=lambda: status)
    server.start = lambda timeout: server.started.append(timeout) or status
    server.stop = lambda grace: server.stopped.append(grace) or True
    return server


def test_an_admitted_scene_server_that_is_ready_enables_scene_analysis(tmp_path, accepted_scene) -> None:
    server = ready_server()
    fixture = accepted_scene()
    config = make_config(adapters=[fixture.manifest])
    scene = dataclasses.replace(fixture.options, ready_timeout_s=99.0)
    assembly = assemble(config, RunOptions(tmp_path, tmp_path / "x.engine", scene=scene),
                        fake_devices(ThreadedSource(), server=server), FakeClock(), profiles=fixture.profiles)
    assert server.started == [99.0]
    assert assembly.runtime.core.lane is not None
    assert assembly.runtime.snapshot()["components"]["scene"]["state"] == "available"
    # Session 114: the lane's interval reaches the scene worker, so chat's questions get their windows.
    assert assembly.runtime._scene.analyzer._interval_ns == round(config.scene.interval_s * 1e9)  # type: ignore[union-attr]
    assembly.database.close()


def test_model_failures_leave_that_component_unavailable_and_core_monitoring_runs(tmp_path, accepted_scene) -> None:
    fixture = accepted_scene()
    server = ready_server("failed", "not_fully_offloaded")
    backend = FakeBackend()
    backend.load_error = TrackerError("libcuda_not_l4t")
    config = make_config(adapters=[fixture.manifest])
    assembly = assemble(config, RunOptions(tmp_path, tmp_path / "x.engine", scene=fixture.options),
                        fake_devices(ThreadedSource(), backend, server=server), FakeClock(), profiles=fixture.profiles)
    assert assembly.startup["scene_problem"] == "server_failed:not_fully_offloaded"
    assert assembly.startup["detector_problem"] == "libcuda_not_l4t"
    components = assembly.runtime.snapshot()["components"]
    assert components["scene"]["state"] == components["detector"]["state"] == "unavailable"
    assembly.database.close()


def test_low_memfree_skips_the_gpu_loads(tmp_path, accepted_scene) -> None:
    fixture = accepted_scene()
    calls: list[str] = []
    backend = FakeBackend()
    config = make_config(adapters=[fixture.manifest])
    assembly = assemble(config, RunOptions(tmp_path, tmp_path / "x.engine", scene=fixture.options),
                        fake_devices(ThreadedSource(), backend, memfree=1e9, calls=calls), FakeClock(),
                        profiles=fixture.profiles)
    assert calls == [] and backend.loads == 0
    assert assembly.startup["detector_problem"] == assembly.startup["scene_problem"] == "memfree_below_minimum"
    assembly.database.close()


def test_an_unexpected_startup_error_stops_the_scene_server_and_releases_the_database(tmp_path, accepted_scene) -> None:
    fixture = accepted_scene()
    server = ready_server()
    backend = FakeBackend()
    backend.load_error = MemoryError()
    config = make_config(adapters=[fixture.manifest])
    with pytest.raises(MemoryError):
        assemble(config, RunOptions(tmp_path, tmp_path / "x.engine", scene=fixture.options),
                 fake_devices(ThreadedSource(), backend, server=server), FakeClock(), profiles=fixture.profiles)
    assert server.stopped == [10.0]
    Database.open(tmp_path / "sentinel.db").close()  # the writer lock was released


def test_a_second_runtime_on_the_same_database_is_refused(tmp_path) -> None:
    first = assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine"),
                     fake_devices(ThreadedSource()), FakeClock())
    with pytest.raises(StartupRefused, match="only one Sentinel runtime"):
        assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine"), fake_devices(ThreadedSource()), FakeClock())
    first.database.close()


def stored_incident(directory: Path) -> str:
    """A stopped runtime's database with one open incident."""
    db = Database.open(directory / "sentinel.db")
    service = IncidentService(db, FakeClock(utc=T0), incidents=make_config().incidents,
                              notifications=make_config().notifications)
    incident_id = service.record(IncidentSignal(
        observation_id="ep-1.entered", episode_id="ep-1", camera_id="cam-1", kind="zone.restricted_entry",
        phase=SignalPhase.ENTERED, zone_id="yard", rule_revision="rev1", severity=Severity.WARNING,
        title="Person in restricted zone 'yard'", observed_utc=T0, boot_id="boot-1", observed_mono_ns=1,
        reason="test", payload="{}", notifiable=True)).incident_id
    db.close()
    return incident_id


def test_a_runtime_started_during_an_acknowledgment_is_refused_and_starts_after_it(tmp_path, capsys, monkeypatch):
    """D68's startup race, acknowledgment first: the runtime's startup finds the writer lock taken."""
    incident_id = stored_incident(tmp_path)
    labels: list[str] = []
    acknowledge = IncidentService.acknowledge

    def runtime_starts_meanwhile(self, *args, **kwargs):
        try:  # inside the command, between taking the lock and acknowledging
            started = assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine"),
                               fake_devices(ThreadedSource()), FakeClock())
        except StartupRefused as exc:
            labels.append(exc.label)
        else:
            started.database.close()
            labels.append("started")
        return acknowledge(self, *args, **kwargs)

    monkeypatch.setattr(IncidentService, "acknowledge", runtime_starts_meanwhile)
    assert main(["incident", "ack", "--data-dir", str(tmp_path), incident_id]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "acknowledged"
    assert labels == ["database: another process is writing to sentinel.db; only one Sentinel runtime or operator "
                      "command may own it"]
    later = assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine"), fake_devices(ThreadedSource()),
                     FakeClock())  # the command has exited: the runtime owns the database again
    try:
        with later.database.read() as c:
            assert c.execute("SELECT status FROM incidents").fetchall() == [("acknowledged",)]
    finally:
        later.database.close()


def test_an_acknowledgment_while_the_runtime_owns_the_database_is_refused_without_changes(tmp_path, capsys) -> None:
    """D68's startup race, runtime first."""
    incident_id = stored_incident(tmp_path)
    running = assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine"), fake_devices(ThreadedSource()),
                       FakeClock())
    try:
        assert main(["incident", "ack", "--data-dir", str(tmp_path), incident_id]) == 1
        captured = capsys.readouterr()
        assert captured.out == "" and captured.err.startswith("incident ack: database_busy")
        with running.database.read() as c:
            assert c.execute("SELECT status, revision FROM incidents").fetchall() == [("open", 1)]
            assert c.execute("SELECT count(*) FROM incident_transitions").fetchone() == (1,)
    finally:
        running.database.close()
    assert main(["incident", "ack", "--data-dir", str(tmp_path), incident_id]) == 0  # monitoring stopped: accepted


# ---------------------------------------------------------------- command line


def test_sentinel_run_starts_and_stops_on_sigterm_without_leaking_secrets(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    monkeypatch.setenv("SENTINEL_TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")

    def stop_soon(reads: int) -> None:
        if reads == 20:
            os.kill(os.getpid(), signal.SIGTERM)

    devices = fake_devices(ThreadedSource(on_read=stop_soon))
    previous = signal.getsignal(signal.SIGTERM)
    code = main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", str(tmp_path / "x.engine"),
                 "--status-interval-s", "1", "--status-port", "0"], devices=devices)
    out = capsys.readouterr()
    assert code == 0, out.err
    lines = [json.loads(line) for line in out.out.splitlines()]
    assert lines[0]["run"] == "starting" and lines[-1]["run"] == "stopped"
    assert lines[-1]["shutdown"]["all_stopped"] is True and lines[-1]["database_closed"] is True
    for secret in ("hunter2", "192.0.2.10", "rtsp://", FAKE_TOKEN):
        assert secret not in out.out + out.err
    assert signal.getsignal(signal.SIGTERM) is previous  # handlers restored


def test_sentinel_run_reports_a_refusal_by_label(tmp_path, capsys) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    code = main(["run", str(config), "--data-dir", str(tmp_path), "--engine", "x", "--status-port", "0"],
                devices=fake_devices(SourceError("rtsp_url_missing")))
    assert code == 1 and capsys.readouterr().err.strip() == "run: rtsp_url_missing"


def test_a_scene_server_that_exits_while_running_is_shown_unavailable(tmp_path) -> None:
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1")
    server = ready_server()
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images, server))
    h.frame([])
    assert h.runtime.snapshot()["components"]["scene"]["state"] == "available"
    server.status = lambda: SimpleNamespace(state=SimpleNamespace(value="exited"), problem="exited:134",
                                            layers="17/17", vision_on_gpu=True)
    h.frame([])
    snapshot = h.runtime.snapshot()
    assert snapshot["components"]["scene"]["server"]["problem"] == "exited:134"
    assert "scene analysis unavailable (server_exited)" in snapshot["degraded"]


def test_a_delivery_pass_that_raises_is_shown_and_the_loop_keeps_going(tmp_path) -> None:
    h = Harness(tmp_path)
    passes = {"n": 0}

    def broken(limit: int = 10):
        passes["n"] += 1
        raise sqlite3.OperationalError("database is locked")

    h.worker.run_once = broken  # type: ignore[method-assign]
    h.outbox.start()
    try:
        wait_for(lambda: passes["n"] >= 2)
        h.idle(0.0)
        assert h.outbox.status()["problem"] == "outbox_error:OperationalError"
        assert "delivery worker problem (outbox_error:OperationalError)" in h.runtime.snapshot()["degraded"]
    finally:
        assert h.outbox.stop(1.0)


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_sentinel_run_serves_the_status_page_while_running(tmp_path, capsys, monkeypatch) -> None:
    import http.client

    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    monkeypatch.setenv("SENTINEL_TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("SENTINEL_TELEGRAM_CHAT_ID", raising=False)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\nnotifications: {channels: [telegram]}\n")
    port = free_port()
    pages: list[tuple[int, str]] = []

    def fetch(reads: int) -> None:
        if reads in (15, 16):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/" if reads == 15 else "/status.json", headers={"Host": f"127.0.0.1:{port}"})
            response = conn.getresponse()
            pages.append((response.status, response.read().decode()))
            conn.close()
        if reads == 25:
            os.kill(os.getpid(), signal.SIGTERM)

    devices = fake_devices(ThreadedSource(on_read=fetch))
    devices.notifiers = environment_notifiers  # the real lookup: the chat ID is missing, so the channel is unavailable
    code = main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", str(port)], devices=devices)
    out = capsys.readouterr()
    assert code == 0, out.err
    assert [status for status, _ in pages] == [200, 200]
    html_page, document = pages[0][1], json.loads(pages[1][1])
    assert "telegram unavailable (credentials_missing)" in html_page
    assert document["components"]["capture"]["connects"] >= 1
    assert document["runtime"]["state"] == "running"
    lines = [json.loads(line) for line in out.out.splitlines()]
    assert lines[0]["startup"]["status_page"] == f"http://127.0.0.1:{port}/"
    assert lines[-1]["shutdown"]["stopped"]["status_page"] is True
    for secret in ("hunter2", "192.0.2.10", "rtsp://", FAKE_TOKEN):
        assert secret not in html_page + pages[1][1] + out.out + out.err
    with __import__("socket").socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0  # the page stopped with the runtime


def test_a_busy_status_port_refuses_startup_before_any_model_loads(tmp_path, capsys) -> None:
    import socket

    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    calls: list[str] = []
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        code = main(["run", str(config), "--data-dir", str(tmp_path), "--engine", "x", "--status-port", str(port)],
                    devices=fake_devices(ThreadedSource(), calls=calls))
    assert code == 1 and capsys.readouterr().err.strip() == "run: status_port_unavailable:OSError"
    assert calls == []


# ---------------------------------------------------------------- the live view (D69)

VIDEO_TO_PREVIEW = {"fresh": "live", "stale": "stale", "offline": "offline", "starting": "starting"}


def test_the_live_view_shows_the_frames_the_loop_takes_and_follows_video_freshness(tmp_path) -> None:
    h = Harness(tmp_path, live_preview=True)
    preview = h.runtime.preview
    assert preview is not None
    seen: list[tuple[str, str]] = []

    def check() -> dict[str, Any]:
        view = preview.view(with_picture=True)
        seen.append((h.live()["video"], view["state"]))
        return view

    first = h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="first"))
    view = check()
    assert view["picture"]["frame_seq"] == first.frame_seq and preview.picture(f"1-{first.frame_seq}").jpeg[2:7] == b"first"
    h.idle(2.5)  # a stall: no frame, the stream still connected
    assert check()["picture"] is None
    h.capture.disconnect()
    h.idle(0.0)
    assert check()["reason"].startswith("no new frame for 2.5 s")
    h.idle(10.0)
    assert check()["state"] == "offline"
    h.capture.connect()
    h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="after"))
    view = check()
    assert view["picture"]["stream_epoch"] == 2 and view["picture"]["url"].startswith("/preview/2-")
    assert [VIDEO_TO_PREVIEW[video] for video, _ in seen] == [state for _, state in seen]  # one freshness rule
    assert [state for _, state in seen] == ["live", "stale", "stale", "offline", "live"]
    assert h.capture.connects == 2  # the preview opened no connection of its own
    assert preview.summary()["counters"]["encodes"] == 2
    h.idle(0.0)  # the runtime's status, taken at its next step, carries the same numbers
    assert h.runtime.snapshot()["components"]["preview"] == preview.summary()


def test_the_live_view_encodes_less_while_incident_signals_wait_to_be_recorded(tmp_path) -> None:
    from sentinel.live_preview import PREVIEW_YIELD_ENCODES_PER_S

    h = Harness(tmp_path, live_preview=True, flaky={"before": 10**6})  # every record() fails: the signal waits
    preview = h.runtime.preview
    made = []
    for n in range(45):  # 3 s at 15 fps; the encoder's step after each frame, as its thread would run it
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label=f"f{n}"))
        if h.runtime.snapshot()["components"]["incidents"]["pending_signals"] and preview.encode_newest() == "encoded":
            made.append(h.clock.monotonic_ns() / 1e9)
    assert h.runtime._monitoring_backlog()  # type: ignore[attr-defined]
    assert made and all(sum(1 for t in made if start <= t < start + 1.0) <= PREVIEW_YIELD_ENCODES_PER_S
                        for start in made)
    assert preview.summary()["counters"]["yielded"] >= len(made)


def test_shutdown_stops_the_live_views_encoder_and_reports_it(tmp_path) -> None:
    h = Harness(tmp_path, live_preview=True)
    h.runtime.start()
    h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="seen"))
    preview = h.runtime.preview
    assert preview.next_frame(None, 2.0).picture is not None  # a viewer started the encoder
    assert preview.summary()["encoder"]["running"]
    h.runtime.request_stop()
    result = h.runtime.shutdown()
    assert result["all_stopped"] and result["stopped"]["live_view"] is True
    assert not preview.summary()["encoder"]["running"] and preview.next_frame(None, 0).view["state"] == "closed"


def test_the_live_view_is_off_by_default_and_keeps_no_frames(tmp_path) -> None:
    h = Harness(tmp_path)
    h.frame()
    assert h.runtime.preview is None and h.runtime._recent is None  # type: ignore[attr-defined]
    assert "preview" not in h.runtime.snapshot()["components"]  # a run without it reports exactly as before


def test_a_stalled_browser_never_slows_the_runtime_loop(tmp_path, monkeypatch) -> None:
    import socket

    from sentinel import status_page
    from sentinel.live_preview import PREVIEW_MAX_JPEG_BYTES
    from sentinel.status_page import StatusServer

    monkeypatch.setattr(status_page, "SEND_BUFFER_BYTES", 4096)
    h = Harness(tmp_path, live_preview=True, picture_bytes=PREVIEW_MAX_JPEG_BYTES)
    h.frame()
    page = StatusServer(0, h.runtime.snapshot, tmp_path / "sentinel.db", preview=lambda: h.runtime.preview,
                        handler_timeout_s=0.5)
    page.start()
    stalled = []
    try:
        url = h.runtime.preview.view(with_picture=True)["picture"]["url"]  # type: ignore[union-attr]
        for _ in range(2):  # both picture slots, each request sent and its response never read
            sock = socket.socket()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            sock.connect(page.address)
            sock.sendall(f"GET {url} HTTP/1.1\r\nHost: 127.0.0.1:{page.address[1]}\r\n\r\n".encode())
            stalled.append(sock)
        time.sleep(0.1)
        durations = []
        for _ in range(30):
            started = time.perf_counter()
            h.frame()
            durations.append(time.perf_counter() - started)
        wait_for(lambda: page.connection_counts()["write_timeouts"] == 2)
    finally:
        for sock in stalled:
            sock.close()
        assert page.stop(2.0)
    assert max(durations) < 0.05 and h.runtime.snapshot()["frames"]["processed"] == 31


def test_the_zone_diagnostic_needs_the_live_view(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    assert main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", "x", "--zone-overlay"],
                devices=fake_devices(ThreadedSource())) == 1
    assert capsys.readouterr().err.strip() == ("run: --zone-overlay needs --live-preview (it draws into the live "
                                               "view's pictures)")
    with pytest.raises(ValueError, match="needs the live view"):
        Harness(tmp_path, zone_overlay=True)


def test_sentinel_run_serves_the_live_view_only_with_its_flag(tmp_path, capsys, monkeypatch) -> None:
    import http.client
    import re

    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    assert main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", "x", "--status-port", "0",
                 "--live-preview"], devices=fake_devices(ThreadedSource())) == 1
    assert capsys.readouterr().err.strip() == "run: --live-preview needs the status page (--status-port other than 0)"

    port = free_port()
    fetched: list[tuple[int, str, bytes]] = []

    def fetch(path: str) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
        response = conn.getresponse()
        fetched.append((response.status, response.getheader("Content-Type"), response.read()))
        conn.close()

    def on_read(reads: int) -> None:
        if reads == 15:  # in the capture thread: no new frame arrives meanwhile
            fetch("/")
            match = re.search(r'<img class=pic src="(/preview/1-\d+\.jpg)"', fetched[0][2].decode())
            fetch(match.group(1) if match else "/preview/none.jpg")
        if reads == 25:
            os.kill(os.getpid(), signal.SIGTERM)

    devices = fake_devices(ThreadedSource(1000, on_read=on_read))
    devices.encode = label_encode
    code = main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", str(port), "--live-preview"], devices=devices)
    out = capsys.readouterr()
    assert code == 0, out.err
    assert [(status, kind) for status, kind, _ in fetched] == [(200, "text/html; charset=utf-8"), (200, "image/jpeg")]
    assert fetched[1][2] == b"\xff\xd8image\xff\xd9" and "LIVE</span>" in fetched[0][2].decode()
    lines = [json.loads(line) for line in out.out.splitlines()]
    assert lines[0]["startup"]["live_preview"]["max_width"] == 640
    assert lines[-1]["status"]["state"] == "stopped" and lines[-1]["shutdown"]["all_stopped"] is True
    for secret in ("hunter2", "192.0.2.10", "rtsp://"):
        assert secret not in out.out + out.err + fetched[0][2].decode()


# ---------------------------------------------------------------- advisory chat (D74)


def test_chat_is_off_by_default_and_without_admission_unavailable_keeping_no_frames(tmp_path) -> None:
    h = Harness(tmp_path)
    h.frame()
    assert h.runtime.chat is None and "chat" not in h.runtime.snapshot()["components"]  # unchanged without --chat
    (tmp_path / "built").mkdir()
    built = Harness(tmp_path / "built", chat=True, chat_run=lambda question, image: ("unused", False))
    built.frame()
    chat = built.runtime.chat
    assert chat is not None and built.runtime._recent is None  # type: ignore[attr-defined]  # nothing to read frames for
    assert chat.availability() == {"state": "unavailable", "reason": CHAT_ADMISSION.reason}
    assert chat.ask(ChatQuestion("Is the door open?")) == (503, {"state": "unavailable", "reason": CHAT_ADMISSION.reason})
    built.idle(0.0)
    reported = built.runtime.snapshot()["components"]["chat"]
    assert reported == chat.summary() and reported["counters"] == {"refused_unavailable": 1}
    assert "Is the door open?" not in json.dumps(built.runtime.snapshot())  # counters only, never a question


def test_admitted_chat_asks_about_the_runtimes_newest_frame_on_the_scene_worker(tmp_path) -> None:
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    asked: list[tuple[str, Any, str]] = []

    def run(question: ChatQuestion, image: Any, abort: Any = None, max_tokens: Any = None) -> tuple[str, bool]:
        asked.append((question.question, image, threading.current_thread().name))
        return "A person stands near the door.", False

    admitted = ChatAdmission(True, "admitted for this test", "a synthetic fixture")
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images), chat=True, chat_run=run, chat_admission=admitted)
    h.runtime.start()
    try:
        frame = h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="asked-about"))
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())  # monitoring went first
        code, accepted = h.runtime.chat.ask(ChatQuestion("Who is near the door?"))
        assert code == 202 and (accepted["frame"]["stream_epoch"], accepted["frame"]["frame_seq"]) == (1, frame.frame_seq)
        wait_for(lambda: h.runtime.chat.poll(accepted["job"])[1]["state"] == "answered")
    finally:
        h.runtime.shutdown()
    assert [(q, image.label, thread) for q, image, thread in asked] == [
        ("Who is near the door?", "asked-about", "sentinel-scene")]  # the runtime's own frame, on the scene worker
    assert h.capture.connects == 1  # no camera connection of its own
    assert h.runtime.snapshot()["components"]["chat"]["counters"] == {  # the stand-in reports no server timings
        "accepted": 1, "answered": 1, "limit_unbounded": 1, "timing_missing": 1}


def test_a_chat_validation_run_asks_the_model_and_memory_pressure_cancels_a_running_question(tmp_path) -> None:
    """D77: not admitted, but a --chat-validation run may ask; the loop's gate then cancels a running question when
    the device's pressure passes 5.0 GB, and pauses new ones, without touching monitoring."""
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    release, ended = threading.Event(), []

    def run(question: ChatQuestion, image: Any, abort: Any = None, max_tokens: Any = None) -> tuple[str, bool]:
        while not release.wait(0.01):
            if abort is not None and abort.reason is not None:
                ended.append(abort.reason)
                from sentinel.scene.chat import ChatCancelled
                raise ChatCancelled(abort.reason)
        return "A chair by the window.", False

    pressure = [2_000_000_000]
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images), chat=True, chat_run=run, chat_validation=True,
                pressure=lambda: pressure[0])
    h.runtime.start()
    try:
        frame = h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="asked-about"))
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        chat = h.runtime.chat
        assert chat.availability()["state"] == "available" and "validation run" in chat.availability()["reason"]
        code, accepted = chat.ask(ChatQuestion("What is visible?"))
        assert code == 202
        wait_for(lambda: chat.poll(accepted["job"])[1]["state"] == "answering")
        pressure[0] = 5_100_000_000
        h.idle(1.0)  # the loop's next sample, a second later
        wait_for(lambda: chat.poll(accepted["job"])[1]["state"] == "cancelled")
        assert ended == ["device memory pressure: monitoring comes first"]
        assert chat.availability()["state"] == "paused"
        processed = h.runtime.snapshot()["frames"]["processed"]
        h.frame()  # monitoring goes on
        assert h.runtime.snapshot()["frames"]["processed"] == processed + 1
        summary = h.runtime.snapshot()["components"]["chat"]
        assert summary["validation_run"] is True and summary["gate"]["open"] is False
        assert summary["gate"]["peak_pressure_bytes"] == 5_100_000_000
    finally:
        release.set()
        h.runtime.shutdown()
    assert frame.frame_seq == 0


class Watched(SimpleNamespace):
    """A picture a test can hold a weak reference to."""


def test_the_loop_ends_what_chat_holds_on_time_while_no_page_asks_anything(tmp_path) -> None:
    """Part 28 (the finished-code review): a pinned frame and an answered question's picture end at their time on the
    runtime's own loop, and their images are released; no page request and no chat call is needed for it."""
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images), chat=True, chat_validation=True,
                chat_run=lambda question, image, abort=None, max_tokens=None: ("A chair by the window.", False))
    h.runtime.start()
    try:
        work = Watched(shape=(480, 640, 3), nbytes=921_600)
        main = Watched(shape=(1296, 2304, 3), nbytes=8_957_952)  # route B: the decoded picture beside its working copy
        working, decoded = weakref.ref(work), weakref.ref(main)
        h.backend.script.append(PERSON)
        h.clock.advance(FRAME_S)
        stamped = h.capture.stamper.stamp(
            native_width=2304, native_height=1296, pixel_format=PixelFormat.BGR,
            resize=ResizeTransform(output_width=640, output_height=480, scale_x=640 / 2304, scale_y=480 / 1296))
        h.slot.publish(CapturedFrame(stamped, work, main))
        del work, main
        h.runtime.step(timeout_s=0)
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        chat = h.runtime.chat
        code, held = chat.hold()
        assert code == 200 and held["source"] == "main_stream" and held["source_size"] == [2304, 1296]
        code, accepted = chat.ask(ChatQuestion("What is visible?"))
        assert code == 202
        wait_for(lambda: chat.poll(accepted["job"])[1]["state"] == "answered" and not analyzer.busy())
        assert chat.poll(accepted["job"])[1]["frame"]["frame_seq"] == stamped.frame_seq
        for _ in range(8):  # video goes on: the loop's own recent pictures are later frames now
            h.frame()
        wait_for(lambda: not analyzer.busy())
        gc.collect()
        assert decoded() is not None and working() is not None  # held: the pin's frame, the answered question's picture
        h.idle(PIN_KEEP_S + 1)  # only the loop steps: no frame, no page request, no chat call
        gc.collect()
        assert decoded() is None  # the pin ended at its time and the decoded picture is released
        assert working() is not None  # the working picture is still the answered question's, for "the same picture"
        h.idle(PICTURE_KEEP_S - PIN_KEEP_S)
        gc.collect()
        assert working() is None
        assert chat.pin_numbers()["pinned"] == 0 and chat.picture_numbers()["held"] == 0
    finally:
        h.runtime.shutdown()


def test_a_question_still_running_when_the_runtime_stops_leaves_no_picture_held(tmp_path) -> None:
    """Part 28 (the finished-code review): the stop empties and closes chat's picture stores before the scene worker
    is stopped, so a question that ends during the stop, even with an answer, cannot fill them again."""
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    reasons: list[str] = []

    def run(question: ChatQuestion, image: Any, abort: Any = None, max_tokens: Any = None) -> tuple[str, bool]:
        deadline = time.monotonic() + 5
        while abort.reason is None and time.monotonic() < deadline:
            time.sleep(0.005)
        reasons.append(abort.reason)
        return "An answer that arrives during the stop.", False  # it answers although it was told to end

    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images), chat=True, chat_run=run, chat_validation=True)
    h.runtime.start()
    try:
        h.frame()
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        chat = h.runtime.chat
        assert chat.hold()[0] == 200
        code, accepted = chat.ask(ChatQuestion("What is visible?"))
        assert code == 202
        wait_for(lambda: chat.poll(accepted["job"])[1]["state"] == "answering")
    finally:
        stopped = h.runtime.shutdown()
    document = chat.poll(accepted["job"])[1]
    assert reasons == ["the runtime is stopping"] and stopped["stopped"]["scene_worker"] is True
    assert document["state"] == "answered" and "picture" not in document  # answered, and nothing is held for it
    assert chat.picture_numbers()["held"] == 0 and chat.pin_numbers()["pinned"] == 0
    h.clock.advance(2.5)  # past the interval between held pictures
    assert chat.hold()[0] == 409  # nor is anything pinned once the stop began


def test_chat_validation_needs_chat(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    assert main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", "x", "--chat-validation"],
                devices=fake_devices(ThreadedSource())) == 1
    assert "--chat-validation needs --chat" in capsys.readouterr().err


def test_sentinel_run_offers_chat_only_with_its_flag_and_says_it_is_not_admitted(tmp_path, capsys, monkeypatch) -> None:
    import http.client
    import re

    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    assert main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", "x", "--status-port", "0",
                 "--chat"], devices=fake_devices(ThreadedSource())) == 1
    assert capsys.readouterr().err.strip() == "run: --chat needs the status page (--status-port other than 0)"

    port = free_port()
    seen: list[Any] = []

    def on_read(reads: int) -> None:
        if reads == 15:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
            page = conn.getresponse().read().decode()
            token = re.search(r'data-token="([0-9a-f]{32})"', page)
            conn.request("POST", "/chat", body=b'{"question": "Is the door open?"}', headers={
                "Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
                "X-Sentinel-Token": token[1] if token else ""})
            response = conn.getresponse()
            seen.extend([page, response.status, json.loads(response.read())])
            conn.close()
        if reads == 25:
            os.kill(os.getpid(), signal.SIGTERM)

    code = main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", str(port), "--chat"], devices=fake_devices(ThreadedSource(1000, on_read=on_read)))
    out = capsys.readouterr()
    assert code == 0, out.err
    page, status, answer = seen
    # Beta.2 fix19: --chat without --scene is neither of the two setups an approval can cover, and says so. (From
    # the registration of Check 23 until fix19 this test failed: it still expected the reason of a build without any
    # record, while the build carried one and named it in the reason.)
    reason = ("not admitted: this run is neither of the two setups an approval can cover (its features are neither "
              "setup's), so chat stays unavailable")
    assert 'data-chat-state="unavailable"' in page and "neither of the two setups an approval can cover" in page
    assert (status, answer) == (503, {"state": "unavailable", "reason": reason})
    lines = [json.loads(line) for line in out.out.splitlines()]
    assert lines[0]["startup"]["chat"] == {"state": "unavailable", "reason": reason}
    assert lines[0]["startup"]["chat_admission"]["difference"] == "features"
    assert "Is the door open?" not in out.out + out.err


# ---------------------------------------------------------------- incident snapshots (D70)

FIRE = json.dumps({"persons_visible": 0, "fire_or_smoke": True, "threat": "high", "observations": [],
                   "uncertainty": "low", "summary": "Smoke near the window."})


def labelled(n: int) -> Any:
    return SimpleNamespace(shape=(480, 640, 3), label=f"<frame-{n}>")


class ManualAnalyzer:
    """A SceneAnalyzer the test completes by hand, so a result can arrive after its frame left every store."""

    revision = "1+manual"

    def __init__(self) -> None:
        self.jobs: list[Any] = []
        self.inbox: list[tuple[str, WorkerOutcome]] = []
        self.counters: dict[str, int] = {}

    def start(self) -> None:
        pass

    def stop(self, timeout_s: float) -> bool:
        return True

    def submit(self, job: Any) -> None:
        self.jobs.append(job)

    def cancel(self, job_id: str) -> None:
        pass

    def drain(self) -> list[tuple[str, WorkerOutcome]]:
        out, self.inbox = self.inbox, []
        return out

    def complete(self, job: Any, text: str) -> None:
        self.inbox.append((job.job_id, WorkerOutcome.completed(job.job_id, text)))


def snapshot_row(h: Harness) -> tuple:
    wait_for(lambda: h.rows("SELECT count(*) FROM incident_snapshots") == [(1,)])
    return h.rows("SELECT incident_id, state, reason, stream_epoch, frame_seq, file_name FROM incident_snapshots")[0]


def trigger(h: Harness) -> Any:
    payload = h.rows("SELECT payload FROM incident_evidence WHERE phase = 'entered' ORDER BY evidence_seq LIMIT 1")
    return ZoneObservation.model_validate_json(payload[0][0]).last_source


def test_an_incident_snapshot_is_the_frame_its_opening_observation_came_from(tmp_path) -> None:
    h = Harness(tmp_path, snapshots=True)
    h.writer.start()  # type: ignore[union-attr]
    try:
        n = 0
        while not h.outbox_rows():
            h.frame(image=labelled(n))
            n += 1
        for _ in range(5):  # the person stays: newer frames, the same incident
            h.frame(image=labelled(n))
            n += 1
        incident_id, state, reason, epoch, seq, name = snapshot_row(h)
    finally:
        assert h.writer.stop(5.0)  # type: ignore[union-attr]
    source = trigger(h)
    assert (state, reason, epoch, seq) == ("saved", None, source.stream_epoch, source.frame_seq)
    data = (tmp_path / "snapshots" / name).read_bytes()
    assert f"<frame-{source.frame_seq}>".encode() in data and f"<frame-{n - 1}>".encode() not in data
    detail = read_incident(tmp_path / "sentinel.db", incident_id)["snapshot"]
    assert detail["file"] == "verified" and detail["frame"] == {"stream_epoch": 1, "frame_seq": source.frame_seq}
    assert h.runtime.snapshot()["components"]["snapshots"]["writer"]["queued"] == 1
    assert h.runtime.preview is None and "preview" not in h.runtime.snapshot()["components"]  # snapshots alone


def test_a_later_observation_that_joins_the_incident_keeps_its_snapshot(tmp_path) -> None:
    h = Harness(tmp_path, snapshots=True)
    h.writer.start()  # type: ignore[union-attr]
    try:
        n = 0
        while not h.outbox_rows():
            h.frame(image=labelled(n))
            n += 1
        for _ in range(20):  # 1.3 s without the person: the episode ends
            h.frame([], image=labelled(n))
            n += 1
        for _ in range(10):  # back in the zone: a new episode, joining the same unresolved incident
            h.frame(image=labelled(n))
            n += 1
        snapshot_row(h)
    finally:
        assert h.writer.stop(5.0)  # type: ignore[union-attr]
    entered = h.rows("SELECT incident_id FROM incident_evidence WHERE phase = 'entered'")
    assert len(entered) == 2 and len(set(entered)) == 1  # two episodes, one incident
    assert h.runtime.snapshot()["records"]["record_joined"] == 1
    assert h.rows("SELECT frame_seq FROM incident_snapshots") == [(trigger(h).frame_seq,)]  # the opening frame's
    assert h.writer.status()["writer"] == {"queued": 1, "saved": 1}  # type: ignore[union-attr]  # no job for the join


def test_a_delayed_record_still_saves_the_frame_that_triggered_it(tmp_path) -> None:
    h = Harness(tmp_path, snapshots=True, flaky={"before": 2})  # recorded only on the third try, 2 s later
    h.writer.start()  # type: ignore[union-attr]
    pinned = []
    try:
        for n in range(45):
            h.frame(image=labelled(n))
            pinned.append(h.runtime.snapshot()["components"]["snapshots"]["pinned_frames"])
        incident_id, state, _, _, seq, name = snapshot_row(h)
    finally:
        assert h.writer.stop(5.0)  # type: ignore[union-attr]
    source = trigger(h)
    assert h.runtime.snapshot()["records"]["record_created"] == 1 and seq == source.frame_seq
    assert f"<frame-{source.frame_seq}>".encode() in (tmp_path / "snapshots" / name).read_bytes()
    assert max(pinned) == 1 and pinned[-1] == 0  # its image waited with it, then was released


def hazard_harness(tmp_path: Path) -> tuple[Harness, ManualAnalyzer, Any]:
    """A hazard candidate from two fire reports; returns the second report's job, not yet completed."""
    analyzer = ManualAnalyzer()
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, RecentImages()), snapshots=True)  # type: ignore[arg-type]
    h.writer.start()  # type: ignore[union-attr]
    n = 0
    h.frame([], image=labelled(n))
    analyzer.complete(analyzer.jobs[0], FIRE)
    while len(analyzer.jobs) < 2:
        n += 1
        h.frame([], dt=0.5, image=labelled(n))
    h.n = n  # type: ignore[attr-defined]
    return h, analyzer, analyzer.jobs[1]


def test_a_hazard_snapshot_is_its_scene_report_s_frame(tmp_path) -> None:
    h, analyzer, job = hazard_harness(tmp_path)
    try:
        h.frame([], image=labelled(h.n + 1))  # type: ignore[attr-defined]
        analyzer.complete(job, FIRE)
        h.frame([], image=labelled(h.n + 2))  # type: ignore[attr-defined]
        incident_id, state, _, _, seq, name = snapshot_row(h)
    finally:
        assert h.writer.stop(5.0)  # type: ignore[union-attr]
    assert h.rows("SELECT kind FROM incidents") == [("scene.fire_smoke_candidate",)]
    assert (state, seq) == ("saved", job.frame.frame_seq)
    assert f"<frame-{job.frame.frame_seq}>".encode() in (tmp_path / "snapshots" / name).read_bytes()


def test_a_triggering_frame_that_is_gone_is_recorded_missing_and_never_replaced(tmp_path) -> None:
    h, analyzer, job = hazard_harness(tmp_path)
    try:
        for k in range(1, 7):  # the report is still current, but its frame left every image store
            h.frame([], dt=0.1, image=labelled(h.n + k))  # type: ignore[attr-defined]
        analyzer.complete(job, FIRE)
        h.frame([], image=labelled(h.n + 7))  # type: ignore[attr-defined]
        incident_id, state, reason, _, seq, name = snapshot_row(h)
    finally:
        assert h.writer.stop(5.0)  # type: ignore[union-attr]
    assert (state, reason, seq, name) == ("missing", "frame_not_retained", job.frame.frame_seq, None)
    assert list((tmp_path / "snapshots").iterdir()) == []
    page = render_incident_html({**read_incident(tmp_path / "sentinel.db", incident_id), "generated_utc": "x"})
    assert "no other frame was substituted" in page and "<img" not in page


def test_snapshots_are_off_by_default(tmp_path) -> None:
    h = Harness(tmp_path)
    h.until_incident()
    assert "snapshots" not in h.runtime.snapshot()["components"]
    assert not (tmp_path / "snapshots").exists() and h.rows("SELECT count(*) FROM incident_snapshots") == [(0,)]
    assert h.runtime._recent is None  # type: ignore[attr-defined]  # no frame image is held for anything


def test_the_database_stays_open_while_the_snapshot_writer_runs(tmp_path) -> None:
    from sentinel.demo_runtime import Assembly

    db = Database.open(tmp_path / "sentinel.db")
    assembly = Assembly(runtime=None, database=db)  # type: ignore[arg-type]
    assert assembly.close({"stopped": {"outbox": True, "snapshots": False}}) is False
    db.connection.execute("SELECT 1")  # still open
    assert assembly.close({"stopped": {"outbox": True, "snapshots": True}}) is True


def test_an_unusable_snapshot_directory_refuses_before_any_model_loads(tmp_path) -> None:
    from sentinel.incidents.snapshots import SnapshotPolicy

    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "snapshots").symlink_to(tmp_path / "elsewhere")
    calls: list[str] = []
    with pytest.raises(StartupRefused) as refused:
        assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine", snapshots=SnapshotPolicy()),
                 fake_devices(ThreadedSource(), calls=calls), FakeClock())
    assert refused.value.label == "snapshots: not_a_directory" and calls == []
    Database.open(tmp_path / "sentinel.db").close()  # the database was released


# The reference device's root volume, and its free space when a full suite's own temporary files had taken it under
# the production reserve (Python 3.12 suite on fec146a, 26 November 2026: the store recorded the snapshot as missing,
# reason free_space_reserve). The reserve is max(1 GB, 10 % of the volume) = 12,388,792,320 bytes there.
DEVICE_VOLUME_BYTES = 123_887_923_200
ROOMY_VOLUME = SimpleNamespace(total=DEVICE_VOLUME_BYTES, free=50_000_000_000)
UNDER_THE_RESERVE = SimpleNamespace(total=DEVICE_VOLUME_BYTES, free=11_551_256_576)


def snapshot_volume(monkeypatch: pytest.MonkeyPatch, usage: Any) -> dict[str, list[Any]]:
    """Make the snapshot store that ``sentinel run`` builds read ``usage`` as its folder's volume, through the store's
    own ``disk_usage`` argument; everything else, the run's policy and so the production reserve included, stays what
    the run gives it. Without this, whether a run's snapshot is saved depends on how full the test volume happens to
    be (a full session's temporary files took the reference device's under the reserve). Returns the policies the
    stores were built with and the folders each disk reading was asked about."""
    import sentinel.demo_runtime as demo_runtime

    real = demo_runtime.SnapshotStore
    seen: dict[str, list[Any]] = {"policies": [], "read": []}

    def reading(path: Path) -> Any:
        seen["read"].append(Path(path))
        return usage

    def store(*args: Any, **kwargs: Any) -> SnapshotStore:
        assert "disk_usage" not in kwargs  # the run passes none: in production the store reads the real volume
        built = real(*args, disk_usage=reading, **kwargs)
        seen["policies"].append(built.policy)
        return built

    monkeypatch.setattr(demo_runtime, "SnapshotStore", store)
    return seen


def production_reserve(policies: list[SnapshotPolicy]) -> bool:
    """The run built one store, with the default policy, whose reserve is the production one (1 GB or 10 %)."""
    return (policies == [SnapshotPolicy()]
            and (policies[0].reserve_min_bytes, policies[0].reserve_fraction) == (1_000_000_000, 0.10))


def test_sentinel_run_saves_shows_and_keeps_the_snapshot_across_a_restart(tmp_path, capsys, monkeypatch) -> None:
    """The success path, on a deterministic roomy volume reading (``snapshot_volume``); its control, under the
    reserve, is the next test, and the store's own reserve test is in test_incident_snapshots.py."""
    import http.client
    import stat

    from sentinel.status_page import StatusServer
    from sentinel.storage.database import connect_reader

    volume = snapshot_volume(monkeypatch, ROOMY_VOLUME)
    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\nzones:\n"
                      "  - {zone_id: room, rule: restricted, polygon: [[0, 0], [1, 0], [1, 1], [0, 1]], "
                      "min_duration_s: 0.2}\n")
    data_dir = tmp_path / "data"
    port = free_port()
    fetched: dict[str, tuple[int, dict[str, str], bytes]] = {}

    def fetch(name: str, path: str, server_port: int = port) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", server_port, timeout=5)
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{server_port}"})
        response = conn.getresponse()
        fetched[name] = (response.status, dict(response.getheaders()), response.read())
        conn.close()

    def saved() -> str | None:
        try:
            reader = connect_reader(data_dir / "sentinel.db")
        except sqlite3.Error:
            return None
        try:
            row = reader.execute("SELECT incident_id FROM incident_snapshots WHERE state = 'saved'").fetchone()
        except sqlite3.Error:
            row = None
        reader.close()
        return None if row is None else row[0]

    def on_read(reads: int) -> None:
        if 40 <= reads and "jpg" not in fetched:
            incident_id = saved()
            if incident_id is not None:
                fetched["id"] = (0, {}, incident_id.encode())
                fetch("status", "/")
                fetch("page", f"/incidents/{incident_id}")
                fetch("jpg", f"/incidents/{incident_id}/snapshot.jpg")
                fetch("download", f"/incidents/{incident_id}/snapshot/download")
        if "jpg" in fetched or reads == 600:
            os.kill(os.getpid(), signal.SIGTERM)

    backend = FakeBackend()
    backend.script.extend([PERSON] * 1000)
    devices = fake_devices(ThreadedSource(1000, on_read=on_read), backend)
    devices.encode = label_encode
    code = main(["run", str(config), "--data-dir", str(data_dir), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", str(port), "--snapshots"], devices=devices)
    out = capsys.readouterr()
    assert code == 0, out.err
    assert production_reserve(volume["policies"]) and set(volume["read"]) == {data_dir / "snapshots"}
    incident_id = fetched["id"][2].decode()
    status, headers, page = fetched["page"]
    assert status == 200 and f'<img src="/incidents/{incident_id}/snapshot.jpg"' in page.decode()
    status_html = fetched["status"][2].decode()
    row = status_html[status_html.index("<span class=name>incident snapshots</span>"):]
    assert row.startswith("<span class=name>incident snapshots</span><span class='fs inl'><span class=cur>"
                          "<span class=\"badge k-ok\">") and "Running</span>" in row[:400]
    assert fetched["jpg"][0] == 200 and fetched["jpg"][2] == fetched["download"][2]
    assert fetched["download"][1]["Content-Disposition"] == f'attachment; filename="sentinel-{incident_id}.jpg"'
    lines = [json.loads(line) for line in out.out.splitlines()]
    assert "live_preview" not in lines[0]["startup"]  # --snapshots does not turn the live view on
    startup = lines[0]["startup"]["snapshots"]
    assert startup["removed_temporary"] == 0 and startup["policy"]["retention_s"] == 7 * 86400.0
    assert lines[-1]["shutdown"]["stopped"]["snapshots"] is True and lines[-1]["database_closed"] is True
    folder = data_dir / "snapshots"
    (picture,) = folder.iterdir()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700 and stat.S_IMODE(picture.stat().st_mode) == 0o600
    for secret in ("hunter2", "192.0.2.10", "rtsp://"):
        assert secret not in out.out + out.err + page.decode()
    # After the restart: the next runtime opens the same data directory, and the page still serves the same file.
    Database.open(data_dir / "sentinel.db").close()
    later = StatusServer(0, lambda: {"runtime": {"state": "running"}}, data_dir / "sentinel.db")
    later.start()
    try:
        fetch("after", f"/incidents/{incident_id}/snapshot.jpg", later.address[1])
    finally:
        assert later.stop(2.0)
    assert fetched["after"][0] == 200 and fetched["after"][2] == fetched["jpg"][2]


def test_sentinel_run_saves_no_snapshot_under_the_free_space_reserve_and_says_why(tmp_path, capsys, monkeypatch) -> None:
    """The control of the success path, through the same ``sentinel run --snapshots``: with the production reserve
    and the reference device's own volume reading when its full suite failed (11,551,256,576 bytes free of
    123,887,923,200, under the 12,388,792,320 reserved), the incident is recorded, its snapshot is recorded as missing
    by the fixed reason, no picture is written, and the status and the incident's page say why."""
    import http.client

    from sentinel.storage.database import connect_reader

    volume = snapshot_volume(monkeypatch, UNDER_THE_RESERVE)
    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\nzones:\n"
                      "  - {zone_id: room, rule: restricted, polygon: [[0, 0], [1, 0], [1, 1], [0, 1]], "
                      "min_duration_s: 0.2}\n")
    data_dir = tmp_path / "data"
    port = free_port()
    seen: dict[str, Any] = {}

    def fetch(path: str) -> bytes:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
        body = conn.getresponse().read()
        conn.close()
        return body

    def recorded() -> list[tuple[str, str, str | None]]:
        try:
            reader = connect_reader(data_dir / "sentinel.db")
        except sqlite3.Error:
            return []
        try:
            rows = reader.execute("SELECT incident_id, state, reason FROM incident_snapshots").fetchall()
        except sqlite3.Error:
            rows = []
        reader.close()
        return [tuple(row) for row in rows]

    def on_read(reads: int) -> None:
        if 40 <= reads and "rows" not in seen:
            rows = recorded()
            # the store records the row, then its problem; the runtime publishes that in a later step's status
            status = json.loads(fetch("/status.json")) if rows else None
            if status is not None and status["components"]["snapshots"]["problem"] is not None:
                seen.update(rows=rows, status=status, page=fetch(f"/incidents/{rows[0][0]}").decode())
        if "rows" in seen or reads == 600:
            os.kill(os.getpid(), signal.SIGTERM)

    backend = FakeBackend()
    backend.script.extend([PERSON] * 1000)
    devices = fake_devices(ThreadedSource(1000, on_read=on_read), backend)
    devices.encode = label_encode
    code = main(["run", str(config), "--data-dir", str(data_dir), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", str(port), "--snapshots"], devices=devices)
    out = capsys.readouterr()
    assert code == 0, out.err
    assert production_reserve(volume["policies"]) and set(volume["read"]) == {data_dir / "snapshots"}
    [(incident_id, state, reason)] = seen["rows"]
    assert (state, reason) == ("missing", "free_space_reserve")
    assert list((data_dir / "snapshots").iterdir()) == []
    assert seen["status"]["components"]["snapshots"]["problem"] == "free_space_reserve"
    assert "saving it would have left less free space than the reserve" in seen["page"]
    assert f"/incidents/{incident_id}/snapshot.jpg" not in seen["page"]


# ---------------------------------------------------------------- D99: features turned off and on at runtime


def scene_and_chat(tmp_path: Path, **options: Any) -> tuple[Harness, ThreadedSceneAnalyzer]:
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, REPORT), images,
                                     revision="1+lfm2")
    h = Harness(tmp_path, scene=SceneRuntime(analyzer, images), chat=True,
                chat_run=lambda question, image, abort=None, max_tokens=None: ("A chair by the window.", False),
                chat_validation=True,
                feature_controls=True, **options)
    return h, analyzer


def item(h: Harness, name: str) -> dict[str, Any]:
    return h.runtime.snapshot()["features"]["items"][name]


def test_scene_analysis_turned_off_submits_nothing_holds_no_report_and_keeps_the_model_for_chat(tmp_path) -> None:
    h, analyzer = scene_and_chat(tmp_path)
    h.runtime.start()
    try:
        h.frame()
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        h.frame()
        assert h.live()["scene"] == SceneStatus.REPORTED.value and item(h, "scene")["actual"] == "running"
        controls = h.runtime.controls
        assert controls.request("scene", "off")[0] == 202
        pending = h.runtime._features_view()["items"]["scene"]  # type: ignore[attr-defined]  # before the loop's step
        assert (pending["requested"], pending["actual"], pending["why"]) == ("off", "stopping", "pending")
        h.frame()  # the loop applies it at its next step
        submitted = analyzer.counters["submitted"]
        live = h.live()
        assert (live["scene"], live["scene_reason"], live["scene_analysis"]) == (
            SceneStatus.NO_CURRENT_RESULT.value, "scene analysis turned off", "disabled")  # no report is current
        for _ in range(80):  # five seconds of frames: no scene check is submitted
            h.frame()
        assert analyzer.counters["submitted"] == submitted
        assert analyzer._periodic_paused is True  # session 114: no periodic job is expected to end a question
        component = h.runtime.snapshot()["components"]["scene"]
        assert component["state"] == "disabled" and component["paused"] is True
        assert (item(h, "scene")["actual"], item(h, "scene")["why"]) == ("off", "turned_off")
        assert h.runtime.chat.availability()["state"] == "available"  # the model stays loaded; chat may ask it
        code, accepted = h.runtime.chat.ask(ChatQuestion("What is visible?"))
        assert code == 202
        wait_for(lambda: h.runtime.chat.poll(accepted["job"])[1]["state"] == "answered")
        assert controls.request("scene", "on")[0] == 202
        h.frame()
        wait_for(lambda: analyzer.counters["submitted"] > submitted)  # checks resume, from nothing
        assert analyzer._periodic_paused is False
        h.idle(0.0)
        assert item(h, "scene")["actual"] == "running" and h.runtime.snapshot()["degraded"] == []
    finally:
        h.runtime.shutdown()
    records = h.runtime.drain_control_records()
    assert [(r["feature"], r["requested"], r["result"]) for r in records] == [("scene", "off", "applied"),
                                                                            ("scene", "on", "applied")]


def test_chat_turned_off_refuses_questions_and_scene_analysis_goes_on(tmp_path) -> None:
    h, analyzer = scene_and_chat(tmp_path)
    h.runtime.start()
    try:
        h.frame()
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        assert h.runtime.controls.request("chat", "off")[0] == 202
        h.frame()
        assert h.runtime.chat.availability() == {"state": "off", "reason": "chat is turned off in Features"}
        code, refused = h.runtime.chat.ask(ChatQuestion("What is visible?"))
        assert code == 503 and refused["state"] == "off"
        submitted = analyzer.counters["submitted"]
        for _ in range(70):
            h.frame()
        assert analyzer.counters["submitted"] > submitted  # scene analysis was not touched
        assert item(h, "chat")["actual"] == "off" and item(h, "scene")["actual"] == "running"
        assert item(h, "chat")["validation"] == "validation_run"
    finally:
        h.runtime.shutdown()


def test_the_live_view_turned_off_makes_keeps_and_sends_no_picture(tmp_path) -> None:
    h = Harness(tmp_path, live_preview=True, feature_controls=True)
    h.runtime.start()
    try:
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="seen"))
        preview = h.runtime.preview
        assert preview.next_frame(None, 2.0).picture is not None
        assert h.runtime.controls.request("live_view", "off")[0] == 202
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="unseen"))
        answer = preview.next_frame(None, 2.0)
        assert answer.picture is None and answer.view["state"] == "paused"
        assert preview.view(with_picture=True)["picture"] is None and preview.summary()["pictures_kept"] == 0
        encodes = preview.summary()["counters"]["encodes"]
        for _ in range(10):
            h.frame()
            assert preview.encode_newest() == "paused"
        assert preview.summary()["counters"]["encodes"] == encodes and item(h, "live_view")["actual"] == "off"
        assert h.runtime.controls.request("live_view", "on")[0] == 202
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="again"))
        assert preview.next_frame(None, 2.0).picture is not None
    finally:
        h.runtime.shutdown()


def test_snapshots_turned_off_are_recorded_missing_and_saved_ones_are_kept(tmp_path) -> None:
    h = Harness(tmp_path, snapshots=True, feature_controls=True)
    h.runtime.start()
    try:
        assert h.runtime.controls.request("snapshots", "off")[0] == 202
        n = 0
        while not h.outbox_rows():
            h.frame(image=labelled(n))
            n += 1
        wait_for(lambda: h.rows("SELECT state FROM incident_snapshots"))
        (state, reason), = h.rows("SELECT state, reason FROM incident_snapshots")
        assert (state, reason) == ("missing", "snapshots_off")  # said so; no other frame substituted
        detail = read_incident(tmp_path / "sentinel.db", h.rows("SELECT incident_id FROM incidents")[0][0])["snapshot"]
        assert detail["text"] == ("missing: snapshots were turned off in Features when this incident was recorded; "
                                  "no other frame was substituted")
        assert not list((tmp_path / "snapshots").glob("snap-*.jpg")) and h.runtime._pinned == {}  # type: ignore[attr-defined]
        h.idle(0.0)  # the status as the loop reports it at its next step
        assert item(h, "snapshots")["actual"] == "off"
    finally:
        h.runtime.shutdown()


def test_turning_snapshots_off_deletes_no_saved_snapshot(tmp_path) -> None:
    h = Harness(tmp_path, snapshots=True, feature_controls=True)
    h.runtime.start()
    try:
        n = 0
        while not h.outbox_rows():
            h.frame(image=labelled(n))
            n += 1
        wait_for(lambda: h.rows("SELECT state FROM incident_snapshots WHERE state = 'saved'"))
        saved = sorted((tmp_path / "snapshots").glob("snap-*.jpg"))
        assert h.runtime.controls.request("snapshots", "off")[0] == 202
        for _ in range(30):
            h.frame(image=labelled(n))
            n += 1
        assert sorted((tmp_path / "snapshots").glob("snap-*.jpg")) == saved and saved
        assert h.rows("SELECT state FROM incident_snapshots") == [("saved",)]
    finally:
        h.runtime.shutdown()


def test_what_this_run_did_not_start_says_so_and_cannot_be_switched(tmp_path) -> None:
    h = Harness(tmp_path, feature_controls=True)
    h.runtime.start()
    try:
        h.frame()
        view = h.runtime.snapshot()["features"]
        assert view["accepting"] is True
        for name in ("face", "scene", "chat", "live_view", "snapshots"):
            assert (view["items"][name]["actual"], view["items"][name]["why"],
                    view["items"][name]["switchable"]) == ("off", "not_started", False), name
            assert h.runtime.controls.request(name, "on")[0] == 409
        processed = h.runtime.snapshot()["frames"]["processed"]
        h.frame()
        assert h.runtime.snapshot()["frames"]["processed"] == processed + 1  # core monitoring never paused
    finally:
        h.runtime.shutdown()
    plain = Harness(tmp_path / "plain")
    plain.frame()
    assert "features" not in plain.runtime.snapshot() and plain.runtime.controls is None  # off by default


def test_rapid_toggles_coalesce_and_changes_while_not_running_are_refused(tmp_path) -> None:
    h = Harness(tmp_path, live_preview=True, feature_controls=True)
    controls = h.runtime.controls
    assert controls.request("live_view", "off")[0] == 202
    h.frame()  # not started yet: the loop refuses rather than applies
    assert h.runtime.drain_control_records()[0]["result"] == "refused"
    h.runtime.start()
    try:
        for state in ("on", "off", "on", "off"):  # before the loop's next step: only the last waits
            controls.request("live_view", state)
        assert [c.on for c in controls._waiting.values()] == [False]  # type: ignore[attr-defined]
        h.frame()
        assert h.runtime.preview.paused is True
        assert [(r["requested"], r["result"]) for r in h.runtime.drain_control_records()] == [("off", "applied")]
        assert controls.view()["counters"]["replaced"] == 3
    finally:
        h.runtime.shutdown()


def test_sentinel_run_with_feature_controls_keeps_the_key_in_its_private_file_only(tmp_path, capsys, monkeypatch) -> None:
    """D99 end to end: the key is written 0600 in the data directory after startup, never printed; a change made with
    it through the page is applied by the loop and printed once as a control line; the key file is gone at the stop."""
    import http.client
    import stat as stat_

    monkeypatch.setenv("SENTINEL_RTSP_URL", FAKE_URL)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    port = free_port()
    data = tmp_path / "data"
    seen: dict[str, Any] = {}

    def post(path: str, body: bytes, key: str) -> int:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        page = json.loads(get("/status.json?page=1"))
        conn.request("POST", path, body=body, headers={
            "Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
            "X-Sentinel-Token": page["page"]["token"], "X-Sentinel-Control": key})
        status = conn.getresponse().status
        conn.close()
        return status

    def get(path: str) -> str:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
        text = conn.getresponse().read().decode()
        conn.close()
        return text

    def act(reads: int) -> None:
        if reads == 12:
            path = data / "control-key"
            seen["mode"] = stat_.S_IMODE(path.stat().st_mode)
            seen["key"] = path.read_text().strip()
            seen["wrong"] = post("/features", b'{"feature": "live_view", "state": "off"}', "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF")
            seen["right"] = post("/features", b'{"feature": "live_view", "state": "off"}', seen["key"])
        if reads == 20:
            seen["status"] = get("/status.json")
            seen["pages"] = get("/") + seen["status"] + get("/status.json?page=1")
        if reads == 25:
            os.kill(os.getpid(), signal.SIGTERM)

    code = main(["run", str(config), "--data-dir", str(data), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", str(port), "--live-preview", "--feature-controls"],
                devices=fake_devices(ThreadedSource(on_read=act)))
    out = capsys.readouterr()
    assert code == 0, out.err
    assert seen["mode"] == 0o600 and (seen["wrong"], seen["right"]) == (403, 202)
    lines = [json.loads(line) for line in out.out.splitlines()]
    assert lines[0]["startup"]["feature_controls"] == {"face": False, "scene": False, "chat": False,
                                                       "live_view": True, "snapshots": False}
    controls = [line for line in lines if line.get("control") == "feature"]
    assert [(c["feature"], c["requested"], c["result"]) for c in controls] == [("live_view", "off", "applied")]
    assert lines[-1]["shutdown"]["stopped"]["control_key_removed"] is True and not (data / "control-key").exists()
    for form in (seen["key"], seen["key"].replace("-", "")):
        assert form not in out.out + out.err + seen["pages"]
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence  # the evidence profiles declare every new field exactly

    (tmp_path / "run.jsonl").write_text(out.out)
    (tmp_path / "status-n1.json").write_text(seen["status"])
    assert json.loads(seen["status"])["features"]["items"]["live_view"]["actual"] == "off"
    assert face_evidence.read(tmp_path / "run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(tmp_path / "status-n1.json", "f2").nonconforming == []


def test_feature_controls_need_the_status_page(tmp_path, capsys) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    code = main(["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", str(tmp_path / "x.engine"),
                 "--status-port", "0", "--feature-controls"], devices=fake_devices(ThreadedSource()))
    assert code == 1 and "--feature-controls needs the status page" in capsys.readouterr().err
