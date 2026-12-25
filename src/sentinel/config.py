"""Typed Sentinel configuration (guide chapters 6 and 18).

Invalid configuration fails before anything starts, with one line per problem
naming where it is. Credentials never belong in this file; later slices will
reference secrets by ID.
"""

from __future__ import annotations

import contextlib
import difflib
import fcntl
import hashlib
import json
import os
import re
import stat
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, get_args, get_origin

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from .adapters import AdapterManifest, check_unique_ids
from .contracts import Identifier
from .identity.continuity import ContinuityPolicy
from .identity.retention import RetentionPolicy
from .media.clock import NS_PER_SECOND
from .redaction import redact_line
from .rules.geometry import Anchor, polygon_problem
from .rules.schedule import Schedule, load_timezone, parse_hhmm

CONFIG_VERSION = 1

Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]

# Route B (session 116, part 15): the stream profiles. "sub" is the default and the rollback; "main_single" stays a
# validation-run configuration until a validation run passes on it.
STREAM_SUB = "sub"
STREAM_MAIN_SINGLE = "main_single"
# The working copy's size under main_single: the substream's own, so the tracker, scene, chat and preview keep the
# geometry they were validated with (the substream is the camera's squeeze of the main stream's whole picture,
# dr-20261105T085421Z).
WORKING_SIZE = (640, 480)


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class CameraConfig(_Section):
    id: Identifier


class CaptureConfig(_Section):
    """Camera ingest (V2-05 demo form: OpenCV/FFmpeg software decode, D24). Proposed starting values.

    The stream URL comes from the SENTINEL_RTSP_URL environment variable, never this file.
    """

    open_timeout_s: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)] = 10.0
    # A connection that delivers no frame for this long is closed and reopened (new stream epoch).
    read_timeout_s: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)] = 5.0
    # Wait before reopening; doubles after each connection that delivered no frame.
    reconnect_initial_s: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)] = 1.0
    reconnect_max_s: Annotated[float, Field(gt=0, le=300, allow_inf_nan=False)] = 15.0
    # FFmpeg frame threading delays each frame by up to (threads - 1) frames. The substream's (profile "sub").
    decode_threads: Annotated[int, Field(ge=1, le=4)] = 1
    # Route B (session 116, part 15). "sub": the substream, each decoded picture handed on as it is (the default and the
    # rollback). "main_single": the main stream; the tracker, scene, chat and preview get a WORKING_SIZE copy of each
    # whole picture, and the face stage cuts head windows from the decoded picture itself (identity.window_stage).
    # SENTINEL_RTSP_URL must name the stream the profile expects: under main_single a decoded picture not larger than
    # WORKING_SIZE is refused at ingest. main_single runs only in --face-validation runs until one passes.
    stream_profile: Literal["sub", "main_single"] = STREAM_SUB
    # FFmpeg threads for the main stream under main_single; 2 is the initial candidate, an estimate until measured with
    # the runtime's other work (dr-20261105T085421Z, decoding only: 0.734 cores with 2 threads, 0.562 with 1;
    # st-20261106T080730Z: a delivery step every 4.0 s with 1 thread, not seen with 2).
    main_decode_threads: Annotated[int, Field(ge=1, le=4)] = 2

    @field_validator("reconnect_max_s")
    @classmethod
    def _max_at_least_initial(cls, value: float, info: ValidationInfo) -> float:
        initial = info.data.get("reconnect_initial_s")
        if initial is not None and value < initial:
            raise ValueError(f"must be at least reconnect_initial_s ({value} < {initial})")
        return value

    @property
    def stream_decode_threads(self) -> int:
        """The decoder threads for the configured profile's stream."""
        return self.main_decode_threads if self.stream_profile == STREAM_MAIN_SINGLE else self.decode_threads


class FreshnessConfig(_Section):
    """Guide chapter 6 starting targets, to be verified on the actual network."""

    stale_after_s: Seconds = 2.0
    offline_after_s: Seconds = 10.0
    track_expiry_s: Seconds = 1.0

    @field_validator("offline_after_s")
    @classmethod
    def _offline_after_stale(cls, value: float, info: ValidationInfo) -> float:
        stale = info.data.get("stale_after_s")
        if stale is not None and value <= stale:
            raise ValueError(f"must be greater than stale_after_s ({value} <= {stale})")
        return value

    @property
    def stale_after_ns(self) -> int:
        return round(self.stale_after_s * NS_PER_SECOND)

    @property
    def offline_after_ns(self) -> int:
        return round(self.offline_after_s * NS_PER_SECOND)

    @property
    def track_expiry_ns(self) -> int:
        return round(self.track_expiry_s * NS_PER_SECOND)


