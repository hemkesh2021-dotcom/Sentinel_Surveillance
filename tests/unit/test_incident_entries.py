"""Beta.2 incident analytics, increment 1: a zone rule's case states its entries on the dashboard's overview.

Synthetic observations in temporary databases: the incident service records them as the runtime would, and the page's
own reads (``read_store``, ``read_incident``) and renderers say what an operator is shown.
"""

from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.contracts import FrameKey, TrackKey
from sentinel.incidents import entries
from sentinel.incidents.service import IncidentService, RecordOutcome
from sentinel.incidents.signals import IncidentSignal, SignalPhase, signal_from_zone
from sentinel.media.clock import NS_PER_SECOND, FakeClock, MonoInstant
from sentinel.rules.scene_hazard import Severity
from sentinel.rules.zones import END_CAUSES, ZONE_KINDS, ZoneObservation, ZonePhase, ZonePresence
from sentinel.status_page import (
    RunRecords,
    StatusServer,
    build_status,
    incident_regions,
    read_earlier,
    read_incident,
    read_store,
    status_regions,
)
from sentinel.storage.database import Database

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
BOOT = "boot-a"
MONO0 = 1000 * NS_PER_SECOND  # the monotonic clock at T0
RUNTIME = {"runtime": {"state": "running", "camera_id": "cam-1", "updated_utc": T0.isoformat()}}
ENTERED_REASON = "confirmed track 1 in restricted zone 'door' for 1.0 s (threshold 1 s); identity not considered"
END_TEXT = {label: text for text, label in END_CAUSES.items()}  # the rule's own end reasons, by label
# These observations are written as an earlier build wrote them: their ENTERED reason does not say how the presence
# began. The page says so for each, and counts none of them as seen entering (beta.2 doorway batch).
UNRECORDED = {"began": None, "began_ms": None, "coverage": None, "line_out": False}
BEGAN = "entry not recorded (an earlier build's observation)"


def summary(presences: int, least: int, undecided: int | None, *, unrecorded: int | None = None,
            interrupted: int = 0) -> dict[str, Any]:
    """The part of a case's entries that says presences are not visits, for a record of an earlier build: what was
    observed, the minimum, what that leaves undecided, and nothing counted as seen (the review of 17 December 2026)."""
    return {"presences": presences, "visits": {"at_least": least, "undecided": undecided}, "seen_entering": 0,
            "seen_leaving": 0, "line_in": 0, "line_out": 0, "earlier_rule": presences,
            "one_margin": 0, "beside": 0,  # beta.2 fix14: none states a margin, none began over another presence
            "began_unrecorded": presences if unrecorded is None else unrecorded, "coverage_interrupted": interrupted}


def mono(at_s: float) -> int:
    return MONO0 + round(at_s * NS_PER_SECOND)


def stamp(at_s: float) -> str:
    return (T0 + timedelta(seconds=at_s)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def observation(episode: int, phase: str, *, at_s: float, dwell_s: float, why: str = "left the zone", zone: str = "door",
                boot: str = BOOT, kind: str = "zone.restricted_entry") -> ZoneObservation:
    """Episode ``episode``'s ENTERED or ENDED observation: its latest in-zone detection ``at_s`` after T0, its first
    one ``dwell_s`` before that. ``why``: an ENDED observation's reason, after "ended: "."""
    key = {"camera_id": "cam-1", "boot_id": boot, "run_id": "run-1", "stream_epoch": 1}
    last = mono(at_s)
    return ZoneObservation(
        observation_id=f"zone-{zone}-{episode}.{phase}", episode_id=f"zone-{zone}-{episode}", kind=kind,
        phase=ZonePhase(phase), zone_id=zone, zone_revision="rev1", severity=Severity.WARNING,
        track=TrackKey(**key, track_id=episode), first_source=FrameKey(**key, frame_seq=round((at_s - dwell_s) * 10)),
        last_source=FrameKey(**key, frame_seq=round(at_s * 10)), first_mono_ns=last - round(dwell_s * NS_PER_SECOND),
        last_mono_ns=last, observed_utc=T0 + timedelta(seconds=at_s), duration_ms=round(dwell_s * 1000),
        reason=ENTERED_REASON if phase == "entered" else f"presence in zone {zone!r} ended: {why}")


def entered(episode: int, at_s: float, **fields: Any) -> ZoneObservation:
    """The entry: the presence began ``at_s`` after T0 and qualified 1.0 s later."""
    return observation(episode, "entered", at_s=at_s + 1.0, dwell_s=1.0, **fields)


def ended(episode: int, at_s: float, dwell_s: float, why: str = "left the zone", **fields: Any) -> ZoneObservation:
    """Its end: the presence that began ``at_s`` after T0 was last measured in the zone ``dwell_s`` later."""
    return observation(episode, "ended", at_s=at_s + dwell_s, dwell_s=dwell_s, why=why, **fields)


class Store:
    def __init__(self, tmp_path: Path, name: str = "sentinel.db") -> None:
        self.path = tmp_path / name
        self.db = Database.open(self.path)
        self.clock = FakeClock(utc=T0)
        self.service = IncidentService(self.db, self.clock, incidents=IncidentsConfig(),
                                       notifications=NotificationsConfig(channels=["telegram"]))

    def record(self, *observations: ZoneObservation) -> list[RecordOutcome]:
        return [self.service.record(signal_from_zone(o)).outcome for o in observations]

    def cases(self, **read: Any) -> list[dict[str, Any]]:
        return read_store(self.path, **read)["incidents"]["recent"]

    def case(self, **read: Any) -> dict[str, Any]:
        [case] = self.cases(**read)
        return case

    def overview(self, **read: Any) -> str:
        """What the dashboard's incident list shows, as the text an operator reads."""
        return text_of(status_regions(build_status(RUNTIME, read_store(self.path, **read), T0))["incidents"])


@pytest.fixture
def store(tmp_path: Path):
    made = Store(tmp_path)
    yield made
    made.db.close()


def text_of(markup: str) -> str:
    """The text a page shows, on one line (a tag is a space; none before punctuation)."""
    return re.sub(r" ([.,;:])", r"\1", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split()))


