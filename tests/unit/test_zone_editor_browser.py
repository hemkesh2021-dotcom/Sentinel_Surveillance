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

import base64
import contextlib
import json
import math
import re
import stat
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, Page, headless_browser, wait_until
from status_fixtures import Camera, Runtime
from zone_scene import PICTURE_4X3, PICTURE_4X3_LIGHT, Tracked, box_at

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
# a hand-written zone with corners of five decimals, on the picture's bottom edge (``site`` with the parameter "edge")
DOOR = """  - {zone_id: Door, rule: restricted, polygon: [[0.12345, 0.5], [0.5, 0.5], [0.5, 1.0], [0.12345, 1.0]]}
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
    player: document.getElementById('player-state').innerText.replace(/\\s+/g, ' ').trim(),
    figure: pic && pic.closest('figure') ? (pic.closest('figure').dataset.state || '') : '',
    // the picture's own grey, read from the canvas (it is the page's own picture: nothing is tainted)
    pixel: pic && pic.tagName === 'CANVAS' ? pic.getContext('2d').getImageData(5, 5, 1, 1).data[0] : null,
    picOpacity: pic ? Number(getComputedStyle(pic).opacity) : null, layerOpacity: layer ? Number(getComputedStyle(layer).opacity) : null,
    hold: [$('zone-hold').getAttribute('aria-pressed'), $('zone-hold').querySelector('span').textContent],
    grab: (() => { const g = document.querySelector('#frame .zone-grab-shape'); return g ? g.getAttribute('aria-label') : null; })(),
    window: [innerWidth, innerHeight], layerBox: layer ? rect(layer) : null,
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


_STRIPED: list[bytes] = []


def striped_16x9(browser: Browser) -> bytes:
    """A 640 x 360 JPEG of vertical grey stripes, made once in the test browser itself (no picture file is kept): a
    16:9 picture whose own pixels can be told apart under the editor's magnifier."""
    if not _STRIPED:
        page = browser.page(width=700, height=400)
        try:
            data = page.evaluate(
                "(() => { const c = document.createElement('canvas'); c.width = 640; c.height = 360; const x = c.getContext('2d');"
                "for (let i = 0; i < 640; i += 8) { x.fillStyle = (i / 8) % 2 ? '#a0a0a0' : '#606060'; x.fillRect(i, 0, 8, 360); }"
                "return c.toDataURL('image/jpeg', 0.8).split(',')[1]; })()")
        finally:
            page.close()
        _STRIPED.append(base64.b64decode(data))
    return _STRIPED[0]


def moving(frame: Any) -> dict[int, Any]:
    """A person who stands a little elsewhere on every frame (inside x 0.66 to 0.74, feet at y 0.60)."""
    return {1: (box_at(0.66 + 0.002 * (frame.frame_seq % 40), 0.60), TrackStatus.CONFIRMED)}


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[dict[str, Any]]:
    """The page with its live view, a zone source, the zone store and the operator's controls. Asked for as
    ``changing`` (an indirect parameter): a picture that changes from frame to frame (two greys in turn) and a person
    who moves on every frame."""
    changing = getattr(request, "param", None) == "changing"
    wide = getattr(request, "param", None) == "wide"  # a 16:9 camera (1280 x 720), its picture sent at half that size
    monkeypatch.setattr(status_page, "REFRESH_S", 1)
    Database.open(tmp_path / "sentinel.db").close()
    folder = tmp_path / "config"
    folder.mkdir(mode=0o700)
    path = folder / "live.yaml"
    path.write_text(YAML + (DOOR if getattr(request, "param", None) == "edge" else ""))
    running = load_with_zones(path).config
    camera = (Camera(picture=striped_16x9(request.getfixturevalue("browser")), size=(640, 360), native=(1280, 720))
              if wide else Camera(picture=PICTURE_4X3, size=(640, 480)))
    tracked = Tracked(running, camera)
    tracked.place(moving if changing else {1: (PERSON, TrackStatus.CONFIRMED)})
    stop = threading.Event()
    made: list[int] = []

    def frames() -> None:
        while not stop.wait(0.1):
            if changing:
                camera.picture = PICTURE_4X3_LIGHT if len(made) % 2 else PICTURE_4X3
            made.append(1)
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
               "key": key, "running": running, "yaml": path.read_bytes(), "frames": made, "tracked": tracked,
               "native": camera.native, "window": (1366, 768) if wide else (1280, 900)}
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
    its top, with the page at rest there."""
    look(page)
    time.sleep(0.3)
    return box_of(editor(page))


# Beta.2 fix14 (found by a full suite; the test of it is the last of this file). The page scrolls smoothly (html:
# scroll-behavior: smooth), also when the browser itself brings a field that is typed into to the window. Such a
# scroll begins a few frames after it was asked for, and an instant scroll to where the page still is moves nothing
# and stops nothing: the page then travels on, away from the picture. So the look back waits until the page has not
# moved for eight frames, puts the picture in the middle of the window, and sees that the page stays there for eight
# more. Frames are counted, not seconds: a scroll that was asked for is begun by the frames that follow it, however
# long they take on a busy device. true: at rest at the picture (false after ten seconds).
AT_PICTURE = """(async () => {
  const end = performance.now() + 10000;
  const frame = () => new Promise((done) => requestAnimationFrame(() => done(window.scrollY)));
  const rest = async () => {
    let last = await frame(), still = 0;
    while (still < 8 && performance.now() < end) { const now = await frame(); still = now === last ? still + 1 : 0; last = now; }
    return still >= 8;
  };
  while (performance.now() < end) {
    if (!(await rest())) break;
    document.querySelector('#frame').scrollIntoView({block: 'center', behavior: 'instant'});
    const put = window.scrollY;
    if ((await rest()) && window.scrollY === put) return true;
  }
  return false;
})()"""


def look(page: Page) -> None:
    """Back to the picture, as a tester looks up from the fields: pictures are asked for only while it is in view.
    A scroll the page is still making (to a field that was typed into) is over first, as it is for a person."""
    assert page.evaluate(AT_PICTURE) is True, "the page did not come to rest at the picture"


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
        # an arrow key moves the corner to the next whole pixel of the camera's own picture; from there a step and a
        # step back change nothing, however often (no drift)
        page.key("ArrowUp")
        gridded = [seen["corners"][0][0], pixel_step(seen["corners"][0][1], -1, 480)]
        until(page, lambda s: s["invalid"] == 0 and s["corners"][0] == gridded)
        for _ in range(25):
            page.key("ArrowDown")
        for _ in range(25):
            page.key("ArrowUp")
        back = until(page, lambda s: s["corners"][0] == gridded)
        assert back["corners"][1:] == seen["corners"][1:]
        page.evaluate("(() => { const i = document.querySelector('#zone-corner-list input[data-corner=\"0\"][data-axis=\"1\"]');"
                      f"i.focus(); i.value = '{seen['corners'][0][1]}'; i.dispatchEvent(new Event('change', {{bubbles: true}})); i.blur(); }})()")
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
        for _ in range(21):
            page.key("ArrowDown", shift=True)  # twenty-one coarse steps of ten pixels: from pixel row 240 to 450
        for _ in range(6):
            page.key("ArrowDown")  # and six of one pixel: row 456 of 480, which is 0.95
        lowered = until(page, lambda s: s["corners"][3][1] == 0.95)
        assert lowered["corners"][3][0] == start[0] and rule_says(lowered["corners"]) is True
        page.key("ArrowLeft")  # to the next whole pixel column to the left, then a step there and back
        column = pixel_step(start[0], -1, 640)
        until(page, lambda s: s["corners"][3] == [column, 0.95])
        page.key("ArrowLeft")
        page.key("ArrowRight")
        time.sleep(0.3)
        assert editor(page)["corners"][3] == [column, 0.95] and rule_says(editor(page)["corners"]) is True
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
        page.key("ArrowLeft", shift=True)  # ten pixels of the camera's 640: from column 352 to 342
        moved = until(page, lambda s: s["corners"][0] == [0.5344, 0.25])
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
        until(page, lambda s: s["corners"][0] == [0.5344, 0.25])
        press(page, "#zone-enabled")
        until(page, lambda s: s["enabled"] is False)
        press(page, "#zone-save")
        saved = until(page, lambda s: s["note"].startswith("Saved for the next launch at "))
        assert ": 2 zones, 1 enabled (Yard). Not active in this run" in saved["note"]
        launch = load_config(site["path"], saved_zones=True).zones
        assert (launch[1].zone_id, launch[1].enabled, launch[1].polygon[0]) == ("Doorway", False, [0.5344, 0.25])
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
        look(page)  # the name field took the focus and the page went to it: out of view, no picture brings the verdict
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


def foot_on(frame: str) -> tuple[float, float]:
    """Where the moving person's foot point is on the frame named ``frame`` (<epoch>-<sequence>), by the rule's own
    arithmetic on the test's box for that frame."""
    box = moving(type("Frame", (), {"frame_seq": int(frame.split("-")[1])})())[1][0]
    return anchor_point(box, Anchor.BOTTOM_CENTER)


def centre_on(frame: str) -> tuple[float, float]:
    """The centre of that person's box on that frame: the point Yard, which tests the centre, is asked about."""
    box = moving(type("Frame", (), {"frame_seq": int(frame.split("-")[1])})())[1][0]
    return anchor_point(box, Anchor.CENTER)


def pixel_step(value: float, by: int, extent: int) -> float:
    """This test's own arithmetic for an arrow key (beta.2 doorway batch): `by` pixels of the camera's own picture
    (640 x 480 here) from the pixel the coordinate names; a coordinate between two pixels first goes to the next whole
    pixel in that direction. Written as the page writes a coordinate, to four decimals."""
    exact = value * extent
    near = math.floor(exact + 0.5)
    on_grid = abs(exact - near) <= extent * 0.00005 + 1e-9
    pixel = near if on_grid else (math.floor(exact) if by > 0 else math.ceil(exact))
    return math.floor(min(extent, max(0, pixel + by)) / extent * 10000 + 0.5) / 10000


def offsets(corners: list[list[float]], start: list[list[float]]) -> set[tuple[float, float]]:
    """How far each corner moved from ``start``, to four decimals: one value when the shape was kept."""
    return {(round(now[0] - before[0], 4), round(now[1] - before[1], 4)) for now, before in zip(corners, start)}


