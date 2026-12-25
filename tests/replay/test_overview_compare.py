"""Beta.2 incident analytics, increment 1: the labelled replays, and the comparison of the dashboard's overview with
and without the zone-entry summary (``benchmarks/runner/overview_compare.py``).

The replays run the zone rules and the incident service on a fake clock into temporary databases; nothing here uses a
camera or a model. The labels are checked against the scripted scenes with the zone geometry alone, so that what the
comparison counts as expected never comes from the code it measures.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from sentinel.replay import ConnectEvent, DisconnectEvent, FrameEvent
from sentinel.rules.geometry import Anchor, anchor_point, contains
from sentinel.contracts import NormalizedBox

RUNNER = str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner")
if RUNNER not in sys.path:
    sys.path.insert(0, RUNNER)

import overview_compare as oc  # noqa: E402

FIXTURES = {fixture.name: fixture for fixture in oc.load_fixtures(oc.FIXTURES)}
REQUIRED = ("outside_pass", "qualifying_entry", "duplicate_observations", "two_entries_one_case",
            "coverage_lost_during_visit")
CONTROLS = ("track_lost_during_visit", "visit_inside_outage")
EVERY_MS = 100


@pytest.fixture(scope="module")
def results() -> dict[str, dict]:
    return {name: oc.compare(fixture) for name, fixture in FIXTURES.items()}


# ---------------------------------------------------------------- the labels, against the scripted scenes


def scene(fixture: oc.Fixture) -> tuple[dict[int, list[tuple[int, bool]]], list[tuple[int, int]]]:
    """Each frame's people as (tracker ID, feet inside the zone), by frame time; and the intervals between frames."""
    [zone] = fixture.zones
    polygon = tuple((x, y) for x, y in zone["polygon"])
    frames: dict[int, list[tuple[int, bool]]] = {}
    connected = False
    for event in fixture.timeline.events:
        if isinstance(event, ConnectEvent):
            connected = True
        elif isinstance(event, DisconnectEvent):
            connected = False
        elif isinstance(event, FrameEvent):
            assert connected and event.every_ms == EVERY_MS
            for index in range(event.repeat):
                people = []
                for person in event.persons:
                    box = NormalizedBox(x1=person.box[0], y1=person.box[1], x2=person.box[2], y2=person.box[3])
                    people.append((person.track, contains(polygon, anchor_point(box, Anchor.BOTTOM_CENTER))))
                frames[event.at_ms + index * EVERY_MS] = people
    times = sorted(frames)
    gaps = [(a, b) for a, b in zip(times, times[1:]) if b - a != EVERY_MS]
    return frames, gaps


def test_the_fixtures_are_the_five_requested_replays_and_two_controls() -> None:
    assert tuple(FIXTURES) == (*REQUIRED, *CONTROLS)
    assert [f.required for f in FIXTURES.values()] == [True] * 5 + [False] * 2
    assert FIXTURES["duplicate_observations"].repeat_observations
    assert not any(f.repeat_observations for name, f in FIXTURES.items() if name != "duplicate_observations")


@pytest.mark.parametrize("name", [*REQUIRED, *CONTROLS])
def test_the_labels_agree_with_the_scripted_scene(name: str) -> None:
    """Independent of the zone rule and the incident store: with the zone's polygon and the bottom-centre point only,
    every frame that shows someone's feet in the zone lies inside a labelled visit; every frame of a labelled visit
    shows them there, unless the labels say no frame was delivered or the detector did not find them; a departure
    labelled as seen has the same person outside the zone on the frame where the visit ends; and the frames run
    every 100 ms except across exactly the labelled coverage gaps."""
    fixture = FIXTURES[name]
    frames, gaps = scene(fixture)
    assert gaps == list(fixture.gaps_ms)
    assert min(frames) == 0 and max(frames) == fixture.end_ms - EVERY_MS
    for at, people in frames.items():
        for _, inside in people:
            if inside:
                assert any(v.enters_ms <= at < v.leaves_ms for v in fixture.visits), (name, at)
    for visit in fixture.visits:
        seen_inside = [at for at in frames if visit.enters_ms <= at < visit.leaves_ms and any(i for _, i in frames[at])]
        expected = [at for at in frames if visit.enters_ms <= at < visit.leaves_ms
                    and not any(a <= at < b for a, b in visit.undetected_ms)]
        assert seen_inside == expected, (name, visit)
        covered = not any(a < visit.enters_ms < b for a, b in fixture.gaps_ms)
        if covered:  # the visit begins on the first frame that shows the person in the zone
            assert seen_inside[0] == visit.enters_ms
        if visit.departure_seen:  # the same tracked person is outside the zone on the frame the visit ends
            inside_before = {track for track, inside in frames[visit.leaves_ms - EVERY_MS] if inside}
            assert inside_before and inside_before == {track for track, inside in frames[visit.leaves_ms] if not inside}
            assert visit.unknown_because is None
        else:  # nobody could see it end: no frame was delivered at that moment
            assert visit.leaves_ms not in frames and visit.unknown_because == "video_lost"


