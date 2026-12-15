"""Beta.2 S9, durable replay: what an earlier run left waiting is recorded, at the next start of the same kind of
run, into that earlier run's own incident database, and never anywhere else (``incidents.recovery``).

The launcher's layout: one records folder per run (``obs-<UTC>``), its data directory ``db`` with the incident
database and, while observations wait, the queue; ``launch.txt`` says which history the run belongs to (monitoring or
validation). Each test builds earlier runs with waiting observations (a real abrupt stop, or a stop while the
database refused writes), then starts a new run as ``sentinel run --earlier-runs`` does and checks every store.

Synthetic observations and disposable folders only: no camera, no model, no notification is sent.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

SUPPORT = Path(__file__).resolve().parents[1] / "support"
for folder in (Path(__file__).parent, SUPPORT):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from queue_runs import Run, queue_rows, visit  # noqa: E402

from sentinel.cli import earlier_runs_records  # noqa: E402
from sentinel.incidents import recovery  # noqa: E402
from sentinel.media.clock import FakeClock  # noqa: E402
from sentinel.status_page import connect_finished  # noqa: E402
from sentinel.storage.database import SCHEMA_VERSION, Database  # noqa: E402

ENV = {"PYTHONPATH": f"{Path(__file__).resolve().parents[2] / 'src'}:{Path(__file__).parent}:{SUPPORT}",
       "PATH": "/usr/bin:/bin"}
QUEUE = "observation-spool.db"
A, B, V, NEW, LATER = ("obs-20261201T000000Z", "obs-20261202T000000Z", "obs-20261203T000000Z",
                       "obs-20261215T000000Z", "obs-20261216T000000Z")


def record_of_launch(run_folder: Path, history: str) -> None:
    """The launcher's own record beside the data directory: which history the run belongs to."""
    run_folder.mkdir(parents=True, exist_ok=True)
    (run_folder / "launch.txt").write_text(f"kind=live_observation_validates_nothing\nhistory={history}\n")


def left_waiting(root: Path, name: str, signals, *, history: str = "monitoring", **config) -> list[str]:
    """An earlier run that recorded one visit and then stopped while its database refused writes: ``signals`` wait
    in its queue. Returns their IDs."""
    record_of_launch(root / name, history)
    run = Run(root / name / "db", **config)
    run.submit(visit(7001, 1, "control"))
    run.settle()
    writer = run.block()
    run.submit(signals)
    run.idle(0)
    stop = run.stop()
    run.release(writer)
    assert stop["signals_queued_at_stop"] == len(signals)
    return [signal.observation_id for signal in signals]


def stopped_abruptly(root: Path, name: str, count: int, *, history: str = "monitoring") -> dict:
    """An earlier run whose process ended at once with ``count`` observations waiting (a real process)."""
    record_of_launch(root / name, history)
    worker = subprocess.run([sys.executable, "-B", str(SUPPORT / "queue_runs.py"), "crash", str(root / name / "db"),
                             str(count)], capture_output=True, text=True, timeout=300, env=ENV)
    assert worker.returncode == 73, worker.stderr[-3000:]
    return json.loads(worker.stdout.strip().splitlines()[-1])


def launch(root: Path, name: str, *, validation: bool = False, **config) -> Run:
    """A new run of the installation, as ``sentinel run --data-dir ROOT/<run>/db --earlier-runs ROOT`` starts it."""
    record_of_launch(root / name, "validation" if validation else "monitoring")
    data = root / name / "db"
    return Run(data, options={"earlier_runs": earlier_runs_records(data, validation=validation)}, **config)


def stored(database: Path) -> list[str]:
    connection = connect_finished(database)  # as the dashboard reads an earlier run: it leaves nothing behind
    try:
        return [row[0] for row in connection.execute("SELECT observation_id FROM observations ORDER BY rowid")]
    finally:
        connection.close()


