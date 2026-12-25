"""Beta.2 fix14: the independent review of 19 December 2026 on what a case says of visits (its findings 1, 6, 7 and 8).

One stay could read "at least 2 visits" on three paths: the lower body hidden for longer than the gap tolerance, a box
that shifted with nobody detected beside it and a new number at the old place, and two tracks on one person measured
in the zone at once. The record did not state the step multiple it was decided under; at exactly twice the edge margin
the last bit of a subtraction decided; and the jump bound depended on the frame rate. Every scene here is scripted
(``tests/support/doorway_runs.py``): no camera, no model, no picture. Each says what is TRUE of it, and a case's
minimum must never exceed that; the controls (a true walk out, a genuine return, two people) must keep their counts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from doorway_runs import INSIDE, INSIDE_2, OUTSIDE, Scene, door, run_scene, text_of

from sentinel.incidents import entries as zone_entries
from sentinel.rules import zones
from sentinel.rules.zones import begin_facts
from sentinel.status_page import incident_regions

LINE_ON_THE_TOP_EDGE = {"a": [0.6, 0.6], "b": [1.0, 0.6], "inside": "right"}
HIDDEN = [0.65, 0.2, 0.85, 0.55]  # INSIDE with its lower half missing: its foot point is 0.05 above the zone's top edge
CADENCES = (33, 66, 100, 200)  # ms between frames
# beta.2 fix15: rule 5's words (rule 4 wrote "only while its box was shorter, as with the legs hidden": the same
# label for a record of that rule, see test_visit_shape.py)
SHORT_END = ("presence in zone 'door' ended: measured outside the zone only while its box showed less of the person, "
             "as with a part hidden")
SHORT_BEGIN = ("began: measured outside the zone before only while its box showed less of the person, as with a part "
               "hidden (entry not confirmed)")
RULE = "; edge margin 0.01; step 2; rule 5"


def play(scene: Scene, tmp_path: Path, end_ms: int, *, zone: dict[str, Any] | None = None, frame_ms: int = 66,
         **more: Any):
    import doorway_runs as sim

    old = sim.FRAME_MS
    sim.FRAME_MS = frame_ms
    try:
        return run_scene(scene, tmp_path / f"{scene.name}-{frame_ms}", end_ms=end_ms, zones=[zone or door()], **more)
    finally:
        sim.FRAME_MS = old


def reasons(run) -> list[str]:
    return [observation.reason for _, observation in run.observations]


def stated(run) -> tuple[int, int, int | None, int, int]:
    """(presences, at least, undecided, seen entering, seen leaving) of a run's one case."""
    case = run.entries()
    return (case["presences"], case["visits"]["at_least"], case["visits"]["undecided"], case["seen_entering"],
            case["seen_leaving"])


# ---------------------------------------------------------------- 1a: a shorter box proves no exit and no entry


def hidden(seconds: float, name: str = "legs-hidden") -> tuple[Scene, int]:
    until = 3000 + round(seconds * 1000)
    return Scene(name).see(1, INSIDE, 0, 3000).see(1, HIDDEN, 3000, until).see(1, INSIDE, until, until + 3000), until + 3000


@pytest.mark.parametrize("lined", [False, True])
@pytest.mark.parametrize("frame_ms", CADENCES)
def test_the_lower_body_hidden_for_longer_than_the_tolerance_is_one_visit_at_least(tmp_path: Path, lined: bool,
                                                                                  frame_ms: int) -> None:
    """The review's finding 1a: in the zone 3 s, the same box with its lower half missing on every frame for 1.5 s, the
    first box again. One person who never moved. Before: "left the zone", "seen entering (... 1.5 s before)", at
    least 2, and with a line one crossing each way."""
    scene, end = hidden(1.5)
    run = play(scene, tmp_path, end, zone=door(line=LINE_ON_THE_TOP_EDGE) if lined else door(), frame_ms=frame_ms)
    assert len(run.cases) == 1 and run.alerts == 1  # the case and its alert as before
    assert stated(run) == (2, 1, 1, 0, 0), reasons(run)
    assert reasons(run)[1] == SHORT_END and SHORT_BEGIN in reasons(run)[2]
    assert run.entries()["line_in"] == run.entries()["line_out"] == 0
    if lined:  # nothing crossed the line either: where the person stood on those detections was not measured
        assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0}}
    page = run.pages[run.cases[0]["incident_id"]]
    assert ("departure not observed: measured outside the zone only while its box showed less of the person, as with "
            "a part of the body hidden") in page
    assert "entry not confirmed: measured outside the zone before only while its box showed less of the person" in page


@pytest.mark.parametrize("seconds, presences", [(0.3, 1), (2.0, 2)])
@pytest.mark.parametrize("lined", [False, True])
def test_a_brief_and_a_two_second_occlusion_are_both_one_visit_at_least(tmp_path: Path, seconds: float,
                                                                        presences: int, lined: bool) -> None:
    """Hidden for less than the gap tolerance the presence goes on (one presence, as before); for 2 s it ends and
    another begins, neither seen leaving nor entering. With a line, no crossing in either."""
    scene, end = hidden(seconds, f"legs-hidden-{seconds}")
    run = play(scene, tmp_path, end, zone=door(line=LINE_ON_THE_TOP_EDGE) if lined else door())
    assert stated(run) == (presences, 1, presences - 1, 0, 0), reasons(run)
    assert len(run.cases) == 1 and run.alerts == 1
    if lined:
        assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0}}


