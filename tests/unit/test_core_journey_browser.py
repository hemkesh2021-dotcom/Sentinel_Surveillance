"""Beta.2 phase 2: the tester's journey on the packaged dashboard, in a real browser (release plan, phase 2).

The installed core package is the blank installation of test_beta_install_core.py: the package's own scripts,
installed into an empty prefix with a new data directory, with the launch tests' stand-ins for sudo, the memory
guard, the camera and the detector. The runtime is the package's real one with synthetic devices
(tests/support/core_runtime_standin.py), and the browser is headless Chromium (tests/support/browser_harness.py)
on the dashboard that runtime serves. Nobody is enrolled; no model, notification channel, camera or GPU is used.
The launcher's memory checks are the package's own, on a synthetic reading (as in every package test).

The tester:
  1. names a doorway zone in the installed configuration, as its own comments say (uncomment the example, give it
     a name and a polygon), and checks it with check.sh;
  2. launches core monitoring (START);
  3. walks along the footpath in front of the doorway (their box overlaps the zone, their feet stay below it): no
     case; then into the doorway: exactly one case, whose page they open from the dashboard;
  4. loses the camera: the dashboard says so; the camera comes back, and the dashboard says that too;
  5. enters again: that entry is recorded once, on the open case (the default merge window is 120 s);
  6. stops with stop.sh and launches again: the new run's dashboard lists the first run's case under earlier
     runs, and its page names the run that recorded it, with the same ID, time and reason as before the restart.
     The first run's records are read only: not one of their files changes.

Replay (one command, from the checkout; SENTINEL_TEST_SCREENSHOTS=DIR saves the browser's view of each step):
    PYTHONPATH=src python -m pytest -q -rs tests/unit/test_core_journey_browser.py

A pass says that the package's and the runtime's own logic, and the dashboard in a real browser, behave as written
with synthetic devices. It is not a launch on a device and measures nothing about one.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from beta_install_fixture import REPO, said, tree
from browser_harness import DevToolsError, headless_browser

sys.path.insert(0, str(Path(__file__).parent))  # the core package tests' blank device, beside this file
from test_beta_install_core import Blank, device, to_core_start  # noqa: E402
from test_beta_install_launch import Terminal  # noqa: E402

# The installed configuration's own example zone, and what the tester makes of it: a named doorway. The footpath runs
# along the bottom of the picture, in front of the doorway: a walker's feet are below the zone's bottom edge (0.95)
# while their box, 280 pixels tall, covers much of the doorway. Only the bottom centre of the box decides.
TEMPLATE_ZONE = ("{zone_id: door, rule: restricted, polygon: [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]], "
                 "min_duration_s: 1.0}")
DOORWAY = ("{zone_id: Doorway, rule: restricted, polygon: [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]], "
           "min_duration_s: 1.0}")
TITLE = "Person in restricted zone 'Doorway'"
TEXT = "document.body.innerText"
ROWS = "Object.fromEntries([...document.querySelectorAll('table.kv tr')].map(r => [r.cells[0].innerText, r.cells[1].innerText]))"


@pytest.fixture
def blank(tmp_path: Path):
    made = device(Blank, tmp_path)
    yield made
    made.end_terminals()


@pytest.fixture(scope="module")
def browser():
    with headless_browser() as connection:
        yield connection


def scene(launch: Blank, *people: tuple[int, float, float]) -> None:
    """Who the synthetic detector sees from the next picture on: (track id, foot x, foot y), or nobody."""
    text = "\n".join(f"person {track} {x} {y}" for track, x, y in people) or "empty"
    staged = launch.tmp / "scene.next"
    staged.write_text(text + "\n")
    os.replace(staged, launch.tmp / "scene")


def feed(launch: Blank, on: bool) -> None:
    staged = launch.tmp / "feed.next"
    staged.write_text("on\n" if on else "off\n")
    os.replace(staged, launch.tmp / "feed")


def walk(launch: Blank, track: int, path: list[tuple[float, float]], seconds: float) -> None:
    """One person walking along ``path`` (foot points), in even steps, over ``seconds``."""
    for x, y in path:
        scene(launch, (track, x, y))
        time.sleep(seconds / len(path))


def status(port: int) -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json", timeout=5) as response:
        return json.loads(response.read())


def video(port: int) -> str | None:
    """fresh, stale, offline or starting; None while the runtime is still starting (no live section yet)."""
    return (status(port).get("live") or {}).get("video")


def rows(db: Path, sql: str) -> list[tuple]:
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def waited(check, seconds: float = 40.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = check()
        except (OSError, DevToolsError, sqlite3.Error):
            value = None
        if value:
            return value
        time.sleep(0.2)
    return check()


def shows(page, *texts: str, seconds: float = 30.0) -> str:
    """Wait until the page shows every one of ``texts``; returns what it shows."""
    found = waited(lambda: (lambda shown: shown if all(t in shown for t in texts) else None)(page.evaluate(TEXT)),
                   seconds)
    assert found, (texts, page.evaluate(TEXT))
    return found


def opened(page, url: str) -> None:
    page.navigate(url)
    assert waited(lambda: page.evaluate("document.readyState") == "complete" and
                  page.evaluate("location.href") == url, 20.0), url


def clicked(page, selector: str) -> str:
    """Click the link ``selector`` names, as a user would, and wait for the page it opens; returns its address."""
    before = page.evaluate("location.href")
    assert page.evaluate(f"!!document.querySelector({json.dumps(selector)})"), (selector, page.evaluate(TEXT))
    page.evaluate(f"document.querySelector({json.dumps(selector)}).click()")
    assert waited(lambda: page.evaluate("location.href") != before and
                  page.evaluate("document.readyState") == "complete", 20.0), selector
    return page.evaluate("location.href")


def shot(page, name: str, section: str | None = None) -> None:
    """For review only (SENTINEL_TEST_SCREENSHOTS): what the window shows, with ``section`` of the page in view."""
    if section is not None:
        page.evaluate(f"document.getElementById({json.dumps(section)}).scrollIntoView()")
        time.sleep(0.5)
    page.save_screenshot(name, view=True)


def launched(launch: Blank, record: Path, runs_before: int) -> tuple[Terminal, Path, int]:
    """START, as the tester types it; the run's records folder and its dashboard's port once the run is ready."""
    (launch.tmp / "status.port").unlink(missing_ok=True)
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    terminal.type("START")
    assert terminal.wait_for(r"Start nothing else on this device until OBS_exit"), terminal.text()
    runs = waited(lambda: launch.observations() if len(launch.observations()) == runs_before + 1 else None)
    assert runs, launch.observations()
    port = int(waited(lambda: (launch.tmp / "status.port").exists() and (launch.tmp / "status.port").read_text()))
    assert waited(lambda: video(port) == "fresh"), terminal.text()
    return terminal, runs[-1], port


def test_the_tester_finds_a_doorway_case_again_after_a_restart_in_a_real_browser(blank: Blank, browser) -> None:
    launch = blank
    page = browser.page(width=1280, height=900)

    # 1. a named doorway zone, the way the installed configuration's own comments say to add one
    launch.enable("# zones:", "#   - {zone_id: door")
    text = launch.config.read_text()
    assert text.count(TEMPLATE_ZONE) == 1
    launch.config.write_text(text.replace(TEMPLATE_ZONE, DOORWAY))
    record = launch.core_ready()
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "camera stream: SUB; zones configured: 1" in check.stdout

    # 2. core monitoring, started by the tester; nobody is in view yet
    launch.real_runtime()
    scene(launch)
    feed(launch, True)
    terminal, first, port = launched(launch, record, 0)
    db = first / "db/sentinel.db"
    opened(page, f"http://127.0.0.1:{port}/dashboard")
    shows(page, "No incidents recorded.", "All components working")
    shot(page, "phase2-01-ready-quiet")

    # 3a. along the footpath, in front of the doorway: tracked, the box over the zone, the feet outside; no case
    seen: list[int] = []
    path = [(x / 100, 0.97) for x in range(10, 91, 5)]
    for x, y in path:
        scene(launch, (2, x, y))
        time.sleep(0.25)
        seen.append(status(port)["live"]["confirmed_people"])
    scene(launch)
    time.sleep(1.5)  # longer than the track expiry: the person has left
    assert max(seen) == 1, seen  # the walker was a confirmed track on fresh video...
    assert rows(db, "SELECT count(*) FROM incidents") == [(0,)]  # ...and no case opened
    assert rows(db, "SELECT count(*) FROM observations") == [(0,)]
    shows(page, "No incidents recorded.")
    shot(page, "phase2-02-outside-pass-no-case", "incidents")

    # 3b. from the footpath into the doorway, staying 2 s: exactly one case
    walk(launch, 3, [(0.40, 0.97), (0.55, 0.97), (0.65, 0.92), (0.70, 0.86)], 1.0)
    walk(launch, 3, [(0.70, 0.86)] * 8, 2.0)
    scene(launch)
    assert waited(lambda: rows(db, "SELECT count(*) FROM incidents") == [(1,)])
    time.sleep(1.5)
    ((case, zone, kind, created),) = rows(db, "SELECT incident_id, zone_id, kind, created_utc FROM incidents")
    assert (zone, kind) == ("Doorway", "zone.restricted_entry")
    assert rows(db, "SELECT count(*) FROM observations WHERE observation_id LIKE '%.entered'") == [(1,)]
    shows(page, TITLE, case)
    shot(page, "phase2-03-one-case", "incidents")
    # the case's page, opened from the dashboard: what it says now is what it must say after the restart
    clicked(page, f'.inc-list a.inc[href$="/incidents/{case}"]')
    shown = shows(page, f"Incident {case}", TITLE)
    before = page.evaluate(ROWS)
    reason = page.evaluate("document.querySelector('.reason').innerText")
    assert reason.startswith("confirmed track") and "in restricted zone 'Doorway' for" in reason, reason
    assert before["zone"] == "Doorway", before
    shot(page, "phase2-04-case-before-restart")
    clicked(page, "a.back")
    shows(page, TITLE)

    # 4. the camera is lost: the dashboard says that coverage is lost, then that it is back
    feed(launch, False)
    lost = waited(lambda: (lambda s: s if (s.get("live") or {}).get("video") == "offline" else None)(status(port)), 30.0)
    assert lost and lost["components"]["capture"]["state"] in ("waiting", "connecting"), lost
    shows(page, "Degraded", "video offline", "OFFLINE")
    shot(page, "phase2-05-coverage-lost", "health")
    feed(launch, True)
    back = waited(lambda: (lambda s: s if (s.get("live") or {}).get("video") == "fresh" else None)(status(port)), 40.0)
    assert back and back["components"]["capture"]["stream_epoch"] == 2, back  # a new connection
    shows(page, "All components working")
    assert "video offline" not in page.evaluate(TEXT)

    # 5. the next entry after the camera came back: recorded once, on the open case (within the merge window)
    walk(launch, 4, [(0.45, 0.97), (0.65, 0.92), (0.70, 0.86)] + [(0.70, 0.86)] * 8, 2.5)
    scene(launch)
    entered = "SELECT count(*) FROM observations WHERE observation_id LIKE '%.entered'"
    assert waited(lambda: rows(db, entered) == [(2,)])
    time.sleep(2.0)
    assert rows(db, entered) == [(2,)] and rows(db, "SELECT count(*) FROM incidents") == [(1,)]
    epochs = [json.loads(payload)["track"]["stream_epoch"] for (payload,) in rows(
        db, "SELECT payload FROM incident_evidence WHERE phase = 'entered' ORDER BY evidence_seq")]
    assert epochs == [1, 2], epochs  # the first entry before the outage, the second after it
    assert status(port)["incidents"]["unresolved"] == 1
    during = status(port)
    (launch.tmp / "status-n1.json").write_text(json.dumps(during))
    shot(page, "phase2-06-next-entry-on-the-same-case", "incidents")

    # 6. stop (stop.sh, from another shell) and launch again
    stopped = launch.run("stop.sh", package=launch.installed)
    assert stopped.returncode == 0, said(stopped)
    assert terminal.finish() == 0, terminal.text()
    assert "ended_by=you (Ctrl-C or stop.sh)" in terminal.text() and "OBS_exit=0" in terminal.text()
    records = tree(first)
    time.sleep(1.1)  # a records folder is named by the second
    terminal, second, port = launched(launch, record, 1)
    assert second != first
    opened(page, f"http://127.0.0.1:{port}/dashboard")
    shows(page, "No incidents recorded.", "Earlier runs", first.name, case)
    shot(page, "phase2-07-after-restart-earlier-runs", "incidents")
    clicked(page, f'.earlier a.inc[href$="/incidents/{case}"]')
    shows(page, f"Incident {case}", TITLE)
    after = page.evaluate(ROWS)
    assert after["run"] == f"{first.name} (an earlier run)", after
    for key in ("zone", "rule", "rule revision", "first seen (UTC)", "recorded (UTC)"):
        assert after[key] == before[key], (key, before, after)
    assert page.evaluate("document.querySelector('.reason').innerText") == reason
    shot(page, "phase2-08-case-after-restart")
    detail = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/incidents/{case}.json", timeout=5).read())
    assert detail["run"] == {"name": first.name, "this_run": False}
    assert detail["incident"]["incident_id"] == case and detail["incident"]["created_utc"] == created
    assert tree(first) == records  # the first run's records: not one file added, changed or removed
    assert before["run"] == f"{first.name} (this run)", before  # what its page said of its run before the restart
    (launch.tmp / "status-n2.json").write_text(json.dumps(status(port)))
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()

    # both runs' records, and the status each served, still fit the strict evidence profile
    runner = str(REPO / "benchmarks/runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence
    for run in (first, second):
        assert face_evidence.read(run / "guard/run.jsonl", "f2").nonconforming == [], run
    for name in ("status-n1.json", "status-n2.json"):
        assert face_evidence.read(launch.tmp / name, "f2").nonconforming == [], name
    assert launch.nothing_changed_on_the_device()
    assert re.search(r"^records: .*obs-", terminal.text(), re.M)
