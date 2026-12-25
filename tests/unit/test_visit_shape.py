"""Beta.2 fix15: the independent review of 20 December 2026 on what a case says of visits (its findings 1, 2, 7 and 10,
and the walks that fix14 left unseen at low frame rates).

Rule 4 (fix14) asked, of a detection outside a zone, where the box would be tested with its lower part missing, and
took the box's width for the measure of the person. One stay still read "left", "seen entering", at least 2 visits
when the box also got narrower or wider in a shallow zone (finding 1), when it was narrowed from one side at a side
edge, and when the frame cut it at the top (finding 2). Rule 5 states an exit or an entry only when no place the
person could stand, for a box that may show a part of them, is in the zone. Every scene here is scripted
(``tests/support/doorway_runs.py``): no camera, no model, no picture. Each says what is TRUE of it; a case's minimum
must never exceed that, and the genuine cases (a walk out, a return, two people) must keep their counts. Where the
same detections fit two events, the test says so and expects the undecided reading.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import doorway_runs as sim
import pytest
from doorway_runs import INSIDE, INSIDE_2, Scene, door, run_scene

from sentinel.contracts import NormalizedBox
from sentinel.identity.continuity import iou
from sentinel.incidents import entries as zone_entries
from sentinel.rules import zones
from sentinel.rules.geometry import edge_distance
from sentinel.rules.zones import begin_facts, end_cause

SHALLOW = [[0.6, 0.85], [1.0, 0.85], [1.0, 0.95], [0.6, 0.95]]  # the review's zone: 0.1 of the picture deep
TRIAL = [[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], [0.41, 0.967]]  # the owner trial's small zone
CADENCES = (33, 66, 100, 200)  # ms between frames
PART_END = ("presence in zone 'door' ended: measured outside the zone only while its box showed less of the person, "
            "as with a part hidden")
PART_BEGIN = ("began: measured outside the zone before only while its box showed less of the person, as with a part "
              "hidden (entry not confirmed)")
ONE_STAY = (2, 1, 1, 0, 0)  # two presences, at least one visit, one undecided, none seen entering or leaving


def play(scene: Scene, tmp_path: Path, end_ms: int, *, zone: dict[str, Any] | None = None, frame_ms: int = 66):
    old = sim.FRAME_MS
    sim.FRAME_MS = frame_ms
    try:
        return run_scene(scene, tmp_path / f"{scene.name}-{frame_ms}", end_ms=end_ms, zones=[zone or door()])
    finally:
        sim.FRAME_MS = old


def reasons(run) -> list[str]:
    return [observation.reason for _, observation in run.observations]


def stated(run) -> tuple[int, int, int | None, int, int]:
    """(presences, at least, undecided, seen entering, seen leaving) of a run's one case."""
    case = run.entries()
    return (case["presences"], case["visits"]["at_least"], case["visits"]["undecided"], case["seen_entering"],
            case["seen_leaving"])


def occluded(name: str, whole: list[float], part: list[float], seconds: float = 1.5, **scene: Any) -> tuple[Scene, int]:
    until = 3000 + round(seconds * 1000)
    return (Scene(name, **scene).see(1, whole, 0, 3000).see(1, part, 3000, until).see(1, whole, until, until + 2500),
            until + 2500)


# ---------------------------------------------------------------- finding 1: the box also changes its width


@pytest.mark.parametrize("frame_ms", CADENCES)
def test_the_reviews_shallow_zone_case_is_one_visit_at_least_at_every_frame_rate(tmp_path: Path, frame_ms: int) -> None:
    """The review's finding 1, worked from the code there and run here: zone [0.6,0.85]-[1,0.95]; track 1 at
    [0.65,0.2,0.85,0.9] for 3 s, [0.66,0.2,0.84,0.55] for 1.5 s (the legs hidden, the box two hundredths narrower),
    the first box again to 7 s. Rule 4 projected the feet from the width: (0.75, 0.83), 0.02 outside the zone: "left
    the zone", "seen entering", at least 2, 0 undecided. One person who never moved."""
    scene, end = occluded("narrower", INSIDE, [0.66, 0.2, 0.84, 0.55])
    run = play(scene, tmp_path, end, zone=door(polygon=SHALLOW), frame_ms=frame_ms)
    assert len(run.cases) == 1 and run.alerts == 1  # the case and its alert as before
    assert stated(run) == ONE_STAY, reasons(run)
    assert reasons(run)[1] == PART_END and PART_BEGIN in reasons(run)[2]
    page = run.pages[run.cases[0]["incident_id"]]
    assert ("departure not observed: measured outside the zone only while its box showed less of the person, as with "
            "a part of the body hidden (the person may not have left)") in page
    assert "entry not confirmed: measured outside the zone before only while its box showed less of the person" in page


