"""Beta.2 S11: the detector-health rule (rules.detector_health) and its stored case (incidents.health), in isolation.

Frames are stamped by the real FrameStamper on a fake clock, ten a second (0.1 s is exact on the fake clock, so the
measured times below are exact). The policy is the configuration's default: a period opens after 10 s without a
usable result (``freshness.offline_after_s``); a gap of more than 2 s between frames (``freshness.stale_after_s``) is
neither failing nor reporting time; a period ends after 120 s of reports without a failure
(``incidents.merge_window_s``). The end-to-end checks through the runtime loop and the dashboard are in
test_detector_health_runtime.py.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from sentinel.config import parse_config
from sentinel.contracts import PixelFormat
from sentinel.incidents import health
from sentinel.incidents.service import IncidentService, RecordOutcome
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.rules.detector_health import (
    FAILING,
    MAX_RECENT,
    RECOVERING,
    REPORTING,
    DetectorHealth,
    DetectorHealthObservation,
    DetectorHealthPolicy,
    HealthPhase,
    utc_text,
)
from sentinel.storage.database import Database

T0 = datetime(2026, 10, 4, 6, 0, tzinfo=timezone.utc)
FPS = 10
PROBLEM = "backend_error (RuntimeError)"
CONFIG = parse_config({"config_version": 1, "camera": {"id": "cam-1"}})
POLICY = DetectorHealthPolicy.from_config(CONFIG.freshness, CONFIG.incidents)


class Feed:
    """One camera's frames through the rule: each frame either got a usable result or failed."""

    def __init__(self, policy: DetectorHealthPolicy = POLICY) -> None:
        self.clock = FakeClock(utc=T0)
        self.stamper = FrameStamper("cam-1", self.clock)
        self.stamper.connect()
        self.rule = DetectorHealth(policy)
        self.last = None

    def frames(self, seconds: float, *, failing: bool = False,
               every: float = 1 / FPS) -> list[DetectorHealthObservation]:
        made = []
        for _ in range(round(seconds / every)):
            self.clock.advance(every)
            self.last = self.stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
            made += self.rule.failed(self.last, PROBLEM) if failing else self.rule.reported(self.last)
        return made

    def arrive(self, seconds: float) -> None:
        """Frames the camera delivers that the detector is not asked about (the slot replaces them while it is busy)."""
        for _ in range(round(seconds * FPS)):
            self.clock.advance(1 / FPS)
            self.stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)

    def reconnect(self, seconds: float) -> None:
        """The stream ends and a new epoch starts ``seconds`` later."""
        self.stamper.disconnect()
        self.clock.advance(seconds)
        self.stamper.connect()

    def view(self) -> dict[str, Any]:
        view = self.rule.view()
        assert view is not None
        return view


def at(seconds: float) -> str:
    """The UTC text of the frame ``seconds`` after T0 (``UTC_TEXT``)."""
    return utc_text(T0 + timedelta(milliseconds=round(seconds * 1000)))


# ---------------------------------------------------------------- the policy is the existing one


def test_the_policy_is_the_configured_freshness_and_merge_window_not_a_second_one() -> None:
    assert (POLICY.grace_ns, POLICY.brief_ns, POLICY.recovery_ns) == (10 * 10**9, 2 * 10**9, 120 * 10**9)
    tuned = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                          "freshness": {"stale_after_s": 3.0, "offline_after_s": 20.0},
                          "incidents": {"merge_window_s": 60.0}})
    policy = DetectorHealthPolicy.from_config(tuned.freshness, tuned.incidents)
    assert policy.numbers() == {"grace_s": 20.0, "brief_s": 3.0, "recovery_s": 60.0}
    assert policy.revision != POLICY.revision  # evidence says which times it was observed under
    with pytest.raises(ValueError):
        DetectorHealthPolicy(grace_ns=0, brief_ns=1, recovery_ns=1)


# ---------------------------------------------------------------- grace: one period, opened once


