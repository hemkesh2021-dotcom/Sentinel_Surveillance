"""Compare the dashboard's incident overview with and without the zone-entry summary, on labelled synthetic replays.

Beta.2 incident analytics, increment 1. Offline: no camera, no model, no network. Each replay runs the edge core's
zone rules on a fake clock and records their observations through the incident service into a temporary SQLite
database, as the runtime does. The page is "polled" every ``status_page.REFRESH_S`` of replay time, and both
overviews are rendered from the same database at the same moment:

- **proposed**: this build's overview (``incidents.entries`` on each zone rule's case);
- **current**: the same document without the entry fields, which this build renders exactly as the commit before it
  did. With ``--baseline-src DIR`` (the ``src`` folder of a checkout of that commit) the current overview and the
  case pages are rendered by that code instead, from copies of the database taken at each poll, and compared with
  the in-tree rendering; the result says whether they were identical.

**Labels.** Each fixture (``tests/replay/fixtures/overview/*.json``) holds a ``sentinel.replay`` timeline and labels
written by hand from the scene's script: every visit to a zone (when the person's feet entered and left it, whether
the departure was in view, and if not why) and every interval without frames. Nothing in the labels comes from
Sentinel. A visit *qualifies* when it lasted the zone's minimum time, whether or not Sentinel recorded it: expected
entries are counted from the labels, so a visit that produced no case is a miss, not an absence.

**The operator.** One fixed procedure, the same for both overviews, reading only the text a page shows:

1. Read the overview. A case states its entries when it gives their count and, for each, its start and either the
   measured time in the zone with "then left", or that the departure was not observed and why. (Since the beta.2
   doorway batch the page calls an entry a *presence*, says how each began, and states the separate visits a case's
   presences can be as a range; the reader takes the count of presences, and the range apart.)
2. Open the page of every listed case that does not, and read its rule observations (one page opening each).
3. Answer: how many qualifying entries there were, when each began, and for each how long the person was in the zone
   or why nobody knows when they left. The answers are compared with the labels (start within
   ``START_TOLERANCE_MS``, time in zone within ``DWELL_TOLERANCE_MS``).

**Measures**, per replay and overview: whether the operator can tell what happened from the overview alone, and the
case pages needed to answer correctly; qualifying entries shown as distinct entries on the overview, recorded only
inside a case, and missed; the time from the moment an entry qualifies (by the labels) to the first poll that shows
it; attention prompts (each distinct unresolved case listed on any poll of the run, once however many polls show it,
whether or not it is still listed at the end; the last poll's count is kept apart), false ones (no labelled
qualifying entry in them) and duplicates (a further case for an entry another case holds); calls for review against
the labels (a visit that Sentinel could see enter and nobody could see leave): missed for each such visit that no
request shown on any poll covers, with a case or without one (a request covers a visit when its case holds an entry
of it, each entry one visit), false for a request whose case holds no entry of any such visit; alerts queued by the
unchanged notification policy; and
coverage: the labelled gaps, the gaps Sentinel measured (video not fresh) and the covered time, with false prompts
per covered camera-hour when the covered time is known; and, for the proposed overview, the separate visits it states
(``visits_stated``: the fewest and the most, summed over the listed cases, less one for each further case, whose
first presence may continue the case before it) against the labelled visits a detector could have seen qualify:
whether the range holds the truth (``visit_range_holds``) and how wide it is (``visit_uncertainty``; 0: exact).

Usage (from the repository root):

    PYTHONPATH=src python benchmarks/runner/overview_compare.py --out DIR [--baseline-src DIR] [--require-success]

It prints the summary; with ``--out`` it also writes ``results.json``, ``summary.md`` and each replay's final overviews
as text (``samples/``). ``--require-success`` exits 1 unless, on the required replays, the proposed overview alone
answers correctly, needs fewer page openings than the current one, shows every labelled qualifying entry within one
poll of its being recorded, and raises no false or duplicate prompt.

**Scoring.** Each recorded or shown entry (and, on the current overview, each case's opening) is credited to at most
one labelled visit, and each visit with at most one of them (``assign``): two overlapping visits with one entry
between them are one visit shown and one missed, never two shown.
"""

from __future__ import annotations

import argparse
import html
import itertools
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from sentinel.config import NotificationsConfig, parse_config
from sentinel.incidents.entries import presence_view
from sentinel.incidents.service import IncidentService
from sentinel.incidents.signals import signal_from_zone
from sentinel.media.clock import FakeClock
from sentinel.media.health import VideoState
from sentinel.replay import FrameEvent, ReplayDriver, Timeline
from sentinel.rules.zones import ZonePhase
from sentinel.runtime import EdgeCore
from sentinel.status_page import REFRESH_S, build_status, incident_regions, read_incident, read_store, status_regions
from sentinel.storage.database import Database

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "replay" / "fixtures" / "overview"
TICK_MS = 250  # a step without a frame, as the runtime takes when none arrives
POLL_MS = REFRESH_S * 1000  # the page's own refresh
START_TOLERANCE_MS = 1000  # a stated start counts as a labelled visit's within this
DWELL_TOLERANCE_MS = 500  # and a stated time in the zone as its length within this
LEFT, NOT_STATED = "left", "not_stated"
OPEN_OUTCOMES = ("present", "no_end_yet")
UNRESOLVED = ("Open", "Candidate")
CURRENT, PROPOSED = "current", "proposed"


# ---------------------------------------------------------------- fixtures and labels


