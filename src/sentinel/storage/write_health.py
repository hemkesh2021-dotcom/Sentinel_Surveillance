"""Whether incident records can still be written (beta.2 R6).

The runtime says, in its own status, whether its incident database can be written. Everything here is what the runtime
loop measured itself and holds in memory: nothing is read from the database to say it, so the status keeps saying it
while the database cannot be written, or read.

- **Real outcomes first.** Every write the loop attempts for an incident (an observation's ``record()``, an
  enrichment's ``annotate()``) is reported here as committed or failed. A failure is named by a fixed cause
  (``CAUSES``: read-only, full, permission denied, an input/output error, ...), from SQLite's result or the operating
  system's error number, never by the exception's text. A record() that finds its observation already stored (an
  earlier commit whose return was lost) wrote nothing now, so it proves nothing about writing; an enrichment that
  fails for a reason other than storage (its incident changed meanwhile) is not a write failure either.
- **An idle probe.** A healthy runtime may write nothing for hours, and would learn that its database is read-only or
  its volume full only when an incident needs recording. ``commit_probe`` is one real commit through the writer's own
  connection and transaction path: it rewrites the database header's ``user_version`` with the value it has. That
  appends one page to the write-ahead log and syncs it, exactly as an incident's commit does, and changes no table,
  no row and no schema (the version is the one read inside the same write transaction). It runs on the loop thread
  only when nothing waits to be recorded (a waiting observation's retry is the better evidence) and no write outcome
  is newer than PROBE_IDLE_S; while writes fail it runs every PROBE_FAILING_S, to find the recovery. One probe costs
  what one small commit costs: one log frame (a 4 KiB page and its 24-byte header) and one sync. In the R6 measurement
  on the reference Jetson's NVMe, with other work running, 300 probes took 0.7-0.8 ms at the median, 4.3-4.6 ms at
  the 90th percentile and at most 6.9 ms (Python 3.10 and 3.12). A healthy runtime runs it at most once a minute; the
  log it grows is reused at each checkpoint. The first probe is the first step's, so a runtime started on a database
  it cannot write says so before any event. It waits for another connection's write lock at most
  PROBE_BUSY_TIMEOUT_MS, not the writer's 5 s, so that it never stalls the loop. Its own duration is kept (last and
  longest), since a probe that waits for a lock is itself a finding.
- **What a probe cannot see: headroom.** A one-page commit can succeed on a volume too full for the next incident
  (the log may reuse space it already holds), and on a database at its page limit. ``VolumeHeadroom`` therefore reads
  the volume's free bytes, free file entries (inodes) and read-only flag with one ``statvfs`` at most every
  VOLUME_CHECK_S, the way ``shutil.disk_usage`` reads them (space an unprivileged process may use), and reports them
  low under ``VolumePolicy`` before writes fail. A volume that cannot be read is unknown, never ok.
- **An interruption is measured and kept.** From the first failed write until the next write that commits, no write
  committed: that interval is measured on the monotonic clock of this boot. Its record keeps what is known and what is
  not: the write that committed last before it and the time in between, when nothing was written and so nothing was
  checked (writes may have failed already); the last failed attempt (writes may have worked again at any time after
  it: retries come once a second while observations wait, the probe every PROBE_FAILING_S otherwise); how many
  observations waited past the step that queued them, at a failed attempt or behind one in the wait before its retry,
  and were recorded late (with their own observation times; one stored in its own step is not late); how many
  were lost at the queue's bound (their content is not recorded anywhere) and, beta.2 S9, the span of those lost
  observations' own observation times (the earliest and the latest); how many enrichments were not stored. The
  latest interruption and the run's totals stay in the status until the runtime stops, so a status that reads ok
  again never implies that nothing happened, and every interruption that lost observations stays listed with its own
  count and span (``loss_gaps``), so a later interruption that lost none does not hide it. What waits in memory to be
  written is never counted as lost: it is the runtime's queue (``pending_signals``), said apart. Bounded: one open
  interruption, the latest ended one, at most MAX_LOSS_GAPS lossy ones (and how many older were left out), counters.

The operator's words for all of it (``reasons`` for the status's degraded list, ``page_notes`` for the dashboard) are
built here from the status alone: numbers, times and fixed labels, as of the runtime's last report.

Not thread-safe: the runtime loop's thread reports outcomes, runs the probe and reads the view. Standard library only.
"""

from __future__ import annotations

import errno
import os
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..media.clock import NS_PER_SECOND, Clock
from .database import Database