def presence(*held: tuple[int, float], at_s: float, boot: str = BOOT, zone: str = "door", unseen_s: float = 0.0,
             **fields: int) -> dict[str, Any]:
    """The running rules' ``presence_view``: decided up to ``at_s``; each held presence's episode and span so far, its
    latest in-zone detection ``unseen_s`` before ``at_s``."""
    last = at_s - unseen_s
    view = entries.presence_view(
        MonoInstant(boot, mono(at_s)),
        [ZonePresence(zone, f"zone-{zone}-{episode}", mono(last - span_s), mono(last)) for episode, span_s in held])
    assert view is not None
    return {**view, **fields}


# ---------------------------------------------------------------- what an entry's record says


def test_an_entry_is_shown_when_it_is_recorded_and_its_end_adds_the_measured_dwell(store: Store) -> None:
    """The case appears with its entry as soon as the rule's observation is recorded; the ENDED observation of the same
    episode changes that entry (the dwell, and that the person was seen leaving) and never counts as another."""
    assert store.record(entered(1, at_s=2.0)) == [RecordOutcome.CREATED]
    case = store.case()
    assert (case["severity"], case["status"], case["zone_id"]) == ("warning", "open", "door")  # as configured
    assert case["entries"] == {
        "rule": "restricted", "episodes": 1, "at_least": False, "departure_unknown": 0, "review": None,
        **summary(1, 1, 0),
        "shown": [{"entered_utc": stamp(3.0), "began_utc": stamp(2.0), "dwell_ms": 1000, "unseen_ms": None, "last_in_zone_utc": None,
                   "state": "no_end_yet", "cause": None, **UNRECORDED}]}
    assert ("Zone door 1 presence recorded at least 1 separate visit seen entering: 0; seen leaving: 0; 1 recorded by an "
            "earlier build from 12:00:02.000 UTC "
            f"in zone at least 1.0 s; no departure recorded yet {BEGAN}") in store.overview()

    assert store.record(ended(1, at_s=2.0, dwell_s=3.1)) == [RecordOutcome.ENDED_NOTED]
    case = store.case()
    assert case["entries"]["episodes"] == 1 and case["entries"]["review"] is None
    assert case["entries"]["shown"] == [{
        "entered_utc": stamp(3.0), "began_utc": stamp(2.0), "dwell_ms": 3100, "unseen_ms": None, "last_in_zone_utc": stamp(5.1),
        "state": "left", "cause": None, **UNRECORDED}]
    overview = store.overview()
    # an earlier build's record: its "left" is shown with the presence, as recorded, and is not counted as seen
    assert ("Zone door 1 presence recorded at least 1 separate visit seen entering: 0; seen leaving: 0; 1 recorded by an "
            f"earlier build from 12:00:02.000 UTC in zone 3.1 s, then left {BEGAN}") in overview
    assert "Needs review" not in overview and "none needs review" in overview


def test_a_repeated_observation_is_not_another_entry(store: Store) -> None:
    """The runtime may hand an observation over again (no acknowledgment, a restart): the count stays one. So does it
    for a record that holds a second row of an episode under another observation ID (not written by this build's
    incident service: the count is of episode IDs, not of rows)."""
    first, last = entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=3.1)
    assert store.record(first, first, last, last, first) == [
        RecordOutcome.CREATED, RecordOutcome.DUPLICATE, RecordOutcome.ENDED_NOTED, RecordOutcome.DUPLICATE,
        RecordOutcome.DUPLICATE]
    before = store.case()["entries"]
    assert (before["episodes"], before["shown"][0]["state"], before["shown"][0]["dwell_ms"]) == (1, "left", 3100)
    with store.db.write() as c:  # the same episode's rows once more, as another writer might have stored them
        c.execute("""INSERT INTO observations (observation_id, incident_id, outcome, recorded_utc)
                     SELECT observation_id || '.again', incident_id, outcome, recorded_utc FROM observations""")
        c.execute("""INSERT INTO incident_evidence (incident_id, observation_id, episode_id, kind, phase, severity,
                         observed_utc, reason, payload)
                     SELECT incident_id, observation_id || '.again', episode_id, kind, phase, severity, observed_utc,
                            reason, payload FROM incident_evidence""")
    assert store.case()["entries"] == before
    assert "1 presence recorded at least 1 separate visit" in store.overview()


def test_two_entries_that_share_one_case_stay_two(store: Store) -> None:
    """A second entry within the merge window joins the case; the overview still lists both, each with its own start,
    dwell and end, and the roll-up counts distinct entries per zone and rule."""
    outcomes = store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=3.0),
                            entered(2, at_s=20.0), ended(2, at_s=20.0, dwell_s=4.5))
    assert outcomes == [RecordOutcome.CREATED, RecordOutcome.ENDED_NOTED, RecordOutcome.JOINED,
                        RecordOutcome.ENDED_NOTED]
    case = store.case()
    assert case["entries"]["episodes"] == 2
    assert [(e["began_utc"], e["dwell_ms"], e["state"]) for e in case["entries"]["shown"]] == [
        (stamp(2.0), 3000, "left"), (stamp(20.0), 4500, "left")]
    document = read_store(store.path)["incidents"]
    assert document["zones"] == [{"zone_id": "door", "rule": "restricted", "episodes": 2, "at_least": False,
                                  "cases": 1, "review": 0, "seen_entering": 0, "seen_leaving": 0, "line_in": 0,
                                  "line_out": 0}]
    assert document["review"] == 0
    # two presences of an earlier build's record: its "left the zone" is shown as recorded and does not separate
    # them (that build wrote it for one detection outside before a lost track too): one or two visits
    assert case["entries"]["visits"] == {"at_least": 1, "undecided": 1}
    overview = store.overview()
    assert ("Zone presences in the loaded cases (presences, not visits or people): door (restricted zone): "
            "2 presences in 1 case (0 seen entering, 0 seen leaving) none needs review") in overview
    assert ("Zone door 2 presences recorded at least 1 separate visit; 1 more presence may be further visits or "
            "continuations (the record cannot tell) seen entering: 0; seen leaving: 0; 2 recorded by an earlier build "
            f"from 12:00:02.000 UTC in zone 3.0 s, then left {BEGAN} "
            f"from 12:00:20.000 UTC in zone 4.5 s, then left {BEGAN}") in overview


