"""Beta.2 doorway batch, item 5: a zone's optional threshold line (directional entry and exit).

Synthetic scenes on a fake clock (tests/support/doorway_runs.py): a person's foot point moves along scripted paths,
frame by frame, through the edge core's zone rules and the incident service. The zone is the doorway in the lower
right of the picture; its line is the left edge of that zone, from (0.6, 0.6) down to (0.6, 1.0), with the zone's
side named inside.

A crossing is confirmed only when one continuously measured, confirmed track was detected beyond the dead band on
both sides and its path met the segment. Everything else that puts a track on the other side is counted as a change
of side that was not confirmed, with why, and invents no entry and no exit. The line raises no alert of its own: the
zone's rule, its observations and its IDs are what they are without a line.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from doorway_runs import DOOR, Scene, door, run_scene
from sentinel.config import ConfigError, ZoneConfig, ZonesProblem, compose_zones, parse_config
from sentinel.incidents import entries
from sentinel.rules import zones as zone_rules
from sentinel.contracts import NormalizedBox, TrackKey
from sentinel.rules.line import CROSSED_IN, ENDPOINT, OVERLAP, UNCONFIRMED, Line, LineWatch
from sentinel.rules.zones import ZonePhase
from sentinel.zone_overlay import saved

LINE = {"a": [0.6, 0.6], "b": [0.6, 1.0], "inside": "left"}  # looking down the picture, the zone lies to the left hand


def lined(**line: object) -> list[dict]:
    return [door(line={**LINE, **line})]


def walk_in_and_out() -> Scene:
    """Walks in from the room through the line, stands in the doorway, walks back out and stays in view."""
    return Scene("in-and-out").path(1, [(0, 0.3, 0.8), (2000, 0.8, 0.8), (5000, 0.8, 0.8), (7000, 0.3, 0.8),
                                        (9500, 0.3, 0.8)])


def test_the_sides_are_those_of_the_picture_and_the_labels_lie_on_them() -> None:
    line = Line((0.6, 0.6), (0.6, 1.0), "left", 0.01)
    assert line.side((0.8, 0.8)) == "in" and line.side((0.3, 0.8)) == "out"
    assert line.side((0.605, 0.8)) is None and line.side((0.595, 0.7)) is None  # within the dead band: neither
    inside, outside = line.label_points()
    assert line.side(inside) == "in" and line.side(outside) == "out"
    swapped = Line((0.6, 0.6), (0.6, 1.0), "right", 0.01)
    assert swapped.side((0.8, 0.8)) == "out" and swapped.side((0.3, 0.8)) == "in"
    assert [swapped.side(point) for point in swapped.label_points()] == ["in", "out"]


def test_a_walk_in_and_a_walk_out_are_one_confirmed_crossing_each_way_and_one_alert(tmp_path: Path) -> None:
    run = run_scene(walk_in_and_out(), tmp_path, end_ms=9500, zones=lined())
    assert run.lines == {"door": {"crossed_in": 1, "crossed_out": 1}}
    entered, ended = (o for _, o in run.observations)
    assert (entered.phase, ended.phase) == (ZonePhase.ENTERED, ZonePhase.ENDED) and len(run.observations) == 2
    assert zone_rules.begin_facts(entered.reason).label == zone_rules.LINE_IN
    assert ended.reason == "presence in zone 'door' (crossed the line outward in view) ended: left the zone"
    assert zone_rules.line_exit(ended.reason) and zone_rules.end_cause(ended.reason) == zone_rules.OUTSIDE
    case = run.entries()
    [presence] = case["shown_all"]
    assert (presence["began"], presence["state"], presence["line_out"]) == (zone_rules.LINE_IN, entries.LEFT, True)
    assert case["seen_entering"] == 1 and case["seen_leaving"] == 1 and case["visits"] == {"at_least": 1, "undecided": 0}
    assert run.alerts == 1 and len(run.cases) == 1  # the line adds no alert, no case and no observation
    [page] = run.pages.values()
    assert "seen entering: crossed the line inward" in page and "then left across the line" in page


def test_the_same_observations_and_ids_come_from_the_zone_with_and_without_its_line(tmp_path: Path) -> None:
    """Legacy zones work as before, and a line changes nothing the rule counts: the same presences at the same
    moments, with and without it; a zone without a line keeps its revision, says nothing of a line, and counts none."""
    with_line = run_scene(walk_in_and_out(), tmp_path / "a", end_ms=9500, zones=lined())
    without = run_scene(walk_in_and_out(), tmp_path / "b", end_ms=9500)
    assert without.lines == {}
    assert [(ms, o.phase, o.duration_ms, o.first_source.frame_seq, o.last_source.frame_seq) for ms, o in with_line.observations] \
        == [(ms, o.phase, o.duration_ms, o.first_source.frame_seq, o.last_source.frame_seq) for ms, o in without.observations]
    plain = [o for _, o in without.observations]
    assert zone_rules.begin_facts(plain[0].reason).label == zone_rules.SEEN_ENTERING  # what the polygon alone measured
    assert plain[1].reason == "presence in zone 'door' ended: left the zone" and not zone_rules.line_exit(plain[1].reason)
    assert without.alerts == with_line.alerts == 1
    legacy = ZoneConfig(zone_id="door", polygon=DOOR)
    assert legacy.revision == "821dda24ddcb"  # as before lines existed (this zone's revision on 17a24f2)
    assert "line" not in legacy.dumped() and "line" not in saved([legacy])[0]
    assert ZoneConfig(zone_id="door", polygon=DOOR, line=LINE).revision != legacy.revision  # a line is part of the rule


def test_swapping_the_inside_reverses_the_direction(tmp_path: Path) -> None:
    """The same walk with the other side named inside: the first crossing is outward, the second inward."""
    first_leg = Scene("first-leg").path(1, [(0, 0.3, 0.8), (2000, 0.8, 0.8), (4500, 0.8, 0.8)])
    assert run_scene(first_leg, tmp_path / "a", end_ms=4500, zones=lined()).lines["door"] == {"crossed_in": 1, "crossed_out": 0}
    reversed_run = run_scene(first_leg, tmp_path / "b", end_ms=4500, zones=lined(inside="right"))
    assert reversed_run.lines["door"] == {"crossed_in": 0, "crossed_out": 1}
    # walking away from the side named inside is no entry by the line: the presence says what the polygon measured
    [entered] = [o for _, o in reversed_run.observations]
    assert zone_rules.begin_facts(entered.reason).label == zone_rules.SEEN_ENTERING
    both = run_scene(walk_in_and_out(), tmp_path / "c", end_ms=9500, zones=lined(inside="right"))
    assert both.lines["door"] == {"crossed_in": 1, "crossed_out": 1}


def test_jitter_on_the_line_crosses_nothing(tmp_path: Path) -> None:
    """A box that flickers across the line within its dead band, three seconds long: no crossing either way, and no
    change of side."""
    points = [(at, 0.595 if (at // 66) % 2 else 0.605, 0.8) for at in range(0, 3036, 66)]
    run = run_scene(Scene("jitter").path(1, points), tmp_path, end_ms=3000, zones=lined())
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0}}
    assert all(zone_rules.begin_facts(o.reason).label != zone_rules.LINE_IN for _, o in run.observations
               if o.phase is ZonePhase.ENTERED)


def test_hovering_over_the_line_and_going_back_is_no_crossing_and_going_through_afterwards_is_one(tmp_path: Path) -> None:
    scene = Scene("hover").path(1, [(0, 0.3, 0.8), (1500, 0.598, 0.8), (1800, 0.606, 0.8), (2100, 0.597, 0.8),
                                    (2400, 0.607, 0.8), (2700, 0.598, 0.8), (4000, 0.3, 0.8), (6000, 0.8, 0.8),
                                    (8000, 0.8, 0.8)])
    before = run_scene(scene, tmp_path / "a", end_ms=4000, zones=lined())
    assert before.lines == {"door": {"crossed_in": 0, "crossed_out": 0}}  # over the line and back, within the band
    after = run_scene(scene, tmp_path / "b", end_ms=8000, zones=lined())
    assert after.lines == {"door": {"crossed_in": 1, "crossed_out": 0}}


def test_walking_past_an_end_of_the_line_is_not_going_through_it(tmp_path: Path) -> None:
    """The line ends at y 0.8; the person walks into the zone below it, at y 0.9. They are on the inside afterwards,
    and nothing crossed the segment."""
    scene = Scene("past-the-end").path(1, [(0, 0.3, 0.9), (2000, 0.8, 0.9), (4500, 0.8, 0.9)])
    run = run_scene(scene, tmp_path, end_ms=4500, zones=lined(b=[0.6, 0.8]))
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0, "unconfirmed_endpoint": 1}}
    [entered] = [o for _, o in run.observations]
    assert zone_rules.begin_facts(entered.reason).label == zone_rules.SEEN_ENTERING  # the polygon's own measurement
    assert run.entries()["shown_all"][0]["began"] != zone_rules.LINE_IN


def test_a_track_lost_while_it_crosses_is_not_followed_across(tmp_path: Path) -> None:
    """Detected up to the line, missing for six frames, detected again on the inside under the same track number:
    the tracker joined the two; the line does not."""
    scene = (Scene("lost").path(1, [(0, 0.3, 0.8), (1500, 0.56, 0.8)])
             .path(1, [(1900, 0.66, 0.8), (2500, 0.8, 0.8), (5000, 0.8, 0.8)]))
    run = run_scene(scene, tmp_path, end_ms=5000, zones=lined())
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0, "unconfirmed_unmeasured": 1}}
    assert run.entries()["seen_entering"] in (0, 1) and run.entries()["shown_all"][0]["began"] != zone_rules.LINE_IN


def test_a_tentative_detection_on_the_way_breaks_the_crossing(tmp_path: Path) -> None:
    scene = (Scene("tentative").path(1, [(0, 0.3, 0.8), (1188, 0.597, 0.8)])
             .path(1, [(1188, 0.597, 0.8), (1254, 0.6135, 0.8)], status="tentative")
             .path(1, [(1254, 0.6135, 0.8), (2000, 0.8, 0.8), (4500, 0.8, 0.8)]))
    run = run_scene(scene, tmp_path, end_ms=4500, zones=lined())
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0, "unconfirmed_tentative": 1}}


def test_a_box_that_jumps_across_the_line_crossed_nothing(tmp_path: Path) -> None:
    scene = Scene("jump").stand(1, 0.3, 0.8, 0, 1518).stand(1, 0.8, 0.8, 1518, 4500)
    run = run_scene(scene, tmp_path, end_ms=4500, zones=lined())
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0, "unconfirmed_jump": 1}}
    assert run.entries()["shown_all"][0]["began"] != zone_rules.LINE_IN


def test_a_crossing_under_another_persons_box_is_not_confirmed(tmp_path: Path) -> None:
    """A second confirmed person stands on the line; the first walks through under their box. Whose box is whose is
    not certain there, and the tracker's numbers are not taken for it."""
    scene = (Scene("overlap").path(1, [(0, 0.3, 0.8), (2000, 0.8, 0.8), (4500, 0.8, 0.8)])
             .stand(2, 0.6, 0.8, 0, 4500))
    run = run_scene(scene, tmp_path, end_ms=4500, zones=lined())
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 0, "unconfirmed_overlap": 1}}


