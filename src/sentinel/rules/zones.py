"""Zone rules over current person tracks (guide chapter 9; V2-13, demo form).

A zone rule watches confirmed, current tracks. A track is *in* a zone on a
frame when it was really detected on that frame (not a tracker prediction),
the anchor point of its box lies inside the zone polygon, and the frame's UTC
ingest time falls inside the zone's schedule. One continuous presence of one
track in one zone is an *episode*:

- it starts at the track's first in-zone detection;
- it becomes an observation (phase ENTERED) once in-zone detections span
  ``min_duration`` (entry persistence for ``restricted``, the dwell threshold
  for ``dwell``), at most once per episode;
- in-zone detections further apart than ``gap_tolerance`` start a new
  episode, and so does a new stream epoch (tracker IDs are per epoch);
- it ends (phase ENDED, only if it was ENTERED) when the track has not been in
  the zone for longer than ``gap_tolerance``, the track is no longer current,
  the video is not fresh (stall, outage) or the stream reconnected.

An ENDED observation's reason says what was measured, and ``end_cause`` reads it
back as a fixed label (the incident analytics and the dashboard use it): "left
the zone" only when the track was detected outside the zone after its last
detection in it. A track that is still current but was not detected again for
longer than ``gap_tolerance`` (possible when that is shorter than the track
expiry) ended "not detected for longer than the gap tolerance": nobody measured
a departure. A track that expired says whether frames went on arriving without
it ("track expired": the detector no longer found the person) or none arrived
after its last detection ("video stalled": coverage was lost before the capture
reported a disconnect). ``presences`` lists the presences that have entered and
not ended, as the rule holds them now, for a reader that must tell "still in
the zone" from "its end was never recorded".

**How a presence began, and when an exit counts as seen (beta.2 doorway batch).** A presence is a presence however
it began: the alert rule above is unchanged. What the record may say *about* it is narrower. Its ENTERED
observation's reason ends with a fixed clause that ``begin_facts`` reads back: the track was "seen entering" only
when it had been measured outside the zone, on confirmed detections no further apart than ``gap_tolerance``, for at
least ``gap_tolerance`` before its first detection in it. Measured outside for less than that, it was outside "only
briefly" (a new track's first, jittered detections look the same). A track whose first confirmed detection was
already in the zone was "first seen in the zone", with how long after the video started, reconnected or resumed when
that was within ``gap_tolerance`` (the person may have been there before the camera could show it); the same track
found in the zone again after longer than ``gap_tolerance`` without a detection was not observed in between; and a
track in the zone when its schedule began entered nothing then. None of these invents an entry. Likewise an exit:
"left the zone" is written only for a track that was still being measured outside the zone when the tolerance ran
out: detected there on the very step that ends its presence, however far apart the frames were. A track whose latest
detection was outside the zone and that was then no longer detected ended "measured outside the zone, then not
detected": one flickered box before a lost track is not a departure.
The rule keeps, per current track, the time and kind of its latest decided
detection and the start of its unbroken stretch outside the zone; nothing else, and nothing of an expired track.

**A threshold line (beta.2 doorway batch; optional, ``rules.line``).** A zone may have a finite line across the way
in, with one side named inside. It changes nothing above: no alert, no presence and no ID comes from it. A crossing
is confirmed only for a track measured without a break on both sides of the line's dead band whose path went
through the segment. The line is where the operator drew it, on the polygon's edge or not, so a crossing is tied to
the polygon before it says anything of a presence. A confirmed inward crossing shortly before a presence's first
detection in the zone, or before the presence qualifies, is how that presence began ("crossed the line inward in
view") only when its track came into the polygon from a detection outside it; a track first seen in the polygon
that crosses a line drawn through it was not seen entering the zone. A confirmed outward crossing during a presence
is written into its ENDED observation's reason, before " ended: " (``line_exit`` reads it back), only when the track
was afterwards measured outside the polygon and neither in the polygon nor on the line's inside again: then the
person was seen leaving, however the track ended. The rule counts confirmed crossings each way and changes of side
that were not confirmed, by reason (``line_view``).

Durations come from source ingest times on the monotonic clock, so they do not
move with wall-clock steps: the runtime (``EdgeCore``) passes the ingest time of
the newest frame it was given as ``now``, so a step that runs late does not end a
presence while its track is still measured, in the zone or out of it. A track
that is not detected at all is dropped when the track table lets it expire, and
that expiry reads the step's own clock: a late step can still end a presence that
way. Only schedule membership reads wall-clock time (see ``rules.schedule``).

The rule reads no identity and no scene verdict. A known person in a restricted
zone is still observed; an identity can add context to the incident but never
removes the rule observation (guide ch. 9: identity is separate from access
rules). ENTERED creates a candidate incident; the incident service (V2-14)
decides what to open, and deduplicates by ``observation_id``.

**Trace (opt-in, for the live view's zone diagnostic).** ``evaluate`` takes an
optional list; given one, the rule appends a ``ZoneDecision`` at each of its
decisions: the point it tested, whether that point is in the polygon, and what
it did with the dwell (started, counting, entered, kept while out, reset or
ended, or skipped). Without one nothing is recorded, and with one the rule
decides exactly the same: the trace is written beside its logic, never read.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from pydantic import NonNegativeInt

from ..config import ZoneConfig
from ..contracts import (
    Contract,
    FrameKey,
    Identifier,
    NormalizedBox,
    StreamIdentity,
    TrackKey,
    TrackObservation,
    TrackStatus,
    UtcDatetime,
)
from ..media.clock import MonoInstant
from .geometry import Point, anchor_point, contains
from .line import CROSSED_IN, CROSSED_OUT, SIDE_IN, Line, LineWatch
from .scene_hazard import Severity

NS_PER_MS = 1_000_000
ZONE_KINDS = {"restricted": "zone.restricted_entry", "dwell": "zone.dwell"}


class ZonePhase(str, Enum):
    ENTERED = "entered"
    ENDED = "ended"


class ZoneObservation(Contract):
    """A rule observation; the incident service turns ENTERED into a candidate incident."""

    contract_version: Literal[1] = 1
    observation_id: Identifier  # unique per episode and phase; the incident service deduplicates on it
    episode_id: Identifier  # shared by the ENTERED and ENDED observations of one presence
    kind: Literal["zone.restricted_entry", "zone.dwell"]
    phase: ZonePhase
    zone_id: Identifier
    zone_revision: Identifier
    severity: Severity
    track: TrackKey
    first_source: FrameKey  # first in-zone detection of the episode
    last_source: FrameKey  # latest in-zone detection
    first_mono_ns: NonNegativeInt
    last_mono_ns: NonNegativeInt
    observed_utc: UtcDatetime  # of the latest in-zone detection
    duration_ms: NonNegativeInt  # between the first and latest in-zone detections
    reason: str


# What a zone rule did with one track on one step (ZoneDecision.label). A detection that is not counted: PREDICTION
# (a tracker prediction), NOT_NEW (no new detection of this current track on this step), NOT_CONFIRMED (a tentative
# track), OUTSIDE (its point is not in the zone; an open presence is kept until the gap tolerance passes),
# OUTSIDE_SCHEDULE. A detection in the zone: STARTED (a presence begins), COUNTING (not yet min_duration), ENTERED
# (min_duration reached: the observation), INSIDE (after the entry). A presence that stops: RESET (it had not entered:
# nothing is recorded and the next in-zone detection starts again) or ENDED (it had: the ENDED observation), with why.
PREDICTION, NOT_NEW, NOT_CONFIRMED, OUTSIDE, OUTSIDE_SCHEDULE = (
    "prediction", "not_new", "not_confirmed", "outside", "outside_schedule")
STARTED, COUNTING, ENTERED, INSIDE, RESET, ENDED = "started", "counting", "entered", "inside", "reset", "ended"
DECISIONS = (PREDICTION, NOT_NEW, NOT_CONFIRMED, OUTSIDE, OUTSIDE_SCHEDULE, STARTED, COUNTING, ENTERED, INSIDE,
             RESET, ENDED)
# Why a presence stopped (RESET and ENDED): no in-zone detection for longer than gap_tolerance, or the track is no
# longer current (EXPIRED, STALLED, NO_VIDEO, NEW_EPOCH).
GAP, EXPIRED, NO_VIDEO, NEW_EPOCH = "gap", "expired", "no_video", "new_epoch"
# The track expired, and no frame had arrived after its last detection: the video stalled (``now`` is frame time in
# the runtime). EXPIRED is a track that expired while frames arrived without it.
STALLED = "stalled"
_NOT_IN_ZONE = {"track not confirmed": NOT_CONFIRMED, "left the zone": OUTSIDE,
                "outside the zone's schedule": OUTSIDE_SCHEDULE}
_STALLED = "no frame arrived after its last detection (video stalled)"
_GONE = {"no fresh video (stall, outage or disconnect)": NO_VIDEO, "stream reconnected (new epoch)": NEW_EPOCH,
         "track expired (not detected for the track expiry period)": EXPIRED, _STALLED: STALLED}
# A presence that ended after the gap tolerance with no detection of its track since the last one in the zone: the
# track was still current (predicted), so nothing was measured outside the zone. Not a departure.
UNDETECTED = "undetected"
_UNDETECTED = "not detected for longer than the gap tolerance"
# A presence that ended after the gap tolerance with its track's latest detection outside the zone, but not measured
# there any more when the tolerance ran out (beta.2 doorway batch): one or a few detections outside, then nothing. Not
# a departure either: a box that flickers over the zone's edge before its track is lost looks exactly like this.
OUT_UNSEEN = "out_unseen"
_OUT_UNSEEN = "measured outside the zone, then not detected"
# How a presence that had entered ended, by the text its ENDED observation's reason ends with (end_cause): OUTSIDE (it
# was measured outside the zone until the tolerance ran out: it left), NOT_CONFIRMED, OUTSIDE_SCHEDULE, UNDETECTED,
# OUT_UNSEEN, NO_VIDEO, NEW_EPOCH, EXPIRED, STALLED.
END_CAUSES = {**_NOT_IN_ZONE, **_GONE, _UNDETECTED: UNDETECTED, _OUT_UNSEEN: OUT_UNSEEN}
_ENDED = " ended: "

# How a presence began (beta.2 doorway batch; see the module's notes), as its ENTERED observation's reason says after
# "; began: " and ``begin_facts`` reads back. Only SEEN_ENTERING is a measured entry.
SEEN_ENTERING = "seen_entering"  # measured outside the zone for at least the gap tolerance, then in it, without a break
BRIEFLY_OUTSIDE = "briefly_outside"  # measured outside the zone before, for less than the gap tolerance
FIRST_SEEN_INSIDE = "first_seen_inside"  # the track's first confirmed detection was in the zone
AFTER_GAP = "after_gap"  # the same track, in the zone again after longer than the gap tolerance without a detection
SCHEDULE_BEGAN = "schedule_began"  # already in the zone when its schedule began
LINE_IN = "line_in"  # crossed the zone's threshold line inward, confirmed (rules.line): a measured entry
BEGINS = (SEEN_ENTERING, BRIEFLY_OUTSIDE, FIRST_SEEN_INSIDE, AFTER_GAP, SCHEDULE_BEGAN, LINE_IN)
ENTRIES_SEEN = (SEEN_ENTERING, LINE_IN)  # the beginnings that are a measured entry
_LINE_IN = "crossed the line inward in view"
_LINE_OUT = " (crossed the line outward in view)"  # in an ENDED observation's reason, before " ended: "
# For FIRST_SEEN_INSIDE: the video had only just begun to be watched when the track was first detected (within the
# gap tolerance), so where the person was before could not be seen. Which beginning it was:
COVERAGE_STARTUP, COVERAGE_RECONNECT, COVERAGE_RESUMED = "startup", "reconnect", "resumed"
_COVERAGE_WORDS = {COVERAGE_STARTUP: "video started", COVERAGE_RECONNECT: "the stream reconnected",
                   COVERAGE_RESUMED: "video resumed"}
_BEGAN = "; began: "
_SECONDS = r"(\d+(?:\.\d)?) s"
_BEGAN_TEXTS = (
    (SEEN_ENTERING, re.compile(rf"seen entering \(measured outside the zone for {_SECONDS} before\)")),
    (BRIEFLY_OUTSIDE, re.compile(rf"measured outside the zone for only {_SECONDS} before \(entry not confirmed\)")),
    (AFTER_GAP, re.compile(rf"detected in the zone again after {_SECONDS} without a detection \(no entry observed\)")),
    (SCHEDULE_BEGAN, re.compile(r"already in the zone when its schedule began \(no entry observed\)")),
    (LINE_IN, re.compile(re.escape(_LINE_IN))),
    (FIRST_SEEN_INSIDE, re.compile(
        rf"first seen in the zone(?: {_SECONDS} after (video started|the stream reconnected|video resumed))? "
        r"\(no entry observed\)")),
)


@dataclass(frozen=True)
class BeginFacts:
    """How a presence began, read back from its ENTERED observation's reason (``begin_facts``): a BEGINS label; for
    SEEN_ENTERING and BRIEFLY_OUTSIDE how long the track had been measured outside the zone, for AFTER_GAP how long it
    had not been detected (``ms``); for FIRST_SEEN_INSIDE soon after the video began to be watched, which beginning
    (``coverage``) and how long after it (``ms``)."""

    label: str
    ms: int | None = None
    coverage: str | None = None


def line_exit(reason: str) -> bool:
    """Whether an ENDED observation's reason says that the presence's track crossed the zone's threshold line outward,
    confirmed, during the presence, and was then measured outside the zone and not in it again: the person was seen
    leaving."""
    head, found, _ = reason.rpartition(_ENDED)
    return bool(found) and head.endswith(_LINE_OUT)


def begin_facts(reason: str) -> BeginFacts | None:
    """How a presence began, from its ENTERED observation's reason; None for a reason that does not say (an earlier
    build's, or not an ENTERED reason): then nothing is known of its entry, and nothing is claimed."""
    _, found, said = reason.rpartition(_BEGAN)
    if not found:
        return None
    for label, pattern in _BEGAN_TEXTS:
        match = pattern.fullmatch(said)
        if match is None:
            continue
        ms = None if not match.groups() or match[1] is None else round(float(match[1]) * 1000)
        coverage = None
        if label == FIRST_SEEN_INSIDE and match[2] is not None:
            coverage = next(kind for kind, words in _COVERAGE_WORDS.items() if words == match[2])
        return BeginFacts(label, ms, coverage)
    return None