def test_an_earlier_builds_left_the_zone_does_not_prove_two_visits(store: Store) -> None:
    """Beta.2 doorway batch (review of 17a24f2..fa1e672). An earlier build wrote "left the zone" whenever a track's
    latest detection was outside the zone, were it one frame before the track was lost. Its record is shown as it
    is, and it does not separate the next presence from this one: the range must contain the truth. The same shape
    recorded by this build, which says "left the zone" only for a departure measured until the tolerance ran out,
    is two visits."""
    store.record(entered(1, at_s=0.0), ended(1, at_s=0.0, dwell_s=3.0), entered(2, at_s=4.3))
    old = store.case()["entries"]
    assert [e["state"] for e in old["shown"]][0] == "left"  # shown as recorded
    assert (old["seen_leaving"], old["earlier_rule"]) == (0, 2)  # and counted as an earlier build's, not as seen
    assert old["began_unrecorded"] == 2 and old["visits"] == {"at_least": 1, "undecided": 1}


@pytest.mark.parametrize("margin, at_least", [("; edge margin 0.01; step 2; rule 5", 2), ("; edge margin 0.01", 1),
                                              ("; edge margin 0.01; step 2; rule 4", 1), ("", 1)])
def test_this_builds_left_the_zone_separates_two_visits(tmp_path: Path, margin: str, at_least: int) -> None:
    """A record whose ENTERED observation states the rule it was decided under (its edge margin, its step multiple and
    the rule's version) is this build's: its "left the zone" was measured clear of the zone on a track followed
    without a break, beyond twice the margin, and ends a visit. The same record with the margin alone is the build
    of 17 December's, which decided on one margin (beta.2 fix14, the review of 19 December 2026, finding 6: until
    then this test read it as this build's, and two visits); and without any (the independent review of 17 December
    2026) the build before the margin's, which wrote "left the zone" for a foot point a pixel over the edge. Neither
    separates anything."""
    made = Store(tmp_path)
    try:
        began = "; began: first seen in the zone (no entry observed)" + margin
        made.record(*[o.model_copy(update={"reason": o.reason + began}) if o.phase is ZonePhase.ENTERED else o
                      for o in (entered(1, at_s=0.0), ended(1, at_s=0.0, dwell_s=3.0), entered(2, at_s=4.3))])
        case = made.case()["entries"]
        assert case["began_unrecorded"] == 0 and case["visits"] == {"at_least": at_least, "undecided": 2 - at_least}
    finally:
        made.db.close()


@pytest.mark.parametrize("suffix, policy, counted", [
    ("; edge margin 0.01; step 2; rule 5", "current", True),
    # beta.2 fix15: fix14's candidate (never installed) stated rule 4, under which a box that changed its width with
    # the legs hidden, a box narrowed from one side and a box cut by the picture's top still read "left" and "seen
    # entering" (the review of 20 December 2026, findings 1 and 2): shown as recorded, not counted as seen
    ("; edge margin 0.01; step 2; rule 4", "other_rule", False),
    ("; edge margin 0.01", "one_margin", False),  # the build installed on 17 December (and fix13's uninstalled candidate)
    ("; edge margin 0.01; step 2; rule 9", "other_rule", False),  # a rule this build does not know
    ("", None, False),  # the build before the margin
])
def test_only_a_record_that_states_this_builds_rule_is_seen_for_the_bound(tmp_path: Path, suffix: str,
                                                                          policy: str | None, counted: bool) -> None:
    """The review's finding 6. Two presences, the first "left the zone", the second "seen entering": two visits when
    this build's rule decided them, and never when a rule on one margin, an unknown rule or no stated rule did. The
    stored rows are not rewritten; each presence says which kind of record it is."""
    made = Store(tmp_path)
    try:
        margin_words = "'s edge margin" if suffix else ""
        tail = "" if not suffix else ", without a break"
        began = f"; began: seen entering (measured outside the zone{margin_words} for 1.5 s before{tail}){suffix}"
        recorded = [o.model_copy(update={"reason": o.reason + began}) if o.phase is ZonePhase.ENTERED else o
                    for o in (entered(1, at_s=0.0), ended(1, at_s=0.0, dwell_s=3.0), entered(2, at_s=6.0),
                              ended(2, at_s=6.0, dwell_s=2.0))]
        made.record(*recorded)
        stored = [row[0] for row in made.db.connection.execute("SELECT reason FROM incident_evidence ORDER BY evidence_seq")]
        assert stored == [o.reason for o in recorded]  # byte for byte what was recorded
        case = made.case()["entries"]
        assert case["visits"] == ({"at_least": 2, "undecided": 0} if counted else {"at_least": 1, "undecided": 1})
        assert (case["seen_entering"], case["seen_leaving"]) == ((2, 2) if counted else (0, 0))
        assert (case["one_margin"], case["earlier_rule"]) == (
            (0, 0) if counted else (2, 0) if suffix else (0, 2))
        assert [entry.get("policy") for entry in case["shown"]] == [policy, policy]
        assert [entry["state"] for entry in case["shown"]] == ["left", "left"]  # shown as recorded, whatever decided it
        overview = made.overview()
        if policy == "one_margin":
            assert "2 recorded under one edge margin or another rule (not counted as seen)" in overview
            assert ("then left (as a build with one edge margin recorded it: no step beyond twice the margin was "
                    "asked)") in overview
            assert "entry recorded as seen (as a build with one edge margin recorded it" in overview
        if policy == "other_rule":
            stated = suffix.rsplit(" ", 1)[1]
            assert f"then left (as recorded under rule {stated}, which this build does not count)" in overview
        if policy is None:
            assert "2 recorded by an earlier build" in overview
        if counted:
            assert "then left seen entering (measured outside the zone for 1.5 s before)" in overview
            assert "not counted as seen" not in overview and "earlier build" not in overview
        # the same on the case's own page, and read as a finished run's record (the reopened history)
        for finished in (False, True):
            detail = read_incident(made.path, made.case()["incident_id"], finished=finished)
            page = text_of("".join(incident_regions({"generated_utc": "2026-12-19T00:00:00+00:00", **detail}).values()))
            if counted:
                assert "decided under rule 5: edge margin 0.01, a step beyond 2 margins" in page
            else:
                assert ("none of these presences was decided under this build's rule (rule 5: edge margin 0.01, a step "
                        "beyond 2 margins): each is shown as recorded, and none counts as seen entering or seen "
                        "leaving") in page
            assert detail["entries"]["visits"]["at_least"] == (2 if counted else 1)
    finally:
        made.db.close()


