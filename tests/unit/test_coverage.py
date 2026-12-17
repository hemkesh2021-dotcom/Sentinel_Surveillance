"""The runtime's coverage log (beta.2 doorway batch; the independent review of 17 December 2026, finding 4).

The log said "fresh since ..., with no interruption" while frames were missing: an interruption began only when the
published video state turned stale, two seconds after the last frame, so a gap under two seconds was never counted,
every counted gap was two seconds short, and the time between two publications was credited to the last state
however long it was (a loop that stalled for half a minute counted as half a minute of fresh video). The zone rule
ends a presence as "video stalled" after the track expiry (one second) of the same gap, so a case and the coverage
line disagreed. These tests feed the log the live states a runtime publishes, on a fake clock.
"""

from __future__ import annotations

from types import SimpleNamespace

from sentinel.coverage import GAPS_KEPT, CoverageLog
from sentinel.media.clock import FakeClock
from sentinel.media.health import VideoState

MS = 1_000_000
STALL_NS = 1_000 * MS  # the track expiry: what the zone rule calls a stall


class Feed:
    """Publishes live states to a log as a runtime does: a state with the age of the newest processed frame."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.log = CoverageLog(self.clock, STALL_NS)
        self.frame_ns: int | None = None

    def frame(self, after_ms: int = 66) -> None:
        """A frame arrives ``after_ms`` after the last publication and is processed at once."""
        self.clock.advance(ns=after_ms * MS)
        self.frame_ns = self.clock.monotonic_ns()
        self.publish(VideoState.FRESH)

    def tick(self, after_ms: int = 250, state: VideoState | None = None) -> None:
        """A step without a frame, ``after_ms`` later: the state is what the freshness rule gives the frame's age
        (fresh under 2 s, stale under 10 s, then offline), unless one is given (a disconnect)."""
        self.clock.advance(ns=after_ms * MS)
        age = None if self.frame_ns is None else self.clock.monotonic_ns() - self.frame_ns
        if state is None:
            state = (VideoState.STARTING if age is None else VideoState.FRESH if age < 2_000 * MS
                     else VideoState.STALE if age < 10_000 * MS else VideoState.OFFLINE)
        self.publish(state)

    def publish(self, state: VideoState) -> None:
        now = self.clock.monotonic_ns()
        age = None if self.frame_ns is None else (now - self.frame_ns) // MS
        self.log.observe(SimpleNamespace(video=state, last_frame_age_ms=age, published_mono_ns=now))

    def frames(self, count: int) -> None:
        for _ in range(count):
            self.frame()


def test_a_normal_cadence_is_fresh_throughout() -> None:
    feed = Feed()
    feed.tick(250)  # starting: no frame yet
    feed.frames(150)  # 9.9 s at about 15 frames a second
    for _ in range(3):  # and three steps without a frame in between, well under the stall threshold
        feed.tick(250)
        feed.frame(66)
    view = feed.log.view()
    assert view["gaps_total"] == 0 and view["gaps"] == [] and view["lasting"] is None
    assert view["startup_ms"] == 316  # from the start to the first fresh frame
    assert view["fresh_ms"] == view["watched_ms"] - view["startup_ms"]  # every millisecond since is between frames


def test_half_a_minute_between_two_fresh_publications_is_not_half_a_minute_of_fresh_video() -> None:
    """The loop itself stalls: nothing is published for 30 s, and the next step has a new frame. Both publications
    say fresh. The 30 s between them were not watched."""
    feed = Feed()
    feed.frames(30)
    before = feed.log.view()
    feed.frame(after_ms=30_000)
    view = feed.log.view()
    assert view["gaps_total"] == 1 and view["gap_ms_total"] == 30_000
    [gap] = view["gaps"]
    assert (gap["ms"], gap["worst"]) == (30_000, "stalled")  # no state but fresh was ever published
    assert view["fresh_ms"] == before["fresh_ms"]  # nothing of the 30 s is credited as fresh
    assert view["watched_ms"] == view["startup_ms"] + view["fresh_ms"] + view["gap_ms_total"]


def test_a_gap_is_measured_from_the_last_fresh_frame_and_counted_once() -> None:
    """Frames stop for 12 s: the state goes stale after 2 s and offline after 10 s. One interruption, from the last
    frame (not from the moment the state turned stale) to the next frame, named by the worst state it reached."""
    feed = Feed()
    feed.frames(30)
    for _ in range(47):  # 11.75 s of steps without a frame
        feed.tick(250)
    during = feed.log.view()
    assert during["gaps_total"] == 1 and during["gaps"] == []
    assert during["lasting"] == {"began_utc": during["lasting"]["began_utc"], "ms": 11_750, "worst": "offline"}
    feed.frame(after_ms=250)  # 12 s after the last one
    view = feed.log.view()
    assert view["gaps_total"] == 1 and view["lasting"] is None
    [gap] = view["gaps"]
    assert (gap["ms"], gap["worst"]) == (12_000, "offline")
    assert gap["began_utc"] == during["lasting"]["began_utc"] < gap["ended_utc"]
    assert view["watched_ms"] == view["startup_ms"] + view["fresh_ms"] + view["gap_ms_total"]


def test_a_freeze_shorter_than_the_stale_threshold_is_an_interruption_while_it_lasts_and_after() -> None:
    """No frame for 1.9 s: the published state never leaves fresh. It is longer than the stall threshold, so it is
    an interruption, as it is a stall to the zone rule: shown while it lasts, and counted once when frames return."""
    feed = Feed()
    feed.frames(30)
    for _ in range(6):  # 1.5 s without a frame; every publication says fresh
        feed.tick(250)
    during = feed.log.view()
    assert during["state"] == "fresh" and during["gaps_total"] == 1
    assert (during["lasting"]["ms"], during["lasting"]["worst"]) == (1_500, "stalled")
    feed.frame(after_ms=400)
    view = feed.log.view()
    assert view["gaps_total"] == 1 and [(gap["ms"], gap["worst"]) for gap in view["gaps"]] == [(1_900, "stalled")]
    # a gap of exactly the threshold or less is ordinary cadence
    feed.frame(after_ms=1_000)
    assert feed.log.view()["gaps_total"] == 1


def test_a_reconnect_is_an_interruption_however_short() -> None:
    """The capture reports the stream as ended and connects again within 0.4 s: the state is stale in between (no
    stream is live), and tracks do not survive it. An interruption, from the last fresh frame to the next."""
    feed = Feed()
    feed.frames(30)
    feed.tick(100, state=VideoState.STALE)  # disconnected
    feed.frame(after_ms=300)
    view = feed.log.view()
    assert [(gap["ms"], gap["worst"]) for gap in view["gaps"]] == [(400, "stale")] and view["gaps_total"] == 1


def test_only_the_latest_interruptions_are_kept_and_all_are_counted() -> None:
    feed = Feed()
    feed.frames(5)
    for _ in range(GAPS_KEPT + 4):
        feed.frame(after_ms=1_500)
        feed.frames(5)
    view = feed.log.view()
    assert len(view["gaps"]) == GAPS_KEPT and view["gaps_omitted"] == 4 and view["gaps_total"] == GAPS_KEPT + 4
    assert view["gap_ms_total"] == 1_500 * (GAPS_KEPT + 4)


def test_before_the_first_fresh_frame_nothing_is_an_interruption() -> None:
    feed = Feed()
    for _ in range(8):
        feed.tick(250)
    view = feed.log.view()
    assert view["startup_ms"] is None and view["first_fresh_utc"] is None and view["gaps_total"] == 0
    assert view["fresh_ms"] == 0 and view["lasting"] is None
