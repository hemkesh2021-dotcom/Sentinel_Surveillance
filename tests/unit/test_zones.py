"""Zone geometry, IANA schedules, zone configuration and the zone rule's edge cases (V2-13)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sentinel.config import ConfigError, load_config, parse_config
from sentinel.contracts import FrameRef, NormalizedBox, PixelFormat, TrackObservation, TrackStatus
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.rules.geometry import Anchor, anchor_point, contains, polygon_problem
from sentinel.rules.schedule import Schedule, load_timezone, parse_hhmm
from sentinel.rules.zones import OUTSIDE as MEASURED_OUTSIDE  # the label; OUTSIDE below is this file's box
from sentinel.rules.zones import (END_CAUSES, EXPIRED, GAP, NEW_EPOCH, NO_VIDEO, NOT_CONFIRMED, OUT_BRIEF, OUT_BROKEN,
                                  OUT_EDGE, OUT_NO_STEP, OUT_SHORT, OUT_UNSEEN, OUTSIDE_SCHEDULE, STALLED, UNDETECTED, ZonePhase,
                                  ZonePresence,
                                  ZoneRule, ZoneRules, end_cause, end_lapse)
from sentinel.runtime import EdgeCore

SQUARE = [(0.6, 0.6), (1.0, 0.6), (1.0, 1.0), (0.6, 1.0)]
IN_ZONE = NormalizedBox(x1=0.65, y1=0.2, x2=0.85, y2=0.9)
OUTSIDE = NormalizedBox(x1=0.05, y1=0.2, x2=0.25, y2=0.9)
# A person at the zone's left edge (x = 0.6): a step apart, their boxes overlap as one person's do from frame to frame
# (intersection over union 0.54). The foot point of the first is in the zone; the second's is clear of it (0.03 away).
EDGE_IN = NormalizedBox(x1=0.53, y1=0.2, x2=0.73, y2=0.9)
EDGE_OUT = NormalizedBox(x1=0.47, y1=0.2, x2=0.67, y2=0.9)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


# ---------------------------------------------------------------- geometry


def test_polygon_validation_explains_each_problem() -> None:
    assert polygon_problem(SQUARE) is None
    assert "at least 3" in polygon_problem(SQUARE[:2])
    assert "outside the image" in polygon_problem([(0.0, 0.0), (1.2, 0.0), (0.5, 0.5)])
    assert "the same" in polygon_problem([(0.1, 0.1), (0.1, 0.1), (0.5, 0.5), (0.1, 0.5)])
    assert "no area" in polygon_problem([(0.1, 0.1), (0.5, 0.5), (0.9, 0.9)])
    # An asymmetric bow tie: two edges cross.
    assert "cross" in polygon_problem([(0.1, 0.1), (0.9, 0.9), (0.9, 0.3), (0.1, 0.8)])
    assert "at most 32" in polygon_problem([(0.5 + 0.4 * (i % 2), i / 40) for i in range(33)])


def test_containment_and_anchor_points() -> None:
    concave = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 0.4), (0.0, 1.0)]  # notch from below
    assert contains(concave, (0.2, 0.2)) and contains(concave, (0.97, 0.9))  # right prong
    assert not contains(concave, (0.9, 0.9))  # just inside the notch edge (x = 0.917 at y = 0.9)
    assert not contains(concave, (0.5, 0.8))  # inside the notch
    box = NormalizedBox(x1=0.2, y1=0.1, x2=0.4, y2=0.9)
    assert anchor_point(box, Anchor.BOTTOM_CENTER) == pytest.approx((0.3, 0.9))
    assert anchor_point(box, Anchor.CENTER) == pytest.approx((0.3, 0.5))


# ---------------------------------------------------------------- schedules


def test_windows_across_midnight_and_window_edges() -> None:
    night = Schedule.parse("Asia/Kolkata", [("22:00", "06:00")])
    kolkata = timedelta(hours=5, minutes=30)  # no daylight saving in Asia/Kolkata
    at = lambda h, m, s=0: utc(2026, 10, 3, 0, 0) + timedelta(hours=h, minutes=m, seconds=s) - kolkata  # noqa: E731
    assert not night.active_at(at(21, 59, 59))
    assert night.active_at(at(22, 0))
    assert night.active_at(at(23, 59, 59)) and night.active_at(at(24, 0)) and night.active_at(at(29, 59, 59))
    assert not night.active_at(at(30, 0))  # 06:00 the next day: windows are half-open
    split = Schedule.parse("UTC", [("08:00", "09:00"), ("17:30", "18:00")])
    assert split.active_at(utc(2026, 1, 1, 8, 59)) and not split.active_at(utc(2026, 1, 1, 9, 0))
    assert split.active_at(utc(2026, 1, 1, 17, 45)) and not split.active_at(utc(2026, 1, 1, 12, 0))


def test_daylight_saving_follows_local_wall_time() -> None:
    # New York springs forward at 02:00 EST on 2026-03-08 (07:00 UTC) to 03:00 EDT.
    early = Schedule.parse("America/New_York", [("01:00", "03:30")])
    assert early.active_at(utc(2026, 3, 8, 6, 59))  # 01:59 EST
    assert early.active_at(utc(2026, 3, 8, 7, 0))  # 03:00 EDT
    assert not early.active_at(utc(2026, 3, 8, 7, 30))  # 03:30 EDT: only 1.5 h of window that night
    # London falls back at 02:00 BST on 2026-10-25 (01:00 UTC): 01:00-02:00 local happens twice.
    repeated = Schedule.parse("Europe/London", [("01:00", "02:00")])
    assert repeated.active_at(utc(2026, 10, 25, 0, 30))  # 01:30 BST
    assert repeated.active_at(utc(2026, 10, 25, 1, 30))  # 01:30 GMT
    assert not repeated.active_at(utc(2026, 10, 25, 2, 0))  # 02:00 GMT


def test_schedule_inputs_are_validated() -> None:
    assert parse_hhmm("00:00") == 0 and parse_hhmm("23:59") == 1439
    for bad in ("24:00", "7:00", "07:60", "07:00:00", ""):
        with pytest.raises(ValueError, match="HH:MM"):
            parse_hhmm(bad)
    for bad in ("IST", "+05:30", "Asia/Nowhere", "../etc/passwd"):
        with pytest.raises(ValueError, match="timezone"):
            load_timezone(bad)
    with pytest.raises(ValueError, match="same time"):
        Schedule.parse("UTC", [("10:00", "10:00")])
    with pytest.raises(ValueError, match="UTC"):
        Schedule.parse("UTC", [("10:00", "11:00")]).active_at(datetime(2026, 1, 1, 10, 30))  # naive


# ---------------------------------------------------------------- configuration


def test_zone_config_errors_are_located(tmp_path: Path) -> None:
    path = tmp_path / "zones.yaml"
    path.write_text(
        """\
