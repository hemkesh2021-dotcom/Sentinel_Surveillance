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
# How a presence that had entered ended, by the text its ENDED observation's reason ends with (end_cause): OUTSIDE (it
# was measured outside the zone: it left), NOT_CONFIRMED, OUTSIDE_SCHEDULE, UNDETECTED, NO_VIDEO, NEW_EPOCH, EXPIRED,
# STALLED.
END_CAUSES = {**_NOT_IN_ZONE, **_GONE, _UNDETECTED: UNDETECTED}
_ENDED = " ended: "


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

    @property
    def active_episodes(self) -> int:
        return len(self._episodes)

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
        for key in list(self._episodes):
            if key not in current:
                episode = self._episodes.pop(key)
                # no frame since this track's latest detection: it expired because the video stalled
                why = self._gone_reason(key, live, stalled=now.ns <= self._seen.get(key, -1))
                out += self._ended(episode, why)
                if trace is not None:
                    trace.append(self._stopped(key, episode, _GONE[why], now.ns))
        self._seen = {key: ns for key, ns in self._seen.items() if key in current}
        for key, track in current.items():
            if track.predicted or track.last_measured_mono_ns <= self._seen.get(key, -1):
                if trace is not None:
                    trace.append(self._skipped(key, track, PREDICTION if track.predicted else NOT_NEW, now.ns))
                continue  # predictions are not measurements; each detection counts once
            self._seen[key] = track.last_measured_mono_ns
            out += self._detection(key, track, trace)
        for key, episode in list(self._episodes.items()):
            if now.ns - episode.last.observed_mono_ns > self.zone.gap_tolerance_ns:
                del self._episodes[key]
                out += self._ended(episode, episode.out_reason or _UNDETECTED)
                if trace is not None:
                    trace.append(self._stopped(key, episode, GAP, now.ns))
        return out

    def _detection(
        self, key: TrackKey, track: TrackObservation, trace: list[ZoneDecision] | None = None
    ) -> list[ZoneObservation]:
        out: list[ZoneObservation] = []
        anchor = anchor_point(track.box, self._anchor)  # the one point this rule tests (and the trace shows)
        why_out = self._why_not_in_zone(track, anchor)
        episode = self._episodes.get(key)
        if why_out is not None:
            if episode is not None:
                episode.out_reason = why_out
            if trace is not None:
                trace.append(self._decided(key, track, anchor, _NOT_IN_ZONE[why_out], episode))
            return out
        if episode is not None and track.observed_mono_ns - episode.last.observed_mono_ns > self.zone.gap_tolerance_ns:
            del self._episodes[key]
            out += self._ended(episode, episode.out_reason or _UNDETECTED)
            if trace is not None:
                trace.append(self._stopped(key, episode, GAP, track.observed_mono_ns))
            episode = None
        label = COUNTING
        if episode is None:
            episode = _Episode(episode_id=self._episode_id(track), first=track, last=track)
            self._episodes[key] = episode
            label = STARTED
        elif episode.entered:
            label = INSIDE
        episode.last = track
        episode.out_reason = None
        if not episode.entered and track.observed_mono_ns - episode.first.observed_mono_ns >= self.zone.min_duration_ns:
            episode.entered = True
            label = ENTERED
            out.append(self._observation(episode, ZonePhase.ENTERED, self._entered_reason(episode)))
        if trace is not None:
            trace.append(self._decided(key, track, anchor, label, episode))
        return out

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
        return [self._observation(episode, ZonePhase.ENDED, f"presence in zone {self.zone.zone_id!r} ended: {why}")]

    def _entered_reason(self, episode: _Episode) -> str:
        seconds = (episode.last.observed_mono_ns - episode.first.observed_mono_ns) / 1e9
        what = "restricted zone" if self.zone.rule == "restricted" else "zone"
        when = "" if self._schedule is None else " during its schedule"
        return (
            f"confirmed track {episode.last.track_id} in {what} {self.zone.zone_id!r}{when} "
            f"for {seconds:.1f} s (threshold {self.zone.min_duration_s:g} s); identity not considered"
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