def count(database: Path, table: str) -> int:
    connection = connect_finished(database)
    try:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()


def fingerprint(folder: Path) -> dict[str, tuple[int, str]]:
    """Every file under ``folder``: its size and SHA-256 (what "left exactly as it is" means)."""
    return {str(item.relative_to(folder)): (item.stat().st_size, hashlib.sha256(item.read_bytes()).hexdigest())
            for item in sorted(folder.rglob("*")) if item.is_file()}


def earlier_of(run: Run) -> dict:
    return run.assembly.startup["observation_queue"]["earlier_runs"]


def test_what_an_earlier_run_left_at_an_abrupt_stop_is_recorded_into_its_own_database(tmp_path) -> None:
    """An earlier monitoring run ended abruptly with three observations waiting. The next monitoring launch records
    them into that run's database, in order, once; nothing of them is in the new run's database; the earlier run's
    queue file is gone and its database is closed cleanly. A further launch finds nothing to do."""
    witness = stopped_abruptly(tmp_path, A, 3)
    expected = [*witness["stored_before_outage"], *witness["waiting"]]
    assert stored(tmp_path / A / "db" / "sentinel.db") == witness["stored_before_outage"]
    new = launch(tmp_path, NEW)
    earlier = earlier_of(new)
    assert earlier["runs"] == [{"run": A, "state": "recovered", "problem": None, "replayed": 3, "duplicates": 0,
                                "held": 0, "remaining": 0}]
    assert (earlier["replayed"], earlier["remaining"], earlier["runs_looked_at"]) == (3, 0, 1)
    assert stored(tmp_path / A / "db" / "sentinel.db") == expected
    assert count(tmp_path / A / "db" / "sentinel.db", "incident_evidence") == len(expected)
    assert sorted(item.name for item in (tmp_path / A / "db").iterdir()) == ["sentinel.db", "sentinel.db.lock"]
    assert new.stored() == []  # never merged into the run that recovered it
    component = new.status()
    assert component["queue"]["earlier_runs"]["replayed"] == 3 and component["state"] == "ok"
    notes = " ".join(text for _, text in recovery.page_notes(component["queue"]["earlier_runs"]))
    assert f"{A}: 3 recorded, 0 found already recorded" in notes and "no alert was sent for them by this run" in notes
    new.submit(visit(1, 5))
    new.settle()
    assert len(new.stored()) == 2 and len(stored(tmp_path / A / "db" / "sentinel.db")) == len(expected)
    new.stop()
    later = launch(tmp_path, LATER)  # recovering again: nothing waits anywhere
    assert earlier_of(later)["runs"] == [] and earlier_of(later)["replayed"] == 0
    assert stored(tmp_path / A / "db" / "sentinel.db") == expected
    later.stop()


def test_the_rows_are_recorded_as_their_own_run_would_have_and_no_alert_is_sent_for_them(tmp_path) -> None:
    """The earlier run had a notification channel; the recovering launch has none. The earlier run's own policy
    (kept with its queue) queues the alert row in the earlier run's database, once, as that run would have; nothing
    is delivered or attempted by the recovering launch, and its own outbox stays empty."""
    waiting = left_waiting(tmp_path, A, [*visit(1, 40, "yardgate")], notifications={"channels": ["telegram"]})
    store = tmp_path / A / "db" / "sentinel.db"
    assert count(store, "outbox") == 1  # the control visit's own alert row, from the run itself
    new = launch(tmp_path, NEW)
    assert earlier_of(new)["runs"][0]["replayed"] == 2
    assert stored(store)[-2:] == waiting
    connection = connect_finished(store)
    rows = connection.execute("SELECT status, attempts, message_kind FROM outbox ORDER BY outbox_id").fetchall()
    attempts = connection.execute("SELECT count(*) FROM delivery_attempts").fetchone()[0]
    connection.close()
    assert rows == [("pending", 0, "opened"), ("pending", 0, "opened")] and attempts == 0
    assert new.counts()["outbox"] == 0 and new.counts()["incidents"] == 0
    new.stop()
    again = launch(tmp_path, LATER)
    assert count(store, "outbox") == 2 and count(store, "incident_evidence") == 4  # nothing twice
    again.stop()


