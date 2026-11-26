"""Detector health: a period in which person detection could not report on arriving video (beta.2 S11).

The tracker fails a frame when its backend raises or returns something malformed (``tracking.tracker``); the runtime
then publishes occupancy as unknown for that frame and shows the detector unavailable. Nothing kept that fact once the
detector reported again: afterwards a quiet, healthy minute and a minute in which detection could not report left the
same record. This rule keeps it, as one pair of observations per period, which the incident service stores as one
health incident on the device (``incidents.health``):

- **What counts.** Only live frames of the connected stream that the detector was asked about: one that got a usable
  result (``reported``, with or without people) or none (``failed``: the backend raised or its output was malformed).
  A frame that was not given to it (its epoch had ended, it was not newer, or the detector never loaded, when the
  runtime has no tracker at all) says nothing about its health and is not passed here.
- **Whose time it is.** The time between two frames the detector was asked about belongs to the earlier frame's
  outcome, as far as video was arriving. The capture stamps every frame it publishes in sequence
  (``media.capture``), so the frames' sequence numbers say whether it did. If frames arrived in between that the
  detector was not asked about (the loop was busy, most often inside the detector's own call, and the slot replaced
  them), all of it counts: a detector whose failing calls take seconds is failing for those seconds. If none arrived,
  the newest frame counts as fresh for ``brief`` (``media.health.assess_frame``) and only that much counts; the rest
  is the camera's (a stall, an outage). Across a reconnect (a new stream epoch) none counts: the stream ended.
- **What is measured.** A *stretch* runs from a frame without a usable result to the next frame that got one, or
  until video stopped arriving (no newer frame for longer than ``brief``, or a reconnect). ``unreported_ms`` sums the
  stretches' counted time; reporting time is counted the same way. All of it is frame ingest time on the monotonic
  clock of one boot; the UTC times beside it are for display.
- **Grace, within a window.** A period opens, with the ENTERED observation, on the frame at which the time without a
  usable result reaches ``grace`` within the latest ``recovery``: the stretches that ended less than ``recovery`` ago,
  and the one still running. That is at once for a detector that fails on every frame for that long, later for one
  that fails in bursts; failures that are further apart than that never add up, however long they recur. A stretch
  that leaves the window without having opened a period is a *brief failure*: counted for the status, never recorded
  as an incident. One failed frame, or a few seconds of them, therefore open nothing.
- **One period per problem.** Once open, a period takes every later failure, after a recovery of any shorter length,
  until it ends.
- **Stable recovery.** The period ends, with the ENDED observation, once the detector has reported for ``recovery``
  of arriving video without a failure. Time in which no frame arrived is not counted, and it does not restart that
  run: a camera that stalls now and then delays the end by its stalls, and never keeps a recovered detector's period
  open. After that a new failure starts afresh, with its own grace.
- **The run's stop.** A detector that keeps failing is most often ended by a restart, not a recovery. Without a word
  at the stop its record would keep the numbers of its opening (the grace) and could only say that its end is not
  known. ``stopped`` records an open period's ENDED observation as measured up to its latest frame, marked
  ``ended_by="stop"``: the time without a usable result is then a lower bound if it was still failing, and the record
  says that no stable recovery was observed. A period still within its grace records nothing.

**The policy is the existing one, not a second one** (``DetectorHealthPolicy.from_config``): ``grace`` is
``freshness.offline_after_s``, the time after which missing video is called offline; ``brief`` is
``freshness.stale_after_s``, the time for which the newest frame is fresh; ``recovery`` is
``incidents.merge_window_s``, the time within which the incident service already treats a recurrence as the same
incident (so a period that has ended is never joined by the next one's incident), used here both as the window in
which failures add up and as the stable recovery that ends a period. The camera-connection proposal these follow (S2:
one incident per problem, brief gaps local only, accumulated short gaps count within a window, close only after stable
operation) is not implemented in this build, and its timings are proposals; none of these values was measured on the
device.

Bounded: one open period, the stretch running, at most ``MAX_RECENT`` closed stretches for the window (the two
oldest are merged beyond that, which keeps their time a little longer, never shorter), one run of reports and a few
counters, whatever the number of frames. Numbers, times, opaque IDs and fixed labels only: a failure's label is the
tracker's (an exception's class name, never its text). Times are written as the incident service writes them
(``UTC_TEXT``), so the status, what the rule holds and a stored case agree to the character. Not thread-safe: the
runtime's loop thread calls it.
"""

