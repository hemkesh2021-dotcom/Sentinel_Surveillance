"""The labelled doorway replays of the beta.2 doorway batch, written from their scripts.

Each replay is a scripted scene (``doorway_runs.Scene``: who is detected where on each frame, when frames stop) and
labels written from that script by hand: every visit to the zone (when the person's feet entered and left it, whether
the departure was in view) and every interval without frames. Nothing in a label comes from Sentinel. The files
under ``tests/replay/fixtures/doorway`` are this module's output (a test compares them), in the format of the
incident overview's replays, so that the build before this batch and the build after it are scored on the very same
files (``benchmarks/runner/doorway_compare.py``). They hold no zone setting that an earlier build does not read.

People walk: a foot point moves a quarter of the picture's width a second and crosses the zone's edge (x = 0.6)
between two frames, as a person does. The zone is the doorway in the lower right of the picture.

    PYTHONPATH=src:tests/support python tests/support/doorway_fixtures.py   # writes the files again
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from doorway_runs import DOOR, Scene

FOLDER = Path(__file__).resolve().parents[1] / "replay" / "fixtures" / "doorway"
START_UTC = "2026-12-16T12:00:00Z"
ZONE = {"zone_id": "door", "polygon": DOOR}
Y = 0.8


def visit(enters_ms: int, leaves_ms: int, seen: bool = True, because: str | None = None,
          undetected: list[list[int]] | None = None) -> dict[str, Any]:
    return {"zone": "door", "enters_ms": enters_ms, "leaves_ms": leaves_ms, "departure_seen": seen,
            **({} if because is None else {"departure_unknown_because": because}),
            **({} if not undetected else {"undetected_ms": undetected})}


def replays() -> list[dict[str, Any]]:
    made = []

    def add(name: str, title: str, scene: Scene, end_ms: int, visits: list[dict[str, Any]],
            gaps: list[list[int]] | None = None, required: bool = True) -> None:
        made.append({"name": name, "title": title, "order": len(made) + 1, "required": required,
                     "start_utc": START_UTC, "end_ms": end_ms, "zones": [ZONE], "timeline": scene.lines(end_ms),
                     "labels": {"visits": visits, "coverage_gaps_ms": gaps or []}})

    # 1. Nobody enters: a walk up to the doorway and back, outside the zone throughout.
    add("outside_pass", "A walk past the doorway, outside the zone",
        Scene("outside_pass").path(1, [(0, 0.2, Y), (3000, 0.55, Y), (6000, 0.2, Y)]), 8000, [])
    # 2. One visit, entered and left in view: in at 1.2 s (x = 0.6), out at 6.8 s, then in view outside.
    add("entry_and_exit", "One visit: walks in, stays, walks out in view",
        Scene("entry_and_exit").path(1, [(0, 0.3, Y), (2000, 0.8, Y), (6000, 0.8, Y), (8000, 0.3, Y), (11000, 0.3, Y)]),
        11500, [visit(1200, 6800)])
    # 3. Two visits by the same walk: out in view, and in again.
    add("re_entry", "Two visits: out in view, then in again",
        Scene("re_entry").path(1, [(0, 0.3, Y), (2000, 0.8, Y), (6000, 0.8, Y), (8000, 0.3, Y), (11000, 0.3, Y),
                                   (13000, 0.8, Y), (16000, 0.8, Y), (18000, 0.3, Y), (21000, 0.3, Y)]),
        21500, [visit(1200, 6800), visit(12200, 16800)])
    # 4. The trial's sequence as a synthetic equivalent, with a known script: one person is in the doorway when the
    #    video starts; their track is lost for 2.2 s and found under another number; the video stalls for 3 s; a
    #    third track walks out in view at 15.8 s. A second person is first seen in the doorway at 20 s and walks
    #    out in view at 23.8 s. Two visits, four presences.
    add("four_presences_two_visits", "Four presences, two visits: a lost track, a stall, an exit in view, a second person",
        (Scene("four_presences_two_visits").stand(1, 0.8, Y, 0, 4000).stand(2, 0.8, Y, 6200, 9000).stall(9000, 12000)
         .path(3, [(12000, 0.8, Y), (15000, 0.8, Y), (17000, 0.3, Y), (19000, 0.3, Y)])
         .path(4, [(20000, 0.8, Y), (23000, 0.8, Y), (25000, 0.3, Y), (27500, 0.3, Y)])),
        28000, [visit(0, 15800, undetected=[[4000, 6200]]), visit(20000, 23800)], [[9000, 12000]])
    # 5. One visit with three seconds of missing frames in it: the track before the gap and the one after it.
    add("missed_frames_during_visit", "One visit with a three-second interval without frames",
        (Scene("missed_frames_during_visit").path(1, [(0, 0.3, Y), (2000, 0.8, Y), (5000, 0.8, Y)]).stall(5000, 8000)
         .path(2, [(8000, 0.8, Y), (11000, 0.8, Y), (13000, 0.3, Y), (15500, 0.3, Y)])),
        16000, [visit(1200, 11800)], [[5000, 8000]])
    # 6. Two people in the doorway at once, each walking in and out in view, apart from one another.
    add("two_people", "Two people at once, each in and out in view",
        (Scene("two_people").path(1, [(0, 0.3, 0.72), (2000, 0.8, 0.72), (6000, 0.8, 0.72), (8000, 0.3, 0.72),
                                      (10500, 0.3, 0.72)])
         .path(2, [(500, 0.3, 0.98), (2500, 0.8, 0.98), (8000, 0.8, 0.98), (10000, 0.3, 0.98), (12500, 0.3, 0.98)])),
        13000, [visit(1200, 6800), visit(1700, 8800)])
    # 7. A control for what cannot be known: one person stands in the doorway while the tracker changes their number
    #    without a gap. One visit; the record alone cannot tell it from two.
    add("number_change_while_standing", "One visit: the tracker changes the person's number while they stand",
        (Scene("number_change_while_standing").path(1, [(0, 0.3, Y), (2000, 0.8, Y), (4026, 0.8, Y)])
         .path(2, [(4026, 0.8, Y), (7000, 0.8, Y), (9000, 0.3, Y), (11500, 0.3, Y)])),
        12000, [visit(1200, 7800)], required=False)
    return made


def write(folder: Path = FOLDER) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for replay in replays():
        path = folder / f"{replay['order']:02d}_{replay['name']}.json"
        # the labels and settings spread out for reading; the timeline one event a line
        head = json.dumps({key: value for key, value in replay.items() if key != "timeline"}, indent=1)
        events = ",\n".join("  " + json.dumps(event, separators=(",", ":")) for event in replay["timeline"])
        path.write_text(f'{head[:-2]},\n "timeline": [\n{events}\n ]\n}}\n')
        paths.append(path)
    return paths


if __name__ == "__main__":
    for written in write():
        print(written)