def test_a_monitoring_launch_never_touches_a_validation_run_s_queue_and_the_reverse(tmp_path) -> None:
    """Review R7's line holds for recovery: a monitoring launch records only monitoring runs' waiting observations,
    a validation launch only validation runs'. The other history's records folder is left exactly as it is."""
    monitoring = left_waiting(tmp_path, A, [*visit(1, 40)])
    validation = left_waiting(tmp_path, V, [*visit(2, 60)], history="validation")
    before = fingerprint(tmp_path / V)
    new = launch(tmp_path, NEW)
    assert [run["run"] for run in earlier_of(new)["runs"]] == [A]
    assert fingerprint(tmp_path / V) == before  # the validation run: not read for writing, not changed
    assert stored(tmp_path / A / "db" / "sentinel.db")[-2:] == monitoring
    assert not set(validation) & set(stored(tmp_path / A / "db" / "sentinel.db")) and new.stored() == []
    new.stop()
    monitoring_after = fingerprint(tmp_path / A)
    check = launch(tmp_path, LATER, validation=True)
    assert [run["run"] for run in earlier_of(check)["runs"]] == [V]
    assert stored(tmp_path / V / "db" / "sentinel.db")[-2:] == validation
    assert not set(monitoring) & set(stored(tmp_path / V / "db" / "sentinel.db")) and check.stored() == []
    assert fingerprint(tmp_path / A) == monitoring_after
    check.stop()


def test_runs_without_a_queue_file_and_files_that_are_not_usable_queues_are_left_as_they_are(tmp_path) -> None:
    """A run that lost no write (and every run of an earlier build) has no queue file: nothing in its folder is
    touched. A queue whose database is gone, a database of another schema, a damaged queue, and a queue copied from
    another run are each kept exactly as found, with what is wrong said by a fixed label."""
    record_of_launch(tmp_path / A, "monitoring")
    legacy = Run(tmp_path / A / "db")  # a run that lost no write: no queue file is left
    legacy.submit(visit(1, 5))
    legacy.settle()
    legacy.stop()
    orphan = tmp_path / B
    left_waiting(tmp_path, B, [*visit(2, 40)])
    os.unlink(orphan / "db" / "sentinel.db")  # its database is gone
    os.unlink(orphan / "db" / "sentinel.db.lock")
    other_schema, damaged, copied = (tmp_path / name for name in ("obs-20261204T000000Z", "obs-20261205T000000Z",
                                                                  "obs-20261206T000000Z"))
    left_waiting(tmp_path, other_schema.name, [*visit(3, 40)])
    connection = sqlite3.connect(other_schema / "db" / "sentinel.db")
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION - 1}")  # as an earlier build's database reads
    connection.close()
    left_waiting(tmp_path, damaged.name, [*visit(4, 40)])
    (damaged / "db" / QUEUE).write_bytes(b"\x00garbage" * 4096)
    source = tmp_path / "obs-20261207T000000Z"
    left_waiting(tmp_path, source.name, [*visit(5, 40)])
    record_of_launch(copied, "monitoring")
    host = Run(copied / "db")
    host.submit(visit(6, 5))
    host.settle()
    host.stop()
    shutil.copy2(source / "db" / QUEUE, copied / "db" / QUEUE)  # another run's queue, put beside this run's database
    shutil.rmtree(source)
    folders = {name: fingerprint(tmp_path / name) for name in (A, B, other_schema.name, damaged.name, copied.name)}
    new = launch(tmp_path, NEW)
    found = {run["run"]: (run["state"], run["problem"], run["replayed"]) for run in earlier_of(new)["runs"]}
    assert found == {
        B: ("store_missing", None, 0),
        other_schema.name: ("other_schema", f"schema_{SCHEMA_VERSION - 1}", 0),
        damaged.name: ("queue_unusable", "damaged", 0),
        copied.name: ("queue_unusable", "belongs_to_another_run", 0),
    }  # the run without a queue file is not in it at all
    for name, before in folders.items():
        after = fingerprint(tmp_path / name)
        after.pop("db/sentinel.db.lock", None)  # the writer lock's own empty file, where a database was opened
        before.pop("db/sentinel.db.lock", None)
        assert after == before, name
    assert not (orphan / "db" / "sentinel.db").exists() and not (other_schema / "db" / "upgrade-backups").exists()
    component = new.status()
    assert component["state"] == "degraded"  # said, and why
    assert "4 earlier run(s) still hold waiting rule observations (0 waiting, 0 kept)" in new.runtime.snapshot()["degraded"]
    notes = [text for level, text in recovery.page_notes(component["queue"]["earlier_runs"]) if level == "warn"]
    assert len(notes) == 4 and all("was not fully recorded at this start" in text for text in notes)
    new.stop()