class SceneConfig(_Section):
    """Scene lane (VLM) timing. Proposed starting values; measure latency on the device (V2-26)."""

    interval_s: Seconds = 4.0  # between periodic scene checks, with or without people (v1: 4 s)
    job_timeout_s: Seconds = 8.0  # from the source frame's ingest to the job deadline
    evidence_ttl_s: Seconds = 10.0  # how long an on-time report stays current

    @field_validator("evidence_ttl_s")
    @classmethod
    def _ttl_covers_timeout(cls, value: float, info: ValidationInfo) -> float:
        timeout = info.data.get("job_timeout_s")
        if timeout is not None and value < timeout:
            raise ValueError(
                f"must be at least job_timeout_s ({value} < {timeout}); "
                "otherwise results that meet their deadline are already expired"
            )
        return value

    @property
    def interval_ns(self) -> int:
        return round(self.interval_s * NS_PER_SECOND)

    @property
    def job_timeout_ns(self) -> int:
        return round(self.job_timeout_s * NS_PER_SECOND)

    @property
    def evidence_ttl_ns(self) -> int:
        return round(self.evidence_ttl_s * NS_PER_SECOND)


class SceneServerConfig(_Section):
    """The llama-server behind the demo scene adapter (V2-26 demo form; D41, D42).

    It always listens on 127.0.0.1, and its model flags are fixed in code (the
    provisional demo profile's plus ``--cache-ram 0``); nothing here changes either.
    """

    port: Annotated[int, Field(ge=1024, le=65535)] = 18081
    # Bounds each blocking HTTP step of one request. At least scene.job_timeout_s, so the
    # job deadline decides what is on time; a reply after it only annotates history.
    request_timeout_s: Annotated[float, Field(gt=0, le=120, allow_inf_nan=False)] = 20.0


class HazardConfig(_Section):
    """Fire/smoke candidates from scene reports; VLM-only candidates are capped at warning."""

    confirmations: Annotated[int, Field(ge=2, le=10)] = 2
    max_gap_s: Seconds = 12.0  # between the source frames of consecutive positive reports

    @property
    def max_gap_ns(self) -> int:
        return round(self.max_gap_s * NS_PER_SECOND)


class IdentityConfig(_Section):
    """Face association and identity policy. Starting values; calibrate on held-out identities (V2-25)."""

    # Cosine similarity, not a probability. 0.70 is DeepFace 0.0.99's pretuned Facenet512 value (cosine distance
    # 0.30, config/threshold.py, verified when distance <= threshold); uncalibrated for this camera and these people.
    match_threshold: Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)] = 0.70
    margin: Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)] = 0.05  # uncalibrated starting value
    min_quality: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0.6  # YuNet confidence; uncalibrated
    confirmations: Annotated[int, Field(ge=1, le=5)] = 2
    vote_ttl_s: Seconds = 30.0
    head_fraction: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)] = 0.4
    min_face_inside: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)] = 0.6
    # The 1 Hz face path (V2-25 demo form, D34); starting values: face p99 was 989 ms in the replay profile.
    face_interval_s: Seconds = 1.0  # between face ticks, in frame time
    face_pending_max_age_s: Seconds = 2.0  # a waiting frame older than this is not analysed
    face_result_max_age_s: Seconds = 3.0  # a result for an older frame is rejected; also the "fresh" window
    # D97, the continuity rule (used only by ``sentinel run --face-continuity``, a validation run): PROPOSED starting
    # values, unvalidated on the device (identity.continuity)
    continuity_max_gap_s: Seconds = 0.5  # a track missing from a processed frame for longer than this breaks
    continuity_overlap_iou: Annotated[float, Field(gt=0, lt=1, allow_inf_nan=False)] = 0.3  # two boxes meeting break
    continuity_min_step_iou: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)] = 0.4  # a jump breaks
    continuity_retention_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = 120.0  # votes' bound
    # Track retention (session 116, part 28; used only by ``sentinel run --identity-retention``, a validation run):
    # PROPOSED starting values, unvalidated, chosen with reference to one saved run that diagnoses and does not validate
    # them (identity.retention). The continuity_* values above still decide what a break is; the raw votes keep vote_ttl_s.
    retention_max_since_match_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = 300.0  # the bound
    retention_contradiction_votes: Annotated[int, Field(ge=1, le=120)] = 10
    retention_contradiction_span_s: Annotated[float, Field(gt=0, le=600, allow_inf_nan=False)] = 10.0
    retention_min_face_width_fraction: Annotated[float, Field(ge=0, lt=1, allow_inf_nan=False)] = 0.03
    # Part 28, for chat's "who is in the room" answer only: the display label the operator gives an enrolment (its
    # opaque identity ID -> label). Empty by default, and then an enrolled person is "an enrolled person". A label is
    # shown in that answer and nowhere else: never in the status, the records or a log.
    display_labels: Annotated[
        dict[Identifier, Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]],
        Field(max_length=16)] = {}

    @model_validator(mode="after")
    def _face_bounds(self) -> IdentityConfig:
        if not self.face_pending_max_age_s <= self.face_result_max_age_s:
            raise ValueError("face_pending_max_age_s must not exceed face_result_max_age_s")
        if not self.continuity_overlap_iou < self.continuity_min_step_iou:
            raise ValueError("continuity_overlap_iou must be below continuity_min_step_iou (they cover each other)")
        if not self.face_result_max_age_s < self.continuity_retention_s:
            raise ValueError("continuity_retention_s must exceed face_result_max_age_s")
        if not self.face_result_max_age_s < self.retention_max_since_match_s:
            raise ValueError("retention_max_since_match_s must exceed face_result_max_age_s")
        if not self.retention_contradiction_span_s <= self.retention_max_since_match_s:
            raise ValueError("retention_contradiction_span_s must not exceed retention_max_since_match_s")
        return self

    def continuity_policy(self) -> ContinuityPolicy:
        """D97: the continuity rule from these values."""
        return ContinuityPolicy(max_gap_ns=round(self.continuity_max_gap_s * NS_PER_SECOND),
                                overlap_iou=self.continuity_overlap_iou,
                                min_step_iou=self.continuity_min_step_iou,
                                retention_ns=round(self.continuity_retention_s * NS_PER_SECOND))

    def retention_policy(self) -> RetentionPolicy:
        """Session 116, part 28: the track-retention rule from these values (PROPOSED). A conflict needs what the raw rule
        needs to report a different identity: identity.confirmations votes for it, all within identity.vote_ttl_s."""
        return RetentionPolicy(max_since_match_ns=round(self.retention_max_since_match_s * NS_PER_SECOND),
                               contradiction_votes=self.retention_contradiction_votes,
                               contradiction_span_ns=round(self.retention_contradiction_span_s * NS_PER_SECOND),
                               min_face_width_fraction=self.retention_min_face_width_fraction,
                               conflict_votes=self.confirmations,
                               conflict_window_ns=self.vote_ttl_ns)

    @property
    def vote_ttl_ns(self) -> int:
        return round(self.vote_ttl_s * NS_PER_SECOND)

    @property
    def face_interval_ns(self) -> int:
        return round(self.face_interval_s * NS_PER_SECOND)

    @property
    def face_pending_max_age_ns(self) -> int:
        return round(self.face_pending_max_age_s * NS_PER_SECOND)

    @property
    def face_result_max_age_ns(self) -> int:
        return round(self.face_result_max_age_s * NS_PER_SECOND)


