"""Where measured foot points lay, and what that says about the framing (beta.2 doorway batch, items 2 and 4).

A zone rule places a person by one point of their box, by default its bottom centre (``rules.geometry``). In the
640 x 480 trial that point lay within five pixels of the picture's bottom edge on 34 of 35 samples, feet were often
cut off, and moving the zone's lower edge by four pixels changed how many samples were inside from 2 to 33. Nothing
on the device showed any of it. This module keeps a short trail of those measured points and reads it three ways:

- **The trail** (``FootTrail``): for each frame the tracker processed, the bottom centre of every box the zone rules
  would count on it (a confirmed track, really detected on that frame, not a prediction), at most one sample a track
  every ``SAMPLE_EVERY_MS``; whether the box reached the picture's bottom edge; and when. Bounded: the latest
  ``SAMPLES_MAX`` samples, none older than ``KEEP_S``. Numbers only: no track number, no identity, no picture. In
  memory only: nothing is written, and it starts empty with the runtime. A new stream epoch or another picture size
  empties it (positions from another connection or geometry are not comparable), and so does the operator's own word
  when the camera was moved (``reset``); every reading says how many samples it holds and how old they are.
- **The comparison** (``compare``): how many of the same samples lie inside each of a list of zones, by the rule's
  own test (``rules.geometry.contains`` on the very point the rule tested). The dashboard's editor shows it for the
  zones that are active and for its draft, side by side. It is spatial inclusion only: no dwell, no prediction, no
  schedule, no enabled flag enters it, and each result says so (``basis``). A zone whose rule tests the centre of
  the box is not compared (``other_point``): the trail keeps foot points only. A sample is neither a person nor a
  visit, and a count of samples inside a zone is not a measure of how well the zone works.
- **The guidance** (``guidance``, worded by ``guidance_lines``): from the samples and the frame's own size in source
  pixels, whether they cluster near a picture edge, whether boxes reached the bottom edge (the feet may then be
  below the picture, and such a box is in no zone that tests the bottom centre), and whether a zone decides by a few
  pixels (how many samples change sides when moved by one or two source pixels, again by the rule's own test). With
  what to do: aim the camera lower, check the floor. It moves no zone, never says that feet are visible, and changes
  nothing the rule counts.

**Thresholds for wording, not for the rule** (PROPOSED starting values; they decide only whether a sentence is shown):
near an edge is within ``ceil(EDGE_FRACTION x that dimension)`` source pixels (5 at a height of 480); a cluster is at
least ``CLUSTER_SHARE`` of the samples; cut-off boxes are said from ``CLIPPED_MIN`` samples; a zone is called
sensitive when at least ``SENSITIVE_SHARE`` of the samples (and at least ``SENSITIVE_MIN``) change sides within two
pixels; below ``MIN_SAMPLES`` samples nothing is concluded.

**Cost.** ``FootTrail.record`` runs on the runtime's loop: per counted person, one dictionary lookup, one comparison
and one append under a lock; no geometry is tested there. Everything else runs in the status page's request threads
on a copy (``snapshot``). ``benchmarks/runner/calibration_cost.py`` measures both.

Portable: standard library and the project's contracts.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .config import ZoneConfig
from .contracts import FrameRef, NormalizedBox
from .media.clock import Clock
from .rules.geometry import Anchor, anchor_point, contains

SAMPLES_MAX = 512
KEEP_S = 300.0
SAMPLE_EVERY_MS = 200
MIN_SAMPLES = 8
EDGE_FRACTION = 0.01
CLUSTER_SHARE = 0.5
CLIPPED_MIN = 2
SENSITIVE_PX = (1, 2)
SENSITIVE_SHARE = 0.2
SENSITIVE_MIN = 3
SPATIAL_ONLY = "spatial_only"
OTHER_POINT = "other_point"  # a zone whose rule tests another point of the box (its centre): not compared with foot points
SIDES = ("bottom", "top", "left", "right")
_TRACKS_REMEMBERED = 128  # tracks whose latest sample time is kept, for the per-track rate


@dataclass(frozen=True)
class Measured:
    """One published person of one frame, as much as the trail needs (``zone_overlay._Seen`` has the same fields)."""

    track_id: int
    box: NormalizedBox
    confirmed: bool
    predicted: bool
    detected: bool


class FootTrail:
    """See the module's notes. The runtime loop calls ``record``; status-page threads call ``snapshot``,
    ``samples`` and ``reset``. Thread-safe."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._samples: deque[tuple[int, float, float, bool]] = deque(maxlen=SAMPLES_MAX)  # (mono ns, x, y, clipped)
        self._latest: dict[int, int] = {}  # track number -> its latest sample's time
        self._stream: Any = None
        self._size: tuple[int, int] | None = None
        self._resets = 0
        self._reset_why: str | None = None
        self._since_ns = clock.monotonic_ns()
        self._version = 0  # moves whenever a sample is added or the trail is emptied

    def record(self, frame: FrameRef, people: Sequence[Any]) -> None:
        """The people published for ``frame``, a frame the tracker processed (each with ``track_id``, ``box``,
        ``confirmed``, ``predicted`` and ``detected``). Only what the zone rules count is kept."""
        at = frame.ingest_mono_ns
        size = (frame.native_width, frame.native_height)
        with self._lock:
            if self._stream is not None and frame.stream != self._stream:
                self._clear("stream", at)
            elif self._size is not None and size != self._size:
                self._clear("frame_size", at)
            self._stream, self._size = frame.stream, size
            for person in people:
                if not (person.confirmed and person.detected) or person.predicted:
                    continue  # not a measurement the rule counts
                last = self._latest.get(person.track_id)
                if last is not None and 0 <= at - last < SAMPLE_EVERY_MS * 1_000_000:
                    continue
                if len(self._latest) >= _TRACKS_REMEMBERED and person.track_id not in self._latest:
                    self._latest.pop(next(iter(self._latest)))
                self._latest[person.track_id] = at
                box = person.box
                x, y = anchor_point(box, Anchor.BOTTOM_CENTER)
                # the box reaches the picture's bottom edge, within half a source pixel: what is below is not seen
                self._samples.append((at, x, y, box.y2 * size[1] >= size[1] - 0.5))
                self._version += 1

    def reset(self, why: str) -> None:
        """Empty the trail, with a fixed label saying why (the operator's own word: ``operator``)."""
        with self._lock:
            self._clear(why, self._clock.monotonic_ns())

    def _clear(self, why: str, at_ns: int) -> None:
        self._samples.clear()
        self._latest.clear()
        self._resets += 1
        self._reset_why = why
        self._since_ns = at_ns
        self._version += 1

    def samples(self) -> list[dict[str, Any]]:
        """The samples kept now, oldest first: each ``x`` and ``y`` (the point the rule tested, fractions of the whole
        picture), ``clipped`` (its box reached the bottom edge) and ``age_ms``."""
        return self.snapshot()["samples"]

    def snapshot(self) -> dict[str, Any]:
        """A copy for a reader: the samples, the size of the frames they were measured on (None before the first),
        how often and why the trail was emptied, and its bounds."""
        now = self._clock.monotonic_ns()
        floor = now - round(KEEP_S * 1e9)
        with self._lock:
            while self._samples and self._samples[0][0] < floor:
                self._samples.popleft()
            kept = list(self._samples)
            size, resets, why, since = self._size, self._resets, self._reset_why, self._since_ns
            version = self._version
        return {
            "version": version,
            "samples": [{"x": x, "y": y, "clipped": clipped, "age_ms": max(0, now - at) // 1_000_000}
                        for at, x, y, clipped in kept],
            "frame": None if size is None else {"width": size[0], "height": size[1]},
            "resets": resets, "reset_why": why, "since_ms": max(0, now - since) // 1_000_000,
            "bounds": {"samples_max": SAMPLES_MAX, "keep_s": KEEP_S, "sample_every_ms": SAMPLE_EVERY_MS},
        }


def compare(samples: Sequence[dict[str, Any]], zones: Sequence[ZoneConfig], *,
            members: bool = False) -> list[dict[str, Any]]:
    """For each zone, how many of ``samples`` lie inside its polygon, by the rule's own test. Spatial inclusion only
    (see the module's notes): a disabled zone and one outside its schedule are compared like any other. ``members``:
    also which ones, as a string of 0 and 1, one a sample in the samples' order (for the page's dots: the page tests
    no geometry itself)."""
    points = [(sample["x"], sample["y"]) for sample in samples]
    out = []
    for zone in zones:
        if zone.anchor_kind is not Anchor.BOTTOM_CENTER:
            # its rule tests the box's centre, which the trail does not keep: nothing is claimed for it
            out.append({"zone_id": zone.zone_id, "enabled": zone.enabled, "basis": OTHER_POINT, "of": len(points),
                        "inside": None})
            continue
        box = _bounds(zone.points)
        inside = [_within(box, point) and contains(zone.points, point) for point in points]
        out.append({"zone_id": zone.zone_id, "enabled": zone.enabled, "basis": SPATIAL_ONLY, "of": len(points),
                    "inside": sum(inside),
                    **({"members": "".join("1" if one else "0" for one in inside)} if members else {})})
    return out


def _bounds(polygon: Sequence[tuple[float, float]], dx: float = 0.0, dy: float = 0.0) -> tuple[float, float, float, float]:
    """The polygon's bounding box, widened by ``dx`` and ``dy``: a point outside it is outside the polygon, and with
    the widening also every copy of it moved by at most that much (the rule's own test is spared for it, never
    replaced: inside the box it is the rule's test that decides)."""
    xs, ys = [x for x, _ in polygon], [y for _, y in polygon]
    return min(xs) - dx, min(ys) - dy, max(xs) + dx, max(ys) + dy


def _within(box: tuple[float, float, float, float], point: tuple[float, float]) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def _flips(points: Sequence[tuple[float, float]], zone: ZoneConfig, width: int, height: int, px: int) -> int:
    """How many of ``points`` change sides of ``zone`` when moved by ``px`` source pixels left, right, up or down (a
    move that would leave the picture is not made): the rule's own test on each moved point."""
    polygon = zone.points
    near = _bounds(polygon, px / width, px / height)
    count = 0
    for x, y in points:
        if not _within(near, (x, y)):
            continue  # outside the zone, and so is every copy of it moved by px: nothing changes sides
        inside = contains(polygon, (x, y))
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            moved = (x + dx * px / width, y + dy * px / height)
            if 0 <= moved[0] <= 1 and 0 <= moved[1] <= 1 and contains(polygon, moved) != inside:
                count += 1
                break
    return count


EDGE_PX = 2  # beta.2 fix13: each edge of a zone moved by this many source pixels, out and in (``edge_sensitivity``)


def _meet(p: tuple[float, float], d: tuple[float, float], q: tuple[float, float],
          e: tuple[float, float]) -> tuple[float, float] | None:
    """Where the line through ``p`` along ``d`` meets the line through ``q`` along ``e``; None when they are parallel."""
    cross = d[0] * e[1] - d[1] * e[0]
    if abs(cross) < 1e-12:
        return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / cross
    return (p[0] + t * d[0], p[1] + t * d[1])


def edge_sensitivity(points: Sequence[tuple[float, float]], zone: ZoneConfig, width: int, height: int,
                     px: int = EDGE_PX) -> list[dict[str, Any]]:
    """Beta.2 fix13 (B5): for each edge of ``zone``, how many of ``points`` lie inside it now, with that edge alone
    moved ``px`` source pixels outward, and moved inward (its line moved along its outward normal, its corners where
    that line meets the neighbouring edges' lines; the rule's own test on the moved polygon). Which way an edge faces
    on the picture is named by its outward normal (bottom, top, left or right). A preview only: the live polygon is
    never changed, and more points inside is no proof that a zone works better (a sample is not a person).

    Only the samples near the moved edge are tested again: the moved polygon differs from the zone only along the
    loop that the edge's two corners, where they move to, and the two corners beyond them make, and a point outside
    that loop's bounding box is inside the one exactly when it is inside the other. So a zone of many corners costs
    little more per edge than one of four."""
    polygon = [tuple(corner) for corner in zone.points]
    count = len(polygon)
    flags = [contains(polygon, point) for point in points]
    inside = sum(flags)
    out = []
    for index in range(count):
        a, b = polygon[index], polygon[(index + 1) % count]
        ex, ey = (b[0] - a[0]) * width, (b[1] - a[1]) * height  # the edge, in source pixels
        length = math.hypot(ex, ey)
        if length == 0:
            continue
        nx, ny = ey / length, -ex / length  # a unit normal, in source pixels
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if contains(polygon, (middle[0] + nx * 0.5 / width, middle[1] + ny * 0.5 / height)):
            nx, ny = -nx, -ny  # the other one faces out
        side = ("right" if nx > 0 else "left") if abs(nx) >= abs(ny) else ("bottom" if ny > 0 else "top")
        moved: dict[str, int] = {}
        for name, sign in (("out", 1), ("in", -1)):
            # the edge's line moved px along its normal, its two corners where that line meets the neighbouring edges'
            # lines (they keep their directions, as when a person drags that edge in the editor); a neighbour parallel
            # to it keeps the corner moved along the normal
            offset = (sign * nx * px / width, sign * ny * px / height)
            shifted = list(polygon)
            for corner, neighbour in ((index, (index - 1) % count), ((index + 1) % count, (index + 2) % count)):
                start = (polygon[corner][0] + offset[0], polygon[corner][1] + offset[1])
                meet = _meet(start, (b[0] - a[0], b[1] - a[1]), polygon[neighbour],
                             (polygon[corner][0] - polygon[neighbour][0], polygon[corner][1] - polygon[neighbour][1]))
                shifted[corner] = meet if meet is not None else start
            near = (polygon[(index - 1) % count], polygon[index], shifted[index], polygon[(index + 1) % count],
                    shifted[(index + 1) % count], polygon[(index + 2) % count])
            x0, x1 = min(c[0] for c in near), max(c[0] for c in near)
            y0, y1 = min(c[1] for c in near), max(c[1] for c in near)
            total = inside
            for point, was in zip(points, flags):
                if x0 <= point[0] <= x1 and y0 <= point[1] <= y1 and contains(shifted, point) != was:
                    total += -1 if was else 1
            moved[name] = total
        out.append({"edge": index, "side": side, "inside": inside, f"out_{px}px": moved["out"],
                    f"in_{px}px": moved["in"]})
    return out


def guidance(snapshot: dict[str, Any], zones: Sequence[ZoneConfig], *, video: str | None,
             members: bool = False) -> dict[str, Any]:
    """What a trail's ``snapshot`` says about the framing (see the module's notes), for ``zones``. ``video``: the
    runtime's video state now; anything but ``fresh`` makes the reading ``stale`` (the samples are from before)."""
    samples = snapshot["samples"]
    count = len(samples)
    frame = snapshot.get("frame")
    out: dict[str, Any] = {
        "state": "ok", "samples": count, "frame": frame, "video": video,
        "newest_ms": samples[-1]["age_ms"] if samples else None,
        "oldest_ms": samples[0]["age_ms"] if samples else None,
        "resets": snapshot.get("resets", 0), "reset_why": snapshot.get("reset_why"),
        "since_ms": snapshot.get("since_ms"), "bounds": snapshot.get("bounds"),
        "zones": compare(samples, zones, members=members), "warnings": [],
    }
    if not count or frame is None:
        out["state"] = "stale" if video != "fresh" and count else "no_samples"
        return out
    if video != "fresh":
        out["state"] = "stale"
    elif count < MIN_SAMPLES:
        out["state"] = "limited"
    if count < MIN_SAMPLES:
        return out  # too few to conclude anything
    width, height = frame["width"], frame["height"]
    points = [(sample["x"], sample["y"]) for sample in samples]
    warnings: list[dict[str, Any]] = []
    for side in SIDES:  # the distance of each sample to that edge, in source pixels of the frame it was measured on
        span = height if side in ("bottom", "top") else width
        near_px = math.ceil(EDGE_FRACTION * span)
        distance = {"bottom": lambda p: (1 - p[1]) * height, "top": lambda p: p[1] * height,
                    "left": lambda p: p[0] * width, "right": lambda p: (1 - p[0]) * width}[side]
        near = sum(1 for point in points if distance(point) <= near_px + 1e-6)
        if near >= CLUSTER_SHARE * count:
            warnings.append({"kind": "edge", "side": side, "near": near, "of": count, "px": near_px})
    clipped = sum(1 for sample in samples if sample["clipped"])
    if clipped >= CLIPPED_MIN:
        warnings.append({"kind": "clipped", "count": clipped, "of": count})
    for zone, compared in zip(zones, out["zones"]):
        if compared["basis"] != SPATIAL_ONLY:
            continue
        flips = [_flips(points, zone, width, height, px) for px in SENSITIVE_PX]
        compared.update({f"flip_{px}px": flipped for px, flipped in zip(SENSITIVE_PX, flips)})
        # beta.2 fix13 (B5): each edge on its own, out and in by EDGE_PX, on the same samples; the edge whose move
        # changes the count most is named
        edges = edge_sensitivity(points, zone, width, height)
        compared["edges"] = edges

        def change(edge: dict[str, Any]) -> int:
            return max(abs(edge[f"out_{EDGE_PX}px"] - edge["inside"]), abs(edge[f"in_{EDGE_PX}px"] - edge["inside"]))

        for edge in sorted(edges, key=change, reverse=True):  # every edge that decides by a few pixels, most first
            if change(edge) >= max(SENSITIVE_MIN, SENSITIVE_SHARE * count):
                warnings.append({"kind": "edge_sensitive", "zone_id": zone.zone_id, "of": count, **edge})
        if flips[-1] >= max(SENSITIVE_MIN, SENSITIVE_SHARE * count):
            warnings.append({"kind": "sensitive", "zone_id": zone.zone_id, "inside": compared["inside"], "of": count,
                             **{f"flip_{px}px": flipped for px, flipped in zip(SENSITIVE_PX, flips)}})
    out["warnings"] = warnings
    return out


def _ago(ms: object) -> str:
    if not isinstance(ms, int):
        return "an unknown time ago"
    if ms < 1000:
        return "under 1 s ago"
    if ms < 120_000:
        return f"{round(ms / 1000)} s ago"
    return f"{round(ms / 60_000)} min ago"


SAMPLE_NOTE = ("A sample is where the bottom centre of a counted box was measured on one frame: not a person, not a "
               "visit, and not a measure of how well a zone works.")
EDGE_ADVICE = {
    "bottom": ("aim the camera lower, so that the floor where a person stands is inside the picture with room below "
               "it, then check the zone on the floor with Hold this picture"),
    "top": "aim the camera higher, or move the zone, so that it is not decided at the picture's top edge",
    "left": "turn the camera left, or move the zone, so that it is not decided at the picture's left edge",
    "right": "turn the camera right, or move the zone, so that it is not decided at the picture's right edge",
}


def guidance_lines(guide: dict[str, Any]) -> list[str]:
    """``guidance`` in sentences, for the dashboard: first what the reading is made of (how many samples, how old),
    then each warning with what to do."""
    count, state = guide.get("samples") or 0, guide.get("state")
    frame = guide.get("frame") or {}
    if state == "no_samples":
        why = {"stream": " since the stream reconnected", "frame_size": " since the picture's size changed",
               "operator": " since the samples were cleared"}.get(guide.get("reset_why"), "")
        return [f"No measured foot point yet{why}: framing guidance needs a confirmed, detected person in view. "
                "Nothing is concluded from none."]
    made_of = (f"{count} measured foot point{'' if count == 1 else 's'} from the last "
               f"{_ago(guide.get('oldest_ms')).removesuffix(' ago')} (newest {_ago(guide.get('newest_ms'))}), on a "
               f"{frame.get('width')} x {frame.get('height')} picture.")
    lines = []
    if state == "stale":
        lines.append(f"The video is not fresh now ({guide.get('video') or 'unknown'}): these are from before. {made_of}")
    elif state == "limited":
        return [f"Only {made_of} At least {MIN_SAMPLES} are needed before anything is said of the framing."]
    else:
        lines.append(f"Framing guidance from {made_of}")
    if count < MIN_SAMPLES:
        return [*lines, f"Too few for guidance: at least {MIN_SAMPLES} are needed."]
    for warning in guide.get("warnings") or []:
        if warning["kind"] == "edge":
            lines.append(f"{warning['near']} of {warning['of']} samples lie within {warning['px']} px of the picture's "
                         f"{warning['side']} edge: the zone would be decided at the very edge of what the camera sees. "
                         f"What to do: {EDGE_ADVICE[warning['side']]}.")
        elif warning["kind"] == "clipped":
            lines.append(f"On {warning['count']} of {warning['of']} samples the box reached the picture's bottom edge: "
                         "the feet may be below the picture, and the point tested is then the edge itself, which is "
                         "in no zone. What to do: aim the camera lower, or check that the floor in front of the "
                         "doorway is in the picture; do not move a zone's lower edge down to catch these.")
        elif warning["kind"] == "edge_sensitive":
            out_n, in_n = warning[f"out_{EDGE_PX}px"], warning[f"in_{EDGE_PX}px"]
            lines.append(f"Zone {warning['zone_id']}, its {warning['side']} edge: {warning['inside']} of {warning['of']} "
                         f"samples are inside the zone; with that edge alone {EDGE_PX} px further out, {out_n}; {EDGE_PX} "
                         f"px further in, {in_n}. The edge lies where the samples cluster. What to do: draw it on floor "
                         "that is plainly in the picture, clear of where the samples cluster, and compare a draft with "
                         "these samples in the editor before saving; more samples inside is not proof that the zone "
                         "works better. Nothing is changed for you.")
        elif warning["kind"] == "sensitive":
            lines.append(f"Zone {warning['zone_id']}: {warning['inside']} of {warning['of']} samples are inside it, and "
                         f"{warning['flip_2px']} of {warning['of']} would change sides if they lay 2 px elsewhere "
                         f"({warning['flip_1px']} within 1 px): this zone is decided by a few pixels. What to do: "
                         "draw its edge clear of where the samples cluster, on floor that is plainly in the picture, "
                         "and compare the draft with these samples before saving.")
    if len(lines) == 1 and state == "ok":
        lines.append("Nothing in these samples calls for a change.")
    lines.append(SAMPLE_NOTE)
    return lines