config_version: 1
camera: {id: cam-1}
zones:
  - zone_id: door
    polygon: [[0.1, 0.1], [0.9, 0.9], [0.9, 0.3], [0.1, 0.8]]
    severty: critical
    schedule: {timezone: IST, windows: [{start: "22:00", end: "6:00"}]}
  - zone_id: door
    polygon: [[0.6, 0.6], [1.0, 0.6], [1.0, 1.0]]
    rule: loiter
    min_duration_s: 0
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as caught:
        load_config(path)
    problems = caught.value.problems
    assert "zones.0.polygon: edges 0 and 2 cross; the polygon must not intersect itself" in problems
    assert "zones.0.severty: unknown setting (did you mean 'severity'?)" in problems
    assert any(p.startswith("zones.0.schedule.timezone: expected an IANA timezone") for p in problems)
    assert any(p.startswith("zones.0.schedule.windows.0.end: expected a 24-hour time") for p in problems)
    assert any(p.startswith("zones.1.rule:") for p in problems)
    assert any(p.startswith("zones.1.min_duration_s:") for p in problems)


def test_duplicate_zone_ids_are_rejected_and_revisions_track_settings() -> None:
    base = {"config_version": 1, "camera": {"id": "cam-1"}}
    door = {"zone_id": "door", "polygon": [list(p) for p in SQUARE]}
    with pytest.raises(ConfigError, match="duplicate zone_id 'door'"):
        parse_config({**base, "zones": [door, door]})
    one = parse_config({**base, "zones": [door]}).zones[0]
    again = parse_config({**base, "zones": [dict(door)]}).zones[0]
    longer = parse_config({**base, "zones": [{**door, "min_duration_s": 2.0}]}).zones[0]
    assert one.revision == again.revision != longer.revision


