"""Beta.2, demo finding F2: the runtime lists known people first in its status rows, before the bound on full rows,
and every other track briefly after them; through the real runtime loop (two_person_runtime.World).

Synthetic people: A (enrolled) on a high track number, B and C (not enrolled) on lower ones, standing apart; the bound on
full rows lowered to 2 so that it binds. The order is the displayed state's (sentinel.face_rows): a current match, then
a retained one, then everyone else, each by stream epoch and track number.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from two_person_runtime import Det, Face, Scene, World

from sentinel import demo_runtime
from sentinel.status_page import status_regions, build_status

B_BOX, C_BOX, A_BOX = (0.08, 0.20, 0.24, 0.85), (0.42, 0.20, 0.58, 0.85), (0.74, 0.20, 0.90, 0.85)


def face_of(box):
    cx = (box[0] + box[2]) / 2
    return (round(cx - 0.018, 6), 0.23, round(cx + 0.018, 6), 0.305)


def room(a_face: bool = True) -> Scene:
    faces = [Face("B", face_of(B_BOX)), Face("C", face_of(C_BOX))] + ([Face("A", face_of(A_BOX))] if a_face else [])
    return Scene((Det(1, B_BOX, "B"), Det(2, C_BOX, "C"), Det(7, A_BOX, "A")), tuple(faces))


def tracks(world: World) -> tuple[list[tuple[int, str]], list[int]]:
    live = world.runtime.snapshot()["live"]
    return ([(row["track_id"], row["state"]) for row in live["faces"]],
            [row["track_id"] for row in live.get("faces_more") or []])


def drawn(world: World) -> list[str]:
    import re

    from datetime import datetime, timezone

    document = build_status(world.runtime.snapshot(), {"state": "available"}, datetime.now(timezone.utc))
    return re.findall(r'data-key="([pb]-\d+-\d+)"', status_regions(document)["faces"])


@pytest.mark.parametrize("mode", ["retention", "plain"])
def test_a_known_person_is_listed_first_before_the_bound_and_every_track_stays_listed(mode: str, tmp_path: Path,
                                                                                    monkeypatch) -> None:
    monkeypatch.setattr(demo_runtime, "MAX_FACE_ROWS", 2)
    world = World("order", mode, fps=10, latency_s=0.9, work=tmp_path)
    try:
        world.frame(room())
        full, more = tracks(world)
        assert [track for track, _ in full] == [1, 2]  # nobody known yet: track order
        for _ in range(40):
            world.frame(room())
        full, more = tracks(world)
        assert full[0] == (7, "known"), full  # before beta.2: the first two by track number, and A not listed at all
        assert [track for track, _ in full[1:]] == [1] and more == [2]
        assert drawn(world) == ["p-1-7", "p-1-1", "b-1-2"]  # the page draws the same order, every track listed
        for _ in range(60):  # A looks away: retained (an association, or the raw state on a retained basis), still first
            world.frame(room(a_face=False))
        full, more = tracks(world)
        assert full[0][0] == 7 and more == [2]
        row = world.runtime.snapshot()["live"]["faces"][0]
        assert (row.get("association") or {}).get("state") == "retained" or row["basis"] == "retained"
        if mode == "plain":  # past the raw rule's 30 s expiry: not known any more, listed at its track's place again
            for _ in range(300):
                world.frame(room(a_face=False))
            full, more = tracks(world)
            assert [track for track, _ in full] == [1, 2] and more == [7] and drawn(world) == ["p-1-1", "p-1-2", "b-1-7"]
    finally:
        world.close()
