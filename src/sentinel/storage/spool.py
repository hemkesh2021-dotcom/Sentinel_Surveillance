"""The durable queue of rule observations waiting to be recorded (beta.2 S9; Option A of
docs/S9_R5_STORAGE_OPTIONS.md: one small SQLite file per launch, beside that launch's incident database).

A rule observation is committed here before its record is attempted, and removed only once the incident database
holds it (``IncidentService.record`` returned: stored now, or found stored by an earlier attempt and the same). So an
observation that waited while the incident database could not be written, or when the process stopped abruptly, is
still here at the next start, in the order it arrived, and is recorded then into the same run's database.

What a row holds, and nothing else: the observation's stable ID, the run it belongs to (its records folder), its
own source time (UTC, boot and monotonic time), its arrival number, and the ``IncidentSignal`` as JSON, which is what
``record()`` takes. No picture, no frame, no face data, no credential, no address and no chat text is ever written
here: a signal carries none (identifiers, times, numbers and the rule's own sentence).

- **One owner.** The process that holds the incident database's writer lock (``storage.database``) is the only one
  that opens the queue beside it: the runtime of that run, or a later start that recovers it (``incidents.recovery``).
  One connection, used from that process's loop thread only. Not thread-safe.
- **The project's SQLite settings.** WAL, ``synchronous=FULL`` (a committed row survives a power cut), foreign keys
  on, a short busy timeout (only a foreign tool can hold this file: the loop never waits long for it).
- **Arrival order is the owner's number.** ``put`` takes the arrival number the owner assigns (strictly increasing
  over the queue's life; ``last_seq`` continues it after a restart). Rows are read back in that order, so a drain
  can never overtake.
- **A reused ID.** An ID that is already queued with the same content is the same observation: nothing is added
  (``IDENTICAL``). With different content it is refused (``CONFLICT``): the queued one stays as it is.
- **Bounded on disk.** Three bounds, because none of them implies another (measured: fix9 of the validation record):
  the data pages (``data_limit_bytes``, SQLite's own ``max_page_count``: an insert beyond it fails, nothing is
  evicted); the write-ahead log (``log_limit_bytes``): a reader that keeps the file open stops the log from being
  reused, and every commit then makes it longer, so while it is over its bound and cannot be reset nothing more is
  written here; and the volume: while its free space is below the snapshot store's reserve (the greater of 1 GB
  and 10 % of the volume) the queue takes no backlog: a new row only while fewer than RESERVE_WORKING_ROWS wait (its
  working size, about 0.3 MB of files with its log, which a running launch has anyway), and none on a read-only
  volume. Emptied pages are given back (``auto_vacuum=INCREMENTAL``), and a queue that is empty at a clean close
  leaves no file: a launch that never lost a write leaves nothing of this behind.
- **Refusals change nothing already queued.** ``put`` raises ``SpoolRefused`` with a fixed reason and the caller
  falls back to its bounded memory. After a failure the file is not tried again for ``retry_s``.
- **What is owed is kept until a write commits it.** A removal (or the mark of a kept row) whose write failed, or
  was not attempted while the log was over its bound, is remembered in memory and made with the next write here; it
  is forgotten only once that write committed. A restart finds such a row and its record, the same observation.
- **A row this build cannot read is not judged.** Its text does not match its digest, or is not a signal this build
  reads (another build may have written it): it is set aside for this process, counted, and the file is not
  changed, so a build that can read it still finds it waiting.
- **Tied to its database, not only to its folder.** The queue keeps the ID of one observation its database holds
  (``witness``). A database that does not hold it is another one (deleted and made again, or replaced): the queue
  is not replayed into it.
- **Never repaired, never overwritten, judged read only.** A file at the queue's place is examined through a
  read-only connection first (``examine``). One that is not this queue's, is damaged, was written by another
  format, belongs to another run or was filled for another database is never opened for writing: it, and its log,
  stay byte for byte (``SpoolUnusable``, with a fixed label). A file that holds nothing at all is no one's data.

Standard library only.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from ..incidents.signals import IncidentSignal
from ..media.clock import NS_PER_SECOND, Clock
from .write_health import FULL, cause_of

SPOOL_NAME = "observation-spool.db"
APPLICATION_ID = 0x53395351  # "S9SQ": marks the file as this queue's, whatever its name
FORMAT = 1
PAGE_BYTES = 4096
BUSY_TIMEOUT_MS = 100  # as the idle write check's: only a foreign tool can hold this file
WAL_AUTOCHECKPOINT_PAGES = 64  # the log is folded back every ~256 KiB of frames (the incident database: 1,000 pages)
JOURNAL_SIZE_LIMIT_BYTES = 1024 * 1024  # a log that grew is cut back to this once it can be reset
MAX_SIGNAL_CHARS = 16384  # an IncidentSignal as JSON: its payload is at most 8,192 characters, the rest is short
VOLUME_CHECK_S = 5.0
VACUUM_ABOVE_PAGES = 16  # an emptied queue gives its pages back once it is larger than this
RESERVE_WORKING_ROWS = 16  # below the volume's reserve the queue holds at most this many waiting rows: no backlog
VOLUME_OK, VOLUME_LOW, VOLUME_READ_ONLY = "ok", "low", "read_only"

PENDING, HELD = "pending", "held"
# why a row is kept but not replayed (fixed labels)
CONFLICT_WITH_STORE = "recorded_with_other_content"  # the incident database holds this ID with different content
DAMAGED = "row_not_readable"  # its text does not match its digest, or is not a signal this build reads
# why a put was refused (fixed labels; "unavailable:<cause>" carries write_health's cause)
REFUSED_FULL, REFUSED_LOG, REFUSED_RESERVE = "queue_full", "log_held_by_a_reader", "volume_at_reserve"
REFUSED_READ_ONLY, REFUSED_WAIT = "volume_read_only", "waiting_to_retry"
BOUNDS = (REFUSED_FULL, REFUSED_LOG, REFUSED_RESERVE, REFUSED_READ_ONLY)  # refusals by a bound, not by a failure
CHECK_S = 5.0  # how often the file's own small write check runs while something is owed or in doubt
# why a file is not used (fixed labels)
NOT_A_FILE, NOT_THIS_QUEUE, OTHER_FORMAT, DAMAGED_FILE, OTHER_RUN, OTHER_STORE = (
    "not_a_plain_file", "not_an_observation_queue", "written_by_another_format", "damaged", "belongs_to_another_run",
    "filled_for_another_database")


# the operator's words for each label (the dashboard's and the launcher's)
REASON_TEXT = {
    REFUSED_FULL: "it has reached its size limit",
    REFUSED_LOG: "another program keeps the queue file open, so its log cannot be reused and has reached its limit",
    REFUSED_RESERVE: "the volume's free space is within the reserve kept for snapshots: the queue takes no backlog "
                     "there",
    REFUSED_READ_ONLY: "the volume is read-only",
    REFUSED_WAIT: "its last write failed; it is tried again within a second",
    NOT_A_FILE: "what is at its place is not a plain file",
    NOT_THIS_QUEUE: "the file at its place is not an observation queue",
    OTHER_FORMAT: "the file at its place was written by another Sentinel version",
    DAMAGED_FILE: "the file at its place is damaged",
    OTHER_RUN: "the file at its place belongs to another run",
    OTHER_STORE: "the file at its place was filled for another incident database (this one does not hold what that "
                 "one recorded)",
    CONFLICT_WITH_STORE: "its ID is already recorded with other content",
    DAMAGED: "its row could not be read",
}


def reason_text(label: str | None) -> str:
    """A label in words; ``unavailable:<cause>`` by write_health's cause."""
    if label is None:
        return "no reason given"
    if label.startswith("unavailable:"):
        from .write_health import CAUSE_TEXT  # the causes' words

        cause = label.partition(":")[2]
        return f"it could not be written or opened: {CAUSE_TEXT.get(cause, cause)}"
    return REASON_TEXT.get(label, label)


