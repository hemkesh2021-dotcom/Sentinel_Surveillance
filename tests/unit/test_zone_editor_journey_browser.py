"""Beta.2 S3 on the packaged dashboard, in a real browser: a tester who skipped zone setup draws a doorway zone on the
live picture, saves it, relaunches, and the saved zone is the one that runs.

The installation is the blank core package of test_beta_install_core.py (the package's own scripts, installed into an
empty prefix with a new data directory, with the launch tests' stand-ins for sudo, the memory guard, the camera and
the detector); the runtime is the package's real one with synthetic devices (tests/support/core_runtime_standin.py,
here with a real 640x480 picture), and the browser is headless Chromium on the dashboard that runtime serves. Nobody
is enrolled; no model, notification channel, camera or GPU is used.

Three launches of one installation:
  1. No zone is configured. People are tracked all the same, and the dashboard says "Person tracking is active. No
     alert zones are configured." The tester unlocks the controls with the run's key, presses Edit zones, drags a box
     over the doorway on the picture, names it Doorway, sees the device's own verdict for the draft (the person
     standing there "would be IN Doorway") and saves. The zones are now in live.zones.json beside live.yaml, which
     is byte for byte as the installer wrote it. This run is not changed: the page says the zone is for the next
     launch, and the person standing in the doorway opens no case.
  2. After stop.sh and a new launch, check.sh and start.sh report one zone, read from the saved file, and the
     dashboard lists Doorway as active in this run, with the revision the first run showed for the next launch. A
     walk along the footpath, outside the zone, records nothing (zero cases, zero observations). An entry into the
     doorway is recorded once, under that revision, and its case is on the dashboard. The tester then disables the
     zone in the editor and saves.
  3. After the next launch the zone is listed, disabled; the same standing position records nothing.

A pass says that the package's and the runtime's own logic, and the dashboard in a real browser, behave as written
with synthetic devices. It is not a launch on a device and measures nothing about one.
"""

from __future__ import annotations

import json
import re
import stat
import sys
import time
from pathlib import Path

import pytest
from beta_install_fixture import REPO, said
from browser_harness import headless_browser
from zone_scene import PICTURE_4X3, PICTURE_4X3_LIGHT

sys.path.insert(0, str(Path(__file__).parent))  # the core package tests' blank device and the journey's helpers
from test_beta_install_core import Blank, device  # noqa: E402
from test_core_journey_browser import feed, launched, opened, rows, scene, shot, shows, status, waited, walk  # noqa: E402
from test_zone_editor_browser import drag, look, press, unlock, until  # noqa: E402

from sentinel.config import load_config, load_with_zones  # noqa: E402
from sentinel.rules.geometry import contains  # noqa: E402

TITLE = "Person in restricted zone 'Doorway'"
ZONES_TEXT = "document.querySelector('[data-region=zones]').innerText.replace(/\\s+/g, ' ')"
NEXT_TEXT = "document.querySelector('[data-region=zones-next]').innerText.replace(/\\s+/g, ' ')"


@pytest.fixture
def blank(tmp_path: Path):
    made = device(Blank, tmp_path)
    yield made
    made.end_terminals()


@pytest.fixture(scope="module")
def browser():
    with headless_browser() as connection:
        yield connection


def cases(db: Path) -> tuple[int, int]:
    """(incidents, rule observations) recorded in a run's database."""
    return rows(db, "SELECT count(*) FROM incidents")[0][0], rows(db, "SELECT count(*) FROM observations")[0][0]


def stopped(launch: Blank, terminal) -> None:
    scene(launch)
    done = launch.run("stop.sh", package=launch.installed)
    assert done.returncode == 0, said(done)
    assert terminal.finish() == 0, terminal.text()
    assert "ended_by=you (Ctrl-C or stop.sh)" in terminal.text() and "OBS_exit=0" in terminal.text()
    time.sleep(1.1)  # a records folder is named by the second


def dashboard(page, port: int) -> None:
    opened(page, f"http://127.0.0.1:{port}/dashboard")
    assert waited(lambda: page.evaluate("!!document.querySelector('#frame canvas.pic[data-drawn]')"), 30.0), "no live picture"


