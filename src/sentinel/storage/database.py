"""SQLite database for incidents and the notification outbox (guide chapter 10).

One process owns writes (an exclusive lock file next to the database), and
every write is one short ``BEGIN IMMEDIATE`` transaction. The lock is the
kernel's ``flock``, taken without waiting, by the runtime and by operator
commands alike (``sentinel incident ack``). Whichever opens the database first
owns it until it closes it or exits (the kernel releases it even after a
crash), and the other is refused, so a command started while the runtime
starts, or the reverse, never writes beside it. The database runs in
WAL mode so readers (the status page) do not block the writer, with
``synchronous=FULL`` so a committed incident or outbox row survives a power
cut, a busy timeout, and foreign keys on. Migrations are numbered SQL scripts
applied in order; ``PRAGMA user_version`` records the schema version. A
database written by a newer build is refused rather than guessed at.

Before a database of an earlier schema is migrated, ``Database.open`` (the one
path every writer takes: ``sentinel run`` and ``sentinel incident ack``) makes
and verifies a private copy of it as it is, under the writer lock, beside it in
``upgrade-backups/`` (beta.2 E16; ``storage.backup``). Without a verified copy
it does not migrate (``UpgradeBackupFailed``). A new database, and one already
at this build's schema, are opened as before. Pages never migrate.

Standard library only. Keep the database on local storage, never on a NAS.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import backup

try:  # POSIX (Linux, macOS); the device and the development hosts
    import fcntl
except ImportError:  # pragma: no cover - Windows is not a supported host
    fcntl = None  # type: ignore[assignment]

BUSY_TIMEOUT_MS = 5000

MIGRATIONS: tuple[str, ...] = (
    # 1: incidents, deduplicated observations, evidence, transitions, outbox, delivery attempts
    """
    CREATE TABLE incidents (
        incident_id TEXT PRIMARY KEY,
        camera_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        zone_id TEXT,
        correlation_key TEXT NOT NULL,
        rule_revision TEXT NOT NULL,
        severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
        status TEXT NOT NULL CHECK (status IN ('candidate', 'open', 'acknowledged', 'resolved', 'dismissed')),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        title TEXT NOT NULL,
        linked_incident_id TEXT REFERENCES incidents (incident_id),
        first_observed_utc TEXT NOT NULL,
        last_observed_utc TEXT NOT NULL,
        last_boot_id TEXT NOT NULL,
        last_mono_ns INTEGER NOT NULL,
        created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL
    );
    CREATE INDEX incidents_camera_time ON incidents (camera_id, first_observed_utc);
    CREATE INDEX incidents_status_time ON incidents (status, updated_utc);
    CREATE INDEX incidents_correlation ON incidents (correlation_key, status);

    CREATE TABLE observations (
        observation_id TEXT PRIMARY KEY,
        incident_id TEXT REFERENCES incidents (incident_id),
        outcome TEXT NOT NULL,
        recorded_utc TEXT NOT NULL
    );

    CREATE TABLE incident_evidence (
        evidence_seq INTEGER PRIMARY KEY,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        observation_id TEXT NOT NULL REFERENCES observations (observation_id),
        episode_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        phase TEXT NOT NULL,
        severity TEXT NOT NULL,
        observed_utc TEXT NOT NULL,
        reason TEXT NOT NULL,
        payload TEXT NOT NULL CHECK (length(payload) <= 8192)
    );
    CREATE INDEX evidence_incident ON incident_evidence (incident_id, evidence_seq);
    CREATE INDEX evidence_episode ON incident_evidence (episode_id);

    CREATE TABLE incident_transitions (
        transition_seq INTEGER PRIMARY KEY,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        from_status TEXT,
        to_status TEXT NOT NULL,
        revision INTEGER NOT NULL,
        actor TEXT NOT NULL,
        reason TEXT NOT NULL,
        at_utc TEXT NOT NULL
    );
    CREATE INDEX transitions_incident ON incident_transitions (incident_id, transition_seq);

    CREATE TABLE outbox (
        outbox_id INTEGER PRIMARY KEY,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        channel TEXT NOT NULL,
        policy_revision TEXT NOT NULL,
        message_kind TEXT NOT NULL,
        priority INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'leased', 'sent', 'dead')),
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_utc TEXT NOT NULL,
        lease_owner TEXT,
        lease_expires_utc TEXT,
        last_error TEXT,
        ambiguous INTEGER NOT NULL DEFAULT 0,
        provider_message_id TEXT,
        budget_start_utc TEXT NOT NULL,
        created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL,
        UNIQUE (incident_id, channel, policy_revision, message_kind)
    );
    CREATE INDEX outbox_due ON outbox (status, next_attempt_utc, priority);

    CREATE TABLE delivery_attempts (
        attempt_seq INTEGER PRIMARY KEY,
        outbox_id INTEGER NOT NULL REFERENCES outbox (outbox_id),
        attempt INTEGER NOT NULL,
        lease_owner TEXT NOT NULL,
        started_utc TEXT NOT NULL,
        finished_utc TEXT,
        outcome TEXT NOT NULL,
        detail TEXT
    );
    CREATE INDEX attempts_outbox ON delivery_attempts (outbox_id, attempt_seq);
    """,
    # 2: worker evidence (scene reports, timeouts, skipped jobs) annotating the incident it was requested for
    """
    CREATE TABLE incident_annotations (
        annotation_seq INTEGER PRIMARY KEY,
        evidence_id TEXT NOT NULL UNIQUE,
        incident_id TEXT NOT NULL REFERENCES incidents (incident_id),
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        producer TEXT NOT NULL,
        producer_revision TEXT NOT NULL,
        applicability TEXT NOT NULL,
        observed_utc TEXT NOT NULL,
        recorded_utc TEXT NOT NULL,
        payload TEXT NOT NULL CHECK (length(payload) <= 8192)
    );
    CREATE INDEX annotations_incident ON incident_annotations (incident_id, annotation_seq);
    """,
    # 3: one snapshot record per incident (D70): saved, missing or pruned, with its source frame and file
    """
    CREATE TABLE incident_snapshots (
        incident_id TEXT PRIMARY KEY REFERENCES incidents (incident_id),
        observation_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('saved', 'missing', 'pruned')),
        reason TEXT,
        camera_id TEXT NOT NULL,
        boot_id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        stream_epoch INTEGER NOT NULL,
        frame_seq INTEGER NOT NULL,
        ingest_utc TEXT,
        source_time_quality TEXT,
        source_pts INTEGER,
        width INTEGER,
        height INTEGER,
        file_name TEXT,
        bytes INTEGER,
        sha256 TEXT,
        recorded_utc TEXT NOT NULL,
        pruned_utc TEXT,
        CHECK ((state = 'missing') = (file_name IS NULL))
    );
    CREATE INDEX snapshots_retention ON incident_snapshots (state, recorded_utc);
    """,
    # 4: which incidents may notify a channel (beta.2 S1/T2). notifiable_severity is the highest severity seen from
    # evidence that may notify; NULL keeps the incident on the device. Until this version every observation was
    # queued for the channels, the scene model's own unconfirmed fire/smoke candidates among them (no other kind
    # was model-only, and no fire detector existed to confirm one). Their alerts that are still waiting, or were
    # in flight when the writer stopped (this runs before anything else writes, so no worker holds a lease), are
    # withdrawn where they stand: marked, never deleted, with their attempts kept. An in-flight one may have
    # reached the provider, so it is also flagged ambiguous, as an expired lease is. Sent and dead rows are
    # history and stay as they were.
    """
    ALTER TABLE incidents ADD COLUMN notifiable_severity TEXT
        CHECK (notifiable_severity IS NULL OR notifiable_severity IN ('info', 'warning', 'critical'));
    UPDATE incidents SET notifiable_severity = severity WHERE kind <> 'scene.fire_smoke_candidate';
    ALTER TABLE outbox ADD COLUMN withdrawn TEXT;
    UPDATE delivery_attempts SET outcome = 'abandoned', finished_utc = strftime('%Y-%m-%dT%H:%M:%f', 'now') || '000Z'
        WHERE outcome = 'started' AND outbox_id IN (
            SELECT o.outbox_id FROM outbox o JOIN incidents i ON i.incident_id = o.incident_id
            WHERE o.status = 'leased' AND i.notifiable_severity IS NULL);
    UPDATE outbox SET ambiguous = 1
        WHERE status = 'leased'
          AND incident_id IN (SELECT incident_id FROM incidents WHERE notifiable_severity IS NULL);
    UPDATE outbox SET status = 'dead', withdrawn = 'model_only', lease_owner = NULL, lease_expires_utc = NULL,
            updated_utc = strftime('%Y-%m-%dT%H:%M:%f', 'now') || '000Z'
        WHERE status IN ('pending', 'leased')
          AND incident_id IN (SELECT incident_id FROM incidents WHERE notifiable_severity IS NULL);
    """,
    # 5: indexes for the orders incidents are listed in (beta.2 R10). The dashboard's poll, the chat and the earlier
    # runs' list read the newest incidents (created_utc DESC, rowid DESC); an incident's page reads the incidents
    # linked to it, oldest first; recording an observation looks up the incident recorded last with its rule and zone
    # (rowid DESC). No index gave these orders, so each read sorted the whole history, or every incident of the key,
    # for a page of 20 or for one row. An index ends with the rowid, so each order is a walk along one index that
    # stops at the page, and incidents recorded at the same instant keep the order they were recorded in. Indexes
    # only: no row changes, and the upgrade is this one transaction. A schema-4 build refuses to write the database
    # (as every build refuses a newer schema) and its pages read it as before. The pages never migrate: a database no
    # schema-5 build has opened is read as it is, with the sort. Counts (unresolved incidents, delivery totals) still
    # read every row they count.
    """
    CREATE INDEX incidents_created ON incidents (created_utc);
    CREATE INDEX incidents_linked ON incidents (linked_incident_id, created_utc);
    CREATE INDEX incidents_correlation_recorded ON incidents (correlation_key);
    """,
)
SCHEMA_VERSION = len(MIGRATIONS)


class DatabaseError(Exception):
    """The database cannot be used; the message says why."""


class WriterBusy(DatabaseError):
    """Another process already owns writes to this database."""


class MissingDatabase(DatabaseError):
    """No database at the path, and the caller may not create one."""


class OtherSchema(DatabaseError):
    """The database holds another schema than this build's, and the caller asked that it not be upgraded (beta.2 S9:
    recovering an earlier run's waiting observations never upgrades that run's records by the way). Nothing was
    changed. ``version`` is the schema found."""

    def __init__(self, version: int) -> None:
        super().__init__(f"the database holds schema {version}, not this build's ({SCHEMA_VERSION}); it was not "
                         "upgraded and not changed")
        self.version = version


class UpgradeBackupFailed(DatabaseError):
    """Beta.2 E16: the database holds an earlier schema and no verified copy of it could be made first, so it was not
    migrated. ``cause`` is storage.backup's fixed label."""

    def __init__(self, version: int, cause: str) -> None:
        self.guidance = backup.GUIDANCE.get(cause)  # beta.2 E16: what to do, for a cause the operator can remove
        super().__init__(
            f"the database (schema {version}) was not upgraded to schema {SCHEMA_VERSION}: a verified backup of it "
            f"could not be made first ({cause})" + (f"; {self.guidance}" if self.guidance else "")
            + "; the database was not changed")
        self.version = version
        self.cause = cause