def test_hidden_legs_with_a_swaying_box_and_legs_hidden_little_by_little_read_the_same(tmp_path: Path) -> None:
    """The top and the sides of a real box move by a few pixels, and a lower body is seldom hidden from one frame to
    the next: neither makes the shorter box evidence of a departure."""
    swaying = Scene("swaying").see(1, INSIDE, 0, 3000)
    for index, at in enumerate(range(3000, 5000, 66)):
        d = (0.008, -0.008, 0.004, 0.0)[index % 4]
        swaying.see(1, [0.65 + d, 0.2 + d / 2, 0.85 + d, 0.55 + d / 2], at, at + 66)
    swaying.see(1, INSIDE, 5014, 8000)
    assert stated(play(swaying, tmp_path, 8000)) == (2, 1, 1, 0, 0)
    gradual = Scene("gradual").see(1, INSIDE, 0, 3000)
    bottom, at = 0.9, 3000
    while bottom > 0.56:  # the box's bottom rises 0.035 a frame: partly hidden while its foot point is still in the zone
        bottom = round(bottom - 0.035, 4)
        gradual.see(1, [0.65, 0.2, 0.85, max(bottom, 0.55)], at, at + 66)
        at += 66
    gradual.see(1, HIDDEN, at, at + 1500).see(1, INSIDE, at + 1500, at + 4500)
    run = play(gradual, tmp_path, at + 4500)
    assert stated(run) == (2, 1, 1, 0, 0), reasons(run)
    assert reasons(run)[1] == SHORT_END


def test_a_crouch_moves_no_foot_point_and_in_a_centre_anchored_zone_proves_no_exit(tmp_path: Path) -> None:
    """A crouch brings the box's top down and leaves its bottom: the foot point stays (one presence, as before). In a
    zone that tests the box's centre the centre drops out of the zone without the person moving: before, "left the
    zone" and "seen entering", at least 2."""
    crouch = [0.65, 0.55, 0.85, 0.9]
    scene = Scene("crouch").see(1, INSIDE, 0, 3000).see(1, crouch, 3000, 5000).see(1, INSIDE, 5000, 8000)
    assert stated(play(scene, tmp_path, 8000)) == (1, 1, 0, 0, 0)
    centre_zone = door(polygon=[[0.6, 0.3], [1.0, 0.3], [1.0, 0.65], [0.6, 0.65]], anchor="center")
    scene = Scene("crouch-centre").see(1, INSIDE, 0, 3000).see(1, crouch, 3000, 5000).see(1, INSIDE, 5000, 8000)
    run = play(scene, tmp_path, 8000, zone=centre_zone)
    assert stated(run) == (2, 1, 1, 0, 0), reasons(run)


def test_a_new_track_that_begins_with_the_lower_body_hidden_is_not_seen_entering(tmp_path: Path) -> None:
    """No box of this track was ever in the zone, so nothing says its first boxes are short; the entering box does:
    its latest detection clear of the zone is that box with its lower part missing. A box that grew proves no entry
    (here the bound was already 1; the record said "seen entering")."""
    scene = Scene("new-track").see(1, HIDDEN, 0, 2000).see(1, INSIDE, 2000, 5000)
    run = play(scene, tmp_path, 5000)
    assert stated(run) == (1, 1, 0, 0, 0) and SHORT_BEGIN in reasons(run)[0], reasons(run)


@pytest.mark.parametrize("frame_ms", CADENCES)
def test_true_exits_and_a_genuine_return_keep_their_statements(tmp_path: Path, frame_ms: int) -> None:
    """The controls. A walk out in view is seen leaving; out, 2.5 s outside and back is two visits, the second seen
    entering; a person who walks away from the camera, the whole box getting smaller, is seen leaving: a box that
    keeps its proportions is trusted as before."""
    walk = dict(width=0.2, height=0.7)
    out = Scene("out").path(1, [(0, 0.75, 0.9), (3000, 0.75, 0.9), (5000, 0.3, 0.9), (8000, 0.3, 0.9)], **walk)
    assert stated(play(out, tmp_path, 8000, frame_ms=frame_ms)) == (1, 1, 0, 0, 1)
    back = Scene("back").path(1, [(0, 0.75, 0.9), (3000, 0.75, 0.9), (5000, 0.3, 0.9), (7500, 0.3, 0.9),
                                  (9500, 0.75, 0.9), (12500, 0.75, 0.9)], **walk)
    assert stated(play(back, tmp_path, 12500, frame_ms=frame_ms)) == (2, 2, 0, 1, 1)
    away = Scene("away").see(1, INSIDE, 0, 3000)
    steps = 2000 // frame_ms
    for index in range(1, steps + 1):  # 2 s: the foot from 0.9 to 0.45, the box from 0.2 x 0.7 to 0.1 x 0.35
        share = index / steps
        foot, height, width = 0.9 - 0.45 * share, 0.7 - 0.35 * share, 0.2 - 0.1 * share
        away.see(1, [round(0.75 - width / 2, 4), round(foot - height, 4), round(0.75 + width / 2, 4), round(foot, 4)],
                 3000 + (index - 1) * frame_ms, 3000 + index * frame_ms)
    away.see(1, [0.7, 0.1, 0.8, 0.45], 3000 + steps * frame_ms, 8000)
    assert stated(play(away, tmp_path, 8000, frame_ms=frame_ms)) == (1, 1, 0, 0, 1)


