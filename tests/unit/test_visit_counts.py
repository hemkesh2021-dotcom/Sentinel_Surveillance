"""Beta.2 doorway batch, item 1: fewer false visit counts.

One adjusted trial run produced one case with four episodes: one observed exit, one expired track, one video stall
and one episode without a closing observation; a new track appeared about 1.2 s after the expiry, and the first
episode began near startup. The true number of crossings is unknown, and the dashboard said "4 qualifying entries".

These scenes are synthetic equivalents (no real run's data): scripted detections on a fake clock, through the edge
core's zone rules and the incident service into a temporary database, read back by the dashboard's own functions.
They pin what the record may claim: a presence of at least the zone's minimum time is a presence, however it began
and ended; an entry or an exit is stated only when it was measured; a track change, a stall, a reconnect or a start
inside the zone invents neither; presences are never joined by track number, nearness or time; and the summary says
how many separate visits the record can show, as a range, with every raw observation kept as it was recorded.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from doorway_runs import DOOR, INSIDE, INSIDE_2, JUST_OUTSIDE, OUTSIDE, Scene, door, run_scene
from sentinel.incidents import entries
from sentinel.rules import zones as zone_rules
from sentinel.rules.zones import ZonePhase


def four_episodes() -> Scene:
    """The trial's sequence: a person in the zone when video starts, whose track expires; a new track about 1.2 s
    after the expiry, lost when the video stalls; a track that is there when frames return and walks out in view; and
    a last track that is still in the zone when the record ends."""
    return (Scene("four-episodes")
            .see(1, INSIDE, 0, 4000)            # in the zone from the first frame; detections stop at 4.0 s
            .see(2, INSIDE, 6200, 9000)         # a new track, about 1.2 s after track 1 expired (at about 5.0 s)
            .stall(9000, 12000)                 # no frame for 3 s: track 2 is lost with the video
            .see(3, INSIDE, 12000, 15000)       # in the zone when frames return
            .see(3, OUTSIDE, 15000, 17500)      # and walks out of it in view
            .see(4, INSIDE, 20000, 23000))      # still in the zone when the record ends


def test_the_four_episode_sequence_is_four_presences_and_not_four_visits(tmp_path: Path) -> None:
    run = run_scene(four_episodes(), tmp_path, end_ms=23000)
    assert len(run.cases) == 1
    case = run.entries()
    assert case["presences"] == 4
    assert case["visits"] == {"at_least": 2, "at_most": 4}  # the observed exit separates the last presence; no more is known
    assert case["seen_entering"] == 0 and case["seen_leaving"] == 1
    began = [entry["began"] for entry in case["shown_all"]]
    assert began == [zone_rules.FIRST_SEEN_INSIDE] * 4  # no entry was measured: each track was first seen in the zone
    assert [entry["coverage"] for entry in case["shown_all"]] == ["startup", None, "resumed", None]
    assert [(entry["state"], entry["cause"]) for entry in case["shown_all"]] == [
        (entries.DEPARTURE_UNKNOWN, entries.TRACK_LOST), (entries.DEPARTURE_UNKNOWN, entries.VIDEO_LOST),
        (entries.LEFT, None), (entries.PRESENT, None)]
    # what the overview says: presences and a range of visits, never a count of entries or visits it cannot know
    assert "4 presences" in run.overview
    assert "at least 2 and at most 4 separate visits" in run.overview
    assert "qualifying entr" not in run.overview and "4 visits" not in run.overview and "4 entries" not in run.overview
    # the drill-down: the case's page lists every presence with how it began and how it ended
    [page] = run.pages.values()
    for said in ("first seen in the zone", "after video started", "after video resumed", "then left",
                 "the track was lost", "video was lost"):
        assert said in page, said


def test_a_finished_record_says_the_last_presence_has_no_closing_observation(tmp_path: Path) -> None:
    run = run_scene(four_episodes(), tmp_path, end_ms=23000, finished=True)
    case = run.entries()
    assert case["presences"] == 4 and case["visits"] == {"at_least": 2, "at_most": 4}
    assert (case["shown_all"][-1]["state"], case["shown_all"][-1]["cause"]) == (entries.DEPARTURE_UNKNOWN,
                                                                               entries.RECORD_ENDS)


def test_every_raw_observation_stays_as_it_was_recorded(tmp_path: Path) -> None:
    """The summary is derived: the rule observations, their IDs, times, rule revision and the incident's ID are those
    the rule emitted and the service stored, one alert for the case."""
    run = run_scene(four_episodes(), tmp_path, end_ms=23000)
    emitted = [observation for _, observation in run.observations]
    assert [o.phase for o in emitted].count(ZonePhase.ENTERED) == 4 and len(emitted) == 7  # 4 entries, 3 ends
    assert [row["observation_id"] for row in run.evidence] == [o.observation_id for o in emitted]
    assert [row["episode_id"] for row in run.evidence] == [o.episode_id for o in emitted]
    assert [row["payload"] for row in run.evidence] == [o.model_dump_json() for o in emitted]
    assert [row["reason"] for row in run.evidence] == [o.reason for o in emitted]
    assert len({o.zone_revision for o in emitted}) == 1
    assert len({row["incident_id"] for row in run.evidence}) == 1 == len(run.cases)
    assert len({o.episode_id for o in emitted}) == 4  # four episodes, each with its own ID: none was merged or dropped
    assert run.alerts == 1
    # the one-second presence rule is unchanged: each presence qualified after the zone's minimum time
    for _, observation in run.observations:
        if observation.phase is ZonePhase.ENTERED:
            assert 1000 <= observation.duration_ms < 1100


def test_two_people_in_the_zone_at_once_are_two_visits(tmp_path: Path) -> None:
    scene = Scene("two-at-once").see(1, INSIDE, 0, 5000).see(2, INSIDE_2, 1000, 5000)
    case = run_scene(scene, tmp_path, end_ms=8000).entries()
    assert case["presences"] == 2
    assert case["visits"] == {"at_least": 2, "at_most": 2}  # both tracks were measured in the zone at the same time
    assert case["seen_leaving"] == 0  # and neither was seen leaving


def test_a_reused_track_number_is_a_new_presence_and_is_not_joined_by_its_number(tmp_path: Path) -> None:
    scene = (Scene("id-reuse").see(1, INSIDE, 0, 3000)   # track 1, lost at 3.0 s (expired at about 4.0 s)
             .see(1, INSIDE, 6000, 9000)                  # the tracker gives the number 1 again, 2 s later
             .see(1, OUTSIDE, 9000, 11500))               # and this one walks out in view
    run = run_scene(scene, tmp_path, end_ms=12000)
    case = run.entries()
    assert case["presences"] == 2
    assert len({o.episode_id for _, o in run.observations}) == 2
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.FIRST_SEEN_INSIDE] * 2
    assert case["visits"] == {"at_least": 1, "at_most": 2}  # the same number proves nothing either way
    assert "at least 1 and at most 2 separate visits" in run.overview


def test_a_real_second_visit_is_counted_as_one(tmp_path: Path) -> None:
    """Seen walking in, seen walking out, and seen walking in again: two visits, stated exactly."""
    scene = (Scene("second-visit").see(1, OUTSIDE, 0, 2000).see(1, INSIDE, 2000, 5000).see(1, OUTSIDE, 5000, 8000)
             .see(1, INSIDE, 8000, 11000).see(1, OUTSIDE, 11000, 13500))
    run = run_scene(scene, tmp_path, end_ms=14000)
    case = run.entries()
    assert case["presences"] == 2 and case["visits"] == {"at_least": 2, "at_most": 2}
    assert case["seen_entering"] == 2 and case["seen_leaving"] == 2
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.SEEN_ENTERING] * 2
    assert "2 presences" in run.overview and "2 separate visits" in run.overview
    assert "at least" not in run.overview.split("separate visits")[0].rsplit("presences", 1)[1]


def test_one_detection_outside_the_zone_before_a_lost_track_is_not_an_observed_exit(tmp_path: Path) -> None:
    """A box that flickers out of the zone on its last detection and is then lost was not seen leaving: the next
    track in the zone may be the same person, and the record must not say two visits."""
    scene = (Scene("flicker-out").see(1, INSIDE, 0, 3000).see(1, JUST_OUTSIDE, 3000, 3100)  # one frame outside
             .see(2, INSIDE, 4300, 8000))
    run = run_scene(scene, tmp_path, end_ms=8000)
    case = run.entries()
    first = case["shown_all"][0]
    assert first["state"] == entries.DEPARTURE_UNKNOWN and first["cause"] == entries.LEFT_UNCONFIRMED
    assert case["seen_leaving"] == 0
    assert case["visits"] == {"at_least": 1, "at_most": 2}
    ended = [o for _, o in run.observations if o.phase is ZonePhase.ENDED]
    assert zone_rules.end_cause(ended[0].reason) == zone_rules.OUT_UNSEEN


def test_a_track_measured_outside_for_the_tolerance_is_seen_leaving_as_before(tmp_path: Path) -> None:
    """The control: an exit that was measured stays an observed exit, at the same moment and with the same text."""
    scene = Scene("leaves").see(1, INSIDE, 0, 3000).see(1, OUTSIDE, 3000, 6000)
    run = run_scene(scene, tmp_path, end_ms=6000)
    [(ended_ms, ended)] = [(ms, o) for ms, o in run.observations if o.phase is ZonePhase.ENDED]
    assert ended.reason == "presence in zone 'door' ended: left the zone"
    assert 3900 < ended_ms < 4200  # one gap tolerance after its last detection in the zone
    assert run.entries()["shown_all"][0]["state"] == entries.LEFT


def test_a_track_seen_outside_only_briefly_is_not_a_confirmed_entry(tmp_path: Path) -> None:
    """Measured outside the zone for less than the gap tolerance before its first detection in it: the entry is
    stated as it was measured, and it does not separate this presence from an earlier one."""
    scene = (Scene("brief").see(1, INSIDE, 0, 3000)                # an earlier presence, its track lost
             .see(2, JUST_OUTSIDE, 4500, 4800).see(2, INSIDE, 4800, 8000))  # 0.3 s outside, then in
    case = run_scene(scene, tmp_path, end_ms=8000).entries()
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.FIRST_SEEN_INSIDE,
                                                              zone_rules.BRIEFLY_OUTSIDE]
    assert case["seen_entering"] == 0 and case["visits"] == {"at_least": 1, "at_most": 2}


def test_a_reconnect_with_a_person_in_the_zone_invents_no_entry_and_no_exit(tmp_path: Path) -> None:
    scene = Scene("reconnect").see(1, INSIDE, 0, 4000).reconnect(4000, 5000).see(1, INSIDE, 5000, 9000)
    run = run_scene(scene, tmp_path, end_ms=9000)
    case = run.entries()
    assert case["presences"] == 2 and case["seen_entering"] == 0 and case["seen_leaving"] == 0
    first, second = case["shown_all"]
    assert (first["state"], first["cause"]) in ((entries.DEPARTURE_UNKNOWN, entries.RECONNECTED),
                                                (entries.DEPARTURE_UNKNOWN, entries.VIDEO_LOST))
    assert second["began"] == zone_rules.FIRST_SEEN_INSIDE and second["coverage"] == "reconnect"
    assert case["visits"] == {"at_least": 1, "at_most": 2}
    assert case["coverage_interrupted"] == 2  # both presences touch the interruption: one ended by it, one began after it


def test_records_of_an_earlier_build_are_read_and_say_what_they_do_not_record(tmp_path: Path) -> None:
    """A presence recorded before this change has no statement of how it began: it is listed as before, its entry is
    'not recorded', and it never counts as a seen entry."""
    assert zone_rules.begin_facts("confirmed track 1 in restricted zone 'door' for 1.0 s (threshold 1 s); "
                                  "identity not considered") is None
    assert zone_rules.end_cause("presence in zone 'door' ended: left the zone") == zone_rules.OUTSIDE


@pytest.mark.parametrize("stall", [(3000, 9000)])
def test_no_case_is_not_no_visit_when_coverage_was_interrupted(tmp_path: Path, stall: tuple[int, int]) -> None:
    """Zero cases: the overview says what was covered. Nobody is detected, the video stalls for six seconds, and the
    page must not read as 'nothing happened' for that time."""
    scene = Scene("blind").stall(*stall)
    run = run_scene(scene, tmp_path, end_ms=12000)
    assert not run.cases
    assert "No incidents recorded" in run.overview
    assert "1 interruption" in run.overview and "not recorded" in run.overview
    coverage = run.snapshot["coverage"]
    assert coverage["gaps_total"] == 1 and 3500 <= coverage["gap_ms_total"] <= 4500  # stale 2 s after the last frame


def test_no_case_with_unbroken_coverage_still_names_the_blind_spots(tmp_path: Path) -> None:
    run = run_scene(Scene("quiet"), tmp_path, end_ms=8000)
    assert not run.cases
    assert "no interruption" in run.overview
    assert "does not show that nobody was there" in run.overview


def test_the_zone_under_test_is_the_harness_zone() -> None:
    assert door()["polygon"] == DOOR
