"""Beta.2, demo finding F1: an enrolled face recognized while bodies overlap, and nobody else ever labelled with it.

OPERATOR-REPORTED (not a validation): during a university demonstration, with several people in view, the maintainer's
enrolled face went unrecognized; the build already tracked people with ByteTrack. An offline control on the accepted
build (11e4484) with about 54 % body-box overlap showed that repeated continuity resets could suppress all five clearly
owned face samples. Reproduced here on the beta.2 branch through the real runtime loop of the launcher's face selection
(two_person_runtime.World, retention mode): with two people whose bodies overlap and whose faces each lie in one
person's head region only, the continuity monitor broke both tracks on every frame (overlap alone was a break), so every
face result, applied about a second after its frame, came from before the latest break and was never counted.

Now (identity.continuity, identity.state, runtime.EdgeCore): overlap alone is no break; two overlapping tracks break
where their numbers could have changed hands or they have passed each other (a crossing); a face result that finds a
person's face ownership ambiguous clears that track's identity as a break does; the match threshold, margin, quality
gate, confirmations, association geometry and the face stage's window budget are unchanged.

Scored against the physical people (overlap_scenes.score), never against track numbers: at every published update, and
in what a page would read then, a label for A on B's or C's row is a wrong label. Synthetic people only: A enrolled
(cosine 0.993 to the enrolled vector), B and C not; scripted boxes, track numbers and faces; no camera, no model.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from overlap_scenes import (
    CURRENT,
    DELAYED_FROM,
    DELAYED_TO,
    LATENCY_S,
    SCENES,
    THREE_ORDERS,
    body_overlap,
    label,
    run_scene,
    score,
    three_spec,
)

REALISTIC = {"clock_read_ns": 1_500, "tracker_lag_ns": 60_000_000, "status_refresh_s": 0.5}  # a clock like a real one
# Two face results a second apart, each applied LATENCY_S after its frame, plus a frame and the first tick's alignment
FIRST_MATCH_BOUND_S = 1.0 + LATENCY_S + 0.5


def scored(name: str, tmp_path: Path, **clock):
    spec = SCENES[name]
    run = run_scene(spec, tmp_path, **clock)
    live, page = score(spec, run), score(spec, run, rows="status_rows")
    assert live.wrong_label_s == 0.0 and page.wrong_label_s == 0.0, (live.numbers(), page.numbers())
    return run, live, page


def a_row_labels(run, rows: str = "rows") -> list[tuple[float, str | None]]:
    return [(step.t, next((label(r, run.policy) for r in getattr(step, rows) if r["owner"] == "A"), None))
            for step in run.steps if "A" in step.truth.values()]


@pytest.mark.parametrize("name", sorted(SCENES))
def test_tracked_names_do_not_jump_to_other_people(name, tmp_path):
    spec = SCENES[name]
    run = run_scene(spec, tmp_path, track_once=True)
    live = score(spec, run)
    assert live.first_match_s is not None, live.numbers()
    assert live.wrong_label_s == 0, live.numbers()
    assert score(spec, run, rows="status_rows").wrong_label_s == 0
    if name == "clear_faces_overlapping_bodies":
        rows = [p for r in run.records if r.get("identity") == "result" for p in r["persons"]]
        assert len([p for p in rows if p["track_id"] == 1 and p["label"] == "match"]) == 2
        assert len([p for p in rows if p["track_id"] == 2 and p["label"] == "unknown"]) >= 5
        assert live.a_unlabelled_after_first_s == 0


def test_the_layout_overlaps_bodies_by_more_than_half_with_each_face_clearly_owned(tmp_path: Path) -> None:
    assert 0.54 <= body_overlap() <= 0.6
    run = run_scene(SCENES["clear_faces_overlapping_bodies"], tmp_path)
    people = [person for record in run.records if record.get("identity") == "result" for person in record["persons"]]
    assert people and {p["ownership"] for p in people} == {"assigned"}  # every face result: both faces owned
    assert Counter(p["label"] for p in people if p["track_id"] == 1)["match"] >= 5  # at least five of A's own faces


@pytest.mark.parametrize("name", ["a_first_during_overlap", "clear_faces_overlapping_bodies"])
def test_a_becomes_current_on_two_clearly_owned_faces_while_the_bodies_overlap(name: str, tmp_path: Path) -> None:
    """Failed on dcc203a: A was never recognized (every result before_break, 160 overlap breaks in 8 s)."""
    run, live, page = scored(name, tmp_path)
    assert live.first_match_s is not None and live.first_match_s <= FIRST_MATCH_BOUND_S, live.numbers()
    assert live.a_unlabelled_after_first_s == 0.0  # and stays current while its faces keep matching
    results = [person for record in run.records if record.get("identity") == "result" for person in record["persons"]]
    assert not any(p["label"] == "before_break" for p in results)
    assert "breaks_crossing" not in run.counters


def test_a_known_person_keeps_the_name_when_someone_sits_down_in_front(tmp_path: Path) -> None:
    """Failed on dcc203a: A's name was dropped as soon as the boxes overlapped (5.3 s without a label)."""
    _, live, page = scored("a_already_known", tmp_path)
    assert live.first_match_s is not None and live.a_unlabelled_after_first_s == 0.0, live.numbers()
    assert page.a_unlabelled_after_first_s == 0.0


