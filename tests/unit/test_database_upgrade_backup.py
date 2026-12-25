"""Beta.2 E16: an earlier build's incident database is copied, and the copy verified, before it is migrated.

Every writer opens the database through ``Database.open`` (``sentinel run``, ``sentinel incident ack``; the pages never
migrate), which migrated a retained database in place. beta.1 refuses to write a database of a newer schema, so opening
a beta.1 database with a later build left no way back to beta.1 with its records. Now, under the writer lock and before
any migration, a private copy is made with SQLite's online backup and verified (storage.backup); without a verified
copy nothing is migrated.

What stands for beta.1 here is the RELEASED code: ``git archive`` of the commit the tag v2.0.0-beta.1 names, run in its
own process (tests/support/beta1_actions.py), on the store the released beta.1 wrote (tests/support/beta1_store.py).
The latest committed record is left in the write-ahead log by killing that beta.1 process right after its commit; an
interrupted upgrade is this build's own process killed at a chosen point (tests/support/upgrade_interrupted.py).
Synthetic records, temporary directories: no camera, no model.
"""

from __future__ import annotations

import errno
import functools
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from beta1_store import SMOKE_INCIDENTS, ZONE_INCIDENTS, beta1_store

from sentinel import cli, status_page
from sentinel.demo_runtime import RunOptions, StartupRefused, assemble
from sentinel.media.clock import FakeClock
from sentinel.storage import database
from sentinel.storage.database import SCHEMA_VERSION, Database, DatabaseError, connect_reader

try:
    from sentinel.storage import backup
    from sentinel.storage.database import UpgradeBackupFailed
except ImportError:  # a tree before beta.2 E16: nothing is copied, and every test here then fails on what it finds
    backup = None  # type: ignore[assignment]
    UpgradeBackupFailed = DatabaseError  # type: ignore[assignment,misc]

REPO = Path(__file__).resolve().parents[2]
SUPPORT = REPO / "tests" / "support"
RELEASED_BETA1 = "59be4065060b3a755dca86ee1852d20ffa47d42a"  # what the tag v2.0.0-beta.1 names
STORE = [*SMOKE_INCIDENTS, *ZONE_INCIDENTS]  # the beta.1 store's incidents, oldest first
IN_THE_WAL = "inc-lab-beta1"  # recorded by a beta.1 process that was killed after its commit
KILLED = -signal.SIGKILL


@pytest.fixture(scope="module")
def beta1_code(tmp_path_factory) -> Path:
    """The released beta.1 application code, as the tag holds it."""
    tree = tmp_path_factory.mktemp("beta1-code")
    archive = subprocess.run(["git", "-C", str(REPO), "archive", RELEASED_BETA1, "src/sentinel"], capture_output=True,
                             check=True)
    subprocess.run(["tar", "-x", "-C", str(tree)], input=archive.stdout, check=True)
    return tree / "src"


def beta1(code: Path, action: str, path: Path, *arguments: str, expect: int = 0) -> Any:
    """Run the released beta.1 on the database at ``path``; ``list`` returns what it read, anything else its stderr."""
    result = subprocess.run([sys.executable, str(SUPPORT / "beta1_actions.py"), action, str(path), *arguments],
                            env={**os.environ, "PYTHONPATH": str(code), "BETA1_SRC": str(code)}, capture_output=True,
                            text=True, timeout=120)
    assert result.returncode == expect, (result.returncode, result.stderr[-1500:])
    return json.loads(result.stdout) if action == "list" and expect == 0 else result.stderr


def interrupted(path: Path, point: str) -> None:
    """This build opens the database and is killed at ``point`` of the upgrade."""
    result = subprocess.run([sys.executable, str(SUPPORT / "upgrade_interrupted.py"), str(path), point],
                            env={**os.environ, "PYTHONPATH": str(REPO / "src")}, capture_output=True, text=True,
                            timeout=120)
    assert result.returncode == KILLED, (result.returncode, result.stderr[-1500:])


def incidents(path: Path, *, file_alone: bool = False) -> list[str]:
    """The incidents in the database, oldest first. ``file_alone``: read the database file by itself, immutable, so a
    write-ahead log beside it is not read and nothing is left beside it."""
    connection = (sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True) if file_alone
                  else connect_reader(path))
    try:
        return [row[0] for row in connection.execute("SELECT incident_id FROM incidents ORDER BY created_utc, rowid")]
    finally:
        connection.close()


def schema(path: Path) -> int:
    connection = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return connection.execute("PRAGMA user_version").fetchone()[0]
    finally:
        connection.close()


def digest(path: Path) -> str:
    connection = connect_reader(path)
    try:
        return backup.content_digest(connection)[0]
    finally:
        connection.close()


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def kept(path: Path) -> list[Path]:
    return backup.records(backup.directory_of(path))


def listing(directory: Path) -> list[str]:
    return sorted(os.listdir(directory))


def upgraded(path: Path) -> database.Upgrade | None:
    """Open the database with this build, as every writer does, and close it; what the open reports of an upgrade."""
    opened = Database.open(path, create=False)
    try:
        return getattr(opened, "upgrade", None)
    finally:
        opened.close()


