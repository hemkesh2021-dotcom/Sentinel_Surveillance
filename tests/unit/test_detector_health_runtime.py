"""Beta.2 S11, end to end: video stays fresh while person detection cannot report.

The real runtime loop (``test_demo_runtime.Harness``: a fake clock, a fake capture and a fake tracker backend that
raises on the frames a test says) writes to a temporary database, and the dashboard's own reads
(``StatusServer.status`` and ``StatusServer.incident``, the status first and then the database) say what an operator
is shown. No camera, model, network or notification provider.

Frames arrive ten a second (0.1 s is exact on the fake clock, so measured times are exact). The policy is the
configuration's own: a period opens after 10 s without a usable result (``freshness.offline_after_s``), and ends
after 120 s of reports without a failure (``incidents.merge_window_s``).
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from sentinel.incidents.health import case_lines  # noqa: E402
from sentinel.rules.detector_health import DetectorHealthObservation  # noqa: E402
from sentinel.status_page import (  # noqa: E402
    RunRecords,
    StatusServer,
    incident_regions,
    read_earlier,
    read_store,
    status_regions,
)
from test_demo_runtime import DOORWAY, Harness, labelled, make_config, standing, wait_for  # noqa: E402

FPS = 10
BROKEN = RuntimeError("CUDA error: an illegal memory access")
HEALTH = "health.detector"
ZONE = "zone.restricted_entry"
TITLE = "Person detection could not report on arriving video"
IN_DOORWAY = standing(0.45, 0.935)


def text_of(markup: str) -> str:
    """The text a page shows, on one line (a tag is a space; none before punctuation)."""
    return re.sub(r" ([.,;:])", r"\1", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split()))


class Run:
    """One run of the real loop, with the dashboard's reads beside it."""

    def __init__(self, folder: Path, **options: Any) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.h = Harness(folder, **{"config": make_config(zones=[DOORWAY]), **options})
        self.server = StatusServer(0, self.h.runtime.snapshot, self.h.db.path, now=self.h.clock.utc_now)

    def frames(self, seconds: float, persons: Any = ()) -> None:
        """``seconds`` of frames: nobody in view, the given people, or (an exception) a detector that fails on each."""
        for _ in range(round(seconds * FPS)):
            self.h.frame(persons if isinstance(persons, Exception) else list(persons), dt=1 / FPS)

    def status(self) -> dict[str, Any]:
        return self.server.status()

    def detector(self) -> dict[str, Any]:
        return self.status()["components"]["detector"]

    def cases(self, kind: str = HEALTH) -> list[dict[str, Any]]:
        return [case for case in self.status()["incidents"]["recent"] if case["kind"] == kind]

    def overview(self) -> str:
        """The dashboard's incident list, as the text an operator reads."""
        return text_of(status_regions(self.status())["incidents"]).split(" Waiting to be recorded")[0]

    def health_panel(self) -> str:
        return text_of(status_regions(self.status())["health"]).split(" Last report from the runtime")[0]

    def case_page(self, incident_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        detail = self.server.incident(incident_id)
        return detail, {name: text_of(markup) for name, markup in incident_regions(detail).items()}

    def evidence(self, kind: str = HEALTH) -> list[tuple]:
        return self.h.rows(f"SELECT phase, reason FROM incident_evidence WHERE kind = '{kind}' ORDER BY evidence_seq")

    def entered(self, kind: str = ZONE) -> int:
        return sum(1 for phase, _ in self.evidence(kind) if phase == "entered")

    def count(self, table: str) -> int:
        return self.h.rows(f"SELECT count(*) FROM {table}")[0][0]

    def close(self) -> None:
        self.server._httpd.server_close()
        self.h.db.close()


@pytest.fixture
def start(tmp_path: Path):
    made: list[Run] = []

    def _start(name: str = "run", **options: Any) -> Run:
        made.append(Run(tmp_path / name, **options))
        return made[-1]

    yield _start
    for run in made:
        run.close()


# ---------------------------------------------------------------- one incident for the period, with what was measured


def test_fresh_video_with_a_failing_detector_is_one_health_incident_with_its_measured_interval(start) -> None:
    """5 s healthy, 60 s in which the detector raises on every frame while video stays fresh, then healthy again.
    Nothing is recorded during the first 10 s (the grace). Then one incident opens, kept on the device; the failures
    that follow and the recovery add no other. It ends only once detection has reported for 120 s without a failure,
    and then states the measured interval: 60.0 s, 600 frames, from 06:00:05.100 to 06:01:05.000."""
    run = start()
    run.frames(5)
    run.frames(3, BROKEN)
    live = run.status()["live"]
    assert (live["video"], live["occupancy"], live["occupancy_reason"]) == (
        "fresh", "unknown", "person detector unavailable")  # never "empty" without a working detector
    assert run.cases() == [] and run.count("incidents") == 0  # 3 s: within the grace
    health = run.detector()["health"]
    assert health == {**health, "state": "failing", "incident": False, "frames": 30, "unreported_ms": 2900,
                      "since_utc": "2026-10-04T06:00:05.100000Z", "asked_utc": "2026-10-04T06:00:08.000000Z"}
    assert "Not an incident yet: one is recorded once that time reaches 10.0 s." in run.health_panel()
    run.frames(7, BROKEN)  # 10.0 s since the first failed frame: not yet 10 s without a result (9.9 s measured)
    assert run.cases() == []
    run.frames(0.1, BROKEN)
    [case] = run.cases()
    assert (case["title"], case["severity"], case["status"], case["zone_id"]) == (TITLE, "warning", "open", None)
    assert case["health"] == {**case["health"], "state": "failing", "unreported_ms": 10_000, "frames": 101,
                              "stretches": 1, "at_least": False}
    run.frames(49.9, BROKEN)  # the rest of the 60 s
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "failing", "unreported_ms": 59_900, "frames": 600}
    assert ("Person detection could not report on the newest frame it was asked about (06:01:05.000 UTC, at the last "
            "report): 59.9 s without a usable result (600 frames in 1 stretch) so far, from 06:00:05.100 UTC."
            ) in run.overview()
    assert "It has reached 10.0 s and is recorded as a health incident (see Incidents)." in run.health_panel()
    run.frames(30)  # reporting again, for 30 s: not yet stable
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "recovering", "unreported_ms": 60_000, "frames": 600,
                              "reporting_ms": 29_900}
    assert ("It was reporting again at the last report (06:01:35.000 UTC), without a failure for 29.9 s of arriving "
            "video so far; the period ends once that reaches 2 min 00 s.") in run.overview()
    assert [phase for phase, _ in run.evidence()] == ["entered"]  # still its opening observation only
    run.frames(89.9)
    assert run.cases()[0]["health"]["state"] == "recovering"  # 119.9 s of reports
    run.frames(0.2)
    [case] = run.cases()
    assert case["health"] == {
        "state": "ended", "since_utc": "2026-10-04T06:00:05.100000Z", "last_failed_utc": "2026-10-04T06:01:05.000000Z",
        "unreported_ms": 60_000, "at_least": False, "stretches": 1, "frames": 600,
        "opened_utc": "2026-10-04T06:00:15.100000Z", "reported_since_utc": "2026-10-04T06:01:05.100000Z",
        "ended_utc": "2026-10-04T06:03:05.100000Z", "reporting_ms": None, "asked_utc": None, "grace_ms": 10_000,
        "recovery_ms": 120_000, "problem": "backend_error (RuntimeError)"}
    assert [phase for phase, _ in run.evidence()] == ["entered", "ended"]
    assert run.count("incidents") == 1 and run.count("observations") == 2
    run.frames(60)  # and nothing more afterwards
    assert run.count("incidents") == 1 and run.count("observations") == 2
    # kept on the device: no alert was queued for the configured channel, and the pages say so
    assert run.count("outbox") == 0
    assert run.h.rows("SELECT notifiable_severity, status FROM incidents") == [(None, "open")]
    # in plain words, on the overview and on the case's page
    overview = run.overview()
    assert TITLE in overview
    assert ("Person detection could not report: 60.0 s without a usable result (600 frames in 1 stretch); the first "
            "frame without one at 06:00:05.100 UTC, the latest at 06:01:05.000 UTC.") in overview
    assert ("It reported without a failure from 06:01:05.100 UTC, and the period ended at 06:03:05.100 UTC, once it "
            "had done so for 2 min 00 s of arriving video.") in overview
    assert "What happened in the picture during that time is not known: occupancy was unknown, not empty." in overview
    assert "incident opened 06:00:15.100 UTC" in overview and "first 06:00:15" not in overview  # one "first" only
    detail, page = run.case_page(case["incident_id"])
    assert detail["health"] == case["health"]
    assert "60.0 s without a usable result (600 frames in 1 stretch)" in page["summary"]
    assert "a record of this device's own health, not a detection" in page["summary"]
    assert "These times are settings, not thresholds measured on this device." in page["summary"]
    assert "a record of this device's own health, not a detection" in page["delivery"]
    assert "no detector confirmed it" not in " ".join(page.values())  # the advisory's wording does not fit this case
    assert "illegal memory" not in json.dumps(run.status()) + json.dumps(detail)  # never an exception's text