def page_notes(queue: Mapping[str, Any] | None, pending_limit: int | None = None) -> list[tuple[str, str]]:
    """What the dashboard says about this run's own queue, as (``warn`` or ``note``, text), from the status's
    ``incidents.queue`` alone. Nothing here claims more than a commit proves: an observation the queue did not take
    is in memory only, and on a volume that refuses writes nothing is protected."""
    if not isinstance(queue, Mapping):
        return []
    notes: list[tuple[str, str]] = []
    limit = f" (at most {pending_limit})" if pending_limit else ""
    memory = queue.get("waiting_memory_only") or 0
    if queue.get("state") == "unavailable":
        notes.append(("warn", (
            f"This run has no queue file for waiting rule observations: {reason_text(queue.get('problem'))}. That "
            f"file was left exactly as it is. Observations that wait are held in memory only{limit} and are lost if "
            "the process stops before they are written.")))
    elif queue.get("state") == "refusing":
        notes.append(("warn", (
            f"The queue file is not taking new rule observations: {reason_text(queue.get('problem'))}. What it "
            f"already holds is kept. Until it takes them again, new ones wait in memory only{limit} and are lost if "
            "the process stops before they are written, or when memory's slots are full.")))
    if memory and queue.get("state") == "accepting":
        notes.append(("warn", (
            f"{memory} waiting rule observation(s) are in memory only (the queue file did not take them when they "
            "arrived): they are lost if the process stops before they are written or committed to the queue.")))
    found, replayed = queue.get("found_at_start") or 0, queue.get("replayed") or 0
    if found:
        notes.append(("note", (
            f"At this start, {found} rule observation(s) were waiting in this run's queue file from before the "
            f"process last stopped; {replayed} of them have been taken up and recorded since, in the order they "
            "arrived and with their own observation times, without a snapshot or a scene enrichment (their frames "
            "are gone).")))
    if queue.get("held"):
        notes.append(("warn", (
            f"{queue['held']} queued rule observation(s) are kept in the queue file and are not recorded: an ID "
            "that is already recorded with other content, or a row that could not be read. They are never replayed "
            "by this build; the file keeps them.")))
    if queue.get("conflicting") or queue.get("repeated"):
        notes.append(("note", (
            f"In this run {queue.get('repeated') or 0} arriving observation(s) were already waiting under the same "
            f"ID with the same content (nothing was added), and {queue.get('conflicting') or 0} carried an ID that "
            "is waiting or recorded with other content (refused, not recorded).")))
    durable = queue.get("waiting_durable") or 0
    if durable and queue.get("data_bytes") is not None:
        notes.append(("note", (
            f"The queue file holds {durable} waiting observation(s): {queue['data_bytes']} bytes of data (limit "
            f"{queue.get('data_limit_bytes')}) and a log of {queue.get('log_bytes')} bytes (limit "
            f"{queue.get('log_limit_bytes')}).")))
    return notes