@dataclass(frozen=True)
class Visit:
    """A labelled visit: a person's feet inside ``zone`` from ``enters_ms`` to ``leaves_ms`` of the replay."""

    zone: str
    enters_ms: int
    leaves_ms: int
    departure_seen: bool
    unknown_because: str | None
    undetected_ms: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Fixture:
    name: str
    title: str
    order: int
    required: bool
    start_utc: datetime
    end_ms: int
    zones: tuple[dict[str, Any], ...]
    timeline: Timeline
    repeat_observations: bool
    visits: tuple[Visit, ...]
    gaps_ms: tuple[tuple[int, int], ...]

    def min_duration_ms(self, zone: str) -> int:
        [found] = [z for z in self.zones if z["zone_id"] == zone]
        return round(float(found.get("min_duration_s", 1.0)) * 1000)

    @property
    def qualifying(self) -> tuple[Visit, ...]:
        """The labelled visits that lasted their zone's minimum time: the entries an operator should learn of."""
        return tuple(v for v in self.visits if v.leaves_ms - v.enters_ms >= self.min_duration_ms(v.zone))

    def observable(self, visit: Visit) -> bool:
        """Could a detector have seen it qualify: a stretch of the visit, with frames delivered and the person
        detected, as long as the zone's minimum time?"""
        hidden = sorted([*self.gaps_ms, *visit.undetected_ms])
        longest, at = 0, visit.enters_ms
        for start, end in hidden:
            longest = max(longest, min(start, visit.leaves_ms) - at)
            at = max(at, end)
        longest = max(longest, visit.leaves_ms - at)
        return longest >= self.min_duration_ms(visit.zone)

    def asks(self, visit: Visit) -> bool:
        """Does this visit leave a question for the operator: it could be seen entering, and nobody could see it
        leave."""
        return visit in self.qualifying and self.observable(visit) and not visit.departure_seen

    def in_view(self, visit: Visit, at_ms: int) -> bool:
        """Was this visit's person in view at ``at_ms``: frames delivered, and the detector finding them?"""
        return not any(start <= at_ms < end for start, end in (*self.gaps_ms, *visit.undetected_ms))


def load_fixture(path: Path) -> Fixture:
    data = json.loads(path.read_text())
    labels = data["labels"]
    visits = tuple(
        Visit(v["zone"], v["enters_ms"], v["leaves_ms"], v["departure_seen"], v.get("departure_unknown_because"),
              tuple((a, b) for a, b in v.get("undetected_ms", ())))
        for v in labels["visits"])
    return Fixture(
        name=data["name"], title=data["title"], order=int(data["order"]), required=bool(data["required"]),
        start_utc=datetime.fromisoformat(data["start_utc"].replace("Z", "+00:00")), end_ms=data["end_ms"],
        zones=tuple(data["zones"]), timeline=Timeline.parse("\n".join(json.dumps(e) for e in data["timeline"]),
                                                            source=path.name),
        repeat_observations=bool(data.get("repeat_observations", False)), visits=visits,
        gaps_ms=tuple((a, b) for a, b in labels["coverage_gaps_ms"]))


def load_fixtures(directory: Path) -> list[Fixture]:
    return sorted((load_fixture(path) for path in directory.glob("*.json")), key=lambda f: (f.order, f.name))


# ---------------------------------------------------------------- the replay


@dataclass
class Poll:
    at_ms: int
    proposed: str  # the overview's incident region, as HTML
    current: str
    snapshot: dict[str, Any]
    now: datetime
    db_copy: Path | None = None


@dataclass
class Run:
    fixture: Fixture
    polls: list[Poll] = field(default_factory=list)
    recorded: list[tuple[int, str, str, str]] = field(default_factory=list)  # (ms, phase, episode, outcome)
    covered_ms: int = 0
    measured_gaps_ms: list[tuple[int, int]] = field(default_factory=list)
    alerts_queued: int = 0
    case_pages: dict[str, dict[str, str]] = field(default_factory=dict)  # incident -> overview kind -> page HTML
    baseline: str = "rendered by this build from the document without the entry fields"


def without_entries(store: dict[str, Any]) -> dict[str, Any]:
    """The store's document as the commit before the entry summary read it: no entries, roll-up or review count."""
    incidents = store.get("incidents")
    if not incidents:
        return store
    recent = [{key: value for key, value in incident.items() if key != "entries"} for incident in incidents["recent"]]
    return {**store, "incidents": {"unresolved": incidents["unresolved"], "recent": recent}}


def overview_html(snapshot: dict[str, Any], store: dict[str, Any], now: datetime) -> str:
    regions = status_regions(build_status(snapshot, store, now))
    return regions["incidents-meta"] + regions["incidents"]


