"""Beta.2 S9: rule observations lost at the incident queue's bound are shown, with when they were observed.

The runtime holds the observations waiting to be recorded in memory, at most MAX_PENDING_SIGNALS; while the incident
database cannot be written, a further one is dropped. These tests reproduce that with a real SQLite write lock (another
connection holding ``BEGIN IMMEDIATE``, the writer's busy timeout at zero so the lock is met at once) and synthetic zone
observations, through the runtime's own queue, retries and status, and check what the operator is told: how many were
lost in each interruption of recording and the span of their own observation times, apart from those still waiting;
the warning kept after recording resumes; the run's stop summary. What is lost is counted, never guessed at: no count
of missed visits is inferred, and nothing claims that waiting observations survive an abrupt stop.

Synthetic data and temporary databases only: no camera, no model, no notification is sent.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # the runtime tests' harness and the entry tests' observations
from test_demo_runtime import Harness, make_config  # noqa: E402
from test_incident_entries import ended, entered  # noqa: E402

from sentinel.demo_runtime import MAX_PENDING_SIGNALS  # noqa: E402
from sentinel.incidents.signals import signal_from_zone  # noqa: E402
from sentinel.media.clock import FakeClock  # noqa: E402
from sentinel.storage import write_health  # noqa: E402

SUPPORT = Path(__file__).resolve().parents[1] / "support"


def harness(folder: Path, **options) -> Harness:
    return Harness(folder, config=make_config(notifications={"channels": []}), tracker=False, **options)


def visit(number: int, start_s: float, zone: str = "door"):
    """A visit's two observations, entry then exit, as the zone rule makes them."""
    return (signal_from_zone(entered(number, at_s=start_s, zone=zone)),
            signal_from_zone(ended(number, at_s=start_s, dwell_s=3, zone=zone)))


def submit(h: Harness, signals) -> None:
    for signal in signals:
        h.runtime._enqueue(signal, None)


def stored(h: Harness) -> list[str]:
    return [value for value, in h.rows("SELECT observation_id FROM observations ORDER BY rowid")]