def test_a_quiet_minute_and_a_minute_without_detection_leave_different_records(start) -> None:
    """The same 215 s twice, nobody in view: once the detector works throughout, once it cannot report for the minute
    in the middle. Afterwards both runs say "nobody detected on fresh video" and nothing is degraded; only the second
    holds a record of the minute in which nobody could have been detected."""
    quiet, outage = start("quiet"), start("outage")
    quiet.frames(215)
    outage.frames(5)
    outage.frames(60, BROKEN)
    outage.frames(150)
    for run in (quiet, outage):
        live = run.status()["live"]
        assert (live["occupancy"], live["occupancy_reason"]) == ("empty", "nobody detected on fresh video")
        assert run.status()["degraded"] == [] and run.detector()["state"] == "available"
    assert quiet.count("incidents") == 0 and "health" not in quiet.detector()
    assert "No incidents recorded." in quiet.overview()
    [case] = outage.cases()
    assert (case["health"]["state"], case["health"]["unreported_ms"]) == ("ended", 60_000)
    assert (case["first_observed_utc"], case["health"]["since_utc"]) == (
        "2026-10-04T06:00:15.100000Z", "2026-10-04T06:00:05.100000Z")
    assert outage.detector()["health"] == {
        **outage.detector()["health"], "state": "reporting", "incident": False, "periods": 1}
    assert ("1 period without usable detection in this run reached 10.0 s within 2 min 00 s, the threshold for a "
            "health incident.") in outage.health_panel()
    # the same distinction survives without the runtime: the stored record alone says the period ended
    stored = read_store(outage.h.db.path)["incidents"]["recent"]
    assert [(c["kind"], c["health"]["state"]) for c in stored] == [(HEALTH, "ended")]


