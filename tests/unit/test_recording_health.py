"""Beta.2 R6: a failed incident write is visible in the runtime's own status, even while the database cannot be
written or read; low headroom is visible before writes fail; a resumption says what the interruption cost.

The storage errors are real unless a test says otherwise: SQLite's own SQLITE_READONLY (a database file the process
may not write; ``PRAGMA query_only`` on the writer's connection), SQLite's own SQLITE_FULL (``PRAGMA max_page_count``),
the kernel's EACCES (a folder the process may not write), and, inside an unprivileged user and mount namespace, the
kernel's ENOSPC (a full tmpfs) and EROFS (a tmpfs mounted read-only). Simulated: a commit whose return was lost
(FlakyIncidents) and statvfs readings of low inodes, a read-only flag or a failed read. A volume cannot be remounted
read-only under an open database without privileges (the kernel answers EBUSY while a file is open for writing), so
"read-only while running" is SQLite's read-only refusal, and the read-only volume is the one a runtime starts on.

``write_health`` is imported inside the tests that use it, so that the checks of nearby defects also run, and fail
for their own reasons, on a build without it.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from sentinel import demo_runtime  # noqa: E402
from sentinel.demo_runtime import RunOptions, StartupRefused, assemble  # noqa: E402
from sentinel.incidents.service import RevisionConflict  # noqa: E402
from sentinel.media.clock import FakeClock  # noqa: E402
from sentinel.status_page import build_status, read_store, status_regions  # noqa: E402
from sentinel.storage.database import Database  # noqa: E402
from test_demo_runtime import PERSON, T0, Harness, RawTrack, ThreadedSource, fake_devices, make_config  # noqa: E402

CHILD = Path(__file__).with_name("recording_volume_child.py")
SRC = Path(__file__).resolve().parents[2] / "src"
RUNNER = Path(__file__).resolve().parents[2] / "benchmarks" / "runner"
OTHER = [RawTrack(2, 100.0, 100.0, 200.0, 400.0, 0.9)]
BOTH = PERSON + [RawTrack(2, 300.0, 100.0, 400.0, 400.0, 0.9)]
INSERT = "INSERT INTO observations (observation_id, incident_id, outcome, recorded_utc) VALUES (?, NULL, 'x', 'y')"
needs_permissions = pytest.mark.skipif(os.geteuid() == 0, reason="file permissions do not bind root")


def wh() -> Any:
    from sentinel.storage import write_health

    return write_health


def monitored(**options: Any) -> Any:
    """What ``sentinel run`` gives its runtime (assemble: ``write_health.monitor``), for the Harness."""
    return lambda db, clock: wh().monitor(db, clock, **options)


def text(markup: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))).strip()


def page(h: Harness, db_path: Path | None = None) -> tuple[dict[str, Any], str, str]:
    """The status document, and the dashboard's incidents and health panels as text: the runtime's status first, then
    the page's own read of the database (the status page's order)."""
    snapshot = h.runtime.snapshot()
    status = build_status(snapshot, read_store(db_path or h.db.path, presence=snapshot.get("zone_presence")),
                          h.clock.utc_now())
    regions = status_regions(status)
    return status, text(regions["incidents"]), text(regions["health"])


def unreadable(tmp_path: Path) -> Path:
    garbage = tmp_path / "not-a-database.db"
    garbage.write_bytes(b"this is not an SQLite file" * 400)
    return garbage


# ---------------------------------------------------------------- the database's own errors (nearby defects)


def test_a_full_database_raises_its_own_error_and_not_a_failed_rollback(tmp_path: Path) -> None:
    """Real SQLITE_FULL: the database at its page limit. SQLite rolls such a transaction back itself, so the writer's
    own ROLLBACK must not run again: it raised "cannot rollback - no transaction is active" and hid why the write
    failed. The same writer works once there is room again."""
    db = Database.open(tmp_path / "sentinel.db")
    pages = db.connection.execute("PRAGMA page_count").fetchone()[0]
    db.connection.execute(f"PRAGMA max_page_count = {pages}")
    with pytest.raises(sqlite3.OperationalError) as failed:
        for n in range(10_000):
            with db.write() as c:
                c.execute(INSERT, (f"o-{n}",))
    assert str(failed.value) == "database or disk is full"
    assert not db.connection.in_transaction
    db.connection.execute("PRAGMA max_page_count = 1000000")
    with db.write() as c:
        c.execute(INSERT, ("after",))
    with db.read() as c:
        assert c.execute("SELECT count(*) FROM observations WHERE observation_id = 'after'").fetchone() == (1,)
    db.close()


@needs_permissions
def test_a_runtime_refuses_by_cause_to_start_on_storage_it_cannot_write(tmp_path: Path) -> None:
    """``sentinel run`` on a data folder it may not create, or a database whose folder it may not write (its log
    files cannot be created): a refusal by a fixed cause, as every startup refusal, instead of an error that escapes
    the command as a traceback (EACCES and SQLite's open failure are real)."""
    locked = tmp_path / "locked"
    locked.mkdir()
    Database.open(locked / "existing" / "sentinel.db").close()
    os.chmod(locked / "existing", 0o555)
    os.chmod(locked, 0o555)
    try:
        # SQLite opens the existing file read-only when it cannot create its log files, then refuses the first write
        for data, cause in ((locked / "data", "permission_denied"), (locked / "existing", "read_only")):
            with pytest.raises(StartupRefused) as refused:
                assemble(make_config(), RunOptions(data, tmp_path / "x.engine"), fake_devices(ThreadedSource()),
                         FakeClock())
            assert refused.value.label == f"database_unusable:{cause}"
    finally:
        os.chmod(locked, 0o755)
        os.chmod(locked / "existing", 0o755)


def test_the_incidents_panel_does_not_say_none_are_recorded_when_it_could_not_read_them(tmp_path: Path) -> None:
    """An incident is recorded, and the page's read of the database fails: "No incidents recorded." would state
    something the page does not know."""
    h = Harness(tmp_path)
    h.until_incident()
    status, panel, health = page(h, unreadable(tmp_path))
    assert status["database"] == {"state": "unavailable", "problem": "database_unreadable:DatabaseError"}
    assert "No incidents recorded." not in panel
    assert ("The incident records could not be read (database_unreadable:DatabaseError): whether any are recorded is "
            "not known here.") in panel


def test_real_storage_errors_are_named_by_a_fixed_cause_never_by_their_text(tmp_path: Path) -> None:
    w = wh()
    errors: dict[str, BaseException] = {}
    db = Database.open(tmp_path / "full" / "sentinel.db")
    db.connection.execute(f"PRAGMA max_page_count = {db.connection.execute('PRAGMA page_count').fetchone()[0]}")
    try:
        for n in range(10_000):
            with db.write() as c:
                c.execute(INSERT, (f"o-{n}",))
    except sqlite3.Error as exc:
        errors["full"] = exc
    db.connection.execute("PRAGMA query_only = ON")
    try:
        w.commit_probe(db)
    except sqlite3.Error as exc:
        errors["read_only"] = exc
    db.close()
    if os.geteuid() != 0:
        (tmp_path / "no-entry").mkdir(mode=0o555)
        try:
            os.open(tmp_path / "no-entry" / "x", os.O_WRONLY | os.O_CREAT)
        except OSError as exc:
            errors["permission_denied"] = exc
    try:
        os.open(tmp_path / "absent" / "x", os.O_RDONLY)
    except OSError as exc:
        errors["os_error"] = exc
    assert {cause: w.cause_of(exc) for cause, exc in errors.items()} == {cause: cause for cause in errors}
    assert w.cause_of(ValueError("a defect")) == "other" and w.cause_of(sqlite3.Error("?")) == "database_error"
    assert set(errors) >= {"full", "read_only", "os_error"}


# ---------------------------------------------------------------- the idle write check


def test_the_idle_write_check_commits_one_log_page_and_changes_no_record(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    h.until_incident()
    before = list(h.db.connection.iterdump())
    other = sqlite3.connect(h.db.path)
    version = other.execute("PRAGMA data_version").fetchone()[0]
    wal = Path(f"{h.db.path}-wal")
    size = wal.stat().st_size
    page_size = h.db.connection.execute("PRAGMA page_size").fetchone()[0]
    wh().commit_probe(h.db)
    assert wal.stat().st_size - size == page_size + 24  # one frame: a page and its header, as an incident's commit
    assert other.execute("PRAGMA data_version").fetchone()[0] != version  # a real commit, seen by another connection
    assert list(h.db.connection.iterdump()) == before  # no table, row or schema changed
    other.close()


def test_the_write_check_runs_when_idle_and_due_and_never_while_an_observation_waits() -> None:
    clock = FakeClock(utc=T0)
    refuse: list[bool] = [False]
    runs: list[int] = []

    def probe() -> None:
        runs.append(clock.monotonic_ns())
        if refuse[0]:
            raise sqlite3.OperationalError("attempt to write a readonly database")

    health = wh().RecordingHealth(clock, probe=probe, idle_s=60.0, failing_s=5.0)
    assert health.view()["recording"]["state"] == "unverified"
    assert health.probe_if_due(waiting=0)  # the first step's: a runtime learns about its database before any event
    assert not health.probe_if_due(waiting=0)
    clock.advance(59.9)
    assert not health.probe_if_due(waiting=0)
    clock.advance(0.1)
    assert health.probe_if_due(waiting=0)
    clock.advance(600.0)
    assert not health.probe_if_due(waiting=1)  # an observation waits: its retry is the evidence, no extra write
    health.observation_acknowledged(stored=True)  # a real commit postpones the check
    clock.advance(30.0)
    assert not health.probe_if_due(waiting=0)
    refuse[0] = True
    clock.advance(30.0)
    assert health.probe_if_due(waiting=0)  # fails: the interruption opens
    assert health.view()["recording"]["failing"]["first"] == "probe"
    clock.advance(4.9)
    assert not health.probe_if_due(waiting=0)
    clock.advance(0.1)
    assert health.probe_if_due(waiting=0)  # while writes fail, every failing_s, to find the recovery
    refuse[0] = False
    clock.advance(5.0)
    assert health.probe_if_due(waiting=0)
    view = health.view()["recording"]
    assert view["state"] == "ok" and view["last_interruption"]["resumed_by"] == "probe"
    assert view["probe"]["runs"] == len(runs) == 5 and view["probe"]["failures"] == 2
    assert view["last_interruption"]["interrupted_ms"] == 10_000 and view["last_interruption"]["attempts"] == 2


def test_the_idle_write_check_does_not_hold_the_loop_for_the_writer_s_busy_timeout_when_another_holds_the_lock(
        tmp_path: Path) -> None:
    """Review of R6: another connection (one that ignores Sentinel's writer lock file, as an operator's sqlite3 shell
    may) holds the database's write lock while nobody is in view (a real SQLITE_BUSY). The check finds it locked
    after a short wait; it must not stall the runtime loop for the writer's full busy timeout (5 s) each time it
    repeats. The writer's own timeout is unchanged for the records that follow."""
    from sentinel.storage.database import BUSY_TIMEOUT_MS

    h = Harness(tmp_path, recording=monitored())
    h.frame([])
    other = sqlite3.connect(h.db.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        held = []
        for advance in (60.0, 5.0):  # the check is due; then due again while writes fail
            started = time.perf_counter()
            h.idle(advance)
            held.append(time.perf_counter() - started)
        recording = h.runtime.snapshot()["components"]["incidents"]["recording"]
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert (recording["failing"]["cause"], recording["failing"]["attempts"]) == ("locked", 2)
    assert max(held) < 2.0, held  # was 5.0 s each: the writer's BUSY_TIMEOUT_MS
    assert recording["probe"]["max_ms"] < 2000
    assert h.db.connection.execute("PRAGMA busy_timeout").fetchone()[0] == BUSY_TIMEOUT_MS
    h.idle(5.0)
    assert h.runtime.snapshot()["components"]["incidents"]["recording"]["state"] == "ok"  # the lock went: it commits


def test_an_annotation_that_conflicts_is_not_a_database_that_refuses_writes() -> None:
    health = wh().RecordingHealth(FakeClock(utc=T0))
    health.annotation_failed(RevisionConflict("incident inc-1 changed during the transaction"))
    assert health.view()["recording"]["failing"] is None
    health.annotation_failed(sqlite3.OperationalError("database or disk is full"))
    failing = health.view()["recording"]["failing"]
    assert (failing["cause"], failing["first"], failing["annotations_lost"]) == ("full", "annotation", 1)


def test_an_annotation_that_fails_by_a_defect_is_not_a_database_that_refuses_writes(tmp_path: Path) -> None:
    """Review of R6: a broken constraint or a misused connection (real IntegrityError, ProgrammingError) is a defect
    of that write, not storage that refuses writes. SQLite's storage errors are: an operational error, and a damaged
    file (a real DatabaseError: not a database)."""
    defects: list[BaseException] = []
    memory = sqlite3.connect(":memory:")
    memory.execute("CREATE TABLE t (k PRIMARY KEY)")
    memory.execute("INSERT INTO t VALUES (1)")
    try:
        memory.execute("INSERT INTO t VALUES (1)")
    except sqlite3.IntegrityError as exc:
        defects.append(exc)
    memory.close()
    try:
        memory.execute("SELECT 1")
    except sqlite3.ProgrammingError as exc:
        defects.append(exc)
    assert len(defects) == 2
    health = wh().RecordingHealth(FakeClock(utc=T0))
    for exc in defects:
        health.annotation_failed(exc)
    assert health.view()["recording"]["failing"] is None
    damaged = sqlite3.connect(unreadable(tmp_path))
    with pytest.raises(sqlite3.DatabaseError) as corrupt:
        damaged.execute("SELECT count(*) FROM sqlite_master")
    damaged.close()
    assert type(corrupt.value) is sqlite3.DatabaseError
    health.annotation_failed(corrupt.value)
    assert health.view()["recording"]["failing"]["cause"] == "corrupt"


# ---------------------------------------------------------------- what the operator sees, through the runtime loop


@needs_permissions
def test_an_unwritable_database_is_reported_while_idle_before_any_event(tmp_path: Path) -> None:
    """A database file the runtime may not write (real SQLITE_READONLY; reads keep working). Nobody is in view, so no
    rule writes: the idle write check of the first step finds it, and the status, the degraded list and the
    dashboard say so, as of the runtime's report. One check, not one per frame."""
    Database.open(tmp_path / "sentinel.db").close()
    os.chmod(tmp_path / "sentinel.db", 0o444)
    h = Harness(tmp_path, recording=monitored())
    for _ in range(10):
        h.frame([])
    status, panel, health = page(h)
    incidents = status["components"]["incidents"]
    assert (incidents["state"], incidents["problem"], incidents["pending_signals"]) == (
        "degraded", "recording_failing:read_only", 0)
    recording = incidents["recording"]
    assert recording["state"] == "failing" and recording["last_commit_utc"] is None
    assert {k: recording["failing"][k] for k in ("first", "cause", "attempts", "lost", "last_commit_before_utc")} == {
        "first": "probe", "cause": "read_only", "attempts": 1, "lost": 0, "last_commit_before_utc": None}
    assert recording["probe"]["runs"] == recording["probe"]["failures"] == 1
    assert "incident records cannot be written: 1 write attempt(s) failed over 0.6 s (read_only)" in status["degraded"]
    assert status["database"]["state"] == "available"  # the page can read it: only writing fails
    assert ("At the runtime's last report, incident records could not be written: 1 write attempt(s) failed, the "
            "first at 06:00:00.066 UTC") in panel
    assert "the database or its volume refuses writes (read-only)" in panel
    assert "it is not known whether writes would have failed" in panel  # before the first check: unknown
    assert "Degraded" in health and "All components working" not in health
    h.idle(5.0)
    assert h.runtime.snapshot()["components"]["incidents"]["recording"]["failing"]["attempts"] == 2


def test_a_failed_write_is_said_by_the_runtime_s_own_status_while_the_database_cannot_be_read(tmp_path: Path) -> None:
    """An actual record() fails (real SQLITE_READONLY on the writer's connection) and the page cannot read the
    database at all: the runtime's status, which reads nothing from the database, still says that records cannot
    be written and why; the incidents panel says what it could not read."""
    h = Harness(tmp_path, recording=monitored())
    h.frame([])
    h.db.connection.execute("PRAGMA query_only = ON")
    for _ in range(8):
        h.frame()
    status, panel, health = page(h, unreadable(tmp_path))
    assert status["database"]["state"] == "unavailable"
    incidents = status["components"]["incidents"]
    assert incidents["pending_signals"] == 1 and incidents["problem"] == "record_failed:OperationalError"
    failing = incidents["recording"]["failing"]
    assert (failing["first"], failing["cause"], failing["attempts"]) == ("observation", "read_only", 1)
    assert failing["last_commit_before_utc"] == incidents["recording"]["last_commit_utc"]  # the first step's check
    assert "1 rule observation(s) not yet recorded (record_failed:OperationalError)" in status["degraded"]
    assert any(r.startswith("incident records cannot be written: 1 write attempt(s) failed")
               for r in status["degraded"])
    assert "incident records could not be written" in panel and "Waiting to be recorded: 1." in panel
    assert "could not be read (database_unreadable:DatabaseError)" in panel and "No incidents recorded." not in panel


def test_the_panel_says_what_is_retried_only_when_something_waits_and_when_the_volume_was_read_only(
        tmp_path: Path) -> None:
    """Review of R6 (wording): while writes fail and nothing waits, the panel does not say that observations are
    retried; it says what looks for the recovery. With one waiting, it says how many. A volume found read-only at a
    reading is said to have been read-only then, not to have been mounted then."""
    h = Harness(tmp_path, recording=monitored())
    h.frame([])
    h.db.connection.execute("PRAGMA query_only = ON")
    h.idle(60.0)  # the check fails while nobody is in view
    panel = page(h)[1]
    assert "retried once a second" not in panel
    assert ("No rule observation waits to be recorded; the write check repeats every 5 s to find when writes work "
            "again;") in panel
    for _ in range(8):
        h.frame()
    assert ("1 rule observation(s) wait in memory, not yet written: they are retried once a second and are lost if "
            "the process stops before they are written;") in page(h)[1]
    notes = wh().page_notes({"recording": {"state": "unverified"},
                             "volume": {"state": "read_only", "checked_utc": "2026-10-04T06:00:00+00:00"}})
    assert notes[-1] == ("warn", "The incident database's volume was read-only when last read, at 06:00:00.000 UTC: "
                                 "no incident record can be written to it while it stays so.")


def test_low_headroom_on_the_database_volume_is_reported_before_any_write_fails(tmp_path: Path) -> None:
    """The volume's real free space, read by statvfs, under a warning level set above it (the level is the only
    simulated part): low is said while every write still commits."""
    volume = os.statvfs(tmp_path)
    free = volume.f_bavail * volume.f_frsize
    h = Harness(tmp_path, recording=monitored(policy=wh().VolumePolicy(low_free_bytes=free + 10**9)))
    for _ in range(8):
        h.frame()
    status, panel, _ = page(h)
    incidents = status["components"]["incidents"]
    assert h.rows("SELECT count(*) FROM incidents") == [(1,)]  # writes work
    assert incidents["recording"]["state"] == "ok" and incidents["recording"]["failing"] is None
    reading = incidents["volume"]
    assert (reading["state"], reading["low_on"], reading["read_only"]) == ("low", ["space"], False)
    assert reading["total_bytes"] == volume.f_blocks * volume.f_frsize and abs(reading["free_bytes"] - free) < 10**8
    assert (incidents["state"], incidents["problem"]) == ("degraded", "volume_low:space")
    assert [r for r in status["degraded"] if r.startswith("incident database volume")] == [
        f"incident database volume low on space: {reading['free_bytes']} bytes free (warning below {free + 10**9})"]
    assert "The incident database's volume is low:" in panel and "Incident writes fail once it is full." in panel


def test_the_volume_reading_says_low_inodes_read_only_or_unknown_and_is_read_at_most_every_interval() -> None:
    """Simulated statvfs readings (the read-only flag is read for real on a read-only volume in the namespace test)."""
    w = wh()
    clock = FakeClock(utc=T0)
    reads: list[Any] = []
    reading = {"f_bavail": 5 * 10**6, "f_frsize": 4096, "f_blocks": 10**7, "f_files": 10**6, "f_favail": 10,
               "f_flag": 0}

    def statvfs(path: Path) -> Any:
        reads.append(path)
        if reading.get("fail"):
            raise PermissionError(13, "Permission denied", str(path))
        return SimpleNamespace(**reading)

    volume = w.VolumeHeadroom(Path("/data"), clock, statvfs=statvfs, interval_s=5.0)
    assert (volume.view()["state"], volume.view()["low_on"]) == ("low", ["inodes"])
    assert len(reads) == 1  # within the interval: the reading is kept, and says when it was taken
    reading.update(f_favail=10**5, f_flag=os.ST_RDONLY)
    clock.advance(5.0)
    assert (volume.view()["state"], volume.view()["read_only"]) == ("read_only", True)
    reading["fail"] = True
    clock.advance(5.0)
    unknown = volume.view()
    assert (unknown["state"], unknown["problem"], unknown["free_bytes"]) == (
        "unknown", "statvfs_failed:PermissionError", None)  # unknown, never ok
    assert w.reasons({"volume": unknown}) == [
        "incident database volume: free space could not be read (statvfs_failed:PermissionError)"]


def test_when_writes_work_again_the_status_says_so_with_the_measured_interval_and_what_was_late_or_lost(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Writes fail (real SQLITE_READONLY) while a person enters and leaves; the queue's bound is one, so the end is
    lost. Once writes work, the status says recording resumed, how long it failed (measured on the monotonic clock),
    that one observation was recorded late and one lost, and what is not known about the time before the first
    failure. It stays for the run, and never reads as an interval in which nothing happened."""
    monkeypatch.setattr(demo_runtime, "MAX_PENDING_SIGNALS", 1)
    h = Harness(tmp_path, recording=monitored())
    h.frame([])  # the first step's check commits
    h.idle(10.0)
    h.db.connection.execute("PRAGMA query_only = ON")
    began = None
    for _ in range(8):
        h.frame()  # the entry: its record() fails and it waits
        if began is None and h.runtime.snapshot()["components"]["incidents"]["recording"]["failing"]:
            began = h.clock.monotonic_ns()  # the step whose record() failed first
    assert began is not None
    for _ in range(30):
        h.frame([], dt=0.1)  # the person leaves: the end finds the queue at its bound
    failing = h.runtime.snapshot()["components"]["incidents"]["recording"]["failing"]
    assert (failing["lost"], failing["cause"], failing["first"]) == (1, "read_only", "observation")
    h.db.connection.execute("PRAGMA query_only = OFF")
    h.idle(1.0)
    status, panel, _ = page(h)
    incidents = status["components"]["incidents"]
    recording = incidents["recording"]
    assert (incidents["pending_signals"], recording["state"], recording["failing"]) == (0, "ok", None)
    ended = recording["last_interruption"]
    assert ended["resumed_by"] == "observation" and ended["cause"] == "read_only"
    assert ended["interrupted_ms"] == (h.clock.monotonic_ns() - began) // 10**6  # measured, to the step
    assert (ended["recorded_late"], ended["lost"], ended["annotations_lost"]) == (1, 1, 0)
    assert ended["attempts"] == failing["attempts"] and ended["unverified_before_ms"] >= 10_000  # nothing written
    assert recording["totals"] == {"interrupted_ms": ended["interrupted_ms"], "recorded_late": 1, "lost": 1,
                                   "annotations_lost": 0,  # beta.2 S9: and the span of the lost one's own time
                                   "lost_first_observed_utc": ended["lost_first_observed_utc"],
                                   "lost_last_observed_utc": ended["lost_last_observed_utc"]}
    assert ended["lost_first_observed_utc"] == ended["lost_last_observed_utc"] is not None
    assert [gap["lost"] for gap in recording["loss_gaps"]] == [1]
    assert "1 rule observation(s) lost: not recorded" in status["degraded"]
    assert not any(r.startswith("incident records cannot be written") for r in status["degraded"])
    assert "Recording resumed at" in panel and "(a rule observation committed)" in panel
    assert "1 rule observation(s) waited and were recorded late, with their own observation times; 1 were lost" in panel
    assert "so whether writes already failed then is not known" in panel
    assert "A time without records is not a time in which nothing happened." in panel
    h.idle(120.0)
    later = page(h)[1]
    assert "Recording resumed at" in later and "The last write to the incident database that committed" in later


def test_an_observation_queued_behind_a_failed_one_during_its_retry_wait_is_counted_as_recorded_late(
        tmp_path: Path) -> None:
    """Review of R6: one person's entry fails (real SQLITE_READONLY); a second person enters 0.33 s later, inside the
    1 s wait before the retry, so that entry is queued behind the first and never attempted while writes fail. The
    retry after writes work again stores both: both waited for the interruption's end and were recorded late, not
    only the one whose own attempt failed."""
    h = Harness(tmp_path, recording=monitored())
    h.frame([])  # the first step's check commits
    h.db.connection.execute("PRAGMA query_only = ON")
    for _ in range(8):
        h.frame()
        failing = h.runtime.snapshot()["components"]["incidents"]["recording"]["failing"]
        if failing:
            break
    assert failing and failing["attempts"] == 1
    began = h.clock.monotonic_ns()
    for _ in range(5):
        h.frame(BOTH)  # the second entry is queued in one of these steps, behind the first
    incidents = h.runtime.snapshot()["components"]["incidents"]
    assert incidents["pending_signals"] == 2 and incidents["recording"]["failing"]["attempts"] == 1  # not attempted
    assert h.clock.monotonic_ns() - began < demo_runtime.RECORD_RETRY_NS
    h.db.connection.execute("PRAGMA query_only = OFF")
    for _ in range(12):
        h.frame(BOTH)
    status, panel, _ = page(h)
    recording = status["components"]["incidents"]["recording"]
    assert status["components"]["incidents"]["pending_signals"] == 0
    ended = recording["last_interruption"]
    assert (ended["attempts"], ended["recorded_late"], ended["lost"]) == (1, 2, 0)
    assert recording["totals"]["recorded_late"] == 2
    [(stored, when)] = h.rows("SELECT count(*), count(DISTINCT recorded_utc) FROM observations")
    assert (stored, when) == (2, 1)  # both stored by the same retry, after the interruption
    assert "In that interval 2 rule observation(s) waited and were recorded late" in panel


def test_an_observation_stored_in_the_step_that_observed_it_is_not_late_even_when_its_commit_ends_an_interruption(
        tmp_path: Path) -> None:
    """The idle write check fails (real SQLITE_READONLY) while nobody is in view; writes work again before anyone
    enters, and the entry's own record() commits in the step that observed it. That commit ends the interruption, but
    the entry waited for nothing, so it is not recorded late."""
    h = Harness(tmp_path, recording=monitored())
    h.frame([])
    h.db.connection.execute("PRAGMA query_only = ON")
    h.idle(60.0)  # the check is due: it fails
    assert h.runtime.snapshot()["components"]["incidents"]["recording"]["failing"]["first"] == "probe"
    h.db.connection.execute("PRAGMA query_only = OFF")
    for _ in range(8):
        h.frame()
        assert h.runtime.snapshot()["components"]["incidents"]["pending_signals"] == 0
    ended = h.runtime.snapshot()["components"]["incidents"]["recording"]["last_interruption"]
    assert (ended["first"], ended["resumed_by"], ended["recorded_late"], ended["lost"]) == (
        "probe", "observation", 0, 0)
    assert h.rows("SELECT count(*) FROM observations") == [(1,)]


def test_the_next_event_after_recovery_is_saved_exactly_once_and_the_retried_ones_are_not_duplicated(
        tmp_path: Path) -> None:
    """Writes fail (real SQLITE_READONLY) while a person is in the zone; then a retry commits but its return is lost
    (simulated), while the end of the presence (video lost for a second) waits behind it; the next retry finds the
    entry stored (a duplicate: nothing is written again) and records the end. The entry is stored once, the
    interruption ends with that real commit, and the next qualifying event (another person entering) is saved once,
    in the step that observed it."""
    h = Harness(tmp_path, recording=monitored(), flaky={"before": 0})
    h.frame([])
    h.db.connection.execute("PRAGMA query_only = ON")
    for _ in range(8):
        h.frame()
    h.db.connection.execute("PRAGMA query_only = OFF")
    h.incidents.after = 1  # the next record() commits, then raises
    h.idle(1.0)
    incidents = h.runtime.snapshot()["components"]["incidents"]
    assert incidents["pending_signals"] == 2  # the entry, and the end queued behind it
    assert incidents["recording"]["state"] == "failing" and incidents["recording"]["failing"]["cause"] == "io_error"
    h.idle(1.0)
    recording = h.runtime.snapshot()["components"]["incidents"]["recording"]
    assert recording["state"] == "ok" and recording["last_interruption"]["resumed_by"] == "observation"
    # the end waited at a failed attempt and was recorded late; the entry was stored by the attempt whose return was
    # lost, so it is not counted as recorded late (nor stored twice)
    assert recording["last_interruption"]["recorded_late"] == 1
    for _ in range(30):
        h.frame([], dt=0.1)
    entries = h.rows("SELECT count(*) FROM incident_evidence WHERE phase = 'entered'")[0][0]
    h.frame(OTHER)
    for _ in range(4):
        h.frame(OTHER)
        snapshot = h.runtime.snapshot()
        assert snapshot["components"]["incidents"]["pending_signals"] == 0  # saved in the step that observed it
    assert h.rows("SELECT count(*) FROM incident_evidence WHERE phase = 'entered'")[0][0] == entries + 1
    assert h.rows("SELECT observation_id, count(*) FROM incident_evidence GROUP BY 1 HAVING count(*) > 1") == []
    assert h.rows("SELECT count(*), count(DISTINCT observation_id) FROM observations") == [(3, 3)]
    assert h.rows("SELECT count(*) FROM incidents") == [(1,)] and len(h.outbox_rows()) == 1
    records = h.runtime.snapshot()["records"]
    assert "record_created" not in records  # its creation's return was lost: the retry saw a duplicate
    assert (records["record_duplicate"], records["record_ended_noted"], records["record_joined"]) == (1, 1, 1)


def test_sentinel_run_gives_its_runtime_the_write_check_and_the_volume_of_its_own_database(tmp_path: Path) -> None:
    assembly = assemble(make_config(), RunOptions(tmp_path / "data", tmp_path / "x.engine"),
                        fake_devices(ThreadedSource()), FakeClock())
    try:
        incidents = assembly.runtime.snapshot()["components"]["incidents"]
        assert incidents["recording"]["state"] == "unverified"  # no step yet: nothing was attempted
        assert incidents["recording"]["probe"] == {"idle_s": 60.0, "failing_s": 5.0, "runs": 0, "failures": 0,
                                                   "last_ms": None, "max_ms": None}
        volume = os.statvfs(tmp_path / "data")
        assert incidents["volume"]["total_bytes"] == volume.f_blocks * volume.f_frsize
        assert incidents["volume"]["low_free_bytes"] == 1_000_000_000
    finally:
        assembly.database.close()


def test_the_status_with_recording_health_fits_the_strict_evidence_profile(tmp_path: Path) -> None:
    """The launcher's status samples are checked against a strict vocabulary: the new fields and degraded phrases are
    in it, with exactly the labels this build writes."""
    if str(RUNNER) not in sys.path:
        sys.path.insert(0, str(RUNNER))
    import face_evidence

    w = wh()
    assert face_evidence.WRITE_CAUSES.values == frozenset(w.CAUSES)
    assert face_evidence.WRITE_KINDS.values == frozenset(w.KINDS)
    samples = []
    low = w.VolumePolicy(low_free_bytes=10**15, low_free_inodes=10**12)
    h = Harness(tmp_path / "a", recording=monitored(policy=low))
    h.frame([])
    samples.append(page(h)[0])  # ok, the volume low on space and inodes
    h.db.connection.execute("PRAGMA query_only = ON")
    for _ in range(8):
        h.frame()
    samples.append(page(h)[0])  # failing, an observation waiting
    h.db.connection.execute("PRAGMA query_only = OFF")
    h.idle(1.0)
    samples.append(page(h)[0])  # resumed
    bare = Harness(tmp_path / "b")
    bare.frame([])
    samples.append(page(bare)[0])  # unverified, no probe, no volume (a runtime given only real outcomes)
    clock = FakeClock(utc=T0)
    broken = w.VolumeHeadroom(tmp_path, clock, statvfs=lambda path: (_ for _ in ()).throw(OSError(5, "EIO")))
    incidents = {**samples[0]["components"]["incidents"], "volume": broken.view()}  # a volume that cannot be read
    samples.append({**samples[0], "components": {**samples[0]["components"], "incidents": incidents},
                    "degraded": w.reasons(incidents)})
    for n, status in enumerate(samples):
        (tmp_path / f"s{n}").mkdir()
        sample = tmp_path / f"s{n}" / "status-n1.json"  # a name the launcher's status samples have
        sample.write_text(json.dumps(status))
        assert face_evidence.read(sample, "f2").nonconforming == [], n


def test_a_status_taken_while_the_page_cannot_read_the_database_fits_the_strict_evidence_profile(
        tmp_path: Path) -> None:
    """Review of R6: the status R6 makes useful, writes failing while the page cannot read the database, must not be
    flagged by the evidence checker. Its degraded phrase (``build_status``: the database unavailable, by a fixed
    label) and its null incidents and delivery (nothing was read) are declared; R6's own fields already were."""
    if str(RUNNER) not in sys.path:
        sys.path.insert(0, str(RUNNER))
    import face_evidence

    h = Harness(tmp_path, recording=monitored())
    h.frame([])
    h.db.connection.execute("PRAGMA query_only = ON")
    for _ in range(8):
        h.frame()
    status = page(h, unreadable(tmp_path))[0]
    assert status["database"]["state"] == "unavailable" and status["incidents"] is None
    assert "incident database unavailable (database_unreadable:DatabaseError)" in status["degraded"]
    (tmp_path / "s").mkdir()
    sample = tmp_path / "s" / "status-n1.json"
    sample.write_text(json.dumps(status))
    assert face_evidence.read(sample, "f2").nonconforming == []


# ---------------------------------------------------------------- real volumes, in an unprivileged namespace


PRECHECK_SCRIPT = r"""
set -e
mount -t tmpfs -o size=64k,mode=0755 none "$1"
unshare --user --map-user="$2" --map-group="$3" -- true
"""


def namespace_problem(where: Path) -> str | None:
    """Why the volume tests' namespace cannot be made here, or None. It does what they do, in the empty folder
    ``where``: a user and mount namespace, a small tmpfs in it, and a nested namespace mapped back to this user."""
    if shutil.which("unshare") is None:
        return "no unshare command"
    where.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "--", "bash", "-c", PRECHECK_SCRIPT,
                               "bash", str(where), str(os.getuid()), str(os.getgid())],
                              capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unshare failed: {type(exc).__name__}"
    if done.returncode == 0:
        return None
    return ("an unprivileged user and mount namespace with a tmpfs, mapped back to this user (unshare --map-user: "
            f"util-linux 2.38 or later), cannot be made here: {done.stderr.strip()[:160]}")


VOLUME_SCRIPT = r"""
set -e
dir="$1"; user="$2"; group="$3"; shift 3
mount -t tmpfs -o size=2m,mode=0755 none "$dir"
for scenario in "$@"; do
  if [ "$scenario" = remount_ro ]; then mount -o remount,ro,size=2m,mode=0755 none "$dir"; continue; fi
  unshare --user --map-user="$user" --map-group="$group" -- "$R6_PYTHON" "$R6_CHILD" "$scenario" "$dir"
done
"""


def on_a_small_volume(tmp_path: Path, *scenarios: str) -> list[dict[str, Any]]:
    """Run the child's scenarios, in order, on a 2 MiB tmpfs that exists only inside this command's namespace."""
    problem = namespace_problem(tmp_path / "precheck")
    if problem is not None:
        pytest.skip(f"needs an unprivileged user and mount namespace for a real small volume: {problem}")
    where = tmp_path / "volume"
    where.mkdir()
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("SENTINEL_")}, "PYTHONPATH": str(SRC),
           "R6_PYTHON": sys.executable, "R6_CHILD": str(CHILD)}
    done = subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "--", "bash", "-c", VOLUME_SCRIPT, "bash",
                           str(where), str(os.getuid()), str(os.getgid()), *scenarios],
                          capture_output=True, text=True, timeout=120, env=env, check=False)
    assert done.returncode == 0, done.stderr[-3000:]
    return [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]