class SpoolRefused(Exception):
    """The queue did not take the observation; ``reason`` is a fixed label. Nothing already queued changed."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SpoolUnusable(Exception):
    """The file at the queue's place cannot be used as this run's queue and was left as it is; ``label`` says why
    (a fixed label, or ``unavailable:<cause>``), never a path or an exception's text."""

    def __init__(self, label: str) -> None:
        super().__init__(label)
        self.label = label


class PutOutcome(str, Enum):
    QUEUED = "queued"
    IDENTICAL = "identical"  # this ID is already queued with the same content: nothing was added
    CONFLICT = "conflict"  # this ID is already queued with other content: refused, the queued one is unchanged


@dataclass(frozen=True)
class SpoolPolicy:
    """The queue's bounds. ``data_limit_bytes`` is the maintainer's PROVISIONAL test limit (16 MiB of data pages);
    ``log_limit_bytes`` and the reserve are starting values set from the measurements of this batch, not decisions."""

    data_limit_bytes: int = 16 * 1024 * 1024
    log_limit_bytes: int = 4 * 1024 * 1024
    reserve_min_bytes: int = 1_000_000_000  # as the snapshot store's reserve: the greater of this ...
    reserve_fraction: float = 0.10  # ... and this share of the volume
    retry_s: float = 1.0

    def __post_init__(self) -> None:
        if self.data_limit_bytes < 16 * PAGE_BYTES or self.log_limit_bytes < 0:
            raise ValueError("data_limit_bytes must hold at least 16 pages and log_limit_bytes must be >= 0")
        if self.reserve_min_bytes < 0 or not 0 <= self.reserve_fraction <= 0.5 or not self.retry_s >= 0:
            raise ValueError("reserve_min_bytes and retry_s must be >= 0 and reserve_fraction within [0, 0.5]")

    @property
    def max_pages(self) -> int:
        return self.data_limit_bytes // PAGE_BYTES


@dataclass(frozen=True)
class Queued:
    """One waiting observation, as read back: its arrival number and its signal."""

    seq: int
    signal: IncidentSignal


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_of(data_dir: Path) -> str:
    """The run a queue in ``data_dir`` belongs to: its records folder and the data directory in it, by name (the
    launcher's ``obs-<UTC>/db``). A queue found anywhere else is another run's, and is never replayed there."""
    resolved = Path(data_dir).resolve()
    return f"{resolved.parent.name}/{resolved.name}"


_SCHEMA = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID",
    f"""CREATE TABLE pending (
        seq INTEGER PRIMARY KEY,
        observation_id TEXT NOT NULL UNIQUE,
        run TEXT NOT NULL,
        observed_utc TEXT NOT NULL,
        boot_id TEXT NOT NULL,
        observed_mono_ns INTEGER NOT NULL,
        queued_utc TEXT NOT NULL,
        digest TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT '{PENDING}' CHECK (state IN ('{PENDING}', '{HELD}')),
        problem TEXT,
        signal TEXT NOT NULL CHECK (length(signal) <= {MAX_SIGNAL_CHARS})
    )""",
)