def test_a_launch_that_is_refused_records_nothing_for_earlier_runs(tmp_path) -> None:
    """What a start records for earlier runs is said in its starting line and its status. A launch refused during
    its start (here: its snapshot folder's place is taken) has neither, so it must leave earlier runs' queues for a
    launch that starts; it used to record them first and then say nothing."""
    import pytest

    from sentinel.demo_runtime import StartupRefused
    from sentinel.incidents.snapshots import SnapshotPolicy

    waiting = left_waiting(tmp_path, A, [*visit(1, 40)])
    record_of_launch(tmp_path / NEW, "monitoring")
    data = tmp_path / NEW / "db"
    data.mkdir(parents=True)
    (data / "snapshots").write_text("in the way")
    with pytest.raises(StartupRefused, match="snapshots"):
        Run(data, options={"earlier_runs": earlier_runs_records(data, validation=False), "snapshots": SnapshotPolicy()})
    assert [row[1] for row in queue_rows(tmp_path / A / "db")] == waiting  # not recorded by a launch that never ran
    assert not (data / QUEUE).exists()  # and the refused launch leaves no queue file of its own
    later = launch(tmp_path, LATER)
    assert earlier_of(later)["runs"][0]["replayed"] == 2
    later.stop()


def test_a_queue_whose_database_another_process_holds_is_left_for_the_next_launch(tmp_path) -> None:
    """The earlier run's writer lock is held (an operator command on that run, or its runtime still ending): the
    recovery does not wait and does not write. A foreign connection holding the database's own write lock costs the
    start a fraction of a second, not the writer's five. Both leave every row; the next launch records them."""
    import time

    waiting = left_waiting(tmp_path, A, [*visit(1, 40)])
    store = tmp_path / A / "db" / "sentinel.db"
    owner = Database.open(store, create=False)  # the writer lock, as `sentinel incident ack` holds it
    new = launch(tmp_path, NEW)
    assert [(run["state"], run["replayed"]) for run in earlier_of(new)["runs"]] == [("busy", 0)]
    new.stop()
    owner.close()
    assert [row[1] for row in queue_rows(tmp_path / A / "db")] == waiting
    foreign = sqlite3.connect(store, isolation_level=None)
    foreign.execute("BEGIN IMMEDIATE")
    started = time.monotonic()
    second = launch(tmp_path, LATER)
    assert time.monotonic() - started < 3.0
    [run] = earlier_of(second)["runs"]
    assert (run["state"], run["problem"], run["replayed"], run["remaining"]) == ("incomplete", "store_refused:locked", 0, 2)
    second.stop()
    foreign.rollback()
    foreign.close()
    third = launch(tmp_path, "obs-20261217T000000Z")
    assert earlier_of(third)["runs"][0]["state"] == "recovered" and stored(store)[-2:] == waiting
    third.stop()