def replay(fixture: Fixture, work: Path, *, copies: bool = False) -> Run:
    """Run the fixture's timeline through the zone rules and the incident service, polling both overviews."""
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": list(fixture.zones)})
    clock = FakeClock(utc=fixture.start_utc)
    driver = ReplayDriver(fixture.timeline, clock=clock)
    origin = clock.monotonic_ns()
    core = EdgeCore(config, clock, None)
    db_path = work / "sentinel.db"
    db = Database.open(db_path)
    # The notification policy is the incident service's own, with a channel listed so that what it queues is
    # counted; no worker runs, so nothing is sent.
    numbers = itertools.count(1)  # case IDs in the runtime's form, numbered: a rerun gives the same report
    service = IncidentService(db, clock, incidents=config.incidents,
                              notifications=NotificationsConfig(channels=["telegram"]),
                              new_id=lambda now: f"inc-{now:%Y%m%dT%H%M%SZ}-{next(numbers):012x}")
    run = Run(fixture)
    observed: list[Any] = []
    state = {"fresh": False, "since": 0, "gap_from": None, "seen_fresh": False, "next_poll": 0}

    def now_ms() -> int:
        return (clock.monotonic_ns() - origin) // 1_000_000

    def handle(output: Any) -> None:
        at = now_ms()
        fresh = output.state.video is VideoState.FRESH
        if state["fresh"]:
            run.covered_ms += at - state["since"]
        if fresh and not state["fresh"] and state["gap_from"] is not None:
            run.measured_gaps_ms.append((state["gap_from"], at))
            state["gap_from"] = None
        if not fresh and state["fresh"]:
            state["gap_from"] = at
        state["fresh"], state["since"] = fresh, at
        for observation in output.zones:
            observed.append(observation)
            for _ in range(2 if fixture.repeat_observations else 1):  # a retry hands the same observation over again
                result = service.record(signal_from_zone(observation))
                run.recorded.append((at, observation.phase.value, observation.episode_id, result.outcome.value))
        if at >= state["next_poll"]:
            poll(at)
            state["next_poll"] = (at // POLL_MS + 1) * POLL_MS

    def poll(at: int) -> None:
        now = clock.utc_now()
        snapshot = {"runtime": {"state": "running", "camera_id": "cam-1", "updated_utc": now.isoformat()},
                    "zone_presence": presence_view(*core.zone_presences())}  # the status first, then the database
        store = read_store(db_path, presence=snapshot["zone_presence"])
        made = Poll(at, overview_html(snapshot, store, now), overview_html(snapshot, without_entries(store), now),
                    snapshot, now)
        if run.polls and run.polls[-1].at_ms == at:  # the replay's last moment: the poll after everything in it
            run.polls.pop()
        if copies:
            made.db_copy = work / f"poll-{len(run.polls):03d}.db"
            source, target = sqlite3.connect(db_path), sqlite3.connect(made.db_copy)
            try:
                source.backup(target)
            finally:
                source.close()
                target.close()
        run.polls.append(made)

    def tick_until(target_ms: int) -> None:
        while target_ms - now_ms() > TICK_MS:
            clock.advance(ns=TICK_MS * 1_000_000)
            handle(core.tick(driver.stamper.current_stream))

    try:
        times = [event.at_ms + index * (event.every_ms or 0) if isinstance(event, FrameEvent) else event.at_ms
                 for event in fixture.timeline.events
                 for index in range(event.repeat if isinstance(event, FrameEvent) else 1)]
        for step in _steps(driver, times, tick_until):
            handle(core.tick(step.stream) if step.frame is None else core.on_frame(step.frame, step.persons, step.stream))
        tick_until(fixture.end_ms)
        clock.advance(ns=(fixture.end_ms - now_ms()) * 1_000_000)
        handle(core.tick(driver.stamper.current_stream))
        if fixture.repeat_observations:  # a restart that replays every observation it never saw acknowledged
            for observation in observed:
                result = service.record(signal_from_zone(observation))
                run.recorded.append((now_ms(), observation.phase.value, observation.episode_id, result.outcome.value))
        if state["gap_from"] is not None:
            run.measured_gaps_ms.append((state["gap_from"], now_ms()))
        poll(now_ms())  # the overview at the end of the replay
        final = run.polls[-1]
        store = read_store(db_path, presence=final.snapshot["zone_presence"])
        for incident in store["incidents"]["recent"]:
            detail = {"generated_utc": final.now.isoformat(),
                      **read_incident(db_path, incident["incident_id"], presence=final.snapshot["zone_presence"])}
            plain = {key: value for key, value in detail.items() if key != "entries"}
            run.case_pages[incident["incident_id"]] = {
                PROPOSED: "".join(incident_regions(detail).values()),
                CURRENT: "".join(incident_regions(plain).values())}
        run.alerts_queued = db.connection.execute("SELECT count(*) FROM outbox").fetchone()[0]
    finally:
        db.close()
    return run


def _steps(driver: ReplayDriver, times: list[int], tick_until: Any) -> Any:
    """The driver's steps, with the runtime's frameless steps taken in every gap before the next event."""
    steps = driver.steps()
    for at_ms in times:
        tick_until(at_ms)
        yield next(steps)


BASELINE_SCRIPT = r"""
import json, sys
from datetime import datetime
from pathlib import Path
import sentinel
from sentinel.status_page import build_status, incident_regions, read_incident, read_store, status_regions
job = json.load(open(sys.argv[1]))
out = {"source": sentinel.__file__, "polls": [], "cases": {}}
for poll in job["polls"]:
    regions = status_regions(build_status(poll["snapshot"], read_store(Path(poll["db"])), datetime.fromisoformat(poll["now"])))
    out["polls"].append(regions["incidents-meta"] + regions["incidents"])
for case in job["cases"]:
    detail = read_incident(Path(job["final_db"]), case)
    out["cases"][case] = "".join(incident_regions({"generated_utc": job["final_now"], **detail}).values())
json.dump(out, sys.stdout)
"""


def render_baseline(run: Run, baseline_src: Path, work: Path) -> None:
    """Render the current overview and case pages with the code under ``baseline_src`` (a checkout of the commit
    before the entry summary), from the database copies taken at each poll; note whether the in-tree rendering of
    the current overview was identical, and use the baseline's."""
    job = {"polls": [{"db": str(p.db_copy), "snapshot": p.snapshot, "now": p.now.isoformat()} for p in run.polls],
           "cases": sorted(run.case_pages), "final_db": str(run.polls[-1].db_copy),
           "final_now": run.polls[-1].now.isoformat()}
    job_path = work / "baseline-job.json"
    job_path.write_text(json.dumps(job))
    done = subprocess.run([sys.executable, "-c", BASELINE_SCRIPT, str(job_path)], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(baseline_src)}, check=True, timeout=300)
    out = json.loads(done.stdout)
    if not Path(out["source"]).resolve().is_relative_to(baseline_src.resolve()):
        raise SystemExit(f"the baseline was not rendered by {baseline_src} (it imported {out['source']})")
    same = (all(poll.current == rendered for poll, rendered in zip(run.polls, out["polls"]))
            and all(run.case_pages[case][CURRENT] == page for case, page in out["cases"].items()))
    for poll, rendered in zip(run.polls, out["polls"]):
        poll.current = rendered
    for case, page in out["cases"].items():
        run.case_pages[case][CURRENT] = page
    run.baseline = f"rendered by {baseline_src}: {'identical to' if same else 'DIFFERENT from'} the in-tree rendering"


# ---------------------------------------------------------------- reading the pages as an operator does


def text_of(markup: str) -> str:
    return re.sub(r" ([.,;:])", r"\1", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split()))


