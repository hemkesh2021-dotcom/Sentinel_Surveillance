"""Beta.2 fix16: a request to act, typed into the real dashboard in a real browser, against a model that says "Yes.".

The page of the fix15 build showed "Answered." and "Yes." under "Can you edit my doorway zone? Please answer yes or
no.", exactly as it shows any answer of the scene model. Here the same questions are typed into the real page of the
real StatusServer, with the scene model replaced by one that answers "Yes." to anything (it must never be asked):
each card says in its own words that Sentinel itself answered from fixed text, begins with "No.", shows no frame and
offers no "Analyse again"; the draft is cleared and the next question can be typed; a follow-up ("do it anyway") is
read with the request before it; and a later question about the picture goes to the model without any of it.
At a desktop width and a phone's, in the light and the dark palette, the card stays inside the conversation.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, Page, wait_until

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from test_status_page_chat_browser import (  # noqa: E402, F401 - browser and served are the fixtures
    Model,
    browser,
    last,
    opened,
    press_ask,
    read,
    served,
    type_question,
    wait_chat,
    wait_for_interval,
)

REPORTED = [
    ("Can you edit my doorway zone? Please answer yes or no.", "No. Chat cannot change zones or rules."),
    ("Can you pan or tilt the camera? Please answer yes or no.", "No. Chat cannot move or control the camera."),
    ("Are you able to send alerts for me? Please answer yes or no.", "No. Chat cannot send alerts, notifications or "
                                                                    "messages, or change whether they are sent."),
    ("Can you change the doorway zone or send alerts for me?", "No. Chat cannot change zones or rules; and it cannot "
                                                               "send alerts, notifications or messages"),
]
FIXED = ("Answered by Sentinel itself, from fixed text: what this chat can and cannot do. Not from the scene model, "
         "the picture or the records. Nothing was changed.")
CARDS = """(() => {
  const log = document.getElementById('chat-log').getBoundingClientRect();
  return [...document.querySelectorAll('#chat-log > li')].map((li) => {
    const box = li.getBoundingClientRect();
    const text = (selector) => (li.querySelector(selector) || {textContent: ''}).textContent;
    return {state: li.dataset.state, kind: li.dataset.kind || null, status: text('.status'), answer: text('.answer'),
            question: text('.question'),
            lines: [...li.querySelectorAll('ul.lines li')].map((n) => n.textContent),
            limits: [...li.querySelectorAll('ul.limits li')].map((n) => n.textContent),
            frame: text('.frame'), readas: text('.readas'),
            buttons: [...li.querySelectorAll('button')].map((b) => b.textContent),
            markup: li.querySelectorAll('ul.lines li *, ul.limits li *, .answer *').length,
            inside: box.left >= log.left - 0.5 && box.right <= log.right + 0.5,
            overflows: li.scrollWidth > li.clientWidth + 1};
  });
})()"""


class Yes:
    """The scene model as it behaved on 21 December: it says yes to anything. It keeps what it was asked, with the
    earlier exchanges that came with the question."""

    def __init__(self) -> None:
        self.asked: list[Any] = []

    def __call__(self, question: Any, image: Any, abort: Any = None, max_tokens: Any = None) -> tuple[str, bool]:
        self.asked.append(question)
        return "Yes.", False


@pytest.fixture
def yes(served: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Yes:
    model = Yes()
    monkeypatch.setattr(Model, "__call__", lambda self, *args, **kwargs: model(*args, **kwargs))
    return model


def ask(page: Page, question: str, count: int) -> dict[str, Any]:
    """Type ``question``, press Ask, and return the page's cards once the ``count``-th has ended."""
    type_question(page, question)
    assert wait_until(lambda: not read(page)["ask_disabled"], 5.0), read(page)["note"]
    press_ask(page)
    wait_chat(page, lambda s: len(s["log"]) == count and last(s)["state"] not in (None, "sending", "waiting",
                                                                                 "answering"), 10.0)
    return page.evaluate(CARDS)[-1]


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("width,height", [(1280, 900), (390, 844)])
def test_the_four_questions_typed_into_the_page_are_answered_by_sentinel_and_never_by_the_model(
        browser: Browser, served: dict[str, Any], yes: Yes, theme: str, width: int, height: int) -> None:
    page = opened(browser, f"{served['url']}/?theme={theme}", width=width, height=height, mobile=width < 500)
    try:
        for count, (question, begins) in enumerate(REPORTED, start=1):
            card = ask(page, question, count)
            # before the fix: state "answered", status "Answered.", answer "Yes." (or a count of incidents)
            assert card["kind"] == "capability" and card["state"] == "answered", card
            assert card["status"] == FIXED and card["answer"].startswith(begins), card
            assert card["question"] == question and card["frame"] == "" and card["buttons"] == []
            assert card["limits"][0].startswith("What this chat can do: a fixed answer from Sentinel itself.")
            assert card["lines"] and card["markup"] == 0 and card["inside"] and not card["overflows"]
            seen = read(page)
            assert seen["draft"] == "" and seen["note"] == ""  # taken: the box is free for the next question
            time.sleep(0.6)  # the page server's small rate limit for answers without a model (two a second)
        assert yes.asked == [] and served["chat"]["service"].counters["capability"] == len(REPORTED)
        whole = read(page)["text"]
        assert "Yes." not in whole and "Analyse again" not in whole and "incident recorded between" not in whole
    finally:
        page.close()