def test_a_hidden_face_and_an_ambiguous_one_clear_the_name_until_new_clear_faces(tmp_path: Path) -> None:
    """B stands up in front of A (4.0 to 6.5 s): A's face is hidden and B's lies in both head regions. A's name is not
    carried while ownership is ambiguous; it is earned again from faces after the occlusion."""
    run, live, _ = scored("face_occlusion", tmp_path)
    labels = dict(a_row_labels(run))
    assert labels[3.5] == CURRENT  # recognized before
    ambiguous = [record for record in run.records if record.get("identity") == "result"
                 and {p["ownership"] for p in record["persons"]} == {"ambiguous"}]
    assert ambiguous, "the occlusion was never ambiguous"
    cleared_at = min(record["applied_mono_ns"] for record in ambiguous)
    hidden = [t for t, shown in a_row_labels(run) if t >= (cleared_at - run.origin_ns) / 1e9 and t < 6.5]
    assert hidden and all(labels[t] is None for t in hidden)  # from the first ambiguous result on, no label at all
    assert run.counters["clears_ambiguous"] >= 2  # both people's, on each ambiguous result
    assert live.reacquire_s is not None and live.reacquire_s <= FIRST_MATCH_BOUND_S + 0.6, live.numbers()


@pytest.mark.parametrize("name", ["crossing_numbers_held", "crossing_numbers_swapped", "crossing_held_faces_away",
                                  "crossing_swapped_faces_away", "crossing_sizes_held"])
def test_a_crossing_needs_fresh_evidence_and_never_gives_b_the_name(name: str, tmp_path: Path) -> None:
    """Held or exchanged numbers, faces seen or not while the boxes meet: A loses the name at the crossing and is
    recognized again after it; B's row never carries it, current or retained."""
    run, live, page = scored(name, tmp_path)
    assert live.first_match_s is not None and live.a_unlabelled_after_first_s > 0.0, live.numbers()
    assert live.reacquire_s is not None and live.reacquire_s <= FIRST_MATCH_BOUND_S + 0.6, live.numbers()
    breaks = run.counters.get("breaks_crossing", 0) + run.counters.get("clears_ambiguous", 0)
    assert breaks > 0  # what took the name away: a crossing, or a face that could have been either person's


def test_a_result_from_before_the_crossing_applied_after_the_numbers_changed_hands_counts_for_nobody(
        tmp_path: Path) -> None:
    run, live, _ = scored("delayed_result_before_crossing", tmp_path)
    late = [record for record in run.records if record.get("identity") == "result"
            and DELAYED_FROM <= (record["frame_mono_ns"] - run.origin_ns) / 1e9 < DELAYED_TO]
    assert len(late) == 1 and (late[0]["applied_mono_ns"] - run.origin_ns) / 1e9 > 5.5  # applied after the exchange
    assert {(p["track_id"], p["ownership"]) for p in late[0]["persons"]} == {(1, "assigned"), (2, "assigned")}
    assert {p["label"] for p in late[0]["persons"]} == {"before_break"}  # A's match on track 1 is not counted
    assert live.reacquire_s is not None


@pytest.mark.parametrize("order", THREE_ORDERS, ids=lambda order: "".join("ABC"[i] for i in order))
def test_a_gets_its_turn_with_three_people_whatever_the_order_of_detections(order: tuple[int, ...],
                                                                             tmp_path: Path) -> None:
    """The face stage's work limit (head_windows: four windows a tick, the largest people first) is unchanged: with
    three people every one is analysed on every face result, in every detection order, and A is recognized as soon."""
    spec = three_spec(order)
    run = run_scene(spec, tmp_path)
    live = score(spec, run)
    assert live.wrong_label_s == 0.0 and live.a_rows_not_analysed == 0, live.numbers()
    assert live.first_match_s is not None and live.first_match_s <= FIRST_MATCH_BOUND_S
    analysed = [record for record in run.records if record.get("identity") == "result"]
    assert analysed and all(len(record["persons"]) == 3 for record in analysed)


@pytest.mark.parametrize("name", ["id_reuse", "stream_reset"])
def test_a_reused_number_or_a_new_stream_carries_nothing(name: str, tmp_path: Path) -> None:
    run, live, _ = scored(name, tmp_path)
    assert live.first_match_s is not None
    assert not any(label(row, run.policy) for step in run.steps for row in step.rows if row["owner"] == "B")


@pytest.mark.parametrize("name", ["a_first_during_overlap", "a_already_known", "face_occlusion",
                                  "crossing_numbers_swapped", "crossing_swapped_faces_away",
                                  "delayed_result_before_crossing"])
def test_the_same_on_a_clock_like_a_real_one(name: str, tmp_path: Path) -> None:
    """Every clock reading advances it, the tracker takes 60 ms, the status a page reads is rebuilt at most every 0.5 s."""
    _, live, page = scored(name, tmp_path, **REALISTIC)
    assert live.first_match_s is not None and page.first_match_s is not None
    assert page.first_match_s <= FIRST_MATCH_BOUND_S + 0.6
