"""V2-14 (demo form): rule observations from replays become durable incidents.

The runtime hands every zone observation and scene hazard candidate to the
incident service and may retry any of them (no acknowledgment, restart): the
database must end up the same. v1 had no incident record at all: alerts were
sent directly from the main loop (B0 snapshot), with in-memory cooldowns.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from core_harness import EMPTY_ROOM, SMOKE, run_core
from timeline_builder import TimelineBuilder
from zone_harness import IN_ZONE, OUTSIDE, person, run_zones, zone

from sentinel.alerts.outbox import DeliveryResult, DeliveryStatus, OutboxMessage, OutboxWorker
from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.incidents.service import IncidentService, IncidentStatus, RecordOutcome
from sentinel.incidents.signals import signal_from_hazard, signal_from_zone
from sentinel.media.clock import FakeClock
from sentinel.rules.scene_hazard import Severity
from sentinel.status_page import read_incident, read_store
from sentinel.storage.database import Database

UTC_START = datetime(2026, 10, 3, 17, 30, tzinfo=timezone.utc)  # 23:00 in Asia/Kolkata


def _service(path: Path) -> tuple[Database, IncidentService]:
    db = Database.open(path)
    return db, IncidentService(
        db,
        FakeClock(utc=UTC_START),
        incidents=IncidentsConfig(),
        notifications=NotificationsConfig(channels=["telegram"]),
    )


def test_zone_episodes_become_one_incident_and_retries_change_nothing(tmp_path: Path) -> None:
    timeline = (
        TimelineBuilder()
        .connect(0)
        .frames_until(3000, persons=person(IN_ZONE, track=1))
        .frames_until(5000, persons=person(OUTSIDE, track=1))
        # The tracker loses the person and re-identifies them as track 2: a new episode.
        .frames_until(9000, persons=person(IN_ZONE, track=2))
        .frames_until(11_000, persons=person(OUTSIDE, track=2))
        .build()
    )
    run = run_zones(timeline, zones=[zone()], utc_start=UTC_START)
    observations = [o for _, o in run.observations]
    assert [(o.track.track_id, o.phase.value) for o in observations] == [
        (1, "entered"), (1, "ended"), (2, "entered"), (2, "ended")
    ]

    db, incidents = _service(tmp_path / "sentinel.db")
    try:
        outcomes = [incidents.record(signal_from_zone(o)).outcome for o in observations]
        assert outcomes == [RecordOutcome.CREATED, RecordOutcome.ENDED_NOTED, RecordOutcome.JOINED, RecordOutcome.ENDED_NOTED]
        # The runtime never got to acknowledge them, and replays all four.
        retried = [incidents.record(signal_from_zone(o)).outcome for o in observations]
        assert retried == [RecordOutcome.DUPLICATE] * 4
        c = db.connection
        (incident_id,) = c.execute("SELECT incident_id FROM incidents").fetchone()
        assert c.execute("SELECT COUNT(*) FROM incident_evidence").fetchone()[0] == 4
        assert c.execute("SELECT COUNT(*) FROM incident_transitions").fetchone()[0] == 1
        assert c.execute("SELECT channel, message_kind, status FROM outbox").fetchall() == [("telegram", "opened", "pending")]
        incident = incidents.incident(incident_id)
        assert (incident.status, incident.severity, incident.zone_id) == (IncidentStatus.OPEN, Severity.WARNING, "door")
        assert incident.title == "Person in restricted zone 'door'"
    finally:
        db.close()


def test_vlm_only_fire_candidate_opens_an_unconfirmed_warning(tmp_path: Path) -> None:
    timeline = TimelineBuilder().connect(0).frames_until(20_000, persons=0).build()
    smoke = lambda number, job: (1500, SMOKE if number >= 3 else EMPTY_ROOM)  # noqa: E731
    run, _ = run_core(timeline, answer=smoke)
    [(_, candidate)] = run.candidates

    db, incidents = _service(tmp_path / "sentinel.db")
    try:
        first = incidents.record(signal_from_hazard(candidate))
        assert incidents.record(signal_from_hazard(candidate)).outcome is RecordOutcome.DUPLICATE
        incident = incidents.incident(first.incident_id)
        assert incident.severity is Severity.WARNING  # never critical from the scene model alone (D17)
        assert incident.title == "Possible fire or smoke (scene model only, unconfirmed)"
        assert incident.zone_id is None and incident.kind == "scene.fire_smoke_candidate"
    finally:
        db.close()


class SyntheticTelegram:
    """Stands in for the Telegram notifier: it records what the outbox worker hands it and calls no provider."""

    channel = "telegram"

    def __init__(self) -> None:
        self.messages: list[OutboxMessage] = []

    def send(self, message: OutboxMessage) -> DeliveryResult:
        self.messages.append(message)
        return DeliveryResult(DeliveryStatus.SENT, "sent", provider_message_id="synthetic")


def _queued(db: Database, incident_id: str) -> list[tuple[str, str, str]]:
    return db.connection.execute(
        "SELECT channel, message_kind, status FROM outbox WHERE incident_id = ? ORDER BY outbox_id", (incident_id,)
    ).fetchall()


def test_model_only_smoke_warning_stays_local_and_a_zone_entry_queues_exactly_one(tmp_path: Path) -> None:
    # Beta.2 S1/T2. With Telegram configured, beta.1 queued an "opened" message for the scene model's unconfirmed
    # smoke warning. The existing test above checked the incident and its severity, never the outbox.
    smoke_timeline = TimelineBuilder().connect(0).frames_until(20_000, persons=0).build()
    smoke_run, _ = run_core(smoke_timeline, answer=lambda number, job: (1500, SMOKE if number >= 3 else EMPTY_ROOM))
    [(_, candidate)] = smoke_run.candidates
    assert candidate.severity is Severity.WARNING and not candidate.primary_signal  # the scene model alone

    zone_timeline = (
        TimelineBuilder().connect(0)
        .frames_until(3000, persons=person(IN_ZONE, track=1))
        .frames_until(5000, persons=person(OUTSIDE, track=1))
        .build()
    )
    entered, ended = [o for _, o in run_zones(zone_timeline, zones=[zone()], utc_start=UTC_START).observations]
    assert (entered.phase.value, ended.phase.value, entered.severity) == ("entered", "ended", Severity.WARNING)

    path = tmp_path / "sentinel.db"
    db, incidents = _service(path)  # Telegram is a configured channel; warnings meet its default threshold
    telegram = SyntheticTelegram()
    worker = OutboxWorker(db, FakeClock(utc=UTC_START), {"telegram": telegram}, NotificationsConfig(channels=["telegram"]))
    try:
        smoke = incidents.record(signal_from_hazard(candidate))
        assert smoke.outcome is RecordOutcome.CREATED

        # The advisory is in the local incident store, and on the dashboard with its evidence.
        advisory = incidents.incident(smoke.incident_id)
        assert (advisory.status, advisory.severity) == (IncidentStatus.OPEN, Severity.WARNING)
        [listed] = read_store(path)["incidents"]["recent"]
        assert (listed["incident_id"], listed["severity"], listed["status"]) == (smoke.incident_id, "warning", "open")
        detail = read_incident(path, smoke.incident_id)
        assert detail["incident"]["title"] == "Possible fire or smoke (scene model only, unconfirmed)"
        [shown] = detail["evidence"]["shown"]
        assert (shown["kind"], shown["phase"], shown["severity"]) == ("scene.fire_smoke_candidate", "entered", "warning")
        assert shown["source"]["independent_detector_agreed"] is False

        # It stays local: zero Telegram queue entries, and nothing for the worker to send.
        assert smoke.outbox_ids == ()
        assert _queued(db, smoke.incident_id) == []
        assert worker.run_once() == [] and telegram.messages == []

        # The positive control: a confirmed, eligible zone entry queues exactly one.
        entry = incidents.record(signal_from_zone(entered))
        assert entry.outcome is RecordOutcome.CREATED and len(entry.outbox_ids) == 1
        assert incidents.record(signal_from_zone(ended)).outcome is RecordOutcome.ENDED_NOTED
        assert _queued(db, entry.incident_id) == [("telegram", "opened", "pending")]

        # Replaying both (no acknowledgment reached the runtime, or it restarted) leaves those counts unchanged.
        for _ in range(2):
            assert incidents.record(signal_from_hazard(candidate)).outcome is RecordOutcome.DUPLICATE
            assert incidents.record(signal_from_zone(entered)).outcome is RecordOutcome.DUPLICATE
            assert incidents.record(signal_from_zone(ended)).outcome is RecordOutcome.DUPLICATE
        assert _queued(db, smoke.incident_id) == []
        assert _queued(db, entry.incident_id) == [("telegram", "opened", "pending")]
        assert db.connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1

        # The worker hands the notifier that one message and no other, however often it runs.
        assert [state for _, state in worker.run_once()] == ["sent"]
        assert worker.run_once() == []
        assert [(m.incident_id, m.channel, m.message_kind) for m in telegram.messages] == [
            (entry.incident_id, "telegram", "opened")
        ]
        totals = read_store(path)["delivery"]["totals"]  # the dashboard: one alert, delivered; nothing else in any state
        assert totals["delivered"] == 1 and sum(totals.values()) == 1
    finally:
        db.close()


def test_a_zone_edit_one_second_after_an_entry_opens_a_linked_successor_incident(tmp_path: Path) -> None:
    # Beta.2 E22. A person stands in the zone; the zone's rule is edited (here its entry persistence) and the runtime
    # restarts with it in the same boot. Beta.1 joined the entry under the new rule to the incident of the old one,
    # which went on showing the old rule revision.
    def present(from_ms: int, to_ms: int) -> object:
        return (TimelineBuilder().connect(0).frames_until(from_ms, persons=0)
                .frames_until(to_ms, persons=person(IN_ZONE, track=1)).build())

    before = run_zones(present(0, 3000), zones=[zone()], utc_start=UTC_START)
    after = run_zones(present(1000, 4000), zones=[zone(min_duration_s=0.5)], utc_start=UTC_START)
    [(_, old)], [(_, new)] = before.entered, after.entered
    assert old.zone_id == new.zone_id == "door" and old.zone_revision != new.zone_revision
    assert old.track.boot_id == new.track.boot_id and 0 < new.last_mono_ns - old.last_mono_ns <= 1_000_000_000

    db, incidents = _service(tmp_path / "sentinel.db")
    try:
        first = incidents.record(signal_from_zone(old))
        second = incidents.record(signal_from_zone(new))
        assert (first.outcome, second.outcome) == (RecordOutcome.CREATED, RecordOutcome.CREATED)
        assert incidents.incident(second.incident_id).linked_incident_id == first.incident_id
        rows = db.connection.execute("SELECT incident_id, rule_revision FROM incidents ORDER BY rowid").fetchall()
        assert rows == [(first.incident_id, old.zone_revision), (second.incident_id, new.zone_revision)]
        # Each incident's evidence is of its own rule definition, and a replay of both changes nothing.
        for result, observation in ((first, old), (second, new)):
            [shown] = read_incident(tmp_path / "sentinel.db", result.incident_id)["evidence"]["shown"]
            assert shown["source"]["zone_revision"] == observation.zone_revision
        assert [incidents.record(signal_from_zone(o)).outcome for o in (old, new)] == [RecordOutcome.DUPLICATE] * 2
        assert db.connection.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 2
        assert db.connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 2  # one "opened" each
    finally:
        db.close()