def test_a_detector_that_fails_every_frame_opens_one_period_when_the_measured_time_reaches_the_grace() -> None:
    feed = Feed()
    assert feed.frames(5) == [] and feed.rule.view() is None  # nothing failed yet: the status is what it was
    assert feed.frames(10, failing=True) == []  # 100 frames, 9.9 s between the first and the latest
    assert feed.view() == {**feed.view(), "state": FAILING, "incident": False, "unreported_ms": 9900, "frames": 100}
    [opened] = feed.frames(0.1, failing=True)
    assert (opened.phase, opened.ended_by, opened.unreported_ms, opened.frames, opened.stretches) == (
        HealthPhase.ENTERED, None, 10_000, 101, 1)
    assert opened.observation_id == f"{opened.episode_id}.entered" and opened.kind == "health.detector"
    assert (opened.since_utc.isoformat(), opened.observed_utc.isoformat()) == (
        "2026-10-04T06:00:05.100000+00:00", "2026-10-04T06:00:15.100000+00:00")
    assert opened.first_source.frame_seq == 50 and opened.observed_source == opened.last_source
    assert (opened.problem, opened.severity.value, opened.grace_ms, opened.recovery_ms) == (
        PROBLEM, "warning", 10_000, 120_000)
    assert opened.reason == ("person detection could not report on arriving video: 10.0 s without a usable result "
                             "(101 frames in 1 stretch), threshold 10 s within 120 s; latest problem: backend_error "
                             "(RuntimeError)")
    assert feed.frames(600, failing=True) == []  # ten more minutes of failures: still the one period
    assert feed.view() == {**feed.view(), "state": FAILING, "incident": True, "periods": 1, "frames": 6101}


def test_one_failed_frame_counts_the_time_to_the_next_result_and_opens_nothing() -> None:
    feed = Feed()
    feed.frames(5)
    assert feed.frames(0.1, failing=True) == []
    assert feed.view() == {**feed.view(), "state": FAILING, "unreported_ms": 0, "frames": 1, "reporting_ms": None}
    feed.frames(0.1)
    assert feed.view() == {**feed.view(), "state": RECOVERING, "unreported_ms": 100, "reporting_ms": 0}
    assert feed.frames(119.9) == [] and feed.view()["state"] == RECOVERING  # 119.9 s of reports
    assert feed.frames(0.1) == []  # 120 s: recovered stably, before the grace: a brief failure, never an incident
    assert feed.view() == {
        "state": REPORTING, "incident": False, "since_utc": None, "last_failed_utc": None, "unreported_ms": None,
        "stretches": 0, "frames": 0, "reporting_ms": None, "asked_utc": at(125.2), "periods": 0,
        "brief": {"count": 1, "frames": 1, "last_utc": at(5.1)},
        "policy": {"grace_s": 10.0, "brief_s": 2.0, "recovery_s": 120.0}}


def test_failures_in_bursts_add_up_and_open_the_period_on_the_failed_frame_that_reaches_the_grace() -> None:
    feed = Feed()
    feed.frames(5)
    for _ in range(3):  # 3 s without a result in every 8 s: never 10 s in a row, and no recovery lasts 120 s
        assert feed.frames(3, failing=True) == []
        assert feed.frames(5) == []
    assert feed.view() == {**feed.view(), "unreported_ms": 9000, "stretches": 3, "incident": False}
    assert feed.frames(1, failing=True) == []  # 9.0 s and 0.9 s
    [opened] = feed.frames(0.1, failing=True)
    assert (opened.unreported_ms, opened.stretches, opened.frames) == (10_000, 4, 101)


