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

from doorway_runs import DOOR, INSIDE, INSIDE_2, Scene, door, run_scene
from sentinel.incidents import entries
from sentinel.rules import zones as zone_rules
from sentinel.rules.zones import ZonePhase


PERSON = {"width": 0.2, "height": 0.7}  # a walker's box, as INSIDE's: where INSIDE stands, their foot point is (0.75, 0.9)


def walk(track: int, points: list[tuple[int, float]]) -> tuple[int, list[tuple[int, float, float]]]:
    """A person who walks along y = 0.9 between ``points`` (ms, x), a quarter of the picture's width a second at
    most: their box overlaps from frame to frame, as a person's does. (A box that changed place between two frames
    was these scenes' rendering of a walk until the review of 17 December 2026; it is a jump, and proves nothing.)"""
    return track, [(at, x, 0.9) for at, x in points]


def four_episodes() -> Scene:
    """The trial's sequence: a person in the zone when video starts, whose track expires; a new track about 1.2 s
    after the expiry, lost when the video stalls; a track that is there when frames return and walks out in view; and
    a last track that is still in the zone when the record ends."""
    return (Scene("four-episodes")
            .see(1, INSIDE, 0, 4000)            # in the zone from the first frame; detections stop at 4.0 s
            .see(2, INSIDE, 6200, 9000)         # a new track, about 1.2 s after track 1 expired (at about 5.0 s)
            .stall(9000, 12000)                 # no frame for 3 s: track 2 is lost with the video
            # in the zone when frames return, and walks out of it in view (over the edge at 15.0 s)
            .path(*walk(3, [(12000, 0.75), (14400, 0.75), (16400, 0.25), (17500, 0.25)]), **PERSON)
            .see(4, INSIDE, 20000, 23000))      # still in the zone when the record ends


def test_the_four_episode_sequence_is_four_presences_and_not_four_visits(tmp_path: Path) -> None:
    run = run_scene(four_episodes(), tmp_path, end_ms=23000)
    assert len(run.cases) == 1
    case = run.entries()
    assert case["presences"] == 4
    assert case["visits"] == {"at_least": 2, "undecided": 2}  # the observed exit separates the last presence; no more is known
    assert case["seen_entering"] == 0 and case["seen_leaving"] == 1
    began = [entry["began"] for entry in case["shown_all"]]
    assert began == [zone_rules.FIRST_SEEN_INSIDE] * 4  # no entry was measured: each track was first seen in the zone
    assert [entry["coverage"] for entry in case["shown_all"]] == ["startup", None, "resumed", None]
    assert [(entry["state"], entry["cause"]) for entry in case["shown_all"]] == [
        (entries.DEPARTURE_UNKNOWN, entries.TRACK_LOST), (entries.DEPARTURE_UNKNOWN, entries.VIDEO_LOST),
        (entries.LEFT, None), (entries.PRESENT, None)]
    # what the overview says: presences and a range of visits, never a count of entries or visits it cannot know
    assert "4 presences" in run.overview
    assert "at least 2 separate visits; 2 more presences may be further visits or continuations (the record cannot tell)" in run.overview
    assert "qualifying entr" not in run.overview and "4 visits" not in run.overview and "4 entries" not in run.overview
    # the drill-down: the case's page lists every presence with how it began and how it ended
    [page] = run.pages.values()
    for said in ("first seen in the zone", "after video started", "after video resumed", "then left",
                 "the track was lost", "video was lost"):
        assert said in page, said


def test_a_finished_record_says_the_last_presence_has_no_closing_observation(tmp_path: Path) -> None:
    run = run_scene(four_episodes(), tmp_path, end_ms=23000, finished=True)
    case = run.entries()
    assert case["presences"] == 4 and case["visits"] == {"at_least": 2, "undecided": 2}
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
    assert case["visits"] == {"at_least": 2, "undecided": 0}  # both tracks were measured in the zone at the same time
    assert case["seen_leaving"] == 0  # and neither was seen leaving


