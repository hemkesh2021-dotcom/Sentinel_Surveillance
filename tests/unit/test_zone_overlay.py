"""The live view's zone diagnostic (zone_overlay; opt-in --zone-overlay): the rule's own decisions, drawn into the
picture of the same frame, in that picture's pixels, and the holds a person made, kept to be read later. Synthetic
frames and tracks; no camera, no model. The drawer itself (cv2) is checked only where OpenCV is installed."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sentinel.config import parse_config
from sentinel.contracts import FrameRef, NormalizedBox, PixelFormat, TrackObservation, TrackStatus
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.media.jpeg import EncodeError
from sentinel.rules.geometry import Anchor, anchor_point, contains
from sentinel.rules.zones import (
    COUNTING,
    DECISIONS,
    ENTERED,
    GAP,
    INSIDE,
    NOT_CONFIRMED,
    NOT_NEW,
    OUTSIDE,
    RESET,
    STARTED,
    ZoneDecision,
    ZoneRule,
)
from sentinel.runtime import EdgeCore
from sentinel.zone_overlay import (
    CHAR_PX,
    CYAN,
    GREEN,
    HOLDS_KEPT,
    MAX_LINES,
    RED,
    FrameOverlay,
    ZoneOverlay,
    describe,
    pixel,
    plan,
)

# The rehearsal's doorway zone (beta.2 r10, Run B), as configured: a small area near the bottom of the picture.
DOORWAY = [[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], [0.41, 0.967]]
CONFIG = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                       "zones": [{"zone_id": "Doorway", "rule": "restricted", "polygon": DOORWAY,
                                  "min_duration_s": 1.0}]})
ZONE = CONFIG.zones[0]
RUNNER = Path(__file__).resolve().parents[2] / "benchmarks/runner"


def box_at(x: float, y: float, width: float = 0.06, height: float = 0.5) -> NormalizedBox:
    """A person's box whose bottom centre (the zone rule's foot point) is (x, y)."""
    return NormalizedBox(x1=x - width / 2, y1=max(0.0, y - height), x2=x + width / 2, y2=y)


def frames(width: int = 640, height: int = 480, dt: float = 0.05):
    clock = FakeClock()
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()

    def next_frame() -> FrameRef:
        clock.advance(dt)
        return stamper.stamp(native_width=width, native_height=height, pixel_format=PixelFormat.BGR)

    return clock, stamper, next_frame


def decide(rule: ZoneRule, frame: FrameRef, stamper: FrameStamper, clock: FakeClock, box: NormalizedBox | None,
           status: TrackStatus = TrackStatus.CONFIRMED, track_id: int = 3) -> list[ZoneDecision]:
    trace: list[ZoneDecision] = []
    tracks = [] if box is None else [TrackObservation.detected(frame, track_id=track_id, box=box, confidence=0.81,
                                                               status=status)]
    rule.evaluate(tracks, stamper.current_stream, clock.mono(), trace)
    return trace


def overlay_of(frame: FrameRef, decisions, *, cut: int = 0, detector: str | None = None, recent=(),
               holds=()) -> FrameOverlay:
    return FrameOverlay(frame, "fresh", "occupied", detector, tuple(decisions), cut, tuple(recent), tuple(holds))


def standing(walk, fps: float = 20.0, zones=CONFIG):
    """The real core (EdgeCore with the zone trace) on a person at the foot points ``walk`` gives, one per frame
    (None: not detected), and the diagnostic's record of every step, as the runtime makes it."""
    clock = FakeClock()
    stamper = FrameStamper("cam-1", clock)
    stream = stamper.connect()
    core = EdgeCore(zones, clock, None, zone_trace=True)
    overlay = ZoneOverlay(zones.zones, draw=lambda image, drawing: image)
    last = None
    for index, foot in enumerate(walk):
        frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
        clock.advance(0.03)  # the step runs 30 ms after its frame arrived
        persons = [] if foot is None else [TrackObservation.detected(frame, track_id=3, box=box_at(*foot),
                                                                     confidence=0.8, status=TrackStatus.CONFIRMED)]
        output = core.on_frame(frame, persons, stream)
        overlay.record(output.zone_frame, output.zone_trace, video=output.state.video.value,
                       occupancy=output.state.occupancy.value, detector=output.state.detector.value)
        clock.advance(1 / fps - 0.03)
        last = frame
    return overlay, last


