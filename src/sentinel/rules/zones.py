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

**How a presence began, and when an entry or an exit counts as seen (beta.2 doorway batch; made stricter after the
independent review of 17 December 2026).** A presence is a presence however it began: the alert rule above is
unchanged, and so are its observations' IDs, times and dwell. What the record may say *about* it is narrower, because
a case's fewest visits are counted from it (``incidents.entries``): an entry or an exit that was not measured must
never separate two presences.

- *Clear of the zone.* The polygon's edge is not a measurement to a pixel: a foot point jitters by a few pixels on a
  person who stands still. A detection counts as outside the zone *for these statements* only when its tested point
  is outside the polygon and further than ``EDGE_MARGIN`` from its nearest edge. A point outside the polygon within
  the margin is neither in the zone (the alert rule's test is the polygon, as before) nor evidence that anyone left
  or came.
- *Followed without a break.* A track number is the tracker's, not evidence that the box still covers the same
  person. From one decided detection to the next the track was followed only if they are no further apart than
  ``gap_tolerance``, their boxes overlap by at least the identity rule's ``min_step_iou`` (else the box jumped), and
  no other confirmed person's box, detected on the same frame, overlaps the new one by ``overlap_iou`` or more (else
  whose box is whose is not certain); a tentative detection breaks it too. The values are
  ``identity.continuity.ContinuityPolicy``'s own, as the threshold line uses them. A frame without a detection (a
  prediction) breaks nothing by itself, and measures nothing.
- *Seen entering:* before its first detection in the zone the track was measured clear of the zone from a first to
  a latest detection at least ``gap_tolerance`` apart, outside the polygon on every detection in between, and
  followed without a break from the first of them into the zone. Shorter than that, it was clear of the zone "only
  briefly" (a new track's first detections look the same); never clear, it was outside "only within the edge
  margin"; with a break, it was "not followed into the zone"; and (beta.2 fix13, proposed) when no detection of the
  stretch lay beyond ``STEP_MARGINS`` times the margin from the zone's edge, it was "never beyond twice that
  margin". A track whose first confirmed detection was already in the zone was "first seen in the zone", with how
  long after the video started, reconnected or resumed when that was within ``gap_tolerance``; the same track found
  in the zone again after longer than ``gap_tolerance`` without a detection was not observed in between; and a track
  in the zone when its schedule began entered nothing then. None of these invents an entry.
- *Left the zone* is decided from what was measured after the presence's last detection in the zone, not from the
  one step that ends it: followed without a break from that detection, the track was measured clear of the zone
  from a first to a latest detection at least ``EXIT_SHARE`` of ``gap_tolerance`` apart, and outside the polygon in
  between, and (beta.2 fix13, proposed) one of those detections lay beyond ``STEP_MARGINS`` times the margin from the
  zone's edge. Once that is measured it stands, whatever the frame that ends the presence holds: a
  frame without a detection there, or a lost track, does not undo a departure that was measured, and a prediction
  never makes one. (An entry's stretch must span the whole tolerance. An exit's cannot: the ENDED observation is
  written when the tolerance runs out, as before, and by then the track has also had to get clear of the margin.)
  Otherwise the end says what was measured: outside the zone "only within its edge margin"; outside its margin "only
  briefly"; outside its margin long enough, but "never beyond twice that margin"; outside, "then not detected"; or
  outside but "not followed without a break", with which break.

Every ENTERED reason of this build ends with the margin it was decided under ("; edge margin 0.01"), so that a
reader can tell these statements from an earlier build's, which wrote "left the zone" and "seen entering" for any
distance outside the polygon (``BeginFacts.margin``). The rule keeps, per current track, its latest decided
detection (time, kind and box), the stretch it was last measured clear of the zone in, and whether that stretch
is still connected to it without a break; nothing else, and nothing of an expired track.

**A threshold line (beta.2 doorway batch; optional, ``rules.line``).** A zone may have a finite line across the way
in, with one side named inside. It changes nothing above: no alert, no presence and no ID comes from it. A crossing
is confirmed only for a track measured without a break on both sides of the line's dead band whose path went
through the segment. The line is where the operator drew it, on the polygon's edge or not, so a crossing is tied to
the polygon before it says anything of a presence: a crossing of the line is a crossing of the line, counted as
one, and nothing more unless the polygon's own measurement says that the zone was entered or left. A confirmed
inward crossing shortly before a presence's first detection in the zone, or before the presence qualifies, is how
that presence began ("crossed the line inward in view") only when the polygon's own test saw it entering: its track
was measured clear of the zone for the whole gap tolerance and followed without a break into it (beta.2 fix13: the
same evidence as without a line; before, one detection clear of the zone was enough); a track first seen in the
polygon, or a pixel outside it, or clear of it only briefly, that crosses the line was not seen entering the zone.
A confirmed outward crossing during a presence is written into its ENDED observation's reason, before " ended: "
(``line_exit`` reads it back), only with the polygon's own measured departure (``EXIT_SHARE`` of the tolerance clear
of the zone, followed without a break; beta.2 fix13: before, one detection clear of it after the crossing was
enough), and the track neither in the polygon nor on the line's inside again: then the person was seen leaving,
however the track ended. The second independent review found that one detection with the legs hidden, before a
detection gap, made "left across the line" and two visits where the same detections without a line made one.
The rule counts confirmed crossings each way and changes of side that were not confirmed, by reason
(``line_view``).

