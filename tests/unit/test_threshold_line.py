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
from pathlib import Path

import pytest

from doorway_runs import DOOR, Scene, door, run_scene
from sentinel.config import ConfigError, ZoneConfig, ZonesProblem, compose_zones, parse_config
from sentinel.incidents import entries
from sentinel.rules import zones as zone_rules
from sentinel.rules.line import Line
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
    assert case["seen_entering"] == 1 and case["seen_leaving"] == 1 and case["visits"] == {"at_least": 1, "at_most": 1}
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
    assert case["presences"] == 2 and case["seen_entering"] == 2 and case["visits"] == {"at_least": 2, "at_most": 2}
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
