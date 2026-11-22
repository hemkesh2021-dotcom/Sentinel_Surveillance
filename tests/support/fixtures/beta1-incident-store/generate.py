"""Writes ``store.sql``: an incident database as v2.0.0-beta.1 left it (schema 3), dumped as SQL.

Synthetic records only: no camera, model, provider or person is behind any row. Run it with the beta.1 code, never
with a later build, so that every row is written by the released ``IncidentService`` and ``OutboxWorker``:

    git archive v2.0.0-beta.1 src | tar -x -C "$TREE"
    PYTHONPATH="$TREE/src" python tests/support/fixtures/beta1-incident-store/generate.py

Telegram is a configured channel and the provider is scripted. What the store holds (IDs are fixed):

    inc-smoke-queued     scene-model-only smoke warning; its "opened" alert is queued, never attempted
    inc-smoke-retrying   the same kind; one attempt failed (HTTP 502), waiting for its retry
    inc-smoke-in-flight  the same kind; leased by a worker that died mid-send (attempt still "started")
    inc-smoke-sent       the same kind; delivered while beta.1 ran (history)
    inc-smoke-dead       the same kind; refused by the provider (HTTP 401), dead-lettered
    inc-door-queued      a confirmed restricted-zone entry at "door" (zone revision rev-a); its alert is queued
    inc-yard-sent        a confirmed restricted-zone entry at "yard", ended; its alert was delivered
"""

from __future__ import annotations

import random
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sentinel.alerts.outbox import DeliveryResult, DeliveryStatus, OutboxWorker
from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.contracts import FrameKey
from sentinel.incidents.service import IncidentService
from sentinel.incidents.signals import IncidentSignal, SignalPhase, signal_from_hazard
from sentinel.media.clock import FakeClock
from sentinel.rules.scene_hazard import HazardCandidate, Severity
from sentinel.storage.database import SCHEMA_VERSION, Database

T0 = datetime(2026, 11, 16, 9, 0, tzinfo=timezone.utc)  # the day beta.1 was published
SETTINGS = NotificationsConfig(channels=["telegram"])
SENT = DeliveryResult(DeliveryStatus.SENT, "sent", provider_message_id="synthetic-1")
RETRY = DeliveryResult(DeliveryStatus.RETRY, "HTTP 502")
REFUSED = DeliveryResult(DeliveryStatus.PERMANENT, "HTTP 401, error 401: Unauthorized")


class Scripted:
    channel = "telegram"

    def __init__(self, *results: DeliveryResult) -> None:
        self.results = list(results)

    def send(self, message: object) -> DeliveryResult:
        return self.results.pop(0)


def smoke(clock: FakeClock, n: int) -> IncidentSignal:
    """The beta.1 conversion of a scene-model-only candidate (two reports of one model, no fire detector)."""
    key = FrameKey(camera_id="cam-1", boot_id=clock.boot_id, run_id="run-beta1", stream_epoch=1, frame_seq=100 * n)
    return signal_from_hazard(HazardCandidate(
        severity=Severity.WARNING, primary_signal=False,
        evidence_ids=(f"scene-beta1-{2 * n - 1}.observed", f"scene-beta1-{2 * n}.observed"),
        first_source=key, last_source=key, observed_mono_ns=clock.monotonic_ns(), observed_utc=clock.utc_now(),
        people_count=0,
        reason="2 consecutive scene reports of fire or smoke from one model; no independent fire detector, "
               "so this is a candidate, not a fire alarm",
    ))


def entry(clock: FakeClock, zone: str, phase: SignalPhase = SignalPhase.ENTERED) -> IncidentSignal:
    return IncidentSignal(
        observation_id=f"zone-{zone}-1.{phase.value}", episode_id=f"zone-{zone}-1", camera_id="cam-1",
        kind="zone.restricted_entry", phase=phase, zone_id=zone, rule_revision="rev-a", severity=Severity.WARNING,
        title=f"Person in restricted zone {zone!r}", observed_utc=clock.utc_now(), boot_id=clock.boot_id,
        observed_mono_ns=clock.monotonic_ns(),
        reason=f"confirmed track 1 in restricted zone {zone!r} for 1.0 s (threshold 1 s); identity not considered",
        payload='{"synthetic": true}',
    )


def main() -> None:
    assert SCHEMA_VERSION == 3, "run this with the v2.0.0-beta.1 code (schema 3)"
    names = iter(["inc-smoke-queued", "inc-smoke-retrying", "inc-smoke-in-flight", "inc-smoke-sent",
                  "inc-smoke-dead", "inc-door-queued", "inc-yard-sent"])
    clock = FakeClock(boot_id="boot-beta1", utc=T0)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sentinel.db"
        db = Database.open(path)
        service = IncidentService(db, clock, incidents=IncidentsConfig(), notifications=SETTINGS,
                                  new_id=lambda now: next(names))

        def worker(*results: DeliveryResult, worker_id: str = "worker-beta1") -> OutboxWorker:
            return OutboxWorker(db, clock, {"telegram": Scripted(*results)}, SETTINGS, worker_id=worker_id,
                                rng=random.Random(1))

        def later() -> None:
            clock.advance(600.0)  # beyond the merge window: the next smoke candidate opens its own incident

        queued = service.record(smoke(clock, 1))
        later()
        retrying = service.record(smoke(clock, 2))
        later()
        in_flight = service.record(smoke(clock, 3))
        later()
        sent = service.record(smoke(clock, 4))
        later()
        dead = service.record(smoke(clock, 5))
        later()
        door = service.record(entry(clock, "door"))
        clock.advance(5.0)
        yard = service.record(entry(clock, "yard"))
        clock.advance(20.0)
        service.record(entry(clock, "yard", SignalPhase.ENDED))

        def alone(result, run):
            """Run the worker with only this incident's row due; the other rows keep their own times."""
            (outbox_id,) = result.outbox_ids
            others = db.connection.execute(
                "SELECT next_attempt_utc, outbox_id FROM outbox WHERE outbox_id <> ?", (outbox_id,)).fetchall()
            db.connection.execute("UPDATE outbox SET next_attempt_utc = '9999' WHERE outbox_id <> ?", (outbox_id,))
            outcome = run()
            db.connection.executemany("UPDATE outbox SET next_attempt_utc = ? WHERE outbox_id = ?", others)
            return outcome

        assert [state for _, state in alone(retrying, worker(RETRY).run_once)] == ["retry"]
        assert [state for _, state in alone(sent, worker(SENT).run_once)] == ["sent"]
        assert [state for _, state in alone(dead, worker(REFUSED).run_once)] == ["dead"]
        assert [state for _, state in alone(yard, worker(SENT).run_once)] == ["sent"]
        # Leased and handed to the provider; the process died before the outcome was recorded.
        assert len(alone(in_flight, lambda: worker(worker_id="worker-died").lease(10))) == 1
        assert {queued.incident_id, door.incident_id} == {"inc-smoke-queued", "inc-door-queued"}
        db.close()
        connection = sqlite3.connect(path)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        dump = "\n".join(connection.iterdump())
        connection.close()
    header = (
        "-- An incident database as v2.0.0-beta.1 left it (schema 3). Synthetic records only.\n"
        "-- Written by generate.py (next to this file) running the released beta.1 code; do not edit by hand.\n"
    )
    out = Path(__file__).with_name("store.sql")
    out.write_text(f"{header}{dump}\nPRAGMA user_version = {version};\n", encoding="utf-8")
    print(f"wrote {out} ({len(dump.splitlines())} statements, schema {version})")


if __name__ == "__main__":
    main()
