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
        assert reasons(run)[1] == "presence in zone 'door' ended: measured outside the zone, then not detected"
        assert len(run.cases) == 1 and run.alerts == 1  # the alert and the case as before
    # the crossing is still counted as a crossing of the line, and only as that
    assert lined.lines == {"door": {"crossed_in": 0, "crossed_out": 1}}
    assert lined.entries()["line_out"] == 0
    # the same stored observations, phase by phase (each run has run IDs of its own, so the IDs themselves differ)
    assert [row["phase"] for row in plain.evidence] == [row["phase"] for row in lined.evidence] == [
        "entered", "ended", "entered"]


def walk(scene: Scene, track: int, points: list[tuple[int, float, float]]) -> Scene:
    return scene.path(track, points, width=0.2, height=0.7)


def test_a_walk_out_across_the_line_measured_clear_of_the_zone_is_still_a_departure_across_the_line(
        tmp_path: Path) -> None:
    """The positive control: standing in the zone, then walking out over the line and staying in view, clear of the
    zone for longer than the exit's share of the tolerance."""
    scene = walk(Scene("walk-out"), 1, [(0, 0.8, 0.9), (2000, 0.8, 0.9), (3000, 0.8, 0.45), (6000, 0.8, 0.45)])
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
    long_walk = walk(Scene("long"), 1, [(0, 0.8, 0.3), (1500, 0.8, 0.3), (2300, 0.8, 0.9), (5000, 0.8, 0.9)])
    run = run_scene(long_walk, tmp_path / "long", end_ms=5000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert run.lines["door"]["crossed_in"] == 1
    assert "began: crossed the line inward in view; edge margin 0.01" in reasons(run)[0]
    assert (run.entries()["seen_entering"], run.entries()["line_in"]) == (1, 1)
    short_walk = walk(Scene("short"), 1, [(0, 0.8, 0.5), (300, 0.8, 0.7), (5000, 0.8, 0.7)])
    run = run_scene(short_walk, tmp_path / "short", end_ms=5000, zones=[door(line=LINE_ON_THE_TOP_EDGE)])
    assert run.lines["door"]["crossed_in"] == 1  # the crossing, counted
    began = reasons(run)[0]
    assert "crossed the line inward" not in began and "(entry not confirmed)" in began, began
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
