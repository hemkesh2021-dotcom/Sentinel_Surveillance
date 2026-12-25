"""Beta.2, demo finding F3: the question box of "Ask about the live picture" stays where it is in the window while the
Recognition panel changes under live updates, in a real browser.

OPERATOR-REPORTED: during the university demonstration the chat box moved while people walked through the picture, as
the Recognition panel (above it on the dashboard) grew and shrank with the number of tracked people. Reproduced here on
the real dashboard and its own script: a StatusServer with a runtime stand-in whose face rows the test changes between
polls (synthetic rows only, as status_fixtures.Runtime reports them), a scripted scene model for the chat (no camera,
no model).

While a question is being written (the box focused, or a draft in it while it is in view), the track count goes
1 -> 5 -> 2 -> 0 -> 3 and a match then reorders the list (known people first, F2). After every update: the box's top in
the window is where it was (within a pixel), focus, the draft and its selection are kept, the conversation's own
scroll position is kept, a deliberate scroll of the page by the reader is kept (the next updates hold the box where
the reader put it), the Recognition panel shows the new rows, and the question is then sent exactly once. At a desktop
width and a phone's, in headless Chromium (browser_harness) and, where the system has it, in WebKitGTK
(webkit_harness); each test says which engine ran it.

Beta.2 fix16 (the last section): the same for what the live picture changes by itself, between updates and after
them: its label when it leaves the window and says PAUSED, and its removal when the live view is turned off. While a
question is being written and its box is in the window, the box stays where it is.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, DevToolsError, Page, headless_browser
from status_fixtures import Camera, Runtime, face_row, incident_store
from webkit_harness import webkit_page

from sentinel.config import FreshnessConfig
from sentinel.jobs import AnalysisJob, WorkerOutcome
from sentinel.media.clock import NS_PER_SECOND
from sentinel.media.health import assess_frame
from sentinel.scene.analyzer import RecentImages, ThreadedSceneAnalyzer
from sentinel.scene.chat import CHAT_MIN_INTERVAL_S, ChatAdmission, ChatService
from sentinel.status_page import StatusServer

ADMITTED = ChatAdmission(True, "admitted for this test", "a synthetic fixture")
ANSWER = " ".join(f"Sentence {n} of a long synthetic answer about the chair by the window." for n in range(1, 13))
DRAFT = "Is the front door open now?"
SELECTED = (7, 12)  # "front", selected
COUNTS = (5, 2, 0, 3)
STATE = """(() => {
  const q = document.getElementById('chat-q');
  const log = document.getElementById('chat-log');
  const rows = [...document.querySelectorAll('[data-region=faces] li.person')].map((li) => li.dataset.key);
  return {top: q.getBoundingClientRect().top, scrollY: window.scrollY, focused: document.activeElement === q,
          value: q.value, start: q.selectionStart, end: q.selectionEnd, log: log.scrollTop,
          logScrollable: log.scrollHeight > log.clientHeight + 20, rows: rows,
          sequence: Number(document.documentElement.dataset.sequence || '-1'),
          ask: document.getElementById('chat-ask').disabled,
          exchanges: document.querySelectorAll('#chat-log > li').length,
          answered: [...document.querySelectorAll('#chat-log > li')].filter((li) => li.dataset.state === 'answered').length,
          ready: document.documentElement.classList.contains('sd'),
          chat: (document.querySelector('[data-chat-state]') || {dataset: {}}).dataset.chatState || null};
})()"""


class Model:
    def __init__(self) -> None:
        self.questions: list[str] = []

    def __call__(self, question: Any, image: Any, abort: Any = None, max_tokens: Any = None) -> tuple[str, bool]:
        self.questions.append(question.question)
        return ANSWER, False


def rows(count: int, known: frozenset[int] = frozenset()) -> list[dict[str, Any]]:
    return [face_row(n, "known", basis="fresh", vote_age_ms=400) if n in known
            else face_row(n, "unknown", basis="fresh", vote_age_ms=800) for n in range(1, count + 1)]


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with headless_browser() as connection:
        yield connection


@pytest.fixture
def served(tmp_path: Path) -> Iterator[dict[str, Any]]:
    incident_store(tmp_path / "sentinel.db", count=2)
    runtime, camera, model = Runtime(faces=rows(1)), Camera(), Model()
    stop = camera.run()
    analyzer = ThreadedSceneAnalyzer(lambda job, image: WorkerOutcome.completed(job.job_id, "{}"), RecentImages(),
                                     revision="test")
    analyzer.start()
    started = camera.clock.mono()
    service = ChatService(enabled=True, admission=ADMITTED, scene=analyzer, latest=camera.frames.latest,
                          assess=lambda f: assess_frame(f, camera.stamper.current_stream, camera.clock.mono(), started,
                                                        FreshnessConfig()),
                          clock=camera.clock, run=model, stale_after_s=2.0)
    server = StatusServer(0, runtime.snapshot, tmp_path / "sentinel.db", preview=lambda: camera.preview,
                          chat=lambda: service)
    server.start()
    try:
        yield {"url": f"http://127.0.0.1:{server.address[1]}/", "runtime": runtime, "camera": camera, "model": model,
               "service": service}
    finally:
        stop.set()
        assert server.stop(3.0) and analyzer.stop(5.0)


class Driven:
    """One engine's page, as the scenario below uses it."""

    def __init__(self, engine: str, evaluate: Any, insert: Any) -> None:
        self.engine, self.evaluate, self.insert = engine, evaluate, insert

    def state(self) -> dict[str, Any]:
        return self.evaluate(STATE)

    def until(self, predicate: Any, timeout_s: float = 20.0) -> dict[str, Any]:
        deadline, seen = time.monotonic() + timeout_s, None
        while time.monotonic() < deadline:
            with contextlib.suppress(DevToolsError, AssertionError):
                seen = self.state()
                if predicate(seen):
                    return seen
            time.sleep(0.05)
        raise AssertionError(f"{self.engine}: never reached the expected state; last seen: {seen!r}")