PROBE_IDLE_S = 60.0  # a healthy runtime probes this long after its latest write outcome
PROBE_FAILING_S = 5.0  # while writes fail and nothing waits to be retried, the probe looks for the recovery this often
VOLUME_CHECK_S = 5.0  # the volume's free space is read at most this often
# The probe's wait for another connection's write lock: an order of magnitude above the longest probe measured here
# (6.9 ms), and about one and a half frames at 15 frames per second, so a held lock costs the loop at most that, once
# per PROBE_FAILING_S. A starting value, not a measured choice.
PROBE_BUSY_TIMEOUT_MS = 100
# Beta.2 S9: the interruptions that lost observations, kept for the status and the dashboard (the most recent; a count
# says how many older ones were left out). Each is a few numbers and times.
MAX_LOSS_GAPS = 8

OBSERVATION, ANNOTATION, PROBE = "observation", "annotation", "probe"
KINDS = (OBSERVATION, ANNOTATION, PROBE)  # what a write was for
UNVERIFIED, OK, FAILING = "unverified", "ok", "failing"
STATES = (UNVERIFIED, OK, FAILING)  # unverified: no write has been attempted in this run yet
LOW, READ_ONLY_VOLUME, UNKNOWN = "low", "read_only", "unknown"
VOLUME_STATES = (OK, LOW, READ_ONLY_VOLUME, UNKNOWN)
SPACE, INODES = "space", "inodes"
LOW_ON = (SPACE, INODES)
READ_ONLY, FULL, PERMISSION, IO_ERROR = "read_only", "full", "permission_denied", "io_error"
LOCKED, CANNOT_OPEN, CORRUPT = "locked", "cannot_open", "corrupt"
DATABASE_ERROR, OS_ERROR, OTHER = "database_error", "os_error", "other"
CAUSES = (READ_ONLY, FULL, PERMISSION, IO_ERROR, LOCKED, CANNOT_OPEN, CORRUPT, DATABASE_ERROR, OS_ERROR, OTHER)
STORAGE_ERRORS = (OSError, sqlite3.Error)  # what unusable storage raises when a database is opened

# SQLite's result code where Python reports it (3.11 and later), else the fixed English text SQLite has for that code.
_RESULT_CODES = (("SQLITE_READONLY", READ_ONLY), ("SQLITE_FULL", FULL), ("SQLITE_IOERR", IO_ERROR),
                 ("SQLITE_BUSY", LOCKED), ("SQLITE_LOCKED", LOCKED), ("SQLITE_CANTOPEN", CANNOT_OPEN),
                 ("SQLITE_PERM", PERMISSION), ("SQLITE_CORRUPT", CORRUPT), ("SQLITE_NOTADB", CORRUPT))
_RESULT_TEXTS = (("readonly database", READ_ONLY), ("database or disk is full", FULL), ("disk i/o error", IO_ERROR),
                 ("is locked", LOCKED), ("unable to open database file", CANNOT_OPEN), ("malformed", CORRUPT),
                 ("not a database", CORRUPT), ("access permission denied", PERMISSION))
_ERROR_NUMBERS = {errno.EROFS: READ_ONLY, errno.EACCES: PERMISSION, errno.EPERM: PERMISSION, errno.ENOSPC: FULL,
                  errno.EDQUOT: FULL, errno.EIO: IO_ERROR}
CAUSE_TEXT = {  # the operator's words for each cause
    READ_ONLY: "the database or its volume refuses writes (read-only)",
    FULL: "the volume or the database is full",
    PERMISSION: "permission to write was denied",
    IO_ERROR: "an input/output error",
    LOCKED: "the database stayed locked",
    CANNOT_OPEN: "a database file could not be opened",
    CORRUPT: "the database file is damaged",
    DATABASE_ERROR: "a database error of no recognised kind",
    OS_ERROR: "a system error of no recognised kind",
    OTHER: "an error that is not a storage error",
}
KIND_TEXT = {OBSERVATION: "a rule observation", ANNOTATION: "a scene annotation", PROBE: "the idle write check"}


def cause_of(exc: BaseException) -> str:
    """Why a write failed, as one of CAUSES. The exception's text never leaves this function: it can hold a path."""
    if isinstance(exc, sqlite3.Error):
        name = getattr(exc, "sqlite_errorname", None)
        if isinstance(name, str):
            return next((cause for code, cause in _RESULT_CODES if name.startswith(code)), DATABASE_ERROR)
        text = str(exc).lower()
        return next((cause for part, cause in _RESULT_TEXTS if part in text), DATABASE_ERROR)
    if isinstance(exc, OSError):
        return _ERROR_NUMBERS.get(exc.errno, OS_ERROR)  # type: ignore[arg-type]
    return OTHER  # not a storage error: a defect, or a record this build cannot store


