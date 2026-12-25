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

Every ENTERED reason since the review of 17 December ends with the margin it was decided under ("; edge margin
0.01"), so that a reader can tell these statements from an earlier build's, which wrote "left the zone" and "seen
entering" for any distance outside the polygon (``BeginFacts.margin``); since beta.2 fix14 it also states the step
multiple and the rule's version (``BeginFacts.step``, ``BeginFacts.rule``; ``RULE_VERSION``). The rule keeps, per current track, its latest decided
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

**What the same detections could also be (beta.2 fix14; the independent review of 19 December 2026).** An entry or
an exit raises a case's fewest visits, so each is stated only when no other reading of the same detections
keeps the person where they were. Four readings are tested; each leaves the alert rule, the presence, its IDs,
times and dwell exactly as they were, and only narrows what the record says about entering and leaving.

- *A shorter box.* The point a zone tests is the bottom centre of the box (or its centre). A box whose lower part
  is not detected (legs behind furniture, a partial detection) puts that point far from where the person stands,
  without the person moving: a shrinking box alone proves no exit, and a box that grows back proves no entry. A
  detection outside the zone is therefore evidence only when the point the box would test with the proportions of
  the track's latest box in the zone (its top edge and its width, with that box's height for its width) is clear
  of the zone too; for a centre anchor likewise with the upper part missing (a crouch). A box that keeps its
  proportions, as a person's does who walks away from or towards the camera, is trusted as before. Otherwise the
  end says "only while its box showed less of the person" (rule 4: "was shorter"), and a presence that begins after
  such a stretch, or whose latest detection clear of the zone is explained by the entering box cut short, was not
  seen entering. **Beta.2 fix15 (rule 5; the review of 20 December 2026, findings 1 and 2):** rule 4 took the box's
  width for the measure of the person, and left a box narrowed from one side and a box cut by the picture's top
  unjudged; one stay still read as two visits on those paths. Now (``ZoneRule._held_back``): a box that lies
  within the place the track's box had in the zone, but for the edge margin, shows nothing of the person anywhere
  else and proves no exit, whatever its shape; and a box elsewhere is asked at every point between its own and
  the one a whole box of the reference's proportions would have (shorter for its width: below it, or above it for a
  centre anchor; narrower for its height: on either hand), with ``PART_TOLERANCE`` of the whole more, since neither a
  width nor a height is an exact measure of a person. NOT COVERED, and stated: a person who walks straight away
  from a camera at head height shrinks about their own top and stays within their place; a box that the picture
  cuts at the top while its foot moves up gives the detections of a standing person whose legs are hidden little
  by little; in both the visit is counted and the exit is not stated.
- *A new number where it stood.* When a track that was measured leaving is no longer detected, or lies over the
  place, and a new track is first detected in the zone where that presence's box last was, the detections are those
  of a departure and a second arrival, and equally those of one person whose box was displaced and who was then
  given a new number. The first presence's record is not changed; the new one says so ("first seen where a track
  measured leaving had stood"), and the case's bound lets it continue the other (``incidents.entries``). Nothing is
  joined: who it is is not decided.
- *Two boxes on one place.* A presence that begins while its box lies over another presence's box (they overlap
  by the identity rule's ``min_step_iou``, as a track's box overlaps its own next one, or one lies within the
  other), and is never measured apart from it, may be a second box of the same person. Its records name that presence ("beside", "never apart from"), and the bound counts the two as
  one visit at least. Two boxes measured apart once are two, also when that was before the later presence began
  (on any step that detected both, in the zone or not) and each track was followed from there without a gap or a
  jump; a presence that was seen entering is its own. NOT COVERED: a second box on one person that overlaps the
  first by less than that and does not lie within it reads as a second person, as two people side by side do (the
  same detections: lowering the bound would leave genuine pairs undecided). Beta.2 fix15: an overlap at exactly the
  bound has reached it, for every pair of boxes (``_HALF_QUANTUM``).
- *The track's own motion.* Two consecutive boxes of a walking person overlap less the further apart the frames
  are, so the jump bound alone depended on the frame rate. A step whose boxes overlap less than ``min_step_iou``
  is still followed when the new box lies where the motion measured over the step before carries the old one
  (``rules.geometry.carried``): never further than that motion, never beside it, and never from standing.
  Beta.2 fix15: a step that is too far to be followed in that way (a first step from standing at a low frame rate,
  or one that more than doubles the step before) is kept apart, and taken as followed when the very next detection
  goes on with the same motion (``rules.geometry.continues``) and no other track's box, detected within the gap
  tolerance, lay over the place it left or the place it reached. A displaced detection that then stands, returns
  or goes another way, two numbers that change places, a gap and a new epoch stay breaks: nothing is carried
  through a frame that measured nothing. What it cannot tell, and does not claim to: a number that moves onto a
  person never tracked nearby who walks on the same way gives the detections of one person who starts walking.