@pytest.mark.parametrize("part, why", [
    ([0.64, 0.2, 0.86, 0.55], "wider by a hundredth a side"),
    ([0.63, 0.2, 0.87, 0.55], "wider by two hundredths a side: beyond the place the box had"),
    ([0.67, 0.2, 0.83, 0.55], "narrower by two hundredths a side"),
    ([0.69, 0.2, 0.87, 0.55], "moved 0.03 sideways while hidden, and narrower"),
    ([0.62, 0.2, 0.84, 0.55], "moved 0.03 the other way, and wider"),
    ([0.65, 0.2, 0.85, 0.55], "the same width (fix14's case, in this zone)"),
])
def test_wider_narrower_and_displaced_boxes_with_the_legs_hidden_prove_no_exit(tmp_path: Path, part: list[float],
                                                                               why: str) -> None:
    """A box that got wider projected the feet BELOW the shallow zone, clear of its far edge, because only the
    projected point was asked; now every point between the box's own and that one is. A box displaced while its legs
    are hidden is no longer within the place the box had: the missing height is then allowed for more than the width
    alone gives (``PART_TOLERANCE``)."""
    scene, end = occluded("part", INSIDE, part)
    run = play(scene, tmp_path, end, zone=door(polygon=SHALLOW))
    assert stated(run) == ONE_STAY, (why, reasons(run))
    assert len(run.cases) == 1 and run.alerts == 1


@pytest.mark.parametrize("width, height", [(640, 480), (320, 240), (1280, 720), (1920, 1080)])
def test_four_pixels_of_width_in_the_trials_small_zone_prove_no_exit(tmp_path: Path, width: int, height: int) -> None:
    """The review: "In the trial's small zone, 4 px of 640 in width is enough." A person 40 px wide and 240 px tall
    of a 640 x 480 picture stands with the feet about 13 px inside the small zone's top edge; the legs are hidden and
    the box is 2 px narrower on each side. Rule 4's projection lands about 11 px above that edge, beyond twice the
    margin. The same share of every picture size."""
    def box(x1: float, y1: float, x2: float, y2: float) -> list[float]:  # whole pixels of this picture
        return [round(x1 * width / 640) / width, round(y1 * height / 480) / height,
                round(x2 * width / 640) / width, round(y2 * height / 480) / height]

    scene, end = occluded("trial", box(268, 209, 308, 449), box(270, 209, 306, 329), width=width, height=height)
    run = play(scene, tmp_path, end, zone=door(polygon=TRIAL))
    assert len(run.cases) == 1 and stated(run)[1] == 1 and stated(run)[3:] == (0, 0), reasons(run)


def test_a_two_second_and_a_brief_occlusion_a_crouch_and_gaps_in_the_shallow_zone(tmp_path: Path) -> None:
    zone = door(polygon=SHALLOW)
    scene, end = occluded("two-seconds", INSIDE, [0.66, 0.2, 0.84, 0.55], 2.0)
    assert stated(play(scene, tmp_path, end, zone=zone)) == ONE_STAY
    scene, end = occluded("brief", INSIDE, [0.66, 0.2, 0.84, 0.55], 0.3)  # shorter than the gap tolerance: it goes on
    assert stated(play(scene, tmp_path, end, zone=zone)) == (1, 1, 0, 0, 0)
    scene, end = occluded("crouch", INSIDE, [0.64, 0.55, 0.86, 0.9], 2.0)  # the top comes down, the feet stay
    assert stated(play(scene, tmp_path, end, zone=zone)) == (1, 1, 0, 0, 0)
    part = [0.66, 0.2, 0.84, 0.55]
    gaps = (Scene("gaps").see(1, INSIDE, 0, 3000).see(1, part, 3000, 3500).see(1, part, 3800, 4300)
            .see(1, [0.67, 0.2, 0.83, 0.55], 4600, 5000).see(1, INSIDE, 5000, 8000))  # not detected 0.3 s, twice
    run = play(gaps, tmp_path, 8000, zone=zone)
    assert stated(run) == ONE_STAY, reasons(run)


# ---------------------------------------------------------------- finding 2: one side hidden, the frame's top, two boxes

SIDE = [0.52, 0.2, 0.72, 0.9]  # the review's box at the zone's left edge (x = 0.6): its foot point 0.02 inside


