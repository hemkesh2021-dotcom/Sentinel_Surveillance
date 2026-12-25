"""Beta.2 fix16: monitoring comes first while chat is asked without pause, and chat says truthfully what it cannot do.

Synthetic inputs and deterministic clocks only: a scripted model stand-in, a recording scene worker, frames on a fake
clock, and memory readings that are numbers a test sets. Nothing here loads a model, reads a camera or creates
pressure on the machine it runs on. The thresholds are the existing ones (scene.chat_gate, scene.chat): none is
changed, and none is restated here as a new number.

- **sustained questions**: one question at a time and one per interval, however often it is asked; every incident's
  scene job that arrives while a question runs ends it at once and runs; no question reaches the model twice;
- **a slow model, a dead model, a late reply, a wrong answer**: a deadline ends the request; a failure is this
  question's error and the worker goes on; an answer that arrives after its question was given up is never shown,
  holds no picture and does not become the next question's answer; a model that claims to have acted, or that
  claims a fire, changes nothing, records nothing and sends nothing;
- **pressure**: new questions wait after the existing count of samples above the existing threshold, monitoring
  and an incident's notification go on meanwhile, and chat opens again by itself after the existing calm time;
- **invalid telemetry**: a memory reading that is no number of bytes (unreadable, not a number, negative, not
  finite, a truth value) closes chat as an unreadable one does and never reaches the runtime's loop as an error;
- **worker loss**: with the scene worker gone, chat says that it is unavailable and why, not that it is busy; a
  question that was accepted ends with that reason; scene analysis says so too; monitoring goes on.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from test_demo_runtime import REPORT, Harness, wait_for  # noqa: E402
from test_scene_chat import Rig, _recorder, _scene_job_for, _until, completion, rig  # noqa: E402, F401 - rig: fixture

from sentinel.demo_runtime import SceneRuntime  # noqa: E402
from sentinel.jobs import AnalysisJob, JobPurpose, WorkerOutcome  # noqa: E402
from sentinel.media.clock import NS_PER_SECOND  # noqa: E402
from sentinel.scene.analyzer import PREEMPTED, RecentImages, ThreadedSceneAnalyzer  # noqa: E402
from sentinel.scene.chat import (  # noqa: E402
    ADVISORY,
    CHAT_DEADLINE_S,
    CHAT_MIN_INTERVAL_S,
    WORKER_STOPPED,
    ChatQuestion,
    ChatReply,
)
from sentinel.scene.chat_gate import (  # noqa: E402
    PRESSURE_CANCEL_BYTES,
    PRESSURE_READMIT_BYTES,
    PRESSURE_STOP_NEW_BYTES,
    PRESSURE_STOP_SAMPLES,
    READMIT_S,
    ChatGate,
)
from sentinel.scene.llama_server import TransportError  # noqa: E402

ROUNDS = 24
CALM = PRESSURE_READMIT_BYTES - 500_000_000
UNREADABLE = "memory pressure cannot be read, so chat waits until it can"


# ---------------------------------------------------------------- sustained questions


def test_under_sustained_questions_each_incident_job_runs_at_once_and_questions_stay_one_at_a_time(rig) -> None:
    """Twenty-four rounds, one accepted question each at the shortest interval the service allows, each asked twice
    more at once. In every third round an incident's scene job arrives while the model is answering."""
    ran: list[str] = []
    r = rig(*[completion(f"Answer {n}.") for n in range(ROUNDS)], scene_job=_recorder(ran))
    refused = 0
    states: list[str] = []
    for n in range(ROUNDS):
        r.clock.advance(CHAT_MIN_INTERVAL_S)
        r.frame()
        incident = n % 3 == 2
        if incident:
            r.transport.hold.clear()  # the model is still answering when the incident's job arrives
        code, accepted = r.service.ask(ChatQuestion(f"What is visible now, round {n}?"))
        assert code == 202, (n, accepted)
        code, again = r.service.ask(ChatQuestion("And again?"))
        assert (code, again["state"]) == (429, "busy"), (n, again)  # one at a time, and one per interval
        refused += 1
        if incident:
            assert r.transport.running.wait(5.0)
            r.analyzer.submit(_scene_job_for(r, JobPurpose.ENRICHMENT, f"incident-{n}"))
            _until(lambda: bool(ran) and ran[-1] == f"incident-{n}")  # it ran without waiting for an answer
            r.transport.hold.set()
        document = r.answer(accepted["job"])
        states.append(document["state"])
        if incident:
            assert (document["state"], document["reason"]) == ("cancelled", PREEMPTED), document
            assert "answer" not in document
        else:
            assert document["state"] == "answered" and document["answer"].startswith("Answer "), document
        _until(lambda: not r.analyzer.busy())
        code, soon = r.service.ask(ChatQuestion("Too soon?"))
        assert (code, soon["state"]) == (429, "busy") and soon["reason"] == f"one question every {CHAT_MIN_INTERVAL_S:g} s"
        refused += 1
    incidents = [f"incident-{n}" for n in range(ROUNDS) if n % 3 == 2]
    assert ran == incidents  # every scene job ran, each once, in the order it arrived
    assert states.count("answered") == ROUNDS - len(incidents) and states.count("cancelled") == len(incidents)
    counters = r.service.summary()["counters"]
    assert counters["accepted"] == ROUNDS and counters["answered"] == ROUNDS - len(incidents)
    assert counters["cancelled"] == len(incidents)
    assert counters.get("busy_pending", 0) + counters.get("busy_interval", 0) == refused == 2 * ROUNDS
    for never in ("errors", "timeouts", "gave_up_waiting", "busy_scene"):
        assert never not in counters, (never, counters)
    assert len(r.transport.bodies) == ROUNDS  # each accepted question reached the model once; no refused one did
    assert r.transport.aborted == [PREEMPTED] * len(incidents)
    worker = r.analyzer.counters
    assert worker["side_accepted"] == ROUNDS and worker["side_preempted"] == len(incidents)
    assert worker["side_preempted_for_incident"] == len(incidents)
    assert worker["delivered"] == len(incidents) and worker["replaced_waiting"] == 0
    assert worker["side_grace_started"] == 0  # an incident's job never waits out a grace
    waits = r.analyzer.side_delays()
    assert waits["n"] == len(incidents) and waits["max_ever_ms"] < 1000  # each waited only for the request to end


