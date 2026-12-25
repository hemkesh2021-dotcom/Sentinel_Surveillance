"""The zone entries of a case, read back from its stored rule observations (beta.2 incident analytics, increment 1).

A zone rule records one ENTERED observation when a presence qualifies (it lasted ``min_duration``) and one ENDED
observation when that presence stops; both carry the presence's episode ID, and the incident service groups them into
a case (``incidents.service``). Until now the dashboard's overview showed a case's title and its first and latest
times; how many entries it holds, how long each lasted and whether anyone was seen leaving were only in the rows of
its page. This module derives those facts for the overview, from what is already stored:

- **Entries are distinct episode IDs.** A repeated observation is dropped by the incident service; a second row of an
  episode (its ENDED) adds to that entry and never counts as another. Two episodes that share a case stay two.
- **Dwell is the measured span** between a presence's first and latest in-zone detections, on the monotonic clock of
  its boot (``ZoneObservation.duration_ms``): the ENDED observation's once there is one, else the ENTERED one's (the
  time it had lasted when it qualified), or the span the running rule reports for a presence it still holds. Only for
  an entry that was seen leaving is it the whole visit; for every other it is a lower bound, and the state says so.
  A presence the rule still holds also says how long ago its latest in-zone detection was (``unseen_ms``): the rule
  keeps a presence for the gap tolerance after the person is last measured in the zone, so "held" is not "there now".
- **A departure is stated only when it was measured.** ``state`` is LEFT only for an ENDED observation whose reason
  the rule wrote for a track detected outside the zone (``rules.zones.end_cause``). A lost track, lost video (a
  disconnect, or a stall that ended the track), a reconnect, a person no longer detected, a record that ends without
  an end, or an end this build cannot read all leave the departure unknown (``cause`` says which): the entry stays,
  with the measured time as "at least".
- **Review is a specific open question, on an unresolved case only.** ``review`` is set when a case that nobody has
  acknowledged, resolved or dismissed holds an entry whose departure is unknown: whether that person left. An entry
  that was seen leaving, one the rule still holds, and one whose zone schedule ended ask nothing.

**Presences, not visits (beta.2 doorway batch).** An entry of this module is one *presence*: one track's continuous
stay of at least the zone's minimum time. It is not a person and not a visit: a tracker that loses a person and
finds them again makes two, and nothing here joins presences by track number, nearness or time. What the record can
say about visits is a minimum, and the case states it (``visits``), apart from what it observed:

- **No exact number and no upper bound (the independent review of 17 December 2026, finding 5).** The number of
  presences was given as the most visits there can be, and a case whose fewest and most were equal read as an
  exact count. Neither holds: one presence can be more than one visit (a person who steps out of the zone and back
  within the gap tolerance stays one presence; so does a track that passes from one person to another; a zone's
  threshold line can count two inward crossings within one presence), and a visit nobody detected made none. So
  the case states what was observed (``presences``; ``line_in`` and ``line_out``: the presences whose record says
  that they began or ended with a confirmed crossing of the zone's line), the minimum that can be defended
  (``visits.at_least``), and how many presences that minimum leaves undecided (``visits.undecided``: each may be a
  visit of its own or the continuation of another; None when the case holds more rows than are read).
- ``at_least`` is the fewest visits the presences can be. A presence may continue an earlier one only if the earlier
  one's track was measured in the zone for the last time before this one's first detection there, the earlier one
  was not seen leaving, and this one was not seen entering (``rules.zones.SEEN_ENTERING``). Two presences measured
  in the zone at the same time are two visits; a presence that was seen leaving ended its visit; one that was seen
  entering, or crossed the zone's threshold line inward (``rules.zones.ENTRIES_SEEN``), began one; one whose end
  states the polygon's own measured departure ("left the zone") was seen leaving, with or without a crossing of the
  line outward (beta.2 fix13: a crossing alone, as the build before wrote it after one detection clear of the zone,
  is a crossing and no departure; such a record is read so, without being rewritten). The fewest chains of presences that may
  continue one another is the bound (``_fewest_visits``). **Seen, for the bound, is what the rule measured clear of
  the zone's edge margin on a track it followed without a break** (``rules.zones``, the review of 17 December 2026):
  a record says so by stating its margin in its ENTERED observation (``BeginFacts.margin``). A presence that ended
  outside the polygon only within the margin, only briefly, after a gap, a jump of its box or under another
  person's box was not seen leaving, and the next one may continue it. A build before the margin wrote "left the
  zone" and "seen entering" for any distance outside the polygon, and a build before that for any last detection
  outside it, were it one frame before the track was lost: their presences are shown as recorded, and neither
  their "left" nor their "seen entering" separates two presences. A presence the running rule still
  holds was last measured in the zone at its latest detection there, which may be up to the gap tolerance ago: one
  that began after that may continue it.
  Times are the monotonic times of the observations' own payloads, never the wall clock; a presence whose payload
  does not give them proves nothing and is left out of the bound.

**Which rule a record was decided under (beta.2 fix14; the review of 19 December 2026, finding 6).** A record's
"seen entering" and "left the zone" mean what the rule that wrote them measured, and the rule has changed three
times (``rules.zones.RULE_VERSION``). An ENTERED observation states it: nothing (before the edge margin: any
distance outside the polygon counted); the margin alone (the build installed and tested on 17 December: clear of the
margin, no step asked; fix13's uninstalled candidate wrote the same words, so its records read as these); or the
margin, the step multiple and the rule's version (this build). **Only a record that states a rule this build counts
(``RULES_COUNTED``) is seen entering or seen leaving for the bound**: yesterday's decision on one margin is never
read as today's evidence beyond two. Every other record is shown as recorded, says which kind it is
(``policy``: "current", "one_margin", "other_rule"; no margin at all is the earlier build's, as before), is in
neither count of seen entries and exits (``one_margin`` and ``earlier_rule`` count them), and separates nothing.
Nothing stored is rewritten: the stored rows of every build are read as they are.

**What the same detections could also be (beta.2 fix14, finding 1).** Three statements of this build's records keep
the bound from counting one stay twice (``rules.zones``, the module's notes). A presence that ended "only while its
box was shorter" (the legs hidden) was not seen leaving (``SHORT_BOX``), and one that began after such a stretch
was not seen entering. A presence "first seen where a track measured leaving had stood" (``AT_LEFT_PLACE``) may
continue a presence that was seen leaving: the detections are those of a second arrival and equally those of one
person under a new number, so it is undecided, and the first presence's record stays as it is. A presence that
began over another presence's box and was never measured apart from it (``beside``: its end says so; while the
rule holds it, the runtime's status does; a record that ends without either is read from its ENTERED observation)
may be a second box of the same person: the two are counted as one visit at least, whatever their times, unless it
was seen entering. Two presences measured in the zone at the same time whose boxes were measured apart are two
visits, as before. None of this joins presences: nothing says who anyone is.

How each presence began comes from its ENTERED observation's reason (``rules.zones.begin_facts``): ``began`` is one of
``rules.zones.BEGINS``, or None for an observation of an earlier build, which claims nothing. ``seen_entering`` and
``seen_leaving`` count the presences with a measured entry and a measured exit, as a record that states its edge
margin measured them; ``earlier_rule`` counts the presences recorded without that statement (an earlier build's:
their "left the zone" and "seen entering" are shown as recorded, are not counted as seen, and separate nothing; an
entry of this build carries ``margin``: True); ``coverage_interrupted`` those that
began when the video had only just started, reconnected or resumed, or that ended with the video.

**Still in the zone, or never recorded?** The database alone cannot tell an entry whose presence continues from one
whose end was never written (the runtime stopped, or the observation was dropped). ``presence_view`` is what the
running rule holds, published with the runtime's status: the episodes that have entered and not ended, and the frame
time the rules have decided up to. An entry without an end is PRESENT when the rule holds it, NO_END_YET while that
cannot be decided (no runtime facts, a status older than the case's newest entry, observations still waiting to be
recorded, more presences than are listed), and departure unknown when the rule that observed it no longer holds it
(END_NOT_RECORDED) or is gone: another start of the runtime, or a finished run's record (RECORD_ENDS). The caller reads
the runtime's status before the database, so the database is never older than the status it is compared with.

**Bounds.** Per case, the latest ``ROWS_READ`` evidence rows are read without their payloads, and the payloads of
the ``ENTRIES_SHOWN`` latest entries only; a case with more rows reports its count as a lower bound (``at_least``).
The runtime lists at most ``PRESENCES_LISTED`` presences. Numbers, times and fixed labels only: no reason text, track
ID or frame leaves this module, and the page words them.

Standard library and the project's contracts; read only.
"""