@pytest.mark.parametrize("name, whole, part, zone", [
    ("left-edge", SIDE, [0.52, 0.2, 0.64, 0.9], None),  # the review's: narrowed from its right, foot point at 0.58
    ("mirrored", [0.28, 0.2, 0.48, 0.9], [0.36, 0.2, 0.48, 0.9], [[0.0, 0.6], [0.4, 0.6], [0.4, 1.0], [0.0, 1.0]]),
    ("both-sides", SIDE, [0.53, 0.2, 0.61, 0.9], None),  # a little from its left, most from its right
    ("one-side-and-the-legs", SIDE, [0.52, 0.2, 0.64, 0.7], None),
])
@pytest.mark.parametrize("seconds", [1.5, 2.0])
def test_a_box_narrowed_from_one_side_at_a_side_edge_proves_no_exit(tmp_path: Path, name: str, whole: list[float],
                                                                    part: list[float], zone: Any, seconds: float) -> None:
    """The review's finding 2: [0.52,0.2,0.72,0.9], then [0.52,0.2,0.64,0.9] for 1.5 s (one side of the body hidden),
    then back. The foot point of the narrowed box is 0.02 outside the zone without the person moving. Rule 4: "left",
    "seen entering", at least 2 (documented there as not covered). The sheet's D5e asks it for two seconds."""
    scene, end = occluded(name, whole, part, seconds)
    run = play(scene, tmp_path, end, zone=None if zone is None else door(polygon=zone))
    assert len(run.cases) == 1 and run.alerts == 1
    assert stated(run) == ONE_STAY, reasons(run)
    assert reasons(run)[1] == PART_END and PART_BEGIN in reasons(run)[2]


def test_a_box_narrowed_from_one_side_after_the_person_moved_is_allowed_for_on_either_hand(tmp_path: Path) -> None:
    """Not within the place any more (the person took a step along the edge while half hidden): a box narrower for its
    height may lack either side, so the person's point lies anywhere between the points of the two boxes of the
    reference's width that keep one side each. Here that stretch reaches into the zone."""
    part = [0.52, 0.16, 0.64, 0.86]  # the narrowed box, moved up the picture by 0.04
    scene, end = occluded("narrow-moved", SIDE, part)
    run = play(scene, tmp_path, end)
    assert stated(run) == ONE_STAY, reasons(run)


def test_a_threshold_line_counts_no_crossing_from_a_box_that_shows_a_part(tmp_path: Path) -> None:
    """With the optional line on the zone's left edge: which side the person is on is not measured on such a
    detection, so nothing is crossed (rule 4 took the narrowed box's own point: one crossing each way)."""
    line = {"a": [0.6, 0.6], "b": [0.6, 1.0], "inside": "left"}
    scene, end = occluded("side-lined", SIDE, [0.52, 0.2, 0.64, 0.9])
    run = play(scene, tmp_path, end, zone=door(line=line))
    assert stated(run) == ONE_STAY, reasons(run)
    assert (run.lines["door"]["crossed_in"], run.lines["door"]["crossed_out"]) == (0, 0), run.lines
    assert run.entries()["line_in"] == run.entries()["line_out"] == 0


# The overlap bound of "two boxes on one place" (the identity rule's min_step_iou, 0.4), in the picture's own numbers:
# two boxes 0.2 x 0.7 whose overlap is 0.16 x 0.5 overlap by 0.08 / 0.20 = 0.4 exactly. In binary the same two
# rectangles compute to a last bit above or below 0.4 depending on where in the picture they lie.
FIRST = [0.6, 0.05, 0.8, 0.75]
BOUND_ZONE = [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]]


def second(extra: float) -> list[float]:
    return [round(0.64 + extra, 6), 0.25, round(0.84 + extra, 6), 0.95]