@pytest.mark.parametrize("site", ["changing"], indirect=True)
def test_a_frame_is_held_while_drawing_and_a_whole_zone_is_dragged_within_the_picture(
        browser: Browser, site: dict[str, Any]) -> None:
    """The picture changes with every frame (two greys in turn) and the person moves on every frame. Held, the picture
    and its marks stay one frame's while the camera goes on: at full strength, labelled as held, still placed on the
    picture when the window is resized, and with the device's verdict for each new draft made for that frame's people.
    A zone is moved whole by dragging it (and by the arrow keys), every corner by the same amount and no further than
    the picture's edges; its corners still move one by one. Return to live view brings the pictures back."""
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and s["hold"] == ["false", "Hold this picture"])
        look(page)
        live = [editor(page) for _ in range(12) if not time.sleep(0.15)]
        assert len({s["frame"] for s in live}) >= 4 and {s["pixel"] for s in live} >= {128, 180}, [(s["frame"], s["pixel"]) for s in live]
        assert all(s["player"] == "LIVE" for s in live)
        # hold: this picture stays, labelled as held, at full strength; the camera goes on
        press(page, "#zone-hold")
        held = until(page, lambda s: s["hold"] == ["true", "Return to live view"] and s["figure"] == "held")
        frame, pixel, made = held["frame"], held["pixel"], len(site["frames"])
        assert held["player"].startswith(f"HELD frame {frame}, received at ") and "nothing is saved" in held["player"]
        assert held["note"].startswith("This picture is held while you draw")
        foot = foot_on(frame)
        for _ in range(8):
            time.sleep(0.2)
            shown = editor(page)
            assert (shown["frame"], shown["pixel"], shown["figure"]) == (frame, pixel, "held"), shown["frame"]
            assert shown["picOpacity"] == 1 and shown["layerOpacity"] == 1  # held on purpose: never dimmed as an old frame
            assert shown["marksFrame"] == frame and shown["source"].startswith(f"HELD FRAME {frame}, received at ")
            assert [(m["x"], m["y"]) for m in shown["feet"]] == [centre_on(frame)]  # that frame's person, where it was
        assert len(site["frames"]) >= made + 10  # the camera made a dozen frames meanwhile
        # draw on the held frame, around where the person stands on it: the device's verdict for that frame's person
        press(page, "#zone-draw")
        until(page, lambda s: s["drawing"] == "true")
        drag(page, (foot[0] - 0.1, 0.35), (foot[0] + 0.1, 0.8))
        drawn = until(page, lambda s: len(s["list"]) == 2 and len(s["handles"]) == 4 and s["grab"] is not None)
        assert drawn["grab"] == "Move zone-1 as a whole: drag it, or use the arrow keys"
        assert contains([tuple(c) for c in drawn["corners"]], foot)
        inside = until(page, lambda s: "would be IN zone-1" in s["said"])
        assert (inside["frame"], inside["marksFrame"], inside["pixel"]) == (frame, frame, pixel)
        assert inside["source"].startswith(f"HELD FRAME {frame}") and [(m["x"], m["y"], m["in"]) for m in inside["feet"] if m["y"] == 0.6] == [(*foot, "zone-1")]
        # the window is resized while the frame is held: its marks and the corners stay on the picture
        page.viewport(1024, 576)
        look(page)
        resized = until(page, lambda s: s["window"] == [1024, 576] and s["layerBox"] is not None
                        and all(abs(a - b) < 0.05 for a, b in zip(s["layerBox"], box_of(s))))
        left, top, width, height = box_of(resized)
        assert resized["frame"] == frame and left - resized["pic"][0] > 20  # bars beside the held 4:3 picture
        for handle, (x, y) in zip(resized["handles"], resized["corners"]):
            assert abs(handle["at"][0] - (left + x * width)) < 0.6 and abs(handle["at"][1] - (top + y * height)) < 0.6
        page.viewport(1280, 900)
        look(page)
        until(page, lambda s: s["window"] == [1280, 900])
        # the whole zone, dragged by the pointer from inside it: every corner moves by the same amount
        start = drawn["corners"]
        middle = ((start[0][0] + start[2][0]) / 2, (start[0][1] + start[2][1]) / 2)
        drag(page, middle, (middle[0] - 0.3, middle[1] + 0.05))
        moved = until(page, lambda s: s["corners"] != start)
        [by] = offsets(moved["corners"], start)  # one amount: the shape is kept
        assert abs(by[0] + 0.3) < 0.004 and abs(by[1] - 0.05) < 0.004
        assert not contains([tuple(c) for c in moved["corners"]], foot)
        outside = until(page, lambda s: "would be OUT of zone-1" in s["said"])  # the held frame's person, the moved zone
        assert outside["frame"] == frame and outside["pixel"] == pixel
        # dragged past the picture's edge: it stops at the edge, and keeps its shape
        drag(page, (middle[0] - 0.3, middle[1] + 0.05), (middle[0] + 0.9, middle[1] + 0.05))
        edged = until(page, lambda s: max(c[0] for c in s["corners"]) == 1)
        assert len(offsets(edged["corners"], start)) == 1 and min(c[0] for c in edged["corners"]) == round(1 - (start[1][0] - start[0][0]), 4)
        # by the keyboard: the shape has focus, the arrow keys move the whole zone
        page.evaluate("document.querySelector('#frame .zone-grab-shape').focus()")
        for _ in range(4):
            page.key("ArrowLeft", shift=True)
        page.key("ArrowUp")
        # forty pixels left and one up, from the pixel its first corner names: every corner by exactly that much
        first = edged["corners"][0]
        left = first[0]
        for _ in range(4):
            left = pixel_step(left, -10, 640)
        by = (round(left - first[0], 4), round(pixel_step(first[1], -1, 480) - first[1], 4))
        assert -0.0641 <= by[0] <= -0.0609 and -0.0021 <= by[1] < 0
        keyed = until(page, lambda s: offsets(s["corners"], edged["corners"]) == {by})
        # and a corner still moves by itself
        drag(page, tuple(keyed["corners"][2]), (keyed["corners"][2][0] - 0.05, keyed["corners"][2][1] - 0.1))
        cornered = until(page, lambda s: s["corners"][2] != keyed["corners"][2])
        assert [cornered["corners"][i] for i in (0, 1, 3)] == [keyed["corners"][i] for i in (0, 1, 3)]
        assert cornered["frame"] == frame and cornered["figure"] == "held"  # all of it on the one held frame
        # return to live view: pictures again, and the draft on each of them
        press(page, "#zone-hold")
        back = until(page, lambda s: s["hold"] == ["false", "Hold this picture"] and s["player"] == "LIVE" and s["frame"] != frame, 15.0)
        assert back["figure"] == "live"
        look(page)
        again = [editor(page) for _ in range(12) if not time.sleep(0.15)]
        assert len({s["frame"] for s in again}) >= 4 and {s["pixel"] for s in again} >= {128, 180}
        until(page, lambda s: s["source"] == "Tracking result of this picture's own frame." and s["marksFrame"] == s["frame"])
        # closing the editor lets a held picture go
        press(page, "#zone-hold")
        until(page, lambda s: s["figure"] == "held")
        press(page, "#zone-close")
        until(page, lambda s: s["discard"] is False)
        press(page, "#zone-discard")
        until(page, lambda s: not s["open"] and s["player"] == "LIVE" and s["figure"] == "live", 15.0)
    finally:
        page.close()


LIVE_REQUESTS = {"patterns": [{"urlPattern": "*/live/frame*"}]}


@pytest.mark.parametrize("site", ["changing"], indirect=True)
def test_a_held_frame_names_the_frame_its_marks_are_of(browser: Browser, site: dict[str, Any]) -> None:
    """As in a run, a picture can arrive before the tracker has processed its frame: its marks are then an earlier
    frame's, and are named so. Held, they still are: the person is drawn where that earlier frame had them, the layer
    names that frame, and the words say the marks are an earlier frame's, before and after the device has answered
    for a draft. They are never passed off as the held frame's own."""
    site["tracked"].late = True
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"])
        look(page)
        until(page, lambda s: s["source"].startswith("Tracking result of an earlier frame"))
        press(page, "#zone-hold")
        held = until(page, lambda s: s["figure"] == "held" and s["source"].startswith("HELD FRAME"))
        frame, earlier = held["frame"], held["marksFrame"]
        assert earlier and earlier != frame and int(earlier.split("-")[1]) < int(frame.split("-")[1]), (frame, earlier)
        assert "the marks are the tracking result of an earlier frame" in held["source"], held["source"]
        press(page, "#zone-add-box")
        answered = until(page, lambda s: "zone-1" in s["said"] and "would be" in s["said"])  # the device's answer for the draft
        assert (answered["frame"], answered["marksFrame"]) == (frame, earlier)  # still named as the earlier frame's
        assert "the marks are the tracking result of an earlier frame" in answered["source"], answered["source"]
        assert "these marks are that frame's" not in answered["source"]
        assert [(m["x"], m["y"]) for m in answered["feet"] if m["y"] == 0.6] == [foot_on(earlier)]
    finally:
        page.close()


def test_a_late_answer_does_not_relabel_a_held_picture_and_a_live_view_turned_off_lets_it_go(
        browser: Browser, site: dict[str, Any]) -> None:
    """A picture request can be on its way when Hold this picture is pressed. If it then fails, the held picture stays
    held: its label, at full strength, not dimmed as an old frame under another label. If its answer says that the
    live view was turned off in Features, the picture is removed, as it is for anyone, and the hold ends: the button
    offers to hold again, and the editor says why."""
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"])
        look(page)
        page.call("Fetch.enable", LIVE_REQUESTS)  # the next picture request waits, unanswered
        waiting = page.paused(10.0)
        assert waiting is not None
        press(page, "#zone-hold")
        held = until(page, lambda s: s["figure"] == "held" and s["player"].startswith("HELD frame "))
        page.call("Fetch.failRequest", {"requestId": waiting["requestId"], "errorReason": "ConnectionReset"})
        for _ in range(6):
            time.sleep(0.2)
            shown = editor(page)
            assert shown["player"].startswith("HELD frame ") and shown["figure"] == "held", shown["player"]
            assert shown["picOpacity"] == 1 and shown["frame"] == held["frame"]
        page.call("Fetch.disable", {})
        press(page, "#zone-hold")
        until(page, lambda s: s["player"] == "LIVE" and s["frame"] != held["frame"], 20.0)
        # again; this time the answer on its way says the live view was turned off
        page.call("Fetch.enable", LIVE_REQUESTS)
        waiting = page.paused(10.0)
        assert waiting is not None
        press(page, "#zone-hold")
        until(page, lambda s: s["figure"] == "held")
        body = base64.b64encode(json.dumps({"state": "paused", "reason": "the live view is turned off in Features"}).encode()).decode()
        page.call("Fetch.fulfillRequest", {"requestId": waiting["requestId"], "responseCode": 200, "body": body,
                                           "responseHeaders": [{"name": "Content-Type", "value": "application/json"}]})
        gone = until(page, lambda s: s["hold"] == ["false", "Hold this picture"])
        assert gone["player"].startswith("OFF") and gone["figure"] == "" and gone["pixel"] is None
        assert gone["note"] == "The held picture was let go: the live view was turned off."
    finally:
        page.close()