def test_two_people_who_walk_in_apart_are_two_crossings_and_two_visits(tmp_path: Path) -> None:
    scene = (Scene("two").path(1, [(0, 0.3, 0.72), (2000, 0.8, 0.72), (5000, 0.8, 0.72)])
             .path(2, [(500, 0.3, 0.98), (2500, 0.8, 0.98), (5000, 0.8, 0.98)]))
    run = run_scene(scene, tmp_path, end_ms=5000, zones=lined())
    assert run.lines == {"door": {"crossed_in": 2, "crossed_out": 0}}
    case = run.entries()
    assert case["presences"] == 2 and case["seen_entering"] == 2 and case["visits"] == {"at_least": 2, "undecided": 0}
    assert run.alerts == 1  # one case, one alert: the second presence joined it


def test_a_reconnect_with_a_person_inside_invents_no_crossing_and_the_walk_out_afterwards_is_one(tmp_path: Path) -> None:
    scene = (Scene("reset").path(1, [(0, 0.3, 0.8), (2000, 0.8, 0.8), (4000, 0.8, 0.8)]).reconnect(4000, 5000)
             .path(1, [(5000, 0.8, 0.8), (7000, 0.8, 0.8), (9000, 0.3, 0.8), (11500, 0.3, 0.8)]))
    run = run_scene(scene, tmp_path, end_ms=11500, zones=lined())
    assert run.lines == {"door": {"crossed_in": 1, "crossed_out": 1}}  # the walk in before it, the walk out after it
    first, second = run.entries()["shown_all"]
    assert first["began"] == zone_rules.LINE_IN and first["state"] == entries.DEPARTURE_UNKNOWN  # ended by the reconnect
    assert second["began"] == zone_rules.FIRST_SEEN_INSIDE and second["coverage"] == "reconnect"  # no entry invented
    assert (second["state"], second["line_out"]) == (entries.LEFT, True)