def test_a_presence_the_rule_still_holds_ends_at_its_latest_detection_in_the_zone_for_the_visit_range(store: Store) -> None:
    """Beta.2 doorway batch (review of 17a24f2..fa1e672). The rule holds a presence for the gap tolerance after its
    latest detection in the zone. A new track that qualifies meanwhile (a zone whose minimum time is shorter than
    the tolerance) began after that detection, and may be the same person: one or two visits, not two."""
    store.record(entered(1, at_s=0.0), observation(2, "entered", at_s=2.7, dwell_s=0.5))  # 2 began at 2.2 s
    view = entries.presence_view(MonoInstant(BOOT, mono(2.8)), [
        ZonePresence("door", "zone-door-1", mono(0.0), mono(2.0)),   # last detected in the zone at 2.0 s
        ZonePresence("door", "zone-door-2", mono(2.2), mono(2.8))])
    case = store.case(presence=view)["entries"]
    assert [e["state"] for e in case["shown"]] == ["present", "present"]
    assert case["visits"] == {"at_least": 1, "undecided": 1}
    # both measured in the zone at the same report: two people
    both = entries.presence_view(MonoInstant(BOOT, mono(2.8)), [
        ZonePresence("door", "zone-door-1", mono(0.0), mono(2.8)),
        ZonePresence("door", "zone-door-2", mono(2.2), mono(2.8))])
    assert store.case(presence=both)["entries"]["visits"] == {"at_least": 2, "undecided": 0}


@pytest.mark.parametrize("label, cause, clause", [
    ("no_video", "video_lost", "departure not observed: video was lost (stall, outage or disconnect)"),
    ("stalled", "video_lost", "departure not observed: video was lost (stall, outage or disconnect)"),
    ("new_epoch", "reconnected", "departure not observed: the stream reconnected"),
    ("expired", "track_lost", "departure not observed: the track was lost (not detected for the track expiry period)"),
    ("undetected", "not_detected",
     "departure not observed: the person was no longer detected (longer than the gap tolerance)"),
    ("not_confirmed", "track_unconfirmed", "departure not observed: the track was no longer confirmed"),
    (None, "end_unreadable", "departure unknown: its end is recorded in a form this build does not read"),
])
def test_a_departure_nobody_measured_is_unknown_and_the_entry_stays(store: Store, label: str | None, cause: str,
                                                                    clause: str) -> None:
    """A lost track, lost video or a reconnect ends the presence without a measured departure: the entry already
    observed stays, with its measured time as a lower bound and the reason, and the unresolved case asks whether the
    person left. Acknowledging the case answers that: the uncertainty stays stated, the call for review goes."""
    why = END_TEXT[label] if label is not None else "walked into the garden"  # a text this build does not write
    store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=2.9, why=why))
    case = store.case()
    assert case["entries"]["shown"] == [{
        "entered_utc": stamp(3.0), "began_utc": stamp(2.0), "dwell_ms": 2900, "unseen_ms": None, "last_in_zone_utc": stamp(4.9),
        "state": "departure_unknown", "cause": cause, **UNRECORDED}]
    assert (case["entries"]["episodes"], case["entries"]["departure_unknown"]) == (1, 1)
    assert case["entries"]["review"] == {"question": "departure_unknown", "entries": 1, "cause": cause,
                                         "last_in_zone_utc": stamp(4.9)}
    overview = store.overview()
    assert f"from 12:00:02.000 UTC in zone at least 2.9 s; {clause}" in overview
    assert (f"Needs review Did this person leave door? {clause[0].upper()}{clause[1:]}; last measured in the zone "
            "12:00:04.900 UTC.") in overview
    assert "1 needs review" in overview and read_store(store.path)["incidents"]["review"] == 1

    store.service.acknowledge(case["incident_id"], actor="operator", reason="checked the room")
    case = store.case()
    assert case["status"] == "acknowledged" and case["entries"]["review"] is None
    assert case["entries"]["shown"][0]["state"] == "departure_unknown"  # still unknown, and said so
    overview = store.overview()
    assert clause in overview and "Needs review" not in overview and "none needs review" in overview