def line_of(lines, start: str) -> str:
    [found] = [line for line in lines if line.startswith(start)]
    return found


# ---------------------------------------------------------------- the picture's pixels


@pytest.mark.parametrize(("native", "shown"), [((640, 480), (640, 480)), ((640, 360), (640, 360)),
                                               ((704, 576), (586, 480)), ((2304, 1296), (640, 360))])
def test_the_foot_drawn_lies_in_the_zone_drawn_exactly_when_the_rule_says_in(native, shown) -> None:
    """The plan maps the zone, the box and the foot point with one mapping, fraction x picture size: a foot the rule
    found inside is drawn inside the drawn zone, and one it found outside is drawn outside (feet more than a pixel
    from an edge), whatever the native size and the size shown."""
    width, height = shown
    clock, stamper, next_frame = frames(*native)
    rng = random.Random(11)
    checked = {True: 0, False: 0}
    for _ in range(600):
        x, y = rng.uniform(0.38, 0.52), rng.uniform(0.88, 0.999)
        frame = next_frame()
        [decision] = decide(ZoneRule(ZONE), frame, stamper, clock, box_at(x, y))
        drawing = plan(overlay_of(frame, [decision]), CONFIG.zones, width, height)
        zone = drawing.zones[0][1]
        assert zone == tuple(pixel(px, py, width, height) for px, py in ZONE.points)
        assert drawing.boxes[0][:2] == (pixel(x - 0.03, y - 0.5, width, height), pixel(x + 0.03, y, width, height))
        at = drawing.points[0][0]
        centre = (at[0] + 0.5, at[1] + 0.5)
        if any(contains(zone, (centre[0] + dx, centre[1] + dy)) != contains(zone, centre)
               for dx in (-1.5, 1.5) for dy in (-1.5, 1.5)):
            continue  # within a pixel or so of an edge
        assert contains(zone, centre) == decision.inside, (x, y, at)
        checked[decision.inside] += 1
    assert checked[True] > 20 and checked[False] > 200


def test_pixels_are_the_whole_picture_and_a_clipped_box_bottom_is_its_last_row() -> None:
    assert pixel(0.0, 0.0, 640, 360) == (0, 0)
    assert pixel(1.0, 1.0, 640, 360) == (639, 359)  # a box cut off by the picture's bottom edge: its foot is drawn there
    assert pixel(0.45, 0.935, 640, 480) == (288, 448)
    assert pixel(0.45, 0.935, 640, 360) == (288, 336)


# ---------------------------------------------------------------- the rule's own decisions


def test_outside_and_three_seconds_inside_with_the_rule_s_own_foot_point() -> None:
    """The doorway regressions as the diagnostic shows them: a box ending below the zone is OUTSIDE on every frame and
    nothing is recorded; standing on the tiles for 3 s counts up to the zone's minimum time and enters once."""
    clock, stamper, next_frame = frames()
    below = ZoneRule(ZONE)
    for _ in range(60):  # 3 s at 20 fps, the box's bottom at y = 0.98 (under the zone's lowest corner, 0.967)
        frame = next_frame()
        [decision] = decide(below, frame, stamper, clock, box_at(0.45, 0.98))
        assert decision.label == OUTSIDE and decision.inside is False
        assert decision.anchor == anchor_point(box_at(0.45, 0.98), Anchor.BOTTOM_CENTER) == pytest.approx((0.45, 0.98))
        assert decision.frame_seq == frame.frame_seq and decision.presence_ms is None
    on_tiles = ZoneRule(ZONE)
    labels = []
    for index in range(60):
        frame = next_frame()
        [decision] = decide(on_tiles, frame, stamper, clock, box_at(0.45, 0.935),
                            TrackStatus.TENTATIVE if index == 0 else TrackStatus.CONFIRMED)
        labels.append(decision.label)
        if index == 0:
            assert decision.label == NOT_CONFIRMED and decision.inside is True  # in the zone, not yet counted
        if decision.label == ENTERED:
            assert decision.presence_ms == 1000
    assert labels[1] == STARTED and set(labels[2:21]) == {COUNTING}
    assert labels[21] == ENTERED and set(labels[22:]) == {INSIDE}


