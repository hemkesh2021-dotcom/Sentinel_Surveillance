"""Each edge of a zone on its own, on the same samples (beta.2 fix13, B5). The owner's 640 x 480 window had 313 of 315
measured foot points in the bottom five rows; the saved zone held 231 of them; its left edge two pixels further left
held 313. The guidance names such an edge with its counts; it never changes a zone, and more samples inside is not
proof that a zone works better. Synthetic samples only."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from sentinel import framing  # noqa: E402
from sentinel.config import ZoneConfig  # noqa: E402
from test_framing_guidance import SAMPLES, trail_of, zone  # noqa: E402

W, H = 640, 480


def window() -> list[dict]:
    points = [((302 + (i * 37) % 97 + 0.5) / W, (475 + i % 5 + 0.5) / H) for i in range(231)]  # inside, bottom 5 rows
    points += [((298 + i % 2 + 0.5) / W, (475 + i % 5 + 0.5) / H) for i in range(82)]  # 2 px left of the left edge
    points += [(200.5 / W, 300.5 / H), (450.5 / W, 320.5 / H)]
    return [{"x": x, "y": y, "age_ms": 1000, "clipped": False} for x, y in points]


DOORWAY = ZoneConfig(zone_id="Doorway", polygon=[[300 / W, 400 / H], [400 / W, 400 / H], [400 / W, 479.9 / H],
                                                 [300 / W, 479.9 / H]])


def test_each_edge_is_moved_alone_on_the_same_samples_and_the_deciding_ones_are_named() -> None:
    samples = window()
    assert sum(1 for s in samples if s["y"] * H >= 475) == 313 and len(samples) == 315
    guide = framing.guidance({"samples": samples, "frame": {"width": W, "height": H}}, [DOORWAY], video="fresh")
    edges = {edge["side"]: (edge["inside"], edge["out_2px"], edge["in_2px"]) for edge in guide["zones"][0]["edges"]}
    assert edges == {"top": (231, 231, 231), "right": (231, 231, 229), "bottom": (231, 231, 139),
                     "left": (231, 313, 231)}
    named = [(w["side"], w["out_2px"], w["in_2px"]) for w in guide["warnings"] if w["kind"] == "edge_sensitive"]
    assert named == [("bottom", 231, 139), ("left", 313, 231)]  # most change first
    text = " ".join(framing.guidance_lines(guide))
    assert ("Zone Doorway, its left edge: 231 of 315 samples are inside the zone; with that edge alone 2 px further "
            "out, 313; 2 px further in, 231.") in text
    assert "more samples inside is not proof that the zone works better" in text and "Nothing is changed for you" in text
    assert "313 of 315 samples lie within 5 px of the picture's bottom edge" in text  # the floor is barely in view
    assert [tuple(point) for point in DOORWAY.points] == [(300 / W, 400 / H), (400 / W, 400 / H), (400 / W, 479.9 / H),
                                                          (300 / W, 479.9 / H)]  # never changed


def test_on_the_trials_35_samples_only_the_lower_edge_decides() -> None:
    trail, _ = trail_of(SAMPLES)
    for lower, bottom in ((476, (2, 32, 0)), (477, (8, 33, 1)), (478, (32, 33, 2)), (480, (33, 33, 32))):
        guide = framing.guidance(trail.snapshot(), [zone(lower)], video="fresh")
        edges = {e["side"]: (e["inside"], e["out_2px"], e["in_2px"]) for e in guide["zones"][0]["edges"]}
        assert edges["bottom"] == bottom, lower
        assert all(o == i == n for side, (n, o, i) in edges.items() if side != "bottom"), (lower, edges)


def _every_sample_tested(points, zone_config, width, height):
    """The same counts with every sample tested against every moved polygon (the function before it skipped any)."""
    px = framing.EDGE_PX
    polygon = [tuple(corner) for corner in zone_config.points]
    count = len(polygon)
    out = []
    for index in range(count):
        a, b = polygon[index], polygon[(index + 1) % count]
        ex, ey = (b[0] - a[0]) * width, (b[1] - a[1]) * height
        length = (ex * ex + ey * ey) ** 0.5
        if length == 0:
            continue
        nx, ny = ey / length, -ex / length
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if framing.contains(polygon, (middle[0] + nx * 0.5 / width, middle[1] + ny * 0.5 / height)):
            nx, ny = -nx, -ny
        moved = []
        for sign in (1, -1):
            offset = (sign * nx * px / width, sign * ny * px / height)
            shifted = list(polygon)
            for corner, neighbour in ((index, (index - 1) % count), ((index + 1) % count, (index + 2) % count)):
                start = (polygon[corner][0] + offset[0], polygon[corner][1] + offset[1])
                meet = framing._meet(start, (b[0] - a[0], b[1] - a[1]), polygon[neighbour],
                                     (polygon[corner][0] - polygon[neighbour][0], polygon[corner][1] - polygon[neighbour][1]))
                shifted[corner] = meet if meet is not None else start
            moved.append(sum(1 for point in points if framing.contains(shifted, point)))
        out.append((index, moved[0], moved[1]))
    return out


def test_testing_only_the_samples_near_the_moved_edge_gives_the_same_counts_as_testing_them_all() -> None:
    """fix13 (B5's cost): a sample far from the moved edge is not tested again. On random zones of 3 to 32 corners
    (convex and not), with samples clustered at their edges and spread over the picture, at two picture sizes, every
    count equals the count made by testing every sample."""
    import math
    import random

    rng = random.Random(1318)
    for trial in range(60):
        corners = rng.choice((3, 4, 5, 8, 12, 32))
        cx, cy = rng.uniform(0.3, 0.7), rng.uniform(0.3, 0.9)
        polygon = []
        for i in range(corners):
            angle = 2 * math.pi * (i + rng.uniform(-0.3, 0.3)) / corners
            radius = rng.uniform(0.05, 0.25) if trial % 2 else 0.15
            polygon.append([round(min(1.0, max(0.0, cx + radius * math.cos(angle))), 5),
                            round(min(1.0, max(0.0, cy + radius * 0.6 * math.sin(angle))), 5)])
        zone_config = ZoneConfig(zone_id="Doorway", polygon=polygon)
        width, height = rng.choice(((640, 480), (1280, 720)))
        points = [(rng.random(), rng.random()) for _ in range(200)]
        for i in range(corners):  # and on the edges: within a few pixels of each
            (x1, y1), (x2, y2) = polygon[i], polygon[(i + 1) % corners]
            for _ in range(10):
                t = rng.random()
                points.append((x1 + t * (x2 - x1) + rng.uniform(-4, 4) / width,
                               y1 + t * (y2 - y1) + rng.uniform(-4, 4) / height))
        counted = [(edge["edge"], edge[f"out_{framing.EDGE_PX}px"], edge[f"in_{framing.EDGE_PX}px"])
                   for edge in framing.edge_sensitivity(points, zone_config, width, height)]
        assert counted == _every_sample_tested(points, zone_config, width, height), (trial, corners)
