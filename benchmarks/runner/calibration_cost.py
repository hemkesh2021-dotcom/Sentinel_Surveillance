"""What the calibration trail costs, measured (beta.2 doorway batch, item 4). Offline: synthetic boxes, no camera.

Two costs, kept apart because they are paid in different places:

- on the runtime's loop, once a processed frame: ``framing.FootTrail.record`` for the people of that frame (through
  ``zone_overlay.ZoneView.record``, as the runtime calls it). It tests no geometry.
- in a status page's request thread, once a request: a copy of the trail (``snapshot``), the comparison of its samples
  with a list of zones (``compare``) and the guidance (``guidance``: each sample moved by one and two pixels in four
  directions against each zone, by the rule's own test).

Usage (from the repository root):

    PYTHONPATH=src python benchmarks/runner/calibration_cost.py [--samples 512] [--zones 16] [--people 4] [--out FILE]

Prints one JSON document: microseconds a ``record`` call (median, 99th percentile, largest), with and without the
trail, and milliseconds a full trail's snapshot, comparison and guidance (median and largest of ``--repeat`` runs).
Figures are this machine's, under whatever else it was doing; they are measurements, not limits.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from sentinel import framing
from sentinel.config import ZoneConfig
from sentinel.contracts import NormalizedBox, PixelFormat, TrackObservation, TrackStatus
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.zone_overlay import ZoneView


def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {"median": round(statistics.median(ordered), 3), "p99": round(ordered[int(0.99 * (len(ordered) - 1))], 3),
            "max": round(ordered[-1], 3)}


def zones(count: int) -> list[ZoneConfig]:
    """``count`` four-cornered floor zones side by side along the bottom of the picture."""
    width = 0.9 / count
    return [ZoneConfig(zone_id=f"z{n}", polygon=[[0.05 + n * width, 0.6], [0.05 + (n + 1) * width, 0.6],
                                                  [0.05 + (n + 1) * width, 0.995], [0.05 + n * width, 0.995]])
            for n in range(count)]


def record_cost(people: int, frames: int, *, trail: bool) -> dict[str, float]:
    """Microseconds one ``ZoneView.record`` call takes for ``people`` confirmed, detected people a frame."""
    clock = FakeClock(utc=datetime(2026, 12, 16, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    view = ZoneView(zones(2), trail=framing.FootTrail(clock) if trail else None)
    took = []
    for index in range(frames):
        clock.advance(1 / 15)
        frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR, source_pts=None)
        seen = [TrackObservation.detected(frame, track_id=track, confidence=0.9, status=TrackStatus.CONFIRMED,
                                          box=NormalizedBox(x1=0.1 + 0.2 * track, y1=0.3, x2=0.2 + 0.2 * track,
                                                            y2=0.9 + 0.0001 * (index % 50)))
                for track in range(people)]
        started = time.perf_counter_ns()
        view.record(frame, seen, frozenset(range(people)))
        took.append((time.perf_counter_ns() - started) / 1000)
    return _stats(took)


def read_cost(samples: int, zone_count: int, repeat: int) -> dict[str, dict[str, float]]:
    """Milliseconds a request's part takes on a trail of ``samples`` samples and ``zone_count`` zones."""
    clock = FakeClock(utc=datetime(2026, 12, 16, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    trail = framing.FootTrail(clock)
    for index in range(samples):
        clock.advance(0.01)
        frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR, source_pts=None)
        x, y = 0.1 + 0.8 * (index % 97) / 97, 0.9 + 0.099 * (index % 31) / 31
        trail.record(frame, [framing.Measured(track_id=index, confirmed=True, predicted=False, detected=True,
                                              box=NormalizedBox(x1=x - 0.04, y1=0.4, x2=x + 0.04, y2=y))])
    listed = zones(zone_count)
    out: dict[str, list[float]] = {"snapshot_ms": [], "compare_ms": [], "guidance_ms": []}
    for _ in range(repeat):
        started = time.perf_counter_ns()
        snapshot = trail.snapshot()
        out["snapshot_ms"].append((time.perf_counter_ns() - started) / 1e6)
        started = time.perf_counter_ns()
        framing.compare(snapshot["samples"], listed)
        out["compare_ms"].append((time.perf_counter_ns() - started) / 1e6)
        started = time.perf_counter_ns()
        framing.guidance(snapshot, listed, video="fresh")
        out["guidance_ms"].append((time.perf_counter_ns() - started) / 1e6)
    kept = len(trail.snapshot()["samples"])
    return {"samples_kept": kept, **{name: _stats(values) for name, values in out.items()}}  # type: ignore[dict-item]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--samples", type=int, default=framing.SAMPLES_MAX)
    parser.add_argument("--zones", type=int, default=16)
    parser.add_argument("--people", type=int, default=4)
    parser.add_argument("--frames", type=int, default=3000)
    parser.add_argument("--repeat", type=int, default=50)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    document = {
        "python": sys.version.split()[0], "people_a_frame": args.people, "frames": args.frames,
        "record_us_with_trail": record_cost(args.people, args.frames, trail=True),
        "record_us_without_trail": record_cost(args.people, args.frames, trail=False),
        "request": {"zones": args.zones, **read_cost(args.samples, args.zones, args.repeat)},
        "bounds": {"samples_max": framing.SAMPLES_MAX, "keep_s": framing.KEEP_S,
                   "sample_every_ms": framing.SAMPLE_EVERY_MS},
    }
    text = json.dumps(document, indent=1)
    if args.out is not None:
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
