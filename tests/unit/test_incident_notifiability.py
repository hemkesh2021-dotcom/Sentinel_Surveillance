"""Beta.2 S1/T2: which observations may notify the configured channels.

An advisory that no detector confirmed (the scene model's own fire/smoke candidate) is recorded and shown on the
device and is never queued for a channel: not when it opens an incident, not when it raises one, and not from a row
that beta.1 queued before the upgrade. Detector events keep their notifications, thresholds and deduplication.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from beta1_store import SMOKE_INCIDENTS, ZONE_INCIDENTS, beta1_store
from pydantic import ValidationError

from sentinel.alerts.outbox import DeliveryResult, DeliveryStatus, OutboxMessage, OutboxWorker
from sentinel.chat_evidence import DELIVERY_WORDS, read_alerts
from sentinel.chat_evidence import delivery_state as answer_state
from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.contracts import FrameKey, TrackKey
from sentinel.incidents.service import IncidentService, RecordOutcome
from sentinel.incidents.signals import IncidentSignal, signal_from_hazard, signal_from_zone
from sentinel.media.clock import NS_PER_SECOND, FakeClock
from sentinel.rules.scene_hazard import HazardCandidate, Severity
from sentinel.rules.zones import ZoneObservation, ZonePhase
from sentinel.status_page import (DELIVERY_STATES, WITHDRAWN, WITHDRAWN_REASONS, build_status, delivery_state,
                                  incident_regions, read_incident, read_store)
from sentinel.storage.database import SCHEMA_VERSION, Database

T0 = datetime(2026, 11, 22, 6, 0, tzinfo=timezone.utc)
TELEGRAM = NotificationsConfig(channels=["telegram"])
WARNING, CRITICAL, INFO = Severity.WARNING, Severity.CRITICAL, Severity.INFO


def hazard(n: int, *, at_s: float, severity: Severity = WARNING, detector_agreed: bool = False) -> IncidentSignal:
    """The runtime's conversion of fire/smoke candidate ``n``: the scene model alone unless ``detector_agreed``."""
    key = FrameKey(camera_id="cam-1", boot_id="boot-1", run_id="run-1", stream_epoch=1, frame_seq=n)
    return signal_from_hazard(HazardCandidate(
        severity=severity, primary_signal=detector_agreed,
        evidence_ids=(f"scene-run1-{2 * n - 1}.observed", f"scene-run1-{2 * n}.observed"),
        first_source=key, last_source=key, observed_mono_ns=round(at_s * NS_PER_SECOND),
        observed_utc=T0 + timedelta(seconds=at_s), people_count=0, reason="synthetic candidate",
    ))


def zone_entry() -> IncidentSignal:
    frame = FrameKey(camera_id="cam-1", boot_id="boot-1", run_id="run-1", stream_epoch=1, frame_seq=7)
    track = TrackKey(camera_id="cam-1", boot_id="boot-1", run_id="run-1", stream_epoch=1, track_id=3)
    return signal_from_zone(ZoneObservation(
        observation_id="zone-door-1.entered", episode_id="zone-door-1", kind="zone.restricted_entry",
        phase=ZonePhase.ENTERED, zone_id="door", zone_revision="rev-a", severity=WARNING, track=track,
        first_source=frame, last_source=frame, first_mono_ns=NS_PER_SECOND, last_mono_ns=2 * NS_PER_SECOND,
        observed_utc=T0, duration_ms=1000, reason="confirmed track 3 in restricted zone 'door' for 1.0 s",
    ))


class Telegram:
    """A synthetic notifier: it keeps what the worker hands it and calls no provider."""

    channel = "telegram"

    def __init__(self) -> None:
        self.sent: list[OutboxMessage] = []

    def send(self, message: OutboxMessage) -> DeliveryResult:
        self.sent.append(message)
        return DeliveryResult(DeliveryStatus.SENT, "sent", provider_message_id="synthetic")


@pytest.fixture
def db(tmp_path: Path):
    database = Database.open(tmp_path / "state" / "sentinel.db")
    yield database
    database.close()


