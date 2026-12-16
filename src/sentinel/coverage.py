"""When the runtime's video was fresh, and when it was not (beta.2 doorway batch: zero-case blind spots).

"No incident" on the dashboard read as "nobody was there". It can also mean that the camera delivered no fresh
picture: a person who comes and goes while the video is stale or offline is never detected, makes no rule
observation, and so leaves no case. This log keeps what the runtime itself measured of that, whether or not anyone
was present, so that the page can say it beside an empty list as beside a full one:

- since when the runtime has watched, and for how long of that its video was fresh (``live_state.LiveState.video``:
  only a fresh stream is live for decisions, ``media.health``);
- how long the start took (from the runtime's start to its first fresh frame);
- every later interval without fresh video (an *interruption*): its start, its end, its length and the worst state
  it reached (stale or offline); the one that lasts now, if any; and intervals the runtime itself marks, with a
  fixed label, when it deliberately sets aside what its rules held (``mark``: a zone change applied during a run).

**Bounds.** The latest ``GAPS_KEPT`` interruptions and ``MARKS_KEPT`` marks are kept with their times; earlier ones
are counted, and their length stays in the totals. Numbers, times and fixed labels only. In memory only: it starts
empty with the runtime and ends with it. Nothing of it is stored with the incidents; a case states only how its own
presences began and ended (``incidents.entries``).

**What it does not say.** Fresh video is not a detection: a person the detector missed, or whose feet were below the
picture's edge, is not here either. The page says so with the figures.

One thread: the runtime's loop calls ``observe`` on every step and ``view`` when it publishes its status.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from typing import Any

from .media.clock import Clock

GAPS_KEPT = 16
MARKS_KEPT = 8
FRESH = "fresh"
_RANK = {"starting": 1, "stale": 2, "offline": 3}  # an interruption is named by the worst state it reached


def _utc(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class CoverageLog:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._since_ns = self._last_ns = clock.monotonic_ns()
        self._since_utc = clock.utc_now()
        self._state: str | None = None
        self._fresh_ns = 0
        self._startup_ms: int | None = None  # from the start to the first fresh frame (None: not fresh yet)
        self._first_fresh_utc: str | None = None
        self._gaps: deque[dict[str, Any]] = deque(maxlen=GAPS_KEPT)  # interruptions that have ended
        self._ended = 0  # how many have ended, kept or not
        self._ended_ns = 0  # and their length in all
        self._open: dict[str, Any] | None = None  # the interruption that lasts now
        self._marks: deque[dict[str, Any]] = deque(maxlen=MARKS_KEPT)
        self._marked = 0

    def observe(self, live: Any) -> None:
        """One publication of the runtime's live state (``live_state.LiveState``): its video state."""
        now = self._clock.monotonic_ns()
        state = getattr(live.video, "value", str(live.video))
        if self._state == FRESH:
            self._fresh_ns += now - self._last_ns
        self._last_ns = now
        if state == FRESH:
            if self._startup_ms is None:
                self._startup_ms = (now - self._since_ns) // 1_000_000
                self._first_fresh_utc = _utc(self._clock.utc_now())
            if self._open is not None:
                gap, self._open = self._open, None
                length = now - gap["began_ns"]
                self._ended += 1
                self._ended_ns += length
                self._gaps.append({"began_utc": gap["began_utc"], "ended_utc": _utc(self._clock.utc_now()),
                                   "ms": length // 1_000_000, "worst": gap["worst"]})
        elif self._startup_ms is not None:  # an interruption of video that had been fresh; the start is not one
            if self._open is None:
                self._open = {"began_ns": now, "began_utc": _utc(self._clock.utc_now()), "worst": state}
            elif _RANK.get(state, 0) > _RANK.get(self._open["worst"], 0):
                self._open["worst"] = state
        self._state = state

    def mark(self, label: str) -> None:
        """An instant at which the runtime itself set aside what its rules held (a fixed label, for example
        ``zones_applied``): what was in progress across it is not continuous, and the page lists it with the
        interruptions."""
        self._marked += 1
        self._marks.append({"at_utc": _utc(self._clock.utc_now()), "label": label})

    def view(self) -> dict[str, Any]:
        """For the runtime's status snapshot (the page reads it; it is not part of the status document): since when,
        how long watched and how long fresh, the start's length, the interruptions (the latest ``GAPS_KEPT`` with
        their times, how many there were and how long in all, the lasting one counted in) and the marks."""
        now = self._clock.monotonic_ns()
        fresh = self._fresh_ns + (now - self._last_ns if self._state == FRESH else 0)
        lasting = None
        if self._open is not None:
            lasting = {"began_utc": self._open["began_utc"], "ms": (now - self._open["began_ns"]) // 1_000_000,
                       "worst": self._open["worst"]}
        return {
            "since_utc": _utc(self._since_utc),
            "watched_ms": (now - self._since_ns) // 1_000_000,
            "fresh_ms": fresh // 1_000_000,
            "state": self._state,
            "startup_ms": self._startup_ms,
            "first_fresh_utc": self._first_fresh_utc,
            "gaps": list(self._gaps),
            "gaps_omitted": self._ended - len(self._gaps),
            "gaps_total": self._ended + (1 if lasting is not None else 0),
            "gap_ms_total": self._ended_ns // 1_000_000 + (lasting["ms"] if lasting is not None else 0),
            "lasting": lasting,
            "marks": list(self._marks),
            "marks_omitted": self._marked - len(self._marks),
        }