@pytest.mark.parametrize("site", ["edge"], indirect=True)
def test_a_key_that_moves_nothing_leaves_a_hand_written_zone_as_saved(browser: Browser, site: dict[str, Any]) -> None:
    """A zone on the picture's bottom edge cannot move further down: the arrow key moves nothing. It still rounded
    every corner of the zone to four decimals (0.12345 became 0.1235), so the zone read "changed, not saved", and a
    save gave it a new rule revision, which changes how its cases are attributed. The same for a corner's arrow key
    at the edge, which rounded the corner's other coordinate."""
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        unlock(page, site["key"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and len(s["list"]) == 2)
        press(page, "#zone-pick-1")
        picked = until(page, lambda s: s["name"] == "Door" and len(s["handles"]) == 4)
        door = [[0.12345, 0.5], [0.5, 0.5], [0.5, 1.0], [0.12345, 1.0]]
        assert picked["corners"] == door and picked["list"][1] == [True, "Door as saved, enabled"]
        page.evaluate("document.querySelector('#frame .zone-grab-shape').focus()")
        page.key("ArrowDown")  # the whole zone, down: it is on the edge already
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[3].focus()")
        page.key("ArrowDown")  # its bottom-left corner (0.12345, 1.0), down: on the edge already
        time.sleep(0.5)
        still = editor(page)
        assert still["corners"] == door, still["corners"]
        assert still["list"][1] == [True, "Door as saved, enabled"] and still["undo"] == [False, True], still["list"]
        # and a real move of the whole zone still moves every corner by the same amount
        page.evaluate("document.querySelector('#frame .zone-grab-shape').focus()")
        page.key("ArrowUp")
        moved = until(page, lambda s: s["corners"] != door)
        # one pixel row of the camera's 480 up: from row 240 to 239
        assert offsets(moved["corners"], door) == {(0.0, -0.0021)} and moved["list"][1] == [True, "Door changed, not saved, enabled"]
        press(page, "#zone-undo")
        until(page, lambda s: s["corners"] == door and s["list"][1] == [True, "Door as saved, enabled"])
        # a save of another change: Door is the very zone it was, its revision with it
        press(page, "#zone-pick-0")
        until(page, lambda s: s["name"] == "Yard")
        press(page, "#zone-enabled")
        until(page, lambda s: s["enabled"] is False)
        page.evaluate("document.querySelector('#frame .zone-grab-shape') && 0")
        page.evaluate("document.getElementById('zone-pick-1').click()")
        until(page, lambda s: s["name"] == "Door")
        page.evaluate("document.querySelector('#frame .zone-grab-shape').focus()")
        page.key("ArrowDown")
        time.sleep(0.3)
        press(page, "#zone-save")
        until(page, lambda s: s["note"].startswith("Saved for the next launch at "))
        launch = load_config(site["path"], saved_zones=True).zones
        assert [zone.zone_id for zone in launch] == ["Yard", "Door"] and launch[0].enabled is False
        assert launch[1].polygon == door and launch[1].revision == site["running"].zones[1].revision
    finally:
        page.close()


PREVIEW_AND_PICTURES = {"patterns": [{"urlPattern": "*/zones/preview*"}, {"urlPattern": "*/live/frame*"}]}


def paused_kind(page: Page, kind: str, seconds: float, others: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The next request held by interception whose URL holds ``kind``; requests of the other kind are kept held."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        event = page.paused(max(0.1, deadline - time.monotonic()))
        if event is None:
            return None
        if kind in event["request"]["url"]:
            return event
        others.append(event)
    return None


def test_a_picture_held_again_while_a_preview_is_on_its_way_gets_its_own_verdict(browser: Browser, site: dict[str, Any]) -> None:
    """Hold this picture, change the draft, Return to live view and Hold this picture again before a newer picture is
    drawn, all while the first preview request is on its way: when that answer came, the loop saw the frame released
    and stopped, although the new hold had asked for its own preview. The held picture then read "Checking the
    draft…" until the draft changed again."""
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"])
        press(page, "#zone-add-box")
        look(page)
        until(page, lambda s: "would be" in s["said"] and "zone-1" in s["said"])  # the draft's verdict, live
        held_back: list[dict[str, Any]] = []
        page.call("Fetch.enable", PREVIEW_AND_PICTURES)  # no newer picture, and each preview waits for the test
        assert paused_kind(page, "/live/frame", 10.0, held_back) is not None
        press(page, "#zone-hold")
        until(page, lambda s: s["figure"] == "held")
        first = paused_kind(page, "/zones/preview", 10.0, held_back)
        assert first is not None
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[0].focus()")
        page.key("ArrowLeft")  # the draft changes while the first preview is on its way
        press(page, "#zone-hold")  # Return to live view: no newer picture arrives (its requests are held)
        until(page, lambda s: s["hold"] == ["false", "Hold this picture"])
        press(page, "#zone-hold")  # and Hold this picture again, the same picture
        until(page, lambda s: s["figure"] == "held")
        page.call("Fetch.continueRequest", {"requestId": first["requestId"]})
        second = paused_kind(page, "/zones/preview", 5.0, held_back)
        assert second is not None, "no preview was asked for the picture held again"
        page.call("Fetch.continueRequest", {"requestId": second["requestId"]})
        answered = until(page, lambda s: "would be" in s["said"] and s["source"].startswith("HELD FRAME"))
        assert "Checking the draft" not in answered["said"]
    finally:
        with contextlib.suppress(Exception):
            page.call("Fetch.disable", {})
        page.close()


def test_closing_the_editor_while_a_held_frames_preview_is_on_its_way_raises_nothing(
        browser: Browser, site: dict[str, Any]) -> None:
    """A preview on its way, the draft changed meanwhile (its preview to be asked next), then the editor closed (its
    draft discarded): when the answer came, the loop went on to ask for the next one and read the draft that was no
    longer there (TypeError, an unhandled rejection)."""
    page = opened(browser, site["url"])
    try:
        page.evaluate("window.__rejections = []; window.addEventListener('unhandledrejection', (e) => "
                      "window.__rejections.push(String(e.reason))); window.addEventListener('error', (e) => "
                      "window.__rejections.push(String(e.message)))")
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"])
        press(page, "#zone-add-box")
        look(page)
        until(page, lambda s: "would be" in s["said"] and "zone-1" in s["said"])
        held_back: list[dict[str, Any]] = []
        page.call("Fetch.enable", PREVIEW_AND_PICTURES)
        press(page, "#zone-hold")
        until(page, lambda s: s["figure"] == "held")
        first = paused_kind(page, "/zones/preview", 10.0, held_back)
        assert first is not None
        page.evaluate("document.querySelectorAll('#frame .zone-handle')[0].focus()")
        page.key("ArrowLeft")  # the next preview is due
        press(page, "#zone-close")
        until(page, lambda s: s["discard"] is False)
        press(page, "#zone-discard")
        until(page, lambda s: not s["open"])
        page.call("Fetch.continueRequest", {"requestId": first["requestId"]})
        assert paused_kind(page, "/zones/preview", 2.0, held_back) is None  # nothing is asked for a closed editor
        time.sleep(0.5)
        assert page.evaluate("window.__rejections") == []
    finally:
        with contextlib.suppress(Exception):
            page.call("Fetch.disable", {})
        page.close()


# ---------------------------------------------------------------- fine adjustment in the camera's own pixels, and the
# recent measured foot points (beta.2 doorway batch, items 3 and 4)

PRECISE = """(() => {
  const $ = (id) => document.getElementById(id);
  const rect = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  const loupe = $('zone-loupe');
  const layer = document.querySelector('#frame svg.zone-marks');
  const lines = $('zone-samples-lines');
  const centre = (id) => { const r = $(id).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
  return {
    what: $('zone-nudge-what').textContent, coarse: $('zone-coarse').checked,
    target: $('zone-nudge-zone').checked ? 'zone' : 'corner',
    labels: [...document.querySelectorAll('[data-nudge]')].map((b) => b.getAttribute('aria-label')),
    disabled: [...document.querySelectorAll('[data-nudge]')].map((b) => b.disabled),
    loupe: {state: loupe.dataset.state || '', pixel: loupe.dataset.pixel || '', corner: loupe.dataset.corner || '', box: rect(loupe),
            size: [loupe.width, loupe.height],
            middle: [...loupe.getContext('2d').getImageData(20, 20, 1, 1).data].slice(0, 3)},
    samples: {text: lines.innerText.replace(/\\s+/g, ' ').trim(), count: lines.dataset.samples || '', box: rect(lines)},
    dots: layer ? [...layer.querySelectorAll('circle.zone-sample')].map((c) => c.dataset.in) : [],
    panel: rect($('zone-editor')), precise: rect($('zone-precise')),
    active: (() => { const b = document.querySelector('#frame .zone-handle[data-active="1"]'); return b ? b.dataset.corner : null; })(),
    zonesRegion: rect(document.querySelector('[data-region=zones]')),
    colours: {ink: getComputedStyle($('zone-nudge-what')).color, ground: getComputedStyle($('zone-editor')).backgroundColor,
              page: getComputedStyle(document.body).backgroundColor},
    at: {right: centre('zone-nudge-right'), left: centre('zone-nudge-left'), up: centre('zone-nudge-up'),
         down: centre('zone-nudge-down'), coarse: centre('zone-coarse'), whole: centre('zone-nudge-zone'),
         next: centre('zone-corner-next'), clear: centre('zone-samples-clear')},
  };
})()"""


def precise(page: Page) -> dict[str, Any]:
    return page.evaluate(PRECISE)


def editing(browser: Browser, site: dict[str, Any], *, mobile: bool = False, theme: str | None = None) -> Page:
    """The page with the editor open and one new box added: corners 0.3 and 0.7 of the picture."""
    url = site["url"] + (f"?theme={theme}" if theme else "")
    if mobile:
        page = browser.page(width=412, height=915, mobile=True)
        page.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 2})
        page.navigate(url)
        assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 30.0), "the page did not load"
        assert wait_until(lambda: page.evaluate("!!document.querySelector('#frame canvas.pic[data-drawn]')"), 30.0)
    else:
        page = opened(browser, url, *site["window"])
    until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
    press(page, "#zones-edit")
    until(page, lambda s: s["open"])
    press(page, "#zone-add-box")
    until(page, lambda s: len(s["handles"]) == 4 and s["corners"][2] == [0.7, 0.7])
    page.evaluate("document.activeElement && document.activeElement.blur()")
    return page


def handle_lies_on_its_corner(shown: dict[str, Any], index: int) -> bool:
    """The corner's handle is drawn where its fractions put it in the picture's own box, whatever that box is."""
    left, top, width, height = box_of(shown)
    x, y = shown["corners"][index]
    at = shown["handles"][index]["at"]
    return abs(at[0] - (left + x * width)) <= 1.5 and abs(at[1] - (top + y * height)) <= 1.5


@pytest.mark.parametrize("site", [None, "wide"], indirect=True, ids=["640x480", "16x9"])
def test_an_arrow_key_moves_a_corner_by_one_pixel_of_the_cameras_own_picture_at_any_shown_size(
        browser: Browser, site: dict[str, Any]) -> None:
    """The step is one pixel of the camera's own picture (640 x 480, or 1280 x 720 sent at half size), not a fraction
    of the picture and not a pixel of the window: the same in Fit, in Actual size, in Focus, after the window is
    resized and on a held frame. The corner's fractions change by exactly that step, the other corners not at all,
    and the handle stays on its corner. Forty steps there and forty back end where they began."""
    wide, high = site["native"]
    page = editing(browser, site)
    try:
        expected = [0.7, 0.7]
        untouched = [[0.3, 0.3], [0.7, 0.3], [0.3, 0.7]]

        def key(name: str, dx: int, dy: int, *, shift: bool = False) -> dict[str, Any]:
            page.evaluate("document.querySelectorAll('#frame .zone-handle')[2].focus()")
            page.key(name, shift=shift)
            steps = 10 if shift else 1
            if dx:
                expected[0] = pixel_step(expected[0], dx * steps, wide)
            if dy:
                expected[1] = pixel_step(expected[1], dy * steps, high)
            shown = until(page, lambda s: s["corners"][2] == expected)
            assert [shown["corners"][i] for i in (0, 1, 3)] == untouched
            return shown

        def check_view(name: str) -> None:
            look(page)
            time.sleep(0.4)
            right = key("ArrowRight", 1, 0)
            assert handle_lies_on_its_corner(right, 2), (name, right["handles"][2], box_of(right))
            down = key("ArrowDown", 0, 1)
            assert handle_lies_on_its_corner(down, 2), name
            said = precise(page)
            assert f"pixel {round(expected[0] * wide)}, {round(expected[1] * high)} of the camera's {wide} x {high} picture" \
                in said["what"], (name, said["what"])
            assert said["active"] == "2" and said["loupe"]["pixel"] == f"{round(expected[0] * wide)},{round(expected[1] * high)}"

        check_view("fit")
        assert expected == [round((round(0.7 * wide) + 1) / wide, 4), round((round(0.7 * high) + 1) / high, 4)]
        press(page, "[data-view=actual]")
        check_view("actual size")
        press(page, "[data-view=fit]")
        page.evaluate("document.getElementById('focus-toggle').click()")
        check_view("focus")
        page.evaluate("document.getElementById('focus-toggle').click()")
        page.viewport(900, 700)
        check_view("a smaller window")
        page.viewport(*site["window"])
        look(page)
        press(page, "#zone-hold")
        until(page, lambda s: s["hold"][0] == "true" and s["player"].startswith("HELD"))
        check_view("a held frame")
        press(page, "#zone-hold")
        until(page, lambda s: s["hold"][0] == "false")
        # the coarse step, with Shift: ten pixels
        before = list(expected)
        key("ArrowLeft", -1, 0, shift=True)
        assert round((before[0] - expected[0]) * wide) == 10
        # no drift: forty steps there and forty back, twice, end on the very same numbers
        here = list(expected)
        for _ in range(2):
            for _ in range(40):
                page.key("ArrowRight")
            for _ in range(40):
                page.key("ArrowLeft")
            for _ in range(40):
                page.key("ArrowUp")
            for _ in range(40):
                page.key("ArrowDown")
        time.sleep(0.5)
        assert editor(page)["corners"][2] == here
    finally:
        page.close()


@pytest.mark.parametrize("site", [None, "wide"], indirect=True, ids=["640x480", "16x9"])
def test_the_arrow_buttons_move_a_corner_or_the_whole_zone_by_pixels_under_a_real_pointer(
        browser: Browser, site: dict[str, Any]) -> None:
    """The same steps without a keyboard: the arrow buttons under a real pointer. They say what they will move and
    by how much, pick the corner, take the coarse step of ten pixels, and move the whole zone with its shape kept."""
    wide, high = site["native"]
    page = editing(browser, site)
    try:
        def click(where: str) -> None:
            page.evaluate("document.getElementById('zone-precise').scrollIntoView({block: 'center', behavior: 'instant'})")
            time.sleep(0.2)
            x, y = precise(page)["at"][where]
            mouse(page, "mouseMoved", x, y)
            mouse(page, "mousePressed", x, y, down=True)
            mouse(page, "mouseReleased", x, y)

        first = precise(page)
        assert first["labels"] == [f"Move corner 1 {way} by 1 pixel" for way in ("up", "left", "right", "down")]
        assert first["disabled"] == [False] * 4 and first["target"] == "corner" and not first["coarse"]
        click("next")
        click("next")  # the third corner: (0.7, 0.7)
        assert "Corner 3 of 4" in precise(page)["what"] and precise(page)["active"] == "2"
        click("right")
        x1 = pixel_step(0.7, 1, wide)
        until(page, lambda s: s["corners"][2] == [x1, 0.7])
        click("down")
        y1 = pixel_step(0.7, 1, high)
        until(page, lambda s: s["corners"][2] == [x1, y1])
        click("coarse")
        coarse = precise(page)
        assert coarse["coarse"] and coarse["labels"][1] == "Move corner 3 left by 10 pixels"
        click("left")
        x2 = pixel_step(x1, -10, wide)
        stepped = until(page, lambda s: s["corners"][2] == [x2, y1])
        assert [stepped["corners"][i] for i in (0, 1, 3)] == [[0.3, 0.3], [0.7, 0.3], [0.3, 0.7]]
        click("coarse")
        # the whole zone: every corner by the same whole pixels, from the pixel its first corner names
        click("whole")
        assert precise(page)["target"] == "zone" and precise(page)["labels"][0] == "Move the whole zone up by 1 pixel"
        start = editor(page)["corners"]
        click("up")
        by = round(pixel_step(start[0][1], -1, high) - start[0][1], 4)
        moved = until(page, lambda s: offsets(s["corners"], start) == {(0.0, by)})
        click("down")
        until(page, lambda s: s["corners"][0][1] == round(round(start[0][1] * high) / high, 4)
              and len(offsets(s["corners"], moved["corners"])) == 1)
    finally:
        page.close()


