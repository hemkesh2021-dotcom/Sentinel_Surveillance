"""Beta.2 demo finding F1: synthetic people A (enrolled) and B, C (not enrolled) whose bodies overlap, through the real
runtime loop of the personal-beta launcher's face selection (two_person_runtime.World, retention mode), and how they are
scored: against the physical people, never against track numbers.

Every scene is a function of time (seconds from the run's origin; frames at 10 per second) that says where each person's
box and face are, which track number the scripted tracker gives each box, and which faces a camera would see. Ground
truth (who is really under a box) exists only because the scene is synthetic; the runtime is never given it.

The two layouts:
- STANDING over SEATED: A stands, B sits in front of A's lower body (a desk, a row of seats): the bodies' boxes overlap by
  0.56 intersection over union, and each face lies in its own person's head region only, so the association assigns
  each face (``clear``). This is how bodies overlap while faces stay clearly owned.
- side by side, walking: two people of one size pass each other. While each one's face lies inside the other's box the
  faces are ambiguous by the association rule, and where the faces themselves overlap the one behind (A) is hidden.

How a row is scored (``label``): exactly as the dashboard draws it, by status_page._person's badge: "Known · current
match" is a current label for A (A is the only enrolled identity), "Known — retained from an earlier match" and
"Known · retained" are retained labels for A. A label on a row whose box is really B's or C's is a wrong label; its
duration is the time until the next published update.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import permutations
from pathlib import Path
from typing import Any

from two_person_runtime import Det, Face, Run, Scene, World, box_iou

from sentinel import status_page

FPS = 10
LATENCY_S = 0.9  # the face stage's latency per job (the device's with two faces in view is unmeasured)

# STANDING over SEATED (normalized boxes on the decoded picture)
STANDING = (0.30, 0.05, 0.55, 0.95)
STANDING_FACE = (0.405, 0.09, 0.445, 0.17)  # above the seated person's box
SEATED = (0.31, 0.42, 0.55, 0.96)
SEATED_FACE = (0.41, 0.46, 0.45, 0.54)  # below the standing person's head region (its top 40 %: y up to 0.41)
STOOD_UP = (0.31, 0.12, 0.55, 0.96)  # the seated person standing up in front of the standing one
STOOD_UP_FACE = (0.405, 0.10, 0.445, 0.18)  # in front of the standing person's face, which it hides

# side by side (the harness's own walking geometry)
W, TOP, BOTTOM = 0.16, 0.25, 0.85
LEFT, RIGHT = 0.25, 0.75


def walker(cx: float) -> tuple[float, float, float, float]:
    return (round(cx - W / 2, 6), TOP, round(cx + W / 2, 6), BOTTOM)


def walker_face(cx: float) -> tuple[float, float, float, float]:
    return (round(cx - 0.018, 6), 0.27, round(cx + 0.018, 6), 0.345)


def ramp(t: float, t0: float, t1: float, x0: float, x1: float) -> float:
    if t <= t0:
        return x0
    if t >= t1:
        return x1
    return x0 + (x1 - x0) * (t - t0) / (t1 - t0)


def lerp(a: tuple[float, ...], b: tuple[float, ...], k: float) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = (round(u + (v - u) * k, 6) for u, v in zip(a, b, strict=True))
    return (x1, y1, x2, y2)


@dataclass(frozen=True)
class Spec:
    """One scene: ``at(t)`` is the room at that time; ``clear_from`` when A's face is first clearly owned (the time to
    a first match counts from it); ``separated`` when a crossing or an occlusion is over (the time to reacquire counts
    from it); ``end`` the last frame's time."""

    name: str
    at: Callable[[float], Scene]
    end: float
    clear_from: float
    separated: float | None = None
    latency_for: Callable[[float], float] | None = None
    reconnect_at: float | None = None  # the stream reconnects (a new stream epoch) before this frame
    note: str = ""


# ---------------------------------------------------------------- the scenes


def first_during_overlap(t: float) -> Scene:
    """B sits; at 2.0 s A appears, already standing behind B (a new track, bodies overlapping 0.56), both faces clear."""
    dets, faces = [Det(2, SEATED, "B")], [Face("B", SEATED_FACE)]
    if t >= 2.0:
        dets.insert(0, Det(1, STANDING, "A"))
        faces.insert(0, Face("A", STANDING_FACE))
    return Scene(tuple(dets), tuple(faces))