from __future__ import annotations

import heapq
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta, timezone
from typing import Any

from pydantic import ValidationError

from ..media.clock import MonoInstant
from ..rules.zones import (
    AT_LEFT_PLACE,
    BEGINS,
    ENTRIES_SEEN,
    EXPIRED,
    LINE_IN,
    NEW_EPOCH,
    NO_VIDEO,
    NOT_CONFIRMED,
    OUTSIDE,
    OUT_BRIEF,
    OUT_BROKEN,
    OUT_EDGE,
    OUT_NO_STEP,
    OUT_SHORT,
    OUT_UNSEEN,
    OUTSIDE_SCHEDULE,
    RULE_VERSION,
    STALLED,
    UNDETECTED,
    ZONE_KINDS,
    ZoneObservation,
    ZonePresence,
    begin_facts,
    end_cause,
    end_lapse,
    line_exit,
    never_apart,
    reference,
)

ROWS_READ = 512  # a case's latest evidence rows read for its entries (without payloads)
ENTRIES_SHOWN = 3  # the latest entries listed with their times and dwell
ENTRIES_DETAILED = 32  # the latest entries a case's own page lists, each with how it began and ended
PRESENCES_LISTED = 16  # presences the runtime lists in its status (one per tracked person in a zone)
UTC_TEXT = "%Y-%m-%dT%H:%M:%S.%fZ"  # incidents.service.utc_text
RULES = {kind: rule for rule, kind in ZONE_KINDS.items()}  # evidence kind -> "restricted" | "dwell"
REVIEWED_STATUSES = ("candidate", "open")  # a case nobody has acknowledged, resolved or dismissed
# Beta.2 fix14: the rule versions (rules.zones.RULE_VERSION) whose "seen entering" and "left the zone" this build
# counts as seen: this build's own. A record that states another rule, a margin without a rule (decided on one margin)
# or nothing is shown as recorded and separates nothing.
RULES_COUNTED = (RULE_VERSION,)
CURRENT_RULE, ONE_MARGIN, OTHER_RULE = "current", "one_margin", "other_rule"  # an entry's ``policy``
POLICIES = (CURRENT_RULE, ONE_MARGIN, OTHER_RULE)