def test_repeated_failures_and_brief_recoveries_are_one_incident(start) -> None:
    """Failing 20 s, reporting 30 s, failing 20 s, reporting 60 s, failing 5 s, then healthy: every recovery is
    shorter than the 120 s that end a period, so all of it is one incident with one opening and one end, and its
    measured time is the three stretches' sum."""
    run = start()
    run.frames(5)
    for failing, reporting in ((20, 30), (20, 60), (5, 119.9)):
        run.frames(failing, BROKEN)
        assert len(run.cases()) == 1 and run.cases()[0]["health"]["state"] == "failing"
        run.frames(reporting)
        assert len(run.cases()) == 1 and run.cases()[0]["health"]["state"] == "recovering"
    assert [phase for phase, _ in run.evidence()] == ["entered"]
    assert "It was reporting again at the last report" in run.overview()
    assert "the period ends once that reaches 2 min 00 s" in run.overview()
    run.frames(0.2)
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "ended", "unreported_ms": 45_000, "frames": 450,
                              "stretches": 3}
    assert [phase for phase, _ in run.evidence()] == ["entered", "ended"]
    assert run.count("incidents") == 1 and run.count("observations") == 2 and run.count("outbox") == 0
    assert "45.0 s without a usable result (450 frames in 3 stretches)" in run.overview()
    assert run.h.runtime.snapshot()["records"] == {"record_created": 1, "record_ended_noted": 1}


def test_short_failures_that_add_up_to_the_grace_open_the_incident(start) -> None:
    """A detector that fails for 3 s in every 8 s never fails for 10 s in a row. The measured time without a usable
    result adds up over the bursts (no recovery lasts the 120 s that would end the period), and the incident opens in
    the fourth burst, when the sum reaches 10 s."""
    run = start()
    run.frames(5)
    for _ in range(3):
        run.frames(3, BROKEN)
        run.frames(5)
    assert run.cases() == [] and run.detector()["health"]["unreported_ms"] == 9000
    run.frames(1, BROKEN)
    assert run.cases() == []  # 9.0 s and 0.9 s
    run.frames(0.1, BROKEN)
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "failing", "unreported_ms": 10_000, "frames": 101,
                              "stretches": 4}