def wait_interval(served: dict[str, Any]) -> None:
    service, clock = served["service"], served["camera"].clock
    deadline = time.monotonic() + 15
    while not (service._last_accepted_ns is None
               or clock.monotonic_ns() - service._last_accepted_ns >= CHAT_MIN_INTERVAL_S * NS_PER_SECOND):
        assert time.monotonic() < deadline
        time.sleep(0.05)


def ask(page: Driven, served: dict[str, Any], question: str) -> None:
    before = page.state()["answered"]
    wait_interval(served)
    page.evaluate("(() => { const q = document.getElementById('chat-q'); q.focus(); return true; })()")
    page.insert(question)
    page.until(lambda s: not s["ask"])
    page.evaluate("(() => { document.getElementById('chat-form').requestSubmit(); return true; })()")
    page.until(lambda s: s["answered"] == before + 1)


def scenario(page: Driven, served: dict[str, Any]) -> dict[str, Any]:
    runtime, model = served["runtime"], served["model"]
    page.until(lambda s: s["ready"] and s["chat"] == "available" and len(s["rows"]) == 1)
    # a conversation long enough to scroll inside its own list; the reader scrolls it up a little to read
    ask(page, served, "What is by the window?")
    ask(page, served, "And what else?")
    assert page.state()["logScrollable"], "the conversation does not scroll: the test would not show its position"
    page.evaluate("(() => { const log = document.getElementById('chat-log'); log.scrollTop = 60; return true; })()")
    # the reader brings the question box into the middle of the window and writes, without sending
    page.evaluate("(() => { const q = document.getElementById('chat-q'); const r = q.getBoundingClientRect();"
                  " window.scrollTo({top: window.scrollY + r.top - innerHeight * 0.55, behavior: 'instant'});"
                  " q.focus(); return true; })()")
    page.insert(DRAFT)
    page.evaluate(f"(() => {{ document.getElementById('chat-q').setSelectionRange({SELECTED[0]}, {SELECTED[1]}); return true; }})()")
    asked = len(model.questions)
    reference = page.state()
    assert reference["focused"] and reference["value"] == DRAFT and (reference["start"], reference["end"]) == SELECTED
    log_top = reference["log"]
    assert log_top > 0
    moves = []
    steps: list[tuple[str, list[dict[str, Any]], int]] = [(f"{n} tracks", rows(n), n) for n in COUNTS]
    steps.append(("a match reorders the list", rows(3, known=frozenset({3})), 3))
    for index, (what, faces, count) in enumerate(steps):
        if index == 2:  # the reader scrolls the page a little, on purpose: from now on the box is held there
            page.evaluate("(() => { window.scrollBy({top: 40, behavior: 'instant'}); return true; })()")
            reference = page.state()
        runtime.faces = faces
        sequence = page.state()["sequence"]
        seen = page.until(lambda s: s["sequence"] > sequence and len(s["rows"]) == count)
        seen = page.until(lambda s: s["sequence"] > seen["sequence"])  # and one update more, unchanged
        moves.append((what, round(seen["top"] - reference["top"], 1)))
        assert seen["focused"] and seen["value"] == DRAFT, (page.engine, what, seen)
        assert (seen["start"], seen["end"]) == SELECTED, (page.engine, what, seen)
        assert abs(seen["log"] - log_top) <= 1, (page.engine, what, seen["log"], log_top)
        assert abs(seen["top"] - reference["top"]) <= 1, (page.engine, what, moves)
    assert seen["rows"][0] == "p-1-3"  # Recognition stayed live: the match is listed first (F2)
    page.evaluate("(() => { document.getElementById('chat-form').requestSubmit(); return true; })()")
    page.until(lambda s: s["answered"] == reference["answered"] + 1 and s["value"] == "")
    time.sleep(1.0)
    assert model.questions[asked:] == [DRAFT]  # sent exactly once
    return {"engine": page.engine, "moves_px": moves}