@pytest.mark.parametrize("site", [None, "wide"], indirect=True, ids=["640x480", "16x9"])
def test_a_finger_moves_a_corner_by_a_pixel_with_the_buttons_and_drags_it_on_the_picture(
        browser: Browser, site: dict[str, Any]) -> None:
    """On a touch screen at a phone's width: a tap on an arrow button moves the corner by one pixel of the camera's
    picture, and a finger on a corner's handle drags it to where the finger goes, in fractions of the picture's own
    box."""
    wide, high = site["native"]
    page = editing(browser, site, mobile=True)
    try:
        def touch(kind: str, x: float, y: float) -> None:
            points = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
            page.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        def tap(where: str) -> None:
            page.evaluate("document.getElementById('zone-precise').scrollIntoView({block: 'center', behavior: 'instant'})")
            time.sleep(0.3)
            x, y = precise(page)["at"][where]
            touch("touchStart", x, y)
            touch("touchEnd", x, y)

        tap("right")
        until(page, lambda s: s["corners"][0] == [pixel_step(0.3, 1, wide), 0.3])
        tap("down")
        tapped = until(page, lambda s: s["corners"][0] == [pixel_step(0.3, 1, wide), pixel_step(0.3, 1, high)])
        assert precise(page)["labels"][2] == "Move corner 1 right by 1 pixel"
        # a finger on the third corner's handle, dragged up and to the left
        left, top, width, height = picture_box(page)
        fx, fy = tapped["corners"][2]
        x0, y0 = left + fx * width, top + fy * height
        x1, y1 = left + 0.55 * width, top + 0.5 * height
        touch("touchStart", x0, y0)
        for step in (0.3, 0.6, 1.0):
            touch("touchMove", x0 + (x1 - x0) * step, y0 + (y1 - y0) * step)
        touch("touchEnd", x1, y1)
        to = [round((x1 - left) / width, 4), round((y1 - top) / height, 4)]
        dragged = until(page, lambda s: s["corners"][2] == to)
        assert dragged["corners"][0] == tapped["corners"][0] and handle_lies_on_its_corner(dragged, 2)
        assert precise(page)["active"] == "2"  # the corner last touched is the one the buttons are about
    finally:
        page.close()


def contrast(a: str, b: str) -> float:
    """The contrast ratio of two colours as the page states them (rgb or rgba)."""
    def luminance(colour: str) -> float:
        parts = [float(part) for part in re.findall(r"[0-9.]+", colour)[:3]]
        linear = [v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_magnified_corner_shows_the_pictures_own_pixels_and_nothing_around_it_moves(
        browser: Browser, site: dict[str, Any], theme: str) -> None:
    """The magnifier draws the picture around the selected corner at a fixed size, in both themes; while samples
    arrive and the draft changes, the editor's panel, the magnifier and the samples' box keep their size, so nothing
    under them moves."""
    page = editing(browser, site, theme=theme)
    try:
        assert wait_until(lambda: precise(page)["loupe"]["state"] == "pictured", 8.0), precise(page)["loupe"]
        first = precise(page)
        assert first["loupe"]["size"] == [176, 176] and first["loupe"]["box"][2:] == [176, 176]
        assert first["loupe"]["pixel"] == "192,144" and first["loupe"]["corner"] == "0"  # corner 1: (0.3, 0.3) of 640 x 480
        assert first["loupe"]["middle"] != [32, 36, 43]  # the picture's own grey, not the empty ground
        ink, ground = first["colours"]["ink"], first["colours"]["ground"]
        assert contrast(ink, ground if "rgba(0, 0, 0, 0)" not in ground else first["colours"]["page"]) >= 4.5, first["colours"]
        dark = contrast("rgb(255, 255, 255)", first["colours"]["page"]) > 4.5
        assert dark is (theme == "dark"), first["colours"]
        # a person walks about: samples arrive; the draft is nudged: the boxes keep their size
        site["tracked"].place(moving)
        sizes = set()
        for step in range(10):
            look(page)  # (this test's camera is processed only for pictures the page asks for, which it does in view)
            page.evaluate("document.querySelectorAll('#frame .zone-handle')[0].focus({preventScroll: true})")
            page.key("ArrowRight")
            time.sleep(0.5)
            now = precise(page)
            sizes.add((tuple(now["loupe"]["box"][2:]), tuple(round(v, 1) for v in now["samples"]["box"][2:]),
                       round(now["panel"][3], 1), round(now["precise"][3], 1)))
        assert len(sizes) == 1, sizes
        assert wait_until(lambda: int(precise(page)["samples"]["count"] or 0) >= 3, 8.0), precise(page)["samples"]
    finally:
        page.close()


@pytest.mark.parametrize("site", ["edge"], indirect=True)
def test_the_editor_compares_recent_foot_points_with_the_active_zones_and_the_draft_as_the_edge_moves_by_pixels(
        browser: Browser, site: dict[str, Any]) -> None:
    """The trial's finding, on the page (a synthetic equivalent): a person stands with the bottom centre of their box
    at pixel row 477 of 480. A doorway drawn with its lower edge at row 476 holds none of the samples; two presses of
    Down on each lower corner put the edge at row 478, and the device says that every sample is inside. The counts
    are the device's, made by the rule's own test, and the dots follow them. Clear samples starts again."""
    site["tracked"].place({1: (box_at(0.50, 0.994), TrackStatus.CONFIRMED)})
    page = editing(browser, site)
    try:
        doorway = [[0.447, 0.9208], [0.5578, 0.9167], [0.5484, 0.9917], [0.4359, 0.9917]]
        for corner, (x, y) in enumerate(doorway):
            for axis, value in ((0, x), (1, y)):
                page.evaluate(f"(() => {{ const i = document.querySelector('#zone-corner-list input[data-corner=\"{corner}\"][data-axis=\"{axis}\"]');"
                              f"i.focus(); i.value = '{value}'; i.dispatchEvent(new Event('change', {{bubbles: true}})); i.blur(); }})()")
        until(page, lambda s: s["corners"] == doorway)
        look(page)

        def compared(inside: str) -> bool:
            now = precise(page)
            count = int(now["samples"]["count"] or 0)
            return (count >= 8 and f"This draft, zone-1: {count if inside == 'all' else 0} of {count} samples inside" in now["samples"]["text"]
                    and len(now["dots"]) == count and set(now["dots"]) == {"1" if inside == "all" else "0"})

        assert wait_until(lambda: compared("none"), 15.0), precise(page)["samples"]
        said = precise(page)["samples"]["text"]
        assert "measured foot points" in said and "newest" in said and "640 x 480 picture" in said
        assert "Active now, Door: 0 of" in said  # a zone this run started with, beside the draft
        assert "within 5 px of the picture's bottom edge" in said and "aim the camera lower" in said
        assert "not a person, not a visit" in said and "accuracy" not in said
        for corner in (2, 3):  # each lower corner two pixel rows down: 476 -> 478
            page.evaluate(f"document.querySelectorAll('#frame .zone-handle')[{corner}].focus()")
            page.key("ArrowDown")
            page.key("ArrowDown")
        lowered = until(page, lambda s: s["corners"][2][1] == 0.9958 and s["corners"][3][1] == 0.9958)
        assert lowered["corners"][2][0] == 0.5484 and lowered["corners"][3][0] == 0.4359  # nothing else moved
        assert wait_until(lambda: compared("all"), 15.0), precise(page)["samples"]
        assert "would change sides if they lay 2 px elsewhere" in precise(page)["samples"]["text"]
        # the operator says the camera was moved: the samples start again
        before = int(precise(page)["samples"]["count"])
        site["tracked"].place({})
        page.evaluate("document.getElementById('zone-samples-clear').scrollIntoView({block: 'center', behavior: 'instant'})")
        press(page, "#zone-samples-clear")
        assert wait_until(lambda: precise(page)["samples"]["count"] == "0", 8.0), (before, precise(page)["samples"])
        cleared = precise(page)
        assert "No measured foot point yet since the samples were cleared" in cleared["samples"]["text"] and cleared["dots"] == []
        assert until(page, lambda s: s["note"].startswith("The samples were cleared"))["corners"] == lowered["corners"]
    finally:
        page.close()


# ---------------------------------------------------------------- a zone's threshold line in the editor (beta.2
# doorway batch, item 5)

LINED = """(() => {
  const layer = document.querySelector('#frame svg.zone-marks');
  const what = document.getElementById('zone-line-what');
  const side = (word) => { const t = layer ? layer.querySelector('text.zone-side-' + word) : null;
    return t ? [Number(t.dataset.x), Number(t.dataset.y)] : null; };
  return {what: what ? what.textContent : '', hidden: ['zone-line-add', 'zone-line-swap', 'zone-line-remove'].map((id) => document.getElementById(id).hidden),
          lines: layer ? [...layer.querySelectorAll('line.zone-line')].map((l) => l.dataset.inside) : [],
          inside: side('inside'), outside: side('outside'),
          ends: [...document.querySelectorAll('#frame .zone-line-handle')].map((b) => { const r = b.getBoundingClientRect();
            return {end: b.dataset.end, label: b.getAttribute('aria-label'), at: [r.left + r.width / 2, r.top + r.height / 2]}; })};
})()"""


def test_a_threshold_line_is_added_checked_swapped_moved_saved_and_removed(browser: Browser, site: dict[str, Any]) -> None:
    """The editor adds a line to a zone, the picture shows it with the words inside and outside placed by the device
    (the rule's own sides), Swap reverses them, its ends are dragged and nudged by a pixel, and Save writes it for the
    next launch. The zone that was not touched stays exactly itself, and a line that is removed is written nowhere."""
    from sentinel.rules.line import Line

    page = editing(browser, site)
    try:
        unlock(page, site["key"])
        look(page)
        first = page.evaluate(LINED)
        assert first["hidden"] == [False, True, True] and first["what"] == "This zone has no threshold line." and not first["lines"]
        press(page, "#zone-line-add")
        assert wait_until(lambda: page.evaluate(LINED)["inside"] is not None, 10.0), page.evaluate(LINED)
        added = page.evaluate(LINED)
        assert added["hidden"] == [True, False, False] and added["lines"] == ["left"]
        assert "Line from A (0.3, 0.3) to B (0.7, 0.3); inside is to the left" in added["what"]
        assert [end["end"] for end in added["ends"]] == ["a", "b"] and "threshold line, end A, x 0.3, y 0.3" in added["ends"][0]["label"]
        line = Line((0.3, 0.3), (0.7, 0.3), "left", 0.01)
        assert line.side(tuple(added["inside"])) == "in" and line.side(tuple(added["outside"])) == "out"  # the rule's sides
        assert added["inside"][1] < 0.3 < added["outside"][1]  # above the line: not where the zone is
        look(page)
        press(page, "#zone-line-swap")
        assert wait_until(lambda: (page.evaluate(LINED)["inside"] or [0, 0])[1] > 0.3, 10.0), page.evaluate(LINED)
        swapped = page.evaluate(LINED)
        assert swapped["lines"] == ["right"] and "inside is to the right" in swapped["what"]
        assert Line((0.3, 0.3), (0.7, 0.3), "right", 0.01).side(tuple(swapped["inside"])) == "in"
        # end B by a real pointer, end A by one pixel of the camera's picture
        left, top, width, height = picture_box(page)
        (bx, by) = next(end["at"] for end in page.evaluate(LINED)["ends"] if end["end"] == "b")
        x1, y1 = left + 0.7 * width, top + 0.45 * height
        mouse(page, "mouseMoved", bx, by)
        mouse(page, "mousePressed", bx, by, down=True)
        for step in (0.3, 0.6, 1.0):
            mouse(page, "mouseMoved", bx + (x1 - bx) * step, by + (y1 - by) * step, down=True)
        mouse(page, "mouseReleased", x1, y1)
        to = [round((x1 - left) / width, 4), round((y1 - top) / height, 4)]
        assert wait_until(lambda: f"to B ({to[0]}, {to[1]})" in page.evaluate(LINED)["what"], 8.0), (to, page.evaluate(LINED)["what"])
        page.evaluate("document.querySelector('#frame .zone-line-handle[data-end=\"a\"]').focus()")
        page.key("ArrowRight")
        ax = pixel_step(0.3, 1, 640)
        assert wait_until(lambda: f"Line from A ({ax}, 0.3)" in page.evaluate(LINED)["what"], 8.0), page.evaluate(LINED)["what"]
        yard_before = site["running"].zones[0].revision
        press(page, "#zone-save")
        until(page, lambda s: s["note"].startswith("Saved for the next launch at "))
        launch = load_config(site["path"], saved_zones=True).zones
        assert [zone.zone_id for zone in launch] == ["Yard", "zone-1"]
        assert launch[0].revision == yard_before and launch[0].line is None  # untouched, and it has no line
        assert (launch[1].line.a, launch[1].line.b, launch[1].line.inside) == ([ax, 0.3], to, "right")
        saved_text = json.loads(site["saved"].read_text())
        assert "line" not in saved_text["zones"][0] and saved_text["zones"][1]["line"]["inside"] == "right"
        # the saved line is the draft's own: nothing reads as changed, and the picture still shows it
        until(page, lambda s: s["list"][1][1].startswith("zone-1 as saved"))
        # removed again: written nowhere
        look(page)
        press(page, "#zone-line-remove")
        assert wait_until(lambda: page.evaluate(LINED)["lines"] == [] and page.evaluate(LINED)["what"] == "This zone has no threshold line.", 8.0)
        press(page, "#zone-save")
        assert wait_until(lambda: "line" not in json.loads(site["saved"].read_text())["zones"][1], 10.0)
        assert load_config(site["path"], saved_zones=True).zones[1].line is None
    finally:
        page.close()


# ---------------------------------------------------------------- beta.2 fix14: the preview after a new zone
# The independent review of 19 December 2026 (finding 8): after "Add a whole-view zone", as after a drawn zone, the
# page goes to the name field, the picture leaves the view, pictures are not asked for while it is out of sight, and
# the device's verdict for the draft comes with a picture: the draft read "Checking the draft…" until the tester
# scrolled back. None of the tests below scrolls the picture back before it expects a verdict, and none waits longer
# than the file's ordinary eight seconds.

SIGHT = """(() => {
  const $ = (id) => document.getElementById(id);
  const pic = document.querySelector('#frame figure.frame .pic');
  const r = pic ? pic.getBoundingClientRect() : null;
  const line = $('zone-draft-verdict'), button = $('zone-show-picture'), name = $('zone-name');
  let ground = null;
  for (let node = line; node && !ground; node = node.parentElement) {
    const colour = getComputedStyle(node).backgroundColor;
    if (colour && colour !== 'rgba(0, 0, 0, 0)' && colour !== 'transparent') ground = colour;
  }
  const n = name.getBoundingClientRect();
  return {
    verdict: line ? line.textContent : null, role: line ? [line.getAttribute('role'), line.getAttribute('aria-live')] : null,
    under: [...document.querySelectorAll('#zone-readout span')].map((span) => span.textContent),  // under the picture
    feet: [...document.querySelectorAll('#frame svg.zone-marks g.zone-foot')].map((m) => [Number(m.dataset.x), Number(m.dataset.y), m.dataset.in]),
    draft: (document.querySelector('#frame svg.zone-marks') || {dataset: {}}).dataset.draft || '',
    show: button ? {hidden: button.hidden, tag: button.tagName, type: button.type, text: button.textContent.trim()} : null,
    picInView: r ? (r.bottom > 0 && r.top < innerHeight) : null, nameInView: n.bottom > 0 && n.top < innerHeight,
    scrollY: Math.round(scrollY), focus: document.activeElement ? document.activeElement.id : '',
    selected: document.activeElement === name ? [name.selectionStart, name.selectionEnd, name.value.length] : null,
    asked: performance.getEntriesByType('resource').filter((e) => e.name.includes('/live/frame')).length,
    ink: line ? getComputedStyle(line).color : null, ground,
    dark: document.documentElement.dataset.theme || '',
  };
})()"""
OUT_OF_SIGHT = "(The picture with this draft is out of sight.)"
NOT_ASKED = ("No verdict for this draft yet: pictures are not asked for while the picture is out of sight. Show the "
             "picture to ask again.")


def sight(page: Page) -> dict[str, Any]:
    return page.evaluate(SIGHT)


def editor_open(browser: Browser, site: dict[str, Any], *, mobile: bool = False, theme: str | None = None) -> Page:
    """The page with the editor open and nothing added, on a desktop window or a phone's (touch) screen."""
    url = site["url"] + (f"?theme={theme}" if theme else "")
    if mobile:
        page = browser.page(width=412, height=915, mobile=True)
        page.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 2})
        page.navigate(url)
        assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 30.0), "the page did not load"
        assert wait_until(lambda: page.evaluate("!!document.querySelector('#frame canvas.pic[data-drawn]')"), 30.0)
    else:
        page = opened(browser, url)
    until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
    press(page, "#zones-edit")
    until(page, lambda s: s["open"])
    return page