@dataclass(frozen=True)
class Upgrade:
    """Beta.2 E16: this open migrated the database, after ``backup`` (a verified copy of it as it was) was in place."""

    from_version: int
    to_version: int
    backup: backup.Backup
    # the copies of an older schema kept from an earlier attempt that was interrupted after some migrations had
    # committed (this attempt's copy is then of an intermediate schema): the way back to the earlier build
    earlier: tuple[backup.Backup, ...] = ()

    def report(self) -> dict[str, object]:
        """For a command's or a run's own record: schema numbers, the copy's place from the data directory, whether
        an earlier copy of the same content was kept instead of a new one, and the copy's SHA-256; and, only when
        there are any, the copies of an older schema an earlier, interrupted attempt made."""
        return {"from_schema": self.from_version, "to_schema": self.to_version, "backup": self.backup.relative,
                "backup_kept_from_earlier_attempt": self.backup.reused, "backup_sha256": self.backup.sha256,
                **({"earlier_backups": [{"schema": kept.schema_version, "backup": kept.relative,
                                         "backup_sha256": kept.sha256} for kept in self.earlier]}
                   if self.earlier else {})}


def upgrade_sentence(report: dict[str, object]) -> str:
    """Beta.2 E16: an upgrade's report (``Upgrade.report``) in words, for a command's refusal or a run's: said
    wherever the command stops, because the next open finds nothing to upgrade and cannot say it again."""
    said = (f"the database was upgraded from schema {report['from_schema']} to schema {report['to_schema']} first; "
            f"a verified copy of it as it was: {report['backup']} (SHA-256 {report['backup_sha256']})")
    for kept in report.get("earlier_backups", ()):  # type: ignore[union-attr]
        said += (f"; the copy an earlier, interrupted upgrade made, the way back to the build that writes schema "
                 f"{kept['schema']}: {kept['backup']} (SHA-256 {kept['backup_sha256']})")
    return said


