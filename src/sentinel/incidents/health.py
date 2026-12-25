"""The detector-health incident: recorded from the rule's observations, and read back for the dashboard (beta.2 S11).

``rules.detector_health`` observes a period in which person detection could not report on arriving video. Here:

- **Recording.** ``signal_from_detector_health`` turns the period's ENTERED and ENDED observations into incident
  signals of kind ``health.detector``, with no zone. The incident service opens one incident for the ENTERED and
  notes the ENDED on it; a repeated observation is dropped by its ID. A period has exactly one of each, so repeated
  failures and brief recoveries add nothing, and the next period's incident is a new one, linked to this one (it
  cannot come within the merge window: the period ends only after that long without a failure). One exception: a
  period that a restart cut short (its ENDED says ``ended_by="stop"``) can be joined by the next start's period, on
  the same boot, if that opens within the merge window of its opening; the case then shows its latest period.
- **Kept on the device.** The signal may not notify (``notifiable=False``): no alert is queued for a channel. The
  channels and their severity threshold were chosen for detections; a message about this device's own health there
  would change what the channel means without the owner having asked for it, and the camera-connection proposal this
  follows (S2) expects a notification switch of its own, which does not exist. Whether it should notify is the
  owner's decision; until then the incident is shown on the dashboard, like every incident kept on the device.
- **Reading.** ``case_health`` states what a health case's stored observations say, as numbers, times and fixed
  labels: when detection stopped reporting, the measured time without a usable result, and how the period stands:
  ENDED (its stable recovery is recorded), RUN_STOPPED (the run stopped first and recorded what it had measured),
  FAILING or RECOVERING (the running rule still follows it, with its numbers as of the runtime's last report),
  NO_END_YET (nothing here says), or END_NOT_RECORDED (the rule that observed it is gone, or no longer follows it, and
  no end was recorded: how long the period lasted is not known). The database alone cannot tell the last three apart;
  ``held`` is what the running rule follows, published with the runtime's status and read before the database (as
  ``incidents.entries`` does for zone presences), so the database is never older than the status it is compared with.
- **Lifecycle.** A recorded end does not resolve the incident: the service leaves that to the operator, and the case
  states "ended". If the operator resolves it while the period is still open, the period's end is still noted on it,
  and the failures that follow belong to the same period, so they open no new incident until it has ended.
- **Words.** ``case_lines`` and ``detector_lines`` say the same facts in plain sentences for the dashboard's list, the
  case's page and the health panel. A state that the runtime reported is worded "at the last report", never "now".

Bounded: a case's latest ``ROWS_READ`` evidence rows. Standard library and the project's contracts; read only.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from ..rules.detector_health import (
    FAILING,
    HEALTH_KIND,
    RECOVERING,
    STOP,
    DetectorHealthObservation,
    HealthPhase,
)
from .signals import IncidentSignal, SignalPhase

TITLE = "Person detection could not report on arriving video"
ROWS_READ = 8  # a health case holds one period (its ENTERED and ENDED), or a few when a restart cut one short
UTC_TEXT = "%Y-%m-%dT%H:%M:%S.%fZ"  # incidents.service.utc_text
# How a stored period stands (``case_health``'s state); FAILING and RECOVERING are the running rule's own labels.
ENDED = "ended"  # its stable recovery is recorded
RUN_STOPPED = "run_stopped"  # the run stopped before a stable recovery and recorded what it had measured up to then
NO_END_YET = "no_end_yet"  # no end is recorded, and nothing here says whether the period continues
END_NOT_RECORDED = "end_not_recorded"  # no end is recorded and the rule that observed it no longer follows it
UNREADABLE = "unreadable"  # its record is not in a form this build reads
STATES = (FAILING, RECOVERING, ENDED, RUN_STOPPED, NO_END_YET, END_NOT_RECORDED, UNREADABLE)
LOCAL_ONLY = ("kept on this device: a record of this device's own health, not a detection, so no alert is queued for "
              "a notification channel")
UNKNOWN_MEANWHILE = ("What happened in the picture during that time is not known: occupancy was unknown, not empty.")
ABOUT = ("Person detection is asked about every live frame. A period opens when the time without a usable result "
         "within {recovery} reaches {grace} (the time after which missing video is called offline), and ends once "
         "detection has reported for {recovery} of arriving video without a failure; failures in between belong to the "
         "same period. Time in which no frame arrived counts as neither, once the newest frame is no longer fresh. "
         "Failures that do not add up to {grace} within {recovery} are counted in the status only. These times are "
         "settings, not thresholds measured on this device. During such a period occupancy is unknown, not empty: "
         "nobody can be detected, and no zone entry can be recorded.")


def signal_from_detector_health(observation: DetectorHealthObservation) -> IncidentSignal:
    """A period's observation as an incident signal: kept on the device (see the module's notes)."""
    source = observation.observed_source
    return IncidentSignal(
        observation_id=observation.observation_id,
        episode_id=observation.episode_id,
        camera_id=source.camera_id,
        kind=observation.kind,
        phase=SignalPhase.ENTERED if observation.phase is HealthPhase.ENTERED else SignalPhase.ENDED,
        zone_id=None,
        rule_revision=observation.rule_revision,
        severity=observation.severity,
        title=TITLE,
        observed_utc=observation.observed_utc,
        boot_id=source.boot_id,
        observed_mono_ns=observation.observed_mono_ns,
        reason=observation.reason,
        payload=observation.model_dump_json(),
        notifiable=False,  # a health record of the device, not a detection: the owner decides whether it may notify
    )


# ---------------------------------------------------------------- reading a stored case


def case_health(
    c: sqlite3.Connection,
    incident_id: str,
    kind: object,
    *,
    boot_id: object = None,
    last_mono_ns: object = None,
    held: Mapping[str, Any] | None = None,
    finished: bool = False,
) -> dict[str, Any] | None:
    """One health case's period (see the module's notes); None for a case of another kind.

    ``boot_id`` and ``last_mono_ns`` are the case's ``last_boot_id`` and ``last_mono_ns`` columns (its ENTERED
    observation's frame). ``held``: the running rule's ``DetectorHealth.held`` with ``unrecorded``, how many rule
    observations still wait to be recorded, read before this database. ``finished``: a finished run's record.
    """
    if kind != HEALTH_KIND:
        return None
    rows = c.execute(
        "SELECT episode_id, phase, payload FROM incident_evidence WHERE incident_id = ? AND kind = ? "
        "ORDER BY evidence_seq DESC LIMIT ?", (incident_id, HEALTH_KIND, ROWS_READ)).fetchall()
    if not rows:
        return {"state": UNREADABLE}
    episode_id = rows[0][0]  # the latest period
    observations = {phase: _observation(payload) for episode, phase, payload in reversed(rows) if episode == episode_id}
    if any(observation is None for observation in observations.values()):
        return {"state": UNREADABLE}  # a row of it that this build does not read: no half-read period is shown
    entered, ended = observations.get(HealthPhase.ENTERED.value), observations.get(HealthPhase.ENDED.value)
    latest = ended or entered
    if latest is None:
        return {"state": UNREADABLE}
    stopped = ended is not None and ended.ended_by == STOP
    view: dict[str, Any] = {
        "state": RUN_STOPPED if stopped else ENDED if ended is not None else NO_END_YET,
        "since_utc": _utc(latest.since_utc),
        "last_failed_utc": _utc(latest.last_utc),
        "unreported_ms": latest.unreported_ms,
        # a lower bound: as recorded when it opened, or at a stop while detection still could not report
        "at_least": ended is None or (stopped and ended.reported_since_utc is None),
        "stretches": latest.stretches,
        "frames": latest.frames,
        "opened_utc": None if entered is None else _utc(entered.observed_utc),
        "reported_since_utc": None if ended is None else _utc(ended.reported_since_utc),
        "ended_utc": None if ended is None else _utc(ended.observed_utc),
        "reporting_ms": None,  # how long detection had reported again, for a period the running rule follows
        "asked_utc": None,  # the newest frame the running rule had decided on, for a period it follows
        "grace_ms": latest.grace_ms,
        "recovery_ms": latest.recovery_ms,
        "problem": latest.problem,
    }
    if ended is None:
        state, followed = _open_state(held, finished, boot_id, last_mono_ns, episode_id)
        view["state"] = state
        if followed is not None:  # the running rule's own state and numbers, as of the runtime's last report
            view.update(at_least=False, **{key: followed.get(key) for key in (
                "last_failed_utc", "unreported_ms", "stretches", "frames", "reporting_ms", "asked_utc")})
    return view


def _open_state(held: Mapping[str, Any] | None, finished: bool, boot_id: object, last_mono_ns: object,
                episode_id: str) -> tuple[str, Mapping[str, Any] | None]:
    """How a period without a recorded end stands, and what the running rule holds of it if it follows it."""
    if finished:
        return END_NOT_RECORDED, None
    if held is None:
        return NO_END_YET, None
    if held.get("boot_id") != boot_id:
        return END_NOT_RECORDED, None  # observed by another start of the runtime (or before this one's first frame)
    decided = held.get("decided_mono_ns")
    if not isinstance(decided, int) or not isinstance(last_mono_ns, int) or decided < last_mono_ns:
        return NO_END_YET, None  # the status is older than the case: it cannot say
    followed = held.get("open")
    if isinstance(followed, Mapping) and followed.get("episode") == episode_id \
            and followed.get("state") in (FAILING, RECOVERING):
        return followed["state"], followed
    if held.get("unrecorded"):
        return NO_END_YET, None  # its end may be among the observations waiting to be recorded
    return END_NOT_RECORDED, None  # the rule decided past it, no longer follows it, and nothing waits


def _observation(payload: object) -> DetectorHealthObservation | None:
    if not isinstance(payload, str):
        return None
    try:
        return DetectorHealthObservation.model_validate_json(payload)
    except ValidationError:
        return None


def _utc(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(timezone.utc).strftime(UTC_TEXT)


def rule_facts(payload: str) -> dict[str, Any]:
    """A stored health observation's source, for the case page's table of rule observations (``ValidationError`` for
    a payload this build does not read)."""
    observation = DetectorHealthObservation.model_validate_json(payload)
    return {"stream_epoch": observation.observed_source.stream_epoch,
            "first_frame_seq": observation.first_source.frame_seq, "last_frame_seq": observation.last_source.frame_seq,
            "unreported_s": round(observation.unreported_ms / 1000, 1), "frames_without_result": observation.frames}


# ---------------------------------------------------------------- words


def clock_text(stamp: object) -> str:
    """A UTC time of day to the millisecond, as the dashboard writes its times; the text itself if it is not one."""
    if not isinstance(stamp, str) or not stamp:
        return "a time that is not recorded"
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.strftime("%H:%M:%S") + f".{when.microsecond // 1000:03d} UTC"


def duration_text(ms: object) -> str:
    """A measured time: ``3.1 s``, or minutes and seconds from two minutes on."""
    if not isinstance(ms, int) or isinstance(ms, bool):
        return "a time that is not recorded"
    return f"{ms / 1000:.1f} s" if ms < 120_000 else f"{ms // 60_000} min {ms % 60_000 // 1000:02d} s"


def _seconds_ms(seconds: object) -> int | None:
    return None if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) else round(seconds * 1000)


def _measured(view: Mapping[str, Any]) -> str:
    frames, stretches = view.get("frames"), view.get("stretches")
    return (f"{duration_text(view.get('unreported_ms'))} without a usable result ({frames} "
            f"{'frame' if frames == 1 else 'frames'} in {stretches} {'stretch' if stretches == 1 else 'stretches'})")


def _span(view: Mapping[str, Any]) -> str:
    return (f"the first frame without one at {clock_text(view.get('since_utc'))}, the latest at "
            f"{clock_text(view.get('last_failed_utc'))}")


def _newest(view: Mapping[str, Any]) -> str:
    return f"the newest frame it was asked about ({clock_text(view.get('asked_utc'))}, at the last report)"


def case_lines(view: Mapping[str, Any] | None) -> list[str]:
    """A health case in sentences, for the dashboard's list and the case's page. Empty for a case of another kind."""
    if not view:
        return []
    state = view.get("state")
    if state == UNREADABLE:
        return ["The record of this period is not in a form this build reads; its rows are on the incident's page."]
    recovery = duration_text(view.get("recovery_ms"))
    at_least = "at least " if view.get("at_least") else ""
    measured = f"Person detection could not report: {at_least}{_measured(view)}; {_span(view)}."
    if state == FAILING:
        return [f"Person detection could not report on {_newest(view)}: {_measured(view)} so far, from "
                f"{clock_text(view.get('since_utc'))}.",
                f"The period ends once detection has reported for {recovery} of arriving video without a failure. "
                f"{UNKNOWN_MEANWHILE}"]
    if state == RECOVERING:
        return [measured,
                f"It was reporting again at the last report ({clock_text(view.get('asked_utc'))}), without a failure "
                f"for {duration_text(view.get('reporting_ms'))} of arriving video so far; the period ends once that "
                f"reaches {recovery}. {UNKNOWN_MEANWHILE}"]
    if state == ENDED:
        return [measured,
                f"It reported without a failure from {clock_text(view.get('reported_since_utc'))}, and the period "
                f"ended at {clock_text(view.get('ended_utc'))}, once it had done so for {recovery} of arriving video. "
                f"{UNKNOWN_MEANWHILE}"]
    if state == RUN_STOPPED and view.get("reported_since_utc") is None:
        return [measured,
                f"The run stopped while detection still could not report; its latest frame was at "
                f"{clock_text(view.get('ended_utc'))}, so how long the period lasted is not known. {UNKNOWN_MEANWHILE}"]
    if state == RUN_STOPPED:
        return [measured,
                f"It was reporting again from {clock_text(view.get('reported_since_utc'))}, but the run stopped at "
                f"{clock_text(view.get('ended_utc'))}, before {recovery} of arriving video without a failure, so "
                f"whether the period was over is not known. {UNKNOWN_MEANWHILE}"]
    opened = (f"Person detection could not report: at least {_measured(view)} from "
              f"{clock_text(view.get('since_utc'))}, as recorded when this incident opened.")
    if state == END_NOT_RECORDED:
        return [opened,
                "Its end is not recorded, and the runtime that observed it no longer follows it (it stopped or "
                f"restarted before detection had reported for {recovery} without a failure, or the record was lost), "
                f"so how long it lasted is not known. {UNKNOWN_MEANWHILE}"]
    return [opened, f"No end is recorded yet. {UNKNOWN_MEANWHILE}"]


def about_text(view: Mapping[str, Any]) -> str:
    """The rule in a paragraph, with the settings the case was observed under."""
    return ABOUT.format(grace=duration_text(view.get("grace_ms")), recovery=duration_text(view.get("recovery_ms")))


def detector_lines(health: Mapping[str, Any] | None, *, recorded: bool = False) -> list[str]:
    """The detector's health as the runtime last reported it (``DetectorHealth.view``, the status's
    ``components.detector.health``), in sentences for the health panel. Empty while no frame has failed in this run.
    ``recorded``: whether the incidents read with it hold the open period's case (a health case the running rule
    follows); only then is it called recorded, since its observation may still wait to be written, or be lost."""
    if not health:
        return []
    policy = health.get("policy") or {}
    grace = duration_text(_seconds_ms(policy.get("grace_s")))
    recovery = duration_text(_seconds_ms(policy.get("recovery_s")))
    state, incident = health.get("state"), health.get("incident")
    since, asked = clock_text(health.get("since_utc")), clock_text(health.get("asked_utc"))
    again = (f"Person detection was reporting again at the last report ({asked}), without a failure for "
             f"{duration_text(health.get('reporting_ms'))} of arriving video so far, after {_measured(health)}")
    lines = []
    if state == FAILING and incident:
        lines.append(
            f"Person detection could not report on {_newest(health)}: {_measured(health)} so far, from {since}. "
            + (f"It has reached {grace} and is recorded as a health incident (see Incidents)." if recorded else
               f"It has reached {grace}, which makes it a health incident, but no record of it is among the incidents "
               "read here (it may still be waiting to be written)."))
    elif state == FAILING:
        lines.append(
            f"Person detection could not report on {_newest(health)}: {_measured(health)} within the latest "
            f"{recovery}, from {since}. Not an incident yet: one is recorded once that time reaches {grace}.")
    elif state == RECOVERING and incident:
        lines.append(f"{again} from {since}. Its period ends once that reaches {recovery}.")
    elif state == RECOVERING:
        lines.append(f"{again} within the latest {recovery}, from {since}. Not an incident: it stays a brief failure "
                     f"unless the time without a usable result reaches {grace} within {recovery}.")
    brief = health.get("brief") or {}
    if brief.get("count"):
        count, frames = brief["count"], brief.get("frames")
        lines.append(
            f"{count} brief {'failure' if count == 1 else 'failures'} of person detection in this run ({frames} "
            f"{'frame' if frames == 1 else 'frames'} without a usable result), the latest failure at "
            f"{clock_text(brief.get('last_utc'))}: under {grace} within {recovery}, so counted here and not recorded "
            "as an incident.")
    periods = health.get("periods")
    if periods:
        lines.append(f"{periods} {'period' if periods == 1 else 'periods'} without usable detection in this run "
                     f"reached {grace} within {recovery}, the threshold for a health incident.")
    return lines