# ---------------------------------------------------------------- the rule itself


def _rule(**settings: object) -> ZoneRule:
    door = {"zone_id": "door", "polygon": [list(p) for p in SQUARE], **settings}
    return ZoneRule(parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": [door]}).zones[0])


def _detect(frame: FrameRef, box: NormalizedBox = IN_ZONE) -> TrackObservation:
    return TrackObservation.detected(frame, track_id=7, box=box, confidence=0.9, status=TrackStatus.CONFIRMED)


def test_predictions_neither_build_nor_extend_a_presence(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    rule = _rule()
    seen = _detect(next_frame())
    assert rule.evaluate([seen], stamper.current_stream, clock.mono()) == []
    # The tracker keeps predicting the person in the zone for 2 s: no entry, and
    # the presence lapses one gap tolerance after the last real detection.
    out = []
    for _ in range(30):
        frame = next_frame()
        out += rule.evaluate([seen.predicted_on(frame, box=IN_ZONE)], stamper.current_stream, clock.mono())
    assert out == [] and rule.active_episodes == 0
    # A prediction for a track the rule never saw detected does not place it in the zone.
    fresh = _rule()
    unseen = seen.predicted_on(next_frame(), box=IN_ZONE)
    assert fresh.evaluate([unseen], stamper.current_stream, clock.mono()) == []
    assert fresh.active_episodes == 0


def test_left_the_zone_is_decided_from_what_was_measured_outside_it_and_not_from_one_step(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    """The independent review of 17 December 2026, finding 2 (replacing the rule of the review before it, which
    looked at the one step that ends a presence and was wrong in both directions). A departure is what was measured
    after the last detection in the zone: the track, followed without a break, clear of the zone on detections that
    span at least half the gap tolerance. One detection proves none, least of all after a gap; a departure that was
    measured stands when the frame on which the tolerance runs out has no detection; a prediction never makes one."""
    def stay(rule: ZoneRule) -> list:
        out = []
        for _ in range(30):  # two seconds in the zone, at its edge
            out += rule.evaluate([_detect(next_frame(), EDGE_IN)], stamper.current_stream, clock.mono())
        return out

    def ended(out: list) -> str:
        assert [o.phase for o in out] == [ZonePhase.ENTERED, ZonePhase.ENDED]
        return out[-1].reason

    # one detection clear of the zone, then a track that is only predicted: no departure was measured
    once = _rule(gap_tolerance_s=0.5)
    out = stay(once)
    outside = _detect(next_frame(dt=0.1), EDGE_OUT)
    out += once.evaluate([outside], stamper.current_stream, clock.mono())
    late = next_frame(dt=0.7)
    out += once.evaluate([outside.predicted_on(late, box=EDGE_OUT)], stamper.current_stream, clock.mono())
    assert end_cause(ended(out)) == OUT_UNSEEN, out[-1].reason

    # (a) nothing for 0.7 s, longer than the tolerance, then one detection clear of the zone on the step that ends the
    # presence: before, "left the zone"; it is one detection after a gap
    gap = _rule(gap_tolerance_s=0.5)
    out = stay(gap)
    out += gap.evaluate([_detect(next_frame(dt=0.7), EDGE_OUT)], stamper.current_stream, clock.mono())
    assert (end_cause(ended(out)), end_lapse(out[-1].reason)) == (OUT_BROKEN, GAP), out[-1].reason

    # detected clear of the zone on every frame until the tolerance runs out: left, at the same step as before
    steady = _rule(gap_tolerance_s=0.5)
    out = stay(steady)
    steps = 0
    while len(out) < 2:
        steps += 1
        out += steady.evaluate([_detect(next_frame(), EDGE_OUT)], stamper.current_stream, clock.mono())
    assert ended(out) == "presence in zone 'door' ended: left the zone" and steps == 8  # 8 frames: 0.53 s > 0.5 s

    # (b) the same, but the eighth frame, on which the tolerance runs out, has only a prediction: before, "measured
    # outside the zone, then not detected"; the departure was measured on the seven frames before it, and stands
    missed = _rule(gap_tolerance_s=0.5)
    out = stay(missed)
    for _ in range(7):
        seen = _detect(next_frame(), EDGE_OUT)
        out += missed.evaluate([seen], stamper.current_stream, clock.mono())
    assert len(out) == 1  # not ended yet: 0.47 s
    out += missed.evaluate([seen.predicted_on(next_frame(), box=EDGE_OUT)], stamper.current_stream, clock.mono())
    assert ended(out) == "presence in zone 'door' ended: left the zone"

    # over the edge by less than the margin for the whole tolerance: outside the polygon, and no departure
    on_edge = NormalizedBox(x1=0.497, y1=0.2, x2=0.697, y2=0.9)  # the foot point at x = 0.597: 0.003 outside the zone
    near = _rule(gap_tolerance_s=0.5)
    out = stay(near)
    while len(out) < 2:
        out += near.evaluate([_detect(next_frame(), on_edge)], stamper.current_stream, clock.mono())
    assert end_cause(ended(out)) == OUT_EDGE, out[-1].reason

    # clear of the zone only on the last two frames before the tolerance runs out: too briefly, and still detected
    brief = _rule(gap_tolerance_s=0.5)
    out = stay(brief)
    for index in range(8):
        out += brief.evaluate([_detect(next_frame(), on_edge if index < 6 else EDGE_OUT)], stamper.current_stream,
                              clock.mono())
    assert end_cause(ended(out)) == OUT_BRIEF, out[-1].reason


def test_sparse_evaluation_still_splits_presences_at_a_gap(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    rule = _rule(min_duration_s=0.5, gap_tolerance_s=1.0)
    out = []
    for _ in range(10):
        out += rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    [entered] = out
    # The next in-zone detection arrives 3 s later, with no evaluation in between.
    out = rule.evaluate([_detect(next_frame(dt=3.0))], stamper.current_stream, clock.mono())
    [ended] = out
    assert ended.phase is ZonePhase.ENDED and ended.episode_id == entered.episode_id
    assert rule.active_episodes == 1  # the late detection starts a new presence, not yet entered


def test_reason_when_a_new_epoch_replaces_the_tracks(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    rule = _rule()
    for _ in range(20):
        out = rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    assert rule.active_episodes == 1
    stamper.connect()  # reconnect: the first frame of the new epoch arrives directly
    out = rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    [ended] = [o for o in out if o.phase is ZonePhase.ENDED]
    assert ended.reason.endswith("stream reconnected (new epoch)")
    assert rule.active_episodes == 1  # the new epoch's track started its own episode


def test_wall_clock_steps_do_not_change_persistence(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    rule = _rule(min_duration_s=1.0)
    out = rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    clock.step_utc(timedelta(hours=1))  # NTP step forwards
    for _ in range(13):  # 13 more frames: 0.87 s of monotonic time
        out += rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    assert out == []
    clock.step_utc(timedelta(hours=-3))  # and backwards
    for _ in range(3):
        out += rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    [entered] = out
    assert entered.phase is ZonePhase.ENTERED and entered.duration_ms == 1000


def test_late_evaluation_ends_a_presence_by_source_time(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    rule = _rule(min_duration_s=0.1, gap_tolerance_s=1.0)
    for _ in range(5):
        rule.evaluate([_detect(next_frame())], stamper.current_stream, clock.mono())
    last = _detect(next_frame(dt=0.0))
    clock.advance(1.0)  # exactly one gap tolerance: still the same presence
    assert rule.evaluate([last], stamper.current_stream, clock.mono()) == []
    clock.advance(ns=1)
    [ended] = rule.evaluate([last], stamper.current_stream, clock.mono())
    # its track is still current and was last detected in the zone: nothing was measured outside it (not "left")
    assert ended.phase is ZonePhase.ENDED and end_cause(ended.reason) == UNDETECTED


def test_a_step_that_runs_late_does_not_split_a_presence_its_frames_continue() -> None:
    """Gaps are frame time (the module's rule: in-zone detections further apart than gap_tolerance start a new
    presence; late evaluation moves nothing). Each step here runs 60 ms after its frame arrived, one frame interval
    and a little more, as when inference is slower than the camera for a while. The person is in the zone, out of it
    for 0.95 s, and back exactly 1.0 s after the last in-zone frame: one presence, entered on the return. The step for
    the last out-of-zone frame runs 1.01 s after the last in-zone frame arrived, and used to end the presence there,
    so the return started a new one and the entry came a second later (found on 2026-11-24, doorway investigation)."""
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                           "zones": [{"zone_id": "door", "polygon": [list(p) for p in SQUARE],
                                      "min_duration_s": 1.0, "gap_tolerance_s": 1.0}]})
    clock = FakeClock()
    stamper = FrameStamper("cam-1", clock)
    stream = stamper.connect()
    core = EdgeCore(config, clock, None)
    interval_ns, late_ns = 50_000_000, 60_000_000  # 20 fps; every step 60 ms after its frame's ingest
    arrivals = [(i * interval_ns, "frame", i) for i in range(60)]
    steps = [(i * interval_ns + late_ns, "step", i) for i in range(60)]
    frames: dict[int, FrameRef] = {}
    entered: list[tuple[int, int]] = []
    at = 0
    for when, kind, index in sorted(arrivals + steps):
        clock.advance(ns=when - at)
        at = when
        if kind == "frame":
            frames[index] = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
            continue
        frame = frames.pop(index)
        box = OUTSIDE if 11 <= index <= 29 else IN_ZONE
        person = TrackObservation.detected(frame, track_id=7, box=box, confidence=0.9, status=TrackStatus.CONFIRMED)
        entered += [(index, z.duration_ms) for z in core.on_frame(frame, [person], stream).zones
                    if z.phase is ZonePhase.ENTERED]
    assert entered == [(30, 1500)]  # one presence from frame 0, entered on the return (not at frame 50, after 1000 ms)


def test_a_gap_is_frame_time_and_a_stall_ends_a_presence_by_track_expiry() -> None:
    """With a gap tolerance (0.5 s) shorter than the track expiry (1.0 s): while frames arrive without the person, the
    presence ends at the first frame more than 0.5 s after the last in-zone frame, as not detected for longer than the
    gap tolerance (the track is still predicted: no detection placed the person outside the zone, so it is not "left
    the zone"). While no frame arrives at all (a stall), frame time stands still, and the presence ends only when the
    track expires, 1.0 s after its last detection, saying that the video stalled."""
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                           "zones": [{"zone_id": "door", "polygon": [list(p) for p in SQUARE],
                                      "min_duration_s": 1.0, "gap_tolerance_s": 0.5}]})
    for stall in (False, True):
        clock = FakeClock()
        stamper = FrameStamper("cam-1", clock)
        stream = stamper.connect()
        core = EdgeCore(config, clock, None)
        ended: list[tuple[int, str]] = []
        for index in range(60):  # 20 fps; in the zone for frames 0-29 (1.5 s), then frames without the person
            if stall and index >= 30:
                clock.advance(ns=50_000_000)
                ended += [(index, z.reason) for z in core.tick(stream).zones if z.phase is ZonePhase.ENDED]
                continue
            frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
            clock.advance(ns=30_000_000)
            persons = [] if index >= 30 else [
                TrackObservation.detected(frame, track_id=7, box=IN_ZONE, confidence=0.9, status=TrackStatus.CONFIRMED)]
            ended += [(index, z.reason) for z in core.on_frame(frame, persons, stream).zones
                      if z.phase is ZonePhase.ENDED]
            clock.advance(ns=20_000_000)
        [(index, reason)] = ended
        if stall:
            assert index == 48 and reason.endswith("no frame arrived after its last detection (video stalled)")
        else:
            # frame 40 is 0.55 s after frame 29
            assert index == 40 and reason.endswith("not detected for longer than the gap tolerance")


def test_a_person_who_is_only_no_longer_detected_is_not_recorded_as_having_left(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    """Beta.2 incident analytics: the dashboard reads an ENDED observation's reason back as how a visit ended, so the
    reason may say "left the zone" only when the person was measured outside it. A zone whose gap tolerance (0.5 s) is
    shorter than the track expiry (1.0 s): the detector stops seeing a person who is inside the zone, and the tracker
    goes on predicting them there. fbd6fbc ended that presence as "left the zone": a departure nobody measured."""
    undetected, walked_out = _rule(min_duration_s=0.5, gap_tolerance_s=0.5), _rule(min_duration_s=0.5, gap_tolerance_s=0.5)
    seen, out = None, []
    for _ in range(12):  # 0.8 s in the zone, at its edge: both rules record the entry
        seen = _detect(next_frame(), EDGE_IN)
        out += [rule.evaluate([seen], stamper.current_stream, clock.mono()) for rule in (undetected, walked_out)]
    assert [[o.phase for o in found] for found in out if found] == [[ZonePhase.ENTERED], [ZonePhase.ENTERED]]
    ended_undetected, ended_out = [], []
    for _ in range(9):  # 0.6 s: longer than the gap tolerance, shorter than the track expiry
        frame = next_frame()
        ended_undetected += undetected.evaluate([seen.predicted_on(frame, box=EDGE_IN)], stamper.current_stream, clock.mono())
        ended_out += walked_out.evaluate([_detect(frame, EDGE_OUT)], stamper.current_stream, clock.mono())  # a step out
    [left] = ended_out
    assert left.phase is ZonePhase.ENDED and left.reason == "presence in zone 'door' ended: left the zone"
    [lost] = ended_undetected
    assert lost.phase is ZonePhase.ENDED and lost.duration_ms == left.duration_ms  # the same measured time in the zone
    assert lost.reason == "presence in zone 'door' ended: not detected for longer than the gap tolerance"


def test_a_stall_is_recorded_as_a_stall_and_a_person_no_longer_found_as_a_lost_track() -> None:
    """Beta.2 incident analytics: how a visit ended is read back from its ENDED reason, and "video was lost" and "the
    track was lost" call for different answers. A track that expires because no frame arrived after its last detection
    (the video stalled; the capture has not yet reported a disconnect) says so. One that expires while frames arrive
    without the person (the detector no longer finds them, or they left the picture) is a lost track. fbd6fbc recorded
    both as "track expired (not detected for the track expiry period)"."""
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                           "zones": [{"zone_id": "door", "polygon": [list(p) for p in SQUARE]}]})
    reasons = {}
    for case in ("stall", "not_found"):
        clock = FakeClock()
        stamper = FrameStamper("cam-1", clock)
        stream = stamper.connect()
        core = EdgeCore(config, clock, None)
        ended: list[str] = []
        for index in range(60):  # 20 fps; in the zone for frames 0-29 (1.5 s: entered)
            clock.advance(ns=50_000_000)
            if case == "stall" and index >= 30:
                ended += [z.reason for z in core.tick(stream).zones if z.phase is ZonePhase.ENDED]
                continue
            frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
            persons = [] if index >= 30 else [
                TrackObservation.detected(frame, track_id=7, box=IN_ZONE, confidence=0.9, status=TrackStatus.CONFIRMED)]
            ended += [z.reason for z in core.on_frame(frame, persons, stream).zones if z.phase is ZonePhase.ENDED]
        [reasons[case]] = ended
    assert reasons["not_found"] == "presence in zone 'door' ended: track expired (not detected for the track expiry period)"
    assert reasons["stall"] == "presence in zone 'door' ended: no frame arrived after its last detection (video stalled)"
    assert (end_cause(reasons["stall"]), end_cause(reasons["not_found"])) == (STALLED, EXPIRED)


def test_end_cause_reads_back_every_reason_the_rule_writes_and_nothing_else() -> None:
    """The dashboard states how a visit ended from this label alone, so each text the rule can end a presence with has
    one, and a text it does not write (another build's, or an entry's reason) has none."""
    assert set(END_CAUSES.values()) == {MEASURED_OUTSIDE, NOT_CONFIRMED, OUTSIDE_SCHEDULE, UNDETECTED, NO_VIDEO,
                                        NEW_EPOCH, EXPIRED, STALLED, OUT_UNSEEN, OUT_BRIEF, OUT_EDGE, OUT_BROKEN,
                                        OUT_NO_STEP, OUT_SHORT}  # OUT_SHORT: beta.2 fix14 (a shorter box)
    for text, label in END_CAUSES.items():
        assert end_cause(f"presence in zone 'door' ended: {text}") == label
    assert end_cause("presence in zone 'a ended: b' ended: left the zone") == MEASURED_OUTSIDE  # the last one counts
    assert end_cause("presence in zone 'door' ended: walked away") is None
    assert end_cause("left the zone") is None  # not an ENDED reason
    assert end_cause("confirmed track 7 in restricted zone 'door' for 1.1 s (threshold 1 s); identity not considered") is None


def test_the_rules_list_the_presences_that_entered_and_have_not_ended(
    clock: FakeClock, stamper: FrameStamper, next_frame: Callable[..., FrameRef]
) -> None:
    """What tells "still in the zone" from "its end was never recorded": only a presence that reached the threshold is
    listed, with its measured span so far, until it ends; ``evaluated`` is the time the rules have decided up to."""
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": [
        {"zone_id": "door", "polygon": [list(p) for p in SQUARE], "min_duration_s": 0.5},
        {"zone_id": "off", "polygon": [list(p) for p in SQUARE], "enabled": False}]})
    rules = ZoneRules(config.zones)
    assert rules.evaluated is None and rules.presences() == []
    first = _detect(next_frame())
    assert rules.evaluate([first], stamper.current_stream, clock.mono()) == []
    assert rules.presences() == [] and rules.evaluated == clock.mono()  # counting, not entered: not listed
    out, latest = [], first
    for _ in range(12):
        latest = _detect(next_frame())
        out += rules.evaluate([latest], stamper.current_stream, clock.mono())
    [entered] = out
    assert rules.presences() == [ZonePresence("door", entered.episode_id, first.observed_mono_ns, latest.observed_mono_ns)]
    for _ in range(20):  # measured outside the zone: the presence ends and is no longer listed
        out += rules.evaluate([_detect(next_frame(), OUTSIDE)], stamper.current_stream, clock.mono())
    assert [o.phase for o in out] == [ZonePhase.ENTERED, ZonePhase.ENDED] and rules.presences() == []
    assert rules.evaluated == clock.mono()


def test_config_validate_lists_zones(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from sentinel.cli import main

    path = tmp_path / "zones.yaml"
    path.write_text(
        """\
config_version: 1
camera: {id: cam-1}
zones:
  - zone_id: door
    polygon: [[0.6, 0.6], [1.0, 0.6], [1.0, 1.0], [0.6, 1.0]]
    schedule: {timezone: Asia/Kolkata, windows: [{start: "22:00", end: "06:00"}]}
  - zone_id: sofa
    rule: dwell
    polygon: [[0.0, 0.5], [0.4, 0.5], [0.4, 1.0]]
    severity: info
    enabled: false
""",
        encoding="utf-8",
    )
    assert main(["config", "validate", str(path)]) == 0
    out = capsys.readouterr().out
    assert "  zone door: restricted, enabled, warning, 22:00-06:00 Asia/Kolkata" in out
    assert "  zone sofa: dwell, disabled, info, always active" in out