def test_the_whole_scene_shifting_at_once_is_a_jump_and_not_a_crossing(tmp_path: Path) -> None:
    """The camera is moved: every box is elsewhere on the next frame. A person who stood outside the line now stands
    inside it in the picture, and crossed nothing."""
    scene = (Scene("camera-moved").stand(1, 0.35, 0.8, 0, 2046).stand(1, 0.75, 0.8, 2046, 5000)
             .stand(2, 0.1, 0.5, 0, 2046).stand(2, 0.5, 0.5, 2046, 5000))
    run = run_scene(scene, tmp_path, end_ms=5000, zones=lined())
    assert run.lines["door"]["crossed_in"] == 0 and run.lines["door"]["unconfirmed_jump"] == 1


def test_stepping_out_over_the_line_and_back_within_the_tolerance_stays_one_presence_and_one_alert(tmp_path: Path) -> None:
    """Out across the line and in again within the gap tolerance: the line saw both crossings, the presence is one,
    and it is not said to have left."""
    scene = Scene("out-and-back").path(1, [(0, 0.3, 0.8), (1500, 0.63, 0.8), (3500, 0.63, 0.8), (3800, 0.57, 0.8),
                                           (4100, 0.63, 0.8), (7000, 0.63, 0.8)])
    run = run_scene(scene, tmp_path, end_ms=7000, zones=lined())
    assert run.lines == {"door": {"crossed_in": 2, "crossed_out": 1}}
    assert [o.phase for _, o in run.observations] == [ZonePhase.ENTERED] and run.alerts == 1
    assert run.entries()["shown_all"][0]["state"] == entries.PRESENT