def test_a_detector_whose_failing_calls_take_seconds_is_one_incident_while_the_camera_keeps_delivering(start) -> None:
    """Each call to the detector raises after 3 s, while the camera keeps delivering ten frames a second (the slot
    replaces those the busy loop cannot take). The frames the detector is asked about are 3 s apart, but frames kept
    arriving in between: that time is the detector's, not the camera's. The incident opens on the fifth failed frame
    (12.0 s), and the period states the minute in which detection could not report (review B1)."""
    run = start()
    run.frames(5)

    def slow_failure(image: Any) -> list:
        for _ in range(30):  # what the camera delivers while the call runs
            run.h.capture.publish(1 / FPS)
        raise BROKEN

    run.h.backend.track = slow_failure  # type: ignore[method-assign]
    run.h.capture.publish(1 / FPS)  # 06:00:05.100: the first frame it is asked about
    for _ in range(4):
        run.h.runtime.step(timeout_s=0)
    assert run.cases() == [] and run.detector()["health"]["unreported_ms"] == 9000  # 4 failed frames, 3 s apart
    run.h.runtime.step(timeout_s=0)
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "failing", "unreported_ms": 12_000, "frames": 5,
                              "stretches": 1}
    for _ in range(15):
        run.h.runtime.step(timeout_s=0)
    frames = run.status()["frames"]
    assert (frames["taken"], frames["failed"], frames["replaced"]) == (70, 20, 580)  # the camera kept delivering
    assert ("Person detection could not report on the newest frame it was asked about (06:01:02.100 UTC, at the last "
            "report): 57.0 s without a usable result (20 frames in 1 stretch) so far, from 06:00:05.100 UTC. It has "
            "reached 10.0 s and is recorded as a health incident (see Incidents).") in run.health_panel()
    del run.h.backend.track  # detection works again, on the next frame it is asked about (06:01:05.200)
    run.frames(120)
    assert run.cases()[0]["health"]["state"] == "recovering"
    run.frames(0.1)
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "ended", "unreported_ms": 60_100, "frames": 20,
                              "stretches": 1, "reported_since_utc": "2026-10-04T06:01:05.200000Z"}
    assert [phase for phase, _ in run.evidence()] == ["entered", "ended"] and run.count("incidents") == 1


def test_single_failed_frames_minutes_apart_never_add_up_to_an_incident(start) -> None:
    """Two frames a second, and one frame in every 110 s gets no usable result (0.5 s until the next result), for
    40 minutes: detection works 99.5 % of the time. Failures count towards the 10 s grace only within the latest
    2 min (the recovery time), so these never add up to an incident. Each stays in the local counters, and once it is
    older than 2 min the status counts it as a brief failure (review B3)."""
    run = start()

    def two_a_second(seconds: float, persons: Any = ()) -> None:
        for _ in range(round(seconds * 2)):
            run.h.frame(persons if isinstance(persons, Exception) else list(persons), dt=0.5)

    two_a_second(5)
    for _ in range(22):
        two_a_second(0.5, BROKEN)
        two_a_second(109.5)
    assert run.cases() == [] and run.count("incidents") == 0 and run.count("observations") == 0
    status = run.status()
    assert status["frames"]["failed"] == 22 and status["degraded"] == []
    health = status["components"]["detector"]["health"]
    assert health == {**health, "state": "recovering", "incident": False, "periods": 0, "unreported_ms": 500,
                      "frames": 1, "stretches": 1, "reporting_ms": 109_000,
                      "brief": {"count": 21, "frames": 21, "last_utc": "2026-10-04T06:36:45.500000Z"}}
    panel = run.health_panel()
    assert ("Not an incident: it stays a brief failure unless the time without a usable result reaches 10.0 s within "
            "2 min 00 s.") in panel
    assert ("21 brief failures of person detection in this run (21 frames without a usable result), the latest "
            "failure at 06:36:45.500 UTC: under 10.0 s within 2 min 00 s, so counted here and not recorded as an "
            "incident.") in panel
    assert "No incidents recorded." in run.overview()


