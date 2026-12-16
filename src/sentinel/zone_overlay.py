"""The zone diagnostic in the live view (opt-in: ``sentinel run --live-preview --zone-overlay``; off by default).

A person stood in a configured zone for 3 s and the run recorded nothing (beta.2 rehearsal, 2026-11-23), and nothing
on the device showed where the zone rule had placed them. With this on, every picture of the live view shows, drawn
into that very picture: the zones, each person box the tracker published on that frame, the foot point the zone rule
tested (rules.zones: the anchor, by default the bottom centre of the box), and what the rule did with it: counted it
toward the zone's minimum time, entered, kept the presence while the person was out or unseen, reset it, or did not
count it, and why. At the top: the frame and its size as decoded, each zone's saved polygon and times, the newest
entry or stop of the last few seconds, and the last two **holds**.

- **Holds, for a test made alone.** A hold is a stretch of at least HOLD_MIN_S during which one tracked person's foot
  point stays within HOLD_STILL of where the stretch began (in fractions of the picture's width and height). It ends
  when the foot point leaves that square or the person is not detected for HOLD_END_S (frame time). Its summary (its
  start and length, the median foot point and how far the points spread from it, and per zone the frames whose
  point was inside, the longest dwell the rule reached and the outcome: entered, reset and why, counted but not long
  enough, not confirmed, or outside) stays on every later picture until two newer holds replace it, so that it can be
  read on return from the zone. The last HOLDS_KEPT are also in the status page's document.
- **The same frame.** The runtime records the rule's decisions for a frame and only then hands that frame to the live
  view, through a one-frame holder (``frames``; without the diagnostic the live view takes each frame before
  inference). A picture is drawn from its own frame's decisions only; when those are no longer kept (FRAMES_KEPT
  frames later), no picture is made (``zone_overlay_missing``), and never one with another frame's decisions.
- **The same coordinates.** Zones, boxes and the foot point are fractions of the whole picture (rules.geometry), and
  the live view's picture is the whole frame, only scaled down (media.jpeg.fit_within). The marks are drawn after
  that scaling, into the picture's own pixels, at the pixel that holds (x * width, y * height), one mapping for every
  mark: wherever and at whatever size the picture is shown, in Fit or Actual size, or in a screenshot, they are where
  the rule's numbers put them, and a screenshot needs no measuring.
- **Memory only, bounded.** Numbers and fixed labels: the decisions of the last FRAMES_KEPT frames, at most
  MAX_DECISIONS per frame; per-frame foot points of each hold in progress, at most HOLD_FEET_KEPT; the last
  HOLDS_KEPT hold summaries and MAX_RECENT entries or stops. Nothing is written to a file. Pictures are made as the
  live view makes them, only while someone watches, and are never saved. The run's records gain only the startup
  line's note that the diagnostic was on.
- **It changes no decision.** The rule's trace is written beside its logic (rules.zones); the live view's pictures
  are the only output it alters, and each comes once the rule has decided on its frame. Incidents, snapshots and chat
  read frames as before.

**The zones as the dashboard shows them (beta.2 S3; ``ZoneView``).** Without the diagnostic, the same geometry as
numbers, for the page to draw itself: each configured zone as it is saved (``saved``: its polygon, the box point its
rule tests, its times, whether it is enabled), and, for a frame, each person box the runtime published with the point
each enabled zone's rule tests in it and whether that point is in the polygon (``ZoneView.marks``). Both are made by
the rule's own functions (``rules.geometry.anchor_point`` and ``contains``), from the box the rule was given, so the
page shows the rule's numbers and derives none. With them goes what else the rule requires before it counts a
detection, so that "in the polygon" is never read as "counted": whether the person was detected on that very frame
(a track the detector missed stays current, with the box of its last detection, until it expires; the rule counts
each detection once), whether the track is confirmed and not a prediction, and whether the zone's schedule is active
at the frame's time. Every number is a fraction of the whole picture, as above; the page maps (x, y) to
(x * width, y * height) of the picture as it is displayed, the mapping of ``pixel`` without its rounding to a pixel.
Memory only, bounded (of the last ``frames_kept`` processed frames, at most MAX_PEOPLE people each: a track number,
a box and three flags; no identity); it changes no decision, draws nothing into a picture and writes nothing.

Portable: the plan (``plan``) is arithmetic and text; only ``render``, the device's drawer, imports cv2, when called.
"""

from __future__ import annotations

import statistics
import threading
import time
from collections import Counter, OrderedDict, deque
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from .config import ZoneConfig
from .contracts import FrameKey, FrameRef, NormalizedBox, TrackKey, TrackStatus
from .media.jpeg import EncodeError
from .media.recent import RecentFrames
from .rules.geometry import Anchor, anchor_point, contains
from .rules.line import Line
from .rules.zones import (
    COUNTING,
    DECISIONS,
    ENDED,
    ENTERED,
    EXPIRED,
    GAP,
    INSIDE,
    NEW_EPOCH,
    NO_VIDEO,
    NOT_CONFIRMED,
    NOT_NEW,
    OUTSIDE,
    OUTSIDE_SCHEDULE,
    PREDICTION,
    RESET,
    STALLED,
    STARTED,
    ZoneDecision,
)

