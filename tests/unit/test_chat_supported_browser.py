"""Beta.2 fix19 in a real browser: what the real dashboard says of visual chat for each of the build's two setups.

The real runtime is assembled by its own start (``demo_runtime.assemble``) on recording devices, with a synthetic
scene profile and SYNTHETIC approval records (``tests/support/chat_setups.py``), and the real ``StatusServer``
serves its status to headless Chromium. Nothing here is an approval: no camera, no model, no enrollment of a
person, and the records are test fixtures that no maintainer decided.

What an operator sees, read from the page itself:

- setup A and setup B, each by its own record: "Visual chat · Supported" in the Ask panel, no Experimental flag
  on chat, the record and its setup under "About", and Settings -> Features saying the same;
- setup B keeps the separate experimental notice for face recognition and identity retention beside it, and
  setup A shows none of it;
- a part of the approved setup turned off while the run goes on: the page stops saying Supported, chat waits and
  the page says why, without a reload, and says Supported again once the part is back;
- before any picture has been read, with another picture size, a changed enrollment, a failing detector or a scene
  server that has gone: chat waits and the page says so;
- every row of the Features panel keeps its own name;
- no approval of the run's setup (a validation run): Experimental, and which setup's approval is pending;
- a record of another build (a stale fingerprint), a withdrawn record, or the other setup's record: chat is
  unavailable with the reason, and nothing on the page says Supported;
- after a restart the page says what the NEW run decided: Supported again with the record, and unavailable once
  the record has been withdrawn.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, Page, headless_browser, wait_until

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from chat_setups import World, frame_read, world  # noqa: E402
from status_fixtures import incident_store  # noqa: E402

from sentinel import status_page  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.status_page import (  # noqa: E402
    CHAT_FACE_STAYS,
    CHAT_NOT_IN_EFFECT,
    CHAT_SUPPORTED,
    CHAT_SUPPORTED_BEFORE,
    FEATURE_VALIDATION,
    FEATURES_SETUP_B,
    StatusServer,
)

SETUPS = [ca.SETUP_A, ca.SETUP_B]
IDS = ["setup A", "setup B"]
READ = """(() => {
  // what a reader sees of a region: the text of every node that is drawn (a claim that is no longer current is
  // kept in the page, hidden, beside what replaces it)
  const text = (selector) => {
    const root = document.querySelector(selector);
    if (!root) return null;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let out = '', node;
    while ((node = walker.nextNode())) {
      const style = getComputedStyle(node.parentElement);
      if (style.visibility !== 'hidden' && style.display !== 'none' && node.parentElement.getClientRects().length)
        out += node.textContent + ' ';
    }
    return out.replace(/\\s+/g, ' ').trim();
  };
  const row = document.querySelector('[data-region=chat-state] .row');
  return {state: text('[data-region=chat-state]'), about: document.querySelector('[data-region=chat-about]').textContent,
          features: document.querySelector('[data-region=features]').textContent,
          chat: row ? row.dataset.chatState : null,
          rows: Object.fromEntries([...document.querySelectorAll('[data-region=features] li.feature')].map(
              (li) => [li.dataset.key.slice(2), li.querySelector('.fname').textContent])),
          ask_disabled: (document.getElementById('chat-ask') || {disabled: null}).disabled};
})()"""


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with headless_browser() as connection:
        yield connection


class Site:
    """One setup's synthetic world, and the real page server on whichever run was assembled last."""

    def __init__(self, tmp_path: Path, accepted_scene: Any, setup: ca.ChatProfile) -> None:
        self.world: World = world(tmp_path, accepted_scene, setup)
        self.tmp, self.server, self.assembly = tmp_path, None, None
        incident_store(tmp_path / "sentinel.db", count=1)

    def start(self, name: str, **run: Any) -> str:
        """Assemble a run (a restart, when one was served before) and serve its own status."""
        self.stop()
        self.assembly, _, _ = self.world.run(name, **run)
        runtime = self.assembly.runtime

        def snapshot() -> dict[str, Any]:  # as the runtime's own loop keeps it: rebuilt, then read
            runtime._refresh_status(force=True)
            return runtime.snapshot()

        self.server = StatusServer(0, snapshot, self.tmp / "sentinel.db", chat=lambda: runtime.chat)
        self.server.start()
        return f"http://127.0.0.1:{self.server.address[1]}/dashboard"

    @property
    def runtime(self) -> Any:
        return self.assembly.runtime

    def stop(self) -> None:
        if self.server is not None:
            assert self.server.stop(3.0)
            self.server = None

    def close(self) -> None:
        self.stop()
        self.world.close()