def test_a_zone_drawn_on_the_packaged_dashboard_is_the_zone_the_next_launch_runs(blank: Blank, browser) -> None:
    launch = blank
    page = browser.page(width=1280, height=900)
    saved = launch.config.with_name("live.zones.json")
    record = launch.core_ready()  # the configuration as installed: zone setup skipped
    installed_yaml = launch.config.read_bytes()
    (launch.tmp / "picture-640x480.jpg").write_bytes(PICTURE_4X3)  # the stand-in camera's picture: a real 4:3 one,
    (launch.tmp / "picture-640x480-b.jpg").write_bytes(PICTURE_4X3_LIGHT)  # of two greys in turn: it changes

    # ---- launch 1: no zone; tracking works; the tester draws and saves a doorway zone
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "zones configured: 0; zones enabled: 0" in check.stdout and "zones=none (people are detected and tracked" in check.stdout
    assert "zones_source=" not in check.stdout
    launch.real_runtime()
    scene(launch)
    feed(launch, True)
    terminal, first, port = launched(launch, record, 0)
    assert "Zones: none configured. People are detected and tracked; no zone alert can occur" in terminal.text()
    launch_record = (first / "launch.txt").read_text().splitlines()
    assert {"zones_configured=0", "zones_enabled=0", "zones_source=configuration"} <= set(launch_record)
    dashboard(page, port)
    assert "Person tracking is active. No alert zones are configured." in page.evaluate(ZONES_TEXT)
    assert "Next launch: the same zones as now." in page.evaluate(NEXT_TEXT)
    scene(launch, (3, 0.70, 0.86))  # somebody stands where the doorway is: tracked, and no zone to alert on
    assert waited(lambda: (status(port)["live"] or {}).get("confirmed_people") == 1), status(port)["live"]
    unlock(page, (first / "db/control-key").read_text().strip())
    until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"], 15.0)
    press(page, "#zones-edit")
    until(page, lambda s: s["open"] and s["count"] == "0 of 16 zones")
    # the tester holds a frame to draw on: the picture stays that frame's while the camera goes on (it changes with
    # every picture here: two greys in turn)
    look(page)
    changing = {until(page, lambda s: s["pixel"] is not None)["pixel"] for _ in range(12) if not time.sleep(0.15)}
    assert changing >= {128, 180}, changing
    press(page, "#zone-hold")
    held = until(page, lambda s: s["figure"] == "held" and s["hold"] == ["true", "Return to live view"])
    captured = status(port)["frames"]["captured"]
    time.sleep(1.2)
    still = until(page, lambda s: s["figure"] == "held")
    assert (still["frame"], still["pixel"]) == (held["frame"], held["pixel"]) and still["player"].startswith("HELD frame ")
    assert status(port)["frames"]["captured"] > captured + 5
    # a box drawn beside the doorway (the person standing in the doorway is outside it), then the whole zone dragged
    # onto the doorway: on the held frame, the device says the person would be in it
    press(page, "#zone-draw")
    until(page, lambda s: s["drawing"] == "true")
    drag(page, (0.30, 0.25), (0.60, 0.95))
    beside = until(page, lambda s: len(s["list"]) == 1 and len(s["handles"]) == 4 and s["focus"] == "zone-name")
    page.call("Input.insertText", {"text": "Doorway"})  # the default name is selected: typing replaces it
    until(page, lambda s: s["name"] == "Doorway" and s["nameInvalid"] is None)
    look(page)
    until(page, lambda s: "would be OUT of Doorway" in s["said"] and s["source"].startswith("HELD FRAME"), 15.0)
    drag(page, (0.45, 0.60), (0.70, 0.60))
    drawn = until(page, lambda s: s["corners"] != beside["corners"])
    moved = {(round(now[0] - was[0], 4), round(now[1] - was[1], 4)) for now, was in zip(drawn["corners"], beside["corners"])}
    assert len(moved) == 1 and abs(moved.pop()[0] - 0.25) < 0.004, (beside["corners"], drawn["corners"])  # whole, its shape kept
    inside_held = until(page, lambda s: "would be IN Doorway" in s["said"], 15.0)
    assert inside_held["frame"] == held["frame"] and inside_held["source"].startswith(f"HELD FRAME {held['frame']}")
    press(page, "#zone-hold")  # back to the live view
    until(page, lambda s: s["player"] == "LIVE" and s["frame"] != held["frame"], 20.0)
    look(page)
    seen = until(page, lambda s: "would be IN Doorway" in s["said"] and s["source"] == "Tracking result of this picture's own frame.",
                 15.0)  # the device's verdict for the draft, on the live pictures
    assert seen["said"].startswith("PREVIEW of the draft (not saved, not active; this run's own zones still decide alerts): #3 foot (0.700, 0.860)")
    shot(page, "s3-01-doorway-drawn")
    press(page, "#zone-save")
    note = until(page, lambda s: s["note"].startswith("Saved for the next launch at "), 15.0)["note"]
    assert note.endswith(": 1 zone, 1 enabled (Doorway). Not active in this run: stop Sentinel and start it again to use them.")
    # what was saved: beside live.yaml, which is as the installer wrote it; what the next launch's reader reads
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600 and launch.config.read_bytes() == installed_yaml
    assert sorted(p.name for p in launch.config.parent.iterdir() if "zones" in p.name) == ["live.zones.json"]
    [zone] = load_config(launch.config, saved_zones=True).zones
    assert (zone.zone_id, zone.rule, zone.enabled, zone.anchor, zone.min_duration_s) == ("Doorway", "restricted", True, "bottom_center", 1.0)
    assert zone.polygon == drawn["corners"] and load_config(launch.config).zones == []
    assert abs(zone.polygon[0][0] - 0.55) < 0.006 and abs(zone.polygon[2][1] - 0.95) < 0.003
    lower = zone.polygon[2][1]
    inside, outside = (0.70, round(lower - 0.09, 3)), round(min(0.995, lower + 0.02), 3)
    assert contains(zone.points, inside) and not contains(zone.points, (0.70, outside))
    # the page: nothing is active in this run; the saved zone is for the next launch
    look(page)
    shows(page, "1 zone saved for the next launch, 1 enabled.", "This run keeps the zones it started with")
    assert "Person tracking is active. No alert zones are configured." in page.evaluate(ZONES_TEXT)
    revision = re.search(r"Doorway Next launch: enabled new · revision ([0-9a-f]{12})", page.evaluate(NEXT_TEXT))[1]
    assert revision == zone.revision
    press(page, "#zone-close")
    until(page, lambda s: not s["open"])
    # ... and this run is not changed: the person standing in the saved doorway opens no case
    walk(launch, 3, [inside] * 10, 2.5)
    assert (status(port)["live"] or {}).get("confirmed_people") == 1 and cases(first / "db/sentinel.db") == (0, 0)
    assert status(port)["incidents"] == {"unresolved": 0, "recent": []}
    (launch.tmp / "status-s1.json").write_text(json.dumps(status(port)))
    stopped(launch, terminal)

    # ---- launch 2: the saved zone is the zone that runs
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "zones configured: 1; zones enabled: 1" in check.stdout and "zones=" not in check.stdout.replace("zones_source=", "")
    assert re.search(r"^zones_source=saved_file \(live\.zones\.json \(saved from the dashboard, "
                     r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ\); the zones: list of the configuration file itself \(0 listed\) is not "
                     r"used while that file exists\)$", check.stdout, re.M), check.stdout
    terminal, second, port = launched(launch, record, 1)
    assert ("Zones: the 1 configured are read from the dashboard's saved file, live.zones.json (saved from the dashboard, "
            in terminal.text())
    assert "Zones: none" not in terminal.text() and "your zones (1 configured, 1 enabled)" in terminal.text()
    assert {"zones_configured=1", "zones_enabled=1", "zones_source=saved_file"} <= set((second / "launch.txt").read_text().splitlines())
    db = second / "db/sentinel.db"
    dashboard(page, port)
    shows(page, "1 alert zone active in this run.", "Next launch: the same zones as now.", "No incidents recorded.")
    active = page.evaluate(ZONES_TEXT)
    assert "Doorway Active in this run" in active and f"revision {revision}" in active  # the zone saved in the first run
    assert page.evaluate("[...document.querySelectorAll('[data-region=zones] li.zone')].map((z) => z.dataset.polygon)") == [
        json.dumps(zone.polygon)]
    # an outside pass: along the footpath in front of the doorway, the feet below its lower edge; tracked, no case
    tracked: list[int] = []
    for x in range(10, 91, 5):
        scene(launch, (2, x / 100, outside))
        time.sleep(0.25)
        tracked.append((status(port)["live"] or {}).get("confirmed_people") or 0)
    scene(launch)
    time.sleep(1.5)
    # tracked on every step in front of the doorway (x 0.55 to 0.85), where the box overlaps the zone
    assert set(tracked[9:16]) == {1}, tracked
    assert cases(db) == (0, 0)  # zero zone cases, and not one rule observation
    shows(page, "No incidents recorded.")
    shot(page, "s3-02-outside-pass-no-case")
    # a qualifying entry: into the doorway, and standing there for longer than its second
    walk(launch, 3, [(0.40, outside), (0.55, outside), (0.65, round(lower - 0.03, 3)), inside], 1.0)
    walk(launch, 3, [inside] * 8, 2.0)
    assert waited(lambda: cases(db)[0] == 1), cases(db)
    assert rows(db, "SELECT zone_id, kind, rule_revision, status FROM incidents") == [
        ("Doorway", "zone.restricted_entry", revision, "open")]
    assert rows(db, "SELECT count(*) FROM observations WHERE observation_id LIKE '%.entered'") == [(1,)]
    shows(page, TITLE)
    shot(page, "s3-03-entry-recorded", "incidents")
    scene(launch)
    recorded = waited(lambda: cases(db) == (1, 2) and cases(db))  # the entry and, once the person is gone, its end
    assert recorded == (1, 2), cases(db)
    (launch.tmp / "status-s2.json").write_text(json.dumps(status(port)))
    # the tester disables the zone for the next launch (this run's new key unlocks; this run's zone stays active)
    unlock(page, (second / "db/control-key").read_text().strip())
    until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"], 15.0)
    press(page, "#zones-edit")
    until(page, lambda s: s["open"] and s["name"] == "Doorway" and s["enabled"] is True)
    press(page, "#zone-enabled")
    until(page, lambda s: s["enabled"] is False)
    press(page, "#zone-save")
    note = until(page, lambda s: s["note"].startswith("Saved for the next launch at "), 15.0)["note"]
    assert ": 1 zone, 0 enabled. Not active in this run" in note
    press(page, "#zone-close")
    until(page, lambda s: not s["open"])
    shows(page, "1 zone saved for the next launch, 0 enabled.", "1 alert zone active in this run.")
    assert "Doorway Next launch: disabled changed" in page.evaluate(NEXT_TEXT)
    assert cases(db) == recorded  # nothing was recorded by editing and saving
    # ... and the save did not reach this run's rules: the zone, disabled for the next launch, still records an entry
    # here, under the revision this run started with (another person; the case is the open one)
    walk(launch, 4, [inside] * 8, 2.0)
    assert waited(lambda: rows(db, "SELECT count(*) FROM observations WHERE observation_id LIKE '%.entered'") == [(2,)]), cases(db)
    assert rows(db, "SELECT zone_id, kind, rule_revision FROM incidents") == [("Doorway", "zone.restricted_entry", revision)]
    scene(launch)
    stopped(launch, terminal)

    # ---- launch 3: the zone is kept, disabled: nothing alerts
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "zones configured: 1; zones enabled: 0" in check.stdout
    assert ("zones=none enabled: of the 1 configured, every one is disabled. People are detected and tracked; no zone "
            "alert can occur until one is enabled (Edit zones on the dashboard; it takes effect at the next launch).") in check.stdout
    terminal, third, port = launched(launch, record, 2)
    assert "Zones: none enabled: of the 1 configured, every one is disabled." in terminal.text()
    dashboard(page, port)
    shows(page, "No alert zone is enabled: the 1 configured is disabled.", "Earlier runs", second.name)
    assert "Doorway Disabled" in page.evaluate(ZONES_TEXT)
    walk(launch, 3, [inside] * 10, 2.5)
    assert (status(port)["live"] or {}).get("confirmed_people") == 1 and cases(third / "db/sentinel.db") == (0, 0)
    (launch.tmp / "status-s3.json").write_text(json.dumps(status(port)))
    scene(launch)
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()

    # the tester's file was never written, and the saved one is what the next launch would read
    assert launch.config.read_bytes() == installed_yaml
    kept = load_with_zones(launch.config)
    assert [(z.zone_id, z.enabled, z.polygon) for z in kept.config.zones] == [("Doorway", False, zone.polygon)]
    # every run's records, and the status each served, still fit the strict evidence profile
    runner = str(REPO / "benchmarks/runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence
    for run in (first, second, third):
        assert face_evidence.read(run / "guard/run.jsonl", "f2").nonconforming == [], run
    for name in ("status-s1.json", "status-s2.json", "status-s3.json"):
        assert face_evidence.read(launch.tmp / name, "f2", "status-n1.json").nonconforming == [], name  # a status
    assert launch.nothing_changed_on_the_device()