def service(db: Database, notifications: NotificationsConfig = TELEGRAM) -> IncidentService:
    return IncidentService(db, FakeClock(utc=T0), incidents=IncidentsConfig(merge_window_s=600.0),
                           notifications=notifications)


def queue(db: Database) -> list[tuple[str, int]]:
    """Every outbox row: (message kind, priority), oldest first."""
    return db.connection.execute("SELECT message_kind, priority FROM outbox ORDER BY outbox_id").fetchall()


def test_model_only_evidence_never_notifies_when_it_opens_or_raises_an_incident(db: Database) -> None:
    incidents = service(db)
    opened = incidents.record(hazard(1, at_s=10))
    assert (opened.outcome, opened.outbox_ids) == (RecordOutcome.CREATED, ())
    # A later candidate from the same model at a higher severity raises what the device shows, and nothing else.
    raised = incidents.record(hazard(2, at_s=40, severity=CRITICAL))
    assert (raised.outcome, raised.incident_id, raised.outbox_ids) == (RecordOutcome.JOINED, opened.incident_id, ())
    assert incidents.incident(opened.incident_id).severity is CRITICAL
    for n, severity in ((1, WARNING), (2, CRITICAL)):  # the runtime retries both: still nothing
        assert incidents.record(hazard(n, at_s=10 * n, severity=severity)).outcome is RecordOutcome.DUPLICATE
    assert queue(db) == []
    assert incidents.incident(opened.incident_id).notifiable_severity is None
    # A channel that notifies from the lowest severity changes nothing: the threshold is not the reason.
    everything = service(db, NotificationsConfig(channels=["telegram"], min_severity="info"))
    assert everything.record(hazard(3, at_s=70, severity=CRITICAL)).outbox_ids == ()
    assert queue(db) == []


def test_first_detector_agreed_evidence_notifies_once_as_opened_at_what_it_supports(db: Database) -> None:
    incidents, telegram = service(db), Telegram()
    opened = incidents.record(hazard(1, at_s=10))
    incidents.record(hazard(2, at_s=20, severity=CRITICAL))  # the model alone: shown as critical, kept local
    agreed = incidents.record(hazard(3, at_s=30, detector_agreed=True))  # a detector agrees, at warning
    assert (agreed.outcome, agreed.incident_id, len(agreed.outbox_ids)) == (RecordOutcome.JOINED, opened.incident_id, 1)
    assert queue(db) == [("opened", 1)]  # the incident's first external notice, at the warning priority
    incident = incidents.incident(opened.incident_id)
    assert (incident.severity, incident.notifiable_severity) == (CRITICAL, WARNING)
    # The message states the severity the detector-agreed evidence supports, not the model's own.
    worker = OutboxWorker(db, FakeClock(utc=T0), {"telegram": telegram}, TELEGRAM)
    assert [state for _, state in worker.run_once()] == ["sent"]
    assert telegram.sent[0].text.startswith("[Sentinel] WARNING: ")
    # More of the same changes nothing; a detector-agreed rise is notified once.
    assert incidents.record(hazard(4, at_s=40, detector_agreed=True)).outbox_ids == ()
    assert incidents.record(hazard(3, at_s=30, detector_agreed=True)).outcome is RecordOutcome.DUPLICATE
    assert len(incidents.record(hazard(5, at_s=50, severity=CRITICAL, detector_agreed=True)).outbox_ids) == 1
    assert incidents.record(hazard(6, at_s=60, severity=CRITICAL, detector_agreed=True)).outbox_ids == ()
    assert queue(db) == [("opened", 1), ("escalated-critical", 0)]


def test_a_rise_is_notified_for_detector_agreed_evidence_even_after_a_model_only_rise(db: Database) -> None:
    incidents = service(db)
    opened = incidents.record(hazard(1, at_s=10, detector_agreed=True))
    assert queue(db) == [("opened", 1)]
    assert incidents.record(hazard(2, at_s=20, severity=CRITICAL)).outbox_ids == ()  # the model alone
    assert queue(db) == [("opened", 1)]
    assert incidents.incident(opened.incident_id).severity is CRITICAL  # shown locally at its highest
    # The detector now agrees it is critical. The incident already shows critical; the channel has not heard it.
    assert len(incidents.record(hazard(3, at_s=30, severity=CRITICAL, detector_agreed=True)).outbox_ids) == 1
    assert queue(db) == [("opened", 1), ("escalated-critical", 0)]