def test_a_line_is_validated_composed_from_the_editor_and_written_only_when_there_is_one() -> None:
    def zone(**line: object) -> dict:
        return {"config_version": 1, "camera": {"id": "cam-1"}, "zones": [door(line={**LINE, **line})]}

    for bad, said in (({"b": [0.6, 0.605]}, "closer than 0.02"), ({"a": [1.2, 0.6]}, "less than or equal to 1"),
                      ({"dead_band": 0.3}, "dead_band"), ({"inside": "up"}, "inside"),
                      ({"b": [0.6, 0.63], "dead_band": 0.02}, "twice its dead band")):
        with pytest.raises(ConfigError) as refused:
            parse_config(zone(**bad))
        assert said in " ".join(refused.value.problems), (bad, refused.value.problems)
    base = parse_config(zone()).zones
    # untouched: the very same zone; the same line sent back changes nothing
    assert compose_zones(base, [{"zone_id": "door", "from": "door"}])[0] is base[0]
    assert compose_zones(base, [{"zone_id": "door", "from": "door", "line": dict(LINE)}])[0].revision == base[0].revision
    swapped = compose_zones(base, [{"zone_id": "door", "from": "door", "line": {**LINE, "inside": "right"}}])[0]
    assert swapped.line.inside == "right" and swapped.revision != base[0].revision and swapped.line.dead_band == 0.01
    removed = compose_zones(base, [{"zone_id": "door", "from": "door", "line": None}])[0]
    assert removed.line is None and "line" not in removed.dumped()
    assert removed.revision == ZoneConfig(zone_id="door", polygon=DOOR).revision
    added = compose_zones([removed], [{"zone_id": "door", "from": "door", "line": {"a": [0.61234567, 0.6], "b": [0.6, 1.0],
                                                                                "inside": "left"}}])[0]
    assert added.line.a == [0.6123, 0.6] and json.loads(json.dumps(added.dumped()))["line"]["inside"] == "left"
    for entry in ({"a": [0.6, 0.6]}, {"a": [0.6, 0.6], "b": [0.6, 1.0], "inside": "left", "dead_band": 0.5}, "left",
                  {"a": [0.6, "x"], "b": [0.6, 1.0], "inside": "left"}):
        with pytest.raises(ZonesProblem):
            compose_zones(base, [{"zone_id": "door", "from": "door", "line": entry}])
    shown = saved(base)[0]["line"]
    assert shown["inside"] == "left" and shown["inside_at"][0] > 0.6 > shown["outside_at"][0]