def test_an_overlap_at_exactly_the_bound_is_decided_by_the_rule_not_by_a_divisions_last_bit() -> None:
    """Finding 10: the same overlap, 0.4 exactly, at two places of the picture computes to two different numbers, one
    on each side of 0.4. The rule reads both as at the bound (``_one_over``: one over the other), and a step whose
    boxes overlap by exactly the bound is followed at both places (it is no jump)."""
    a, b = NormalizedBox(x1=0.6, y1=0.05, x2=0.8, y2=0.75), NormalizedBox(x1=0.64, y1=0.25, x2=0.84, y2=0.95)
    c, d = NormalizedBox(x1=0.1, y1=0.05, x2=0.3, y2=0.75), NormalizedBox(x1=0.14, y1=0.25, x2=0.34, y2=0.95)
    computed = {iou(a, b), iou(c, d)}
    assert all(abs(value - 0.4) < 1e-12 for value in computed)
    assert len(computed) == 2 and min(computed) < 0.4 < max(computed), computed  # the last bit differs
    rule = zones.ZoneRule(sim.parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                                            "zones": [door(polygon=BOUND_ZONE)]}).zones[0])
    assert rule._one_over(a, b) and rule._one_over(c, d)
    below = NormalizedBox(x1=0.641, y1=0.25, x2=0.841, y2=0.95)  # 0.0795 / 0.2005 = 0.3965
    assert not rule._one_over(a, below)
    # within, at exactly the edge margin beyond on one side: within, whatever 0.64 - 0.01 computes to
    inner, outer = NormalizedBox(x1=0.64, y1=0.2, x2=0.86, y2=0.55), NormalizedBox(x1=0.65, y1=0.2, x2=0.85, y2=0.9)
    assert zones._within(inner, outer)
    assert not zones._within(NormalizedBox(x1=0.639999, y1=0.2, x2=0.86, y2=0.55), outer)


@pytest.mark.parametrize("extra, said", [
    (0.0, (2, 1, 1)),  # at the bound: one over the other
    (-0.001, (2, 1, 1)),  # above it (0.4035)
    (0.001, (2, 2, 0)),  # just below it (0.3965): read as two people, as two people side by side are
])
def test_two_boxes_at_once_just_below_at_and_above_the_overlap_bound(tmp_path: Path, extra: float,
                                                                     said: tuple[int, int, int]) -> None:
    """Two tracks measured in the zone at the same time, the second from 1 s on, never apart. At the bound and above,
    the second may be a second box of the same person: one visit at least, one undecided, named in the records. Just
    below it the two read as two people. THAT IS AMBIGUOUS AND STAYS SO: a second box on one person that overlaps the
    first by less than 0.4 and does not lie within it gives the detections of two people standing side by side (the
    suite's own two, overlap 0.31, and the labelled replays), and nothing in two overlapping boxes says which; the
    bound is not lowered, because that would leave genuine pairs undecided. What changed here is only that the bound
    itself is exact."""
    scene = Scene(f"pair{extra}").see(1, FIRST, 0, 7000).see(2, second(extra), 1000, 7000)
    run = play(scene, tmp_path, 7000, zone=door(polygon=BOUND_ZONE))
    assert stated(run)[:3] == said, reasons(run)
    assert len(run.cases) == 1 and run.alerts == 1  # both presences and the one alert, whatever the reading
    mirrored = Scene(f"pair-mirrored{extra}").see(1, [1.0 - FIRST[2], FIRST[1], 1.0 - FIRST[0], FIRST[3]], 0, 7000)
    box = second(extra)
    mirrored.see(2, [round(1.0 - box[2], 6), box[1], round(1.0 - box[0], 6), box[3]], 1000, 7000)
    run = play(mirrored, tmp_path, 7000, zone=door(polygon=[[0.0, 0.5], [0.5, 0.5], [0.5, 1.0], [0.0, 1.0]]))
    assert stated(run)[:3] == said, reasons(run)  # the same answer on the other side of the picture


# ---------------------------------------------------------------- genuine departures, and people who are two

WALK = dict(width=0.2, height=0.7)


@pytest.mark.parametrize("frame_ms", CADENCES)
def test_a_walk_out_a_return_and_a_walk_out_that_turns_sideways_keep_their_statements(tmp_path: Path,
                                                                                      frame_ms: int) -> None:
    out = Scene("out").path(1, [(0, 0.75, 0.9), (3000, 0.75, 0.9), (5000, 0.3, 0.9), (8000, 0.3, 0.9)], **WALK)
    assert stated(play(out, tmp_path, 8000, frame_ms=frame_ms)) == (1, 1, 0, 0, 1)
    back = Scene("back").path(1, [(0, 0.75, 0.9), (3000, 0.75, 0.9), (5000, 0.3, 0.9), (7500, 0.3, 0.9),
                                  (9500, 0.75, 0.9), (12500, 0.75, 0.9)], **WALK)
    assert stated(play(back, tmp_path, 12500, frame_ms=frame_ms)) == (2, 2, 0, 1, 1)
    # a real walk out across the left edge while the box gets narrower (the person turns sideways): the narrow box
    # may lack either side, and both of the places that allows are clear of the zone once it has gone far enough
    turn = Scene("turn").see(1, SIDE, 0, 3000)
    steps = 2000 // frame_ms
    for index in range(1, steps + 1):  # 2 s: the centre from 0.62 to 0.32, the width from 0.20 to 0.12
        share = index / steps
        cx, w = 0.62 - 0.30 * share, 0.20 - 0.08 * share
        turn.see(1, [round(cx - w / 2, 4), 0.2, round(cx + w / 2, 4), 0.9], 3000 + (index - 1) * frame_ms,
                 3000 + index * frame_ms)
    turn.see(1, [0.26, 0.2, 0.38, 0.9], 3000 + steps * frame_ms, 8000)
    run = play(turn, tmp_path, 8000, frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 0, 1), reasons(run)


