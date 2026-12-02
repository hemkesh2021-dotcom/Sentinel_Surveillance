"""Beta.2 S3, the editor, in a real browser: a tester draws a zone on the live picture, adjusts its corners, names
it, sees the device's own verdict for the draft, saves it for the next launch, edits it and disables it.

A real pointer draws and drags (mouse events at the picture's own box, a 4:3 picture with bars beside it), the
keyboard moves corners, and every verdict shown for the draft is compared with the zone rule's own functions on the
corners the page shows. What is saved is read back by the launch's own reader. The run's zones never change: the
page says which zones are active now and that the saved ones take effect at the next launch.

No camera and no model: the person's box is the test's (tests/support/zone_scene.py); the saved file is in a
temporary folder.
"""

from __future__ import annotations

import json
import stat
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, Page, headless_browser, wait_until
from status_fixtures import Camera, Runtime
from zone_scene import PICTURE_4X3, Tracked, box_at

from sentinel import status_page
from sentinel.config import load_config, load_with_zones, save_zones, zones_digest
from sentinel.contracts import TrackStatus
from sentinel.features import FEATURES, FeatureControls
from sentinel.media.clock import FakeClock
from sentinel.rules.geometry import Anchor, anchor_point, contains
from sentinel.status_page import StatusServer, ZoneStore, new_control_key
from sentinel.storage.database import Database