def test_what_the_labels_expect_is_counted_from_the_labels_alone() -> None:
    """A visit qualifies by its labelled length against the zone's minimum time; whether a detector could have seen
    it qualify, and whether it leaves a question, follow from the labelled gaps."""
    expected = {name: [(v.enters_ms, f.observable(v), f.asks(v)) for v in f.qualifying] for name, f in FIXTURES.items()}
    assert expected == {
        "outside_pass": [],  # half a second in the zone: ordinary movement
        "qualifying_entry": [(2000, True, False)],
        "duplicate_observations": [(3000, True, False)],
        "two_entries_one_case": [(2000, True, False), (20000, True, False)],
        "coverage_lost_during_visit": [(2000, True, True)],  # seen entering, not seen leaving: a question
        "track_lost_during_visit": [(2000, True, False)],  # one visit, seen leaving
        "visit_inside_outage": [(5000, False, False)],  # qualifies, and no frame shows it
    }


# ---------------------------------------------------------------- the comparison


def test_the_before_and_after_table(results: dict[str, dict]) -> None:
    """What the operator can tell from each overview, and the case pages they must open to answer correctly."""
    table = {name: (r["current"]["tells_from_overview"], r["current"]["pages_needed"],
                    r["proposed"]["tells_from_overview"], r["proposed"]["pages_needed"]) for name, r in results.items()}
    assert table == {
        "outside_pass": (True, 0, True, 0),  # nothing listed, and nothing happened that qualifies
        "qualifying_entry": (False, 1, True, 0),
        "duplicate_observations": (False, 1, True, 0),
        "two_entries_one_case": (False, 1, True, 0),
        "coverage_lost_during_visit": (False, 1, True, 0),
        # the controls: neither overview, nor the case's page, gives the right answer
        "track_lost_during_visit": (False, None, False, None),
        "visit_inside_outage": (False, None, False, None),
    }
    assert oc.success(list(results.values())) == {
        "required_replays": 5, "case_pages_opened": {"current": 4, "proposed": 0}, "qualifying_expected": 5,
        "shown_as_entries": 5, "worst_first_display_ms": 1000, "prompt_faults": 0,
        "all_answered_from_overview": True, "met": True}


def test_entries_are_shown_distinctly_promptly_and_without_false_or_duplicate_prompts(results: dict[str, dict]) -> None:
    for name in REQUIRED:
        current, proposed, stored = results[name]["current"], results[name]["proposed"], results[name]["replay"]
        expected = proposed["qualifying_expected"]
        assert (proposed["shown_as_entries"], proposed["recorded_in_a_case_only"], proposed["missed"]) == (expected, 0, 0)
        assert stored["recorded_after_ms"] == [0] * expected  # recorded on the frame the visit qualifies
        assert all(0 <= ms <= oc.POLL_MS for ms in proposed["first_display_after_ms"])  # then at the next poll
        for overview in (current, proposed):
            assert (overview["false_prompts"], overview["duplicate_prompts"]) == (0, 0)
            assert overview["attention_prompts"] == (1 if expected else 0)
            assert overview["entries_recorded"] == expected and overview["duplicate_entries_recorded"] == 0
        assert current["review_calls"] is None  # the current overview has no such signal
        assert (proposed["false_review_calls"], proposed["missed_review_calls"]) == (0, 0)
        assert stored["alerts_queued"] == (1 if expected else 0)  # the unchanged policy: one per case, none for an end
    # the second entry of a shared case: the current overview lists the case, not the entry
    merged = results["two_entries_one_case"]
    assert (merged["current"]["shown_as_entries"], merged["current"]["recorded_in_a_case_only"]) == (1, 1)
    assert merged["proposed"]["first_display_after_ms"] == [1000, 1000]
    # a repeated observation changes nothing: every repeat was a duplicate to the store
    outcomes = [outcome for _, _, _, outcome in results["duplicate_observations"]["replay"]["observations"]]
    assert outcomes == ["created", "duplicate", "ended_noted", "duplicate", "duplicate", "duplicate"]
    assert results["two_entries_one_case"]["replay"]["observations"] == [
        [3000, "entered", 1, "created"], [6000, "ended", 1, "ended_noted"],
        [21000, "entered", 2, "joined"], [25500, "ended", 2, "ended_noted"]]
    # only the visit nobody saw end asks for review
    assert {name: results[name]["proposed"]["review_calls"] for name in REQUIRED} == {
        "outside_pass": 0, "qualifying_entry": 0, "duplicate_observations": 0, "two_entries_one_case": 0,
        "coverage_lost_during_visit": 1}