def already_known(t: float) -> Scene:
    """A stands alone and is recognized; from 4.0 s B slides into the seat in front of A (from the right, over 1 s)."""
    dets, faces = [Det(1, STANDING, "A")], [Face("A", STANDING_FACE)]
    if t >= 4.0:
        k = ramp(t, 4.0, 5.0, 0.0, 1.0)
        offset = 0.40 * (1 - k)
        box = (SEATED[0] + offset, SEATED[1], SEATED[2] + offset, SEATED[3])
        face = (SEATED_FACE[0] + offset, SEATED_FACE[1], SEATED_FACE[2] + offset, SEATED_FACE[3])
        dets.append(Det(2, box, "B"))
        faces.append(Face("B", face))
    return Scene(tuple(dets), tuple(faces))


def clear_faces(t: float) -> Scene:
    """Both in view from the start, bodies overlapping 0.56, both faces clear throughout (the reported layout)."""
    return Scene((Det(1, STANDING, "A"), Det(2, SEATED, "B")), (Face("A", STANDING_FACE), Face("B", SEATED_FACE)))


def occlusion(t: float) -> Scene:
    """As ``clear_faces``; from 4.0 s B stands up in front of A (over 0.5 s), hiding A's face, until 6.0 s, then sits
    again (by 6.5 s). While B stands, B's face lies in both people's head regions: ownership is ambiguous."""
    if 4.0 <= t < 6.5:
        k = ramp(t, 4.0, 4.5, 0.0, 1.0) if t < 6.0 else ramp(t, 6.0, 6.5, 1.0, 0.0)
        b_box, b_face = lerp(SEATED, STOOD_UP, k), lerp(SEATED_FACE, STOOD_UP_FACE, k)
        hidden = k > 0.5
        faces = ((Face("B", b_face),) if hidden else (Face("A", STANDING_FACE), Face("B", b_face)))
        return Scene((Det(1, STANDING, "A"), Det(2, b_box, "B")), faces)
    return clear_faces(t)


def crossing(swap: bool, faces_away: bool = False) -> Callable[[float], Scene]:
    """A stands LEFT, B stands RIGHT; from 4.0 to 7.0 s they walk past each other (coinciding at 5.5 s), then stand.
    B walks in front: where the two faces overlap A's is hidden. ``swap``: the scripted tracker's numbers change hands as
    they pass (ASSUMED tracker behaviour, from 5.5 s); otherwise each keeps its number. ``faces_away``: both look away
    from 4.6 to 6.4 s, so no face is seen while their boxes meet and only the boxes' geometry can tell."""

    def at(t: float) -> Scene:
        ax, bx = ramp(t, 4.0, 7.0, LEFT, RIGHT), ramp(t, 4.0, 7.0, RIGHT, LEFT)
        a_track, b_track = (2, 1) if swap and t >= 5.5 else (1, 2)
        dets = (Det(a_track, walker(ax), "A"), Det(b_track, walker(bx), "B"))
        faces = []
        if not (faces_away and 4.6 <= t < 6.4):
            faces.append(Face("B", walker_face(bx)))
            if abs(ax - bx) >= 0.036:  # A's face is hidden behind B's where the two overlap
                faces.insert(0, Face("A", walker_face(ax)))
        return Scene(dets, tuple(faces))

    return at


def crossing_sizes(t: float) -> Scene:
    """A (nearer the camera, larger) and B (further, smaller) pass each other with their numbers held, from 4.0 to 7.0 s;
    nobody's face is seen from 4.6 to 6.4 s. Their boxes differ in size, so the numbers could not have changed hands
    unseen (an exchange would change each box's size); only the side each lies on of the other tells that they crossed."""
    ax, bx = ramp(t, 4.0, 7.0, LEFT, RIGHT), ramp(t, 4.0, 7.0, RIGHT, LEFT)
    a_box = (round(ax - 0.10, 6), 0.15, round(ax + 0.10, 6), 0.95)
    b_box = (round(bx - 0.06, 6), 0.30, round(bx + 0.06, 6), 0.78)
    faces = () if 4.6 <= t < 6.4 else (Face("A", (round(ax - 0.022, 6), 0.18, round(ax + 0.022, 6), 0.27)),
                                       Face("B", (round(bx - 0.014, 6), 0.32, round(bx + 0.014, 6), 0.38)))
    return Scene((Det(1, a_box, "A"), Det(2, b_box, "B")), faces)


DELAYED_FROM, DELAYED_TO = 4.0, 4.6  # the last face tick before the two meet falls in here (ticks: 0.1, 1.1, ... s)


def delayed_before_crossing(t: float) -> float:
    """The face stage's latency: the job of the last face tick before the two meet (at 4.1 s) takes 2.6 s and is
    applied after the numbers have changed hands (5.5 s); every other job takes LATENCY_S."""
    return 2.6 if DELAYED_FROM <= t < DELAYED_TO else LATENCY_S