# An entry's state.
LEFT = "left"  # measured outside the zone after its last detection in it: the departure was observed
PRESENT = "present"  # the running rule holds this presence now
NO_END_YET = "no_end_yet"  # no end is recorded, and nothing here says whether the presence continues
SCHEDULE_ENDED = "schedule_ended"  # still in the zone when its schedule ended: the rule stopped counting
DEPARTURE_UNKNOWN = "departure_unknown"  # it ended, or its record ends, without a measured departure (see cause)
STATES = (LEFT, PRESENT, NO_END_YET, SCHEDULE_ENDED, DEPARTURE_UNKNOWN)
# Why a departure is unknown.
VIDEO_LOST, RECONNECTED, TRACK_LOST, NOT_DETECTED, TRACK_UNCONFIRMED = (
    "video_lost", "reconnected", "track_lost", "not_detected", "track_unconfirmed")
LEFT_UNCONFIRMED = "left_unconfirmed"  # last measured outside the zone, then no longer detected: no exit was seen
LEFT_BRIEFLY = "left_briefly"  # measured clear of the zone's edge only briefly before the tolerance ran out
EDGE_ONLY = "edge_only"  # measured outside the zone only within its edge margin: it may not have left at all
LEFT_BROKEN = "left_broken"  # measured outside the zone on a track that was not followed without a break (``lapse``)
NO_STEP = "no_step"  # beta.2 fix13: clear of the zone long enough, but never beyond twice its edge margin
SHORT_BOX = "short_box"  # beta.2 fix14: outside the zone only while its box was shorter (the legs hidden)
RECORD_ENDS = "record_ends"  # no end is recorded and the rule that observed it is gone (a finished run, another start)
END_NOT_RECORDED = "end_not_recorded"  # no end is recorded and the running rule no longer holds the presence
END_UNREADABLE = "end_unreadable"  # an end is recorded with a reason this build does not read
CAUSES = (VIDEO_LOST, RECONNECTED, TRACK_LOST, NOT_DETECTED, TRACK_UNCONFIRMED, LEFT_UNCONFIRMED, LEFT_BRIEFLY,
          EDGE_ONLY, LEFT_BROKEN, NO_STEP, SHORT_BOX, RECORD_ENDS, END_NOT_RECORDED, END_UNREADABLE)
