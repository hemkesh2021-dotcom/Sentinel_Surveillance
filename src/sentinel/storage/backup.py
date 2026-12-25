"""A verified, private copy of the incident database, made before its schema is upgraded (beta.2 E16).

A build migrates a retained database in place (``database.migrate``), and no earlier build writes a database of a newer
schema: until now, opening a beta.1 database with a later build (``sentinel run`` on its data directory, or
``sentinel incident ack`` on an earlier run's) left no way back to beta.1 with its records. ``Database.open``, the one
path every writer takes, now calls ``before_upgrade`` under the writer lock whenever it is about to migrate a database
that holds an earlier schema, and migrates only once a verified copy exists:

- **Where.** ``<data directory>/upgrade-backups/`` (0700, the files 0600), beside the database:
  ``sentinel.db.schema<N>.<UTC>.backup`` and its record, ``….backup.json``. A copy is first written as
  ``….backup.incomplete``. The writer stages the verification record before publishing the data and publishes the
  record last. A retry can finish that pair after verifying it again. The dashboard's Earlier runs reads
  ``<records>/obs-<UTC>/db/sentinel.db`` only, so nothing in this
  folder is ever listed as a run.
- **How.** SQLite's online backup of the open writer connection: it copies what that connection reads, so committed
  transactions still in the write-ahead log (a run that ended abruptly) are in the copy. The copy is one
  self-contained file (its journal mode set back from the write-ahead log, so reading it leaves nothing beside it).
- **Verified** before the migration starts: the copy opens read-only, ``PRAGMA integrity_check`` says ok,
  ``PRAGMA foreign_key_check`` finds nothing (the cross-links hold), its schema version is the source's, and its content
  digest (``content_digest``: the schema's objects and every row of every table) equals the source's. The record keeps
  the copy's SHA-256, that digest and the row counts, so ``verify`` can check the copy again at any time.
- **Refused, not skipped.** If the copy cannot be made or verified (no room, no permission, a damaged source),
  ``BackupFailed`` names the cause, the unfinished copy is removed, and the caller does not migrate.
- **Kept.** A verified copy is never overwritten or deleted here. An interrupted migration (a stop between the copy and
  the last migration's commit) leaves it as it is; the next attempt finds the database's content equal to it and keeps
  it, making no second one. If the database changed meanwhile (an earlier build wrote to it again, or some of the
  migrations had committed), the next attempt makes a fresh copy of the database as it is then, beside the earlier one.
  Only an unfinished ``.incomplete`` copy of an earlier attempt is removed.

To go back: stop Sentinel, copy the ``.backup`` file into a new, empty data directory as ``sentinel.db`` and start the
build of that schema there. Records written after the upgrade are not in the copy (nothing replays them into it).

Standard library only; imports nothing from Sentinel, so the database module can use it.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKUP_DIR = "upgrade-backups"
FORMAT = "sentinel-database-backup"
FORMAT_VERSION = 1
SUFFIX = ".backup"
INCOMPLETE = ".incomplete"  # never listed among published records
RECORD = ".json"
STAMP_PATTERN = r"[0-9]{8}T[0-9]{6}Z(?:-(?:[2-9]|[1-9][0-9]+))?"
PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600
CHUNK = 1 << 20
HEADROOM_BYTES = 1 << 20  # the copy must fit with this to spare
RESTORE = ("Stop Sentinel. Copy this backup into a new, empty data directory as the database file named in "
           "\"database\", then start the Sentinel build that writes schema \"schema_version\" on that directory. "
           "Records written after the upgrade are not in this copy.")


# Beta.2 E16: what to do about a cause the operator can remove (without a path: the caller names the folder)
GUIDANCE = {
    "data_directory_not_readable": (
        "the data directory can be written but not read, so the copy's entry in it cannot be made durable (a sync of "
        "the directory needs to open it): give your own user read permission on the data directory (chmod u+r) and "
        "run it again"),
}


class BackupFailed(Exception):
    """No verified copy could be made; ``cause`` is a fixed label (never a path). Nothing was migrated."""

    def __init__(self, cause: str) -> None:
        super().__init__(cause)
        self.cause = cause


@dataclass(frozen=True)
class Backup:
    path: Path  # the verified copy
    record: Path  # its record (JSON)
    schema_version: int  # of the database it was copied from: the build to go back to writes this schema
    sha256: str  # of the copy's bytes
    content_sha256: str  # content_digest of the source and of the copy
    rows: dict[str, int]
    created_utc: str
    reused: bool  # an earlier verified copy of exactly this content was kept; no new one was made

    @property
    def relative(self) -> str:
        """Where it is, from the data directory (for reports: no absolute path)."""
        return f"{BACKUP_DIR}/{self.path.name}"


def content_digest(connection: sqlite3.Connection) -> tuple[str, dict[str, int]]:
    """SHA-256 over what the database holds, whatever pages hold it: the schema version, every schema object (its
    type, name, table and SQL) and every row of every table in row order; and each table's row count."""
    digest = hashlib.sha256()

    def feed(value: Any) -> None:
        digest.update(repr(value).encode("utf-8", "backslashreplace"))
        digest.update(b"\x1e")

    cursor = connection.cursor()
    cursor.row_factory = None  # plain tuples, whatever the connection's rows are
    feed(("user_version", cursor.execute("PRAGMA user_version").fetchone()[0]))
    objects = cursor.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    rows: dict[str, int] = {}
    for item in objects:
        feed(tuple(item))
    for kind, name, _table, _sql in objects:
        if kind != "table" or name.startswith("sqlite_"):
            continue
        quoted = '"' + name.replace('"', '""') + '"'
        count = 0
        feed(("table", name))
        for row in cursor.execute(f"SELECT * FROM {quoted} ORDER BY rowid"):
            feed(tuple(row))
            count += 1
        rows[name] = count
    return digest.hexdigest(), rows


