"""What the calibration trail costs, measured (beta.2 doorway batch, item 4). Offline: synthetic boxes, no camera.

Two costs, kept apart because they are paid in different places:

- on the runtime's loop, once a processed frame: ``framing.FootTrail.record`` for the people of that frame (through
  ``zone_overlay.ZoneView.record``, as the runtime calls it). It tests no geometry.
- in a status page's request thread, once a request of the editor: POST /zones/calibration. That answer composes the
  draft, copies the trail, and makes the guidance **twice**: once for the zones active in the run and once for the
  draft's zones (``status_page.StatusServer.calibration``). Each ``framing.guidance`` call contains one comparison of
  the samples with its zones (``framing.compare``) and the pixel-sensitivity test.

**What is measured, and what is not added twice (the independent review of 17 December 2026, finding 7).** Until then
this script timed one ``guidance()`` call and, beside it, one ``compare()`` call, and the status record added the two
and called the sum "a page's request": the comparison was counted twice, and the route's second ``guidance()`` call
not at all. Now the request is measured as it is served:

- ``request.handler_ms``: the route's own method, called here as the page's handler calls it, for a draft that
  changed since the last request (the draft is composed again) and for one that did not (the composed draft is
  reused), ``--repeat`` times each;
- ``request.http_ms``: the whole request over the loopback interface from a client's side (the headers a page
  sends, the answer read to its end: the handler, the JSON of every sample, and HTTP);
- ``request.parts_ms``: the handler's parts timed on their own, for reading only: the trail's copy, the guidance for
  the active zones, the guidance for the draft, and one comparison. **The comparison is inside each guidance figure
  and is not to be added to them**; ``request.parts_sum_ms`` is copy + guidance + guidance, to set beside
  ``handler_ms``.

Usage (from the repository root):

    PYTHONPATH=src python benchmarks/runner/calibration_cost.py [--samples 512] [--zones 16] [--people 4] [--out FILE]

Prints one JSON document with the workload (samples kept, zones active and drafted, picture size, repeats) and the
figures: microseconds a ``record`` call (median, 99th percentile, largest), with and without the trail, and
milliseconds for the request. Figures are this machine's, under whatever else it was doing; they are measurements,
not limits. The request thread shares the interpreter with the runtime's loop: what a request costs the loop's
frames while both run is NOT measured here (it needs a run on the device).
"""

from __future__ import annotations

import argparse
import http.client
import json
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from sentinel import framing
from sentinel.config import ZoneConfig
from sentinel.contracts import NormalizedBox, PixelFormat, TrackObservation, TrackStatus
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.status_page import StatusServer, ZoneStore
from sentinel.storage.database import Database
from sentinel.zone_overlay import ZoneView

WIDTH, HEIGHT = 640, 480


def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {"median": round(statistics.median(ordered), 3), "p99": round(ordered[int(0.99 * (len(ordered) - 1))], 3),
            "max": round(ordered[-1], 3)}


def polygons(count: int, shift: float = 0.0) -> list[list[list[float]]]:
    """``count`` four-cornered floor zones side by side along the bottom of the picture (``shift``: moved down)."""
    width = 0.9 / count
    return [[[round(0.05 + n * width, 4), round(0.6 + shift, 4)], [round(0.05 + (n + 1) * width, 4), round(0.6 + shift, 4)],
             [round(0.05 + (n + 1) * width, 4), 0.995], [round(0.05 + n * width, 4), 0.995]] for n in range(count)]


def zones(count: int) -> list[ZoneConfig]:
    return [ZoneConfig(zone_id=f"z{n}", polygon=polygon) for n, polygon in enumerate(polygons(count))]