def test_a_departure_that_begins_with_the_same_shrinkage_is_stated_once_the_box_is_whole_elsewhere(tmp_path: Path) -> None:
    """Genuine departures whose first detections are those of an occlusion. (a) The box is narrowed from its right for
    half a second (as in finding 2), and the person then walks away with the narrow box: by the time the gap tolerance
    runs out the box has been clear of every place the person could stand for 0.3 s only, and the presence ends
    without a stated exit. THE COST OF RULE 5, kept in view: the visit is counted (at least 1, which is true), the
    exit is not stated; rule 4 stated it from the first narrowed detection, which is the false statement of finding
    2. (b) The same, with the whole box again as it walks away: seen leaving. (c) The person of (a) comes back after
    three seconds: seen entering, two visits. Nothing genuine is lost from the count."""
    narrow = [0.52, 0.2, 0.64, 0.9]
    gone = Scene("gone-narrow").see(1, SIDE, 0, 3000).see(1, narrow, 3000, 3500)
    gone.path(1, [(3500, 0.58, 0.9), (5000, 0.2, 0.9), (8000, 0.2, 0.9)], width=0.12, height=0.7)
    run = play(gone, tmp_path, 8000)
    assert stated(run) == (1, 1, 0, 0, 0), reasons(run)
    assert reasons(run)[1].endswith("ended: measured outside the zone's edge margin only briefly")
    whole = Scene("gone-whole").see(1, SIDE, 0, 3000).see(1, narrow, 3000, 3300)
    whole.path(1, [(3300, 0.62, 0.9), (4300, 0.2, 0.9), (8000, 0.2, 0.9)], **WALK)
    assert stated(play(whole, tmp_path, 8000)) == (1, 1, 0, 0, 1)
    again = Scene("gone-and-back").see(1, SIDE, 0, 3000).see(1, narrow, 3000, 3500)
    again.path(1, [(3500, 0.58, 0.9), (5000, 0.2, 0.9), (8000, 0.2, 0.9), (9500, 0.75, 0.9), (12500, 0.75, 0.9)],
               width=0.12, height=0.7)
    run = play(again, tmp_path, 12500)
    assert stated(run)[:2] == (2, 2) and stated(run)[3] == 1, reasons(run)


def test_a_person_who_walks_away_from_the_camera_is_seen_leaving_once_the_box_leaves_its_place(tmp_path: Path) -> None:
    """A camera above head height: a person who walks away gets smaller and moves up the picture, top and bottom.
    The box leaves the place it had in the zone, keeps its proportions, and the exit is stated as before. A camera at
    head height is the limit, stated: the box shrinks about its own top and stays within its place, which is what a
    partial detection of a standing person also looks like; the exit is not stated (rule 4: stated)."""
    away = Scene("away").see(1, INSIDE, 0, 3000)
    for index in range(1, 31):  # 2 s: the foot from 0.9 to 0.45, the box from 0.2 x 0.7 to 0.1 x 0.35, its top rises
        share = index / 30
        foot, height, width = 0.9 - 0.45 * share, 0.7 - 0.35 * share, 0.2 - 0.1 * share
        away.see(1, [round(0.75 - width / 2, 4), round(foot - height, 4), round(0.75 + width / 2, 4), round(foot, 4)],
                 3000 + (index - 1) * 66, 3000 + index * 66)
    away.see(1, [0.7, 0.1, 0.8, 0.45], 4980, 8000)
    assert stated(play(away, tmp_path, 8000)) == (1, 1, 0, 0, 1)
    level = Scene("level").see(1, INSIDE, 0, 3000)
    for index in range(1, 31):  # the same, the top staying at 0.2: the box shrinks about its top edge
        share = index / 30
        height, width = 0.7 - 0.35 * share, 0.2 - 0.1 * share
        level.see(1, [round(0.75 - width / 2, 4), 0.2, round(0.75 + width / 2, 4), round(0.2 + height, 4)],
                  3000 + (index - 1) * 66, 3000 + index * 66)
    level.see(1, [0.7, 0.2, 0.8, 0.55], 4980, 8000)
    run = play(level, tmp_path, 8000)
    assert stated(run) == (1, 1, 0, 0, 0), reasons(run)  # the limit: counted, its exit not stated
    assert reasons(run)[1] == PART_END


