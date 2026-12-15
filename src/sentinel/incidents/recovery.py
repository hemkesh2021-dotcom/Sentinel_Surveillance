"""Recording what an earlier run left waiting (beta.2 S9, durable replay).

Every launch has its own records folder, its own incident database and, while observations wait, its own queue
beside it (``storage.spool``). A run that stopped abruptly, or stopped while its database could not be written,
leaves its queue with rows in it. At the next start of the same kind of run, each such queue is recorded **into the
database of the run it belongs to**, in arrival order, and never anywhere else:

- **Bounded work.** Only the latest ``MAX_RUNS`` records folders of this run's own history are looked at (the
  dashboard's rule: a monitoring run never reads, lists or writes a validation run's records, and the reverse), and
  only within ``BUDGET_S`` in all, the scan of the folders included. A folder without a queue file costs one
  ``lstat``: a run that lost no write, and every run of an earlier build, left none, and nothing in it is touched.
  What the budget did not reach stays where it is and is tried at the next start. No lock is waited for longer
  than ``STORE_BUSY_TIMEOUT_MS``.
- **Only where the history is stated, and never through a link.** Listing a folder whose launch record is missing
  as a monitoring run's is harmless; writing into it is not. A folder is written to only when its launcher's record
  states this run's history and its data directory is a plain folder (``RunRecords.stated_folders``).
- **Judged read only first.** The queue (its format, its run, its damage, the database it was filled for) and the
  database's schema are read through read-only connections before anything is opened for writing. A queue that is
  not usable, or a database of another schema, is never opened for writing: the files and their write-ahead logs
  stay byte for byte, also in a run that stopped abruptly.
- **The right lock, and no upgrade.** The run's database is then opened under its own writer lock, refused at once
  when another process holds it (``busy``), and only if it holds this build's schema: recovering never migrates a
  retained database by the way (``other_schema``). A queue whose database is gone is kept (``store_missing``).
- **As that run would have recorded it.** The queue carries the run's merge window and notification policy; the
  observation's own boot and source time decide what it joins, so a case that had expired for it then is not taken up
  now, and nothing of the present (a frame, a picture, an enrichment) is attached. Alert rows are queued in that
  run's database as its rule says, as they would have been; this process delivers none of them (its outbox is its
  own run's).
- **Exactly once.** A row is removed when ``record()`` returned for it: stored now, or found stored already and the
  same observation. A row whose ID is stored with other content is kept in the queue and never replayed
  (``storage.spool.CONFLICT_WITH_STORE``); a row this build cannot read is passed over, the file unchanged. A queue
  that is damaged, of another format, another run's, or filled for another database is left exactly as it is.
  Recovering twice changes nothing the second time.
- **Each run's outcome is its own.** An error in one run's recovery is that run's state (``failed``); what was
  recorded for the others stays in the summary.

The result is numbers and fixed labels for the run's starting line and its status: no path, no exception text.
Standard library only.
"""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..config import IncidentsConfig, NotificationsConfig, SentinelConfig
from ..media.clock import Clock
from ..storage import database as store
from ..storage.database import (
    Database,
    DatabaseError,
    MissingDatabase,
    OtherSchema,
    WriterBusy,
    connect_unchanged,
)
from ..storage.spool import (
    CONFLICT_WITH_STORE,
    NOT_A_FILE,
    SPOOL_NAME,
    ObservationSpool,
    SpoolUnusable,
)
from ..storage.write_health import STORAGE_ERRORS, cause_of
from .service import IncidentService, RecordOutcome

MAX_RUNS = 20  # as the dashboard's Earlier runs: the latest records folders of this run's history
BUDGET_S = 5.0  # all earlier runs together, at one start; a starting value, not a measured choice
READ_ROWS = 32
# What happened to one earlier run's queue (fixed labels)
RECOVERED = "recovered"  # every waiting row is now recorded (or was already): the queue is empty and gone
ROWS_KEPT = "rows_kept"  # nothing waits any more, but rows that can never be replayed stay in the queue file
INCOMPLETE = "incomplete"  # rows remain: the budget ran out, or that run's database stopped taking writes
BUSY = "busy"  # another process holds that run's writer lock
STORE_MISSING = "store_missing"  # the queue's incident database is not there
STORE_UNUSABLE = "store_unusable"  # it could not be opened (the problem says why)
OTHER_SCHEMA = "other_schema"  # it holds another schema than this build's: not upgraded here
QUEUE_UNUSABLE = "queue_unusable"  # the queue file is not usable as that run's queue (the problem says why)
NOT_REACHED = "not_reached"  # the budget ended before this run was looked at
FAILED = "failed"  # looking at this run raised an error of no expected kind; it was left as it was at that moment
STATES = (RECOVERED, ROWS_KEPT, INCOMPLETE, BUSY, STORE_MISSING, STORE_UNUSABLE, OTHER_SCHEMA, QUEUE_UNUSABLE,
          NOT_REACHED, FAILED)