Durations come from source ingest times on the monotonic clock, so they do not
move with wall-clock steps: the runtime (``EdgeCore``) passes the ingest time of
the newest frame it was given as ``now``, so a step that runs late does not end a
presence while its track is still measured, in the zone or out of it. A track
that is not detected at all is dropped when the track table lets it expire, and
that expiry reads the step's own clock: a late step can still end a presence that
way. Only schedule membership reads wall-clock time (see ``rules.schedule``).

**A stall that no step went through (beta.2 fix13).** When the steps go on while no frame comes, the tracks expire
after the stall threshold and every presence ends as "video stalled"; what is detected after the video resumed was
"first seen ... after video resumed". When no step comes between two frames longer than the stall threshold apart
(the runtime's loop was held up, or the frame came that late), the rule decides the same at the first step after
it: every presence ends as "video stalled" (or "left the zone" when its departure had been measured), and each
track's detections before the stall are behind it. Before, the presence ended as "not detected for longer than the
gap tolerance" and the next began "detected in the zone again after 5.1 s", while the coverage log named the same
gap as an interruption (the second independent review). A track that is not detected while frames go on is not a
stall: a covered lens still delivers frames.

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
from ..identity.continuity import ContinuityPolicy, iou
from ..media.clock import MonoInstant
from .geometry import Point, anchor_point, contains, edge_distance
from .line import CROSSED_IN, CROSSED_OUT, SIDE_IN, Line, LineWatch
from .scene_hazard import Severity

NS_PER_MS = 1_000_000
ZONE_KINDS = {"restricted": "zone.restricted_entry", "dwell": "zone.dwell"}
# How far outside the polygon a tested point must lie to count as clear of the zone, for what a record says of an
# entry or an exit (never for the alert rule, whose test is the polygon): a fraction of the picture, the distance to
# the polygon's nearest edge. A PROPOSED starting value, not tuned on a device: one hundredth, the threshold line's
# default dead band (``config.LineConfig``) and the framing guidance's "at the edge" (``framing.EDGE_FRACTION``),
# which is about 5 px of a 480-line picture: the owner trial of 16 December had 34 of 35 foot points within 5 px of
# the picture's bottom edge, and in its synthetic equivalent 31 of 35 change sides when a zone's edge moves by 4 px.
EDGE_MARGIN = 0.01
# The share of the gap tolerance that a track's detections clear of the zone must span, after its presence's last
# detection in it, for "left the zone" (see the module's notes; PROPOSED). The whole tolerance cannot be asked: the
# presence ends when the tolerance runs out, and the track first has to get clear of the margin.
EXIT_SHARE = 0.5
# Beta.2 fix13 (the second independent review, defect 3; PROPOSED for evaluation, not signed off): a measured departure
# or entry also needs some detection of its clear stretch whose foot point lies beyond this many edge margins from the
# zone's edge. The margin says how far a foot point must be from the edge to be outside the zone at all; twice the
# margin says how far beyond the edge it must have been measured for the track to have left, or to have come from
# outside. Like the margin it is a fraction of each picture dimension (0.02: 12.8 px across and 9.6 px down at
# 640 x 480), an image-space value, not a distance on a floor, and it is CALIBRATION, not measured: the review's rows
# (a standing person 5 and 6 px beyond an edge for 1.2 s) lie inside it, every departure and entry the suite scripted
# before lies beyond it (0.03 and more), and where a real person's excursion lies is for the device to say (the
# retest sheet: standing on the edge; one step out). A true step that ends between one and two margins beyond the
# edge is then stated as "never beyond twice that margin", its visit undecided. A share of the box's height instead
# (0.15) was evaluated and not taken: it read the suite's own steps out, and walks out across an edge near the
# picture's border, as no departure (fix13's private evidence; a decision of its own).
STEP_MARGINS = 2.0
# The fields of a track's key (``TrackObservation.key``), in its order, as a plain tuple: equal exactly when the keys are
_Number = tuple[str, str, str, int, int]


def _number(track: TrackObservation) -> _Number:
    frame = track.frame
    return (frame.camera_id, frame.boot_id, frame.run_id, frame.stream_epoch, track.track_id)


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
# A presence that ended after the gap tolerance with its track's latest detection outside the polygon, but without
# a measured departure (see the module's notes): nothing here is "left the zone", and none separates two presences.
# OUT_UNSEEN: measured clear of the zone on too short a stretch, and no longer detected when the tolerance ran out (a
# box that flickers out before its track is lost). OUT_BRIEF: likewise too short, and still detected. OUT_EDGE: outside
# the polygon only within its edge margin (a person standing on the edge). OUT_BROKEN: outside, but the track was not
# followed without a break since its last detection in the zone (``end_lapse`` says which break).
OUT_UNSEEN, OUT_BRIEF, OUT_EDGE, OUT_BROKEN = "out_unseen", "out_brief", "out_edge", "out_broken"
# beta.2 fix13 (the second review's defect 3, PROPOSED): clear of the zone for long enough, but never beyond STEP_MARGINS
# times the margin from its edge: a person standing on the edge whose foot point is measured a few pixels beyond it,
# not a measured departure; the visit stays undecided.
OUT_NO_STEP = "out_no_step"
_OUT_NO_STEP = "measured outside the zone's edge margin, but never beyond twice that margin"
_OUT_UNSEEN = "measured outside the zone, then not detected"
_OUT_BRIEF = "measured outside the zone's edge margin only briefly"
_OUT_EDGE = "measured outside the zone only within its edge margin"
# Why a track was not followed from one decided detection to the next (see the module's notes), and the words for it.
JUMP, OVERLAP, TENTATIVE = "jump", "overlap", "tentative"
LAPSES = (GAP, JUMP, OVERLAP, TENTATIVE)
_LAPSE_WORDS = {GAP: "a detection gap", JUMP: "the box jumped", OVERLAP: "another person's box overlapped it",
                TENTATIVE: "a tentative detection"}
_OUT_BROKEN = {lapse: f"measured outside the zone, not followed without a break ({words})"
               for lapse, words in _LAPSE_WORDS.items()}
# How a presence that had entered ended, by the text its ENDED observation's reason ends with (end_cause): OUTSIDE (a
# departure was measured: it left), NOT_CONFIRMED, OUTSIDE_SCHEDULE, UNDETECTED, OUT_UNSEEN, OUT_BRIEF, OUT_EDGE,
# OUT_BROKEN, NO_VIDEO, NEW_EPOCH, EXPIRED, STALLED.
END_CAUSES = {**_NOT_IN_ZONE, **_GONE, _UNDETECTED: UNDETECTED, _OUT_UNSEEN: OUT_UNSEEN, _OUT_BRIEF: OUT_BRIEF,
              _OUT_EDGE: OUT_EDGE, _OUT_NO_STEP: OUT_NO_STEP, **{text: OUT_BROKEN for text in _OUT_BROKEN.values()}}
_ENDED = " ended: "

# How a presence began (beta.2 doorway batch; see the module's notes), as its ENTERED observation's reason says after
# "; began: " and ``begin_facts`` reads back. Only SEEN_ENTERING is a measured entry.
SEEN_ENTERING = "seen_entering"  # measured clear of the zone for at least the gap tolerance, then in it, without a break
BRIEFLY_OUTSIDE = "briefly_outside"  # measured clear of the zone before, for less than the gap tolerance
NEAR_EDGE = "near_edge"  # measured outside the polygon before, only within its edge margin
NOT_FOLLOWED = "not_followed"  # measured outside the zone before, not followed into it without a break (``lapse``)
FIRST_SEEN_INSIDE = "first_seen_inside"  # the track's first confirmed detection was in the zone
AFTER_GAP = "after_gap"  # the same track, in the zone again after longer than the gap tolerance without a detection
SCHEDULE_BEGAN = "schedule_began"  # already in the zone when its schedule began
LINE_IN = "line_in"  # crossed the zone's threshold line inward, confirmed (rules.line), coming from clear of the zone
# beta.2 fix13 (PROPOSED): measured clear of the zone for long enough, but never beyond STEP_MARGINS times the margin
# from its edge: standing beside the edge, not a measured entry
NO_STEP_OUTSIDE = "no_step_outside"
BEGINS = (SEEN_ENTERING, BRIEFLY_OUTSIDE, NEAR_EDGE, NOT_FOLLOWED, FIRST_SEEN_INSIDE, AFTER_GAP, SCHEDULE_BEGAN, LINE_IN,
          NO_STEP_OUTSIDE)
ENTRIES_SEEN = (SEEN_ENTERING, LINE_IN)  # the beginnings that are a measured entry (for a record that states its margin)
_LINE_IN = "crossed the line inward in view"
_LINE_OUT = " (crossed the line outward in view)"  # in an ENDED observation's reason, before " ended: "
# For FIRST_SEEN_INSIDE: the video had only just begun to be watched when the track was first detected (within the
# gap tolerance), so where the person was before could not be seen. Which beginning it was:
COVERAGE_STARTUP, COVERAGE_RECONNECT, COVERAGE_RESUMED = "startup", "reconnect", "resumed"
_COVERAGE_WORDS = {COVERAGE_STARTUP: "video started", COVERAGE_RECONNECT: "the stream reconnected",
                   COVERAGE_RESUMED: "video resumed"}
_BEGAN = "; began: "
_MARGIN = "; edge margin "  # after the clause: the margin this build decided it under (BeginFacts.margin)
_MARGIN_STATED = re.compile(r"(.*); edge margin (\d\.\d+)", re.DOTALL)
_SECONDS = r"(\d+(?:\.\d)?) s"
_LAPSE = "(" + "|".join(re.escape(words) for words in _LAPSE_WORDS.values()) + ")"
_BEGAN_TEXTS = (
    (SEEN_ENTERING, re.compile(
        rf"seen entering \(measured outside the zone's edge margin for {_SECONDS} before, without a break\)")),
    (BRIEFLY_OUTSIDE, re.compile(
        rf"measured outside the zone's edge margin for only {_SECONDS} before \(entry not confirmed\)")),
    (NEAR_EDGE, re.compile(r"measured outside the zone before only within its edge margin \(entry not confirmed\)")),
    (NO_STEP_OUTSIDE, re.compile(
        rf"measured outside the zone's edge margin for {_SECONDS} before, but never beyond twice that margin "
        r"\(entry not confirmed\)")),
    (NOT_FOLLOWED, re.compile(
        rf"measured outside the zone before, not followed into it without a break \({_LAPSE}\) \(entry not confirmed\)")),
    # as the build before the edge margin wrote them (any distance outside the polygon counted; it states no margin)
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
    SEEN_ENTERING and BRIEFLY_OUTSIDE how long the track had been measured clear of the zone, for AFTER_GAP how long
    it had not been detected (``ms``); for FIRST_SEEN_INSIDE soon after the video began to be watched, which beginning
    (``coverage``) and how long after it (``ms``); for NOT_FOLLOWED which break (``lapse``, one of LAPSES).
    ``margin``: the edge margin the observation says it was decided under; None for an observation of a build before
    the margin, whose "seen entering" and whose presence's "left the zone" were written for any distance outside the
    polygon and so prove no entry and no departure."""

    label: str
    ms: int | None = None
    coverage: str | None = None
    margin: float | None = None
    lapse: str | None = None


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
    margin = None
    stated = _MARGIN_STATED.fullmatch(said)
    if stated is not None:
        said, margin = stated[1], float(stated[2]) or None  # (a reason cut off inside the number states none)
    for label, pattern in _BEGAN_TEXTS:
        match = pattern.fullmatch(said)
        if match is None:
            continue
        if label == NOT_FOLLOWED:
            lapse = next(kind for kind, words in _LAPSE_WORDS.items() if words == match[1])
            return BeginFacts(label, margin=margin, lapse=lapse)
        ms = None if not match.groups() or match[1] is None else round(float(match[1]) * 1000)
        coverage = None
        if label == FIRST_SEEN_INSIDE and match[2] is not None:
            coverage = next(kind for kind, words in _COVERAGE_WORDS.items() if words == match[2])
        return BeginFacts(label, ms, coverage, margin)
    return None


def end_cause(reason: str) -> str | None:
    """How a presence ended, from its ENDED observation's reason: one of END_CAUSES' labels, or None for a text this
    build does not write (another build's, or not an ENDED reason)."""
    _, found, why = reason.rpartition(_ENDED)
    return END_CAUSES.get(why) if found else None


def end_lapse(reason: str) -> str | None:
    """For an ENDED reason whose cause is OUT_BROKEN: which break (one of LAPSES); None for every other reason."""
    _, found, why = reason.rpartition(_ENDED)
    return next((lapse for lapse, text in _OUT_BROKEN.items() if found and text == why), None)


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
    # Since its latest detection in the zone (see the module's notes): why its track was not followed without a break
    # (one of LAPSES; None: it was); the first detection clear of the zone while it was; and whether its detections
    # clear of the zone have spanned EXIT_SHARE of the gap tolerance: a departure was measured, and stands.
    out_lapse: str | None = None
    out_clear_since_ns: int | None = None
    out_moved: bool = False  # beta.2 fix13: a detection of that stretch lay beyond STEP_MARGINS margins from the edge
    left_seen: bool = False
    began: str = ""  # the fixed clause of how it began, for its ENTERED observation's reason
    # its track came into the polygon from a detection clear of the zone, followed from there without a break
    from_outside: bool = False
    # its track crossed the threshold line outward, confirmed, then (None: not, or measured on the line's inside since)
    line_out_ns: int | None = None
    # since that crossing its track, followed without a break, was measured clear of the zone, and not in it again
    line_left: bool = False


@dataclass
class _Before:
    """A current track's latest decided detection, kept for how its next presence begins."""

    last_ns: int  # when it was
    kind: str  # "in", "clear" (confirmed, clear of the zone), "edge" (outside the polygon within the margin), "unconfirmed" or "unscheduled"
    box: NormalizedBox  # its box (the next detection's is compared with it: a jump)
    # While kind is "clear" or "edge": the first and the latest detection clear of the zone of the stretch outside
    # the polygon that this detection belongs to, followed without a break up to it (None: none was clear).
    clear_since_ns: int | None = None
    clear_last_ns: int | None = None
    # why what was measured outside the zone before is not connected to this detection (one of LAPSES), until a
    # detection clear of the zone starts a stretch anew
    lapse: str | None = None
    # beta.2 fix13: a detection of that stretch lay beyond STEP_MARGINS margins from the zone's edge; an entry is
    # measured only then
    stepped: bool = False


class ZoneRule:
    """One configured zone. Bounded: one episode per current track."""

    def __init__(self, zone: ZoneConfig, stall_after_ns: int | None = None) -> None:
        self.zone = zone
        # After how long without a frame the runtime's tracks expire (``config.FreshnessConfig.track_expiry_s``): a
        # presence that begins on the first frames after such a stall began when the video resumed, although the
        # published stream never stopped being live (that takes the stale threshold). None: not told, never said.
        self._stall_ns = stall_after_ns
        self._kind = ZONE_KINDS[zone.rule]
        self._polygon = zone.points
        self._anchor = zone.anchor_kind
        self._schedule = zone.schedule.build() if zone.schedule is not None else None
        self._severity = Severity(zone.severity)
        self._revision = zone.revision
        self._episodes: dict[TrackKey, _Episode] = {}
        self._seen: dict[TrackKey, int] = {}  # latest processed detection time per current track
        self._before: dict[TrackKey, _Before] = {}  # each current track's latest decided detection (how a presence begins)
        self._policy = ContinuityPolicy()  # when a box jumped, and when two boxes overlap too much to tell them apart
        self._exit_ns = round(zone.gap_tolerance_ns * EXIT_SHARE)  # what a measured departure's detections must span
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
        # beta.2 fix13: each current confirmed track's latest detected box (when, and where), for a neighbour that has
        # just gone undetected (``_step_break``)
        self._last_box: dict[_Number, tuple[int, NormalizedBox]] = {}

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
        if self._note_coverage(live, now):
            # beta.2 fix13: the video resumed after longer than the stall threshold with no step in between (a loop
            # that froze, or a frame that came that late). When the steps go on through such a stall the tracks expire
            # and every presence ends as "video stalled"; so it does here, and the tracks' detections before the stall
            # are behind it: whatever is detected now is first seen after the video resumed, as then.
            for key in list(self._episodes):
                episode = self._episodes.pop(key)
                out += self._ended(episode, "left the zone" if episode.left_seen else _STALLED)
                if trace is not None:
                    trace.append(self._stopped(key, episode, STALLED, now.ns))
            self._before.clear()
            if self._line is not None:
                self._line.retain_only(())
                self._line_in.clear()
        for key in list(self._episodes):
            if key not in current:
                episode = self._episodes.pop(key)
                # no frame since this track's latest detection: it expired because the video stalled
                why = self._gone_reason(key, live, stalled=now.ns <= self._seen.get(key, -1))
                # beta.2 fix13 (as the module's notes say): a departure that was measured stands, however the track
                # then ended (before, a track that expired before the tolerance ran out ended as "track expired")
                out += self._ended(episode, "left the zone" if episode.left_seen else why)
                if trace is not None:
                    trace.append(self._stopped(key, episode, _GONE[why], now.ns))
        self._seen = {key: ns for key, ns in self._seen.items() if key in current}
        self._before = {key: before for key, before in self._before.items() if key in current}
        if self._line is not None:
            self._line.retain_only(current)
            self._line_in = {key: ns for key, ns in self._line_in.items() if key in current}
        # the confirmed people really detected on this step: whose box overlaps whose (at the line, and for whether a
        # track was followed without a break)
        detected = [(key, track) for key, track in current.items()
                    if not track.predicted and track.status is TrackStatus.CONFIRMED
                    and track.last_measured_mono_ns > self._seen.get(key, -1)]
        others = [(key, track.box) for key, track in detected]
        # beta.2 fix13 (the second independent review, defect 2): a confirmed person detected within the gap tolerance
        # but not on this step. A box that now lies over theirs may be theirs: the tracker can pass a number to the box
        # of a person who has just gone undetected beside it, and "left the zone" then followed the other person. Whose
        # box is whose is not certain, as when both are detected (``_step_break``).
        # The boxes are kept under the fields of the track's key as a plain tuple (``_number``): the same identity, so
        # the same boxes are neighbours as when they were kept under the key itself, without building and hashing a
        # key for each lookup on every step of every zone (beta.2 fix13: that cost 0.2 ms a step).
        held = {_number(track) for track in current.values()}
        detected_now = {_number(track) for _, track in detected}
        vanished = [(number, box) for number, (ns, box) in self._last_box.items()
                    if number in held and number not in detected_now
                    and 0 <= now.ns - ns <= self.zone.gap_tolerance_ns]
        for _, track in detected:
            self._last_box[_number(track)] = (track.last_measured_mono_ns, track.box)
        self._last_box = {number: value for number, value in self._last_box.items() if number in held}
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
            out += self._detection(key, track, trace, others, vanished)
        for key, episode in list(self._episodes.items()):
            if now.ns - episode.last.observed_mono_ns > self.zone.gap_tolerance_ns:
                del self._episodes[key]
                out += self._ended(episode, self._gap_reason(episode, now.ns))
                if trace is not None:
                    trace.append(self._stopped(key, episode, GAP, now.ns))
        return out

    def _note_coverage(self, live: StreamIdentity | None, now: MonoInstant) -> bool:
        """Keeps when the video last began to be watched: at the first decision with a live stream (the start), with
        another stream than the last live one (a reconnect), or with the same one after decisions without live video
        or after longer than the stall threshold without a frame (it resumed: the tracks expired meanwhile, as the
        coverage log counts the same gap, ``coverage.CoverageLog``). True for the last: the video resumed on this
        step after a stall that no step went through (beta.2 fix13)."""
        resumed = False
        if live is not None:
            if self._live != live:
                stream = (live.camera_id, live.boot_id, live.run_id, live.stream_epoch)
                kind = (COVERAGE_STARTUP if self._last_stream is None
                        else COVERAGE_RECONNECT if stream != self._last_stream else COVERAGE_RESUMED)
                self._last_stream = stream
                self._coverage_since_ns, self._coverage_kind = now.ns, kind
            elif (self._stall_ns is not None and self._frame_ns is not None
                  and now.ns - self._frame_ns > self._stall_ns):
                self._coverage_since_ns, self._coverage_kind = now.ns, COVERAGE_RESUMED
                resumed = True
        self._live = live
        return resumed

    def _gap_reason(self, episode: _Episode, now_ns: int) -> str:
        """Why a presence ends after the gap tolerance: nothing was detected of its track since (undetected), or its
        latest detection did not count as in the zone, and why. "Left the zone" only when a departure was measured
        since its last detection in the zone (``_measured_out``); otherwise what was measured outside the polygon,
        and why that is no departure (see the module's notes)."""
        if episode.left_seen:
            return "left the zone"  # measured, and it stands whatever the track's latest detection was
        if episode.out_reason is None:
            return _UNDETECTED
        if episode.out_reason != "left the zone":
            return episode.out_reason
        if episode.out_lapse is not None:
            return _OUT_BROKEN[episode.out_lapse]
        if episode.out_clear_since_ns is None:
            return _OUT_EDGE
        if (not episode.out_moved and episode.out_last_ns is not None
                and episode.out_last_ns - episode.out_clear_since_ns >= self._exit_ns):
            return _OUT_NO_STEP  # beta.2 fix13: long enough clear of the zone, but never beyond twice the margin
        # clear of the zone, on too short a stretch: still detected there now, or no longer detected
        return _OUT_BRIEF if episode.out_last_ns is not None and episode.out_last_ns >= now_ns else _OUT_UNSEEN

    def _step_break(self, before: _Before | None, track: TrackObservation,
                    beside: Sequence[NormalizedBox]) -> str | None:
        """Why this decided detection does not continue the track's one before it without a break (one of LAPSES);
        None when it does, or when it is the track's first and no other person's box overlaps it."""
        if before is not None:
            if track.observed_mono_ns - before.last_ns > self.zone.gap_tolerance_ns:
                return GAP
            if iou(before.box, track.box) < self._policy.min_step_iou:
                return JUMP
        if any(iou(track.box, other) >= self._policy.overlap_iou for other in beside):
            return OVERLAP
        return None

    def _detection(
        self, key: TrackKey, track: TrackObservation, trace: list[ZoneDecision] | None = None,
        others: Sequence[tuple[TrackKey, NormalizedBox]] = (),
        vanished: Sequence[tuple[_Number, NormalizedBox]] = (),
    ) -> list[ZoneObservation]:
        out: list[ZoneObservation] = []
        anchor = anchor_point(track.box, self._anchor)  # the one point this rule tests (and the trace shows)
        why_out = self._why_not_in_zone(track, anchor)
        episode = self._episodes.get(key)
        before = self._before.get(key)
        at = track.observed_mono_ns
        beside = [box for other, box in others if other != key]
        if self._line is not None:
            self._at_the_line(key, track, anchor, why_out, episode, beside)
        own = _number(track)
        step = self._step_break(before, track, [*beside, *(box for number, box in vanished if number != own)])
        if why_out is not None:
            # clear of the zone: outside the polygon by more than the edge margin (only that is evidence of an exit
            # or, later, of an entry; the alert rule's own test stays the polygon)
            distance = edge_distance(self._polygon, anchor) if why_out == "left the zone" else 0.0
            clear = why_out == "left the zone" and distance > EDGE_MARGIN
            # beta.2 fix13: beyond twice the margin from the edge (STEP_MARGINS): what a measured exit or entry needs
            stepped = clear and distance > STEP_MARGINS * EDGE_MARGIN
            if episode is not None:
                episode.out_reason, episode.out_last_ns = why_out, at
                self._measured_out(episode, why_out, clear, step, at, stepped)
            self._before[key] = self._outside(before, why_out, clear, step, track, stepped)
            if trace is not None:
                trace.append(self._decided(key, track, anchor, _NOT_IN_ZONE[why_out], episode))
            return out
        if episode is not None and at - episode.last.observed_mono_ns > self.zone.gap_tolerance_ns:
            del self._episodes[key]
            out += self._ended(episode, self._gap_reason(episode, at))
            if trace is not None:
                trace.append(self._stopped(key, episode, GAP, at))
            episode = None
        label = COUNTING
        if episode is None:
            began = self._began(before, at, step)
            # beta.2 fix13: a crossing of the line says how a presence began only with the polygon's own measured
            # entry (seen entering: clear of the zone for the whole tolerance, followed without a break into it);
            # before, one detection clear of the zone was enough
            episode = _Episode(episode_id=self._episode_id(track), first=track, last=track, began=began,
                               from_outside=began.startswith("seen entering"))
            self._episodes[key] = episode
            label = STARTED
        elif episode.entered:
            label = INSIDE
        self._before[key] = _Before(at, "in", track.box)
        episode.last = track
        # in the polygon (again): whatever was measured outside it, and whatever it crossed, it has not left the zone
        episode.out_reason = episode.out_last_ns = episode.out_lapse = episode.out_clear_since_ns = None
        episode.left_seen = episode.line_left = episode.out_moved = False
        if not episode.entered and track.observed_mono_ns - episode.first.observed_mono_ns >= self.zone.min_duration_ns:
            episode.entered = True
            label = ENTERED
            crossed = self._line_in.get(key)
            if (episode.from_outside and crossed is not None
                    and crossed >= episode.first.observed_mono_ns - self.zone.gap_tolerance_ns):
                # a confirmed crossing of the threshold line, just before or since it began, by a track that came
                # into the polygon from clear of it, followed without a break (a line may run through the polygon: a
                # track first seen in the polygon, or a pixel outside it, that crosses it was not seen entering)
                episode.began = _LINE_IN
            out.append(self._observation(episode, ZonePhase.ENTERED, self._entered_reason(episode)))
        if trace is not None:
            trace.append(self._decided(key, track, anchor, label, episode))
        return out

    def _measured_out(self, episode: _Episode, why_out: str, clear: bool, step: str | None, at_ns: int,
                      stepped: bool = False) -> None:
        """One decided detection of a presence's track that is not in the zone: what it adds to the measurement of a
        departure (see the module's notes). A break since the presence's last detection in the zone ends the
        measurement, and what was measured before the break stands. ``stepped``: this detection lies beyond
        ``STEP_MARGINS`` margins from the zone's edge."""
        if why_out == "track not confirmed":
            episode.out_lapse = episode.out_lapse or TENTATIVE
            return
        if why_out != "left the zone":
            return  # outside its schedule: the rule is not counting
        if episode.out_lapse is None and step is not None:
            episode.out_lapse = step
        if episode.out_lapse is not None or not clear:
            return
        if episode.out_clear_since_ns is None:
            episode.out_clear_since_ns = at_ns
        if stepped:
            episode.out_moved = True  # beta.2 fix13: measured beyond twice the margin, on the stretch followed from the zone
        if at_ns - episode.out_clear_since_ns >= self._exit_ns and episode.out_moved:
            episode.left_seen = True
        if episode.left_seen and episode.line_out_ns is not None:
            # beta.2 fix13: across the line only with the polygon's own measured departure (before, one detection
            # clear of the zone after the crossing was enough)
            episode.line_left = True

    def _outside(self, before: _Before | None, why_out: str, clear: bool, step: str | None,
                 track: TrackObservation, stepped_now: bool = False) -> _Before:
        """A track's decided detection that is not in the zone, as its latest (``_Before``): the stretch it has been
        measured clear of the zone in, if it is still connected to this detection without a break. ``stepped_now``:
        this detection lies beyond ``STEP_MARGINS`` margins from the zone's edge, as the caller measured it."""
        at = track.observed_mono_ns
        if why_out == "track not confirmed":
            return _Before(at, "unconfirmed", track.box, lapse=TENTATIVE)
        if why_out != "left the zone":
            return _Before(at, "unscheduled", track.box)
        since = last = None
        stepped = False
        lapse = step
        if before is not None and before.kind in ("clear", "edge") and step is None:
            since, last, lapse = before.clear_since_ns, before.clear_last_ns, before.lapse  # the stretch goes on
            stepped = before.stepped
        elif before is not None and before.kind == "unconfirmed" and step is None:
            lapse = TENTATIVE
        if clear and step != OVERLAP:
            if since is None:
                since, lapse, stepped = at, None, False  # clear from here on: a break before this detection is behind it
            last = at
            stepped = stepped or stepped_now
        return _Before(at, "clear" if clear else "edge", track.box, since, last, lapse, stepped)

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

    def _began(self, before: _Before | None, at_ns: int, step: str | None = None) -> str:
        """How a presence that starts with a detection at ``at_ns`` began, as the fixed clause its ENTERED
        observation's reason ends with (``begin_facts`` reads it back): from the track's latest decided detection
        before it (``before``; None: this is its first) and whether this detection continues that one without a
        break (``step``: why not)."""
        tolerance = self.zone.gap_tolerance_ns

        def seconds(ns: int) -> str:
            return f"{max(0, ns) / 1e9:.1f} s"

        if before is not None and at_ns - before.last_ns > tolerance:
            return f"detected in the zone again after {seconds(at_ns - before.last_ns)} without a detection (no entry observed)"
        if before is not None and before.kind in ("clear", "edge"):
            lapse = step or before.lapse
            if lapse is not None:  # what was measured outside the zone is not connected to this detection
                return (f"measured outside the zone before, not followed into it without a break "
                        f"({_LAPSE_WORDS[lapse]}) (entry not confirmed)")
            if before.clear_since_ns is None or before.clear_last_ns is None:
                return "measured outside the zone before only within its edge margin (entry not confirmed)"
            outside = before.clear_last_ns - before.clear_since_ns
            if outside >= tolerance and not before.stepped:
                # beta.2 fix13: long enough clear of the zone, but on no detection of that stretch beyond twice the margin
                return (f"measured outside the zone's edge margin for {seconds(outside)} before, but never beyond twice "
                        "that margin (entry not confirmed)")
            if outside >= tolerance:
                return (f"seen entering (measured outside the zone's edge margin for {seconds(outside)} before, "
                        "without a break)")
            return f"measured outside the zone's edge margin for only {seconds(outside)} before (entry not confirmed)"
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
        # across the line: a confirmed outward crossing after which the track, followed without a break, was measured
        # clear of the zone, and neither in the polygon nor on the line's inside again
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
            f"{_BEGAN}{episode.began}{_MARGIN}{EDGE_MARGIN:g}"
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

    def __init__(self, zones: Sequence[ZoneConfig], stall_after_ns: int | None = None) -> None:
        self._rules = [ZoneRule(zone, stall_after_ns) for zone in zones if zone.enabled]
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
