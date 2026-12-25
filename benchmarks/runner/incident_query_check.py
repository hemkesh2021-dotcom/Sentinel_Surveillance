"""Check and measure the queries that find incidents, on a populated store that an earlier release wrote (beta.2 R10).

The dashboard polls ``status_page.read_store`` every ``REFRESH_S`` seconds. It lists the newest ``MAX_INCIDENTS``
incidents ``ORDER BY created_utc DESC, rowid DESC``, and up to schema 4 no index gave that order: SQLite read every
incident and sorted them, for every poll of every viewer. Schema 5 (``storage.database``) adds the indexes that let
the statements that list incidents read what they return instead of the history. This tool shows what each statement
does on a store with a history, that the answers did not change, and what the indexes cost. Offline: synthetic
records in a temporary folder; no camera, model, network or notification provider (alerts are queued, and no worker
runs).

**The store.** ``older_store`` writes the incident database of v2.0.0-beta.1 (schema 3: the records of
``tests/support/fixtures/beta1-incident-store``, written by the released code) and adds N synthetic incidents in the
shape that release wrote them: each with its observations, evidence, opening transition and one alert row. One camera
with two restricted zones and the scene model's advisories, so most incidents share a rule and zone, as on a real
device. Most stay open, as they do while acknowledging means stopping the runtime (D45). The recording times
(``recording_times``) are what make ordering hard: pairs recorded at one instant, a stretch during which the wall
clock had stepped back (later rows with earlier times, some equal to those of rows recorded long before; beta.1
linked a new incident to the one with the latest time, so one incident there has many later ones), and the newest
incidents in runs that share one time, so that pages of 20 and of 50 end inside a tie, one of whose members is the
row recorded last. The store is never migrated by reading it; ``earlier_build`` gives the storage layer of the build
that had a given schema as its newest, to upgrade a copy as that build did.

**The statements.** ``issued`` records every statement SQLite runs on connections opened inside it, as the code
issues it (bound values expanded), so what is explained is the page's own query, not a copy of its text.
``examine`` gives each SELECT among them SQLite's plan (EXPLAIN QUERY PLAN) on a given store and the virtual-machine
steps one run takes there; statements that differ only in their values are one entry (``shape``), with the most
steps any of them took. A plan names its index; the steps say whether the work grows with the history, which a plan
alone does not (a filter evaluated along an ordered index walk reads every incident too).

**The answers.** ``expected_page`` and ``expected_later`` order the incidents here, from an unordered read, by
recording time and then by the order they were recorded in: the orderings the queries ask for, computed without them.

**Costs** (``--out DIR``, on the machine it runs on): for each size, the upgrade (each migration's transaction, the
checkpoint at close, and the sizes of the table and its indexes), the readers' times (median of many runs, each run
opening its own connection as the page does) and ``IncidentService.record`` for a new incident and for an entry that
joins one, with ``synchronous=FULL`` as the runtime writes and, apart, with it off (the work without the wait for
the disk). "before" is the store as the build before these indexes upgrades and uses it; "after" is this build's.
With ``--baseline-src DIR`` (the ``src`` folder of a checkout of that commit), "before" is measured by that code, in
its own process, in rounds that alternate with this build's, and that code is also asked to open and to read the
store this build upgraded; without it, this build stands in with the storage layer of schema 4 (``earlier_build``).
Other work on the machine shows in these times: read the medians with their spread.

**What it does not refuse.** A count is not a listing: the dashboard's count of unresolved incidents, its delivery
totals (one grouped count over every alert row) and the chat's count of incidents in its window still read what they
count, on every schema. The summary names every statement whose steps grow with the history on the upgraded store;
among them can be an incident page's reads of its own evidence, which differ only because each size's most linked
incident is another incident with more or fewer evidence rows (each read is bounded by its LIMIT).

Usage (from the repository root):

    PYTHONPATH=src python benchmarks/runner/incident_query_check.py --out DIR [--sizes 10000 50000]
        [--baseline-src DIR] [--rounds 8] [--reads 25] [--inserts 25] [--require]

It prints the summary and writes ``results.json``, ``summary.md`` and ``plans.txt`` to DIR. ``--require`` exits 1
unless, on the upgraded store, no statement that lists incidents sorts or takes more steps on the larger history
than on the smaller, every page equals the expected one on every store, every reader's document is the same before
and after, and the build before refuses to write the upgraded store while it still reads the same pages from it.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import sentinel
from sentinel import chat_evidence, status_page
from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.incidents.service import IncidentService, RecordOutcome
from sentinel.incidents.signals import IncidentSignal, SignalPhase
from sentinel.media.clock import NS_PER_SECOND, FakeClock
from sentinel.rules.scene_hazard import Severity
from sentinel.storage import database
from sentinel.storage.database import Database, DatabaseError

REPO = Path(__file__).resolve().parents[2]
BETA1_STORE = REPO / "tests" / "support" / "fixtures" / "beta1-incident-store" / "store.sql"
OLDER_SCHEMA = 3  # v2.0.0-beta.1
BEFORE_SCHEMA = 4  # the build before the indexes
RUN = "obs-20261117T000000Z"  # the store's records folder, as the package's launcher names one (status_page.RUN_NAME)
NO_RUN = "obs-29990101T000000Z"  # "this run" for read_earlier: a folder that does not exist, so RUN is an earlier one
DATABASE = "sentinel.db"
UTC_TEXT = "%Y-%m-%dT%H:%M:%S.%fZ"  # incidents.service.utc_text

HISTORY_START = datetime(2026, 11, 17, tzinfo=timezone.utc)  # the day after the beta.1 store's own records
MEASURE_START = datetime(2027, 6, 1, tzinfo=timezone.utc)  # after any history this tool writes
STEP_S = 90  # between two recording times
PAIR_EVERY = 5  # every fifth incident is recorded at the same instant as the one before it
STEP_BACK = 120  # recording times the wall clock had stepped back by, for a twentieth of the history from its middle
NEWEST_RUN, NEWEST_RUNS = 3, 20  # the newest incidents: runs of three that share one recording time
SPLIT_RUN = 7  # the row recorded last has the time of this run (counted from the newest): pages of 20 end inside it
MIN_INCIDENTS = 400  # fewer, and the stepped-back times equal no earlier row's
# Of ten incidents: six entries at the door, three at the yard, one advisory of the scene model (no zone).
SUBJECTS = (("door", "zone.restricted_entry"),) * 6 + (("yard", "zone.restricted_entry"),) * 3 + (
    (None, "scene.fire_smoke_candidate"),)
ZONE_REASON = "confirmed track 1 in restricted zone {zone!r} for 1.0 s (threshold 1 s); identity not considered"
HAZARD_REASON = ("2 consecutive scene reports of fire or smoke from one model; no independent fire detector, so this "
                 "is a candidate, not a fire alarm")
MEASURE_BOOT = "boot-measure"
# Page sizes compared. The code's own: 20 (dashboard, earlier runs), 50 (chat), 5 (an incident's later incidents).
LIMITS = (1, 2, 4, 5, 19, 20, 21, 50, 200)
PAGED = ("dashboard", "earlier_runs", "chat_alerts")  # each lists the newest incidents; "later" lists the oldest
SORTS = "USE TEMP B-TREE FOR ORDER BY"
STEPS_SLACK = 1.25  # a statement "grows" when the larger history takes more than this many times the smaller's steps
VARIANTS = {
    "older": f"schema {OLDER_SCHEMA}, as beta.1 left it (never migrated)",
    "before": f"schema {BEFORE_SCHEMA}, upgraded by the build before the indexes",
    "after": f"schema {database.SCHEMA_VERSION}, upgraded by this build",
}


# ---------------------------------------------------------------- the store


def recording_times(incidents: int) -> list[datetime]:
    """The synthetic incidents' ``created_utc``, in the order they are recorded (see the module's notes)."""
    if incidents < MIN_INCIDENTS:
        raise ValueError(f"at least {MIN_INCIDENTS} incidents")
    tail = incidents - NEWEST_RUN * NEWEST_RUNS
    stepped_back = range(incidents // 2, incidents // 2 + incidents // 20)
    times, slot = [], 0
    for i in range(incidents):
        if ((i - tail) % NEWEST_RUN == 0) if i >= tail else (i % PAIR_EVERY != PAIR_EVERY - 1):
            slot += 1
        times.append(HISTORY_START + timedelta(seconds=STEP_S * (slot - (STEP_BACK if i in stepped_back else 0))))
    times[-1] = times[tail + NEWEST_RUN * (NEWEST_RUNS - SPLIT_RUN)]
    return times


def older_store(folder: Path, incidents: int) -> Path:
    """Write the beta.1 store with ``incidents`` more incidents to ``folder``/RUN/db/sentinel.db: schema 3, in WAL
    mode and closed, as a stopped beta.1 runtime left its database in a launch's records folder."""
    path = folder / RUN / "db" / DATABASE
    path.parent.mkdir(parents=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(BETA1_STORE.read_text(encoding="utf-8"))
        connection.commit()
        if connection.execute("PRAGMA user_version").fetchone()[0] != OLDER_SCHEMA:
            raise ValueError(f"{BETA1_STORE} is not a schema-{OLDER_SCHEMA} store")
        _fill(connection, incidents)
        connection.commit()
        connection.execute("PRAGMA journal_mode = WAL")
    finally:
        connection.close()
    return path


def _fill(c: sqlite3.Connection, incidents: int) -> None:
    """The rows beta.1's incident service and outbox worker wrote for each incident, with the columns of schema 3."""
    policy = c.execute("SELECT policy_revision FROM outbox LIMIT 1").fetchone()[0]
    outbox_id = c.execute("SELECT max(outbox_id) FROM outbox").fetchone()[0]
    rowid = c.execute("SELECT max(rowid) FROM incidents").fetchone()[0]
    latest: dict[str, tuple[str, int, str]] = {}  # per rule and zone: the latest incident, as beta.1 chose "previous"
    for key, created, row, incident_id in c.execute(
            "SELECT correlation_key, created_utc, rowid, incident_id FROM incidents"):
        latest[key] = max(latest.get(key, ("", 0, "")), (created, row, incident_id))
    rows: dict[str, list[tuple[Any, ...]]] = {name: [] for name in (
        "incidents", "observations", "incident_evidence", "incident_transitions", "outbox", "delivery_attempts")}
    for i, at in enumerate(recording_times(incidents)):
        zone, kind = SUBJECTS[i % 10]
        key = f"cam-1|{kind}|{zone or '-'}"
        stamp = at.strftime(UTC_TEXT)
        incident_id = f"inc-{at:%Y%m%dT%H%M%SZ}-{i:012x}"
        rowid += 1
        if zone is None:
            episode, revision, title, reason = (f"hazard-{i:024x}", "hazard-vlm-only-1",
                                                "Possible fire or smoke (scene model only, unconfirmed)", HAZARD_REASON)
        else:
            episode, revision, title, reason = (f"zone-{zone}-h{i}", "rev-a", f"Person in restricted zone {zone!r}",
                                                ZONE_REASON.format(zone=zone))
        ended = zone is not None and i % 3 != 0  # its ENDED observation was recorded 20 s later
        status = ("resolved", "acknowledged")[i * 7 % 10] if i * 7 % 10 < 2 else "open"
        entered = f"{episode}.entered"
        rows["observations"].append((entered, incident_id, "created", stamp))
        rows["incident_evidence"].append(
            (incident_id, entered, episode, kind, "entered", "warning", stamp, reason, '{"synthetic": true}'))
        rows["incident_transitions"].append((incident_id, None, "open", 1, f"rule:{entered}", reason, stamp))
        version, updated = 1, stamp
        if ended:
            version, updated = version + 1, (at + timedelta(seconds=20)).strftime(UTC_TEXT)
            rows["observations"].append((f"{episode}.ended", incident_id, "ended_noted", updated))
            rows["incident_evidence"].append((incident_id, f"{episode}.ended", episode, kind, "ended", "warning",
                                              updated, reason, '{"synthetic": true}'))
        for step, (old, new) in enumerate((("open", "acknowledged"), ("acknowledged", "resolved")), start=1):
            if status in (new, "resolved"):
                version, updated = version + 1, (at + timedelta(seconds=300 * step)).strftime(UTC_TEXT)
                rows["incident_transitions"].append((incident_id, old, new, version, "operator", "seen", updated))
        previous = latest.get(key)
        latest[key] = max(previous or ("", 0, ""), (stamp, rowid, incident_id))
        rows["incidents"].append((
            incident_id, "cam-1", kind, zone, key, revision, "warning", status, version, title,
            previous[2] if previous else None, stamp, stamp, f"boot-h{i // 2000:03d}",
            (i % 2000 + 1) * STEP_S * NS_PER_SECOND, stamp, updated))
        outbox_id += 1
        how = i * 3 % 20  # 0: the provider refused it; 1: still queued, never attempted; otherwise delivered
        attempted = (at + timedelta(seconds=25)).strftime(UTC_TEXT)
        rows["outbox"].append((
            outbox_id, incident_id, "telegram", policy, "opened", 1, ("dead", "pending")[how] if how < 2 else "sent",
            int(how != 1), stamp, "needs operator action: HTTP 401, error 401: Unauthorized" if how == 0 else None,
            "synthetic-1" if how > 1 else None, stamp, stamp, stamp if how == 1 else attempted))
        if how != 1:
            rows["delivery_attempts"].append((outbox_id, 1, "worker-beta1", attempted, attempted,
                                              "permanent" if how == 0 else "sent",
                                              "HTTP 401, error 401: Unauthorized" if how == 0 else "sent"))
    columns = {
        "incidents": "incident_id, camera_id, kind, zone_id, correlation_key, rule_revision, severity, status, "
                     "revision, title, linked_incident_id, first_observed_utc, last_observed_utc, last_boot_id, "
                     "last_mono_ns, created_utc, updated_utc",
        "observations": "observation_id, incident_id, outcome, recorded_utc",
        "incident_evidence": "incident_id, observation_id, episode_id, kind, phase, severity, observed_utc, reason, "
                             "payload",
        "incident_transitions": "incident_id, from_status, to_status, revision, actor, reason, at_utc",
        "outbox": "outbox_id, incident_id, channel, policy_revision, message_kind, priority, status, attempts, "
                  "next_attempt_utc, last_error, provider_message_id, budget_start_utc, created_utc, updated_utc",
        "delivery_attempts": "outbox_id, attempt, lease_owner, started_utc, finished_utc, outcome, detail",
    }
    for table, values in rows.items():
        marks = ", ".join("?" * len(values[0]))
        c.executemany(f"INSERT INTO {table} ({columns[table]}) VALUES ({marks})", values)


@contextlib.contextmanager
def earlier_build(schema: int) -> Iterator[None]:
    """Inside the block, this process's storage layer is that of the build whose newest schema was ``schema``: it
    applies the migrations up to it and refuses a newer database, as that build did. A numbered migration never
    changes once a build has shipped it, so the first ``schema`` scripts are that build's own."""
    saved = database.MIGRATIONS, database.SCHEMA_VERSION
    if schema > saved[1]:
        raise ValueError(f"this build's newest schema is {saved[1]}")
    database.MIGRATIONS, database.SCHEMA_VERSION = saved[0][:schema], schema
    try:
        yield
    finally:
        database.MIGRATIONS, database.SCHEMA_VERSION = saved


def copy_store(store: Path, folder: Path) -> Path:
    """A copy of a closed store in its own records folder under ``folder``."""
    target = folder / RUN / "db" / DATABASE
    target.parent.mkdir(parents=True)
    shutil.copyfile(store, target)
    return target


def _closed(store: Path) -> sqlite3.Connection:
    """A read-only connection to a store nothing is writing; it leaves no file beside one that was closed cleanly."""
    return status_page.connect_finished(store)


def facts(store: Path) -> dict[str, Any]:
    """What a store is: its schema, the incidents table's indexes, its size, and (where this SQLite has the dbstat
    table) the bytes of the incidents table and of each of its indexes."""
    c = _closed(store)
    try:
        indexes = dict(c.execute(
            "SELECT name, sql FROM sqlite_master WHERE tbl_name = 'incidents' AND type = 'index' ORDER BY name"))
        try:
            sizes = dict(c.execute("SELECT name, sum(pgsize) FROM dbstat WHERE name IN (SELECT name FROM sqlite_master "
                                   "WHERE tbl_name = 'incidents') GROUP BY name"))
        except sqlite3.Error:
            sizes = None
        return {"schema": c.execute("PRAGMA user_version").fetchone()[0], "indexes": indexes,
                "incidents": c.execute("SELECT count(*) FROM incidents").fetchone()[0],
                "alerts": c.execute("SELECT count(*) FROM outbox").fetchone()[0],
                "bytes": store.stat().st_size, "sizes": sizes}
    finally:
        c.close()


# ---------------------------------------------------------------- the statements, as the code issues them


@contextlib.contextmanager
def issued() -> Iterator[list[str]]:
    """Every statement SQLite runs on a connection opened inside the block, in order and with its values, for
    whichever code opens it: ``sqlite3.connect`` is wrapped for the block (one thread; tools and tests only)."""
    seen: list[str] = []
    connect = sqlite3.connect

    def traced(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(seen.append)
        return connection

    sqlite3.connect = traced  # type: ignore[assignment]
    try:
        yield seen
    finally:
        sqlite3.connect = connect  # type: ignore[assignment]


_VALUES = re.compile(r"'(?:[^']|'')*'|\b\d+\b")
_VALUE_LISTS = re.compile(r"\(\?(?:\s*,\s*\?)+\)")


def shape(sql: str) -> str:
    """A statement without its values: two that differ only in them (an incident's ID, a page size, how many IDs a
    list names) have one shape."""
    return _VALUE_LISTS.sub("(?, ...)", _VALUES.sub("?", " ".join(sql.split())))


def reads_incidents(sql: str) -> bool:
    """A SELECT whose own table is the incidents table (not an alert query that only looks one up by its ID)."""
    text = " ".join(sql.split())
    return text.startswith("SELECT") and " FROM incidents " in f"{text} "


def lists_incidents(sql: str) -> bool:
    """One that returns incidents in an order: a page of them, or the latest one."""
    return reads_incidents(sql) and " ORDER BY " in " ".join(sql.split())


def _run(c: sqlite3.Connection, sql: str) -> tuple[int, int]:
    """The virtual-machine steps one run of ``sql`` takes, and the rows it returns."""
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    c.set_progress_handler(step, 1)
    try:
        rows = len(c.execute(sql).fetchall())
    finally:
        c.set_progress_handler(None, 1)
    return steps, rows


def examine(store: Path, statements: Sequence[str]) -> list[dict[str, Any]]:
    """Each shape of SELECT among ``statements``, in the order first issued: its first statement, how many
    statements have the shape, SQLite's plan for it on ``store``, whether that plan sorts for an ORDER BY, and the
    most virtual-machine steps (with the rows returned) that one run of any of them takes there. A statement the
    store's schema cannot run (a column a later schema added) has an ``error`` instead. Read only."""
    shapes: dict[str, list[str]] = {}
    for statement in statements:
        sql = " ".join(statement.split())
        if sql.startswith("SELECT") and sql not in shapes.setdefault(shape(sql), []):
            shapes[shape(sql)].append(sql)
    found: list[dict[str, Any]] = []
    c = _closed(store)
    try:
        for key, same in shapes.items():
            item: dict[str, Any] = {"sql": same[0], "shape": key, "statements": len(same),
                                    "lists": lists_incidents(same[0]), "plan": None, "sorts": None, "steps": None,
                                    "rows": None, "error": None}
            try:
                item["plan"] = [row[3] for row in c.execute(f"EXPLAIN QUERY PLAN {same[0]}")]
                item["steps"], item["rows"] = max(_run(c, sql) for sql in same)
                item["sorts"] = any(SORTS in row for row in item["plan"])
            except sqlite3.OperationalError as exc:
                item["error"] = str(exc)
            found.append(item)
    finally:
        c.close()
    return found


def readers(store: Path) -> dict[str, Callable[[], Any]]:
    """The code that finds incidents in a store, by what it is for; each call reads ``store`` as that code does."""
    c = _closed(store)
    try:  # incidents that later ones are linked to (the latest such; the one with most), and the one recorded last
        earlier = c.execute("SELECT linked_incident_id FROM incidents WHERE linked_incident_id IS NOT NULL "
                            "ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        newest = c.execute("SELECT incident_id FROM incidents ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        last = datetime.strptime(c.execute("SELECT max(created_utc) FROM incidents").fetchone()[0],
                                 UTC_TEXT).replace(tzinfo=timezone.utc)
    finally:
        c.close()
    hub = most_linked(store)
    runs = status_page.RunRecords(root=store.parents[2], current=NO_RUN, data=store.parent.name, database=store.name)
    return {
        "dashboard": lambda: status_page.read_store(store),
        "earlier_runs": lambda: status_page.read_earlier(runs),
        "incident_page": lambda: status_page.read_incident(store, earlier),
        "incident_page_newest": lambda: status_page.read_incident(store, newest),
        "incident_page_hub": lambda: status_page.read_incident(store, hub),
        "chat_alerts": lambda: chat_evidence.read_alerts(store, HISTORY_START),
        "chat_alerts_hour": lambda: chat_evidence.read_alerts(store, last - timedelta(hours=1)),
    }


READERS = {
    "dashboard": "the dashboard's poll (status_page.read_store)",
    "earlier_runs": "the earlier runs' list, this store as an earlier run's (status_page.read_earlier)",
    "incident_page": "an incident's page, one that a later incident is linked to (status_page.read_incident)",
    "incident_page_newest": "an incident's page, the one recorded last (status_page.read_incident)",
    "incident_page_hub": "an incident's page, the one most later incidents are linked to (status_page.read_incident)",
    "chat_alerts": "the chat's answer about alerts since the history began (chat_evidence.read_alerts)",
    "chat_alerts_hour": "the chat's answer about alerts in the history's last hour (chat_evidence.read_alerts)",
}
RECORDING = "recording"
NAMES = {**READERS, RECORDING: "recording an entry: a new incident, then an entry that joins it "
                               "(IncidentService.record)"}


def reader_statements(store: Path) -> dict[str, list[str]]:
    """What each reader issues on ``store``."""
    found = {}
    for name, read in readers(store).items():
        with issued() as statements:
            read()
        found[name] = statements
    return found


def recording_statements() -> list[str]:
    """What ``IncidentService.record`` issues for an entry that opens an incident and for one that joins it. Recorded
    on a new database in a temporary folder, so that no store is written to find out; the statements name the door's
    rule and zone, which most of an ``older_store``'s history shares."""
    with tempfile.TemporaryDirectory(prefix="incident-queries-") as folder:
        db = Database.open(Path(folder) / DATABASE)
        try:
            statements: list[str] = []
            db.connection.set_trace_callback(statements.append)
            clock = FakeClock(boot_id=MEASURE_BOOT, utc=MEASURE_START)
            service = _service(db, clock)
            outcomes = [service.record(_entry(n, clock)).outcome for n in (1, 2)]
            db.connection.set_trace_callback(None)
        finally:
            db.close()
    if outcomes != [RecordOutcome.CREATED, RecordOutcome.JOINED]:
        raise RuntimeError(f"expected a new incident and a join, got {outcomes}")
    return statements


def _service(db: Database, clock: FakeClock) -> IncidentService:
    """The incident service with one notification channel, as the store's history was written: every new incident
    queues its alert row. No worker runs here, so nothing is ever sent."""
    return IncidentService(db, clock, incidents=IncidentsConfig(),
                           notifications=NotificationsConfig(channels=["telegram"]))


def _entry(n: int, clock: FakeClock) -> IncidentSignal:
    """A confirmed entry at the door, observed at the clock's time: episode ``n`` of the measuring boot."""
    return IncidentSignal(
        observation_id=f"zone-door-m{n}.entered", episode_id=f"zone-door-m{n}", camera_id="cam-1",
        kind="zone.restricted_entry", phase=SignalPhase.ENTERED, zone_id="door", rule_revision="rev-a",
        severity=Severity.WARNING, title="Person in restricted zone 'door'", observed_utc=clock.utc_now(),
        boot_id=clock.boot_id, observed_mono_ns=clock.monotonic_ns(), reason=ZONE_REASON.format(zone="door"),
        payload='{"synthetic": true}', notifiable=True)


# ---------------------------------------------------------------- the answers


def _recorded(store: Path) -> list[tuple[str, int, str, str | None]]:
    """Every incident's recording time, the order it was recorded in, its ID and the incident it is linked to: read
    without an order."""
    c = _closed(store)
    try:
        return c.execute("SELECT created_utc, rowid, incident_id, linked_incident_id FROM incidents").fetchall()
    finally:
        c.close()


def expected_page(store: Path, limit: int) -> list[str]:
    """The newest ``limit`` incidents' IDs: by recording time, then by the order they were recorded in, both newest
    first. Ordered here, from an unordered read."""
    return [row[2] for row in sorted(_recorded(store), key=lambda row: row[:2], reverse=True)[:limit]]


def most_linked(store: Path) -> str:
    """The incident that most later incidents are linked to (the first by ID among equals)."""
    links: dict[str, int] = {}
    for *_, linked in _recorded(store):
        if linked is not None:
            links[linked] = links.get(linked, 0) + 1
    return min(links, key=lambda incident_id: (-links[incident_id], incident_id))


def expected_later(store: Path, incident_id: str, limit: int) -> list[str]:
    """The first ``limit`` incidents linked to ``incident_id``: by recording time, then by the order they were
    recorded in, both oldest first. Ordered here, from an unordered read."""
    return [row[2] for row in sorted((row for row in _recorded(store) if row[3] == incident_id),
                                     key=lambda row: row[:2])[:limit]]


def expected(store: Path, limits: Sequence[int] = LIMITS) -> dict[str, dict[str, list[str]]]:
    """What ``listed`` must find on ``store``: the newest incidents for each paged reader, and the first incidents
    linked to the most linked one."""
    hub = most_linked(store)
    return {str(limit): {**dict.fromkeys(PAGED, expected_page(store, limit)),
                         "later": expected_later(store, hub, limit)} for limit in limits}


def cut_ties(store: Path, limit: int) -> dict[str, int]:
    """How many incidents share the recording time of the last one on a page of ``limit`` and are left off it: of
    the newest incidents (``page``), and of those linked to the most linked incident (``later``)."""
    hub = most_linked(store)
    newest = sorted((row[:2] for row in _recorded(store)), reverse=True)
    later = sorted(row[:2] for row in _recorded(store) if row[3] == hub)
    return {name: sum(1 for created, _ in ordered[limit:] if created == ordered[limit - 1][0])
            if limit < len(ordered) else 0 for name, ordered in (("page", newest), ("later", later))}


@contextlib.contextmanager
def page_limit(limit: int) -> Iterator[None]:
    """Inside the block the dashboard, the earlier runs' list, the chat's answer and an incident's later incidents
    are pages of ``limit``."""
    saved = (status_page.MAX_INCIDENTS, status_page.MAX_EARLIER_INCIDENTS, status_page.MAX_LATER_INCIDENTS,
             chat_evidence.INCIDENTS_READ)
    status_page.MAX_INCIDENTS = status_page.MAX_EARLIER_INCIDENTS = status_page.MAX_LATER_INCIDENTS = limit
    chat_evidence.INCIDENTS_READ = limit
    try:
        yield
    finally:
        (status_page.MAX_INCIDENTS, status_page.MAX_EARLIER_INCIDENTS, status_page.MAX_LATER_INCIDENTS,
         chat_evidence.INCIDENTS_READ) = saved


def listed(store: Path, limits: Sequence[int] = LIMITS) -> dict[str, dict[str, list[str]]]:
    """The IDs each paged reader lists on ``store`` at each of ``limits``, in the order it lists them, and the later
    incidents that the most linked incident's page names."""
    read = readers(store)
    found: dict[str, dict[str, list[str]]] = {}
    for limit in limits:
        with page_limit(limit):
            found[str(limit)] = {
                "dashboard": [item["incident_id"] for item in read["dashboard"]()["incidents"]["recent"]],
                "earlier_runs": [item["incident_id"] for item in read["earlier_runs"]()["recent"]],
                "chat_alerts": [item["incident_id"] for item in read["chat_alerts"]()["incidents"]],
                "later": list(read["incident_page_hub"]()["linked"]["later"]),
            }
    return found


def documents(store: Path) -> dict[str, Any]:
    """Each reader's whole document on ``store``, at the code's own page sizes."""
    return {name: read() for name, read in readers(store).items()}


# ---------------------------------------------------------------- costs (one variant of a store, in one process)


def upgrade(store: Path) -> dict[str, Any]:
    """Open ``store`` for writing with this process's build and close it, as a runtime's start and stop do: what
    each migration's transaction took, the open as a whole, and the close (which checkpoints the log)."""
    marks: list[tuple[float, str]] = []
    connect = sqlite3.connect

    def traced(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(lambda sql: marks.append((time.perf_counter(), sql)))
        return connection

    sqlite3.connect = traced  # type: ignore[assignment]
    try:
        started = time.perf_counter()
        db = Database.open(store, create=False)
        opened = time.perf_counter()
    finally:
        sqlite3.connect = connect  # type: ignore[assignment]
    db.connection.set_trace_callback(None)
    db.close()
    closed = time.perf_counter()
    begins = [index for index, (_, sql) in enumerate(marks) if sql.startswith("BEGIN IMMEDIATE")]
    migrations = []
    for position, index in enumerate(begins):
        last = begins[position + 1] if position + 1 < len(begins) else len(marks)
        until = marks[last][0] if last < len(marks) else opened
        to = next(int(sql.rsplit("=", 1)[1]) for _, sql in marks[index:last] if sql.startswith("PRAGMA user_version ="))
        migrations.append({"to": to, "ms": (until - marks[index][0]) * 1e3,
                           "statements": [" ".join(sql.split())[:100] for _, sql in marks[index:last]]})
    return {"open_ms": (opened - started) * 1e3, "close_ms": (closed - opened) * 1e3, "migrations": migrations,
            **facts(store)}


def refusal(store: Path) -> str | None:
    """What this process's build says when it is asked to open ``store`` for writing; None if it opens it (a copy:
    opening may upgrade it)."""
    try:
        Database.open(store, create=False).close()
    except DatabaseError as exc:
        return str(exc)
    return None


def time_reads(store: Path, runs: int) -> dict[str, list[float]]:
    """Each reader's time on ``store``, in ms, ``runs`` times after two that are not counted."""
    times: dict[str, list[float]] = {}
    for name, read in readers(store).items():
        for _ in range(2):
            read()
        times[name] = []
        for _ in range(runs):
            started = time.perf_counter()
            read()
            times[name].append((time.perf_counter() - started) * 1e3)
    return times


def time_inserts(store: Path, cycles: int, *, full_sync: bool = True) -> dict[str, list[float]]:
    """``IncidentService.record`` on ``store``, in ms: ``cycles`` times an entry at the door that opens an incident
    (the latest one of the zone is from another boot, or older than the merge window) and, a second later, another
    person's entry that joins it. ``full_sync`` False turns the wait for the disk off, to see the work alone."""
    db = Database.open(store, create=False)
    try:
        if not full_sync:
            db.connection.execute("PRAGMA synchronous = OFF")
        recorded = db.connection.execute("SELECT count(*) FROM incidents").fetchone()[0]
        clock = FakeClock(boot_id=MEASURE_BOOT, mono_ns=(recorded + 1) * 1000 * NS_PER_SECOND,
                          utc=MEASURE_START + timedelta(seconds=1000 * recorded))  # later than any earlier round's
        service = _service(db, clock)
        times: dict[str, list[float]] = {"create": [], "join": []}
        for cycle in range(cycles):
            for name, outcome, wait_s in (("create", RecordOutcome.CREATED, IncidentsConfig().merge_window_s + 10),
                                          ("join", RecordOutcome.JOINED, 1.0)):
                clock.advance(wait_s)
                signal = _entry(2 * (recorded + cycle) + (name == "join"), clock)
                started = time.perf_counter()
                recorded_as = service.record(signal).outcome
                times[name].append((time.perf_counter() - started) * 1e3)
                if recorded_as is not outcome:
                    raise RuntimeError(f"expected {outcome.value}, recorded {recorded_as.value}")
    finally:
        db.close()
    return times


WORK: dict[str, Callable[..., Any]] = {"upgrade": upgrade, "refusal": refusal, "reads": time_reads,
                                       "inserts": time_inserts, "listed": listed}


def work(command: str, store: Path, *, as_schema: int | None = None, baseline_src: Path | None = None,
         spawn: bool = False, **options: Any) -> Any:
    """One command on one store: in this process (with ``as_schema``, as the build that had that schema), or with
    ``spawn`` in a process of its own that imports ``baseline_src`` (None: this build)."""
    if not spawn:
        with earlier_build(as_schema) if as_schema is not None else contextlib.nullcontext():
            return WORK[command](store, **options)
    source = baseline_src if baseline_src is not None else Path(sentinel.__file__).resolve().parents[1]
    request = json.dumps({"command": command, "store": str(store), "as_schema": as_schema, "options": options})
    done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", request], check=True,
                          capture_output=True, text=True, cwd=REPO, env={**os.environ, "PYTHONPATH": str(source)})
    return json.loads(done.stdout.splitlines()[-1])


# ---------------------------------------------------------------- one size, and the report


def _spread(times: Sequence[float]) -> dict[str, float]:
    ordered = sorted(times)
    return {"n": len(ordered), "median_ms": statistics.median(ordered), "min_ms": ordered[0],
            "p90_ms": ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))], "max_ms": ordered[-1]}