def test_an_interruption_during_the_dwell_keeps_it_or_resets_it_and_says_which() -> None:
    """The person is not detected for 0.5 s (under the 1.0 s gap tolerance): the dwell is kept and goes on counting.
    For 1.25 s: it is RESET (gap), and the next detection in the zone starts again."""
    clock, stamper, next_frame = frames()
    rule = ZoneRule(ZONE)
    trace = []
    for index in range(30):  # in the zone for 0.5 s, unseen for 0.5 s, back
        frame = next_frame()
        detected = not 10 <= index < 20
        tracks = [TrackObservation.detected(frame, track_id=3, box=box_at(0.45, 0.935), confidence=0.81,
                                            status=TrackStatus.CONFIRMED)] if detected else []
        if detected:
            last = tracks[0]
        step: list[ZoneDecision] = []
        # an undetected frame still has the track current (the track table keeps it for its expiry): repeated
        rule.evaluate(tracks or [last], stamper.current_stream, clock.mono(), step)
        trace.append((index, [d.label for d in step], step[-1].unseen_ms))
    assert [labels for index, labels, _ in trace if 10 <= index < 20] == [[NOT_NEW]] * 10
    assert trace[19][2] == 500  # 0.5 s unseen, of 1.0 s
    assert trace[20][1] == [ENTERED]  # back: the same presence, 1.0 s since it began
    rule = ZoneRule(ZONE)
    labels = []
    for index in range(50):  # in the zone for 0.5 s, unseen for 1.25 s, back
        frame = next_frame()
        detected = not 10 <= index < 35
        tracks = [TrackObservation.detected(frame, track_id=3, box=box_at(0.45, 0.935), confidence=0.81,
                                            status=TrackStatus.CONFIRMED)] if detected else []
        if detected:
            last = tracks[0]
        step = []
        rule.evaluate(tracks or [last], stamper.current_stream, clock.mono(), step)
        labels.append(step)
    [reset] = [d for step in labels for d in step if d.label == RESET]
    assert reset.why == GAP and reset.presence_ms == 450 and reset.unseen_ms == 1050
    assert [d.label for d in labels[35]] == [STARTED]  # the dwell starts again on the return


def test_with_or_without_a_trace_the_rule_decides_the_same() -> None:
    """Randomized sequences (in, out, unseen, tentative, gaps, a reconnect): identical observations either way."""
    rng = random.Random(5)
    for _ in range(40):
        clock, stamper, next_frame = frames()
        plain, traced = ZoneRule(ZONE), ZoneRule(ZONE)
        out_plain, out_traced = [], []
        for _ in range(120):
            if rng.random() < 0.01:
                stamper.connect()
            frame = next_frame()
            if rng.random() < 0.05:
                clock.advance(rng.uniform(0.2, 1.5))
            roll = rng.random()
            box = (box_at(0.45, 0.935) if roll < 0.55 else box_at(0.45, 0.98) if roll < 0.75 else None)
            status = TrackStatus.TENTATIVE if rng.random() < 0.1 else TrackStatus.CONFIRMED
            tracks = [] if box is None else [TrackObservation.detected(frame, track_id=rng.choice((3, 3, 4)), box=box,
                                                                       confidence=0.8, status=status)]
            out_plain += plain.evaluate(tracks, stamper.current_stream, clock.mono())
            out_traced += traced.evaluate(tracks, stamper.current_stream, clock.mono(), [])
        assert out_plain == out_traced


# ---------------------------------------------------------------- one frame's picture