def test_every_end_reason_the_rule_writes_has_a_stated_outcome() -> None:
    """No reason the zone rule can end a presence with falls through to "not readable"."""
    readable = {entries.LEFT, entries.SCHEDULE_ENDED, entries.DEPARTURE_UNKNOWN}
    for text, label in END_CAUSES.items():
        entry = entries._entry("e", {"entered": (1, stamp(1.0), ENTERED_REASON, mono(0.0), mono(1.0)),
                                     "ended": (2, stamp(3.0), f"presence in zone 'door' ended: {text}", mono(0.0),
                                               mono(3.0))},
                               (entries.NO_END_YET, None), None)
        assert entry["state"] in readable and entry["cause"] != entries.END_UNREADABLE, label
        assert (entry["state"] == entries.LEFT) == (text == "left the zone"), label  # only a measured departure


def test_a_zone_schedule_that_ends_is_not_a_departure_and_asks_nothing(store: Store) -> None:
    store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=30.0, why="outside the zone's schedule"))
    case = store.case()["entries"]
    assert (case["shown"][0]["state"], case["shown"][0]["cause"], case["departure_unknown"], case["review"]) == (
        "schedule_ended", None, 0, None)
    assert "in zone 30.0 s until its schedule ended; still in the zone then" in store.overview()


def test_a_long_stay_is_stated_in_minutes(store: Store) -> None:
    store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=185.4))
    assert "in zone 3 min 05 s, then left" in store.overview()


# ---------------------------------------------------------------- an entry without a recorded end


def test_an_entry_without_an_end_is_in_the_zone_now_only_while_the_running_rule_holds_it(store: Store) -> None:
    """The database cannot tell an entry whose presence continues from one whose end was never written. With what the
    running rules hold (read before the database), it is in the zone now, with its measured time so far; without any
    runtime facts nothing more is claimed than that no departure is recorded yet."""
    store.record(entered(1, at_s=2.0))
    assert (store.case()["entries"]["shown"][0]["state"], store.case()["entries"]["review"]) == ("no_end_yet", None)
    held = store.case(presence=presence((1, 12.4), at_s=14.4))["entries"]
    assert held["shown"] == [{"entered_utc": stamp(3.0), "began_utc": stamp(2.0), "dwell_ms": 12400, "unseen_ms": 0,
                              "last_in_zone_utc": None, "state": "present", "cause": None, **UNRECORDED}]
    assert held["review"] is None and held["departure_unknown"] == 0
    assert ("from 12:00:02.000 UTC still in the zone at the last report, 12.4 s so far"
            in store.overview(presence=presence((1, 12.4), at_s=14.4)))


def test_a_presence_the_rule_still_holds_after_the_person_stepped_out_is_not_called_in_the_zone(store: Store) -> None:
    """The rule keeps a presence for the gap tolerance after its latest in-zone detection. A person measured outside
    the zone for the last 0.8 s is not "still in the zone": the overview says for how long they have not been
    measured in it, and nothing as "now" (the page's own freshness bar says when its report is old)."""
    store.record(entered(1, at_s=2.0))
    stepped_out = presence((1, 3.1), at_s=5.9, unseen_s=0.8)
    [entry] = store.case(presence=stepped_out)["entries"]["shown"]
    assert (entry["state"], entry["dwell_ms"], entry["unseen_ms"]) == ("present", 3100, 800)
    overview = store.overview(presence=stepped_out)
    assert ("from 12:00:02.000 UTC in zone 3.1 s so far; not measured in it for the last 0.8 s, at the last report"
            in overview)
    assert "still in the zone" not in overview and " now" not in overview


def test_an_entry_the_rule_no_longer_holds_and_never_ended_has_an_unknown_departure(store: Store) -> None:
    """The rule has decided past the entry and does not hold its presence, and no end was recorded (its observation
    was dropped): the departure is unknown, the entry stays, and the case asks."""
    store.record(entered(1, at_s=2.0))
    case = store.case(presence=presence(at_s=40.0))["entries"]
    assert (case["shown"][0]["state"], case["shown"][0]["cause"], case["shown"][0]["dwell_ms"]) == (
        "departure_unknown", "end_not_recorded", 1000)
    assert case["review"] == {"question": "departure_unknown", "entries": 1, "cause": "end_not_recorded",
                              "last_in_zone_utc": None}
    overview = store.overview(presence=presence(at_s=40.0))
    assert ("in zone at least 1.0 s; departure unknown: no end was recorded, and the rule no longer follows this "
            "presence") in overview
    assert ("Needs review Did this person leave door? Departure unknown: no end was recorded, and the rule no longer "
            "follows this presence.") in overview


@pytest.mark.parametrize("view", [
    {"at_s": 2.5},  # the status is older than the case's newest entry (it qualified at 3.0 s)
    {"at_s": 40.0, "unrecorded": 1},  # an observation still waits to be recorded: it may be this entry's end
    {"at_s": 40.0, "omitted": 2},  # more presences are held than the status lists
])
def test_an_undecidable_status_never_calls_for_review(store: Store, view: dict[str, Any]) -> None:
    """A page read between a step's record and the next status, a database that is briefly behind, or a full list:
    none of them may turn an entry into an unknown departure. It stays "no departure recorded yet" until a status
    decides it."""
    store.record(entered(1, at_s=2.0))
    case = store.case(presence=presence(**view))["entries"]
    assert (case["shown"][0]["state"], case["shown"][0]["cause"], case["review"]) == ("no_end_yet", None, None)