FRAMES_KEPT = 64  # about 3 s at 20 fps: the live view encodes the newest evaluated frame, so its own is always kept
MAX_DECISIONS = 12  # per frame (one per zone and current track)
MAX_RECENT = 4  # entries and stops listed
RECENT_S = 5.0  # for this long (frame time)
HOLD_MIN_S = 1.0  # a hold lasts at least this long (frame time)
HOLD_STILL = 0.04  # its foot point stays within this fraction of the picture's width and height of where it began
HOLD_END_S = 1.0  # a hold also ends when its person is not detected for this long (frame time)
HOLDS_KEPT = 8
HOLDS_SHOWN = 2
HOLD_FEET_KEPT = 600  # per-frame foot points of a hold in progress (about 30 s at 20 fps); its tallies go on beyond
MAX_PEOPLE = MAX_DECISIONS  # people of one frame the dashboard's marks carry (ZoneView)
MARKS_MAX_LAG_MS = 1000  # marks of an earlier frame are given for a picture at most this much newer (frame time)
MARKS_WAIT_S = 0.15  # the longest a picture's request waits for its own frame's result (ZoneView.marks)
MAX_LINES = 9  # text lines at the top of a picture
CHAR_PX = 6  # the drawer's font (FONT_HERSHEY_SIMPLEX at 0.36) is about 6 to 6.5 pixels a character: a first bound;
# the drawer measures each line and cuts what does not fit
NAME_CHARS = 16  # a zone's name in the text is cut to this many characters
ENDED_BY = ("moved", "unseen", "epoch")  # why a hold ended
OUTCOMES = (ENTERED, RESET, ENDED, "counting", NOT_CONFIRMED, OUTSIDE_SCHEDULE, OUTSIDE)  # a hold's, in each zone

Point = tuple[float, float]
Pixel = tuple[int, int]
BGR = tuple[int, int, int]
YELLOW: BGR = (0, 230, 255)
GREEN: BGR = (0, 220, 0)
CYAN: BGR = (255, 230, 0)
RED: BGR = (40, 40, 255)
ORANGE: BGR = (0, 160, 255)
GREY: BGR = (170, 170, 170)
POINT_COLOURS = {STARTED: GREEN, COUNTING: GREEN, ENTERED: CYAN, INSIDE: CYAN, OUTSIDE: RED,
                 NOT_CONFIRMED: ORANGE, OUTSIDE_SCHEDULE: ORANGE}
# A track has one cross however many zones decided on it: the decision that says most about a zone it is in.
_RANK = {ENTERED: 6, INSIDE: 6, STARTED: 5, COUNTING: 5, NOT_CONFIRMED: 3, OUTSIDE_SCHEDULE: 3, OUTSIDE: 1}
_WHY = {GAP: "no in-zone detection for over {tol:.2f} s", EXPIRED: "track expired", NO_VIDEO: "no fresh video",
        NEW_EPOCH: "stream reconnected", STALLED: "no frame after its last detection (video stalled)"}
_SHORT_WHY = {GAP: "gap", EXPIRED: "expired", NO_VIDEO: "no video", NEW_EPOCH: "reconnected", STALLED: "stalled"}
_HOLD_WORDS = {ENTERED: "ENTERED", "counting": "IN, not long enough", NOT_CONFIRMED: "NOT CONFIRMED",
               OUTSIDE_SCHEDULE: "OUTSIDE SCHEDULE", OUTSIDE: "OUT"}


@dataclass(frozen=True)
class ZoneHold:
    """What one zone's rule made of one hold."""

    zone_id: str
    inside: int  # frames of the hold whose foot point was in the zone (the rule's own test)
    dwell_ms: int | None  # the longest dwell the rule reached in the zone during the hold
    outcome: str  # OUTCOMES: entered; reset or ended during the hold; counting (not long enough); not counted; outside
    why: str | None  # for reset and ended: gap, expired, no_video or new_epoch


@dataclass(frozen=True)
class Hold:
    """Where one tracked person stood still (see the module's notes)."""

    track: TrackKey
    first_seq: int
    last_seq: int
    start_utc: datetime
    end_utc: datetime
    end_ns: int  # the last detection's ingest time (frame time)
    seconds: float
    frames: int
    foot: Point  # the median foot point, fractions of the whole picture
    spread: float  # how far 90% of its foot points lie from the median at most, in either axis
    ended_by: str  # ENDED_BY
    zones: tuple[ZoneHold, ...]

    def summary(self) -> dict[str, Any]:
        """For the status page's document: numbers and fixed labels."""
        return {"track_id": self.track.track_id, "stream_epoch": self.track.stream_epoch,
                "first_frame_seq": self.first_seq, "last_frame_seq": self.last_seq,
                "start_utc": _iso(self.start_utc), "end_utc": _iso(self.end_utc), "seconds": round(self.seconds, 3),
                "frames": self.frames, "foot_x": round(self.foot[0], 4), "foot_y": round(self.foot[1], 4),
                "spread": round(self.spread, 4), "ended_by": self.ended_by,
                "zones": [{"zone_id": z.zone_id, "inside_frames": z.inside, "dwell_ms": z.dwell_ms,
                           "outcome": z.outcome, "why": z.why} for z in self.zones]}