def test_a_box_cut_by_the_pictures_top_edge_whose_bottom_alone_moves_proves_no_exit(tmp_path: Path) -> None:
    """Fix14 pinned a limit here: a box that reaches the picture's top was not judged, so a person standing with the
    lower body hidden, whose box the frame cuts at the top, read "left", "seen entering", at least 2 for one stay
    (the review of 20 December 2026, finding 2: "pinned"). CORRECTED in beta.2 fix15 (rule 5): that box lies within
    the place the person's box had, and proves no exit: one visit at least, one undecided.

    The other half of the original example changes with it, and is kept with its corrected expectation: a "walk up
    and out of view" scripted with a box 0.7 tall, which the frame cuts at the top from the moment its foot passes
    0.7: from there only its bottom moves, exactly as the bottom of a standing person's box moves whose legs are
    hidden little by little. The same detections fit both, so no exit is stated (before: seen leaving). The same
    walk with a box that the picture does not cut is seen leaving, as before."""
    walk = Scene("up").path(1, [(0, 0.8, 0.9), (2000, 0.8, 0.9), (3000, 0.8, 0.45), (6000, 0.8, 0.45)], width=0.2,
                           height=0.7)
    run = play(walk, tmp_path, 6000)
    assert stated(run) == (1, 1, 0, 0, 0), reasons(run)  # was (1, 1, 0, 0, 1): the frame cuts this box
    assert reasons(run)[1] == SHORT_END
    whole = Scene("up-whole").path(1, [(0, 0.8, 0.9), (2000, 0.8, 0.9), (3000, 0.8, 0.45), (6000, 0.8, 0.45)],
                                  width=0.2, height=0.4)  # its top stays in the picture: the whole box moves
    assert stated(play(whole, tmp_path, 6000)) == (1, 1, 0, 0, 1)
    tall = [0.65, 0.0, 0.85, 0.9]
    cut = Scene("cut").see(1, tall, 0, 3000).see(1, [0.65, 0.0, 0.85, 0.55], 3000, 4500).see(1, tall, 4500, 7000)
    run = play(cut, tmp_path, 7000)
    assert stated(run) == (2, 1, 1, 0, 0), reasons(run)  # was (2, 2, 0, 1, 1): at least 2 for one stay
    assert reasons(run)[1] == SHORT_END and SHORT_BEGIN in reasons(run)[2]


# ---------------------------------------------------------------- 1b: a new number where a presence stood

FIXED, NEARBY = [0.55, 0.2, 0.75, 0.9], [0.47, 0.2, 0.67, 0.9]  # the second review's boxes: 0.08 apart, overlap 0.43


@pytest.mark.parametrize("stays", [False, True])
def test_a_box_shift_and_a_new_number_at_the_old_place_is_one_visit_at_least(tmp_path: Path, stays: bool) -> None:
    """The review's finding 1b (neighbour-hidden-0): the box shifts 0.08 with nobody detected beside it and is clear
    of the zone for 1.5 s; a new number is then first detected at the old place. A departure and a second arrival,
    or one person whose box was displaced and who was given a new number: the detections are the same. The first
    presence's record is as it was ("left the zone", by the rule's own measure); the new one says where it began,
    and the case states one visit at least with one undecided. Before: at least 2."""
    scene = (Scene("shift").see(1, FIXED, 0, 3036).see(1, NEARBY, 3036, 7300 if stays else 4554)
             .see(3, FIXED, 4752, 7300))
    run = play(scene, tmp_path, 7300)
    assert len(run.cases) == 1 and run.alerts == 1
    assert stated(run) == (2, 1, 1, 0, 1), reasons(run)
    assert reasons(run)[1] == "presence in zone 'door' ended: left the zone"  # that record is not changed
    assert ("began: first seen where a track measured leaving had stood, "
            f"{'0.0' if stays else '0.3'} s after its last detection (no entry observed; may be the same person)"
            ) in reasons(run)[2]
    assert run.entries()["shown_all"][1]["began"] == "at_left_place"
    assert "entry not observed: first seen where a track measured leaving had stood" in run.pages[
        run.cases[0]["incident_id"]]


def test_a_person_who_leaves_and_another_who_arrives_are_two_visits(tmp_path: Path) -> None:
    """The control: one walks out and away in view, and 1.5 s later another person is first detected where the first
    had stood. The first's track is far from the place: two visits, as before."""
    scene = (Scene("two").path(1, [(0, 0.65, 0.9), (3000, 0.65, 0.9), (4000, 0.2, 0.9), (9000, 0.2, 0.9)], width=0.2,
                               height=0.7).see(3, FIXED, 5500, 9000))
    run = play(scene, tmp_path, 9000)
    assert stated(run) == (2, 2, 0, 0, 1), reasons(run)
    assert "first seen in the zone (no entry observed)" in reasons(run)[2]