SETTLED = (RECOVERED, ROWS_KEPT)  # nothing of that run waits to be recorded any more
STORE_BUSY_TIMEOUT_MS = 100  # an earlier run's database held by a foreign tool never holds a start for long
# what the operator can do about each state that keeps rows waiting, in words (the dashboard's and the launcher's)
ADVICE = {
    ROWS_KEPT: "they stay in that run's queue file, which this build never replays; nothing else of it waits",
    INCOMPLETE: "the next launch of this kind continues",
    BUSY: "another program had that run's records open; the next launch of this kind tries again",
    STORE_MISSING: "that run's incident database is not in its folder; the queue file is kept beside where it was",
    STORE_UNUSABLE: "that run's incident database could not be opened; the queue file is kept",
    OTHER_SCHEMA: "that run's incident database was written by another Sentinel version; the build that wrote it "
                  "records them, and this one changes nothing there",
    QUEUE_UNUSABLE: "the queue file is kept exactly as it is and is never replayed by this build",
    NOT_REACHED: "the next launch of this kind looks at it",
    FAILED: "the next launch of this kind tries again",
}


@dataclass(frozen=True)
class RunRecovery:
    run: str  # the records folder's name
    state: str
    problem: str | None = None
    replayed: int = 0  # recorded now, into that run's database
    duplicates: int = 0  # found recorded already, the same observation: removed from the queue, nothing written
    held: int = 0  # kept in the queue and never replayed (an ID recorded with other content, an unreadable row)
    remaining: int = 0  # still waiting in that run's queue


