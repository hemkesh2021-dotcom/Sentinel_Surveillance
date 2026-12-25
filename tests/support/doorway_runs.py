"""Synthetic doorway scenes through the edge core's zone rules, the incident service and the dashboard's own reads
(beta.2 doorway batch). No camera, no model, no picture: a scene is a ``sentinel.replay`` timeline on a fake clock,
its rule observations are recorded into a temporary database as the runtime records them, and what an operator is
shown is rendered by the status page's own functions from that database.

``Scene`` scripts one camera's frames on a 15 fps grid: who is detected where, when frames stop arriving (a stall), when
the stream reconnects. ``run_scene`` replays it and returns everything a test compares: the rule's observations as
emitted, the evidence rows as stored, the overview's document and text, and each case's page.
"""

from __future__ import annotations

import html
import itertools
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sentinel.config import NotificationsConfig, parse_config
from sentinel.incidents.entries import presence_view
from sentinel.incidents.service import IncidentService
from sentinel.incidents.signals import signal_from_zone
from sentinel.media.clock import FakeClock
from sentinel.replay import FrameEvent, ReplayDriver, Timeline
from sentinel.rules.zones import ZoneObservation
from sentinel.runtime import EdgeCore
from sentinel.status_page import build_status, incident_regions, read_incident, read_store, status_regions
from sentinel.storage.database import Database

FRAME_MS = 66  # the substream's ~15 fps
TICK_MS = 250  # a step without a frame, as the runtime takes when none arrives
T0 = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
# A floor zone in the lower right of the picture, as tests/replay/zone_harness.py has it.
DOOR = [[0.6, 0.6], [1.0, 0.6], [1.0, 1.0], [0.6, 1.0]]
INSIDE = [0.65, 0.2, 0.85, 0.9]  # the foot point (0.75, 0.9) is in the zone
INSIDE_2 = [0.75, 0.25, 0.95, 0.92]  # another person in the zone, beside the first
OUTSIDE = [0.05, 0.2, 0.25, 0.9]  # elsewhere in the room
JUST_OUTSIDE = [0.47, 0.2, 0.67, 0.9]  # the foot point (0.57, 0.9) is just left of the zone's edge


def door(**overrides: Any) -> dict[str, Any]:
    return {"zone_id": "door", "polygon": DOOR, **overrides}


class Scene:
    """A scripted scene. ``see`` places one tracked person for a stretch of frames; stretches of different tracks may
    overlap. Frames arrive on the grid from the first ``connect`` to ``end_ms`` except during ``stall``s (no frame at
    all) and between a ``disconnect`` and the next ``connect``."""

    def __init__(self, name: str = "doorway", *, width: int = 640, height: int = 480) -> None:
        self.name, self.width, self.height = name, width, height
        self._seen: list[tuple[int, int, int, list[float], str]] = []  # (from, until, track, box, status)
        self._stalls: list[tuple[int, int]] = []
        self._links: list[tuple[int, str]] = [(0, "connect")]
        self._paths: list[tuple[int, list[tuple[int, float, float]], float, float, str]] = []

    def see(self, track: int, box: list[float], start_ms: int, end_ms: int, *, status: str = "confirmed") -> Scene:
        self._seen.append((start_ms, end_ms, track, box, status))
        return self

    def path(self, track: int, points: list[tuple[int, float, float]], *, width: float = 0.08, height: float = 0.2,
             status: str = "confirmed") -> Scene:
        """One tracked person whose foot point (the bottom centre of their box) moves in straight lines between
        ``points`` (ms, x, y): detected on every frame from the first point's time up to, not including, the last
        point's. ``width`` and ``height`` are the box's."""
        self._paths.append((track, sorted(points), width, height, status))
        return self

    def stand(self, track: int, x: float, y: float, start_ms: int, end_ms: int, **box: Any) -> Scene:
        return self.path(track, [(start_ms, x, y), (end_ms, x, y)], **box)

    def stall(self, start_ms: int, end_ms: int) -> Scene:
        self._stalls.append((start_ms, end_ms))
        return self

    def reconnect(self, down_ms: int, up_ms: int) -> Scene:
        self._links += [(down_ms, "disconnect"), (up_ms, "connect")]
        return self

    def _connected(self, at_ms: int) -> bool:
        state = None
        for when, what in sorted(self._links):
            if when <= at_ms:
                state = what
        return state == "connect"

    def timeline(self, end_ms: int) -> Timeline:
        return Timeline.parse("\n".join(json.dumps(line) for line in self.lines(end_ms)), source=self.name)

    def lines(self, end_ms: int) -> list[dict[str, Any]]:
        """The scene as a replay timeline's lines (the header, then one event a connect, disconnect or frame)."""
        lines: list[dict[str, Any]] = [{"event": "timeline", "name": self.name, "description": "a scripted doorway scene",
                                        "native_width": self.width, "native_height": self.height}]
        events: list[tuple[int, int, dict[str, Any]]] = [(when, 0, {"at_ms": when, "event": what})
                                                         for when, what in self._links]
        for at_ms in range(0, end_ms, FRAME_MS):
            if not self._connected(at_ms) or any(start <= at_ms < end for start, end in self._stalls):
                continue
            if any(when == at_ms for when, _ in self._links):
                continue  # the frame grid never shares an instant with a connect or disconnect
            persons = [{"track": track, "box": box, "status": status}
                       for start, end, track, box, status in self._seen if start <= at_ms < end]
            for track, points, width, height, status in self._paths:
                if not points[0][0] <= at_ms < points[-1][0]:
                    continue
                (t0, x0, y0), (t1, x1, y1) = next((a, b) for a, b in zip(points, points[1:]) if a[0] <= at_ms < b[0])
                part = (at_ms - t0) / (t1 - t0)
                x, y = x0 + (x1 - x0) * part, y0 + (y1 - y0) * part
                box = [max(0.0, x - width / 2), max(0.0, y - height), min(1.0, x + width / 2), y]
                persons.append({"track": track, "status": status, "box": [round(value, 4) for value in box]})
            events.append((at_ms, 1, {"at_ms": at_ms, "event": "frame", "persons": persons}))
        lines += [event for _, _, event in sorted(events, key=lambda item: (item[0], item[1]))]
        return lines


