"""The beta.2 doorway batch as an operator meets it, on the installed package, in a real browser.

The installation is the blank core package of test_beta_install_core.py (the package's own scripts, installed into
an empty prefix with a new data directory, with the launch tests' stand-ins for the memory guard, the camera and the
detector); the runtime is the package's real one with synthetic devices (tests/support/core_runtime_standin.py), and
the browser is headless Chromium on the dashboard that runtime serves. Nobody is enrolled; no model, notification
channel, camera or GPU is used, and no real run's data is read.

Two zones are written into the installed configuration: Doorway, with a threshold line along its left edge, and
Side, disabled. One launch, then a second:

  1. A clear outside pass, along the footpath below the doorway and past the end of its line: tracked, no case, no
     observation; the line counts a change of side that was not confirmed (around its end), and no crossing.
  2. The disabled-zone control: two and a half seconds in Side record nothing.
  3. An entry: a walk in through the line and a stay. One case; the dashboard says one presence, seen entering
     across the line, and how long after the stay began the page showed it (measured, kept with the test's files).
  4. One confirmed exit: a walk out through the line, staying in view. "then left across the line", one visit.
  5. A re-entry: two presences, two separate visits, both seen entering.
  6. A missed-frame interval while the person stands inside: the feed is lost and returns. The presence before it
     ends without an observed departure; the one after it was first seen in the zone after the stream reconnected,
     and invents no entry. Three presences; at least two visits, one presence undecided. The page names the interruption.
  7. After stop and a new launch, the old case is reopened from Earlier runs: its page lists the three presences
     with how each began and ended, as a finished record, and its stored rule observations are as they were.

A pass says that the package's and the runtime's own logic, and the dashboard in a real browser, behave as written
with synthetic devices. It is not a launch on a device, and it measures nothing about one.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from beta_install_fixture import said
from browser_harness import headless_browser

sys.path.insert(0, str(Path(__file__).parent))  # the core package tests' blank device and the journey's helpers
from test_beta_install_core import Blank, device  # noqa: E402
from test_core_journey_browser import clicked, feed, launched, opened, rows, scene, shot, status, waited  # noqa: E402

ZONES = """zones:
  - {zone_id: Doorway, rule: restricted, polygon: [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]],
     line: {a: [0.55, 0.25], b: [0.55, 0.95], inside: left}}
  - {zone_id: Side, rule: restricted, polygon: [[0.05, 0.5], [0.3, 0.5], [0.3, 0.95], [0.05, 0.95]], enabled: false}