def test_a_reused_track_number_is_a_new_presence_and_is_not_joined_by_its_number(tmp_path: Path) -> None:
    scene = (Scene("id-reuse").see(1, INSIDE, 0, 3000)   # track 1, lost at 3.0 s (expired at about 4.0 s)
             # the tracker gives the number 1 again, 2 s later, and this one walks out in view
             .path(*walk(1, [(6000, 0.75), (8400, 0.75), (10400, 0.25), (11500, 0.25)]), **PERSON))
    run = run_scene(scene, tmp_path, end_ms=12000)
    case = run.entries()
    assert case["presences"] == 2
    assert len({o.episode_id for _, o in run.observations}) == 2
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.FIRST_SEEN_INSIDE] * 2
    assert case["visits"] == {"at_least": 1, "undecided": 1}  # the same number proves nothing either way
    assert "at least 1 separate visit; 1 more presence may be further visits or continuations (the record cannot tell)" in run.overview


def test_a_real_second_visit_is_counted_as_one(tmp_path: Path) -> None:
    """Seen walking in, seen walking out, and seen walking in again: two visits, stated exactly."""
    scene = Scene("second-visit").path(*walk(1, [(0, 0.25), (1400, 0.25), (3400, 0.75), (4400, 0.75), (6400, 0.25),
                                                 (7400, 0.25), (9400, 0.75), (10400, 0.75), (12400, 0.25),
                                                 (13500, 0.25)]), **PERSON)
    run = run_scene(scene, tmp_path, end_ms=14000)
    case = run.entries()
    assert case["presences"] == 2 and case["visits"] == {"at_least": 2, "undecided": 0}
    assert case["seen_entering"] == 2 and case["seen_leaving"] == 2
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.SEEN_ENTERING] * 2
    # each presence is a visit of its own, and the page says so as a minimum with nothing left undecided: never as
    # an exact count (until the review of 17 December 2026 this pinned "2 separate visits" without "at least")
    assert "2 presences" in run.overview and "at least 2 separate visits seen entering: 2" in run.overview
    assert "more presence" not in run.overview


def test_one_detection_outside_the_zone_before_a_lost_track_is_not_an_observed_exit(tmp_path: Path) -> None:
    """A box that flickers out of the zone on its last detection and is then lost was not seen leaving: the next
    track in the zone may be the same person, and the record must not say two visits."""
    scene = (Scene("flicker-out").stand(1, 0.63, 0.9, 0, 3000, **PERSON)  # at the zone's edge (x = 0.6)
             .stand(1, 0.57, 0.9, 3000, 3100, **PERSON)  # one frame clear of the zone, the box a step to the left
             .stand(2, 0.63, 0.9, 4300, 8000, **PERSON))
    run = run_scene(scene, tmp_path, end_ms=8000)
    case = run.entries()
    first = case["shown_all"][0]
    assert first["state"] == entries.DEPARTURE_UNKNOWN and first["cause"] == entries.LEFT_UNCONFIRMED
    assert case["seen_leaving"] == 0
    assert case["visits"] == {"at_least": 1, "undecided": 1}
    ended = [o for _, o in run.observations if o.phase is ZonePhase.ENDED]
    assert zone_rules.end_cause(ended[0].reason) == zone_rules.OUT_UNSEEN


def test_a_track_measured_outside_for_the_tolerance_is_seen_leaving_as_before(tmp_path: Path) -> None:
    """The control: an exit that was measured stays an observed exit, at the same moment and with the same text."""
    scene = Scene("leaves").path(*walk(1, [(0, 0.75), (2400, 0.75), (4400, 0.25), (6000, 0.25)]), **PERSON)  # over the edge at 3.0 s
    run = run_scene(scene, tmp_path, end_ms=6000)
    [(ended_ms, ended)] = [(ms, o) for ms, o in run.observations if o.phase is ZonePhase.ENDED]
    assert ended.reason == "presence in zone 'door' ended: left the zone"
    assert 3900 < ended_ms < 4200  # one gap tolerance after its last detection in the zone
    assert run.entries()["shown_all"][0]["state"] == entries.LEFT


def test_a_track_seen_outside_only_briefly_is_not_a_confirmed_entry(tmp_path: Path) -> None:
    """Measured outside the zone for less than the gap tolerance before its first detection in it: the entry is
    stated as it was measured, and it does not separate this presence from an earlier one."""
    scene = (Scene("brief").see(1, INSIDE, 0, 3000)                # an earlier presence, its track lost
             # first seen 0.07 of the picture outside the zone, walking in: clear of it for 0.2 s, then in
             .path(*walk(2, [(4488, 0.53), (5368, 0.75), (8000, 0.75)]), **PERSON))
    case = run_scene(scene, tmp_path, end_ms=8000).entries()
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.FIRST_SEEN_INSIDE,
                                                              zone_rules.BRIEFLY_OUTSIDE]
    assert case["seen_entering"] == 0 and case["visits"] == {"at_least": 1, "undecided": 1}