def test_an_entry_from_another_start_of_the_runtime_is_a_record_that_ends(store: Store) -> None:
    """The rule that observed it is gone (the runtime was restarted on the same database): its end will never be
    written. The same holds for a finished run's record. Neither is called "in the zone", even by an episode ID."""
    store.record(entered(1, at_s=2.0))
    other = presence((1, 9.0), at_s=40.0, boot="boot-b")
    for read in ({"presence": other}, {"presence": presence(at_s=40.0, boot="boot-b")}):
        case = store.case(**read)["entries"]
        assert (case["shown"][0]["state"], case["shown"][0]["cause"]) == ("departure_unknown", "record_ends")
        assert case["review"]["cause"] == "record_ends"
    assert "in zone at least 1.0 s; departure unknown: the record ends without one" in store.overview(presence=other)
    detail = read_incident(store.path, store.case()["incident_id"], finished=True)
    assert detail["entries"]["shown"][0]["cause"] == "record_ends"


def test_an_end_whose_entry_row_is_missing_still_counts_one_entry(store: Store) -> None:
    """An incomplete record (the entry's row is gone, its end is there): the entry is kept, timed from its end."""
    store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=3.1))
    with store.db.write() as c:
        c.execute("DELETE FROM incident_evidence WHERE phase = 'entered'")
    case = store.case()["entries"]
    assert case["episodes"] == 1
    assert case["shown"] == [{"entered_utc": None, "began_utc": stamp(2.0), "dwell_ms": 3100, "unseen_ms": None,
                              "last_in_zone_utc": stamp(5.1), "state": "left", "cause": None, **UNRECORDED}]


def test_an_observation_this_build_cannot_read_is_counted_and_not_measured(tmp_path: Path) -> None:
    """A stored payload that is not this build's zone observation: the entry is counted and timed by its row; no
    dwell is stated."""
    store = Store(tmp_path)
    try:
        store.service.record(IncidentSignal(
            observation_id="zone-x.entered", episode_id="zone-x", camera_id="cam-1", kind="zone.restricted_entry",
            phase=SignalPhase.ENTERED, zone_id="door", rule_revision="rev1", severity=Severity.WARNING,
            title="Person in restricted zone 'door'", observed_utc=T0, boot_id=BOOT, observed_mono_ns=MONO0,
            reason="test", payload="{}", notifiable=True))
        assert store.case()["entries"]["shown"] == [{
            "entered_utc": stamp(0.0), "began_utc": None, "dwell_ms": None, "unseen_ms": None, "last_in_zone_utc": None,
            "state": "no_end_yet", "cause": None, **UNRECORDED}]
        # nothing can be proved with a presence whose times are not readable: one presence, one visit at least
        assert store.case()["entries"]["visits"] == {"at_least": 1, "undecided": 0}
        assert "from 12:00:00.000 UTC time in the zone not readable; no departure recorded yet" in store.overview()
    finally:
        store.db.close()


def test_an_earlier_builds_case_is_shown_as_recorded_and_nothing_of_it_is_counted_as_seen(tmp_path: Path) -> None:
    """The independent review of 17 December 2026, finding 5: old cases are read safely and their history is not
    rewritten. A record that states no edge margin was written by a build for which any distance outside the zone
    counted. Each presence still shows what its record says ("then left", "seen entering"), said to be an earlier
    build's; the case counts none of it as seen, says how many presences an earlier build recorded, and states a
    minimum only."""
    plain = Store(tmp_path / "plain")  # the builds before the doorway batch: no statement of how a presence began
    marginless = Store(tmp_path / "marginless")  # the doorway batch's first build: a statement, and no margin
    try:
        plain.record(entered(1, at_s=0.0), ended(1, at_s=0.0, dwell_s=3.0), entered(2, at_s=4.3))
        case = plain.case()["entries"]
        assert (case["presences"], case["visits"]) == (2, {"at_least": 1, "undecided": 1})
        assert (case["seen_entering"], case["seen_leaving"], case["earlier_rule"]) == (0, 0, 2)
        assert [e["state"] for e in case["shown"]] == ["left", "no_end_yet"] and "margin" not in case["shown"][0]
        overview = plain.overview()
        assert ("Zone door 2 presences recorded at least 1 separate visit; 1 more presence may be further visits or "
                "continuations (the record cannot tell) seen entering: 0; seen leaving: 0; 2 recorded by an earlier "
                f"build from 12:00:00.000 UTC in zone 3.0 s, then left {BEGAN}") in overview
        began = "; began: seen entering (measured outside the zone for 1.5 s before)"
        marginless.record(*[o.model_copy(update={"reason": o.reason + began}) if o.phase is ZonePhase.ENTERED else o
                            for o in (entered(1, at_s=0.0), ended(1, at_s=0.0, dwell_s=3.0), entered(2, at_s=4.3))])
        case = marginless.case()["entries"]
        assert case["visits"] == {"at_least": 1, "undecided": 1}
        assert (case["seen_entering"], case["seen_leaving"], case["earlier_rule"], case["began_unrecorded"]) == (0, 0, 2, 0)
        assert [e["began"] for e in case["shown"]] == ["seen_entering", "seen_entering"]  # its record, as it is
        overview = marginless.overview()
        earlier = "as an earlier build recorded it: any distance outside the zone counted"
        assert f"in zone 3.0 s, then left ({earlier}) entry recorded as seen ({earlier})" in overview
        assert "seen entering: 0; seen leaving: 0; 2 recorded by an earlier build" in overview
    finally:
        plain.db.close()
        marginless.db.close()


def test_a_document_that_still_states_a_most_is_worded_as_a_minimum() -> None:
    """A page's document made by the build before (its "at_most" was its number of presences) is never worded as an
    exact count or a maximum either."""
    from sentinel import status_page

    assert status_page._visits_text({"visits": {"at_least": 2, "at_most": 2}}) == "at least 2 separate visits"
    assert status_page._visits_text({"visits": {"at_least": 1, "at_most": 3}}) == (
        "at least 1 separate visit; 2 more presences may be further visits or continuations (the record cannot tell)")
    assert status_page._visits_text({"visits": {"at_least": 1, "undecided": None}}) == (
        "at least 1 separate visit (the case holds more rows than are read)")


# ---------------------------------------------------------------- bounds, and cases of other kinds