def test_thresholds_and_channels_still_decide_for_detector_events(db: Database) -> None:
    critical_only = service(db, NotificationsConfig(channels=["telegram"], min_severity="critical"))
    assert critical_only.record(hazard(1, at_s=10, detector_agreed=True)).outbox_ids == ()  # below the threshold
    assert len(critical_only.record(hazard(2, at_s=20, severity=CRITICAL, detector_agreed=True)).outbox_ids) == 1
    assert queue(db) == [("escalated-critical", 0)]
    off = service(db, NotificationsConfig())
    assert off.record(zone_entry()).outbox_ids == ()
    assert len(queue(db)) == 1


def test_each_conversion_says_whether_its_observation_may_notify() -> None:
    assert hazard(1, at_s=1).notifiable is False  # the scene model alone
    assert hazard(1, at_s=1, detector_agreed=True).notifiable is True
    entry = zone_entry()
    assert entry.notifiable is True  # a confirmed track's presence: a detector event
    with pytest.raises(ValidationError, match="notifiable"):  # a new producer has to decide
        IncidentSignal(**{k: v for k, v in entry.model_dump().items() if k != "notifiable"})


# ---------------------------------------------------------------- a beta.1 database


def outbox(connection: sqlite3.Connection) -> dict[str, tuple]:
    return {row[0]: row[1:] for row in connection.execute(
        "SELECT incident_id, status, attempts, ambiguous, last_error, provider_message_id FROM outbox")}


def attempt_log(connection: sqlite3.Connection) -> list[tuple]:
    return connection.execute(
        "SELECT outbox_id, attempt, lease_owner, started_utc, outcome, detail FROM delivery_attempts ORDER BY attempt_seq"
    ).fetchall()


def test_upgrading_a_beta1_store_sends_no_model_only_alert_that_was_still_waiting(tmp_path: Path) -> None:
    path = beta1_store(tmp_path)
    reader = sqlite3.connect(path)
    before, log_before = outbox(reader), attempt_log(reader)
    reader.close()
    assert [before[i][0] for i in SMOKE_INCIDENTS] == ["pending", "pending", "leased", "sent", "dead"]
    assert [before[i][0] for i in ZONE_INCIDENTS] == ["pending", "sent"]

    db = Database.open(path)  # the beta.2 runtime starts on the beta.1 database
    try:
        telegram = Telegram()
        clock = FakeClock(utc=datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc))  # every wait and lease is over
        worker = OutboxWorker(db, clock, {"telegram": telegram}, TELEGRAM)
        worker.run_once()
        clock.advance(3600.0)
        worker.run_once()
        # Only the confirmed zone entry reaches the notifier, once.
        assert [m.incident_id for m in telegram.sent] == ["inc-door-queued"]

        after = outbox(db.connection)
        # The waiting model-only rows are withdrawn where they stood; what was attempted stays recorded.
        assert after["inc-smoke-queued"] == ("dead", 0, 0, None, None)
        assert after["inc-smoke-retrying"] == ("dead", 1, 0, "HTTP 502", None)
        assert after["inc-smoke-in-flight"] == ("dead", 1, 1, None, None)  # it may have reached the chat: ambiguous
        withdrawn = dict(db.connection.execute("SELECT incident_id, withdrawn FROM outbox"))
        assert {i: withdrawn[i] for i in SMOKE_INCIDENTS} == {
            "inc-smoke-queued": "model_only", "inc-smoke-retrying": "model_only",
            "inc-smoke-in-flight": "model_only", "inc-smoke-sent": None, "inc-smoke-dead": None,
        }
        # History is as beta.1 wrote it: the delivered and the refused alert, and the zone entry's delivery.
        for incident_id in ("inc-smoke-sent", "inc-smoke-dead", "inc-yard-sent"):
            assert after[incident_id] == before[incident_id]
        assert after["inc-door-queued"][:3] == ("sent", 1, 0)
        log = attempt_log(db.connection)
        assert log[:4] == log_before[:4]
        assert log[4][:4] == log_before[4][:4] and (log_before[4][4], log[4][4]) == ("started", "abandoned")
        assert [(row[0], row[4]) for row in log[5:]] == [(6, "sent")]

        # An operator's retry cannot put a model-only alert back in the queue: neither a withdrawn row nor the one
        # the provider refused while beta.1 ran.
        ids = dict(db.connection.execute("SELECT incident_id, outbox_id FROM outbox"))
        for incident_id in ("inc-smoke-queued", "inc-smoke-retrying", "inc-smoke-in-flight", "inc-smoke-dead"):
            assert not worker.retry_dead(ids[incident_id])
        assert worker.run_once() == [] and len(telegram.sent) == 1

        # Which incidents may notify is recorded with them: the zone entries, and no model-only advisory.
        incidents = IncidentService(db, clock, incidents=IncidentsConfig(), notifications=TELEGRAM)
        assert [incidents.incident(i).notifiable_severity for i in SMOKE_INCIDENTS] == [None] * 5
        assert [incidents.incident(i).notifiable_severity for i in ZONE_INCIDENTS] == [WARNING, WARNING]
        assert db.connection.execute("SELECT count(*) FROM incidents").fetchone()[0] == 7
    finally:
        db.close()

    # Opening it again changes nothing more.
    db = Database.open(path)
    try:
        assert outbox(db.connection) == after and attempt_log(db.connection) == log
        assert db.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        db.close()