VIEWS = {"desktop": {"width": 1280, "height": 800, "mobile": False}, "phone": {"width": 390, "height": 844, "mobile": True}}


@pytest.mark.parametrize("view", VIEWS)
def test_the_question_box_stays_put_in_chromium(view: str, browser: Browser, served: dict[str, Any]) -> None:
    options = VIEWS[view]
    page: Page = browser.page(width=options["width"], height=options["height"], mobile=options["mobile"])
    try:
        page.navigate(served["url"])
        driven = Driven("Chromium (headless, DevTools)", page.evaluate,
                        lambda text: page.call("Input.insertText", {"text": text}))
        result = scenario(driven, served)
        print(f"F3 {view} {result}")
    finally:
        with contextlib.suppress(Exception):
            page.close()


@pytest.mark.parametrize("view", VIEWS)
def test_the_question_box_stays_put_in_webkit(view: str, served: dict[str, Any]) -> None:
    options = VIEWS[view]
    insert = ("(() => { const q = document.getElementById('chat-q'); const at = q.selectionStart;"
              " q.setRangeText(%s, at, q.selectionEnd, 'end'); q.dispatchEvent(new InputEvent('input', {bubbles: true,"
              " inputType: 'insertText', data: %s})); return true; })()")
    with webkit_page(served["url"], options["width"], options["height"]) as page:
        driven = Driven(f"WebKitGTK {page.version} (headless Weston)", page.evaluate,
                        lambda text: page.evaluate(insert % (json.dumps(text), json.dumps(text))))
        result = scenario(driven, served)
        print(f"F3 {view} {result}")


# ------------------------------------------------- beta.2 fix16: the live picture's own changes, between updates