def _by_statement(examined: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The statements of one reader, each with what ``examine`` found on every store, in the order issued (the
    upgraded store's first)."""
    merged: dict[str, dict[str, Any]] = {}
    for variant in ("after", "before", "older"):
        for item in examined[variant]:
            entry = merged.setdefault(item["shape"], {"sql": item["sql"], "shape": item["shape"],
                                                      "lists": item["lists"]})
            entry[variant] = {key: item[key] for key in ("statements", "plan", "sorts", "steps", "rows", "error")}
    return list(merged.values())


def check(size: int, folder: Path, *, baseline_src: Path | None = None, rounds: int = 8, reads: int = 25,
          inserts: int = 25) -> dict[str, Any]:
    """Everything for one history of ``size`` incidents, in ``folder``: the stores (as beta.1 left it; as the build
    before the indexes upgrades it; as this build does; the build before's, upgraded by this build), the statements
    and their plans on each, the pages, what the build before does with the upgraded store, and the costs before and
    after."""
    spawn = baseline_src is not None
    before = {"as_schema": BEFORE_SCHEMA, "baseline_src": baseline_src}
    older = older_store(folder / "older", size)
    stores = {"older": older, "before": copy_store(older, folder / "before"),
              "after": copy_store(older, folder / "after")}
    upgrades = {"before": work("upgrade", stores["before"], spawn=spawn, **before),
                "after": work("upgrade", stores["after"], spawn=spawn)}
    stores["from_before"] = copy_store(stores["before"], folder / "from-before")
    upgrades["from_before"] = work("upgrade", stores["from_before"], spawn=spawn)
    result: dict[str, Any] = {
        "size": size, "stores": {"older": facts(older), **upgrades},
        "ties_cut": {str(limit): cut_ties(older, limit) for limit in LIMITS},
        "measured_by": {"before": "the baseline's code, in its own process" if spawn else
                        f"this build with the storage layer of schema {BEFORE_SCHEMA}",
                        "after": "this build, in its own process" if spawn else "this build"},
    }

    # The statements, as this build issues them on each store, with the store's plan for each. The upgrade changes
    # no statement: the store alone decides the plan.
    recording = recording_statements()
    result["statements"] = {RECORDING: _by_statement({variant: examine(stores[variant], recording)
                                                      for variant in VARIANTS})}
    by_store = {variant: reader_statements(stores[variant]) for variant in VARIANTS}
    for name in READERS:
        result["statements"][name] = _by_statement({variant: examine(stores[variant], by_store[variant][name])
                                                    for variant in VARIANTS})

    # The pages. One build reads every store (whole documents before and after, and the listed IDs against the
    # expected order). The build before is asked to write the upgraded store (a copy) and to list it.
    whole = {variant: documents(stores[variant]) for variant in ("before", "after", "from_before")}
    wanted = expected(older)
    result["pages"] = {
        "limits": list(LIMITS),
        "documents_identical": {name: whole["before"][name] == whole["after"][name] == whole["from_before"][name]
                                for name in READERS},
        "as_expected": {variant: listed(store) == wanted for variant, store in stores.items()},
    }
    result["build_before"] = {
        "lists_its_own_store_as_expected": work("listed", stores["before"], spawn=spawn, limits=list(LIMITS),
                                                **before) == wanted,
        "lists_the_upgraded_store_as_expected": work("listed", stores["after"], spawn=spawn, limits=list(LIMITS),
                                                     **before) == wanted,
        "asked_to_write_the_upgraded_store": work("refusal", copy_store(stores["after"], folder / "after-copy"),
                                                  spawn=spawn, **before),
    }

    # The costs, in alternating rounds, so that other work on the machine falls on both.
    read_times: dict[str, dict[str, list[float]]] = {variant: {} for variant in VARIANTS}
    insert_times: dict[str, dict[str, dict[str, list[float]]]] = {
        sync: {variant: {"create": [], "join": []} for variant in ("before", "after")} for sync in ("full", "off")}
    for number in range(rounds):
        order = ("before", "after") if number % 2 == 0 else ("after", "before")
        for variant in (*order, "older"):
            for name, times in work("reads", stores[variant], spawn=spawn, runs=reads,
                                    **(before if variant == "before" else {})).items():
                read_times[variant].setdefault(name, []).extend(times)
        for sync in ("full", "off"):
            for variant in order:
                times = work("inserts", stores[variant], spawn=spawn, cycles=inserts, full_sync=sync == "full",
                             **(before if variant == "before" else {}))
                for name in ("create", "join"):
                    insert_times[sync][variant][name].extend(times[name])
    result["reads"] = {variant: {name: _spread(times) for name, times in by_reader.items()}
                       for variant, by_reader in read_times.items()}
    result["inserts"] = {sync: {variant: {name: _spread(times) for name, times in by_kind.items()}
                                for variant, by_kind in by_variant.items()}
                         for sync, by_variant in insert_times.items()}
    return result


def growing(results: Sequence[dict[str, Any]], variant: str = "after") -> list[dict[str, Any]]:
    """The statements that take more steps on the largest history than on the smallest, on the ``variant`` store
    (nothing with one size): each with its reader, whether it lists incidents, and both step counts."""
    small, large = min(results, key=lambda r: r["size"]), max(results, key=lambda r: r["size"])
    found = []
    if small is not large:
        for name, statements in large["statements"].items():
            fewer = {statement["shape"]: statement.get(variant) for statement in small["statements"][name]}
            for statement in statements:
                there, here = statement.get(variant), fewer.get(statement["shape"])
                if there and here and there["steps"] is not None and here["steps"] is not None and (
                        there["steps"] > STEPS_SLACK * here["steps"]):
                    found.append({"reader": name, "sql": statement["sql"], "lists": statement["lists"],
                                  "sizes": [small["size"], large["size"]], "steps": [here["steps"], there["steps"]]})
    return found


def failures(results: Sequence[dict[str, Any]]) -> list[str]:
    """What ``--require`` refuses: see the module's notes."""
    found = []
    for result in results:
        size = result["size"]
        for name, statements in result["statements"].items():
            found += [f"{size} incidents: {name} sorts: {statement['sql']}" for statement in statements
                      if statement["lists"] and statement.get("after") and statement["after"]["sorts"]]
        found += [f"{size} incidents: the {name} document differs before and after"
                  for name, same in result["pages"]["documents_identical"].items() if not same]
        found += [f"{size} incidents: a page of the {variant} store is not the expected one"
                  for variant, good in result["pages"]["as_expected"].items() if not good]
        build_before = result["build_before"]
        found += [f"{size} incidents: the build before {what.replace('_', ' ').replace('lists', 'does not list', 1)}"
                  for what in ("lists_its_own_store_as_expected", "lists_the_upgraded_store_as_expected")
                  if not build_before[what]]
        if database.SCHEMA_VERSION > BEFORE_SCHEMA and build_before["asked_to_write_the_upgraded_store"] is None:
            found.append(f"{size} incidents: the build before opened the upgraded store for writing")
    found += [f"{item['reader']} takes {item['steps'][1]} steps on {item['sizes'][1]} incidents and "
              f"{item['steps'][0]} on {item['sizes'][0]}: {item['sql']}" for item in growing(results) if item["lists"]]
    return found


def plans_text(results: Sequence[dict[str, Any]]) -> str:
    """Every SELECT each reader issues, as issued, with its plan and steps on each store."""
    lines: list[str] = []
    for result in results:
        lines += [f"===== {result['size']} synthetic incidents (and the beta.1 store's 7); "
                  f"SQLite {sqlite3.sqlite_version}", ""]
        for name, statements in result["statements"].items():
            lines += [f"--- {NAMES[name]}", ""]
            for statement in statements:
                lines.append(statement["sql"])
                for variant, label in VARIANTS.items():
                    there = statement.get(variant)
                    if there is None:
                        lines.append(f"    {label}: not issued on this store")
                    elif there["error"] is not None:
                        lines.append(f"    {label}: not run ({there['error']})")
                    else:
                        same = f" (the most of {there['statements']} such statements)" if there["statements"] > 1 else ""
                        lines.append(f"    {label}: {there['steps']} steps, {there['rows']} row(s){same}")
                        lines += [f"        {row}" for row in there["plan"]]
                lines.append("")
    return "\n".join(lines)


def _ms(spread: dict[str, float]) -> str:
    return f"{spread['median_ms']:.3f} ({spread['min_ms']:.3f} to {spread['p90_ms']:.3f})"


def summary_markdown(results: Sequence[dict[str, Any]], problems: Sequence[str]) -> str:
    lines = ["# Incident queries on a populated older store", "",
             f"SQLite {sqlite3.sqlite_version}, Python {sys.version.split()[0]}. Times are medians in ms, with the "
             "fastest run and the 90th percentile in brackets; other work on the machine shows in them.", ""]
    for result in results:
        stores = result["stores"]
        lines += [f"## {result['size']} synthetic incidents", "",
                  f"Before: {result['measured_by']['before']}. After: {result['measured_by']['after']}.", "",
                  "| store | schema | incidents | alert rows | indexes on incidents | file bytes |",
                  "|---|---|---|---|---|---|"]
        for variant, label in (("older", "as beta.1 left it"), ("before", "upgraded by the build before"),
                               ("after", "upgraded by this build"),
                               ("from_before", "the build before's, then upgraded by this build")):
            store = stores[variant]
            lines.append(f"| {label} | {store['schema']} | {store['incidents']} | {store['alerts']} | "
                         f"{', '.join(store['indexes'])} | {store['bytes']} |")
        lines += ["", "| upgrade | open ms | each migration's transaction | close (checkpoint) ms |",
                  "|---|---|---|---|"]
        for variant, label in (("before", "beta.1 store by the build before"), ("after", "beta.1 store by this build"),
                               ("from_before", "the build before's store by this build")):
            store = stores[variant]
            each = ", ".join(f"to {m['to']}: {m['ms']:.1f} ms" for m in store["migrations"]) or "none"
            lines.append(f"| {label} | {store['open_ms']:.1f} | {each} | {store['close_ms']:.1f} |")
        if stores["after"]["sizes"] is not None and stores["before"]["sizes"] is not None:
            lines += ["", "| table or index | bytes before | bytes after |", "|---|---|---|"]
            for name in sorted({*stores["before"]["sizes"], *stores["after"]["sizes"]}):
                lines.append(f"| {name} | {stores['before']['sizes'].get(name, '-')} | "
                             f"{stores['after']['sizes'].get(name, '-')} |")
        lines += ["", "| statement that lists incidents | steps before | steps after | sorts before | sorts after |",
                  "|---|---|---|---|---|"]
        for name, statements in result["statements"].items():
            for statement in statements:
                was, now = statement.get("before"), statement.get("after")
                if statement["lists"] and was and now:
                    lines.append(f"| {name}: `{statement['sql'][:90]}` | {was['steps']} | {now['steps']} | "
                                 f"{'yes' if was['sorts'] else 'no'} | {'yes' if now['sorts'] else 'no'} |")
        lines += ["", "| read | never migrated | before | after |", "|---|---|---|---|"]
        for name in READERS:
            lines.append(f"| {name} | {_ms(result['reads']['older'][name])} | {_ms(result['reads']['before'][name])} | "
                         f"{_ms(result['reads']['after'][name])} |")
        lines += ["", "| IncidentService.record | before | after |", "|---|---|---|"]
        for sync, label in (("full", "synchronous=FULL"), ("off", "synchronous=OFF (the work alone)")):
            for kind, what in (("create", "a new incident"), ("join", "an entry that joins one")):
                lines.append(f"| {what}, {label} | {_ms(result['inserts'][sync]['before'][kind])} | "
                             f"{_ms(result['inserts'][sync]['after'][kind])} |")
        cut = ", ".join(f"{limit}: {count['page']}" for limit, count in result["ties_cut"].items())
        cut_later = ", ".join(f"{limit}: {count['later']}" for limit, count in result["ties_cut"].items())
        build_before = result["build_before"]
        said = build_before["asked_to_write_the_upgraded_store"]
        lines += ["", f"Pages of {', '.join(str(limit) for limit in LIMITS)} incidents. Incidents that share the "
                      f"recording time of a page's last one and are left off it, by page size: of the newest "
                      f"incidents, {cut}; of those linked to the most linked incident, {cut_later}.",
                  f"Every page is the expected one: {result['pages']['as_expected']}.",
                  f"Whole documents identical before and after: {result['pages']['documents_identical']}.",
                  f"The build before lists the expected pages from its own store: "
                  f"{build_before['lists_its_own_store_as_expected']}; from the store this build upgraded: "
                  f"{build_before['lists_the_upgraded_store_as_expected']}. Asked to open the upgraded store for "
                  f"writing, it " + ("opened it." if said is None else f"refused: \"{said}\"."), ""]
    still = growing(results)
    if len(results) > 1:
        lines += ["## Statements whose steps grow with the history on the upgraded store", "",
                  "| reader | statement | lists incidents | steps on the smallest | steps on the largest |",
                  "|---|---|---|---|---|"]
        lines += [f"| {item['reader']} | `{item['sql'][:110]}` | {'yes' if item['lists'] else 'no'} | "
                  f"{item['steps'][0]} | {item['steps'][1]} |" for item in still] or ["| none | | | | |"]
        lines.append("")
    lines += ["## Verdict", "", *([f"- {problem}" for problem in problems] or ["Nothing refused."]), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, help="folder for results.json, summary.md and plans.txt")
    parser.add_argument("--sizes", type=int, nargs="+", default=[10_000, 50_000], help="synthetic incidents per store")
    parser.add_argument("--baseline-src", type=Path, help="the src folder of a checkout of the build before the indexes")
    parser.add_argument("--rounds", type=int, default=8, help="alternating rounds of measurement")
    parser.add_argument("--reads", type=int, default=25, help="runs of each reader per round")
    parser.add_argument("--inserts", type=int, default=25, help="new incidents, and joins, per round and sync mode")
    parser.add_argument("--work", type=Path, help="where the stores are written (default: the temporary folder)")
    parser.add_argument("--require", action="store_true", help="exit 1 unless the upgraded store passes (see above)")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker is not None:
        request = json.loads(args.worker)
        print(json.dumps(work(request["command"], Path(request["store"]), as_schema=request["as_schema"],
                              **request["options"])))
        return 0
    if args.work is not None:
        args.work.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="incident-queries-", dir=args.work) as folder:
        for size in sorted(args.sizes):  # one size's stores at a time: they are deleted before the next is written
            results.append(check(size, Path(folder) / str(size), baseline_src=args.baseline_src, rounds=args.rounds,
                                 reads=args.reads, inserts=args.inserts))
            shutil.rmtree(Path(folder) / str(size))
    problems = failures(results)
    summary = summary_markdown(results, problems)
    print(summary)
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
        (args.out / "summary.md").write_text(summary, encoding="utf-8")
        (args.out / "plans.txt").write_text(plans_text(results), encoding="utf-8")
    return 1 if args.require and problems else 0


if __name__ == "__main__":
    sys.exit(main())