def test_the_dashboard_and_chat_show_a_withdrawn_alert_as_withdrawn_not_failed(tmp_path: Path) -> None:
    path = beta1_store(tmp_path)
    Database.open(path).close()  # upgraded
    store = read_store(path)
    assert store["delivery"]["totals"] == {
        "queued": 1, "attempted": 0, "delivered": 2, "failed": 1, "withdrawn": 3, "ambiguous": 1,
    }
    marks = {row["incident_id"]: row.get("withdrawn", "no key") for row in store["delivery"]["recent"]}
    assert marks["inc-smoke-queued"] == "model_only" and marks["inc-smoke-dead"] == marks["inc-door-queued"] == "no key"
    states = {row["incident_id"]: row["state"] for row in store["delivery"]["recent"]}
    assert states == {
        "inc-smoke-queued": "withdrawn", "inc-smoke-retrying": "withdrawn", "inc-smoke-in-flight": "withdrawn",
        "inc-smoke-sent": "delivered", "inc-smoke-dead": "failed", "inc-door-queued": "queued",
        "inc-yard-sent": "delivered",
    }
    assert delivery_state("dead", 1) == "failed" and delivery_state("dead", 1, withdrawn=True) == "withdrawn"

    advisory = read_incident(path, "inc-smoke-queued")
    assert advisory["incident"]["notification"] == "local_only"
    [row] = advisory["deliveries"]["shown"]
    assert (row["state"], row["withdrawn"], row["next_attempt_utc"]) == ("withdrawn", "model_only", None)
    page = incident_regions({**advisory, "generated_utc": T0.isoformat()})
    assert "kept on this device" in page["summary"] and "withdrawn" in page["delivery"]
    assert "failed" not in page["delivery"]
    # An incident that may notify, and a store with no withdrawn alert, read exactly as before: no new key anywhere.
    entry = read_incident(path, "inc-door-queued")
    assert "notification" not in entry["incident"] and "withdrawn" not in entry["deliveries"]["shown"][0]
    assert "kept on this device" not in "".join(incident_regions({**entry, "generated_utc": T0.isoformat()}).values())
    fresh = tmp_path / "fresh" / "sentinel.db"
    db = Database.open(fresh)
    service(db).record(zone_entry())
    db.close()
    assert read_store(fresh)["delivery"]["totals"] == {"queued": 1, "attempted": 0, "delivered": 0, "failed": 0,
                                                        "ambiguous": 0}

    answer = read_alerts(path, datetime(2026, 11, 16, tzinfo=timezone.utc))
    told = {item["incident_id"]: [row["state"] for row in item["deliveries"]] for item in answer["incidents"]}
    assert told["inc-smoke-queued"] == told["inc-smoke-retrying"] == ["withdrawn"]
    assert told["inc-smoke-in-flight"] == ["ambiguous"]  # it may have arrived while beta.1 ran
    assert answer_state("dead", 1, False, False, withdrawn=True) == "withdrawn" and "not sent" in DELIVERY_WORDS["withdrawn"]


