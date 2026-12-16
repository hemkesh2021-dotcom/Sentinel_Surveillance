"""Beta.2 doorway batch, items 2 and 4: framing guidance and the calibration trail.

In the 640 x 480 trial the zone rule tested the bottom centre of a confirmed, detected person box, with one second of
dwell. The first boundary missed many of those foot points; the saved lower edge then moved by four pixels. Of 35
rounded samples, 34 lay within five pixels of the picture's bottom, and feet were often cut off. A sample is neither
a person nor a visit.

The synthetic equivalent below (no real run's data) reproduces the edge sensitivity with the rule's own geometry, and
pins what the guidance may say: counts and ages of measured samples, derived from the frame's real size; what to do
(aim lower, check the floor); and never that feet are visible, that a zone was moved, or that the rule was relaxed.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from sentinel import framing
from sentinel.config import ZoneConfig, parse_config
from sentinel.contracts import NormalizedBox, PixelFormat, TrackObservation, TrackStatus
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.rules.geometry import Anchor, anchor_point, contains
from sentinel.rules.zones import ZonePhase
from sentinel.runtime import EdgeCore

WIDTH, HEIGHT = 640, 480
# The trial's samples, as a synthetic equivalent: at x = 0.50, these y values with these multiplicities, and two
# points to the right of the zone.
SAMPLE_YS = {0.989: 1, 0.990: 1, 0.992: 1, 0.993: 5, 0.994: 15, 0.995: 9, 0.996: 1}
SAMPLES = [(0.50, y) for y, times in SAMPLE_YS.items() for _ in range(times)] + [(0.573, 0.994), (0.605, 0.994)]
LOWER_EDGES_PX = (476, 477, 478, 479, 480)
INSIDE_EXPECTED = (2, 8, 32, 33, 33)


def doorway(lower_px: int) -> list[list[float]]:
    b = round(lower_px / HEIGHT, 4)
    return [[0.447, 0.9208], [0.5578, 0.9167], [0.5484, b], [0.4359, b]]


def zone(lower_px: int, **fields: object) -> ZoneConfig:
    return ZoneConfig(zone_id="Doorway", polygon=doorway(lower_px), **fields)


def trail_of(points: list[tuple[float, float]], *, clock: FakeClock | None = None, every_s: float = 0.25,
             width: int = WIDTH, height: int = HEIGHT, box_height: float = 0.5) -> tuple[framing.FootTrail, FakeClock]:
    """A trail fed as the runtime feeds it: one confirmed, detected person a frame, the box's bottom centre at each
    point (a fresh track number each frame, so that the per-track rate keeps every one)."""
    clock = clock or FakeClock(utc=datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    trail = framing.FootTrail(clock)
    for number, (x, y) in enumerate(points):
        clock.advance(every_s)
        frame = stamper.stamp(native_width=width, native_height=height, pixel_format=PixelFormat.BGR, source_pts=None)
        box = NormalizedBox(x1=max(0.0, x - 0.05), y1=max(0.0, y - box_height), x2=min(1.0, x + 0.05), y2=y)
        trail.record(frame, [framing.Measured(track_id=number, box=box, confirmed=True, predicted=False, detected=True)])
    return trail, clock


# ---------------------------------------------------------------- the edge sensitivity, reproduced


def test_the_synthetic_set_is_the_trials_35_samples() -> None:
    assert len(SAMPLES) == 35
    near = [(x, y) for x, y in SAMPLES if (1 - y) * HEIGHT <= 5 + 1e-9]
    assert len(near) == 34  # within five pixels of the picture's bottom


@pytest.mark.parametrize("lower_px, expected", list(zip(LOWER_EDGES_PX, INSIDE_EXPECTED)))
def test_the_lower_edge_decides_by_pixels_with_the_rules_own_geometry(lower_px: int, expected: int) -> None:
    """The same 35 samples against the zone as its lower edge moves from 476 to 480 px: 2, 8, 32, 33 and 33 of them
    are inside, by the rule's own test and by the comparison the page shows, which is that test."""
    polygon = [tuple(point) for point in doorway(lower_px)]
    assert sum(contains(polygon, point) for point in SAMPLES) == expected
    trail, _ = trail_of(SAMPLES)
    [compared] = framing.compare(trail.samples(), [zone(lower_px)])
    assert (compared["zone_id"], compared["inside"], compared["of"]) == ("Doorway", expected, 35)