# FOUND BY THE SUITE (the final chain on f92c8be, Python 3.12, WebKitGTK, the phone's width): after "5 tracks" the
# box was 50.3 px lower. Not an update's doing. When the live picture leaves the window it stops being asked for and
# says PAUSED, with why, and at a phone's width that label is 50 px higher than LIVE. The picture does that by
# itself, a moment after it left the window (when the request then on its way has ended and its picture is decoded),
# and nothing followed it: in a browser without scroll anchoring the question box under it moved by as much. The
# scenario above takes its reference seconds after that moment, usually; in that run the picture's change came late.
# Here the order is fixed: the places are read in the same task as the scroll that takes the picture out of the
# window, so the picture's change always comes after the reading. The same for the picture's removal when the live
# view is turned off (D99), which an update does after it has placed the regions (354 px at a phone's width).
PLACES = """(() => {
  const q = document.getElementById('chat-q'), live = document.getElementById('live');
  const slot = document.getElementById('frame');
  return {box: q.getBoundingClientRect().top, scrollY: window.scrollY, panel: live.getBoundingClientRect().height,
          slotBottom: slot.getBoundingClientRect().bottom, window: window.innerHeight,
          focused: document.activeElement === q, value: q.value, picture: live.dataset.player || null,
          shown: Boolean(slot.querySelector('figure.frame canvas.pic')),
          sequence: Number(document.documentElement.dataset.sequence || '-1')};
})()"""
WRITE = """(() => {
  const q = document.getElementById('chat-q');
  q.focus({preventScroll: true});
  q.setRangeText(%s, 0, q.value.length, 'end');
  q.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: %s}));
  return document.activeElement === q && window.scrollY === 0;
})()"""
# The scroll and the reading are ONE task: the picture learns that it left the window only after it.
BRING = ("(() => { const at = document.getElementById('chat-q').getBoundingClientRect().top;"
         " window.scrollTo({top: Math.round(window.scrollY + at - innerHeight * 0.55), behavior: 'instant'});"
         " return %s; })()" % PLACES)
# At the phone's width the panels stand one under another, so the picture is above the question box and leaves the
# window when the box is brought into it. At the desktop's they stand side by side: the picture's label does not
# move the box there (the scenario above covers that width: nothing may be scrolled for it).
PHONE = VIEWS["phone"]


def places(evaluate: Any, predicate: Any, what: str, timeout_s: float = 15.0) -> dict[str, Any]:
    deadline, seen = time.monotonic() + timeout_s, None
    while time.monotonic() < deadline:
        with contextlib.suppress(DevToolsError, AssertionError):
            seen = evaluate(PLACES)
            if predicate(seen):
                return seen
        time.sleep(0.05)
    raise AssertionError(f"never saw {what}; last seen: {seen!r}")


def writing_under_the_picture(evaluate: Any, engine: str) -> dict[str, Any]:
    """The reader writes a question and brings its box into the middle of the window; the live picture, above it,
    leaves the window by that. Returns the places as they were in the task of that scroll."""
    places(evaluate, lambda s: s["picture"] == "live" and s["shown"] and s["sequence"] >= 1, "a live picture")
    # the page's panels rise into place for a moment after it has loaded: the reader acts on a page that is at rest
    resting = None
    for _ in range(100):
        was, resting = resting, evaluate(PLACES)
        if was is not None and was["box"] == resting["box"]:
            break
        time.sleep(0.2)
    else:
        raise AssertionError((engine, "the page never came to rest", resting))
    # the box takes the keyboard where it is: the page is not moved by that, and the picture stays in the window
    assert evaluate(WRITE % (json.dumps(DRAFT), json.dumps(DRAFT))), (engine, "the page moved with the focus")
    before = evaluate(BRING)
    assert before["slotBottom"] <= 0 < before["box"] < before["window"], (engine, before)
    assert before["focused"] and before["value"] == DRAFT, (engine, before)
    return before