def test_a_case_with_many_entries_lists_the_latest_and_counts_all(store: Store) -> None:
    """Twelve entries in one case: all counted, the three latest listed, an unknown departure among the older ones
    still asked about."""
    for n in range(12):
        why = END_TEXT["expired"] if n == 4 else "left the zone"
        store.record(entered(n, at_s=10.0 * n), ended(n, at_s=10.0 * n, dwell_s=2.0, why=why))
    case = store.case()["entries"]
    assert (case["episodes"], case["at_least"], case["departure_unknown"]) == (12, False, 1)
    assert [e["began_utc"] for e in case["shown"]] == [stamp(90.0), stamp(100.0), stamp(110.0)]
    assert case["review"] == {"question": "departure_unknown", "entries": 1, "cause": "track_lost",
                              "last_in_zone_utc": stamp(42.0)}
    overview = store.overview()
    # an earlier build's record: eleven are recorded as left, which that build wrote for any last detection outside
    # the zone; none of the twelve is separated from the next by it
    assert case["visits"] == {"at_least": 1, "undecided": 11}
    assert (case["seen_leaving"], case["earlier_rule"]) == (0, 12)
    assert ("Zone door 12 presences recorded at least 1 separate visit; 11 more presences may be further visits or "
            "continuations (the record cannot tell) seen entering: 0; seen leaving: 0; 12 recorded by an earlier build "
            "1 without an observed departure the latest 3 listed; every presence is on the case's page") in overview
    assert "last measured in the zone 12:00:42.000 UTC" in overview


def test_a_case_beyond_the_rows_read_reports_its_count_as_a_lower_bound(store: Store, monkeypatch) -> None:
    monkeypatch.setattr(entries, "ROWS_READ", 8)
    for n in range(6):  # twelve rows; the latest eight are read: four whole entries
        store.record(entered(n, at_s=10.0 * n), ended(n, at_s=10.0 * n, dwell_s=2.0))
    case = store.case()["entries"]
    assert (case["episodes"], case["at_least"], len(case["shown"])) == (4, True, 3)
    assert case["visits"] == {"at_least": 1, "undecided": None}  # more rows than are read: no upper bound is stated
    assert "at least 4 presences recorded at least 1 separate visit (the case holds more rows than are read)" \
        in store.overview()
    assert "door (restricted zone): at least 4 presences in 1 case" in store.overview()


def test_reading_a_case_takes_two_queries_whatever_its_size(store: Store) -> None:
    """Bounded work for the Jetson: one query for the case's latest rows (no payload is fetched: SQLite cuts each
    row's two monotonic times out of it, twenty characters each) and one for the payloads of the entries listed."""
    for n in range(40):
        store.record(entered(n, at_s=10.0 * n), ended(n, at_s=10.0 * n, dwell_s=2.0))
    statements: list[str] = []
    connection = store.db.connection
    connection.set_trace_callback(statements.append)
    try:
        case = entries.case_entries(connection, store.case()["incident_id"], "zone.restricted_entry", "open")
    finally:
        connection.set_trace_callback(None)
    assert case is not None and case["episodes"] == 40
    assert len(statements) == 2 and statements[1].count("?") == 0
    selected = statements[0].split(" FROM ")[0]
    assert selected.count("substr(payload,") == 2 == selected.count(", 20) END")  # two cuts, never the column itself
    assert "payload" not in re.sub(r"CASE WHEN instr\(payload, '[^']*'\) > 0 THEN substr\(payload, instr\(payload, "
                                    r"'[^']*'\) \+ \d+, 20\) END", "", selected)
    assert len(re.findall(r"\d+", statements[1].split(" IN ")[1])) == 2 * entries.ENTRIES_SHOWN  # six payloads only


def test_a_case_that_is_not_a_zone_rules_is_shown_as_before(store: Store) -> None:
    """The scene model's advisory has no zone entries: its item and the document are unchanged."""
    store.service.record(IncidentSignal(
        observation_id="hazard-1.entered", episode_id="hazard-1", camera_id="cam-1",
        kind="scene.fire_smoke_candidate", phase=SignalPhase.ENTERED, zone_id=None, rule_revision="hazard-vlm-only-1",
        severity=Severity.WARNING, title="Possible fire or smoke (scene model only, unconfirmed)", observed_utc=T0,
        boot_id=BOOT, observed_mono_ns=MONO0, reason="test", payload="{}", notifiable=False))
    document = read_store(store.path)["incidents"]
    assert set(document) == {"unresolved", "recent"} and "entries" not in document["recent"][0]
    overview = store.overview()
    assert "qualifying" not in overview and "Zone entries" not in overview and "eeds review" not in overview
    assert "entries" not in read_incident(store.path, document["recent"][0]["incident_id"])


def test_what_the_running_rules_hold_is_listed_up_to_a_bound() -> None:
    assert entries.presence_view(None, []) is None  # before the rules' first evaluation
    held = [ZonePresence("door", f"zone-{n}", mono(0.0), mono(n * 0.5)) for n in range(entries.PRESENCES_LISTED + 3)]
    view = entries.presence_view(MonoInstant(BOOT, mono(99.0)), held, unrecorded=2)
    assert view == {"boot_id": BOOT, "evaluated_mono_ns": mono(99.0), "omitted": 3, "unrecorded": 2, "beside": {},
                    "present": {f"zone-{n}": [n * 500, 99_000 - n * 500] for n in range(entries.PRESENCES_LISTED)}}


# ---------------------------------------------------------------- the pages and their documents