def directory_of(database_path: str | os.PathLike[str]) -> Path:
    return Path(database_path).parent / BACKUP_DIR


def before_upgrade(
    connection: sqlite3.Connection,
    database_path: str | os.PathLike[str],
    *,
    to_version: int,
    utc_now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    copy: Callable[[sqlite3.Connection, sqlite3.Connection], None] = lambda source, target: source.backup(target),
    application: str = "",
) -> Backup:
    """A verified copy of the database ``connection`` has open, as it is now, kept beside it; the caller holds the
    writer lock and has not migrated yet. Returns the copy to rely on: an earlier one of exactly this content, or a
    new one. Raises ``BackupFailed`` (and leaves no unfinished copy) when none can be made or verified."""
    database_path = Path(database_path)
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        _syncable(database_path.parent)  # before anything is made: the folder's entry must be made durable later
        directory = _private_directory(directory_of(database_path))
        _remove_unfinished(directory, database_path.name)
        content, rows = content_digest(connection)
        kept = _kept(directory, database_path.name, version, content)
        if kept is not None:
            _fsync(directory)  # a previous final rename could be visible after a failed directory sync
            return kept
        recovered = _resume_publication(directory, database_path.name, version, content, rows)
        if recovered is not None:
            return recovered
        return _make(connection, database_path, directory, version, to_version, content, rows, utc_now(), copy,
                     application)
    except BackupFailed:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise BackupFailed(_cause(exc)) from None


