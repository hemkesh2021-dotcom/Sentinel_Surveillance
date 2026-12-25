"""A runtime assembled as ``sentinel run`` assembles it, for the tests of the durable observation queue (beta.2 S9).

``Run`` goes through ``demo_runtime.assemble``: the incident database under its writer lock, and whatever the build
puts between a rule observation and its record. Nothing in ``Run`` itself names that intake, so the two regressions
that use only ``Run`` run on a build with and without it. Synthetic zone observations, a stand-in detector and a
camera source that is never started: no camera, no model, no notification. The volume's free space is always a given
reading, never this machine's own.

``Faults`` wraps the queue's SQLite connection so that chosen statements fail or end the process: a full or failing
volume, a write that never commits, are injected, never produced on the real volume.

As a program it is one process of a restart test (each prints one line of JSON):

    python queue_runs.py crash FOLDER COUNT [POINT]
        record one visit; then, by POINT:
          waiting (default)      hold the incident database's write lock from another connection, queue COUNT
                                 entries, step once, and end with os._exit(73): no stop, no flush, nothing closed
          before_queue_commit    end the process as the first entry's queue row is about to be committed
          after_queue_commit     ... just after it is committed, before its record is attempted
          after_incident_commit  ... just after its record is committed, before the queue removes its row
    python queue_runs.py resume FOLDER [--die-after N]
        a new process on the same folder: step until nothing waits (bounded), print what is stored and the status,
        stop and close; exit 0. With --die-after N it ends with os._exit(74) once N waiting rows are recorded
        (the Nth's removal from the queue not yet committed).
"""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from test_demo_runtime import T0, ThreadedSource, fake_devices, make_config
from test_incident_entries import ended, entered

from sentinel.demo_runtime import RunOptions, assemble
from sentinel.incidents.signals import signal_from_zone
from sentinel.media.clock import FakeClock


def visit(number: int, start_s: float, zone: str = "door"):
    """A visit's two observations, entry then exit, as the zone rule makes them."""
    return (signal_from_zone(entered(number, at_s=start_s, zone=zone)),
            signal_from_zone(ended(number, at_s=start_s, dwell_s=3, zone=zone)))


def volume(free: int = 50 * 10**9, total: int = 100 * 10**9, read_only: bool = False):
    """A volume's reading as ``os.statvfs`` gives it (never this machine's own: a test must not depend on it)."""
    return lambda path: SimpleNamespace(f_bavail=free // 4096, f_blocks=total // 4096, f_frsize=4096,
                                        f_flag=os.ST_RDONLY if read_only else 0, f_files=10**6, f_favail=10**5)