def test_a_box_cut_off_exactly_at_the_bottom_is_in_no_zone_under_the_foot_rule() -> None:
    """The current rule, unchanged: a box that reaches the picture's bottom edge has its bottom centre on that edge,
    which is outside every zone, also one drawn down to the edge and the whole view."""
    clipped = NormalizedBox(x1=0.45, y1=0.5, x2=0.55, y2=1.0)
    foot = anchor_point(clipped, Anchor.BOTTOM_CENTER)
    assert foot == (0.5, 1.0)
    for polygon in (doorway(480), [[0, 0], [1, 0], [1, 1], [0, 1]]):
        assert not contains([tuple(point) for point in polygon], foot)
    # and through the rule itself: three seconds of such a box in a zone drawn to the edge record nothing
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                           "zones": [{"zone_id": "Doorway", "polygon": doorway(480)}]})
    clock = FakeClock(utc=datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    core = EdgeCore(config, clock, None)
    seen = []
    for _ in range(45):
        clock.advance(1 / 15)
        frame = stamper.stamp(native_width=WIDTH, native_height=HEIGHT, pixel_format=PixelFormat.BGR, source_pts=None)
        person = TrackObservation.detected(frame, track_id=1, box=clipped, confidence=0.9, status=TrackStatus.CONFIRMED)
        seen += core.on_frame(frame, [person], stamper.current_stream).zones
    assert [o for o in seen if o.phase is ZonePhase.ENTERED] == []


# ---------------------------------------------------------------- the guidance


def test_samples_clustered_at_the_bottom_edge_are_said_with_their_count_age_and_what_to_do() -> None:
    trail, clock = trail_of(SAMPLES)
    clock.advance(3.0)
    guide = framing.guidance(trail.snapshot(), [zone(477)], video="fresh")
    assert guide["state"] == "ok" and guide["samples"] == 35
    assert (guide["frame"]["width"], guide["frame"]["height"]) == (WIDTH, HEIGHT)
    assert 2900 <= guide["newest_ms"] <= 3100 and guide["oldest_ms"] > guide["newest_ms"]
    edge = next(item for item in guide["warnings"] if item["kind"] == "edge")
    assert (edge["side"], edge["near"], edge["of"], edge["px"]) == ("bottom", 34, 35, 5)  # from the frame's own height
    text = " ".join(framing.guidance_lines(guide))
    assert "34 of 35" in text and "within 5 px of the picture's bottom edge" in text
    assert "aim the camera lower" in text and "floor" in text
    assert "35 measured foot points" in text and "newest 3 s ago" in text
    for never in ("feet are visible", "zone was moved", "accuracy", "people"):
        assert never not in text, never


def test_a_zone_that_decides_by_a_few_pixels_is_said_with_how_many_samples_would_change_sides() -> None:
    trail, _ = trail_of(SAMPLES)
    guide = framing.guidance(trail.snapshot(), [zone(477)], video="fresh")
    [sensitive] = [item for item in guide["warnings"] if item["kind"] == "sensitive"]
    assert sensitive["zone_id"] == "Doorway" and sensitive["inside"] == 8 and sensitive["of"] == 35
    # by the rule's own test on each sample moved by one and two source pixels in each direction
    polygon = [tuple(point) for point in doorway(477)]

    def flips(px: int) -> int:
        count = 0
        for x, y in SAMPLES:
            moved = [(x + dx * px / WIDTH, y + dy * px / HEIGHT) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
            count += any(contains(polygon, point) != contains(polygon, (x, y)) for point in moved if
                         0 <= point[0] <= 1 and 0 <= point[1] <= 1)
        return count

    assert (sensitive["flip_1px"], sensitive["flip_2px"]) == (flips(1), flips(2))
    assert sensitive["flip_2px"] >= 30
    text = " ".join(framing.guidance_lines(guide))
    assert f"{sensitive['flip_2px']} of 35" in text and "2 px" in text and "Doorway" in text
    # a zone well clear of where people stood is not called sensitive
    far = ZoneConfig(zone_id="Far", polygon=[[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]])
    calm = framing.guidance(trail.snapshot(), [far], video="fresh")
    assert not [item for item in calm["warnings"] if item["kind"] == "sensitive"]


def test_boxes_that_reach_the_bottom_edge_say_the_feet_may_be_cut_off_and_never_that_they_are_seen() -> None:
    points = [(0.5, 1.0)] * 9 + [(0.5, 0.95)] * 3  # nine boxes cut off at the bottom, three with room below
    trail, _ = trail_of(points)
    guide = framing.guidance(trail.snapshot(), [zone(480)], video="fresh")
    clipped = next(item for item in guide["warnings"] if item["kind"] == "clipped")
    assert (clipped["count"], clipped["of"]) == (9, 12)
    text = " ".join(framing.guidance_lines(guide))
    assert "9 of 12" in text and "may be below the picture" in text and "in no zone" in text
    assert "aim the camera lower" in text
    assert "feet are visible" not in text and "feet were seen" not in text


def test_limited_evidence_a_stale_feed_and_no_detections_are_each_said_as_such() -> None:
    clock = FakeClock(utc=datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc))
    empty = framing.guidance(framing.FootTrail(clock).snapshot(), [zone(477)], video="fresh")
    assert empty["state"] == "no_samples" and empty["warnings"] == []
    assert "No measured foot point yet" in " ".join(framing.guidance_lines(empty))

    few, _ = trail_of(SAMPLES[:5])
    limited = framing.guidance(few.snapshot(), [zone(477)], video="fresh")
    assert limited["state"] == "limited" and limited["samples"] == 5 and limited["warnings"] == []
    assert "Only 5 measured foot points" in " ".join(framing.guidance_lines(limited))

    trail, clock = trail_of(SAMPLES)
    stale = framing.guidance(trail.snapshot(), [zone(477)], video="stale")
    assert stale["state"] == "stale" and stale["samples"] == 35
    said = " ".join(framing.guidance_lines(stale))
    assert "video is not fresh" in said and "35 measured foot points" in said
    clock.advance(framing.KEEP_S + 1)  # and old samples are not kept as if they were recent
    assert trail.snapshot()["samples"] == []


# ---------------------------------------------------------------- the trail


def test_the_trail_keeps_measured_foot_points_only_bounded_and_resets_with_the_stream() -> None:
    clock = FakeClock(utc=datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    trail = framing.FootTrail(clock)
    box = NormalizedBox(x1=0.4, y1=0.3, x2=0.6, y2=0.9)

    def frame(width: int = WIDTH, dt: float = 0.25):
        clock.advance(dt)
        return stamper.stamp(native_width=width, native_height=HEIGHT, pixel_format=PixelFormat.BGR, source_pts=None)

    def person(**flags: bool) -> framing.Measured:
        return framing.Measured(track_id=1, **{"box": box, "confirmed": True, "predicted": False, "detected": True,
                                               **flags})

    trail.record(frame(), [person(predicted=True)])
    trail.record(frame(), [person(detected=False)])
    trail.record(frame(), [person(confirmed=False)])
    assert trail.snapshot()["samples"] == []  # a prediction, a missed track and a tentative one are not measurements
    trail.record(frame(), [person()])
    [sample] = trail.snapshot()["samples"]
    assert (sample["x"], sample["y"], sample["clipped"]) == (0.5, 0.9, False)
    assert set(sample) == {"x", "y", "clipped", "age_ms"}  # numbers only: no track, name or picture
    # one sample a track at most every SAMPLE_EVERY_MS
    clock.advance(0.01)
    trail.record(stamper.stamp(native_width=WIDTH, native_height=HEIGHT, pixel_format=PixelFormat.BGR,
                               source_pts=None), [person()])
    assert len(trail.snapshot()["samples"]) == 1
    # bounded
    for number in range(framing.SAMPLES_MAX + 50):
        # (many tracks within half a second, so that age drops none of them)
        trail.record(frame(dt=0.001), [framing.Measured(track_id=100 + number, box=box, confirmed=True,
                                                        predicted=False, detected=True)])
    assert len(trail.snapshot()["samples"]) == framing.SAMPLES_MAX
    # a reconnect starts again: positions from another stream epoch are not compared with this one's
    stamper.disconnect()
    stamper.connect()
    trail.record(frame(), [person()])
    after = trail.snapshot()
    assert len(after["samples"]) == 1 and after["resets"] == 1 and after["reset_why"] == "stream"
    # so does another picture size
    trail.record(frame(width=1280), [person()])
    assert len(trail.snapshot()["samples"]) == 1 and trail.snapshot()["reset_why"] == "frame_size"
    # and the operator's own word, when the camera was moved
    trail.reset("operator")
    assert trail.snapshot()["samples"] == [] and trail.snapshot()["reset_why"] == "operator"


def test_recording_a_sample_tests_no_geometry_and_the_comparison_is_made_from_a_copy(monkeypatch) -> None:
    """The runtime loop's part is a few assignments: nothing of the comparison runs there."""
    def never(*args: object, **kwargs: object) -> bool:
        raise AssertionError("geometry was tested while recording")

    monkeypatch.setattr(framing, "contains", never)
    trail, _ = trail_of(SAMPLES)
    snapshot = trail.snapshot()
    monkeypatch.undo()
    before = json.dumps(snapshot, sort_keys=True)
    framing.compare(snapshot["samples"], [zone(477)])
    framing.guidance(snapshot, [zone(477)], video="fresh")
    assert json.dumps(snapshot, sort_keys=True) == before  # readers change nothing of what they were given


def test_spatial_inclusion_is_stated_apart_from_dwell_predictions_and_schedules() -> None:
    """The comparison is where measured foot points lay against a polygon, nothing more: a disabled zone and one
    outside its schedule are compared the same way, and each says so."""
    trail, _ = trail_of(SAMPLES)
    scheduled = zone(478, schedule={"timezone": "UTC", "windows": [{"start": "01:00", "end": "02:00"}]})
    disabled = zone(478, enabled=False)
    for item in (scheduled, disabled):
        [compared] = framing.compare(trail.samples(), [item])
        assert compared["inside"] == 32 and compared["basis"] == "spatial_only"
    assert "accuracy" not in json.dumps(framing.compare(trail.samples(), [zone(478)]))