def record_next(path: Path) -> str:
    """This build records the next incident on the database (a confirmed zone entry); the incident's ID."""
    from sentinel.config import IncidentsConfig, NotificationsConfig
    from sentinel.incidents.service import IncidentService
    from sentinel.incidents.signals import IncidentSignal, SignalPhase
    from sentinel.rules.scene_hazard import Severity

    clock = FakeClock(boot_id="boot-after-the-upgrade", utc=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc))
    opened = Database.open(path, create=False)
    try:
        service = IncidentService(opened, clock, incidents=IncidentsConfig(), notifications=NotificationsConfig())
        return service.record(IncidentSignal(
            observation_id="zone-gate-1.entered", episode_id="zone-gate-1", camera_id="cam-1",
            kind="zone.restricted_entry", phase=SignalPhase.ENTERED, zone_id="gate", rule_revision="rev-a",
            severity=Severity.WARNING, title="Person in restricted zone 'gate'", observed_utc=clock.utc_now(),
            boot_id=clock.boot_id, observed_mono_ns=clock.monotonic_ns(),
            reason="confirmed track 1 in restricted zone 'gate' for 1.0 s (threshold 1 s); identity not considered",
            payload='{"synthetic": true}', notifiable=True)).incident_id
    finally:
        opened.close()


@pytest.fixture
def wal_store(tmp_path, beta1_code) -> Path:
    """A beta.1 database whose latest committed record is still in the write-ahead log: the beta.1 process that
    recorded it was killed right after the commit (nothing closed, nothing checkpointed)."""
    folder = tmp_path / "data"
    folder.mkdir()
    path = beta1_store(folder)
    beta1(beta1_code, "record", path, "lab", "--kill", expect=KILLED)
    assert os.path.getsize(f"{path}-wal") > 0
    alone = tmp_path / "the-database-file-alone"
    alone.mkdir()
    shutil.copy2(path, alone / "sentinel.db")
    assert incidents(alone / "sentinel.db", file_alone=True) == STORE  # the latest record is in the log only
    assert incidents(path) == [*STORE, IN_THE_WAL]
    return path


# ---------------------------------------------------------------- the copy, and going back to beta.1 with it


def test_a_beta1_database_is_copied_and_the_copy_verified_before_it_is_migrated(wal_store) -> None:
    upgrade = upgraded(wal_store)
    assert upgrade is not None, "the database was migrated and no copy of it as it was exists"
    assert (upgrade.from_version, upgrade.to_version) == (3, SCHEMA_VERSION)
    copy, record = upgrade.backup.path, upgrade.backup.record
    folder = backup.directory_of(wal_store)
    assert folder == wal_store.parent / "upgrade-backups" and stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert listing(folder) == [copy.name, record.name]  # no unfinished copy, journal, -wal or -shm beside them
    assert copy.name.startswith("sentinel.db.schema3.") and copy.name.endswith(".backup")
    assert {stat.S_IMODE(os.stat(path).st_mode) for path in (copy, record)} == {0o600}
    # the copy is the database as beta.1 left it: schema 3, with the record that was only in the write-ahead log
    assert schema(copy) == 3 and incidents(copy, file_alone=True) == [*STORE, IN_THE_WAL]
    assert listing(folder) == [copy.name, record.name]  # reading it left nothing behind
    # the database itself was then migrated, with every record
    assert schema(wal_store) == SCHEMA_VERSION and incidents(wal_store) == [*STORE, IN_THE_WAL]
    facts = json.loads(record.read_text(encoding="utf-8"))
    assert {key: facts[key] for key in ("format", "format_version", "database", "backup", "schema_version",
                                        "made_before_upgrade_to", "integrity_check", "foreign_key_check")} == {
        "format": "sentinel-database-backup", "format_version": 1, "database": "sentinel.db", "backup": copy.name,
        "schema_version": 3, "made_before_upgrade_to": SCHEMA_VERSION, "integrity_check": "ok",
        "foreign_key_check": "ok"}
    assert facts["sha256"] == sha(copy) and facts["bytes"] == copy.stat().st_size and facts["rows"]["incidents"] == 8
    assert "new, empty data directory" in facts["restore"]
    again = backup.verify(record)
    assert (again.sha256, again.schema_version, again.rows) == (sha(copy), 3, facts["rows"])
    assert upgrade.report() == {"from_schema": 3, "to_schema": SCHEMA_VERSION, "backup": f"upgrade-backups/{copy.name}",
                                "backup_kept_from_earlier_attempt": False, "backup_sha256": sha(copy)}
    assert upgraded(wal_store) is None and len(kept(wal_store)) == 1  # at this build's schema: opened as before


