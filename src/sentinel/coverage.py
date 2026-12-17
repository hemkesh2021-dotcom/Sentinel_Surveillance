"""When the runtime's video was fresh, and when it was not (beta.2 doorway batch: zero-case blind spots).

"No incident" on the dashboard read as "nobody was there". It can also mean that the camera delivered no fresh
picture: a person who comes and goes while the video is stale or offline is never detected, makes no rule
observation, and so leaves no case. This log keeps what the runtime itself measured of that, whether or not anyone
was present, so that the page can say it beside an empty list as beside a full one:

- since when the runtime has watched, and for how long of that its video was fresh;
- how long the start took (from the runtime's start to its first fresh frame);
- every later *interruption*: its start, its end, its length and the worst state it reached; the one that lasts
  now, if any.

**What is fresh, and what is an interruption (the independent review of 17 December 2026, finding 4).** The log is
measured between processed frames, not between the moments the published state changes. Every live state the
runtime publishes says how old its newest processed frame is (``live_state.LiveState.last_frame_age_ms``; only a
fresh stream is live for decisions, ``media.health``), which gives that frame's own time. The time from one fresh
frame to the next is fresh if it is no longer than ``stall_after_ns`` and every state published in between was
fresh. Otherwise the whole of it, from the last fresh frame on, is one interruption:

- no frame was processed for longer than ``stall_after_ns`` (worst state "stalled" when nothing but fresh was
  published, as when the loop itself stood still, else stale or offline). The runtime passes the track expiry
  (``config.FreshnessConfig.track_expiry_s``): after that long without a frame the tracks expire and the zone rule
  ends a presence as "video stalled", so a case and this log name the same gap;
- or a state that was not fresh was published (the stream disconnected, or another stream's frame was the newest):
  tracks do not survive that either, however short it was.

Before this, an interruption began only when the published state turned stale, two seconds after the last frame: a
gap shorter than that was never counted, every counted gap was two seconds short, and the time between two
publications was credited to the last state however long it was.

**Bounds.** The latest ``GAPS_KEPT`` interruptions are kept with their times; earlier ones are counted, and their
length stays in the totals. Numbers, times and fixed labels only. In memory only: it starts
empty with the runtime and ends with it. Nothing of it is stored with the incidents; a case states only how its own
presences began and ended (``incidents.entries``).

**What it does not say.** Fresh video is not a detection: a person the detector missed, or whose feet were below the
picture's edge, is not here either. The page says so with the figures. A frame the runtime took and did not process
is not a processed frame.

One thread: the runtime's loop calls ``observe`` on every step and ``view`` when it publishes its status.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
from typing import Any

from .media.clock import NS_PER_SECOND, Clock

GAPS_KEPT = 16
FRESH = "fresh"
STALLED = "stalled"  # an interruption in which no state but fresh was published: no frame was processed for too long
_RANK = {STALLED: 0, "starting": 1, "stale": 2, "offline": 3}  # an interruption is named by the worst state it reached
_SAME_FRAME_NS = 1_000_000  # a frame's time is read from an age in whole milliseconds: nearer than this is the same frame


def _utc(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class CoverageLog:
    def __init__(self, clock: Clock, stall_after_ns: int = NS_PER_SECOND) -> None:
        self._clock = clock
        self._stall_ns = stall_after_ns
        self._since_ns = clock.monotonic_ns()
        self._since_utc = clock.utc_now()
        self._state: str | None = None
        self._fresh_ns = 0  # between fresh frames no further apart than the stall threshold
        self._startup_ms: int | None = None  # from the start to the first fresh frame (None: not fresh yet)
        self._first_fresh_utc: str | None = None
        self._frame_ns: int | None = None  # the newest fresh frame's own time
        self._frame_utc: str | None = None
        self._worst: str | None = None  # the worst state published since that frame that was not fresh
        self._gaps: deque[dict[str, Any]] = deque(maxlen=GAPS_KEPT)  # interruptions that have ended
        self._ended = 0  # how many have ended, kept or not
        self._ended_ns = 0  # and their length in all

    def observe(self, live: Any) -> None:
        """One publication of the runtime's live state (``live_state.LiveState``): its video state and the age of
        its newest processed frame."""
        now = self._clock.monotonic_ns()
        state = getattr(live.video, "value", str(live.video))
        self._state = state
        if state != FRESH:
            if self._frame_ns is not None and _RANK.get(state, 0) > _RANK.get(self._worst or STALLED, 0):
                self._worst = state  # an interruption of video that had been fresh; the start is not one
            return
        age_ms = getattr(live, "last_frame_age_ms", None)
        published = getattr(live, "published_mono_ns", None)
        base = published if isinstance(published, int) else now
        frame_ns = base - age_ms * 1_000_000 if isinstance(age_ms, int) else base
        frame_utc = _utc(self._clock.utc_now() - timedelta(microseconds=max(0, now - frame_ns) // 1000))
        if self._frame_ns is None:  # the first fresh frame: the start ends here
            self._startup_ms = max(0, frame_ns - self._since_ns) // 1_000_000
            self._first_fresh_utc = frame_utc
        elif frame_ns - self._frame_ns < _SAME_FRAME_NS:
            return  # no newer frame than the one already counted
        else:
            span = frame_ns - self._frame_ns
            if self._worst is None and span <= self._stall_ns:
                self._fresh_ns += span
            else:  # from the last fresh frame to this one: an interruption, counted once
                self._ended += 1
                self._ended_ns += span
                self._gaps.append({"began_utc": self._frame_utc, "ended_utc": frame_utc, "ms": span // 1_000_000,
                                   "worst": self._worst or STALLED})
        self._frame_ns, self._frame_utc, self._worst = frame_ns, frame_utc, None

    def view(self) -> dict[str, Any]:
        """For the runtime's status snapshot (the page reads it; it is not part of the status document): since when,
        how long watched and how long fresh, the start's length, the interruptions (the latest ``GAPS_KEPT`` with
        their times, how many there were and how long in all, the lasting one counted in), and the stall threshold
        they were measured with."""
        now = self._clock.monotonic_ns()
        fresh, lasting = self._fresh_ns, None
        if self._frame_ns is not None:
            since_frame = now - self._frame_ns
            if self._worst is not None or since_frame > self._stall_ns:  # an interruption that lasts now
                lasting = {"began_utc": self._frame_utc, "ms": since_frame // 1_000_000,
                           "worst": self._worst or STALLED}
            else:
                fresh += since_frame
        return {
            "since_utc": _utc(self._since_utc),
            "watched_ms": (now - self._since_ns) // 1_000_000,
            "fresh_ms": fresh // 1_000_000,
            "state": self._state,
            "startup_ms": self._startup_ms,
            "first_fresh_utc": self._first_fresh_utc,
            "stall_after_ms": self._stall_ns // 1_000_000,
            "gaps": list(self._gaps),
            "gaps_omitted": self._ended - len(self._gaps),
            "gaps_total": self._ended + (1 if lasting is not None else 0),
            "gap_ms_total": self._ended_ns // 1_000_000 + (lasting["ms"] if lasting is not None else 0),
            "lasting": lasting,
        }