def test_a_stretch_that_ends_on_a_result_can_reach_the_grace_and_opens_the_period_on_that_frame() -> None:
    """With a 1 s grace: ten failed frames span 0.9 s; the frame that gets a result ends the stretch at 1.0 s."""
    feed = Feed(DetectorHealthPolicy(grace_ns=10**9, brief_ns=2 * 10**9, recovery_ns=120 * 10**9))
    feed.frames(5)
    assert feed.frames(1, failing=True) == []
    [opened] = feed.frames(0.1)
    assert (opened.phase, opened.unreported_ms, opened.frames) == (HealthPhase.ENTERED, 1000, 10)
    assert opened.observed_source == feed.last.key and opened.last_source.frame_seq == feed.last.frame_seq - 1
    assert feed.view() == {**feed.view(), "state": RECOVERING, "incident": True}
    assert feed.frames(119.9) == []
    [ended] = feed.frames(0.1)  # its run of reports began on the frame that opened it
    assert (ended.phase, utc_text(ended.reported_since_utc)) == (HealthPhase.ENDED, at(6.1))


# ---------------------------------------------------------------- stable recovery


def test_the_period_ends_once_only_after_reports_without_a_failure_for_the_recovery_time() -> None:
    feed = Feed()
    feed.frames(5)
    [opened] = feed.frames(20, failing=True)
    assert feed.frames(119.9) == []  # 119.8 s of reports
    assert feed.frames(0.1, failing=True) == []  # one failure: the same period, and its recovery starts again
    assert feed.view() == {**feed.view(), "state": FAILING, "stretches": 2, "frames": 201}
    assert feed.frames(119.9) == []
    [ended] = feed.frames(0.2)
    assert (ended.phase, ended.ended_by, ended.episode_id) == (HealthPhase.ENDED, "recovery", opened.episode_id)
    assert ended.observation_id == f"{opened.episode_id}.ended"
    assert (ended.unreported_ms, ended.stretches, ended.frames) == (20_100, 2, 201)  # 20.0 s and 0.1 s
    assert [utc_text(t) for t in (ended.since_utc, ended.last_utc, ended.reported_since_utc, ended.observed_utc)] == [
        at(5.1), at(145.0), at(145.1), at(265.1)]
    assert ended.reason == ("person detection reported without a failure for 120.0 s of arriving video (threshold "
                            "120 s): the period without usable detection is over; 20.1 s without a usable result (201 "
                            "frames in 2 stretches)")
    assert feed.frames(600) == []  # nothing more afterwards
    assert feed.view() == {**feed.view(), "state": REPORTING, "periods": 1, "brief": {
        "count": 0, "frames": 0, "last_utc": None}}


def test_time_without_frames_counts_only_while_the_latest_frame_is_fresh_and_never_restarts_a_recovery() -> None:
    """No frame for 30 s: the newest frame stays fresh for 2 s (``freshness.stale_after_s``), and only that much is
    failing or reporting time; the rest is the camera's. A stall ends a failing stretch, but it does not restart a
    run of reports, so a camera that stalls cannot keep a recovered detector's period open (review B2)."""
    feed = Feed()
    feed.frames(5)
    feed.frames(4, failing=True)  # 3.9 s between its first and latest frame
    feed.clock.advance(30.0)  # no frame for 30 s
    assert feed.frames(4, failing=True) == []  # 2.0 s of the stall, and another 3.9 s
    assert feed.view() == {**feed.view(), "unreported_ms": 9800, "stretches": 2, "frames": 80, "incident": False}
    [opened] = feed.frames(0.2, failing=True)
    assert (opened.unreported_ms, opened.stretches, opened.frames) == (10_000, 2, 82)
    feed.frames(100)  # 99.9 s of reports from the first of them
    feed.clock.advance(30.0)
    assert feed.frames(18.1) == []  # 2.0 s of the stall and 18.0 s more: 119.9 s
    assert feed.view() == {**feed.view(), "state": RECOVERING, "reporting_ms": 119_900}
    [ended] = feed.frames(0.1)
    assert (ended.phase, ended.reported_ms, utc_text(ended.reported_since_utc), utc_text(ended.observed_utc)) == (
        HealthPhase.ENDED, 120_000, at(43.3), at(191.4))
    assert ended.unreported_ms == 10_100  # the stall during the reports added nothing to the failures