from __future__ import annotations

import hashlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import NonNegativeInt, PositiveInt, StringConstraints

from ..config import FreshnessConfig, IncidentsConfig
from ..contracts import Contract, FrameKey, FrameRef, Identifier, UtcDatetime
from .scene_hazard import Severity

HEALTH_KIND = "health.detector"
NS_PER_MS = 1_000_000
NS_PER_SECOND = 1_000_000_000
UTC_TEXT = "%Y-%m-%dT%H:%M:%S.%fZ"  # incidents.service.utc_text
RECOVERY, STOP = "recovery", "stop"  # how a period's ENDED observation came about (``ended_by``)
MAX_RECENT = 256  # closed stretches held for the window before a period opens (merged beyond it)
# The detector's state as the status reports it (``DetectorHealth.view``): REPORTING, no failure is followed; FAILING,
# the newest frame it was asked about got no usable result; RECOVERING, it reports again and either an open period
# has not ended yet or brief failures are still within the window.
REPORTING, FAILING, RECOVERING = "reporting", "failing", "recovering"
VIEW_STATES = (REPORTING, FAILING, RECOVERING)


class HealthPhase(str, Enum):
    ENTERED = "entered"  # the time without a usable result reached the grace within the window: the period is open
    ENDED = "ended"  # the detector recovered stably (or the run stopped first: ``ended_by``): the period is over


@dataclass(frozen=True)
class DetectorHealthPolicy:
    """When a period opens and ends (see the module's notes); from existing settings, never its own."""

    grace_ns: int  # time without a usable result, within the window, before a period opens
    brief_ns: int  # how long the newest frame counts as fresh when no newer one arrives
    recovery_ns: int  # the window in which failures add up; reporting without a failure for this long ends a period

    def __post_init__(self) -> None:
        if min(self.grace_ns, self.brief_ns, self.recovery_ns) <= 0:
            raise ValueError("the detector-health times must be positive")

    @classmethod
    def from_config(cls, freshness: FreshnessConfig, incidents: IncidentsConfig) -> DetectorHealthPolicy:
        return cls(grace_ns=freshness.offline_after_ns, brief_ns=freshness.stale_after_ns,
                   recovery_ns=incidents.merge_window_ns)

    @property
    def revision(self) -> str:
        """The rule definition an incident's evidence was observed under (``incidents.service``, E22): its times."""
        digest = hashlib.sha256(f"{self.grace_ns}|{self.brief_ns}|{self.recovery_ns}".encode()).hexdigest()[:12]
        return f"detector-health-2-{digest}"

    def numbers(self) -> dict[str, float]:
        return {"grace_s": self.grace_ns / NS_PER_SECOND, "brief_s": self.brief_ns / NS_PER_SECOND,
                "recovery_s": self.recovery_ns / NS_PER_SECOND}