@dataclass
class DoorwayRun:
    observations: list[tuple[int, ZoneObservation]] = field(default_factory=list)  # (replay ms, as the rule emitted)
    outcomes: list[tuple[str, str, str | None]] = field(default_factory=list)  # (observation ID, outcome, incident)
    evidence: list[dict[str, Any]] = field(default_factory=list)  # the stored rows, in recorded order
    store: dict[str, Any] = field(default_factory=dict)  # the overview's document (read_store)
    overview: str = ""  # the overview's incident regions, as text
    overview_html: str = ""
    pages: dict[str, str] = field(default_factory=dict)  # incident -> its page, as text
    details: dict[str, dict[str, Any]] = field(default_factory=dict)  # incident -> its document (read_incident)
    alerts: int = 0
    snapshot: dict[str, Any] = field(default_factory=dict)
    lines: dict[str, dict[str, int]] = field(default_factory=dict)  # each zone's threshold line: what it counted

    @property
    def cases(self) -> list[dict[str, Any]]:
        return list(reversed(self.store["incidents"]["recent"]))  # oldest first

    def entries(self, index: int = 0) -> dict[str, Any]:
        """A case's presences as its own page reads them (every presence it lists, with the case's summary)."""
        return self.details[self.cases[index]["incident_id"]]["entries"]


def text_of(markup: str) -> str:
    return re.sub(r" ([.,;:])", r"\1", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split()))