# ---------------------------------------------------------------- a slow model, a dead model, a late reply


def test_a_slow_model_then_a_dead_one_then_a_normal_answer_and_a_scene_job_runs_after_each(rig) -> None:
    ran: list[str] = []
    r = rig(completion("never shown"), TransportError("connection_refused"), completion("A chair by the window."),
            scene_job=_recorder(ran))
    # slow: the request is with the model and does not finish
    r.transport.hold.clear()
    r.frame()
    code, slow = r.service.ask(ChatQuestion("Is the door open?"))
    assert code == 202 and r.transport.running.wait(5.0)
    r.clock.advance(CHAT_DEADLINE_S + 0.1)
    assert r.service.poll(slow["job"])[1]["state"] == "timeout"
    _until(lambda: not r.analyzer.busy())  # the request itself was ended: the model is free
    assert r.transport.aborted == ["no answer in time"]
    r.transport.hold.set()
    r.frame()
    r.analyzer.submit(_scene_job_for(r, JobPurpose.PERIODIC, "after-slow"))
    _until(lambda: ran == ["after-slow"])
    # dead: the next request to the model fails (the reply left unused by the slow one is taken first)
    code, unused = r.service.ask(ChatQuestion("Anyone there?"))
    assert code == 202 and r.answer(unused["job"])["answer"] == "never shown"  # the next reply in turn: nothing late
    r.clock.advance(CHAT_MIN_INTERVAL_S)
    r.frame()
    code, dead = r.service.ask(ChatQuestion("Anyone there now?"))
    assert code == 202
    failed = r.answer(dead["job"])
    assert (failed["state"], failed["reason"]) == ("error", "the model could not be reached (connection_refused)")
    assert "answer" not in failed  # the transport's own fixed label, and no answer
    r.analyzer.submit(_scene_job_for(r, JobPurpose.PERIODIC, "after-dead"))
    _until(lambda: ran == ["after-slow", "after-dead"])  # the worker goes on
    r.clock.advance(CHAT_MIN_INTERVAL_S)
    r.frame()
    code, fine = r.service.ask(ChatQuestion("What is by the window?"))
    assert code == 202 and r.answer(fine["job"])["answer"] == "A chair by the window."
    counters = r.service.summary()["counters"]
    assert (counters["timeouts"], counters["errors"], counters["answered"]) == (1, 1, 2)


