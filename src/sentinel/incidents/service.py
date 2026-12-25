"""The incident transaction (guide chapter 10; V2-14, demo form).

``record()`` turns one rule observation into durable state in one SQLite
transaction:

    BEGIN IMMEDIATE
      deduplicate the observation ID (a repeated observation changes nothing)
      create the incident, or join the correlated open one with a revision check
      append evidence and, for a new incident, the opening transition
      insert outbox rows, UNIQUE(incident, channel, policy_revision, message_kind)
    COMMIT

Only after it returns may the caller acknowledge the observation. If the
process dies after COMMIT but before that, the retried observation is a
duplicate and creates nothing new. A duplicate also says whether what is
stored under that ID is this observation (``RecordResult.same``, beta.2 S9):
the durable queue removes a replayed observation only when it is, and keeps
one whose ID is stored with other content.

Correlation: an ENTERED observation joins the latest incident with the same
camera, rule kind and zone when that incident is unresolved, was opened under
the same rule revision, and its latest observation is from the same boot and
at most ``merge_window`` earlier on the monotonic clock (tracker ID switches
and several people make several episodes of one condition). Otherwise it opens
a new incident, linked to that latest one. An incident therefore holds
evidence of one rule definition (beta.2 E22): the first entry after a zone is
edited opens a linked successor, however soon it comes, and so does the first
after the edit is reverted. Only the latest incident with the key (the one
recorded last, whatever the wall clock says) is ever a candidate, whatever its
status, so an earlier one is never taken up again, not even when the latest
was resolved or dismissed. The stored
correlation key is unchanged (camera, kind, zone): the link runs through
every revision of a zone. Joining never adds severities together: the incident keeps the
highest severity it has seen, and a rise is notified once per level. An ENDED
observation is evidence on the incident its episode joined; it does not change
the incident's status (acknowledged is not resolved, guide ch. 9).

Notification (beta.2 S1/T2): only an observation that may notify
(``IncidentSignal.notifiable``) queues outbox rows, and the decision is made
here, where they are queued. The incident keeps ``notifiable_severity``, the
highest severity such evidence has supported: its first notice is "opened",
each rise above it is "escalated-<severity>", and both are subject to the
channel policy's threshold. When an earlier build already queued an "opened"
row of the incident and policy for evidence that may not notify (beta.1 did,
for the scene model's advisories), the first notice is "opened-<severity>", a
kind no earlier build wrote, so that it is not dropped as a repeat of that
row. Evidence that may not notify (an advisory no detector confirmed) still
creates, joins and raises the incident the device shows, and queues nothing:
an incident that has only such evidence stays local (``notifiable_severity``
NULL).

Lifecycle (guide ch. 9): candidate -> open -> acknowledged -> resolved, and
dismissed from any unresolved state. Rule observations open incidents
directly: their persistence already happened in the rule. Operators move
incidents with an expected revision, so a stale screen cannot overwrite a newer
change. ``acknowledge()`` is the operator's idempotent acknowledgment: it
reads and moves the incident in one transaction, and a repeat changes nothing.

Enrichment (V2-28): ``annotate()`` appends worker evidence (a scene report, a
timeout, a skipped job) to the one incident it was requested for, whatever its
age or the incident's status. It never creates, joins, escalates, notifies or
moves an incident; evidence that names no incident is not stored here.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from ..config import IncidentsConfig, NotificationsConfig
from ..contracts import Applicability, Evidence
from ..media.clock import Clock, require_utc
from ..rules.scene_hazard import Severity
from ..storage.database import Database
from .signals import MAX_PAYLOAD_CHARS, SEVERITY_RANK, IncidentSignal, SignalPhase

UNRESOLVED = ("candidate", "open", "acknowledged")
PRIORITY = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}  # lower is more urgent


class IncidentStatus(str, Enum):
    CANDIDATE = "candidate"
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


ALLOWED_TRANSITIONS: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.CANDIDATE: frozenset({IncidentStatus.OPEN, IncidentStatus.DISMISSED}),
    IncidentStatus.OPEN: frozenset({IncidentStatus.ACKNOWLEDGED, IncidentStatus.RESOLVED, IncidentStatus.DISMISSED}),
    IncidentStatus.ACKNOWLEDGED: frozenset({IncidentStatus.RESOLVED, IncidentStatus.DISMISSED}),
    IncidentStatus.RESOLVED: frozenset(),
    IncidentStatus.DISMISSED: frozenset(),
}


class IncidentError(Exception):
    pass


class UnknownIncident(IncidentError):
    pass


class RevisionConflict(IncidentError):
    """The incident changed since the caller read it; reload and decide again."""


class InvalidTransition(IncidentError):
    pass


class RecordOutcome(str, Enum):
    CREATED = "created"
    JOINED = "joined"
    ENDED_NOTED = "ended_noted"
    DUPLICATE = "duplicate"  # seen before: nothing changed
    IGNORED = "ignored"  # an ENDED whose episode never reached an incident


@dataclass(frozen=True)
class RecordResult:
    outcome: RecordOutcome
    incident_id: str | None
    revision: int | None
    outbox_ids: tuple[int, ...] = ()
    # Beta.2 S9, for a DUPLICATE only: whether what is stored under this observation ID is this observation (its
    # evidence row equals it; for an end whose episode never reached an incident, of which only the ID is stored:
    # that it is such an end). None for every other outcome.
    same: bool | None = None


class AnnotationOutcome(str, Enum):
    ANNOTATED = "annotated"
    DUPLICATE = "duplicate"  # this evidence ID is already stored: nothing changed
    NO_INCIDENT = "no_incident"  # periodic evidence names no incident: not stored
    UNKNOWN_INCIDENT = "unknown_incident"
    OTHER_CAMERA = "other_camera"  # the evidence is about another camera's frame
    TOO_LARGE = "too_large"


@dataclass(frozen=True)
class AnnotationResult:
    outcome: AnnotationOutcome
    incident_id: str | None
    revision: int | None = None


@dataclass(frozen=True)
class Annotation:
    evidence_id: str
    kind: str
    status: str
    applicability: Applicability
    observed_utc: str
    payload: str


@dataclass(frozen=True)
class Acknowledgment:
    """An operator's acknowledgment: the latest transition to acknowledged."""

    at_utc: str
    actor: str
    reason: str
    revision: int