class DetectorHealthObservation(Contract):
    """A period's ENTERED or ENDED observation; the incident service turns ENTERED into a local health incident."""

    contract_version: Literal[1] = 1
    observation_id: Identifier  # unique per period and phase; the incident service deduplicates on it
    episode_id: Identifier  # shared by a period's two observations
    kind: Literal["health.detector"] = HEALTH_KIND
    phase: HealthPhase
    ended_by: Literal["recovery", "stop"] | None  # ENDED: a stable recovery, or the run's stop; None for ENTERED
    severity: Severity
    rule_revision: Identifier
    first_source: FrameKey  # the period's first frame without a usable result
    last_source: FrameKey  # its latest frame without one
    observed_source: FrameKey  # the frame this observation was made on
    since_mono_ns: NonNegativeInt  # of first_source
    since_utc: UtcDatetime
    last_mono_ns: NonNegativeInt  # of last_source
    last_utc: UtcDatetime
    # ENDED: the first frame of the run of reports that ended the period (at a stop: the run then going on, if any;
    # None for a period that was still failing when the run stopped), and how long it had reported, over arriving video
    reported_since_mono_ns: NonNegativeInt | None
    reported_since_utc: UtcDatetime | None
    reported_ms: NonNegativeInt | None
    observed_mono_ns: NonNegativeInt  # of observed_source
    observed_utc: UtcDatetime
    unreported_ms: NonNegativeInt  # measured time without a usable result, over the period's stretches
    stretches: PositiveInt  # runs of frames without a usable result
    frames: PositiveInt  # frames without a usable result
    problem: Annotated[str, StringConstraints(max_length=96)] | None  # the latest failure's fixed label
    grace_ms: NonNegativeInt  # the policy it was observed under
    brief_ms: NonNegativeInt
    recovery_ms: NonNegativeInt
    reason: Annotated[str, StringConstraints(min_length=1, max_length=300)]


@dataclass
class _Stretch:
    """A run of frames without a usable result: the one running, or a closed one held for the window."""

    first: FrameRef  # its first frame
    last: FrameRef  # its latest frame without a result
    counted_ns: int = 0  # its time without a usable result (see the module's notes)
    end_ns: int = 0  # closed: where its counted time ended, from which the window measures its age
    frames: int = 1
    stretches: int = 1  # more than one once the bounded window merged it with its neighbour


@dataclass
class _Period:
    """An open period: the stretches that brought it to the grace and every later one, until it ends."""

    episode_id: str
    first: FrameRef  # its first frame without a usable result
    last: FrameRef  # its latest one
    problem: str | None
    closed_ns: int  # its closed stretches' time; the running stretch, if any, is the rule's
    stretches: int  # its stretches, the running one included
    frames: int