def test_the_page_says_where_a_zones_line_runs_and_what_it_counted_in_this_run(tmp_path: Path) -> None:
    from sentinel import status_page

    scene = (Scene("lost").path(1, [(0, 0.3, 0.8), (1500, 0.56, 0.8)])
             .path(1, [(1900, 0.66, 0.8), (2500, 0.8, 0.8), (5000, 0.8, 0.8)])
             .path(2, [(5000, 0.3, 0.72), (7000, 0.8, 0.72), (9000, 0.8, 0.72)]))
    run = run_scene(scene, tmp_path, end_ms=9000, zones=lined())
    assert run.lines == {"door": {"crossed_in": 1, "crossed_out": 0, "unconfirmed_unmeasured": 1}}
    zones = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": lined()}).zones
    view = {"state": "running", "zones": saved(zones), "lines": run.lines}
    markup = status_page._zones(view, {"occupancy": "occupied"}, {"enabled": True})
    text = " ".join(__import__("html").unescape(__import__("re").sub(r"<[^>]+>", " ", markup)).split())
    assert ("threshold line from (0.6, 0.6) to (0.6, 1.0), inside to the left of that direction (dead band 0.01): "
            "1 confirmed inward and 0 outward crossing in this run, as of the last report; 1 change of side not "
            "confirmed (1: a frame without a detection of the track)") in text
    assert 'data-line="{' in markup  # and the line itself, with where its words go, for the page's drawing
    # a zone without a line says nothing of one
    plain = {"state": "running", "zones": saved([ZoneConfig(zone_id="door", polygon=DOOR)])}
    assert "threshold line" not in status_page._zones(plain, {"occupancy": "empty"}, {"enabled": True})
    assert "data-line" not in status_page._zones(plain, {"occupancy": "empty"}, {"enabled": True})


# ---------------------------------------------------------------- findings of the read-only review of 17a24f2..fa1e672

ACROSS = Line((0.4, 0.5), (0.6, 0.5), "right", 0.01)  # from x = 0.4 to 0.6 at half height; the inside is below it
TRACK = TrackKey(camera_id="cam-1", boot_id="boot-a", run_id="run-1", stream_epoch=1, track_id=1)


def box_at(x: float, y: float) -> NormalizedBox:
    return NormalizedBox(x1=x - 0.05, y1=y - 0.3, x2=x + 0.05, y2=y)


def watched(points: list[tuple[float, float]], beside: dict[int, tuple[float, float]] | None = None) -> list:
    """Each point as one confirmed detection of one track, 100 ms apart; ``beside``: at that detection's index,
    where another confirmed person's foot point is. Returns what each detection amounted to at the line."""
    watch = LineWatch(ACROSS, 10**9)
    out = []
    for index, (x, y) in enumerate(points):
        others = [box_at(*beside[index])] if beside and index in beside else []
        event = watch.observe(TRACK, (x, y), box_at(x, y), index * 100_000_000, others)
        out.append(None if event is None else (event.kind, event.why))
    return out