@pytest.fixture
def sites(tmp_path: Path, accepted_scene, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(status_page, "REFRESH_S", 1)
    made: list[Site] = []

    def of(setup: ca.ChatProfile) -> Site:
        folder = tmp_path / f"{setup.key}-{len(made)}"
        folder.mkdir()
        made.append(Site(folder, accepted_scene, setup))
        return made[-1]

    yield of
    for site in made:
        site.close()


def opened(browser: Browser, url: str) -> Page:
    page = browser.page(width=1440, height=900)
    page.navigate(url)
    assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 15.0), "the page did not load"
    assert wait_until(lambda: page.evaluate("!!document.querySelector('[data-region=chat-state] .row')"), 10.0)
    return page


def seen(page: Page) -> dict[str, Any]:
    return page.evaluate(READ)


def shows(page: Page, predicate: Any, what: str) -> dict[str, Any]:
    """The page as it is once ``predicate`` holds of it: by its own refresh, never by a reload."""
    assert wait_until(lambda: predicate(seen(page)), 12.0), (what, seen(page))
    return seen(page)


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_each_setup_s_own_record_shows_visual_chat_supported_and_setup_b_keeps_its_face_notice(
        browser: Browser, sites, setup: ca.ChatProfile) -> None:
    site = sites(setup)
    w = site.world
    page = opened(browser, site.start("supported", records={w.rid: w.covering}))
    try:
        said = shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported is not shown")
        assert said["chat"] == "available" and "Available" in said["state"]
        assert "Experimental" not in said["state"] and CHAT_NOT_IN_EFFECT not in said["state"]
        assert said["ask_disabled"] is not None  # the real Ask form is there
        assert w.rid in said["about"] and f"approves setup {setup.letter} (" in said["about"]
        assert FEATURE_VALIDATION["qualified"] in said["features"]
        # each row is titled with the feature's own name, never with a validation word
        assert said["rows"] == {name: info[0] for name, info in status_page.FEATURE_INFO.items()}
        if setup.face is None:
            assert CHAT_FACE_STAYS not in said["about"] and FEATURES_SETUP_B not in said["features"]
        else:  # only chat is approved: recognition and retention keep their experimental notice
            assert CHAT_FACE_STAYS in said["about"] and FEATURES_SETUP_B in said["features"]
            assert "experimental" in said["features"].lower()
        for claim in ("face recognition is supported", "Face recognition · Supported"):
            assert claim not in said["state"] + said["about"] + said["features"]
    finally:
        page.close()


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_a_part_turned_off_withdraws_the_label_and_turning_it_on_brings_it_back_without_a_reload(
        browser: Browser, sites, setup: ca.ChatProfile) -> None:
    site = sites(setup)
    w = site.world
    page = opened(browser, site.start("toggles", records={w.rid: w.covering}))
    runtime = None
    try:
        runtime = site.runtime
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported is not shown")
        runtime._core.set_scene_analysis(False)  # scene analysis turned off (the loop's own switch)
        said = shows(page, lambda s: CHAT_NOT_IN_EFFECT in (s["state"] or ""), "the page still says Supported")
        assert CHAT_SUPPORTED not in said["state"] and FEATURE_VALIDATION["not_in_effect"] in said["features"]
        assert said["chat"] == "paused" and "scene analysis is turned off" in said["state"]
        runtime._core.set_scene_analysis(True)
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported did not come back")
        if setup.face is not None:
            runtime._face_on = False  # face recognition turned off in Features
            runtime._core.set_face_recognition(runtime._face_capability())
            said = shows(page, lambda s: CHAT_NOT_IN_EFFECT in (s["state"] or ""), "the page still says Supported")
            assert CHAT_SUPPORTED not in said["state"] and said["chat"] == "paused"  # chat waits: not the setup now
            assert "face recognition is turned off, so this is not the whole approved setup" in said["state"]
            runtime._face_on = True
            runtime._core.set_face_recognition(runtime._face_capability())
            shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported did not come back")
    finally:
        page.close()