def block(h: Harness) -> sqlite3.Connection:
    """Another connection takes the database's write lock; the runtime's writer meets it at once."""
    h.db.connection.execute("PRAGMA busy_timeout = 0")
    other = sqlite3.connect(h.db.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    return other


def release(other: sqlite3.Connection) -> None:
    other.rollback()
    other.close()


def incidents(h: Harness) -> dict:
    h.idle(0)
    return h.runtime.snapshot()["components"]["incidents"]


def iso(signal) -> str:
    return signal.observed_utc.isoformat()


def notes(component: dict) -> list[tuple[str, str]]:
    return write_health.page_notes(component)


def test_the_reference_overflow_is_shown_with_each_lost_observations_time_and_kept_after_recovery(tmp_path) -> None:
    """The reference run: 262 observations submitted, 259 recorded, 3 lost (an exit of a case already on disk, then
    both observations of another visit, so that visit has no case at all). Before, the status and the dashboard gave
    the count only, and a gap's warning gave way to the next interruption's note."""
    h = harness(tmp_path)
    anchor_entry, anchor_exit = visit(9000, 1, "anchor")
    submit(h, [anchor_entry])
    h.runtime._flush()
    admitted = [signal for number in range(1, MAX_PENDING_SIGNALS // 2 + 1) for signal in visit(number, 6 + number * 5)]
    assert len(admitted) == MAX_PENDING_SIGNALS
    refused = [anchor_exit, *visit(9001, 1000, "separate")]
    writer = block(h)
    submit(h, admitted)
    component = incidents(h)
    assert (component["pending_signals"], component["signals_dropped"]) == (MAX_PENDING_SIGNALS, 0)
    submit(h, refused)
    component = incidents(h)
    failing = component["recording"]["failing"]
    assert (component["pending_signals"], component["signals_dropped"], failing["lost"]) == (MAX_PENDING_SIGNALS, 3, 3)
    span = (min(iso(s) for s in refused), max(iso(s) for s in refused))
    assert (failing["lost_first_observed_utc"], failing["lost_last_observed_utc"]) == span
    [warning] = [text for level, text in notes(component) if level == "warn" and "could not be written" in text]
    assert (f"{MAX_PENDING_SIGNALS} rule observation(s) wait in memory, not yet written: they are retried once a "
            "second and are lost if the process stops before they are written") in warning
    assert ("3 further rule observation(s) found the queue full and were dropped: they are not recorded anywhere "
            "(observed from 12:00:04.000 UTC to 12:16:43.000 UTC)") in warning, warning
    release(writer)
    h.idle(2)
    followup = visit(9002, 2000, "after")
    submit(h, followup)
    h.runtime._flush()
    assert stored(h) == [s.observation_id for s in (anchor_entry, *admitted, *followup)]  # 259, in order, once each
    assert h.rows("SELECT count(*) FROM incidents WHERE zone_id = 'separate'") == [(0,)]
    component = incidents(h)
    assert (component["pending_signals"], component["signals_dropped"], component["state"]) == (0, 3, "degraded")
    recording = component["recording"]
    assert recording["failing"] is None and recording["last_interruption"]["lost"] == 3
    [gap] = recording["loss_gaps"]
    assert (gap["lost"], gap["lost_first_observed_utc"], gap["lost_last_observed_utc"]) == (3, *span)
    assert gap["began_utc"] == recording["last_interruption"]["began_utc"] and gap["resumed_utc"]
    kept = [text for level, text in notes(component) if level == "warn" and "lost in this run" in text]
    assert kept and "3 lost, observed from 12:00:04.000 UTC to 12:16:43.000 UTC" in kept[0], kept
    assert "which visits" in kept[0] and "visit(s) missed" not in kept[0]  # counted, never turned into visits
    assert "3 rule observation(s) lost: not recorded" in h.runtime.snapshot()["degraded"]  # the runtime's own reason
    from test_recording_health import page

    panel = page(h)[1]  # the dashboard's incidents panel, as rendered
    assert "Rule observations lost in this run, not recorded anywhere" in panel
    assert "3 lost, observed from 12:00:04.000 UTC to 12:16:43.000 UTC" in panel
    stop = h.runtime.shutdown()
    assert (stop["signals_not_recorded"], stop["signals_pending_at_stop"], stop["signals_dropped"]) == (3, 0, 3)
    assert [(g["lost"], g["lost_first_observed_utc"], g["lost_last_observed_utc"]) for g in stop["signal_loss_gaps"]] == [
        (3, *span)]
    h.db.close()


@pytest.mark.parametrize("submitted", [MAX_PENDING_SIGNALS - 1, MAX_PENDING_SIGNALS, MAX_PENDING_SIGNALS + 1])
def test_the_queue_holds_exactly_its_bound_and_the_first_beyond_it_is_a_dropped_one(tmp_path, submitted) -> None:
    """Up to the bound, every observation waits (pending, not lost); the first beyond it is dropped, with its own time."""
    h = harness(tmp_path)
    writer = block(h)
    signals = [visit(n, 10 + n * 4)[0] for n in range(1, submitted + 1)]
    submit(h, signals[:1])
    h.idle(0)  # its write fails: recording is interrupted, as in a run, before the queue can fill
    submit(h, signals[1:])
    component = incidents(h)
    dropped = max(submitted - MAX_PENDING_SIGNALS, 0)
    assert (component["pending_signals"], component["signals_dropped"]) == (min(submitted, MAX_PENDING_SIGNALS), dropped)
    failing = component["recording"]["failing"]
    assert failing["lost"] == dropped
    if dropped:
        assert failing["lost_first_observed_utc"] == failing["lost_last_observed_utc"] == iso(signals[-1])
    else:
        assert failing["lost_first_observed_utc"] is None and failing["lost_last_observed_utc"] is None
        assert not any("dropped" in text for _, text in notes(component))  # waiting is not lost
    release(writer)
    h.idle(2)
    assert stored(h) == [s.observation_id for s in signals[:MAX_PENDING_SIGNALS]]
    stop = h.runtime.shutdown()
    assert stop["signals_not_recorded"] == dropped
    assert ("signals_dropped" in stop) == bool(dropped)  # the breakdown only when something was not recorded
    h.db.close()


def test_two_separated_outages_each_keep_their_own_lost_count_and_span(tmp_path) -> None:
    """Two interruptions that each lose observations, then a third that loses none: every lossy gap stays listed with
    its own count and observation span, and the warning stays after the lossless one ends."""
    h = harness(tmp_path)
    spans = []
    for outage, base in enumerate((100, 5000)):
        writer = block(h)
        submit(h, [visit(10_000 * (outage + 1) + n, base + n)[0] for n in range(MAX_PENDING_SIGNALS)])
        h.idle(0)  # the first failed write opens the interruption
        lost = [visit(20_000 * (outage + 1) + n, base + 500 + n * 10)[0] for n in range(outage + 2)]
        submit(h, lost)
        spans.append((len(lost), iso(lost[0]), iso(lost[-1])))
        release(writer)
        h.idle(2)
        assert incidents(h)["pending_signals"] == 0
    writer = block(h)  # a third interruption, with nothing lost
    submit(h, [visit(30_000, 9000)[0]])
    h.idle(0)
    release(writer)
    h.idle(2)
    component = incidents(h)
    recording = component["recording"]
    assert recording["interruptions"] == 3 and recording["last_interruption"]["lost"] == 0
    assert [(g["lost"], g["lost_first_observed_utc"], g["lost_last_observed_utc"]) for g in recording["loss_gaps"]] == spans
    assert recording["totals"]["lost"] == 5 and component["signals_dropped"] == 5
    assert (recording["totals"]["lost_first_observed_utc"], recording["totals"]["lost_last_observed_utc"]) == (
        spans[0][1], spans[1][2])
    [kept] = [text for level, text in notes(component) if level == "warn" and "lost in this run" in text]
    assert "2 lost, observed from" in kept and "3 lost, observed from" in kept and kept.index("2 lost") < kept.index("3 lost")
    h.runtime.shutdown()
    h.db.close()


def test_the_list_of_lossy_gaps_is_bounded_and_says_how_many_older_ones_it_leaves_out() -> None:
    clock = FakeClock(utc=datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc))
    health = write_health.RecordingHealth(clock)
    observed = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
    gaps = write_health.MAX_LOSS_GAPS + 3
    for gap in range(gaps):
        health.observation_failed(sqlite3.OperationalError("database is locked"), waiting=1)
        health.observation_lost(observed + timedelta(seconds=gap))
        clock.advance(1)
        health.observation_acknowledged(stored=True)
    recording = health.view()["recording"]
    assert len(recording["loss_gaps"]) == write_health.MAX_LOSS_GAPS and recording["loss_gaps_omitted"] == 3
    assert recording["loss_gaps"][0]["lost_first_observed_utc"] == (observed + timedelta(seconds=3)).isoformat()
    assert recording["totals"]["lost"] == gaps
    [kept] = [text for level, text in write_health.page_notes({"recording": recording}) if "lost in this run" in text]
    assert "and 3 earlier interruption(s) not listed here" in kept


def test_a_retry_after_a_lost_acknowledgement_stores_each_observation_once_in_order(tmp_path) -> None:
    """The first record() commits and its return is lost: the retry finds it stored (a duplicate) and the queue moves
    on, in order; nothing is lost or listed as lost."""
    h = harness(tmp_path, flaky={"after": 1})
    first, second = visit(1, 5)
    submit(h, [first, second])
    h.idle(0)
    assert stored(h) == [first.observation_id]  # committed, its acknowledgement lost
    h.idle(2)
    assert stored(h) == [first.observation_id, second.observation_id]
    assert h.rows("SELECT count(*) FROM incident_evidence") == [(2,)]
    assert h.runtime.counters["record_duplicate"] == 1
    component = incidents(h)
    assert (component["pending_signals"], component["signals_dropped"], component["recording"]["loss_gaps"]) == (0, 0, [])
    assert h.runtime.shutdown()["signals_not_recorded"] == 0
    h.db.close()


def test_an_abrupt_exit_below_the_bound_loses_what_waited_and_the_next_run_claims_nothing(tmp_path) -> None:
    """Two observations wait behind a held write lock and the process exits at once (no stop, no flush). They are not
    in the database, and the next run starts with nothing pending and nothing counted: what waited in memory is gone,
    and nothing says it was recovered. Its status says that waiting observations live in memory only."""
    worker = subprocess.run([sys.executable, "-B", str(SUPPORT / "queue_abrupt_exit.py"), str(tmp_path), "2"],
                            capture_output=True, text=True, timeout=120,
                            env={"PYTHONPATH": f"{Path(__file__).resolve().parents[2] / 'src'}:{Path(__file__).parent}:{SUPPORT}",
                                 "PATH": "/usr/bin:/bin"})
    assert worker.returncode == 73, worker.stderr[-2000:]
    witness = json.loads(worker.stdout)
    assert (witness["pending_before_exit"], witness["dropped_before_exit"]) == (2, 0)
    h = harness(tmp_path)
    assert stored(h) == witness["stored_before_outage"] and h.rows("PRAGMA integrity_check") == [("ok",)]
    component = incidents(h)
    assert (component["pending_signals"], component["signals_dropped"], component["recording"]["loss_gaps"]) == (0, 0, [])
    assert "lost if the process stops abruptly" in component["durability"]
    page = " ".join(text for _, text in notes(component))
    assert "recovered" not in page and "lost" not in page
    h.runtime.shutdown()
    h.db.close()


def test_the_status_and_the_stop_line_with_lost_observations_fit_the_strict_evidence_profile(tmp_path) -> None:
    """The launcher's status samples and the run's lines are checked against a strict vocabulary: the lossy gaps, the
    lost observations' span and the stop summary's breakdown are declared in it."""
    runner = Path(__file__).resolve().parents[2] / "benchmarks" / "runner"
    if str(runner) not in sys.path:
        sys.path.insert(0, str(runner))
    import face_evidence
    from test_recording_health import page

    h = harness(tmp_path / "run")
    writer = block(h)
    submit(h, [visit(n, 10 + n)[0] for n in range(1, MAX_PENDING_SIGNALS + 1)])
    h.idle(0)
    submit(h, [visit(900 + n, 2000 + n)[0] for n in range(2)])
    failing = page(h)[0]  # writes failing, observations waiting and two dropped
    release(writer)
    h.idle(2)
    resumed = page(h)[0]  # resumed, the lossy gap listed
    writer = block(h)
    more = [visit(5000 + n, 3000 + n)[0] for n in range(MAX_PENDING_SIGNALS + 1)]
    submit(h, more[:1])
    h.idle(0)  # the first failed write opens the interruption
    submit(h, more[1:])
    stop = h.runtime.shutdown()  # stopped while failing: pending at the stop, one more dropped
    release(writer)
    assert stop["signals_pending_at_stop"] == MAX_PENDING_SIGNALS and len(stop["signal_loss_gaps"]) == 2
    assert stop["signal_loss_gaps"][1]["resumed_utc"] is None  # the open one, at the stop
    for n, status in enumerate((failing, resumed)):
        (tmp_path / f"s{n}").mkdir()
        sample = tmp_path / f"s{n}" / "status-n1.json"
        sample.write_text(json.dumps(status))
        assert face_evidence.read(sample, "f2").nonconforming == [], n
    (tmp_path / "r").mkdir()
    run = tmp_path / "r" / "run.jsonl"
    run.write_text(json.dumps({"run": "stopped", "shutdown": stop, "database_closed": True}) + "\n")
    assert face_evidence.read(run, "f2").nonconforming == []
    h.db.close()