def test_frames_that_arrive_while_the_detector_is_busy_leave_its_time_running() -> None:
    """The detector is asked about one frame in 30 (its calls take 3 s, and the frames that arrive meanwhile are
    replaced). Frames kept arriving, so the 3 s between two frames it was asked about are the detector's time, not the
    camera's: failing time while it fails, reporting time once it works again (review B1)."""
    feed = Feed()
    feed.frames(5)
    made = []
    for _ in range(5):
        feed.arrive(2.9)
        made += feed.frames(0.1, failing=True)
    [opened] = made
    assert (opened.unreported_ms, opened.frames, opened.stretches) == (12_000, 5, 1)
    assert [utc_text(t) for t in (opened.since_utc, opened.observed_utc)] == [at(8.0), at(20.0)]
    made = []
    for _ in range(41):  # a slow detector that works: 120 s of reports, 3 s apart
        feed.arrive(2.9)
        made += feed.frames(0.1)
    [ended] = made
    assert (ended.phase, ended.reported_ms, ended.unreported_ms, utc_text(ended.reported_since_utc)) == (
        HealthPhase.ENDED, 120_000, 15_000, at(23.0))


@pytest.mark.parametrize(("every", "five", "opening"), [(1.9, 7600, (7, 11_400, 1)), (2.1, 8000, (6, 10_000, 6))])
def test_a_camera_that_delivers_a_frame_every_two_seconds_or_so_has_no_cliff_at_the_freshness_limit(
        every: float, five: int, opening: tuple[int, int, int]) -> None:
    """A detector that fails on every frame of a camera delivering one frame every 1.9 s or 2.1 s. Each frame stays
    fresh for at most 2 s, so the measured time grows by 1.9 s or 2.0 s a frame and both open a period, on the seventh
    and the sixth failed frame (frames 2.1 s apart are separate stretches: video was stale between them). It was 0 ms
    for frames more than 2 s apart: review B1's cliff."""
    feed = Feed()
    feed.frames(5)
    assert feed.frames(every * 5, failing=True, every=every) == []  # five frames
    assert feed.view()["unreported_ms"] == five
    [opened] = feed.frames(every * 2, failing=True, every=every)
    assert (opened.frames, opened.unreported_ms, opened.stretches) == opening


def test_a_reconnect_is_the_camera_s_time_however_brief() -> None:
    """The stream reconnects within 0.5 s while detection fails: the time between the two epochs' frames is the
    camera's (its stream ended), so it is not failing time, and the failures are two stretches."""
    feed = Feed()
    feed.frames(5)
    feed.frames(4, failing=True)  # 3.9 s
    feed.reconnect(0.5)
    feed.frames(4, failing=True)  # another 3.9 s, in the new epoch
    assert feed.view() == {**feed.view(), "unreported_ms": 7800, "stretches": 2, "frames": 80}


def test_failures_add_up_towards_the_grace_only_within_the_latest_recovery_time() -> None:
    """One failed frame a minute, at ten frames a second, for two hours: each is 0.1 s without a usable result, and
    within any 120 s there are at most three, so they never reach the 10 s grace. Each is counted as a brief failure
    once it is more than 120 s old (review B3). Failures closer together still add up (the bursts above)."""
    feed = Feed()
    feed.frames(5)
    for _ in range(120):
        assert feed.frames(0.1, failing=True) == []
        assert feed.frames(59.9) == []
    assert feed.view() == {**feed.view(), "state": RECOVERING, "incident": False, "periods": 0, "unreported_ms": 200,
                           "stretches": 2, "frames": 2, "since_utc": at(5.1 + 60 * 118),
                           "brief": {"count": 118, "frames": 118, "last_utc": at(5.1 + 60 * 117)}}


def test_after_a_stable_recovery_the_next_failure_is_a_new_period_with_its_own_grace() -> None:
    feed = Feed()
    feed.frames(5)
    [first] = feed.frames(20, failing=True)
    [ended] = feed.frames(125)
    assert feed.frames(8, failing=True) == []  # the new failure has its own grace
    [second] = feed.frames(2.1, failing=True)
    assert ended.episode_id == first.episode_id and second.episode_id != first.episode_id
    assert (second.unreported_ms, second.frames, second.since_utc.isoformat()) == (
        10_000, 101, "2026-10-04T06:02:30.100000+00:00")
    assert feed.view()["periods"] == 2