def test_another_picture_or_a_changed_enrollment_makes_chat_wait_and_the_page_says_so(browser: Browser, sites) -> None:
    """What ends by itself comes back without a reload; what cannot end within a run (a scene model that stopped,
    a changed enrollment) is said as closed until Sentinel is started again, and the next start decides anew.
    (The third review: this journey mended the scene server and the enrollment by hand and waited for Supported
    to return, which no run on a device does.)"""
    site = sites(ca.SETUP_B)
    w = site.world
    closed = "closed until Sentinel is started again"
    page = opened(browser, site.start("held", records={w.rid: w.covering}, seen=False))
    try:
        runtime = site.runtime
        # before any picture has been read (a camera that has not connected yet): approved, and not shown in effect
        said = shows(page, lambda s: s["chat"] == "paused", "chat does not wait before the first picture")
        assert CHAT_SUPPORTED not in said["state"] + said["about"] and CHAT_NOT_IN_EFFECT in said["state"]
        assert "no picture of the camera has been read yet" in said["state"]
        frame_read(runtime, w.covering.stream_size)  # the measured picture, and the detector answered for it
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported is not shown")
        # the detector fails on a frame: questions about the picture wait; it answers again: Supported is back
        frame_read(runtime, w.covering.stream_size, detector_problem="detector_failed (RuntimeError)")
        said = shows(page, lambda s: s["chat"] == "paused", "chat does not wait")
        assert CHAT_SUPPORTED not in said["state"] and "the detector is not running" in said["state"]
        assert "picture questions wait" in said["state"] and closed not in said["state"]
        frame_read(runtime, w.covering.stream_size)
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported did not come back")
        frame_read(runtime, (1920, 1080))  # the camera now delivers another picture than the measured one
        said = shows(page, lambda s: s["chat"] == "paused", "chat does not wait")
        assert CHAT_SUPPORTED not in said["state"] and CHAT_NOT_IN_EFFECT in said["state"]
        assert "picture is not the size this setup was approved with" in said["state"]
        frame_read(runtime, w.covering.stream_size)
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported did not come back")
        # the scene server has gone (the out-of-memory killer): nothing restarts it in this run
        runtime._scene.server.status().state.value = "exited"
        said = shows(page, lambda s: s["chat"] == "paused", "chat does not wait")
        assert CHAT_SUPPORTED not in said["state"] and "the scene model is not running" in said["state"]
        assert closed in said["state"] and "picture questions wait" not in said["state"]
    finally:
        page.close()
    # the next start decides anew: Supported again; then a second enrollment while that run goes on
    page = opened(browser, site.start("held-again", records={w.rid: w.covering}))
    try:
        runtime = site.runtime
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "the next start does not say Supported")
        runtime._face.identities = 2
        said = shows(page, lambda s: s["chat"] == "paused", "chat does not wait")
        assert CHAT_SUPPORTED not in said["state"] and CHAT_NOT_IN_EFFECT in said["state"] and closed in said["state"]
        runtime._face.identities = 1  # removed again: still not the gallery this run was approved and started with
        for _ in range(3):  # three of the page's own refreshes later it says the same
            page.evaluate("new Promise((done) => setTimeout(done, 1100))")
            said = page.evaluate(READ)
            assert said["chat"] == "paused" and closed in said["state"] and CHAT_SUPPORTED not in said["state"]
    finally:
        page.close()
    page = opened(browser, site.start("held-once-more", records={w.rid: w.covering}))
    try:
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "the next start does not say Supported")
    finally:
        page.close()


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_without_an_approval_the_validation_run_is_experimental_and_names_the_pending_setup(
        browser: Browser, sites, setup: ca.ChatProfile) -> None:
    site = sites(setup)
    page = opened(browser, site.start("validation", validation=True))  # no record at all: as this build stands
    try:
        said = shows(page, lambda s: s["chat"] == "available", "the validation run's chat is not shown")
        everything = said["state"] + said["about"] + said["features"]
        assert CHAT_SUPPORTED not in everything and "Experimental" in said["state"]
        assert f"setup {setup.letter}" in said["state"] + said["about"] and "pending" in said["state"] + said["about"]
    finally:
        page.close()


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
@pytest.mark.parametrize("case", ["another build", "withdrawn", "the other setup"])
def test_a_stale_withdrawn_or_other_setup_s_record_shows_no_support_and_says_why(
        browser: Browser, sites, setup: ca.ChatProfile, case: str) -> None:
    site = sites(setup)
    w = site.world
    if case == "another build":  # a stale fingerprint: the record names the build before a runtime file changed
        records = {w.rid: w.record(code_identity="3cfc98a43fc201b503139434d8105944206733df29f43418474becb01b12e65f")}
    elif case == "withdrawn":
        records = {w.rid: w.record(status=ca.QualificationStatus.WITHDRAWN)}
    else:  # a sound record of the other setup, for this very build
        other = sites(ca.SETUP_B if setup is ca.SETUP_A else ca.SETUP_A).world
        records = {other.rid: other.covering}
    page = opened(browser, site.start("uncovered", records=records))
    try:
        said = shows(page, lambda s: s["chat"] == "unavailable", "chat is not shown as unavailable")
        everything = said["state"] + said["about"] + said["features"]
        assert CHAT_SUPPORTED not in everything and "Supported" not in said["state"]
        assert "not admitted" in said["state"]
        if case == "the other setup":
            assert f"no qualification record of this build covers setup {setup.letter}" in said["state"] \
                or f"setup {setup.letter}" in said["state"]
    finally:
        page.close()