def test_the_controls_show_the_limits_and_are_not_hidden(results: dict[str, dict]) -> None:
    """Expected entries are counted even where Sentinel created no case; and a tracker that loses a person and finds
    them again makes two entries of one visit, with a call for review the labels do not ask for."""
    outage = results["visit_inside_outage"]
    for overview in (outage["current"], outage["proposed"]):
        assert (overview["qualifying_expected"], overview["shown_as_entries"], overview["missed"],
                overview["missed_not_observable"], overview["attention_prompts"]) == (1, 0, 1, 1, 0)
        assert overview["problems"] == ["reads 0 qualifying entries; 1 happened", "no entry stated near 5.0 s"]
    lost = results["track_lost_during_visit"]
    for overview in (lost["current"], lost["proposed"]):
        assert (overview["entries_recorded"], overview["duplicate_entries_recorded"], overview["missed"]) == (2, 1, 0)
        assert overview["problems"][0] == "reads 2 qualifying entries; 1 happened"
    assert (lost["proposed"]["review_calls"], lost["proposed"]["review_calls_expected"],
            lost["proposed"]["false_review_calls"]) == (1, 0, 1)
    assert lost["current"]["case_pages_opened"] == 1 and lost["proposed"]["case_pages_opened"] == 0


def test_coverage_is_measured_from_the_runtimes_own_video_state(results: dict[str, dict]) -> None:
    lost = results["coverage_lost_during_visit"]
    assert lost["labels"]["coverage_gaps_ms"] == [[4900, 15000]]
    # not fresh from the stale limit (2 s) after the last frame, until the first frame after the reconnect
    assert lost["replay"]["gaps_measured_ms"] == [[6900, 15000]] and lost["replay"]["covered_ms"] == 15900
    assert results["visit_inside_outage"]["replay"]["gaps_measured_ms"] == [[3000, 12000]]  # a disconnect: at once
    for name in ("outside_pass", "qualifying_entry", "duplicate_observations", "two_entries_one_case"):
        assert results[name]["replay"]["gaps_measured_ms"] == []
        assert results[name]["replay"]["covered_ms"] == results[name]["replay"]["length_ms"]
    assert results["track_lost_during_visit"]["proposed"]["false_prompts_per_covered_hour"] == 225.0  # 1 in 16 s
    assert results["qualifying_entry"]["proposed"]["false_prompts_per_covered_hour"] == 0.0


def test_the_overview_changes_as_evidence_arrives_and_stays_one_entry(tmp_path: Path) -> None:
    """The page polled every 2 s through one visit: the entry is there from the first poll after it qualified, as a
    presence the rule holds with its measured time; then as measured outside the zone but not yet counted as left;
    then with its whole time and "then left". One case and one entry at every poll, and never a call for review."""
    fixture = FIXTURES["qualifying_entry"]
    run = oc.replay(fixture, tmp_path)
    seen = []
    for poll in run.polls:
        cases = oc.read_overview(poll.proposed, fixture.start_utc)
        assert len(cases) <= 1 and all(case.review is None for case in cases)
        seen.append((poll.at_ms, [(case.count, [(e.began_ms, e.dwell_ms, e.outcome) for e in case.entries])
                                  for case in cases]))
    assert seen == [
        (0, []), (2000, []),
        (4000, [(1, [(2000, 2000, "present")])]),
        (6000, [(1, [(2000, 3100, "present")])]),
        (8000, [(1, [(2000, 3100, "left")])]), (10000, [(1, [(2000, 3100, "left")])]),
        (12000, [(1, [(2000, 3100, "left")])]),
    ]
    rows = {poll.at_ms: oc.read_overview(poll.proposed, fixture.start_utc) for poll in run.polls}
    # the person was measured outside the zone for 0.9 s before stepping in: less than the gap tolerance, said as such
    began = "entry not confirmed: measured outside the zone for only 0.9 s before"
    assert rows[4000][0].rows[3] == f"from 12:00:02.000 UTC still in the zone at the last report, 2.0 s so far {began}"
    assert rows[6000][0].rows[3] == ("from 12:00:02.000 UTC in zone 3.1 s so far; not measured in it for the last "
                                     f"0.9 s, at the last report {began}")
    assert rows[8000][0].rows[3] == f"from 12:00:02.000 UTC in zone 3.1 s, then left {began}"


