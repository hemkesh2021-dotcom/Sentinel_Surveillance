"""The second independent review's doorway counterexamples (beta.2 fix13), as native tests on the scene harness.

The maintainer's appendix to the fix13 brief scripted eleven cases (no camera, footage or live database). Two groups
are here, with their positive controls; the others (a hidden neighbour, the 432 px edge) are kept, with what this build
says of them, in the private evidence until their repair:

- defect 1: one detection with the legs hidden, then no detection for longer than the gap tolerance. Without a line it
  was at least one visit; with a threshold line along the zone's edge the same detections made a departure "across
  the line" and at least two visits. A crossing of the line is a crossing; how a presence began or ended needs the
  polygon's own measured entry or departure, line or no line.
- defect 4: the same five-second stall with the runtime's steps going on (the tracks expire) and with a loop that froze
  (no step until the next frame) gave "video stalled" and "after video resumed" in one, "not detected" and "detected
  in the zone again after 5.1 s" in the other, while the coverage line showed the same 5,082 ms gap in both. A frame
  gap longer than the stall threshold ends the presences in both. A track that is lost while frames go on is not a
  stall (a covered lens still delivers frames).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import doorway_runs
from doorway_runs import INSIDE, Scene, door, run_scene
from sentinel.incidents import entries
from sentinel.rules import zones as zone_rules

LINE_ON_THE_TOP_EDGE = {"a": [0.6, 0.6], "b": [1.0, 0.6], "inside": "right"}  # the zone's upper edge; inside is below
HIDDEN_LEGS = [0.65, 0.2, 0.85, 0.55]  # the same person, the lower half of the box not detected: the foot point at y 0.55
STALLED = "no frame arrived after its last detection (video stalled)"
RESUMED = "first seen in the zone 0.0 s after video resumed (no entry observed)"


def reasons(run) -> list[str]:
    return [observation.reason for _, observation in run.observations]


def hidden_legs(tmp_path: Path, lined: bool):
    scene = (Scene("hidden-legs-" + ("line" if lined else "plain"))
             .see(1, INSIDE, 0, 3036).see(1, HIDDEN_LEGS, 3036, 3102).see(1, INSIDE, 4500, 7000))
    return run_scene(scene, tmp_path / scene.name, end_ms=7000,
                     zones=[door(line=LINE_ON_THE_TOP_EDGE) if lined else door()])


def test_one_detection_with_hidden_legs_is_one_visit_at_least_with_or_without_a_line(tmp_path: Path) -> None:
    plain, lined = hidden_legs(tmp_path, False), hidden_legs(tmp_path, True)
    for run in (plain, lined):
        case = run.entries()
        assert (case["presences"], case["visits"]) == (2, {"at_least": 1, "undecided": 1}), case["visits"]
        assert (case["seen_entering"], case["seen_leaving"]) == (0, 0)
        # beta.2 fix14: the one detection outside the zone is the same box with its lower half missing, and the end
        # says so (before: "measured outside the zone, then not detected"); the counts are as they were
        assert reasons(run)[1] == ("presence in zone 'door' ended: measured outside the zone only while its box "
                                   "showed less of the person, as with a part hidden")  # beta.2 fix15: rule 5's words
        assert len(run.cases) == 1 and run.alerts == 1  # the alert and the case as before
    # beta.2 fix14: no crossing either. The foot point of a box with its lower half missing is on the line's other
    # side without the person having moved (fix13 counted one outward crossing here, "and only as that")
    assert lined.lines == {"door": {"crossed_in": 0, "crossed_out": 0}}
    assert lined.entries()["line_out"] == 0
    # the same stored observations, phase by phase (each run has run IDs of its own, so the IDs themselves differ)
    assert [row["phase"] for row in plain.evidence] == [row["phase"] for row in lined.evidence] == [
        "entered", "ended", "entered"]


def walk(scene: Scene, track: int, points: list[tuple[int, float, float]], height: float = 0.7) -> Scene:
    return scene.path(track, points, width=0.2, height=height)


# beta.2 fix15: the positive controls below walk a box that the picture does not cut. With the 0.7 these tests used
# until then, the frame cuts the box at the top once its foot is above 0.7, and from there only its bottom moves:
# the detections of a walk up the picture and of a standing person whose legs are hidden little by little are then
# the same (the review of 20 December 2026, finding 2), and rule 5 states neither an exit nor an entry from them.
# The original scenes are kept with that corrected expectation (test_the_original_cut_walkers_are_not_judged...).
WHOLE = 0.4


def test_a_walk_out_across_the_line_measured_clear_of_the_zone_is_still_a_departure_across_the_line(
        tmp_path: Path) -> None:
    """The positive control: standing in the zone, then walking out over the line and staying in view, clear of the
    zone for longer than the exit's share of the tolerance."""
    scene = walk(Scene("walk-out"), 1, [(0, 0.8, 0.9), (2000, 0.8, 0.9), (3000, 0.8, 0.45), (6000, 0.8, 0.45)], WHOLE)
    run = run_scene(scene, tmp_path, end_ms=6000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 1}}
    assert reasons(run)[1] == "presence in zone 'door' (crossed the line outward in view) ended: left the zone"
    case = run.entries()
    assert (case["presences"], case["seen_leaving"], case["line_out"]) == (1, 1, 1)