_UNKNOWN_BY = {NO_VIDEO: VIDEO_LOST, STALLED: VIDEO_LOST, NEW_EPOCH: RECONNECTED, EXPIRED: TRACK_LOST,
               UNDETECTED: NOT_DETECTED, NOT_CONFIRMED: TRACK_UNCONFIRMED, OUT_UNSEEN: LEFT_UNCONFIRMED,
               OUT_BRIEF: LEFT_BRIEFLY, OUT_EDGE: EDGE_ONLY, OUT_BROKEN: LEFT_BROKEN, OUT_NO_STEP: NO_STEP,
               OUT_SHORT: SHORT_BOX}
COVERAGE_CAUSES = (VIDEO_LOST, RECONNECTED)  # a presence that ended with the video: coverage was interrupted
DEPARTURE_QUESTION = "departure_unknown"  # review: did the person of this entry leave the zone?


def presence_view(evaluated: MonoInstant | None, presences: Sequence[ZonePresence], *,
                  unrecorded: int = 0) -> dict[str, Any] | None:
    """What the running zone rules hold, for the runtime's status (``case_entries`` reads it): the frame time they
    have decided up to, each presence that has entered and not ended with its measured span so far and the time
    since its latest in-zone detection, at most ``PRESENCES_LISTED`` (the rest counted), and how many rule
    observations still wait to be recorded. None before the rules' first evaluation."""
    if evaluated is None:
        return None
    listed = presences[:PRESENCES_LISTED]
    return {
        "boot_id": evaluated.boot_id,
        "evaluated_mono_ns": evaluated.ns,
        # episode -> (measured span so far, time since its latest in-zone detection), in ms
        "present": {p.episode_id: [max(0, p.last_mono_ns - p.first_mono_ns) // 1_000_000,
                                   max(0, evaluated.ns - p.last_mono_ns) // 1_000_000] for p in listed},
        "omitted": len(presences) - len(listed),
        "unrecorded": unrecorded,
        # beta.2 fix14: each listed presence that began over another presence's box and has not been measured apart
        # from it so far -> that presence's episode (absent from here once the two were measured apart)
        "beside": {p.episode_id: p.beside for p in listed if p.beside},
    }


def case_entries(
    c: sqlite3.Connection,
    incident_id: str,
    kind: object,
    status: object,
    *,
    boot_id: object = None,
    last_mono_ns: object = None,
    presence: Mapping[str, Any] | None = None,
    finished: bool = False,
    detail: bool = False,
) -> dict[str, Any] | None:
    """One case's zone entries (see the module's notes); None for a case that is not a zone rule's.

    ``status`` is the case's status; ``boot_id`` and ``last_mono_ns`` are its ``last_boot_id`` and ``last_mono_ns``
    columns (every entry of a case is from one boot, and none is later than that time). ``presence``: the running
    runtime's ``presence_view``, read before this database. ``finished``: the database is a finished run's record.
    ``detail`` (the case's own page): also ``shown_all``, the latest ``ENTRIES_DETAILED`` presences, oldest first,
    each with its measured times.
    """
    rule = RULES.get(kind) if isinstance(kind, str) else None
    if rule is None:
        return None
    # The two monotonic times of each observation, cut out of its stored payload by SQLite (the payload's own page is
    # read for the row's other columns anyway; the payload itself is not copied): for the fewest visits only.
    rows = c.execute(
        "SELECT evidence_seq, episode_id, phase, observed_utc, reason, "
        f"{_cut('first_mono_ns')}, {_cut('last_mono_ns')} FROM incident_evidence "
        "WHERE incident_id = ? ORDER BY evidence_seq DESC LIMIT ?", (incident_id, ROWS_READ + 1)).fetchall()
    at_least = len(rows) > ROWS_READ
    episodes: dict[str, dict[str, Any]] = {}
    for seq, episode_id, phase, observed_utc, reason, first, last in reversed(rows[:ROWS_READ]):  # recorded order
        episode = episodes.setdefault(episode_id, {})
        if phase in ("entered", "ended"):  # the first row of a phase; a repeat adds nothing
            episode.setdefault(phase, (seq, observed_utc, reason, _whole(first), _whole(last)))
    open_as = _open_state(presence, finished, boot_id, last_mono_ns)
    entries = [_entry(episode_id, episode, open_as, presence) for episode_id, episode in episodes.items()]
    shown = entries[-ENTRIES_SHOWN:]
    listed = entries[-ENTRIES_DETAILED:] if detail else []
    _add_measured(c, listed or shown)
    unknown = [entry for entry in entries if entry["state"] == DEPARTURE_UNKNOWN]
    fewest = _fewest_visits(entries)
    review = None
    if unknown and status in REVIEWED_STATUSES:
        latest = unknown[-1]
        review = {"question": DEPARTURE_QUESTION, "entries": len(unknown), "cause": latest["cause"],
                  "last_in_zone_utc": latest["last_in_zone_utc"],
                  **({"lapse": latest["lapse"]} if latest.get("lapse") else {})}

    def public(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{key: value for key, value in entry.items() if not key.startswith("_")} for entry in items]

    return {
        "rule": rule,
        "episodes": len(entries),
        "at_least": at_least,
        "departure_unknown": len(unknown),
        "shown": public(shown),
        "review": review,
        # beta.2 doorway batch: presences are not visits (see the module's notes): what was observed, the minimum
        # that can be defended, and how many presences it leaves undecided; never an exact count or a maximum
        "presences": len(entries),
        "visits": {"at_least": fewest, "undecided": None if at_least else len(entries) - fewest},
        "seen_entering": sum(1 for entry in entries if entry["_counted"] and entry["began"] in ENTRIES_SEEN),
        "seen_leaving": sum(1 for entry in entries if entry["_counted"] and entry["state"] == LEFT),
        "line_in": sum(1 for entry in entries if entry["_counted"] and entry["began"] == LINE_IN),
        "line_out": sum(1 for entry in entries if entry["_counted"] and entry["line_out"]),
        "earlier_rule": sum(1 for entry in entries if not entry["_margin"]),
        # beta.2 fix14: recorded under an edge margin without a rule this build counts (decided on one margin, or
        # under a rule this build does not know): shown as recorded, in neither count above, separating nothing
        "one_margin": sum(1 for entry in entries if entry["_margin"] and not entry["_counted"]),
        # the presences that began over another presence's box and were never measured apart from it
        "beside": sum(1 for entry in entries if entry.get("beside")),
        "began_unrecorded": sum(1 for entry in entries if entry["began"] is None),
        "coverage_interrupted": sum(1 for entry in entries
                                    if entry["coverage"] is not None or entry["cause"] in COVERAGE_CAUSES),
        **({"shown_all": public(listed)} if detail else {}),
    }


def _cut(name: str) -> str:
    """SQL for the digits that follow ``"name":`` in the payload column (NULL when the payload does not have it)."""
    key = f'"{name}":'
    return (f"CASE WHEN instr(payload, '{key}') > 0 THEN substr(payload, instr(payload, '{key}') + {len(key)}, 20) END")


def _whole(text: object) -> int | None:
    """The whole number a cut of a payload begins with; None when it begins with none."""
    if not isinstance(text, str):
        return None
    digits = text[: len(text) - len(text.lstrip("0123456789"))]
    return int(digits) if digits and len(digits) <= 19 else None


def _fewest_visits(entries: Sequence[Mapping[str, Any]]) -> int:
    """The fewest visits these presences can be (see the module's notes): the fewest chains in which each presence
    may continue the one before it. A presence may continue an earlier one whose last measured moment in the zone is
    before its own first, unless the earlier one was seen leaving or this one was seen entering, as a build whose
    rule this one counts measured it. Chains' open ends
    that lie before a presence's start are interchangeable for every later presence too, so taking any one of them
    is optimal. Presences without their monotonic times are left out: they prove nothing.

    Beta.2 fix14. A presence that began over another presence's box and was never measured apart from it
    (``_beside`` names it) is taken together with that presence, whatever their times: one stay from the first's
    start to the later of their ends, seen entering as the first was and seen leaving as the one measured in the
    zone last was; unless it was itself seen entering. And a presence first seen where a track measured leaving had
    stood may continue a presence that was seen leaving (one each; which one does not change the count)."""
    # seen, for the bound: only in a record whose ENTERED observation states a rule this build counts; an earlier
    # build's "left the zone" and "seen entering" were written for any distance outside the polygon, or on one margin
    timed = [entry for entry in entries if entry["_first_ns"] is not None and entry["_end_ns"] is not None]
    if not timed:
        return min(1, len(entries))
    named = {reference(entry["_episode"]): index for index, entry in enumerate(timed)}
    group = list(range(len(timed)))

    def root(index: int) -> int:
        while group[index] != index:
            group[index] = group[group[index]]
            index = group[index]
        return index

    for index, entry in enumerate(timed):
        other = named.get(entry["_beside"]) if entry["_beside"] else None
        if other is None or (entry["_counted"] and entry["began"] in ENTRIES_SEEN):
            continue  # it names no presence of this case, or it was seen entering: a visit of its own
        group[root(index)] = root(other)
    stays: dict[int, list[Mapping[str, Any]]] = {}
    for index, entry in enumerate(timed):
        stays.setdefault(root(index), []).append(entry)
    spans = []
    for members in stays.values():
        first = min(members, key=lambda entry: entry["_first_ns"])
        last = max(members, key=lambda entry: entry["_end_ns"])
        spans.append((first["_first_ns"], last["_end_ns"], first["_counted"] and first["began"] in ENTRIES_SEEN,
                      last["_counted"] and last["state"] == LEFT,
                      first["_counted"] and first["began"] == AT_LEFT_PLACE))
    waiting: list[float] = []  # the last moments of presences that a later one may continue, not yet before its start
    departed: list[float] = []  # likewise of presences that were seen leaving: only one first seen at such a place may
    free = gone = visits = 0
    for first, end, seen_entering, seen_leaving, at_left_place in sorted(spans):
        while waiting and waiting[0] < first:
            heapq.heappop(waiting)
            free += 1
        while departed and departed[0] < first:
            heapq.heappop(departed)
            gone += 1
        if seen_entering:
            visits += 1  # a visit of its own: it was seen entering
        elif at_left_place and gone:
            gone -= 1  # it may be the person of a presence that was measured leaving, under a new number
        elif free:
            free -= 1  # it may be the continuation of an earlier presence whose departure nobody saw
        else:
            visits += 1  # there is nothing it could continue
        heapq.heappush(departed if seen_leaving else waiting, end)
    return visits


def _open_state(presence: Mapping[str, Any] | None, finished: bool, boot_id: object,
                last_mono_ns: object) -> tuple[str, str | None]:
    """The state and cause of an entry that has no end recorded and that the running rule does not list."""
    if finished:
        return DEPARTURE_UNKNOWN, RECORD_ENDS
    if presence is None:
        return NO_END_YET, None
    if presence.get("boot_id") != boot_id:
        return DEPARTURE_UNKNOWN, RECORD_ENDS  # observed by another start of the runtime: its rule is gone
    evaluated = presence.get("evaluated_mono_ns")
    if (presence.get("omitted") or presence.get("unrecorded") or not isinstance(evaluated, int)
            or not isinstance(last_mono_ns, int) or evaluated < last_mono_ns):
        return NO_END_YET, None  # not decidable from this status: it may hold the presence, or its end may be waiting
    return DEPARTURE_UNKNOWN, END_NOT_RECORDED


def _entry(episode_id: str, episode: Mapping[str, Any], open_as: tuple[str, str | None],
           presence: Mapping[str, Any] | None) -> dict[str, Any]:
    entered, ended = episode.get("entered"), episode.get("ended")
    facts = None if entered is None else begin_facts(entered[2])
    known = ended or entered  # either observation states the presence's first detection in the zone
    entry: dict[str, Any] = {
        "entered_utc": None if entered is None else entered[1],  # when it qualified: its ENTERED observation
        "began_utc": None,  # its first in-zone detection (set from a payload, for the entries shown)
        "dwell_ms": None,
        "unseen_ms": None,  # for a presence the rule still holds: how long since its latest in-zone detection
        "last_in_zone_utc": None if ended is None else ended[1],  # an ENDED observation is stamped with that detection
        # how it began, as its ENTERED observation says (None: an earlier build's observation, or its entry is lost)
        "began": None if facts is None or facts.label not in BEGINS else facts.label,
        "began_ms": None if facts is None else facts.ms,
        "coverage": None if facts is None else facts.coverage,
        "line_out": False,  # with an end: its track crossed the zone's threshold line outward, confirmed
        # (only when there is one) "began_lapse": for a beginning that was not followed into the zone, which break
        # (rules.zones.LAPSES); "lapse": likewise for an end of cause LEFT_BROKEN
        **({} if facts is None or facts.lapse is None else {"began_lapse": facts.lapse}),
        # its ENTERED observation states the edge margin it was decided under ("margin": True), and, since beta.2
        # fix14, the rule: only a record that states a rule this build counts is seen entering or seen leaving for
        # the bound (see the module's notes); "policy" says which kind of record it is, "rule" the version it states
        "_margin": facts is not None and facts.margin is not None,
        "_counted": facts is not None and facts.margin is not None and facts.rule in RULES_COUNTED,
        **({"margin": True, "policy": (CURRENT_RULE if facts.rule in RULES_COUNTED else ONE_MARGIN
                                       if facts.rule is None else OTHER_RULE),
            **({} if facts.rule is None else {"rule": facts.rule})}
           if facts is not None and facts.margin is not None else {}),
        "_episode": episode_id,
        # the presence it began over and has not been measured apart from (a reference; None: none). From its ENTERED
        # observation here; its end, or the running rule, says below whether that still held
        "_beside": None if facts is None else facts.beside,
        "_entered_seq": None if entered is None else entered[0],
        "_ended_seq": None if ended is None else ended[0],
        "_first_ns": None if known is None else known[3],
        # the last moment it is known to have been measured in the zone: its end's, or, with no end recorded, the
        # moment it qualified (it was there at least until then)
        "_end_ns": None if known is None else known[4],
    }
    if ended is not None:
        how = end_cause(ended[2])
        # beta.2 doorway batch: its track crossed the zone's threshold line outward, confirmed (``line_out``). Beta.2
        # fix13: that is a crossing, and a departure only when the end states the polygon's own measured one ("left
        # the zone"): this build writes the crossing only with it, and a record of the build before, which wrote it
        # after one detection clear of the zone, is read so, without being rewritten
        entry["line_out"] = line_exit(ended[2])
        entry["_beside"] = never_apart(ended[2]) if entry["_counted"] else None  # to its end: what its end says
        if entry["_beside"]:
            entry["beside"] = True
        if how == OUTSIDE:
            entry.update(state=LEFT, cause=None)
        elif how == OUTSIDE_SCHEDULE:
            entry.update(state=SCHEDULE_ENDED, cause=None)
        else:
            entry.update(state=DEPARTURE_UNKNOWN, cause=_UNKNOWN_BY.get(how, END_UNREADABLE))
            if end_lapse(ended[2]) is not None:
                entry["lapse"] = end_lapse(ended[2])
        return entry
    held = (presence or {}).get("present") or {}
    if presence is not None and episode_id in held and open_as != (DEPARTURE_UNKNOWN, RECORD_ENDS):
        entry.update(state=PRESENT, cause=None, dwell_ms=held[episode_id][0], unseen_ms=held[episode_id][1])
        if isinstance(presence.get("beside"), Mapping):  # the running rule says whether they are still not apart
            other = presence["beside"].get(episode_id)
            entry["_beside"] = reference(other) if isinstance(other, str) and entry["_counted"] else None
        if entry["_end_ns"] is not None:
            # the rule holds it: it was last measured in the zone at its latest detection there (the rule keeps a
            # presence for the gap tolerance after that), and a presence that began later may be its continuation
            evaluated, unseen = presence.get("evaluated_mono_ns"), held[episode_id][1]
            if isinstance(evaluated, int) and isinstance(unseen, int) and unseen >= 0:
                entry["_end_ns"] = max(entry["_end_ns"], evaluated - unseen * 1_000_000)
            else:
                entry["_end_ns"] = float("inf")  # not stated: nothing later is taken for its continuation
    else:
        entry.update(state=open_as[0], cause=open_as[1])
    if not entry["_counted"]:
        entry["_beside"] = None
    if entry["_beside"]:
        entry["beside"] = True
    return entry


def _add_measured(c: sqlite3.Connection, entries: Iterable[dict[str, Any]]) -> None:
    """Each shown entry's measured span and its start, from its stored observations' payloads (validated)."""
    entries = list(entries)
    wanted = [seq for entry in entries for seq in (entry["_entered_seq"], entry["_ended_seq"]) if seq is not None]
    if not wanted:
        return
    payloads = dict(c.execute(
        f"SELECT evidence_seq, payload FROM incident_evidence WHERE evidence_seq IN ({','.join('?' * len(wanted))})",
        wanted))
    for entry in entries:
        entered = _observation(payloads.get(entry["_entered_seq"]))
        ended = _observation(payloads.get(entry["_ended_seq"]))
        latest = ended or entered
        if latest is not None and entry["dwell_ms"] is None:
            entry["dwell_ms"] = latest.duration_ms
        first = entered or ended  # either observation states the span back to the first in-zone detection
        if first is not None:
            began = first.observed_utc.astimezone(timezone.utc) - timedelta(milliseconds=first.duration_ms)
            entry["began_utc"] = began.strftime(UTC_TEXT)


def _observation(payload: object) -> ZoneObservation | None:
    if not isinstance(payload, str):
        return None
    try:
        return ZoneObservation.model_validate_json(payload)
    except ValidationError:
        return None


def zone_rollup(incidents: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Distinct entries per zone and rule over the given cases (those with ``entries``), in first-seen order: how
    many entries, in how many cases, and how many of those cases ask for review."""
    totals: dict[tuple[Any, str], dict[str, Any]] = {}
    for incident in incidents:
        entries = incident.get("entries")
        if not entries:
            continue
        total = totals.setdefault((incident.get("zone_id"), entries["rule"]), {
            "zone_id": incident.get("zone_id"), "rule": entries["rule"], "episodes": 0, "at_least": False, "cases": 0,
            "review": 0, "seen_entering": 0, "seen_leaving": 0, "line_in": 0, "line_out": 0})
        total["line_in"] += entries.get("line_in") or 0
        total["line_out"] += entries.get("line_out") or 0
        total["seen_entering"] += entries.get("seen_entering") or 0
        total["seen_leaving"] += entries.get("seen_leaving") or 0
        total["episodes"] += entries["episodes"]
        total["at_least"] = total["at_least"] or entries["at_least"]
        total["cases"] += 1
        total["review"] += 1 if entries.get("review") else 0
    return list(totals.values())


def began_or_entered(entry: Mapping[str, Any]) -> str | None:
    """The time an entry is listed under: its first in-zone detection, or, if no payload gave that, when it
    qualified; None when neither is recorded (an end without its entry)."""
    return entry.get("began_utc") or entry.get("entered_utc")