def test_a_cases_own_page_states_its_entries_and_its_question(store: Store) -> None:
    store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=3.0),
                 entered(2, at_s=20.0), ended(2, at_s=20.0, dwell_s=2.9, why=END_TEXT["no_video"]))
    detail = read_incident(store.path, store.case()["incident_id"])
    assert detail["entries"]["episodes"] == 2 and detail["entries"]["review"]["cause"] == "video_lost"
    summary = text_of(incident_regions({"generated_utc": T0.isoformat(), **detail})["summary"])
    assert ("Presences 2 presences recorded in restricted zone door: at least 1 separate visit; 1 more presence may be "
            "further visits or continuations (the record cannot tell); seen entering: 0; seen leaving: 0; 2 recorded by "
            "an earlier build; none of these presences was decided under this build's rule (rule 5: edge margin 0.01, "
            "a step beyond 2 margins): each is shown as recorded, and none counts as seen entering or seen leaving; "
            "1 without an observed departure; 1 began or ended with an interruption of the "
            "video.") in summary
    assert ("Needs review Did this person leave door? Departure not observed: video was lost (stall, outage or "
            "disconnect); last measured in the zone 12:00:22.900 UTC.") in summary
    assert f"from 12:00:02.000 UTC {BEGAN} 3.0 s in zone 3.0 s, then left" in summary
    assert f"from 12:00:20.000 UTC {BEGAN} 2.9 s in zone at least 2.9 s; departure not observed: video was lost" in summary
    assert "a tracker that loses a person and finds them again records two presences" in summary
    assert "It is not a person and not a visit" in summary


def test_an_earlier_runs_case_states_its_entries_from_its_finished_record(tmp_path: Path) -> None:
    """Beta.2 phase 2's list of earlier runs: an entry whose end that run never recorded is one whose departure is
    unknown (the record ends), in the list and on the case's page."""
    root = tmp_path / "observe"
    (root / "obs-20261125T110000Z" / "db").mkdir(parents=True)
    (root / "obs-20261125T120000Z" / "db").mkdir(parents=True)
    earlier = Store(root / "obs-20261125T110000Z" / "db")
    earlier.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=3.0), entered(2, at_s=20.0))
    earlier.db.close()
    runs = RunRecords(root=root, current="obs-20261125T120000Z", data="db", database="sentinel.db")
    view = read_earlier(runs)
    [case] = view["recent"]
    assert set(case) == {"incident_id", "kind", "zone_id", "severity", "status", "title", "first_observed_utc",
                         "last_observed_utc", "created_utc", "run", "entries"}
    assert [(e["state"], e["cause"]) for e in case["entries"]["shown"]] == [
        ("left", None), ("departure_unknown", "record_ends")]
    page = text_of(status_regions(build_status(RUNTIME, read_store(tmp_path / "none.db"), T0) | {"earlier_runs": view})[
        "incidents"])
    assert "from 12:00:20.000 UTC in zone at least 1.0 s; departure unknown: the record ends without one" in page
    assert sorted(p.name for p in (root / "obs-20261125T110000Z" / "db").iterdir()) == [
        "sentinel.db", "sentinel.db.lock"]  # the earlier run's folder is left as it was


def test_the_page_reads_the_runtimes_status_before_the_database(tmp_path: Path, monkeypatch) -> None:
    """The entries compare what the rules hold with the stored cases; that is sound only if the database is read
    after the status (it is then never older). The overview and a case's page both do so, and the status document
    does not carry the runtime's presence facts."""
    store = Store(tmp_path)
    store.record(entered(1, at_s=2.0))
    order: list[str] = []
    held = presence((1, 7.0), at_s=9.0)

    def snapshot() -> dict[str, Any]:
        order.append("status")
        return {**RUNTIME, "zone_presence": held}

    import sentinel.status_page as page
    real_store, real_incident = page.read_store, page.read_incident
    monkeypatch.setattr(page, "read_store", lambda *a, **k: (order.append("database"), real_store(*a, **k))[1])
    monkeypatch.setattr(page, "read_incident", lambda *a, **k: (order.append("database"), real_incident(*a, **k))[1])
    server = StatusServer(0, snapshot, store.path, now=lambda: T0)
    try:
        status = server.status()
        assert order == ["status", "database"]
        assert status["incidents"]["recent"][0]["entries"]["shown"][0]["state"] == "present"
        assert "zone_presence" not in status and "zone_presence" not in json.dumps(status)
        order.clear()
        detail = server.incident(status["incidents"]["recent"][0]["incident_id"])
        assert order == ["status", "database"] and detail["entries"]["shown"][0]["dwell_ms"] == 7000
    finally:
        server._httpd.server_close()
        store.db.close()


def test_the_status_document_with_entries_fits_the_strict_evidence_profile(store: Store, tmp_path: Path) -> None:
    """The launcher's status samples are checked against a strict vocabulary: the new fields are in it, with exactly
    the labels this build writes."""
    runner = str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence

    assert face_evidence.ENTRY_STATES.values == frozenset(entries.STATES)
    assert face_evidence.ENTRY_CAUSES.values == frozenset(entries.CAUSES)
    assert face_evidence.ZONE_RULES.values == frozenset(ZONE_KINDS) == frozenset(entries.RULES.values())
    store.service._new_id = lambda now: f"inc-{now:%Y%m%dT%H%M%SZ}-{len(store.cases()):012x}"  # the runtime's ID form
    store.record(entered(1, at_s=2.0), ended(1, at_s=2.0, dwell_s=3.0),
                 entered(2, at_s=20.0), ended(2, at_s=20.0, dwell_s=2.9, why=END_TEXT["expired"]),
                 entered(3, at_s=30.0, zone="gate"))
    for name, read in (("n1", {}), ("n2", {"presence": presence(at_s=90.0)})):
        status = build_status(RUNTIME, read_store(store.path, **read), T0)
        assert status["incidents"]["review"] == (1 if name == "n1" else 2)
        sample = tmp_path / f"status-{name}.json"
        sample.write_text(json.dumps(status))
        assert face_evidence.read(sample, "f2").nonconforming == []
