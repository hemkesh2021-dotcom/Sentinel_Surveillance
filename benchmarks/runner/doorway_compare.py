"""Before and after the beta.2 doorway batch, on the same labelled replays. Offline: no camera, no model.

The labelled doorway replays (``tests/replay/fixtures/doorway``, written from their scripts by
``tests/support/doorway_fixtures.py``) are scored twice with each build's own scorer
(``benchmarks/runner/overview_compare.py``, which runs the build's zone rules and incident service on a fake clock
and reads the dashboard's overview as an operator does):

- **after**: this checkout, in this process;
- **before**: another checkout's code (``--baseline DIR``, the root of an export of the commit before the batch), in
  a process of its own, with that checkout's ``src`` on its path and its own scorer. The replay files are the same.

From the two results this prints one table a replay. Every figure is a count over synthetic replays, against labels
written from the scripts:

- **alerts**: alert rows queued by the unchanged notification policy; **false** prompts (an unresolved case with no
  labelled qualifying visit in it) and **duplicate** ones (a further case for a visit another case holds).
- **what the overview states**: before, its count of "qualifying entries", which an operator reads as visits; after,
  its count of presences and the separate visits they can be, as a range. Against the labelled visits a detector
  could have seen qualify: a stated count is wrong when it is another number; a stated range is wrong only when the
  number lies outside it, and its width is the uncertainty it admits (0: exact).
- **exits stated as seen** ("then left") against the labelled visits whose departure was in view: more is a false
  exit, fewer a missed one. **Entries seen** are stated by the build after only.
- **missed**: labelled qualifying visits with no stored entry (apart: those no detector could have seen).
- **case pages** the fixed operator procedure opens, and the **latency** from the moment a visit qualifies (by the
  labels) to its stored entry and to the first poll that shows it.

Nothing is suppressed to make a figure better: the stored observations are the rule's own in both builds, and the
table shows how many there were.

    PYTHONPATH=src python benchmarks/runner/doorway_compare.py [--baseline DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "replay" / "fixtures" / "doorway"
BEFORE, AFTER = "before", "after"


def scored(checkout: Path, fixtures: Path, work: Path) -> dict[str, Any]:
    """``checkout``'s own scorer on ``fixtures``, with ``checkout``'s code, in a process of its own."""
    out = work / "out"
    done = subprocess.run(
        [sys.executable, str(checkout / "benchmarks" / "runner" / "overview_compare.py"), "--fixtures", str(fixtures),
         "--out", str(out)],
        capture_output=True, text=True, timeout=900, env={**os.environ, "PYTHONPATH": str(checkout / "src")})
    if done.returncode != 0:
        raise SystemExit(f"the scorer of {checkout} failed:\n{done.stderr[-2000:]}")
    return json.loads((out / "results.json").read_text())


def _sum(pattern: str, rows: list[str]) -> int | None:
    found = [int(match[1]) for row in rows for match in [re.search(pattern, row)] if match]
    return sum(found) if found else None


def read(result: dict[str, Any]) -> dict[str, Any]:
    """One replay's figures, from a scorer's result for the overview with the entry summary (its "proposed" side)."""
    side = result["proposed"]
    rows = side["overview_rows"]
    labels = result["labels"]["visits"]
    truth = sum(1 for v in labels if v["qualifies"] and v["observable"])
    exits_in_view = sum(1 for v in labels if v["qualifies"] and v["observable"] and v["departure_seen"])
    entries = _sum(r"(\d+) qualifying entr", rows)  # the build before: a count an operator reads as visits
    presences = _sum(r"(\d+) presences? recorded", rows)
    stated_range = side.get("visits_stated")  # the build after: [fewest, most]
    if stated_range is None and entries is not None:
        stated_range = [entries, entries]
    if stated_range is None and presences is None and entries is None:
        stated_range = [0, 0]  # nothing listed: no visit is stated
    holds = None if stated_range is None else stated_range[0] <= truth and (stated_range[1] is None or truth <= stated_range[1])
    exits = sum(1 for row in rows if "then left" in row)
    delays = side["first_display_after_ms"]
    stored = result["replay"]["recorded_after_ms"]
    return {
        "visits_labelled": sum(1 for v in labels if v["qualifies"]), "visits_a_detector_could_see": truth,
        "cases": side["attention_prompts"], "alerts_queued": result["replay"]["alerts_queued"],
        "false_prompts": side["false_prompts"], "duplicate_prompts": side["duplicate_prompts"],
        "entries_stored": side["entries_recorded"], "stated": "entries" if entries is not None else "presences",
        "stated_count": entries if entries is not None else presences, "visits_stated": stated_range,
        "visit_statement_holds": holds,
        # presences the statement leaves undecided: the most less the fewest where a build states a most, else the
        # presences less the fewest (the same number: a build's most was its presences)
        "visit_uncertainty": (None if stated_range is None else stated_range[1] - stated_range[0]
                              if stated_range[1] is not None else None if presences is None
                              else max(0, presences - stated_range[0])),
        "visit_overcount": None if stated_range is None else max(0, stated_range[0] - truth),
        "exits_in_view_labelled": exits_in_view, "exits_stated_seen": exits,
        "false_exits": max(0, exits - exits_in_view), "missed_exits": max(0, exits_in_view - exits),
        "entries_stated_seen": side.get("seen_entering_stated"),
        "missed": side["missed"], "missed_no_detector_could_see": side["missed_not_observable"],
        "case_pages_opened": side["case_pages_opened"],
        "review_calls": side["review_calls"], "false_review_calls": side["false_review_calls"],
        "missed_review_calls": side["missed_review_calls"],
        "stored_after_ms_max": max(stored) if stored else None, "shown_after_ms_max": max(delays) if delays else None,
    }


def compare(after: dict[str, Any], before: dict[str, Any] | None) -> list[dict[str, Any]]:
    earlier = {} if before is None else {r["name"]: r for r in before["results"]}
    return [{"name": r["name"], "title": r["title"], "required": r["required"], AFTER: read(r),
             BEFORE: read(earlier[r["name"]]) if r["name"] in earlier else None} for r in after["results"]]


def totals(table: list[dict[str, Any]], side: str) -> dict[str, Any]:
    rows = [row[side] for row in table if row[side] is not None]
    if not rows:
        return {}
    keys = ("visits_a_detector_could_see", "cases", "alerts_queued", "false_prompts", "duplicate_prompts",
            "entries_stored", "visit_overcount", "false_exits", "missed_exits", "missed", "case_pages_opened")
    out = {key: sum(row[key] or 0 for row in rows) for key in keys}
    out["replays_whose_visit_statement_holds"] = sum(1 for row in rows if row["visit_statement_holds"])
    out["replays"] = len(rows)
    out["visit_uncertainty"] = sum(row["visit_uncertainty"] or 0 for row in rows)
    for key in ("stored_after_ms_max", "shown_after_ms_max"):
        values = [row[key] for row in rows if row[key] is not None]
        out[key] = max(values) if values else None
    return out


def _stated(row: dict[str, Any]) -> str:
    low, high = row["visits_stated"] if row["visits_stated"] is not None else (None, None)
    if row["stated_count"] is None:
        return "no case listed"
    if row["stated"] == "entries":
        return f"{row['stated_count']} entr{'y' if row['stated_count'] == 1 else 'ies'}"
    said = f"{row['stated_count']} presence{'' if row['stated_count'] == 1 else 's'}"
    if low is None:
        return said
    if high is None:
        return f"{said}; at least {low} visit{'' if low == 1 else 's'}"
    return f"{said}; {low} visit{'' if low == 1 else 's'}" if low == high else f"{said}; {low} to {high} visits"


def markdown(table: list[dict[str, Any]], baseline: str | None) -> str:
    sides = [side for side in (BEFORE, AFTER) if any(row[side] for row in table)]
    lines = ["# The doorway batch, before and after, on the same labelled replays", "",
             "Synthetic replays on a fake clock; no camera, no model. "
             + (f"Before: the code of {baseline}, scored by its own scorer. " if baseline else "")
             + "After: this checkout. The labels are written from each replay's script.", "",
             "| Replay | Build | Visits (a detector could see) | Stated on the overview | Statement holds | Uncertainty "
             "| Cases / alerts | False / duplicate prompts | Exits in view: labelled / stated | Missed visits "
             "| Case pages opened | Stored / shown after (max) |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in table:
        for side in sides:
            r = row[side]
            if r is None:
                continue
            def ms(value: int | None) -> str:
                return "–" if value is None else f"{value / 1000:.1f} s"
            lines.append(
                f"| {row['name']}{'' if row['required'] else ' (control)'} | {side} | {r['visits_a_detector_could_see']} "
                f"| {_stated(r)} | {'yes' if r['visit_statement_holds'] else 'NO'} "
                f"| {'–' if r['visit_uncertainty'] is None else r['visit_uncertainty']} | {r['cases']} / {r['alerts_queued']} "
                f"| {r['false_prompts']} / {r['duplicate_prompts']} | {r['exits_in_view_labelled']} / {r['exits_stated_seen']} "
                f"| {r['missed']} | {r['case_pages_opened']} | {ms(r['stored_after_ms_max'])} / {ms(r['shown_after_ms_max'])} |")
    lines += ["", "## Totals", ""]
    for side in sides:
        t = totals(table, side)
        lines.append(
            f"- **{side}**: over {t['replays']} replays with {t['visits_a_detector_could_see']} visits a detector could "
            f"see: {t['cases']} cases and {t['alerts_queued']} alerts; false prompts {t['false_prompts']}, duplicates "
            f"{t['duplicate_prompts']}; the statement about visits holds on {t['replays_whose_visit_statement_holds']} "
            f"replays, overcounts by {t['visit_overcount']} in all and leaves {t['visit_uncertainty']} open; exits stated "
            f"without one in view {t['false_exits']}, exits in view not stated {t['missed_exits']}; missed visits "
            f"{t['missed']}; case pages opened {t['case_pages_opened']}; {t['entries_stored']} entries stored.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--baseline", type=Path, default=None,
                        help="the root of a checkout (or export) of the commit before the batch: its src and its scorer")
    parser.add_argument("--out", type=Path, default=None, help="write compare.json and compare.md here")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="sentinel-doorway-") as work:
        after = scored(REPO, args.fixtures, Path(work) / AFTER)
        before = None if args.baseline is None else scored(args.baseline, args.fixtures, Path(work) / BEFORE)
    table = compare(after, before)
    text = markdown(table, None if args.baseline is None else args.baseline.name)
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "compare.json").write_text(json.dumps(
            {"replays": table, "totals": {side: totals(table, side) for side in (BEFORE, AFTER)}}, indent=1) + "\n")
        (args.out / "compare.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
