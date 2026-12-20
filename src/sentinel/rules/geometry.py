"""Zone geometry in normalized native-image coordinates (guide chapter 9).

Coordinates are fractions of the native image: x to the right, y downwards,
both in [0, 1]. Zones are simple polygons. A person is placed in a zone by one
documented anchor point of their box, not by box overlap: for a floor zone the
bottom-centre of the box approximates where the person stands.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum

from ..contracts import NormalizedBox

Point = tuple[float, float]

MAX_VERTICES = 32
_MIN_AREA = 1e-6  # of the whole image; rules out degenerate (collinear) polygons


class Anchor(str, Enum):
    BOTTOM_CENTER = "bottom_center"  # where a standing person meets the floor
    CENTER = "center"


def anchor_point(box: NormalizedBox, anchor: Anchor) -> Point:
    x = (box.x1 + box.x2) / 2
    if anchor is Anchor.BOTTOM_CENTER:
        return x, box.y2
    return x, (box.y1 + box.y2) / 2


def polygon_problem(points: Sequence[Point]) -> str | None:
    """Why ``points`` is not a usable zone polygon, or None if it is."""
    if len(points) < 3:
        return "a zone polygon needs at least 3 points"
    if len(points) > MAX_VERTICES:
        return f"a zone polygon has at most {MAX_VERTICES} points"
    for index, (x, y) in enumerate(points):
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return f"point {index} ({x}, {y}) is outside the image; use fractions in [0, 1]"
    n = len(points)
    for index in range(n):
        if points[index] == points[(index + 1) % n]:
            return f"points {index} and {(index + 1) % n} are the same"
    if abs(_signed_area(points)) < _MIN_AREA:
        return "the polygon has no area"
    edges = [(points[i], points[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # neighbouring edges share a vertex
            if _segments_intersect(*edges[i], *edges[j]):
                return f"edges {i} and {j} cross; the polygon must not intersect itself"
    return None


def contains(polygon: Sequence[Point], point: Point) -> bool:
    """Even-odd ray casting. Points exactly on an edge are classified deterministically
    but either way; zones should not depend on single-pixel boundaries."""
    x, y = point
    inside = False
    n = len(polygon)
    for i in range(n):
        (x1, y1), (x2, y2) = polygon[i], polygon[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < crossing:
                inside = not inside
    return inside


def edge_distance(polygon: Sequence[Point], point: Point) -> float:
    """How far ``point`` is from the polygon's nearest edge, in fractions of the picture (0.0 on an edge). The same
    for a point inside and one outside: ``contains`` says which. A zone's rule uses it to tell a point that is clear
    of the zone from one that is over its edge by less than the measurement can be trusted for (``rules.zones``)."""
    x, y = point
    nearest = float("inf")
    n = len(polygon)
    for i in range(n):
        (x1, y1), (x2, y2) = polygon[i], polygon[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        length = dx * dx + dy * dy
        along = 0.0 if length == 0 else min(1.0, max(0.0, ((x - x1) * dx + (y - y1) * dy) / length))
        nearest = min(nearest, ((x - (x1 + along * dx)) ** 2 + (y - (y1 + along * dy)) ** 2) ** 0.5)
    return nearest


def _point_to_segment(point: Point, a: Point, b: Point) -> float:
    (x, y), (x1, y1), (x2, y2) = point, a, b
    dx, dy = x2 - x1, y2 - y1
    length = dx * dx + dy * dy
    along = 0.0 if length == 0 else min(1.0, max(0.0, ((x - x1) * dx + (y - y1) * dy) / length))
    return ((x - (x1 + along * dx)) ** 2 + (y - (y1 + along * dy)) ** 2) ** 0.5


def segment_clearance(polygon: Sequence[Point], a: Point, b: Point) -> float | None:
    """How far the straight segment from ``a`` to ``b`` lies from the polygon, in fractions of the picture: the
    smallest distance between any of its points and the polygon's nearest edge; None when some point of it is in the
    polygon or on its edge (beta.2 fix15). For ``a == b`` it is ``edge_distance`` of a point outside the polygon. A
    zone's rule asks it of the points a person's box could be tested at when the box shows only a part of the person
    (``rules.zones``): every one of them must be clear of the zone before the detection is evidence that they left."""
    if contains(polygon, a) or contains(polygon, b):
        return None
    nearest = float("inf")
    n = len(polygon)
    for i in range(n):
        p, q = polygon[i], polygon[(i + 1) % n]
        if a != b and _segments_intersect(a, b, p, q):
            return None
        nearest = min(nearest, _point_to_segment(a, p, q), _point_to_segment(b, p, q),
                      _point_to_segment(p, a, b), _point_to_segment(q, a, b))
    return None if nearest <= 0.0 else nearest


Move = tuple[float, float, int]  # a box centre's displacement over one step (x, y: fractions of the picture) and its time (ns)


def centre(box: NormalizedBox) -> Point:
    return (box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2


def carried(before: NormalizedBox, move: Move | None, box: NormalizedBox, elapsed_ns: int, least_iou: float) -> bool:
    """Whether ``box`` lies where the track's own measured motion carries ``before`` (beta.2 fix14).

    Two consecutive boxes of a person who walks overlap less the further apart their frames are, so an overlap bound
    between consecutive boxes alone reads a walk as a jump at a low frame rate and as a walk at a high one. ``move``
    is what the track's centre did over the step that led to ``before`` (None: not measured). ``before`` is moved
    along that motion, scaled to the time elapsed since, by any share from nothing to the whole (a person may slow
    down or stop, never go further than their measured motion; the time is counted at most twice the measured
    step's, so one missed detection is carried and a long gap is not), to where it overlaps ``box`` most; True when
    that overlap (intersection over union) is at least ``least_iou``. A box that lies beside the path, a move from
    standing, and a move against or beyond the measured motion are not carried: those stay what the overlap of the
    two boxes themselves says. Geometry only; nothing here says whose box it is."""
    if move is None or move[2] <= 0 or elapsed_ns <= 0:
        return False
    scale = min(elapsed_ns / move[2], 2.0)
    px, py = move[0] * scale, move[1] * scale
    length = px * px + py * py
    if length <= 0.0:
        return False
    (bx, by), (cx, cy) = centre(before), centre(box)
    share = min(1.0, max(0.0, ((cx - bx) * px + (cy - by) * py) / length))
    dx, dy = px * share, py * share
    width = min(before.x2 + dx, box.x2) - max(before.x1 + dx, box.x1)
    height = min(before.y2 + dy, box.y2) - max(before.y1 + dy, box.y1)
    inter = width * height if width > 0 and height > 0 else 0.0
    union = (before.x2 - before.x1) * (before.y2 - before.y1) + (box.x2 - box.x1) * (box.y2 - box.y1) - inter
    return union > 0 and inter / union >= least_iou


def continues(before: NormalizedBox, move: Move | None, box: NormalizedBox, elapsed_ns: int, least_iou: float,
              least_share: float = 0.5) -> bool:
    """Whether ``box`` goes on with the motion ``move`` that brought the track to ``before`` (beta.2 fix15).

    ``carried`` asks whether a box lies anywhere along a measured motion, from nothing of it to the whole: enough to
    follow a walk, and true of a box that stands still. This asks more, for a step that was itself too far to be
    followed (a first step from standing, or one that more than doubled the step before): the next box must lie where
    at least ``least_share`` of that same motion, scaled to the time elapsed (at most twice the step's), carries
    ``before``, overlapping it there by ``least_iou``. A number that moved to a box that then stands, turns back or
    goes another way is not continued. Geometry only; nothing here says whose box it is."""
    if move is None or move[2] <= 0 or elapsed_ns <= 0:
        return False
    scale = min(elapsed_ns / move[2], 2.0)
    px, py = move[0] * scale, move[1] * scale
    length = px * px + py * py
    if length <= 0.0:
        return False
    (bx, by), (cx, cy) = centre(before), centre(box)
    along = ((cx - bx) * px + (cy - by) * py) / length
    if along < least_share:
        return False
    share = min(1.0, along)
    dx, dy = px * share, py * share
    width = min(before.x2 + dx, box.x2) - max(before.x1 + dx, box.x1)
    height = min(before.y2 + dy, box.y2) - max(before.y1 + dy, box.y1)
    inter = width * height if width > 0 and height > 0 else 0.0
    union = (before.x2 - before.x1) * (before.y2 - before.y1) + (box.x2 - box.x1) * (box.y2 - box.y1) - inter
    return union > 0 and inter / union >= least_iou


def _signed_area(points: Sequence[Point]) -> float:
    n = len(points)
    return sum(points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1] for i in range(n)) / 2


def _orientation(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point, b: Point, p: Point) -> bool:
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    o1, o2, o3, o4 = _orientation(a, b, c), _orientation(a, b, d), _orientation(c, d, a), _orientation(c, d, b)
    if ((o1 > 0) != (o2 > 0)) and ((o3 > 0) != (o4 > 0)) and 0 not in (o1, o2, o3, o4):
        return True
    return (
        (o1 == 0 and _on_segment(a, b, c))
        or (o2 == 0 and _on_segment(a, b, d))
        or (o3 == 0 and _on_segment(c, d, a))
        or (o4 == 0 and _on_segment(c, d, b))
    )