def run_scene(scene: Scene | Timeline, work: Path, *, end_ms: int, zones: list[dict[str, Any]] | None = None,
              finished: bool = False, snapshot_extra: dict[str, Any] | None = None) -> DoorwayRun:
    """Replay ``scene`` to ``end_ms`` and read back what was stored and what the dashboard shows at that moment.
    ``finished``: read the database as a finished run's record (no running rule). ``snapshot_extra``: further keys of
    the runtime's status snapshot, as the runtime would publish them."""
    timeline = scene.timeline(end_ms) if isinstance(scene, Scene) else scene
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": zones or [door()]})
    clock = FakeClock(utc=T0)
    driver = ReplayDriver(timeline, clock=clock)
    origin = clock.monotonic_ns()
    core = EdgeCore(config, clock, None)
    work.mkdir(parents=True, exist_ok=True)
    db_path = work / "sentinel.db"
    db = Database.open(db_path)
    numbers = itertools.count(1)
    service = IncidentService(db, clock, incidents=config.incidents,
                              notifications=NotificationsConfig(channels=["telegram"]),
                              new_id=lambda now: f"inc-{now:%Y%m%dT%H%M%SZ}-{next(numbers):012x}")
    run = DoorwayRun()
    try:  # the runtime's coverage log (beta.2 doorway batch), fed each step's video state as the runtime feeds it
        from sentinel.coverage import CoverageLog
        try:
            coverage = CoverageLog(clock, config.freshness.track_expiry_ns)  # as the runtime makes it
        except TypeError:  # the build before the review of 17 December 2026: its log took no stall threshold
            coverage = CoverageLog(clock)
    except ImportError:  # a build before it: its snapshot has no coverage
        coverage = None

    def now_ms() -> int:
        return (clock.monotonic_ns() - origin) // 1_000_000

    def handle(output: Any) -> None:
        if coverage is not None:
            coverage.observe(output.state)
        for observation in output.zones:
            run.observations.append((now_ms(), observation))
            result = service.record(signal_from_zone(observation))
            run.outcomes.append((observation.observation_id, result.outcome.value, result.incident_id))

    def tick_until(target_ms: int) -> None:
        while target_ms - now_ms() > TICK_MS:
            clock.advance(ns=TICK_MS * 1_000_000)
            handle(core.tick(driver.stamper.current_stream))

    try:
        times = [event.at_ms + index * (event.every_ms or 0) if isinstance(event, FrameEvent) else event.at_ms
                 for event in timeline.events for index in range(event.repeat if isinstance(event, FrameEvent) else 1)]
        steps = driver.steps()
        for at_ms in times:
            tick_until(at_ms)
            step = next(steps)
            handle(core.tick(step.stream) if step.frame is None
                   else core.on_frame(step.frame, step.persons, step.stream))
        tick_until(end_ms)
        clock.advance(ns=max(0, end_ms - now_ms()) * 1_000_000)
        handle(core.tick(driver.stamper.current_stream))
        now = clock.utc_now()
        presence = None if finished else presence_view(*core.zone_presences())
        run.snapshot = {"runtime": {"state": "running", "camera_id": "cam-1", "updated_utc": now.isoformat()},
                        "zone_presence": presence,
                        **({} if coverage is None else {"coverage": coverage.view()}), **(snapshot_extra or {})}
        connection = db.connection
        columns = ("evidence_seq", "incident_id", "observation_id", "episode_id", "kind", "phase", "observed_utc",
                   "reason", "payload")
        run.evidence = [dict(zip(columns, row)) for row in connection.execute(
            f"SELECT {', '.join(columns)} FROM incident_evidence ORDER BY evidence_seq")]
        run.alerts = connection.execute("SELECT count(*) FROM outbox").fetchone()[0]
        run.lines = core.zone_lines() if hasattr(core, "zone_lines") else {}
    finally:
        db.close()
    run.store = _read_store(db_path, presence, finished)
    status = build_status(run.snapshot, run.store, now)
    if run.snapshot.get("coverage") is not None:  # as the status server adds it to a page's document
        status["coverage"] = run.snapshot["coverage"]
    regions = status_regions(status)
    run.overview_html = regions["incidents-meta"] + regions["incidents"]
    run.overview = text_of(run.overview_html)
    for incident in run.store["incidents"]["recent"]:
        detail = {"generated_utc": now.isoformat(),
                  **read_incident(db_path, incident["incident_id"], presence=presence, finished=finished)}
        run.details[incident["incident_id"]] = detail
        run.pages[incident["incident_id"]] = text_of("".join(incident_regions(detail).values()))
    return run


def _read_store(db_path: Path, presence: dict[str, Any] | None, finished: bool) -> dict[str, Any]:
    """The overview's document: the running store's, or, for a finished run's record, the same reads with
    ``finished`` (as the earlier-runs list makes them)."""
    if not finished:
        return read_store(db_path, presence=presence)
    from sentinel.incidents import entries as zone_entries
    from sentinel.status_page import connect_finished

    store = read_store(db_path)
    connection = connect_finished(db_path)
    try:
        for incident in store["incidents"]["recent"]:
            boot, mono = connection.execute("SELECT last_boot_id, last_mono_ns FROM incidents WHERE incident_id = ?",
                                            (incident["incident_id"],)).fetchone()
            incident["entries"] = zone_entries.case_entries(
                connection, incident["incident_id"], incident["kind"], incident["status"], boot_id=boot,
                last_mono_ns=mono, finished=True)
    finally:
        connection.close()
    return store