def is_storage_error(exc: BaseException) -> bool:
    """Whether ``exc`` is about the storage rather than the write: the operating system's error, SQLite's operational
    error (read-only, full, locked, an input/output error), or a damaged file (SQLite's ``DatabaseError`` itself).
    SQLite's other errors (``IntegrityError``, ``ProgrammingError``, ``InterfaceError``, ...) are a defect of that
    write, on storage that may well accept the next one."""
    return isinstance(exc, (OSError, sqlite3.OperationalError)) or type(exc) is sqlite3.DatabaseError


def commit_probe(db: Database, *, busy_timeout_ms: int = PROBE_BUSY_TIMEOUT_MS) -> None:
    """One real commit that changes no stored record and no schema; raises what a write would raise.

    Inside the writer's own transaction (``Database.write``: BEGIN IMMEDIATE ... COMMIT) the header's ``user_version``
    is read and written back. SQLite writes the header page whether or not the value differs, so the commit appends
    one page to the write-ahead log and, with ``synchronous=FULL``, syncs it: the path an incident's commit takes.
    Migrations are the only other writer of that field, and they run before the runtime exists.

    It waits at most ``busy_timeout_ms`` for another connection's write lock, not the writer's 5 s: the check runs on
    the runtime loop's thread, so with the full wait a lock held elsewhere (by a tool that ignores Sentinel's writer
    lock file) stopped frame processing for 5.0 s in every 10.0 s while the check repeated (50 %, measured in the R6
    review on the reference Jetson); with the short wait, 0.10 s in every 5.10 s (2 %). A lock held longer than the
    short wait is reported as it is: locked. A record() still waits the full 5 s (unchanged).
    """
    with db.write(busy_timeout_ms=busy_timeout_ms) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        connection.execute(f"PRAGMA user_version = {int(version)}")


@dataclass(frozen=True)
class VolumePolicy:
    """When the database's volume counts as low. Starting values, not measured choices. The bytes equal the snapshot
    store's absolute floor (``SnapshotPolicy.reserve_min_bytes``), but not its reserve: that is the greater of the
    floor and 10 % of the volume (12.39 GB on the reference Jetson's 116 GB NVMe), so between the two levels snapshots
    are already refused while this volume still reads ok. That is deliberate here, not equal meaning: the database
    itself needs far less (an incident is a few kilobytes, and the write-ahead log is checkpointed at about 4 MB), and
    a database warning at 10 % would read low on a volume with gigabytes to spare. Other writers share the volume at
    rates nobody measured; the level is an owner decision."""

    low_free_bytes: int = 1_000_000_000  # decimal bytes
    low_free_inodes: int = 1_000

    def __post_init__(self) -> None:
        if self.low_free_bytes < 0 or self.low_free_inodes < 0:
            raise ValueError("low_free_bytes and low_free_inodes must be >= 0")


class VolumeHeadroom:
    """Free space, free inodes and the read-only flag of the volume that holds ``directory``, read at most every
    ``interval_s``."""

    def __init__(self, directory: Path, clock: Clock, policy: VolumePolicy | None = None, *,
                 statvfs: Callable[[Path], Any] = os.statvfs, interval_s: float = VOLUME_CHECK_S) -> None:
        if not interval_s >= 0:
            raise ValueError("interval_s must be >= 0")
        self._directory = Path(directory)
        self._clock = clock
        self.policy = policy or VolumePolicy()
        self._statvfs = statvfs
        self._interval_ns = round(interval_s * NS_PER_SECOND)
        self._next_ns = 0
        self._view: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        """The latest reading: numbers, a time and fixed labels. As fresh as ``checked_utc``, never fresher."""
        now = self._clock.monotonic_ns()
        if self._view is None or now >= self._next_ns:
            self._next_ns = now + self._interval_ns
            self._view = self._read()
        return self._view

    def _read(self) -> dict[str, Any]:
        policy = self.policy
        levels = {"low_free_bytes": policy.low_free_bytes, "low_free_inodes": policy.low_free_inodes,
                  "checked_utc": self._clock.utc_now().isoformat()}
        try:
            volume = self._statvfs(self._directory)
        except OSError as exc:  # unknown, never ok: the reason is the class name only
            return {"state": UNKNOWN, "low_on": [], "free_bytes": None, "total_bytes": None, "free_inodes": None,
                    "total_inodes": None, "read_only": None, **levels,
                    "problem": f"statvfs_failed:{type(exc).__name__}"}
        free, total = volume.f_bavail * volume.f_frsize, volume.f_blocks * volume.f_frsize  # as shutil.disk_usage
        counted = volume.f_files > 0  # some file systems count no inodes: then they are not reported, and never low
        free_inodes = volume.f_favail if counted else None
        read_only = bool(volume.f_flag & os.ST_RDONLY)  # mounted read-only: nothing can be written, whatever is free
        low_on = [name for name, low in ((SPACE, free < policy.low_free_bytes),
                                         (INODES, counted and free_inodes < policy.low_free_inodes)) if low]
        return {"state": READ_ONLY_VOLUME if read_only else LOW if low_on else OK, "low_on": low_on,
                "free_bytes": free, "total_bytes": total, "free_inodes": free_inodes,
                "total_inodes": volume.f_files if counted else None, "read_only": read_only, **levels,
                "problem": None}


