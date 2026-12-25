"""A runtime that exits abruptly with rule observations waiting behind a held write lock (beta.2 S9's test).

    python queue_abrupt_exit.py FOLDER COUNT

Records one visit, takes the database's write lock from another connection, queues COUNT entries, steps the runtime
once so it tries and fails, prints what it measured as one JSON line (a witness outside the runtime) and ends the
process with os._exit(73): no stop, no flush, nothing closed. Synthetic observations; no camera, no model.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

from test_demo_runtime import Harness, make_config
from test_incident_entries import ended, entered

from sentinel.incidents.signals import signal_from_zone


def main(folder: Path, count: int) -> None:
    h = Harness(folder, config=make_config(notifications={"channels": []}), tracker=False)
    for observation in (entered(7001, at_s=1, zone="control"), ended(7001, at_s=1, dwell_s=3, zone="control")):
        h.runtime._enqueue(signal_from_zone(observation), None)
    h.runtime._flush()
    stored = [value for value, in h.rows("SELECT observation_id FROM observations ORDER BY rowid")]
    h.db.connection.execute("PRAGMA busy_timeout = 0")
    other = sqlite3.connect(h.db.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    for number in range(1, count + 1):
        h.runtime._enqueue(signal_from_zone(entered(number, at_s=10 + number * 4)), None)
    h.idle(0)
    component = h.runtime.snapshot()["components"]["incidents"]
    print(json.dumps({"stored_before_outage": stored, "pending_before_exit": component["pending_signals"],
                      "dropped_before_exit": component["signals_dropped"]}), flush=True)
    os._exit(73)


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
