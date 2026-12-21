"""Beta.2 fix16: what chat reports when it is asked how many people or visits there were.

Three real trips through a doorway on the reference device gave one case with four presences, of which the record
can show at least two visits and leaves two undecided. Nothing here is that footage or any real run's data: the
scene is the repository's own synthetic equivalent with the same record (tests/unit/test_visit_counts.py, one case,
four presences, at least two visits, two undecided), replayed through the edge core's zone rules and the incident
service into a temporary database.

Before this change, "How many people came to the door today?" was sent to the scene model with one current frame,
whose answer is a number about that frame, shown as the answer to a question about the day. Now a question about how
many people or visits there WERE is answered from the records: what they hold of presences, case by case, the fewest
visits each case can show, what it leaves undecided, and that no count of people is recorded. No figure is turned
into an exact count of visits or of people, the model is not asked, the records and the alert are as they were, and
a question about the picture or about who is there now keeps its own path.
"""

from __future__ import annotations

import re
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from doorway_runs import T0, Scene, run_scene  # noqa: E402
from test_chat_evidence import Source  # noqa: E402
from test_status_page_capability import Rig  # noqa: E402
from test_visit_counts import four_episodes  # noqa: E402

from sentinel import chat_evidence, status_page  # noqa: E402
from sentinel.chat_evidence import NO_COUNT, NOT_ADDED, NOT_ZERO, recorded_answer, visits_said  # noqa: E402
from sentinel.media.clock import FakeClock  # noqa: E402
from sentinel.scene.chat_routing import ALERTS, HISTORY, VISUAL, WHO, route  # noqa: E402
from sentinel.status_page import StatusServer  # noqa: E402

NOW = T0 + timedelta(seconds=30)  # the scene ends 23 s after T0
COUNTING = [
    ("How many people came to the door today?", None, True),
    ("How many times did someone come to the doorway?", 86400.0, False),
    ("How many visits were there in the last hour?", 3600.0, False),
    ("How many people entered the doorway zone in the last 10 minutes?", 600.0, False),
    ("How many visitors have there been since the start?", None, True),
    ("How often did somebody enter the zone today?", None, True),
    ("What was the number of people who came by?", 86400.0, False),
    ("How many people have you seen today?", None, True),
    ("How many trips through the doorway were recorded?", 86400.0, False),
    ("how many persons went through the door in the last 2 hours", 7200.0, False),
    ("How many people triggered alerts in the last hour?", 3600.0, False),  # an alert question that asks for a count
]
# what must keep its own path: the picture, who is there now, the records as they were asked for before
OTHERS = [
    ("How many people are in the room?", WHO), ("how many people are here now", WHO),
    ("How many people are in the picture?", VISUAL), ("How many people can you see?", VISUAL),
    ("How many people can be seen?", VISUAL), ("How many people are on the left?", VISUAL),
    ("How many people have a hat on?", VISUAL), ("How many chairs are there?", VISUAL),
    ("Can you see an open door?", VISUAL), ("Which side shows the doorway?", VISUAL),
    ("How many people were in the last picture?", VISUAL),
    ("What happened in the last 10 minutes?", HISTORY),
    ("How many alerts were recorded in the last 10 minutes?", ALERTS),
    ("Can you show me alerts from the last hour?", ALERTS),
]
EXACT = re.compile(r"\b(?:exactly|precisely|in total|altogether)\b|\b\d+ (?:people|persons|visitors|visits|trips)\b|"
                   r"\b(?:one|two|three|four|five) (?:people|persons|person|visitors|visits|visit|trips)\b", re.I)


@pytest.mark.parametrize("question, period_s, since_start", COUNTING)
def test_how_many_people_or_visits_there_were_is_asked_of_the_records(question: str, period_s: Any,
                                                                      since_start: bool) -> None:
    routed = route(question)
    assert (routed.intent, routed.counting) == (ALERTS, True), routed
    assert (routed.period_s, routed.since_start) == (period_s, since_start), routed


@pytest.mark.parametrize("question, intent", OTHERS)
def test_the_picture_who_is_there_now_and_the_other_records_keep_their_own_path(question: str, intent: str) -> None:
    routed = route(question)
    assert routed.intent == intent and routed.counting is False, routed
    if question.startswith("How many alerts"):
        assert routed.period_s == 600.0
    if question.startswith("Can you show me alerts"):
        assert routed.period_s == 3600.0


def answer(question: str, db_path: Path, presence: Any = None, **more: Any) -> dict[str, Any]:
    return recorded_answer(route(question), now_utc=NOW, db_path=db_path, who=None, window=None, started_utc=T0,
                           channels=["telegram"], presence=presence, **more)


def said(document: dict[str, Any]) -> str:
    return " ".join([document["answer"], *document["lines"]])