Distances from a zone's edge are compared in whole millionths of the picture (``QUANTUM``): a point at exactly the
margin is within it (not clear of the zone), and one at exactly ``STEP_MARGINS`` margins has stepped (a detection
"beyond twice the margin" is one at twice the margin or further), whichever way the edge runs and whatever a
subtraction's last bit says. Every ENTERED reason of this build ends with the rule it was decided
under ("; edge margin 0.01; step 2; rule 5": ``BeginFacts.rule``), see ``RULE_VERSION``.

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
from dataclasses import dataclass, field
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
from .geometry import (
    Anchor,
    Move,
    Point,
    anchor_point,
    carried,
    centre,
    contains,
    continues,
    edge_distance,
    segment_clearance,
)
from .line import CROSSED_IN, CROSSED_OUT, SHORTER, SIDE_IN, Line, LineWatch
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
# Beta.2 fix14 (the review of 19 December 2026, finding 6): which rule a record's "seen entering" and "left the zone"
# were decided under. A record states it at the end of its ENTERED reason, with the margin and the step multiple, and a
# reader counts an entry or an exit as seen only from a record that states a rule it knows (``incidents.entries``).
#   1  before the edge margin (to 17 December 2026): any distance outside the polygon counted. States nothing.
#   2  the edge margin alone (entry 22's build, installed and tested on 17 December): clear of the zone by more than
#      the margin, followed without a break. States "; edge margin 0.01" and no step multiple.
#   3  fix13's candidate (never installed): as 2, and a detection beyond STEP_MARGINS margins. It wrote the same words
#      as 2, so its records cannot be told from 2's and are read as 2's: decided on one margin.
#   4  fix14's candidate (never installed): as 3, with the boundary decided in whole millionths, and the four readings
#      of the module's notes (a shorter box, a new number where it stood, two boxes on one place, the track's own
#      motion). Its "shorter box" trusted the box's width: a box that got narrower or wider with its lower part
#      missing, a box narrowed from one side and a box cut by the picture's top edge still read "left", "seen entering".
#   5  this build (beta.2 fix15; the review of 20 December 2026, findings 1 and 2): as 4, and a detection is evidence
#      of leaving or of coming only when no place the person could stand, for a box that may show only a part of
#      them, is in the zone (``ZoneRule._held_back``); overlap bounds decided in whole millionths; a step too far to
#      be followed is followed when the next detection goes on with it (``ZoneRule._rejoined``).
RULE_VERSION = 5
# Beta.2 fix15 (PROPOSED for evaluation, not signed off): how far a box's width, or its height, is trusted as the
# measure of the person's size when the other is short of the reference's proportions. A box with its lower part
# missing says how tall the person is only through its width, and a width changes by itself (an arm, a turn, the
# detector): the missing height is taken as anything from nothing to what the proportions give and this share of the
# whole height more, never more than twice what the proportions give as missing. A quarter covers a width that
# changed by a fifth as long as the box lost at least twice that share of its height.
PART_TOLERANCE = 0.25
# Distances from a zone's edge are compared in whole millionths of the picture (beta.2 fix14; the review's finding 7):
# 0.72 - 0.7 computes to 0.020000000000000018 and 0.3 - 0.28 to 0.01999999999999996, so "beyond twice the margin" was
# decided by the last bit of a subtraction, one way across one edge and the other way across its opposite. A millionth
# of the picture is far below a pixel of any picture (0.004 px of 3840), so no measurement is changed by it. A point
# at exactly the margin is within it (as the margin's own test always read: "further than"); one at exactly
# STEP_MARGINS margins has stepped. The second is a choice between two defensible readings, made for what it keeps:
# twelve of fix13's 172 scripted true steps end exactly there and were counted (0.72 - 0.7 rounds up), and counting
# them loses nothing that was counted; the opposite reading would have left them undecided.
QUANTUM = 1_000_000
# Beta.2 fix15 (the review's finding 10): the overlap bounds too. An intersection over union that is exactly a bound
# in the picture's own numbers computes to a last bit above or below it (0.4 as 0.39999999999999997), so "at least
# 0.4" was decided by that bit. A value within half a millionth below a bound is at the bound: at exactly the bound
# the bound is reached, for every pair of boxes.
_HALF_QUANTUM = 0.5 / QUANTUM
REASON_LENGTH = 300  # what an observation's reason may hold (``incidents.signals``)


def _millionths(distance: float) -> int:
    return round(distance * QUANTUM)


def _taller(a: NormalizedBox, b: NormalizedBox) -> bool:
    """Whether ``a`` is taller for its width than ``b`` (compared without a division: a box may have no width)."""
    return (a.y2 - a.y1) * (b.x2 - b.x1) > (b.y2 - b.y1) * (a.x2 - a.x1)


def _within(inner: NormalizedBox, outer: NormalizedBox) -> bool:
    """Whether ``inner`` lies within ``outer`` but for the edge margin on each side, in whole millionths of the
    picture (beta.2 fix15: a side at exactly the margin beyond is within, whatever a subtraction's last bit says)."""
    m = _millionths(EDGE_MARGIN)
    return (_millionths(inner.x1) >= _millionths(outer.x1) - m and _millionths(inner.x2) <= _millionths(outer.x2) + m
            and _millionths(inner.y1) >= _millionths(outer.y1) - m
            and _millionths(inner.y2) <= _millionths(outer.y2) + m)


def _smaller(part: NormalizedBox, whole: NormalizedBox) -> bool:
    """Whether ``part`` is narrower or shorter than ``whole`` by a millionth of the picture or more."""
    return (_millionths(part.x2 - part.x1) < _millionths(whole.x2 - whole.x1)
            or _millionths(part.y2 - part.y1) < _millionths(whole.y2 - whole.y1))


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
# beta.2 fix14 (the review of 19 December 2026, finding 1a): outside the zone only on detections whose box was shorter
# than the track's latest box in the zone, so that the point the box would test with that box's proportions is not
# clear of the zone: the legs hidden, a partial detection. No departure was measured.
# Beta.2 fix15: the same label for every box that may show only a part of the person where they stood (the lower
# body hidden, one side hidden, a box cut by the picture, with or without a change of width): rule 5's words; rule 4
# wrote the earlier ones, which are read as before.
OUT_SHORT = "out_short"
_OUT_SHORT_4 = "measured outside the zone only while its box was shorter, as with the legs hidden"
_OUT_SHORT = "measured outside the zone only while its box showed less of the person, as with a part hidden"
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
# OUT_BROKEN, OUT_NO_STEP, OUT_SHORT, NO_VIDEO, NEW_EPOCH, EXPIRED, STALLED.
END_CAUSES = {**_NOT_IN_ZONE, **_GONE, _UNDETECTED: UNDETECTED, _OUT_UNSEEN: OUT_UNSEEN, _OUT_BRIEF: OUT_BRIEF,
              _OUT_EDGE: OUT_EDGE, _OUT_NO_STEP: OUT_NO_STEP, _OUT_SHORT: OUT_SHORT, _OUT_SHORT_4: OUT_SHORT,
              **{text: OUT_BROKEN for text in _OUT_BROKEN.values()}}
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
# beta.2 fix14: measured outside the zone before only on detections whose box was shorter (see OUT_SHORT), or whose
# latest detection clear of the zone is the entering box with its lower part missing: a box that grew, not an entry
SHORT_BOX_OUTSIDE = "short_box_outside"
# beta.2 fix14 (finding 1b): a track's first detection in the zone lies where a presence that was measured leaving
# last stood, while that presence's track is no longer detected or lies over it. Not an entry, and the reader may
# take it for the continuation of that presence (``incidents.entries``): who it is is not decided.
AT_LEFT_PLACE = "at_left_place"
BEGINS = (SEEN_ENTERING, BRIEFLY_OUTSIDE, NEAR_EDGE, NOT_FOLLOWED, FIRST_SEEN_INSIDE, AFTER_GAP, SCHEDULE_BEGAN, LINE_IN,
          NO_STEP_OUTSIDE, SHORT_BOX_OUTSIDE, AT_LEFT_PLACE)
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
_STEP, _RULE = "; step ", "; rule "  # beta.2 fix14: the step multiple and the rule's version, after the margin
_BESIDE = "; beside "  # beta.2 fix14: after those, the presence it began over and has not been apart from (a reference)
_REFERENCE = r"zone-[0-9a-f]{12}"  # the first seventeen characters of an episode ID
_MARGIN_STATED = re.compile(
    rf"(.*?); edge margin (\d\.\d+)(?:; step (\d+(?:\.\d+)?); rule (\d+)(?:; beside ({_REFERENCE}))?)?", re.DOTALL)