YAML = """config_version: 1
camera: {id: cam-1}
zones:
  - {zone_id: Yard, rule: dwell, polygon: [[0.05, 0.1], [0.4, 0.1], [0.3333333, 0.5]], min_duration_s: 2.5,
     severity: critical, anchor: center}
"""
PERSON = box_at(0.70, 0.60)  # feet at (0.70, 0.60)
FOOT = anchor_point(PERSON, Anchor.BOTTOM_CENTER)
EDITOR = """(() => {
  const $ = (id) => document.getElementById(id);
  const rect = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  const pic = document.querySelector('#frame figure.frame .pic');
  const layer = document.querySelector('#frame svg.zone-marks');
  const handles = document.querySelector('#frame .zone-handles');
  const lines = [...document.querySelectorAll('#zone-readout span')].map((s) => s.textContent);
  const source = $('zone-draft-source');
  return {
    open: !$('zone-editor').hidden, opener: {disabled: $('zones-edit').disabled, expanded: $('zones-edit').getAttribute('aria-expanded')},
    zonesToggle: {disabled: $('zones-toggle').disabled, pressed: $('zones-toggle').getAttribute('aria-pressed')},
    note: $('zone-editor-note').textContent, count: $('zone-count').textContent,
    list: [...document.querySelectorAll('#zone-pick-list label')].map((l) => [l.querySelector('input').checked, l.innerText.replace(/\\s+/g, ' ').trim()]),
    fields: !$('zone-fields').hidden, name: $('zone-name').value, nameInvalid: $('zone-name').getAttribute('aria-invalid'),
    enabled: $('zone-enabled').checked,
    corners: [...document.querySelectorAll('#zone-corner-list .zone-corner-row')].map((row) => [...row.querySelectorAll('input')].map((i) => Number(i.value))),
    undo: [$('zone-undo').hidden, $('zone-undo').disabled], remove: $('zone-remove').hidden,
    unlock: $('zone-unlock').hidden, reload: $('zone-reload').hidden, discard: $('zone-discard').hidden,
    drawing: $('zone-draw').getAttribute('aria-pressed'),
    said: lines[0] || '', source: lines[1] || '',
    pic: pic ? rect(pic) : null, size: pic && pic.tagName === 'CANVAS' ? [pic.width, pic.height] : null,
    box: handles ? rect(handles) : null, handlesLast: handles ? handles.nextElementSibling === null : null,
    handles: handles ? [...handles.querySelectorAll('button.zone-handle')].map((b) => { const r = b.getBoundingClientRect();
      return {label: b.getAttribute('aria-label'), at: [r.left + r.width / 2, r.top + r.height / 2], size: [r.width, r.height]}; }) : [],
    shapes: layer ? [...layer.querySelectorAll('polygon.zone-shape')].map((s) => ({zone: s.dataset.zone, draft: s.classList.contains('zone-draft'),
      selected: s.classList.contains('selected'), enabled: s.dataset.enabled})) : [],
    labels: layer ? [...layer.querySelectorAll('text.zone-label')].map((t) => t.textContent) : [],
    feet: layer ? [...layer.querySelectorAll('g.zone-foot')].map((m) => ({state: m.dataset.state, 'in': m.dataset.in, out: m.dataset.out,
      x: Number(m.dataset.x), y: Number(m.dataset.y)})) : [],
    draftNumber: layer ? layer.dataset.draft : '', marksFrame: layer ? layer.dataset.marks : '',
    frame: pic && pic.closest('figure') ? (pic.closest('figure').dataset.frameShown || '') : '',
    invalid: [...document.querySelectorAll('#zone-corner-list input[aria-invalid]')].length,
    onBody: document.activeElement === document.body, guarded: (() => { const ev = new Event('beforeunload', {cancelable: true});
      window.dispatchEvent(ev); return ev.defaultPrevented; })(),
    focus: document.activeElement ? (document.activeElement.id || document.activeElement.className) : '',
    pageEditor: source ? source.dataset.editor : null, pageBase: source ? source.dataset.base : null,
    next: document.querySelector('[data-region=zones-next]').innerText.replace(/\\s+/g, ' ').trim(),
    active: document.querySelector('[data-region=zones]').innerText.replace(/\\s+/g, ' ').trim(),
    activeRows: [...document.querySelectorAll('[data-region=zones] li.zone')].map((li) => li.dataset.zone),
  };
})()"""


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with headless_browser() as connection:
        yield connection


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    monkeypatch.setattr(status_page, "REFRESH_S", 1)
    Database.open(tmp_path / "sentinel.db").close()
    folder = tmp_path / "config"
    folder.mkdir(mode=0o700)
    path = folder / "live.yaml"
    path.write_text(YAML)
    running = load_with_zones(path).config
    camera = Camera(picture=PICTURE_4X3, size=(640, 480))
    tracked = Tracked(running, camera)
    tracked.place({1: (PERSON, TrackStatus.CONFIRMED)})
    stop = threading.Event()

    def frames() -> None:
        while not stop.wait(0.1):
            camera.frame(0.1)

    threading.Thread(target=frames, name="fake-camera", daemon=True).start()
    controls = FeatureControls(FakeClock(), {name: True for name in FEATURES})
    key = new_control_key()
    server = StatusServer(0, Runtime(controls=controls).snapshot, tmp_path / "sentinel.db", preview=lambda: camera.preview,
                          zones=lambda: tracked, zone_store=ZoneStore(path, running.zones))
    server.enable_controls(lambda: controls, key)
    server.start()
    try:
        yield {"url": f"http://127.0.0.1:{server.address[1]}/dashboard", "path": path, "saved": folder / "live.zones.json",
               "key": key, "running": running, "yaml": path.read_bytes()}
    finally:
        stop.set()
        assert server.stop(3.0)
        camera.preview.close(2.0)


def opened(browser: Browser, url: str, width: int = 1280, height: int = 900) -> Page:
    page = browser.page(width=width, height=height)
    page.navigate(url)
    assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 30.0), "the page did not load"
    assert wait_until(lambda: page.evaluate(
        "!!document.querySelector('#frame canvas.pic[data-drawn]') && "
        "document.getElementById('player-state').innerText.trim() === 'LIVE'"), 30.0), "no live picture"
    assert wait_until(lambda: not page.evaluate("document.documentElement.classList.contains('enter')"), 3.0)
    return page


def editor(page: Page) -> dict[str, Any]:
    return page.evaluate(EDITOR)


def press(page: Page, selector: str) -> None:
    """Press a control as a tester can: it must be on the page, shown and enabled."""
    assert page.evaluate(f"(() => {{ const e = document.querySelector({selector!r}); const r = e.getBoundingClientRect();"
                         "return e.checkVisibility({checkVisibilityCSS: true}) && !e.disabled && r.width > 0 && r.height > 0; })()"), selector
    page.evaluate(f"document.querySelector({selector!r}).click()")