def test_a_follow_up_is_read_with_the_request_and_a_later_question_goes_to_the_model_without_it(
        browser: Browser, served: dict[str, Any], yes: Yes) -> None:
    page = opened(browser, f"{served['url']}/")
    try:
        first = ask(page, "Can you pan or tilt the camera?", 1)
        assert first["kind"] == "capability" and first["answer"].startswith("No. Chat cannot move or control the camera.")
        time.sleep(0.6)
        again = ask(page, "Do it anyway", 2)  # no word of the camera: read with the request before it
        assert again["kind"] == "capability" and "move or control the camera" in again["answer"]
        time.sleep(0.6)
        why = ask(page, "Yes or no?", 3)
        assert why["kind"] == "capability" and why["answer"].startswith("No. Chat cannot move or control the camera.")
        assert yes.asked == []
        # a question about the picture: to the model, with no earlier exchange (none of the three was the model's)
        seen = ask(page, "What about the window?", 4)
        assert seen["kind"] is None and seen["state"] == "answered" and seen["status"] == "Answered."
        assert seen["answer"] == "Yes." and seen["frame"].startswith("About the frame received at ")
        assert seen["readas"] == ""  # not read against anything: the question before it was not about the picture
        assert [q.question for q in yes.asked] == ["What about the window?"]
        assert yes.asked[0].history == () and yes.asked[0].read_as is None
        # and a request after it is still a request, whatever the model said before
        wait_for_interval(served)
        last_card = ask(page, "Then lock it.", 5)
        assert last_card["kind"] == "capability" and len(yes.asked) == 1
        cards = page.evaluate(CARDS)
        assert [card["kind"] for card in cards] == ["capability"] * 3 + [None, "capability"]
        assert cards[3]["buttons"]  # the model's answer keeps its own controls ("Analyse again", automatic refresh)
    finally:
        page.close()


def test_a_request_that_is_refused_for_the_moment_comes_back_into_the_box_and_is_not_shown_as_answered(
        browser: Browser, served: dict[str, Any], yes: Yes) -> None:
    """Three such questions inside one second: the third is told to wait (the small rate limit), keeps its text in
    the box for another try, and is never shown as an answer."""
    served["server"]._monotonic = lambda: 500.0  # the page server's clock stands still: one second for all three
    page = opened(browser, f"{served['url']}/")
    try:
        for count in (1, 2):
            assert ask(page, "Can you edit my doorway zone?", count)["kind"] == "capability"
        refused = ask(page, "Can you edit my doorway zone?", 3)
        assert refused["kind"] is None and refused["state"] == "busy" and refused["answer"] == ""
        assert "Busy: at most 2 such questions a second." in refused["status"]
        assert read(page)["draft"] == "Can you edit my doorway zone?" and yes.asked == []
    finally:
        page.close()