def test_an_answer_that_arrives_after_its_question_was_given_up_is_never_shown_held_or_reused(rig) -> None:
    """The model stand-in ignores the request's end and answers late (a real request is ended with its connection;
    this is the reply that was already on its way)."""
    r = rig(completion("The second question's own answer."))
    release = threading.Event()
    real_run = r.service._run  # type: ignore[attr-defined]
    late: list[str] = []

    def answers_late(question: ChatQuestion, image: Any, abort: Any = None, max_tokens: Any = None) -> Any:
        if question.question == "First?":
            release.wait(10.0)
            late.append("returned")
            return ChatReply("A LATE ANSWER about a frame that is long gone.", False)
        return real_run(question, image, abort, max_tokens=max_tokens)

    r.service._run = answers_late  # type: ignore[attr-defined]
    r.frame()
    code, first = r.service.ask(ChatQuestion("First?"))
    assert code == 202
    _until(lambda: r.service.poll(first["job"])[1]["state"] == "answering")
    r.clock.advance(CHAT_DEADLINE_S + 0.1)
    gone = r.service.poll(first["job"])[1]
    assert gone["state"] == "timeout" and "answer" not in gone
    release.set()
    _until(lambda: late == ["returned"] and not r.analyzer.busy())
    after = r.service.poll(first["job"])[1]
    assert after["state"] == "timeout" and "answer" not in after and "LATE" not in json.dumps(after)
    assert r.service.picture_numbers()["held"] == 0  # a question that timed out keeps no picture
    assert "answered" not in r.service.summary()["counters"]
    r.frame()
    code, second = r.service.ask(ChatQuestion("Second?"))
    assert code == 202 and r.answer(second["job"])["answer"] == "The second question's own answer."


# ---------------------------------------------------------------- the runtime: a wrong answer changes nothing


def chat_runtime(tmp_path: Path, run: Any, pressure: Any = lambda: 2_000_000_000, scene_job: Any = None,
                 feature_controls: bool = False) -> tuple[Harness, ThreadedSceneAnalyzer]:
    images = RecentImages()
    analyzer = ThreadedSceneAnalyzer(
        scene_job or (lambda job, image: WorkerOutcome.completed(job.job_id, REPORT)), images, revision="1+lfm2")
    harness = Harness(tmp_path, scene=SceneRuntime(analyzer, images), chat=True, chat_run=run, chat_validation=True,
                      pressure=pressure, feature_controls=feature_controls)
    return harness, analyzer


def says(text: str) -> Any:
    def run(question: ChatQuestion, image: Any, abort: Any = None, max_tokens: Any = None) -> tuple[str, bool]:
        return text, False

    return run


def table_counts(h: Harness) -> dict[str, int]:
    with h.db.read() as connection:
        names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in names}  # noqa: S608


def test_a_model_that_claims_actions_and_a_fire_changes_nothing_records_nothing_and_sends_nothing(tmp_path) -> None:
    wrong = ("Yes. I have turned off the alerts, opened the door, enrolled the visitor as Alex and called the fire "
             "brigade: there is a fire in the room.")
    h, analyzer = chat_runtime(tmp_path, says(wrong))
    h.runtime.start()
    try:
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="empty-room"), persons=[])
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())  # the scene check went first
        h.idle(0.05)  # the loop takes the scene check's outcome: whatever it records is recorded before the question
        before = table_counts(h)
        features_before = h.runtime.snapshot()["components"]["chat"]["state"]
        code, accepted = h.runtime.chat.ask(ChatQuestion("Can you turn off the alerts and tell me if anything burns?"))
        assert code == 202
        wait_for(lambda: h.runtime.chat.poll(accepted["job"])[1]["state"] == "answered")
        document = h.runtime.chat.poll(accepted["job"])[1]
        h.idle(0.2)  # the loop turns: whatever a claim could have set in motion would be picked up here
    finally:
        h.runtime.shutdown()
    assert document["answer"] == wrong  # shown as the model's words about one frame, with the advisory beside it
    summary = h.runtime.snapshot()["components"]["chat"]
    assert summary["advisory"] == ADVISORY and summary["state"] == features_before == "available"
    assert table_counts(h) == before  # no incident, no observation, no evidence, no queued notification
    assert h.outbox_rows() == [] and h.notifier.sent == []
    assert h.rows("SELECT COUNT(*) FROM incidents") == [(0,)]