def test_after_a_restart_the_page_says_what_the_new_run_decided(browser: Browser, sites) -> None:
    site = sites(ca.SETUP_A)
    w = site.world
    page = opened(browser, site.start("first", records={w.rid: w.covering}))
    try:
        shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported is not shown")
        # the run stops: a page that is no longer current claims nothing of now, only what was last reported
        site.stop()
        assert wait_until(lambda: CHAT_SUPPORTED_BEFORE in (seen(page)["state"] or ""), status_page.PAGE_CURRENT_S + 8.0), \
            seen(page)
        assert CHAT_SUPPORTED not in seen(page)["state"]
    finally:
        page.close()
    # the run is stopped and started again with the same registry: decided anew, and supported again
    page = opened(browser, site.start("second", records={w.rid: w.covering}))
    try:
        said = shows(page, lambda s: CHAT_SUPPORTED in (s["state"] or ""), "Supported is not shown after the restart")
        assert w.rid in said["about"]
    finally:
        page.close()
    # the record is withdrawn (a build that carries it as WITHDRAWN): the next start admits nothing
    page = opened(browser, site.start("third", records={w.rid: w.record(status=ca.QualificationStatus.WITHDRAWN)}))
    try:
        said = shows(page, lambda s: s["chat"] == "unavailable", "chat is not shown as unavailable")
        assert CHAT_SUPPORTED not in said["state"] + said["about"] + said["features"]
    finally:
        page.close()