def test_only_this_frame_s_detections_are_drawn_and_the_text_names_frame_size_and_saved_polygon() -> None:
    clock, stamper, next_frame = frames(2304, 1296)
    rule = ZoneRule(ZONE)
    earlier = next_frame()
    decide(rule, earlier, stamper, clock, box_at(0.45, 0.935))
    now = next_frame()
    here = decide(rule, now, stamper, clock, box_at(0.47, 0.94), track_id=3)
    stale = ZoneDecision("Doorway", here[0].track, NOT_NEW, frame_seq=earlier.frame_seq, confirmed=True)  # older
    drawing = plan(overlay_of(now, [stale, *here]), CONFIG.zones, 640, 360)
    assert drawing.points == ((pixel(0.47, 0.94, 640, 360), GREEN),)  # one foot point: this frame's, counting
    assert len(drawing.boxes) == 1 and drawing.zones[0][0] == "Doorway"
    lines = drawing.lines
    assert lines[0].endswith(f"frame {now.stream_epoch}-{now.frame_seq}  2304x1296, shown 640x360")
    assert lines[1] == "zone Doorway: (0.427,0.913) (0.480,0.900) (0.479,0.955) (0.410,0.967) min 1s gap 1s"
    assert lines[2] == "video fresh, occupancy occupied"
    assert lines[3] == "#3 C 0.81 foot (0.470,0.940) IN Doorway: dwell 0.05 of 1.00 s"  # this frame's detection first
    assert lines[4].startswith("#3 C not detected on this frame")
    empty = plan(overlay_of(now, []), CONFIG.zones, 640, 480)
    assert empty.points == () and empty.lines[2].endswith("; no person box on this frame")
    assert "shown" not in plan(overlay_of(now, []), CONFIG.zones, 2304, 1296).lines[0]
    failed = plan(overlay_of(now, [], detector="unavailable"), CONFIG.zones, 640, 480)
    assert failed.lines[2] == "video fresh, occupancy occupied; detector unavailable on this frame"
    nothing = plan(overlay_of(now, []), (), 640, 480)  # no enabled zone: nothing is decided, and it says so
    assert nothing.zones == () and nothing.lines[1] == "video fresh, occupancy occupied; no enabled zone: nothing is decided"


def test_with_two_zones_a_person_has_one_cross_coloured_by_the_zone_it_is_in() -> None:
    hall = {"zone_id": "Hall", "polygon": [[0.0, 0.0], [0.3, 0.0], [0.3, 0.3], [0.0, 0.3]], "min_duration_s": 1.0}
    for order in ([{"zone_id": "Doorway", "polygon": DOORWAY}, hall], [hall, {"zone_id": "Doorway", "polygon": DOORWAY}]):
        zones = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": order}).zones
        clock, stamper, next_frame = frames()
        frame = next_frame()
        decisions = [decide(ZoneRule(zone), frame, stamper, clock, box_at(0.45, 0.935))[0] for zone in zones]
        assert sorted(d.label for d in decisions) == [OUTSIDE, STARTED]
        drawing = plan(overlay_of(frame, decisions), zones, 640, 480)
        assert drawing.points == ((pixel(0.45, 0.935, 640, 480), GREEN),) and len(drawing.boxes) == 1


def test_text_is_bounded_in_lines_and_width_and_says_what_is_not_shown() -> None:
    clock, stamper, next_frame = frames()
    frame = next_frame()
    many = [decide(ZoneRule(ZONE), frame, stamper, clock, box_at(0.45, 0.98), track_id=i)[0] for i in range(9)]
    drawing = plan(overlay_of(frame, many, cut=2), CONFIG.zones, 640, 480)
    assert drawing.lines[-1] == "... 10 more decisions on this frame" and len(drawing.lines) == 5
    assert len(drawing.points) == 9  # every foot point of the frame is drawn, whatever the text shows
    long_id = "A" * 32
    wide = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                         "zones": [{"zone_id": long_id, "polygon": DOORWAY}]}).zones
    [decision] = decide(ZoneRule(wide[0]), frame, stamper, clock, box_at(0.45, 0.98))
    drawn = plan(overlay_of(frame, [replace_label(decision, NOT_CONFIRMED)]), wide, 320, 240)
    room = (320 - 8) // CHAR_PX
    assert all(len(line) <= room for line in drawn.lines) and any(line.endswith("~") for line in drawn.lines)
    assert "A" * 15 + "~" in drawn.lines[1] and long_id not in "".join(drawn.lines)  # the name cut to 16 characters
    assert len(plan(overlay_of(frame, many), CONFIG.zones, 640, 480).lines) <= MAX_LINES