def test_two_people_together_crossing_separating_and_exchanging_numbers_stay_two(tmp_path: Path) -> None:
    """Two distinct people. Side by side (the suite's own boxes, overlap 0.31); walking through the zone together and
    out; one standing while the other walks through past them; the second arriving over the first and then standing
    apart; and two people standing apart whose numbers are exchanged. Two visits at least in each, never three."""
    side_by_side = Scene("side").see(1, INSIDE, 0, 7000).see(2, INSIDE_2, 1000, 7000)
    assert stated(play(side_by_side, tmp_path, 7000))[:3] == (2, 2, 0)
    together = Scene("together")
    for track, lane in ((1, 0.92), (2, 0.97)):  # two walkers, one a little nearer the camera, 0.14 apart across
        x0 = 0.2 if track == 1 else 0.06
        together.path(track, [(0, x0, lane), (2000, x0, lane), (4500, x0 + 0.6, lane), (7000, x0 + 0.6, lane),
                              (9500, x0, lane), (11000, x0, lane)], **WALK)
    run = play(together, tmp_path, 11000)
    assert stated(run)[1] == 2 and stated(run)[0] == 2, reasons(run)
    crossing = (Scene("crossing").see(1, INSIDE, 0, 9000)
                .path(2, [(1000, 0.2, 0.95), (3000, 0.2, 0.95), (4500, 0.95, 0.95), (6000, 0.95, 0.95),
                          (7500, 0.2, 0.95), (9000, 0.2, 0.95)], **WALK))
    assert stated(play(crossing, tmp_path, 9000))[1] == 2
    apart = (Scene("over-then-apart").see(1, INSIDE, 0, 8000).see(2, [0.66, 0.22, 0.86, 0.92], 1000, 3000)
             .path(2, [(3000, 0.76, 0.92), (4000, 0.9, 0.95), (8000, 0.9, 0.95)], **WALK))
    assert stated(play(apart, tmp_path, 8000))[:3] == (2, 2, 0)
    a, b = [0.61, 0.3, 0.76, 0.9], [0.82, 0.3, 0.97, 0.9]  # two people standing apart in the zone
    swapped = (Scene("swapped").see(1, a, 0, 3000).see(2, b, 0, 3000).see(1, b, 3000, 7000).see(2, a, 3000, 7000))
    run = play(swapped, tmp_path, 7000)
    assert stated(run)[:3] == (2, 2, 0), reasons(run)


# ---------------------------------------------------------------- records of rule 4, and the rule a record states


def test_rule_fours_words_are_read_as_before_and_its_records_are_not_counted_as_seen() -> None:
    """Fix14's candidate (never installed) wrote rule 4 and "only while its box was shorter, as with the legs hidden".
    Both wordings give the same label; a record that states rule 4 is shown as recorded and is not this build's
    evidence (its "left" and "seen entering" include the readings of findings 1 and 2). Nothing stored is rewritten."""
    assert zones.RULE_VERSION == 5 and zone_entries.RULES_COUNTED == (5,)
    old_end = "presence in zone 'door' ended: measured outside the zone only while its box was shorter, as with the legs hidden"
    assert end_cause(old_end) == end_cause(PART_END) == zones.OUT_SHORT
    old_begin = ("x; began: measured outside the zone before only while its box was shorter, as with the legs hidden "
                 "(entry not confirmed); edge margin 0.01; step 2; rule 4")
    facts = begin_facts(old_begin)
    assert facts is not None and (facts.label, facts.rule) == (zones.SHORT_BOX_OUTSIDE, 4)
    new = begin_facts("x; " + PART_BEGIN + "; edge margin 0.01; step 2; rule 5")
    assert new is not None and (new.label, new.rule, new.step, new.margin) == (zones.SHORT_BOX_OUTSIDE, 5, 2.0, 0.01)


# ---------------------------------------------------------------- the walks not seen at low frame rates (a leap)

MID = [[0.3, 0.5], [0.7, 0.5], [0.7, 0.9], [0.3, 0.9]]
BOX = dict(width=0.12, height=0.35)
CENTRE, LEFT, UP = (0.5, 0.75), (0.1, 0.75), (0.5, 0.3)