def test_the_side_is_reached_through_the_segment_only_when_the_last_crossing_of_the_line_went_through_it() -> None:
    """A path that meets the segment twice inside the dead band (in, and out again) and then goes round the line's
    end reached the other side round the end. What counts is the path's last crossing of the line before it was
    measured beyond the band."""
    assert ACROSS.side((0.58, 0.47)) == "out" and ACROSS.side((0.62, 0.53)) == "in"
    assert ACROSS.side((0.58, 0.505)) is None and ACROSS.side((0.62, 0.495)) is None
    round_the_end = watched([(0.58, 0.47), (0.58, 0.505), (0.59, 0.495), (0.62, 0.495), (0.62, 0.53)])
    assert round_the_end == [None, None, None, None, (UNCONFIRMED, ENDPOINT)]
    # the controls: jitter across the segment inside the band and then through it is one crossing...
    assert watched([(0.5, 0.47), (0.5, 0.505), (0.5, 0.495), (0.5, 0.53)])[-1] == (CROSSED_IN, None)
    # ... through the segment, then sideways past its end inside the band, went through it ...
    assert watched([(0.58, 0.47), (0.58, 0.505), (0.62, 0.505), (0.62, 0.53)])[-1] == (CROSSED_IN, None)
    # ... and a detection exactly on the line is one crossing, through the segment or beside it
    assert watched([(0.5, 0.47), (0.5, 0.5), (0.5, 0.53)])[-1] == (CROSSED_IN, None)
    assert watched([(0.62, 0.47), (0.62, 0.5), (0.62, 0.53)])[-1] == (UNCONFIRMED, ENDPOINT)
    assert watched([(0.6, 0.47), (0.6, 0.53)])[-1] == (CROSSED_IN, None)  # through the segment's very end


def test_an_overlap_on_the_detection_a_crossing_starts_from_is_not_forgotten() -> None:
    """Whose box is whose is not certain on a detection that overlaps another person's. A crossing measured from
    such a detection is not confirmed, whether it is the track's first detection or the one it was armed on."""
    assert watched([(0.5, 0.45), (0.5, 0.47), (0.5, 0.52)], beside={1: (0.52, 0.47)})[-1] == (UNCONFIRMED, OVERLAP)
    assert watched([(0.5, 0.47), (0.5, 0.52)], beside={0: (0.52, 0.47)})[-1] == (UNCONFIRMED, OVERLAP)
    # the control: a clean detection on the same side afterwards is a clean start
    assert watched([(0.5, 0.45), (0.5, 0.46), (0.5, 0.47), (0.5, 0.52)], beside={1: (0.52, 0.46)})[-1] == (CROSSED_IN, None)


def test_a_presence_measured_in_the_zone_again_after_an_outward_crossing_did_not_leave_across_the_line(tmp_path: Path) -> None:
    """Out through the line in view; lost for a few frames; in the zone again (a return that is not confirmed) and
    there for five more seconds; then the track is lost. The presence did not end across the line."""
    scene = (Scene("back-in").stand(1, 0.8, 0.8, 0, 2500)
             .path(1, [(2500, 0.8, 0.8), (3500, 0.55, 0.8), (3700, 0.55, 0.8), (3840, 0.585, 0.8)])
             .path(1, [(3960, 0.615, 0.8), (4700, 0.8, 0.8), (9000, 0.8, 0.8)]))  # not detected while it crossed back
    run = run_scene(scene, tmp_path, end_ms=11500, zones=lined())
    assert run.lines == {"door": {"crossed_in": 0, "crossed_out": 1, "unconfirmed_unmeasured": 1}}
    [ended] = [o for _, o in run.observations if o.phase is ZonePhase.ENDED]
    assert "crossed the line" not in ended.reason and not zone_rules.line_exit(ended.reason), ended.reason
    case = run.entries()
    [presence] = case["shown_all"]
    assert presence["state"] == entries.DEPARTURE_UNKNOWN and not presence["line_out"]
    assert case["presences"] == 1 and case["seen_leaving"] == 0