@pytest.mark.parametrize("refuses", ["unshare", "mount"])
def test_the_volume_tests_skip_with_a_reason_on_a_host_that_cannot_make_the_volume_or_map_back_to_its_user(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refuses: str) -> None:
    """Review of R6: the volume tests need more than a user namespace: a tmpfs mounted in it, and a nested namespace
    mapped back to this user (``unshare --map-user``, util-linux 2.38 or later). A host lacking either must give a
    reason to skip, not a failed test. Simulated here by a command earlier on PATH that refuses that step only."""
    real = namespace_problem(tmp_path / "real")
    if real is not None:
        pytest.skip(f"this host cannot make the volume itself: {real}")
    fakes = tmp_path / "bin"
    fakes.mkdir()
    refusal = {"unshare": ("--map-user=*", "unshare: unrecognized option '--map-user'"),
               "mount": ("tmpfs", "mount: permission denied")}[refuses]
    command = fakes / refuses
    command.write_text(f"#!/bin/sh\nfor a in \"$@\"; do case \"$a\" in {refusal[0]}) echo \"{refusal[1]}\" >&2; "
                       f"exit 1;; esac; done\nexec {shutil.which(refuses)} \"$@\"\n")
    command.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fakes}{os.pathsep}{os.environ['PATH']}")
    problem = namespace_problem(tmp_path / "check")
    assert problem is not None and refusal[1] in problem