def test_a_second_period_after_a_stable_recovery_is_a_second_incident(start) -> None:
    """Detection fails for 20 s, recovers for longer than 120 s, and fails again for 20 s: two problems, two incidents,
    the second linked to the first, each with its own grace and its own measured time."""
    run = start()
    run.frames(5)
    run.frames(20, BROKEN)
    run.frames(125)
    run.frames(8, BROKEN)
    assert len(run.cases()) == 1  # the new failure has its own grace
    run.frames(12, BROKEN)
    run.frames(1)
    later, earlier = run.cases()  # the latest first
    assert (earlier["health"]["state"], earlier["health"]["unreported_ms"]) == ("ended", 20_000)
    assert (later["health"]["state"], later["health"]["unreported_ms"]) == ("recovering", 20_000)
    assert run.h.rows("SELECT linked_incident_id FROM incidents ORDER BY rowid") == [
        (None,), (earlier["incident_id"],)]
    assert run.detector()["health"]["periods"] == 2


# ---------------------------------------------------------------- after the recovery: one new entry


@pytest.mark.parametrize("arrives", ["after_the_period_ended", "when_detection_returns", "before_the_failure"])
def test_after_a_detector_failure_a_person_in_the_zone_is_exactly_one_new_entry(start, arrives: str) -> None:
    """Detection fails for 30 s and recovers. A person standing in the doorway afterwards is one new qualifying entry,
    recorded once: when they walk in after the health period ended, when they are standing there as detection
    returns, and when they were already there before it failed (their earlier entry stays, with its departure not
    observed; the tracker cannot say they are the same person)."""
    run = start()
    before = 0
    if arrives == "before_the_failure":
        run.frames(5, IN_DOORWAY)
        before = 1
        assert run.entered() == 1
    else:
        run.frames(5)
    run.frames(30, BROKEN)  # nobody can be detected: whoever is there is not measured
    assert run.entered() == before
    if arrives == "after_the_period_ended":
        run.frames(125)
        assert run.cases()[0]["health"]["state"] == "ended"
    run.frames(5, IN_DOORWAY)
    assert run.entered() == before + 1  # one new entry: not none from the tracker's state, not two
    run.frames(5, IN_DOORWAY)  # and standing on adds none
    assert run.entered() == before + 1
    [zone_case] = run.cases(ZONE)
    assert zone_case["entries"]["episodes"] == before + 1
    assert zone_case["entries"]["shown"][-1]["state"] == "present"
    assert run.count("outbox") == 1  # the zone's one alert; none for the health incident, none for a repeat
    if arrives == "before_the_failure":  # the earlier entry: its departure was not measured, and the case asks
        assert [(e["state"], e["cause"]) for e in zone_case["entries"]["shown"]] == [
            ("departure_unknown", "track_lost"), ("present", None)]
        assert zone_case["entries"]["review"]["question"] == "departure_unknown"


def test_the_entry_after_a_stable_recovery_comes_with_the_ended_health_incident(start) -> None:
    """The same walk-in after the period ended, with the health record beside it: the health incident has ended with
    its 30.0 s, and the new entry is a separate case of its own kind, alerted once."""
    run = start()
    run.frames(5)
    run.frames(30, BROKEN)
    run.frames(125)
    [health] = run.cases()
    assert (health["health"]["state"], health["health"]["unreported_ms"]) == ("ended", 30_000)
    run.frames(5, IN_DOORWAY)
    [zone_case] = run.cases(ZONE)
    assert zone_case["entries"]["episodes"] == 1 and len(run.cases()) == 1
    assert run.count("incidents") == 2 and run.count("outbox") == 1
    assert run.h.rows("SELECT kind, phase FROM incident_evidence ORDER BY evidence_seq") == [
        (HEALTH, "entered"), (HEALTH, "ended"), (ZONE, "entered")]


# ---------------------------------------------------------------- the control: a brief glitch