"""
TITLE = "Person in restricted zone 'Doorway'"
PAGE = "document.body.innerText.replace(/\\s+/g, ' ')"
ENTERED = "SELECT count(*) FROM observations WHERE observation_id LIKE '%.entered'"
ENDED = "SELECT reason FROM incident_evidence WHERE phase = 'ended' ORDER BY evidence_seq"


@pytest.fixture
def blank(tmp_path: Path):
    made = device(Blank, tmp_path)
    yield made
    made.end_terminals()


@pytest.fixture(scope="module")
def browser():
    with headless_browser() as connection:
        yield connection


def stroll(launch: Blank, track: int, start: tuple[float, float], end: tuple[float, float], seconds: float) -> None:
    """One person walking from ``start`` to ``end`` (foot points) in steps of a twentieth of a second: a few pixels a
    picture, as a person moves."""
    steps = max(1, round(seconds / 0.05))
    for step in range(1, steps + 1):
        part = step / steps
        scene(launch, (track, round(start[0] + (end[0] - start[0]) * part, 4), round(start[1] + (end[1] - start[1]) * part, 4)))
        time.sleep(seconds / steps)


def stay(launch: Blank, track: int, at: tuple[float, float], seconds: float) -> None:
    scene(launch, (track, *at))
    time.sleep(seconds)


def reads(page, *texts: str, seconds: float = 30.0) -> str:
    """Wait until the page shows every one of ``texts`` (its text with spaces for line breaks); returns that text."""
    found = waited(lambda: (lambda shown: shown if all(t in shown for t in texts) else None)(page.evaluate(PAGE)), seconds)
    assert found, (texts, page.evaluate(PAGE)[:3000])
    return found


def lines_of(port: int) -> dict:
    with __import__("urllib.request").request.urlopen(f"http://127.0.0.1:{port}/status.json?page=1", timeout=5) as response:
        return (json.loads(response.read()).get("zones") or {}).get("lines") or {}


def test_the_doorway_journey_from_an_outside_pass_to_reopening_the_case_after_a_restart(blank: Blank, browser) -> None:
    launch = blank
    page = browser.page(width=1280, height=1000)
    measured: dict[str, object] = {}

    launch.config.write_text(launch.config.read_text() + ZONES)
    record = launch.core_ready()
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "zones configured: 2; zones enabled: 1" in check.stdout, check.stdout
    assert "launch_memory_tightest=" in check.stdout  # the launcher's margin (item 6), on the installed package

    launch.real_runtime()
    scene(launch)
    feed(launch, True)
    terminal, first, port = launched(launch, record, 0)
    text = terminal.text()
    assert "PROVISIONAL: this is one reading, not a reservation" in text and "The tightest start figure:" in " ".join(text.split())
    db = first / "db/sentinel.db"
    opened(page, f"http://127.0.0.1:{port}/dashboard")
    quiet = reads(page, "No incidents recorded.", "All components working", "Video coverage in this run")
    assert "No case here does not show that nobody was there" in quiet and "with no interruption" in quiet
    assert "threshold line from (0.55, 0.25) to (0.55, 0.95), inside to the left" in quiet
    assert "Framing: no samples yet" in quiet
    shot(page, "doorway-01-quiet")

    # 1. a clear outside pass: along the footpath, below the doorway and past the lower end of its line
    stroll(launch, 2, (0.10, 0.97), (0.90, 0.97), 4.0)
    scene(launch)
    time.sleep(1.6)  # longer than the track expiry
    assert rows(db, "SELECT count(*) FROM incidents") == [(0,)] and rows(db, "SELECT count(*) FROM observations") == [(0,)]
    passed = lines_of(port)["Doorway"]
    assert (passed["crossed_in"], passed["crossed_out"]) == (0, 0) and passed.get("unconfirmed_endpoint") == 1, passed
    reads(page, "No incidents recorded.", "0 confirmed inward and 0 outward crossings in this run",
          "1 change of side not confirmed (1: around an end of the line)")
    shot(page, "doorway-02-outside-pass")

    # 2. the disabled-zone control: standing in Side records nothing
    stay(launch, 3, (0.15, 0.80), 2.5)
    scene(launch)
    time.sleep(1.6)
    assert rows(db, "SELECT count(*) FROM incidents") == [(0,)] and rows(db, "SELECT count(*) FROM observations") == [(0,)]
    reads(page, "No incidents recorded.", "Side Disabled")

    # 3. an entry: in through the line, and a stay
    stroll(launch, 4, (0.30, 0.80), (0.70, 0.80), 2.0)
    arrived = time.monotonic()
    stay(launch, 4, (0.70, 0.80), 0.1)
    assert waited(lambda: rows(db, ENTERED) == [(1,)], 10.0), rows(db, ENTERED)
    recorded_s = time.monotonic() - arrived
    entry = reads(page, TITLE, "1 presence recorded", "seen entering: crossed the line inward", seconds=15.0)
    measured["entry_recorded_after_arriving_s"] = round(recorded_s, 2)
    measured["entry_shown_after_arriving_s"] = round(time.monotonic() - arrived, 2)
    assert "at least 1 separate visit" in entry and "across the line: 1 inward, 0 outward" in entry
    # the person stands there: the page says so as of a report in which they were measured within the last half
    # second (one report can fall later than that; the next one says it)
    reads(page, "1 presence recorded", "still in the zone at the last report", seconds=15.0)
    ((case,),) = rows(db, "SELECT incident_id FROM incidents")
    assert lines_of(port)["Doorway"]["crossed_in"] == 1
    shot(page, "doorway-03-entry", "incidents")

    # 4. one confirmed exit: out through the line, staying in view
    time.sleep(1.0)
    stroll(launch, 4, (0.70, 0.80), (0.30, 0.80), 2.0)
    stay(launch, 4, (0.30, 0.80), 2.5)
    left = reads(page, "then left across the line", "seen entering: 1; seen leaving: 1", "at least 1 separate visit", seconds=15.0)
    assert "Needs review" not in left
    assert rows(db, ENDED) == [("presence in zone 'Doorway' (crossed the line outward in view) ended: left the zone",)]
    assert (lines_of(port)["Doorway"]["crossed_in"], lines_of(port)["Doorway"]["crossed_out"]) == (1, 1)
    shot(page, "doorway-04-confirmed-exit", "incidents")

    # 5. a re-entry: the same walk in again
    stroll(launch, 4, (0.30, 0.80), (0.70, 0.80), 2.0)
    stay(launch, 4, (0.70, 0.80), 2.5)
    again = reads(page, "2 presences recorded", "at least 2 separate visits", "seen entering: 2; seen leaving: 1", seconds=15.0)
    assert rows(db, ENTERED) == [(2,)] and rows(db, "SELECT count(*) FROM incidents") == [(1,)]  # one case
    assert "more presence" not in again  # a minimum that leaves nothing undecided; never an exact count
    assert "across the line: 2 inward, 1 outward" in again

    # 6. a missed-frame interval while the person stands inside: the feed is lost, and returns
    feed(launch, False)
    assert waited(lambda: (status(port).get("live") or {}).get("video") in ("stale", "offline"), 30.0)
    time.sleep(1.0)
    feed(launch, True)
    assert waited(lambda: (status(port).get("live") or {}).get("video") == "fresh", 40.0), terminal.text()
    stay(launch, 4, (0.70, 0.80), 3.0)
    assert waited(lambda: rows(db, ENTERED) == [(3,)], 15.0), rows(db, ENTERED)
    after_gap = reads(page, "3 presences recorded", "at least 2 separate visits; 1 more presence may be further visits or continuations (the record cannot tell)",
                      "entry not observed: first seen in the zone", "1 interruption", seconds=20.0)
    assert "seen entering: 2" in after_gap and rows(db, "SELECT count(*) FROM incidents") == [(1,)]
    assert (lines_of(port)["Doorway"]["crossed_in"], lines_of(port)["Doorway"]["crossed_out"]) == (2, 1)  # nothing invented
    second_end = rows(db, ENDED)[-1][0]
    assert second_end.startswith("presence in zone 'Doorway' ended: ") and "left the zone" not in second_end, second_end
    shot(page, "doorway-05-after-the-interval", "incidents")
    # the case's own page: every presence, how it began and how it ended
    clicked(page, f'.inc-list a.inc[href$="/incidents/{case}"]')
    detail = reads(page, f"Incident {case}", "Presences", "3 presences recorded", "how it began")
    assert "seen entering: crossed the line inward" in detail and "then left across the line" in detail
    assert "after the stream reconnected" in detail or "after video resumed" in detail
    shot(page, "doorway-06-case-page")
    evidence = rows(db, "SELECT observation_id, phase, reason, payload FROM incident_evidence ORDER BY evidence_seq")
    assert [phase for _, phase, _, _ in evidence].count("entered") == 3

    # 7. stop, and a new launch: the old case is reopened from Earlier runs, as a finished record
    stopped = launch.run("stop.sh", package=launch.installed)
    assert stopped.returncode == 0, said(stopped)
    assert terminal.finish() == 0, terminal.text()
    assert "OBS_exit=0" in terminal.text()
    time.sleep(1.1)  # a records folder is named by the second
    scene(launch)
    terminal, second, port = launched(launch, record, 1)
    assert second != first
    opened(page, f"http://127.0.0.1:{port}/dashboard")
    reads(page, "No incidents recorded.", "Earlier runs", first.name, case)
    clicked(page, f'.earlier a.inc[href$="/incidents/{case}"]')
    old = reads(page, f"Incident {case}", "(an earlier run)", "3 presences recorded",
                "at least 2 separate visits; 1 more presence may be further visits or continuations (the record cannot tell)")
    assert "seen entering: crossed the line inward" in old and "then left across the line" in old
    assert "departure unknown: the record ends without one" in old  # the last presence: no closing observation
    assert rows(db, "SELECT observation_id, phase, reason, payload FROM incident_evidence ORDER BY evidence_seq")[:len(evidence)] == evidence
    assert lines_of(port)["Doorway"] == {"crossed_in": 0, "crossed_out": 0}  # a new run counts from nothing
    shot(page, "doorway-07-old-case-reopened")
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    assert launch.nothing_changed_on_the_device()

    (launch.tmp / "doorway-journey.json").write_text(json.dumps(measured))
    kept = os.environ.get("SENTINEL_JOURNEY_RESULTS")
    if kept:
        Path(kept).write_text(json.dumps(measured, indent=1) + "\n")