def record_cost(people: int, frames: int, *, trail: bool) -> dict[str, float]:
    """Microseconds one ``ZoneView.record`` call takes for ``people`` confirmed, detected people a frame."""
    clock = FakeClock(utc=datetime(2026, 12, 16, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    view = ZoneView(zones(2), trail=framing.FootTrail(clock) if trail else None)
    took = []
    for index in range(frames):
        clock.advance(1 / 15)
        frame = stamper.stamp(native_width=WIDTH, native_height=HEIGHT, pixel_format=PixelFormat.BGR, source_pts=None)
        seen = [TrackObservation.detected(frame, track_id=track, confidence=0.9, status=TrackStatus.CONFIRMED,
                                          box=NormalizedBox(x1=0.1 + 0.2 * track, y1=0.3, x2=0.2 + 0.2 * track,
                                                            y2=0.9 + 0.0001 * (index % 50)))
                for track in range(people)]
        started = time.perf_counter_ns()
        view.record(frame, seen, frozenset(range(people)))
        took.append((time.perf_counter_ns() - started) / 1000)
    return _stats(took)


def full_trail(samples: int) -> framing.FootTrail:
    """A trail of ``samples`` measured foot points near the bottom of a 640 x 480 picture."""
    clock = FakeClock(utc=datetime(2026, 12, 16, tzinfo=timezone.utc))
    stamper = FrameStamper("cam-1", clock)
    stamper.connect()
    trail = framing.FootTrail(clock)
    for index in range(samples):
        clock.advance(0.01)
        frame = stamper.stamp(native_width=WIDTH, native_height=HEIGHT, pixel_format=PixelFormat.BGR, source_pts=None)
        x, y = 0.1 + 0.8 * (index % 97) / 97, 0.9 + 0.099 * (index % 31) / 31
        trail.record(frame, [framing.Measured(track_id=index, confirmed=True, predicted=False, detected=True,
                                              box=NormalizedBox(x1=x - 0.04, y1=0.4, x2=x + 0.04, y2=y))])
    return trail


def request_cost(samples: int, zone_count: int, repeat: int) -> dict[str, object]:
    """Milliseconds the editor's calibration request takes on a trail of ``samples`` samples, ``zone_count`` active
    zones and a draft that moves every one of them (see the module's notes for what each figure contains)."""
    active = zones(zone_count)
    trail = full_trail(samples)
    view = ZoneView(active, trail=trail)

    def draft(number: int) -> dict[str, object]:
        # every zone's upper edge one pixel lower than the active one's: a draft that differs in every zone
        moved = polygons(zone_count, shift=1 / HEIGHT)
        return {"n": number, "zones": [{"zone_id": f"z{n}", "from": f"z{n}", "polygon": moved[n]}
                                       for n in range(zone_count)]}

    with tempfile.TemporaryDirectory(prefix="sentinel-calibration-") as work:
        folder = Path(work)
        config = folder / "live.yaml"
        config.write_text(json.dumps({"config_version": 1, "camera": {"id": "cam-1"},
                                      "zones": [{"zone_id": zone.zone_id, "polygon": zone.polygon} for zone in active]}))
        Database.open(folder / "sentinel.db").close()
        server = StatusServer(0, lambda: {"live": {"video": "fresh"}}, folder / "sentinel.db", zones=lambda: view,
                              zone_store=ZoneStore(config, active))
        server.start()
        try:
            port = server.address[1]
            code, first = server.calibration(draft(0))
            if code != 200 or first.get("draft", {}).get("problem") or len(first["drafted"]) != zone_count:
                raise SystemExit(f"the calibration route did not answer the draft: {code} {first.get('draft')}")
            handler_new, handler_same, over_http = [], [], []
            for index in range(repeat):
                started = time.perf_counter_ns()
                server.calibration(draft(index + 1))  # a draft the store has not composed yet
                handler_new.append((time.perf_counter_ns() - started) / 1e6)
                started = time.perf_counter_ns()
                server.calibration(draft(index + 1))  # the same draft again, as the page asks while nothing changes
                handler_same.append((time.perf_counter_ns() - started) / 1e6)
            headers = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
                       "X-Sentinel-Token": server.chat_token, "Sec-Fetch-Site": "same-origin"}
            answer_bytes = 0
            for index in range(repeat):
                body = json.dumps(draft(repeat + 1 + index)).encode()
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                try:
                    started = time.perf_counter_ns()
                    connection.request("POST", "/zones/calibration", body=body, headers=headers)
                    response = connection.getresponse()
                    data = response.read()
                    over_http.append((time.perf_counter_ns() - started) / 1e6)
                finally:
                    connection.close()
                if response.status != 200:
                    raise SystemExit(f"the calibration request was answered {response.status}")
                answer_bytes = len(data)
        finally:
            server.stop(5.0)
    drafted = [ZoneConfig(zone_id=f"z{n}", polygon=polygon)
               for n, polygon in enumerate(polygons(zone_count, shift=1 / HEIGHT))]
    parts: dict[str, list[float]] = {"trail_copy": [], "guidance_active_zones": [], "guidance_draft_zones": [],
                                     "one_comparison": []}
    for _ in range(repeat):
        started = time.perf_counter_ns()
        snapshot = trail.snapshot()
        parts["trail_copy"].append((time.perf_counter_ns() - started) / 1e6)
        started = time.perf_counter_ns()
        framing.guidance(snapshot, active, video="fresh")
        parts["guidance_active_zones"].append((time.perf_counter_ns() - started) / 1e6)
        started = time.perf_counter_ns()
        framing.guidance(snapshot, drafted, video="fresh", members=True)
        parts["guidance_draft_zones"].append((time.perf_counter_ns() - started) / 1e6)
        started = time.perf_counter_ns()
        framing.compare(snapshot["samples"], active)
        parts["one_comparison"].append((time.perf_counter_ns() - started) / 1e6)
    timed = {name: _stats(values) for name, values in parts.items()}
    return {
        "workload": {"samples_kept": len(trail.snapshot()["samples"]), "zones_active": zone_count,
                     "zones_drafted": zone_count, "picture": [WIDTH, HEIGHT], "repeats_each": repeat,
                     "answer_bytes": answer_bytes},
        "handler_ms": {"draft_changed": _stats(handler_new), "draft_unchanged": _stats(handler_same)},
        "http_ms": _stats(over_http),
        "parts_ms": timed,
        "parts_sum_ms": round(sum(timed[name]["median"] for name in ("trail_copy", "guidance_active_zones",
                                                                      "guidance_draft_zones")), 3),
        "parts_note": "each guidance figure contains one comparison; one_comparison is shown for reading and is "
                      "not added to them. parts_sum_ms is trail_copy + the two guidance medians",
        "not_measured": "the request's effect on the runtime's frame loop while both run (one interpreter lock): it "
                        "needs a run on the device",
    }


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
        "request": request_cost(args.samples, args.zones, args.repeat),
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