def test_a_reconnect_with_a_person_in_the_zone_invents_no_entry_and_no_exit(tmp_path: Path) -> None:
    scene = Scene("reconnect").see(1, INSIDE, 0, 4000).reconnect(4000, 5000).see(1, INSIDE, 5000, 9000)
    run = run_scene(scene, tmp_path, end_ms=9000)
    case = run.entries()
    assert case["presences"] == 2 and case["seen_entering"] == 0 and case["seen_leaving"] == 0
    first, second = case["shown_all"]
    assert (first["state"], first["cause"]) in ((entries.DEPARTURE_UNKNOWN, entries.RECONNECTED),
                                                (entries.DEPARTURE_UNKNOWN, entries.VIDEO_LOST))
    assert second["began"] == zone_rules.FIRST_SEEN_INSIDE and second["coverage"] == "reconnect"
    assert case["visits"] == {"at_least": 1, "undecided": 1}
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
    # from the last frame before the stall (2.970 s) to the first after it (9.042 s). (Until the review of 17 December
    # 2026 this pinned 3.5 to 4.5 s: the log began to count when the state turned stale, 2 s after the last frame.)
    assert coverage["gaps_total"] == 1 and coverage["gap_ms_total"] == 6072 and coverage["gaps"][0]["worst"] == "stale"


def test_a_freeze_of_under_two_seconds_is_an_interruption_on_the_empty_page_and_in_a_case(tmp_path: Path) -> None:
    """The independent review of 17 December 2026, finding 4. Frames stop from 3.0 to 4.9 s: the published state
    never turns stale (that takes two seconds), and the page said "fresh since ..., with no interruption". The zone
    rule ends a presence as "video stalled" one second into the same freeze. The coverage line now agrees with it:
    one interruption of about 1.9 s, with nobody in view (the empty page) and with a person in the zone."""
    empty = run_scene(Scene("short-freeze").stall(3000, 4900), tmp_path / "empty", end_ms=8000)
    assert not empty.cases and "No incidents recorded" in empty.overview
    coverage = empty.snapshot["coverage"]
    assert coverage["gaps_total"] == 1 and coverage["lasting"] is None
    [gap] = coverage["gaps"]
    assert (gap["ms"], gap["worst"]) == (1980, "stalled")  # from the frame at 2.970 s to the one at 4.950 s
    assert "1 interruption" in empty.overview and "no interruption" not in empty.overview
    assert "2.0 s in all" in empty.overview and "no frame was processed" in empty.overview
    occupied = run_scene(Scene("freeze-inside").see(1, INSIDE, 0, 8000).stall(3000, 4900), tmp_path / "in", end_ms=8000)
    first, second = occupied.entries()["shown_all"]
    assert (first["state"], first["cause"]) == (entries.DEPARTURE_UNKNOWN, entries.VIDEO_LOST)  # the rule: a stall
    assert second["coverage"] == "resumed"
    assert [(gap["ms"], gap["worst"]) for gap in occupied.snapshot["coverage"]["gaps"]] == [(1980, "stalled")]
    assert "1 interruption" in occupied.overview and "no interruption" not in occupied.overview


def test_no_case_with_unbroken_coverage_still_names_the_blind_spots(tmp_path: Path) -> None:
    run = run_scene(Scene("quiet"), tmp_path, end_ms=8000)
    assert not run.cases
    assert "no interruption" in run.overview
    assert "does not show that nobody was there" in run.overview


def test_the_zone_under_test_is_the_harness_zone() -> None:
    assert door()["polygon"] == DOOR


# ------------------------------------------------- findings 1 and 2 of the independent review of 17 December 2026
#
# The lower bound of a case's visits must never exceed the truth. "Outside" by any distance, on any detection, was
# taken for a departure and an entry: a foot point that sits a pixel over the zone's edge, two tracks that exchange
# their boxes, and one detection outside after a gap each made "at least 2 separate visits" of one person's stay. And a
# departure measured through the whole tolerance was dropped when the one frame that ends the presence had no
# detection. Scenes are scripted walks and stands (boxes that overlap from frame to frame, as a person's do).