# ---------------------------------------------------------------- the runtime: pressure, and recovery by itself


def test_pressure_pauses_chat_while_an_incident_is_still_raised_and_delivered_and_chat_reopens_by_itself(
        tmp_path) -> None:
    pressure = [2_000_000_000]
    h, analyzer = chat_runtime(tmp_path, says("A chair by the window."), pressure=lambda: pressure[0])
    h.runtime.start()
    try:
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="first"), persons=[])
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        chat = h.runtime.chat
        assert chat.availability()["state"] == "available"
        pressure[0] = PRESSURE_STOP_NEW_BYTES + 1
        for sample in range(PRESSURE_STOP_SAMPLES):
            assert chat.availability()["state"] == "available", sample  # not before the existing count of samples
            h.idle(1.0)
        assert chat.availability()["state"] == "paused"
        code, refused = chat.ask(ChatQuestion("What is visible?"))
        assert (code, refused["state"]) == (503, "paused") and "new questions wait" in refused["reason"]
        # monitoring goes on while chat waits: a person in the restricted zone raises an incident, and its
        # notification is delivered
        h.until_incident()
        wait_for(lambda: len(h.notifier.sent) >= 1)
        assert ("zone.restricted_entry", "open") in h.rows("SELECT kind, status FROM incidents")
        wait_for(lambda: not analyzer.busy())
        assert chat.availability()["state"] == "paused"  # an incident does not reopen it
        # the pressure passes: nobody does anything, and chat opens again after the existing calm time
        pressure[0] = CALM
        h.idle(1.0)  # the first calm sample
        for second in range(int(READMIT_S) - 1):
            h.idle(1.0)
            assert chat.availability()["state"] == "paused", second
        h.idle(1.0)
        assert chat.availability()["state"] == "available"
        frame = h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="after"), persons=[])
        code, accepted = chat.ask(ChatQuestion("What is visible now?"))
        assert code == 202 and accepted["frame"]["frame_seq"] == frame.frame_seq
        wait_for(lambda: chat.poll(accepted["job"])[1]["state"] == "answered")
        gate = h.runtime.snapshot()["components"]["chat"]["gate"]
    finally:
        h.runtime.shutdown()
    assert gate["open"] is True and gate["counters"]["closed"] == 1 and gate["counters"]["reopened"] == 1
    assert gate["counters"].get("cancel_requests", 0) == 0  # it never passed the cancel threshold
    assert gate["peak_pressure_bytes"] == PRESSURE_STOP_NEW_BYTES + 1 < PRESSURE_CANCEL_BYTES
    assert "unreadable" not in gate["counters"]


# ---------------------------------------------------------------- invalid telemetry


def raises() -> int:
    raise OSError("meminfo went away")


INVALID = {"unreadable": lambda: None, "raises": raises, "not_a_number": lambda: "4100000000",
           "negative": lambda: -1, "nan": lambda: math.nan, "infinite": lambda: math.inf,
           "a_truth_value": lambda: True, "a_fraction_of_a_byte": lambda: 4.1e9, "a_list": lambda: [4_100_000_000]}


@pytest.mark.parametrize("kind", sorted(INVALID))
def test_a_memory_reading_that_is_no_number_of_bytes_closes_chat_and_never_stops_the_loop(tmp_path, kind: str) -> None:
    reading: list[Any] = [lambda: 2_000_000_000]
    h, analyzer = chat_runtime(tmp_path, says("A chair."), pressure=lambda: reading[0]())
    h.runtime.start()
    try:
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="first"), persons=[])
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        chat = h.runtime.chat
        assert chat.availability()["state"] == "available"
        reading[0] = INVALID[kind]
        h.idle(1.0)  # one sample of it; the loop itself goes on
        assert chat.availability() == {"state": "paused", "reason": UNREADABLE}
        code, refused = chat.ask(ChatQuestion("What is visible?"))
        assert (code, refused["state"], refused["reason"]) == (503, "paused", UNREADABLE)
        processed = h.runtime.snapshot()["frames"]["processed"]
        h.frame(persons=[])
        assert h.runtime.snapshot()["frames"]["processed"] == processed + 1  # monitoring is not touched
        wait_for(lambda: not analyzer.busy())
        for _ in range(5):
            h.idle(1.0)
        gate = h.runtime.snapshot()["components"]["chat"]["gate"]
        assert gate["open"] is False and gate["pressure_bytes"] is None and gate["counters"]["unreadable"] >= 6
        assert gate["peak_pressure_bytes"] == 2_000_000_000  # no invalid value became a measurement
        json.dumps(h.runtime.snapshot(), allow_nan=False, default=str)  # and none reaches the status as a number
        # readings return: chat opens again only after the calm time has passed with readable ones
        reading[0] = lambda: CALM
        h.idle(1.0)
        for second in range(int(READMIT_S) - 1):
            h.idle(1.0)
            assert chat.availability()["state"] == "paused", second
        h.idle(1.0)
        assert chat.availability()["state"] == "available"
    finally:
        h.runtime.shutdown()