def test_the_recovery_s_time_budget_leaves_the_rest_in_order_for_the_next_start(tmp_path) -> None:
    """The budget ends after some rows of the first run: what was recorded is recorded once, the rest stays queued in
    order, a second run was not reached at all; the next start finishes both."""
    first = left_waiting(tmp_path, A, [signal for number in range(1, 6) for signal in visit(number, 40 + number * 5)])
    second = left_waiting(tmp_path, B, [*visit(9, 40)])
    record_of_launch(tmp_path / NEW, "monitoring")
    records = earlier_runs_records(tmp_path / NEW / "db", validation=False)
    ticks = iter(range(1000))
    summary = recovery.recover_earlier(records, clock=FakeClock(), budget_s=6.5, timer=lambda: float(next(ticks)))
    states = {run["run"]: (run["state"], run["problem"], run["replayed"], run["remaining"]) for run in summary["runs"]}
    assert states[B][0] == "recovered"  # the latest run first
    assert states[A][0] == "incomplete" and states[A][1] == "budget" and 0 < states[A][2] < 10
    done = states[A][2]
    assert stored(tmp_path / A / "db" / "sentinel.db")[2:] == first[:done]
    assert [row[1] for row in queue_rows(tmp_path / A / "db")] == first[done:]
    summary = recovery.recover_earlier(records, clock=FakeClock(), budget_s=0.0, timer=lambda: 0.0)
    assert [(run["run"], run["state"]) for run in summary["runs"]] == [(A, "not_reached")]
    summary = recovery.recover_earlier(records, clock=FakeClock())
    assert [(run["run"], run["state"], run["replayed"]) for run in summary["runs"]] == [(A, "recovered", 10 - done)]
    assert stored(tmp_path / A / "db" / "sentinel.db")[2:] == first
    assert stored(tmp_path / B / "db" / "sentinel.db")[2:] == second


def test_only_the_latest_runs_are_looked_at_and_the_rest_is_counted(tmp_path) -> None:
    for day in range(1, 25):
        record_of_launch(tmp_path / f"obs-202611{day:02d}T000000Z", "monitoring")
        (tmp_path / f"obs-202611{day:02d}T000000Z" / "db").mkdir(exist_ok=True)
    waiting = left_waiting(tmp_path, "obs-20261101T000000Z", [*visit(1, 40)])  # the oldest of 24
    new = launch(tmp_path, NEW)
    earlier = earlier_of(new)
    assert (earlier["runs_looked_at"], earlier["older_runs_not_looked_at"], earlier["runs"]) == (20, 4, [])
    assert [row[1] for row in queue_rows(tmp_path / "obs-20261101T000000Z" / "db")] == waiting  # kept, untouched
    new.stop()


