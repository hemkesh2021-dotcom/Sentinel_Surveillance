"""Beta.2 S9, durable replay: a rule observation is committed to a queue beside the incident database before its
record is attempted, and is recorded from there, in arrival order, when the database can be written again, also
after the process stopped abruptly.

Every test goes through the runtime as ``sentinel run`` assembles it (``queue_runs.Run``), with a real SQLite write
lock where the incident database must refuse writes, real process restarts where a stop must be abrupt, and
disposable stores. Synthetic observations only: no camera, no model, no notification is sent, and no real volume is
filled (limits and failures are injected, and the volume's free space is always a given reading).

What must hold, and is checked here: nothing is recorded twice (cases, evidence, alert rows), nothing overtakes,
a row leaves the queue only once the incident database holds that very observation, and what the queue could not
take is said to be in memory only, or lost, never protected.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SUPPORT = Path(__file__).resolve().parents[1] / "support"
for folder in (Path(__file__).parent, SUPPORT):  # the runtime tests' stand-ins, and this file's runs
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from queue_runs import Run, queue_rows, visit, volume  # noqa: E402

from sentinel.demo_runtime import DRAIN_STEP_NS, MAX_PENDING_SIGNALS  # noqa: E402

ENV = {"PYTHONPATH": f"{Path(__file__).resolve().parents[2] / 'src'}:{Path(__file__).parent}:{SUPPORT}",
       "PATH": "/usr/bin:/bin"}
QUEUE = "observation-spool.db"
needs_permissions = pytest.mark.skipif(os.geteuid() == 0, reason="root reads and writes whatever the mode says")


def process(*arguments: object, expect: int = 0) -> dict:
    """One process of a restart test (``queue_runs`` as a program); its last line of JSON."""
    worker = subprocess.run([sys.executable, "-B", str(SUPPORT / "queue_runs.py"), *map(str, arguments)],
                            capture_output=True, text=True, timeout=300, env=ENV)
    assert worker.returncode == expect, (worker.returncode, worker.stderr[-3000:])
    lines = worker.stdout.strip().splitlines()
    return json.loads(lines[-1]) if lines else {}  # a process killed before it says anything says nothing


def ids(signals) -> list[str]:
    return [signal.observation_id for signal in signals]


# ------------------------------------------------------------------ the two regressions (failing on 3a88db4)


def test_the_reference_overflow_records_all_262_observations_once_in_order(tmp_path) -> None:
    """The reference run of beta.2 S9: one visit's entry recorded, then the incident database refuses writes (a real
    write lock) while 256 observations and three more arrive (that visit's exit, then both observations of another
    visit), then it accepts writes again and one more visit comes. Held in memory alone, 259 of the 262 were recorded
    and 3 were lost, one visit with no case at all. Every one of the 262 is recorded exactly once, in the order it
    arrived, and that visit has its case."""
    run = Run(tmp_path)
    anchor_entry, anchor_exit = visit(9000, 1, "anchor")
    run.submit([anchor_entry])
    run.runtime._flush()
    admitted = [signal for number in range(1, MAX_PENDING_SIGNALS // 2 + 1) for signal in visit(number, 6 + number * 5)]
    beyond = [anchor_exit, *visit(9001, 1000, "separate")]
    writer = run.block()
    run.submit(admitted[:1])
    run.idle(0)  # its write fails: recording is interrupted, as in a run, before the rest arrives
    run.submit(admitted[1:])
    run.submit(beyond)
    assert run.stored() == [anchor_entry.observation_id]  # nothing more could be written meanwhile
    run.release(writer)
    run.idle(2)
    after = visit(9002, 2000, "after")  # the reference run's last visit, once writes work again
    run.submit(after)
    component = run.settle()
    submitted = [anchor_entry, *admitted, *beyond, *after]
    assert len(submitted) == 262
    assert run.stored() == ids(submitted)  # each once, in arrival order
    assert run.rows("SELECT count(*) FROM incident_evidence") == [(262,)]
    [(case,)] = run.rows("SELECT incident_id FROM incidents WHERE zone_id = 'separate'")  # the visit that had no case
    assert run.rows("SELECT phase FROM incident_evidence WHERE incident_id = ? ORDER BY evidence_seq", (case,)) == [
        ("entered",), ("ended",)]
    assert (component["pending_signals"], component["signals_dropped"]) == (0, 0)
    assert component["recording"]["totals"]["lost"] == 0 and component["recording"]["loss_gaps"] == []
    assert run.stop()["signals_not_recorded"] == 0


def test_two_observations_waiting_at_an_abrupt_exit_are_recorded_after_a_restart(tmp_path) -> None:
    """Below the memory bound: two observations wait behind a held write lock and the process exits at once (no stop,
    no flush, nothing closed). A new process on the same store records both, once, in order; a further restart
    changes nothing."""
    witness = process("crash", tmp_path, 2, expect=73)
    assert (witness["pending_before_exit"], witness["dropped_before_exit"], witness["lock_held"]) == (2, 0, True)
    expected = [*witness["stored_before_outage"], *witness["waiting"]]
    first = process("resume", tmp_path)
    assert first["stored"] == expected and first["integrity"] == [["ok"]]
    assert (first["pending"], first["dropped"], first["stop"]["signals_not_recorded"]) == (0, 0, 0)
    again = process("resume", tmp_path)
    assert again["stored"] == expected and again["integrity"] == [["ok"]]
    assert again["counts"] == first["counts"]


# ------------------------------------------------------------------ what is said while it waits, and after


def test_the_status_says_where_each_waiting_observation_is_and_what_was_recovered(tmp_path) -> None:
    """Waiting observations are said by where they wait: committed to the queue file, or in memory only. After the
    restart the status says how many were found in the queue and recorded; the queue file is gone once empty."""
    witness = process("crash", tmp_path, 2, expect=73)
    assert [row[1:3] for row in queue_rows(tmp_path)] == [(name, "pending") for name in witness["waiting"]]
    run = Run(tmp_path)
    start = run.assembly.startup["observation_queue"]
    assert (start["state"], start["problem"], start["found_at_start"]) == ("open", None, 2)
    component = run.status()  # before any step: nothing was recorded ahead of the loop
    assert run.stored() == witness["stored_before_outage"]
    queue = component["queue"]
    assert (component["pending_signals"], queue["waiting_durable"], queue["waiting_memory_only"]) == (2, 2, 0)
    assert "committed to a queue file beside the incident database" in component["durability"]
    component = run.settle()
    queue = component["queue"]
    assert (queue["found_at_start"], queue["replayed"], queue["waiting_durable"], queue["state"]) == (2, 2, 0, "accepting")
    assert run.stored() == [*witness["stored_before_outage"], *witness["waiting"]]
    assert component["state"] == "ok" and component["signals_dropped"] == 0
    stop = run.stop()
    assert (stop["signals_not_recorded"], stop["signals_queued_at_stop"], stop["signals_kept_not_replayed"]) == (0, 0, 0)
    assert not (tmp_path / QUEUE).exists()  # an empty queue leaves no file


def test_a_launch_that_loses_no_write_leaves_no_queue_file_and_a_stop_while_waiting_keeps_it(tmp_path) -> None:
    clean = Run(tmp_path / "clean")
    clean.submit(visit(1, 5))
    clean.settle()
    assert clean.queue.view()["data_bytes"] is not None  # the file exists while the run does
    clean.stop()
    assert sorted(item.name for item in (tmp_path / "clean").iterdir()) == ["sentinel.db", "sentinel.db.lock"]
    held = Run(tmp_path / "held")
    writer = held.block()
    waiting = [*visit(1, 5), *visit(2, 20)]
    held.submit(waiting)
    held.idle(0)
    stop = held.stop()  # a graceful stop while the database still refuses writes
    held.release(writer)
    assert (stop["signals_queued_at_stop"], stop["signals_not_recorded"]) == (4, 0)  # committed: not lost
    assert "signals_pending_at_stop" not in stop  # nothing was in memory only, nothing dropped
    assert [row[1] for row in queue_rows(tmp_path / "held")] == ids(waiting)
    again = Run(tmp_path / "held")
    assert again.settle()["queue"]["replayed"] == 4 and again.stored() == ids(waiting)
    again.stop()
    assert not (tmp_path / "held" / QUEUE).exists()


def test_only_the_signal_is_queued_never_a_picture_an_address_or_a_credential(tmp_path, monkeypatch) -> None:
    """A queue row holds the observation's ID, its run, its own times, its arrival number and the signal record()
    takes. The camera's address and a channel's token, present in the process, are nowhere in the file."""
    secret_url = "rtsp://admin:hunter2@192.0.2.10:554/cam/realmonitor?channel=1&subtype=1"
    monkeypatch.setenv("SENTINEL_RTSP_URL", secret_url)
    monkeypatch.setenv("SENTINEL_TELEGRAM_BOT_TOKEN", "123456789:FAKE-test-token-not-real")
    run = Run(tmp_path, notifications={"channels": ["telegram"]})
    writer = run.block()
    waiting = [*visit(1, 5), *visit(2, 20)]
    run.submit(waiting)
    run.idle(0)
    run.queue._c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    columns = [row[1] for row in run.queue._c.execute("PRAGMA table_info(pending)").fetchall()]
    assert columns == ["seq", "observation_id", "run", "observed_utc", "boot_id", "observed_mono_ns", "queued_utc",
                       "digest", "state", "problem", "signal"]
    seq, name, queued_run, observed, boot, mono, text = run.queue._c.execute(
        "SELECT seq, observation_id, run, observed_utc, boot_id, observed_mono_ns, signal FROM pending ORDER BY seq"
    ).fetchone()
    first = waiting[0]
    assert (seq, name, observed, boot, mono) == (1, first.observation_id, first.observed_utc.isoformat(),
                                                 first.boot_id, first.observed_mono_ns)
    assert queued_run == f"{tmp_path.parent.name}/{tmp_path.name}"  # the run it belongs to
    assert json.loads(text) == json.loads(first.model_dump_json())  # exactly the signal, and nothing beside it
    for part in tmp_path.iterdir():
        if part.name.startswith(QUEUE):
            content = part.read_bytes()
            for forbidden in (b"hunter2", b"rtsp://", b"192.0.2.10", b"FAKE-test-token", b"JFIF", b"\x89PNG"):
                assert forbidden not in content, (part.name, forbidden)
            assert oct(part.stat().st_mode & 0o777) == "0o600", part.name  # the owner's alone
    run.release(writer)
    run.settle()
    run.stop()


# ------------------------------------------------------------------ abrupt stops at each point of an observation's way


@pytest.mark.parametrize("point,recorded", [
    ("before_queue_commit", False),  # never committed anywhere: it is gone, and nothing says otherwise
    ("after_queue_commit", True),  # committed to the queue, its record not attempted: recorded after the restart
    ("after_incident_commit", True),  # recorded, its queue row not yet removed: found recorded, removed, once
])
def test_a_process_killed_at_each_point_records_the_observation_once_or_never_claims_it(tmp_path, point, recorded) -> None:
    witness = process("crash", tmp_path, 1, point, expect=73)
    [name] = witness["waiting"]
    queued = [row[1] for row in queue_rows(tmp_path)]
    assert queued == ([] if point == "before_queue_commit" else [name])
    first = process("resume", tmp_path)
    expected = [*witness["stored_before_outage"], *([name] if recorded else [])]
    assert first["stored"] == expected and first["integrity"] == [["ok"]]
    assert first["counts"]["incident_evidence"] == len(expected)
    queue = first["component"]["queue"]
    assert queue["found_at_start"] == (0 if point == "before_queue_commit" else 1)
    assert first["component"]["recording"]["totals"]["lost"] == 0 and first["dropped"] == 0
    assert not first["queue_file_left"]
    again = process("resume", tmp_path)  # recovering twice changes nothing
    assert (again["stored"], again["counts"]) == (first["stored"], first["counts"])
    assert again["component"]["queue"]["found_at_start"] == 0


def test_a_restart_killed_during_the_replay_is_finished_by_the_next_one_in_order(tmp_path) -> None:
    """Six observations wait at an abrupt stop. The first restart is killed after recording three (the third's queue
    row not yet removed); the next one records the rest. Each is stored once, in arrival order."""
    witness = process("crash", tmp_path, 6, expect=73)
    expected = [*witness["stored_before_outage"], *witness["waiting"]]
    process("resume", tmp_path, "--die-after", 3, expect=74)
    left = [row[1] for row in queue_rows(tmp_path)]
    assert left == witness["waiting"][2:]  # two removed; the third recorded but still queued
    second = process("resume", tmp_path)
    assert second["stored"] == expected and second["integrity"] == [["ok"]]
    assert second["counts"]["incident_evidence"] == len(expected) and second["counts"]["observations"] == len(expected)
    queue = second["component"]["queue"]
    assert (queue["found_at_start"], queue["replayed"]) == (4, 4)  # one of the four was already recorded
    third = process("resume", tmp_path)
    assert (third["stored"], third["counts"]) == (second["stored"], second["counts"])


# ------------------------------------------------------------------ acknowledgements, reused IDs


def test_a_lost_acknowledgement_of_either_kind_never_records_twice(tmp_path) -> None:
    """record() commits and its return is lost: the retry finds the same observation stored and the queue lets go of
    it. The queue's own removal fails: the row is removed with the next write there, or found recorded after a
    restart. One record each, in order."""
    run = Run(tmp_path, notifications={"channels": ["telegram"]})
    record, lost = run.runtime._incidents.record, {"n": 1}

    def committed_then_lost(signal):
        result = record(signal)
        if lost["n"]:
            lost["n"] -= 1
            raise sqlite3.OperationalError("disk I/O error after commit")
        return result

    run.runtime._incidents.record = committed_then_lost
    first, second = visit(1, 5)
    run.submit([first, second])
    run.idle(0)
    assert run.stored() == [first.observation_id] and run.status()["queue"]["waiting_durable"] == 2
    run.settle()
    assert run.stored() == ids([first, second]) and run.runtime.counters["record_duplicate"] == 1
    counts = run.counts()
    assert (counts["incident_evidence"], counts["incidents"], counts["outbox"]) == (2, 1, 1)  # one alert row, not two
    # the queue's own removal fails for the next observation
    third = visit(2, 30)[0]
    faults = run.faults()
    faults.fail("DELETE", sqlite3.OperationalError("disk I/O error"), times=1)
    run.submit([third])
    run.idle(0)
    assert run.stored()[-1] == third.observation_id
    assert [row[1] for row in run.queue._c.execute("SELECT seq, observation_id FROM pending").fetchall()] == [
        third.observation_id]  # recorded, its row still in the file
    assert run.status()["queue"]["waiting_durable"] == 0  # and not counted as waiting
    run.idle(1.1)
    fourth = visit(3, 50)[0]
    run.submit([fourth])  # the next write there carries the removal
    run.settle()
    assert run.queue._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
    assert run.stored() == ids([first, second, third, fourth])
    assert run.counts()["incident_evidence"] == 4
    run.stop()


def test_a_reused_id_is_absorbed_when_identical_and_refused_when_it_differs(tmp_path) -> None:
    run = Run(tmp_path)
    writer = run.block()
    entry = visit(1, 5)[0]
    other = visit(1, 300)[0]  # the same ID, another observation
    assert other.observation_id == entry.observation_id and other.payload != entry.payload
    run.submit([entry, entry, other])
    component = run.incidents()
    queue = component["queue"]
    assert (component["pending_signals"], queue["repeated"], queue["conflicting"]) == (1, 1, 1)
    run.release(writer)
    component = run.settle()
    assert run.stored() == [entry.observation_id]
    [(payload,)] = run.rows("SELECT payload FROM incident_evidence")
    assert payload == entry.payload  # the first one's content, unchanged
    assert component["signals_dropped"] == 0
    run.stop()


def test_a_queued_observation_whose_id_is_recorded_with_other_content_is_kept_and_never_replayed(tmp_path) -> None:
    """The incident database already holds an ID with other content (never from this build's own retries). The queued
    row is not recorded, not removed and not replayed again; the status says it is kept."""
    run = Run(tmp_path)
    entry = visit(1, 5)[0]
    run.submit([entry])
    run.settle()
    other = visit(1, 300)[0]
    writer = run.block()
    run.submit([other, visit(2, 400)[0]])
    run.idle(0)
    run.release(writer)
    component = run.settle()
    assert run.stored() == [entry.observation_id, "zone-door-2.entered"]  # the next one was not held up
    queue = component["queue"]
    assert (queue["held"], queue["conflicting"], queue["waiting_durable"]) == (1, 1, 0)
    assert component["state"] == "degraded"
    assert "1 queued rule observation(s) kept and not recorded (not replayable)" in run.runtime.snapshot()["degraded"]
    stop = run.stop()
    assert (stop["signals_kept_not_replayed"], stop["signals_queued_at_stop"]) == (1, 0)
    assert queue_rows(tmp_path) == [(2, entry.observation_id, "held", "recorded_with_other_content")]
    again = Run(tmp_path)  # a restart does not replay it, and keeps it
    component = again.settle()
    assert (component["queue"]["held"], component["queue"]["found_at_start"], component["pending_signals"]) == (1, 0, 0)
    assert again.counts()["incident_evidence"] == 2
    again.stop()
    assert queue_rows(tmp_path) == [(2, entry.observation_id, "held", "recorded_with_other_content")]


# ------------------------------------------------------------------ when the queue cannot take an observation


def test_the_memory_fallback_keeps_arrival_order_and_is_committed_once_the_queue_takes_writes_again(tmp_path) -> None:
    """The queue refuses two arrivals (an injected failure of its file) while the incident database is locked too:
    they wait in memory only, said so, behind the earlier committed ones and before the later ones. When the queue
    works again they are committed under their own arrival numbers; everything is recorded in arrival order."""
    run = Run(tmp_path)
    writer = run.block()
    signals = [visit(number, 10 + number * 4)[0] for number in range(1, 7)]
    run.submit(signals[:2])
    run.idle(0)
    faults = run.faults()
    faults.fail("INSERT INTO pending", sqlite3.OperationalError("disk I/O error"))
    run.submit(signals[2:4])  # refused by the queue: memory only
    component = run.status()
    queue = component["queue"]
    assert (queue["waiting_durable"], queue["waiting_memory_only"], queue["state"]) == (2, 2, "refusing")
    assert queue["problem"] == "unavailable:io_error" and component["signals_dropped"] == 0
    assert "2 waiting rule observation(s) are in memory only: lost if the process stops" in run.runtime.snapshot()["degraded"]
    faults.clear()
    run.idle(1.1)  # past the queue's own retry wait: the two are committed now, under their arrival numbers
    run.submit(signals[4:])
    component = run.status()
    assert (component["queue"]["waiting_durable"], component["queue"]["waiting_memory_only"]) == (6, 0)
    assert component["queue"]["queued_late"] == 2
    assert [row[0] for row in run.queue._c.execute("SELECT observation_id FROM pending ORDER BY seq").fetchall()] == ids(signals)
    run.release(writer)
    run.settle()
    assert run.stored() == ids(signals)
    run.stop()


def test_with_the_queue_refusing_the_old_bound_holds_and_the_first_beyond_it_is_lost_with_its_time(tmp_path) -> None:
    """The fallback is the bounded memory, as before the queue existed. A full volume, simulated: the volume reads
    no free space and the queue's inserts fail as SQLite fails them on one. With the incident database locked too,
    MAX_PENDING_SIGNALS wait (the one the queue already held, the rest in memory only) and each further one is
    dropped, counted and shown with its own time. What the queue held before the volume filled is kept."""
    run = Run(tmp_path, devices={"volume": volume(free=0)})
    writer = run.block()
    early = [visit(9000, 1, "anchor")[0]]
    run.submit(early)
    run.idle(0)  # committed to the queue, its record failing
    faults = run.faults()
    faults.fail("INSERT INTO pending", sqlite3.OperationalError("database or disk is full"))
    filling = [visit(number, 10 + number * 4)[0] for number in range(1, MAX_PENDING_SIGNALS)]
    run.submit(filling)
    component = run.status()
    queue = component["queue"]
    assert (component["pending_signals"], component["signals_dropped"]) == (MAX_PENDING_SIGNALS, 0)
    assert (queue["waiting_durable"], queue["waiting_memory_only"]) == (1, MAX_PENDING_SIGNALS - 1)
    lost = [visit(5000 + number, 3000 + number * 7)[0] for number in range(3)]
    run.submit(lost)
    component = run.status()
    failing = component["recording"]["failing"]
    assert (component["pending_signals"], component["signals_dropped"], failing["lost"]) == (MAX_PENDING_SIGNALS, 3, 3)
    assert (failing["lost_first_observed_utc"], failing["lost_last_observed_utc"]) == (
        lost[0].observed_utc.isoformat(), lost[-1].observed_utc.isoformat())
    assert queue_reason(run) == "unavailable:full"
    assert run.queue._c._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 1  # the durable row is intact
    run.release(writer)
    component = run.settle()
    assert run.stored() == ids([*early, *filling])  # in arrival order, the three lost ones absent
    assert (component["signals_dropped"], component["recording"]["loss_gaps"][0]["lost"]) == (3, 3)
    stop = run.stop()
    assert (stop["signals_not_recorded"], stop["signals_dropped"], stop["signals_queued_at_stop"]) == (3, 3, 0)


def queue_reason(run: Run) -> str | None:
    return run.status()["queue"]["problem"]


def test_a_backlog_beyond_memory_waits_in_the_queue_alone_and_drains_in_bounded_steps(tmp_path) -> None:
    """600 observations arrive while the database is locked: 256 are held in memory, the rest wait in the queue file
    alone, none is lost. Once writes work, one step records at most DRAIN_STEP_ROWS; everything is stored in arrival
    order, and the queue's file gives its pages back."""
    from sentinel.demo_runtime import DRAIN_STEP_ROWS

    run = Run(tmp_path)
    writer = run.block()
    signals = [signal for number in range(1, 301) for signal in visit(number, 10 + number * 5)]
    run.submit(signals[:1])
    run.idle(0)
    run.submit(signals[1:])
    component = run.status()
    queue = component["queue"]
    assert (component["pending_signals"], component["pending_limit"], component["signals_dropped"]) == (600, 256, 0)
    assert (queue["waiting_durable"], queue["waiting_memory_only"]) == (600, 0)
    assert len(run.runtime._pending) == MAX_PENDING_SIGNALS  # memory holds the head of the order, no more
    grown = queue["data_bytes"]
    run.release(writer)
    run.idle(1.1)
    assert len(run.stored()) <= DRAIN_STEP_ROWS  # one step: a bounded part
    steps = 1
    while run.status()["pending_signals"]:
        before = len(run.stored())
        run.idle(0.1)
        steps += 1
        assert len(run.stored()) - before <= DRAIN_STEP_ROWS
        assert steps < 400
    assert steps >= 600 // DRAIN_STEP_ROWS
    assert run.stored() == ids(signals)
    queue = run.status()["queue"]
    assert queue["data_bytes"] < grown // 10 and queue["waiting_durable"] == 0
    run.stop()


def test_the_queue_s_size_limit_refuses_further_rows_keeps_what_it_holds_and_recovers(tmp_path) -> None:
    """A small data limit (injected policy): the queue takes rows up to it, refuses the next ("queue_full"), keeps
    every row it holds, and the bounded memory then drops, counted. After the drain it takes rows again."""
    from sentinel.storage.spool import SpoolPolicy

    run = Run(tmp_path, options={"queue_policy": SpoolPolicy(data_limit_bytes=96 * 4096)})
    writer = run.block()
    signals = [visit(number, 10 + number * 4)[0] for number in range(1, 700)]
    run.submit(signals[:1])
    run.idle(0)
    run.submit(signals[1:])
    component = run.status()
    queue = component["queue"]
    held = queue["waiting_durable"]
    assert queue["problem"] == "queue_full" and queue["state"] == "refusing"
    assert MAX_PENDING_SIGNALS > held > 100 and queue["data_bytes"] <= 96 * 4096
    # the queue full, memory takes none either: it is behind the queue's own rows only while they fit in memory
    assert component["pending_signals"] == MAX_PENDING_SIGNALS
    assert component["signals_dropped"] == len(signals) - MAX_PENDING_SIGNALS
    assert queue["waiting_memory_only"] == MAX_PENDING_SIGNALS - held
    run.release(writer)
    component = run.settle()
    assert run.stored() == ids(signals[:MAX_PENDING_SIGNALS])
    assert component["queue"]["state"] == "accepting" and component["queue"]["waiting_durable"] == 0
    more = visit(9000, 9000, "after")
    run.submit(more)
    run.settle()
    assert run.stored()[-2:] == ids(more)
    run.stop()


def test_below_the_volume_s_reserve_the_queue_takes_no_backlog_and_none_on_a_read_only_volume(tmp_path) -> None:
    """The volume's free space is below the reserve (a given reading, 5 GB free of 100 GB: the reserve is 10 GB):
    the queue keeps its working size (RESERVE_WORKING_ROWS waiting rows) and refuses a backlog; on a read-only volume
    it takes nothing. What it refuses waits in memory only, said so."""
    from sentinel.storage.spool import RESERVE_WORKING_ROWS

    low = Run(tmp_path / "low", devices={"volume": volume(free=5 * 10**9)})
    writer = low.block()
    signals = [visit(number, 10 + number * 4)[0] for number in range(1, 41)]
    low.submit(signals)
    component = low.status()
    queue = component["queue"]
    assert (queue["waiting_durable"], queue["waiting_memory_only"]) == (RESERVE_WORKING_ROWS, 40 - RESERVE_WORKING_ROWS)
    assert (queue["state"], queue["problem"]) == ("refusing", "volume_at_reserve")
    assert component["signals_dropped"] == 0
    low.release(writer)
    low.settle()
    assert low.stored() == ids(signals)
    low.stop()
    read_only = Run(tmp_path / "ro", devices={"volume": volume(read_only=True)})
    read_only.submit(visit(1, 5))
    component = read_only.status()
    assert component["queue"]["problem"] == "volume_read_only" and component["queue"]["waiting_durable"] == 0
    read_only.settle()  # the incident database of this test still takes writes: recorded from memory
    assert len(read_only.stored()) == 2
    read_only.stop()


def test_a_reader_that_keeps_the_queue_file_open_stops_its_log_at_the_bound(tmp_path) -> None:
    """Another program holds a read transaction on the queue file: its write-ahead log cannot be reset, and every
    commit makes it longer. At the log's bound (a small injected one) the queue writes nothing more: new observations
    wait in memory only, and removals are remembered. When the reader ends, the log is reset and the queue goes on."""
    from sentinel.storage.spool import SpoolPolicy

    limit = 256 * 1024
    run = Run(tmp_path, options={"queue_policy": SpoolPolicy(log_limit_bytes=limit)})
    run.submit(visit(9000, 1, "anchor"))
    run.settle()
    reader = sqlite3.connect(f"file:{tmp_path / QUEUE}?mode=ro", uri=True, isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM pending").fetchone()
    signals = [signal for number in range(1, 151) for signal in visit(number, 10 + number * 5)]
    for signal in signals:
        run.submit([signal])
        run.idle(0)
    component = run.status()
    queue = component["queue"]
    assert queue["problem"] == "log_held_by_a_reader" and queue["state"] == "refusing"
    assert limit < queue["log_bytes"] < limit + 64 * 1024  # stopped at its bound, not growing with every commit
    assert run.stored()[1:] == ["zone-anchor-9000.ended", *ids(signals)]  # recording itself went on, from memory
    assert component["signals_dropped"] == 0
    reader.execute("COMMIT")
    reader.close()
    for _ in range(6):
        run.idle(1.1)  # no observation arrives: the queue's own check resets the log and commits what it owed
    queue = run.status()["queue"]
    assert (queue["state"], queue["problem"]) == ("accepting", None) and queue["log_bytes"] <= limit
    assert run.queue._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
    more = visit(9001, 5000, "after")
    run.submit(more)
    run.settle()
    queue = run.status()["queue"]
    assert (queue["state"], queue["problem"]) == ("accepting", None) and queue["log_bytes"] <= limit
    assert run.queue._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 0  # the remembered removals applied
    assert run.stored()[-2:] == ids(more)
    run.stop()
    assert not (tmp_path / QUEUE).exists()


def test_another_writer_on_the_queue_file_costs_the_loop_little_and_loses_nothing(tmp_path) -> None:
    """A foreign connection holds the queue file's write lock: the queue's own write waits at most its short busy
    timeout, the observation waits in memory only and is recorded; nothing is lost."""
    import time

    run = Run(tmp_path)
    foreign = sqlite3.connect(tmp_path / QUEUE, isolation_level=None)
    foreign.execute("BEGIN IMMEDIATE")
    started = time.monotonic()
    run.submit(visit(1, 5))
    took = time.monotonic() - started
    assert took < 1.0, took  # two writes, each waiting 0.1 s at most (the second not attempted: the retry wait)
    component = run.status()
    assert component["queue"]["problem"] == "unavailable:locked" and component["queue"]["waiting_memory_only"] == 2
    foreign.rollback()
    foreign.close()
    run.settle()
    assert len(run.stored()) == 2 and run.status()["signals_dropped"] == 0
    run.stop()


# ------------------------------------------------------------------ a file at the queue's place that is not usable


def test_a_damaged_queue_file_is_left_exactly_as_it_is_and_the_run_says_it_has_no_queue(tmp_path) -> None:
    tmp_path.mkdir(exist_ok=True)
    garbage = b"not a database at all " * 200
    (tmp_path / QUEUE).write_bytes(garbage)
    run = Run(tmp_path)
    start = run.assembly.startup["observation_queue"]
    assert (start["state"], start["problem"]) == ("unavailable", "damaged")
    component = run.status()
    assert (component["queue"]["state"], component["queue"]["problem"]) == ("unavailable", "damaged")
    assert component["state"] == "degraded" and "held in memory only" in component["durability"]
    assert any(text.startswith("observation queue unavailable (damaged)") for text in run.runtime.snapshot()["degraded"])
    run.submit(visit(1, 5))
    run.settle()
    assert len(run.stored()) == 2  # monitoring goes on, from memory
    stop = run.stop()
    assert stop["signals_queued_at_stop"] == 0
    assert (tmp_path / QUEUE).read_bytes() == garbage  # never repaired, replaced or removed


@needs_permissions
def test_a_queue_file_that_cannot_be_written_or_is_not_a_plain_file_is_not_used(tmp_path) -> None:
    locked = tmp_path / "locked"
    made = Run(locked)
    writer = made.block()
    made.submit(visit(1, 5))
    made.idle(0)
    made.stop()
    made.release(writer)
    before = (locked / QUEUE).read_bytes()
    os.chmod(locked / QUEUE, 0o400)
    try:
        run = Run(locked)
        component = run.status()
        assert component["queue"]["state"] != "accepting" and component["queue"]["problem"].startswith("unavailable:")
        run.stop()
        assert (locked / QUEUE).read_bytes() == before  # its row is still there, untouched
    finally:
        os.chmod(locked / QUEUE, 0o600)
    again = Run(locked)  # once it can be written, its two rows (the visit's entry and exit) are recorded
    again.settle()
    assert len(again.stored()) == 2
    again.stop()
    linked = tmp_path / "linked"
    linked.mkdir()
    target = tmp_path / "elsewhere.db"
    target.write_bytes(b"")
    os.symlink(target, linked / QUEUE)
    run = Run(linked)
    assert run.status()["queue"]["problem"] == "not_a_plain_file"
    run.stop()
    assert os.path.islink(linked / QUEUE) and target.read_bytes() == b""  # never followed, never replaced


# ------------------------------------------------------------------ pictures: its own frame, or none


@pytest.mark.parametrize("flaky", [None, {"before": 2}])
def test_with_the_queue_an_incident_s_snapshot_is_still_the_frame_its_observation_came_from(tmp_path, flaky) -> None:
    """A healthy run with the queue keeps its snapshots as before: the observation is committed to the queue and
    recorded in the same step with its own frame's picture, also when its record succeeds only two seconds later
    (the frame is held with it meanwhile, within the existing bound of pinned frames)."""
    from test_demo_runtime import Harness, labelled, snapshot_row, trigger

    h = Harness(tmp_path, snapshots=True, queue=True, **({"flaky": flaky} if flaky else {}))
    h.writer.start()
    pinned = []
    try:
        for n in range(45):
            h.frame(image=labelled(n))
            pinned.append(h.runtime.snapshot()["components"]["snapshots"]["pinned_frames"])
        incident_id, state, reason, _, seq, name = snapshot_row(h)
    finally:
        assert h.writer.stop(5.0)
    source = trigger(h)
    assert (state, reason, seq) == ("saved", None, source.frame_seq)
    data = (tmp_path / "snapshots" / name).read_bytes()
    assert f"<frame-{source.frame_seq}>".encode() in data and b"<frame-44>" not in data
    assert max(pinned) <= 1 and pinned[-1] == 0  # bounded memory: its image waited with it, then was released
    queue = h.runtime.snapshot()["components"]["incidents"]["queue"]
    assert (queue["state"], queue["waiting_durable"], queue["waiting_memory_only"]) == ("accepting", 0, 0)
    h.runtime.shutdown()
    assert h.queue.close() is True  # nothing waited at the end: no file is left
    h.db.close()


def test_an_observation_recorded_after_a_restart_gets_no_picture_and_never_a_newer_frame_s(tmp_path) -> None:
    """An entry waits in the queue when its process ends (its frame's picture was in that process's memory only).
    The next process records the entry, opening its incident, without a snapshot and without asking the scene lane:
    the frames it sees now are other frames, and none of them is attached."""
    from test_demo_runtime import Harness, labelled

    first = Harness(tmp_path, snapshots=True, queue=True)
    first.db.connection.execute("PRAGMA busy_timeout = 0")
    writer = sqlite3.connect(first.db.path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    for n in range(12):  # a person stands in the zone: the entry is observed, and cannot be recorded
        first.frame(image=labelled(n))
    assert first.runtime.snapshot()["components"]["incidents"]["queue"]["waiting_durable"] == 1
    writer.rollback()
    writer.close()
    first.queue._c.close()  # the process ends here: no stop, no flush
    first.db.close()
    second = Harness(tmp_path, snapshots=True, queue=True)
    second.writer.start()
    try:
        for n in range(100, 110):
            second.frame([], image=labelled(n))  # newer frames, nobody in them
    finally:
        assert second.writer.stop(5.0)
    assert second.rows("SELECT count(*) FROM incidents") == [(1,)]  # the entry opened its incident now
    assert second.rows("SELECT count(*) FROM incident_snapshots") == [(0,)]
    assert not any((tmp_path / "snapshots").glob("*.jpg")) and not any((tmp_path / "snapshots").glob("*.jpeg"))
    status = second.runtime.snapshot()
    assert status["components"]["snapshots"]["writer"] == {}  # no snapshot job was made at all
    assert status["components"]["incidents"]["queue"]["replayed"] == 1
    second.runtime.shutdown()
    second.queue.close()
    second.db.close()


# ------------------------------------------------------------------ found while reading the change again


def test_an_empty_file_left_at_the_queue_s_place_is_initialised_and_someone_else_s_database_is_not(tmp_path) -> None:
    """A stop during the queue's creation can leave a file with nothing in it (no bytes, or an SQLite header and no
    table). It holds nothing, so the next start makes it the queue; it used to be refused for good as "not an
    observation queue". A database with a table of its own is someone's data: left exactly as it is."""
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / QUEUE).write_bytes(b"")
    run = Run(bare)
    assert run.assembly.startup["observation_queue"] == {"state": "open", "problem": None, "found_at_start": 0,
                                                         "earlier_runs": None}
    writer = run.block()
    run.submit(visit(1, 5))
    run.idle(0)
    assert run.status()["queue"]["waiting_durable"] == 2
    run.release(writer)
    run.settle()
    run.stop()
    header = tmp_path / "header"
    header.mkdir()
    made = sqlite3.connect(header / QUEUE)
    made.execute("PRAGMA journal_mode = WAL")  # the header page, and no table: as a creation that never committed
    made.close()
    run = Run(header)
    assert run.status()["queue"]["state"] == "accepting"
    run.stop()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    other = sqlite3.connect(foreign / QUEUE)
    other.execute("CREATE TABLE notes (text TEXT)")
    other.execute("INSERT INTO notes VALUES ('someone else''s')")
    other.commit()
    other.close()
    before = (foreign / QUEUE).read_bytes()
    run = Run(foreign)
    assert run.status()["queue"]["problem"] == "not_an_observation_queue"
    run.stop()
    assert (foreign / QUEUE).read_bytes() == before


def test_an_arrival_whose_id_is_kept_out_of_the_replay_is_counted_as_refused_not_absorbed(tmp_path) -> None:
    """A queued row is kept and never replayed (its ID is recorded with other content). The same observation arriving
    again cannot be recorded either: it is counted as refused. It used to be taken for a repeat of a waiting
    observation, as if the kept row were going to be recorded."""
    run = Run(tmp_path)
    entry, other = visit(1, 5)[0], visit(1, 300)[0]
    run.submit([entry])
    run.settle()
    run.submit([other])
    run.settle()
    queue = run.status()["queue"]
    assert (queue["held"], queue["conflicting"], queue["repeated"]) == (1, 1, 0)
    run.submit([other])  # the kept row's own content, again
    queue = run.status()["queue"]
    assert (queue["held"], queue["conflicting"], queue["repeated"]) == (1, 2, 0)
    assert run.stored() == [entry.observation_id]
    run.stop()


def test_one_full_error_of_a_small_queue_does_not_close_it_for_the_rest_of_the_run(tmp_path) -> None:
    """SQLite reports "database or disk is full" once while the queue is far from its own limit (the volume, for a
    moment). Nothing waits in the queue, so nothing will ever be removed from it: it must try again after its wait,
    not hold itself full for the rest of the run."""
    run = Run(tmp_path)
    run.submit(visit(1, 5))
    run.settle()
    faults = run.faults()
    faults.fail("INSERT INTO pending", sqlite3.OperationalError("database or disk is full"), times=1)
    run.submit(visit(2, 40)[:1])
    queue = run.status()["queue"]
    assert (queue["problem"], queue["waiting_memory_only"]) == ("unavailable:full", 1)
    run.settle()
    run.idle(1.1)
    writer = run.block()
    run.submit(visit(3, 80))
    run.idle(0)
    queue = run.status()["queue"]
    assert (queue["state"], queue["problem"], queue["waiting_durable"]) == ("accepting", None, 2)
    run.release(writer)
    run.settle()
    run.stop()


def test_the_status_stops_saying_the_queue_refuses_once_its_bound_no_longer_holds(tmp_path) -> None:
    """Below the volume's reserve the queue refused a backlog. Once what it held is recorded, it would take the next
    observation: the status says so at its next report, without waiting for one to arrive."""
    run = Run(tmp_path, devices={"volume": volume(free=5 * 10**9)})
    writer = run.block()
    run.submit([visit(number, 10 + number * 4)[0] for number in range(1, 31)])
    assert run.status()["queue"]["problem"] == "volume_at_reserve"
    run.release(writer)
    component = run.settle()
    assert (component["queue"]["state"], component["queue"]["problem"]) == ("accepting", None)
    assert component["state"] == "ok"
    run.stop()


def test_a_queue_file_that_failed_is_found_working_again_without_waiting_for_an_observation(tmp_path) -> None:
    """The queue's file fails for one visit (an injected input/output error; the visit is recorded from memory) and
    then works again while nothing happens at the doorway. A small write check finds that within seconds, so the
    status does not go on saying that the queue refuses until the next observation arrives, perhaps hours later."""
    run = Run(tmp_path)
    faults = run.faults()
    faults.fail("INSERT INTO pending", sqlite3.OperationalError("disk I/O error"))
    faults.fail("UPDATE meta", sqlite3.OperationalError("disk I/O error"))
    run.submit(visit(1, 5))
    run.settle()  # recorded from memory: the incident database itself works
    assert len(run.stored()) == 2
    component = run.status()
    assert (component["queue"]["state"], component["queue"]["problem"]) == ("refusing", "unavailable:io_error")
    assert component["state"] == "degraded"
    for _ in range(4):
        run.idle(2.0)  # still failing: the check fails too, and the status says the same
    assert run.status()["queue"]["problem"] == "unavailable:io_error"
    faults.clear()
    for _ in range(4):
        run.idle(2.0)  # no observation arrives
    component = run.status()
    assert (component["queue"]["state"], component["queue"]["problem"], component["state"]) == ("accepting", None, "ok")
    run.stop()


# ------------------------------------------------------------------ found by the two read-only reviews


def test_a_removal_whose_commit_fails_is_still_remembered_and_made_with_the_next_write(tmp_path) -> None:
    """Review (crash ordering): the queue's removal of a recorded row fails at COMMIT (where a write-ahead log
    reports a full volume or an input/output error), after its DELETE ran. The removal was forgotten: the row stayed
    in the file for the rest of the run, uncounted, and was found "waiting" by the next start. It is remembered until
    a write commits it."""
    run = Run(tmp_path)
    faults = run.faults()
    faults.fail("COMMIT", sqlite3.OperationalError("disk I/O error"), times=1, skip=1)  # the insert's passes
    first = visit(1, 5)[0]
    run.submit([first])
    run.idle(0)
    assert run.stored() == [first.observation_id]
    assert run.queue._c._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 1  # recorded, still in the file
    assert run.status()["queue"]["waiting_durable"] == 0
    run.idle(1.1)
    second = visit(2, 40)[0]
    run.submit([second])  # the next write there carries the removal
    run.settle()
    assert run.queue._c._c.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
    assert run.stored() == ids([first, second])
    stop = run.stop()
    assert stop["signals_queued_at_stop"] == 0 and not (tmp_path / QUEUE).exists()


def test_a_step_s_drain_allowance_starts_when_it_first_records_not_while_it_waits_for_a_frame(tmp_path) -> None:
    """Review (crash ordering): a step's 20 ms allowance was started before the loop's wait for the next frame (66 ms
    at 15 frames a second, 250 ms without a camera), so a real step recorded one row per flush: a backlog of
    thousands took minutes. The allowance starts when the step first records."""
    from sentinel.demo_runtime import DRAIN_STEP_ROWS

    run = Run(tmp_path)
    writer = run.block()
    signals = [visit(number, 10 + number * 4)[0] for number in range(1, 101)]
    run.submit(signals[:1])
    run.idle(0)
    run.submit(signals[1:])
    run.release(writer)
    now = {"ns": 0}
    run.runtime._drain_timer = lambda: now["ns"]
    take = run.runtime._slot.take

    def wait_for_a_frame(timeout):  # none comes: a tenth of a second passes
        now["ns"] += 100_000_000
        return take(0)

    run.runtime._slot.take = wait_for_a_frame
    run.clock.advance(1.1)
    run.runtime.step()
    assert len(run.stored()) == DRAIN_STEP_ROWS
    run.runtime.step()
    assert run.stored() == ids(signals[:2 * DRAIN_STEP_ROWS])
    del run.runtime._slot.take
    run.settle()
    run.stop()


def test_rows_this_build_cannot_read_are_set_aside_unchanged_and_the_rest_is_recorded(tmp_path) -> None:
    """Review (both): rows whose text does not match its digest (or that another build wrote in a form this one does
    not read) were marked as kept for good in the file, so that no build could replay them again, and a batch of
    them ended the reading before the readable rows behind them. They are set aside for this process only, the file
    as it was, and everything readable behind them is recorded in order."""
    made = Run(tmp_path)
    writer = made.block()
    signals = [visit(number, 10 + number * 4)[0] for number in range(1, 44)]
    made.submit(signals)
    made.idle(0)
    made.stop()
    made.release(writer)
    damage = sqlite3.connect(tmp_path / QUEUE)
    damage.execute("UPDATE pending SET signal = replace(signal, 'restricted', 'restricted-x') WHERE seq <= 40")
    damage.commit()
    before = damage.execute("SELECT seq, state, problem, signal FROM pending ORDER BY seq").fetchall()
    damage.close()
    run = Run(tmp_path)
    component = run.settle()
    assert run.stored() == ids(signals[40:])  # the three readable ones behind forty unreadable ones
    queue = component["queue"]
    assert (queue["held"], queue["waiting_durable"], component["pending_signals"]) == (40, 0, 0)
    stop = run.stop()
    assert (stop["signals_kept_not_replayed"], stop["signals_queued_at_stop"]) == (40, 0)
    check = sqlite3.connect(tmp_path / QUEUE)
    after = check.execute("SELECT seq, state, problem, signal FROM pending ORDER BY seq").fetchall()
    check.close()
    assert after == before[:40]  # not marked, not changed: still "pending" for a build that can read them


def test_a_full_error_from_the_volume_does_not_latch_the_queue_as_full_when_nothing_can_be_removed(tmp_path) -> None:
    """Review (crash ordering): after a backlog to the size limit was drained with one row kept, the file's page
    count stayed at the limit; a "full" from the volume then read as the queue's own limit, with no retry and
    nothing left to remove: the run had no queue until its restart, for the wrong reason."""
    from sentinel.media.clock import FakeClock
    from sentinel.storage.spool import CONFLICT_WITH_STORE, ObservationSpool, PutOutcome, SpoolPolicy, SpoolRefused

    from queue_runs import Faults

    clock = FakeClock()
    spool = ObservationSpool.open(tmp_path / QUEUE, run="x/y", clock=clock, statvfs=volume(),
                                  policy=SpoolPolicy(data_limit_bytes=96 * 4096))
    signals = [visit(number, 10 + number * 4)[0] for number in range(1, 400)]
    queued = 0
    with pytest.raises(SpoolRefused, match="queue_full"):
        for seq, signal in enumerate(signals, 1):
            spool.put(signal, seq)
            queued = seq
    spool.hold(1, CONFLICT_WITH_STORE)
    for seq in range(2, queued + 1):
        spool.acknowledge(seq)
    assert (spool.pending, spool.held) == (0, 1)
    spool._c = Faults(spool._c)
    spool._c.fail("INSERT INTO pending", sqlite3.OperationalError("database or disk is full"), times=1)
    with pytest.raises(SpoolRefused, match="unavailable:full"):  # the volume, not the queue's own limit
        spool.put(signals[queued], queued + 1)
    clock.advance(1.1)
    assert spool.put(signals[queued], queued + 1) is PutOutcome.QUEUED  # tried again, and taken
    spool.close()


def test_a_queue_filled_for_a_database_that_is_no_longer_there_is_not_replayed_into_another(tmp_path) -> None:
    """Review (run isolation): a queue was tied to its folder's name only. With the incident database deleted or
    replaced (outside the launcher's layout, where each launch has its own folder), the next start recorded the old
    database's waiting observations into the new one, and its own outbox would alert for them. The queue remembers
    an observation its database holds; a database without it is another one: the queue is left as it is, and said."""
    made = Run(tmp_path)
    made.submit(visit(1, 5))
    made.settle()  # recorded and removed: the queue now knows an observation its database holds
    writer = made.block()
    waiting = [visit(2, 40)[0], visit(3, 80)[0]]
    made.submit(waiting)
    made.idle(0)
    made.stop()
    made.release(writer)
    for part in ("sentinel.db", "sentinel.db.lock"):
        os.unlink(tmp_path / part)  # the operator starts afresh, and the queue file is still there
    before = (tmp_path / QUEUE).read_bytes()
    run = Run(tmp_path)
    start = run.assembly.startup["observation_queue"]
    assert (start["state"], start["problem"]) == ("unavailable", "filled_for_another_database")
    run.submit(visit(9, 200))
    run.settle()
    assert run.stored() == ids(visit(9, 200))  # nothing of the other database's waiting observations
    assert run.counts()["incidents"] == 1
    run.stop()
    assert (tmp_path / QUEUE).read_bytes() == before


# ------------------------------------------------------------------ found by a full suite (20 December, beta.2 fix14)

# The crash program, as the tests above start it, with the first record of its process made to take 30 ms: longer
# than one call of _flush() outside a step has to itself (DRAIN_STEP_NS, 20 ms of the wall clock).
SLOW_FIRST_RECORD = """
import sys
import time
from pathlib import Path

import queue_runs

made = queue_runs.Run.__init__


def with_a_slow_first_record(self, *arguments, **named):
    made(self, *arguments, **named)
    record, calls = self.runtime._incidents.record, []

    def first_is_slow(signal):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(0.03)
        return record(signal)

    self.runtime._incidents.record = first_is_slow


queue_runs.Run.__init__ = with_a_slow_first_record
queue_runs.crash(Path(sys.argv[1]), int(sys.argv[2]), *sys.argv[3:4])
"""


@pytest.mark.parametrize("point", ["waiting", "before_queue_commit", "after_queue_commit", "after_incident_commit"])
def test_the_crash_program_records_its_control_visit_whole_however_long_a_record_takes(tmp_path, point) -> None:
    """The crash program records a control visit's two observations before its outage begins. It did so with one call
    of _flush() outside a step, which records one observation at least and leaves the rest once 20 ms of the wall
    clock are over: when the first record took that long, the visit's exit was still queued at the abrupt stop, and
    the tests above found it beside the observation they wait for (once in a full suite, on a busy disk: "assert
    ['zone-control-7001.ended', 'zone-door-1.entered'] == ['zone-door-1.entered']"). The program's own preparation
    no longer depends on how long a write takes; what each test asserts of the queue is unchanged."""
    assert 0.03 * 10**9 > DRAIN_STEP_NS  # the premise: the injected record outlasts one such call's allowance
    worker = subprocess.run([sys.executable, "-B", "-c", SLOW_FIRST_RECORD, str(tmp_path), "1", point],
                            capture_output=True, text=True, timeout=300, env=ENV)
    assert worker.returncode == 73, (worker.returncode, worker.stderr[-3000:])
    witness = json.loads(worker.stdout.strip().splitlines()[-1])
    assert witness["stored_before_outage"] == ["zone-control-7001.entered", "zone-control-7001.ended"]
    queued = [row[1] for row in queue_rows(tmp_path)]
    assert queued == ([] if point == "before_queue_commit" else witness["waiting"])