class AcknowledgeOutcome(str, Enum):
    ACKNOWLEDGED = "acknowledged"
    ALREADY_ACKNOWLEDGED = "already_acknowledged"  # nothing changed


@dataclass(frozen=True)
class AcknowledgeResult:
    outcome: AcknowledgeOutcome
    incident_id: str
    revision: int
    acknowledgment: Acknowledgment | None  # None only for a database edited outside Sentinel


def latest_acknowledgment(c: sqlite3.Connection, incident_id: str) -> Acknowledgment | None:
    """The incident's latest acknowledgment, from its transitions; None if it was never acknowledged."""
    row = c.execute(
        """SELECT at_utc, actor, reason, revision FROM incident_transitions
           WHERE incident_id = ? AND to_status = 'acknowledged' ORDER BY transition_seq DESC LIMIT 1""",
        (incident_id,),
    ).fetchone()
    return None if row is None else Acknowledgment(*row)


@dataclass(frozen=True)
class NotificationPolicy:
    channels: tuple[str, ...]
    min_severity: Severity
    revision: str

    @classmethod
    def from_config(cls, config: NotificationsConfig) -> NotificationPolicy:
        return cls(tuple(config.channels), Severity(config.min_severity), config.revision)

    def notifies(self, severity: Severity) -> bool:
        return SEVERITY_RANK[severity] >= SEVERITY_RANK[self.min_severity]


@dataclass(frozen=True)
class Incident:
    incident_id: str
    camera_id: str
    kind: str
    zone_id: str | None
    severity: Severity
    status: IncidentStatus
    revision: int
    title: str
    linked_incident_id: str | None
    first_observed_utc: str
    last_observed_utc: str
    notifiable_severity: Severity | None = None  # highest severity from evidence that may notify; None: local only


