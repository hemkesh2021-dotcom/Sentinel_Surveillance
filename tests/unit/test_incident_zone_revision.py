"""Beta.2 E22 (with S3): an incident holds evidence of one rule definition.

A zone's revision changes whenever any of its settings does. The first entry observed under another revision opens
a linked successor incident; it never joins the incident of the earlier definition, however soon it comes. Entries
of one revision still follow the merge window, replays still change nothing, an end stays with its own episode,
and a revert opens a successor again: an earlier incident is never taken up again.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from beta1_store import beta1_store

from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.incidents.service import IncidentService, IncidentStatus, RecordOutcome
from sentinel.incidents.signals import IncidentSignal, SignalPhase
from sentinel.media.clock import NS_PER_SECOND, FakeClock
from sentinel.rules.scene_hazard import Severity
from sentinel.status_page import incident_regions, read_incident
from sentinel.storage.database import Database

T0 = datetime(2026, 11, 22, 6, 0, tzinfo=timezone.utc)
CREATED, JOINED, DUPLICATE, ENDED_NOTED = (RecordOutcome.CREATED, RecordOutcome.JOINED, RecordOutcome.DUPLICATE,
                                           RecordOutcome.ENDED_NOTED)


def entry(episode: str, revision: str, at_s: float, phase: SignalPhase = SignalPhase.ENTERED, *,
          zone: str = "door", boot_id: str = "boot-1", utc: datetime = T0) -> IncidentSignal:
    return IncidentSignal(
        observation_id=f"{episode}.{phase.value}", episode_id=episode, camera_id="cam-1", kind="zone.restricted_entry",
        phase=phase, zone_id=zone, rule_revision=revision, severity=Severity.WARNING,
        title=f"Person in restricted zone {zone!r}", observed_utc=utc + timedelta(seconds=at_s), boot_id=boot_id,
        observed_mono_ns=round(at_s * NS_PER_SECOND), reason="confirmed track 1 in the zone for 1.0 s",
        payload='{"synthetic": true}', notifiable=True,
    )


@pytest.fixture
def db(tmp_path: Path):
    database = Database.open(tmp_path / "sentinel.db")
    yield database
    database.close()


def service(db: Database, clock: FakeClock | None = None) -> IncidentService:
    return IncidentService(db, clock or FakeClock(utc=T0), incidents=IncidentsConfig(merge_window_s=120.0),
                           notifications=NotificationsConfig(channels=["telegram"]))


def incidents_of(db: Database) -> list[tuple]:
    """Every incident, oldest first: (id, rule revision, linked incident, revision counter, evidence rows)."""
    return db.connection.execute(
        """SELECT i.incident_id, i.rule_revision, i.linked_incident_id, i.revision,
                  (SELECT count(*) FROM incident_evidence e WHERE e.incident_id = i.incident_id)
           FROM incidents i ORDER BY i.rowid""").fetchall()


def revisions_in(db: Database, incident_id: str) -> set[str]:
    """The rule revisions of the observations stored as evidence of one incident (from their observation IDs)."""
    return {row[0].split(":")[0] for row in db.connection.execute(
        "SELECT episode_id FROM incident_evidence WHERE incident_id = ?", (incident_id,))}


def test_the_first_entry_after_a_rule_change_opens_a_linked_successor(db: Database) -> None:
    incidents = service(db)
    first = incidents.record(entry("rev-a:1", "rev-a", 10.0))
    # The zone is edited; one second later a person is seen in it under the new definition.
    edited = incidents.record(entry("rev-b:1", "rev-b", 11.0))
    assert edited.outcome is CREATED and edited.incident_id != first.incident_id
    assert incidents.incident(edited.incident_id).linked_incident_id == first.incident_id
    assert incidents_of(db) == [(first.incident_id, "rev-a", None, 1, 1),
                                (edited.incident_id, "rev-b", first.incident_id, 1, 1)]
    # Entries of the new definition follow the merge window, as before: inside it they join, beyond it they open
    # the next incident, linked to the latest.
    assert incidents.record(entry("rev-b:2", "rev-b", 60.0)).incident_id == edited.incident_id
    later = incidents.record(entry("rev-b:3", "rev-b", 60.0 + 121.0))
    assert later.outcome is CREATED and incidents.incident(later.incident_id).linked_incident_id == edited.incident_id
    assert revisions_in(db, first.incident_id) == {"rev-a"} and revisions_in(db, edited.incident_id) == {"rev-b"}
    # One "opened" alert for each incident, none for the joined entry.
    assert db.connection.execute("SELECT incident_id, message_kind FROM outbox ORDER BY outbox_id").fetchall() == [
        (first.incident_id, "opened"), (edited.incident_id, "opened"), (later.incident_id, "opened")]


def test_an_edit_followed_by_a_revert_never_takes_up_the_earlier_incident(db: Database) -> None:
    incidents = service(db)
    first = incidents.record(entry("rev-a:1", "rev-a", 10.0))
    edited = incidents.record(entry("rev-b:1", "rev-b", 20.0))
    # The edit is reverted: the definition is the first incident's again, that incident is still open, and this
    # entry is well inside its merge window.
    reverted = incidents.record(entry("rev-a:2", "rev-a", 30.0))
    assert reverted.outcome is CREATED and reverted.incident_id not in (first.incident_id, edited.incident_id)
    assert incidents.incident(reverted.incident_id).linked_incident_id == edited.incident_id
    assert incidents.record(entry("rev-a:3", "rev-a", 40.0)).incident_id == reverted.incident_id
    assert incidents_of(db) == [(first.incident_id, "rev-a", None, 1, 1),
                                (edited.incident_id, "rev-b", first.incident_id, 1, 1),
                                (reverted.incident_id, "rev-a", edited.incident_id, 2, 2)]
    assert incidents.incident(first.incident_id).status is IncidentStatus.OPEN  # untouched, not resolved for it


def test_an_end_stays_with_its_own_episode_and_replays_change_nothing(db: Database) -> None:
    incidents = service(db)
    first = incidents.record(entry("rev-a:1", "rev-a", 10.0))
    edited = incidents.record(entry("rev-b:1", "rev-b", 11.0))
    # The earlier definition's presence ends after the successor opened: it is noted on its own incident.
    ended = incidents.record(entry("rev-a:1", "rev-a", 12.0, SignalPhase.ENDED))
    assert (ended.outcome, ended.incident_id) == (ENDED_NOTED, first.incident_id)
    assert incidents.record(entry("rev-b:1", "rev-b", 15.0, SignalPhase.ENDED)).incident_id == edited.incident_id
    before = incidents_of(db)
    assert before == [(first.incident_id, "rev-a", None, 2, 2), (edited.incident_id, "rev-b", first.incident_id, 2, 2)]
    # The runtime hands everything in again (no acknowledgment reached it, or it restarted).
    replayed = [incidents.record(signal) for signal in (
        entry("rev-a:1", "rev-a", 10.0), entry("rev-b:1", "rev-b", 11.0),
        entry("rev-a:1", "rev-a", 12.0, SignalPhase.ENDED), entry("rev-b:1", "rev-b", 15.0, SignalPhase.ENDED))]
    assert [r.outcome for r in replayed] == [DUPLICATE] * 4
    assert [r.incident_id for r in replayed] == [first.incident_id, edited.incident_id] * 2
    assert incidents_of(db) == before and db.connection.execute("SELECT count(*) FROM outbox").fetchone()[0] == 2


def test_an_incident_page_names_its_rule_revision_and_its_neighbours(tmp_path: Path) -> None:
    path = tmp_path / "sentinel.db"
    db = Database.open(path)
    incidents = service(db)
    first = incidents.record(entry("rev-a:1", "rev-a", 10.0))
    edited = incidents.record(entry("rev-b:1", "rev-b", 11.0))
    db.close()
    for incident_id, revision, previous, later in ((first.incident_id, "rev-a", None, [edited.incident_id]),
                                                   (edited.incident_id, "rev-b", first.incident_id, [])):
        detail = read_incident(path, incident_id)
        assert detail["incident"]["rule_revision"] == revision
        assert detail["linked"] == {"previous": previous, "later": later}
        summary = incident_regions({**detail, "generated_utc": T0.isoformat()})["summary"]
        assert f"<th>rule revision</th><td>{revision}</td>" in summary


def test_a_beta1_database_gets_a_linked_successor_after_a_zone_edit(tmp_path: Path) -> None:
    path = beta1_store(tmp_path)  # holds inc-door-queued: zone "door", rule revision rev-a, opened at 3001 s of its boot
    reader = sqlite3.connect(path)
    assert reader.execute("SELECT rule_revision, last_boot_id, last_mono_ns FROM incidents WHERE incident_id = "
                          "'inc-door-queued'").fetchone() == ("rev-a", "boot-beta1", 3001 * NS_PER_SECOND)
    reader.close()
    db = Database.open(path)
    try:
        utc = datetime(2026, 11, 16, 9, 50, tzinfo=timezone.utc)
        incidents = service(db, FakeClock(boot_id="boot-beta1", mono_ns=3010 * NS_PER_SECOND, utc=utc))
        # The same definition, in the same boot, inside the merge window: it joins the beta.1 incident, as before.
        same = incidents.record(entry("rev-a:9", "rev-a", 3010.0, boot_id="boot-beta1", utc=utc - timedelta(seconds=3001)))
        assert (same.outcome, same.incident_id) == (JOINED, "inc-door-queued")
        # The zone is edited: the next entry opens a successor linked to the beta.1 incident, which stays as it is.
        kept = db.connection.execute("SELECT * FROM incidents WHERE incident_id = 'inc-door-queued'").fetchone()
        edited = incidents.record(entry("rev-b:1", "rev-b", 3011.0, boot_id="boot-beta1", utc=utc - timedelta(seconds=3001)))
        assert edited.outcome is CREATED and incidents.incident(edited.incident_id).linked_incident_id == "inc-door-queued"
        assert db.connection.execute("SELECT * FROM incidents WHERE incident_id = 'inc-door-queued'").fetchone() == kept
        assert db.connection.execute(
            "SELECT rule_revision FROM incidents WHERE incident_id = ?", (edited.incident_id,)).fetchone() == ("rev-b",)
        # The other zone's beta.1 incident is another correlation: untouched by either.
        assert incidents.incident("inc-yard-sent").revision == 2
    finally:
        db.close()