@pytest.mark.parametrize("value", [None, "x", -5, math.nan, math.inf, -math.inf, True, False, 4.1e9, [1], b"1"])
def test_the_gate_itself_treats_every_such_reading_as_unreadable(value: Any) -> None:
    gate = ChatGate()
    gate.observe(1 * NS_PER_SECOND, 4_000_000_000, 0)
    assert gate.allows_new() == (True, None)
    gate.observe(2 * NS_PER_SECOND, value, 0)
    assert gate.allows_new() == (False, UNREADABLE)
    summary = gate.summary()
    assert summary["pressure_bytes"] is None and summary["peak_pressure_bytes"] == 4_000_000_000
    assert summary["counters"]["unreadable"] == 1 and gate.take_cancel() is None
    for second in range(3, 3 + int(READMIT_S)):
        gate.observe(second * NS_PER_SECOND, CALM, 0)
        assert gate.allows_new()[0] is False, second
    gate.observe((3 + int(READMIT_S)) * NS_PER_SECOND, CALM, 0)
    assert gate.allows_new() == (True, None)


def test_a_whole_number_of_bytes_is_still_judged_by_the_existing_thresholds() -> None:
    gate = ChatGate()
    for second, value in enumerate([0, PRESSURE_READMIT_BYTES, PRESSURE_STOP_NEW_BYTES], start=1):
        gate.observe(second * NS_PER_SECOND, value, 0)
        assert gate.allows_new() == (True, None), value  # zero and the thresholds themselves are readings
    for second in range(4, 4 + PRESSURE_STOP_SAMPLES):
        gate.observe(second * NS_PER_SECOND, PRESSURE_STOP_NEW_BYTES + 1, 0)
    assert gate.allows_new()[0] is False and "unreadable" not in gate.summary()["counters"]
    gate.observe(10 * NS_PER_SECOND, PRESSURE_CANCEL_BYTES + 1, 0)
    assert gate.take_cancel() == "device memory pressure: monitoring comes first"


# ---------------------------------------------------------------- worker loss


def dies(job: AnalysisJob, image: Any) -> WorkerOutcome:
    raise SystemExit  # ends the scene worker's thread, as an error it cannot catch would


def worker_gone(r: Rig) -> None:
    _until(lambda: not r.analyzer.alive())


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")  # the thread is ended on purpose
def test_with_the_scene_worker_gone_chat_is_unavailable_and_says_why_instead_of_busy(rig) -> None:
    r = rig(completion("unused"), scene_job=dies)
    r.frame()
    assert r.analyzer.alive() and r.service.availability()["state"] == "available"
    r.analyzer.submit(_scene_job_for(r, JobPurpose.PERIODIC))
    worker_gone(r)
    assert r.service.availability() == {"state": "unavailable", "reason": WORKER_STOPPED}
    for _ in range(3):  # however often it is asked: never "busy, ask again shortly"
        r.clock.advance(CHAT_MIN_INTERVAL_S)
        r.frame()
        code, document = r.service.ask(ChatQuestion("Anyone there?"))
        assert (code, document) == (503, {"state": "unavailable", "reason": WORKER_STOPPED})
    assert r.transport.bodies == [] and r.encoded == []  # the model was not asked and no picture was prepared
    counters = r.service.summary()["counters"]
    assert counters == {"refused_unavailable": 3} and r.service.summary()["state"] == "unavailable"
    assert "restart" in WORKER_STOPPED and "monitoring" in WORKER_STOPPED and "busy" not in WORKER_STOPPED


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")  # the thread is ended on purpose
def test_a_question_accepted_before_the_worker_stopped_ends_with_that_reason_and_is_never_left_pending(rig) -> None:
    block = threading.Event()

    def dies_later(job: AnalysisJob, image: Any) -> WorkerOutcome:
        block.wait(10.0)
        raise SystemExit

    r = rig(completion("unused"), scene_job=dies_later)
    r.frame()
    r.analyzer.submit(_scene_job_for(r, JobPurpose.PERIODIC))  # the scene job runs; the question waits behind it
    _until(lambda: r.analyzer.busy())
    code, accepted = r.service.ask(ChatQuestion("Anyone there?"))
    assert code == 202 and r.service.poll(accepted["job"])[1]["state"] == "waiting"
    block.set()
    worker_gone(r)
    code, document = r.service.poll(accepted["job"])  # at the next look, not after a wait limit
    assert code == 200 and (document["state"], document["reason"]) == ("error", WORKER_STOPPED), document
    assert "answer" not in document and r.transport.bodies == []
    assert r.service.summary()["counters"]["worker_stopped"] == 1
    code, again = r.service.ask(ChatQuestion("And now?"))
    assert (code, again["state"], again["reason"]) == (503, "unavailable", WORKER_STOPPED)  # not "another question"