_NEVER_APART = " (never apart from "  # in an ENDED observation's reason, before the line's clause and " ended: "
_NEVER_APART_STATED = re.compile(rf" \(never apart from ({_REFERENCE})\)")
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
    (SHORT_BOX_OUTSIDE, re.compile(
        r"measured outside the zone before only while its box showed less of the person, as with a part hidden "
        r"\(entry not confirmed\)")),
    (SHORT_BOX_OUTSIDE, re.compile(  # as rule 4 wrote it (fix14's candidate)
        r"measured outside the zone before only while its box was shorter, as with the legs hidden "
        r"\(entry not confirmed\)")),
    (AT_LEFT_PLACE, re.compile(
        rf"first seen where a track measured leaving had stood, {_SECONDS} after its last detection "
        r"\(no entry observed; may be the same person\)")),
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
    polygon and so prove no entry and no departure. ``step`` and ``rule`` (beta.2 fix14): the step multiple and the
    rule's version the observation states (``RULE_VERSION``); None for one that states a margin alone, which was
    decided on one margin, without the step. ``beside``: the reference of the presence it began over and had not
    been measured apart from when it qualified (the first seventeen characters of that presence's episode ID)."""

    label: str
    ms: int | None = None
    coverage: str | None = None
    margin: float | None = None
    lapse: str | None = None
    step: float | None = None
    rule: int | None = None
    beside: str | None = None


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
    margin = step = rule = beside = None
    stated = _MARGIN_STATED.fullmatch(said)
    if stated is not None:
        said, margin = stated[1], float(stated[2]) or None  # (a reason cut off inside the number states none)
        if margin is not None and stated[3] is not None:
            step, rule, beside = float(stated[3]), int(stated[4]), stated[5]
    for label, pattern in _BEGAN_TEXTS:
        match = pattern.fullmatch(said)
        if match is None:
            continue
        if label == NOT_FOLLOWED:
            lapse = next(kind for kind, words in _LAPSE_WORDS.items() if words == match[1])
            return BeginFacts(label, margin=margin, lapse=lapse, step=step, rule=rule, beside=beside)
        ms = None if not match.groups() or match[1] is None else round(float(match[1]) * 1000)
        coverage = None
        if label == FIRST_SEEN_INSIDE and match[2] is not None:
            coverage = next(kind for kind, words in _COVERAGE_WORDS.items() if words == match[2])
        return BeginFacts(label, ms, coverage, margin, step=step, rule=rule, beside=beside)
    return None


def never_apart(reason: str) -> str | None:
    """For an ENDED observation's reason (beta.2 fix14): the reference of the presence this one began over and was
    never measured apart from, to its end (``BeginFacts.beside``); None when it says none."""
    head, found, _ = reason.rpartition(_ENDED)
    stated = _NEVER_APART_STATED.search(head) if found else None
    return None if stated is None else stated[1]


def reference(episode_id: str) -> str:
    """How one presence's record names another (beta.2 fix14): the first seventeen characters of its episode ID."""
    return episode_id[:17]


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
    # beta.2 fix14: the presence it began over and has not been measured apart from so far (that presence's episode
    # ID); None when there is none, or once the two were measured apart
    beside: str | None = None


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
    # beta.2 fix14: since its latest detection in the zone, a detection outside the zone's margin was not taken as
    # clear of the zone because its box was shorter (see OUT_SHORT)
    out_short: bool = False
    # beta.2 fix14: the other tracks' presences it began over and has not been measured apart from (track -> when that
    # presence began, its episode ID); emptied pair by pair when the two boxes are measured apart
    shadow: dict[_Number, tuple[int, str]] = field(default_factory=dict)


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
    # beta.2 fix14. ``move``: what the box's centre did over the step that led to this detection, and in how long
    # (``geometry.carried``). ``ref``: the box of the track in the zone that a shorter box is compared with (the
    # tallest for its width within the gap tolerance before its latest detection in the zone). ``short``: a detection of the stretch outside the polygon was not
    # taken as clear of the zone because its box was shorter. ``clear_box``: the box of the stretch's latest
    # detection clear of the zone. ``left``: since its latest detection in the zone, its presence's departure was
    # measured ("left the zone").
    move: Move | None = None
    ref: NormalizedBox | None = None
    ref_ns: int = 0  # when ``ref`` was detected
    short: bool = False
    clear_box: NormalizedBox | None = None
    left: bool = False
    # beta.2 fix15: the box of the track's latest detection in the zone (the place the person's box had there), kept
    # while the track is outside the polygon: a box that lies within it shows nothing of the person anywhere else
    place: NormalizedBox | None = None
    # beta.2 fix15: this detection did not continue the one before it only because its box had moved too far to be
    # followed (a jump: a first step from standing, or one far beyond the step before), with no other track's box at
    # the place it left or the place it reached: the motion over that step, and the track's latest decided
    # detection before it (``held``). If the next detection goes on with that motion, the step was a person's
    # (``ZoneRule._rejoined``); otherwise it stays the break it was. None: no such step.
    leap: Move | None = None
    held: _Before | None = None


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
        # Beta.2 fix15: everything the rule keeps per track is kept under the fields of the track's key as a plain
        # tuple (``_number``: equal exactly when the keys are), as ``_last_box`` and ``_apart`` already were. A track's
        # key is a validated model: building one for every track in every zone on every step, hashing it for every
        # lookup and comparing it field by field on every hit was about a third of a step's time, for the same
        # identity. A key is built only where one leaves the rule: in an observation and in the opt-in trace.
        self._episodes: dict[_Number, _Episode] = {}
        self._seen: dict[_Number, int] = {}  # latest processed detection time per current track
        self._before: dict[_Number, _Before] = {}  # each current track's latest decided detection (how a presence begins)
        self._policy = ContinuityPolicy()  # when a box jumped, and when two boxes overlap too much to tell them apart
        # beta.2 fix15: its two bounds as this rule compares them, at the bound reached (``_HALF_QUANTUM``)
        self._step_iou = self._policy.min_step_iou - _HALF_QUANTUM
        self._overlap_iou = self._policy.overlap_iou - _HALF_QUANTUM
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
        self._line_in: dict[_Number, int] = {}
        self._frame_ns: int | None = None  # the newest moment decided up to with live video (a new frame moves it)
        # beta.2 fix13: each current confirmed track's latest detected box (when, and where), for a neighbour that has
        # just gone undetected (``_step_break``)
        self._last_box: dict[_Number, tuple[int, NormalizedBox]] = {}
        # beta.2 fix14: for each current track, the other current tracks it was measured apart from on a step that
        # detected both, with both followed since without a gap or a jump (``_measured_apart``): two people, whichever
        # of the two each number is on now. Kept both ways, under the plain tuple of the key's fields as
        # ``_last_box`` is (hashing a key for every pair on every step of every zone cost 0.4 ms a step); bounded by
        # the current tracks.
        self._apart: dict[_Number, set[_Number]] = {}

    @property
    def active_episodes(self) -> int:
        return len(self._episodes)

    def line_view(self) -> dict[str, int] | None:
        """The threshold line's counts since this rule began (``rules.line.LineWatch.view``); None without a line."""
        return None if self._line is None else self._line.view()

    def presences(self) -> list[ZonePresence]:
        """The presences that have entered and not ended (at most one per current track)."""
        return [ZonePresence(self.zone.zone_id, episode.episode_id, episode.first.observed_mono_ns,
                             episode.last.observed_mono_ns,
                             min(episode.shadow.values())[1] if episode.shadow else None)
                for episode in self._episodes.values() if episode.entered]

    def evaluate(
        self,
        tracks: Sequence[TrackObservation],
        live: StreamIdentity | None,
        now: MonoInstant,
        trace: list[ZoneDecision] | None = None,
        current: dict[_Number, TrackObservation] | None = None,
    ) -> list[ZoneObservation]:
        """Call on every runtime step with the current tracks (empty while video is not live). ``now`` is the time
        a presence's gap is measured to: the newest frame's ingest time in the runtime (see the module's notes).
        ``trace``: a list to append this step's decisions to (the opt-in diagnostic); None records nothing.
        ``current``: the same tracks by ``_number``, when the caller has them (``ZoneRules`` makes them once a step
        for all its zones); nothing else is taken from it."""
        out: list[ZoneObservation] = []
        if current is None:
            current = {_number(track): track for track in tracks}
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
            self._apart.clear()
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
        # beta.2 fix13 (the second independent review, defect 2): a confirmed person detected within the gap tolerance
        # but not on this step. A box that now lies over theirs may be theirs: the tracker can pass a number to the box
        # of a person who has just gone undetected beside it, and "left the zone" then followed the other person. Whose
        # box is whose is not certain, as when both are detected (``_step_break``).
        # The boxes are kept under the fields of the track's key as a plain tuple (``_number``): the same identity, so
        # the same boxes are neighbours as when they were kept under the key itself, without building and hashing a
        # key for each lookup on every step of every zone (beta.2 fix13: that cost 0.2 ms a step).
        held = current  # (its keys are the tracks' numbers)
        for gone in [number for number in self._apart if number not in held]:
            self._forget_apart(gone)
            del self._apart[gone]
        around = [(key, track.box) for key, track in detected]
        detected_now = {number for number, _ in around}
        vanished = [(number, box) for number, (ns, box) in self._last_box.items()
                    if number in held and number not in detected_now
                    and 0 <= now.ns - ns <= self.zone.gap_tolerance_ns]
        # beta.2 fix15: where the tracks detected on this step were detected before it, within the gap tolerance (a
        # number that jumps onto the place another number has just left is an exchange, not a walk: ``_detection``)
        earlier = [(number, self._last_box[number][1]) for number in detected_now
                   if number in self._last_box and 0 <= now.ns - self._last_box[number][0] <= self.zone.gap_tolerance_ns]
        for key, track in detected:
            self._last_box[key] = (track.last_measured_mono_ns, track.box)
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
            out += self._detection(key, track, trace, vanished, around, earlier)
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
            # beta.2 fix14: outside the zone's margin only on detections whose box was shorter (the legs hidden)
            return _OUT_SHORT if episode.out_short else _OUT_EDGE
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
            # beta.2 fix14: a step whose boxes overlap too little is still followed when the new box lies where the
            # track's own motion, measured over the step before, carries the old one (``geometry.carried``): the
            # overlap of two consecutive boxes of a walking person falls with the frame rate, their motion does not
            if (iou(before.box, track.box) < self._step_iou
                    and not carried(before.box, before.move, track.box, track.observed_mono_ns - before.last_ns,
                                    self._step_iou)):
                return JUMP
        if any(iou(track.box, other) >= self._overlap_iou for other in beside):
            return OVERLAP
        return None

    def _held_back(self, ref: NormalizedBox | None, place: NormalizedBox | None,
                   box: NormalizedBox) -> tuple[bool, tuple[tuple[Point, Point], ...]]:
        """Where else the person could be standing when ``box`` shows only a part of them (beta.2 fix15; the review of
        20 December 2026, findings 1 and 2; rule 5). Returns ``(within, stretches)``.

        ``within``: ``box`` lies within ``place``, the box of the track's latest detection in the zone, but for the
        edge margin on each side. It then shows nothing of the person anywhere their box was not: the lower body
        hidden, one side hidden, a crouch, a box that also got narrower, a box cut by the picture, are all a part of
        the person where they stood, and none is evidence that they moved. (A whole box of the same size cannot lie
        within the place and have its point clear of the zone: the place's own point was in it.)

        ``stretches``: for a box that is not within the place (the person did move, or the place is not known), the
        straight stretches of points it would be tested at if it showed less of the person than ``ref`` does, the
        track's reference box in the zone, whose proportions are taken for the person's. *Shorter for its width*:
        the lower part may be missing (for a centre anchor the upper part too), so the person's height is what the
        width gives with the reference's proportions, and the tested point lies anywhere from the box's own to the one
        of a box that tall with the same top (or bottom). A width is no exact measure of a person, so the missing
        height is taken as up to ``PART_TOLERANCE`` of the whole height more, never more than twice what the
        proportions give as missing: a box that got narrower by a few pixels with its legs hidden projected a point
        short of the feet, 0.02 of the picture outside a shallow zone (the review's finding 1), and one that got wider
        projected a point beyond the zone's far edge, which read as clear of it because only that point was asked.
        Every point of the stretch is asked now (``geometry.segment_clearance``). *Narrower for its height*: one side
        may be missing, on either hand; the tested point lies anywhere on the level stretch between the points of the
        two boxes of the proportions' width that keep one side each, with the same allowance. A box of the
        reference's own proportions, however much smaller (a person further from the camera), gives no stretch and is
        trusted as before. The picture's border is no exception any more: a box cut by the picture's top keeps its
        own bottom only when nothing is missing below, and the same stretch says where the feet may be.

        Nothing here says who the box belongs to, and nothing is taken from a box of another track."""
        within = place is not None and _within(box, place) and _smaller(box, place)
        if ref is None or within:
            return within, ()
        ref_width, ref_height = ref.x2 - ref.x1, ref.y2 - ref.y1
        width, height = box.x2 - box.x1, box.y2 - box.y1
        if ref_width <= 0 or ref_height <= 0 or width <= 0 or height <= 0:
            return False, ()
        x = (box.x1 + box.x2) / 2
        bottom = self._anchor is Anchor.BOTTOM_CENTER
        full = width * ref_height / ref_width  # the height of a box of this width with ref's proportions
        missing = full - height
        if _millionths(missing) > 0:
            tall = full + min(missing, PART_TOLERANCE * full)
            if bottom:
                return False, (((x, box.y2), (x, box.y1 + tall)),)
            return False, (((x, box.y2 - tall / 2), (x, box.y1 + tall / 2)),)
        wide = height * ref_width / ref_height  # the width of a box of this height with ref's proportions
        missing = wide - width
        if _millionths(missing) > 0:
            half = (wide + min(missing, PART_TOLERANCE * wide) - width) / 2
            y = box.y2 if bottom else (box.y1 + box.y2) / 2
            return False, (((x - half, y), (x + half, y)),)
        return False, ()

    def _stretch_from_edge(self, stretch: tuple[Point, Point]) -> int | None:
        """How far a stretch of points lies outside the polygon, in whole millionths of the picture; None when some
        point of it is in the polygon."""
        found = segment_clearance(self._polygon, stretch[0], stretch[1])
        return None if found is None else _millionths(found)

    def _forget_apart(self, own: _Number) -> None:
        """What this track was measured apart from no longer holds for its number (it was not followed, or is gone)."""
        known = self._apart.get(own)
        if known:
            for other in known:
                theirs = self._apart.get(other)
                if theirs is not None:
                    theirs.discard(own)
            known.clear()

    def _measured_apart(self, own: _Number, track: TrackObservation, step: str | None,
                        around: Sequence[tuple[_Number, NormalizedBox]]) -> None:
        """Keeps which other tracks this confirmed detection is measured apart from: detected on the same step, their
        boxes not one over the other (``_one_over``). Beta.2 fix14, found by the comparison on fix13's random runs:
        "never measured apart" asked only since the later presence began, so a person who was detected across the
        room, walked up and stopped over another's box (an entry that is not followed without a break, fix13) read
        "may be the same person". Two numbers detected apart in one frame are two people for as long as each is
        followed from there: also through steps on which their boxes overlap (the two numbers may then be
        exchanged; they are still on two people). A gap longer than the tolerance, a jump, or a detection that is
        not confirmed ends it for that number: a tracker gives a free number to a new box, and what was apart
        before is not known to be the box it is on now. Costs a set lookup a pair once the two are known apart."""
        confirmed = track.status is TrackStatus.CONFIRMED
        if not confirmed or (step is not None and step != OVERLAP):
            self._forget_apart(own)
        if not confirmed:
            return
        known = self._apart.get(own)
        if known is None:
            known = self._apart[own] = set()
        for other, box in around:
            if other not in known and other != own and not self._one_over(track.box, box):
                known.add(other)
                self._apart.setdefault(other, set()).add(own)

    def _one_over(self, a: NormalizedBox, b: NormalizedBox) -> bool:
        """Whether two boxes lie one over the other so far that they may be one person's (beta.2 fix14): they overlap
        by the identity rule's ``min_step_iou`` or more (as much as a track's own box overlaps its next one: either
        could be the other's continuation), or one lies within the other but for the edge margin (a box of a part
        of a person). Two people who stand side by side with their boxes overlapping by less than that are two:
        ``overlap_iou``, at which a track is no longer followed, is deliberately not the bound here."""
        if iou(a, b) >= self._step_iou:  # beta.2 fix15: at exactly the bound they are one over the other
            return True
        return _within(a, b) or _within(b, a)

    def _left_place(self, key: _Number, box: NormalizedBox, at_ns: int) -> int | None:
        """For a track first detected in the zone (beta.2 fix14, finding 1b): whether its box lies where a presence
        that was measured leaving last stood in the zone (their boxes overlap by ``min_step_iou``: where that track
        would have been followed to), while that presence's track, detected within the gap tolerance, is no longer
        detected or lies over it (``overlap_iou``). Returns how long ago that track was last detected (ns; 0 when it
        is detected on this step), or None. The detections are then those of a departure and a second arrival, and
        equally those of one person whose box was displaced and who was given a new number."""
        nearest = None
        for other, before in self._before.items():
            if other == key or not before.left or before.ref is None:
                continue
            latest = self._last_box.get(other)
            if latest is None or not 0 <= at_ns - latest[0] <= self.zone.gap_tolerance_ns:
                continue
            if (iou(box, before.ref) >= self._step_iou
                    and iou(box, latest[1]) >= self._overlap_iou):
                nearest = at_ns - latest[0] if nearest is None else min(nearest, at_ns - latest[0])
        return nearest

    def _detection(
        self, key: _Number, track: TrackObservation, trace: list[ZoneDecision] | None = None,
        vanished: Sequence[tuple[_Number, NormalizedBox]] = (),
        around: Sequence[tuple[_Number, NormalizedBox]] = (),
        earlier: Sequence[tuple[_Number, NormalizedBox]] = (),
    ) -> list[ZoneObservation]:
        out: list[ZoneObservation] = []
        anchor = anchor_point(track.box, self._anchor)  # the one point this rule tests (and the trace shows)
        why_out = self._why_not_in_zone(track, anchor)
        episode = self._episodes.get(key)
        before = self._before.get(key)
        at = track.observed_mono_ns
        beside = [box for other, box in around if other != key]
        # beta.2 fix14: the track's reference box in the zone; fix15: and the place its box had there. Where this box
        # would be tested if it showed only a part of the person (``_held_back``) is asked of a detection outside
        # the polygon, and of every confirmed detection of a zone with a line (for which side of it the person is on)
        ref = None if before is None else before.ref
        place = None if before is None else before.place
        within, stretches = False, ()
        if why_out == "left the zone" or (self._line is not None and why_out != "track not confirmed"):
            within, stretches = self._held_back(ref, place, track.box)
        if self._line is not None:
            doubts = [point for stretch in stretches for point in stretch]
            if within and place is not None:
                doubts.append(anchor_point(place, self._anchor))
            self._at_the_line(key, track, anchor, why_out, episode, beside, doubts)
        own = key
        step = self._step_break(before, track, [*beside, *(box for number, box in vanished if number != own)])
        move: Move | None = None
        if before is not None and at > before.last_ns:
            (x0, y0), (x1, y1) = centre(before.box), centre(track.box)
            move = (x1 - x0, y1 - y0, at - before.last_ns)
        # beta.2 fix15 (the review of 20 December 2026, the walks not seen at low frame rates): a step too far to be
        # followed may be a person's first step from standing, or one that more than doubled the step before: at
        # 100 and 200 ms a frame the scripted and the eased walks into a zone lost what had been measured outside
        # it on such a step. It is kept apart here (``leap``) when no other track's box, detected now or within the
        # gap tolerance, lies over the place it left or the place it reached (a number that takes another's
        # place, or leaves its own to another, is an exchange); and when the very next detection goes on with the
        # same motion (``geometry.continues``: at least half of it, the same way) the step is taken as followed,
        # with what was measured before it. One displaced detection, a detection that returns, a number that
        # moves to a box that stands, a gap and a new stream epoch stay the breaks they were: nothing is carried
        # through a frame that measured nothing.
        leap: Move | None = None
        if before is not None:
            if step == JUMP and move is not None:
                nearby = [*beside, *(box for number, box in vanished if number != own),
                          *(box for number, box in earlier if number != own)]
                if not any(iou(before.box, other) >= self._overlap_iou or iou(track.box, other) >= self._overlap_iou
                           for other in nearby):
                    leap = move
            elif (step is None and before.leap is not None and before.held is not None
                  and continues(before.box, before.leap, track.box, at - before.last_ns, self._step_iou)):
                before = self._rejoined(before, episode)
        self._measured_apart(own, track, step, around)
        if episode is not None and episode.shadow:
            # beta.2 fix14: measured apart from a presence it began over, on a step that detected both: two, not one
            for other, box in around:
                if other in episode.shadow and not self._one_over(track.box, box):
                    del episode.shadow[other]
        if why_out is not None:
            # clear of the zone: outside the polygon by more than the edge margin (only that is evidence of an exit
            # or, later, of an entry; the alert rule's own test stays the polygon). Beta.2 fix14: in whole
            # millionths of the picture, so that a point at exactly the margin, or at exactly twice the margin, is
            # decided by the rule and not by the last bit of a subtraction
            margin, far = _millionths(EDGE_MARGIN), _millionths(STEP_MARGINS * EDGE_MARGIN)
            distance = _millionths(edge_distance(self._polygon, anchor)) if why_out == "left the zone" else 0
            clear = why_out == "left the zone" and distance > margin
            # beta.2 fix13: twice the margin from the edge (STEP_MARGINS): what a measured exit or entry needs. Beta.2
            # fix14: at exactly twice the margin it is one (the scripted true steps that end exactly there were
            # counted before, by a subtraction's last bit, and are still counted; the same step across the opposite
            # edge, which that bit left out, is counted too)
            stepped = clear and distance >= far
            short = False
            if clear and within:
                # beta.2 fix15: the box lies within the place the track's box had in the zone: a part of the person
                # where they stood, which proves no departure
                clear, stepped, short = False, False, True
            elif clear and stretches:
                # beta.2 fix14: with the proportions of its reference box in the zone, the same box would test other
                # points: clear of the zone, and beyond twice the margin, only if they are too. Fix15: every point
                # of the stretch from the box's own to the furthest of them is asked, not that last point alone
                found = [self._stretch_from_edge(stretch) for stretch in stretches]
                if any(distance is None or distance <= margin for distance in found):
                    clear, stepped, short = False, False, True
                elif any(distance < far for distance in found):  # type: ignore[operator]
                    stepped = False
            if episode is not None:
                episode.out_reason, episode.out_last_ns = why_out, at
                episode.out_short = episode.out_short or short
                self._measured_out(episode, why_out, clear, step, at, stepped)
            latest = self._outside(before, why_out, clear, step, track, stepped)
            latest.move, latest.ref, latest.ref_ns = move, ref, 0 if before is None else before.ref_ns
            latest.place = place
            if leap is not None and before is not None:
                before.held = None  # one step back, never a chain of them
                latest.leap, latest.held = leap, before
            if why_out == "left the zone":
                carried_on = before is not None and before.kind in ("clear", "edge") and step is None
                latest.short = short or (carried_on and before.short)  # type: ignore[union-attr]
                # its presence's departure was measured ("left the zone"): kept while the track stays out of the zone
                latest.left = ((episode is not None and episode.entered and episode.left_seen)
                               or (before is not None and before.kind != "in" and before.left))
            self._before[key] = latest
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
            began = self._began(before, at, step, key, track.box)
            # beta.2 fix13: a crossing of the line says how a presence began only with the polygon's own measured
            # entry (seen entering: clear of the zone for the whole tolerance, followed without a break into it);
            # before, one detection clear of the zone was enough
            episode = _Episode(episode_id=self._episode_id(track), first=track, last=track, began=began,
                               from_outside=began.startswith("seen entering"))
            if not episode.from_outside:
                # beta.2 fix14 (finding 1c): it begins over another presence's box, measured within the gap
                # tolerance: until the two are measured apart it may be a second box of the same person. A track
                # that was seen entering came from outside, on its own: it is no second box of one who stood here.
                # Not over a presence whose track this one was measured apart from before, both followed since
                # (``_measured_apart``): those are two people, one of whom now stands over the other.
                apart = self._apart.get(own, ())
                episode.shadow = {
                    other: (held.first.observed_mono_ns, held.episode_id)
                    for other, held in self._episodes.items()
                    if other != key and other not in apart
                    and 0 <= at - held.last.observed_mono_ns <= self.zone.gap_tolerance_ns
                    and self._one_over(track.box, held.last.box)}
            self._episodes[key] = episode
            label = STARTED
        elif episode.entered:
            label = INSIDE
        # beta.2 fix14: the box a shorter one is compared with is the tallest for its width that the track had in the
        # zone within the gap tolerance (a box that loses its lower part little by little while still in the zone
        # is compared with what it was), and this one after that
        tall, tall_ns = track.box, at
        if (before is not None and before.kind == "in" and before.ref is not None
                and at - before.ref_ns <= self.zone.gap_tolerance_ns and _taller(before.ref, track.box)):
            tall, tall_ns = before.ref, before.ref_ns
        if leap is not None and before is not None:
            before.held = None  # one step back, never a chain of them
        self._before[key] = _Before(at, "in", track.box, move=move, ref=tall, ref_ns=tall_ns, place=track.box,
                                    leap=leap, held=before if leap is not None else None)
        episode.last = track
        # in the polygon (again): whatever was measured outside it, and whatever it crossed, it has not left the zone
        episode.out_reason = episode.out_last_ns = episode.out_lapse = episode.out_clear_since_ns = None
        episode.left_seen = episode.line_left = episode.out_moved = episode.out_short = False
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

    def _rejoined(self, landed: _Before, episode: _Episode | None) -> _Before:
        """A step too far to be followed (``landed.leap``, from ``landed.held`` to ``landed``) turned out to be the
        first of a walk: the next detection went on with its motion (beta.2 fix15). Returns ``landed`` as it would
        have been had that step been followed, and puts right what the step did to an open presence: a stretch
        measured outside the zone before the step goes on through it (how the next presence begins); a presence
        that began on the step began as its track was followed into the zone; and for a presence whose track left
        the zone on the step, the measurement of its departure starts with that detection instead of ending there."""
        prior = landed.held
        assert prior is not None
        if landed.kind == "in":
            if (episode is not None and not episode.entered
                    and episode.first.observed_mono_ns == landed.last_ns and prior.kind != "in"):
                episode.began = self._began(prior, landed.last_ns, None, _number(episode.first), episode.first.box)
                episode.from_outside = episode.began.startswith("seen entering")
            return landed
        if landed.kind not in ("clear", "edge"):
            return landed
        if prior.kind == "in":
            if episode is not None and episode.out_lapse == JUMP and episode.out_clear_since_ns is None:
                episode.out_lapse = None
                if landed.kind == "clear":
                    episode.out_clear_since_ns = landed.last_ns
                    episode.out_moved = episode.out_moved or landed.stepped
            return landed
        if prior.kind not in ("clear", "edge") or prior.lapse is not None:
            return landed
        joined = _Before(landed.last_ns, landed.kind, landed.box,
                         prior.clear_since_ns if prior.clear_since_ns is not None else landed.clear_since_ns,
                         landed.clear_last_ns if landed.clear_last_ns is not None else prior.clear_last_ns,
                         None, prior.stepped or landed.stepped, move=landed.move, ref=landed.ref,
                         ref_ns=landed.ref_ns, short=prior.short or landed.short,
                         clear_box=landed.clear_box if landed.clear_box is not None else prior.clear_box,
                         left=landed.left or prior.left, place=landed.place)
        return joined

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
        clear_box = before.clear_box if since is not None and before is not None else None
        if clear and step != OVERLAP:
            if since is None:
                since, lapse, stepped = at, None, False  # clear from here on: a break before this detection is behind it
            last = at
            stepped = stepped or stepped_now
            clear_box = track.box
        return _Before(at, "clear" if clear else "edge", track.box, since, last, lapse, stepped, clear_box=clear_box)

    def _at_the_line(self, key: _Number, track: TrackObservation, anchor: Point, why_out: str | None,
                     episode: _Episode | None, others: Sequence[NormalizedBox], doubts: Sequence[Point] = ()) -> None:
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
        if any(self._line.line.side(point) != self._line.line.side(anchor) for point in doubts):
            # beta.2 fix14: the same box with its lower part missing would be on another side of the line (the legs
            # hidden); fix15: or a part of the person where their box was, or with one side missing: which side
            # the person is on is not measured, and nothing is crossed on such a detection
            self._line.unsure(key, SHORTER)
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

    def _began(self, before: _Before | None, at_ns: int, step: str | None = None, key: _Number | None = None,
               box: NormalizedBox | None = None) -> str:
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
            short = ("measured outside the zone before only while its box showed less of the person, as with a part "
                     "hidden (entry not confirmed)")
            if before.clear_since_ns is None or before.clear_last_ns is None:
                if before.short:  # beta.2 fix14: outside the margin only on detections whose box showed a part
                    return short
                return "measured outside the zone before only within its edge margin (entry not confirmed)"
            if box is not None and before.clear_box is not None:
                # beta.2 fix14: its latest detection clear of the zone, with this box's proportions, would test a
                # point that is not clear of it: the box grew into the zone, which proves no entry. Fix15: likewise
                # when that detection's box lies within this one (a part of the person where they now stand)
                margin = _millionths(EDGE_MARGIN)
                within, stretches = self._held_back(box, box, before.clear_box)
                if within:
                    return short
                for stretch in stretches:
                    found = self._stretch_from_edge(stretch)
                    if found is None or found <= margin:
                        return short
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
        if key is not None and box is not None:
            ago = self._left_place(key, box, at_ns)
            if ago is not None:  # beta.2 fix14 (finding 1b)
                return (f"first seen where a track measured leaving had stood, {seconds(ago)} after its last detection "
                        "(no entry observed; may be the same person)")
        since = None if self._coverage_since_ns is None else at_ns - self._coverage_since_ns
        if since is not None and 0 <= since <= tolerance and self._coverage_kind is not None:
            return f"first seen in the zone {seconds(since)} after {_COVERAGE_WORDS[self._coverage_kind]} (no entry observed)"
        return "first seen in the zone (no entry observed)"

    def _decided(
        self, key: _Number, track: TrackObservation, anchor: Point, label: str, episode: _Episode | None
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
        return ZoneDecision(self.zone.zone_id, track.key, label, frame_seq=track.frame.frame_seq, box=track.box,
                            anchor=anchor, inside=inside, confirmed=track.status is TrackStatus.CONFIRMED,
                            confidence=track.detector_confidence, presence_ms=presence, unseen_ms=unseen)

    def _skipped(self, key: _Number, track: TrackObservation, label: str, now_ns: int) -> ZoneDecision:
        """The trace of a current track with no new detection on this step (shown as text: its box is older)."""
        episode = self._episodes.get(key)
        presence = unseen = None
        if episode is not None:
            presence = (episode.last.observed_mono_ns - episode.first.observed_mono_ns) // NS_PER_MS
            unseen = max(0, now_ns - episode.last.observed_mono_ns) // NS_PER_MS
        return ZoneDecision(self.zone.zone_id, track.key, label, frame_seq=track.frame.frame_seq,
                            confirmed=track.status is TrackStatus.CONFIRMED, presence_ms=presence, unseen_ms=unseen)

    def _stopped(self, key: _Number, episode: _Episode, why: str, at_ns: int) -> ZoneDecision:
        """The trace of a presence that stopped: RESET if it had not entered (the dwell starts again), else ENDED."""
        return ZoneDecision(self.zone.zone_id, episode.last.key, ENDED if episode.entered else RESET, why=why,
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
    def _gone_reason(key: _Number, live: StreamIdentity | None, *, stalled: bool = False) -> str:
        if live is None:
            return "no fresh video (stall, outage or disconnect)"
        if key[:4] != (live.camera_id, live.boot_id, live.run_id, live.stream_epoch):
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
        # beta.2 fix14: the presence it began over and was never measured apart from (the one that began first)
        apart = f"{_NEVER_APART}{reference(min(episode.shadow.values())[1])})" if episode.shadow else ""
        return [self._observation(episode, ZonePhase.ENDED,
                                  f"presence in zone {self.zone.zone_id!r}{apart}{crossed} ended: {why}")]

    def _entered_reason(self, episode: _Episode) -> str:
        seconds = (episode.last.observed_mono_ns - episode.first.observed_mono_ns) / 1e9
        what = "restricted zone" if self.zone.rule == "restricted" else "zone"
        when = "" if self._schedule is None else " during its schedule"
        head = (f"confirmed track {episode.last.track_id} in {what} {self.zone.zone_id!r}{when} "
                f"for {seconds:.1f} s (threshold {self.zone.min_duration_s:g} s); identity not considered")
        # beta.2 fix14: the rule this was decided under (its margin, its step multiple, its version), and the presence
        # it began over and has not been apart from. A reason holds 300 characters: what a reader decides on is its
        # end, so the head is cut if the whole does not fit (before, a long zone name could cut the margin off, and
        # the record then read as an earlier build's)
        beside = f"{_BESIDE}{reference(min(episode.shadow.values())[1])}" if episode.shadow else ""
        tail = (f"{_BEGAN}{episode.began}{_MARGIN}{EDGE_MARGIN:g}{_STEP}{STEP_MARGINS:g}{_RULE}{RULE_VERSION}"
                f"{beside}")
        return head[:max(0, REASON_LENGTH - len(tail))] + tail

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
            reason=reason[:REASON_LENGTH],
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
        current = {_number(track): track for track in tracks}  # beta.2 fix15: once a step, for every zone
        for rule in self._rules:
            out += rule.evaluate(tracks, live, now, trace, current)
        self._evaluated = now
        return out