EDGE_ZONE = [[0.6, 0.6], [1.0, 0.6], [1.0, 0.9], [0.6, 0.9]]  # the doorway with its lower edge at y = 0.9 (432 of 480 px)
A_PIXEL_INSIDE, A_PIXEL_OUTSIDE = 431 / 480, 433 / 480  # a foot point one pixel above and one below that edge


def causes(run) -> list[str | None]:
    return [zone_rules.end_cause(o.reason) for _, o in run.observations if o.phase is ZonePhase.ENDED]


def test_a_foot_point_a_pixel_over_the_zones_edge_and_back_is_two_presences_and_one_visit_at_least(tmp_path: Path) -> None:
    """One person stands on the zone's lower edge: a pixel inside it for 1.2 s, a pixel outside for 1.2 s, a pixel
    inside again for 1.2 s, then a pixel outside for 2.5 s. Nobody left and nobody entered: two presences are
    recorded, as before, and the record must not say that they are two visits."""
    scene = (Scene("on-the-edge").stand(1, 0.8, A_PIXEL_INSIDE, 0, 1200).stand(1, 0.8, A_PIXEL_OUTSIDE, 1200, 2400)
             .stand(1, 0.8, A_PIXEL_INSIDE, 2400, 3600).stand(1, 0.8, A_PIXEL_OUTSIDE, 3600, 6100))
    run = run_scene(scene, tmp_path, end_ms=6100, zones=[door(polygon=EDGE_ZONE)])
    # the raw record is what it was: two presences, each entered after the zone's second and ended, one case, one alert
    assert [o.phase for _, o in run.observations] == [ZonePhase.ENTERED, ZonePhase.ENDED] * 2
    assert len({o.episode_id for _, o in run.observations}) == 2 and run.alerts == 1 and len(run.cases) == 1
    assert [o.duration_ms for _, o in run.observations] == [1056, 1122, 1056, 1122]  # frames at 66 ms; the dwell as before
    case = run.entries()
    assert case["presences"] == 2
    assert case["visits"]["at_least"] == 1, case["visits"]  # never 2: nothing was measured clear of the zone's edge
    assert case["seen_entering"] == 0 and case["seen_leaving"] == 0
    assert zone_rules.OUTSIDE not in causes(run)  # neither end is "left the zone"


def test_two_tracks_that_exchange_their_boxes_are_two_presences_and_one_visit_at_least(tmp_path: Path) -> None:
    """One person stands in the zone, another has stood across the room for three seconds. On one frame the tracker's
    two numbers change hands. Nobody moved: the number that is now in the zone did not enter it, and the number that
    is now across the room did not leave it."""
    scene = (Scene("exchange").stand(1, 0.8, 0.8, 0, 3036).stand(2, 0.3, 0.8, 0, 3036)
             .stand(1, 0.3, 0.8, 3036, 8000).stand(2, 0.8, 0.8, 3036, 8000))
    run = run_scene(scene, tmp_path, end_ms=8000)
    case = run.entries()
    assert case["presences"] == 2 and len({o.episode_id for _, o in run.observations}) == 2  # both kept, as recorded
    assert case["visits"]["at_least"] == 1, case["visits"]
    assert case["seen_entering"] == 0 and case["seen_leaving"] == 0
    assert zone_rules.OUTSIDE not in causes(run)
    assert run.alerts == 1


def test_numbers_that_change_hands_for_one_frame_leave_one_presence_and_a_later_walk_out_is_still_an_exit(tmp_path: Path) -> None:
    """The control: the exchange lasts one frame. The presence goes on as before (a detection outside the zone for
    less than the tolerance never ended one), and when the person then walks out in view, that is a departure."""
    scene = (Scene("one-frame").stand(1, 0.8, 0.8, 0, 3036).stand(2, 0.3, 0.6, 0, 3036)
             .stand(1, 0.3, 0.6, 3036, 3102).stand(2, 0.8, 0.8, 3036, 3102)
             .path(1, [(3102, 0.8, 0.8), (5000, 0.8, 0.8), (7000, 0.3, 0.8), (9500, 0.3, 0.8)])
             .stand(2, 0.3, 0.6, 3102, 9500))
    run = run_scene(scene, tmp_path, end_ms=9500)
    case = run.entries()
    assert case["presences"] == 1 and case["visits"]["at_least"] == 1
    assert causes(run) == [zone_rules.OUTSIDE] and case["seen_leaving"] == 1