def test_the_pages_are_read_as_the_text_they_show(results: dict[str, dict], tmp_path: Path) -> None:
    fixture = FIXTURES["coverage_lost_during_visit"]
    run = oc.replay(fixture, tmp_path)
    [current] = oc.read_overview(run.polls[-1].current, fixture.start_utc)
    [proposed] = oc.read_overview(run.polls[-1].proposed, fixture.start_utc)
    assert current.rows == ["Warning Open", "Person in restricted zone 'door'", "inc-20261125T120003Z-000000000001",
                            "first 12:00:03.000 UTC latest 12:00:03.000 UTC"]
    assert (current.zone, current.status, current.first_ms, current.count, current.entries, current.review) == (
        "door", "Open", 3000, None, [], None)
    assert not current.states_its_entries and current.href == "/incidents/inc-20261125T120003Z-000000000001"
    assert proposed.rows == [
        "Warning Open", "Person in restricted zone 'door'",
        "Zone door 1 presence recorded at least 1 separate visit seen entering: 0; seen leaving: 0 1 without an observed departure",
        "from 12:00:02.000 UTC in zone at least 2.9 s; departure not observed: video was lost (stall, outage or "
        "disconnect) entry not confirmed: measured outside the zone for only 0.9 s before",
        "Needs review Did this person leave door? Departure not observed: video was lost (stall, outage or "
        "disconnect); last measured in the zone 12:00:04.900 UTC.",
        "inc-20261125T120003Z-000000000001", "first 12:00:03.000 UTC latest 12:00:03.000 UTC"]
    assert proposed.entries == [oc.Stated("door", 2000, 2900, "video_lost", "not_confirmed")]
    assert proposed.states_its_entries and proposed.visits == (1, None)  # a minimum: no most is stated
    assert proposed.href == current.href  # the link to the case
    # the case's own page gives the same answer to an operator who opens it, from its stored rows
    for kind in ("current", "proposed"):
        page = run.case_pages[proposed.incident_id][kind]
        assert oc.read_case_page(page, fixture.start_utc, "door") == [oc.Stated("door", 2000, 2900, "video_lost")]


def test_the_scorer_marks_wrong_answers_wrong() -> None:
    """The comparison is not satisfied by a page that merely says something: a wrong count, start, time in the zone
    or ending is a wrong answer."""
    fixture = FIXTURES["qualifying_entry"]  # one visit from 2.0 s, 3.2 s long, seen leaving
    right = oc.Stated("door", 2000, 3100, oc.LEFT)
    assert oc.mistakes([right], fixture) == []
    assert oc.mistakes([], fixture) == ["reads 0 qualifying entries; 1 happened", "no entry stated near 2.0 s"]
    assert oc.mistakes([right, right], fixture) == ["reads 2 qualifying entries; 1 happened"]
    assert oc.mistakes([dataclasses.replace(right, began_ms=4500)], fixture) == ["no entry stated near 2.0 s"]
    assert oc.mistakes([dataclasses.replace(right, dwell_ms=9000)], fixture) == [
        "the entry at 2.0 s is read as 9.0 s in the zone; it was 3.2 s"]
    assert oc.mistakes([dataclasses.replace(right, outcome="video_lost")], fixture) == [
        "the entry at 2.0 s is read as video_lost; the person left in view after 3.2 s"]
    assert oc.mistakes([dataclasses.replace(right, zone="gate")], fixture)
    unseen = FIXTURES["coverage_lost_during_visit"]
    assert oc.mistakes([oc.Stated("door", 2000, 2900, "video_lost")], unseen) == []
    assert oc.mistakes([oc.Stated("door", 2000, 2900, oc.LEFT)], unseen) == [
        "the entry at 2.0 s is read as left; its departure was not in view (video_lost)"]
    assert oc.mistakes([oc.Stated("door", 2000, 2900, "track_lost")], unseen)
    # an entry is complete only if it says when it began and how it ended
    assert right.complete and not dataclasses.replace(right, dwell_ms=None).complete
    assert not oc.Stated("door", 2000, 1000, "no_end_yet").complete and not oc.Stated("door", None, 1, oc.LEFT).complete


def test_an_expected_entry_without_any_case_is_a_miss(tmp_path: Path) -> None:
    """The qualifying entry's replay with its zone switched off: Sentinel records nothing, and the labelled entry is
    still expected, and missed, by both overviews."""
    fixture = FIXTURES["qualifying_entry"]
    off = dataclasses.replace(fixture, zones=tuple({**zone, "enabled": False} for zone in fixture.zones))
    result = oc.compare(off)
    assert result["replay"]["observations"] == [] and result["replay"]["alerts_queued"] == 0
    for kind in ("current", "proposed"):
        measured = result[kind]
        assert (measured["qualifying_expected"], measured["shown_as_entries"], measured["missed"],
                measured["missed_not_observable"]) == (1, 0, 1, 0)  # it was in view: a miss, not a coverage gap
        assert (measured["tells_from_overview"], measured["pages_needed"]) == (False, None)
    assert not oc.success([result])["met"]


# ---------------------------------------------------------------- one entry, one visit (the scorer's own regressions)