def test_an_id_switch_in_place_crossing_tracks_and_a_recently_hidden_neighbour(tmp_path: Path) -> None:
    """Three neighbours of the finding, each as it should be. A number that changes from one frame to the next under
    the same box is one visit at least (the two presences may be one person: never apart). Two people, one standing
    in the zone and one walking through it past them, are two. A box over a neighbour who has just gone undetected
    (fix13) is still "not followed without a break"."""
    switch = Scene("switch").see(1, INSIDE, 0, 3000).see(2, INSIDE, 3000, 7000)
    run = play(switch, tmp_path, 7000)
    assert stated(run) == (2, 1, 1, 0, 0)
    crossing = (Scene("crossing").see(1, INSIDE, 0, 9000)
                .path(2, [(1000, 0.2, 0.95), (3000, 0.2, 0.95), (4500, 0.95, 0.95), (6000, 0.95, 0.95),
                          (7500, 0.2, 0.95), (9000, 0.2, 0.95)], width=0.2, height=0.7))
    assert stated(play(crossing, tmp_path, 9000))[:2] == (2, 2)
    neighbour = (Scene("neighbour").see(1, FIXED, 0, 3036).see(2, NEARBY, 3036 - 66, 3036).see(1, NEARBY, 3036, 4554)
                 .see(3, FIXED, 4752, 7300))
    run = play(neighbour, tmp_path, 7300)
    assert stated(run)[:3] == (2, 1, 1)
    assert "not followed without a break (another person's box overlapped it)" in reasons(run)[1]


# ---------------------------------------------------------------- 1c: two boxes on one place

INNER = [0.66, 0.2, 0.84, 0.6]  # the upper body's box, inside INSIDE
SHIFTED = [0.66, 0.22, 0.86, 0.92]  # almost INSIDE: overlap 0.82
LOW_DOOR = door(polygon=[[0.6, 0.5], [1.0, 0.5], [1.0, 1.0], [0.6, 1.0]])  # INNER's foot point (0.75, 0.6) is in it


@pytest.mark.parametrize("second, zone", [(INNER, LOW_DOOR), (SHIFTED, door())])
def test_two_tracks_on_one_person_measured_in_the_zone_at_once_are_one_visit_at_least(
        tmp_path: Path, second: list[float], zone: dict[str, Any]) -> None:
    """The review's finding 1c: a second box on the same person (one inside the other, or almost the same box) is a
    second presence at the same time. Never measured apart, the two may be one person: one visit at least, one
    undecided, and the records and the page say why. Before: at least 2."""
    scene = Scene("two-boxes").see(1, INSIDE, 0, 7000).see(2, second, 1000, 7000)
    run = play(scene, tmp_path, 7000, zone=zone)
    assert len(run.cases) == 1 and run.alerts == 1
    assert stated(run) == (2, 1, 1, 0, 0), reasons(run)
    first, other = run.evidence[0]["episode_id"], reasons(run)[1]
    assert other.endswith(f"{RULE}; beside {first[:17]}")
    case = run.entries()
    assert case["beside"] == 1 and case["shown_all"][1]["beside"] is True and "beside" not in case["shown_all"][0]
    assert "its box was never measured apart from another presence's (may be the same person)" in run.pages[
        run.cases[0]["incident_id"]]
    # the finished run's record, read without the running rule: the ENTERED observation still says it
    assert stated(play(scene, tmp_path / "finished", 7000, zone=zone, finished=True))[:3] == (2, 1, 1)


def test_two_boxes_on_one_person_that_end_say_so_at_their_end(tmp_path: Path) -> None:
    scene = Scene("ended").see(1, INSIDE, 0, 5000).see(2, SHIFTED, 1000, 5000)
    run = play(scene, tmp_path, 8000)
    assert stated(run)[:3] == (2, 1, 1), reasons(run)
    ends = [reason for reason in reasons(run) if " ended: " in reason]
    assert len(ends) == 2 and sum(" (never apart from zone-" in reason for reason in ends) == 1
    assert zones.never_apart(next(reason for reason in ends if "never apart" in reason)) == run.evidence[0]["episode_id"][:17]


def test_two_visitors_stay_two(tmp_path: Path) -> None:
    """The controls: two people side by side (the suite's own two boxes, overlap 0.31); a second who arrives over the
    first's box and then stands apart; a second who walks in from outside (seen entering) and stops behind the
    first, their boxes one over the other from then on."""
    side = Scene("side").see(1, INSIDE, 0, 7000).see(2, INSIDE_2, 1000, 7000)
    assert stated(play(side, tmp_path, 7000))[:3] == (2, 2, 0)
    apart = (Scene("apart").see(1, INSIDE, 0, 8000).see(2, SHIFTED, 1000, 3000)
             .path(2, [(3000, 0.76, 0.92), (4000, 0.9, 0.95), (8000, 0.9, 0.95)], width=0.2, height=0.7))
    run = play(apart, tmp_path, 8000)
    assert stated(run)[:3] == (2, 2, 0), reasons(run)
    assert reasons(run)[1].endswith(f"{RULE}; beside {run.evidence[0]['episode_id'][:17]}")  # as it began; apart since
    assert run.snapshot["zone_presence"]["beside"] == {}  # the running rule: measured apart
    behind = (Scene("behind").see(1, INSIDE, 0, 9000)
              .path(2, [(500, 0.2, 0.92), (2500, 0.2, 0.92), (4000, 0.76, 0.92), (9000, 0.76, 0.92)], width=0.2,
                    height=0.7))
    assert stated(play(behind, tmp_path, 9000)) == (2, 2, 0, 1, 0)