def end_cause(reason: str) -> str | None:
    """How a presence ended, from its ENDED observation's reason: one of END_CAUSES' labels, or None for a text this
    build does not write (another build's, or not an ENDED reason)."""
    _, found, why = reason.rpartition(_ENDED)
    return END_CAUSES.get(why) if found else None


@dataclass(frozen=True)
class ZoneDecision:
    """One decision of one zone rule about one track on one step (the opt-in trace; numbers and fixed labels only).

    ``frame_seq`` is the frame of the detection decided on, and None for a presence that stopped (RESET or ENDED),
    also when the stop was found on a detection after too long a gap; ``anchor`` the foot point the rule tested, from
    ``box``; ``inside`` whether that point is in the polygon (for a tentative track too, though it is not counted).
    ``presence_ms`` runs from the presence's first in-zone detection to its latest; ``unseen_ms`` from that latest one
    to this detection, or, for a stop or a track not detected on this step, to the rule's ``now`` (in the runtime, the
    newest frame's ingest time).
    """

    zone_id: str
    track: TrackKey
    label: str
    why: str | None = None
    frame_seq: int | None = None
    box: NormalizedBox | None = None
    anchor: Point | None = None
    inside: bool | None = None
    confirmed: bool | None = None
    confidence: float | None = None
    presence_ms: int | None = None
    unseen_ms: int | None = None