def overlapping(order: str = "seen first") -> oc.Fixture:
    """The qualifying entry's replay with a second person labelled in the zone from 1.9 to 4.9 s whom the detector
    never finds: the detector input, and so what Sentinel records, are the control's."""
    control = FIXTURES["qualifying_entry"]
    seen, = control.visits
    unseen = dataclasses.replace(seen, enters_ms=1900, leaves_ms=4900, undetected_ms=((1900, 4900),))
    return dataclasses.replace(control, visits=(seen, unseen) if order == "seen first" else (unseen, seen))


@pytest.mark.parametrize("order", ["seen first", "unseen first"])
def test_one_entry_is_credited_to_one_of_two_overlapping_visits_and_the_other_is_missed(order: str,
                                                                                      tmp_path: Path) -> None:
    """Two labelled visits overlap and Sentinel records one entry: the visit whose person was in view is shown, the
    undetected one is missed (and could not have been seen), and the replay does not pass. Before, the one entry was
    credited to both visits and the replay passed although the overview's answer was wrong."""
    fixture = overlapping(order)
    result = oc.compare(fixture)
    for kind in ("current", "proposed"):
        measured = result[kind]
        assert (measured["qualifying_expected"], measured["entries_recorded"], measured["shown_as_entries"],
                measured["recorded_in_a_case_only"], measured["missed"], measured["missed_not_observable"],
                measured["duplicate_entries_recorded"]) == (2, 1, 1, 0, 1, 1, 0)
        assert measured["first_display_after_ms"] == [1000]  # the shown visit's, as in the control
        assert measured["tells_from_overview"] is False
    assert result["proposed"]["problems"] == ["reads 1 qualifying entry; 2 happened", "no entry stated near 1.9 s"]
    assert result["replay"]["recorded_after_ms"] == [0]
    assert oc.success([result])["met"] is False and oc.success([oc.compare(FIXTURES["qualifying_entry"])])["met"]
    # the credit goes to the visit in view, whichever order the labels list them in
    run = oc.replay(fixture, tmp_path)
    seen_index = [v.undetected_ms for v in fixture.qualifying].index(())
    for kind in ("current", "proposed"):
        final = oc.read_overview(getattr(run.polls[-1], kind), fixture.start_utc)
        assert oc.shown_visits(final, kind, fixture) == {seen_index}