def until(page: Page, check: Any, seconds: float = 8.0) -> dict[str, Any]:
    """Wait until the editor's state satisfies ``check``; returns the very state that did."""
    seen: list[dict[str, Any]] = []

    def passed() -> bool:
        seen.append(editor(page))
        del seen[:-1]
        return bool(check(seen[-1]))

    if not wait_until(passed, seconds):
        raise AssertionError({key: seen[-1][key] for key in ("note", "said", "source", "list", "name", "corners", "feet",
                                                            "draftNumber", "focus", "next")})
    return seen[-1]


def box_of(shown: dict[str, Any]) -> tuple[float, float, float, float]:
    """The picture's own box in the window (object-fit: contain), in one reading of the page."""
    left, top, width, height = shown["pic"]
    wide, high = shown["size"]
    scale = min(width / wide, height / high)
    return left + (width - wide * scale) / 2, top + (height - high * scale) / 2, wide * scale, high * scale


def picture_box(page: Page) -> tuple[float, float, float, float]:
    """The picture's own box, after bringing it into view: in the middle of the window, clear of the page's bar at
    its top."""
    page.evaluate("document.querySelector('#frame').scrollIntoView({block: 'center', behavior: 'instant'})")
    time.sleep(0.3)
    return box_of(editor(page))


def look(page: Page) -> None:
    """Back to the picture, as a tester looks up from the fields: pictures are asked for only while it is in view."""
    page.evaluate("document.querySelector('#frame').scrollIntoView({block: 'center', behavior: 'instant'})")


def mouse(page: Page, kind: str, x: float, y: float, *, down: bool = False) -> None:
    page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left" if kind != "mouseMoved" or down else "none",
                                           "buttons": 1 if down else 0, "clickCount": 1 if kind != "mouseMoved" else 0})


def drag(page: Page, start: tuple[float, float], end: tuple[float, float]) -> tuple[list[float], list[float]]:
    """A real pointer drag between two places given in fractions of the picture. Returns them as the page reads a
    pointer: fractions of the picture's own box, kept to four decimals."""
    left, top, width, height = picture_box(page)
    (x0, y0), (x1, y1) = [(left + fx * width, top + fy * height) for fx, fy in (start, end)]
    mouse(page, "mouseMoved", x0, y0)
    mouse(page, "mousePressed", x0, y0, down=True)
    for step in (0.25, 0.5, 0.75, 1.0):
        mouse(page, "mouseMoved", x0 + (x1 - x0) * step, y0 + (y1 - y0) * step, down=True)
    mouse(page, "mouseReleased", x1, y1)
    return ([round((x0 - left) / width, 4), round((y0 - top) / height, 4)],
            [round((x1 - left) / width, 4), round((y1 - top) / height, 4)])


def unlock(page: Page, key: str) -> None:
    assert wait_until(lambda: page.evaluate("!!document.getElementById('controls-unlock')"), 5.0)
    page.evaluate(f"document.getElementById('control-key').value = {key!r}")
    page.evaluate("document.getElementById('controls-unlock').requestSubmit()")
    assert wait_until(lambda: page.evaluate("!document.getElementById('controls-unlocked').hidden"), 8.0)


def rule_says(corners: list[list[float]], anchor: Anchor = Anchor.BOTTOM_CENTER) -> bool:
    """The zone rule's own verdict for the test's person and a polygon: its tested point, its containment test."""
    return contains([tuple(corner) for corner in corners], anchor_point(PERSON, anchor))


CENTRE = anchor_point(PERSON, Anchor.CENTER)


