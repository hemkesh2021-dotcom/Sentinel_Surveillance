"""Beta.2 incident analytics, increment 1, in a browser: the dashboard shows a zone case's entries and changes them in
place as the record grows, and the case's own page says the same. Synthetic observations in a temporary database, a
stand-in for the runtime's status, headless Chromium through the test harness; no camera, no model."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from browser_harness import headless_browser, wait_until

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from sentinel.status_page import StatusServer  # noqa: E402
from test_incident_entries import END_TEXT, Store, ended, entered, presence  # noqa: E402


def test_the_dashboard_changes_a_case_in_place_from_its_entry_to_its_unknown_departure(tmp_path: Path) -> None:
    """The case is listed from the entry on, linked to its page, with the measured time while the rule holds the
    presence. When the video stalls and the presence ends, the same list item says so and asks its question: no
    reload, no second item. The case's page states the same entries."""
    store = Store(tmp_path)
    store.record(entered(1, at_s=2.0))
    runtime: dict[str, Any] = {"zone_presence": presence((1, 4.0), at_s=6.0)}

    def status() -> dict[str, Any]:
        return {"runtime": {"state": "running", "camera_id": "cam-1",
                            "updated_utc": datetime.now(timezone.utc).isoformat()}, **runtime}

    server = StatusServer(0, status, store.path)
    server.start()
    url = f"http://127.0.0.1:{server.address[1]}"
    try:
        with headless_browser() as browser:
            page = browser.page(width=1280, height=900)
            page.navigate(f"{url}/dashboard")

            def listed() -> str:
                return " ".join((page.evaluate(
                    "(document.querySelector('[data-region=incidents]') || {}).innerText || ''")).split())

            assert wait_until(lambda: "still in the zone at the last report, 4.0 s so far" in listed(), 10.0), listed()
            assert "Zone door 1 presence recorded at least 1 separate visit" in listed() and "Needs review" not in listed()
            assert "door (restricted zone): 1 presence in 1 case (0 seen entering, 0 seen leaving) none needs review" \
                in listed()
            href = page.evaluate("document.querySelector('.inc-list a.inc').getAttribute('href')")
            assert href.startswith("/incidents/inc-")  # the link to the case
            # marks that only the same document and the same list item element keep (a property, not an attribute:
            # an in-place update makes an element's attributes those of the new markup)
            page.evaluate("window.__sameDocument = 1; document.querySelector('.inc-list > li').__kept = 'yes'")

            store.record(ended(1, at_s=2.0, dwell_s=2.9, why=END_TEXT["stalled"]))
            runtime["zone_presence"] = presence(at_s=9.0)
            assert wait_until(lambda: "departure not observed: video was lost" in listed(), 10.0), listed()
            text = listed()
            # (these rows are written as an earlier build wrote them: counted as its record, not as seen)
            assert ("Zone door 1 presence recorded at least 1 separate visit seen entering: 0; seen leaving: 0; 1 recorded "
                    "by an earlier build 1 without an observed departure") in text
            assert "in zone at least 2.9 s; departure not observed: video was lost (stall, outage or disconnect)" in text
            assert "Needs review Did this person leave door?" in text and "1 needs review" in text
            assert "still in the zone" not in text
            # the page was updated in place: the same document, and the same list item
            assert page.evaluate("window.__sameDocument") == 1
            assert page.evaluate("document.querySelectorAll('.inc-list > li').length") == 1
            assert page.evaluate("document.querySelector('.inc-list > li').__kept") == "yes"

            page.navigate(f"{url}{href}")
            body = "(document.body || {}).innerText || ''"  # the body may not exist yet while the page loads
            assert wait_until(lambda: "Needs review" in page.evaluate(body), 10.0)
            case = " ".join(page.evaluate(body).split())
            assert ("1 presence recorded in restricted zone door: at least 1 separate visit; seen entering: 0; seen leaving: 0; "
                    "1 recorded by an earlier build; none of these presences was decided under this build's rule (rule "
                    "5: edge margin 0.01, a step beyond 2 margins): each is shown as recorded, and none counts as seen "
                    "entering or seen leaving; 1 without an observed departure; 1 began or ended with an "
                    "interruption of the video.") in case
            assert "Did this person leave door? Departure not observed: video was lost" in case
            page.close()
    finally:
        server.stop(3.0)
        store.db.close()
