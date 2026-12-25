"""Child process for test_recording_health.py (beta.2 R6): the runtime loop on a real small volume.

Usage: recording_volume_child.py SCENARIO DIRECTORY. The parent runs it inside an unprivileged user and mount namespace
(``unshare --user --map-root-user --mount``, then ``unshare --user --map-user/--map-group`` back to the caller's own
IDs), where DIRECTORY is a tmpfs of a known size that exists only for that command. Nothing outside it changes. The
child prints one JSON object on stdout.

- ``full``: the test Harness (the real runtime loop, fake clock, capture and tracker) with what ``sentinel run`` gives
  its runtime (``write_health.monitor``) on DIRECTORY. A ballast file then fills the volume (a real ENOSPC), the loop
  idles until the write check is due, a person enters the zone (a real failed record()), the ballast is deleted, the
  waiting observation is recorded, the person leaves and another enters (the next qualifying event).
- ``create``: an empty incident database at DIRECTORY/data, for ``read_only``.
- ``read_only``: DIRECTORY was remounted read-only by the parent (a real EROFS): ``assemble`` (``sentinel run``'s
  startup, with fake devices) on DIRECTORY/data, and what the volume's own reading says.
"""

from __future__ import annotations

import errno
import json
import os
import sys
from pathlib import Path

from sentinel.demo_runtime import RunOptions, StartupRefused, assemble
from sentinel.media.clock import FakeClock
from sentinel.status_page import build_status, read_store, status_regions
from sentinel.storage.database import Database
from test_demo_runtime import Harness, RawTrack, ThreadedSource, fake_devices, make_config

try:  # absent from builds before R6: the baseline's behaviour is still reported
    from sentinel.storage import write_health
except ImportError:  # pragma: no cover - only on the unmodified baseline
    write_health = None  # type: ignore[assignment]


def view(h: Harness) -> dict[str, object]:
    snapshot = h.runtime.snapshot()
    status = build_status(snapshot, read_store(h.db.path, presence=snapshot.get("zone_presence")), h.clock.utc_now())
    return {"incidents": status["components"]["incidents"], "degraded": status["degraded"],
            "database": status["database"], "panel": status_regions(status)["incidents"]}


def full(directory: Path) -> dict[str, object]:
    monitor = None if write_health is None else (lambda db, clock: write_health.monitor(db, clock))
    h = Harness(directory, recording=monitor)
    for _ in range(3):
        h.frame([])
    out: dict[str, object] = {"start": view(h)}
    ballast = directory / "ballast"
    fd = os.open(ballast, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        while True:
            os.write(fd, b"\0" * 4096)
    except OSError as exc:
        out["ballast_error"] = errno.errorcode.get(exc.errno or 0)
    finally:
        os.close(fd)
    out["free_after_ballast"] = os.statvfs(directory).f_bavail * os.statvfs(directory).f_frsize
    h.idle(61.0)  # nobody: the write check is due a minute after the last write
    out["idle_full"] = view(h)
    for _ in range(8):
        h.frame()  # a person in the zone: the rule's observation cannot be written
    out["failed_write"] = view(h)
    out["rows_while_full"] = h.rows("SELECT count(*) FROM incidents")[0][0]
    os.unlink(ballast)
    h.idle(1.0)  # past the retry delay: the waiting observation is recorded
    out["resumed"] = view(h)
    for _ in range(30):
        h.frame([], dt=0.1)  # the person leaves
    for _ in range(8):
        h.frame([RawTrack(2, 100.0, 100.0, 200.0, 400.0, 0.9)])  # another person enters: the next qualifying event
    out["next_event"] = view(h)
    out["incidents"] = h.rows("SELECT count(*) FROM incidents")[0][0]
    out["observations"] = h.rows("SELECT count(*), count(DISTINCT observation_id) FROM observations")[0]
    out["evidence_phases"] = h.rows("SELECT phase, count(*) FROM incident_evidence GROUP BY phase ORDER BY phase")
    out["evidence_repeated"] = h.rows(
        "SELECT observation_id, count(*) FROM incident_evidence GROUP BY observation_id HAVING count(*) > 1")
    out["records"] = h.runtime.snapshot()["records"]
    out["alerts"] = len(h.outbox_rows())
    h.db.close()
    return out


def create(directory: Path) -> dict[str, object]:
    Database.open(directory / "data" / "sentinel.db").close()
    return {"created": sorted(p.name for p in (directory / "data").iterdir())}


def read_only(directory: Path) -> dict[str, object]:
    out: dict[str, object] = {"read_only_flag": bool(os.statvfs(directory).f_flag & os.ST_RDONLY)}
    try:
        assembly = assemble(make_config(), RunOptions(directory / "data", directory / "x.engine"),
                            fake_devices(ThreadedSource()), FakeClock())
    except StartupRefused as exc:
        out["refused"] = exc.label
    except Exception as exc:  # noqa: BLE001 - the baseline's behaviour: what escapes to `sentinel run`
        out["raised"] = type(exc).__name__
        out["errno"] = errno.errorcode.get(getattr(exc, "errno", None) or 0)
    else:  # pragma: no cover - would be a defect: a runtime on a volume that refuses every write
        out["started"] = True
        assembly.database.close()
    if write_health is not None:
        out["volume"] = write_health.VolumeHeadroom(directory / "data", FakeClock()).view()
    out["page_read"] = read_store(directory / "data" / "sentinel.db")["state"]
    return out


if __name__ == "__main__":
    scenario, where = sys.argv[1], Path(sys.argv[2])
    result = {"full": full, "create": create, "read_only": read_only}[scenario](where)
    print(json.dumps(result, default=list))