def settled(page: Page) -> dict[str, Any]:
    """The page's state once it has stopped moving (a field that takes the keyboard brings the page to it)."""
    seen = sight(page)
    for _ in range(20):
        time.sleep(0.15)
        now = sight(page)
        if now["scrollY"] == seen["scrollY"]:
            return now
        seen = now
    raise AssertionError("the page did not come to rest")


def at_the_button(page: Page, selector: str) -> None:
    """Bring a control of the editor into view and press it, as a tester who has scrolled down to it does."""
    page.evaluate(f"document.querySelector({selector!r}).scrollIntoView({{block: 'center', behavior: 'instant'}})")
    press(page, selector)


def quiet_for(page: Page, seconds: float = 1.5) -> int:
    """How many pictures the page asks for in ``seconds`` from now."""
    page.evaluate("performance.clearResourceTimings()")
    time.sleep(seconds)
    return sight(page)["asked"]


def rename(page: Page, name: str) -> None:
    """The tester types another name into the name field, where they are."""
    page.evaluate("(() => { const n = document.getElementById('zone-name'); n.value = " + json.dumps(name)
                  + "; n.dispatchEvent(new Event('input', {bubbles: true})); })()")


@pytest.mark.parametrize("mobile", [False, True], ids=["desktop", "phone"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_new_whole_view_zone_and_a_change_at_the_fields_get_their_verdict_without_scrolling_back(
        browser: Browser, site: dict[str, Any], mobile: bool, theme: str) -> None:
    """The stuck preview. A whole-view zone is added: the name field has the keyboard and the page is at it. The
    device's verdict for the draft arrives there, in the same words as under the picture, and the line says that the
    picture is out of sight and offers the way back. The tester then changes the draft where they are (another
    name): before, with the picture out of sight no picture was asked for and the draft read "Checking the draft…"
    until they scrolled back. With the verdict shown, no picture is asked for while the picture stays out of sight."""
    page = editor_open(browser, site, mobile=mobile, theme=theme)
    try:
        at_the_button(page, "#zone-add-whole")
        whole = until(page, lambda s: len(s["list"]) == 2 and s["name"] == "whole-view")
        assert whole["focus"] == "zone-name" and "cut off by the picture's bottom edge is still in no zone" in whole["note"]
        there = settled(page)
        assert there["selected"] == [0, 10, 10] and there["nameInView"] is True  # the keyboard is where the tester looks
        assert there["picInView"] is False, there  # the page is at the name field; the picture is above, out of sight
        # the new zone's own verdict comes, and the picture out of sight is then no longer asked for (PAUSED)
        assert wait_until(lambda: "would be IN whole-view" in (sight(page)["verdict"] or "")
                          and "PAUSED" in editor(page)["player"], 8.0), (sight(page), editor(page)["player"])
        first = settled(page)
        # the draft is changed at the fields, with the picture out of sight: the device's verdict for the draft as it
        # is now is drawn for the picture within the ordinary wait, with nothing scrolled back (before: never, until
        # the tester looked at the picture again)
        before = first["draft"]
        rename(page, "Porch")

        def judged() -> bool:
            now = sight(page)
            return now["draft"] != before and [mark[2] for mark in now["feet"] if tuple(mark[:2]) == FOOT] == ["Porch"]

        assert wait_until(judged, 8.0), sight(page)
        # ... and said beside the fields, where the tester is (the lines under the picture are written when it is in
        # sight again: nothing above the tester changes its height meanwhile)
        assert wait_until(lambda: "would be IN Porch" in (sight(page)["verdict"] or ""), 8.0), sight(page)
        renamed = editor(page)
        assert renamed["focus"] == "zone-name" and renamed["name"] == "Porch"
        said = sight(page)
        assert said["role"] == ["status", "polite"]
        assert said["verdict"].startswith("PREVIEW of the draft (not saved, not active; this run's own zones still "
                                          "decide alerts): ") and said["verdict"].endswith(OUT_OF_SIGHT)
        assert said["show"] == {"hidden": False, "tag": "BUTTON", "type": "button", "text": "Show the picture"}
        assert said["scrollY"] == first["scrollY"] and said["picInView"] is False  # nothing moved the page
        assert contrast(said["ink"], said["ground"]) >= 4.5, (said["ink"], said["ground"])
        assert (contrast("rgb(255, 255, 255)", said["ground"]) > 4.5) is (theme == "dark"), said["ground"]
        # out of sight and with its verdict shown, the picture is not asked for: as before the editor needed it
        assert wait_until(lambda: "PAUSED" in editor(page)["player"], 8.0), editor(page)["player"]
        assert quiet_for(page) == 0
        # the way back: the picture, with the keyboard still in the name field
        press(page, "#zone-show-picture")
        until(page, lambda s: sight(page)["picInView"] is True and "LIVE" in s["player"] and previewed(s, "Porch", True))
        back = sight(page)
        assert back["focus"] == "zone-name" and back["show"]["hidden"] is True
        assert OUT_OF_SIGHT not in back["verdict"] and "would be IN Porch" in back["verdict"]
    finally:
        page.close()


def test_a_drawn_zone_keeps_the_picture_in_view_and_the_name_field_takes_the_keyboard(browser: Browser,
                                                                                    site: dict[str, Any]) -> None:
    """A zone drawn on the picture with a pointer: the tester is looking at the picture and goes on looking at it
    (before, the page went to the name field and the zone just drawn was out of sight). The name field has the
    keyboard: what is typed names the zone."""
    page = editor_open(browser, site)
    try:
        press(page, "#zone-draw")
        look(page)
        time.sleep(0.3)
        start = sight(page)
        assert start["picInView"] is True
        drag(page, (0.5, 0.3), (0.9, 0.9))
        drawn = until(page, lambda s: len(s["list"]) == 2 and s["note"].startswith("A zone was drawn."))
        after = settled(page)
        assert after["picInView"] is True and after["focus"] == "zone-name" and drawn["name"] == "zone-1"
        assert abs(after["scrollY"] - start["scrollY"]) < 60  # the page stayed at the picture (the name field is 1000 px on)
        assert after["selected"] == [0, 6, 6]
        shown = until(page, lambda s: previewed(s, "zone-1", True))  # the person stands in it: feet at (0.70, 0.60)
        assert shown["focus"] == "zone-name"
        assert wait_until(lambda: "would be IN zone-1" in (sight(page)["verdict"] or ""), 8.0)
        now = sight(page)
        assert OUT_OF_SIGHT not in now["verdict"] and now["show"]["hidden"] is True and now["picInView"] is True
        page.call("Input.insertText", {"text": "Gate"})
        named = until(page, lambda s: s["name"] == "Gate" and previewed(s, "Gate", True))
        assert named["list"][1][1].startswith("Gate")
    finally:
        page.close()


def test_a_finger_that_draws_a_zone_leaves_the_keyboard_closed_and_the_picture_in_view(browser: Browser,
                                                                                     site: dict[str, Any]) -> None:
    """On a phone the same drawing is made with a finger: the page stays at the picture, and no field takes the
    keyboard (a field that does opens the on-screen keyboard over the picture just drawn on)."""
    page = editor_open(browser, site, mobile=True)
    try:
        def touch(kind: str, x: float, y: float) -> None:
            points = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
            page.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        at_the_button(page, "#zone-draw")
        left, top, width, height = picture_box(page)
        (x0, y0), (x1, y1) = [(left + fx * width, top + fy * height) for fx, fy in ((0.5, 0.3), (0.9, 0.9))]
        touch("touchStart", x0, y0)
        for step in (0.3, 0.6, 1.0):
            touch("touchMove", x0 + (x1 - x0) * step, y0 + (y1 - y0) * step)
        touch("touchEnd", x1, y1)
        until(page, lambda s: len(s["list"]) == 2 and s["note"].startswith("A zone was drawn."))
        after = sight(page)
        assert after["picInView"] is True and after["focus"] != "zone-name", after
        until(page, lambda s: previewed(s, "zone-1", True))
    finally:
        page.close()


def test_pictures_that_bring_no_verdict_are_asked_for_three_times_and_the_line_says_how_to_ask_again(
        browser: Browser, site: dict[str, Any]) -> None:
    """A device that does not answer while the tester is at the fields: the picture stays the old one, out of sight.
    The draft's verdict is asked for with three pictures, no more; the line then says that no verdict is shown, why,
    and how to ask again, and Show the picture asks again."""
    page = editor_open(browser, site)
    try:
        at_the_button(page, "#zone-add-whole")
        assert wait_until(lambda: "would be IN whole-view" in (sight(page)["verdict"] or ""), 8.0), sight(page)
        assert sight(page)["picInView"] is False
        assert wait_until(lambda: "PAUSED" in editor(page)["player"], 8.0)
        page.call("Fetch.enable", LIVE_REQUESTS)
        rename(page, "Porch")
        failed = 0
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            waiting = page.paused(1.0)
            if waiting is None:
                if failed >= 3:
                    break
                continue
            failed += 1
            page.call("Fetch.failRequest", {"requestId": waiting["requestId"], "errorReason": "ConnectionReset"})
        assert failed == 3 and page.paused(2.5) is None  # three pictures for this draft, and not a fourth
        stuck = until(page, lambda s: sight(page)["verdict"] == NOT_ASKED) and sight(page)
        assert stuck["show"]["hidden"] is False and stuck["focus"] == "zone-name"
        assert "would be" not in stuck["verdict"]  # never the verdict of the draft as it was before
        page.call("Fetch.disable", {})
        press(page, "#zone-show-picture")
        until(page, lambda s: previewed(s, "Porch", True))
        assert "would be IN Porch" in sight(page)["verdict"] and sight(page)["picInView"] is True
    finally:
        with contextlib.suppress(Exception):
            page.call("Fetch.disable", {})
        page.close()


def test_an_old_picture_says_so_beside_the_fields(browser: Browser, site: dict[str, Any]) -> None:
    """A stale frame in view: the device stops answering, the picture shown turns old, and the line beside the
    fields carries the picture's own statement that its marks are the old picture's, not of now."""
    page = editor_open(browser, site)
    try:
        at_the_button(page, "#zone-add-whole")
        assert wait_until(lambda: "would be IN whole-view" in (sight(page)["verdict"] or ""), 8.0), sight(page)
        press(page, "#zone-show-picture")
        until(page, lambda s: sight(page)["picInView"] is True and "LIVE" in s["player"])
        page.call("Fetch.enable", LIVE_REQUESTS)
        deadline = time.monotonic() + 12.0
        old = None
        while time.monotonic() < deadline and old is None:
            waiting = page.paused(0.5)
            if waiting is not None:
                page.call("Fetch.failRequest", {"requestId": waiting["requestId"], "errorReason": "ConnectionReset"})
            now = sight(page)  # one reading of the page: the lines under the picture and the line beside the fields
            if now["under"][1:] and now["under"][1].startswith("OLD FRAME"):
                old = now
        assert old is not None, sight(page)["under"]
        assert "OLD FRAME: these are the marks of the old picture shown, not of now." in old["verdict"]
        assert old["verdict"].startswith(old["under"][0])  # the same words as under the picture
    finally:
        with contextlib.suppress(Exception):
            page.call("Fetch.disable", {})
        page.close()


def test_a_held_frame_gives_its_verdict_at_the_fields_and_asks_for_no_picture(browser: Browser,
                                                                            site: dict[str, Any]) -> None:
    """Hold this picture, then a whole-view zone: the page is at the name field and the held picture is out of
    sight. Its verdict for the draft is shown beside the fields, with the statement that the frame is held; a held
    picture is never replaced, so no picture is asked for."""
    page = editor_open(browser, site)
    try:
        look(page)
        time.sleep(0.3)
        at = sight(page)["scrollY"]
        press(page, "#zone-hold")
        until(page, lambda s: s["figure"] == "held")
        # ResourceTiming only lists a request after completion. A request
        # already in flight can finish after Hold and clearResourceTimings.
        held_since = page.evaluate("performance.now()")

        def no_new_frames(seconds: float) -> None:
            time.sleep(seconds)
            assert page.evaluate(
                "performance.getEntriesByType('resource').filter(e => "
                f"e.name.includes('/live/frame') && e.startTime >= {held_since!r}).length"
            ) == 0

        assert sight(page)["scrollY"] == at
        at_the_button(page, "#zone-add-whole")
        held = until(page, lambda s: "would be IN whole-view" in (sight(page)["verdict"] or ""))
        # The draft reply and IntersectionObserver run in different tasks.
        assert wait_until(lambda: (sight(page)["verdict"] or "").endswith(OUT_OF_SIGHT), 1.0), sight(page)
        now = sight(page)
        assert now["picInView"] is False and now["focus"] == "zone-name"
        assert "would be IN whole-view" in now["verdict"] and "HELD FRAME" in now["verdict"]
        assert now["verdict"].endswith(OUT_OF_SIGHT) and now["show"]["hidden"] is False
        assert held["figure"] == "held"
        no_new_frames(1.5)
        rename(page, "Porch")  # the draft changes at the fields: the held frame's own verdict follows
        until(page, lambda s: "would be IN Porch" in sight(page)["verdict"])
        assert editor(page)["figure"] == "held"
        no_new_frames(1.0)
        press(page, "#zone-show-picture")  # and under the held picture, once it is looked at again
        until(page, lambda s: previewed(s, "Porch", True) and s["source"].startswith("HELD FRAME"))
    finally:
        page.close()


def test_a_discarded_draft_says_nothing_and_asks_for_nothing(browser: Browser, site: dict[str, Any]) -> None:
    """The draft is discarded from the fields, with the picture out of sight: the line is empty, the way back is no
    longer offered, the keyboard is on the control that opened the editor, and no picture is asked for a draft that
    is gone."""
    page = editor_open(browser, site)
    try:
        at_the_button(page, "#zone-add-whole")
        assert wait_until(lambda: "would be IN whole-view" in (sight(page)["verdict"] or ""), 8.0), sight(page)
        rename(page, "Porch")
        press(page, "#zone-close")
        until(page, lambda s: s["discard"] is False)  # a changed draft is not closed by accident
        press(page, "#zone-discard")
        closed = until(page, lambda s: not s["open"])
        now = settled(page)  # the keyboard goes back to the control that opened the editor, and the page with it
        assert now["verdict"] == "" and now["show"]["hidden"] is True and closed["focus"] == "zones-edit"
        if not now["picInView"]:
            assert wait_until(lambda: "PAUSED" in editor(page)["player"], 8.0), editor(page)["player"]
            assert quiet_for(page) == 0
        # opened again: the saved zones' verdict, and nothing of the discarded draft
        press(page, "#zones-edit")
        again = until(page, lambda s: s["open"] and len(s["list"]) == 1)
        assert "Porch" not in again["said"] and "Porch" not in (sight(page)["verdict"] or "")
    finally:
        page.close()


# ---------------------------------------------------------------- found by a full suite (20 December, beta.2 fix14)
#
# Since fix14 a zone drawn with a pointer leaves the page at the picture, and the name field, below the window, has
# the keyboard. Typing there makes the browser bring the field to the window, smoothly, a few frames after the letter.
# These tests' look back at the picture was an instant scroll: sent before the page had begun to move it went nowhere
# and stopped nothing, the page travelled on to the field, and the next press landed on the page's bar at its top
# (the packaged journey's drag of a zone it had just named: once in four full suites; its steps alone, 3 of 60 runs,
# none of 60 on the page before fix14, which was at the field already when the name was typed).

PLACES = """(() => {
  const box = (n) => { const r = n.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; };
  return {window: innerHeight, bar: box(document.querySelector('header.topbar'))[1], scrollY: Math.round(scrollY),
          picture: box(document.querySelector('#frame figure.frame .pic')), name: box(document.getElementById('zone-name'))};
})()"""


def test_a_look_back_at_the_picture_straight_after_typing_finds_the_page_at_rest_there(browser: Browser,
                                                                                     site: dict[str, Any]) -> None:
    page = opened(browser, site["url"])
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and s["shapes"])
        press(page, "#zone-draw")
        until(page, lambda s: s["drawing"] == "true")
        drag(page, (0.55, 0.25), (0.85, 0.95))
        until(page, lambda s: len(s["list"]) == 2 and len(s["handles"]) == 4 and s["focus"] == "zone-name")
        for letter in "Door":
            picture_box(page)  # the picture in the middle of the window, the page at rest
            before = page.evaluate(PLACES)
            assert before["name"][0] >= before["window"], before  # the field that has the keyboard is below the window
            page.call("Input.insertText", {"text": letter})
            look(page)  # at once
            places = [page.evaluate(PLACES) for _ in range(6) if not time.sleep(0.2)]
            assert [place["scrollY"] for place in places] == [places[0]["scrollY"]] * 6, places  # at rest for a second
            top, bottom = places[0]["picture"]
            assert before["bar"] <= top and bottom <= before["window"], places[0]  # the whole picture, under the bar
            # a press in the middle of the zone lands on the zone's own shape (not on the page's bar)
            left, top, width, height = box_of(editor(page))
            assert page.evaluate(f"document.elementFromPoint({left + 0.70 * width}, {top + 0.60 * height}).getAttribute('class')"
                                 ) == "zone-grab-shape"
        assert editor(page)["name"] == "Door"
        # what the look back has to wait out: typing does send the page to the field (it is in the window afterwards)
        picture_box(page)
        page.call("Input.insertText", {"text": "s"})
        assert settled(page)["nameInView"] is True
    finally:
        page.close()


# ---------------------------------------------------------------- beta.2 fix15: the name's block in the window (D0b)
#
# The independent review of 20 December 2026, finding 8, and the sheet's D0b: after a zone drawn with a pointer the
# page stays at the picture and the name field has the keyboard; the first typed letter made the browser bring the
# caret to the window's lower edge. In a 1,280 x 900 window the name field then lay at 871 to 909 of 900 and the line
# beside it (the device's answer for the draft, and Show the picture) below the window, until the tester scrolled.
# These tests type as a keyboard does and then read where things are WITHOUT looking back at the picture, scrolling,
# or waiting for anything but the page to stop moving: the name field, the answer line and (when the picture is out
# of sight) Show the picture must be in the visible part of the window, under the page's bar, with the keyboard and
# the caret where they were. The sizes are a test browser's windows: no real phone and no real on-screen keyboard.

NAMING = """(() => {
  const $ = (id) => document.getElementById(id);
  const box = (n) => { const r = n.getBoundingClientRect(); return [r.top, r.bottom, r.left, r.right]; };
  const view = window.visualViewport;
  const name = $('zone-name'), line = $('zone-draft-verdict'), button = $('zone-show-picture');
  const pic = document.querySelector('#frame figure.frame .pic').getBoundingClientRect();
  const top = Math.max(view ? view.offsetTop : 0, document.querySelector('header.topbar').getBoundingClientRect().bottom);
  const bottom = view ? view.offsetTop + view.height : innerHeight;
  const part = Math.min(pic.bottom, bottom) - Math.max(pic.top, top);
  return {top, bottom, width: view ? view.width : innerWidth, name: box(name), line: box(line),
          button: button.hidden ? null : box(button), pictureInSight: pic.bottom > top && pic.top < bottom,
          pictureWhole: part >= 0.9 * Math.min(pic.height, bottom - top),  // nine tenths of it, or of the window's room
          focus: document.activeElement ? document.activeElement.id : '', value: name.value,
          caret: document.activeElement === name ? [name.selectionStart, name.selectionEnd] : null,
          verdict: line.textContent, scrollY: Math.round(scrollY)};
})()"""


def naming(page: Page) -> dict[str, Any]:
    return page.evaluate(NAMING)


def in_window(seen: dict[str, Any], key: str) -> bool:
    """Whether the whole of an element lies in the visible part of the window, under the page's bar."""
    top, bottom, left, right = seen[key]
    return seen["top"] <= top and bottom <= seen["bottom"] and left >= 0 and right <= seen["width"]


def came_to_rest(page: Page) -> dict[str, Any]:
    """What the page shows once it has not moved for six readings (it is read, never moved)."""
    last, still = naming(page), 0
    for _ in range(80):
        time.sleep(0.1)
        now = naming(page)
        still = still + 1 if now["scrollY"] == last["scrollY"] else 0
        last = now
        if still >= 6:
            return now
    raise AssertionError("the page did not come to rest")


def type_letter(page: Page, letter: str) -> None:
    """One key pressed and released, as a keyboard does it (keydown with its text, keyup)."""
    code = ord(letter.upper())
    for kind in ("keyDown", "keyUp"):
        page.call("Input.dispatchKeyEvent", {"type": kind, "key": letter, "code": f"Key{letter.upper()}",
                                             "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code,
                                             **({"text": letter, "unmodifiedText": letter} if kind == "keyDown" else {})})


def click_where_it_is(page: Page, selector: str) -> None:
    """A real pointer press on a control where it is on the screen: nothing is brought into view for it."""
    left, top, right, bottom, inside = page.evaluate(
        f"(() => {{ const r = document.querySelector({selector!r}).getBoundingClientRect(); "
        "return [r.left, r.top, r.right, r.bottom, r.top >= 0 && r.bottom <= innerHeight]; })()")
    assert inside, f"{selector} is not in the window"
    x, y = (left + right) / 2, (top + bottom) / 2
    assert page.evaluate(f"document.elementFromPoint({x}, {y}).closest({selector!r}) !== null"), selector
    mouse(page, "mouseMoved", x, y)
    mouse(page, "mousePressed", x, y, down=True)
    mouse(page, "mouseReleased", x, y)


def drawn_with_the_mouse(browser: Browser, site: dict[str, Any], width: int, height: int, theme: str = "light") -> Page:
    page = opened(browser, site["url"] + f"?theme={theme}", width, height)
    until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
    press(page, "#zones-edit")
    until(page, lambda s: s["open"] and s["shapes"])
    press(page, "#zone-draw")
    until(page, lambda s: s["drawing"] == "true")
    drag(page, (0.5, 0.3), (0.9, 0.9))  # (the tester looks at the picture to draw on it)
    until(page, lambda s: len(s["list"]) == 2 and len(s["handles"]) == 4 and s["focus"] == "zone-name")
    return page


# Wider system fonts and a scrollbar can wrap a verdict by one more line as the name grows.
WINDOWS = [(1280, 900), (1280, 650), (853, 600), (1024, 700), (1101, 700)]  # the review's; "about 650 px high"; 1,280 x 900 at 150 % zoom


@pytest.mark.parametrize("width, height", WINDOWS)
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_after_a_drawn_zone_the_first_typed_letter_leaves_the_name_its_answer_and_the_way_back_in_the_window(
        browser: Browser, site: dict[str, Any], width: int, height: int, theme: str) -> None:
    page = drawn_with_the_mouse(browser, site, width, height, theme)
    try:
        before = came_to_rest(page)
        assert before["focus"] == "zone-name" and before["pictureWhole"] and before["caret"] == [0, 6]
        type_letter(page, "G")
        seen = came_to_rest(page)
        # the name, the answer beside it and (the picture being out of sight) the way back: together, without a scroll
        assert in_window(seen, "name") and in_window(seen, "line"), seen
        assert (seen["button"] is None) == seen["pictureWhole"], seen  # offered unless the picture is there nearly whole
        if seen["button"] is not None:
            assert in_window(seen, "button"), seen
        assert (seen["focus"], seen["value"], seen["caret"]) == ("zone-name", "G", [1, 1])  # no focus jump, the caret kept
        # the answer for the draft as it now is arrives there, though the picture may be out of sight
        assert wait_until(lambda: "would be IN G" in naming(page)["verdict"], 8.0), naming(page)
        answered = came_to_rest(page)  # (an answer of more lines than were kept free may move the block up, once)
        assert in_window(answered, "line") and in_window(answered, "name"), answered
        if answered["button"] is not None:
            assert in_window(answered, "button"), answered
        # a second letter moves nothing: the block is in the window already
        type_letter(page, "a")
        assert wait_until(lambda: "would be IN Ga" in naming(page)["verdict"], 8.0), naming(page)
        more = came_to_rest(page)
        assert more["scrollY"] == answered["scrollY"], (answered, more)
        assert (more["value"], more["caret"], more["focus"]) == ("Ga", [2, 2], "zone-name")
        assert in_window(more, "name") and in_window(more, "line")
        if more["button"] is not None:
            # Show the picture, pressed where it is: the picture is back, the keyboard and the caret are where they were
            click_where_it_is(page, "#zone-show-picture")
            assert wait_until(lambda: naming(page)["button"] is None, 8.0), naming(page)
            back = came_to_rest(page)
            assert back["pictureWhole"] and back["button"] is None, back
            assert (back["focus"], back["caret"], back["value"]) == ("zone-name", [2, 2], "Ga")
            # and the next letter brings the name's block back (the page stayed at the picture until then)
            type_letter(page, "t")
            again = came_to_rest(page)
            assert in_window(again, "name") and in_window(again, "line") and again["value"] == "Gat"
            assert wait_until(lambda: naming(page)["button"] is not None, 8.0), naming(page)
            click_where_it_is(page, "#zone-show-picture")
            assert wait_until(lambda: naming(page)["button"] is None, 8.0), naming(page)
            last = came_to_rest(page)
            assert last["pictureWhole"], last
        # drag accuracy, where the picture now is (it is not looked at again first): the zone moved whole by 0.05
        shown = editor(page)
        left, top, wide, high = box_of(shown)
        x0, y0, x1 = left + 0.70 * wide, top + 0.60 * high, left + 0.75 * wide
        assert 0 <= y0 <= shown["window"][1], ("the zone's middle is not in the window", naming(page), shown["pic"])
        assert page.evaluate(f"document.elementFromPoint({x0}, {y0}).getAttribute('class')") == "zone-grab-shape"
        mouse(page, "mouseMoved", x0, y0)
        mouse(page, "mousePressed", x0, y0, down=True)
        for step in (0.25, 0.5, 0.75, 1.0):
            mouse(page, "mouseMoved", x0 + (x1 - x0) * step, y0, down=True)
        mouse(page, "mouseReleased", x1, y0)
        moved = until(page, lambda s: s["corners"] and abs(s["corners"][0][0] - 0.55) < 0.004)
        assert [round(x - 0.05, 2) for x, _ in moved["corners"]] == [0.5, 0.9, 0.9, 0.5]
        assert [round(y, 2) for _, y in moved["corners"]] == [0.3, 0.3, 0.9, 0.9]
    finally:
        page.close()


@pytest.mark.parametrize("width", [412, 360])
def test_on_a_phone_sized_touch_screen_a_tap_into_the_name_field_and_a_smaller_window_keep_the_block_in_view(
        browser: Browser, site: dict[str, Any], width: int) -> None:
    """A finger draws the zone (the keyboard stays closed, as before), the tester goes to the name field and presses
    into it (emulated, see below); the window then gets shorter, as it does when an on-screen keyboard opens (EMULATED: the test browser's
    window is made 380 px lower, which shortens the layout and the visible window together; a real phone's
    keyboard shortens only the visible part, which the page follows by the same reading), and a letter is committed
    as an on-screen keyboard commits it. The name, its answer and the way back stay in the visible window."""
    page = browser.page(width=width, height=915, mobile=True)
    try:
        page.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 2})
        page.navigate(site["url"])
        assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 30.0), "the page did not load"
        assert wait_until(lambda: page.evaluate("!!document.querySelector('#frame canvas.pic[data-drawn]')"), 30.0)
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"])

        def touch(kind: str, x: float, y: float) -> None:
            points = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
            page.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        at_the_button(page, "#zone-draw")
        left, top, wide, high = picture_box(page)
        (x0, y0), (x1, y1) = [(left + fx * wide, top + fy * high) for fx, fy in ((0.5, 0.3), (0.9, 0.9))]
        touch("touchStart", x0, y0)
        for step in (0.3, 0.6, 1.0):
            touch("touchMove", x0 + (x1 - x0) * step, y0 + (y1 - y0) * step)
        touch("touchEnd", x1, y1)
        until(page, lambda s: len(s["list"]) == 2 and s["note"].startswith("A zone was drawn."))
        assert naming(page)["focus"] != "zone-name"  # a finger's drawing opens no keyboard
        # the tester scrolls down to the name field (their own scroll) and taps into it
        page.evaluate("document.getElementById('zone-name').scrollIntoView({block: 'center', behavior: 'instant'})")
        resting = came_to_rest(page)
        n_top, n_bottom, n_left, n_right = resting["name"]
        x, y = (n_left + n_right) / 2, (n_top + n_bottom) / 2
        assert page.evaluate(f"document.elementFromPoint({x}, {y}).id") == "zone-name", resting
        # The tap is EMULATED by a pointer press at the field's place: this test browser's synthetic touch events
        # do not give a text field the keyboard (tried: touchStart/touchEnd, and a synthesized tap gesture). What is
        # tested is what follows a field taking the keyboard by the tester's own press, on a phone-sized touch page.
        mouse(page, "mouseMoved", x, y)
        mouse(page, "mousePressed", x, y, down=True)
        mouse(page, "mouseReleased", x, y)
        assert wait_until(lambda: naming(page)["focus"] == "zone-name", 5.0), (
            naming(page), page.evaluate("[document.activeElement.id || document.activeElement.tagName, "
                                        f"document.elementFromPoint({x}, {y}).id]"))
        tapped = came_to_rest(page)
        assert in_window(tapped, "name") and in_window(tapped, "line"), tapped
        # the on-screen keyboard: the window is 380 px lower
        page.viewport(width, 915 - 380, mobile=True)
        lower = came_to_rest(page)
        assert lower["bottom"] <= 915 - 380 + 1
        assert in_window(lower, "name") and in_window(lower, "line") and lower["focus"] == "zone-name", lower
        page.evaluate("document.getElementById('zone-name').select()")
        page.call("Input.insertText", {"text": "G"})  # committed, as an on-screen keyboard commits a letter
        typed = came_to_rest(page)
        assert in_window(typed, "name") and in_window(typed, "line"), typed
        assert (typed["value"], typed["caret"], typed["focus"]) == ("G", [1, 1], "zone-name")
        if typed["button"] is not None:
            assert in_window(typed, "button"), typed
        assert wait_until(lambda: "would be IN G" in naming(page)["verdict"], 8.0), naming(page)
        assert in_window(naming(page), "line")
    finally:
        page.close()