def test_the_copy_restored_into_a_disposable_folder_runs_under_the_released_beta1(wal_store, beta1_code, tmp_path) -> None:
    upgrade = upgraded(wal_store)
    assert "is newer than this build (3)" in beta1(beta1_code, "list", wal_store, expect=1)  # no way back in place
    assert upgrade is not None, "beta.1 refuses the upgraded database, and no copy of it as it was exists"
    restored = tmp_path / "restored" / "sentinel.db"
    restored.parent.mkdir()
    shutil.copy2(upgrade.backup.path, restored)
    read = beta1(beta1_code, "list", restored)
    assert (read["version"], read["code_schema"], read["schema"]) == ("2.0.0b1", 3, 3)
    assert [incident for incident, _ in read["incidents"]] == [*STORE, IN_THE_WAL]  # the latest committed record too
    beta1(beta1_code, "ack", restored, IN_THE_WAL)  # and beta.1 writes to it again
    beta1(beta1_code, "record", restored, "yard2")
    read = beta1(beta1_code, "list", restored)
    assert [incident for incident, _ in read["incidents"]] == [*STORE, IN_THE_WAL, "inc-yard2-beta1"]
    assert dict(map(tuple, read["incidents"]))[IN_THE_WAL] == "acknowledged"
    assert backup.verify(upgrade.backup.record).sha256 == upgrade.backup.sha256  # the kept copy is as it was


# ---------------------------------------------------------------- both commands that open a retained database