def test_the_starting_line_and_the_status_with_recovered_runs_fit_the_strict_evidence_profile(tmp_path) -> None:
    runner = Path(__file__).resolve().parents[2] / "benchmarks" / "runner"
    if str(runner) not in sys.path:
        sys.path.insert(0, str(runner))
    import face_evidence

    from sentinel.storage import spool

    left_waiting(tmp_path, A, [*visit(1, 40)])
    left_waiting(tmp_path, B, [*visit(2, 40)])
    os.unlink(tmp_path / B / "db" / "sentinel.db")
    new = launch(tmp_path, NEW)
    writer = new.block()
    new.submit(visit(3, 5))
    new.idle(0)
    faults = new.faults()
    faults.fail("INSERT INTO pending", sqlite3.OperationalError("disk I/O error"))
    new.submit(visit(4, 30))
    new.status()  # durable and memory-only waiting, the queue refusing, earlier runs listed
    from test_recording_health import page

    document, panel, _ = page(new)
    faults.clear()
    stop = new.stop()
    new.release(writer)
    assert (stop["signals_queued_at_stop"], stop["signals_pending_at_stop"]) == (2, 2)
    (tmp_path / "evidence").mkdir()
    run_lines = tmp_path / "evidence" / "run.jsonl"
    run_lines.write_text(json.dumps({"run": "starting", "startup": {**new.assembly.startup, "status_page": None}})
                         + "\n" + json.dumps({"run": "stopped", "shutdown": stop, "database_closed": True}) + "\n")
    assert face_evidence.read(run_lines, "f2").nonconforming == []
    (tmp_path / "evidence" / "s").mkdir()
    sample = tmp_path / "evidence" / "s" / "status-n1.json"
    sample.write_text(json.dumps(document))
    assert face_evidence.read(sample, "f2").nonconforming == []
    # ... and the dashboard's incidents panel says each of them, from the status alone
    assert "2 are committed to the queue file beside the incident database" in panel and "2 wait in memory only" in panel
    assert "The queue file is not taking new rule observations: it could not be written or opened" in panel
    assert f"{A}: 2 recorded, 0 found already recorded" in panel
    assert f"Earlier run {B}: its queue of waiting rule observations was not fully recorded at this start" in panel
    assert "Waiting to be recorded: 4 (2 committed to the queue file, 2 in memory only)" in panel
    # the vocabularies the profile declares are the code's own
    assert set(face_evidence.RECOVERY_STATES) == set(recovery.STATES)
    assert set(face_evidence.QUEUE_PROBLEMS) == {
        spool.REFUSED_FULL, spool.REFUSED_LOG, spool.REFUSED_RESERVE, spool.REFUSED_READ_ONLY, spool.REFUSED_WAIT,
        spool.NOT_A_FILE, spool.NOT_THIS_QUEUE, spool.OTHER_FORMAT, spool.DAMAGED_FILE, spool.OTHER_RUN,
        spool.OTHER_STORE}


# ------------------------------------------------------------------ found by the two read-only reviews


def shape(folder: Path) -> dict[str, tuple[int, str]]:
    """``fingerprint`` without SQLite's shared-memory index files, which any reader rebuilds: the databases, their
    logs and everything else, byte for byte."""
    return {name: value for name, value in fingerprint(folder).items() if not name.endswith("-shm")}


def test_a_run_stopped_abruptly_whose_queue_cannot_be_used_keeps_its_files_and_logs_byte_for_byte(tmp_path, monkeypatch) -> None:
    """Review (run isolation): "left exactly as it is" was claimed for queues that were still opened for writing. For
    a run that stopped abruptly (the case this feature is for) that folded its write-ahead logs into the files and
    removed them. A queue that is another run's, and a database of another schema, are now judged read only: the
    databases and their logs stay byte for byte. An empty file at a queue's place holds nothing: it is not made into
    a queue, not removed and not reported."""
    from sentinel.storage import database

    stopped_abruptly(tmp_path, A, 2)
    os.rename(tmp_path / A, tmp_path / B)  # the folder renamed: its queue now says it belongs to another run
    before = shape(tmp_path / B)
    assert "db/sentinel.db-wal" in before and f"db/{QUEUE}-wal" in before
    new = launch(tmp_path, NEW)
    assert [(run["run"], run["state"], run["problem"]) for run in earlier_of(new)["runs"]] == [
        (B, "queue_unusable", "belongs_to_another_run")]
    new.stop()
    assert shape(tmp_path / B) == before
    # a database of another schema, in a run that stopped abruptly
    other = tmp_path / "other"
    stopped_abruptly(other, A, 2)
    before = shape(other / A)
    record_of_launch(other / NEW, "monitoring")
    monkeypatch.setattr(database, "SCHEMA_VERSION", SCHEMA_VERSION + 1)  # as a later build reads this one's database
    summary = recovery.recover_earlier(earlier_runs_records(other / NEW / "db", validation=False), clock=FakeClock())
    monkeypatch.undo()
    assert [(run["run"], run["state"], run["problem"]) for run in summary["runs"]] == [
        (A, "other_schema", f"schema_{SCHEMA_VERSION}")]
    assert shape(other / A) == before
    # an empty file at a queue's place, beside a database that was closed cleanly
    empty = tmp_path / "empty"
    record_of_launch(empty / A, "monitoring")
    clean = Run(empty / A / "db")
    clean.submit(visit(1, 5))
    clean.settle()
    clean.stop()
    (empty / A / "db" / QUEUE).write_bytes(b"")
    before = fingerprint(empty / A)
    again = launch(empty, NEW)
    assert earlier_of(again)["runs"] == []
    again.stop()
    after = fingerprint(empty / A)
    assert after == before and after[f"db/{QUEUE}"][0] == 0