HALF_SECOND = {"gap_tolerance_s": 0.5}  # shorter than the track expiry (1 s), as the zone tests use it


def test_one_detection_outside_the_zone_after_a_gap_longer_than_the_tolerance_proves_no_departure(tmp_path: Path) -> None:
    """Two seconds in the zone; no frame for 0.7 s; the first frame after it has the track outside the zone, once;
    then it is in the zone again for two seconds. One detection after a gap longer than the tolerance measured no
    departure: the two presences may be one visit."""
    scene = (Scene("gap-then-out").stand(1, 0.63, 0.8, 0, 2000, width=0.2).stall(2000, 2700)
             .stand(1, 0.57, 0.8, 2700, 2772, width=0.2).stand(1, 0.63, 0.8, 2772, 4800, width=0.2))
    run = run_scene(scene, tmp_path, end_ms=4800, zones=[door(**HALF_SECOND)])
    case = run.entries()
    assert case["presences"] == 2
    assert causes(run)[0] != zone_rules.OUTSIDE, run.observations[1][1].reason
    assert case["shown_all"][0]["state"] == entries.DEPARTURE_UNKNOWN
    assert case["visits"]["at_least"] == 1, case["visits"]


def test_a_departure_measured_through_the_tolerance_is_kept_when_the_frame_that_ends_it_has_no_detection(tmp_path: Path) -> None:
    """Two seconds in the zone; then the track is detected outside it, clear of its edge, on seven frames in a row;
    the eighth frame, on which the tolerance runs out, has no detection of it (the tracker predicts); then it is
    detected outside again. The departure was measured, and one missing detection does not undo it."""
    scene = (Scene("measured-out").stand(1, 0.63, 0.8, 0, 2000, width=0.2).stand(1, 0.57, 0.8, 2000, 2500, width=0.2)
             .stand(1, 0.57, 0.8, 2560, 5000, width=0.2))
    run = run_scene(scene, tmp_path, end_ms=5000, zones=[door(**HALF_SECOND)])
    [(ended_ms, ended)] = [(ms, o) for ms, o in run.observations if o.phase is ZonePhase.ENDED]
    assert ended_ms == 2508  # on the frame without a detection, as before
    assert ended.reason == "presence in zone 'door' ended: left the zone", ended.reason
    case = run.entries()
    assert case["shown_all"][0]["state"] == entries.LEFT and case["seen_leaving"] == 1 and case["review"] is None


def test_predictions_alone_never_make_an_exit(tmp_path: Path) -> None:
    """The controls: a track that is in the zone and then only predicted was not measured anywhere, and one detection
    clear of the zone followed by predictions measured no departure."""
    only_predicted = Scene("predicted").stand(1, 0.63, 0.8, 0, 2000, width=0.2).stand(2, 0.2, 0.5, 0, 5000)
    run = run_scene(only_predicted, tmp_path / "a", end_ms=5000, zones=[door(**HALF_SECOND)])
    assert causes(run) == [zone_rules.UNDETECTED]
    once = (Scene("once").stand(1, 0.63, 0.8, 0, 2000, width=0.2).stand(1, 0.57, 0.8, 2000, 2060, width=0.2)
            .stand(2, 0.2, 0.5, 0, 5000))
    run = run_scene(once, tmp_path / "b", end_ms=5000, zones=[door(**HALF_SECOND)])
    assert causes(run) == [zone_rules.OUT_UNSEEN]
    assert run.entries()["seen_leaving"] == 0


def test_a_walk_in_a_walk_out_and_a_walk_in_again_are_two_visits(tmp_path: Path) -> None:
    """The control for genuine movement: a person walks in, walks out in view and stays in view, and walks in again.
    Two presences, each seen entering, the first seen leaving: two visits at least."""
    scene = Scene("walks").path(1, [(0, 0.3, 0.8), (2000, 0.8, 0.8), (5000, 0.8, 0.8), (7000, 0.3, 0.8),
                                    (10000, 0.3, 0.8), (12000, 0.8, 0.8), (15000, 0.8, 0.8)])
    run = run_scene(scene, tmp_path, end_ms=15000)
    case = run.entries()
    assert case["presences"] == 2 and case["visits"]["at_least"] == 2
    assert case["seen_entering"] == 2 and case["seen_leaving"] == 1
    assert [entry["began"] for entry in case["shown_all"]] == [zone_rules.SEEN_ENTERING] * 2
