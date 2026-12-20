"""A zone's optional threshold line: directional entry and exit (beta.2 doorway batch, item 5).

A zone polygon says where a person is. It does not say which way they went: a presence that begins with a new track
inside the zone has no observed entry, and one that ends with a lost track has no observed exit. A threshold line is a
finite segment across the way in, with one side named inside. A track *crosses* it only when all of this was
measured:

- **Both sides.** The track was detected beyond the dead band on one side, and later beyond it on the other. A point
  within ``dead_band`` of the line is on neither side: a person who stands on the line, or whose box jitters across
  it, crosses nothing. After a crossing the track is armed on the side it reached, and only a detection beyond the
  band on the other side can cross again.
- **The segment.** The path of its tested points (straight from each detection to the next) last crossed the line,
  before the track was measured beyond the band on the other side, within the finite segment itself (its ends
  included). A track that reaches the other side around an end of the line did not go through it, even if its path
  met the segment earlier while it wavered inside the band. A detection exactly on the line is on the side of the
  one before it: the path crosses where it leaves the line.
- **Without a break.** Every processed frame in between had a confirmed, real detection of this track: no frame
  without it (a lost or predicted track), no tentative detection, no two detections further apart than the zone's gap
  tolerance, no jump (two consecutive boxes overlapping less than the identity rule's ``min_step_iou``, unless the
  box lies where the track's own measured motion carries it: beta.2 fix14, ``geometry.carried``), no detection whose
  box was shorter so that the person's side of the line is not measured (``SHORTER``, as the zone's rule finds it), and no other
  confirmed person's box overlapping it by the identity rule's ``overlap_iou`` or more (whose box is whose is then
  not certain), on the detection the crossing starts from as on every one after it. The values are
  ``identity.continuity.ContinuityPolicy``'s own; nothing is joined by nearness, track number or time, and no name
  is read.

Anything else that puts a track on the other side is a change of side that is **not confirmed**, counted with its
reason (``BREAKS``, or ``endpoint``) and never treated as a crossing. A new stream epoch, an expired track, and a
zone taken into use anew start from nothing: a track first seen on the inside crossed nothing.

**What a crossing is used for.** It raises no alert and opens no case: the zone's rule is unchanged (a presence of
the zone's minimum time in its polygon). The line is where the operator drew it, on the zone's edge or not, so a
crossing alone says nothing of the polygon: a confirmed inward crossing is how a presence *began* only for a track
that came into the polygon from clear of the zone (outside it by more than the zone rule's edge margin), followed
without a break, and a confirmed outward crossing is how one *ended* only if the track was then measured clear of
the zone and not on the line's inside again (``rules.zones``). Every other crossing is counted as a crossing and
says nothing of entering or leaving, and a count of crossings is not a count of visits: one presence can hold two
inward crossings. The counts are published with the runtime's status.

Geometry is in fractions of the whole picture, x to the right, y downwards, as zones are. A side is named as one
looks along the line from ``a`` to ``b`` *on the picture*. Not thread-safe: the zone rule calls it on the runtime's
loop. Bounded by the current tracks.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ..contracts import NormalizedBox, TrackKey
from ..identity.continuity import ContinuityPolicy, iou
from .geometry import Move, Point, carried, centre

SIDE_IN, SIDE_OUT = "in", "out"
CROSSED_IN, CROSSED_OUT, UNCONFIRMED = "crossed_in", "crossed_out", "unconfirmed"
# Why a change of side is not a confirmed crossing: the evidence of one continuously measured track lapsed (BREAKS),
# or its path did not meet the finite segment (ENDPOINT).
GAP, UNMEASURED, TENTATIVE, JUMP, OVERLAP = "gap", "unmeasured", "tentative", "jump", "overlap"
# beta.2 fix14: on some detection the track's box was shorter than its latest box in the zone, so that with that box's
# proportions it would have tested a point on another side of the line (the legs hidden): the zone's rule says so
# (``rules.zones``), and where the person stood on that detection is not taken
SHORTER = "shorter"
BREAKS = (GAP, UNMEASURED, TENTATIVE, JUMP, OVERLAP, SHORTER)
ENDPOINT = "endpoint"
_ON_THE_END = 1e-9  # a crossing point this close to an end of the segment is on it (arithmetic, not a tolerance of place)
LABEL_OFFSET = 0.05  # how far from the line's middle the page writes "inside" and "outside" (label_points)


@dataclass(frozen=True)
class Line:
    a: Point
    b: Point
    inside: str  # "left" or "right" of a -> b, as seen on the picture
    dead_band: float

    def signed(self, point: Point) -> float:
        """The point's distance from the line through ``a`` and ``b``, positive on the inside."""
        (ax, ay), (bx, by) = self.a, self.b
        length = math.hypot(bx - ax, by - ay)
        # with y downwards, a positive cross product is the right-hand side of a -> b on the picture
        right = ((bx - ax) * (point[1] - ay) - (by - ay) * (point[0] - ax)) / length
        return right if self.inside == "right" else -right

    def through(self, before: Point, after: Point) -> bool:
        """For a straight step that leaves one side of the line for the other (``before`` may lie on the line
        itself): whether it meets the line within the finite segment, its ends included."""
        d0, d1 = self.signed(before), self.signed(after)
        if d0 == d1:
            return False  # along the line, or no step at all: nothing is crossed
        t = d0 / (d0 - d1)
        x, y = before[0] + t * (after[0] - before[0]), before[1] + t * (after[1] - before[1])
        (ax, ay), (bx, by) = self.a, self.b
        along = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)
        return -_ON_THE_END <= along <= 1.0 + _ON_THE_END

    def side(self, point: Point) -> str | None:
        """Which side ``point`` is on, beyond the dead band; None within it."""
        distance = self.signed(point)
        return SIDE_IN if distance > self.dead_band else SIDE_OUT if distance < -self.dead_band else None

    def label_points(self) -> tuple[Point, Point]:
        """Where "inside" and "outside" are written beside the line: ``LABEL_OFFSET`` from its middle, on each side,
        kept in the picture. (The page draws these; it does not work out which side is which.)"""
        (ax, ay), (bx, by) = self.a, self.b
        length = math.hypot(bx - ax, by - ay)
        nx, ny = -(by - ay) / length, (bx - ax) / length  # towards the right-hand side
        sign = 1.0 if self.inside == "right" else -1.0
        mx, my = (ax + bx) / 2, (ay + by) / 2

        def at(direction: float) -> Point:
            return (min(1.0, max(0.0, mx + direction * nx * LABEL_OFFSET)),
                    min(1.0, max(0.0, my + direction * ny * LABEL_OFFSET)))

        return at(sign), at(-sign)