def kept(engine: str, what: str, before: dict[str, Any], seen: dict[str, Any], by: float) -> None:
    assert abs(seen["box"] - before["box"]) <= 1, (engine, what, f"the box moved by {seen['box'] - before['box']:+.1f} px",
                                                    f"the picture's panel changed by {by:+.1f} px", before, seen)
    assert seen["focused"] and seen["value"] == DRAFT, (engine, what, seen)


def the_picture_pauses(evaluate: Any, engine: str) -> dict[str, Any]:
    before = writing_under_the_picture(evaluate, engine)
    assert before["picture"] == "live", (engine, "the picture changed before it could know that it left the window", before)
    paused = places(evaluate, lambda s: s["picture"] == "paused", "the picture paused")
    grown = paused["panel"] - before["panel"]
    assert abs(grown) >= 1, (engine, "the picture's panel kept its height: this test would show nothing", before, paused)
    later = places(evaluate, lambda s: s["sequence"] > paused["sequence"] + 1, "two more updates")
    for seen in (paused, later):
        kept(engine, "the picture paused", before, seen, grown)
        # the page followed the panel by exactly as much (the browser's scroll anchoring, or the page's own scroll)
        assert abs((seen["scrollY"] - before["scrollY"]) - grown) <= 1, (engine, before, seen, grown)
    return {"engine": engine, "panel_px": round(grown, 1)}


def the_picture_is_removed(evaluate: Any, served: dict[str, Any], engine: str) -> dict[str, Any]:
    writing_under_the_picture(evaluate, engine)
    places(evaluate, lambda s: s["picture"] == "paused", "the picture paused")
    before = places(evaluate, lambda s: s["sequence"] >= 1, "the places")  # the pause is over: only the removal is shown
    served["camera"].preview.set_paused(True)  # D99: the live view is turned off in Features
    off = places(evaluate, lambda s: s["picture"] == "turned_off" and not s["shown"], "the picture removed")
    removed = off["panel"] - before["panel"]
    assert abs(removed) >= 1, (engine, "the panel kept its height without its picture: this test would show nothing",
                               before, off)
    later = places(evaluate, lambda s: s["sequence"] > off["sequence"] + 1, "two more updates")
    for seen in (off, later):
        kept(engine, "the picture was removed", before, seen, removed)
    return {"engine": engine, "panel_px": round(removed, 1)}


def test_the_question_box_stays_put_when_the_picture_pauses_in_webkit(served: dict[str, Any]) -> None:
    with webkit_page(served["url"], PHONE["width"], PHONE["height"]) as page:
        print(f"fix16 {the_picture_pauses(page.evaluate, f'WebKitGTK {page.version} (headless Weston)')}")


def test_the_question_box_stays_put_when_the_picture_is_removed_in_webkit(served: dict[str, Any]) -> None:
    with webkit_page(served["url"], PHONE["width"], PHONE["height"]) as page:
        print(f"fix16 {the_picture_is_removed(page.evaluate, served, f'WebKitGTK {page.version} (headless Weston)')}")


@pytest.mark.parametrize("change", ["pauses", "is removed"])
def test_the_question_box_stays_put_when_the_picture_changes_in_chromium(change: str, browser: Browser,
                                                                         served: dict[str, Any]) -> None:
    """Chromium anchors its scroll by itself. The page's own following must leave nothing to add to that (a page
    that followed the picture twice would move the box the other way)."""
    page: Page = browser.page(width=PHONE["width"], height=PHONE["height"], mobile=PHONE["mobile"])
    try:
        page.navigate(served["url"])
        engine = "Chromium (headless, DevTools)"
        result = (the_picture_pauses(page.evaluate, engine) if change == "pauses"
                  else the_picture_is_removed(page.evaluate, served, engine))
        print(f"fix16 the picture {change}: {result}")
    finally:
        with contextlib.suppress(Exception):
            page.close()