def test_the_four_presences_of_one_case_are_said_as_presences_with_the_fewest_visits_and_what_is_undecided(
        tmp_path: Path) -> None:
    run = run_scene(four_episodes(), tmp_path, end_ms=23000)
    (case,) = run.cases
    assert run.entries()["presences"] == 4 and run.entries()["visits"] == {"at_least": 2, "undecided": 2}
    # (the interval is the question's own: since this run started, the last hour, or the last 24 hours)
    for question, since in (("How many people came to the door today?", "09:00:00"),
                            ("How many visits were there in the last hour?", "08:00:30"),
                            ("How many times did someone come to the doorway?", "09:00:30")):
        document = answer(question, tmp_path / "sentinel.db", run.snapshot["zone_presence"])
        assert (document["state"], document["kind"], document["intent"]) == ("answered", "recorded", ALERTS)
        assert document["answer"] == (f"No count of people or visits is recorded. Between {since} UTC and 09:00:30 UTC "
                                      "the records hold 4 presences in 1 zone case."), document["answer"]
        (line,) = document["lines"]
        assert line.endswith(f"[incident {case['incident_id']}]: 4 presences; at least 2 separate visits; 2 more "
                             "presences may be further visits or continuations (the record cannot tell)."), line
        assert NO_COUNT in document["limits"] and chat_evidence.RECORDED_NOTE in document["limits"]
        assert document["references"] == {"incidents": [case["incident_id"]]}
        text = said(document)
        assert not EXACT.search(text), EXACT.search(text)  # never an exact count of people or of visits
        for never in ("4 visits", "4 people", "four", "3 ", "three", "2 people", "2 visits.", "visitors"):
            assert never not in text, never
    # the same words as the dashboard's overview, which reads the same record
    assert "4 presences" in run.overview
    assert "at least 2 separate visits; 2 more presences may be further visits or continuations" in run.overview


def test_the_answer_changes_nothing_the_raw_records_and_the_alert_are_as_they_were(tmp_path: Path) -> None:
    run = run_scene(four_episodes(), tmp_path, end_ms=23000)
    db_path = tmp_path / "sentinel.db"

    def stored() -> tuple:
        with sqlite3.connect(db_path) as connection:
            return (connection.execute("SELECT * FROM incident_evidence ORDER BY evidence_seq").fetchall(),
                    connection.execute("SELECT * FROM incidents ORDER BY incident_id").fetchall(),
                    connection.execute("SELECT * FROM outbox ORDER BY outbox_id").fetchall())

    before = stored()
    assert len(before[0]) == len(run.evidence) == 7 and len(before[2]) == run.alerts == 1  # one alert for the one case
    for _ in range(3):
        answer("How many people came to the door today?", db_path, run.snapshot["zone_presence"])
    assert stored() == before
    # and what the alerts answer itself says is what it said before: the case and its queued notification
    plain = answer("Were any alerts triggered today?", db_path)
    assert plain["answer"].startswith("1 incident recorded between") and "queued, not yet attempted" in said(plain)
    assert NO_COUNT not in plain["limits"] and "presence" not in said(plain)


def three_trips_seen_whole() -> Scene:
    """Three trips, each walked into the zone and out of it in view: three presences, each measured in and out."""
    scene = Scene("three-trips")
    for trip, start in enumerate((0, 9000, 18000), start=1):
        scene.path(trip, [(start, 0.25, 0.9), (start + 2000, 0.25, 0.9), (start + 4000, 0.75, 0.9),
                          (start + 6000, 0.75, 0.9), (start + 8000, 0.25, 0.9), (start + 8600, 0.25, 0.9)],
                   width=0.2, height=0.7)
    return scene


def test_three_trips_measured_in_and_out_are_still_at_least_three_and_never_three_people(tmp_path: Path) -> None:
    """Where the record does separate the visits, the answer says the fewest the presences can be ("at least"), in
    the case's own words; it still says nothing about how many different people that was."""
    run = run_scene(three_trips_seen_whole(), tmp_path, end_ms=27500)
    entries = run.entries()
    document = answer("How many people came to the door today?", tmp_path / "sentinel.db", run.snapshot["zone_presence"])
    text = said(document)
    assert f"{entries['presences']} presence" in document["answer"]
    assert visits_said(entries) in text and visits_said(entries).startswith("at least ")
    assert not EXACT.search(text) and "people or visits is recorded" in document["answer"]
    assert "How many different people there were is not recorded." in " ".join(document["limits"])