@dataclass(frozen=True)
class LineEvent:
    """A track reached the other side of the line: a confirmed crossing, or a change of side that is not one."""

    kind: str  # CROSSED_IN, CROSSED_OUT or UNCONFIRMED
    track: TrackKey
    at_ns: int
    toward: str  # the side reached: SIDE_IN or SIDE_OUT
    why: str | None = None  # for UNCONFIRMED: one of BREAKS, or ENDPOINT


@dataclass
class _Followed:
    side: str | None  # the side it is armed on: the side of its latest detection beyond the dead band
    point: Point
    box: NormalizedBox
    ns: int
    half: int = 0  # which side of the line itself its latest detection off the line lay on (1 inside, -1 outside)
    met: bool = False  # since it was armed: its path's latest crossing of the line went through the finite segment
    broken: str | None = None  # since it was armed, why the evidence of one measured track lapsed
    move: Move | None = None  # beta.2 fix14: what its box's centre did over the step that led to this detection


class LineWatch:
    """One zone's line, followed for every current track (see the module's notes)."""

    def __init__(self, line: Line, gap_tolerance_ns: int, policy: ContinuityPolicy | None = None) -> None:
        self.line = line
        self._gap_ns = gap_tolerance_ns
        self._policy = policy or ContinuityPolicy()
        # beta.2 fix15: the two bounds as they are compared: an overlap within half a millionth below a bound is at
        # it, so that boxes whose overlap is exactly the bound read the same whatever the division's last bit says
        self._step_iou = self._policy.min_step_iou - 0.5e-6
        self._overlap_iou = self._policy.overlap_iou - 0.5e-6
        self._tracks: dict[TrackKey, _Followed] = {}
        self.counts: Counter[str] = Counter()

    @property
    def followed(self) -> int:
        return len(self._tracks)

    def retain_only(self, keys: Iterable[TrackKey]) -> None:
        """Forget every track that is no longer current (expired, or of an earlier stream epoch)."""
        keep = set(keys)
        self._tracks = {key: state for key, state in self._tracks.items() if key in keep}

    def forget(self, key: TrackKey) -> None:
        self._tracks.pop(key, None)

    def missed(self, key: TrackKey) -> None:
        """A frame arrived without a detection of this current track (lost, or only predicted)."""
        state = self._tracks.get(key)
        if state is not None and state.broken is None:
            state.broken = UNMEASURED

    def tentative(self, key: TrackKey) -> None:
        """A detection of this track that is not confirmed: where it lay is not taken."""
        state = self._tracks.get(key)
        if state is not None:
            state.broken = state.broken or TENTATIVE

    def unsure(self, key: TrackKey, why: str) -> None:
        """A confirmed detection of this track whose tested point is not taken (beta.2 fix14; ``why``: one of BREAKS,
        as the zone's rule found it): the track is armed on no new side by it, and what it does next starts from a
        lapse of the evidence, as after a tentative detection."""
        state = self._tracks.get(key)
        if state is not None:
            state.broken = state.broken or why

    def observe(self, key: TrackKey, point: Point, box: NormalizedBox, at_ns: int,
                others: Sequence[NormalizedBox] = ()) -> LineEvent | None:
        """A confirmed, real detection of ``key``: ``point`` is the point the zone's rule tests, ``box`` its box,
        ``others`` the boxes of the other confirmed people detected on the same frame. Returns what it amounts to at
        the line, if anything."""
        beyond = self.line.side(point)
        distance = self.line.signed(point)
        state = self._tracks.get(key)
        # whose box is whose is not certain on this detection: evidence that starts from it starts broken
        overlapped = OVERLAP if any(iou(box, other) >= self._overlap_iou for other in others) else None
        if state is None:  # its first detection here: wherever it is, it crossed nothing
            self._tracks[key] = _Followed(beyond, point, box, at_ns, (distance > 0) - (distance < 0), False, overlapped)
            return None
        broken = state.broken
        if at_ns - state.ns > self._gap_ns:
            broken = broken or GAP
        elif (iou(state.box, box) < self._step_iou
              and not carried(state.box, state.move, box, at_ns - state.ns, self._step_iou)):
            # beta.2 fix14: unless the box lies where the track's own measured motion carries it (the zone rule's
            # test, ``geometry.carried``: the overlap of consecutive boxes of a walking person falls with the frame rate)
            broken = broken or JUMP
        broken = broken or overlapped
        half = (distance > 0) - (distance < 0) or state.half  # exactly on the line: where it was before
        met = state.met
        if state.half and half != state.half:  # this step crossed the line: through the segment, or beside it
            met = self.line.through(state.point, point)
        event = None
        side = state.side
        if beyond is not None and beyond != side:
            if side is not None:  # from one side to the other
                if met and broken is None:
                    event = LineEvent(CROSSED_IN if beyond == SIDE_IN else CROSSED_OUT, key, at_ns, beyond)
                else:
                    event = LineEvent(UNCONFIRMED, key, at_ns, beyond, broken or ENDPOINT)
            side, met, broken = beyond, False, overlapped  # armed on the side it reached
        elif beyond is not None:
            met, broken = False, overlapped  # beyond the band on the side it was armed on: armed afresh, from here
        (x0, y0), (x1, y1) = centre(state.box), centre(box)
        move = (x1 - x0, y1 - y0, at_ns - state.ns) if at_ns > state.ns else None
        self._tracks[key] = _Followed(side, point, box, at_ns, half, met, broken, move)
        if event is not None:
            self.counts[event.kind if event.kind != UNCONFIRMED else f"{UNCONFIRMED}_{event.why}"] += 1
        return event

    def view(self) -> dict[str, int]:
        """The counts since this watch began: confirmed crossings each way, and changes of side that were not
        confirmed, by reason. Numbers and fixed labels only."""
        counts = {CROSSED_IN: self.counts[CROSSED_IN], CROSSED_OUT: self.counts[CROSSED_OUT]}
        for why in (*BREAKS, ENDPOINT):
            if self.counts[f"{UNCONFIRMED}_{why}"]:
                counts[f"{UNCONFIRMED}_{why}"] = self.counts[f"{UNCONFIRMED}_{why}"]
        return counts