def verify(record: str | os.PathLike[str]) -> Backup:
    """Check a kept copy against its record again: its bytes (SHA-256), SQLite's integrity and foreign-key checks, its
    schema version and its content digest. Raises ``BackupFailed`` naming the first that does not hold."""
    record = Path(record)
    try:
        facts = json.loads(record.read_text(encoding="utf-8"))
        if not isinstance(facts, dict) or facts.get("format") != FORMAT or facts.get("format_version") != FORMAT_VERSION:
            raise BackupFailed("record_not_recognised")
        path = record.parent / str(facts["backup"])
        if _sha256(path) != facts["sha256"]:
            raise BackupFailed("not_verified:bytes")
        _check(path, int(facts["schema_version"]), str(facts["content_sha256"]), dict(facts["rows"]))
        return Backup(path, record, int(facts["schema_version"]), str(facts["sha256"]), str(facts["content_sha256"]),
                      dict(facts["rows"]), str(facts["created_utc"]), reused=True)
    except BackupFailed:
        raise
    except (KeyError, TypeError, ValueError, RecursionError):
        raise BackupFailed("record_not_recognised") from None
    except (OSError, sqlite3.Error) as exc:
        raise BackupFailed(_cause(exc)) from None


def records(directory: str | os.PathLike[str]) -> list[Path]:
    """The records of the copies kept in ``directory``, in the order they were made (by name: the schema, the UTC
    stamp, then the number a second copy within one second carries); [] when there is none."""
    def made(path: Path) -> tuple[str, int]:
        stem = path.name[: -len(SUFFIX + RECORD)]
        base, dash, number = stem.rpartition("-")
        return (base, int(number)) if dash and number.isdigit() else (stem, 1)

    try:
        return sorted((path for path in Path(directory).iterdir() if path.name.endswith(SUFFIX + RECORD)), key=made)
    except OSError:
        return []


def earlier(directory: str | os.PathLike[str], database: str, below: int) -> list[Backup]:
    """For each schema older than ``below``, the newest kept copy of ``database`` of that schema (the last made: an
    earlier one of the same schema predates writes the earlier build made since), each still the file its record
    names (its bytes unchanged); oldest schema first. After an upgrade that was interrupted once some of the
    migrations had committed, the copy made then is the way back to the earlier build, and the copy made at the next
    attempt is of an intermediate schema that no released build may write: a report names both. Never raises: [] when
    none can be read."""
    found: dict[int, Backup] = {}
    for record in records(directory):
        try:
            facts = json.loads(record.read_text(encoding="utf-8"))
            if not isinstance(facts, dict):
                continue
            version = facts.get("schema_version")
            if (facts.get("format"), facts.get("database")) != (FORMAT, database) or not isinstance(version, int) \
                    or isinstance(version, bool) or version >= below:
                continue
            path = record.parent / str(facts["backup"])
            if not stat.S_ISREG(os.lstat(path).st_mode) or _sha256(path) != facts["sha256"]:
                continue
            found[version] = Backup(path, record, version, str(facts["sha256"]), str(facts["content_sha256"]),
                                    dict(facts["rows"]), str(facts["created_utc"]), reused=True)
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            continue
    return [found[version] for version in sorted(found)]


# ---------------------------------------------------------------- the parts


def _syncable(directory: Path) -> None:
    """Beta.2 E16: the data directory must be opened for the sync that makes the copies' folder entry durable. One
    that can be written and searched but not read cannot be: refused here, before anything is made, as
    ``data_directory_not_readable`` (GUIDANCE says what to do); never skipped. Other errors are left to the sync."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except PermissionError:
        raise BackupFailed("data_directory_not_readable") from None
    os.close(fd)


def _private_directory(directory: Path) -> Path:
    try:
        os.mkdir(directory, PRIVATE_DIR_MODE)
    except FileExistsError:
        pass
    facts = os.lstat(directory)
    if not stat.S_ISDIR(facts.st_mode) or facts.st_uid != os.getuid():  # a link or a file in its place, or another's
        raise BackupFailed("backup_directory_not_usable")
    if stat.S_IMODE(facts.st_mode) != PRIVATE_DIR_MODE:
        os.chmod(directory, PRIVATE_DIR_MODE)  # ours: made private (mkdir's mode is masked by the umask)
    _fsync(directory.parent)  # the backup directory's name must also survive before migration
    return directory


def _remove_unfinished(directory: Path, database: str) -> None:
    """Clean this database's abandoned scratch files, preserving a record paired with a published image."""
    scratch = re.compile(re.escape(database) + rf"\.schema[0-9]+\.{STAMP_PATTERN}"
                         + r"\.backup(?:\.json)?\.incomplete(?:-journal|-wal|-shm)?")
    for path in directory.iterdir():
        if not scratch.fullmatch(path.name) or not stat.S_ISREG(path.lstat().st_mode):
            continue
        if path.name.endswith(RECORD + INCOMPLETE) and os.path.lexists(path.with_suffix("").with_suffix("")):
            continue  # preserve provenance beside a published image, including on a transient read failure
        path.unlink()