AT_THE_EDGE = [0.52, 0.2, 0.72, 0.9]  # a person standing in the doorway itself: the foot point is 0.02 inside the zone's left edge


def test_two_tracks_measured_apart_before_the_second_stood_over_the_first_are_two_visits(tmp_path: Path) -> None:
    """Found by fix14's own comparison on fix13's random runs (all 83 lowered minimums came from "never measured
    apart"): that reading asked only whether the two boxes were apart since the second presence BEGAN. One person
    stands in the doorway; a second is detected for two seconds a third of the picture away, walks up and stops
    over the first. Their boxes overlap from before the zone's edge, so the entry is not followed without a break
    (fix13) and the presence begins over the other's box: "may be the same person", one visit at least. But the
    two numbers were detected in one frame, apart, and each was followed from there without a gap or a jump: two
    people, whichever of the two each number is on now. 6719bc0 said 2."""
    scene = (Scene("walks-up").see(1, AT_THE_EDGE, 0, 9000)
             .path(2, [(1000, 0.2, 0.9), (3000, 0.2, 0.9), (4500, 0.63, 0.9), (9000, 0.63, 0.9)], width=0.2, height=0.7))
    run = play(scene, tmp_path, 9000)
    assert len(run.cases) == 1 and run.alerts == 1
    assert stated(run)[:3] == (2, 2, 0), reasons(run)
    second = reasons(run)[1]
    assert "not followed into it without a break" in second and second.endswith(RULE), second  # no "beside"
    assert run.entries()["beside"] == 0 and run.snapshot["zone_presence"]["beside"] == {}
    # the finished run's record, once both presences have ended in it: their ends name no other presence, and the
    # two stays overlap in time (a record that simply stops holds no end, and says at least 1 on 6719bc0 too)
    ended = play(scene, tmp_path / "finished", 12000, finished=True)
    assert stated(ended)[:3] == (2, 2, 0), reasons(ended)
    assert not any("never apart" in reason for reason in reasons(ended))


@pytest.mark.parametrize("undetected_ms", [0, 2000])
def test_a_number_not_followed_onto_another_persons_box_may_still_be_a_second_box(tmp_path: Path,
                                                                                   undetected_ms: int) -> None:
    """The other side: a number that was detected elsewhere and is next detected over a standing person's box, in
    one step across the room or after longer than the gap tolerance without a detection. The number was not
    followed there: what was apart from the standing person before is not known to be this box (a tracker gives a
    free number to a new box). One visit at least, one undecided, as for a box that was never anywhere else."""
    scene = (Scene(f"not-followed-{undetected_ms}").see(1, INSIDE, 0, 9000).see(2, OUTSIDE, 500, 3000)
             .see(2, SHIFTED, 3000 + undetected_ms, 9000))
    run = play(scene, tmp_path, 9000)
    assert stated(run)[:3] == (2, 1, 1), reasons(run)
    assert reasons(run)[1].endswith(f"{RULE}; beside {run.evidence[0]['episode_id'][:17]}")


def test_the_bound_takes_two_boxes_together_and_lets_a_new_number_continue_a_departure() -> None:
    """``_fewest_visits`` on hand-made presences (ns): a presence that names another as never apart is one stay with
    it, from the first's start to the later end; a third, measured at the same time and named by nobody, is a second
    visit; and a presence first seen where a track measured leaving had stood may continue one seen-leaving presence,
    once."""
    def one(name: str, first: int, end: int, **more: Any) -> dict[str, Any]:
        return {"_episode": f"zone-{name:0<24}", "_first_ns": first, "_end_ns": end, "_counted": True, "_beside": None,
                "began": "first_seen_inside", "state": "departure_unknown", **more}

    a = one("a", 0, 10)
    b = one("b", 2, 20, _beside=zones.reference(a["_episode"]))
    assert zone_entries._fewest_visits([a, b]) == 1
    assert zone_entries._fewest_visits([a, b, one("c", 5, 9)]) == 2  # at the same time as both, named by neither
    assert zone_entries._fewest_visits([a, b, one("c", 25, 30)]) == 1  # after the pair's later end: may continue it
    assert zone_entries._fewest_visits([a, b, one("c", 15, 30)]) == 2  # while the second box is still measured: not
    entering = {**b, "began": "seen_entering"}
    assert zone_entries._fewest_visits([a, entering]) == 2  # seen entering: a visit of its own
    left = one("d", 0, 10, state="left")
    assert zone_entries._fewest_visits([left, one("e", 12, 20)]) == 2
    place = dict(began="at_left_place")
    assert zone_entries._fewest_visits([left, one("e", 12, 20, **place)]) == 1
    assert zone_entries._fewest_visits([left, one("e", 12, 20, **place), one("f", 13, 21, **place)]) == 2  # one each
    assert zone_entries._fewest_visits([left, one("e", 5, 20, **place)]) == 2  # before the departure: nothing to continue