class ObservationSpool:
    def __init__(self, path: Path, connection: sqlite3.Connection, clock: Clock, policy: SpoolPolicy, run: str,
                 statvfs: Callable[[Path], Any]) -> None:
        self.path = path
        self.run = run
        self.policy = policy
        self._c = connection
        self._clock = clock
        self._statvfs = statvfs
        self._pending = connection.execute(f"SELECT count(*) FROM pending WHERE state = '{PENDING}'").fetchone()[0]
        self._held = connection.execute(f"SELECT count(*) FROM pending WHERE state = '{HELD}'").fetchone()[0]
        self.last_seq: int = connection.execute("SELECT coalesce(max(seq), 0) FROM pending").fetchone()[0]
        self.found_at_open = self._pending  # rows an earlier process of this run left: recorded first, in order
        # What is owed to the file, kept until a write commits it: removals of recorded rows, marks of kept rows, and
        # (once per process) the witness, an observation the database is known to hold
        self._deferred: set[int] = set()
        self._owed_holds: dict[int, str] = {}
        self._owed_witness: str | None = None
        self._witnessed = False
        self._set_aside: dict[int, str] = {}  # rows this build cannot read: in memory only, the file unchanged
        self._full = False
        self._problem: str | None = None  # why the latest write was refused or failed; None once one committed
        self._retry_at_ns = 0
        self._log_retry_at_ns = 0
        self._check_at_ns = 0
        self._volume_at_ns = 0
        self._volume = VOLUME_OK
        self._counts = {"queued": 0, "acknowledged": 0, "refused": 0}  # this process's own, for the status
        self._closed = False

    # ------------------------------------------------------------ opening

    @classmethod
    def examine(cls, path: str | os.PathLike[str], run: str,
                store_holds: Callable[[str], bool] | None = None) -> str | None:
        """Judge the file at ``path`` without changing it, its log, or anything beside it: None when it is ``run``'s
        usable queue, else why not (a fixed label, or ``unavailable:<cause>``). ``FileNotFoundError``: nothing is
        there (no file, or a file that holds nothing at all). ``store_holds``: whether the incident database holds
        an observation ID; with it, a queue whose witness that database does not hold is another database's."""
        path = Path(path)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            raise
        except OSError as exc:
            return f"unavailable:{cause_of(exc)}"
        if not stat.S_ISREG(info.st_mode):  # a link or anything else in its place is never followed
            return NOT_A_FILE
        if info.st_size == 0:
            raise FileNotFoundError(path)
        # read only: through the log when one is there (a run that stopped abruptly), and otherwise as a file that
        # cannot change, which creates nothing beside it
        logged = os.path.exists(f"{path}-wal")
        try:
            connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro" + ("" if logged else "&immutable=1"),
                                         uri=True, isolation_level=None)
        except (sqlite3.Error, OSError) as exc:
            return f"unavailable:{cause_of(exc)}"
        blank = False
        try:
            connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            blank = cls._blank(connection)
            if not blank:
                cls._verify(connection, run)
                witness = connection.execute("SELECT value FROM meta WHERE key = 'witness'").fetchone()
                if witness is not None and store_holds is not None and not store_holds(witness[0]):
                    return OTHER_STORE
        except SpoolUnusable as exc:
            return exc.label
        except sqlite3.DatabaseError as exc:
            return DAMAGED_FILE if type(exc) is sqlite3.DatabaseError else f"unavailable:{cause_of(exc)}"
        except OSError as exc:
            return f"unavailable:{cause_of(exc)}"
        finally:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        if blank:
            raise FileNotFoundError(path)
        return None

    @classmethod
    def open(cls, path: str | os.PathLike[str], *, run: str, clock: Clock, policy: SpoolPolicy | None = None,
             parameters: Mapping[str, str] | None = None, create: bool = True,
             statvfs: Callable[[Path], Any] = os.statvfs,
             store_holds: Callable[[str], bool] | None = None) -> ObservationSpool:
        """Open ``run``'s queue at ``path`` (the caller holds the incident database's writer lock). ``create``: make
        it when nothing is there (0600; a file that holds nothing at all becomes it); otherwise
        ``FileNotFoundError``. ``parameters``: what the owner records about itself (``set_parameters``).
        ``store_holds``: see ``examine``. Raises ``SpoolUnusable`` for a file that is not this run's usable queue:
        it was judged read only and is left exactly as it was."""
        path = Path(path)
        policy = policy or SpoolPolicy()
        try:
            label = cls.examine(path, run, store_holds)
        except FileNotFoundError:
            if not create:
                raise
            blank = True
        else:
            if label is not None:
                raise SpoolUnusable(label)
            blank = False
        new = blank and not os.path.lexists(path)
        connection = None
        try:
            if new:
                os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
            connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, isolation_level=None,
                                         check_same_thread=False)
            connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            connection.execute("PRAGMA foreign_keys = ON")
            if blank:
                connection.execute(f"PRAGMA page_size = {PAGE_BYTES}")
                connection.execute("PRAGMA auto_vacuum = INCREMENTAL")  # before the first table: emptied pages return
                if connection.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:  # a header was already written
                    connection.execute("VACUUM")
            else:
                cls._verify(connection, run, thorough=False)  # still the file that was examined
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise SpoolUnusable("unavailable:wal_mode_refused")
            connection.execute("PRAGMA synchronous = FULL")
            connection.execute(f"PRAGMA wal_autocheckpoint = {WAL_AUTOCHECKPOINT_PAGES}")
            connection.execute(f"PRAGMA journal_size_limit = {JOURNAL_SIZE_LIMIT_BYTES}")
            connection.execute(f"PRAGMA max_page_count = {policy.max_pages}")
            if blank:
                connection.execute("BEGIN IMMEDIATE")
                for statement in _SCHEMA:
                    connection.execute(statement)
                connection.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", (
                    ("run", run), ("format", str(FORMAT)), ("created_utc", clock.utc_now().isoformat())))
                connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                connection.execute(f"PRAGMA user_version = {FORMAT}")
                connection.execute("COMMIT")
            spool = cls(path, connection, clock, policy, run, statvfs)
            if parameters is not None:
                spool.set_parameters(parameters)
            return spool
        except SpoolUnusable:
            cls._abandon(connection, path if new else None)
            raise
        except sqlite3.DatabaseError as exc:
            cls._abandon(connection, path if new else None)
            if type(exc) is sqlite3.DatabaseError:  # "file is not a database", a malformed image
                raise SpoolUnusable(DAMAGED_FILE) from None
            raise SpoolUnusable(f"unavailable:{cause_of(exc)}") from None
        except OSError as exc:
            cls._abandon(connection, path if new else None)
            raise SpoolUnusable(f"unavailable:{cause_of(exc)}") from None

    @staticmethod
    def _abandon(connection: sqlite3.Connection | None, made: Path | None) -> None:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        if made is not None:  # only a file this call created, never one that was found
            for part in (made, Path(f"{made}-wal"), Path(f"{made}-shm")):
                try:
                    os.unlink(part)
                except OSError:
                    pass

    @staticmethod
    def _blank(connection: sqlite3.Connection) -> bool:
        """Whether an existing file holds nothing at all: no table, and neither of the header's marks set."""
        return (connection.execute("PRAGMA application_id").fetchone()[0] == 0
                and connection.execute("PRAGMA user_version").fetchone()[0] == 0
                and connection.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0)

    @staticmethod
    def _verify(connection: sqlite3.Connection, run: str, *, thorough: bool = True) -> None:
        """An existing file: this queue's format, undamaged (``thorough``), and this run's. Reads only."""
        if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise SpoolUnusable(NOT_THIS_QUEUE)
        if connection.execute("PRAGMA user_version").fetchone()[0] != FORMAT:
            raise SpoolUnusable(OTHER_FORMAT)
        if thorough and connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise SpoolUnusable(DAMAGED_FILE)
        row = connection.execute("SELECT value FROM meta WHERE key = 'run'").fetchone()
        if row is None or row[0] != run:
            raise SpoolUnusable(OTHER_RUN)

    def set_parameters(self, parameters: Mapping[str, str]) -> None:
        """What a later recovery needs to record this run's rows as this run would have (its merge window and its
        notification policy; names and numbers, never a credential). Best effort: a failure leaves the earlier ones."""
        try:
            self._c.execute("BEGIN IMMEDIATE")
            self._c.executemany("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET "
                                "value = excluded.value", [(f"parameter.{key}", value) for key, value in parameters.items()])
            self._c.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            self._rollback()
            self._failed(exc)

    def parameters(self) -> dict[str, str]:
        return {key[len("parameter."):]: value for key, value in self._c.execute(
            "SELECT key, value FROM meta WHERE key LIKE 'parameter.%'").fetchall()}

    # ------------------------------------------------------------ intake

    def put(self, signal: IncidentSignal, seq: int) -> PutOutcome:
        """Commit ``signal`` under its arrival number ``seq`` (the owner's: unique, and the order rows are read back
        in; an observation that waited in memory first is committed later under the number it arrived with). Raises
        ``SpoolRefused``; then nothing was written and nothing queued changed."""
        self._admit()
        text = signal.model_dump_json()
        digest = digest_of(text)
        try:
            self._c.execute("BEGIN IMMEDIATE")
            self._apply_owed()
            known = self._c.execute("SELECT digest, state FROM pending WHERE observation_id = ?",
                                    (signal.observation_id,)).fetchone()
            if known is None:
                self._c.execute(
                    "INSERT INTO pending (seq, observation_id, run, observed_utc, boot_id, observed_mono_ns, "
                    "queued_utc, digest, signal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (seq, signal.observation_id, self.run, signal.observed_utc.isoformat(), signal.boot_id,
                     signal.observed_mono_ns, self._clock.utc_now().isoformat(), digest, text))
            self._c.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            self._rollback()
            raise SpoolRefused(self._failed(exc)) from None
        self._owed_done()
        self._committed()
        if known is not None:  # a kept row is never recorded: an arrival under its ID is refused, never absorbed
            return PutOutcome.IDENTICAL if known[0] == digest and known[1] == PENDING else PutOutcome.CONFLICT
        self.last_seq = max(self.last_seq, seq)
        self._pending += 1
        self._counts["queued"] += 1
        return PutOutcome.QUEUED

    def accepting(self) -> bool:
        """Whether a put would be attempted now (it may still fail): no bound is reached and no retry wait holds."""
        try:
            self._admit(count=False)
        except SpoolRefused:
            return False
        return True

    def _admit(self, *, count: bool = True) -> None:
        reason = None
        if self._closed:
            reason = "unavailable:closed"
        elif self._clock.monotonic_ns() < self._retry_at_ns:
            reason = REFUSED_WAIT if self._problem is None else self._problem
        else:
            reason = self._bound_reached()
        if reason is None:
            return
        if reason in BOUNDS:
            self._problem = reason
        if count:
            self._counts["refused"] += 1
        raise SpoolRefused(reason)

    def _bound_reached(self) -> str | None:
        """Which of the queue's bounds refuses a new row now, or None."""
        if self._full and not self._pending and not self._deferred:
            self._full = False  # nothing waits whose removal would make room: the next insert finds out
        if self._full:
            return REFUSED_FULL
        if self._volume_refuses():
            return REFUSED_READ_ONLY if self._volume == VOLUME_READ_ONLY else REFUSED_RESERVE
        if not self._log_within_bound():
            return REFUSED_LOG
        return None

    def check(self) -> None:
        """Once every CHECK_S while something is owed or in doubt: a removal that could not be committed, or a
        failure of this file since which nothing was written to it. One small commit (the remembered removals, and
        one row of its own notes rewritten with the value it has) finds a file that works again without waiting for
        the next observation, which may be hours away. The loop calls it every step; mostly it does nothing."""
        if self._closed or not (self._owes() or (self._problem or "").startswith("unavailable:")):
            return
        now = self._clock.monotonic_ns()
        if now < self._check_at_ns or now < self._retry_at_ns:
            return
        self._check_at_ns = now + round(CHECK_S * NS_PER_SECOND)
        if not self._log_within_bound():
            return
        try:
            self._c.execute("BEGIN IMMEDIATE")
            self._apply_owed()
            self._c.execute("UPDATE meta SET value = value WHERE key = 'run'")
            self._c.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            self._rollback()
            self._failed(exc)
            return
        self._owed_done()
        self._committed()
        self._full = False
        if not self._pending:
            self._give_back()

    def _volume_refuses(self) -> bool:
        """The volume's rule: nothing on a read-only volume, and below the reserve no backlog (a new row only while
        fewer than RESERVE_WORKING_ROWS wait). Read at most every VOLUME_CHECK_S; a volume that cannot be read
        counts as below its reserve."""
        now = self._clock.monotonic_ns()
        if now >= self._volume_at_ns:
            self._volume_at_ns = now + round(VOLUME_CHECK_S * NS_PER_SECOND)
            try:
                volume = self._statvfs(self.path.parent)
            except OSError:
                self._volume = VOLUME_LOW  # unknown is never room
            else:
                free, total = volume.f_bavail * volume.f_frsize, volume.f_blocks * volume.f_frsize
                reserve = max(self.policy.reserve_min_bytes, int(self.policy.reserve_fraction * total))
                self._volume = (VOLUME_READ_ONLY if volume.f_flag & os.ST_RDONLY
                                else VOLUME_LOW if free < reserve else VOLUME_OK)
        if self._volume == VOLUME_READ_ONLY:
            return True
        return self._volume == VOLUME_LOW and self._pending + self._held >= RESERVE_WORKING_ROWS

    def log_bytes(self) -> int:
        try:
            return os.stat(f"{self.path}-wal").st_size
        except OSError:
            return 0

    def _log_within_bound(self) -> bool:
        """Whether the write-ahead log is within its bound, after trying to reset it when it is not. A reader that
        keeps the file open (a foreign tool: nothing of Sentinel reads this file while its owner runs) stops the
        reset, and the log would then grow with every commit: nothing more is written until it can be reset."""
        if self.log_bytes() <= self.policy.log_limit_bytes:
            return True
        now = self._clock.monotonic_ns()
        if now < self._log_retry_at_ns:
            return False  # the reset waits for the reader up to the busy timeout: not at every observation
        try:
            self._c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.Error:
            pass
        if self.log_bytes() <= self.policy.log_limit_bytes:
            return True
        self._log_retry_at_ns = now + round(self.policy.retry_s * NS_PER_SECOND)
        return False

    # ------------------------------------------------------------ the drain

    def read(self, after: int, limit: int) -> list[Queued]:
        """Up to ``limit`` waiting observations with an arrival number above ``after``, in arrival order. A row whose
        text does not match its digest, or is not a signal this build reads, is set aside for this process (counted
        as kept, the file unchanged), and the reading goes on behind it."""
        found: list[Queued] = []
        cursor = after
        while len(found) < limit:
            rows = self._c.execute(
                f"SELECT seq, digest, signal FROM pending WHERE seq > ? AND state = '{PENDING}' ORDER BY seq LIMIT ?",
                (cursor, limit)).fetchall()
            if not rows:
                break
            for seq, digest, text in rows:
                cursor = seq
                if seq in self._deferred or seq in self._owed_holds or seq in self._set_aside:
                    continue
                try:
                    if digest_of(text) != digest:
                        raise ValueError("digest")
                    signal = IncidentSignal.model_validate_json(text)
                except ValueError:
                    self._set_aside[seq] = DAMAGED
                    self._pending -= 1
                    continue
                found.append(Queued(seq, signal))
                if len(found) == limit:
                    break
        return found

    def acknowledge(self, seq: int, observation_id: str | None = None) -> bool:
        """The incident database holds arrival ``seq``: remove it. False when the removal could not be committed now;
        it is then remembered and committed with the next write here (a restart finds the row and its record, the
        same observation: nothing is recorded twice). ``observation_id``: the first one a process acknowledges is
        kept as the queue's witness of its database."""
        self._deferred.add(seq)
        self._pending -= 1
        self._counts["acknowledged"] += 1
        if observation_id is not None and not self._witnessed and self._owed_witness is None:
            self._owed_witness = observation_id
        return self._settle()

    def hold(self, seq: int, problem: str) -> bool:
        """Keep arrival ``seq`` out of the replay, for good (``problem``: a fixed label; for an ID the incident
        database holds with other content). The row stays as it is, marked. Counted once, whatever its write does."""
        if seq in self._owed_holds or seq in self._set_aside:
            return False
        self._pending -= 1
        self._held += 1
        self._owed_holds[seq] = problem
        return self._settle()

    def _settle(self) -> bool:
        """Commit what is owed to the file now, unless a wait holds (after a failure, or while the log is over its
        bound and cannot be reset). What could not be committed stays owed."""
        if self._clock.monotonic_ns() < self._retry_at_ns or not self._log_within_bound():
            return False
        try:
            self._c.execute("BEGIN IMMEDIATE")
            self._apply_owed()
            self._c.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            self._rollback()
            self._failed(exc)
            return False
        self._owed_done()
        self._committed()
        self._full = False  # rows went: there is room again
        if not self._pending:
            self._give_back()
        return True

    def _owes(self) -> bool:
        return bool(self._deferred or self._owed_holds or self._owed_witness)

    def _apply_owed(self) -> None:
        """Inside a transaction: the statements for everything owed. Nothing is forgotten here: only
        ``_owed_done``, after the commit, does that (a failure at COMMIT rolls these statements back)."""
        if self._deferred:
            self._c.executemany("DELETE FROM pending WHERE seq = ?", [(seq,) for seq in sorted(self._deferred)])
        if self._owed_holds:
            self._c.executemany(f"UPDATE pending SET state = '{HELD}', problem = ? WHERE seq = ?",
                                [(problem, seq) for seq, problem in sorted(self._owed_holds.items())])
        if self._owed_witness is not None:
            self._c.execute("INSERT INTO meta (key, value) VALUES ('witness', ?) ON CONFLICT (key) DO UPDATE SET "
                            "value = excluded.value", (self._owed_witness,))

    def _owed_done(self) -> None:
        self._deferred.clear()
        self._owed_holds.clear()
        if self._owed_witness is not None:
            self._owed_witness, self._witnessed = None, True

    def _give_back(self) -> None:
        """A queue in which nothing waits returns its free pages to the volume (they were kept for reuse)."""
        try:
            if self._c.execute("PRAGMA page_count").fetchone()[0] > VACUUM_ABOVE_PAGES:
                self._c.execute("PRAGMA incremental_vacuum").fetchall()
                self._c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.Error:
            pass

    # ------------------------------------------------------------ outcomes of this file's own writes

    def _rollback(self) -> None:
        try:
            if self._c.in_transaction:
                self._c.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    def _failed(self, exc: BaseException) -> str:
        cause = cause_of(exc)
        if cause == FULL and self._at_page_limit():
            self._full = True  # SQLite's own page limit: nothing more fits until rows are removed
            self._problem = REFUSED_FULL
        else:
            self._problem = f"unavailable:{cause}"
            self._retry_at_ns = self._clock.monotonic_ns() + round(self.policy.retry_s * NS_PER_SECOND)
        self._counts["refused"] += 1
        return self._problem

    def _at_page_limit(self) -> bool:
        """Whether "full" came from this file's own page limit (its pages in use are at it) and not from the volume."""
        try:
            pages = self._c.execute("PRAGMA page_count").fetchone()[0]
            free = self._c.execute("PRAGMA freelist_count").fetchone()[0]
        except sqlite3.Error:
            return False
        return pages - free >= self.policy.max_pages - 8

    def _committed(self) -> None:
        self._problem = None
        self._retry_at_ns = 0

    # ------------------------------------------------------------ what is here

    @property
    def pending(self) -> int:
        """Waiting observations committed here and not yet known to be recorded."""
        return self._pending

    @property
    def held(self) -> int:
        """Rows kept and never replayed by this process: marked so in the file, or set aside as unreadable."""
        return self._held + len(self._set_aside)

    @property
    def problem(self) -> str | None:
        return self._problem

    def held_rows(self, limit: int = 8) -> list[dict[str, Any]]:
        try:
            rows = self._c.execute(
                f"SELECT observation_id, observed_utc, problem FROM pending WHERE state = '{HELD}' ORDER BY seq LIMIT ?",
                (limit,)).fetchall()
        except sqlite3.Error:
            return []
        return [{"observation_id": row[0], "observed_utc": row[1], "problem": row[2]} for row in rows]

    def view(self) -> dict[str, Any]:
        """The queue's state for the status: numbers and fixed labels only."""
        try:
            data = os.stat(self.path).st_size
        except OSError:
            data = None
        if self._problem in BOUNDS and self._clock.monotonic_ns() >= self._retry_at_ns:
            self._problem = self._bound_reached()  # a bound that no longer holds is no longer said
        return {"state": "accepting" if self._problem is None else "refusing", "problem": self._problem,
                "pending": self._pending, "held": self.held, "found_at_open": self.found_at_open,
                "volume": self._volume,
                "data_bytes": data, "log_bytes": self.log_bytes(), "data_limit_bytes": self.policy.data_limit_bytes,
                "log_limit_bytes": self.policy.log_limit_bytes, **self._counts}

    # ------------------------------------------------------------ closing

    def close(self) -> bool:
        """Close the file. A queue with nothing in it leaves no file behind (True); one with rows keeps them."""
        if self._closed:
            return False
        self._closed = True
        empty = False
        try:
            if self._owes():
                self._c.execute("BEGIN IMMEDIATE")
                self._apply_owed()
                self._c.execute("COMMIT")
                self._owed_done()
            empty = self._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
            self._c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except (sqlite3.Error, OSError):
            self._rollback()
            empty = False
        try:
            self._c.close()
        except sqlite3.Error:
            return False
        if not empty:
            return False
        for part in (Path(f"{self.path}-wal"), Path(f"{self.path}-shm"), self.path):
            try:
                os.unlink(part)
            except FileNotFoundError:
                pass
            except OSError:
                return False
        return True