class DetectorHealth:
    """The detector's health over the frames it was asked about (see the module's notes)."""

    def __init__(self, policy: DetectorHealthPolicy, *, severity: Severity = Severity.WARNING) -> None:
        self.policy = policy
        self._severity = severity
        self._period: _Period | None = None  # the open period
        self._running: _Stretch | None = None  # the stretch running: the newest frame got no usable result
        self._recent: deque[_Stretch] = deque()  # closed stretches within the window, while no period is open
        self._recent_ns = self._recent_frames = self._recent_stretches = 0  # their sums
        self._problem: str | None = None  # the latest failure's label
        self._run_since: FrameRef | None = None  # the first frame of the current run of reports
        self._reporting_ns = 0  # how long that run has reported, over arriving video
        self._latest: FrameRef | None = None  # the newest frame passed here
        self._seen_failure = False
        self._stopped = False  # the run stopped: nothing more is decided, and an open period's end is recorded
        self._opened = 0  # periods opened since the start
        # Brief failures: stretches that left the window without opening a period; how many, their frames, and the
        # latest one's last failed frame
        self._brief = 0
        self._brief_frames = 0
        self._brief_last: FrameRef | None = None

    # ------------------------------------------------------------ input

    def failed(self, frame: FrameRef, problem: str | None) -> list[DetectorHealthObservation]:
        """``frame``, a live frame the detector was asked about, got no usable result (``problem``: the fixed label)."""
        if not self._advance(frame):
            return []
        self._seen_failure = True
        self._problem = problem
        self._run_since, self._reporting_ns = None, 0  # a failure ends the run of reports
        period, running = self._period, self._running
        if running is None:
            self._running = _Stretch(frame, frame)
        else:
            running.last = frame
            running.frames += 1
        if period is not None:
            period.last, period.problem, period.frames = frame, problem, period.frames + 1
            period.stretches += 1 if running is None else 0  # a new stretch began on this frame
        return self._open_at_grace(frame)

    def reported(self, frame: FrameRef) -> list[DetectorHealthObservation]:
        """``frame``, a live frame the detector was asked about, got a usable result (with or without people)."""
        if not self._advance(frame):
            return []
        if self._running is not None:  # the stretch ends on the frame that got a result
            self._close(frame.ingest_mono_ns)
            opening = self._open_at_grace(frame)  # its time up to this result may reach the grace
            if opening:
                self._run_since, self._reporting_ns = frame, 0
                return opening  # a run of reports that starts on this frame cannot also have lasted ``recovery``
        if self._run_since is None:
            self._run_since, self._reporting_ns = frame, 0
        period = self._period
        if period is None or self._reporting_ns < self.policy.recovery_ns:
            return []
        observation = self._observation(period, HealthPhase.ENDED, frame, ended_by=RECOVERY)
        self._period = None  # recovered stably: whatever fails next starts afresh
        return [observation]

    def stopped(self) -> list[DetectorHealthObservation]:
        """The run stops: an open period's ENDED observation, as measured up to the newest frame passed here (see the
        module's notes); nothing for failures within their grace, or none. Once only: later frames decide nothing."""
        if self._stopped:
            return []
        self._stopped = True
        period, latest = self._period, self._latest
        if period is None or latest is None:
            return []
        return [self._observation(period, HealthPhase.ENDED, latest, ended_by=STOP)]

    # ------------------------------------------------------------ what it holds, for the status and the dashboard

    def view(self) -> dict[str, Any] | None:
        """The detector's health for the status: numbers, times and fixed labels. None until a frame has failed in
        this run, so the status of a run without a failure is what it was. Everything is as of the newest frame
        passed here (``asked_utc``), never of the moment it is read; after the stop, as of the last one. While no
        period is open, the numbers are those of the window (the failures that may still add up to the grace)."""
        if not self._seen_failure:
            return None
        common = {"asked_utc": _utc(self._latest),
                  "periods": self._opened,
                  "brief": {"count": self._brief, "frames": self._brief_frames, "last_utc": _utc(self._brief_last)},
                  "policy": self.policy.numbers()}
        followed = self._followed()
        if followed is None:
            return {"state": REPORTING, "incident": False, "since_utc": None, "last_failed_utc": None,
                    "unreported_ms": None, "stretches": 0, "frames": 0, "reporting_ms": None, **common}
        first, last, unreported_ns, stretches, frames = followed
        return {"state": self._state(), "incident": self._period is not None,
                "since_utc": _utc(first), "last_failed_utc": _utc(last), "unreported_ms": unreported_ns // NS_PER_MS,
                "stretches": stretches, "frames": frames, "reporting_ms": self._reporting_ms(), **common}

    def held(self) -> dict[str, Any]:
        """What this rule follows, for a reader that must tell a stored period that is still open from one whose end
        was never recorded (``incidents.health.case_health``): the boot and frame time it has decided up to (None
        before its first frame), and the open period, if any, with its ID (which is why this stays out of the status
        document) and its numbers as of that frame. After the stop it follows none: the stop recorded its end."""
        latest, period = self._latest, self._period
        opened = None
        if period is not None and not self._stopped:
            opened = {"episode": period.episode_id, "state": self._state(), "asked_utc": _utc(latest),
                      "last_failed_utc": _utc(period.last),
                      "unreported_ms": self._unreported_ns(period) // NS_PER_MS, "stretches": period.stretches,
                      "frames": period.frames, "reporting_ms": self._reporting_ms()}
        return {"boot_id": None if latest is None else latest.boot_id,
                "decided_mono_ns": None if latest is None else latest.ingest_mono_ns, "open": opened}

    # ------------------------------------------------------------ internals

    def _advance(self, frame: FrameRef) -> bool:
        """Take ``frame`` as the newest, giving the time since the previous one to that frame's outcome (see the
        module's notes); False to ignore it. Frames are passed in order within one boot: one older than the newest is
        ignored, and one from another boot starts over (its times compare with nothing held). After the stop nothing
        is taken: the period's end is already recorded."""
        if self._stopped:
            return False
        latest = self._latest
        if latest is not None and latest.boot_id != frame.boot_id:
            self._period = self._running = self._run_since = None
            self._recent.clear()
            self._recent_ns = self._recent_frames = self._recent_stretches = 0
            latest = None
        if latest is not None:
            gap = frame.ingest_mono_ns - latest.ingest_mono_ns
            if gap < 0:
                return False
            # a reconnect: the stream ended in between (its identity, compared field by field: ``FrameRef.stream``
            # builds two models per call, which cost this rule ten times its own work on every frame)
            if frame.stream_epoch != latest.stream_epoch or frame.run_id != latest.run_id \
                    or frame.camera_id != latest.camera_id:
                counted, stopped_arriving = 0, True
            elif frame.frame_seq > latest.frame_seq + 1:  # frames arrived that it was not asked about
                counted, stopped_arriving = gap, False
            else:  # no newer frame arrived: the latest one was fresh for ``brief`` at most
                counted, stopped_arriving = min(gap, self.policy.brief_ns), gap > self.policy.brief_ns
            running = self._running
            if running is not None:
                running.counted_ns += counted
                if stopped_arriving:
                    self._close(latest.ingest_mono_ns + counted)
            elif self._run_since is not None:
                self._reporting_ns += counted  # a gap never restarts the run of reports
        self._latest = frame
        self._forget_before(frame.ingest_mono_ns - self.policy.recovery_ns)
        return True

    def _close(self, end_ns: int) -> None:
        """The running stretch ends at ``end_ns``: into the open period, or into the window."""
        running, self._running = self._running, None
        assert running is not None
        running.end_ns = end_ns
        if self._period is not None:
            self._period.closed_ns += running.counted_ns
            return
        if len(self._recent) >= MAX_RECENT:  # bounded: the two oldest become one, kept until the newer one's age
            older, newer = self._recent.popleft(), self._recent.popleft()
            self._recent.appendleft(_Stretch(older.first, newer.last, older.counted_ns + newer.counted_ns,
                                             newer.end_ns, older.frames + newer.frames,
                                             older.stretches + newer.stretches))
        self._recent.append(running)
        self._recent_ns += running.counted_ns
        self._recent_frames += running.frames
        self._recent_stretches += running.stretches

    def _forget_before(self, horizon_ns: int) -> None:
        """Stretches that ended at or before ``horizon_ns`` leave the window, as brief failures."""
        recent = self._recent
        while recent and recent[0].end_ns <= horizon_ns:
            gone = recent.popleft()
            self._recent_ns -= gone.counted_ns
            self._recent_frames -= gone.frames
            self._recent_stretches -= gone.stretches
            self._brief += gone.stretches
            self._brief_frames += gone.frames
            self._brief_last = gone.last

    def _open_at_grace(self, frame: FrameRef) -> list[DetectorHealthObservation]:
        """The period's ENTERED observation, on ``frame``, once the window's time reaches the grace (once only)."""
        running = self._running
        if self._period is not None or self._recent_ns + (0 if running is None else running.counted_ns) < \
                self.policy.grace_ns:
            return []
        first = (self._recent[0] if self._recent else running).first  # type: ignore[union-attr]
        last = (running or self._recent[-1]).last
        period = self._period = _Period(
            _episode_id(first), first, last, self._problem, closed_ns=self._recent_ns,
            stretches=self._recent_stretches + (0 if running is None else 1),
            frames=self._recent_frames + (0 if running is None else running.frames))
        self._recent.clear()  # its stretches are the period's now, never brief failures
        self._recent_ns = self._recent_frames = self._recent_stretches = 0
        self._opened += 1
        return [self._observation(period, HealthPhase.ENTERED, frame)]

    def _followed(self) -> tuple[FrameRef, FrameRef, int, int, int] | None:
        """The failures followed, as (first, latest, time without a usable result, stretches, frames): the open
        period's, or those of the window; None if there are none."""
        period, running = self._period, self._running
        if period is not None:
            return period.first, period.last, self._unreported_ns(period), period.stretches, period.frames
        if running is None and not self._recent:
            return None
        first = (self._recent[0] if self._recent else running).first  # type: ignore[union-attr]
        last = (running or self._recent[-1]).last
        counted = self._recent_ns + (0 if running is None else running.counted_ns)
        return (first, last, counted, self._recent_stretches + (0 if running is None else 1),
                self._recent_frames + (0 if running is None else running.frames))

    def _unreported_ns(self, period: _Period) -> int:
        return period.closed_ns + (0 if self._running is None else self._running.counted_ns)

    def _state(self) -> str:
        return FAILING if self._running is not None else RECOVERING

    def _reporting_ms(self) -> int | None:
        """How long the current run of reports has lasted, over arriving video; None while the detector fails."""
        return None if self._run_since is None else self._reporting_ns // NS_PER_MS

    def _observation(self, period: _Period, phase: HealthPhase, frame: FrameRef, *,
                     ended_by: str | None = None) -> DetectorHealthObservation:
        policy = self.policy
        run = self._run_since if phase is HealthPhase.ENDED else None
        unreported_ns = self._unreported_ns(period)
        counts = (f"{unreported_ns / NS_PER_SECOND:.1f} s without a usable result ({period.frames} "
                  f"{'frame' if period.frames == 1 else 'frames'} in {period.stretches} "
                  f"{'stretch' if period.stretches == 1 else 'stretches'})")
        recovery_s = f"{policy.recovery_ns / NS_PER_SECOND:g} s"
        reported_s = None if run is None else self._reporting_ns / NS_PER_SECOND
        if ended_by == STOP and reported_s is None:
            reason = (f"the run stopped while person detection could not report: {counts} up to its latest frame; no "
                      "recovery was observed")
        elif ended_by == STOP:
            reason = (f"the run stopped after person detection had reported again for {reported_s:.1f} s of arriving "
                      f"video, before the {recovery_s} without a failure that end the period: {counts}")
        elif phase is HealthPhase.ENDED:
            reason = (f"person detection reported without a failure for {reported_s:.1f} s of arriving video "
                      f"(threshold {recovery_s}): the period without usable detection is over; {counts}")
        else:
            reason = (f"person detection could not report on arriving video: {counts}, threshold "
                      f"{policy.grace_ns / NS_PER_SECOND:g} s within {recovery_s}; latest problem: "
                      f"{period.problem or 'not stated'}")
        return DetectorHealthObservation(
            observation_id=f"{period.episode_id}.{phase.value}",
            episode_id=period.episode_id,
            phase=phase,
            ended_by=ended_by,  # type: ignore[arg-type]
            severity=self._severity,
            rule_revision=policy.revision,
            first_source=period.first.key,
            last_source=period.last.key,
            observed_source=frame.key,
            since_mono_ns=period.first.ingest_mono_ns,
            since_utc=period.first.ingest_utc,
            last_mono_ns=period.last.ingest_mono_ns,
            last_utc=period.last.ingest_utc,
            reported_since_mono_ns=None if run is None else run.ingest_mono_ns,
            reported_since_utc=None if run is None else run.ingest_utc,
            reported_ms=None if run is None else self._reporting_ns // NS_PER_MS,
            observed_mono_ns=frame.ingest_mono_ns,
            observed_utc=frame.ingest_utc,
            unreported_ms=unreported_ns // NS_PER_MS,
            stretches=period.stretches,
            frames=period.frames,
            problem=None if period.problem is None else period.problem[:96],
            grace_ms=policy.grace_ns // NS_PER_MS,
            brief_ms=policy.brief_ns // NS_PER_MS,
            recovery_ms=policy.recovery_ns // NS_PER_MS,
            reason=reason[:300],
        )


def _utc(frame: FrameRef | None) -> str | None:
    """A frame's ingest time as the incident service writes times (``UTC_TEXT``); None without a frame."""
    return None if frame is None else utc_text(frame.ingest_utc)


def utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(UTC_TEXT)


def _episode_id(first: FrameRef) -> str:
    """A period's ID: its first failed frame's identity (camera, boot, run, epoch, sequence), hashed."""
    text = "|".join((first.camera_id, first.boot_id, first.run_id, str(first.stream_epoch), str(first.frame_seq)))
    return f"health-{hashlib.sha256(text.encode()).hexdigest()[:24]}"