# ---------------------------------------------------------------- the run's stop


def test_the_stop_records_an_open_period_as_measured_up_to_its_latest_frame_once() -> None:
    feed = Feed()
    feed.frames(5)
    [opened] = feed.frames(90, failing=True)
    [stopped] = feed.rule.stopped()
    assert (stopped.phase, stopped.ended_by, stopped.episode_id) == (HealthPhase.ENDED, "stop", opened.episode_id)
    assert (stopped.unreported_ms, stopped.frames, stopped.reported_since_utc) == (89_900, 900, None)
    assert stopped.observed_source == feed.last.key
    assert stopped.reason == ("the run stopped while person detection could not report: 89.9 s without a usable "
                              "result (900 frames in 1 stretch) up to its latest frame; no recovery was observed")
    assert feed.rule.stopped() == []  # once only
    view = feed.view()
    assert feed.frames(200) == [] and feed.view() == view  # nothing is decided after the stop
    assert feed.rule.held() == {"boot_id": "fake-boot-1", "decided_mono_ns": feed.clock.monotonic_ns() - 200 * 10**9,
                                "open": None}


def test_the_stop_of_a_recovering_period_says_how_long_detection_had_reported_again() -> None:
    feed = Feed()
    feed.frames(5)
    feed.frames(20, failing=True)
    feed.frames(30)
    [stopped] = feed.rule.stopped()
    assert (stopped.ended_by, stopped.reported_since_utc.isoformat(), stopped.unreported_ms) == (
        "stop", "2026-10-04T06:00:25.100000+00:00", 20_000)
    assert stopped.reason.startswith("the run stopped after person detection had reported again for 29.9 s of "
                                     "arriving video, before the 120 s without a failure that end the period")


@pytest.mark.parametrize("before", ["no_failure", "within_the_grace", "after_a_recorded_end"])
def test_the_stop_records_nothing_for_a_period_that_is_not_open(before: str) -> None:
    feed = Feed()
    feed.frames(5)
    if before == "within_the_grace":
        feed.frames(3, failing=True)
    elif before == "after_a_recorded_end":
        feed.frames(20, failing=True)
        feed.frames(125)
    assert feed.rule.stopped() == []


# ---------------------------------------------------------------- order, boots, bounds


def test_an_older_frame_is_ignored_and_a_frame_of_another_boot_starts_over() -> None:
    feed = Feed()
    feed.frames(5)
    feed.frames(1, failing=True)
    older, view = feed.last, feed.view()
    feed.frames(1, failing=True)
    newest = feed.view()
    assert feed.rule.failed(older, PROBLEM) == [] and feed.rule.reported(older) == [] and feed.view() == newest
    assert newest != view
    feed.frames(8, failing=True)  # 9.9 s in this boot
    feed.clock.reboot("fake-boot-2")
    feed.stamper = FrameStamper("cam-1", feed.clock)
    feed.stamper.connect()
    assert feed.frames(9, failing=True) == []  # 8.9 s in the next: monotonic times of two boots are not added
    assert feed.view() == {**feed.view(), "unreported_ms": 8900, "frames": 90}
    assert feed.rule.held()["boot_id"] == "fake-boot-2"