# ---------------------------------------------------------------- 6: the rule a record was decided under


def test_a_record_states_its_rule_and_keeps_that_statement_whatever_the_zones_name(tmp_path: Path) -> None:
    """Every ENTERED reason ends with the margin, the step multiple and the rule's version, and they are read back.
    A reason holds 300 characters; with a zone name of 32 and the longest clause the statement must still be whole
    (the head is cut instead)."""
    scene, end = hidden(1.5)
    run = play(scene, tmp_path, end)
    assert reasons(run)[0].endswith(f"(no entry observed){RULE}")
    facts = begin_facts(reasons(run)[2])
    assert facts is not None and (facts.label, facts.margin, facts.step, facts.rule) == ("short_box_outside", 0.01, 2.0, 5)
    assert zones.RULE_VERSION == 5 and zone_entries.RULES_COUNTED == (5,)  # beta.2 fix15: rule 5
    name = "a-zone-name-of-thirty-two-chars0"
    assert len(name) == 32
    scene = Scene("long").see(1, INSIDE, 0, 5000).see(2, SHIFTED, 1000, 5000)
    run = play(scene, tmp_path, 5000, zone=door(zone_id=name, schedule=None))
    for reason in reasons(run):
        assert len(reason) <= 300
        facts = begin_facts(reason)
        assert facts is not None and facts.rule == 5 and facts.step == 2.0, reason
    assert begin_facts(reasons(run)[1]).beside == run.evidence[0]["episode_id"][:17]  # type: ignore[union-attr]


def test_a_document_that_does_not_say_which_rule_is_said_to_be_so() -> None:
    """A case's document of the build before has no ``one_margin`` and no ``policy``: the page does not make one up."""
    from sentinel.status_page import _earlier_policy, _rule_text

    assert _rule_text({"presences": 2, "earlier_rule": 0}) == "which rule decided these presences is not stated in this document"
    assert _earlier_policy({"margin": True}) == ("as a build with one edge margin recorded it: no step beyond twice the "
                                                 "margin was asked")


# ---------------------------------------------------------------- 7: at exactly twice the margin

MID = [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]]
# (the edge, the coordinate that moves, +1 when outside is the larger coordinate)
EDGES = {"bottom": ("y", 0.7, 1), "top": ("y", 0.3, -1), "right": ("x", 0.7, 1), "left": ("x", 0.3, -1)}


def step_out_and_back(name: str, axis: str, inside: float, outside: float) -> Scene:
    """In the zone 2 s, at ``outside`` 2 s, in the zone 2 s, at ``outside`` 3 s: a true step out and back, twice."""
    scene, at = Scene(name), 0
    for position, hold in ((inside, 2000), (outside, 2000), (inside, 2000), (outside, 3000)):
        x, y = (position, 0.5) if axis == "x" else (0.5, position)
        scene.see(1, [x - 0.05, y - 0.2, x + 0.05, y], at, at + hold)  # exact boxes: nothing is rounded
        at += hold
    return scene


@pytest.mark.parametrize("edge", sorted(EDGES))
@pytest.mark.parametrize("beyond, steps", [(0.0199, False), (0.02, True), (0.0201, True)])
def test_just_below_at_and_above_twice_the_margin_read_the_same_across_every_edge(tmp_path: Path, edge: str,
                                                                                 beyond: float, steps: bool) -> None:
    """The review's finding 7: 0.72 - 0.7 computes to 0.020000000000000018 and 0.3 - 0.28 to 0.01999999999999996, so
    at exactly twice the margin a step across the bottom edge was a departure and the same step across the top edge
    was not. Now a point at exactly twice the margin has stepped, across every edge (the reading that keeps what was
    counted); just below has not, just above has."""
    axis, at_edge, sign = EDGES[edge]
    scene = step_out_and_back(f"{edge}-{beyond}", axis, at_edge - sign * 0.004, at_edge + sign * beyond)
    run = play(scene, tmp_path, 9000, zone=door(polygon=MID))
    assert stated(run) == ((2, 2, 0, 1, 2) if steps else (2, 1, 1, 0, 0)), (edge, beyond, reasons(run))
    if not steps:
        assert reasons(run)[1].endswith("measured outside the zone's edge margin, but never beyond twice that margin")


@pytest.mark.parametrize("edge", sorted(EDGES))
@pytest.mark.parametrize("beyond, clear", [(0.0099, False), (0.01, False), (0.0101, True)])
def test_just_below_at_and_above_the_margin_itself_read_the_same_across_every_edge(tmp_path: Path, edge: str,
                                                                                  beyond: float, clear: bool) -> None:
    """The margin's own boundary, decided the same way: a point at exactly the margin is within it."""
    axis, at_edge, sign = EDGES[edge]
    scene = step_out_and_back(f"{edge}-{beyond}", axis, at_edge - sign * 0.004, at_edge + sign * beyond)
    run = play(scene, tmp_path, 9000, zone=door(polygon=MID))
    assert stated(run) == (2, 1, 1, 0, 0), reasons(run)
    words = "never beyond twice that margin" if clear else "measured outside the zone only within its edge margin"
    assert reasons(run)[1].endswith(words), (edge, beyond, reasons(run)[1])