def test_an_entry_across_the_line_needs_the_polygons_own_measured_entry_and_the_crossing_stays_a_crossing(
        tmp_path: Path) -> None:
    """Two walks in over the line. One was clear of the zone for 1.5 s before it: seen entering, across the line. The
    other was first detected 0.3 s before it reached the zone: the crossing is counted, the entry is not confirmed
    (before, one detection clear of the zone was enough for 'crossed the line inward')."""
    long_walk = walk(Scene("long"), 1, [(0, 0.8, 0.3), (1500, 0.8, 0.3), (2300, 0.8, 0.9), (5000, 0.8, 0.9)],
                     0.29)  # (the foot starts at 0.3: a box 0.29 tall is whole there)
    run = run_scene(long_walk, tmp_path / "long", end_ms=5000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert run.lines["door"]["crossed_in"] == 1
    assert "began: crossed the line inward in view; edge margin 0.01; step 2; rule 5" in reasons(run)[0]
    assert (run.entries()["seen_entering"], run.entries()["line_in"]) == (1, 1)
    short_walk = walk(Scene("short"), 1, [(0, 0.8, 0.5), (300, 0.8, 0.7), (5000, 0.8, 0.7)])
    run = run_scene(short_walk, tmp_path / "short", end_ms=5000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert run.lines["door"]["crossed_in"] == 1  # the crossing, counted
    began = reasons(run)[0]
    assert "crossed the line inward" not in began and "(entry not confirmed)" in began, began
    assert (run.entries()["seen_entering"], run.entries()["line_in"]) == (0, 0)


def test_the_original_cut_walkers_are_not_judged_as_a_walk_across_the_line(tmp_path: Path) -> None:
    """The two scenes above as they were scripted until beta.2 fix15 (a box 0.7 tall, cut by the picture's top while
    it crosses the line on the zone's top edge), kept as regressions with their corrected expectation: the presence,
    its case and its alert are as before; no exit, no entry and no crossing is stated from a box whose bottom alone
    moved, because a standing person whose legs are hidden or shown little by little gives the same detections."""
    out = walk(Scene("walk-out-cut"), 1, [(0, 0.8, 0.9), (2000, 0.8, 0.9), (3000, 0.8, 0.45), (6000, 0.8, 0.45)])
    run = run_scene(out, tmp_path / "out", end_ms=6000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert len(run.cases) == 1 and run.alerts == 1
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0}}  # was crossed_out 1
    assert reasons(run)[1] == ("presence in zone 'door' ended: measured outside the zone only while its box showed "
                               "less of the person, as with a part hidden")
    case = run.entries()
    assert (case["presences"], case["seen_leaving"], case["line_out"], case["visits"]["at_least"]) == (1, 0, 0, 1)
    into = walk(Scene("long-cut"), 1, [(0, 0.8, 0.3), (1500, 0.8, 0.3), (2300, 0.8, 0.9), (5000, 0.8, 0.9)])
    run = run_scene(into, tmp_path / "in", end_ms=5000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert len(run.cases) == 1 and run.alerts == 1
    assert run.lines["door"]["crossed_in"] == 1  # the line's own count, as before: a crossing is a crossing
    assert ("began: measured outside the zone before only while its box showed less of the person, as with a part "
            "hidden (entry not confirmed)") in reasons(run)[0]
    assert (run.entries()["seen_entering"], run.entries()["line_in"]) == (0, 0)


def stall_scene(name: str, after_startup: bool) -> tuple[Scene, int]:
    scene = Scene(name)
    if after_startup:  # the appendix's --after-startup variant: the person comes 2.2 s after the video started
        return scene.see(1, INSIDE, 2200, 13500).stall(5200, 10200), 13500
    return scene.see(1, INSIDE, 0, 11500).stall(3000, 8000), 11500


@pytest.mark.parametrize("after_startup", [False, True], ids=["original-timing", "after-startup"])
def test_a_stall_reads_the_same_whether_the_steps_went_on_or_the_loop_froze(tmp_path: Path, monkeypatch,
                                                                            after_startup: bool) -> None:
    scene, end_ms = stall_scene("frames-only-stopped", after_startup)
    ticking = run_scene(scene, tmp_path / "ticking", end_ms=end_ms)
    scene, end_ms = stall_scene("loop-frozen", after_startup)
    monkeypatch.setattr(doorway_runs, "TICK_MS", end_ms + 1)  # no step between the frames: the loop froze
    frozen = run_scene(scene, tmp_path / "frozen", end_ms=end_ms)
    for run in (ticking, frozen):
        said = reasons(run)
        assert said[1] == f"presence in zone 'door' ended: {STALLED}" and RESUMED in said[2], said
        coverage = run.snapshot["coverage"]
        assert (coverage["gaps_total"], coverage["gap_ms_total"]) == (1, 5082)
        case = run.entries()
        assert (case["presences"], case["visits"]) == (2, {"at_least": 1, "undecided": 1})
    assert reasons(frozen) == reasons(ticking)
    assert frozen.entries()["coverage_interrupted"] == ticking.entries()["coverage_interrupted"]
    assert [row["reason"] for row in frozen.evidence] == [row["reason"] for row in ticking.evidence]


def test_a_frame_gap_longer_than_the_stall_threshold_but_shorter_than_the_tolerance_ends_the_presence_either_way(
        tmp_path: Path, monkeypatch) -> None:
    """1.5 s without a frame, with a gap tolerance of 3 s: the steps that go on let the track expire after 1 s, and the
    presence ends as a stall; with no step in between, the resumed video ends it the same way."""
    zone = door(gap_tolerance_s=3.0)
    scene = Scene("short-stall").see(1, INSIDE, 0, 8000).stall(3000, 4500)
    ticking = run_scene(scene, tmp_path / "ticking", end_ms=8000, zones=[zone])
    monkeypatch.setattr(doorway_runs, "TICK_MS", 8001)
    frozen = run_scene(Scene("short-stall").see(1, INSIDE, 0, 8000).stall(3000, 4500), tmp_path / "frozen",
                       end_ms=8000, zones=[zone])
    assert reasons(ticking) == reasons(frozen)
    assert reasons(frozen)[1] == f"presence in zone 'door' ended: {STALLED}"


def test_a_lost_track_while_frames_go_on_is_not_a_stall(tmp_path: Path) -> None:
    """The control: the frames keep coming (a covered lens still delivers them) and the person is not detected for five
    seconds. The track expires as tracks do, and the person is first seen again; no interruption of the video, and
    nothing in the case says the video stalled (as before this build: this control is unchanged)."""
    scene = Scene("lost-track").see(1, INSIDE, 0, 3000).see(1, INSIDE, 8000, 11500)
    run = run_scene(scene, tmp_path, end_ms=11500)
    said = reasons(run)
    assert said[1] == "presence in zone 'door' ended: track expired (not detected for the track expiry period)"
    assert "began: first seen in the zone (no entry observed)" in said[2]
    assert "stalled" not in " ".join(said) and "resumed" not in " ".join(said)
    assert run.snapshot["coverage"]["gaps_total"] == 0


def test_a_measured_departure_stands_when_the_track_expires_before_the_tolerance_runs_out(tmp_path: Path) -> None:
    """The second review's defect 6 (the rule's notes said so, its code did not): with a gap tolerance of 3 s the track
    is measured clear of the zone for 1.58 s (more than half the tolerance), then lost at 3.9 s; it expires about a
    second later, before the tolerance (counted from its last detection in the zone, at 2.18 s) runs out."""
    scene = walk(Scene("out-then-lost"), 1, [(0, 0.8, 0.9), (2000, 0.8, 0.9), (2600, 0.3, 0.9), (3900, 0.3, 0.9)])
    run = run_scene(scene, tmp_path, end_ms=9000, zones=[door(gap_tolerance_s=3.0)])
    said = reasons(run)
    assert said[1] == "presence in zone 'door' ended: left the zone", said
    assert run.entries()["shown_all"][0]["state"] == entries.LEFT


# ---------------------------------------------------------------- defect 2: a neighbour who has just gone undetected
# Track 1 stands in the zone; a second person stands just outside it, overlapping it; the second person goes undetected
# and on the same frame track 1's box is where theirs was (a 0.2-wide box shifted 0.08: IoU 0.43, not a jump); it stays
# there 1.5 s, clear of the zone; the person in the zone is found again under a new number. Before: "left the zone" and
# at least two visits for one visitor. Whose box is whose was not certain: as when both are detected, that breaks it.
FIXED = [0.55, 0.2, 0.75, 0.9]  # the foot point (0.65, 0.9): in the zone
NEARBY = [0.47, 0.2, 0.67, 0.9]  # the foot point (0.57, 0.9): clear of the zone (0.03 outside it)


def neighbour_hidden(frames: int) -> Scene:
    scene = Scene(f"neighbour-hidden-{frames}").see(1, FIXED, 0, 3036).see(1, NEARBY, 3036, 4554).see(3, FIXED, 4752, 7300)
    if frames:
        scene.see(2, NEARBY, 3036 - frames * 66, 3036)
    return scene


@pytest.mark.parametrize("frames", [1, 12])
def test_a_box_over_a_neighbour_who_has_just_gone_undetected_is_not_a_measured_departure(tmp_path: Path,
                                                                                        frames: int) -> None:
    run = run_scene(neighbour_hidden(frames), tmp_path, end_ms=7300)
    said = reasons(run)
    assert said[1] == ("presence in zone 'door' ended: measured outside the zone, not followed without a break "
                       "(another person's box overlapped it)"), said
    case = run.entries()
    assert (case["presences"], case["visits"], case["seen_leaving"]) == (2, {"at_least": 1, "undecided": 1}, 0)
    assert len(run.cases) == 1 and run.alerts == 1  # the case and its alert as before; only what it says changed


@pytest.mark.parametrize("last_seen_ms, held", [(2970, True), (1700, False)],
                         ids=["just-gone-undetected", "dropped-by-the-tracker"])
def test_a_neighbour_counts_only_while_the_tracker_holds_it_whatever_the_zones_gap_tolerance(
        tmp_path: Path, last_seen_ms: int, held: bool) -> None:
    """A zone whose gap tolerance (2 s) is longer than the track expiry (1 s). The neighbour beside the zone was last
    detected one frame before track 1's box moved to where theirs was (the tracker still holds them, predicted), or
    1.3 s before it (the tracker has dropped them, though the zone's gap tolerance has not run out). As the rule
    decided when it first kept these boxes (f59be1e): the first is another person's box and no departure is measured;
    the second is no neighbour, and the departure is measured. Keeping the boxes more cheaply must not change either,
    at any gap tolerance: whether a neighbour the tracker has dropped should still count is a question of its own."""
    scene = (Scene(f"neighbour-last-seen-{last_seen_ms}").see(1, FIXED, 0, 3036).see(1, NEARBY, 3036, 6100)
             .see(2, NEARBY, 1000, last_seen_ms + 66))
    run = run_scene(scene, tmp_path, end_ms=6100, zones=[door(gap_tolerance_s=2.0)])
    [end] = [reason for reason in reasons(run) if " ended: " in reason]
    if held:
        assert end.endswith("ended: measured outside the zone, not followed without a break (another person's box "
                            "overlapped it)"), reasons(run)
    else:
        assert end.endswith("ended: left the zone"), reasons(run)
    assert run.entries()["seen_leaving"] == (0 if held else 1), reasons(run)


def test_a_clear_exit_beside_people_whose_boxes_never_lie_over_it_is_still_a_measured_departure(tmp_path: Path) -> None:
    """The controls: a person stays in the zone throughout, far from the one who leaves; a third person is detected
    briefly elsewhere and goes undetected just before the exit. Neither box lies over the leaver's: the departure
    stands, and the two presences in the zone at the same time are two visits."""
    scene = (walk(Scene("clear-exit-beside-others"), 2, [(0, 0.7, 0.9), (2000, 0.7, 0.9), (2600, 0.3, 0.9),
                                                         (6000, 0.3, 0.9)])
             .see(1, [0.85, 0.2, 0.95, 0.9], 0, 6000).see(4, [0.02, 0.2, 0.12, 0.6], 1500, 1980))
    run = run_scene(scene, tmp_path, end_ms=6000)
    ended = [reason for reason in reasons(run) if " ended: " in reason]
    assert ended == ["presence in zone 'door' ended: left the zone"], reasons(run)
    case = run.entries()
    assert (case["presences"], case["visits"]["at_least"], case["seen_leaving"]) == (2, 2, 1)


# ---------------------------------------------------------------- defect 3: the 432 px edge (PROPOSED: twice the margin)
# A person standing on the zone's lower edge (432 of 480 px), a pixel inside, then some pixels outside, 1.2 s each,
# twice. Before: 5 and 6 px read "left the zone" and "seen entering", at least 2. A departure or an entry now also needs
# a detection of the clear stretch beyond STEP_MARGINS (2) edge margins from the zone's edge: 0.02 of the picture, 9.6 px
# down a 480-line picture. An image-space value and calibration, proposed for evaluation: nothing on a floor was
# measured, and where a real excursion lies is for the device to say.
EDGE_ZONE = door(polygon=[[0.6, 0.6], [1.0, 0.6], [1.0, 0.9], [0.6, 0.9]])
NO_STEP_END = "ended: measured outside the zone's edge margin, but never beyond twice that margin"
STEP = zone_rules.STEP_MARGINS * zone_rules.EDGE_MARGIN


@pytest.mark.parametrize("row, beyond_twice", [(433, False), (436, False), (437, False), (438, False), (441, False),
                                               (442, True), (446, True)])
def test_a_person_standing_on_the_edge_a_few_pixels_outside_is_one_visit_at_least(tmp_path: Path, row: int,
                                                                                 beyond_twice: bool) -> None:
    """Rows 433 to 438 are the second review's (1 to 6 px beyond the edge) and 441 is 9 px: within twice the margin,
    one visit at least and nothing seen entering or leaving. Rows 442 and 446 (10 and 14 px) are beyond it and read
    as every row beyond the margin read before: the other side of the proposed value, kept visible."""
    scene = (Scene(f"edge-row-{row}").stand(1, 0.8, 431 / 480, 0, 1200).stand(1, 0.8, row / 480, 1200, 2400)
             .stand(1, 0.8, 431 / 480, 2400, 3600).stand(1, 0.8, row / 480, 3600, 6100))
    run = run_scene(scene, tmp_path, end_ms=6100, zones=[EDGE_ZONE])
    case = run.entries()
    assert len(run.cases) == 1 and run.alerts == 1 and case["presences"] == 2, reasons(run)
    if beyond_twice:
        assert (case["visits"], case["seen_entering"], case["seen_leaving"]) == ({"at_least": 2, "undecided": 0}, 1, 2)
        return
    assert (case["visits"], case["seen_entering"], case["seen_leaving"]) == ({"at_least": 1, "undecided": 1}, 0, 0), (
        reasons(run))
    if row >= 437:  # clear of the margin for long enough, but never beyond twice it
        assert NO_STEP_END in reasons(run)[1], reasons(run)
        assert reasons(run)[2].endswith("before, but never beyond twice that margin (entry not confirmed); "
                                        "edge margin 0.01; step 2; rule 5")


# The proposal challenged (fix13/repro/b3_challenge.py is the wider, private form). The steps below are scripted as
# TRUE steps: the person really goes out of the zone and comes back, twice (2 visits), walked in half a second and
# held 2 s. What the rule states depends on how far beyond the edge the step ends, and on nothing else.
STEP_ZONE = door(polygon=[[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]])  # room to move on every side


def true_steps(axis: str, box_height: float, beyond: float) -> tuple[Scene, int]:
    """In the zone 2 s (0.004 inside its edge), out 2 s (``beyond`` from the edge), in 2 s, out 3 s; half a second a move."""
    at = (lambda v: (0.5, v)) if axis == "vertical" else (lambda v: (v, 0.5))
    inside, outside, points, t = 0.7 - 0.004, 0.7 + beyond, [], 0
    for position, hold in ((inside, 2000), (outside, 2000), (inside, 2000), (outside, 3000)):
        points += [(t, *at(position)), (t + hold, *at(position))]
        t += hold + 500
    return Scene(f"true-steps-{axis}-{box_height}-{beyond}").path(1, points, width=0.1, height=box_height), t - 500


@pytest.mark.parametrize("axis", ["vertical", "sideways"])
@pytest.mark.parametrize("box_height", [0.2, 0.5])
@pytest.mark.parametrize("margins, decided", [(1.2, False), (1.8, False), (2.2, True), (3.0, True), (6.0, True)])
def test_a_true_step_is_a_measured_departure_when_it_ends_beyond_twice_the_margin(
        tmp_path: Path, axis: str, box_height: float, margins: float, decided: bool) -> None:
    """The proposal's cost, stated: a TRUE step that ends between one and two margins beyond the edge is no longer
    stated as a departure (before, it read "left the zone" and at least 2, and so did a standing person's 5 px). Its
    visits stay undecided: at least 1, never a false 2, and the case and its alert are as before. A step that ends
    beyond twice the margin is measured, out and back in, as before: on both axes, and whatever the box's size."""
    scene, end_ms = true_steps(axis, box_height, margins * zone_rules.EDGE_MARGIN)
    run = run_scene(scene, tmp_path, end_ms=end_ms, zones=[STEP_ZONE])
    case = run.entries()
    assert len(run.cases) == 1 and run.alerts == 1 and case["presences"] == 2, reasons(run)
    if decided:
        assert case["visits"] == {"at_least": 2, "undecided": 0} and case["seen_leaving"] == 2, reasons(run)
        assert case["seen_entering"] == 1, reasons(run)
    else:
        assert case["visits"] == {"at_least": 1, "undecided": 1}, reasons(run)
        assert (case["seen_leaving"], case["seen_entering"]) == (0, 0) and NO_STEP_END in reasons(run)[1], reasons(run)


# The trial's small zone (tests/unit/test_demo_runtime.py's DOORWAY) and a person half the picture tall standing in it.
SMALL_ZONE = door(polygon=[[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], [0.41, 0.967]])


@pytest.mark.parametrize("walked_ms", [0, 1000], ids=["one-frame", "walked-in-a-second"])
@pytest.mark.parametrize("up, left", [(0.045, False), (0.085, True)])
def test_the_same_move_out_reads_the_same_whether_one_frame_carried_it_or_a_walk_was_sampled(
        tmp_path: Path, walked_ms: int, up: float, left: bool) -> None:
    """A move up out of the small zone, from one detection to the next or walked in a second (about 15 detections),
    then 3 s in view. The move the runtime's tests make (0.085 of the picture: 0.057 beyond the edge) is a measured
    departure either way, as before; one that ends 0.017 beyond the edge, between one and two margins, is none either
    way. (A form of this proposal that measured a step from the presence's latest detection in the zone read one move
    as "left" in one frame and as no departure when walked: a reading must not depend on how often a move is
    sampled.)"""
    scene = Scene(f"move-{up}-{walked_ms}")
    if walked_ms:
        scene.path(1, [(0, 0.45, 0.935), (3000, 0.45, 0.935), (3000 + walked_ms, 0.45, 0.935 - up),
                       (6000 + walked_ms, 0.45, 0.935 - up)], width=0.0625, height=0.5)
    else:
        scene.stand(1, 0.45, 0.935, 0, 3000, width=0.0625, height=0.5)
        scene.stand(1, 0.45, 0.935 - up, 3000, 6000, width=0.0625, height=0.5)
    run = run_scene(scene, tmp_path, end_ms=6000 + walked_ms, zones=[SMALL_ZONE])
    case = run.entries()
    assert len(run.cases) == 1 and run.alerts == 1 and case["visits"]["at_least"] == 1, reasons(run)
    assert case["seen_leaving"] == (1 if left else 0), reasons(run)
    assert reasons(run)[-1].endswith("ended: left the zone" if left else NO_STEP_END), reasons(run)


LOW_ZONE = door(polygon=[[0.3, 0.5], [0.7, 0.5], [0.7, 0.9], [0.3, 0.9]])  # its lower edge 0.1 from the picture's bottom
EXITS = [("room-down", STEP_ZONE, (0.5, 0.5), (0.5, 0.95)), ("room-left", STEP_ZONE, (0.5, 0.5), (0.08, 0.5)),
         ("room-right", STEP_ZONE, (0.5, 0.5), (0.92, 0.5)), ("border-down", LOW_ZONE, (0.5, 0.75), (0.5, 1.0))]


@pytest.mark.parametrize("box_height", [0.2, 0.35, 0.5, 0.7])
@pytest.mark.parametrize("name, zone, centre, outside", EXITS, ids=[exit[0] for exit in EXITS])
@pytest.mark.parametrize("seconds", [1, 3])
def test_clear_exits_are_measured_at_every_box_size_also_across_an_edge_near_the_pictures_border(
        tmp_path: Path, box_height: float, name: str, zone: dict, centre: tuple[float, float],
        outside: tuple[float, float], seconds: int) -> None:
    """The positives: from the middle of a zone out across an edge in 1 s or in 3 s, then 3 s in view, for boxes from
    0.2 to 0.7 of the picture tall: "left the zone", one visit, as before. Also across an edge only 0.1 from the
    picture's bottom, where a tall box cannot go far in view (a share of the box's height instead of the margin,
    evaluated and not taken, read that walk as no departure for a box 0.7 tall)."""
    walk = seconds * 1000
    scene = Scene(f"exit-{name}-{box_height}-{seconds}").path(
        1, [(0, *centre), (3000, *centre), (3000 + walk, *outside), (6000 + walk, *outside)], width=0.12,
        height=box_height)
    run = run_scene(scene, tmp_path, end_ms=6000 + walk, zones=[zone])
    case = run.entries()
    assert (case["seen_leaving"], case["visits"]) == (1, {"at_least": 1, "undecided": 0}), reasons(run)
    assert reasons(run)[-1].endswith("ended: left the zone"), reasons(run)


WALK_ZONE = door(polygon=[[0.3, 0.5], [0.7, 0.5], [0.7, 0.9], [0.3, 0.9]])
OUTSIDE_POINTS = {"down": (0.5, 0.98), "up": (0.5, 0.3), "left": (0.1, 0.75), "right": (0.9, 0.75)}


@pytest.mark.parametrize("frame_ms", [33, 66, 100])
@pytest.mark.parametrize("side", sorted(OUTSIDE_POINTS))
def test_walks_out_and_in_across_every_edge_are_still_seen_at_several_frame_rates(tmp_path: Path, monkeypatch,
                                                                              frame_ms: int, side: str) -> None:
    """The controls: a person walks from the middle of the zone out across one edge in 1 s and stays in view, or in
    across it; at 33, 66 and 100 ms a frame. (At 200 ms a frame, and for faster walks, the jump bound states some of
    these as jumps: entry 23, a finding not changed here.)"""
    monkeypatch.setattr(doorway_runs, "FRAME_MS", frame_ms)
    x, y = OUTSIDE_POINTS[side]
    out = Scene(f"out-{side}").path(1, [(0, 0.5, 0.75), (3000, 0.5, 0.75), (4000, x, y), (7000, x, y)], width=0.12,
                                    height=0.35)
    run = run_scene(out, tmp_path / "out", end_ms=7000, zones=[WALK_ZONE])
    assert run.entries()["seen_leaving"] == 1, reasons(run)
    walk_in = Scene(f"in-{side}").path(1, [(0, x, y), (2000, x, y), (3000, 0.5, 0.75), (6000, 0.5, 0.75)], width=0.12,
                                       height=0.35)
    run = run_scene(walk_in, tmp_path / "in", end_ms=6000, zones=[WALK_ZONE])
    assert run.entries()["seen_entering"] == 1, reasons(run)


@pytest.mark.parametrize("size", [(640, 480), (1280, 720)])
@pytest.mark.parametrize("pixels", [1, 3, 5, 7, 9])
def test_standing_jitter_beside_the_lower_edge_is_never_a_second_visit(tmp_path: Path, size: tuple[int, int],
                                                                      pixels: int) -> None:
    width, height = size
    edge = 0.9 * height
    scene = Scene(f"jitter-{pixels}", width=width, height=height)
    for start in range(0, 7200, 2400):
        scene.stand(1, 0.5, (edge - 1) / height, start, start + 1200, width=0.08, height=0.2)
        scene.stand(1, 0.5, (edge + pixels) / height, start + 1200, start + 2400, width=0.08, height=0.2)
    run = run_scene(scene, tmp_path, end_ms=7200, zones=[WALK_ZONE])
    assert run.entries()["visits"]["at_least"] == 1, reasons(run)