@pytest.mark.parametrize("frame_ms", CADENCES)
@pytest.mark.parametrize("start, seconds", [(LEFT, 0.5), (LEFT, 1.0), (UP, 0.5)])
def test_a_walk_into_the_zone_from_standing_is_seen_entering_at_every_frame_rate(tmp_path: Path, frame_ms: int,
                                                                               start: tuple[float, float],
                                                                               seconds: float) -> None:
    """Fix13's scripted walks in (2 s standing clear of the zone, then full speed from the first frame). At 100 and
    200 ms a frame the first step moves the box by two thirds of its width or more: a jump, and what had been
    measured outside the zone was dropped ("measured outside ... for only 0.1 s before"): 7 of 96 walks. The next
    detection goes on with the same motion, so the step was the first of a walk, and the 2 s outside count."""
    walk = round(seconds * 1000)
    scene = Scene("in").path(1, [(0, *start), (2000, *start), (2000 + walk, *CENTRE), (5000 + walk, *CENTRE)], **BOX)
    run = play(scene, tmp_path, 5000 + walk, zone=door(polygon=MID), frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 1, 0), reasons(run)
    assert "began: seen entering (measured outside the zone's edge margin for 2." in reasons(run)[0]


@pytest.mark.parametrize("frame_ms", [100, 200])
def test_a_first_step_out_of_the_zone_from_standing_at_its_edge_is_a_measured_departure(tmp_path: Path,
                                                                                        frame_ms: int) -> None:
    """Standing just inside the zone's left edge, then walking out at full speed: the first step leaves the zone and
    is a jump (before: "not followed without a break (the box jumped)", the exit undecided)."""
    scene = Scene("out").path(1, [(0, 0.33, 0.75), (3000, 0.33, 0.75), (3500, 0.03, 0.75), (7000, 0.03, 0.75)],
                              width=0.06, height=0.35)
    run = play(scene, tmp_path, 7000, zone=door(polygon=MID), frame_ms=frame_ms)
    assert stated(run) == (1, 1, 0, 0, 1), reasons(run)


def leap_scenes() -> list[tuple[str, Scene, int]]:
    """What must STAY a break. Each has a person who stands clear of the zone for 2 s and whose number is then found
    0.16 away in one frame (200 ms a frame), followed by something that is not the same motion going on."""
    box = dict(width=0.12, height=0.35)
    stands = Scene("jump-then-stands").path(1, [(0, 0.06, 0.75), (2000, 0.06, 0.75)], **box)
    stands.path(1, [(2000, 0.22, 0.75), (2400, 0.22, 0.75), (3400, 0.5, 0.75), (6400, 0.5, 0.75)], **box)
    back = Scene("jump-and-back").path(1, [(0, 0.06, 0.75), (2000, 0.06, 0.75)], **box)
    back.path(1, [(2000, 0.22, 0.75), (2200, 0.22, 0.75)], **box).path(1, [(2200, 0.06, 0.75), (2600, 0.06, 0.75)], **box)
    back.path(1, [(2600, 0.06, 0.75), (3600, 0.5, 0.75), (6600, 0.5, 0.75)], width=0.12, height=0.35)
    turns = Scene("jump-then-another-way").path(1, [(0, 0.06, 0.75), (2000, 0.06, 0.75)], **box)
    turns.path(1, [(2000, 0.22, 0.75), (2200, 0.22, 0.75)], **box)
    turns.path(1, [(2200, 0.22, 0.59), (2400, 0.22, 0.59), (3400, 0.5, 0.75), (6400, 0.5, 0.75)], **box)
    # exchanged numbers: A stands clear of the zone under number 1; B, under number 2, walks towards the zone and is
    # 0.16 beyond A when the two numbers change places; "number 1" then goes on into the zone on B
    swap = Scene("exchanged").path(1, [(0, 0.06, 0.75), (2000, 0.06, 0.75)], **box)
    swap.path(2, [(1000, 0.06, 0.6), (1800, 0.06, 0.6)], **box).path(2, [(1800, 0.14, 0.75), (2000, 0.22, 0.75)], **box)
    swap.path(1, [(2000, 0.22, 0.75), (3000, 0.5, 0.75), (6000, 0.5, 0.75)], **box)
    swap.path(2, [(2000, 0.06, 0.75), (6000, 0.06, 0.75)], **box)
    return [("stands", stands, 6400), ("back", back, 6600), ("turns", turns, 6400), ("exchanged", swap, 6000)]