ZoneId = Annotated[str, Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class ScheduleWindowConfig(_Section):
    """Daily local-time window [start, end); an end not after the start spans midnight."""

    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _time_of_day(cls, value: str) -> str:
        parse_hhmm(value)
        return value

    @field_validator("end")
    @classmethod
    def _not_empty(cls, value: str, info: ValidationInfo) -> str:
        if info.data.get("start") == value:
            raise ValueError("must differ from start; omit the schedule for a rule that is always active")
        return value


class ScheduleConfig(_Section):
    timezone: str  # IANA name, e.g. Asia/Kolkata
    windows: list[ScheduleWindowConfig] = Field(min_length=1, max_length=8)

    @field_validator("timezone")
    @classmethod
    def _iana(cls, value: str) -> str:
        load_timezone(value)
        return value

    def build(self) -> Schedule:
        return Schedule.parse(self.timezone, [(w.start, w.end) for w in self.windows])


class LineConfig(_Section):
    """A zone's optional threshold line (beta.2 doorway batch; ``rules.line``): a finite segment across the way in,
    with one side named inside. It raises no alert and changes nothing the zone's rule counts: a confirmed crossing
    says how a presence began or ended. ``dead_band`` is a PROPOSED starting value."""

    # The segment's two ends [x, y], fractions of the whole picture as a zone's corners are.
    a: Annotated[list[Fraction], Field(min_length=2, max_length=2)]
    b: Annotated[list[Fraction], Field(min_length=2, max_length=2)]
    # Which side is inside, as one looks along the line from a to b on the picture. Swapping it reverses the direction.
    inside: Literal["left", "right"] = "left"
    # A point within this distance of the line (in fractions of the picture) is on neither side.
    dead_band: Annotated[float, Field(ge=0.0, le=0.2, allow_inf_nan=False)] = 0.01

    @model_validator(mode="after")
    def _long_enough(self) -> LineConfig:
        length = ((self.a[0] - self.b[0]) ** 2 + (self.a[1] - self.b[1]) ** 2) ** 0.5
        if length < LINE_MIN_LENGTH:
            raise ValueError(f"the threshold line's two ends are closer than {LINE_MIN_LENGTH:g} of the picture")
        if length <= 2 * self.dead_band:
            raise ValueError("the threshold line is not longer than twice its dead band")
        return self


LINE_MIN_LENGTH = 0.02


class ZoneConfig(_Section):
    """A zone rule over current person tracks (guide ch. 9). Starting values; calibrate on labelled replays (V2-07)."""

    zone_id: ZoneId
    rule: Literal["restricted", "dwell"] = "restricted"
    # Normalized native-image points [x, y]; x to the right, y downwards.
    polygon: list[Annotated[list[Fraction], Field(min_length=2, max_length=2)]]
    anchor: Literal["bottom_center", "center"] = "bottom_center"
    # restricted: how long a person must be seen in the zone before it counts as an entry;
    # dwell: how long before it counts as dwelling.
    min_duration_s: Seconds = 1.0
    # How long a person may be unseen in the zone (out of it, predicted only, or outside
    # the schedule) before the presence ends.
    gap_tolerance_s: Seconds = 1.0
    severity: Literal["info", "warning", "critical"] = "warning"
    schedule: ScheduleConfig | None = None  # None: always active
    enabled: bool = True
    # Beta.2 doorway batch: an optional threshold line (None: none, as every zone before it). A zone without one is
    # written, and named by its revision, exactly as before the field existed (``dumped``, ``revision``).
    line: LineConfig | None = None

    @field_validator("polygon")
    @classmethod
    def _simple_polygon(cls, value: list[list[float]]) -> list[list[float]]:
        problem = polygon_problem([(x, y) for x, y in value])
        if problem is not None:
            raise ValueError(problem)
        return value

    @property
    def points(self) -> tuple[tuple[float, float], ...]:
        return tuple((x, y) for x, y in self.polygon)

    @property
    def anchor_kind(self) -> Anchor:
        return Anchor(self.anchor)

    @property
    def min_duration_ns(self) -> int:
        return round(self.min_duration_s * NS_PER_SECOND)

    @property
    def gap_tolerance_ns(self) -> int:
        return round(self.gap_tolerance_s * NS_PER_SECOND)

    @property
    def revision(self) -> str:
        """Changes whenever any setting of this zone changes; recorded with its observations. A zone without a
        threshold line has the revision it had before lines existed: the line is part of it only when there is one."""
        text = self.model_dump_json() if self.line is not None else self.model_dump_json(exclude={"line"})
        return hashlib.sha256(text.encode()).hexdigest()[:12]

    def dumped(self) -> dict[str, Any]:
        """This zone as it is written to the saved zones file: every field, and ``line`` only when there is one, so
        that a list without lines is the file an earlier build wrote and reads."""
        return self.model_dump(mode="json") if self.line is not None else self.model_dump(mode="json", exclude={"line"})


class IncidentsConfig(_Section):
    """How rule observations become incidents (guide ch. 9 and 10). Proposed starting value."""

    # A new observation of the same rule and zone within this long of the incident's
    # latest one, in the same boot, joins that open incident instead of opening another.
    merge_window_s: Seconds = 120.0

    @property
    def merge_window_ns(self) -> int:
        return round(self.merge_window_s * NS_PER_SECOND)


class NotificationsConfig(_Section):
    """External notification channels; all disabled unless listed (guide ch. 10)."""

    channels: list[Literal["telegram"]] = Field(default_factory=list, max_length=4)
    min_severity: Literal["info", "warning", "critical"] = "warning"
    # Delivery (guide ch. 10). Proposed starting values; they do not change the policy revision.
    lease_s: Seconds = 60.0  # a worker that holds a row longer is presumed dead; the row is retried
    request_timeout_s: Seconds = Field(default=10.0, validate_default=True)  # must stay well below lease_s
    max_attempts: Annotated[int, Field(ge=1, le=50)] = 8
    max_age_s: Seconds = 6 * 3600.0  # older undelivered rows are dead-lettered
    backoff_base_s: Seconds = 5.0
    backoff_max_s: Seconds = 600.0
    starvation_s: Seconds = 300.0  # rows due this long are served before newer urgent ones

    @field_validator("request_timeout_s")
    @classmethod
    def _timeout_inside_lease(cls, value: float, info: ValidationInfo) -> float:
        lease = info.data.get("lease_s")
        if lease is not None and value * 2 > lease:
            raise ValueError(f"must be at most half of lease_s ({value} > {lease} / 2)")
        return value

    @field_validator("channels")
    @classmethod
    def _unique_channels(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("each channel may be listed once")
        return value

    @property
    def revision(self) -> str:
        """Policy revision recorded with each outbox row; a changed policy may notify again."""
        policy = {"channels": self.channels, "min_severity": self.min_severity}
        return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()[:12]


class SentinelConfig(_Section):
    config_version: Literal[1]
    camera: CameraConfig
    capture: CaptureConfig = Field(default_factory=CaptureConfig)
    freshness: FreshnessConfig = Field(default_factory=FreshnessConfig)
    scene: SceneConfig = Field(default_factory=SceneConfig)
    scene_server: SceneServerConfig = Field(default_factory=SceneServerConfig)
    hazard: HazardConfig = Field(default_factory=HazardConfig)
    identity: IdentityConfig = Field(default_factory=IdentityConfig)
    zones: list[ZoneConfig] = Field(default_factory=list, max_length=16)
    incidents: IncidentsConfig = Field(default_factory=IncidentsConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    # Optional adapters; core monitoring runs with none enabled (guide ch. 27).
    adapters: list[AdapterManifest] = Field(default_factory=list, max_length=32)

    @field_validator("adapters")
    @classmethod
    def _unique_adapter_ids(cls, value: list[AdapterManifest]) -> list[AdapterManifest]:
        check_unique_ids(value)
        return value

    @field_validator("zones")
    @classmethod
    def _unique_zone_ids(cls, value: list[ZoneConfig]) -> list[ZoneConfig]:
        seen: set[str] = set()
        for zone in value:
            if zone.zone_id in seen:
                raise ValueError(f"duplicate zone_id {zone.zone_id!r}")
            seen.add(zone.zone_id)
        return value

    @model_validator(mode="after")
    def _request_outlasts_job(self) -> SentinelConfig:
        timeout, job = self.scene_server.request_timeout_s, self.scene.job_timeout_s
        if timeout < job:
            raise ValueError(
                f"scene_server.request_timeout_s must be at least scene.job_timeout_s ({timeout} < {job})"
            )
        return self


class ConfigError(Exception):
    """Configuration could not be loaded; ``problems`` has one entry per issue."""

    def __init__(self, source: str, problems: list[str]) -> None:
        self.source = source
        self.problems = problems
        count = f"{len(problems)} problem" + ("" if len(problems) == 1 else "s")
        details = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(f"{source}: invalid configuration ({count})\n{details}")


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys; PyYAML otherwise keeps the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in seen
            except TypeError:  # unhashable key: the base class reports it
                continue
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def load_config(path: str | os.PathLike[str], *, saved_zones: bool = False) -> SentinelConfig:
    """The configuration in the file at ``path``. ``saved_zones`` (beta.2 S3; `sentinel run` and `sentinel config
    validate`): when the dashboard's saved zones file lies beside it (``saved_zones_path``), that file's list is the
    configuration's zones, in place of the file's own ``zones:`` list (see ``load_with_zones``)."""
    if saved_zones:
        return load_with_zones(path).config
    source = os.fspath(path)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(source, [f"cannot read file ({exc.strerror or exc})"]) from None
    except UnicodeDecodeError:
        raise ConfigError(source, ["file is not valid UTF-8"]) from None
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise ConfigError(source, [_describe_yaml_error(exc)]) from None
    return parse_config({} if data is None else data, source=source)


def parse_config(data: object, *, source: str = "<config>") -> SentinelConfig:
    if not isinstance(data, Mapping):
        raise ConfigError(
            source, [f"top level must be a mapping of settings, not {type(data).__name__}"]
        )
    try:
        return SentinelConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(source, [_describe(error) for error in exc.errors()]) from None


def _describe_yaml_error(exc: yaml.YAMLError) -> str:
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", None) or str(exc)
    if mark is None:
        return f"YAML error: {problem}"
    return f"YAML error at line {mark.line + 1}, column {mark.column + 1}: {problem}"


def _describe(error: Mapping[str, Any]) -> str:
    loc = tuple(error["loc"])
    where = ".".join(str(part) for part in loc) or "<top level>"
    kind = error["type"]
    if kind == "extra_forbidden":
        return f"{where}: unknown setting{_suggestion(loc)}"
    if kind == "missing":
        return f"{where}: required setting is missing"
    if kind == "value_error":
        return f"{where}: {error['ctx']['error']}"
    if kind == "literal_error" and loc == ("config_version",):
        return (
            f"{where}: unsupported version {_show(error['input'])}; "
            f"this build reads version {CONFIG_VERSION}"
        )
    return f"{where}: {error['msg']} (got {_show(error['input'])})"


def _suggestion(loc: tuple[Any, ...]) -> str:
    model: type[BaseModel] = SentinelConfig
    for part in loc[:-1]:
        if isinstance(part, int):  # an item of a list of sections, e.g. adapters[0]
            continue
        field = model.model_fields.get(part)
        annotation = field.annotation if field is not None else None
        if get_origin(annotation) is list:
            (annotation,) = get_args(annotation)
        if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
            return ""
        model = annotation
    matches = difflib.get_close_matches(str(loc[-1]), list(model.model_fields), n=1)
    return f" (did you mean {matches[0]!r}?)" if matches else ""


def _show(value: Any) -> str:
    """Short repr of an offending value with any URL credentials removed."""
    return redact_line(repr(value), limit=60)


# ---------------------------------------------------------------- zones saved from the dashboard (beta.2 S3)
#
# The tester's configuration file is never written by a program. Zones drawn in the dashboard's editor are kept in a
# file of their own beside it: for live.yaml, live.zones.json in the same folder. While that file exists, its list is
# the list of zones a launch starts with, whole: the ``zones:`` list of the configuration file is then not used (and
# `sentinel config validate`, the launcher and the dashboard say so). Deleting the file returns to the configuration
# file's own list. The editor starts from the zones in force, so nothing is lost at the first save.
#
# The file holds every zone complete (a ZoneConfig's own fields), so a zone the tester did not touch keeps every value,
# and with them its rule revision (the rule's identity in the incident records). It is written only by ``save_zones``:
# one writer at a time, composed from the list in force as it is on disk then, validated by the same code that will
# read it at the next launch (the file's own bytes are read back before they replace the old file), atomically, mode
# 0600, in a folder that is the user's own. A run never changes the zones it started with: a save takes effect at the
# next launch.

SAVED_ZONES_SCHEMA = "sentinel-zones/1"
SAVED_ZONES_MAX_BYTES = 262144  # sixteen zones of thirty-two corners are well under a tenth of it
MAX_ZONES = 16
ZONE_DECIMALS = 4  # a corner set from the page is kept to 1/10000 of the picture (finer than a pixel of it)
_ZONE_ENTRY_KEYS = frozenset({"zone_id", "from", "polygon", "enabled", "line"})
ZONE_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}"  # ZoneId, as one expression (the page's script has the same)
SAVED_UTC = r"(?:19[7-9]|2[0-9][0-9])[0-9]-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z"
ZONE_NAME_RULE = "a zone's name is 1 to 32 letters, digits, dots, hyphens or underscores, beginning with a letter or digit"
_SAVE_LOCK = threading.Lock()


class ZonesProblem(Exception):
    """A list of zones that cannot be saved, or a saved one that cannot be read: ``reason`` says why, in words for
    the tester (the validator's own, with nothing of the request but its numbers)."""

    def __init__(self, reason: str, *, conflict: bool = False, device: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.conflict = conflict  # the list in force changed since the caller read it
        self.device = device  # nothing is wrong with the list asked for: it could not be saved here, now


@dataclass(frozen=True)
class SavedZones:
    """The dashboard's saved zones file, as read."""

    path: Path
    saved_utc: str
    zones: tuple[ZoneConfig, ...]


@dataclass(frozen=True)
class LoadedZones:
    """A configuration with the zones a launch would start with: ``saved`` is the saved file when there is one (its
    list is then ``config.zones``); ``own`` is the configuration file's own list, used only without it."""

    config: SentinelConfig
    saved: SavedZones | None
    own: tuple[ZoneConfig, ...]


class _ZoneList(_Section):
    zones: list[ZoneConfig] = Field(max_length=MAX_ZONES)

    @field_validator("zones")
    @classmethod
    def _unique_zone_ids(cls, value: list[ZoneConfig]) -> list[ZoneConfig]:
        return SentinelConfig._unique_zone_ids(value)


def saved_zones_path(path: str | os.PathLike[str]) -> Path:
    """Where the zones saved from the dashboard are kept for the configuration file ``path``: beside it, named after
    it (live.yaml -> live.zones.json). The path is taken as given: a link is not followed to another folder."""
    given = Path(path)
    name = given.name
    for suffix in (".yaml", ".yml"):
        if name.lower().endswith(suffix) and len(name) > len(suffix):
            name = name[: -len(suffix)]
            break
    return given.with_name(name + ".zones.json")


def zones_digest(zones: Sequence[ZoneConfig]) -> str:
    """Names one list of zones: every zone's name and rule revision, in order. Equal exactly for equal lists."""
    text = "\n".join(f"{zone.zone_id} {zone.revision}" for zone in zones)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate key {key!r}")
        out[key] = value
    return out


def _validated_zones(items: object, source: str) -> tuple[ZoneConfig, ...]:
    try:
        return tuple(_ZoneList.model_validate({"zones": items}).zones)
    except ValidationError as exc:
        raise ConfigError(source, [_describe(error) for error in exc.errors()]) from None


def parse_saved_zones(raw: bytes, path: Path) -> SavedZones:
    """The saved zones file's content. ConfigError, naming that file, when it is not one this build reads."""
    source = os.fspath(path)
    remedy = f"delete {path.name} to return to the configuration file's own zones"
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except UnicodeDecodeError:
        raise ConfigError(source, [f"the saved zones file is not valid UTF-8 ({remedy})"]) from None
    except (ValueError, RecursionError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else "nested too deeply"
        raise ConfigError(source, [f"the saved zones file is not valid JSON: {detail[:120]} ({remedy})"]) from None
    if not isinstance(data, dict) or data.get("schema") != SAVED_ZONES_SCHEMA:
        raise ConfigError(source, [f"the saved zones file was not written by this revision (this build reads "
                                   f"{SAVED_ZONES_SCHEMA}; {remedy})"])
    if set(data) != {"schema", "saved_utc", "zones"} or not isinstance(data["saved_utc"], str):
        raise ConfigError(source, [f"the saved zones file holds exactly schema, saved_utc and zones ({remedy})"])
    if re.fullmatch(SAVED_UTC, data["saved_utc"]) is None:  # as save_zones writes it: it is printed and shown
        raise ConfigError(source, [f"the saved zones file's saved_utc is not a time as it is written there, "
                                   f"YYYY-MM-DDTHH:MM:SSZ ({remedy})"])
    return SavedZones(path, data["saved_utc"], _validated_zones(data["zones"], source))


def read_saved_zones(path: str | os.PathLike[str]) -> SavedZones | None:
    """The zones saved from the dashboard for the configuration file ``path``, or None when there is no such file.
    ConfigError, naming the saved file, when it is there and cannot be used. Only a regular file is read, and at most
    SAVED_ZONES_MAX_BYTES of it."""
    file = saved_zones_path(path)
    source = os.fspath(file)
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ConfigError(source, [f"the saved zones file cannot be read ({exc.strerror or type(exc).__name__})"]) from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ConfigError(source, ["the saved zones file is not a regular file"])
        chunks, size = [], 0
        while size <= SAVED_ZONES_MAX_BYTES:
            chunk = os.read(fd, SAVED_ZONES_MAX_BYTES + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError as exc:
        raise ConfigError(source, [f"the saved zones file cannot be read ({exc.strerror or type(exc).__name__})"]) from None
    finally:
        os.close(fd)
    if size > SAVED_ZONES_MAX_BYTES:
        raise ConfigError(source, [f"the saved zones file is larger than {SAVED_ZONES_MAX_BYTES} bytes"])
    return parse_saved_zones(b"".join(chunks), file)


def load_with_zones(path: str | os.PathLike[str]) -> LoadedZones:
    """The configuration at ``path`` with the zones a launch would start with. The configuration file is validated
    whole first, its own zones included, so that deleting the saved file always leaves a valid configuration; then
    the saved file, when there is one, whose list takes the place of the file's own."""
    own = load_config(path)
    saved = read_saved_zones(path)
    if saved is None:
        return LoadedZones(own, None, tuple(own.zones))
    return LoadedZones(own.model_copy(update={"zones": list(saved.zones)}), saved, tuple(own.zones))


def _corner(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:  # (NaN: not in it)
        raise ZonesProblem("a corner is two numbers, each a fraction of the picture from 0 to 1")
    return round(float(value), ZONE_DECIMALS) + 0.0  # (+ 0.0: never a negative zero)


def _line_entry(given: object, kept: LineConfig | None) -> dict[str, Any] | None:
    """The editor's threshold line for one zone: None (no line), or {"a": [x, y], "b": [x, y], "inside": "left" or
    "right"}; its ends are kept to ZONE_DECIMALS decimals, and its dead band is the saved line's (the page does not
    set it), or the default for a new one."""
    if given is None:
        return None
    if (not isinstance(given, dict) or set(given) != {"a", "b", "inside"} or given["inside"] not in ("left", "right")
            or not all(isinstance(given[end], list) and len(given[end]) == 2 for end in ("a", "b"))):
        raise ZonesProblem("a threshold line is its two ends, each [x, y], and which side is inside (left or right)")
    try:
        ends = {end: [_corner(given[end][0]), _corner(given[end][1])] for end in ("a", "b")}
    except ZonesProblem:
        raise ZonesProblem("a threshold line's end is two numbers, each a fraction of the picture from 0 to 1") from None
    if kept is not None and given["a"] == kept.a and given["b"] == kept.b:
        ends = {"a": list(kept.a), "b": list(kept.b)}  # the saved ends themselves, sent back: untouched (never rounded)
    return {**ends, "inside": given["inside"],
            "dead_band": kept.dead_band if kept is not None else LineConfig.model_fields["dead_band"].default}


def compose_zones(base: Sequence[ZoneConfig], entries: object) -> list[ZoneConfig]:
    """The list of zones the dashboard's editor asks for, made from the list in force (``base``).

    ``entries`` is the whole new list, in order; each entry is {"zone_id": the zone's name, "from": the name it has in
    ``base`` (null: a new zone), and optionally "polygon" and "enabled"}. A zone taken from ``base`` keeps every
    setting the entry does not give (its rule, tested point, times, severity, schedule, and its polygon and state when
    they are left out): untouched, it is the same zone, with the same rule revision. Corners given are kept to
    ZONE_DECIMALS decimals. A new zone is a restricted zone with the default settings. Every zone of ``base`` must be
    named by exactly one entry: from the page a zone can be disabled, not removed. ZonesProblem says what is wrong,
    in the zone validator's own words."""
    if not isinstance(entries, list) or len(entries) > MAX_ZONES:
        raise ZonesProblem(f"a list of at most {MAX_ZONES} zones is expected")
    current = {zone.zone_id: zone for zone in base}
    taken: set[str] = set()
    names: set[str] = set()
    composed: list[object] = []
    for index, entry in enumerate(entries):
        where = f"zone {index + 1}"
        if (not isinstance(entry, dict) or not {"zone_id", "from"} <= set(entry) or not set(entry) <= _ZONE_ENTRY_KEYS
                or not isinstance(entry["zone_id"], str)):
            raise ZonesProblem(f"{where}: a name and where the zone comes from are expected, with at most its corners "
                               "and whether it is enabled")
        if re.fullmatch(ZONE_NAME, entry["zone_id"]) is None:  # (said here: the name itself is never echoed)
            raise ZonesProblem(f"{where}: {ZONE_NAME_RULE}")
        if entry["zone_id"] in names:
            raise ZonesProblem(f"{where}: another zone already has this name")
        names.add(entry["zone_id"])
        origin = entry["from"]
        if origin is not None and (not isinstance(origin, str) or origin not in current or origin in taken):
            raise ZonesProblem(f"{where}: it must come from one zone of the list in force, and each of those once")
        polygon = None
        if "polygon" in entry:
            given = entry["polygon"]
            if not isinstance(given, list) or not all(isinstance(point, list) and len(point) == 2 for point in given):
                raise ZonesProblem(f"{where}: its corners are a list of [x, y] pairs")
            try:
                polygon = [[_corner(point[0]), _corner(point[1])] for point in given]
            except ZonesProblem as exc:
                raise ZonesProblem(f"{where}: {exc.reason}") from None
            if origin is not None and given == current[origin].polygon:
                polygon = None  # the saved corners themselves, sent back: untouched (never rounded)
        if "enabled" in entry and not isinstance(entry["enabled"], bool):
            raise ZonesProblem(f"{where}: enabled is true or false")
        line: dict[str, Any] = {}
        if "line" in entry:  # beta.2 doorway batch: the threshold line, given whole, or null to take it away
            try:
                line = {"line": _line_entry(entry["line"], None if origin is None else current[origin].line)}
            except ZonesProblem as exc:
                raise ZonesProblem(f"{where}: {exc.reason}") from None
        if origin is None:
            if polygon is None:
                raise ZonesProblem(f"{where}: a new zone needs its corners")
            composed.append({"zone_id": entry["zone_id"], "rule": "restricted", "polygon": polygon,
                             "enabled": entry.get("enabled", True), **({} if line.get("line") is None else line)})
            continue
        taken.add(origin)
        kept = current[origin]
        changed = {"zone_id": entry["zone_id"], **({} if polygon is None else {"polygon": polygon}),
                   **({"enabled": entry["enabled"]} if "enabled" in entry else {}), **line}
        dumped = kept.model_dump(mode="json")
        if all(dumped[key] == value for key, value in changed.items()):
            composed.append(kept)  # untouched: the very same zone
        else:
            composed.append({**dumped, **changed})
    if taken != set(current):
        raise ZonesProblem("a zone of the list in force is missing: from this page a zone can be disabled, not removed")
    try:
        return list(_validated_zones(composed, "zones"))
    except ConfigError as exc:
        problems = [problem.replace("zones.", "zone ", 1) for problem in exc.problems]
        raise ZonesProblem("; ".join(_one_based(problem) for problem in problems)[:400]) from None


def _one_based(problem: str) -> str:
    """A zone validator's message as the tester counts, from 1, as the page labels zones and corners:
    'zone 0.polygon: points 1 and 2 are the same' -> 'zone 1, polygon: corners 2 and 3 are the same'."""
    head, sep, rest = problem.partition(":")
    parts = head.split(".")
    if len(parts) >= 1 and parts[0].startswith("zone ") and parts[0][5:].isdigit():
        parts[0] = f"zone {int(parts[0][5:]) + 1}"
        head = ", ".join(parts)
    rest = re.sub(r"\bpoints (\d+) and (\d+) are the same",
                  lambda m: f"corners {int(m[1]) + 1} and {int(m[2]) + 1} are the same", rest)
    rest = re.sub(r"\bedges (\d+) and (\d+) cross",
                  lambda m: f"the side after corner {int(m[1]) + 1} and the side after corner {int(m[2]) + 1} cross", rest)
    return f"{head}{sep}{rest}"


def zones_folder_problem(folder: Path) -> str | None:
    """Why zones cannot be saved in ``folder``, or None: it must be a real directory of this user that no one else
    can write to (the installed package's configuration folder is 0700)."""
    try:
        info = os.lstat(folder)
    except OSError:
        return "the configuration's folder cannot be read"
    if not stat.S_ISDIR(info.st_mode):
        return "the configuration's folder is not a directory of its own (a link is not written through)"
    if info.st_uid != os.getuid():
        return "the configuration's folder belongs to another user"
    if info.st_mode & 0o022:
        return "the configuration's folder can be written by other users"
    return None


def save_zones(path: str | os.PathLike[str], base: str, entries: object, *, saved_utc: str) -> dict[str, Any]:
    """Saves the editor's list (``compose_zones``) as the zones of the next launch of the configuration at ``path``.

    ``base`` is the digest (``zones_digest``) of the list in force that the caller edited; the list in force is read
    again here, under the lock, and a list that changed meanwhile is refused (ZonesProblem with ``conflict``), as is
    anything the reader would refuse at the next launch. Nothing is written when the list asked for is the list in
    force. Returns {"state": "saved" | "unchanged", "zones": the list, "base": its digest}."""
    file = saved_zones_path(path)
    folder = file.parent
    problem = zones_folder_problem(folder)
    if problem is not None:
        raise ZonesProblem(f"zones cannot be saved here: {problem}", device=True)
    with _SAVE_LOCK:
        try:
            lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        except OSError:
            raise ZonesProblem("zones cannot be saved here: the configuration's folder cannot be opened",
                               device=True) from None
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)  # one writer at a time, across runtimes too
            try:
                loaded = load_with_zones(path)
            except ConfigError as exc:
                raise ZonesProblem(f"the configuration does not load now: {'; '.join(exc.problems)[:300]}",
                                   device=True) from None
            current = loaded.config.zones
            if zones_digest(current) != base:
                raise ZonesProblem("the zones for the next launch were changed after this page read them",
                                   conflict=True)
            composed = compose_zones(current, entries)
            digest = zones_digest(composed)
            if digest == base:
                return {"state": "unchanged", "zones": composed, "base": digest}
            document = {"schema": SAVED_ZONES_SCHEMA, "saved_utc": saved_utc,
                        "zones": [zone.dumped() for zone in composed]}
            data = (json.dumps(document, indent=1, allow_nan=False) + "\n").encode("utf-8")
            if zones_digest(parse_saved_zones(data, file).zones) != digest:  # the next launch's own reader
                raise ZonesProblem("the zones could not be written as they would be read", device=True)
            temporary = folder / f".{file.name}.{os.getpid()}.tmp"
            try:
                with contextlib.suppress(FileNotFoundError):
                    if stat.S_ISREG(os.lstat(temporary).st_mode):
                        os.unlink(temporary)  # left by an interrupted save of a process with this number
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view):]
                    os.fsync(fd)
                finally:
                    os.close(fd)
                os.replace(temporary, file)
            except OSError as exc:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
                raise ZonesProblem(f"the zones could not be written ({type(exc).__name__}); nothing was changed",
                                   device=True) from None
            with contextlib.suppress(OSError):
                os.fsync(lock)  # the folder: the new name lasts
            return {"state": "saved", "zones": composed, "base": digest}
        finally:
            os.close(lock)  # (closing releases the lock)