@dataclass
class _Interruption:
    """The interruption that is open: from its first failed write, until a write commits."""

    began_ns: int
    began_utc: datetime
    first: str  # what the first failed write was for
    last_commit_before_utc: datetime | None  # None: no write had committed in this run before it
    unverified_before_ms: int  # from that commit (or from this run's start) to the first failure: nothing was written
    last_failure_utc: datetime | None = None  # the latest failed attempt: writes may have worked again any time after
    cause: str = OTHER  # the latest failure's
    attempts: int = 0
    lost: int = 0
    annotations_lost: int = 0
    # beta.2 S9: the earliest and the latest observation time of those lost (their own times, as observed)
    lost_first_observed: datetime | None = None
    lost_last_observed: datetime | None = None


def _widen(first: datetime | None, last: datetime | None, observed: datetime | None
           ) -> tuple[datetime | None, datetime | None]:
    if observed is None:
        return first, last
    return (observed if first is None or observed < first else first,
            observed if last is None or observed > last else last)


class RecordingHealth:
    """What the runtime loop measured about writing incident records, and the probe it runs while idle.

    ``probe`` raises when a commit fails (``commit_probe`` on the runtime's database); None: no probe, only the real
    outcomes. ``volume``: the database volume's headroom; None: not read. ``timer``: a monotonic nanosecond counter,
    for the probe's own duration only.
    """

    def __init__(self, clock: Clock, *, probe: Callable[[], None] | None = None, volume: VolumeHeadroom | None = None,
                 idle_s: float = PROBE_IDLE_S, failing_s: float = PROBE_FAILING_S,
                 timer: Callable[[], int] = time.perf_counter_ns) -> None:
        if not idle_s > 0 or not failing_s > 0:
            raise ValueError("idle_s and failing_s must be positive")
        self._clock = clock
        self._probe = probe
        self._volume = volume
        self._timer = timer
        self._idle_ns = round(idle_s * NS_PER_SECOND)
        self._failing_ns = round(failing_s * NS_PER_SECOND)
        self._numbers = {"idle_s": idle_s, "failing_s": failing_s}
        self._started_ns = clock.monotonic_ns()
        self._last_outcome_ns: int | None = None  # the latest committed or failed write, whatever it was for
        self._last_commit: tuple[int, datetime, str] | None = None  # (monotonic ns, UTC, what for)
        self._open: _Interruption | None = None
        self._ended: dict[str, Any] | None = None  # the latest ended interruption, as the status shows it
        self._interruptions = 0
        self._totals = {"interrupted_ms": 0, "recorded_late": 0, "lost": 0, "annotations_lost": 0}
        self._lost_span: tuple[datetime | None, datetime | None] = (None, None)  # the run's, over every loss
        self._loss_gaps: list[dict[str, Any]] = []  # S9: the ended interruptions that lost observations, oldest first
        self._loss_gaps_omitted = 0
        self._delayed = 0  # observations at the head of the runtime's queue delayed by a failed record() or its wait
        self._probes: dict[str, Any] = {"runs": 0, "failures": 0, "last_ms": None, "max_ms": None}

    # ------------------------------------------------------------ real outcomes (the runtime loop's own writes)

    def observation_failed(self, exc: BaseException, *, waiting: int) -> None:
        """``record()`` raised; the ``waiting`` observations (this one, at the head of the queue, and those behind it,
        which could not be attempted) were delayed by a failed write. Each is counted as recorded late once stored.
        One queued later counts if it, too, waits past the step that queued it: at a failed attempt, or held by the
        wait before the retry (``observations_held``). Observed and stored in the same step is not late, even by the
        commit that ends an interruption, and a failed probe delays nothing."""
        self._failed(OBSERVATION, exc)
        self._delayed = waiting

    def observations_held(self, waiting: int) -> None:
        """The runtime did not attempt its ``waiting`` observations in this step, because the wait before the retry of
        a failed ``record()`` holds them. Each was delayed by that failure, as surely as those waiting at the failed
        attempt itself (one queued during the wait is never attempted before the retry that may end the interruption):
        each is counted as recorded late once stored. The delayed ones are always the head of the queue, so a count
        is enough."""
        self._delayed = max(self._delayed, waiting)

    def observation_lost(self, observed_utc: datetime | None = None) -> None:
        """A new observation was dropped at the queue's bound: nothing of it is recorded but this count and, beta.2 S9,
        its own observation time (``observed_utc``), which widens the span of the lost ones."""
        self._lost_span = _widen(*self._lost_span, observed_utc)
        if self._open is not None:
            self._open.lost += 1
            self._open.lost_first_observed, self._open.lost_last_observed = _widen(
                self._open.lost_first_observed, self._open.lost_last_observed, observed_utc)
        else:  # the queue is full only while records fail; kept for the count's sake
            self._totals["lost"] += 1

    def observation_acknowledged(self, *, stored: bool) -> None:
        """``record()`` returned. ``stored`` is false for a duplicate (stored by an earlier attempt whose return was
        lost): nothing was written now, so it says nothing about whether the database can be written."""
        if stored:
            self._committed(OBSERVATION)
        if self._delayed:
            self._delayed -= 1
            if stored and self._ended is not None:  # it waited through the interruption that ended last
                self._ended["recorded_late"] += 1
                self._totals["recorded_late"] += 1

    def annotation_stored(self) -> None:
        self._committed(ANNOTATION)

    def annotation_failed(self, exc: BaseException) -> None:
        """``annotate()`` raised. Enrichment is not retried, so this one is not stored. Only a storage error
        (``is_storage_error``) says anything about writing: an incident that changed during the transaction
        (``RevisionConflict``) or a defect (a broken constraint, a closed connection) is counted by the runtime as a
        failed annotation, not as a database that refuses writes."""
        if not is_storage_error(exc):
            return
        self._failed(ANNOTATION, exc)
        assert self._open is not None
        self._open.annotations_lost += 1

    # ------------------------------------------------------------ the idle probe

    def probe_if_due(self, *, waiting: int) -> bool:
        """Run the probe when it is due; True if it ran. Never while observations wait: their retries are writes."""
        if self._probe is None or waiting:
            return False
        now = self._clock.monotonic_ns()
        if self._last_outcome_ns is not None:
            if now < self._last_outcome_ns + (self._failing_ns if self._open is not None else self._idle_ns):
                return False
        self._probes["runs"] += 1
        started = self._timer()
        try:
            self._probe()
        except Exception as exc:  # noqa: BLE001 - whatever a write would raise; the cause is a fixed label
            self._timed(started)
            self._probes["failures"] += 1
            self._failed(PROBE, exc)
        else:
            self._timed(started)
            self._committed(PROBE)
        return True

    def _timed(self, started: int) -> None:
        ms = round((self._timer() - started) / 1e6, 3)
        self._probes["last_ms"] = ms
        self._probes["max_ms"] = ms if self._probes["max_ms"] is None else max(self._probes["max_ms"], ms)

    # ------------------------------------------------------------ the status

    def volume_view(self) -> dict[str, Any] | None:
        return self._volume.view() if self._volume is not None else None

    def view(self) -> dict[str, Any]:
        """``recording`` and ``volume`` for the status: numbers, times and fixed labels only. Durations are monotonic,
        up to this call for an open interruption; times are UTC, for display."""
        now = self._clock.monotonic_ns()
        last, current = self._last_commit, self._open
        volume = self.volume_view()
        return {
            "recording": {
                "state": FAILING if current is not None else OK if last is not None else UNVERIFIED,
                "last_commit_utc": None if last is None else last[1].isoformat(),
                "last_commit_kind": None if last is None else last[2],
                "probe": None if self._probe is None else {**self._numbers, **self._probes},
                "failing": None if current is None else {
                    "since_utc": current.began_utc.isoformat(), "for_ms": _ms(now - current.began_ns),
                    "cause": current.cause, "first": current.first, "attempts": current.attempts,
                    "last_failure_utc": _iso(current.last_failure_utc),
                    "last_commit_before_utc": _iso(current.last_commit_before_utc),
                    "unverified_before_ms": current.unverified_before_ms,
                    "lost": current.lost, "annotations_lost": current.annotations_lost,
                    "lost_first_observed_utc": _iso(current.lost_first_observed),
                    "lost_last_observed_utc": _iso(current.lost_last_observed)},
                "interruptions": self._interruptions,
                "last_interruption": None if self._ended is None else dict(self._ended),
                "loss_gaps": [dict(gap) for gap in self._loss_gaps],
                "loss_gaps_omitted": self._loss_gaps_omitted,
                "totals": {**self._totals, "lost_first_observed_utc": _iso(self._lost_span[0]),
                           "lost_last_observed_utc": _iso(self._lost_span[1])},
            },
            "volume": None if volume is None else {**volume, "low_on": list(volume["low_on"])},
        }

    # ------------------------------------------------------------ internals

    def _failed(self, kind: str, exc: BaseException) -> None:
        now = self._clock.monotonic_ns()
        if self._open is None:
            last = self._last_commit
            self._open = _Interruption(
                began_ns=now, began_utc=self._clock.utc_now(), first=kind,
                last_commit_before_utc=None if last is None else last[1],
                unverified_before_ms=_ms(now - (self._started_ns if last is None else last[0])))
        self._open.attempts += 1
        self._open.cause = cause_of(exc)
        self._open.last_failure_utc = self._clock.utc_now()
        self._last_outcome_ns = now

    def _committed(self, kind: str) -> None:
        now, utc = self._clock.monotonic_ns(), self._clock.utc_now()
        ended = self._open
        if ended is not None:  # the first write that committed since the first failure: the interruption's end
            self._open = None
            self._interruptions += 1
            self._ended = {
                "began_utc": ended.began_utc.isoformat(), "resumed_utc": utc.isoformat(),
                "interrupted_ms": _ms(now - ended.began_ns), "cause": ended.cause, "first": ended.first,
                "resumed_by": kind, "attempts": ended.attempts, "last_failure_utc": _iso(ended.last_failure_utc),
                "last_commit_before_utc": _iso(ended.last_commit_before_utc),
                "unverified_before_ms": ended.unverified_before_ms,
                "recorded_late": 0, "lost": ended.lost, "annotations_lost": ended.annotations_lost,
                "lost_first_observed_utc": _iso(ended.lost_first_observed),
                "lost_last_observed_utc": _iso(ended.lost_last_observed)}
            if ended.lost:  # S9: kept listed, whatever later interruptions do (bounded)
                self._loss_gaps.append(loss_gap(self._ended))
                if len(self._loss_gaps) > MAX_LOSS_GAPS:
                    del self._loss_gaps[0]
                    self._loss_gaps_omitted += 1
            self._totals["interrupted_ms"] += self._ended["interrupted_ms"]
            self._totals["lost"] += ended.lost
            self._totals["annotations_lost"] += ended.annotations_lost
        self._last_commit = (now, utc, kind)
        self._last_outcome_ns = now