def _resume_publication(directory: Path, database: str, version: int, content: str, rows: dict[str, int]) -> Backup | None:
    """Publish a staged record for its verified image. Only a copy of the current source can authorize migration."""
    prefix = f"{database}.schema{version}."
    suffix = SUFFIX + RECORD + INCOMPLETE
    pattern = re.compile(re.escape(prefix) + STAMP_PATTERN + re.escape(suffix))
    for staged in sorted(directory.iterdir(), reverse=True):
        if not pattern.fullmatch(staged.name):
            continue
        record = staged.with_suffix("")
        image = record.with_suffix("")
        if os.path.lexists(record):
            continue
        try:
            if not all(stat.S_ISREG(path.lstat().st_mode) for path in (staged, image)):
                continue
            facts = json.loads(staged.read_text(encoding="utf-8"))
            if not isinstance(facts, dict) or (facts.get("database"), facts.get("backup"), facts.get("schema_version")) != (
                    database, image.name, version):
                continue
            checked = verify(staged)
        except (BackupFailed, OSError, ValueError, RecursionError):
            continue  # an incomplete or damaged pair cannot authorize a migration
        _fsync(image)
        _fsync(staged)
        _fsync(directory)  # make the data name durable first, even if its previous fsync failed
        os.rename(staged, record)  # the caller holds this database's writer lock
        _fsync(directory)
        if checked.content_sha256 == content and checked.rows == rows:
            return replace(checked, record=record)
    return None


def _kept(directory: Path, database: str, version: int, content: str) -> Backup | None:
    """The newest verified copy of exactly this content and schema, if one is kept and still is what its record says."""
    for record in reversed(records(directory)):
        try:
            facts = json.loads(record.read_text(encoding="utf-8"))
            if not isinstance(facts, dict):  # JSON, but not a copy's record: passed over, as an unreadable one is
                continue
            if (facts.get("format"), facts.get("database"), facts.get("schema_version"),
                    facts.get("content_sha256")) != (FORMAT, database, version, content):
                continue
            path = directory / str(facts["backup"])
            if not stat.S_ISREG(os.lstat(path).st_mode) or _sha256(path) != facts["sha256"]:
                continue  # no longer the copy that was verified: left where it is, and not relied on
            return Backup(path, record, version, str(facts["sha256"]), content, dict(facts["rows"]),
                          str(facts["created_utc"]), reused=True)
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            continue
    return None