@pytest.mark.parametrize("index", range(4), ids=["stands", "back", "another-way", "exchanged-numbers"])
def test_a_displaced_number_that_does_not_go_on_the_same_way_is_still_a_break(tmp_path: Path, index: int) -> None:
    """One displaced detection that then stands; one that returns; one that goes on another way; and two numbers that
    change places with the taken-over person walking on: in none is the two seconds measured outside the zone
    carried across the jump, so the presence that follows was not seen entering."""
    name, scene, end = leap_scenes()[index]
    run = play(scene, tmp_path, end, zone=door(polygon=MID), frame_ms=200)
    case = run.entries()
    assert case["seen_entering"] == 0, (name, reasons(run))
    assert len(run.cases) == 1 and run.alerts == 1


def test_a_stall_a_reconnection_and_a_detection_gap_in_the_walk_carry_nothing(tmp_path: Path) -> None:
    """No frame for 1.5 s, a new stream epoch, and 1.2 s without a detection, each in the middle of a walk in from 2 s
    outside: nothing is carried through frames that measured nothing."""
    def walk(name: str) -> Scene:
        return Scene(name).path(1, [(0, *LEFT), (2000, *LEFT), (3000, *CENTRE), (8000, *CENTRE)], **BOX)

    stalled = play(walk("stall").stall(2200, 3700), tmp_path, 8000, zone=door(polygon=MID), frame_ms=100)
    assert stalled.entries()["seen_entering"] == 0, reasons(stalled)
    relinked = play(walk("reconnect").reconnect(2250, 2450), tmp_path, 8000, zone=door(polygon=MID), frame_ms=100)
    assert relinked.entries()["seen_entering"] == 0, reasons(relinked)
    gap = Scene("gap").path(1, [(0, *LEFT), (2000, *LEFT), (2200, 0.18, 0.75)], **BOX)
    gap.path(1, [(3400, 0.5, 0.75), (8000, 0.5, 0.75)], **BOX)
    run = play(gap, tmp_path, 8000, zone=door(polygon=MID), frame_ms=100)
    assert run.entries()["seen_entering"] == 0, reasons(run)


def test_continues_asks_for_the_same_motion_going_on() -> None:
    from sentinel.rules.geometry import continues

    def box(x: float, y: float = 0.4) -> NormalizedBox:
        return NormalizedBox(x1=x, y1=y, x2=x + 0.12, y2=y + 0.35)

    leap = (0.16, 0.0, 200_000_000)  # 0.16 to the right in 200 ms
    assert continues(box(0.26), leap, box(0.42), 200_000_000, 0.4)  # the same again
    assert continues(box(0.26), leap, box(0.36), 200_000_000, 0.4)  # slower, more than half of it
    assert continues(box(0.26), leap, box(0.58), 400_000_000, 0.4)  # a frame missed: twice the time
    assert not continues(box(0.26), leap, box(0.26), 200_000_000, 0.4)  # it stands
    assert not continues(box(0.26), leap, box(0.30), 200_000_000, 0.4)  # a quarter of it: not going on
    assert not continues(box(0.26), leap, box(0.10), 200_000_000, 0.4)  # back
    assert not continues(box(0.26), leap, box(0.34, 0.6), 200_000_000, 0.4)  # beside the path
    assert not continues(box(0.26), leap, box(0.74), 200_000_000, 0.4)  # three times as far
    assert not continues(box(0.26), None, box(0.42), 200_000_000, 0.4)
    assert not continues(box(0.26), (0.0, 0.0, 200_000_000), box(0.26), 200_000_000, 0.4)


def test_segment_clearance_is_the_nearest_of_every_point_of_the_stretch() -> None:
    from sentinel.rules.geometry import segment_clearance

    square = [(0.6, 0.85), (1.0, 0.85), (1.0, 0.95), (0.6, 0.95)]
    assert segment_clearance(square, (0.75, 0.55), (0.75, 0.83)) == pytest.approx(0.02)  # ends 0.02 above the zone
    assert segment_clearance(square, (0.75, 0.55), (0.75, 0.9)) is None  # ends in it
    assert segment_clearance(square, (0.75, 0.55), (0.75, 1.04)) is None  # goes through it: both ends are clear
    assert edge_distance(square, (0.75, 1.04)) == pytest.approx(0.09)  # (which is what rule 4 asked)
    assert segment_clearance(square, (0.5, 0.9), (0.55, 0.9)) == pytest.approx(0.05)  # level, beside the left edge
    assert segment_clearance(square, (0.5, 0.9), (0.6, 0.9)) is None  # touches the edge
    assert segment_clearance(square, (0.3, 0.3), (0.3, 0.3)) == pytest.approx(edge_distance(square, (0.3, 0.3)))
    assert segment_clearance(square, (0.7, 0.9), (0.7, 0.9)) is None  # a point in it