def loss_gap(interruption: Mapping[str, Any]) -> dict[str, Any]:
    """Beta.2 S9: an interruption that lost observations, as the status lists it: when writes failed (from its first
    failed write to the write that ended it; None while it is still open), how many were lost and the span of their
    own observation times."""
    return {"began_utc": interruption.get("began_utc") or interruption.get("since_utc"),
            "resumed_utc": interruption.get("resumed_utc"), "lost": interruption["lost"],
            "lost_first_observed_utc": interruption["lost_first_observed_utc"],
            "lost_last_observed_utc": interruption["lost_last_observed_utc"]}


def _ms(ns: int) -> int:
    return ns // 1_000_000


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def monitor(database: Database, clock: Clock, *, policy: VolumePolicy | None = None,
            statvfs: Callable[[Path], Any] = os.statvfs) -> RecordingHealth:
    """What ``sentinel run`` gives its runtime: the probe on its own database, and the headroom of that database's
    volume."""
    return RecordingHealth(clock, probe=lambda: commit_probe(database),
                           volume=VolumeHeadroom(database.path.parent, clock, policy, statvfs=statvfs))


# ---------------------------------------------------------------- the operator's words


def problem(view: Mapping[str, Any]) -> str | None:
    """A short fixed label for the incidents component's line, from ``RecordingHealth.view()``, or None."""
    failing = (view.get("recording") or {}).get("failing")
    if failing:
        return f"recording_failing:{failing['cause']}"
    volume = view.get("volume")
    if volume is None or volume["state"] == OK:
        return None
    if volume["state"] == LOW:
        return "volume_low:" + "+".join(volume["low_on"])
    return "volume_read_only" if volume["state"] == READ_ONLY_VOLUME else volume["problem"]


