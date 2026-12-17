"""The labelled doorway replays of the beta.2 doorway batch, and what the build says of them.

The replay files are written from their scripts (tests/support/doorway_fixtures.py); the scorer is the incident
overview's own (benchmarks/runner/overview_compare.py), run in a process of its own by the comparison
(benchmarks/runner/doorway_compare.py), as it is run for the build before the batch. Here: this build only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import doorway_fixtures

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "benchmarks" / "runner"))
import doorway_compare  # noqa: E402


def test_the_replay_files_are_what_their_scripts_write(tmp_path: Path) -> None:
    written = doorway_fixtures.write(tmp_path)
    kept = sorted(doorway_fixtures.FOLDER.glob("*.json"))
    assert [path.name for path in written] == [path.name for path in kept] and len(kept) == 7
    for made, committed in zip(written, kept):
        assert made.read_bytes() == committed.read_bytes(), committed.name
    for path in kept:  # and none holds a zone setting that the build before the batch does not read
        assert all(set(zone) == {"zone_id", "polygon"} for zone in json.loads(path.read_text())["zones"])


@pytest.fixture(scope="module")
def table(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    after = doorway_compare.scored(REPO, doorway_fixtures.FOLDER, tmp_path_factory.mktemp("after"))
    return {row["name"]: row["after"] for row in doorway_compare.compare(after, None)}


def test_what_this_build_states_of_each_replay_holds_against_its_labels(table: dict[str, dict]) -> None:
    stated = {name: (row["stated_count"], row["visits_stated"], row["visits_a_detector_could_see"]) for name, row in table.items()}
    assert stated == {
        "outside_pass": (None, [0, 0], 0),
        # a minimum, and no most (the review of 17 December 2026: a number of presences is no maximum of visits)
        "entry_and_exit": (1, [1, None], 1),
        "re_entry": (2, [2, None], 2),
        "four_presences_two_visits": (4, [2, None], 2),  # four presences; two visits, and it says at least two
        "missed_frames_during_visit": (2, [1, None], 1),  # the track after the gap may be the same visit, and is
        "two_people": (2, [2, None], 2),
        "number_change_while_standing": (2, [1, None], 1),
    }
    undecided = {name: row["visit_uncertainty"] for name, row in table.items()}
    assert undecided == {"outside_pass": 0, "entry_and_exit": 0, "re_entry": 0, "four_presences_two_visits": 2,
                         "missed_frames_during_visit": 1, "two_people": 0, "number_change_while_standing": 1}
    assert all(row["visit_statement_holds"] for row in table.values())
    assert all(row["visit_overcount"] == 0 for row in table.values())
    # nothing false, duplicated or missed, and no exit stated that was not in view
    for name, row in table.items():
        assert (row["false_prompts"], row["duplicate_prompts"], row["missed"], row["false_exits"]) == (0, 0, 0, 0), name
        assert row["alerts_queued"] == row["cases"] == (0 if name == "outside_pass" else 1), name
    assert table["entry_and_exit"]["entries_stated_seen"] == 1 and table["re_entry"]["entries_stated_seen"] == 2
    assert table["four_presences_two_visits"]["entries_stated_seen"] == 0  # nobody was seen entering there
    assert [table[name]["exits_stated_seen"] for name in ("entry_and_exit", "re_entry", "four_presences_two_visits",
                                                          "two_people")] == [1, 2, 2, 2]


def test_the_comparison_writes_its_table(table: dict[str, dict], tmp_path: Path, capsys) -> None:
    assert doorway_compare.main(["--out", str(tmp_path)]) == 0
    text = (tmp_path / "compare.md").read_text()
    assert "| four_presences_two_visits | after | 2 | 4 presences; at least 2 visits | yes | 2 |" in text
    assert "| re_entry | after | 2 | 2 presences; at least 2 visits | yes | 0 |" in text
    document = json.loads((tmp_path / "compare.json").read_text())
    assert document["totals"]["after"]["visit_overcount"] == 0 and document["totals"]["before"] == {}
    assert capsys.readouterr().out.strip().startswith("# The doorway batch, before and after")
