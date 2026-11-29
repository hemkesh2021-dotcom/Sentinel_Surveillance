"""Beta.2 E1 in a real browser: the live dashboard's Recognition panel through a revocation.

The runtime side (what the status holds after a revocation, and that the revoked person is never shown again) is in
test_identity_revocation.py, through the real runtime loop. Here the dashboard itself is driven by its own polling
updates (the page's script, no reload), with the status a runtime reports at each stage: two people recognized; the
enrollment changed and recognition paused; the gallery now on disk loaded; then the revoked person a face that matches
nobody and the other one recognized again. At no update after the pause may the revoked person's row carry a known
badge, and while recognition is paused no person row may remain in the panel at all (a row kept from the previous
update would be a name the gallery no longer backs). Chromium (headless, DevTools) and WebKitGTK (headless Weston).
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, DevToolsError, headless_browser
from status_fixtures import Runtime, face_row, incident_store
from webkit_harness import webkit_page

from sentinel.status_page import StatusServer

PANEL = """(() => {
  const region = document.querySelector('[data-region=faces]');
  return {text: region ? region.innerText : '',
          rows: region ? [...region.querySelectorAll('li.person')].map((li) => [li.dataset.key, li.dataset.state,
                                                                                li.dataset.group]) : [],
          sequence: Number(document.documentElement.dataset.sequence || '-1'),
          ready: document.documentElement.classList.contains('sd')};
})()"""
A, B = 1, 2  # A (track 1) is revoked; B (track 2) stays enrolled
BOTH_KNOWN = [["p-1-1", "known", "current"], ["p-1-2", "known", "current"]]
CURRENT_MATCH = "Known · current match"  # the badge of a current match, in the panel's visible text


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with headless_browser() as connection:
        yield connection


@pytest.fixture
def served(tmp_path: Path) -> Iterator[dict[str, Any]]:
    incident_store(tmp_path / "sentinel.db", count=1)
    runtime = Runtime(faces=[face_row(A, "known", basis="fresh", vote_age_ms=400),
                             face_row(B, "known", basis="fresh", vote_age_ms=500)])
    server = StatusServer(0, runtime.snapshot, tmp_path / "sentinel.db")
    server.start()
    try:
        yield {"url": f"http://127.0.0.1:{server.address[1]}/", "runtime": runtime}
    finally:
        assert server.stop(3.0)


def through_a_revocation(engine: str, evaluate: Any, runtime: Runtime) -> list[tuple[str, list[Any]]]:
    seen_rows: list[tuple[str, list[Any]]] = []

    def until(predicate: Any, what: str, timeout_s: float = 20.0) -> dict[str, Any]:
        deadline, seen = time.monotonic() + timeout_s, None
        while time.monotonic() < deadline:
            with contextlib.suppress(DevToolsError, AssertionError):
                seen = evaluate(PANEL)
                if predicate(seen):
                    seen_rows.append((what, seen["rows"]))
                    return seen
            time.sleep(0.05)
        raise AssertionError(f"{engine}: {what}: never reached; last seen: {seen!r}")

    def next_update(what: str) -> dict[str, Any]:
        sequence = evaluate(PANEL)["sequence"]
        return until(lambda s: s["sequence"] > sequence, what)

    # A current claim is shown only while the page is current (D71: for PAGE_CURRENT_S after the request that brought
    # it; past that the badge reads "Was a current match" until the next update), so the claim itself is waited for: a
    # first look that comes late, on a busy device, is not a failure of the page.
    until(lambda s: s["ready"] and s["rows"] == BOTH_KNOWN and CURRENT_MATCH in s["text"], "both recognized")

    # the revocation takes effect in the runtime: recognition is unavailable, every track unresolved
    runtime.face_problem = "gallery_changed_loading"
    runtime.faces = [face_row(A, "unresolved", reason="face recognition unavailable"),
                     face_row(B, "unresolved", reason="face recognition unavailable")]
    paused = until(lambda s: "Face recognition is paused: the enrollment changed." in s["text"], "paused")
    for update in (paused, next_update("paused, the next update"), next_update("paused, one more")):
        assert update["rows"] == [] and "Known" not in update["text"], (engine, update)
        assert "nobody is shown as recognized until the current enrollment is loaded" in update["text"]
        assert "Core monitoring continues." in update["text"]

    # the gallery now on disk is loaded: every track starts unresolved
    runtime.face_problem = None
    runtime.faces = [face_row(A, "unresolved"), face_row(B, "unresolved")]
    until(lambda s: s["rows"] == [["p-1-1", "unresolved", "other"], ["p-1-2", "unresolved", "other"]], "reloaded")

    # fresh faces: B is recognized again; A's face matches nobody enrolled
    runtime.faces = [face_row(A, "unknown", basis="fresh", vote_age_ms=600),
                     face_row(B, "known", basis="fresh", vote_age_ms=400)]
    after = [["p-1-2", "known", "current"], ["p-1-1", "unknown", "other"]]  # known people first (F2)
    until(lambda s: s["rows"] == after and CURRENT_MATCH in s["text"], "B recognized again")
    for what in ("after, the next update", "after, one more"):
        assert next_update(what)["rows"] == after
    # at no update from the pause on did A's row carry a known badge
    since = next(index for index, (what, _) in enumerate(seen_rows) if what == "paused")
    assert all(row[1] != "known" for _, rows in seen_rows[since:] for row in rows if row[0] == "p-1-1"), seen_rows
    return seen_rows


def test_the_recognition_panel_through_a_revocation_in_chromium(browser: Browser, served: dict[str, Any]) -> None:
    page = browser.page(width=1280, height=800, mobile=False)
    try:
        page.navigate(served["url"])
        seen = through_a_revocation("Chromium (headless, DevTools)", page.evaluate, served["runtime"])
        print(f"E1 Chromium {[what for what, _ in seen]}")
    finally:
        with contextlib.suppress(Exception):
            page.close()


def test_the_recognition_panel_through_a_revocation_in_webkit(served: dict[str, Any]) -> None:
    with webkit_page(served["url"], 1280, 800) as page:
        seen = through_a_revocation(f"WebKitGTK {page.version} (headless Weston)", page.evaluate, served["runtime"])
        print(f"E1 WebKit {[what for what, _ in seen]}")
