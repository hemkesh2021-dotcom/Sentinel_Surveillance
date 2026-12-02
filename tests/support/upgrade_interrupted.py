"""Open an incident database with THIS build and be killed at a chosen point of its upgrade (tests, beta.2 E16).

    PYTHONPATH=src python tests/support/upgrade_interrupted.py DATABASE POINT

POINT: ``after_backup_data`` (the final data file is durable, its record is not yet published),
``after_backup`` (the verified copy is in place, no migration has started), ``in_migration_N`` (inside migration
N's transaction, every statement run, nothing committed) or ``after_migration_N`` (migration N committed, the next not
started). The process ends by SIGKILL there: nothing is rolled back, closed or checkpointed by it, as at a power cut.
The migrations run are the build's own statements, in its own order, each in one transaction, as ``database.migrate``
runs them; only the stop is added. Exit 4 if the point was never reached.
"""

from __future__ import annotations

import os
import signal
import sqlite3
import sys

from sentinel.storage import backup, database


def main(argv: list[str]) -> int:
    path, point = argv

    def die() -> None:
        os.kill(os.getpid(), signal.SIGKILL)

    if point == "after_backup_data":
        fsync = backup._fsync

        def stop_after_data(directory):
            fsync(directory)
            if directory.is_dir() and any(directory.glob("*.backup")) and not backup.records(directory):
                die()

        backup._fsync = stop_after_data

    def migrate(connection: sqlite3.Connection) -> int:
        if point == "after_backup":
            die()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        for number in range(version + 1, database.SCHEMA_VERSION + 1):
            connection.execute("BEGIN IMMEDIATE")
            for statement in database._statements(database.MIGRATIONS[number - 1]):
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {number}")
            if point == f"in_migration_{number}":
                die()
            connection.execute("COMMIT")
            if point == f"after_migration_{number}":
                die()
        return database.SCHEMA_VERSION

    database.migrate = migrate
    database.Database.open(path, create=False).close()
    return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