def utc_text(value: datetime) -> str:
    """Fixed-width UTC text, so it sorts in time order."""
    return require_utc(value).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class IncidentService:
    def __init__(
        self,
        db: Database,
        clock: Clock,
        *,
        incidents: IncidentsConfig,
        notifications: NotificationsConfig,
        new_id: Callable[[datetime], str] | None = None,
    ) -> None:
        self._db = db
        self._clock = clock
        self._merge_window_ns = incidents.merge_window_ns
        self._policy = NotificationPolicy.from_config(notifications)
        self._new_id = new_id or (lambda now: f"inc-{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:12]}")

    # ------------------------------------------------------------ rule input

    def record(self, signal: IncidentSignal) -> RecordResult:
        now = self._clock.utc_now()
        with self._db.write() as c:
            seen = c.execute(
                "SELECT incident_id FROM observations WHERE observation_id = ?", (signal.observation_id,)
            ).fetchone()
            if seen is not None:
                revision = None if seen[0] is None else self._load(c, seen[0]).revision
                return RecordResult(RecordOutcome.DUPLICATE, seen[0], revision, same=self._same(c, signal, seen[0]))
            if signal.phase is SignalPhase.ENDED:
                return self._note_end(c, signal, now)
            incident = self._correlated(c, signal)
            if incident is None:
                return self._create(c, signal, now)
            return self._join(c, incident, signal, now)

    @staticmethod
    def _same(c: sqlite3.Connection, signal: IncidentSignal, incident_id: str | None) -> bool:
        """Beta.2 S9: whether the observation stored under ``signal``'s ID is ``signal`` (read only)."""
        if incident_id is None:  # stored as an end that reached no incident: its ID alone, and no evidence
            return signal.phase is SignalPhase.ENDED
        row = c.execute(
            """SELECT kind, phase, severity, observed_utc, reason, payload FROM incident_evidence
               WHERE episode_id = ? AND observation_id = ?""",
            (signal.episode_id, signal.observation_id),
        ).fetchone()
        return row is not None and tuple(row) == (
            signal.kind, signal.phase.value, signal.severity.value, utc_text(signal.observed_utc), signal.reason,
            signal.payload)

    def _create(self, c: sqlite3.Connection, signal: IncidentSignal, now: datetime) -> RecordResult:
        incident_id = self._new_id(now)
        previous = c.execute(  # the latest with the key: recorded last (see _correlated), whatever the stamps say
            "SELECT incident_id FROM incidents WHERE correlation_key = ? ORDER BY rowid DESC LIMIT 1",
            (signal.correlation_key,),
        ).fetchone()
        observed, stamp = utc_text(signal.observed_utc), utc_text(now)
        c.execute(
            """INSERT INTO incidents (incident_id, camera_id, kind, zone_id, correlation_key, rule_revision,
                   severity, status, revision, title, linked_incident_id, first_observed_utc, last_observed_utc,
                   last_boot_id, last_mono_ns, created_utc, updated_utc, notifiable_severity)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'open', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                incident_id, signal.camera_id, signal.kind, signal.zone_id, signal.correlation_key,
                signal.rule_revision, signal.severity.value, signal.title,
                previous[0] if previous else None, observed, observed, signal.boot_id,
                signal.observed_mono_ns, stamp, stamp, signal.severity.value if signal.notifiable else None,
            ),
        )
        self._observation(c, signal, incident_id, RecordOutcome.CREATED, stamp)
        self._evidence(c, signal, incident_id)
        self._transition(c, incident_id, None, IncidentStatus.OPEN, 1, f"rule:{signal.observation_id}", signal.reason, stamp)
        outbox = self._notify(c, incident_id, signal.severity, ("opened",), stamp) if signal.notifiable else ()
        return RecordResult(RecordOutcome.CREATED, incident_id, 1, outbox)

    def _join(self, c: sqlite3.Connection, incident: sqlite3.Row, signal: IncidentSignal, now: datetime) -> RecordResult:
        old = Severity(incident["severity"])
        severity = signal.severity if SEVERITY_RANK[signal.severity] > SEVERITY_RANK[old] else old
        # What the channels may hear follows the evidence that may notify, not what the device shows: a rise that
        # only an unconfirmed advisory supports is not notified, and one a detector supports is, whichever came first.
        notified = None if incident["notifiable_severity"] is None else Severity(incident["notifiable_severity"])
        rises = signal.notifiable and (notified is None or SEVERITY_RANK[signal.severity] > SEVERITY_RANK[notified])
        notifiable = signal.severity if rises else notified
        stamp = utc_text(now)
        newer = signal.observed_mono_ns >= incident["last_mono_ns"]
        cursor = c.execute(
            """UPDATE incidents SET severity = ?, notifiable_severity = ?, last_observed_utc = ?, last_mono_ns = ?,
                   updated_utc = ?, revision = revision + 1
               WHERE incident_id = ? AND revision = ?""",
            (
                severity.value,
                None if notifiable is None else notifiable.value,
                utc_text(signal.observed_utc) if newer else incident["last_observed_utc"],
                signal.observed_mono_ns if newer else incident["last_mono_ns"],
                stamp,
                incident["incident_id"],
                incident["revision"],
            ),
        )
        if cursor.rowcount != 1:
            raise RevisionConflict(f"incident {incident['incident_id']} changed during the transaction")
        self._observation(c, signal, incident["incident_id"], RecordOutcome.JOINED, stamp)
        self._evidence(c, signal, incident["incident_id"])
        outbox: tuple[int, ...] = ()
        if rises:
            if notified is None:
                # The incident's first notice: it was local until now. An earlier build may have queued an "opened"
                # row of this incident and policy for evidence that may not notify (beta.1 did, for the scene
                # model's advisories: sent then, or dead or withdrawn by the upgrade), and the outbox holds one row
                # per incident, channel, policy and message kind. The first notice is not dropped as a repeat of
                # that row: on such a channel it is "opened-<severity>", a kind no earlier build wrote, and it reads
                # as an opening. "opened" is the only kind a released build wrote for an advisory: its candidates
                # were always a warning (VLM_ONLY_MAX_SEVERITY), so an advisory never rose.
                kinds: tuple[str, ...] = ("opened", f"opened-{signal.severity.value}")
            else:
                kinds = (f"escalated-{signal.severity.value}",)
            outbox = self._notify(c, incident["incident_id"], signal.severity, kinds, stamp)
        return RecordResult(RecordOutcome.JOINED, incident["incident_id"], incident["revision"] + 1, outbox)

    def _note_end(self, c: sqlite3.Connection, signal: IncidentSignal, now: datetime) -> RecordResult:
        stamp = utc_text(now)
        row = c.execute(
            "SELECT incident_id FROM incident_evidence WHERE episode_id = ? ORDER BY evidence_seq DESC LIMIT 1",
            (signal.episode_id,),
        ).fetchone()
        if row is None:
            self._observation(c, signal, None, RecordOutcome.IGNORED, stamp)
            return RecordResult(RecordOutcome.IGNORED, None, None)
        incident = self._load(c, row[0])
        cursor = c.execute(
            "UPDATE incidents SET updated_utc = ?, revision = revision + 1 WHERE incident_id = ? AND revision = ?",
            (stamp, incident.incident_id, incident.revision),
        )
        if cursor.rowcount != 1:
            raise RevisionConflict(f"incident {incident.incident_id} changed during the transaction")
        self._observation(c, signal, incident.incident_id, RecordOutcome.ENDED_NOTED, stamp)
        self._evidence(c, signal, incident.incident_id)
        return RecordResult(RecordOutcome.ENDED_NOTED, incident.incident_id, incident.revision + 1)

    def _correlated(self, c: sqlite3.Connection, signal: IncidentSignal) -> sqlite3.Row | None:
        cursor = c.cursor()
        cursor.row_factory = sqlite3.Row
        # The latest incident with the key, whatever its status: it alone is a candidate. If it is resolved or
        # dismissed, a new incident opens; an older unresolved one is never joined in its place (E22: after an edit
        # and a revert, the first definition's incident may still be open, with the reverted revision, and recent).
        # Latest is the one recorded last (rowid: incidents are only ever inserted, in the order they open), not the
        # one with the latest wall-clock stamp: the wall clock is for display and audit, and it can step back.
        row = cursor.execute(
            "SELECT * FROM incidents WHERE correlation_key = ? ORDER BY rowid DESC LIMIT 1",
            (signal.correlation_key,),
        ).fetchone()
        if row is None or row["status"] not in UNRESOLVED:
            return None
        if row["last_boot_id"] != signal.boot_id:
            return None  # monotonic times from another boot are not comparable: open a new incident
        if row["rule_revision"] != signal.rule_revision:
            return None  # E22: observed under another rule definition (the zone was edited): a linked successor
        if signal.observed_mono_ns - row["last_mono_ns"] > self._merge_window_ns:
            return None
        return row

    @staticmethod
    def _observation(
        c: sqlite3.Connection, signal: IncidentSignal, incident_id: str | None, outcome: RecordOutcome, stamp: str
    ) -> None:
        c.execute(
            "INSERT INTO observations (observation_id, incident_id, outcome, recorded_utc) VALUES (?, ?, ?, ?)",
            (signal.observation_id, incident_id, outcome.value, stamp),
        )

    @staticmethod
    def _evidence(c: sqlite3.Connection, signal: IncidentSignal, incident_id: str) -> None:
        c.execute(
            """INSERT INTO incident_evidence (incident_id, observation_id, episode_id, kind, phase, severity,
                   observed_utc, reason, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                incident_id, signal.observation_id, signal.episode_id, signal.kind, signal.phase.value,
                signal.severity.value, utc_text(signal.observed_utc), signal.reason, signal.payload,
            ),
        )

    @staticmethod
    def _transition(
        c: sqlite3.Connection,
        incident_id: str,
        old: IncidentStatus | None,
        new: IncidentStatus,
        revision: int,
        actor: str,
        reason: str,
        stamp: str,
    ) -> None:
        c.execute(
            """INSERT INTO incident_transitions (incident_id, from_status, to_status, revision, actor, reason, at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (incident_id, old.value if old else None, new.value, revision, actor, reason, stamp),
        )

    def _notify(
        self, c: sqlite3.Connection, incident_id: str, severity: Severity, message_kinds: tuple[str, ...], stamp: str
    ) -> tuple[int, ...]:
        """Queue at most one row per channel: under the first of ``message_kinds`` that the incident, channel and
        policy have no row of yet. One that exists is kept as it is (UNIQUE; a repeat is not queued again)."""
        if not self._policy.notifies(severity):
            return ()
        ids = []
        for channel in self._policy.channels:
            for message_kind in message_kinds:
                cursor = c.execute(
                    """INSERT OR IGNORE INTO outbox (incident_id, channel, policy_revision, message_kind, priority,
                           status, next_attempt_utc, budget_start_utc, created_utc, updated_utc)
                       VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)""",
                    (incident_id, channel, self._policy.revision, message_kind, PRIORITY[severity],
                     stamp, stamp, stamp, stamp),
                )
                if cursor.rowcount == 1:
                    ids.append(cursor.lastrowid)
                    break
        return tuple(ids)

    # ------------------------------------------------------------ enrichment

    def annotate(self, evidence: Evidence, applicability: Applicability) -> AnnotationResult:
        """Append ``evidence`` to the incident it names (V2-28).

        ``applicability`` is how the core routed it on arrival (current, expired,
        superseded epoch, ...); it is stored for display and changes nothing else.
        Status, severity, title, observation times and the outbox stay as they are;
        only the revision moves, as for an ENDED note, so a screen showing the
        incident without this evidence is stale. A repeated evidence ID (a retry
        after a crash) is a duplicate.
        """
        if evidence.incident_id is None:
            return AnnotationResult(AnnotationOutcome.NO_INCIDENT, None)
        incident_id = evidence.incident_id
        payload = evidence.model_dump_json()
        if len(payload) > MAX_PAYLOAD_CHARS:
            return AnnotationResult(AnnotationOutcome.TOO_LARGE, incident_id)
        stamp = utc_text(self._clock.utc_now())
        with self._db.write() as c:
            if c.execute(
                "SELECT 1 FROM incident_annotations WHERE evidence_id = ?", (evidence.evidence_id,)
            ).fetchone():
                return AnnotationResult(AnnotationOutcome.DUPLICATE, incident_id)
            try:
                incident = self._load(c, incident_id)
            except UnknownIncident:
                return AnnotationResult(AnnotationOutcome.UNKNOWN_INCIDENT, incident_id)
            if incident.camera_id != evidence.source.camera_id:
                return AnnotationResult(AnnotationOutcome.OTHER_CAMERA, incident_id)
            c.execute(
                """INSERT INTO incident_annotations (evidence_id, incident_id, kind, status, producer,
                       producer_revision, applicability, observed_utc, recorded_utc, payload)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    evidence.evidence_id, incident_id, evidence.kind, evidence.status.value, evidence.producer,
                    evidence.producer_revision, applicability.value, utc_text(evidence.observed_utc), stamp, payload,
                ),
            )
            cursor = c.execute(
                "UPDATE incidents SET updated_utc = ?, revision = revision + 1 WHERE incident_id = ? AND revision = ?",
                (stamp, incident_id, incident.revision),
            )
            if cursor.rowcount != 1:
                raise RevisionConflict(f"incident {incident_id} changed during the transaction")
        return AnnotationResult(AnnotationOutcome.ANNOTATED, incident_id, incident.revision + 1)

    # ------------------------------------------------------------ operator actions

    def transition(
        self, incident_id: str, to: IncidentStatus, *, expected_revision: int, actor: str, reason: str
    ) -> int:
        """Move an incident; returns its new revision."""
        stamp = utc_text(self._clock.utc_now())
        with self._db.write() as c:
            incident = self._load(c, incident_id)
            if incident.revision != expected_revision:
                raise RevisionConflict(
                    f"incident {incident_id} is at revision {incident.revision}, not {expected_revision}"
                )
            return self._move(c, incident, to, actor, reason, stamp)

    def acknowledge(self, incident_id: str, *, actor: str, reason: str) -> AcknowledgeResult:
        """Record that an operator has seen an open incident; repeating it changes nothing.

        One write transaction reads the incident and moves it, so nothing can change it in between; the
        acknowledgment is its transition row (time, actor, reason). It changes only the status (open ->
        acknowledged) and the revision: no evidence, severity, outbox row or rule state, so no alert is sent or
        withdrawn. Acknowledged is not resolved: later observations still join the incident (guide ch. 9). An
        already acknowledged incident is returned as it is, with its first acknowledgment; any other status
        (candidate, resolved, dismissed) raises InvalidTransition. An unknown ID raises UnknownIncident.
        """
        stamp = utc_text(self._clock.utc_now())
        with self._db.write() as c:
            incident = self._load(c, incident_id)
            if incident.status is IncidentStatus.ACKNOWLEDGED:
                seen = latest_acknowledgment(c, incident_id)
                return AcknowledgeResult(AcknowledgeOutcome.ALREADY_ACKNOWLEDGED, incident_id, incident.revision, seen)
            if IncidentStatus.ACKNOWLEDGED not in ALLOWED_TRANSITIONS[incident.status]:
                raise InvalidTransition(
                    f"incident {incident_id} is {incident.status.value}; only an open incident can be acknowledged"
                )
            revision = self._move(c, incident, IncidentStatus.ACKNOWLEDGED, actor, reason, stamp)
            seen = latest_acknowledgment(c, incident_id)
        return AcknowledgeResult(AcknowledgeOutcome.ACKNOWLEDGED, incident_id, revision, seen)

    def _move(
        self, c: sqlite3.Connection, incident: Incident, to: IncidentStatus, actor: str, reason: str, stamp: str
    ) -> int:
        """Change the status inside the caller's transaction, with the revision check; returns the new revision."""
        if to not in ALLOWED_TRANSITIONS[incident.status]:
            raise InvalidTransition(
                f"cannot move incident {incident.incident_id} from {incident.status.value} to {to.value}"
            )
        cursor = c.execute(
            "UPDATE incidents SET status = ?, revision = revision + 1, updated_utc = ? WHERE incident_id = ? AND revision = ?",
            (to.value, stamp, incident.incident_id, incident.revision),
        )
        if cursor.rowcount != 1:
            raise RevisionConflict(f"incident {incident.incident_id} changed during the transaction")
        self._transition(c, incident.incident_id, incident.status, to, incident.revision + 1, actor[:64], reason[:300], stamp)
        return incident.revision + 1

    # ------------------------------------------------------------ reads

    def incident(self, incident_id: str) -> Incident:
        with self._db.read() as c:
            return self._load(c, incident_id)

    def annotations(self, incident_id: str) -> tuple[Annotation, ...]:
        """The incident's annotations, oldest first."""
        with self._db.read() as c:
            rows = c.execute(
                """SELECT evidence_id, kind, status, applicability, observed_utc, payload FROM incident_annotations
                   WHERE incident_id = ? ORDER BY annotation_seq""",
                (incident_id,),
            ).fetchall()
        return tuple(Annotation(r[0], r[1], r[2], Applicability(r[3]), r[4], r[5]) for r in rows)

    @staticmethod
    def _load(c: sqlite3.Connection, incident_id: str) -> Incident:
        row = c.execute(
            """SELECT incident_id, camera_id, kind, zone_id, severity, status, revision, title, linked_incident_id,
                      first_observed_utc, last_observed_utc, notifiable_severity
               FROM incidents WHERE incident_id = ?""",
            (incident_id,),
        ).fetchone()
        if row is None:
            raise UnknownIncident(f"no incident {incident_id}")
        return Incident(
            incident_id=row[0], camera_id=row[1], kind=row[2], zone_id=row[3], severity=Severity(row[4]),
            status=IncidentStatus(row[5]), revision=row[6], title=row[7], linked_incident_id=row[8],
            first_observed_utc=row[9], last_observed_utc=row[10],
            notifiable_severity=None if row[11] is None else Severity(row[11]),
        )