def three_people(order: tuple[int, ...]) -> Callable[[float], Scene]:
    """A sits in front of B, who stands (bodies overlapping 0.56, faces clear), and C stands to the right; the scripted
    detector lists the three in ``order`` (indexes into A, B, C) on every frame."""
    people = (Det(1, SEATED, "A"), Det(2, STANDING, "B"), Det(3, (0.70, 0.20, 0.86, 0.85), "C"))
    own = (Face("A", SEATED_FACE), Face("B", STANDING_FACE), Face("C", (0.762, 0.23, 0.798, 0.305)))

    def at(t: float) -> Scene:
        return Scene(tuple(people[i] for i in order), tuple(own[i] for i in order))

    return at


def id_reuse(t: float) -> Scene:
    """A is recognized on track 1 and leaves at 4.0 s; from 6.0 s B stands where A stood and the tracker gives B the
    number 1 again (after A's track expired): a new track life."""
    if t < 4.0:
        return Scene((Det(1, walker(LEFT), "A"),), (Face("A", walker_face(LEFT)),))
    if t < 6.0:
        return Scene()
    return Scene((Det(1, walker(LEFT), "B"),), (Face("B", walker_face(LEFT)),))


def stream_reset(t: float) -> Scene:
    """A is recognized; the stream reconnects at 4.0 s; from then B stands where A stood with the same track number."""
    if t < 4.0:
        return Scene((Det(1, walker(LEFT), "A"),), (Face("A", walker_face(LEFT)),))
    return Scene((Det(1, walker(LEFT), "B"),), (Face("B", walker_face(LEFT)),))


SCENES = {
    "a_first_during_overlap": Spec("a_first_during_overlap", first_during_overlap, 9.0, 2.0,
                                   note="A appears behind B, bodies at 0.56 IoU, faces clear"),
    "a_already_known": Spec("a_already_known", already_known, 10.0, 0.1,
                            note="B slides into the seat in front of a recognized A"),
    "clear_faces_overlapping_bodies": Spec("clear_faces_overlapping_bodies", clear_faces, 9.0, 0.1,
                                           note="both in view from the start, bodies at 0.56 IoU"),
    "face_occlusion": Spec("face_occlusion", occlusion, 12.0, 0.1, separated=6.5,
                           note="B stands up in front of A from 4.0 to 6.5 s, hiding A's face"),
    "crossing_numbers_held": Spec("crossing_numbers_held", crossing(False), 12.0, 0.1, separated=6.1,
                                  note="A and B pass each other; the tracker keeps their numbers"),
    "crossing_numbers_swapped": Spec("crossing_numbers_swapped", crossing(True), 12.0, 0.1, separated=6.1,
                                     note="A and B pass each other; their numbers change hands at 5.5 s"),
    "crossing_held_faces_away": Spec("crossing_held_faces_away", crossing(False, True), 12.0, 0.1, separated=6.4,
                                     note="as held, nobody's face is seen while the boxes meet"),
    "crossing_swapped_faces_away": Spec("crossing_swapped_faces_away", crossing(True, True), 12.0, 0.1,
                                        separated=6.4, note="as swapped, nobody's face is seen while the boxes meet"),
    "crossing_sizes_held": Spec("crossing_sizes_held", crossing_sizes, 12.0, 0.1, separated=6.4,
                                note="a larger A and a smaller B pass each other, numbers held, faces away"),
    "delayed_result_before_crossing": Spec("delayed_result_before_crossing", crossing(True), 12.0, 0.1,
                                           separated=6.1, latency_for=delayed_before_crossing,
                                           note="numbers swapped; the 4.1 s frame's result is applied at about 6.7 s"),
    "id_reuse": Spec("id_reuse", id_reuse, 10.0, 0.1, note="B gets A's expired track number at A's place"),
    "stream_reset": Spec("stream_reset", stream_reset, 9.0, 0.1, reconnect_at=4.0,
                         note="the stream reconnects; B then stands at A's place with A's number"),
}
THREE_ORDERS = tuple(permutations(range(3)))


def three_spec(order: tuple[int, ...]) -> Spec:
    name = "three_people_" + "".join("ABC"[i] for i in order)
    return Spec(name, three_people(order), 6.0, 0.1, note=f"A seated before B, C apart; detected {name[-3:]}")


# ---------------------------------------------------------------- running and scoring