def test_no_zone_case_is_not_said_as_nobody_and_an_unreadable_database_as_no_data(tmp_path: Path) -> None:
    run = run_scene(Scene("nobody"), tmp_path, end_ms=5000)
    assert run.cases == []
    document = answer("How many people came to the door today?", tmp_path / "sentinel.db")
    assert document["answer"] == ("No count of people or visits is recorded, and no zone case was recorded between "
                                  "09:00:00 UTC and 09:00:30 UTC.")
    assert document["lines"] == [NOT_ZERO] and NO_COUNT in document["limits"]
    for never in ("0 people", "nobody came", "no one came", "0 visits", "no visits"):
        assert never not in said(document).lower(), never
    missing = answer("How many people came to the door today?", tmp_path / "absent" / "sentinel.db")
    assert missing["answer"].startswith("No data: the incident database could not be read")
    assert missing["covered"]["complete"] is False and not EXACT.search(said(missing))


def test_two_cases_are_listed_each_with_its_own_fewest_visits_which_are_not_added_up() -> None:
    read = {"state": "available", "total": 2, "since_utc": "2026-12-16T09:00:00Z", "incidents": [
        {"incident_id": "inc-b", "kind": "zone.restricted_entry", "severity": "warning", "status": "open",
         "title": "Restricted zone entered: door", "created_utc": "2026-12-16T09:00:20Z", "deliveries": [],
         "entries": {"presences": 3, "visits": {"at_least": 1, "undecided": 2}, "at_least": False}},
        {"incident_id": "inc-a", "kind": "zone.restricted_entry", "severity": "warning", "status": "resolved",
         "title": "Restricted zone entered: door", "created_utc": "2026-12-16T09:00:05Z", "deliveries": [],
         "entries": {"presences": 1, "visits": {"at_least": 1, "undecided": 0}, "at_least": False}}]}
    document = chat_evidence.alerts_answer(read, NOW, ["telegram"], counting=True)
    assert document["answer"].endswith("the records hold 4 presences in 2 zone cases.")
    assert document["lines"][0].endswith("[incident inc-b]: 3 presences; at least 1 separate visit; 2 more presences "
                                         "may be further visits or continuations (the record cannot tell).")
    assert document["lines"][1].endswith("[incident inc-a]: 1 presence; at least 1 separate visit.")
    assert document["lines"][2] == NOT_ADDED and "at least 2" not in said(document)  # the two minima are not summed
    assert not EXACT.search(said(document))
    # a case that holds more rows than are read says so, and the total is then a minimum too
    read["incidents"][0]["entries"] = {"presences": 40, "visits": {"at_least": 9, "undecided": None}, "at_least": True}
    more = chat_evidence.alerts_answer(read, NOW, ["telegram"], counting=True)
    assert more["answer"].endswith("the records hold at least 41 presences in 2 zone cases.")
    assert "at least 40 presences; at least 9 separate visits (the case holds more rows than are read)." in more["lines"][0]


@pytest.mark.parametrize("entries", [
    {"visits": {"at_least": 2, "undecided": 2}}, {"visits": {"at_least": 1, "undecided": 0}},
    {"visits": {"at_least": 1, "undecided": 1}}, {"visits": {"at_least": 3, "undecided": None}}, {"visits": {}}, {}])
def test_chat_says_a_cases_visits_in_the_overviews_own_words(entries: dict[str, Any]) -> None:
    assert visits_said(entries) == status_page._visits_text(entries)


def test_through_the_page_server_the_model_is_not_asked_and_no_frame_is_read(tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /chat, against a model stand-in that says "Yes." to anything, with the counters of the capability tests on
    the model, the frame and the encoder. Before this change the first question reached the model."""
    run = run_scene(four_episodes(), tmp_path / "scene", end_ms=23000)
    rig = Rig(tmp_path / "rig", monkeypatch)
    assert rig.server.stop(3.0)
    source = Source(FakeClock(utc=T0))
    rig.snapshot["zone_presence"] = run.snapshot["zone_presence"]
    rig.server = StatusServer(0, lambda: rig.snapshot, tmp_path / "scene" / "sentinel.db", now=lambda: NOW,
                              chat=lambda: rig.service, evidence=lambda: source, guard_notice=lambda: {},
                              guard_seen=lambda seq, state: True)
    rig.server.start()
    rig.port = rig.server.address[1]
    try:
        code, document = rig.ask("How many people came to the door today?")
        assert code == 200 and (document["kind"], document["intent"]) == ("recorded", ALERTS), document
        assert document["answer"].endswith("the records hold 4 presences in 1 zone case.")
        assert "at least 2 separate visits; 2 more presences may be further visits" in document["lines"][0]
        assert document["answer"] != "Yes." and not EXACT.search(said(document))
        assert rig.calls["model"] == 0 and rig.asked == [] and rig.calls["encode"] == 0 and rig.calls["hold"] == 0
        assert rig.calls["frame_read"] == 0
        # the question about the picture still goes to the model, about a frame
        rig.next_second()
        rig.frame()
        code, document = rig.ask("How many people are in the picture?")
        assert code == 202 and document["answer"] == "Yes." and rig.calls["model"] == 1
    finally:
        rig.close()