def replace_label(decision: ZoneDecision, label: str) -> ZoneDecision:
    import dataclasses

    return dataclasses.replace(decision, label=label, inside=False)


@pytest.mark.parametrize(("label", "fields", "text"), [
    (STARTED, {}, "IN Doorway: dwell 0.00 of 1.00 s (starts)"),
    (COUNTING, {"presence_ms": 650}, "IN Doorway: dwell 0.65 of 1.00 s"),
    (ENTERED, {"presence_ms": 1000}, "ENTERED Doorway after 1.00 s"),
    (INSIDE, {"presence_ms": 2500}, "IN Doorway (entered; 2.50 s)"),
    (OUTSIDE, {}, "OUT of Doorway"),
    (OUTSIDE, {"presence_ms": 400, "unseen_ms": 250}, "OUT of Doorway: dwell 0.40 s kept, 0.25 of 1.00 s out"),
    (NOT_CONFIRMED, {"inside": True}, "not counted: track not confirmed (foot in Doorway)"),
    (NOT_NEW, {"presence_ms": 400, "unseen_ms": 350}, "not detected on this frame: dwell 0.40 s kept, 0.35 of 1.00 s unseen"),
    (RESET, {"why": GAP, "presence_ms": 450, "unseen_ms": 1050},
     "dwell RESET in Doorway after 0.45 s: no in-zone detection for over 1.00 s"),
    (OUTSIDE, {"presence_ms": 400}, "OUT of Doorway: dwell 0.40 s kept, ? of 1.00 s out"),  # a value not given
])
def test_each_decision_reads_as_what_the_rule_did(label: str, fields: dict, text: str) -> None:
    clock, stamper, next_frame = frames()
    key = TrackObservation.detected(next_frame(), track_id=3, box=box_at(0.45, 0.935), confidence=0.81,
                                    status=TrackStatus.CONFIRMED).key
    assert describe(ZoneDecision("Doorway", key, label, **fields), ZONE) == f"#3 {text}"


# ---------------------------------------------------------------- holds: read on return from the zone


def walk(start, end, frames_: int):
    return [(start[0] + (end[0] - start[0]) * i / frames_, start[1] + (end[1] - start[1]) * i / frames_)
            for i in range(frames_)]


@pytest.mark.parametrize(("name", "held", "shown", "inside"), [
    ("outside control", [(0.45, 0.985)] * 60, "OUT Doorway in 0/", lambda n, total: n == 0),
    ("centre", [(0.45, 0.935)] * 60, "ENTERED Doorway ", lambda n, total: n >= total - 2),
    ("near edge, half in", [(0.45, 0.962 if i % 2 == 0 else 0.955) for i in range(60)], "ENTERED Doorway ",
     lambda n, total: 0.3 * total < n < 0.7 * total),
    ("just beyond the far edge", [(0.45, 0.905)] * 60, "OUT Doorway in 0/", lambda n, total: n == 0),
])
def test_a_solo_test_s_hold_is_kept_to_be_read_on_return(name, held, shown, inside) -> None:
    """The operator walks in, stands 3 s, walks away out of view and returns to the desk: every later picture shows
    that hold (its start, length, outcome, frames inside the saved polygon, dwell and median foot point), and the
    status document has it too. At the zone's near edge the foot alternates in and out (0.955 / 0.962 at x 0.45),
    which keeps one presence: entered, with about half the frames inside."""
    path = walk((0.2, 0.75), held[0], 20) + held + walk(held[-1], (0.8, 0.7), 20) + [None] * 40
    overlay, last = standing(path)
    lines = plan(overlay.overlay(last.key), CONFIG.zones, 640, 480).lines
    text = line_of(lines, "LAST HOLD ")
    assert shown in text and "s #3 " in text and "foot 0.450," in text and "+/-0.00" in text, text  # 90% within 0.01
    [hold] = overlay.summary()["holds"]  # the walks made no hold: they never stayed still for 1 s
    assert 2.9 <= hold["seconds"] <= 3.3 and hold["ended_by"] == "moved" and hold["track_id"] == 3
    [zone] = hold["zones"]
    assert inside(zone["inside_frames"], hold["frames"]), (zone, hold["frames"])
    assert hold["foot_x"] == pytest.approx(0.45, abs=0.004) and f"/{hold['frames']} " in text
    if "ENTERED" in shown:
        assert zone["outcome"] == "entered" and zone["dwell_ms"] >= 2900
    else:
        assert zone["outcome"] == "outside" and zone["dwell_ms"] is None and "dwell -" in text