def degraded(view: Mapping[str, Any]) -> bool:
    """Whether the incidents component reads degraded on this account: writes fail, or the volume is not ok."""
    volume = view.get("volume")
    return bool((view.get("recording") or {}).get("failing")) or (volume is not None and volume["state"] != OK)


def reasons(incidents: Mapping[str, Any]) -> list[str]:
    """Why incident recording is not fully working, from the status's ``incidents`` component: short fixed phrases
    with their numbers (empty when it is, and for a status of a build without these fields)."""
    found = []
    failing = (incidents.get("recording") or {}).get("failing")
    if failing:
        found.append(f"incident records cannot be written: {failing['attempts']} write attempt(s) failed over "
                     f"{failing['for_ms'] / 1000:.1f} s ({failing['cause']})")
    volume = incidents.get("volume") or {}
    if volume.get("state") == READ_ONLY_VOLUME:
        found.append("incident database volume mounted read-only")
    elif volume.get("state") == LOW:
        if SPACE in volume["low_on"]:
            found.append(f"incident database volume low on space: {volume['free_bytes']} bytes free "
                         f"(warning below {volume['low_free_bytes']})")
        if INODES in volume["low_on"]:
            found.append(f"incident database volume low on inodes: {volume['free_inodes']} free "
                         f"(warning below {volume['low_free_inodes']})")
    elif volume.get("state") == UNKNOWN:
        found.append(f"incident database volume: free space could not be read ({volume['problem']})")
    return found