def test_a_full_volume_is_found_while_idle_and_at_the_next_write_and_recording_resumes_when_space_returns(
        tmp_path: Path) -> None:
    """A real full volume (ENOSPC on a 2 MiB tmpfs, filled by a ballast file) under the real runtime loop."""
    [run] = on_a_small_volume(tmp_path, "full")
    start = run["start"]["incidents"]
    assert start["recording"]["state"] == "ok" and start["volume"]["state"] == "low"  # 2 MiB is below the level
    assert start["volume"]["total_bytes"] == 2 * 1024 * 1024 and start["volume"]["read_only"] is False
    assert run["ballast_error"] == "ENOSPC" and run["free_after_ballast"] == 0
    idle = run["idle_full"]
    assert idle["incidents"]["recording"]["failing"]["first"] == "probe"  # found while nobody was in view
    assert idle["incidents"]["recording"]["failing"]["cause"] == "full"
    assert "incident records cannot be written: 1 write attempt(s) failed over 0.0 s (full)" in idle["degraded"]
    failed = run["failed_write"]
    assert failed["incidents"]["pending_signals"] == 1 and failed["incidents"]["recording"]["failing"]["attempts"] == 2
    assert "the volume or the database is full" in text(failed["panel"]) and run["rows_while_full"] == 0
    resumed = run["resumed"]["incidents"]["recording"]
    assert resumed["state"] == "ok"
    assert {k: resumed["last_interruption"][k] for k in ("cause", "first", "resumed_by", "recorded_late", "lost")} == {
        "cause": "full", "first": "probe", "resumed_by": "observation", "recorded_late": 1, "lost": 0}
    assert "Recording resumed at" in text(run["resumed"]["panel"])
    assert run["next_event"]["incidents"]["pending_signals"] == 0
    assert run["incidents"] == 1 and run["observations"] == [3, 3] and run["evidence_repeated"] == []
    assert run["evidence_phases"] == [["ended", 1], ["entered", 2]] and run["alerts"] == 1


def test_a_runtime_on_a_read_only_volume_refuses_to_start_by_cause(tmp_path: Path) -> None:
    """A real read-only volume (a tmpfs remounted read-only, holding a database made before): ``sentinel run`` refuses
    by cause instead of ending in a traceback, and the volume's reading says read-only."""
    created, run = on_a_small_volume(tmp_path, "create", "remount_ro", "read_only")
    assert "sentinel.db" in created["created"]
    assert run["read_only_flag"] is True
    assert run["refused"] == "database_unusable:read_only"
    assert run["volume"]["state"] == "read_only" and run["volume"]["read_only"] is True