def test_a_dwell_reset_during_a_hold_is_kept_with_its_reason() -> None:
    """A stand that begins just below the zone (0.4 s) and goes on inside it (0.7 s); then the person is not detected
    for 1.2 s and the track expires. That hold says RESET (track expired), with the dwell it had reached and its frames
    inside; standing again after it is a hold of its own, entered."""
    path = ([(0.45, 0.975)] * 8 + [(0.45, 0.94)] * 14 + [None] * 24 + [(0.45, 0.94)] * 30
            + walk((0.45, 0.94), (0.8, 0.7), 20) + [None] * 30)
    overlay, last = standing(path)
    after, before = overlay.summary()["holds"]
    assert before["zones"] == [{"zone_id": "Doorway", "inside_frames": 14, "dwell_ms": 650, "outcome": "reset",
                                "why": "expired"}]
    assert before["ended_by"] == "unseen" and before["frames"] == 22
    assert after["zones"][0]["outcome"] == "entered"
    lines = plan(overlay.overlay(last.key), CONFIG.zones, 640, 480).lines
    assert "RESET (expired) Doorway in 14/22 dwell 0.65" in line_of(lines, "EARLIER ")
    assert "ENTERED Doorway" in line_of(lines, "LAST HOLD ")


def test_recent_entries_and_stops_stay_listed_for_a_few_seconds_and_counts_are_per_frame() -> None:
    clock, stamper, next_frame = frames(dt=0.5)
    overlay = ZoneOverlay(CONFIG.zones, draw=lambda image, drawing: image)
    first = next_frame()
    started = decide(ZoneRule(ZONE), first, stamper, clock, box_at(0.45, 0.935))
    overlay.record(first, started)
    stop = ZoneDecision("Doorway", started[0].track, RESET, why=GAP, presence_ms=450, unseen_ms=1050)
    overlay.record(None, [stop, ZoneDecision("Doorway", started[0].track, NOT_NEW)])  # a step without a frame
    second = next_frame()
    overlay.record(second, [])
    assert overlay.overlay(second.key).recent == ((500, stop),)
    lines = plan(overlay.overlay(second.key), CONFIG.zones, 640, 480).lines
    assert line_of(lines, "recent ") == ("recent (0.5 s ago): #3 dwell RESET in Doorway after 0.45 s: no in-zone "
                                         "detection for over 1.00 s")
    assert overlay.summary()["decisions"] == {STARTED: 1, RESET: 1}  # a frameless step's not_new is not counted
    for _ in range(11):
        later = next_frame()
        overlay.record(later, [])
    assert overlay.overlay(later.key).recent == ()  # more than 5 s later


def test_holds_are_bounded_and_the_profile_reads_them() -> None:
    path = []
    for spot in range(HOLDS_KEPT + 3):  # more holds than are kept, each 1.5 s at its own spot, walks between
        foot = (0.1 + 0.07 * spot, 0.5)
        path += [foot] * 30 + walk(foot, (foot[0] + 0.07, 0.5), 10)
    overlay, last = standing(path + [None] * 30)
    holds = overlay.summary()["holds"]
    assert len(holds) == HOLDS_KEPT and holds[0]["foot_x"] > holds[-1]["foot_x"]  # newest first
    assert overlay.bounds() == {"annotated_live_view": True, "frames_kept": 64, "max_decisions": 12, "holds_kept": 8,
                                "hold_feet_kept": 600, "zones": 1}
    if str(RUNNER) not in sys.path:
        sys.path.insert(0, str(RUNNER))
    import face_evidence

    assert all(face_evidence.ZONE_DECISIONS.fit(label)[0] for label in DECISIONS)
    assert not face_evidence.ZONE_DECISIONS.fit("unknown")[0]
    for key, value in overlay.bounds().items():
        assert face_evidence.OPTIONAL_STARTUP[f"zone_overlay.{key}"].fit(value)[0], key
    summary = overlay.summary()
    for path_, value in flatten({"components": {"preview": {"zone_overlay": summary}}}):
        spec = face_evidence.STATUS.fields.get(path_) or face_evidence.STATUS.fields.get(path_.rsplit(".", 1)[0] + ".*")
        assert spec is not None and spec.fit(value)[0], (path_, value)


