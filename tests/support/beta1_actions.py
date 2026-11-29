"""What a RELEASED v2.0.0-beta.1 process does to an incident database, for upgrade tests (beta.2 E16).

Run it with the beta.1 code first on the path, never with a later build:

    git archive v2.0.0-beta.1 src/sentinel | tar -x -C "$TREE"
    PYTHONPATH="$TREE/src" BETA1_SRC="$TREE/src" python tests/support/beta1_actions.py ACTION DATABASE [ARGUMENT] [--kill]

It refuses to run with any other code (its ``sentinel`` must lie under BETA1_SRC and write schema 3). Synthetic records
only. Actions, each through beta.1's own ``Database.open`` and ``IncidentService``:

    record ZONE   a confirmed restricted-zone entry at ZONE (incident inc-ZONE-beta1). With --kill the process is
                  killed (SIGKILL) right after the commit: nothing is closed or checkpointed, so the record stays in
                  the write-ahead log, as after a power cut
    ack INCIDENT  acknowledge that incident
    list          print {"version", "code_schema", "schema", "incidents": [id, status] oldest first} as JSON
"""

from __future__ import annotations

import json
import os
import signal
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sentinel
from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.incidents.service import IncidentService
from sentinel.incidents.signals import IncidentSignal, SignalPhase
from sentinel.media.clock import FakeClock
from sentinel.rules.scene_hazard import Severity
from sentinel.storage.database import SCHEMA_VERSION, Database

AFTER_THE_STORE = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)  # later than every record of the beta.1 store


def main(argv: list[str]) -> int:
    source = Path(sentinel.__file__).resolve()
    expected = Path(os.environ["BETA1_SRC"]).resolve()
    if expected not in source.parents or SCHEMA_VERSION != 3 or sentinel.__version__ != "2.0.0b1":
        print(f"not the released beta.1 code: {source} (schema {SCHEMA_VERSION})", file=sys.stderr)
        return 3
    action, path, rest = argv[0], Path(argv[1]), argv[2:]
    database = Database.open(path, create=False)
    try:
        if action == "list":
            rows = database.connection.execute(
                "SELECT incident_id, status FROM incidents ORDER BY created_utc, rowid").fetchall()
            print(json.dumps({"version": sentinel.__version__, "code_schema": SCHEMA_VERSION,
                              "schema": database.connection.execute("PRAGMA user_version").fetchone()[0],
                              "incidents": [list(row) for row in rows]}))
            return 0
        known = database.connection.execute("SELECT count(*) FROM incidents").fetchone()[0]
        clock = FakeClock(boot_id="boot-beta1-again", utc=AFTER_THE_STORE + timedelta(hours=known))
        service = IncidentService(database, clock, incidents=IncidentsConfig(), notifications=NotificationsConfig(),
                                  new_id=lambda now: f"inc-{rest[0]}-beta1")
        if action == "record":
            zone = rest[0]
            service.record(IncidentSignal(
                observation_id=f"zone-{zone}-9.entered", episode_id=f"zone-{zone}-9", camera_id="cam-1",
                kind="zone.restricted_entry", phase=SignalPhase.ENTERED, zone_id=zone, rule_revision="rev-a",
                severity=Severity.WARNING, title=f"Person in restricted zone {zone!r}", observed_utc=clock.utc_now(),
                boot_id=clock.boot_id, observed_mono_ns=clock.monotonic_ns(),
                reason=f"confirmed track 1 in restricted zone {zone!r} for 1.0 s (threshold 1 s); identity not considered",
                payload='{"synthetic": true}'))
            if "--kill" in rest:
                os.kill(os.getpid(), signal.SIGKILL)  # committed, and nothing closed: the record is in the -wal file
        elif action == "ack":
            service.acknowledge(rest[0], actor="operator:beta1", reason="acknowledged by the released beta.1")
        else:
            print(f"unknown action {action}", file=sys.stderr)
            return 2
        return 0
    finally:
        database.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