def page_notes(incidents: Mapping[str, Any]) -> list[tuple[str, str]]:
    """What the dashboard's incidents panel says about recording, as (``warn`` or ``note``, text), from the status's
    ``incidents`` component only (so it is said while the database cannot be read). Each is as of the runtime's last
    report; an interval without records is never presented as an interval in which nothing happened."""
    recording, volume = incidents.get("recording"), incidents.get("volume")
    if not isinstance(recording, Mapping):
        return []  # a build without these fields
    notes: list[tuple[str, str]] = []
    failing, ended, totals = recording.get("failing"), recording.get("last_interruption"), recording.get("totals") or {}
    if failing:
        waiting, probe = incidents.get("pending_signals") or 0, recording.get("probe")
        queue = incidents.get("queue")
        if waiting and isinstance(queue, Mapping):  # beta.2 S9, with a queue file: said by where each one waits
            durable, memory = queue.get("waiting_durable") or 0, queue.get("waiting_memory_only") or 0
            retried = (f"{waiting} rule observation(s) wait to be written and are retried once a second: {durable} "
                       "are committed to the queue file beside the incident database and are recorded at the next "
                       f"start if the process stops; {memory} wait in memory only and are lost if the process stops "
                       "before they are written; ")
        elif waiting:  # beta.2 S9: waiting is not lost, and the two are said apart
            retried = (f"{waiting} rule observation(s) wait in memory, not yet written: they are retried once a second "
                       "and are lost if the process stops before they are written; ")
        elif probe:
            retried = (f"No rule observation waits to be recorded; the write check repeats every "
                       f"{probe['failing_s']:g} s to find when writes work again; ")
        else:
            retried = ("No rule observation waits to be recorded, so whether writes work again is known only at the "
                       "next write; ")
        notes.append(("warn", (
            f"At the runtime's last report, incident records could not be written: {failing['attempts']} write "
            f"attempt(s) failed, the first at {_clock(failing['since_utc'])}, {_seconds(failing['for_ms'])} before "
            f"that report; the latest because {CAUSE_TEXT.get(failing['cause'], failing['cause'])}. " + retried
            + (f"{failing['lost']} further rule observation(s) found the queue full and were dropped: they are not "
               f"recorded anywhere{_observed(failing)}; " if failing["lost"] else "")
            + (f"{failing['annotations_lost']} scene annotation(s) were not stored; " if failing["annotations_lost"]
               else "")
            + _before(failing["last_commit_before_utc"], failing["unverified_before_ms"], failing["since_utc"]))))
    elif ended:
        notes.append(("note" if not ended["lost"] else "warn", (
            f"Recording resumed at {_clock(ended['resumed_utc'])} ({KIND_TEXT.get(ended['resumed_by'], '')} "
            f"committed), {_seconds(ended['interrupted_ms'])} after the first failed write at "
            f"{_clock(ended['began_utc'])} ({ended['attempts']} failed attempt(s), the last at "
            f"{_clock(ended['last_failure_utc'])}, so writes may have worked again at any time after that; "
            f"{CAUSE_TEXT.get(ended['cause'], ended['cause'])}). In that interval {ended['recorded_late']} rule "
            f"observation(s) waited and were recorded late, with their own observation times; {ended['lost']} were "
            f"lost and are not recorded anywhere{_observed(ended)}; {ended['annotations_lost']} scene annotation(s) "
            "were not stored. "
            + _capital(_before(ended["last_commit_before_utc"], ended["unverified_before_ms"], ended["began_utc"]))
            + " A time without records is not a time in which nothing happened.")))
    gaps, omitted = recording.get("loss_gaps") or [], recording.get("loss_gaps_omitted") or 0
    if gaps:  # beta.2 S9: every interruption that lost observations, kept for the rest of the run
        listed = "; ".join(f"writes failing from {_clock(gap['began_utc'])} to {_clock(gap['resumed_utc'])}: "
                           f"{gap['lost']} lost{_observed(gap, ', observed from')}" for gap in gaps)
        notes.append(("warn", (
            f"Rule observations lost in this run, not recorded anywhere (the queue was full while incident records "
            f"could not be written): {listed}"
            + (f"; and {omitted} earlier interruption(s) not listed here" if omitted else "")
            + ". Each lost observation is an entry or an exit; which visits they belonged to is not known from these "
              "counts.")))
    if (recording.get("interruptions") or 0) > 1:
        notes.append(("note", (
            f"In this run, {recording['interruptions']} interruptions of recording ended, "
            f"{_seconds(totals.get('interrupted_ms') or 0)} in all: {totals.get('recorded_late') or 0} observation(s) "
            f"recorded late, {totals.get('lost') or 0} lost, {totals.get('annotations_lost') or 0} annotation(s) not "
            "stored.")))
    if not failing:
        if recording.get("state") == OK:
            probe = recording.get("probe")
            notes.append(("note", (
                f"The last write to the incident database that committed was at {_clock(recording['last_commit_utc'])}"
                f" ({KIND_TEXT.get(recording['last_commit_kind'], '')})"
                + (f"; while nothing is recorded, a one-page write check repeats every {probe['idle_s']:g} s." if probe
                   else "."))))
        elif recording.get("state") == UNVERIFIED:
            notes.append(("note", "No write to the incident database has been attempted in this run yet: whether it "
                                  "accepts writes is known only after the first one."))
    if isinstance(volume, Mapping):
        notes.append(_volume_note(volume))
    return notes