@dataclass(frozen=True)
class ZonePresence:
    """A presence that has entered and not ended, as its rule holds it now (numbers and IDs only)."""

    zone_id: str
    episode_id: str
    first_mono_ns: int  # its first in-zone detection
    last_mono_ns: int  # its latest in-zone detection


@dataclass
class _Episode:
    episode_id: str
    first: TrackObservation
    last: TrackObservation  # latest in-zone detection
    entered: bool = False
    # Why the track's latest detection did not count as in the zone; None while it has had no detection since its
    # latest one in the zone (it is in the zone, or only predicted: nothing was measured outside it).
    out_reason: str | None = None
    out_last_ns: int | None = None  # when that latest detection was (with out_reason)
    out_step: int = -1  # the rule's step on which that detection was decided (with out_reason)
    began: str = ""  # the fixed clause of how it began, for its ENTERED observation's reason
    from_outside: bool = False  # its track's detection before its first one in the zone was measured outside the polygon
    # its track crossed the threshold line outward, confirmed, then (None: not, or measured on the line's inside since)
    line_out_ns: int | None = None
    line_left: bool = False  # since that crossing its track was measured outside the polygon, and not in it again


@dataclass
class _Before:
    """A current track's latest decided detection, kept for how its next presence begins."""

    last_ns: int  # when it was
    kind: str  # "in", "out" (confirmed, outside the polygon), "unconfirmed" or "unscheduled"
    out_since_ns: int | None = None  # the start of its unbroken stretch of "out" detections, while kind is "out"