def test_after_the_upgrade_replays_and_new_model_only_candidates_queue_nothing(tmp_path: Path) -> None:
    path = beta1_store(tmp_path)
    db = Database.open(path)
    try:
        clock = FakeClock(boot_id="boot-beta1", mono_ns=2401 * NS_PER_SECOND + 30 * NS_PER_SECOND,
                          utc=datetime(2026, 11, 16, 9, 40, 30, tzinfo=timezone.utc))
        incidents = IncidentService(db, clock, incidents=IncidentsConfig(), notifications=TELEGRAM)
        rows = db.connection.execute("SELECT count(*) FROM outbox").fetchone()[0]
        # The observation beta.1 recorded for its newest advisory is handed in again after the restart.
        key = FrameKey(camera_id="cam-1", boot_id="boot-beta1", run_id="run-beta1", stream_epoch=1, frame_seq=500)
        replayed = signal_from_hazard(HazardCandidate(
            severity=WARNING, primary_signal=False,
            evidence_ids=("scene-beta1-9.observed", "scene-beta1-10.observed"), first_source=key, last_source=key,
            observed_mono_ns=2401 * NS_PER_SECOND, observed_utc=datetime(2026, 11, 16, 9, 40, tzinfo=timezone.utc),
            people_count=0, reason="synthetic candidate",
        ))
        again = incidents.record(replayed)
        assert (again.outcome, again.incident_id) == (RecordOutcome.DUPLICATE, "inc-smoke-dead")
        # A new candidate from the model joins that advisory within the merge window: recorded, not queued.
        joined = incidents.record(replayed.model_copy(update={
            "observation_id": "hazard-new.entered", "episode_id": "hazard-new",
            "observed_mono_ns": 2401 * NS_PER_SECOND + 20 * NS_PER_SECOND,
        }))
        assert (joined.outcome, joined.incident_id, joined.outbox_ids) == (RecordOutcome.JOINED, "inc-smoke-dead", ())
        assert db.connection.execute("SELECT count(*) FROM outbox").fetchone()[0] == rows
    finally:
        db.close()


def test_the_page_and_chat_read_a_beta1_store_that_no_beta2_runtime_has_opened(tmp_path: Path) -> None:
    path = beta1_store(tmp_path)  # schema 3; the page and chat read only and never migrate
    store = read_store(path)
    assert store["state"] == "available"
    assert store["delivery"]["totals"] == {"queued": 2, "attempted": 2, "delivered": 2, "failed": 1, "ambiguous": 0}
    advisory = read_incident(path, "inc-smoke-queued")
    assert advisory["state"] == "available" and "notification" not in advisory["incident"]
    [row] = advisory["deliveries"]["shown"]
    assert row["state"] == "queued" and "withdrawn" not in row
    # What may notify is not recorded there, so the page does not claim the advisory is kept on the device.
    assert "kept on this device" not in "".join(incident_regions({**advisory, "generated_utc": T0.isoformat()}).values())
    answer = read_alerts(path, datetime(2026, 11, 16, tzinfo=timezone.utc))
    assert answer["state"] == "available" and len(answer["incidents"]) == 7
    reader = sqlite3.connect(path)
    assert reader.execute("PRAGMA user_version").fetchone()[0] == 3
    assert [r[1] for r in reader.execute("PRAGMA table_info(outbox)")].count("withdrawn") == 0
    reader.close()


def test_a_new_database_has_the_columns_and_no_incident_is_notifiable_by_default(db: Database) -> None:
    assert db.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 5  # 5: indexes only (R10)
    service(db).record(zone_entry())
    with pytest.raises(sqlite3.IntegrityError):  # only a severity or NULL
        db.connection.execute("UPDATE incidents SET notifiable_severity = 'loud'")
    columns = {r[1]: r[4] for r in db.connection.execute("PRAGMA table_info(incidents)")}
    assert columns["notifiable_severity"] is None  # no default: an incident may notify only if its evidence says so