def test_a_folder_whose_launch_record_does_not_say_its_history_is_not_written_to(tmp_path) -> None:
    """Review (run isolation): a records folder without a readable launch record counted as a monitoring run, which
    is harmless for listing it read only and wrong for writing into it: it may be a validation run's. Recovery
    writes only where the launcher's record says the history."""
    waiting = left_waiting(tmp_path, A, [*visit(1, 40)], history="validation")
    os.unlink(tmp_path / A / "launch.txt")  # its record is gone: which history it was is not known
    before = fingerprint(tmp_path / A)
    new = launch(tmp_path, NEW)
    earlier = earlier_of(new)
    assert earlier["runs"] == [] and earlier["runs_without_a_launch_record"] == 1
    new.stop()
    assert fingerprint(tmp_path / A) == before
    assert [row[1] for row in queue_rows(tmp_path / A / "db")] == waiting


def test_a_linked_data_directory_is_not_followed_into_another_run(tmp_path) -> None:
    """Review (run isolation): a records folder whose data directory is a link (to a validation run's, here) was
    followed: the other run's waiting observations were recorded into its database by a monitoring launch, under the
    linking folder's name. The dashboard never reads such a folder; recovery does not either."""
    validation = left_waiting(tmp_path, V, [*visit(2, 60)], history="validation")
    record_of_launch(tmp_path / A, "monitoring")
    os.symlink(tmp_path / V / "db", tmp_path / A / "db")
    before = fingerprint(tmp_path / V)
    new = launch(tmp_path, NEW)
    assert earlier_of(new)["runs"] == []
    new.stop()
    assert fingerprint(tmp_path / V) == before
    assert [row[1] for row in queue_rows(tmp_path / V / "db")] == validation


def test_one_run_s_failure_keeps_what_the_start_recorded_for_the_others_in_its_summary(tmp_path, monkeypatch) -> None:
    """Review (both): an error while reading one earlier run's queue left the function, and the start then said that
    the earlier runs "could not be looked at" and that nothing was recorded, after it had recorded two of them. Each
    run's outcome is its own; the summary keeps them all."""
    from sentinel.storage.spool import ObservationSpool

    first = left_waiting(tmp_path, A, [*visit(1, 40)])
    left_waiting(tmp_path, B, [*visit(2, 40)])
    third = left_waiting(tmp_path, V, [*visit(3, 40)])
    read = ObservationSpool.read

    def failing_for_one(self, after, limit):
        if B in str(self.path):
            raise sqlite3.OperationalError("disk I/O error")
        return read(self, after, limit)

    monkeypatch.setattr(ObservationSpool, "read", failing_for_one)
    new = launch(tmp_path, NEW)
    earlier = earlier_of(new)
    states = {run["run"]: (run["state"], run["replayed"]) for run in earlier["runs"]}
    assert states[A] == ("recovered", 2) and states[V] == ("recovered", 2)
    assert states[B][0] == "incomplete" and earlier.get("problem") is None and earlier["replayed"] == 4
    assert stored(tmp_path / A / "db" / "sentinel.db")[-2:] == first
    assert stored(tmp_path / V / "db" / "sentinel.db")[-2:] == third
    new.stop()