@dataclass(frozen=True)
class FrameOverlay:
    """One frame's decisions, with what the pictures show beside them: recent entries and stops, the last holds."""

    frame: FrameRef
    video: str | None
    occupancy: str | None
    detector: str | None
    decisions: tuple[ZoneDecision, ...]
    cut: int  # decisions not kept (bound)
    recent: tuple[tuple[int, ZoneDecision], ...] = ()  # (age in ms at this frame, decision), newest first
    holds: tuple[Hold, ...] = ()  # newest first


@dataclass(frozen=True)
class Plan:
    """What to draw into a picture of ``width`` x ``height``: pixels and text only."""

    width: int
    height: int
    zones: tuple[tuple[str, tuple[Pixel, ...]], ...]
    boxes: tuple[tuple[Pixel, Pixel, BGR], ...]
    points: tuple[tuple[Pixel, BGR], ...]
    lines: tuple[str, ...]


def pixel(x: float, y: float, width: int, height: int) -> Pixel:
    """The pixel of a ``width`` x ``height`` picture that holds the point (x, y), fractions of the whole picture."""
    return min(width - 1, max(0, int(x * width))), min(height - 1, max(0, int(y * height)))


def plan(overlay: FrameOverlay, zones: Sequence[ZoneConfig], width: int, height: int) -> Plan:
    """The marks and text for ``overlay`` in a picture of ``width`` x ``height`` (the whole frame, scaled)."""
    frame = overlay.frame
    drawn = tuple((zone.zone_id, tuple(pixel(x, y, width, height) for x, y in zone.points)) for zone in zones)
    by_track: dict[TrackKey, list[ZoneDecision]] = {}
    for decision in overlay.decisions:  # only this frame's own detections are drawn; the others are text
        if _of_frame(decision, frame) and decision.box is not None and decision.anchor is not None:
            by_track.setdefault(decision.track, []).append(decision)
    boxes: list[tuple[Pixel, Pixel, BGR]] = []
    points: list[tuple[Pixel, BGR]] = []
    for decisions in by_track.values():  # one box and one cross per track, whatever the number of zones
        box = decisions[0].box
        assert box is not None
        boxes.append((pixel(box.x1, box.y1, width, height), pixel(box.x2, box.y2, width, height),
                      GREEN if decisions[0].confirmed else GREY))
        shown = max(decisions, key=lambda d: _RANK.get(d.label, 0))
        assert shown.anchor is not None
        points.append((pixel(*shown.anchor, width, height), POINT_COLOURS.get(shown.label, GREY)))
    by_zone = {zone.zone_id: zone for zone in zones}
    size = f"{frame.native_width}x{frame.native_height}"
    scaled = "" if (width, height) == (frame.native_width, frame.native_height) else f", shown {width}x{height}"
    lines = [f"ZONE CHECK (diagnostic; nothing saved)  frame {frame.stream_epoch}-{frame.frame_seq}  {size}{scaled}"]
    for zone in list(zones)[:2]:
        corners = " ".join(f"({x:.3f},{y:.3f})" for x, y in zone.points)
        lines.append(f"zone {_name(zone.zone_id)}: {corners} min {zone.min_duration_s:g}s gap {zone.gap_tolerance_s:g}s")
    if len(zones) > 2:
        lines[-1] = f"zone {_name(zones[1].zone_id)} and {len(zones) - 2} more zones (all drawn)"
    state = f"video {overlay.video or '?'}, occupancy {overlay.occupancy or '?'}"
    if overlay.detector not in (None, "available"):
        state += f"; detector {overlay.detector} on this frame"
    elif not zones:
        state += "; no enabled zone: nothing is decided"
    elif not by_track:
        state += "; no person box on this frame"
    lines.append(state)
    ordered = sorted(overlay.decisions, key=lambda d: (not _of_frame(d, frame) or d.box is None, d.label == NOT_NEW))
    texts = [describe(d, by_zone.get(d.zone_id)) for d in ordered]
    if len(texts) > 2 or overlay.cut:
        texts = texts[:1] + [f"... {len(texts) - 1 + overlay.cut} more decisions on this frame"]
    lines += texts
    if overlay.recent:
        age, newest = overlay.recent[0]
        more = f" (+{len(overlay.recent) - 1})" if len(overlay.recent) > 1 else ""
        lines.append(f"recent ({age / 1000:.1f} s ago{more}): " + describe(newest, by_zone.get(newest.zone_id)))
    for index, hold in enumerate(overlay.holds[:HOLDS_SHOWN]):
        lines.append(("LAST HOLD " if index == 0 else "EARLIER ") + describe_hold(hold))
    room = max(10, (width - 8) // CHAR_PX)  # characters that fit: a longer line is cut, and says so with "~"
    lines = [line if len(line) <= room else line[:room - 1] + "~" for line in lines[:MAX_LINES]]
    return Plan(width, height, drawn, tuple(boxes), tuple(points), tuple(lines))


def _of_frame(decision: ZoneDecision, frame: FrameRef) -> bool:
    """Whether ``decision`` was made on a detection in ``frame`` (its stream epoch and sequence)."""
    return decision.frame_seq == frame.frame_seq and decision.track.stream_epoch == frame.stream_epoch


def _name(zone_id: str) -> str:
    return zone_id if len(zone_id) <= NAME_CHARS else zone_id[:NAME_CHARS - 1] + "~"


def _s(seconds: float | None) -> str:
    return "?" if seconds is None else f"{seconds:.2f}"


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def describe(decision: ZoneDecision, zone: ZoneConfig | None) -> str:
    """One decision as a line of text, e.g. '#3 C 0.81 foot (0.447,0.934) IN Doorway: dwell 0.65 of 1.00 s'."""
    name = _name(decision.zone_id)
    least = zone.min_duration_s if zone is not None else float("nan")
    tolerance = zone.gap_tolerance_s if zone is not None else float("nan")
    presence = None if decision.presence_ms is None else decision.presence_ms / 1000
    unseen = None if decision.unseen_ms is None else decision.unseen_ms / 1000
    head = f"#{decision.track.track_id}"
    if decision.confirmed is not None:
        head += " C" if decision.confirmed else " T"
    if decision.confidence is not None:
        head += f" {decision.confidence:.2f}"
    if decision.anchor is not None:
        head += f" foot ({decision.anchor[0]:.3f},{decision.anchor[1]:.3f})"
    # what of a presence is kept while the person is out of the zone or unseen; a value not given reads "?"
    kept = "" if presence is None else f": dwell {_s(presence)} s kept, {_s(unseen)} of {tolerance:.2f} s"
    label = decision.label
    if label == STARTED:
        text = f"IN {name}: dwell 0.00 of {least:.2f} s (starts)"
    elif label == COUNTING:
        text = f"IN {name}: dwell {_s(presence)} of {least:.2f} s"
    elif label == ENTERED:
        text = f"ENTERED {name} after {_s(presence)} s"
    elif label == INSIDE:
        text = f"IN {name} (entered; {_s(presence)} s)"
    elif label == OUTSIDE:
        text = f"OUT of {name}{kept}" + (" out" if kept else "")
    elif label == NOT_CONFIRMED:
        text = f"not counted: track not confirmed (foot {'in' if decision.inside else 'out of'} {name})"
    elif label == OUTSIDE_SCHEDULE:
        text = f"not counted: {name} is outside its schedule"
    elif label == NOT_NEW:
        text = f"not detected on this frame{kept}" + (" unseen" if kept else "")
    elif label == PREDICTION:
        text = "a tracker prediction: not counted"
    elif label in (RESET, ENDED):
        why = _WHY.get(decision.why or "", decision.why or "?").format(tol=tolerance)
        what = f"dwell RESET in {name} after {_s(presence)} s" if label == RESET else f"presence in {name} ENDED"
        text = f"{what}: {why}"
    else:
        text = label
    return f"{head} {text}"


def describe_hold(hold: Hold) -> str:
    """One hold as a line of text: when, how long, who, the outcome first, then the zone's frames, dwell and foot."""
    zone = max(hold.zones, key=lambda z: (len(OUTCOMES) - OUTCOMES.index(z.outcome), z.inside), default=None)
    if zone is None:
        result = "no zone decided"
    else:
        outcome = _HOLD_WORDS.get(zone.outcome)
        if outcome is None:  # reset or ended during the hold
            outcome = f"{zone.outcome.upper()} ({_SHORT_WHY.get(zone.why or '', zone.why or '?')})"
        dwell = "-" if zone.dwell_ms is None else f"{zone.dwell_ms / 1000:.2f}"
        result = f"{outcome} {_name(zone.zone_id)} in {zone.inside}/{hold.frames} dwell {dwell}"
    return (f"{hold.start_utc:%H:%M:%S}Z {hold.seconds:.1f}s #{hold.track.track_id} {result} "
            f"foot {hold.foot[0]:.3f},{hold.foot[1]:.3f}+/-{hold.spread:.3f}")


Renderer = Callable[[Any, Plan], Any]


def render(image: Any, drawing: Plan) -> Any:
    """Device drawer: draws ``drawing`` into ``image`` (a BGR array of its size, which the caller owns); returns it."""
    import cv2  # device only; never imported by portable code paths
    import numpy as np

    line_height, scale = 13, 0.36
    band = min(drawing.height, 6 + line_height * len(drawing.lines))
    top = image[:band, :]
    cv2.addWeighted(top, 0.35, np.zeros_like(top), 0.65, 0, dst=top)  # a dark band for the text; the picture shows
    for _, points in drawing.zones:
        cv2.polylines(image, [np.array(points, dtype=np.int32)], True, YELLOW, 1, cv2.LINE_8)  # crisp, exact pixels
    for top_left, bottom_right, colour in drawing.boxes:
        cv2.rectangle(image, top_left, bottom_right, colour, 1)
    for point, colour in drawing.points:  # the foot point, over the box and the zone
        cv2.drawMarker(image, point, colour, cv2.MARKER_CROSS, 13, 2)
    for index, text in enumerate(drawing.lines):
        while len(text) > 1 and cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0] > drawing.width - 8:
            text = text[:-2] + "~"  # cut to the picture's width, and say so
        cv2.putText(image, text, (4, 12 + index * line_height), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1,
                    cv2.LINE_AA)
    return image