def beta1_advisory_agreed(severity: Severity = WARNING, n: int = 1, at_s: int = 2421) -> IncidentSignal:
    """A detector agrees with the advisory that beta.1 opened last in its store (inc-smoke-dead; synthetic: nothing
    produces detector-agreed fire evidence yet), in the same boot and inside its merge window."""
    key = FrameKey(camera_id="cam-1", boot_id="boot-beta1", run_id="run-beta2", stream_epoch=1, frame_seq=7 + n)
    return signal_from_hazard(HazardCandidate(
        severity=severity, primary_signal=True, evidence_ids=(f"scene-beta2-{2 * n - 1}.observed", f"scene-beta2-{2 * n}.observed"),
        first_source=key, last_source=key, observed_mono_ns=at_s * NS_PER_SECOND,
        observed_utc=datetime(2026, 11, 16, 9, 40, 20, tzinfo=timezone.utc), people_count=0, reason="synthetic"))


def beta1_upgraded(tmp_path: Path) -> tuple[Database, IncidentService]:
    db = Database.open(beta1_store(tmp_path))  # the schema-4 upgrade
    clock = FakeClock(boot_id="boot-beta1", mono_ns=2421 * NS_PER_SECOND,
                      utc=datetime(2026, 11, 16, 9, 40, 20, tzinfo=timezone.utc))
    return db, IncidentService(db, clock, incidents=IncidentsConfig(), notifications=TELEGRAM)


def test_the_first_notice_of_a_beta1_advisory_is_not_lost_to_the_opening_beta1_queued_for_it(tmp_path: Path) -> None:
    """A detector later agrees with an advisory that beta.1 opened. The outbox holds one alert per incident, channel,
    policy and message kind, and beta.1's own "opened" row for the advisory is still there (refused by the provider
    then). That is the only kind a released build wrote for an advisory: the scene model's candidates are always a
    warning (VLM_ONLY_MAX_SEVERITY in every release), so an advisory never rose. The first notice that evidence which
    may notify supports is queued once, as "opened-<severity>", and reads as an opening."""
    db, incidents = beta1_upgraded(tmp_path)
    try:
        agreed = beta1_advisory_agreed()
        result = incidents.record(agreed)
        assert (result.outcome, result.incident_id) == (RecordOutcome.JOINED, "inc-smoke-dead")
        assert len(result.outbox_ids) == 1  # queued, although an "opened" row of this incident and policy exists
        rows = db.connection.execute("SELECT message_kind, status, withdrawn FROM outbox WHERE incident_id = "
                                     "'inc-smoke-dead' ORDER BY outbox_id").fetchall()
        assert rows == [("opened", "dead", None), ("opened-warning", "pending", None)]  # beta.1's row as it was
        assert incidents.incident("inc-smoke-dead").notifiable_severity is WARNING
        telegram = Telegram()
        worker = OutboxWorker(db, FakeClock(utc=datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)),
                              {"telegram": telegram}, TELEGRAM)
        worker.run_once()
        sent = {message.incident_id: message for message in telegram.sent}
        assert sorted(sent) == ["inc-door-queued", "inc-smoke-dead"]
        assert sent["inc-smoke-dead"].text.startswith("[Sentinel] WARNING: ")  # an opening, not a rise
        # handed in again: a duplicate, and nothing more is queued
        assert incidents.record(agreed).outcome is RecordOutcome.DUPLICATE
        assert db.connection.execute("SELECT count(*) FROM outbox WHERE incident_id = 'inc-smoke-dead'").fetchone()[0] == 2
    finally:
        db.close()