def test_a_brief_glitch_opens_no_incident_and_is_counted(start) -> None:
    """One failed frame, and five seconds later 3 s of failures: 3.0 s without a usable result, under the 10 s grace.
    No incident is recorded at any moment. The failures stay in the local counters, and once each is more than 120 s
    old the status counts it as a brief failure: two of them, 31 frames."""
    run = start()
    run.frames(5)
    run.frames(0.1, BROKEN)
    status = run.status()
    health = status["components"]["detector"]["health"]
    assert health == {**health, "state": "failing", "incident": False, "frames": 1, "unreported_ms": 0}
    assert status["frames"]["failed"] == 1 and status["live"]["occupancy"] == "unknown"
    run.frames(5)
    health = run.detector()["health"]
    assert health == {**health, "state": "recovering", "incident": False, "frames": 1, "unreported_ms": 100,
                      "reporting_ms": 4900}
    assert "Not an incident: it stays a brief failure unless" in run.health_panel()
    run.frames(3, BROKEN)
    assert run.cases() == [] and run.detector()["health"]["unreported_ms"] == 3000
    run.frames(119.9)
    assert run.detector()["health"]["state"] == "recovering"
    run.frames(30)
    status = run.status()
    assert run.count("incidents") == 0 and run.count("observations") == 0 and status["incidents"]["recent"] == []
    assert status["frames"]["failed"] == 31
    detector = status["components"]["detector"]
    assert detector["counters"] == {**detector["counters"], "failed": 31, "failed_backend_error": 31}
    assert detector["health"] == {
        "state": "reporting", "incident": False, "since_utc": None, "last_failed_utc": None, "unreported_ms": None,
        "stretches": 0, "frames": 0, "reporting_ms": None, "asked_utc": "2026-10-04T06:02:43.000000Z",
        "periods": 0,
        "brief": {"count": 2, "frames": 31, "last_utc": "2026-10-04T06:00:13.100000Z"},
        "policy": {"grace_s": 10.0, "brief_s": 2.0, "recovery_s": 120.0}}
    assert ("2 brief failures of person detection in this run (31 frames without a usable result), the latest "
            "failure at 06:00:13.100 UTC: under 10.0 s within 2 min 00 s, so counted here and not recorded as an "
            "incident.") in run.health_panel()
    assert status["degraded"] == [] and "No incidents recorded." in run.overview()


def test_video_that_stops_is_not_a_detector_failure(start) -> None:
    """No frame arrives for a minute while the detector is healthy: the camera's condition, not the detector's, so
    there is no detector-health record. And a stall in the middle of failures adds only the 2 s in which the newest
    frame was still fresh: 4 s of failures, 30 s without frames, 3 s of failures are 3.9 s, 2.0 s and 2.9 s without a
    usable result (8.8 s, in two stretches), under the grace."""
    run = start("stall")
    run.frames(5)
    run.h.idle(60)
    run.frames(5)
    assert run.count("incidents") == 0 and "health" not in run.detector()
    run = start("stall-while-failing")
    run.frames(5)
    run.frames(4, BROKEN)
    run.h.idle(30)
    run.frames(3, BROKEN)
    assert run.cases() == []
    health = run.detector()["health"]
    assert health == {**health, "state": "failing", "incident": False, "frames": 70, "stretches": 2,
                      "unreported_ms": 8800}


def test_a_camera_that_stalls_now_and_then_does_not_keep_a_recovered_detector_s_period_open(start) -> None:
    """20 s without detection open the incident. Then detection works on every frame, but the camera delivers nothing
    for 2.5 s once a minute. A stall is not a failure of detection, so it does not restart the recovery; of each one,
    only the 2.0 s in which the latest frame was still fresh count as reporting time. The period ends once detection
    has reported for 120 s of arriving video, two stalls later, and its measured time is the 20 s of failures alone
    (review B2)."""
    run = start()
    run.frames(5)
    run.frames(20, BROKEN)
    for _ in range(2):
        run.frames(57.5)
        run.h.idle(2.5)
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "recovering", "reporting_ms": 116_800}
    assert ("It was reporting again at the last report (06:02:22.500 UTC), without a failure for 116.8 s of arriving "
            "video so far; the period ends once that reaches 2 min 00 s.") in run.overview()
    run.frames(1.1)
    assert run.cases()[0]["health"]["state"] == "recovering"
    run.frames(0.2)
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "ended", "unreported_ms": 20_000, "stretches": 1,
                              "frames": 200, "reported_since_utc": "2026-10-04T06:00:25.100000Z",
                              "ended_utc": "2026-10-04T06:02:26.300000Z"}
    assert [phase for phase, _ in run.evidence()] == ["entered", "ended"]
    assert ("It reported without a failure from 06:00:25.100 UTC, and the period ended at 06:02:26.300 UTC, once it "
            "had done so for 2 min 00 s of arriving video.") in run.overview()


# ---------------------------------------------------------------- nearby paths