def test_a_launch_that_ends_before_its_starting_line_still_says_what_it_recorded_for_earlier_runs(tmp_path, monkeypatch, capsys) -> None:
    """Review (run isolation): recovery runs last in the start, but a Ctrl-C just after it (or a control key that
    cannot be written) ended the launch before its starting line: records had been added to an earlier run and its
    queue removed, and nothing ever said so. The interrupted start carries it, and the command says it."""
    import pytest

    from sentinel import cli, demo_runtime

    left_waiting(tmp_path, A, [*visit(1, 40)])
    record_of_launch(tmp_path / NEW, "monitoring")
    data = tmp_path / NEW / "db"

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(demo_runtime, "DemoRuntime", interrupted)
    with pytest.raises(KeyboardInterrupt) as stopped:
        Run(data, options={"earlier_runs": earlier_runs_records(data, validation=False)})
    carried = stopped.value.observation_queue
    assert carried["earlier_runs"]["replayed"] == 2
    said = cli.earlier_runs_sentence(carried)
    assert said == (f"2 rule observation(s) that earlier runs had left waiting were recorded into those runs' own "
                    f"records at this start ({A}: 2 recorded, 0 found already recorded)")
    assert cli.earlier_runs_sentence({"earlier_runs": {"replayed": 0, "duplicates": 0, "runs": []}}) is None
    assert cli.earlier_runs_sentence(None) is None


def test_the_command_says_it_when_a_start_is_interrupted_after_the_recovery(tmp_path, monkeypatch, capsys) -> None:
    """The same through ``sentinel run`` itself: interrupted after the recovery, it ends with exit 130 and says, on
    its error stream, what it had recorded for earlier runs."""
    from test_demo_runtime import ThreadedSource, fake_devices, free_port

    from sentinel import demo_runtime
    from sentinel.cli import main

    left_waiting(tmp_path, A, [*visit(1, 40)])
    record_of_launch(tmp_path / NEW, "monitoring")
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(demo_runtime, "DemoRuntime", interrupted)
    code = main(["run", str(config), "--data-dir", str(tmp_path / NEW / "db"), "--engine", "x",
                 "--status-port", str(free_port()), "--earlier-runs", str(tmp_path)],
                devices=fake_devices(ThreadedSource()))
    said = capsys.readouterr().err
    assert code == 130 and "run: interrupted during startup" in said
    assert (f"run: 2 rule observation(s) that earlier runs had left waiting were recorded into those runs' own "
            f"records at this start ({A}: 2 recorded, 0 found already recorded)") in said
    assert not (tmp_path / NEW / "db" / QUEUE).exists()  # the interrupted start's own empty queue is gone


def test_a_database_held_exclusively_by_another_program_does_not_hold_the_start(tmp_path) -> None:
    """Review (run isolation): the budget did not cover opening an earlier run's database. A program that holds it
    exclusively (not Sentinel's writer lock: a tool with its own) made each of the open's statements wait the
    writer's five seconds. The recovery waits a tenth of a second, says the run is busy, and goes on."""
    import time

    waiting = left_waiting(tmp_path, A, [*visit(1, 40)])
    store = tmp_path / A / "db" / "sentinel.db"
    foreign = sqlite3.connect(store, isolation_level=None)
    foreign.execute("PRAGMA locking_mode = EXCLUSIVE")
    foreign.execute("BEGIN EXCLUSIVE")
    started = time.monotonic()
    new = launch(tmp_path, NEW)
    took = time.monotonic() - started
    [run] = earlier_of(new)["runs"]
    assert took < 3.0, took
    assert run["state"] in ("busy", "store_unusable") and run["replayed"] == 0, run
    new.stop()
    foreign.rollback()
    foreign.close()
    assert [row[1] for row in queue_rows(tmp_path / A / "db")] == waiting