def _make(connection: sqlite3.Connection, database_path: Path, directory: Path, version: int, to_version: int,
          content: str, rows: dict[str, int], now: datetime, copy: Callable[[sqlite3.Connection, sqlite3.Connection], None],
          application: str) -> Backup:
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = f"{database_path.name}.schema{version}.{stamp}"
    name, n = base, 1
    while os.path.lexists(directory / f"{name}{SUFFIX}") or os.path.lexists(directory / f"{name}{SUFFIX}{RECORD}"):
        n += 1
        name = f"{base}-{n}"  # a copy of other content made within the same second: never overwritten
    final = directory / f"{name}{SUFFIX}"
    unfinished = directory / f"{name}{SUFFIX}{INCOMPLETE}"
    record = directory / f"{name}{SUFFIX}{RECORD}"
    staged = Path(f"{record}{INCOMPLETE}")
    needed = sum(_size(Path(f"{database_path}{part}")) for part in ("", "-wal")) + HEADROOM_BYTES
    room = os.statvfs(directory)
    if room.f_bavail * room.f_frsize < needed:
        raise BackupFailed("full")
    try:
        os.close(os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, PRIVATE_FILE_MODE))
        target = sqlite3.connect(unfinished)
        try:
            copy(connection, target)
            # One self-contained file: the copy takes the source's write-ahead-log mode with its first page, and a
            # reader would then leave a -wal and a -shm file beside it. The build that opens it turns the log on again.
            try:
                target.execute("PRAGMA journal_mode = DELETE").fetchall()
            except sqlite3.Error:  # what was copied cannot be read back as a database
                raise BackupFailed("not_verified:copy_unreadable") from None
        finally:
            target.close()
        _check(unfinished, version, content, rows)
        os.chmod(unfinished, PRIVATE_FILE_MODE)
        _fsync(unfinished)
        digest = _sha256(unfinished)
        size = _size(unfinished)
        created = now.astimezone(timezone.utc).isoformat(timespec="seconds")
        facts = {"format": FORMAT, "format_version": FORMAT_VERSION, "database": database_path.name,
                 "backup": final.name, "schema_version": version, "made_before_upgrade_to": to_version,
                 "created_utc": created, "bytes": size, "sha256": digest, "content_sha256": content, "rows": rows,
                 "integrity_check": "ok", "foreign_key_check": "ok", "made_by": application, "restore": RESTORE}
        _write_private(staged, json.dumps(facts, indent=1, sort_keys=True) + "\n")
        _fsync(directory)
        os.rename(unfinished, final)
        _fsync(directory)
        os.rename(staged, record)
        _fsync(directory)
    except BaseException:
        scratch = [unfinished, Path(f"{unfinished}-journal")]
        if not os.path.lexists(final):
            scratch.append(staged)  # retain the matching record if the image has its final name
        for path in scratch:
            try:
                path.unlink()
            except OSError:
                pass
        raise
    return Backup(final, record, version, digest, content, rows, created, reused=False)


def _check(path: Path, version: int, content: str, rows: dict[str, int]) -> None:
    """The copy at ``path`` is a sound database holding exactly ``content``; opened read-only, leaving nothing behind
    (immutable: no -wal or -shm file is made beside it)."""
    try:
        copy = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True, isolation_level=None)
        try:
            if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise BackupFailed("not_verified:integrity_check")
            if copy.execute("PRAGMA foreign_key_check").fetchall():
                raise BackupFailed("not_verified:foreign_key_check")
            if copy.execute("PRAGMA user_version").fetchone()[0] != version:
                raise BackupFailed("not_verified:schema_version")
            if content_digest(copy) != (content, rows):
                raise BackupFailed("not_verified:content")
        finally:
            copy.close()
    except sqlite3.Error:  # the copy cannot even be read as a database
        raise BackupFailed("not_verified:copy_unreadable") from None


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, PRIVATE_FILE_MODE)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _size(path: Path) -> int:
    try:
        return os.stat(path).st_size
    except FileNotFoundError:
        return 0


def _fsync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


_ERRNO = {errno.ENOSPC: "full", errno.EDQUOT: "full", errno.EROFS: "read_only", errno.EACCES: "permission_denied",
          errno.EPERM: "permission_denied", errno.EIO: "io_error"}
_SQLITE = (("full", "full"), ("readonly", "read_only"), ("i/o error", "io_error"), ("malformed", "source_damaged"),
           ("not a database", "source_damaged"), ("unable to open", "cannot_open"), ("locked", "locked"))


def _cause(exc: BaseException) -> str:
    """A fixed label for why the copy failed; the exception's own text (it can hold a path) goes no further."""
    if isinstance(exc, sqlite3.Error):
        text = str(exc).lower()
        return next((label for part, label in _SQLITE if part in text), f"database_error:{type(exc).__name__}")
    if isinstance(exc, OSError):
        return _ERRNO.get(exc.errno or 0, f"system_error:{type(exc).__name__}")
    return f"failed:{type(exc).__name__}"