@dataclass
class _Tally:
    inside: int = 0
    dwell_ms: int | None = None
    entered: bool = False
    counted: bool = False
    stop: tuple[str, str | None] | None = None  # (RESET or ENDED, why) during the hold
    labels: set[str] = field(default_factory=set)


@dataclass
class _Segment:
    origin: Point
    first: FrameRef
    last: FrameRef
    frames: int = 0
    feet: deque[Point] = field(default_factory=lambda: deque(maxlen=HOLD_FEET_KEPT))
    tallies: dict[str, _Tally] = field(default_factory=dict)


class _Holds:
    """Each tracked person's current stretch of standing still, and the last HOLDS_KEPT holds (newest first)."""

    def __init__(self, zones: Sequence[ZoneConfig]) -> None:
        self._order = [zone.zone_id for zone in zones]
        self._open: dict[TrackKey, _Segment] = {}
        self.done: deque[Hold] = deque(maxlen=HOLDS_KEPT)

    def frame(self, frame: FrameRef, decisions: Sequence[ZoneDecision]) -> None:
        seen: dict[TrackKey, list[ZoneDecision]] = {}
        for decision in decisions:
            if _of_frame(decision, frame) and decision.box is not None:
                seen.setdefault(decision.track, []).append(decision)
            elif decision.label in (RESET, ENDED):
                self.stop(decision, frame.ingest_mono_ns)
        for key, own in seen.items():
            box = own[0].box
            assert box is not None
            foot = ((box.x1 + box.x2) / 2, box.y2)  # the bottom centre: the rule's default foot point
            segment = self._open.get(key)
            if segment is not None and not (abs(foot[0] - segment.origin[0]) <= HOLD_STILL
                                            and abs(foot[1] - segment.origin[1]) <= HOLD_STILL):
                self._close(key, "moved")
                segment = None
            if segment is None:
                segment = self._open[key] = _Segment(foot, frame, frame)
            segment.last = frame
            segment.frames += 1
            segment.feet.append(foot)
            for decision in own:
                tally = segment.tallies.setdefault(decision.zone_id, _Tally())
                tally.inside += 1 if decision.inside else 0
                tally.labels.add(decision.label)
                if decision.label in (STARTED, COUNTING, ENTERED, INSIDE) and decision.presence_ms is not None:
                    tally.dwell_ms = max(tally.dwell_ms or 0, decision.presence_ms)
                tally.entered = tally.entered or decision.label in (ENTERED, INSIDE)
                tally.counted = tally.counted or decision.label in (STARTED, COUNTING)
        for key, segment in list(self._open.items()):
            if key in seen:
                continue
            if segment.last.stream_epoch != frame.stream_epoch:
                self._close(key, "epoch")
            elif frame.ingest_mono_ns - segment.last.ingest_mono_ns > round(HOLD_END_S * 1e9):
                self._close(key, "unseen")

    def stop(self, decision: ZoneDecision, at_ns: int | None) -> None:
        """A presence that stopped: kept with the hold in progress, or with a hold just ended by the person's
        vanishing (the track expires about when such a hold ends); one that stops after the person moved away is
        not theirs (it is the consequence of moving away, not a cause)."""
        segment = self._open.get(decision.track)
        if segment is not None:
            segment.tallies.setdefault(decision.zone_id, _Tally()).stop = (decision.label, decision.why)
            return
        for index, hold in enumerate(self.done):
            if hold.track != decision.track:
                continue
            if hold.ended_by == "unseen" and (at_ns is None or at_ns - hold.end_ns <= round(2 * HOLD_END_S * 1e9)):
                zones = tuple(replace(z, outcome=decision.label, why=decision.why)
                              if z.zone_id == decision.zone_id and z.outcome not in (ENTERED, RESET, ENDED) else z
                              for z in hold.zones)
                self.done[index] = replace(hold, zones=zones)
            return

    def _close(self, key: TrackKey, ended_by: str) -> None:
        segment = self._open.pop(key)
        seconds = (segment.last.ingest_mono_ns - segment.first.ingest_mono_ns) / 1e9
        if seconds < HOLD_MIN_S:
            return
        xs = [foot[0] for foot in segment.feet]
        ys = [foot[1] for foot in segment.feet]
        median = (statistics.median(xs), statistics.median(ys))
        deviations = sorted(max(abs(x - median[0]), abs(y - median[1])) for x, y in zip(xs, ys))
        spread = deviations[int(0.9 * (len(deviations) - 1))]  # 90% of the foot points lie within it
        zones = []
        for zone_id in sorted(segment.tallies, key=lambda z: self._order.index(z) if z in self._order else 99):
            tally = segment.tallies[zone_id]
            why = None
            if tally.entered:
                outcome = ENTERED
            elif tally.counted and tally.stop is not None:  # a presence of this hold that stopped during it
                outcome, why = tally.stop
            elif tally.counted:
                outcome = "counting"
            elif tally.labels and tally.labels <= {NOT_CONFIRMED}:
                outcome = NOT_CONFIRMED
            elif OUTSIDE_SCHEDULE in tally.labels:
                outcome = OUTSIDE_SCHEDULE
            else:
                outcome = OUTSIDE
            zones.append(ZoneHold(zone_id, tally.inside, tally.dwell_ms, outcome, why))
        self.done.appendleft(Hold(key, segment.first.frame_seq, segment.last.frame_seq, segment.first.ingest_utc,
                                  segment.last.ingest_utc, segment.last.ingest_mono_ns, seconds, segment.frames,
                                  median, spread, ended_by, tuple(zones)))