@pytest.mark.parametrize("width, height", [(640, 480), (1280, 720), (1920, 1080), (800, 600), (1000, 1000),
                                           (480, 640), (2560, 1440)])
def test_twice_the_margin_in_whole_pixels_of_several_pictures_is_decided_by_the_pixels(tmp_path: Path, width: int,
                                                                                      height: int) -> None:
    """A foot point a whole number of pixels beyond an edge that lies on a pixel, in pictures of several sizes and
    shapes, across and down: a step exactly when 50 x pixels >= the picture's dimension (twice the margin is 0.02
    of it), whatever the floating-point quotient of the two says. 800 x 600 and 1000 x 1000 have a pixel count that
    is exactly twice the margin (12 of 600, 16 of 800, 20 of 1000): a step, across every edge."""
    for axis, size in (("y", height), ("x", width)):
        for sign in (1, -1):
            edge_px = round(size * (0.7 if sign == 1 else 0.3))
            exact = size * 2 // 100  # the whole pixel count at twice the margin, or the last one short of it
            for px in (exact - 1, exact, exact + 1):
                polygon = [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]]
                for corner in polygon:  # the edge on its pixel
                    index = 0 if axis == "x" else 1
                    if corner[index] == (0.7 if sign == 1 else 0.3):
                        corner[index] = edge_px / size
                scene = step_out_and_back(f"{width}x{height}-{axis}{sign}-{px}", axis, (edge_px - sign * 2) / size,
                                          (edge_px + sign * px) / size)
                scene.width, scene.height = width, height
                run = play(scene, tmp_path, 9000, zone=door(polygon=polygon))
                beyond = 50 * px >= size
                assert stated(run)[1:3] == ((2, 0) if beyond else (1, 1)), (width, height, axis, sign, px, reasons(run))


def test_a_slanting_edge_just_below_and_above_twice_the_margin(tmp_path: Path) -> None:
    """Across an edge that runs at 45 degrees the distance is not a difference of two coordinates; just below and
    just above twice the margin read as across the others."""
    slanted = [[0.3, 0.7], [0.7, 0.3], [0.9, 0.5], [0.5, 0.9]]  # its upper-left edge runs from (0.3, 0.7) to (0.7, 0.3)
    for beyond, steps in ((0.0199, False), (0.0201, True)):
        scene, at = Scene(f"slanted-{beyond}"), 0
        for along, hold in ((-0.004, 2000), (beyond, 2000), (-0.004, 2000), (beyond, 3000)):
            x = y = 0.5 - along / 2 ** 0.5  # the edge passes through (0.5, 0.5); outside is up and to the left
            scene.see(1, [x - 0.05, y - 0.2, x + 0.05, y], at, at + hold)
            at += hold
        run = play(scene, tmp_path, 9000, zone=door(polygon=slanted))
        assert stated(run)[1:3] == ((2, 0) if steps else (1, 1)), (beyond, reasons(run))


# ---------------------------------------------------------------- 8: the jump bound and the frame rate

ZONE = [[0.3, 0.5], [0.7, 0.5], [0.7, 0.9], [0.3, 0.9]]