INNER = {"a": [0.8, 0.6], "b": [0.8, 1.0], "inside": "left"}  # a line through the zone: its inside is x > 0.8


def test_a_line_through_the_zone_says_nothing_of_a_track_that_stays_in_the_zone(tmp_path: Path) -> None:
    """The line is where the operator drew it. A track that crosses it outward and stays in the polygon did not
    leave the zone; one that goes on out of the polygon, in view, did."""
    stays = Scene("stays").stand(1, 0.9, 0.8, 0, 2500).path(1, [(2500, 0.9, 0.8), (3300, 0.7, 0.8), (8000, 0.7, 0.8)])
    run = run_scene(stays, tmp_path / "stays", end_ms=10500, zones=[door(line=INNER)])
    assert run.lines["door"]["crossed_out"] == 1
    [ended] = [o for _, o in run.observations if o.phase is ZonePhase.ENDED]
    assert not zone_rules.line_exit(ended.reason), ended.reason
    [presence] = run.entries()["shown_all"]
    assert presence["state"] == entries.DEPARTURE_UNKNOWN and run.entries()["seen_leaving"] == 0
    leaves = Scene("leaves").stand(1, 0.9, 0.8, 0, 2500).path(1, [(2500, 0.9, 0.8), (4900, 0.3, 0.8), (7500, 0.3, 0.8)])
    run = run_scene(leaves, tmp_path / "leaves", end_ms=8000, zones=[door(line=INNER)])
    [ended] = [o for _, o in run.observations if o.phase is ZonePhase.ENDED]
    assert ended.reason == "presence in zone 'door' (crossed the line outward in view) ended: left the zone"
    assert run.entries()["shown_all"][0]["line_out"] and run.entries()["seen_leaving"] == 1


def test_a_new_track_in_the_zone_that_crosses_a_line_through_it_was_not_seen_entering_the_zone(tmp_path: Path) -> None:
    """One person stands in the zone on the outer side of a line drawn through it; their track is lost, and a new one
    is first seen where they stood and walks across the line. Nobody was seen entering the zone: the second presence
    may be the first person's, and the record must not say two visits."""
    scene = (Scene("inner").stand(1, 0.7, 0.8, 0, 3000)
             .path(2, [(4300, 0.7, 0.8), (5100, 0.9, 0.8), (8000, 0.9, 0.8)]))
    run = run_scene(scene, tmp_path, end_ms=8000, zones=[door(line=INNER)])
    case = run.entries()
    assert run.lines["door"]["crossed_in"] == 1  # the line was crossed, and is counted as crossed
    assert [presence["began"] for presence in case["shown_all"]] == [zone_rules.FIRST_SEEN_INSIDE] * 2
    assert case["seen_entering"] == 0 and case["visits"] == {"at_least": 1, "undecided": 1}


def test_a_line_drawn_before_the_zone_still_says_how_a_presence_began_and_ended(tmp_path: Path) -> None:
    """The control for the two above: a line a little outside the polygon, across the way in. The walker comes into
    the polygon from outside it after crossing the line, and is measured outside the polygon when they cross back."""
    before = {"a": [0.55, 0.6], "b": [0.55, 1.0], "inside": "left"}
    run = run_scene(walk_in_and_out(), tmp_path, end_ms=9500, zones=[door(line=before)])
    assert run.lines == {"door": {"crossed_in": 1, "crossed_out": 1}}
    [entered, ended] = [o for _, o in run.observations]
    assert zone_rules.begin_facts(entered.reason).label == zone_rules.LINE_IN
    assert ended.reason == "presence in zone 'door' (crossed the line outward in view) ended: left the zone"
    case = run.entries()
    assert (case["seen_entering"], case["seen_leaving"], case["visits"]) == (1, 1, {"at_least": 1, "undecided": 0})


# ------------------------------------------------------- finding 6 of the independent review of 17 December 2026