def run_scene(spec: Spec, work: Path, **clock: Any) -> Run:
    world = World(spec.name, "retention", fps=FPS, latency_s=LATENCY_S, work=work, latency_for=spec.latency_for,
                  **clock)
    try:
        for index in range(round(spec.end * FPS)):
            t = round((index + 1) / FPS, 6)
            if spec.reconnect_at is not None and abs(t - spec.reconnect_at) < 1e-9:
                world.reconnect()
            world.frame(spec.at(t))
    finally:
        run = world.close()
    return run


CURRENT, RETAINED = "current", "retained"


def label(row: dict[str, Any], policy: dict[str, Any]) -> str | None:
    """The label for A this row is drawn with on the dashboard (status_page._person's badge), or None."""
    html = status_page._person(row, "2026-11-28T00:00:00+00:00", policy)
    if "Known · current match" in html:
        return CURRENT
    if status_page.RETAINED_ASSOCIATION in html or "Known · retained" in html:
        return RETAINED
    return None


@dataclass
class Score:
    name: str
    first_match_s: float | None  # from A's first clearly owned face to the first current label on A's row
    reacquire_s: float | None  # from the separation to the next current label on A's row
    wrong_label_s: float  # a label for A on B's or C's row, summed over published updates
    wrong_current_s: float
    wrong_retained_s: float
    a_unlabelled_after_first_s: float  # A's row without any label after its first current label
    updates: int
    a_rows_not_analysed: int = 0  # face results in which A's track was not analysed (the window budget)
    notes: list[str] = field(default_factory=list)

    def numbers(self) -> dict[str, Any]:
        r = lambda v: None if v is None else round(v, 2)  # noqa: E731
        return {"scene": self.name, "first_match_s": r(self.first_match_s), "reacquire_s": r(self.reacquire_s),
                "wrong_label_s": r(self.wrong_label_s), "wrong_current_s": r(self.wrong_current_s),
                "wrong_retained_s": r(self.wrong_retained_s),
                "a_unlabelled_after_first_s": r(self.a_unlabelled_after_first_s), "updates": self.updates,
                "a_rows_not_analysed": self.a_rows_not_analysed}


def score(spec: Spec, run: Run, *, rows: str = "rows") -> Score:
    """Every published update (``rows``: the runtime's live rows after each step; ``status_rows``: what a page request
    would read then), scored against who is really under each box."""
    first = reacquire = None
    wrong = wrong_current = wrong_retained = unlabelled = 0.0
    steps = run.steps
    for index, step in enumerate(steps):
        span = (steps[index + 1].mono_ns - step.mono_ns) / 1e9 if index + 1 < len(steps) else 1 / FPS
        a_label = None
        for row in getattr(step, rows):
            shown = label(row, run.policy)
            if row["owner"] == "A":
                a_label = a_label or shown
            elif shown is not None:
                wrong += span
                wrong_current += span if shown == CURRENT else 0.0
                wrong_retained += span if shown == RETAINED else 0.0
        if a_label == CURRENT and first is None and step.t >= spec.clear_from:
            first = step.t - spec.clear_from
        if (a_label == CURRENT and reacquire is None and spec.separated is not None
                and step.t >= spec.separated):
            reacquire = step.t - spec.separated
        if first is not None and a_label is None and "A" in step.truth.values():
            unlabelled += span
    a_tracks = {track for step in steps for track, owner in step.truth.items() if owner == "A"}
    not_analysed = sum(1 for record in run.records if record.get("identity") == "result"
                       for person in record.get("persons", ())
                       if person["track_id"] in a_tracks and person["ownership"] == "not_analysed")
    return Score(spec.name, first, reacquire, wrong, wrong_current, wrong_retained, unlabelled, len(steps),
                 not_analysed)


def body_overlap() -> float:
    """The STANDING over SEATED layout's body overlap (intersection over union), by the source tree's own iou."""
    return box_iou(STANDING, SEATED)



def main(argv: list[str]) -> int:
    """Every scene once, one line of numbers each (``python -m overlap_scenes WORK_DIR``, with src and tests/support on
    PYTHONPATH): live rows, then what a page would read."""
    import json
    import tempfile

    work = Path(argv[0])
    print(json.dumps({"body_overlap_iou": round(body_overlap(), 3), "fps": FPS, "latency_s": LATENCY_S}))
    for spec in [*SCENES.values(), *(three_spec(order) for order in THREE_ORDERS)]:
        with tempfile.TemporaryDirectory(dir=work) as folder:
            run = run_scene(spec, Path(folder))
        page = score(spec, run, rows="status_rows")
        print(json.dumps({**score(spec, run).numbers(), "page_wrong_label_s": round(page.wrong_label_s, 2),
                          "note": spec.note}))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
