"""An incident database as v2.0.0-beta.1 left it (schema 3), for upgrade tests.

The records are synthetic and were written by the released beta.1 code; ``fixtures/beta1-incident-store/generate.py``
says what the store holds and how to write it again.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

STORE_SQL = Path(__file__).parent / "fixtures" / "beta1-incident-store" / "store.sql"
SCHEMA_VERSION = 3
SMOKE_INCIDENTS = ("inc-smoke-queued", "inc-smoke-retrying", "inc-smoke-in-flight", "inc-smoke-sent", "inc-smoke-dead")
ZONE_INCIDENTS = ("inc-door-queued", "inc-yard-sent")


def beta1_store(folder: Path, *, schema: int = SCHEMA_VERSION) -> Path:
    """Write the store to ``folder``/sentinel.db, closed, as a stopped beta.1 runtime left it.

    ``schema`` 2 or 1 gives the same records as an earlier build would have left them: without the tables that
    build did not have yet (snapshots came with schema 3, scene annotations with 2; the store holds no row in either).
    """
    if schema not in (1, 2, 3):
        raise ValueError("the store exists for schemas 1, 2 and 3")
    path = folder / "sentinel.db"
    connection = sqlite3.connect(path)
    try:
        connection.executescript(STORE_SQL.read_text(encoding="utf-8"))
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        for version, table in ((3, "incident_snapshots"), (2, "incident_annotations")):
            if schema < version:
                assert connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
                connection.execute(f"DROP TABLE {table}")
        connection.execute(f"PRAGMA user_version = {schema}")
        connection.commit()
    finally:
        connection.close()
    return path