def test_with_the_keyboard_alone_a_whole_view_zone_is_named_and_the_picture_brought_back(browser: Browser,
                                                                                       site: dict[str, Any]) -> None:
    """No pointer at all: Tab to Add a whole-view zone, Enter; the name field has the keyboard and its block is in the
    window; a letter; Tab to Show the picture, Enter: the picture is back and the keyboard is in the name field."""
    page = opened(browser, site["url"], 1280, 650)
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and s["shapes"])
        page.evaluate("document.getElementById('zone-hold').focus()")  # (the first control of the editor's row)
        for _ in range(8):
            if page.evaluate("document.activeElement.id") == "zone-add-whole":
                break
            page.key("Tab")
        assert page.evaluate("document.activeElement.id") == "zone-add-whole"
        page.key("Enter")
        until(page, lambda s: len(s["list"]) == 2 and s["focus"] == "zone-name")
        added = came_to_rest(page)
        assert in_window(added, "name") and in_window(added, "line"), added
        type_letter(page, "W")
        seen = came_to_rest(page)
        assert in_window(seen, "name") and in_window(seen, "line"), seen
        assert (seen["value"], seen["caret"], seen["focus"]) == ("W", [1, 1], "zone-name")
        assert wait_until(lambda: "would be IN W" in naming(page)["verdict"], 8.0), naming(page)
        shown = naming(page)
        assert shown["button"] is not None and in_window(shown, "button"), shown
        page.key("Tab")
        assert page.evaluate("document.activeElement.id") == "zone-show-picture"
        page.key("Enter")
        assert wait_until(lambda: naming(page)["button"] is None, 8.0), naming(page)
        back = came_to_rest(page)
        assert back["pictureWhole"] and back["focus"] == "zone-name", back
    finally:
        page.close()