def eased(track: int, scene: Scene, start_ms: int, a: tuple[float, float], b: tuple[float, float], seconds: float,
          **box: float) -> Scene:
    """A walk from ``a`` to ``b`` as a person walks: from standing, faster, then slower to a stop (3u^2 - 2u^3)."""
    points = []
    for index in range(0, round(seconds * 1000) // 11 + 1):
        u = min(1.0, index * 11 / (seconds * 1000))
        share = 3 * u * u - 2 * u * u * u
        points.append((start_ms + index * 11, a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share))
    return scene.path(track, points, **box)


@pytest.mark.parametrize("frame_ms", CADENCES)
@pytest.mark.parametrize("target", [(0.9, 0.75), (0.1, 0.75), (0.5, 0.3)])
def test_a_person_who_walks_out_and_one_who_walks_in_are_seen_at_every_frame_rate(tmp_path: Path, frame_ms: int,
                                                                                 target: tuple[float, float]) -> None:
    """The review's finding 8: two consecutive boxes of a walking person overlap less the further apart the frames
    are, and below the jump bound no entry or exit was stated ("the box jumped"): at 100 and 200 ms a frame a walk of
    two seconds across 0.4 of the picture was not seen. A box that lies where the track's own measured motion carries
    it is followed: the same walk reads the same at 33, 66, 100 and 200 ms."""
    box = dict(width=0.12, height=0.35)
    centre = (0.5, 0.75)
    out = Scene("out").path(1, [(0, *centre), (3000, *centre)], **box)
    eased(1, out, 3000, centre, target, 2.0, **box).path(1, [(5000, *target), (8000, *target)], **box)
    run = play(out, tmp_path, 8000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 0, 1), (frame_ms, reasons(run))
    into = Scene("in").path(1, [(0, *target), (2000, *target)], **box)
    eased(1, into, 2000, target, centre, 2.0, **box).path(1, [(4000, *centre), (7000, *centre)], **box)
    run = play(into, tmp_path, 7000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 1, 0), (frame_ms, reasons(run))


@pytest.mark.parametrize("frame_ms", CADENCES)
def test_a_jump_from_standing_and_exchanged_numbers_are_still_breaks_at_every_frame_rate(tmp_path: Path,
                                                                                       frame_ms: int) -> None:
    """The safeguards the bound was there for. A box that leaves the zone from standing in one frame for a place its
    own motion does not lead to is a jump; two people who stand apart and whose numbers are exchanged on one frame
    are followed by neither number; and two who walk side by side at the same pace and whose numbers are exchanged
    are not either (a box beside the track's path is not where its motion carries it)."""
    box = dict(width=0.12, height=0.35)
    jump = (Scene("jump").path(1, [(0, 0.5, 0.75), (3000, 0.5, 0.75)], **box)
            .path(1, [(3000, 0.9, 0.75), (6000, 0.9, 0.75)], **box))
    run = play(jump, tmp_path, 6000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 0, 0)
    assert reasons(run)[-1].endswith("not followed without a break (the box jumped)")
    inside, outside = (0.5, 0.75), (0.9, 0.75)
    swap = (Scene("swap").path(1, [(0, *inside), (3000, *inside)], **box).path(2, [(0, *outside), (3000, *outside)], **box)
            .path(1, [(3000, *outside), (7000, *outside)], **box).path(2, [(3000, *inside), (7000, *inside)], **box))
    run = play(swap, tmp_path, 7000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    case = run.entries()
    assert (case["seen_entering"], case["seen_leaving"]) == (0, 0), reasons(run)
    assert any(reason.endswith("not followed without a break (the box jumped)") for reason in reasons(run))
    # walking side by side, 0.24 apart, out of the zone to the right at the same pace; the numbers change over just
    # after both have left the zone (at 4.75 s, 0.05 beyond its edge)
    walking = Scene("walking-swap")
    lanes = {1: 0.62, 2: 0.86}
    for track, y in lanes.items():
        walking.path(track, [(0, 0.4, y), (3000, 0.4, y), (4750, 0.75, y)], **box)
    for track, y in ((1, lanes[2]), (2, lanes[1])):
        walking.path(track, [(4750, 0.75, y), (5000, 0.8, y), (8000, 0.8, y)], **box)
    run = play(walking, tmp_path, 8000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    assert run.entries()["seen_leaving"] == 0, reasons(run)


@pytest.mark.parametrize("frame_ms", CADENCES)
def test_a_detection_gap_and_a_reconnection_in_a_walk_state_no_exit(tmp_path: Path, frame_ms: int) -> None:
    """A walker who is not detected for longer than the gap tolerance on the way out, and one whose stream reconnects
    on the way out: no departure is measured across either, at any frame rate, and the motion measured before the
    gap carries nothing over it."""
    box = dict(width=0.12, height=0.35)
    centre, target = (0.5, 0.75), (0.9, 0.75)
    gap = Scene("gap").path(1, [(0, *centre), (3000, *centre), (3400, 0.58, 0.75)], **box)
    gap.path(1, [(4800, 0.86, 0.75), (5000, *target), (8000, *target)], **box)  # 1.4 s without a detection
    run = play(gap, tmp_path, 8000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 0, 0), reasons(run)
    link = Scene("reconnect").path(1, [(0, *centre), (3000, *centre), (5000, *target), (8000, *target)], **box)
    link.reconnect(3800, 4300)
    run = play(link, tmp_path, 8000, zone=door(polygon=ZONE), frame_ms=frame_ms)
    assert run.entries()["seen_leaving"] == 0, reasons(run)
    assert any("stream reconnected" in reason or "no fresh video" in reason for reason in reasons(run)), reasons(run)


def test_the_line_follows_a_walk_at_a_low_frame_rate_and_stays_apart_from_the_zones_evidence(tmp_path: Path) -> None:
    """The line's own evidence uses the same test of a step (``rules.geometry.carried``): a two-second walk in across
    the line at 200 ms a frame is one confirmed crossing (before: "a jump of the box", not confirmed). The crossing
    is counted by the line; whether the presence was seen entering is the polygon's own measurement, as before."""
    box = dict(width=0.12, height=0.35)
    line = {"a": [0.7, 0.5], "b": [0.7, 0.9], "inside": "right"}  # on the zone's right edge; inside is the zone's side
    target, centre = (0.9, 0.75), (0.5, 0.75)
    into = Scene("in").path(1, [(0, *target), (2000, *target)], **box)
    eased(1, into, 2000, target, centre, 2.0, **box).path(1, [(4000, *centre), (7000, *centre)], **box)
    run = play(into, tmp_path, 7000, zone=door(polygon=ZONE, line=line), frame_ms=200)
    assert run.lines["door"]["crossed_in"] + run.lines["door"]["crossed_out"] == 1, run.lines
    assert not any(key.startswith("unconfirmed") for key in run.lines["door"]), run.lines
    assert stated(run)[3] == 1 and run.entries()["line_in"] == 1