class ZoneRule:
    """One configured zone. Bounded: one episode per current track."""

    def __init__(self, zone: ZoneConfig) -> None:
        self.zone = zone
        self._kind = ZONE_KINDS[zone.rule]
        self._polygon = zone.points
        self._anchor = zone.anchor_kind
        self._schedule = zone.schedule.build() if zone.schedule is not None else None
        self._severity = Severity(zone.severity)
        self._revision = zone.revision
        self._episodes: dict[TrackKey, _Episode] = {}
        self._seen: dict[TrackKey, int] = {}  # latest processed detection time per current track
        self._before: dict[TrackKey, _Before] = {}  # each current track's latest decided detection (how a presence begins)
        # The rule's steps, counted: an exit is "seen" only if its track was detected outside the zone on the very
        # step that ends its presence (still measured there when the tolerance ran out), however far apart frames are.
        self._step = 0
        # When the video last began to be watched (the first decision with a live stream after none), and as what.
        self._live: StreamIdentity | None = None  # the stream of the latest decision (None: no live video then)
        self._last_stream: tuple[str, str, str, int] | None = None  # the latest live stream, whatever came since
        self._coverage_since_ns: int | None = None
        self._coverage_kind: str | None = None
        # Beta.2 doorway batch: the zone's threshold line, if it has one, followed for every current track; and each
        # current track's latest confirmed inward crossing (for how its next presence began).
        line = zone.line
        self._line = None if line is None else LineWatch(
            Line((line.a[0], line.a[1]), (line.b[0], line.b[1]), line.inside, line.dead_band), zone.gap_tolerance_ns)
        self._line_in: dict[TrackKey, int] = {}
        self._frame_ns: int | None = None  # the newest moment decided up to with live video (a new frame moves it)

    @property
    def active_episodes(self) -> int:
        return len(self._episodes)

    def line_view(self) -> dict[str, int] | None:
        """The threshold line's counts since this rule began (``rules.line.LineWatch.view``); None without a line."""
        return None if self._line is None else self._line.view()

    def presences(self) -> list[ZonePresence]:
        """The presences that have entered and not ended (at most one per current track)."""
        return [ZonePresence(self.zone.zone_id, episode.episode_id, episode.first.observed_mono_ns,
                             episode.last.observed_mono_ns)
                for episode in self._episodes.values() if episode.entered]

    def evaluate(
        self,
        tracks: Sequence[TrackObservation],
        live: StreamIdentity | None,
        now: MonoInstant,
        trace: list[ZoneDecision] | None = None,
    ) -> list[ZoneObservation]:
        """Call on every runtime step with the current tracks (empty while video is not live). ``now`` is the time
        a presence's gap is measured to: the newest frame's ingest time in the runtime (see the module's notes).
        ``trace``: a list to append this step's decisions to (the opt-in diagnostic); None records nothing."""
        out: list[ZoneObservation] = []
        current = {track.key: track for track in tracks}
        self._step += 1
        self._note_coverage(live, now)
        for key in list(self._episodes):
            if key not in current:
                episode = self._episodes.pop(key)
                # no frame since this track's latest detection: it expired because the video stalled
                why = self._gone_reason(key, live, stalled=now.ns <= self._seen.get(key, -1))
                out += self._ended(episode, why)
                if trace is not None:
                    trace.append(self._stopped(key, episode, _GONE[why], now.ns))
        self._seen = {key: ns for key, ns in self._seen.items() if key in current}
        self._before = {key: before for key, before in self._before.items() if key in current}
        if self._line is not None:
            self._line.retain_only(current)
            self._line_in = {key: ns for key, ns in self._line_in.items() if key in current}
        # the confirmed people really detected on this step: whose box overlaps whose, at the line
        others = [] if self._line is None else [
            (key, track.box) for key, track in current.items()
            if not track.predicted and track.status is TrackStatus.CONFIRMED
            and track.last_measured_mono_ns > self._seen.get(key, -1)]
        new_frame = self._frame_ns is None or now.ns > self._frame_ns
        if live is not None:
            self._frame_ns = now.ns
        for key, track in current.items():
            if track.predicted or track.last_measured_mono_ns <= self._seen.get(key, -1):
                if self._line is not None and new_frame:
                    self._line.missed(key)  # a frame arrived without a detection of this track
                if trace is not None:
                    trace.append(self._skipped(key, track, PREDICTION if track.predicted else NOT_NEW, now.ns))
                continue  # predictions are not measurements; each detection counts once
            self._seen[key] = track.last_measured_mono_ns
            out += self._detection(key, track, trace, others)
        for key, episode in list(self._episodes.items()):
            if now.ns - episode.last.observed_mono_ns > self.zone.gap_tolerance_ns:
                del self._episodes[key]
                out += self._ended(episode, self._gap_reason(episode))
                if trace is not None:
                    trace.append(self._stopped(key, episode, GAP, now.ns))
        return out

    def _note_coverage(self, live: StreamIdentity | None, now: MonoInstant) -> None:
        """Keeps when the video last began to be watched: at the first decision with a live stream (the start), with
        another stream than the last live one (a reconnect), or with the same one after decisions without live video
        (it resumed)."""
        if live is not None:
            if self._live != live:
                stream = (live.camera_id, live.boot_id, live.run_id, live.stream_epoch)
                kind = (COVERAGE_STARTUP if self._last_stream is None
                        else COVERAGE_RECONNECT if stream != self._last_stream else COVERAGE_RESUMED)
                self._last_stream = stream
                self._coverage_since_ns, self._coverage_kind = now.ns, kind
        self._live = live

    def _gap_reason(self, episode: _Episode) -> str:
        """Why a presence ends after the gap tolerance: nothing was detected of its track since (undetected), or its
        latest detection did not count as in the zone, and why. "Left the zone" only for a track still measured
        outside the zone when the tolerance ran out: detected there on the very step that ends its presence. A
        detection outside on an earlier step, however recent that step, was followed by a step without one."""
        if episode.out_reason is None:
            return _UNDETECTED
        if episode.out_reason != "left the zone":
            return episode.out_reason
        if episode.out_step != self._step:
            return _OUT_UNSEEN
        return episode.out_reason

    def _detection(
        self, key: TrackKey, track: TrackObservation, trace: list[ZoneDecision] | None = None,
        others: Sequence[tuple[TrackKey, NormalizedBox]] = (),
    ) -> list[ZoneObservation]:
        out: list[ZoneObservation] = []
        anchor = anchor_point(track.box, self._anchor)  # the one point this rule tests (and the trace shows)
        why_out = self._why_not_in_zone(track, anchor)
        episode = self._episodes.get(key)
        before = self._before.get(key)
        at = track.observed_mono_ns
        if self._line is not None:
            self._at_the_line(key, track, anchor, why_out, episode, [box for other, box in others if other != key])
        if why_out is not None:
            if episode is not None:
                episode.out_reason, episode.out_last_ns, episode.out_step = why_out, at, self._step
                if why_out == "left the zone" and episode.line_out_ns is not None:
                    episode.line_left = True  # measured outside the polygon after crossing the line outward
            kind = {"left the zone": "out", "track not confirmed": "unconfirmed"}.get(why_out, "unscheduled")
            since = None
            if kind == "out":  # the stretch outside goes on only from an "out" detection within the gap tolerance
                unbroken = (before is not None and before.kind == "out" and before.out_since_ns is not None
                            and at - before.last_ns <= self.zone.gap_tolerance_ns)
                since = before.out_since_ns if unbroken else at
            self._before[key] = _Before(at, kind, since)
            if trace is not None:
                trace.append(self._decided(key, track, anchor, _NOT_IN_ZONE[why_out], episode))
            return out
        if episode is not None and at - episode.last.observed_mono_ns > self.zone.gap_tolerance_ns:
            del self._episodes[key]
            out += self._ended(episode, self._gap_reason(episode))
            if trace is not None:
                trace.append(self._stopped(key, episode, GAP, at))
            episode = None
        label = COUNTING
        if episode is None:
            episode = _Episode(episode_id=self._episode_id(track), first=track, last=track,
                               began=self._began(before, at),
                               from_outside=(before is not None and before.kind == "out"
                                             and at - before.last_ns <= self.zone.gap_tolerance_ns))
            self._episodes[key] = episode
            label = STARTED
        elif episode.entered:
            label = INSIDE
        self._before[key] = _Before(at, "in")
        episode.last = track
        episode.out_reason = episode.out_last_ns = None
        episode.line_left = False  # in the polygon (again): whatever it crossed, it has not left the zone
        if not episode.entered and track.observed_mono_ns - episode.first.observed_mono_ns >= self.zone.min_duration_ns:
            episode.entered = True
            label = ENTERED
            crossed = self._line_in.get(key)
            if (episode.from_outside and crossed is not None
                    and crossed >= episode.first.observed_mono_ns - self.zone.gap_tolerance_ns):
                # a confirmed crossing of the threshold line, just before or since it began, by a track that came
                # into the polygon from outside it (a line may run through the polygon: a track first seen in the
                # polygon that crosses it was not seen entering the zone)
                episode.began = _LINE_IN
            out.append(self._observation(episode, ZonePhase.ENTERED, self._entered_reason(episode)))
        if trace is not None:
            trace.append(self._decided(key, track, anchor, label, episode))
        return out

    def _at_the_line(self, key: TrackKey, track: TrackObservation, anchor: Point, why_out: str | None,
                     episode: _Episode | None, others: Sequence[NormalizedBox]) -> None:
        """One decided detection, for the zone's threshold line (``rules.line``): a confirmed detection is followed,
        a tentative one breaks the evidence, and outside the zone's schedule the line is not watched. A confirmed
        crossing inward is remembered for how this track's presence began; one outward marks its open presence,
        until the track is measured on the line's inside again (a return, confirmed or not)."""
        assert self._line is not None
        if why_out == "track not confirmed":
            self._line.tentative(key)
            return
        if why_out == "outside the zone's schedule":
            self._line.forget(key)
            self._line_in.pop(key, None)
            return
        event = self._line.observe(key, anchor, track.box, track.observed_mono_ns, others)
        if (episode is not None and episode.line_out_ns is not None and (event is None or event.kind != CROSSED_OUT)
                and self._line.line.side(anchor) == SIDE_IN):
            episode.line_out_ns, episode.line_left = None, False  # on the inside again: it did not leave across the line
        if event is None:
            return
        if event.kind == CROSSED_IN:
            self._line_in[key] = event.at_ns
            if episode is not None:
                episode.line_out_ns = None  # back in
        elif event.kind == CROSSED_OUT:
            self._line_in.pop(key, None)
            if episode is not None:
                episode.line_out_ns = event.at_ns

    def _began(self, before: _Before | None, at_ns: int) -> str:
        """How a presence that starts with a detection at ``at_ns`` began, as the fixed clause its ENTERED
        observation's reason ends with (``begin_facts`` reads it back): from the track's latest decided detection
        before it (``before``; None: this is its first)."""
        tolerance = self.zone.gap_tolerance_ns

        def seconds(ns: int) -> str:
            return f"{max(0, ns) / 1e9:.1f} s"

        if before is not None and at_ns - before.last_ns > tolerance:
            return f"detected in the zone again after {seconds(at_ns - before.last_ns)} without a detection (no entry observed)"
        if before is not None and before.kind == "out" and before.out_since_ns is not None:
            outside = before.last_ns - before.out_since_ns
            if outside >= tolerance:
                return f"seen entering (measured outside the zone for {seconds(outside)} before)"
            return f"measured outside the zone for only {seconds(outside)} before (entry not confirmed)"
        if before is not None and before.kind == "unscheduled":
            return "already in the zone when its schedule began (no entry observed)"
        # its first confirmed detection (or its first after a detection in the zone, which cannot be): where the person
        # was before is not known, least of all when the video had only just begun to be watched
        since = None if self._coverage_since_ns is None else at_ns - self._coverage_since_ns
        if since is not None and 0 <= since <= tolerance and self._coverage_kind is not None:
            return f"first seen in the zone {seconds(since)} after {_COVERAGE_WORDS[self._coverage_kind]} (no entry observed)"
        return "first seen in the zone (no entry observed)"

    def _decided(
        self, key: TrackKey, track: TrackObservation, anchor: Point, label: str, episode: _Episode | None
    ) -> ZoneDecision:
        """The trace of one detection decided on: the point tested, and the presence as it stands after it."""
        if label == OUTSIDE:
            inside = False
        elif label == NOT_CONFIRMED:  # not tested by the rule; shown so that a tentative track in the zone is seen
            inside = contains(self._polygon, anchor)
        else:
            inside = True
        presence = unseen = None
        if episode is not None:
            presence = (episode.last.observed_mono_ns - episode.first.observed_mono_ns) // NS_PER_MS
            unseen = max(0, track.observed_mono_ns - episode.last.observed_mono_ns) // NS_PER_MS
        return ZoneDecision(self.zone.zone_id, key, label, frame_seq=track.frame.frame_seq, box=track.box,
                            anchor=anchor, inside=inside, confirmed=track.status is TrackStatus.CONFIRMED,
                            confidence=track.detector_confidence, presence_ms=presence, unseen_ms=unseen)

    def _skipped(self, key: TrackKey, track: TrackObservation, label: str, now_ns: int) -> ZoneDecision:
        """The trace of a current track with no new detection on this step (shown as text: its box is older)."""
        episode = self._episodes.get(key)
        presence = unseen = None
        if episode is not None:
            presence = (episode.last.observed_mono_ns - episode.first.observed_mono_ns) // NS_PER_MS
            unseen = max(0, now_ns - episode.last.observed_mono_ns) // NS_PER_MS
        return ZoneDecision(self.zone.zone_id, key, label, frame_seq=track.frame.frame_seq,
                            confirmed=track.status is TrackStatus.CONFIRMED, presence_ms=presence, unseen_ms=unseen)

    def _stopped(self, key: TrackKey, episode: _Episode, why: str, at_ns: int) -> ZoneDecision:
        """The trace of a presence that stopped: RESET if it had not entered (the dwell starts again), else ENDED."""
        return ZoneDecision(self.zone.zone_id, key, ENDED if episode.entered else RESET, why=why,
                            presence_ms=(episode.last.observed_mono_ns - episode.first.observed_mono_ns) // NS_PER_MS,
                            unseen_ms=max(0, at_ns - episode.last.observed_mono_ns) // NS_PER_MS)

    def _why_not_in_zone(self, track: TrackObservation, anchor: Point) -> str | None:
        if track.status is not TrackStatus.CONFIRMED:
            return "track not confirmed"
        if not contains(self._polygon, anchor):
            return "left the zone"
        if self._schedule is not None and not self._schedule.active_at(track.observed_utc):
            return "outside the zone's schedule"
        return None

    @staticmethod
    def _gone_reason(key: TrackKey, live: StreamIdentity | None, *, stalled: bool = False) -> str:
        if live is None:
            return "no fresh video (stall, outage or disconnect)"
        if (key.camera_id, key.boot_id, key.run_id, key.stream_epoch) != (
            live.camera_id,
            live.boot_id,
            live.run_id,
            live.stream_epoch,
        ):
            return "stream reconnected (new epoch)"
        if stalled:
            return _STALLED
        return "track expired (not detected for the track expiry period)"

    def _ended(self, episode: _Episode, why: str) -> list[ZoneObservation]:
        if not episode.entered:
            return []  # a presence too short to count leaves no observation
        # across the line: a confirmed outward crossing after which the track was measured outside the polygon, and
        # neither in the polygon nor on the line's inside again
        crossed = _LINE_OUT if episode.line_out_ns is not None and episode.line_left else ""
        return [self._observation(episode, ZonePhase.ENDED,
                                  f"presence in zone {self.zone.zone_id!r}{crossed} ended: {why}")]

    def _entered_reason(self, episode: _Episode) -> str:
        seconds = (episode.last.observed_mono_ns - episode.first.observed_mono_ns) / 1e9
        what = "restricted zone" if self.zone.rule == "restricted" else "zone"
        when = "" if self._schedule is None else " during its schedule"
        return (
            f"confirmed track {episode.last.track_id} in {what} {self.zone.zone_id!r}{when} "
            f"for {seconds:.1f} s (threshold {self.zone.min_duration_s:g} s); identity not considered"
            f"{_BEGAN}{episode.began}"
        )

    def _episode_id(self, first: TrackObservation) -> str:
        frame = first.frame
        digest = hashlib.sha256(
            "|".join(
                (
                    self.zone.zone_id,
                    self._revision,
                    frame.camera_id,
                    frame.boot_id,
                    frame.run_id,
                    str(frame.stream_epoch),
                    str(frame.frame_seq),
                    str(first.track_id),
                )
            ).encode()
        ).hexdigest()[:24]
        return f"zone-{digest}"

    def _observation(self, episode: _Episode, phase: ZonePhase, reason: str) -> ZoneObservation:
        first, last = episode.first, episode.last
        return ZoneObservation(
            observation_id=f"{episode.episode_id}.{phase.value}",
            episode_id=episode.episode_id,
            kind=self._kind,
            phase=phase,
            zone_id=self.zone.zone_id,
            zone_revision=self._revision,
            severity=self._severity,
            track=last.key,
            first_source=first.frame,
            last_source=last.frame,
            first_mono_ns=first.observed_mono_ns,
            last_mono_ns=last.observed_mono_ns,
            observed_utc=last.observed_utc,
            duration_ms=(last.observed_mono_ns - first.observed_mono_ns) // NS_PER_MS,
            reason=reason[:300],
        )


class ZoneRules:
    """All enabled zones of one camera."""

    def __init__(self, zones: Sequence[ZoneConfig]) -> None:
        self._rules = [ZoneRule(zone) for zone in zones if zone.enabled]
        self._evaluated: MonoInstant | None = None

    @property
    def active_episodes(self) -> int:
        return sum(rule.active_episodes for rule in self._rules)

    @property
    def evaluated(self) -> MonoInstant | None:
        """The ``now`` of the latest ``evaluate`` (None before the first): every detection up to it has been decided
        on, so an entry observed at or before it is among ``presences()`` unless its presence has ended since."""
        return self._evaluated

    def presences(self) -> list[ZonePresence]:
        """Every zone's presences that have entered and not ended."""
        return [presence for rule in self._rules for presence in rule.presences()]

    def lines(self) -> dict[str, dict[str, int]]:
        """For each enabled zone that has a threshold line: its counts since the rules began (``ZoneRule.line_view``)."""
        return {rule.zone.zone_id: view for rule in self._rules if (view := rule.line_view()) is not None}

    def evaluate(
        self,
        tracks: Sequence[TrackObservation],
        live: StreamIdentity | None,
        now: MonoInstant,
        trace: list[ZoneDecision] | None = None,
    ) -> list[ZoneObservation]:
        out: list[ZoneObservation] = []
        for rule in self._rules:
            out += rule.evaluate(tracks, live, now, trace)
        self._evaluated = now
        return out
