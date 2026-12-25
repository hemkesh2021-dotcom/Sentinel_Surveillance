"""An incident's opening observation is the one that opened it, however many rows were added later (found while
building the beta.2 phase-2 journey: a reopened case must show the time and reason it was opened with).

A case is shown with its latest MAX_EVIDENCE evidence rows. The page's "What happened" and the dashboard's preview
took the first entry among those rows as "the observation that opened this incident". A doorway case that keeps being
joined (every entry within the merge window of the one before) passes that many rows within an hour or so, and from
then on both showed a later entry's reason and time as the opening. The opening row is the incident's first evidence
row, written with the incident in one transaction (IncidentService._create); it is now read as such.
"""

from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from browser_harness import headless_browser, wait_until

from sentinel.config import IncidentsConfig, NotificationsConfig
from sentinel.incidents.service import IncidentService
from sentinel.incidents.signals import IncidentSignal, SignalPhase
from sentinel.media.clock import FakeClock
from sentinel.rules.scene_hazard import Severity
from sentinel.status_page import MAX_EVIDENCE, StatusServer
from sentinel.storage.database import Database

RUNTIME = {"runtime": {"state": "running", "camera_id": "cam-1"}}
JOINS = MAX_EVIDENCE + 5  # more entries joined to the case than its page shows


def busy_case(path: Path) -> tuple[str, str]:
    """A doorway case opened by one entry and joined by JOINS more, each 10 s after the one before (inside the 120 s
    merge window). Returns its ID and the opening entry's observation time."""
    clock = FakeClock(utc=datetime.now(timezone.utc) - timedelta(hours=1))
    db = Database.open(path)
    service = IncidentService(db, clock, incidents=IncidentsConfig(), notifications=NotificationsConfig())

    def entry(n: int) -> IncidentSignal:
        clock.advance(10.0)
        return IncidentSignal(
            observation_id=f"zone-door-{n}.entered", episode_id=f"zone-door-{n}", camera_id="cam-1",
            kind="zone.restricted_entry", phase=SignalPhase.ENTERED, zone_id="door", rule_revision="rev1",
            severity=Severity.WARNING, title="Person in restricted zone 'door'", observed_utc=clock.utc_now(),
            boot_id="boot-1", observed_mono_ns=clock.monotonic_ns(), reason=f"entry number {n} of this case",
            payload="{}", notifiable=True)

    first = entry(0)
    case = service.record(first).incident_id
    for n in range(1, JOINS + 1):
        assert service.record(entry(n)).incident_id == case  # joined: one case
    db.close()
    return case, first.observed_utc.strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def served(tmp_path: Path):
    case, opened = busy_case(tmp_path / "sentinel.db")
    server = StatusServer(0, lambda: RUNTIME, tmp_path / "sentinel.db")
    server.start()
    yield f"http://127.0.0.1:{server.address[1]}", case, opened
    server.stop(3.0)


def test_the_page_of_a_much_joined_case_shows_the_entry_that_opened_it(served) -> None:
    url, case, opened = served
    html = urllib.request.urlopen(f"{url}/incidents/{case}", timeout=5).read().decode()
    what = html[html.index("<p class=reason>"):html.index("(the ingest time of its source frame)")]
    assert "entry number 0 of this case" in what and opened in what, what
    detail = json.loads(urllib.request.urlopen(f"{url}/incidents/{case}.json", timeout=5).read())
    assert detail["evidence"]["total"] == JOINS + 1 and len(detail["evidence"]["shown"]) == MAX_EVIDENCE
    assert "entry number 0 of this case" not in [item["reason"] for item in detail["evidence"]["shown"]]  # not shown
    assert detail["opening"]["observation_id"] == "zone-door-0.entered"
    assert detail["opening"]["reason"] == "entry number 0 of this case"


def test_the_dashboard_preview_of_a_much_joined_case_shows_the_entry_that_opened_it(served) -> None:
    url, case, _ = served
    with headless_browser() as browser:
        page = browser.page(width=1280, height=900)
        page.navigate(f"{url}/dashboard")
        assert wait_until(lambda: page.evaluate(f"!!document.querySelector('.peek[data-select=\"{case}\"]')"), 10.0)
        # The button is in the served document; the click handler comes with the page's deferred script. A click made
        # before that script has run is lost, so the document is complete first, as the other browser tests wait
        # (found by a full suite on a busy device: the click came first once, and no preview followed).
        assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 15.0), "the page did not load"
        page.evaluate(f"document.querySelector('.peek[data-select=\"{case}\"]').click()")
        assert wait_until(lambda: "Open the full incident" in (page.evaluate(
            "(document.getElementById('inc-preview') || {}).innerText || ''")), 10.0)
        shown = page.evaluate("document.querySelector('#inc-preview .reason').innerText")
        page.close()
    assert shown == "entry number 0 of this case", shown