class Faults:
    """The queue's SQLite connection, with statements that fail or end the process on request.

    ``fail(start, error, times, skip)``: a statement that begins with ``start`` raises ``error`` (the next ``times``
    such statements, after letting ``skip`` of them through; times None: until ``clear``). ``die(start, code,
    after)``: the process ends with ``os._exit(code)`` when a statement that begins with ``start`` is about to run
    (``after``: once it has run)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._c = connection
        self._rules: list[list[Any]] = []
        self._deaths: list[tuple[str, int, bool]] = []
        self.statements: list[str] = []

    def fail(self, start: str, error: BaseException, times: int | None = None, skip: int = 0) -> None:
        self._rules.append([start, error, times, skip])

    def die(self, start: str, code: int, *, after: bool = False) -> None:
        self._deaths.append((start, code, after))

    def clear(self) -> None:
        self._rules.clear()
        self._deaths.clear()

    def _before(self, sql: str) -> None:
        text = sql.lstrip()
        self.statements.append(text[:40])
        for start, code, after in self._deaths:
            if text.startswith(start) and not after:
                os._exit(code)
        for rule in self._rules:
            start, error, times, skip = rule
            if not text.startswith(start):
                continue
            if skip:
                rule[3] = skip - 1
                continue
            if times is None or times > 0:
                if times is not None:
                    rule[2] = times - 1
                raise error

    def _after(self, sql: str) -> None:
        for start, code, after in self._deaths:
            if after and sql.lstrip().startswith(start):
                os._exit(code)

    def execute(self, sql: str, *parameters: Any):
        self._before(sql)
        result = self._c.execute(sql, *parameters)
        self._after(sql)
        return result

    def executemany(self, sql: str, *parameters: Any):
        self._before(sql)
        return self._c.executemany(sql, *parameters)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._c, name)


class Run:
    def __init__(self, folder: Path, *, options: dict[str, Any] | None = None, devices: dict[str, Any] | None = None,
                 **config: Any) -> None:
        self.folder = folder
        self.clock = FakeClock(utc=T0)
        made = fake_devices(ThreadedSource())
        if "volume" in {field.name for field in dataclasses.fields(made)}:  # a build with the queue's volume rule
            made = dataclasses.replace(made, **{"volume": volume(), **(devices or {})})
        self.assembly = assemble(make_config(**{"notifications": {"channels": []}, **config}),
                                 RunOptions(folder, folder / "x.engine", **(options or {})), made, self.clock)
        self.runtime, self.db = self.assembly.runtime, self.assembly.database
        self.stopped: dict[str, Any] | None = None

    @property
    def queue(self) -> Any:
        """The runtime's durable queue (storage.spool), or None."""
        return self.runtime._queue

    def faults(self) -> Faults:
        """Put ``Faults`` between the queue and its file (once); returns it."""
        if not isinstance(self.queue._c, Faults):
            self.queue._c = Faults(self.queue._c)
        return self.queue._c

    def submit(self, signals) -> None:
        for signal in signals:
            self.runtime._enqueue(signal, None)

    def idle(self, seconds: float = 0.0) -> None:
        self.clock.advance(seconds)
        self.runtime.step(timeout_s=0)

    def incidents(self) -> dict[str, Any]:
        """The incidents component after one more step (the status refreshed now, whatever its interval)."""
        self.idle(0)
        return self.status()

    def status(self) -> dict[str, Any]:
        self.runtime._refresh_status(force=True)
        return self.runtime.snapshot()["components"]["incidents"]

    def settle(self, steps: int = 2000) -> dict[str, Any]:
        """Step (past the retry's wait) until nothing waits to be recorded, or ``steps`` ran out."""
        component = self.incidents()
        for _ in range(steps):
            if not component["pending_signals"]:
                break
            self.idle(1.1)
            component = self.status()
        return component

    def rows(self, sql: str, parameters: tuple = ()) -> list[tuple]:
        with self.db.read() as c:
            return c.execute(sql, parameters).fetchall()

    def stored(self) -> list[str]:
        return [value for value, in self.rows("SELECT observation_id FROM observations ORDER BY rowid")]

    def counts(self) -> dict[str, int]:
        """How much the incident database holds: every table a replay could write twice."""
        return {table: self.rows(f"SELECT count(*) FROM {table}")[0][0]
                for table in ("observations", "incidents", "incident_evidence", "incident_transitions", "outbox")}

    def block(self) -> sqlite3.Connection:
        """Another connection takes the incident database's write lock; the runtime's writer meets it at once."""
        self.db.connection.execute("PRAGMA busy_timeout = 0")
        other = sqlite3.connect(self.db.path, isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        return other

    @staticmethod
    def release(other: sqlite3.Connection) -> None:
        other.rollback()
        other.close()

    def stop(self) -> dict[str, Any]:
        self.stopped = self.runtime.shutdown()
        self.assembly.close(self.stopped)
        return self.stopped


def queue_rows(folder: Path) -> list[tuple]:
    """What a queue file holds, read from outside its owner (after its process ended): seq, ID, state, problem."""
    path = folder / "observation-spool.db"
    if not path.exists():
        return []
    immutable = "" if os.path.exists(f"{path}-wal") else "&immutable=1"  # a cleanly closed file: leave nothing
    connection = sqlite3.connect(f"file:{path}?mode=ro{immutable}", uri=True)
    try:
        return connection.execute("SELECT seq, observation_id, state, problem FROM pending ORDER BY seq").fetchall()
    finally:
        connection.close()


def crash(folder: Path, count: int, point: str = "waiting") -> None:
    run = Run(folder)
    control = visit(7001, 1, "control")
    run.submit(control)
    for _ in control:  # a call outside a step records one at least, and leaves the rest once its 20 ms are over
        run.runtime._flush()
    stored = run.stored()
    assert stored == [signal.observation_id for signal in control], stored  # the visit whole, before the outage
    waiting = [visit(number, 10 + number * 4)[0] for number in range(1, count + 1)]
    witness = {"stored_before_outage": stored, "waiting": [signal.observation_id for signal in waiting], "point": point}
    if point == "waiting":
        writer = run.block()  # held to the end: the process exits with the lock taken
        run.submit(waiting)
        component = run.incidents()
        print(json.dumps({**witness, "pending_before_exit": component["pending_signals"],
                          "dropped_before_exit": component["signals_dropped"],
                          "lock_held": writer.in_transaction}), flush=True)
        os._exit(73)
    print(json.dumps(witness), flush=True)  # before the fatal step: the process says nothing after it
    if point == "before_queue_commit":
        run.faults().die("COMMIT", 73)
    elif point == "after_queue_commit":
        run.faults().die("COMMIT", 73, after=True)
    elif point == "after_incident_commit":
        record = run.runtime._incidents.record

        def record_then_die(signal):
            record(signal)
            os._exit(73)

        run.runtime._incidents.record = record_then_die
    else:
        raise SystemExit(f"unknown point {point}")
    run.submit(waiting)
    run.idle(0)
    os._exit(1)  # not reached: the point above ends the process


def resume(folder: Path, die_after: int | None = None) -> None:
    run = Run(folder)
    if die_after is not None:
        record, seen = run.runtime._incidents.record, {"n": 0}

        def record_some(signal):
            result = record(signal)
            seen["n"] += 1
            if seen["n"] >= die_after:
                os._exit(74)
            return result

        run.runtime._incidents.record = record_some
    start = run.assembly.startup.get("observation_queue")
    component = run.settle()
    report = {"stored": run.stored(), "pending": component["pending_signals"],
              "dropped": component["signals_dropped"], "integrity": run.rows("PRAGMA integrity_check"),
              "counts": run.counts(), "component": component, "startup_queue": start}
    report["stop"] = run.stop()
    report["queue_file_left"] = (folder / "observation-spool.db").exists()
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "crash":
        crash(Path(sys.argv[2]), int(sys.argv[3]), *sys.argv[4:5])
    else:
        resume(Path(sys.argv[2]), int(sys.argv[sys.argv.index("--die-after") + 1]) if "--die-after" in sys.argv else None)
