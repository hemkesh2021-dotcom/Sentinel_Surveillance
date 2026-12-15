"""Track continuity for identity retention (D97; opt-in, face validation runs only: ``sentinel run --face-continuity``).

A face identity lives on a tracker's track number, and the tracker can keep a number across a detection gap, a jump or
two boxes meeting, exactly where numbers get swapped between people. A track number alone is therefore no evidence
that the same person is still under the box. ContinuityMonitor watches every processed frame's tracks and reports a
**break** for a track whenever that evidence lapses:

- **gap**: the track was missing from at least one processed frame and more than ``max_gap_ns`` passed between two of
  its detections (an occlusion, a lost detection, someone leaving while someone else arrives);
- **jump**: two consecutive detections of the track overlap less than ``min_step_iou`` (intersection over union): the
  box moved further than a person moves between two frames, so it may now cover someone else;
- **crossing** (beta.2, demo finding F1): on one frame its box overlaps another track's by at least ``overlap_iou`` and
  either (a) the two numbers could have changed hands: their boxes, taken the other way round, overlap their previous
  boxes at least as much in total as the boxes they now hold (``exchanged``), or (b) the two have passed each other: the
  side one box's centre lies on, left or right of the other's by more than ``CROSSING_DEAD_ZONE`` of the narrower box's
  width, is not the side it lay on when both were last detected (``passed``). Both tracks break.

Overlap by itself is no longer a break (it was until beta.2): two people standing or walking with their bodies
overlapping keep their numbers apart, frame after frame, and breaking on every such frame dropped every face result
that arrived about a second after its frame, however clearly the face was owned, so nobody could be recognized beside
anyone else. Where two overlapping boxes could have exchanged their numbers, or the people have passed each other, both
tracks still break, and whatever identity they had must be earned again from faces seen after it. What the geometry
cannot show is not claimed: two people who change places between two processed frames, with the tracker's numbers
following the places, look like two people standing still; there only the next face results correct it.

The two thresholds cover each other (``overlap_iou`` < ``min_step_iou``): a number moved onto a box that overlapped
the track by at least ``overlap_iou`` on the frame before is tested for an exchange there, and a number moved onto any
other box is a jump. Every value here is a PROPOSED starting value, unvalidated on the device. Box geometry only: a
break says that the evidence of continuity lapsed, never that the box now covers someone else, or whom.

What a break does is IdentityResolver's (``break_track``): the track's votes are dropped, a face result for a frame
from before the break is not counted for it (results arrive about a second late), and the identity has to be earned
again from new matches. Between breaks, votes on a continuously followed track live ``retention_ns``, a bound, instead
of the plain vote expiry: a confirmed person who looks away stays known, marked retained, while the evidence of
continuity holds and never longer than that bound. Contradicting face evidence still ends it at once; ownership,
ambiguity, thresholds and confirmations are unchanged.

Not thread-safe: EdgeCore calls it on its loop thread. Bounded by the current tracks.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum

from ..contracts import FrameRef, NormalizedBox, TrackKey, TrackObservation, TrackStatus
from ..media.clock import NS_PER_SECOND

MAX_RETENTION_NS = 600 * NS_PER_SECOND  # no configuration may keep votes longer than this


def iou(a: NormalizedBox, b: NormalizedBox) -> float:
    """Intersection over union of two normalized boxes (geometry only; equal to the pixel boxes' for one frame), also
    the landmark diagnostic's. 0.0 when the union is zero: boxes too small for their areas to be represented, which
    the box contract allows (here a jump, the safe side; the tracker drops boxes under a pixel before they get here)."""
    width = min(a.x2, b.x2) - max(a.x1, b.x1)
    height = min(a.y2, b.y2) - max(a.y1, b.y1)
    inter = width * height if width > 0 and height > 0 else 0.0
    union = (a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - inter
    return inter / union if union > 0 else 0.0


class Cause(str, Enum):
    GAP = "gap"
    JUMP = "jump"
    CROSSING = "crossing"  # beta.2: two overlapping tracks could have exchanged numbers, or passed each other


# The crossing rule's dead zone (beta.2, PROPOSED): the centres of two boxes nearer each other than this fraction of the
# narrower box's width are on no side of each other (one standing behind the other), so their jitter is no crossing
CROSSING_DEAD_ZONE = 0.25


# The identity reason a broken track shows until new matches earn an identity again (fixed text, never free text).
NOT_CARRIED = {
    Cause.GAP: "not carried over a break in tracking (a detection gap)",
    Cause.JUMP: "not carried over a break in tracking (the box jumped)",
    Cause.CROSSING: "not carried over a break in tracking (it crossed another detection)",
}
# beta.2: what a track whose face ownership became ambiguous shows until new matches earn an identity again
NOT_CARRIED_AMBIGUOUS = "not carried after its face ownership became ambiguous"


@dataclass(frozen=True)
class ContinuityPolicy:
    """PROPOSED starting values (D97), to be validated on the device; see the module docstring."""

    max_gap_ns: int = NS_PER_SECOND // 2
    overlap_iou: float = 0.3  # boxes overlapping at least this are tested for a crossing (beta.2; a break until then)
    min_step_iou: float = 0.4
    retention_ns: int = 120 * NS_PER_SECOND  # how long votes live on a continuously followed track

    def __post_init__(self) -> None:
        if self.max_gap_ns <= 0:
            raise ValueError("max_gap_ns must be positive")
        if not 0 < self.overlap_iou < self.min_step_iou <= 1:
            raise ValueError("thresholds must satisfy 0 < overlap_iou < min_step_iou <= 1")
        if not 0 < self.retention_ns <= MAX_RETENTION_NS:
            raise ValueError(f"retention_ns must be positive and at most {MAX_RETENTION_NS}")

    def numbers(self) -> dict[str, float]:
        """For the status and the startup record: the rule as configured (numbers only)."""
        return {"max_gap_s": self.max_gap_ns / NS_PER_SECOND, "overlap_iou": self.overlap_iou,
                "min_step_iou": self.min_step_iou, "retention_s": self.retention_ns / NS_PER_SECOND}


@dataclass(frozen=True)
class Break:
    key: TrackKey
    at_ns: int  # the ingest time of the frame on which the evidence lapsed
    cause: Cause


@dataclass
class _Followed:
    box: NormalizedBox
    seen_ns: int  # its latest detection's frame time
    missed: int  # processed frames without it since then
    since_ns: int  # when its current unbroken stretch began (its first detection, or its latest break)


class ContinuityMonitor:
    def __init__(self, policy: ContinuityPolicy = ContinuityPolicy(), *, require_measurements: bool = False) -> None:
        self._policy = policy
        self._require_measurements = require_measurements
        self._tracks: dict[TrackKey, _Followed] = {}
        # beta.2's crossing rule: for each pair of followed tracks, the side the first of the two (by _order) lay on of the
        # other when both were last detected outside the dead zone (+1: right, -1: left). Bounded by the current tracks'
        # pairs.
        self._sides: dict[frozenset[TrackKey], int] = {}
        self.counters: Counter[str] = Counter()

    @property
    def policy(self) -> ContinuityPolicy:
        return self._policy

    def observe(self, frame: FrameRef, persons: Sequence[TrackObservation]) -> list[Break]:
        """One processed frame and every detection on it (none when nobody was detected or the detector failed: each
        known track then counts the frame as missed). Returns the breaks found on this frame, at most one per track."""
        now = frame.ingest_mono_ns
        policy = self._policy
        causes: dict[TrackKey, Cause] = {}
        detected = [p for p in persons if not p.predicted]  # PersonTracker publishes detections only; never trust more
        previous: dict[TrackKey, NormalizedBox] = {}  # each detected track's previous detection, for the crossing rule
        for person in detected:
            followed = self._tracks.get(person.key)
            if followed is None:
                self._tracks[person.key] = _Followed(person.box, now, 0, now)
                continue
            previous[person.key] = followed.box
            if self._require_measurements and (person.status is not TrackStatus.CONFIRMED
                                               or now - followed.seen_ns > policy.max_gap_ns):
                causes[person.key] = Cause.GAP
            elif followed.missed and now - followed.seen_ns > policy.max_gap_ns:
                causes[person.key] = Cause.GAP
            elif iou(followed.box, person.box) < policy.min_step_iou:
                causes[person.key] = Cause.JUMP
            followed.box, followed.seen_ns, followed.missed = person.box, now, 0
        for i, a in enumerate(detected):
            for b in detected[i + 1:]:
                pair = frozenset((a.key, b.key))
                side = _side(a.box, b.box) if _order(a.key) < _order(b.key) else _side(b.box, a.box)
                earlier = self._sides.get(pair)
                if side:
                    self._sides[pair] = side
                overlap = iou(a.box, b.box)
                if (self._require_measurements and overlap >= 0.90
                        and (a.key not in previous or b.key not in previous
                             or iou(previous[a.key], previous[b.key]) < 0.90)):
                    # Drop carry on entering near-coincidence. Stable overlap must still allow
                    # fresh, unambiguous faces to earn the name. A swap below still breaks it.
                    causes.setdefault(a.key, Cause.CROSSING)
                    causes.setdefault(b.key, Cause.CROSSING)
                if overlap < policy.overlap_iou:
                    continue
                passed = bool(side and earlier and side != earlier)
                if passed or _exchanged(previous.get(a.key), a.box, previous.get(b.key), b.box):
                    causes.setdefault(a.key, Cause.CROSSING)
                    causes.setdefault(b.key, Cause.CROSSING)
        seen = {p.key for p in detected}
        for key, followed in self._tracks.items():
            if key not in seen:
                if self._require_measurements and not followed.missed:
                    causes[key] = Cause.GAP
                followed.missed += 1
        for key, cause in causes.items():
            self._tracks[key].since_ns = now
            self.counters[f"breaks_{cause.value}"] += 1
        return [Break(key, now, cause) for key, cause in causes.items()]

    def followed_since(self, key: TrackKey) -> int | None:
        """When the track's current unbroken stretch began (frame time), or None if it is not followed."""
        followed = self._tracks.get(key)
        return None if followed is None else followed.since_ns

    def retain_only(self, keys: Iterable[TrackKey]) -> None:
        """Forget tracks that are no longer current."""
        keep = set(keys)
        for key in [k for k in self._tracks if k not in keep]:
            del self._tracks[key]
        for pair in [p for p in self._sides if not p <= keep]:
            del self._sides[pair]

    @property
    def followed(self) -> int:
        return len(self._tracks)


def _order(key: TrackKey) -> tuple[int, int]:
    """A fixed order of a pair's two tracks (one stream's tracks differ in number), so that the side stored for the pair
    is always the same track's."""
    return key.stream_epoch, key.track_id


def _side(a: NormalizedBox, b: NormalizedBox) -> int:
    """+1 when ``a``'s centre lies right of ``b``'s, -1 left, 0 within the dead zone (CROSSING_DEAD_ZONE of the narrower
    box's width): geometry only."""
    dx = (a.x1 + a.x2) / 2 - (b.x1 + b.x2) / 2
    zone = CROSSING_DEAD_ZONE * min(a.x2 - a.x1, b.x2 - b.x1)
    return 0 if abs(dx) <= zone else 1 if dx > 0 else -1


def _exchanged(a_before: NormalizedBox | None, a_now: NormalizedBox, b_before: NormalizedBox | None,
               b_now: NormalizedBox) -> bool:
    """Whether the two numbers could have changed hands since both tracks' previous detections: the boxes taken the other
    way round overlap those previous boxes at least as much in total as the boxes each number now holds. Without a
    previous box for both (a track's first detection) there is nothing to have exchanged."""
    if a_before is None or b_before is None:
        return False
    return iou(a_before, b_now) + iou(b_before, a_now) >= iou(a_before, a_now) + iou(b_before, b_now)