def two_people_overlapping(tmp_path: Path) -> oc.Fixture:
    """Two people in the door zone at once, both detected: one from 2.0 to 5.2 s, the other from 2.5 to 5.7 s; each
    walks in from outside it and leaves in view. Built here, frame by frame every 100 ms, with its labels."""
    control = FIXTURES["qualifying_entry"]

    def box(at: int, enters: int, leaves: int, away: float, inside: float, top: float) -> list[float]:
        """A person 0.2 of the picture wide who walks in from ``away`` and back out, 0.08 a frame at most: their foot
        point is in the zone (its edge is x = 0.6) exactly from ``enters`` up to ``leaves``, and they stand at
        ``inside``. The two stand side by side in the zone, their boxes apart, and walk out one after the other."""
        if enters <= at < leaves:
            x = min(inside, 0.61 + 0.08 * min((at - enters) // 100, (leaves - 100 - at) // 100))
        else:
            x = max(away, 0.53 - 0.08 * ((enters - 100 - at) // 100 if at < enters else (at - leaves) // 100))
        return [round(x - 0.1, 4), top, round(x + 0.1, 4), round(top + 0.7, 4)]

    frames = []
    for at in range(0, 12000, 100):
        persons = []
        if 1000 <= at < 8000:
            persons.append({"track": 1, "box": box(at, 2000, 5200, 0.15, 0.70, 0.2)})
        if 1500 <= at < 8500:
            persons.append({"track": 2, "box": box(at, 2500, 5700, 0.40, 0.90, 0.25)})
        frames.append({"at_ms": at, "event": "frame", "repeat": 1, "every_ms": 100, "persons": persons})
    data_title = "Two people in the door zone at once, both detected, each leaving in view"
    data = {"name": "two_people_overlapping", "title": data_title, "order": 99, "required": True,
            "start_utc": "2026-11-25T12:00:00Z", "end_ms": 12000, "zones": list(control.zones),
            "labels": {"visits": [
                {"zone": "door", "enters_ms": 2000, "leaves_ms": 5200, "departure_seen": True},
                {"zone": "door", "enters_ms": 2500, "leaves_ms": 5700, "departure_seen": True}],
                "coverage_gaps_ms": []},
            "timeline": [{"event": "timeline", "name": "two-people-overlapping", "description": data_title},
                         {"at_ms": 0, "event": "connect"}, *frames]}
    path = tmp_path / "two_people_overlapping.json"
    path.write_text(json.dumps(data))
    return oc.load_fixture(path)


def test_two_overlapping_visits_with_an_entry_each_are_both_shown_and_no_entry_is_a_duplicate(tmp_path: Path) -> None:
    """The neighbouring case: two people overlap in the zone and each makes an entry. Each entry could belong to
    either visit; each is credited to one, so both are shown and neither is an extra entry. Before, each visit
    counted both entries, and the two right entries were reported as two duplicates."""
    fixture = two_people_overlapping(tmp_path)
    frames, gaps = scene(fixture)  # the labels, against the scene's own geometry
    feet_in = {track: [at for at in sorted(frames) for who, inside in frames[at] if who == track and inside]
               for track in (1, 2)}
    assert gaps == [] and {track: (ats[0], ats[-1] + EVERY_MS, len(ats)) for track, ats in feet_in.items()} == {
        1: (2000, 5200, 32), 2: (2500, 5700, 32)}
    result = oc.compare(fixture)
    proposed = result["proposed"]
    assert (proposed["qualifying_expected"], proposed["entries_recorded"], proposed["shown_as_entries"],
            proposed["missed"], proposed["duplicate_entries_recorded"], proposed["duplicate_prompts"]) == (2, 2, 2, 0, 0, 0)
    assert proposed["tells_from_overview"] is True and proposed["problems"] == []
    assert len(proposed["first_display_after_ms"]) == 2 and result["replay"]["recorded_after_ms"] == [0, 0]
    # the current overview lists the case once: one visit shown, the other recorded in the case only
    assert (result["current"]["shown_as_entries"], result["current"]["recorded_in_a_case_only"],
            result["current"]["duplicate_entries_recorded"]) == (1, 1, 0)


def test_the_criterion_requires_the_overviews_own_answer_to_be_right() -> None:
    """Every entry shown, promptly, with no false prompt and fewer pages opened, and yet the overview's answer is
    wrong (it says 3.1 s in the zone; the labels say 5.2 s): the required replays have not met the criterion. Before,
    the wrong answer was reported and the criterion still said met."""
    control = FIXTURES["qualifying_entry"]
    seen, = control.visits
    longer = dataclasses.replace(control, visits=(dataclasses.replace(seen, leaves_ms=7200),))
    result = oc.compare(longer)
    proposed = result["proposed"]
    assert (proposed["shown_as_entries"], proposed["qualifying_expected"], proposed["false_prompts"],
            proposed["duplicate_prompts"], proposed["case_pages_opened"]) == (1, 1, 0, 0, 0)
    assert proposed["tells_from_overview"] is False
    assert proposed["problems"] == ["the entry at 2.0 s is read as 3.1 s in the zone; it was 5.2 s"]
    done = oc.success([result])
    assert (done["all_answered_from_overview"], done["met"]) == (False, False)


# ---------------------------------------------------------------- the operator's workload across every poll
# The review of 2026-12-02 (two replays the scorer undercounted, five controls it got right), on the replays' own
# rendered pages: a labelled visit that needs review and has no case, and a false row gone before the last poll.

REVIEW_COUNTS = ("review_calls_expected", "review_calls", "missed_review_calls", "missed")


def review_counts(run: oc.Run) -> tuple[int, ...]:
    measured = oc.measure(run, oc.PROPOSED)
    return tuple(measured[key] for key in REVIEW_COUNTS)


def without_badges(run: oc.Run) -> oc.Run:
    """The same run, its one case kept on every poll, but never shown as asking for review."""
    def cases(poll: oc.Poll) -> list[oc.CaseShown]:
        return oc.read_overview(poll.proposed, run.fixture.start_utc)

    early = next(poll for poll in run.polls if cases(poll) and not any(case.review for case in cases(poll)))
    return dataclasses.replace(run, polls=[dataclasses.replace(poll, proposed=early.proposed)
                                           if any(case.review for case in cases(poll)) else poll
                                           for poll in run.polls])


def without_cases(run: oc.Run) -> oc.Run:
    """The same labelled visit, and Sentinel showing and storing nothing: every poll as the first, empty one."""
    empty = run.polls[0]
    assert not oc.read_overview(empty.proposed, run.fixture.start_utc)
    return dataclasses.replace(run, recorded=[], case_pages={},
                               polls=[dataclasses.replace(poll, proposed=empty.proposed, current=empty.current,
                                                          snapshot=empty.snapshot) for poll in run.polls])


@pytest.mark.parametrize("case, expected", [
    ("review correctly requested", (1, 1, 0, 0)),
    ("observable entry with no case", (1, 0, 1, 1)),
    ("case saved but badge missing", (1, 0, 1, 0)),
    ("visit entirely during outage", (0, 0, 0, 1)),
])
def test_a_visit_that_needs_review_is_a_missed_call_when_no_request_covers_it(case: str, expected: tuple[int, ...],
                                                                             tmp_path: Path) -> None:
    """(expected, shown, missed review calls, missed entries.) A labelled visit that could be seen entering and
    nobody could see leave asks for review. With no case at all it asked for review all the same, and no request
    answered it: before, missed review calls were counted only among the cases Sentinel had saved, so this one
    counted none."""
    lost = oc.replay(FIXTURES["coverage_lost_during_visit"], tmp_path / "lost")
    run = {"review correctly requested": lambda: lost,
           "observable entry with no case": lambda: without_cases(lost),
           "case saved but badge missing": lambda: without_badges(lost),
           "visit entirely during outage": lambda: oc.replay(FIXTURES["visit_inside_outage"], tmp_path / "out")}[case]()
    assert review_counts(run) == expected
    if expected[2]:  # a missed call is a prompt fault: the criterion is not met
        assert oc.success([{"required": True, oc.CURRENT: oc.measure(run, oc.CURRENT),
                            oc.PROPOSED: oc.measure(run, oc.PROPOSED)}])["met"] is False


@pytest.mark.parametrize("case, shown_at, expected_false, expected_met", [
    ("clean negative", (), 0, True),
    ("same false row at 4 s and 6 s only", (4000, 6000), 1, False),
    ("same false row through final poll", "from 4000", 1, False),
])
def test_a_false_row_counts_once_however_many_polls_show_it_and_whether_or_not_it_stays(
        case: str, shown_at: Any, expected_false: int, expected_met: bool, tmp_path: Path) -> None:
    """The labelled outside pass (nothing qualifies), with the qualifying entry's real case row shown on some of its
    polls: an unrelated unresolved case, a false demand for the operator's attention. Shown at 4 s and 6 s and gone
    by the last poll, it was not counted at all (the prompts were read from the last poll only), and the benchmark
    passed beside the ordinary qualifying-entry control. One distinct false prompt, however many polls show it."""
    negative = oc.replay(FIXTURES["outside_pass"], tmp_path / "negative")
    positive = oc.replay(FIXTURES["qualifying_entry"], tmp_path / "positive")
    assert not negative.fixture.qualifying and negative.covered_ms == 12000
    by_time = {poll.at_ms: poll for poll in positive.polls}
    times = {poll.at_ms for poll in negative.polls if poll.at_ms >= 4000} if shown_at == "from 4000" else set(shown_at)
    polls = [by_time[poll.at_ms] if poll.at_ms in times else poll for poll in negative.polls]
    rows = [case.incident_id for poll in polls for case in oc.read_overview(poll.proposed, negative.fixture.start_utc)
            if case.status in oc.UNRESOLVED]
    assert len(rows) == len(times) and len(set(rows)) == expected_false  # the same row on every poll that shows it
    run = dataclasses.replace(negative, polls=polls, case_pages=positive.case_pages)
    proposed = oc.measure(run, oc.PROPOSED)
    assert (proposed["false_prompts"], proposed["attention_prompts"], proposed["duplicate_prompts"]) == (
        expected_false, expected_false, 0)
    assert proposed["false_prompts_per_covered_hour"] == expected_false * 3_600_000 / 12000
    assert proposed["attention_prompts_final"] == (1 if shown_at == "from 4000" else 0)  # the last poll, apart
    control = {"required": True, oc.CURRENT: oc.measure(positive, oc.CURRENT),
               oc.PROPOSED: oc.measure(positive, oc.PROPOSED)}
    measured = {"required": True, oc.CURRENT: oc.measure(run, oc.CURRENT), oc.PROPOSED: proposed}
    assert oc.success([control, measured])["met"] is expected_met


def test_one_request_covers_only_the_visits_it_gives_evidence_for(tmp_path: Path) -> None:
    """The coverage-loss replay labelled with a second visit at the same time that also needs review (both entered in
    view, nobody saw either leave), while Sentinel's input holds one person: one case, one entry, one request. The
    request covers one visit; the other's review is missed. Before, a request was credited to every visit its case
    could belong to."""
    fixture = FIXTURES["coverage_lost_during_visit"]
    seen, = fixture.visits
    labelled = dataclasses.replace(fixture, visits=(seen, dataclasses.replace(seen, enters_ms=2400)))
    assert [labelled.asks(v) for v in labelled.visits] == [True, True]
    run = oc.replay(labelled, tmp_path)
    proposed = oc.measure(run, oc.PROPOSED)
    assert (proposed["review_calls_expected"], proposed["review_calls"], proposed["missed_review_calls"],
            proposed["false_review_calls"], proposed["entries_recorded"]) == (2, 1, 1, 0, 1)


def two_visits_lost_in_one_case(tmp_path: Path) -> oc.Fixture:
    """One person enters the door zone twice, 15 s apart; each time the camera stops delivering frames while they are
    in it, and they leave meanwhile: two entries in one case, neither departure seen. Built here frame by frame."""
    control = FIXTURES["coverage_lost_during_visit"]
    outside, inside = [0.05, 0.2, 0.25, 0.9], [0.65, 0.2, 0.85, 0.9]
    events: list[dict[str, Any]] = [{"at_ms": 0, "event": "connect"}]
    for start in (0, 15000):  # each cycle: 1 s empty, 1 s outside, then in the zone until the frames stop at +4.9 s
        events += [{"at_ms": start, "event": "frame", "repeat": 10, "every_ms": 100, "persons": []},
                   {"at_ms": start + 1000, "event": "frame", "repeat": 10, "every_ms": 100,
                    "persons": [{"track": 1 + start // 15000, "box": outside}]},
                   {"at_ms": start + 2000, "event": "frame", "repeat": 29, "every_ms": 100,
                    "persons": [{"track": 1 + start // 15000, "box": inside}]},
                   {"at_ms": start + 8000, "event": "disconnect", "note": "the capture reports the stream as ended"},
                   {"at_ms": start + 13000, "event": "connect"},
                   {"at_ms": start + 13000, "event": "frame", "repeat": 20, "every_ms": 100, "persons": []}]
    title = "One person, two visits to the door zone, each lost when the camera stops delivering frames"
    data = {"name": "two_visits_lost_in_one_case", "title": title, "order": 98, "required": True,
            "start_utc": "2026-11-25T12:00:00Z", "end_ms": 30000, "zones": list(control.zones),
            "labels": {"visits": [
                {"zone": "door", "enters_ms": 2000, "leaves_ms": 9000, "departure_seen": False,
                 "departure_unknown_because": "video_lost"},
                {"zone": "door", "enters_ms": 17000, "leaves_ms": 24000, "departure_seen": False,
                 "departure_unknown_because": "video_lost"}],
                "coverage_gaps_ms": [[4900, 13000], [19900, 28000]]},
            "timeline": [{"event": "timeline", "name": "two-visits-lost-in-one-case", "description": title}, *events]}
    path = tmp_path / "two_visits_lost_in_one_case.json"
    path.write_text(json.dumps(data))
    return oc.load_fixture(path)


def test_one_request_whose_case_holds_an_entry_for_each_visit_covers_both(tmp_path: Path) -> None:
    """The other side: one case holds both visits' entries, each with its departure not seen, and one request is shown
    for it. It covers both visits, because its case gives an entry for each: nothing is missed or false."""
    fixture = two_visits_lost_in_one_case(tmp_path)
    frames, gaps = scene(fixture)  # the labels, against the scene's own geometry
    assert gaps == [(4800, 13000), (19800, 28000)]  # no frame from 4.9 s and from 19.9 s (the labels' gaps)
    feet_in = sorted(at for at in frames for _, inside in frames[at] if inside)
    assert (feet_in[0], feet_in[28], feet_in[29], feet_in[-1], len(feet_in)) == (2000, 4800, 17000, 19800, 58)
    assert [fixture.asks(v) for v in fixture.visits] == [True, True]
    run = oc.replay(fixture, tmp_path / "run")
    final = oc.read_overview(run.polls[-1].proposed, fixture.start_utc)
    assert len(final) == 1 and len(final[0].entries) == 2  # one case, both entries in it
    proposed = oc.measure(run, oc.PROPOSED)
    assert (proposed["review_calls_expected"], proposed["review_calls"], proposed["missed_review_calls"],
            proposed["false_review_calls"]) == (2, 1, 0, 0)


def test_the_command_writes_its_report_and_gives_the_same_one_again(tmp_path: Path, capsys) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    assert oc.main(["--out", str(first), "--require-success"]) == 0
    assert oc.main(["--out", str(second)]) == 0
    capsys.readouterr()
    assert sorted(p.name for p in first.iterdir()) == ["results.json", "samples", "summary.md"]
    assert (first / "results.json").read_text() == (second / "results.json").read_text()  # reproducible
    report = json.loads((first / "results.json").read_text())
    assert [r["name"] for r in report["results"]] == [*REQUIRED, *CONTROLS] and report["success"]["met"] is True
    summary = (first / "summary.md").read_text()
    assert "| two_entries_one_case | 2 | no | 1 | yes | 0 |" in summary
    assert "| visit_inside_outage (control) | 1 | no | cannot (0 opened) | no | cannot (0 opened) |" in summary
    assert "- Case pages opened: 4 with the current overview, 0 with the proposed one." in summary
    assert len(list((first / "samples").iterdir())) == 14
    assert (first / "samples" / "two_entries_one_case.proposed.txt").read_text().splitlines()[2:5] == [
        "Zone door 2 presences recorded at least 2 separate visits seen entering: 0; seen leaving: 2",
        "from 12:00:02.000 UTC in zone 2.9 s, then left entry not confirmed: measured outside the zone for only 0.9 s before",
        "from 12:00:20.000 UTC in zone 4.4 s, then left entry not confirmed: measured outside the zone for only 0.9 s before"]