class _ListRows(HTMLParser):
    """The overview's incident list as text rows: for each case, the text of each line of its entry."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cases: list[dict[str, Any]] = []
        self._depth = 0
        self._case: dict[str, Any] | None = None
        self._case_depth = self._box_depth = self._row_depth = -1
        self._row: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._depth += 1
        attributes = dict(attrs)
        key = attributes.get("data-key") or ""
        if tag == "li" and key.startswith("i-") and self._case is None:
            self._case = {"incident_id": key[2:], "rows": [], "href": None}
            self._case_depth = self._depth
        elif self._case is not None and self._box_depth < 0 and "inc" in (attributes.get("class") or "").split():
            self._box_depth = self._depth
            self._case["href"] = attributes.get("href")
        elif self._case is not None and self._box_depth >= 0 and self._depth == self._box_depth + 1:
            self._row, self._row_depth = [], self._depth

    def handle_endtag(self, tag: str) -> None:
        if self._row is not None and self._depth == self._row_depth:
            assert self._case is not None
            self._case["rows"].append(re.sub(r" ([.,;:])", r"\1", " ".join(" ".join(self._row).split())))
            self._row = None
        if self._case is not None and self._depth == self._box_depth:
            self._box_depth = -1
        if self._case is not None and self._depth == self._case_depth:
            self.cases.append(self._case)
            self._case = None
        self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._row is not None:
            self._row.append(data)


class _Tables(HTMLParser):
    """Every table of a page as its header cells and rows of cell text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[tuple[list[str], list[list[str]]]] = []
        self._cell: list[str] | None = None
        self._row: list[str] | None = None
        self._header = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.tables.append(([], []))
        elif tag == "tr":
            self._row, self._header = [], False
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._header = [], self._header or tag == "th"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join(" ".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self.tables:
            if self._header and not self.tables[-1][0] and not self.tables[-1][1]:
                self.tables[-1] = (self._row, self.tables[-1][1])
            else:
                self.tables[-1][1].append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


@dataclass(frozen=True)
class Stated:
    """One entry as a page states it."""

    zone: str | None
    began_ms: int | None
    dwell_ms: int | None
    outcome: str  # LEFT, "present", "no_end_yet", "schedule_ended", a cause of an unknown departure, or NOT_STATED
    began: str | None = None  # how the page says it began: "seen_entering", "not_confirmed", "not_observed", "not_recorded"

    @property
    def complete(self) -> bool:
        """Does it answer when the entry began and how it ended (with the time in the zone if the person left)?"""
        return (self.began_ms is not None and self.outcome not in (NOT_STATED, *OPEN_OUTCOMES)
                and (self.outcome != LEFT or self.dwell_ms is not None))


@dataclass
class CaseShown:
    """One case as the overview's list shows it."""

    incident_id: str
    href: str | None
    zone: str | None
    status: str | None
    first_ms: int | None
    count: int | None  # the stated number of qualifying entries; None if the overview does not say
    entries: list[Stated]
    review: str | None  # the call for review's text, if any
    rows: list[str]
    visits: tuple[int, int | None] | None = None  # the separate visits it states: (at least, at most or None)

    @property
    def states_its_entries(self) -> bool:
        return self.count is not None and self.count == len(self.entries) and all(e.complete for e in self.entries)


_CLOCK = re.compile(r"(\d\d):(\d\d):(\d\d)\.(\d{3}) UTC")
_BEGAN_WORDS = (  # how a presence began, as the overview words it -> a label; the clause ends an entry's line
    ("seen entering", "seen_entering"), ("entry not confirmed:", "not_confirmed"),
    ("entry not observed:", "not_observed"), ("entry not recorded", "not_recorded"))
_UNKNOWN_WORDS = (  # the wording of an unknown departure, on either page -> its cause
    ("last measured outside the zone", "left_unconfirmed"), ("measured outside the zone, then not", "left_unconfirmed"),
    ("edge margin only briefly", "left_briefly"), ("only within its edge margin", "edge_only"),
    ("never beyond twice that margin", "no_step"),
    ("only while its box was shorter", "short_box"),  # beta.2 fix14
    ("only while its box showed less", "short_box"),  # beta.2 fix15: rule 5's words for the same cause
    ("not followed without a break", "left_broken"),
    ("video was lost", "video_lost"), ("no fresh video", "video_lost"), ("video stalled", "video_lost"),
    ("stream reconnected", "reconnected"), ("track was lost", "track_lost"), ("track expired", "track_lost"),
    ("no longer detected", "not_detected"), ("not detected for longer", "not_detected"),
    ("no longer confirmed", "track_unconfirmed"), ("track not confirmed", "track_unconfirmed"),
    ("record ends", "record_ends"), ("no end was recorded", "end_not_recorded"))


def _offset_ms(match: re.Match[str], start: datetime) -> int:
    hours, minutes, seconds, millis = (int(part) for part in match.groups()[:4])
    at = start.replace(hour=hours, minute=minutes, second=seconds, microsecond=millis * 1000)
    return round((at - start).total_seconds() * 1000)


def _dwell_ms(text: str) -> int | None:
    minutes = re.search(r"(\d+) min (\d\d) s", text)
    if minutes:
        return (int(minutes[1]) * 60 + int(minutes[2])) * 1000
    seconds = re.search(r"(\d+(?:\.\d+)?) s\b", text)
    return round(float(seconds[1]) * 1000) if seconds else None


def _unknown_cause(text: str) -> str | None:
    return next((cause for words, cause in _UNKNOWN_WORDS if words in text), None)


def read_overview(markup: str, start: datetime) -> list[CaseShown]:
    """The cases of an overview's incident list, from the text it shows."""
    parser = _ListRows()
    parser.feed(markup)
    cases = []
    for found in parser.cases:
        case = CaseShown(found["incident_id"], found["href"], None, None, None, None, [], None, found["rows"])
        for row in found["rows"]:
            zone = re.search(r"zone '([^']*)'", row)
            count = re.search(r"(\d+) presences? recorded", row) or re.search(r"(\d+) qualifying entr", row)
            ranged = re.search(r"at least (\d+) and at most (\d+) separate visits", row)
            least = re.search(r"at least (\d+) separate visits?", row)
            exact = re.search(r"(?<!most )(\d+) separate visits?", row)
            if ranged:
                case.visits = (int(ranged[1]), int(ranged[2]))
            elif least:
                case.visits = (int(least[1]), None)
            elif exact:
                case.visits = (int(exact[1]), int(exact[1]))
            first = re.match(r"first " + _CLOCK.pattern, row)
            entry = re.match(r"from " + _CLOCK.pattern + r" (.*)$", row)
            if row.startswith("Needs review"):
                case.review = row
            elif entry:
                case.entries.append(_stated(case.zone, _offset_ms(entry, start), entry[5]))
            elif count:
                case.count = int(count[1])
            elif first:
                case.first_ms = _offset_ms(first, start)
            elif zone:
                case.zone = zone[1]
            elif row.split()[-1:] and row.split()[-1] in ("Open", "Candidate", "Acknowledged", "Resolved", "Dismissed"):
                case.status = row.split()[-1]
        case.entries = [Stated(case.zone, e.began_ms, e.dwell_ms, e.outcome, e.began) for e in case.entries]
        cases.append(case)
    return cases


def _stated(zone: str | None, began_ms: int | None, text: str) -> Stated:
    began = None
    for words, label in _BEGAN_WORDS:  # how it began ends the line: read, and cut off before the times are read
        at = text.find(words)
        if at >= 0:
            text, began = text[:at], label
            break
    dwell = _dwell_ms(text)
    if "then left" in text:  # (also "then left across the line")
        return Stated(zone, began_ms, dwell, LEFT, began)
    if "at the last report" in text:  # a presence the rule still holds: in the zone, or just measured outside it
        return Stated(zone, began_ms, dwell, "present", began)
    if "no departure recorded yet" in text:
        return Stated(zone, began_ms, dwell, "no_end_yet", began)
    if "schedule ended" in text:
        return Stated(zone, began_ms, dwell, "schedule_ended", began)
    return Stated(zone, began_ms, dwell, _unknown_cause(text) or NOT_STATED, began)


def read_case_page(markup: str, start: datetime, zone: str | None) -> list[Stated]:
    """A case's entries as an operator reads them from its page's rule observations (every stored row: its source
    time, phase, episode, time in the zone and reason)."""
    parser = _Tables()
    parser.feed(markup)
    [rows] = [rows for headers, rows in parser.tables if headers[:2] == ["source time (UTC)", "phase"]]
    episodes: dict[str, dict[str, tuple[int, int | None, str]]] = {}
    for when, phase, _severity, episode, _track, _epoch, _frames, in_zone, reason in rows:
        at = round((datetime.fromisoformat(when.replace("Z", "+00:00")) - start).total_seconds() * 1000)
        seconds = None if in_zone in ("", "–") else round(float(in_zone) * 1000)
        episodes.setdefault(episode, {})[phase] = (at, seconds, reason)
    entries = []
    for parts in episodes.values():
        entered, ended = parts.get("entered"), parts.get("ended")
        first = entered or ended
        began = None if first is None or first[1] is None else first[0] - first[1]
        if ended is None:
            entries.append(Stated(zone, began, None if entered is None else entered[1], "no_end_yet"))
        elif ended[2].endswith("ended: left the zone"):
            entries.append(Stated(zone, began, ended[1], LEFT))
        elif "schedule" in ended[2]:
            entries.append(Stated(zone, began, ended[1], "schedule_ended"))
        else:
            entries.append(Stated(zone, began, ended[1], _unknown_cause(ended[2]) or NOT_STATED))
    return entries


# ---------------------------------------------------------------- scoring against the labels


def _belongs(entry: Stated, visit: Visit) -> bool:
    """Could a recorded or stated entry be part of this labelled visit: in its zone, begun during it? Overlapping
    visits can each pass this for one entry; ``assign`` credits it to one of them."""
    return (entry.zone == visit.zone and entry.began_ms is not None
            and visit.enters_ms - START_TOLERANCE_MS <= entry.began_ms < visit.leaves_ms)


def _qualifies_ms(visit: Visit, fixture: Fixture) -> int:
    return visit.enters_ms + fixture.min_duration_ms(visit.zone)


def assign(fixture: Fixture, visits: tuple[Visit, ...], items: list[Any], fits: Any, at: Any, error: Any,
           first: frozenset[int] = frozenset()) -> dict[int, int]:
    """Credit each item (a stated or recorded entry, a case's opening, a recorded observation) to at most one of the
    labelled ``visits``, and each visit with at most one item: one person's visit is one entry, however many
    overlapping visits an entry could belong to. Of the pairs ``fits(item, visit)`` allows, the assignment taken has
    the most visits in ``first`` credited, then the most visits credited, then the most pairs whose person was in view
    at the item's time (``at(item)``: someone the detector could not see made no entry), then the smallest total
    ``error(item, visit)``; a remaining tie goes to the earlier item. Exact: it compares every assignment, remembering
    the ones it has scored (a replay holds a handful of entries). Returns {visit index: item index}."""
    candidates = [[j for j, item in enumerate(items) if fits(item, visit)] for visit in visits]

    @lru_cache(maxsize=None)
    def best(i: int, used: int) -> tuple[tuple[int, int, int, int], tuple[tuple[int, int], ...]]:
        if i == len(visits):
            return (0, 0, 0, 0), ()
        options = [best(i + 1, used)]  # visit i credited with nothing
        for j in candidates[i]:
            if not used >> j & 1:
                score, pairs = best(i + 1, used | 1 << j)
                gain = (int(i in first), 1, int(fixture.in_view(visits[i], at(items[j]))), -error(items[j], visits[i]))
                options.append((tuple(a + b for a, b in zip(score, gain)), ((i, j), *pairs)))
        return max(options, key=lambda option: option[0])

    return dict(best(0, 0)[1])


def _stated_near(entry: Stated, visit: Visit) -> bool:
    return (entry.zone == visit.zone and entry.began_ms is not None
            and abs(entry.began_ms - visit.enters_ms) <= START_TOLERANCE_MS)


def _start_error(entry: Stated, visit: Visit) -> int:
    return abs(entry.began_ms - visit.enters_ms)  # type: ignore[operator]  # only for entries that fit, which begin


def mistakes(stated: list[Stated], fixture: Fixture) -> list[str]:
    """What an operator who reads ``stated`` gets wrong about the labelled qualifying entries; empty if nothing."""
    key = fixture.qualifying
    wrong = []
    if len(stated) != len(key):
        wrong.append(f"reads {len(stated)} qualifying entr{'y' if len(stated) == 1 else 'ies'}; {len(key)} happened")
    credited = assign(fixture, key, stated, _stated_near, lambda e: e.began_ms, _start_error)
    for index, visit in enumerate(key):
        if index not in credited:
            wrong.append(f"no entry stated near {visit.enters_ms / 1000:.1f} s")
            continue
        match = stated[credited[index]]
        if visit.departure_seen:
            length = visit.leaves_ms - visit.enters_ms
            if match.outcome != LEFT:
                wrong.append(f"the entry at {visit.enters_ms / 1000:.1f} s is read as {match.outcome}; the person left "
                             f"in view after {length / 1000:.1f} s")
            elif match.dwell_ms is None or abs(match.dwell_ms - length) > DWELL_TOLERANCE_MS:
                wrong.append(f"the entry at {visit.enters_ms / 1000:.1f} s is read as "
                             f"{'?' if match.dwell_ms is None else match.dwell_ms / 1000} s in the zone; it was "
                             f"{length / 1000:.1f} s")
        elif match.outcome != visit.unknown_because:
            wrong.append(f"the entry at {visit.enters_ms / 1000:.1f} s is read as {match.outcome}; its departure was "
                         f"not in view ({visit.unknown_because})")
    return wrong


def read_as_operator(cases: list[CaseShown], pages: dict[str, list[Stated]], fixture: Fixture) -> dict[str, Any]:
    """The fixed procedure: answer from the overview where a case states its entries, open the others' pages."""
    from_overview = [entry for case in cases if case.states_its_entries for entry in case.entries]
    opened = [case.incident_id for case in cases if not case.states_its_entries]
    after = from_overview + [entry for case in opened for entry in pages[case]]
    overview_wrong = mistakes(from_overview, fixture) if not opened else ["the overview does not state every case's entries"]
    after_wrong = mistakes(after, fixture)
    tells = not opened and not overview_wrong
    return {
        "tells_from_overview": tells,
        "case_pages_opened": len(opened),
        "correct_after_opening": not after_wrong,
        # the page openings needed to answer correctly; None when no number of openings gives the right answer
        "pages_needed": 0 if tells else (len(opened) if not after_wrong else None),
        "problems": after_wrong if after_wrong else ([] if tells else overview_wrong),
    }


def shown_visits(cases: list[CaseShown], kind: str, fixture: Fixture) -> frozenset[int]:
    """The labelled qualifying visits (indices into ``fixture.qualifying``) that an overview shows as entries of their
    own, each credited with one thing it shows and nothing shown credited twice: a listed entry that began during the
    visit (proposed), or a case's own opening at the moment the visit qualified (current: the case is all the list
    shows)."""
    key = fixture.qualifying
    if kind == PROPOSED:
        listed = [entry for case in cases for entry in case.entries]
        return frozenset(assign(fixture, key, listed, _belongs, lambda e: e.began_ms, _start_error))
    opened = [case for case in cases if case.first_ms is not None]

    def opens_it(case: CaseShown, visit: Visit) -> bool:
        return (case.zone == visit.zone
                and abs(case.first_ms - _qualifies_ms(visit, fixture)) <= START_TOLERANCE_MS)  # type: ignore[operator]

    return frozenset(assign(fixture, key, opened, opens_it, lambda c: c.first_ms,
                            lambda c, v: abs(c.first_ms - _qualifies_ms(v, fixture))))


def measure(run: Run, kind: str) -> dict[str, Any]:
    fixture = run.fixture
    final = read_overview(getattr(run.polls[-1], kind), fixture.start_utc)
    pages = {case.incident_id: read_case_page(run.case_pages[case.incident_id][kind], fixture.start_utc, case.zone)
             for case in final}
    result = read_as_operator(final, pages, fixture)
    key = fixture.qualifying
    recorded = [(case, entry) for case in final for entry in pages[case.incident_id]]
    shown = shown_visits(final, kind, fixture)
    # every stored entry credited to at most one visit, the shown visits first: a visit the overview shows holds the
    # stored entry behind it, and only an entry left over can make another visit "recorded in a case only"
    held = assign(fixture, key, [entry for _, entry in recorded], _belongs, lambda e: e.began_ms, _start_error,
                  first=shown)
    inside = [i for i in range(len(key)) if i not in shown and i in held]
    missed = [key[i] for i in range(len(key)) if i not in shown and i not in held]
    polls_shown = [(poll.at_ms, shown_visits(read_overview(getattr(poll, kind), fixture.start_utc), kind, fixture))
                   for poll in run.polls]
    delays = [next(at for at, visible in polls_shown if i in visible) - _qualifies_ms(key[i], fixture)
              for i in sorted(shown)]
    extra_entries = [entry for j, (_, entry) in enumerate(recorded)
                     if j not in held.values() and any(_belongs(entry, v) for v in key)]
    # What the operator was shown over the whole run, not only at its end: every case listed on any poll (a case can
    # be listed, then acknowledged or gone before the last poll), each read from its own page where the run kept one.
    listed: dict[str, CaseShown] = {}
    prompted: list[str] = []  # the distinct unresolved cases, in the order they were first shown unresolved
    asked: list[str] = []  # the distinct cases shown asking for review, likewise
    for poll in run.polls:
        for case in read_overview(getattr(poll, kind), fixture.start_utc):
            listed[case.incident_id] = case
            if case.status in UNRESOLVED and case.incident_id not in prompted:
                prompted.append(case.incident_id)
            if case.review and case.incident_id not in asked:
                asked.append(case.incident_id)
    seen = {incident: pages[incident] if incident in pages
            else (read_case_page(run.case_pages[incident][kind], fixture.start_utc, case.zone)
                  if incident in run.case_pages else list(case.entries))
            for incident, case in listed.items()}

    def visits_of(incident: str, among: list[Visit]) -> set[Visit]:
        return {v for v in among if any(_belongs(entry, v) for entry in seen[incident])}

    # attention prompts: each distinct unresolved case shown on any poll, once however many polls showed it; false when
    # it holds no labelled qualifying entry, a duplicate when every visit it holds an older one held already
    false_prompts = [incident for incident in prompted if not visits_of(incident, list(key))]
    held_visits: set[Visit] = set()
    duplicate_prompts = 0
    for incident in prompted:  # in the order first shown: the older case holds a visit first
        visits = visits_of(incident, list(key))
        duplicate_prompts += 1 if visits and visits <= held_visits else 0
        held_visits |= visits
    final_prompts = [case for case in final if case.status in UNRESOLVED]
    # calls for review: every labelled visit that asks for one (seen to enter, nobody saw it leave) is answered only
    # by a request shown on some poll whose case holds an entry of that visit; each entry answers one visit, so a
    # request covers two visits only when its case holds an entry for each. A visit no request covers, with a case or
    # without one, is a missed call; a request whose case holds no entry of any such visit is a false one.
    expected = [v for v in key if fixture.asks(v)]
    answered = assign(fixture, tuple(expected), [entry for incident in asked for entry in seen[incident]], _belongs,
                      lambda e: e.began_ms, _start_error)
    covered_h = run.covered_ms / 3_600_000
    false_calls = sum(1 for incident in asked if not visits_of(incident, expected))
    # The separate visits the overview states, over its listed cases: each case's own range; a further case's first
    # presence may continue the case before it, so the fewest is one less for each further case. Against the labelled
    # qualifying visits a detector could have seen: a visit nobody could detect is in no presence.
    stated = [case.visits for case in final if case.visits is not None]
    visits_stated = None
    if kind == PROPOSED and len(stated) == len([case for case in final if case.count is not None]):
        low = max(0, sum(v[0] for v in stated) - max(0, len(stated) - 1)) if stated else 0
        high = None if any(v[1] is None for v in stated) else sum(v[1] for v in stated)  # type: ignore[misc]
        visits_stated = [low, high]
    seen_truth = sum(1 for v in key if fixture.observable(v))
    return {
        "visits_stated": visits_stated,
        "visits_observable": seen_truth,
        "visit_range_holds": (None if visits_stated is None else
                              visits_stated[0] <= seen_truth and (visits_stated[1] is None
                                                                  or seen_truth <= visits_stated[1])),
        # how many presences the statement leaves undecided: the most less the fewest while a build stated a most;
        # since the review of 17 December 2026 no most is stated, and it is the presences less the fewest
        "visit_uncertainty": (None if visits_stated is None
                              else visits_stated[1] - visits_stated[0] if visits_stated[1] is not None
                              else max(0, sum(case.count or 0 for case in final) - visits_stated[0])),
        "seen_entering_stated": sum(1 for case in final for e in case.entries if e.began == "seen_entering"),
        **result,
        "qualifying_expected": len(key),
        "shown_as_entries": len(shown),
        "recorded_in_a_case_only": len(inside),
        "missed": len(missed),
        "missed_not_observable": sum(1 for v in missed if not fixture.observable(v)),
        "first_display_after_ms": delays,
        "attention_prompts": len(prompted),  # distinct unresolved cases shown on any poll
        "attention_prompts_final": len(final_prompts),  # those still listed unresolved on the last poll
        "false_prompts": len(false_prompts),
        "duplicate_prompts": duplicate_prompts,
        "entries_recorded": len(recorded),
        # stored entries left over once each visit holds one, that still began during a labelled visit
        "duplicate_entries_recorded": len(extra_entries),
        "review_calls": len(asked) if kind == PROPOSED else None,  # the current overview has no such signal
        "review_calls_expected": len(expected),
        "false_review_calls": false_calls if kind == PROPOSED else None,
        "missed_review_calls": len(expected) - len(answered) if kind == PROPOSED else None,
        "false_prompts_per_covered_hour": (None if covered_h <= 0
                                           else round((len(false_prompts) + (false_calls if kind == PROPOSED else 0))
                                                      / covered_h, 1)),
        "overview_rows": [row for case in final for row in case.rows] or [text_of(getattr(run.polls[-1], kind))],
    }


def recorded_delays(run: Run) -> list[int]:
    """For each labelled qualifying visit that was recorded: ms from the moment it qualified to its stored entry."""
    fixture = run.fixture
    key = fixture.qualifying
    entered = sorted(at for at, phase, _, outcome in run.recorded if phase == ZonePhase.ENTERED.value
                     and outcome in ("created", "joined"))

    def during(at: int, visit: Visit) -> bool:
        return _qualifies_ms(visit, fixture) - START_TOLERANCE_MS <= at < visit.leaves_ms + START_TOLERANCE_MS

    credited = assign(fixture, key, entered, during, lambda at: at, lambda at, v: abs(at - _qualifies_ms(v, fixture)))
    return [entered[credited[i]] - _qualifies_ms(key[i], fixture) for i in range(len(key)) if i in credited]


def compare(fixture: Fixture, *, baseline_src: Path | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="sentinel-overview-") as work:
        run = replay(fixture, Path(work), copies=baseline_src is not None)
        if baseline_src is not None:
            render_baseline(run, baseline_src, Path(work))
        episodes: dict[str, int] = {}
        return {
            "name": fixture.name, "title": fixture.title, "required": fixture.required,
            "labels": {
                "visits": [{"zone": v.zone, "enters_ms": v.enters_ms, "leaves_ms": v.leaves_ms,
                            "departure_seen": v.departure_seen, "qualifies": v in fixture.qualifying,
                            "observable": fixture.observable(v), "asks": fixture.asks(v)} for v in fixture.visits],
                "coverage_gaps_ms": [list(gap) for gap in fixture.gaps_ms]},
            "replay": {
                "length_ms": fixture.end_ms, "polls": len(run.polls), "poll_every_ms": POLL_MS,
                "covered_ms": run.covered_ms, "gaps_measured_ms": [list(gap) for gap in run.measured_gaps_ms],
                # (ms, phase, the episode's number in the replay, what the incident service did with it)
                "observations": [[at, phase, episodes.setdefault(episode, len(episodes) + 1), outcome]
                                 for at, phase, episode, outcome in run.recorded],
                "alerts_queued": run.alerts_queued,
                "recorded_after_ms": recorded_delays(run), "current_rendered": run.baseline},
            CURRENT: measure(run, CURRENT), PROPOSED: measure(run, PROPOSED)}


# ---------------------------------------------------------------- the report


def _tells(result: dict[str, Any]) -> str:
    return "yes" if result["tells_from_overview"] else "no"


def _pages(result: dict[str, Any]) -> str:
    if result["pages_needed"] is not None:
        return str(result["pages_needed"])
    return f"cannot ({result['case_pages_opened']} opened)"


def _delay(result: dict[str, Any]) -> str:
    delays = result["first_display_after_ms"]
    return "–" if not delays else ", ".join(f"{ms / 1000:.1f} s" for ms in delays)


def _gaps(gaps: list[list[int]]) -> str:
    return "none" if not gaps else ", ".join(f"{a / 1000:.1f}–{b / 1000:.1f} s" for a, b in gaps)


def success(results: list[dict[str, Any]]) -> dict[str, Any]:
    """The request's criterion, on the required replays: the proposed overview alone answers correctly (how many
    qualifying entries, when each began, how each ended), with fewer case openings than the current one; every
    labelled qualifying entry is shown within one poll of being recorded; and no prompt or review call is false,
    duplicated or missing."""
    required = [r for r in results if r["required"]]
    pages = {kind: sum(r[kind]["case_pages_opened"] for r in required) for kind in (CURRENT, PROPOSED)}
    expected = sum(r[PROPOSED]["qualifying_expected"] for r in required)
    shown = sum(r[PROPOSED]["shown_as_entries"] for r in required)
    worst = max((ms for r in required for ms in r[PROPOSED]["first_display_after_ms"]), default=0)
    prompt_faults = sum(r[PROPOSED][k] for r in required
                        for k in ("false_prompts", "duplicate_prompts", "false_review_calls", "missed_review_calls"))
    answered = all(r[PROPOSED]["tells_from_overview"] for r in required)
    return {"required_replays": len(required), "case_pages_opened": pages, "qualifying_expected": expected,
            "shown_as_entries": shown, "worst_first_display_ms": worst, "prompt_faults": prompt_faults,
            "all_answered_from_overview": answered,
            "met": (answered and pages[PROPOSED] < pages[CURRENT] and shown == expected and prompt_faults == 0
                    and worst <= POLL_MS + START_TOLERANCE_MS)}


def summary_markdown(results: list[dict[str, Any]]) -> str:
    lines = ["# Incident overview: current and proposed, on labelled synthetic replays", "",
             "Synthetic replays on a fake clock, a temporary database each; no camera, no model. One poll of the page "
             f"every {POLL_MS // 1000} s of replay time. \"Current\" is the overview before the zone-entry summary, "
             f"{results[0]['replay']['current_rendered']}.", "",
             "## What the operator can tell", "",
             "| Replay | Qualifying entries (labelled) | Current: tells from overview | Current: case pages to open "
             "| Proposed: tells from overview | Proposed: case pages to open |", "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['name']}{'' if r['required'] else ' (control)'} | {r[CURRENT]['qualifying_expected']} | "
                     f"{_tells(r[CURRENT])} | {_pages(r[CURRENT])} | {_tells(r[PROPOSED])} | {_pages(r[PROPOSED])} |")
    lines += ["", "## Entries, prompts and timing", "",
              "Shown: listed on the overview as an entry of its own. In a case only: recorded, and visible only on "
              "the case's page. Recorded after: from the moment the visit qualified (by the labels) to its stored "
              "entry. First shown: to the first poll that shows it (the poll period is "
              f"{POLL_MS // 1000} s, so at most that much after it is recorded). Prompts: each distinct unresolved "
              "case listed on any poll, once. Review calls: missed for each labelled visit needing review that no "
              "request covers, whether or not a case exists.", "",
              "| Replay | Overview | Shown as entries | In a case only | Missed | Recorded after | First shown after | "
              "Prompts, every poll (false, duplicate) | Review calls (expected; false, missed) |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        stored = ", ".join(f"{ms / 1000:.1f} s" for ms in r["replay"]["recorded_after_ms"]) or "–"
        for kind in (CURRENT, PROPOSED):
            m = r[kind]
            review = ("no such signal" if m["review_calls"] is None else
                      f"{m['review_calls']} ({m['review_calls_expected']}; {m['false_review_calls']}, "
                      f"{m['missed_review_calls']})")
            lines.append(f"| {r['name']} | {kind} | {m['shown_as_entries']} of {m['qualifying_expected']} | "
                         f"{m['recorded_in_a_case_only']} | {m['missed']} | {stored} | {_delay(m)} | "
                         f"{m['attention_prompts']} ({m['false_prompts']}, {m['duplicate_prompts']}) | {review} |")
    lines += ["", "## What was stored (the same for both overviews)", "",
              "| Replay | Cases | Entries stored | Extra entries for one labelled visit | Alerts queued (unchanged "
              "policy) |", "|---|---|---|---|---|"]
    for r in results:
        m = r[PROPOSED]
        lines.append(f"| {r['name']} | {m['attention_prompts']} | {m['entries_recorded']} | "
                     f"{m['duplicate_entries_recorded']} | {r['replay']['alerts_queued']} |")
    lines += ["", "## Coverage", "",
              "Measured: the time the runtime's own video state was fresh (a frame newer than its stale limit), so a "
              "gap is measured from that limit after the last frame.", "",
              "| Replay | Length | Labelled gaps (no frames) | Measured gaps (video not fresh) | Covered, labelled | "
              "Covered, measured | False prompts per covered camera-hour, current / proposed |",
              "|---|---|---|---|---|---|---|"]
    for r in results:
        rate = " / ".join("n/a" if r[k]["false_prompts_per_covered_hour"] is None
                          else str(r[k]["false_prompts_per_covered_hour"]) for k in (CURRENT, PROPOSED))
        labelled = r["replay"]["length_ms"] - sum(b - a for a, b in r["labels"]["coverage_gaps_ms"])
        lines.append(f"| {r['name']} | {r['replay']['length_ms'] / 1000:.0f} s | "
                     f"{_gaps(r['labels']['coverage_gaps_ms'])} | {_gaps(r['replay']['gaps_measured_ms'])} | "
                     f"{labelled / 1000:.1f} s | {r['replay']['covered_ms'] / 1000:.1f} s | {rate} |")
    done = success(results)
    covered = sum(r["replay"]["covered_ms"] for r in results) / 1000
    lines += ["", "## The criterion, on the required replays", "",
              f"- Case pages opened: {done['case_pages_opened'][CURRENT]} with the current overview, "
              f"{done['case_pages_opened'][PROPOSED]} with the proposed one.",
              f"- Labelled qualifying entries shown as entries by the proposed overview: {done['shown_as_entries']} of "
              f"{done['qualifying_expected']}; the slowest first appeared {done['worst_first_display_ms'] / 1000:.1f} s "
              f"after it qualified (the page polls every {POLL_MS // 1000} s).",
              f"- False, duplicate or missed prompts and review calls by the proposed overview: {done['prompt_faults']}.",
              "- The proposed overview alone answers correctly on every required replay: "
              f"{'yes' if done['all_answered_from_overview'] else 'NO'}.",
              f"- Met: {'yes' if done['met'] else 'NO'}.", "",
              f"All replays together cover {covered:.0f} s of camera time: the per-hour figures are the counts above "
              "scaled to an hour, not an estimate of a rate in use.", "",
              "## What the operator lacks or gets wrong, by replay", ""]
    for r in results:
        problems = {kind: r[kind]["problems"] for kind in (CURRENT, PROPOSED) if r[kind]["problems"]}
        if problems:
            lines.append(f"- {r['name']}: " + "; ".join(f"{kind}: {', '.join(p)}" for kind, p in problems.items()))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--out", type=Path, default=None, help="write results.json, summary.md and samples/ here")
    parser.add_argument("--baseline-src", type=Path, default=None,
                        help="the src folder of a checkout of the commit before the entry summary")
    parser.add_argument("--require-success", action="store_true")
    args = parser.parse_args(argv)
    fixtures = load_fixtures(args.fixtures)
    if not fixtures:
        parser.error(f"no fixture in {args.fixtures}")
    results = [compare(fixture, baseline_src=args.baseline_src) for fixture in fixtures]
    summary = summary_markdown(results)
    if args.out is not None:
        (args.out / "samples").mkdir(parents=True, exist_ok=True)
        (args.out / "results.json").write_text(json.dumps({"results": results, "success": success(results)}, indent=1))
        (args.out / "summary.md").write_text(summary)
        for r in results:
            for kind in (CURRENT, PROPOSED):
                (args.out / "samples" / f"{r['name']}.{kind}.txt").write_text("\n".join(r[kind]["overview_rows"]) + "\n")
    print(summary)
    return 0 if not args.require_success or success(results)["met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