def _configure(connection: sqlite3.Connection, busy_timeout_ms: int = BUSY_TIMEOUT_MS) -> None:
    connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    connection.execute("PRAGMA foreign_keys = ON")


def migrate(connection: sqlite3.Connection) -> int:
    """Apply pending migrations, each in its own transaction; returns the schema version."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise DatabaseError(
            f"database schema version {version} is newer than this build ({SCHEMA_VERSION}); "
            "use a newer Sentinel or restore a matching backup"
        )
    for number in range(version + 1, SCHEMA_VERSION + 1):
        # executescript would commit implicitly; run the statements inside one transaction.
        connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in _statements(MIGRATIONS[number - 1]):
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {number}")
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    return SCHEMA_VERSION


def _statements(script: str) -> list[str]:
    statements, current = [], []
    for line in script.splitlines():
        current.append(line)
        candidate = "\n".join(current).strip()
        if candidate.endswith(";") and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            current = []
    if "\n".join(current).strip():
        raise ValueError("migration ends with an incomplete statement")
    return statements


class Database:
    """The single write owner of one database file.

    One connection, shared by the threads of the owning process (the runtime
    loop records incidents, the outbox worker leases and completes deliveries);
    a lock serializes its use, so every transaction is short and none spans
    network I/O.
    """

    def __init__(self, path: Path, connection: sqlite3.Connection, lock_fd: int | None,
                 upgrade: Upgrade | None = None) -> None:
        self.path = path
        self.connection = connection
        self.upgrade = upgrade  # beta.2 E16: set when this open migrated a database of an earlier schema
        self._lock_fd = lock_fd
        self._lock = threading.RLock()

    @classmethod
    def open(cls, path: str | os.PathLike[str], *, create: bool = True, upgrade: bool = True,
             busy_timeout_ms: int = BUSY_TIMEOUT_MS) -> Database:
        """Take the writer lock and open ``path``; with ``create=False`` (operator commands) an absent database is
        refused, and neither it nor its directory is created. A database of an earlier schema is copied and the copy
        verified before it is migrated (beta.2 E16; ``UpgradeBackupFailed`` when that cannot be done). With
        ``upgrade=False`` (beta.2 S9) a database of any schema but this build's is refused as it is
        (``OtherSchema``): no copy, no migration, and its journal mode is not touched. ``busy_timeout_ms``: how
        long this connection waits for another's lock (a recovery at a start waits far less than a writer)."""
        path = Path(path)
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
        elif not path.is_file():
            raise MissingDatabase(f"no incident database at {path}")
        lock_fd = _acquire_writer_lock(path)
        connection = None
        try:
            if create:
                connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
            else:  # mode=rw: SQLite itself refuses to create it, should it vanish after the check above
                connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, isolation_level=None,
                                             check_same_thread=False)
            _configure(connection, busy_timeout_ms)
            if not upgrade:  # before anything of the file is set: only this build's own schema is opened
                found = connection.execute("PRAGMA user_version").fetchone()[0]
                if found != SCHEMA_VERSION:
                    raise OtherSchema(found)
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise DatabaseError(f"cannot enable WAL mode (got {mode!r}); is the database on local storage?")
            connection.execute("PRAGMA synchronous = FULL")
            upgrade = None
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if 0 < version < SCHEMA_VERSION:  # E16: a retained database of an earlier build, about to be migrated
                try:
                    kept = backup.before_upgrade(connection, path, to_version=SCHEMA_VERSION,
                                                 application=f"sentinel schema {SCHEMA_VERSION}")
                except backup.BackupFailed as exc:
                    raise UpgradeBackupFailed(version, exc.cause) from None
                upgrade = Upgrade(version, SCHEMA_VERSION, kept,
                                  tuple(backup.earlier(backup.directory_of(path), path.name, version)))
            migrate(connection)
        except BaseException:
            if connection is not None:
                connection.close()  # so nothing stays open on a database that was refused
            if lock_fd is not None:
                os.close(lock_fd)
            raise
        return cls(path, connection, lock_fd, upgrade)

    @contextmanager
    def write(self, *, busy_timeout_ms: int | None = None) -> Iterator[sqlite3.Connection]:
        """One short write transaction; rolled back on any exception.

        SQLite rolls a transaction back itself on some errors (a full database or volume, an I/O error): a second
        ROLLBACK would then raise "no transaction is active" and hide why the write failed (beta.2 R6).

        ``busy_timeout_ms``: how long this transaction waits for another connection's write lock, instead of the
        connection's BUSY_TIMEOUT_MS; only its BEGIN waits for that lock (in WAL mode, the commit needs no other). The
        idle write check waits less, so that it never holds the runtime loop for the full timeout (beta.2 R6)."""
        with self._lock:
            if busy_timeout_ms is None:
                self.connection.execute("BEGIN IMMEDIATE")
            else:
                previous = self.connection.execute("PRAGMA busy_timeout").fetchone()[0]
                self.connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
                try:
                    self.connection.execute("BEGIN IMMEDIATE")
                finally:  # restored under the lock: no other write of this connection sees the shorter wait
                    self.connection.execute(f"PRAGMA busy_timeout = {int(previous)}")
            try:
                yield self.connection
            except BaseException:
                if self.connection.in_transaction:
                    self.connection.execute("ROLLBACK")
                raise
            self.connection.execute("COMMIT")

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """A consistent read (one deferred transaction)."""
        with self._lock:
            self.connection.execute("BEGIN")
            try:
                yield self.connection
            finally:
                self.connection.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self.connection.close()
            if self._lock_fd is not None:
                os.close(self._lock_fd)
                self._lock_fd = None


def connect_unchanged(path: str | os.PathLike[str], *, busy_timeout_ms: int = BUSY_TIMEOUT_MS) -> sqlite3.Connection:
    """A read-only connection that leaves the database, its write-ahead log and its folder as they are (beta.2 S9:
    how a recovery looks at an earlier run's database before it decides to write). With a log beside it (its run
    stopped abruptly, or a writer is at work) it is read through that log, which a read-only connection can neither
    fold in nor remove; without one it is read as a file that cannot change, which creates nothing beside it."""
    logged = os.path.exists(f"{path}-wal")
    connection = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro" + ("" if logged else "&immutable=1"),
                                 uri=True, isolation_level=None)
    connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    return connection


def connect_reader(path: str | os.PathLike[str]) -> sqlite3.Connection:
    """A read-only connection for status pages and tools; it never writes or migrates."""
    connection = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    _configure(connection)
    return connection


def _acquire_writer_lock(path: Path) -> int | None:
    if fcntl is None:  # pragma: no cover
        return None
    fd = os.open(f"{path}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise WriterBusy(
            f"another process is writing to {path.name}; only one Sentinel runtime or operator command may own it"
        ) from None
    return fd