def _observed(record: Mapping[str, Any], words: str = " (observed from") -> str:
    """Beta.2 S9: the span of the lost observations' own times, as " (observed from A to B)", or nothing."""
    first, last = record.get("lost_first_observed_utc"), record.get("lost_last_observed_utc")
    if not first or not last:
        return ""
    return f"{words} {_clock(first)} to {_clock(last)}" + (")" if words.startswith(" (") else "")


def _before(last_commit_utc: str | None, unverified_ms: int, since_utc: str) -> str:
    if last_commit_utc is None:
        return (f"no write had committed in this run before {_clock(since_utc)}, so for the "
                f"{_seconds(unverified_ms)} from the start until then it is not known whether writes would have "
                "failed.")
    return (f"the last write that committed before it was at {_clock(last_commit_utc)}; nothing was written in the "
            f"{_seconds(unverified_ms)} between, so whether writes already failed then is not known.")


def _capital(clause: str) -> str:
    return clause[:1].upper() + clause[1:]


def _volume_note(volume: Mapping[str, Any]) -> tuple[str, str]:
    state, checked = volume.get("state"), _clock(volume.get("checked_utc"))
    if state == UNKNOWN:
        return "warn", f"The free space of the incident database's volume could not be read at {checked}."
    if state == READ_ONLY_VOLUME:
        return "warn", (f"The incident database's volume was read-only when last read, at {checked}: no incident "
                        "record can be written to it while it stays so.")
    space = (f"{_bytes(volume['free_bytes'])} free of {_bytes(volume['total_bytes'])}"
             + (f", {volume['free_inodes']} free file entries" if volume.get("free_inodes") is not None else ""))
    if state == LOW:
        return "warn", (f"The incident database's volume is low: {space} at {checked} (warning below "
                        f"{_bytes(volume['low_free_bytes'])} or {volume['low_free_inodes']} file entries). Incident "
                        "writes fail once it is full.")
    return "note", (f"The incident database's volume had {space} at {checked} (warning below "
                    f"{_bytes(volume['low_free_bytes'])}).")


def _clock(stamp: object) -> str:
    """A stored UTC time as HH:MM:SS.mmm UTC (the page's own form), or "an unknown time"."""
    try:
        when = datetime.fromisoformat(str(stamp))
    except ValueError:
        return "an unknown time"
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.strftime("%H:%M:%S") + f".{when.microsecond // 1000:03d} UTC"


def _seconds(ms: int) -> str:
    return f"{ms / 1000:.1f} s"


def _bytes(value: int | None) -> str:
    if value is None:
        return "an unknown amount"
    for size, unit in ((10**9, "GB"), (10**6, "MB"), (10**3, "kB")):
        if value >= size:
            return f"{value / size:.2f} {unit}"
    return f"{value} bytes"