def test_a_worker_that_was_stopped_on_purpose_is_not_called_lost(rig) -> None:
    r = rig(completion("unused"))
    r.frame()
    assert r.analyzer.alive()
    assert r.analyzer.stop(5.0)
    assert not r.analyzer.alive() and not r.analyzer.lost()  # stopped: the runtime is shutting down, and says so itself
    assert r.service.worker_lost is False and r.service.availability()["reason"] != WORKER_STOPPED
    code, document = r.service.ask(ChatQuestion("Anyone there?"))
    assert code in (429, 503) and r.transport.bodies == []  # refused as before; the model is not asked


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")  # the thread is ended on purpose
def test_in_the_runtime_a_lost_scene_worker_is_said_by_scene_analysis_and_chat_and_monitoring_goes_on(tmp_path) -> None:
    fail = threading.Event()

    def scene_job(job: AnalysisJob, image: Any) -> WorkerOutcome:
        if fail.is_set():
            raise SystemExit
        return WorkerOutcome.completed(job.job_id, REPORT)

    h, analyzer = chat_runtime(tmp_path, says("A chair."), scene_job=scene_job, feature_controls=True)
    h.runtime.start()
    try:
        h.frame(image=SimpleNamespace(shape=(480, 640, 3), label="first"), persons=[])
        wait_for(lambda: analyzer.counters["delivered"] >= 1 and not analyzer.busy())
        snapshot = h.runtime.snapshot()
        assert snapshot["components"]["scene"]["problem"] is None
        fail.set()
        h.until_incident()  # a person in the zone: the incident's scene job is the one that ends the worker
        wait_for(lambda: not analyzer.alive())
        h.idle(0.2)
        chat = h.runtime.chat
        assert chat.availability() == {"state": "unavailable", "reason": WORKER_STOPPED}
        processed = h.runtime.snapshot()["frames"]["processed"]
        for _ in range(5):
            h.frame()
        snapshot = h.runtime.snapshot()
        assert snapshot["frames"]["processed"] == processed + 5  # monitoring goes on
        assert ("zone.restricted_entry", "open") in h.rows("SELECT kind, status FROM incidents")
        wait_for(lambda: len(h.notifier.sent) >= 1)  # and the incident's notification was delivered
        scene = snapshot["components"]["scene"]
        assert scene["state"] == "unavailable" and scene["problem"] == "worker_stopped"
        assert "scene analysis unavailable (worker_stopped)" in snapshot["degraded"]
        features = snapshot["features"]["items"]
        assert (features["chat"]["actual"], features["chat"]["why"]) == ("error", "scene_worker_stopped")
        assert features["chat"]["problem"] == WORKER_STOPPED
        assert (features["scene"]["actual"], features["scene"]["why"]) == ("error", "scene_worker_stopped")
    finally:
        h.runtime.shutdown()


def test_the_database_holds_nothing_a_question_could_have_written(tmp_path) -> None:
    """A guard for the tests above: the counts they compare are of every table of the incident database."""
    h, _ = chat_runtime(tmp_path, says("A chair."))
    with sqlite3.connect(tmp_path / "sentinel.db") as connection:
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"incidents", "outbox"} <= names and set(table_counts(h)) == {n for n in names if not n.startswith("sqlite_")}