# ---------------------------------------------------------------- whose scroll it is (found by a full suite)
#
# The keeping of the name's block ends when the tester scrolls away. A full suite showed the keyboard-alone test above
# fail once: after Add a whole-view zone the answer line was left below a 650 px window. Read every frame, the page
# did so about one time in two. Two scrolls of the browser's own had been taken for the tester's.


def test_a_scroll_of_the_browsers_own_right_after_the_field_took_the_keyboard_does_not_end_the_keeping(
        browser: Browser, site: dict[str, Any]) -> None:
    """Right after the name field takes the keyboard the browser may move the page a little further by its own rule
    (seen: 8 px, in the frame after). That is not the tester scrolling away: when the device's answer then makes the
    block taller, the block is still kept in the window. The scroll is made here in the same task as the press, which
    is when the browser's own comes; a scroll that the tester makes later still ends the keeping (the tests above)."""
    page = opened(browser, site["url"], 1280, 650)
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and s["shapes"])
        page.evaluate("document.getElementById('zone-add-whole').click(); "
                      "window.scrollBy({top: 8, left: 0, behavior: 'instant'});")
        until(page, lambda s: len(s["list"]) == 2 and s["focus"] == "zone-name")
        assert wait_until(lambda: "would be IN" in naming(page)["verdict"], 8.0), naming(page)  # (three lines high)
        seen = came_to_rest(page)
        assert in_window(seen, "name") and in_window(seen, "line") and seen["focus"] == "zone-name", seen
        if seen["button"] is not None:
            assert in_window(seen, "button"), seen
    finally:
        page.close()


def test_the_browsers_adjustment_when_something_above_grows_does_not_end_the_keeping(
        browser: Browser, site: dict[str, Any]) -> None:
    """When something above the window gets taller, the browser keeps what is on screen in place by changing the
    scroll position. That is not the tester scrolling away either: when the visible window then gets lower (as when
    an on-screen keyboard opens), the name's block is still brought into it. (A tester's scroll never changes where
    the field lies in the document; this one does.)"""
    page = opened(browser, site["url"], 1280, 650)
    try:
        until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
        press(page, "#zones-edit")
        until(page, lambda s: s["open"] and s["shapes"])
        press(page, "#zone-add-whole")
        until(page, lambda s: len(s["list"]) == 2 and s["focus"] == "zone-name")
        assert wait_until(lambda: "would be IN" in naming(page)["verdict"], 8.0), naming(page)
        before = came_to_rest(page)
        assert in_window(before, "name") and in_window(before, "line"), before
        # 60 px more above the picture, which is above the window: the browser moves the scroll position by as much
        page.evaluate("(() => { const frame = document.getElementById('frame'); const more = "
                      "document.createElement('div'); more.style.height = '60px'; "
                      "frame.parentNode.insertBefore(more, frame); })()")
        assert wait_until(lambda: naming(page)["scrollY"] >= before["scrollY"] + 59, 5.0), (before, naming(page))
        moved = came_to_rest(page)
        assert in_window(moved, "name") and in_window(moved, "line") and moved["focus"] == "zone-name", moved
        page.viewport(1280, 650 - 140)  # the visible window gets lower
        lower = came_to_rest(page)
        assert lower["bottom"] <= 650 - 140 + 1
        assert in_window(lower, "name") and in_window(lower, "line") and lower["focus"] == "zone-name", lower
    finally:
        page.close()