def flatten(document, prefix: str = ""):
    """(path, value) of every leaf, in the evidence profile's notation: ``a.b``, ``a[]`` for list items."""
    if isinstance(document, dict):
        for key, value in document.items():
            yield from flatten(value, f"{prefix}.{key}" if prefix else key)
    elif isinstance(document, list):
        for value in document:
            yield from flatten(value, f"{prefix}[]")
    else:
        yield prefix, document


# ---------------------------------------------------------------- pairing pictures and decisions


def test_a_picture_is_drawn_from_its_own_frame_s_decisions_or_not_at_all() -> None:
    clock, stamper, next_frame = frames()
    drawn = []
    overlay = ZoneOverlay(CONFIG.zones, draw=lambda image, drawing: drawn.append(drawing) or image, frames_kept=3)
    rule = ZoneRule(ZONE)
    made = []
    for _ in range(5):
        frame = next_frame()
        overlay.record(frame, decide(rule, frame, stamper, clock, box_at(0.45, 0.935)), video="fresh",
                       occupancy="occupied", detector="available")
        overlay.frames.put(frame, SimpleNamespace(shape=(480, 640, 3)))
        made.append(frame)
    for frame in made[-3:]:
        overlay.annotator(frame)(SimpleNamespace(shape=(480, 640, 3)))
        assert drawn[-1].lines[0].endswith(f"frame {frame.stream_epoch}-{frame.frame_seq}  640x480")
    with pytest.raises(EncodeError) as refused:  # no longer kept: no picture, never another frame's decisions
        overlay.annotator(made[0])
    assert refused.value.label == "zone_overlay_missing"
    with pytest.raises(EncodeError) as cut:  # a picture that is not the whole frame: the fractions would not hold
        overlay.annotator(SimpleNamespace(whole_picture=False))  # type: ignore[arg-type]
    assert cut.value.label == "zone_overlay_not_whole_picture"
    summary = overlay.summary()
    assert summary["frames_recorded"] == 5 and summary["frames_kept"] == 3 and summary["pictures_without_decisions"] == 1
    assert summary["decisions"] == {STARTED: 1, COUNTING: 4} and summary["holds"] == []
    latest = overlay.frames.latest()
    assert latest is not None and latest[0] == made[-1]


# ---------------------------------------------------------------- the device drawer (OpenCV only)


@pytest.mark.parametrize("size", [(640, 480), (640, 360)])
def test_the_device_drawer_marks_the_foot_and_the_zone_at_the_planned_pixels(size: tuple[int, int]) -> None:
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from sentinel.zone_overlay import YELLOW, render

    width, height = size
    clock, stamper, next_frame = frames(width, height)
    frame = next_frame()
    rule = ZoneRule(ZONE)
    decisions = decide(rule, frame, stamper, clock, box_at(0.45, 0.98))
    image = np.full((height, width, 3), 90, dtype=np.uint8)
    drawing = plan(overlay_of(frame, decisions), CONFIG.zones, width, height)
    out = render(image, drawing)
    assert out is image and out.shape == (height, width, 3)
    point = pixel(0.45, 0.98, width, height)
    assert tuple(int(v) for v in out[point[1], point[0]]) == RED  # the cross's centre: the rule's foot point, OUTSIDE
    vertex = drawing.zones[0][1][0]
    assert tuple(int(v) for v in out[vertex[1], vertex[0]]) == YELLOW  # the zone's corner, where the plan put it
    assert out[2, width - 2].tolist() != [90, 90, 90]  # the text band darkens the top of the picture
    assert CYAN != RED