def test_with_snapshots_a_health_incident_keeps_the_picture_of_the_frame_its_period_opened_on(start) -> None:
    """With snapshots on, the case keeps the picture the camera delivered on the frame at which the measured time
    without a usable result reached the grace (frame 150: 10.0 s after the first failed frame, 50), never a later one:
    the video that arrived while nobody could be detected."""
    run = start(snapshots=True)
    run.h.writer.start()  # type: ignore[union-attr]
    try:
        for n in range(50):
            run.h.frame([], dt=1 / FPS, image=labelled(n))
        for n in range(50, 160):
            run.h.frame(BROKEN, dt=1 / FPS, image=labelled(n))
        wait_for(lambda: run.h.rows("SELECT count(*) FROM incident_snapshots") == [(1,)])
    finally:
        assert run.h.writer.stop(5.0)  # type: ignore[union-attr]
    [(state, seq, name)] = run.h.rows("SELECT state, frame_seq, file_name FROM incident_snapshots")
    [(payload,)] = run.h.rows("SELECT payload FROM incident_evidence WHERE phase = 'entered'")
    opened = DetectorHealthObservation.model_validate_json(payload)
    assert (state, seq, opened.observed_source.frame_seq, opened.first_source.frame_seq) == ("saved", 150, 150, 50)
    assert b"<frame-150>" in (run.folder / "snapshots" / name).read_bytes()
    assert run.status()["components"]["snapshots"]["pinned_frames"] == 0  # its image was released once saved


@pytest.mark.parametrize("flaky", [{"before": 3}, {"after": 1}])
def test_a_health_observation_that_cannot_be_written_is_retried_and_recorded_once(start, flaky: dict) -> None:
    """The database refuses the write of the opening observation (three times), or commits it and loses the return:
    the observation waits in order and is retried, and the store ends with one incident and one opening row."""
    run = start(flaky=flaky)
    run.frames(5)
    run.frames(20, BROKEN)
    assert run.count("incidents") == 1 and run.count("observations") == 1
    run.frames(125)
    assert [phase for phase, _ in run.evidence()] == ["entered", "ended"]
    assert run.count("incidents") == 1 and run.count("observations") == 2
    assert run.status()["components"]["incidents"]["pending_signals"] == 0


def test_an_end_that_is_still_waiting_to_be_recorded_is_not_an_unrecorded_end(start) -> None:
    """The period ends while the database refuses writes: the rule no longer follows it and its end is not stored
    yet. The overview says that no end is recorded yet (the runtime says an observation is waiting), never that the
    end was lost; once it is recorded the case has ended."""
    run = start(flaky={"before": 0})
    run.frames(5)
    run.frames(20, BROKEN)
    run.frames(119)
    run.h.incidents.before = 10_000  # every write fails from here
    run.frames(2)
    assert run.status()["components"]["incidents"]["pending_signals"] == 1
    [case] = run.cases()
    assert case["health"]["state"] == "no_end_yet" and "No end is recorded yet." in run.overview()
    run.h.incidents.before = 0
    run.h.idle(2.0)
    assert run.cases()[0]["health"]["state"] == "ended"


def test_the_health_panel_calls_a_health_incident_recorded_only_once_it_is(start) -> None:
    """The grace is reached while the database refuses every write. The panel says that the period makes a health
    incident and that no record of it is among the incidents read, never that one was recorded or opened (the write
    may still fail for good). Once the waiting observation is written, it says the incident is recorded."""
    run = start(flaky={"before": 0})
    run.frames(5)
    run.frames(9, BROKEN)
    run.h.incidents.before = 10_000  # every write fails from here
    run.frames(3, BROKEN)
    assert run.status()["components"]["incidents"]["pending_signals"] == 1 and run.cases() == []
    panel = run.health_panel()
    assert ("It has reached 10.0 s, which makes it a health incident, but no record of it is among the incidents read "
            "here (it may still be waiting to be written).") in panel
    assert "recorded as a health incident" not in panel and "opened a health incident" not in panel
    assert "No incidents recorded." in run.overview()
    run.h.incidents.before = 0
    run.h.idle(2.0)  # the waiting observation is retried
    run.frames(0.1, BROKEN)
    assert [case["health"]["state"] for case in run.cases()] == ["failing"]
    assert "It has reached 10.0 s and is recorded as a health incident (see Incidents)." in run.health_panel()