# ---------------------------------------------------------------- a phone's keyboard up: 390 x 415 (beta.2 fix16)
#
# On 21 December 2026 a 390 x 415 window (a 390 px wide touch screen with its on-screen keyboard up, emulated) twice
# cut the lower 22 px of Show the picture (it lay at 401 to 437). The name's block (the field, the device's answer
# for the draft, the way back) was taller than the room the window left under the page's bar. Its top came first,
# rightly (the field is never pushed out by its own line), so its last line was what the window cut: the button. The
# answer keeps room free for its longest sentence on a phone (7.5 lines), and that reserve is what can give way.

VERDICT = """(() => {
  const line = document.getElementById('zone-draft-verdict');
  const button = document.getElementById('zone-show-picture');
  const box = (n) => { const r = n.getBoundingClientRect(); return [r.top, r.bottom, r.left, r.right]; };
  const view = window.visualViewport;
  return {bounded: line.dataset.bounded === 'true', maxHeight: line.style.maxHeight, tabIndex: line.tabIndex,
          clientHeight: line.clientHeight, scrollHeight: line.scrollHeight, scrollTop: Math.round(line.scrollTop),
          line: box(line), button: button.hidden ? null : box(button),
          window: [view ? view.width : innerWidth, view ? view.offsetTop + view.height : innerHeight],
          theme: document.documentElement.dataset.theme || '',
          enabled: document.getElementById('zone-enabled').getBoundingClientRect().top};
})()"""

# Keep the original 415 px regression and exercise the lower edge with the keyboard visible.
KEYBOARD_UP = [410, 411, 415, 450, 500]


def phone_page(browser: Browser, site: dict[str, Any], theme: str) -> Page:
    page = browser.page(width=390, height=844, mobile=True)
    page.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 2})
    page.navigate(site["url"] + f"?theme={theme}")
    assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 30.0), "the page did not load"
    assert wait_until(lambda: page.evaluate("!!document.querySelector('#frame canvas.pic[data-drawn]')"), 30.0)
    until(page, lambda s: s["pageEditor"] == "on" and not s["opener"]["disabled"])
    press(page, "#zones-edit")
    until(page, lambda s: s["open"])
    return page


def the_whole_block_is_in_the_window(page: Page, seen: dict[str, Any]) -> dict[str, Any]:
    """The field, its answer and the way back, each whole in the visible window, under the page's bar: nothing of
    the button is cut, by a pixel or by twenty-two."""
    assert in_window(seen, "name") and in_window(seen, "line"), seen
    assert seen["button"] is not None and in_window(seen, "button"), seen
    more = page.evaluate(VERDICT)
    assert more["button"][1] <= more["window"][1] - 7.5, more  # the room's own 8 px under it, as on every side
    return more


@pytest.mark.parametrize("height", KEYBOARD_UP)
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_with_a_phones_keyboard_up_the_way_back_is_in_the_window_whole_after_a_tap_into_the_name(
        browser: Browser, site: dict[str, Any], height: int, theme: str) -> None:
    """A finger draws the zone; the tester scrolls to the name field and presses into it (emulated as in the test of
    the 412 and 360 px screens above); the on-screen keyboard comes up, which leaves a 390 x ``height`` window
    (EMULATED: the test browser's window is made that low); a letter is committed as such a keyboard commits it; the
    device's answer for the draft arrives. Each time the page has come to rest the field, the answer and Show the
    picture are in the window whole, the caret and the keyboard are where they were, and the live picture is still
    asked for."""
    page = phone_page(browser, site, theme)
    try:
        def touch(kind: str, x: float, y: float) -> None:
            points = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
            page.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        at_the_button(page, "#zone-draw")
        left, top, wide, high = picture_box(page)
        (x0, y0), (x1, y1) = [(left + fx * wide, top + fy * high) for fx, fy in ((0.5, 0.3), (0.9, 0.9))]
        touch("touchStart", x0, y0)
        for step in (0.3, 0.6, 1.0):
            touch("touchMove", x0 + (x1 - x0) * step, y0 + (y1 - y0) * step)
        touch("touchEnd", x1, y1)
        until(page, lambda s: len(s["list"]) == 2 and s["note"].startswith("A zone was drawn."))
        page.evaluate("document.getElementById('zone-name').scrollIntoView({block: 'center', behavior: 'instant'})")
        resting = came_to_rest(page)
        n_top, n_bottom, n_left, n_right = resting["name"]
        x, y = (n_left + n_right) / 2, (n_top + n_bottom) / 2
        mouse(page, "mouseMoved", x, y)
        mouse(page, "mousePressed", x, y, down=True)
        mouse(page, "mouseReleased", x, y)
        assert wait_until(lambda: naming(page)["focus"] == "zone-name", 5.0), naming(page)
        came_to_rest(page)
        page.viewport(390, height, mobile=True)  # the on-screen keyboard is up
        lower = came_to_rest(page)
        assert lower["bottom"] <= height + 1 and lower["focus"] == "zone-name", lower
        the_whole_block_is_in_the_window(page, lower)
        page.evaluate("document.getElementById('zone-name').select()")
        page.call("Input.insertText", {"text": "G"})
        typed = came_to_rest(page)
        assert (typed["value"], typed["caret"], typed["focus"]) == ("G", [1, 1], "zone-name"), typed
        the_whole_block_is_in_the_window(page, typed)
        # the live preview goes on: the answer for the draft as it now is arrives, though the picture is out of sight
        assert wait_until(lambda: "would be IN G" in naming(page)["verdict"], 8.0), naming(page)
        answered = came_to_rest(page)
        shown = the_whole_block_is_in_the_window(page, answered)
        assert shown["theme"] == theme and (answered["focus"], answered["caret"]) == ("zone-name", [1, 1])
        # (Whether the answer had to give way depends on the page's fonts: with the test browser's on the reference
        # device it did at 415 and at 450, the two windows that cut the button before. What is required everywhere
        # is above: the whole block in the window.)
        # nothing of the answer is lost where it had to give way: it can be read to its end inside its own box
        if not shown["bounded"]:
            assert shown["maxHeight"] == "" and shown["tabIndex"] == -1, shown
        if shown["bounded"]:
            assert shown["scrollHeight"] > shown["clientHeight"] or shown["maxHeight"], shown
            assert shown["tabIndex"] == 0, shown  # and reached with the keyboard
            assert shown["clientHeight"] >= 40, shown  # two lines of it at least
        # a second letter moves nothing
        page.call("Input.insertText", {"text": "a"})
        assert wait_until(lambda: "would be IN Ga" in naming(page)["verdict"], 8.0), naming(page)
        more = came_to_rest(page)
        assert more["scrollY"] == answered["scrollY"], (answered, more)
        the_whole_block_is_in_the_window(page, more)
        # Show the picture, pressed where it is: the picture comes back and the keyboard stays in the name field
        click_where_it_is(page, "#zone-show-picture")
        assert wait_until(lambda: naming(page)["pictureInSight"], 8.0), naming(page)
        back = came_to_rest(page)
        assert (back["focus"], back["value"], back["caret"]) == ("zone-name", "Ga", [2, 2]), back
        # the keyboard goes down again: the answer has its own room back, and nothing stays bounded
        page.evaluate("document.getElementById('zone-name').blur()")
        page.viewport(390, 844, mobile=True)
        assert wait_until(lambda: not page.evaluate(VERDICT)["bounded"], 5.0), page.evaluate(VERDICT)
        released = page.evaluate(VERDICT)
        assert released["maxHeight"] == "" and released["tabIndex"] == -1, released
    finally:
        page.close()


@pytest.mark.parametrize("height", KEYBOARD_UP)
def test_with_a_phones_keyboard_up_the_keyboard_alone_names_a_zone_with_the_way_back_in_the_window(
        browser: Browser, site: dict[str, Any], height: int) -> None:
    """No pointer: in the low window, Tab to Add a whole-view zone and Enter give the name field the keyboard; a
    letter; the answer arrives. The block is in the window whole each time, and Tab from the field reaches Show the
    picture (through the answer's own box where that had to give way), whose Enter brings the picture back."""
    page = phone_page(browser, site, "light")
    try:
        page.viewport(390, height, mobile=True)
        page.evaluate("document.getElementById('zone-hold').focus()")
        for _ in range(8):
            if page.evaluate("document.activeElement.id") == "zone-add-whole":
                break
            page.key("Tab")
        assert page.evaluate("document.activeElement.id") == "zone-add-whole"
        page.key("Enter")
        until(page, lambda s: len(s["list"]) == 2 and s["focus"] == "zone-name")
        added = came_to_rest(page)
        assert in_window(added, "name") and in_window(added, "line"), added
        type_letter(page, "W")
        seen = came_to_rest(page)
        assert (seen["value"], seen["caret"], seen["focus"]) == ("W", [1, 1], "zone-name"), seen
        assert wait_until(lambda: "would be IN W" in naming(page)["verdict"], 8.0), naming(page)
        answered = came_to_rest(page)
        shown = the_whole_block_is_in_the_window(page, answered)
        for _ in range(2):  # the answer's own box, where it is bounded, then the button
            page.key("Tab")
            if page.evaluate("document.activeElement.id") == "zone-show-picture":
                break
        assert page.evaluate("document.activeElement.id") == "zone-show-picture", (shown, naming(page))
        page.key("Enter")
        assert wait_until(lambda: naming(page)["pictureInSight"], 8.0), naming(page)
        back = came_to_rest(page)
        assert back["focus"] == "zone-name" and back["value"] == "W", back
    finally:
        page.close()


def wheel(page: Page, x: float, y: float, delta: float) -> None:
    page.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": delta})


def test_with_a_phones_keyboard_up_a_deliberate_scroll_is_the_testers_inside_the_answer_and_of_the_page(
        browser: Browser, site: dict[str, Any]) -> None:
    """Two scrolls of the tester's own in the 390 x 415 window. Inside the answer's box (where it had to give way)
    the answer moves and the page does not, and the block stays where it is. Of the page itself: it goes where the
    tester takes it and is not brought back, until the next letter, which brings the block back whole."""
    page = phone_page(browser, site, "light")
    try:
        page.viewport(390, 415, mobile=True)
        at_the_button(page, "#zone-add-whole")
        until(page, lambda s: len(s["list"]) == 2 and s["focus"] == "zone-name")
        type_letter(page, "W")
        assert wait_until(lambda: "would be IN W" in naming(page)["verdict"], 8.0), naming(page)
        answered = came_to_rest(page)
        shown = the_whole_block_is_in_the_window(page, answered)
        top, bottom, left, right = shown["line"]
        if shown["bounded"] and shown["scrollHeight"] > shown["clientHeight"] + 1:
            wheel(page, (left + right) / 2, (top + bottom) / 2, 30)
            assert wait_until(lambda: page.evaluate(VERDICT)["scrollTop"] > 0, 5.0), page.evaluate(VERDICT)
            inside = came_to_rest(page)
            assert inside["scrollY"] == answered["scrollY"], (answered, inside)  # the page did not move
            the_whole_block_is_in_the_window(page, inside)
            assert inside["focus"] == "zone-name" and inside["caret"] == [1, 1]
        # the page itself, taken away by the tester (a wheel over the page's bar side of the window)
        wheel(page, 195, 100, -260)
        assert wait_until(lambda: naming(page)["scrollY"] <= answered["scrollY"] - 200, 5.0), (answered, naming(page))
        away = came_to_rest(page)
        time.sleep(1.2)  # updates of the page come and go: it is not brought back
        still = came_to_rest(page)
        assert still["scrollY"] == away["scrollY"] and still["focus"] == "zone-name", (away, still)
        type_letter(page, "x")  # the next letter is typed into the field: its block comes back, whole
        assert wait_until(lambda: naming(page)["value"] == "Wx", 5.0), naming(page)
        again = came_to_rest(page)
        the_whole_block_is_in_the_window(page, again)
    finally:
        page.close()


@pytest.mark.parametrize("width, height", [(1280, 650), (1280, 900)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_in_a_desktop_window_the_answer_keeps_its_own_height_and_the_block_is_in_the_window(
        browser: Browser, site: dict[str, Any], width: int, height: int, theme: str) -> None:
    """Where the window has room for the whole block nothing is bounded: the answer is as high as its text, no box of
    its own scrolls, and Tab goes from the field straight to Show the picture, as before."""
    page = drawn_with_the_mouse(browser, site, width, height, theme)
    try:
        came_to_rest(page)
        type_letter(page, "G")
        assert wait_until(lambda: "would be IN G" in naming(page)["verdict"], 8.0), naming(page)
        answered = came_to_rest(page)
        assert in_window(answered, "name") and in_window(answered, "line"), answered
        shown = page.evaluate(VERDICT)
        assert not shown["bounded"] and shown["maxHeight"] == "" and shown["tabIndex"] == -1, shown
        assert shown["scrollHeight"] <= shown["clientHeight"] + 1, shown
        if answered["button"] is not None:
            assert in_window(answered, "button"), answered
            page.key("Tab")
            assert page.evaluate("document.activeElement.id") == "zone-show-picture"
    finally:
        page.close()