def previewed(shown: dict[str, Any], zone: str, inside: bool, point: tuple[float, float] = FOOT) -> bool:
    """The page shows the device's verdict for the present draft: in words and on the picture (at the point that
    zone's rule tests: the person's foot point, or the box's centre for a zone that tests the centre), for ``zone``."""
    words = f"would be {'IN' if inside else 'OUT of'} {zone}"
    foot = [mark for mark in shown["feet"] if (mark["x"], mark["y"]) == point]
    return (shown["said"].startswith(("PREVIEW of the draft (not saved, not active; this run's own zones still decide alerts): ",
                                      "PREVIEW of the zones saved for the next launch (not active; this run's own zones still "
                                      "decide alerts): "))
            and words in shown["said"] and len(foot) == 1
            and (zone in foot[0]["in"].split()) is inside and (zone in foot[0]["out"].split()) is not inside)


def test_a_tester_draws_a_zone_adjusts_names_previews_and_saves_it_for_the_next_launch(
        browser: Browser, site: dict[str, Any]) -> None:
    page = opened(browser, site["url"])
    try:
        first = until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        assert first["open"] is False and first["activeRows"] == ["Yard"]
        assert "Next launch: the same zones as now." in first["next"]
        press(page, "#zones-edit")
        opened_ = until(page, lambda s: s["open"] and s["shapes"])
        assert opened_["opener"]["expanded"] == "true" and opened_["zonesToggle"] == {"disabled": True, "pressed": "true"}
        assert opened_["list"] == [[True, "Yard as saved, enabled"]] and opened_["name"] == "Yard" and opened_["count"] == "1 of 16 zones"
        assert opened_["shapes"] == [{"zone": "Yard", "draft": True, "selected": True, "enabled": "1"}]
        assert opened_["labels"] == ["Yard (draft)"] and opened_["corners"] == [[0.05, 0.1], [0.4, 0.1], [0.3333333, 0.5]]
        assert len(opened_["handles"]) == 3 and opened_["handlesLast"] is True and opened_["focus"] == "h-zone-editor"
        assert all(handle["size"] == [44, 44] for handle in opened_["handles"])
        assert rule_says(opened_["corners"], Anchor.CENTER) is False  # Yard tests the box's centre: outside it
        unedited = until(page, lambda s: previewed(s, "Yard", False, CENTRE))
        assert unedited["said"].startswith("PREVIEW of the zones saved for the next launch (not active; ")  # nothing changed yet
        # Zones was never pressed: with the page's updates held, each new picture still brings and shows its own marks
        page.call("Fetch.enable", {"patterns": [{"urlPattern": "*/status.json*"}]})
        frames = set()
        for _ in range(8):
            shown = editor(page)
            assert shown["marksFrame"] == shown["frame"] != "", shown["marksFrame"]
            frames.add(shown["frame"])
            time.sleep(0.2)
        assert len(frames) >= 3, frames
        # a press of another mouse button draws nothing, and a pointer moving with no button held drags nothing
        press(page, "#zone-draw")
        until(page, lambda s: s["drawing"] == "true")
        left, top, width, height = picture_box(page)
        at = (left + 0.2 * width, top + 0.2 * height)
        page.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": at[0], "y": at[1], "button": "right", "buttons": 2, "clickCount": 1})
        page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": at[0] + 80, "y": at[1] + 80, "button": "none", "buttons": 0})
        page.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": at[0] + 80, "y": at[1] + 80, "button": "right", "buttons": 0, "clickCount": 1})
        time.sleep(0.3)
        still = editor(page)
        assert still["list"] == [[True, "Yard as saved, enabled"]] and still["drawing"] == "true" and still["count"] == "1 of 16 zones"
        press(page, "#zone-draw")
        until(page, lambda s: s["drawing"] == "false")
        page.call("Fetch.disable", {})
        # draw: press Draw a zone, then drag across the doorway on the picture
        press(page, "#zone-draw")
        assert until(page, lambda s: s["drawing"] == "true")["handles"] == []  # the whole picture takes the pointer now
        start, end = drag(page, (0.55, 0.25), (0.85, 0.95))
        drawn = until(page, lambda s: len(s["list"]) == 2 and s["drawing"] == "false" and len(s["handles"]) == 4)
        assert drawn["corners"] == [start, [end[0], start[1]], end, [start[0], end[1]]]  # a box, as the pointer went
        assert abs(start[0] - 0.55) < 0.002 and abs(end[1] - 0.95) < 0.002
        assert drawn["name"] == "zone-1" and drawn["focus"] == "zone-name" and drawn["remove"] is False and drawn["undo"][0] is True
        assert drawn["list"] == [[False, "Yard as saved, enabled"], [True, "zone-1 new, not saved, enabled"]]
        assert drawn["note"].startswith("A zone was drawn.") and drawn["count"] == "2 of 16 zones"
        placed = editor(page)  # one reading: the picture's box and the handles as they are at the same moment
        left, top, width, height = box_of(placed)
        assert len(placed["handles"]) == 4
        for handle, (x, y) in zip(placed["handles"], drawn["corners"]):  # each corner's handle on its corner
            assert abs(handle["at"][0] - (left + x * width)) < 0.6 and abs(handle["at"][1] - (top + y * height)) < 0.6
        assert placed["handles"][2]["label"] == f"zone-1 corner 3 of 4, x {end[0]}, y {end[1]}"
        # name it (the name field is selected: typing replaces it); a name the device would refuse is said at once
        page.call("Input.insertText", {"text": "front door"})
        bad = until(page, lambda s: s["name"] == "front door")
        assert bad["nameInvalid"] == "true" and bad["note"].startswith("A zone's name is 1 to 32 letters")
        page.evaluate("document.getElementById('zone-name').select()")
        page.call("Input.insertText", {"text": "Doorway"})
        named = until(page, lambda s: s["name"] == "Doorway" and s["nameInvalid"] is None)
        assert named["labels"] == ["Yard (draft)", "Doorway (draft)"] and named["list"][1] == [True, "Doorway new, not saved, enabled"]
        # preview: the device's verdict for this very draft, the rule's own
        assert rule_says(named["corners"]) is True
        look(page)
        seen = until(page, lambda s: previewed(s, "Doorway", True))
        assert seen["draftNumber"] != "" and "would be OUT of Yard" in seen["said"] and seen["guarded"] is True
        assert seen["said"].startswith("PREVIEW of the draft (not saved, not active; ")
        # a number that is no fraction is refused and marked; once the field shows the draft's value again, it is not
        page.evaluate("(() => { const i = document.querySelector('#zone-corner-list input[data-corner=\"1\"][data-axis=\"0\"]');"
                      "i.focus(); i.value = '2'; i.dispatchEvent(new Event('change', {bubbles: true})); i.blur(); })()")
        marked = until(page, lambda s: s["invalid"] == 1)
        assert marked["note"] == "A corner is a fraction of the picture, from 0 to 1."
        assert marked["corners"][1] == [2, seen["corners"][1][1]]  # the refused number is still in its field, marked
        assert [marked["corners"][index] for index in (0, 2, 3)] == [seen["corners"][index] for index in (0, 2, 3)]
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[0].focus()")
        page.key("ArrowUp")
        page.key("ArrowDown")
        until(page, lambda s: s["invalid"] == 0 and s["corners"] == seen["corners"])
        # adjust by typing: the lower edge up to 0.5, above the person's feet: outside
        for corner in (2, 3):
            page.evaluate(f"(() => {{ const i = document.querySelector('#zone-corner-list input[data-corner=\"{corner}\"][data-axis=\"1\"]');"
                          "i.focus(); i.value = '0.5'; i.dispatchEvent(new Event('change', {bubbles: true})); })()")
        raised = until(page, lambda s: s["corners"][2][1] == 0.5 and s["corners"][3][1] == 0.5)
        assert rule_says(raised["corners"]) is False
        look(page)
        until(page, lambda s: previewed(s, "Doorway", False))
        # adjust by dragging a corner with the pointer, and the other with the keyboard: inside again
        _, to = drag(page, (raised["corners"][2][0], 0.5), (raised["corners"][2][0], 0.95))
        until(page, lambda s: s["corners"][2] == [to[0], to[1]])
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[3].focus()")
        for _ in range(9):
            page.key("ArrowDown", shift=True)  # nine larger steps of 0.05
        page.key("ArrowLeft")
        page.key("ArrowRight")  # a small step there and back
        lowered = until(page, lambda s: s["corners"][3][1] == 0.95)
        assert lowered["corners"][3][0] == start[0] and rule_says(lowered["corners"]) is True
        until(page, lambda s: previewed(s, "Doorway", True))
        # a shape the rule cannot use is said in the validator's words, and no verdict is shown for it
        page.evaluate("(() => { const i = document.querySelector('#zone-corner-list input[data-corner=\"0\"][data-axis=\"0\"]');"
                      "i.focus(); i.value = '0.99'; i.dispatchEvent(new Event('change', {bubbles: true})); })()")
        look(page)
        crossed = until(page, lambda s: s["said"].startswith("The draft cannot be used as it is: zone 2, polygon: the side after corner"))
        assert "cross; the polygon must not intersect itself" in crossed["said"] and all(not m["in"] and not m["out"] for m in crossed["feet"])
        page.evaluate(f"(() => {{ const i = document.querySelector('#zone-corner-list input[data-corner=\"0\"][data-axis=\"0\"]');"
                      f"i.focus(); i.value = '{start[0]}'; i.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")
        look(page)
        final = until(page, lambda s: previewed(s, "Doorway", True))
        # save: it needs the operator's key, as a feature switch does; the draft is kept meanwhile
        press(page, "#zone-save")
        locked = until(page, lambda s: s["note"].startswith("Not saved: saving needs the operator's control key."))
        assert locked["unlock"] is False and not site["saved"].exists() and locked["list"][1][1] == "Doorway new, not saved, enabled"
        unlock(page, site["key"])
        press(page, "#zone-save")
        saved = until(page, lambda s: s["note"].startswith("Saved for the next launch at "))
        assert saved["note"].endswith(": 2 zones, 2 enabled (Yard, Doorway). Not active in this run: stop Sentinel and start it again to use them.")
        assert saved["list"] == [[False, "Yard as saved, enabled"], [True, "Doorway as saved, enabled"]] and saved["unlock"] is True
        assert saved["guarded"] is False  # nothing unsaved: leaving the page asks nothing
        look(page)
        until(page, lambda s: s["said"].startswith("PREVIEW of the zones saved for the next launch (not active; "))
        # what was saved: the corners the page showed, read by the launch's own reader; the tester's file untouched
        assert stat.S_IMODE(site["saved"].stat().st_mode) == 0o600 and site["path"].read_bytes() == site["yaml"]
        launch = load_config(site["path"], saved_zones=True).zones
        assert [zone.zone_id for zone in launch] == ["Yard", "Doorway"] and launch[1].polygon == final["corners"]
        assert launch[0].revision == site["running"].zones[0].revision and launch[0].polygon[2][0] == 0.3333333  # untouched
        assert (launch[1].rule, launch[1].anchor, launch[1].enabled) == ("restricted", "bottom_center", True)
        # the page: this run's zones are as they were; the saved ones are for the next launch, and it says so
        page.evaluate("document.querySelector('[data-region=zones-next]').scrollIntoView({block: 'center', behavior: 'instant'})")
        after = until(page, lambda s: "2 zones saved for the next launch, 2 enabled." in s["next"])
        assert after["activeRows"] == ["Yard"] and "1 alert zone active in this run." in after["active"] and "Doorway" not in after["active"]
        assert "This run keeps the zones it started with; the zones below take effect the next time Sentinel is launched" in after["next"]
        assert "Doorway Next launch: enabled new" in after["next"] and "Yard Next launch: enabled same as now" in after["next"]
        assert "Zones are read from live.zones.json, written by this page" in after["next"]
        # closing the editor: the picture shows the run's own zones again, with the run's own verdict
        press(page, "#zone-close")
        closed = until(page, lambda s: not s["open"])
        assert closed["zonesToggle"] == {"disabled": False, "pressed": "false"} and closed["focus"] == "zones-edit"
        assert closed["shapes"] == [] and closed["handles"] == []  # the layer is as it was before: not shown
        press(page, "#zones-toggle")
        look(page)
        run = until(page, lambda s: s["said"].startswith("#1 foot (0.700, 0.600): OUT of Yard"))
        assert run["shapes"] == [{"zone": "Yard", "draft": False, "selected": False, "enabled": "1"}] and run["labels"] == ["Yard"]
        assert "Doorway" not in run["said"] and "PREVIEW" not in run["said"]  # this run's rules know no Doorway
    finally:
        page.close()