def test_what_the_rule_holds_stays_the_same_size_however_long_detection_fails() -> None:
    """An open period holds sums, not its frames: 20 minutes of bursts are one period of fixed size. Before a period
    opens, the window holds at most MAX_RECENT stretches: a detector that fails on every other frame for 2 min (600
    stretches, with a grace too long to be reached) keeps that many, and merging the oldest loses none of their time."""
    feed = Feed()
    feed.frames(5)
    feed.frames(10.1, failing=True)
    for _ in range(30):  # 20 minutes of bursts and recoveries shorter than 120 s (the first continues the opening)
        feed.frames(10, failing=True)
        feed.frames(30)
    assert feed.rule._period is not None and len(feed.rule._recent) == 0
    assert feed.view() == {**feed.view(), "state": RECOVERING, "periods": 1, "stretches": 30, "frames": 3101}
    feed = Feed(DetectorHealthPolicy(grace_ns=10**12, brief_ns=2 * 10**9, recovery_ns=120 * 10**9))
    feed.frames(5)
    for _ in range(600):
        feed.frames(0.1, failing=True)
        feed.frames(0.1)
    assert len(feed.rule._recent) == MAX_RECENT
    assert feed.view() == {**feed.view(), "incident": False, "unreported_ms": 60_000, "stretches": 600, "frames": 600}
    feed.frames(120)  # all of it leaves the window: 600 brief failures
    assert len(feed.rule._recent) == 0 and feed.view()["brief"] == {**feed.view()["brief"], "count": 600, "frames": 600}


# ---------------------------------------------------------------- the stored case


class Store:
    """A temporary incident database fed by the real incident service, read back as the dashboard reads it."""

    def __init__(self, tmp_path: Path, feed: Feed) -> None:
        self.db = Database.open(tmp_path / "sentinel.db")
        self.service = IncidentService(self.db, feed.clock, incidents=CONFIG.incidents,
                                       notifications=parse_config({
                                           "config_version": 1, "camera": {"id": "cam-1"},
                                           "notifications": {"channels": ["telegram"]}}).notifications)

    def record(self, *observations: DetectorHealthObservation) -> list[RecordOutcome]:
        return [self.service.record(health.signal_from_detector_health(o)).outcome for o in observations]

    def rows(self, sql: str) -> list[tuple]:
        with self.db.read() as c:
            return c.execute(sql).fetchall()

    def case(self, **read: Any) -> dict[str, Any] | None:
        with self.db.read() as c:
            incident_id, kind, boot_id, mono = c.execute(
                "SELECT incident_id, kind, last_boot_id, last_mono_ns FROM incidents ORDER BY rowid DESC").fetchone()
            return health.case_health(c, incident_id, kind, boot_id=boot_id, last_mono_ns=mono, **read)


def test_one_period_is_one_incident_kept_on_the_device(tmp_path: Path) -> None:
    feed = Feed()
    feed.frames(5)
    [opened] = feed.frames(20, failing=True)
    [ended] = feed.frames(125)
    signal = health.signal_from_detector_health(opened)
    assert (signal.kind, signal.zone_id, signal.title, signal.notifiable) == (
        "health.detector", None, health.TITLE, False)
    store = Store(tmp_path, feed)
    assert store.record(opened, opened, ended, ended) == [
        RecordOutcome.CREATED, RecordOutcome.DUPLICATE, RecordOutcome.ENDED_NOTED, RecordOutcome.DUPLICATE]
    assert store.rows("SELECT kind, status, notifiable_severity FROM incidents") == [("health.detector", "open", None)]
    assert store.rows("SELECT count(*) FROM outbox") == [(0,)]  # kept on the device, even with a channel configured
    assert store.case() == {
        "state": health.ENDED, "since_utc": at(5.1), "last_failed_utc": at(25.0), "unreported_ms": 20_000,
        "at_least": False, "stretches": 1, "frames": 200, "opened_utc": at(15.1), "reported_since_utc": at(25.1),
        "ended_utc": at(145.1), "reporting_ms": None, "asked_utc": None, "grace_ms": 10_000, "recovery_ms": 120_000,
        "problem": PROBLEM}


def held_of(feed: Feed, **change: Any) -> dict[str, Any]:
    return {**feed.rule.held(), "unrecorded": 0, **change}


@pytest.mark.parametrize("case", ["no_runtime_facts", "finished_run", "another_start", "older_status",
                                  "followed_failing", "followed_recovering", "another_period_followed",
                                  "end_waiting", "decided_past_it"])