class ZoneOverlay:
    """The runtime's record of the zone rules' decisions per frame, and the live view's source of evaluated frames.

    The runtime loop calls ``record`` for each step's output and puts a frame into ``frames`` after its own step was
    recorded; the live view's encoder thread calls ``annotator``. Thread-safe.
    """

    def __init__(self, zones: Sequence[ZoneConfig], *, draw: Renderer = render, frames_kept: int = FRAMES_KEPT) -> None:
        if frames_kept < 1:
            raise ValueError("frames_kept must be at least 1")
        self.zones = tuple(zone for zone in zones if zone.enabled)
        self.frames = RecentFrames(capacity=1)  # the live view's frames: each one put only after its decisions
        self._draw = draw
        self._frames_kept = frames_kept
        self._lock = threading.Lock()
        self._kept: OrderedDict[FrameKey, FrameOverlay] = OrderedDict()
        self._recent: deque[tuple[int, ZoneDecision]] = deque(maxlen=MAX_RECENT)  # (frame time ns, decision)
        self._holds = _Holds(self.zones)
        self._counts: Counter[str] = Counter()
        self._newest_ns: int | None = None
        self._frames_recorded = 0
        self._missing = 0

    def record(self, frame: FrameRef | None, decisions: Sequence[ZoneDecision], *, video: str | None = None,
               occupancy: str | None = None, detector: str | None = None) -> None:
        """One step's decisions: a frame's (``frame``), or a step's without a frame (None; only its stops count)."""
        with self._lock:
            noted = [d for d in decisions if d.label in (ENTERED, RESET, ENDED)]
            if frame is None:  # a step without a frame decides on no detection: its stops are what it adds
                for decision in noted:
                    self._counts[decision.label] += 1
                    self._recent.appendleft((self._newest_ns or 0, decision))
                    self._holds.stop(decision, self._newest_ns)
                return
            now = frame.ingest_mono_ns
            self._newest_ns = now if self._newest_ns is None else max(self._newest_ns, now)
            for decision in decisions:
                self._counts[decision.label] += 1
            for decision in noted:
                self._recent.appendleft((now, decision))
            self._holds.frame(frame, decisions)
            recent = tuple((max(0, now - at) // 1_000_000, decision) for at, decision in self._recent
                           if now - at <= round(RECENT_S * 1e9))
            kept = tuple(decisions[:MAX_DECISIONS])
            overlay = FrameOverlay(frame, video, occupancy, detector, kept, len(decisions) - len(kept), recent,
                                   tuple(self._holds.done)[:HOLDS_SHOWN])
            self._kept[frame.key] = overlay
            self._kept.move_to_end(frame.key)
            while len(self._kept) > self._frames_kept:
                self._kept.popitem(last=False)
            self._frames_recorded += 1

    def overlay(self, key: FrameKey) -> FrameOverlay | None:
        with self._lock:
            return self._kept.get(key)

    def annotator(self, frame: FrameRef) -> Callable[[Any], Any]:
        """For the live view's encoder: a function that draws ``frame``'s own decisions into its scaled picture.
        EncodeError (no picture) when they are no longer kept, never another frame's; and for a picture that is not
        the whole frame, where the fractions would not hold."""
        if not frame.whole_picture:
            raise EncodeError("zone_overlay_not_whole_picture")
        overlay = self.overlay(frame.key)
        if overlay is None:
            with self._lock:
                self._missing += 1
            raise EncodeError("zone_overlay_missing")

        def draw(image: Any) -> Any:
            height, width = int(image.shape[0]), int(image.shape[1])
            return self._draw(image, plan(overlay, self.zones, width, height))

        return draw

    def bounds(self) -> dict[str, Any]:
        """For the run's startup line: that pictures are annotated, and the bounds (numbers only)."""
        return {"annotated_live_view": True, "frames_kept": self._frames_kept, "max_decisions": MAX_DECISIONS,
                "holds_kept": HOLDS_KEPT, "hold_feet_kept": HOLD_FEET_KEPT, "zones": len(self.zones)}

    def summary(self) -> dict[str, Any]:
        """For the status page: decisions by label (those of frames, and stops between frames), frames recorded,
        pictures refused, and the last holds, newest first (numbers and fixed labels only)."""
        with self._lock:
            return {"frames_recorded": self._frames_recorded, "frames_kept": len(self._kept),
                    "pictures_without_decisions": self._missing,
                    "decisions": {label: self._counts[label] for label in DECISIONS if self._counts[label]},
                    "holds": [hold.summary() for hold in self._holds.done]}


# ---------------------------------------------------------------- the zones as the dashboard shows them (beta.2 S3)


def saved(zones: Sequence[ZoneConfig]) -> list[dict[str, Any]]:
    """Each configured zone as it is saved, enabled or not, in the configuration's order: numbers and fixed labels,
    and the zone's own name. ``polygon`` is the saved one, point for point; ``anchor`` names the box point its rule
    tests (rules.geometry.Anchor)."""
    return [{"zone_id": zone.zone_id, "rule": zone.rule, "enabled": zone.enabled, "anchor": zone.anchor,
             "polygon": [[x, y] for x, y in zone.points], "min_duration_s": zone.min_duration_s,
             "gap_tolerance_s": zone.gap_tolerance_s, "severity": zone.severity,
             "scheduled": zone.schedule is not None, "revision": zone.revision,
             **({} if zone.line is None else {"line": line_shown(zone.line)})} for zone in zones]


def line_shown(line: Any) -> dict[str, Any]:
    """A zone's threshold line for the page (beta.2 doorway batch): its ends, which side is inside, its dead band,
    and where "inside" and "outside" are written beside it (``rules.line.Line.label_points``: the rule's own sides,
    so that the page never works out which side is which)."""
    inside, outside = Line((line.a[0], line.a[1]), (line.b[0], line.b[1]), line.inside, line.dead_band).label_points()
    return {"a": list(line.a), "b": list(line.b), "inside": line.inside, "dead_band": line.dead_band,
            "inside_at": [round(inside[0], 4), round(inside[1], 4)],
            "outside_at": [round(outside[0], 4), round(outside[1], 4)]}


def tested(box: NormalizedBox, zones: Sequence[ZoneConfig], active: Sequence[bool] | None = None) -> list[dict[str, Any]]:
    """For a person box, what each enabled zone's rule tests: the point (``anchor_point``, the rule's own call),
    whether it is in the zone's polygon (``contains``, the rule's own test), and whether the zone's schedule is
    active (``active``, one per zone of ``zones``; None: every zone is, as one without a schedule always is). A
    disabled zone has no rule."""
    out = []
    for index, zone in enumerate(zones):
        if zone.enabled:
            point = anchor_point(box, zone.anchor_kind)
            out.append({"zone_id": zone.zone_id, "point": [point[0], point[1]], "inside": contains(zone.points, point),
                        "active": True if active is None else bool(active[index])})
    return out


def frame_token(frame: FrameRef) -> str:
    """A frame as the live view names its picture: <stream epoch>-<frame sequence>."""
    return f"{frame.stream_epoch}-{frame.frame_seq}"


@dataclass(frozen=True)
class _Seen:
    """One published person of one frame, reduced to what the marks need (no identity is kept)."""

    track_id: int
    box: NormalizedBox
    confirmed: bool
    predicted: bool
    detected: bool  # on this very frame; otherwise the box is its last detection's


@dataclass(frozen=True)
class _Kept:
    """One processed frame's people (at most MAX_PEOPLE; ``total`` says how many there were)."""

    key: FrameKey
    stream: Any
    token: str
    ingest_mono_ns: int
    ingest_utc: datetime
    people: tuple[_Seen, ...]
    total: int
    size: tuple[int, int] = (0, 0)  # the frame's own size in source pixels (native width, native height)


class ZoneView:
    """The configured zones and, per processed frame, the people the runtime published on it, for the dashboard's own
    drawing (see the module's notes). The runtime loop calls ``record``; the status page's threads call ``saved`` and
    ``marks``. Thread-safe; the loop's part is a few assignments under the lock."""

    def __init__(self, zones: Sequence[ZoneConfig], *, frames_kept: int = FRAMES_KEPT, trail: Any = None) -> None:
        if frames_kept < 1:
            raise ValueError("frames_kept must be at least 1")
        self.zones = tuple(zones)
        # beta.2 doorway batch: the short trail of measured foot points (framing.FootTrail; None: none is kept). It is
        # given each processed frame's people as this view keeps them: a few assignments on the loop, no geometry.
        self.trail = trail
        # each scheduled zone's schedule, built once, as its rule builds it (rules.zones.ZoneRule)
        self._schedules = tuple(zone.schedule.build() if zone.schedule is not None else None for zone in self.zones)
        self._frames_kept = frames_kept
        self._changed = threading.Condition()
        self._kept: OrderedDict[FrameKey, _Kept] = OrderedDict()

    def saved(self) -> list[dict[str, Any]]:
        return saved(self.zones)

    def record(self, frame: FrameRef, people: Sequence[Any], detected: Collection[int] | None = None) -> None:
        """The people (live_state.PersonState) published for ``frame``, a frame the tracker processed. ``detected``:
        the track numbers the tracker reported on this very frame (None: every published one). A current track that
        is not among them was missed on this frame: its box is its last detection's, and the rule does not count it
        again."""
        seen = tuple(_Seen(person.track_id, person.box, person.status is TrackStatus.CONFIRMED, bool(person.predicted),
                           detected is None or person.track_id in detected) for person in people[:MAX_PEOPLE])
        kept = _Kept(frame.key, frame.stream, frame_token(frame), frame.ingest_mono_ns, frame.ingest_utc, seen,
                     len(people), (frame.native_width, frame.native_height))
        if self.trail is not None:
            self.trail.record(frame, seen)
        with self._changed:
            self._kept[kept.key] = kept
            self._kept.move_to_end(kept.key)
            while len(self._kept) > self._frames_kept:
                self._kept.popitem(last=False)
            self._changed.notify_all()

    def _find(self, key: FrameKey, stream: Any, ingest_mono_ns: int) -> tuple[_Kept | None, bool]:
        """(the result to give for a picture of that frame, whether a later result could still be its own): its own
        frame's; else the newest one of the same stream that is not newer than the picture and at most
        MARKS_MAX_LAG_MS older. Its own can still come only while no frame of its stream at or after it has one."""
        own = self._kept.get(key)
        if own is not None:
            return own, False
        earlier, pending = None, True
        for kept in reversed(self._kept.values()):
            if kept.stream != stream:
                continue
            if kept.ingest_mono_ns >= ingest_mono_ns:
                pending = False  # a later frame was processed: this one was skipped, or failed
            elif earlier is None and ingest_mono_ns - kept.ingest_mono_ns <= MARKS_MAX_LAG_MS * 1_000_000:
                earlier = kept
        return earlier, pending

    def marks(self, picture: FrameRef | None = None, *, wait_s: float = 0.0,
              zones: Sequence[ZoneConfig] | None = None) -> dict[str, Any] | None:
        """The marks for a picture of ``picture``: its own frame's people when that frame was processed and is still
        kept (``own``); otherwise those of the newest processed frame of the same stream that is not newer than the
        picture and at most MARKS_MAX_LAG_MS older (``lag_ms``, frame time), named by its own frame so that the page
        can say which; None when there is none (never another stream's, never a later frame's). The live view takes a
        frame before the tracker has processed it, so a picture can be asked about before its own result exists:
        ``wait_s`` (at most MARKS_WAIT_S) waits that long for it, and only while it can still come. Without
        ``picture``: the newest processed frame's. ``zones`` (the dashboard's editor, beta.2 S3): the same people
        tested against another list of zones, a draft that no rule of this run holds, by the same functions."""
        if picture is None:
            with self._changed:
                found = next(reversed(self._kept.values()), None)
        else:
            key, stream, at = picture.key, picture.stream, picture.ingest_mono_ns  # built outside the lock
            deadline = time.monotonic() + min(max(wait_s, 0.0), MARKS_WAIT_S)
            with self._changed:
                while True:
                    found, pending = self._find(key, stream, at)
                    left = deadline - time.monotonic()
                    if not pending or left <= 0:
                        break
                    self._changed.wait(left)
        if found is None:
            return None
        own = picture is None or found.key == picture.key
        lag_ms = 0 if picture is None else max(0, picture.ingest_mono_ns - found.ingest_mono_ns) // 1_000_000
        if zones is None:
            zones, schedules = self.zones, self._schedules
        else:
            schedules = tuple(zone.schedule.build() if zone.schedule is not None else None for zone in zones)
        active = [schedule is None or schedule.active_at(found.ingest_utc) for schedule in schedules]
        return {"frame": found.token, "own": own, "lag_ms": lag_ms,
                "people": [person_marks(person, zones, active) for person in found.people],
                "more": max(0, found.total - len(found.people)),
                # beta.2 doorway batch: the frame's size in source pixels, for the editor's one-pixel steps and its
                # magnified corner (every other number here stays a fraction of the whole picture)
                "size": [found.size[0], found.size[1]]}


def marks_of_held(people: object, zones: Sequence[ZoneConfig], at: datetime) -> list[dict[str, Any]]:
    """The marks of the people of a frame that a page holds (the editor's held frame, beta.2 S3), against ``zones`` (its
    draft): the boxes are those the device gave the page with that frame, sent back because the device keeps a frame's
    people only for a few seconds; the tested points and the verdicts are made here, by the rule's own functions, as
    for a live picture, with each zone's schedule judged at ``at``, the held frame's time. ValueError for anything
    that is not such a list (at most MAX_PEOPLE people: a track number, a box of four fractions, three flags)."""
    if not isinstance(people, list) or len(people) > MAX_PEOPLE:
        raise ValueError("people")
    seen = []
    for person in people:
        if (not isinstance(person, dict) or set(person) != {"track_id", "box", "confirmed", "predicted", "detected"}
                or isinstance(person["track_id"], bool) or not isinstance(person["track_id"], int)
                or not 0 <= person["track_id"] < 2**31 or not isinstance(person["box"], list) or len(person["box"]) != 4
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in person["box"])
                or not all(isinstance(person[flag], bool) for flag in ("confirmed", "predicted", "detected"))):
            raise ValueError("person")
        x1, y1, x2, y2 = (float(v) for v in person["box"])
        try:
            box = NormalizedBox(x1=x1, y1=y1, x2=x2, y2=y2)
        except Exception:  # noqa: BLE001 - not a box of the picture
            raise ValueError("box") from None
        seen.append(_Seen(person["track_id"], box, person["confirmed"], person["predicted"], person["detected"]))
    schedules = [zone.schedule.build() if zone.schedule is not None else None for zone in zones]
    active = [schedule is None or schedule.active_at(at) for schedule in schedules]
    return [person_marks(person, zones, active) for person in seen]


def person_marks(person: Any, zones: Sequence[ZoneConfig], active: Sequence[bool] | None = None) -> dict[str, Any]:
    """One published person for the page: the box the rule was given, its bottom centre (the foot point, the rule's
    default), what each enabled zone's rule tests in it, and whether the rule counts this detection at all
    (``counted``): only a confirmed track's real detection on this very frame, not a tracker prediction and not a
    track the detector missed on it. A zone counts it only while its schedule is active too (``zones[].active``).
    ``person``: what ``ZoneView.record`` kept, or a live_state.PersonState (then taken as detected on its frame)."""
    box = person.box
    foot = anchor_point(box, Anchor.BOTTOM_CENTER)
    confirmed = person.confirmed if isinstance(person, _Seen) else person.status is TrackStatus.CONFIRMED
    detected = person.detected if isinstance(person, _Seen) else True
    predicted = bool(person.predicted)
    return {"track_id": person.track_id, "confirmed": confirmed, "predicted": predicted, "detected": detected,
            "counted": confirmed and detected and not predicted, "box": [box.x1, box.y1, box.x2, box.y2],
            "foot": [foot[0], foot[1]], "zones": tested(box, zones, active)}