def test_a_run_that_stops_while_detection_fails_records_what_was_measured_up_to_the_stop(start) -> None:
    """Detection fails for 90 s and the run is stopped (the likely way such a period ends: an operator restarts it).
    The record does not stay at the 10.0 s of its opening: the stop adds what was measured, 89.9 s over 900 frames,
    and says that no recovery was observed. A read without the runtime (a later start, or the earlier-runs list)
    shows the same."""
    run = start()
    run.frames(5)
    run.frames(90, BROKEN)
    run.h.runtime.shutdown()
    assert [phase for phase, _ in run.evidence()] == ["entered", "ended"]
    assert run.evidence()[1][1].startswith("the run stopped while person detection could not report")
    [case] = run.cases()
    assert case["health"] == {**case["health"], "state": "run_stopped", "unreported_ms": 89_900, "frames": 900,
                              "at_least": True, "ended_utc": "2026-10-04T06:01:35.000000Z",
                              "reported_since_utc": None}
    assert ("Person detection could not report: at least 89.9 s without a usable result (900 frames in 1 stretch); "
            "the first frame without one at 06:00:05.100 UTC, the latest at 06:01:35.000 UTC.") in run.overview()
    assert ("The run stopped while detection still could not report; its latest frame was at 06:01:35.000 UTC, so "
            "how long the period lasted is not known.") in run.overview()
    assert run.count("outbox") == 0
    [stored] = read_store(run.h.db.path)["incidents"]["recent"]
    assert stored["health"] == case["health"]


def test_after_a_restart_the_earlier_runs_list_states_each_run_s_health_case_from_its_record(tmp_path: Path) -> None:
    """Two earlier runs of the launcher, each with its own database: one was stopped while detection failed (its
    case says what was measured up to the stop), the other ended without its stop being recorded (its case says
    that its end is not recorded, never that it is still failing)."""
    root = tmp_path / "observe"
    for name, stopped in (("obs-20261004T060000Z", True), ("obs-20261004T061000Z", False)):
        run = Run(root / name / "db")
        run.frames(5)
        run.frames(90, BROKEN)
        if stopped:
            run.h.runtime.shutdown()
        run.close()
    earlier = read_earlier(RunRecords(root=root, current="obs-20261004T070000Z", data="db", database="sentinel.db"))
    states = {case["run"]: (case["health"]["state"], case["health"]["unreported_ms"], case["health"]["at_least"])
              for case in earlier["recent"]}
    assert states == {"obs-20261004T060000Z": ("run_stopped", 89_900, True),
                      "obs-20261004T061000Z": ("end_not_recorded", 10_000, True)}
    lost = next(case for case in earlier["recent"] if case["run"] == "obs-20261004T061000Z")
    assert "Its end is not recorded" in " ".join(case_lines(lost["health"]))


def test_a_run_that_stops_during_a_brief_failure_records_nothing(start) -> None:
    """The run stops 3 s into a failure, inside the grace: no incident, and nothing is recorded at the stop."""
    run = start()
    run.frames(5)
    run.frames(3, BROKEN)
    result = run.h.runtime.shutdown()
    assert result["signals_not_recorded"] == 0
    assert run.count("incidents") == 0 and run.count("observations") == 0


def test_the_status_documents_of_a_failing_detector_fit_the_strict_evidence_profile(start, tmp_path: Path) -> None:
    """The launcher's status samples are checked against a strict vocabulary: every new field is in it, with exactly
    the labels this build writes, in each state a period passes through, the run's stop included."""
    runner = str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence
    from sentinel.incidents import health as detector_health
    from sentinel.rules.detector_health import VIEW_STATES

    assert face_evidence.DETECTOR_HEALTH_STATES.values == frozenset(VIEW_STATES)
    assert face_evidence.HEALTH_CASE_STATES.values == frozenset(detector_health.STATES)
    run = start()
    samples = []
    for seconds, persons in ((5, ()), (3, BROKEN), (20, BROKEN), (30, ()), (125, ()), (4, BROKEN), (130, ()),
                             (15, BROKEN)):
        run.frames(seconds, persons)
        samples.append(run.status())
    run.h.runtime.shutdown()
    samples.append(run.status())
    assert [s["components"]["detector"].get("health", {}).get("state") for s in samples] == [
        None, "failing", "failing", "recovering", "reporting", "failing", "reporting", "failing", "failing"]
    assert [[c["health"]["state"] for c in s["incidents"]["recent"]] for s in samples] == [
        [], [], ["failing"], ["recovering"], ["ended"], ["ended"], ["ended"], ["failing", "ended"],
        ["run_stopped", "ended"]]
    for number, status in enumerate(samples):
        sample = tmp_path / f"status-n{1 + number % 2}.json"
        sample.write_text(json.dumps(status))
        assert face_evidence.read(sample, "f2").nonconforming == [], number
    assert "detector_health" not in json.dumps(samples)  # what the rule holds is read by the page, not published