def page_notes(earlier: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    """What the dashboard says about earlier runs' queues at this start, as (``warn`` or ``note``, text), from the
    status's ``incidents.queue.earlier_runs`` alone."""
    if not isinstance(earlier, Mapping):
        return []
    notes: list[tuple[str, str]] = []
    if earlier.get("problem"):
        notes.append(("warn", f"Earlier runs' waiting rule observations could not be looked at at this start "
                              f"({earlier['problem']}); they stay where they are."))
    runs = [run for run in earlier.get("runs") or () if isinstance(run, Mapping)]
    done = [run for run in runs if run.get("replayed") or run.get("duplicates")]
    if done:
        listed = "; ".join(f"{run['run']}: {run['replayed']} recorded, {run['duplicates']} found already recorded"
                           for run in done)
        notes.append(("note", (
            f"At this start, rule observations that earlier runs left waiting were recorded into those runs' own "
            f"records, in the order they arrived and with their own observation times: {listed}. Nothing of them "
            "is in this run's records, and no alert was sent for them by this run.")))
    for run in runs:
        if run.get("state") == RECOVERED:
            continue
        if run.get("state") == ROWS_KEPT:
            notes.append(("warn", (
                f"Earlier run {run['run']}: {run.get('held') or 0} queued rule observation(s) are kept in its queue "
                f"file and are not recorded (an ID already recorded with other content, or a row that could not be "
                f"read): {ADVICE[ROWS_KEPT]}.")))
            continue
        what = (f"{run.get('remaining') or 0} still waiting" + (f", {run['held']} kept and never replayed"
                                                                 if run.get("held") else ""))
        problem = f" ({run['problem']})" if run.get("problem") else ""
        notes.append(("warn", (
            f"Earlier run {run['run']}: its queue of waiting rule observations was not fully recorded at this start "
            f"[{run.get('state')}{problem}; {what}]: {ADVICE.get(run.get('state'), 'it is kept as it is')}.")))
    if earlier.get("runs_without_a_launch_record"):
        notes.append(("note", f"{earlier['runs_without_a_launch_record']} earlier records folder(s) have no launch "
                              "record that states whether they were monitoring or validation runs: nothing is "
                              "written into them, so anything waiting in their queues stays there."))
    if earlier.get("older_runs_not_looked_at"):
        notes.append(("note", f"{earlier['older_runs_not_looked_at']} older run(s) of this history were not looked "
                              f"at (only the latest {earlier.get('runs_looked_at')} are)."))
    return notes


def service_parameters(config: SentinelConfig) -> dict[str, str]:
    """What a queue records about its own run, so that a later start records its rows as that run would have: the
    merge window and the notification policy. Names and numbers only."""
    return {"merge_window_s": repr(float(config.incidents.merge_window_s)),
            "channels": json.dumps(list(config.notifications.channels)),
            "min_severity": config.notifications.min_severity}


def _service(database: Database, clock: Clock, parameters: Mapping[str, str]) -> IncidentService:
    """The run's own rule for its rows. A queue without its parameters (their write failed) is recorded with the
    default merge window and no channel: nothing is queued for a channel the run may never have had."""
    try:
        incidents = IncidentsConfig(merge_window_s=float(parameters["merge_window_s"]))
        notifications = NotificationsConfig(channels=json.loads(parameters["channels"]),
                                            min_severity=parameters["min_severity"])
    except (KeyError, ValueError, TypeError):
        incidents, notifications = IncidentsConfig(), NotificationsConfig(channels=[])
    return IncidentService(database, clock, incidents=incidents, notifications=notifications)


def _stored(connection: sqlite3.Connection, observation_id: str) -> bool:
    return connection.execute("SELECT 1 FROM observations WHERE observation_id = ?",
                              (observation_id,)).fetchone() is not None


def recover_run(name: str, data_dir: Path, database_name: str, *, clock: Clock, deadline: float,
                timer: Callable[[], float] = time.monotonic, run: str | None = None) -> RunRecovery | None:
    """Record what the run in ``data_dir`` left waiting, into its own database. None: nothing waits there (no queue
    file, or one that holds nothing; nothing was touched). ``run``: the identity its queue must carry (its records
    folder and data directory by name); default: ``data_dir``'s own two last names, never resolved through a link."""
    data_dir = Path(data_dir)
    run = run if run is not None else f"{data_dir.parent.name}/{data_dir.name}"
    queue_path, store_path = data_dir / SPOOL_NAME, data_dir / database_name
    try:
        if not stat.S_ISDIR(os.lstat(data_dir).st_mode):  # a link in its place is never followed
            return None
        if not stat.S_ISREG(os.lstat(queue_path).st_mode):
            return RunRecovery(name, QUEUE_UNUSABLE, NOT_A_FILE)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        return RunRecovery(name, QUEUE_UNUSABLE, f"unavailable:{cause_of(exc)}")
    # Read only first: is this that run's usable queue, is its database there, at this build's schema, and the one
    # the queue was filled for? Whatever is not is reported and never opened for writing.
    try:
        label = ObservationSpool.examine(queue_path, run)
    except FileNotFoundError:
        return None
    if label is not None:
        return RunRecovery(name, QUEUE_UNUSABLE, label)
    try:
        if not stat.S_ISREG(os.lstat(store_path).st_mode):
            return RunRecovery(name, STORE_MISSING)
    except (FileNotFoundError, NotADirectoryError):
        return RunRecovery(name, STORE_MISSING)
    except OSError as exc:
        return RunRecovery(name, STORE_UNUSABLE, cause_of(exc))
    try:
        with closing(connect_unchanged(store_path, busy_timeout_ms=STORE_BUSY_TIMEOUT_MS)) as reader:
            version = reader.execute("PRAGMA user_version").fetchone()[0]
            if version != store.SCHEMA_VERSION:  # the module's own value, as Database.open reads it
                return RunRecovery(name, OTHER_SCHEMA, f"schema_{version}")
            label = ObservationSpool.examine(queue_path, run, lambda observation_id: _stored(reader, observation_id))
    except FileNotFoundError:
        return None
    except STORAGE_ERRORS as exc:
        cause = cause_of(exc)
        return RunRecovery(name, BUSY if cause == "locked" else STORE_UNUSABLE, None if cause == "locked" else cause)
    if label is not None:
        return RunRecovery(name, QUEUE_UNUSABLE, label)
    try:
        database = Database.open(store_path, create=False, upgrade=False, busy_timeout_ms=STORE_BUSY_TIMEOUT_MS)
    except WriterBusy:
        return RunRecovery(name, BUSY)
    except OtherSchema as exc:
        return RunRecovery(name, OTHER_SCHEMA, f"schema_{exc.version}")
    except MissingDatabase:
        return RunRecovery(name, STORE_MISSING)
    except DatabaseError:
        return RunRecovery(name, STORE_UNUSABLE, "database_error")
    except STORAGE_ERRORS as exc:
        cause = cause_of(exc)
        return RunRecovery(name, BUSY if cause == "locked" else STORE_UNUSABLE, None if cause == "locked" else cause)
    try:
        try:
            queue = ObservationSpool.open(queue_path, run=run, clock=clock, create=False,
                                          store_holds=lambda observation_id: _stored(database.connection,
                                                                                     observation_id))
        except FileNotFoundError:
            return None
        except SpoolUnusable as exc:
            return RunRecovery(name, QUEUE_UNUSABLE, exc.label)
        replayed = duplicates = held = 0
        state, problem = RECOVERED, None
        try:
            service = _service(database, clock, queue.parameters())
            after = 0
            while state == RECOVERED:
                rows = queue.read(after, READ_ROWS)
                if not rows:
                    break
                for row in rows:
                    if timer() >= deadline:
                        state, problem = INCOMPLETE, "budget"
                        break
                    try:
                        result = service.record(row.signal)
                    except Exception as exc:  # noqa: BLE001 - that run's database refuses: its rows stay queued
                        state, problem = INCOMPLETE, f"store_refused:{cause_of(exc)}"
                        break
                    after = row.seq
                    if result.outcome is RecordOutcome.DUPLICATE and result.same is False:
                        queue.hold(row.seq, CONFLICT_WITH_STORE)
                        held += 1
                        continue
                    if result.outcome is RecordOutcome.DUPLICATE:
                        duplicates += 1
                    else:
                        replayed += 1
                    queue.acknowledge(row.seq, row.signal.observation_id)
        except STORAGE_ERRORS as exc:  # the queue's own file failed while it was read: what is in it stays
            state, problem = INCOMPLETE, f"queue_failed:{cause_of(exc)}"
        finally:
            remaining, kept = queue.pending, queue.held
            queue.close()
        if state == RECOVERED and kept:  # nothing waits, but rows that are never replayed here stay in the file
            state = ROWS_KEPT
        return RunRecovery(name, state, problem, replayed, duplicates, max(held, kept), remaining)
    finally:
        database.close()


def recover_earlier(runs: Any, *, clock: Clock, budget_s: float = BUDGET_S, max_runs: int = MAX_RUNS,
                    timer: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Record what the earlier runs of ``runs`` left waiting (``runs``: the dashboard's catalog of this run's own
    history, ``status_page.RunRecords``: ``root``, ``data``, ``database`` and ``stated_folders()``, the latest first,
    never this run's, only where the launch record states the history). Returns the summary for the starting line
    and the status. One run's error is that run's outcome; the others' stay."""
    deadline = timer() + budget_s  # the scan of the folders is inside the budget
    names, unknown = runs.stated_folders()
    looked_at = names[:max_runs]
    found: list[RunRecovery] = []
    for name in looked_at:
        data_dir = Path(runs.root) / name / runs.data
        if timer() >= deadline:
            try:
                if os.path.lexists(data_dir / SPOOL_NAME):
                    found.append(RunRecovery(name, NOT_REACHED))
            except OSError:
                pass
            continue
        try:
            result = recover_run(name, data_dir, runs.database, clock=clock, deadline=deadline, timer=timer,
                                 run=f"{name}/{runs.data}")
        except Exception as exc:  # noqa: BLE001 - one run's surprise never hides what the others' recovery did
            result = RunRecovery(name, FAILED, f"error:{type(exc).__name__}")
        if result is not None:
            found.append(result)
    return {
        "runs_looked_at": len(looked_at), "older_runs_not_looked_at": len(names) - len(looked_at),
        "runs_without_a_launch_record": unknown, "budget_s": budget_s,
        "replayed": sum(item.replayed for item in found), "duplicates": sum(item.duplicates for item in found),
        "held": sum(item.held for item in found), "remaining": sum(item.remaining for item in found),
        "runs": [asdict(item) for item in found],
    }


def sentence(queue: Mapping[str, Any] | None) -> str | None:
    """What a start recorded for earlier runs, in one sentence, for a launch that ends before its starting line
    (an interruption, a refusal after the recovery): said then, because nothing else will say it. None: nothing was
    recorded. ``queue``: the starting line's ``observation_queue`` entry."""
    earlier = (queue or {}).get("earlier_runs") if isinstance(queue, Mapping) else None
    if not isinstance(earlier, Mapping):
        return None
    done = [run for run in earlier.get("runs") or () if isinstance(run, Mapping)
            and (run.get("replayed") or run.get("duplicates"))]
    if not done:
        return None
    listed = "; ".join(f"{run['run']}: {run['replayed']} recorded, {run['duplicates']} found already recorded"
                       for run in done)
    return (f"{sum(run['replayed'] for run in done)} rule observation(s) that earlier runs had left waiting were "
            f"recorded into those runs' own records at this start ({listed})")