def test_a_saved_zone_is_edited_and_disabled_and_a_draft_is_never_lost_or_saved_by_accident(
        browser: Browser, site: dict[str, Any]) -> None:
    base = zones_digest(site["running"].zones)
    save_zones(site["path"], base, [{"zone_id": "Yard", "from": "Yard"},
                                    {"zone_id": "Doorway", "from": None, "polygon": [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]]}],
               saved_utc="2026-12-02T01:02:03Z")
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and "2 zones saved for the next launch" in s["next"])
        unlock(page, site["key"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and len(s["list"]) == 2)
        # edit the saved Doorway: select it, move a corner with the keyboard, disable it
        press(page, "#zone-pick-1")
        picked = until(page, lambda s: s["name"] == "Doorway" and len(s["handles"]) == 4)
        assert picked["undo"] == [False, True] and picked["remove"] is True  # a saved zone: undo, never remove
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[0].focus()")
        page.key("ArrowLeft", shift=True)
        moved = until(page, lambda s: s["corners"][0] == [0.5, 0.25])
        assert moved["list"][1] == [True, "Doorway changed, not saved, enabled"] and moved["undo"] == [False, False]
        press(page, "#zone-enabled")
        off = until(page, lambda s: s["enabled"] is False)
        assert off["note"].startswith("Disabled from the next launch") and off["labels"][1] == "Doorway (draft) (disabled)"
        assert off["shapes"][1]["enabled"] == "0"
        until(page, lambda s: s["said"].startswith("PREVIEW of the draft") and "Doorway" not in s["said"])  # no rule: no verdict
        # closing with changes asks first; nothing is saved by closing
        press(page, "#zone-close")
        asked = until(page, lambda s: s["discard"] is False)
        assert asked["open"] is True and asked["note"].startswith("The draft has changes that are not saved")
        assert asked["guarded"] is True
        kept = site["saved"].read_bytes()
        assert json.loads(kept)["saved_utc"] == "2026-12-02T01:02:03Z"  # asking saved nothing
        # Discard changes and close: nothing is written, and the editor opens again on what is saved
        press(page, "#zone-discard")
        gone = until(page, lambda s: not s["open"])
        assert site["saved"].read_bytes() == kept and gone["guarded"] is False and gone["focus"] == "zones-edit"
        press(page, "#zones-edit")
        again = until(page, lambda s: s["open"] and len(s["list"]) == 2)
        assert again["list"] == [[False, "Yard as saved, enabled"], [True, "Doorway as saved, enabled"]]  # as saved
        until(page, lambda s: s["name"] == "Doorway" and s["corners"][0] == [0.55, 0.25])  # the zone last edited
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[0].focus()")
        page.key("ArrowLeft", shift=True)
        until(page, lambda s: s["corners"][0] == [0.5, 0.25])
        press(page, "#zone-enabled")
        until(page, lambda s: s["enabled"] is False)
        press(page, "#zone-save")
        saved = until(page, lambda s: s["note"].startswith("Saved for the next launch at "))
        assert ": 2 zones, 1 enabled (Yard). Not active in this run" in saved["note"]
        launch = load_config(site["path"], saved_zones=True).zones
        assert (launch[1].zone_id, launch[1].enabled, launch[1].polygon[0]) == ("Doorway", False, [0.5, 0.25])
        assert launch[0].revision == site["running"].zones[0].revision
        until(page, lambda s: "Doorway Next launch: disabled" in s["next"] and "2 zones saved for the next launch, 1 enabled." in s["next"])
        # closed and opened again at once, before the page's own list is renewed (its updates are held): the editor
        # starts from what it just saved, and a further save is not refused as changed underneath
        page.call("Fetch.enable", {"patterns": [{"urlPattern": "*/status.json*"}]})
        press(page, "#zone-pick-0")
        until(page, lambda s: s["name"] == "Yard")
        press(page, "#zone-enabled")
        until(page, lambda s: s["enabled"] is False)
        press(page, "#zone-save")
        until(page, lambda s: s["note"].startswith("Saved for the next launch at ") and ": 2 zones, 0 enabled." in s["note"])
        press(page, "#zone-close")
        until(page, lambda s: not s["open"])
        press(page, "#zones-edit")
        reopened = until(page, lambda s: s["open"] and len(s["list"]) == 2)
        assert reopened["list"] == [[True, "Yard as saved, disabled"], [False, "Doorway as saved, disabled"]]
        press(page, "#zone-enabled")
        until(page, lambda s: s["enabled"] is True)
        press(page, "#zone-save")
        until(page, lambda s: s["note"].startswith("Saved for the next launch at ") and ": 2 zones, 1 enabled (Yard)." in s["note"])
        page.call("Fetch.disable", {})
        # Yard is the zone this run uses: disabled and enabled again for the next launch, it stayed active in this run
        press(page, "#zone-pick-1")
        until(page, lambda s: s["name"] == "Doorway")
        assert editor(page)["activeRows"] == ["Yard"] and "1 alert zone active in this run." in editor(page)["active"]
        # undo: a changed zone goes back to what is saved
        press(page, "#zone-enabled")
        until(page, lambda s: s["enabled"] is True and s["undo"] == [False, False])
        press(page, "#zone-undo")
        undone = until(page, lambda s: s["enabled"] is False and s["undo"] == [False, True])
        assert undone["note"] == "This zone is again as it is saved." and undone["list"][1] == [True, "Doorway as saved, disabled"]
        # the whole view is an explicit choice; a new zone can be removed again before it is saved
        press(page, "#zone-add-whole")
        whole = until(page, lambda s: len(s["list"]) == 3)
        assert whole["corners"] == [[0, 0], [1, 0], [1, 1], [0, 1]] and whole["name"] == "whole-view" and whole["focus"] == "zone-name"
        assert "cut off by the picture's bottom edge is still in no zone" in whole["note"]
        until(page, lambda s: previewed(s, "whole-view", True))
        press(page, "#zone-remove")
        removed = until(page, lambda s: len(s["list"]) == 2 and s["note"] == "The new zone was removed from the draft.")
        assert removed["onBody"] is False and removed["focus"].startswith("zone-pick-")  # focus is on a control that is shown
        # Add a box needs no pointer; a box is added in the middle
        press(page, "#zone-add-box")
        boxed = until(page, lambda s: len(s["list"]) == 3 and s["name"] == "zone-1")
        assert boxed["corners"] == [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]] and len(boxed["handles"]) == 4
        # the list for the next launch is changed underneath (another page, or the tester by hand): the save is
        # refused, the draft is kept, and the saved list can be loaded instead
        now = load_with_zones(site["path"]).config.zones
        save_zones(site["path"], zones_digest(now), [{"zone_id": "Yard", "from": "Yard", "enabled": False},
                                                     {"zone_id": "Doorway", "from": "Doorway"}], saved_utc="2026-12-02T02:00:00Z")
        press(page, "#zone-save")
        refused = until(page, lambda s: s["note"].startswith("Not saved: the zones for the next launch were changed after this draft was opened."))
        assert refused["reload"] is False and len(refused["list"]) == 3 and len(load_with_zones(site["path"]).config.zones) == 2
        press(page, "#zone-reload")
        loaded = until(page, lambda s: s["note"].startswith("The saved zones were loaded"))
        assert loaded["list"] == [[True, "Yard as saved, disabled"], [False, "Doorway as saved, disabled"]] and loaded["reload"] is True
        assert loaded["onBody"] is False and loaded["focus"] == "h-zone-editor"
        press(page, "#zone-close")  # nothing changed in the draft: it closes at once
        until(page, lambda s: not s["open"])
        assert json.loads(site["saved"].read_text())["saved_utc"] == "2026-12-02T02:00:00Z"
    finally:
        page.close()