def test_a_stored_period_without_an_end_is_stated_from_what_the_running_rule_holds(tmp_path: Path, case: str) -> None:
    feed = Feed()
    feed.frames(5)
    [opened] = feed.frames(20, failing=True)
    if case == "followed_recovering":
        feed.frames(30)
    store = Store(tmp_path, feed)
    store.record(opened)
    later = {"another_period_followed": True, "end_waiting": True, "decided_past_it": True}.get(case, False)
    if later:  # the rule ended this period (its end not stored), and for one case follows another period
        feed.frames(125)
        if case == "another_period_followed":
            feed.frames(20, failing=True)
    read = {
        "no_runtime_facts": {},
        "finished_run": {"held": held_of(feed), "finished": True},
        "another_start": {"held": held_of(feed, boot_id="fake-boot-0")},
        "older_status": {"held": held_of(feed, decided_mono_ns=opened.observed_mono_ns - 1)},
        "followed_failing": {"held": held_of(feed)},
        "followed_recovering": {"held": held_of(feed)},
        "another_period_followed": {"held": held_of(feed)},
        "end_waiting": {"held": held_of(feed, unrecorded=1)},
        "decided_past_it": {"held": held_of(feed)},
    }[case]
    expected = {"no_runtime_facts": health.NO_END_YET, "finished_run": health.END_NOT_RECORDED,
                "another_start": health.END_NOT_RECORDED, "older_status": health.NO_END_YET,
                "followed_failing": FAILING, "followed_recovering": RECOVERING,
                "another_period_followed": health.END_NOT_RECORDED, "end_waiting": health.NO_END_YET,
                "decided_past_it": health.END_NOT_RECORDED}[case]
    view = store.case(**read)
    assert view["state"] == expected
    if expected in (FAILING, RECOVERING):  # the running rule's numbers, as of its newest frame
        assert view["at_least"] is False and view["asked_utc"] == feed.view()["asked_utc"]
        assert view["unreported_ms"] == feed.view()["unreported_ms"]
    else:  # as recorded when it opened: a lower bound
        assert (view["at_least"], view["unreported_ms"], view["asked_utc"]) == (True, 10_000, None)


def test_a_stopped_run_s_record_says_what_was_measured_and_that_no_recovery_was_observed(tmp_path: Path) -> None:
    feed = Feed()
    feed.frames(5)
    [opened] = feed.frames(90, failing=True)
    [stopped] = feed.rule.stopped()
    store = Store(tmp_path, feed)
    store.record(opened, stopped)
    for read in ({}, {"finished": True}, {"held": held_of(feed)}):  # the same, whoever reads it
        view = store.case(**read)
        assert view == {**view, "state": health.RUN_STOPPED, "unreported_ms": 89_900, "frames": 900, "at_least": True,
                        "ended_utc": at(95.0), "reported_since_utc": None}


def test_a_stored_period_this_build_cannot_read_is_unreadable_not_half_read(tmp_path: Path) -> None:
    feed = Feed()
    feed.frames(5)
    [opened] = feed.frames(20, failing=True)
    [ended] = feed.frames(125)
    store = Store(tmp_path, feed)
    store.record(opened, ended)
    with store.db.write() as c:
        c.execute("UPDATE incident_evidence SET payload = '{}' WHERE phase = 'ended'")
    assert store.case() == {"state": health.UNREADABLE}
    with store.db.read() as c:
        assert health.case_health(c, "inc-x", "zone.restricted_entry") is None  # another kind: nothing added


def test_every_state_is_worded_without_claiming_now() -> None:
    base = {"since_utc": at(5.1), "last_failed_utc": at(25.0), "unreported_ms": 20_000, "stretches": 1, "frames": 200,
            "reported_since_utc": at(25.1), "ended_utc": at(145.1), "reporting_ms": 1000, "asked_utc": at(26.1),
            "grace_ms": 10_000, "recovery_ms": 120_000, "at_least": False}
    for state in health.STATES:
        lines = health.case_lines({**base, "state": state})
        assert lines and all(" now" not in line.lower() for line in lines), state
    assert health.case_lines(None) == [] and health.detector_lines(None) == []