def test_an_operator_retry_does_not_resend_an_opening_that_a_later_row_delivered(tmp_path: Path) -> None:
    """Beta.1's refused opening of the advisory stays dead (the upgrade withdraws only waiting rows). Once the first
    notice has gone out as "opened-<severity>", an operator's retry of that superseded row would send the opening a
    second time: it is refused, as a retry of a withdrawn row is. A dead row with no later opening is retried as
    before."""
    db, incidents = beta1_upgraded(tmp_path)
    try:
        (superseded,) = db.connection.execute(
            "SELECT outbox_id FROM outbox WHERE incident_id = 'inc-smoke-dead' AND message_kind = 'opened'").fetchone()
        assert incidents.record(beta1_advisory_agreed()).outcome is RecordOutcome.JOINED
        telegram = Telegram()
        worker = OutboxWorker(db, FakeClock(utc=datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)),
                              {"telegram": telegram}, TELEGRAM)
        worker.run_once()
        assert not worker.retry_dead(superseded)
        worker.run_once()
        assert [m.message_kind for m in telegram.sent if m.incident_id == "inc-smoke-dead"] == ["opened-warning"]
        assert db.connection.execute("SELECT status FROM outbox WHERE outbox_id = ?", (superseded,)).fetchone() == ("dead",)
        # the new opening itself, refused by the provider and dead, may be retried: it is the incident's opening
        db.connection.execute("UPDATE outbox SET status = 'dead' WHERE incident_id = 'inc-smoke-dead' "
                              "AND message_kind = 'opened-warning'")
        (opening,) = db.connection.execute("SELECT outbox_id FROM outbox WHERE message_kind = 'opened-warning'").fetchone()
        assert worker.retry_dead(opening)
    finally:
        db.close()


# ---------------------------------------------------------------- the strict evidence profile reads these pages


def evidence_profile():
    runner = str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence
    return face_evidence


def status_not_fitting(tmp_path: Path, db_path: Path) -> list[str]:
    """The locations of a status page over ``db_path`` that the strict evidence profile (F2 status) does not accept."""
    status = build_status({"runtime": {"state": "running", "updated_utc": T0.isoformat()}}, read_store(db_path), T0)
    page = tmp_path / "status-n1.json"
    page.write_text(json.dumps(status))
    return evidence_profile().read(page, "f2").nonconforming


def test_a_status_page_listing_a_scene_model_advisory_fits_the_evidence_profile(db: Database, tmp_path: Path) -> None:
    """The scene model's fire/smoke advisory belongs to no zone (zone_id null): a page that lists it is read by the
    strict profile like any other, so a counted run with scene analysis is not nonconforming for holding one."""
    assert service(db).record(hazard(1, at_s=10)).outcome is RecordOutcome.CREATED
    assert status_not_fitting(tmp_path, tmp_path / "state" / "sentinel.db") == []


def test_a_status_page_with_an_alert_row_fits_the_evidence_profile(db: Database, tmp_path: Path) -> None:
    """Every delivery row says whether the provider confirmed it (provider_confirmed): a page with one alert row, queued
    or delivered, fits the profile."""
    assert len(service(db).record(zone_entry()).outbox_ids) == 1
    assert status_not_fitting(tmp_path, tmp_path / "state" / "sentinel.db") == []
    worker = OutboxWorker(db, FakeClock(utc=T0 + timedelta(seconds=5)), {"telegram": Telegram()}, TELEGRAM)
    worker.run_once()
    assert read_store(tmp_path / "state" / "sentinel.db")["delivery"]["totals"]["delivered"] == 1
    assert status_not_fitting(tmp_path, tmp_path / "state" / "sentinel.db") == []


def test_the_status_page_of_an_upgraded_beta1_store_fits_the_evidence_profile(tmp_path: Path) -> None:
    """After the schema-4 upgrade a withdrawn alert is counted apart and marked on its row: both are declared, with
    the reason the page writes. (The fixture's incident IDs are synthetic, not the runtime's form: left out here.)"""
    path = beta1_store(tmp_path)
    Database.open(path).close()
    assert read_store(path)["delivery"]["totals"][WITHDRAWN] == 3
    assert [where for where in status_not_fitting(tmp_path, path) if not where.endswith(".incident_id")] == []


def test_the_evidence_profile_knows_the_delivery_words_the_page_writes() -> None:
    profile = evidence_profile().STATUS
    assert profile.keys["delivery.totals"].values == frozenset({*DELIVERY_STATES, WITHDRAWN, "ambiguous"})
    assert profile.fields["delivery.recent[].withdrawn"].values == frozenset(WITHDRAWN_REASONS)