def test_sentinel_incident_ack_backs_an_earlier_builds_database_up_before_it_writes(tmp_path, capsys) -> None:
    path = beta1_store(tmp_path)
    assert cli.main(["incident", "ack", "inc-door-queued", "--data-dir", str(tmp_path)]) == 0
    said = json.loads(capsys.readouterr().out)
    [record] = kept(path)
    copy = backup.verify(record)
    assert said["outcome"] == "acknowledged" and said["database_upgrade"] == {
        "from_schema": 3, "to_schema": SCHEMA_VERSION, "backup": f"upgrade-backups/{copy.path.name}",
        "backup_kept_from_earlier_attempt": False, "backup_sha256": copy.sha256}
    connection = sqlite3.connect(f"{copy.path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    try:  # the copy holds the incident as it was before this command: open, not acknowledged
        assert connection.execute("SELECT status FROM incidents WHERE incident_id = 'inc-door-queued'").fetchone() == (
            "open",)
    finally:
        connection.close()
    assert cli.main(["incident", "ack", "inc-yard-sent", "--data-dir", str(tmp_path)]) == 0
    assert "database_upgrade" not in json.loads(capsys.readouterr().out) and len(kept(path)) == 1  # nothing to upgrade



@pytest.mark.parametrize("incident, state", [("inc-not-there", None), ("inc-door-queued", "resolved")])
def test_a_refused_acknowledgement_after_the_upgrade_says_so_and_names_the_copy(tmp_path, capsys, incident, state) -> None:
    """The acknowledging command opens (and so upgrades) the database before it looks the incident up. When it then
    refuses (an ID not in the database, an incident that cannot be acknowledged), the database has been upgraded all
    the same: the refusal must not say that nothing changed, and must name the copy, which no later command can (the
    next open finds nothing to upgrade)."""
    path = beta1_store(tmp_path)
    if state is not None:
        connection = sqlite3.connect(path)
        connection.execute("UPDATE incidents SET status = ? WHERE incident_id = ?", (state, incident))
        connection.commit()
        connection.close()
    assert cli.main(["incident", "ack", incident, "--data-dir", str(tmp_path)]) == 1
    said = capsys.readouterr()
    [record] = kept(path)
    copy = backup.verify(record)
    assert schema(path) == SCHEMA_VERSION and said.out == ""
    assert said.err.startswith("incident ack: unknown_incident" if state is None else "incident ack: not_acknowledgeable")
    assert "nothing changed" not in said.err, said.err
    assert (f"the database was upgraded from schema 3 to schema {SCHEMA_VERSION} first; a verified copy of it as it "
            f"was: upgrade-backups/{copy.path.name} (SHA-256 {copy.sha256})") in said.err, said.err
    assert cli.main(["incident", "ack", "inc-yard-sent", "--data-dir", str(tmp_path)]) == 0  # nothing more to upgrade
    assert "database_upgrade" not in json.loads(capsys.readouterr().out) and kept(path) == [record]

def run_started_on(folder: Path):
    """``sentinel run``'s own start (assemble) on that data directory, with stand-in devices."""
    sys.path.insert(0, str(Path(__file__).parent))  # the runtime tests' stand-in devices, beside this file
    from test_demo_runtime import ThreadedSource, fake_devices, make_config

    return assemble(make_config(), RunOptions(folder, folder / "x.engine"), fake_devices(ThreadedSource()), FakeClock())


def test_sentinel_run_on_an_earlier_builds_data_directory_backs_it_up_and_says_where(tmp_path) -> None:
    path = beta1_store(tmp_path)
    assembly = run_started_on(tmp_path)
    try:
        [record] = kept(path)
        copy = backup.verify(record)
        assert assembly.startup["database_upgrade"] == {
            "from_schema": 3, "to_schema": SCHEMA_VERSION, "backup": f"upgrade-backups/{copy.path.name}",
            "backup_kept_from_earlier_attempt": False, "backup_sha256": copy.sha256}
        assert schema(copy.path) == 3 and incidents(copy.path, file_alone=True) == STORE
    finally:
        assembly.database.close()
    assembly = run_started_on(tmp_path)  # the next start: nothing to upgrade, nothing said, no second copy
    assembly.database.close()
    assert "database_upgrade" not in assembly.startup and len(kept(path)) == 1



def test_a_run_refused_after_the_upgrade_still_names_the_copy(tmp_path, capsys, monkeypatch) -> None:
    """``sentinel run`` upgrades the database early in its start. A refusal after that (here the snapshot folder; an
    interruption the same) used to print only its label, and the next start finds nothing to upgrade: the only
    report of the upgrade and of its copy was lost."""
    sys.path.insert(0, str(Path(__file__).parent))
    from test_demo_runtime import ThreadedSource, fake_devices

    from sentinel.incidents import snapshots

    def unusable(self):
        raise snapshots.SnapshotDirectoryError("snapshot_dir_not_private")

    monkeypatch.setattr(snapshots.SnapshotStore, "open", unusable)
    data = tmp_path / "data"
    data.mkdir()
    path = beta1_store(data)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    code = cli.main(["run", str(config), "--data-dir", str(data), "--engine", str(tmp_path / "x.engine"),
                     "--status-port", "0", "--snapshots"], devices=fake_devices(ThreadedSource()))
    said = capsys.readouterr()
    [record] = kept(path)
    copy = backup.verify(record)
    assert code == 1 and schema(path) == SCHEMA_VERSION
    assert said.err.splitlines()[0] == "run: snapshots: snapshot_dir_not_private", said.err
    assert (f"run: the database was upgraded from schema 3 to schema {SCHEMA_VERSION} first; a verified copy of it as "
            f"it was: upgrade-backups/{copy.path.name} (SHA-256 {copy.sha256})") in said.err.splitlines(), said.err


def test_an_interrupted_start_after_the_upgrade_still_names_the_copy(tmp_path, monkeypatch) -> None:
    """The same for an interruption (Ctrl-C while a model loads): what ``assemble`` raises carries the report."""
    path = beta1_store(tmp_path)
    from sentinel.incidents import snapshots

    def interrupt(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(snapshots.SnapshotStore, "open", interrupt)
    sys.path.insert(0, str(Path(__file__).parent))
    from test_demo_runtime import ThreadedSource, fake_devices, make_config

    from sentinel.incidents.snapshots import SnapshotPolicy

    with pytest.raises(KeyboardInterrupt) as raised:
        assemble(make_config(), RunOptions(tmp_path, tmp_path / "x.engine", snapshots=SnapshotPolicy()),
                 fake_devices(ThreadedSource()), FakeClock())
    [record] = kept(path)
    copy = backup.verify(record)
    assert getattr(raised.value, "database_upgrade", None) == {
        "from_schema": 3, "to_schema": SCHEMA_VERSION, "backup": f"upgrade-backups/{copy.path.name}",
        "backup_kept_from_earlier_attempt": False, "backup_sha256": copy.sha256}


def free_port() -> int:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.parametrize("failure", ["interrupted", "control_key_unwritable"])
def test_the_run_command_names_the_copy_when_it_stops_after_the_upgrade(tmp_path, capsys, monkeypatch, failure) -> None:
    """What the operator reads from ``sentinel run`` itself, for an interruption during its start and for a control
    key it cannot write (after assemble, before the run starts): the label, then the upgrade and its copy."""
    sys.path.insert(0, str(Path(__file__).parent))
    from test_demo_runtime import ThreadedSource, fake_devices

    from sentinel.incidents import snapshots

    arguments = []
    if failure == "interrupted":
        def interrupt(self):
            raise KeyboardInterrupt

        monkeypatch.setattr(snapshots.SnapshotStore, "open", interrupt)
        arguments = ["--status-port", "0", "--snapshots"]
    else:
        def unwritable(directory, key):
            raise PermissionError("not writable")

        monkeypatch.setattr(status_page, "write_control_key", unwritable)
        arguments = ["--status-port", str(free_port()), "--feature-controls"]
    data = tmp_path / "data"
    data.mkdir()
    path = beta1_store(data)
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    code = cli.main(["run", str(config), "--data-dir", str(data), "--engine", str(tmp_path / "x.engine"), *arguments],
                    devices=fake_devices(ThreadedSource()))
    said = capsys.readouterr()
    [record] = kept(path)
    copy = backup.verify(record)
    lines = said.err.splitlines()
    sentence = (f"run: the database was upgraded from schema 3 to schema {SCHEMA_VERSION} first; a verified copy of it "
                f"as it was: upgrade-backups/{copy.path.name} (SHA-256 {copy.sha256})")
    if failure == "interrupted":
        assert code == 130 and lines == ["run: interrupted during startup", sentence], said.err
    else:
        assert code == 1 and lines == ["run: control_key_unwritable:PermissionError", sentence], said.err


def test_a_damaged_record_beside_the_copies_never_stops_an_upgrade(tmp_path) -> None:
    """A record in upgrade-backups/ that is JSON but not an object (or nested too deeply to read) is not a copy's
    record: it is passed over, as an unreadable one is. It ended the open with an unlabelled AttributeError (or
    RecursionError), at every attempt, so the database could never be upgraded."""
    path = beta1_store(tmp_path)
    folder = tmp_path / "upgrade-backups"
    folder.mkdir(mode=0o700)
    (folder / "sentinel.db.schema3.20261101T000000Z.backup.json").write_text("[]")
    (folder / "sentinel.db.schema3.20261101T000001Z.backup.json").write_text("[" * 200000 + "]" * 200000)
    (folder / "sentinel.db.schema2.20261101T000002Z.backup.json").write_text("null")
    upgrade = upgraded(path)
    assert upgrade is not None and schema(path) == SCHEMA_VERSION and not upgrade.backup.reused
    assert "earlier_backups" not in upgrade.report() and backup.verify(upgrade.backup.record).schema_version == 3
    for damaged in ("sentinel.db.schema3.20261101T000000Z.backup.json", "sentinel.db.schema2.20261101T000002Z.backup.json"):
        with pytest.raises(backup.BackupFailed, match="record_not_recognised"):  # checked again: said, not raised as is
            backup.verify(folder / damaged)

def test_a_new_database_one_of_this_schema_and_a_newer_one_get_no_copy(tmp_path) -> None:
    new = tmp_path / "new" / "sentinel.db"
    opened = Database.open(new)
    assert opened.upgrade is None
    opened.close()
    assert upgraded(new) is None and listing(new.parent) == ["sentinel.db", "sentinel.db.lock"]
    newer = sqlite3.connect(new)
    newer.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    newer.close()
    with pytest.raises(DatabaseError, match="newer than this build"):
        Database.open(new, create=False)
    assert "upgrade-backups" not in listing(new.parent)


# ---------------------------------------------------------------- no verified copy: no migration


def full(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    target.execute("CREATE TABLE partly (written INTEGER)")
    raise sqlite3.OperationalError("database or disk is full")


def denied(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    raise PermissionError(13, "Permission denied")


def altered(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    source.backup(target)
    target.execute("UPDATE incidents SET title = 'not what the database holds' WHERE incident_id = 'inc-door-queued'")
    target.commit()


def torn(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    source.backup(target)
    (name,) = target.execute("PRAGMA database_list").fetchone()[2:3]
    size = os.path.getsize(name)
    with open(name, "r+b") as handle:  # the copy's pages are damaged on their way to the disk: every page but the first
        handle.seek(4096)
        handle.write(b"\xa5" * (size - 4096))


@pytest.mark.parametrize("fault, cause", [
    (full, "full"), (denied, "permission_denied"), (altered, "not_verified:content"), (torn, "not_verified:"),
    ("no room", "full"), ("a file in the folder's place", "backup_directory_not_usable"),
    ("a link in the folder's place", "backup_directory_not_usable"),
    ("a broken cross-link in the database", "not_verified:foreign_key_check"),
])
def test_when_the_copy_cannot_be_made_or_verified_nothing_is_migrated(tmp_path, monkeypatch, capsys, fault, cause) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    path = beta1_store(folder)
    place, elsewhere = backup.directory_of(path), tmp_path / "elsewhere"
    with monkeypatch.context() as patched:
        if callable(fault):
            patched.setattr(database.backup, "before_upgrade", functools.partial(backup.before_upgrade, copy=fault))
        elif fault == "no room":
            patched.setattr(backup.os, "statvfs", lambda where: SimpleNamespace(f_bavail=10, f_frsize=4096))
        elif fault == "a file in the folder's place":
            place.write_text("not a folder")
        elif fault == "a link in the folder's place":
            elsewhere.mkdir()
            place.symlink_to(elsewhere, target_is_directory=True)
        else:
            connection = sqlite3.connect(path)  # foreign keys off, as any tool's connection: evidence of no incident
            connection.execute("UPDATE incident_evidence SET incident_id = 'inc-that-never-was' WHERE evidence_seq = 1")
            connection.commit()
            connection.close()
        before = digest(path)
        with pytest.raises(UpgradeBackupFailed, match=cause) as refused:
            Database.open(path, create=False)
        assert refused.value.version == 3 and "the database was not changed" in str(refused.value)
        # nothing was migrated, and no unfinished copy is left
        assert schema(path) == 3 and digest(path) == before and incidents(path) == STORE
        left = listing(place) if place.is_dir() and not place.is_symlink() else []
        assert left == [] and (not elsewhere.exists() or listing(elsewhere) == [])
        # the commands say so and change nothing: `sentinel incident ack`, and `sentinel run`
        assert cli.main(["incident", "ack", "inc-door-queued", "--data-dir", str(folder)]) == 1
        said = capsys.readouterr()
        assert said.out == "" and f"incident ack: upgrade_backup_failed:{cause}" in said.err
        assert "nothing was changed" in said.err
        with pytest.raises(StartupRefused, match=r"database: the database \(schema 3\) was not upgraded to schema"):
            run_started_on(folder)
        assert schema(path) == 3 and digest(path) == before
    if callable(fault) or fault == "no room":  # the cause gone: the next open copies, verifies and migrates
        upgrade = upgraded(path)
        assert upgrade is not None and not upgrade.backup.reused and schema(path) == SCHEMA_VERSION
        assert backup.verify(upgrade.backup.record) and incidents(upgrade.backup.path, file_alone=True) == STORE



@pytest.mark.skipif(os.geteuid() == 0, reason="file permissions do not bind root")
def test_a_data_directory_that_can_be_written_but_not_read_is_refused_first_and_upgraded_once_it_can(
        wal_store, beta1_code, tmp_path, capsys) -> None:
    """Entry 16's follow-up (a). The copy's folder entry is made durable by a sync of the data directory, which needs
    to open it for reading. In a data directory that can be written and searched but not read (mode 0300; a
    disposable one here) that sync fails: the open made the copies' folder first and then refused with
    "permission_denied", as if a verified backup could not be made. Now it is refused before anything is made, with
    what to do; nothing is changed. Once the directory can be read, the next attempt copies, verifies, syncs and
    migrates, the record still only in the write-ahead log included."""
    folder = wal_store.parent
    before = digest(wal_store)
    folder.chmod(0o300)
    try:
        with pytest.raises(UpgradeBackupFailed) as refused:
            upgraded(wal_store)
        assert refused.value.cause == "data_directory_not_readable"
        assert "read permission" in str(refused.value) and "the database was not changed" in str(refused.value)
        assert cli.main(["incident", "ack", "inc-door-queued", "--data-dir", str(folder)]) == 1
        said = capsys.readouterr().err
        assert "incident ack: upgrade_backup_failed:data_directory_not_readable" in said, said
        assert f"chmod u+r {folder}" in said and "nothing was changed" in said, said
        with pytest.raises(StartupRefused, match="data_directory_not_readable.*read permission"):
            run_started_on(folder)
        assert not os.path.lexists(folder / "upgrade-backups")  # refused before anything was made
    finally:
        folder.chmod(0o700)
    assert schema(wal_store) == 3 and digest(wal_store) == before and incidents(wal_store) == [*STORE, IN_THE_WAL]
    upgrade = upgraded(wal_store)  # access returned: the retry
    assert upgrade is not None and not upgrade.backup.reused and schema(wal_store) == SCHEMA_VERSION
    copy = backup.verify(upgrade.backup.record)
    assert incidents(copy.path, file_alone=True) == [*STORE, IN_THE_WAL]  # the record that was only in the log
    restored = tmp_path / "restored-after-access" / "sentinel.db"
    restored.parent.mkdir()
    shutil.copy2(copy.path, restored)
    read = beta1(beta1_code, "list", restored)
    assert read["schema"] == 3 and [incident for incident, _ in read["incidents"]] == [*STORE, IN_THE_WAL]


# ---------------------------------------------------------------- an interrupted migration

def test_interrupted_backup_publication_retries_without_space_for_a_second_image(
        wal_store, beta1_code, tmp_path, monkeypatch) -> None:
    interrupted(wal_store, "after_backup_data")
    directory = backup.directory_of(wal_store)
    [image] = directory.glob("*.backup")
    original = sha(image)
    assert not kept(wal_store) and schema(wal_store) == 3
    # Space for a small record, less than the original image or the full-copy admission floor.
    assert image.stat().st_size > 16_384
    monkeypatch.setattr(backup.os, "statvfs", lambda path: SimpleNamespace(f_bavail=4, f_frsize=4096))
    result = upgraded(wal_store)
    assert result is not None and result.backup.reused and result.backup.path == image
    [record] = kept(wal_store)
    assert backup.verify(record).sha256 == original
    assert list(directory.glob("*.backup")) == [image]
    restored = tmp_path / "retry-restored" / "sentinel.db"
    restored.parent.mkdir()
    shutil.copy2(image, restored)
    old = beta1(beta1_code, "list", restored)
    assert old["schema"] == 3 and [ident for ident, _ in old["incidents"]] == [*STORE, IN_THE_WAL]
    assert upgraded(wal_store) is None and kept(wal_store) == [record]


def test_a_retry_after_interrupted_publication_backs_up_the_current_source(wal_store, beta1_code) -> None:
    interrupted(wal_store, "after_backup_data")
    [old] = backup.directory_of(wal_store).glob("*.backup")
    original = sha(old)
    beta1(beta1_code, "record", wal_store, "yard2")
    result = upgraded(wal_store)
    assert result is not None and result.backup.path != old
    assert "inc-yard2-beta1" in incidents(backup.verify(result.backup.record).path, file_alone=True)
    assert sha(old) == original


def test_a_corrupt_staged_copy_cannot_authorize_a_migration(wal_store, monkeypatch) -> None:
    interrupted(wal_store, "after_backup_data")
    directory = backup.directory_of(wal_store)
    [image] = directory.glob("*.backup")
    with image.open("ab") as handle:
        handle.write(b"damaged in storage")
    damaged = sha(image)
    monkeypatch.setattr(backup.os, "statvfs", lambda path: SimpleNamespace(f_bavail=4, f_frsize=4096))
    with pytest.raises(UpgradeBackupFailed, match="full"):
        upgraded(wal_store)
    assert schema(wal_store) == 3 and incidents(wal_store) == [*STORE, IN_THE_WAL]
    assert sha(image) == damaged and kept(wal_store) == []


def test_reusing_a_completed_copy_frees_only_this_databases_abandoned_scratch(wal_store) -> None:
    interrupted(wal_store, "after_backup")
    [record] = kept(wal_store)
    own = record.parent / "sentinel.db.schema3.20260101T000000Z.backup.incomplete"
    other = record.parent / "second.db.schema3.20260101T000000Z.backup.incomplete"
    own.write_bytes(b"unfinished data")
    other.write_bytes(b"another writer's unfinished data")
    result = upgraded(wal_store)
    assert result.backup.reused and result.backup.record == record
    assert not own.exists()
    assert other.read_bytes() == b"another writer's unfinished data"


def test_a_visible_record_after_a_failed_directory_sync_must_be_synced_on_retry(wal_store, monkeypatch) -> None:
    directory = backup.directory_of(wal_store)
    fsync = backup._fsync

    def fail_published_sync(path):
        if path == directory and backup.records(directory):
            raise OSError(errno.EIO, "synthetic final directory sync failure")
        fsync(path)

    with monkeypatch.context() as fault:
        fault.setattr(backup, "_fsync", fail_published_sync)
        for _ in range(2):
            with pytest.raises(UpgradeBackupFailed, match="io_error"):
                upgraded(wal_store)
            assert schema(wal_store) == 3 and len(kept(wal_store)) == 1
    [image] = directory.glob("*.backup")
    result = upgraded(wal_store)
    assert result.backup.reused and result.backup.path == image
    assert backup.verify(result.backup.record).sha256 == sha(image)


@pytest.mark.parametrize("point, left_at", [("after_backup", 3), ("in_migration_4", 3), ("after_migration_4", 4),
                                            ("in_migration_5", 4)])
def test_the_verified_copy_is_kept_through_an_interrupted_migration(wal_store, beta1_code, tmp_path, point, left_at) -> None:
    interrupted(wal_store, point)
    [record] = kept(wal_store)
    first = backup.verify(record)
    assert first.schema_version == 3 and listing(record.parent) == [first.path.name, record.name]
    assert schema(wal_store) == left_at and incidents(wal_store) == [*STORE, IN_THE_WAL]  # nothing half-applied

    upgrade = upgraded(wal_store)  # the next attempt
    assert schema(wal_store) == SCHEMA_VERSION and incidents(wal_store) == [*STORE, IN_THE_WAL]
    recorded = record_next(wal_store)  # every earlier record is there, and the next incident is recorded after them
    assert incidents(wal_store) == [*STORE, IN_THE_WAL, recorded]
    assert backup.verify(record).sha256 == first.sha256 == sha(first.path)  # the verified original, as it was
    if left_at == 3:  # the database was still what the copy holds: that copy is kept, and no second one is made
        assert upgrade.backup.reused and upgrade.backup.path == first.path and kept(wal_store) == [record]
        assert upgrade.report()["backup_kept_from_earlier_attempt"] is True
    else:  # migration 4 had committed: a copy of the database as it was then, beside the first
        assert not upgrade.backup.reused and upgrade.from_version == 4 and kept(wal_store) == [record,
                                                                                               upgrade.backup.record]
        assert backup.verify(upgrade.backup.record).schema_version == 4
        # no released build writes schema 4: the report names the first copy too, the way back to beta.1
        assert upgrade.report()["earlier_backups"] == [{"schema": 3, "backup": f"upgrade-backups/{first.path.name}",
                                                        "backup_sha256": first.sha256}]
    restored = tmp_path / "restored" / "sentinel.db"  # and the first copy is still the way back to beta.1
    restored.parent.mkdir()
    shutil.copy2(first.path, restored)
    read = beta1(beta1_code, "list", restored)
    assert read["schema"] == 3 and [incident for incident, _ in read["incidents"]] == [*STORE, IN_THE_WAL]


def test_when_beta1_wrote_again_before_the_next_attempt_a_fresh_copy_is_made_beside_the_first(wal_store, beta1_code,
                                                                                               tmp_path) -> None:
    interrupted(wal_store, "in_migration_4")  # the copy was made; the database is still beta.1's
    [first_record] = kept(wal_store)
    first = backup.verify(first_record)
    beta1(beta1_code, "record", wal_store, "yard2")  # beta.1 accepts new writes on it
    assert schema(wal_store) == 3 and incidents(wal_store) == [*STORE, IN_THE_WAL, "inc-yard2-beta1"]

    upgrade = upgraded(wal_store)
    assert not upgrade.backup.reused and kept(wal_store) == [first_record, upgrade.backup.record]
    fresh = backup.verify(upgrade.backup.record)
    assert incidents(fresh.path, file_alone=True) == [*STORE, IN_THE_WAL, "inc-yard2-beta1"]
    # the earlier copy is preserved, byte for byte, and still verifies
    assert backup.verify(first_record).sha256 == first.sha256 == sha(first.path)
    assert incidents(first.path, file_alone=True) == [*STORE, IN_THE_WAL]
    restored = tmp_path / "restored" / "sentinel.db"
    restored.parent.mkdir()
    shutil.copy2(fresh.path, restored)
    read = beta1(beta1_code, "list", restored)
    assert [incident for incident, _ in read["incidents"]] == [*STORE, IN_THE_WAL, "inc-yard2-beta1"]


def test_after_beta1_wrote_again_and_a_later_upgrade_was_interrupted_only_the_newest_beta1_copy_is_named(
        wal_store, beta1_code, tmp_path) -> None:
    """Two copies of schema 3: the first, then a fresh one after beta.1 wrote again. A later attempt interrupted once
    migration 4 had committed leaves the database at schema 4; the next one names the way back to beta.1. Both schema-3
    copies were named in the same words, the stale first one first; only the newest is the way back."""
    interrupted(wal_store, "in_migration_4")
    [stale_record] = kept(wal_store)
    beta1(beta1_code, "record", wal_store, "yard2")
    interrupted(wal_store, "after_migration_4")  # a fresh schema-3 copy, then migration 4 commits
    stale_record_, fresh_record = kept(wal_store)
    assert stale_record_ == stale_record and schema(wal_store) == 4
    fresh = backup.verify(fresh_record)
    assert fresh.schema_version == 3 and "inc-yard2-beta1" in incidents(fresh.path, file_alone=True)
    upgrade = upgraded(wal_store)
    assert upgrade.from_version == 4 and upgrade.report()["earlier_backups"] == [
        {"schema": 3, "backup": f"upgrade-backups/{fresh.path.name}", "backup_sha256": fresh.sha256}]
    restored = tmp_path / "restored" / "sentinel.db"
    restored.parent.mkdir()
    shutil.copy2(fresh.path, restored)
    read = beta1(beta1_code, "list", restored)
    assert [incident for incident, _ in read["incidents"]] == [*STORE, IN_THE_WAL, "inc-yard2-beta1"]

def test_an_unfinished_or_unrecorded_or_damaged_copy_is_never_relied_on(tmp_path) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    path = beta1_store(folder)
    place = backup.directory_of(path)
    place.mkdir(mode=0o755)  # as a restore from an archive might leave it: made private again
    unfinished = place / "sentinel.db.schema3.20261101T000000Z.backup.incomplete"
    unfinished.write_bytes(b"a copy a stop interrupted")
    unrecorded = place / "sentinel.db.schema3.20261101T000001Z.backup"  # renamed, the stop came before its record
    shutil.copy2(path, unrecorded)
    interrupted(path, "after_backup")
    assert stat.S_IMODE(os.stat(place).st_mode) == 0o700 and not unfinished.exists() and unrecorded.exists()
    [record] = kept(path)
    damaged = backup.verify(record).path
    with open(damaged, "r+b") as handle:  # the kept copy is damaged afterwards (a failing disk)
        handle.seek(5000)
        handle.write(bytes(byte ^ 0xFF for byte in damaged.read_bytes()[5000:5064]))
    with pytest.raises(backup.BackupFailed, match="not_verified:bytes"):
        backup.verify(record)
    upgrade = upgraded(path)  # not relied on: a new verified copy is made, and nothing is deleted
    assert not upgrade.backup.reused and upgrade.backup.path not in (damaged, unrecorded)
    assert backup.verify(upgrade.backup.record) and damaged.exists() and unrecorded.exists()
    assert len(kept(path)) == 2 and schema(path) == SCHEMA_VERSION


# ---------------------------------------------------------------- outside Earlier runs


def test_copies_and_unfinished_copies_are_never_listed_as_earlier_runs(tmp_path, capsys) -> None:
    root = tmp_path / "records"
    earlier, current = root / "obs-20261120T090000Z" / "db", root / "obs-20261129T090000Z" / "db"
    earlier.mkdir(parents=True)
    path = beta1_store(earlier)
    Database.open(current / "sentinel.db").close()
    runs = status_page.RunRecords(root=root, current=current.parent.name, data="db", database="sentinel.db")
    before = status_page.read_earlier(runs)
    assert cli.main(["incident", "ack", "inc-door-queued", "--data-dir", str(earlier)]) == 0  # upgrades that run's
    capsys.readouterr()
    place = backup.directory_of(path)
    [record] = kept(path)
    (place / "sentinel.db.schema3.20261129T000000Z.backup.incomplete").write_bytes(b"a copy a stop interrupted")
    assert [name for name, _ in runs.earlier(None)] == ["obs-20261120T090000Z"]
    assert runs.earlier(None)[0][1] == path  # the run's own database, never a copy of it
    after = status_page.read_earlier(runs)
    assert (after["runs"], after["unreadable"], after["older_runs"]) == (1, [], 0) == (
        before["runs"], before["unreadable"], before["older_runs"])
    assert [item["incident_id"] for item in after["recent"]] == [item["incident_id"] for item in before["recent"]]
    assert len(after["recent"]) == len(STORE)  # each incident once: the copy's are not listed beside the run's
    assert {part for _, part, *_ in status_page.earlier_signature(runs)} == {"sentinel.db", "sentinel.db-wal"}
    assert listing(earlier.parent) == ["db"] and "upgrade-backups" in listing(earlier)
    assert backup.verify(record)


# ---------------------------------------------------------------- the digest


def test_the_content_digest_follows_what_the_database_holds_not_how_its_pages_lie(tmp_path) -> None:
    path = beta1_store(tmp_path)
    connection = sqlite3.connect(path)
    try:
        first, rows = backup.content_digest(connection)
        assert rows["incidents"] == 7 and rows["incident_evidence"] == 8 and backup.content_digest(connection)[0] == first
        copy = sqlite3.connect(tmp_path / "copy.db")
        connection.backup(copy)
        assert backup.content_digest(copy) == (first, rows)
        copy.close()
        connection.execute("VACUUM")  # the pages move; the content does not
        assert backup.content_digest(connection) == (first, rows)
        connection.execute("UPDATE incidents SET title = title || '.' WHERE incident_id = 'inc-door-queued'")
        connection.commit()
        changed, same_counts = backup.content_digest(connection)
        assert changed != first and same_counts == rows
    finally:
        connection.close()