def test_a_track_first_seen_a_pixel_outside_the_zone_that_crosses_a_line_through_it_was_not_seen_entering(tmp_path: Path) -> None:
    """As the test before the last, but the new track's first detection lies one pixel outside the polygon (the zone's
    left edge is x = 0.6; the detection is at 383 of 640 px) and its next one is in it. One noisy detection a pixel
    outside the zone is no evidence that anyone came into it: the line's crossing is counted as a crossing, and the
    presence does not say "seen entering"."""
    scene = (Scene("inner-edge").stand(1, 0.7, 0.8, 0, 3000)
             .path(2, [(4290, 383 / 640, 0.8), (5500, 0.9, 0.8), (8000, 0.9, 0.8)]))
    run = run_scene(scene, tmp_path, end_ms=8000, zones=[door(line=INNER)])
    frames = [line for line in scene.lines(8000) if line.get("event") == "frame" and line["at_ms"] in (4290, 4356)]
    first, second = (next(p["box"] for p in frame["persons"] if p["track"] == 2) for frame in frames)
    assert 0.6 - 2 / 640 < (first[0] + first[2]) / 2 < 0.6 < (second[0] + second[2]) / 2  # a pixel outside, then inside
    case = run.entries()
    assert run.lines["door"]["crossed_in"] == 1  # the crossing of the line is counted, as a crossing
    second = case["shown_all"][1]
    assert second["began"] != zone_rules.LINE_IN, second
    assert case["seen_entering"] == 0 and case["visits"]["at_least"] == 1, case
    [page] = run.pages.values()
    assert "seen entering" not in page.split("how it ended")[1].split("A presence is one")[0], page
    assert "1 confirmed inward" in zones_text(run)


def zones_text(run, listed: list[dict] | None = None) -> str:
    """The zones panel's words for this run's line counts, as the page writes them."""
    from sentinel import status_page

    zones = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                          "zones": listed or [door(line=INNER)]}).zones
    markup = status_page._zones({"state": "running", "zones": saved(zones), "lines": run.lines}, {"occupancy": "occupied"},
                                {"enabled": True})
    return " ".join(__import__("html").unescape(__import__("re").sub(r"<[^>]+>", " ", markup)).split())


# ------------------------------------------------------- finding 5 of the independent review of 17 December 2026

def test_one_presence_that_holds_two_inward_crossings_is_never_stated_as_exactly_one_visit(tmp_path: Path) -> None:
    """The out-and-back scene above: in across the line, out across it and in again within the gap tolerance. The
    rule records one presence, as it must; the line counted two inward crossings in view. The case said "1 separate
    visit", exactly, with "at most 1": a number of presences is not a maximum of visits. It now states what was
    observed (one presence; what its record says of the line), the minimum that can be defended (at least one
    visit) and nothing more, and the line's own count of the run's crossings stands beside it under Zones."""
    scene = Scene("out-and-back").path(1, [(0, 0.3, 0.8), (1500, 0.63, 0.8), (3500, 0.63, 0.8), (3800, 0.57, 0.8),
                                           (4100, 0.63, 0.8), (7000, 0.63, 0.8)])
    run = run_scene(scene, tmp_path, end_ms=7000, zones=lined())
    assert run.lines == {"door": {"crossed_in": 2, "crossed_out": 1}}
    case = run.entries()
    assert case["presences"] == 1 and len(run.observations) == 1 and run.alerts == 1  # the raw record, as before
    assert case["visits"] == {"at_least": 1, "undecided": 0}, case["visits"]  # a minimum; no "at_most" at all
    assert (case["line_in"], case["line_out"]) == (1, 0)  # what this presence's own record says of the line
    [page] = run.pages.values()
    for shown in (run.overview, page):
        said = shown.split("A presence is one continuous stay")[0]  # (the note under the table explains the words)
        assert "at least 1 separate visit" in said, said
        assert re.search(r"(?<!at least )1 separate visit", said) is None, said
        assert re.search(r"at most \d+ separate visit", said) is None, said
        assert "across the line: 1 inward, 0 outward" in said, said
    assert "never as an exact number or a maximum" in page and "can be more than one visit" in page
    assert "2 confirmed inward and 1 outward crossings in this run" in zones_text(run, lined())
