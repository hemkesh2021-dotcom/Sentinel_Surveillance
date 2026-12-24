"""Beta.2 S3, first part, in a real browser: the saved polygon and the point the zone rule tests, drawn by the page
over the live picture, lie where the rule's numbers put them, at every size the picture is shown.

The case that matters (the r10 doorway, docs/IMPLEMENTATION_STATUS.md entry 6): a 4:3 camera picture in a 16:9 window.
The picture's element is then wider than the picture, which is shown centred with black bars beside it; a mark placed
by the element's box is off by a tenth of the bar's width and more. Here a synthetic 640x480 picture (one flat grey,
so that the bars and the marks can be found in a screenshot) is shown at several window sizes, in the focus view and
at Actual size, and after each change:

- the picture's own box is found three ways that must agree: in the screenshot's pixels (where the black bars end;
  where the grey begins and ends in a column), from the element's box and the picture's proportions, and as the layer
  the page laid over it;
- every saved corner is at (x * width, y * height) of that box, by the browser's own transform of what is drawn, and
  the doorway's outline is painted there in the screenshot, not where the element's box would put it;
- every point drawn is the point the rule tested on the frame shown (the rule's trace of that frame: the same number;
  the person in the doorway moves a little on every frame, so another frame's marks would not pass), it is inside
  the polygon as drawn exactly when the rule said inside, and the words under the picture say the same.

Also here: the marks follow a resize while no new picture arrives (the picture's and the window's own resize paths),
an old picture's marks are dimmed and named as old, under its caption; a picture whose own frame has no result yet
shows an earlier frame's marks and says so, in a line that keeps its height; the page's first picture (an image,
before the player draws); a person the detector misses; nobody there; no zone at all.

No camera and no model: the person boxes are the test's, given to the real core (tests/support/zone_scene.py).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_harness import Browser, Page, headless_browser, rgb_pixels, wait_until
from status_fixtures import Camera, Runtime
from zone_scene import PICTURE_4X3, Tracked, box_at

from sentinel import status_page
from sentinel.config import parse_config
from sentinel.contracts import FrameRef, TrackStatus
from sentinel.status_page import ZONES_NONE, StatusServer
from sentinel.storage.database import Database

DOORWAY = [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]]
ZONES = [
    {"zone_id": "Doorway", "rule": "restricted", "polygon": DOORWAY, "min_duration_s": 1.0},
    {"zone_id": "All", "rule": "dwell", "polygon": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]},  # the whole view
    {"zone_id": "Mid", "rule": "restricted", "anchor": "center",
     "polygon": [[0.2, 0.2], [0.5, 0.2], [0.5, 0.7], [0.2, 0.7]]},
    {"zone_id": "Yard", "rule": "restricted", "polygon": [[0.05, 0.6], [0.3, 0.6], [0.2, 0.98]], "enabled": False},
]
PEOPLE = {
    1: (box_at(0.70, 0.60), TrackStatus.CONFIRMED),  # feet in the doorway (moved a little on every frame: scene)
    2: (box_at(0.30, 0.90), TrackStatus.CONFIRMED),  # feet left of it; the box's centre is in Mid
    3: (box_at(0.70, 1.00), TrackStatus.CONFIRMED),  # cut off by the picture's bottom edge: in no zone
    4: (box_at(0.45, 0.50), TrackStatus.TENTATIVE),  # not confirmed: not counted
}
STATE = """(() => {
  const pic = document.querySelector('#frame figure.frame .pic');
  const layer = document.querySelector('#frame svg.zone-marks');
  const rect = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  const lines = [...document.querySelectorAll('#zone-readout span')].map((s) => s.textContent);
  const figure = pic ? pic.closest('figure') : null;
  const base = {pressed: document.getElementById('zones-toggle').getAttribute('aria-pressed'),
                said: lines[0] || '', source: lines[1] || '', lines: lines.length,
                readout: rect(document.getElementById('zone-readout')),
                readoutHidden: document.getElementById('zone-readout').hidden, layer: null,
                below: rect(document.querySelector('[data-region=live-facts]'))[1],
                pic: pic ? rect(pic) : null, tag: pic ? pic.tagName : '',
                size: pic ? (pic.tagName === 'CANVAS' ? [pic.width, pic.height] : [pic.naturalWidth, pic.naturalHeight]) : null,
                window: [innerWidth, innerHeight], view: document.documentElement.dataset.view || 'fit',
                focus: document.documentElement.dataset.focus || '',
                player: document.getElementById('player-state').innerText.trim(),
                figure: figure ? (figure.dataset.state || '') : '',
                frame: figure ? (figure.dataset.frameShown || figure.dataset.frame || '') : '',
                picOpacity: pic ? Number(getComputedStyle(pic).opacity) : null,
                layers: document.querySelectorAll('svg.zone-marks').length};
  if (!pic || !layer || !layer.isConnected) return base;
  const matrix = layer.getScreenCTM();
  const at = (x, y) => { const p = new DOMPoint(x, y).matrixTransform(matrix); return [p.x, p.y]; };
  const shapes = [...layer.querySelectorAll('polygon.zone-shape')];
  const zones = {};
  for (const shape of shapes) {
    zones[shape.dataset.zone] = {enabled: shape.dataset.enabled, corners: [...shape.points].map((p) => at(p.x, p.y)),
                                 dashed: getComputedStyle(shape).strokeDasharray !== 'none'};
  }
  const feet = [...layer.querySelectorAll('g.zone-foot')].map((mark) => {
    const ring = mark.querySelector('circle.zone-ring');
    const user = new DOMPoint(ring.cx.baseVal.value, ring.cy.baseVal.value);
    const drawnIn = {};
    for (const shape of shapes) drawnIn[shape.dataset.zone] = shape.isPointInFill(user);
    return {track: Number(mark.dataset.track), state: mark.dataset.state, x: mark.dataset.x, y: mark.dataset.y,
            'in': mark.dataset.in, out: mark.dataset.out, idle: mark.dataset.idle, centre: at(user.x, user.y), drawnIn,
            cased: mark.querySelectorAll('.zone-case').length};
  });
  return {...base, layer: rect(layer), marksFrame: layer.dataset.marks, zones, feet,
          layerOpacity: Number(getComputedStyle(layer).opacity),
          order: [...figure.children].map((c) => c.tagName.toLowerCase() + '.' + (c.getAttribute('class') || '')),
          labels: [...layer.querySelectorAll('text.zone-label')].map((t) => [t.textContent, ...rect(t)]),
          cases: layer.querySelectorAll('polygon.zone-case').length,
          boxes: [...layer.querySelectorAll('rect.zone-person')].map((b) => [Number(b.dataset.track), ...rect(b)])};
})()"""
HOLD = {"patterns": [{"urlPattern": "*/live/frame*"}, {"urlPattern": "*/status.json*"}]}


def scene(frame: FrameRef) -> dict[int, Any]:
    """The test's people on ``frame``: the person in the doorway stands a little elsewhere on every frame."""
    return {**PEOPLE, 1: (box_at(0.66 + 0.002 * (frame.frame_seq % 40), 0.60), TrackStatus.CONFIRMED)}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with headless_browser() as connection:
        yield connection


def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, zones: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    monkeypatch.setattr(status_page, "REFRESH_S", 1)
    Database.open(tmp_path / "sentinel.db").close()
    camera = Camera(picture=PICTURE_4X3, size=(640, 480))  # a real 4:3 picture
    tracked = Tracked(parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": zones}), camera)
    tracked.place(scene)
    stop, running = threading.Event(), threading.Event()
    running.set()

    def frames() -> None:  # ten frames a second, while ``running`` is set (cleared: the camera's picture stands still)
        while not stop.wait(0.1):
            if running.is_set():
                camera.frame(0.1)

    threading.Thread(target=frames, name="fake-camera", daemon=True).start()
    server = StatusServer(0, Runtime().snapshot, tmp_path / "sentinel.db", preview=lambda: camera.preview,
                          zones=lambda: tracked)
    server.start()
    try:
        yield {"url": f"http://127.0.0.1:{server.address[1]}/dashboard", "tracked": tracked, "running": running}
    finally:
        stop.set()
        assert server.stop(3.0)
        camera.preview.close(2.0)


@pytest.fixture
def zoned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    yield from site(tmp_path, monkeypatch, ZONES)


@pytest.fixture
def unzoned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    yield from site(tmp_path, monkeypatch, [])


def opened(browser: Browser, url: str, width: int, height: int, *, live: bool = True) -> Page:
    page = browser.page(width=width, height=height)
    if not live:  # the player's pictures and the page's updates are held from the start
        page.call("Fetch.enable", HOLD)
    page.navigate(url)
    assert wait_until(lambda: page.evaluate("document.readyState") == "complete", 30.0), "the page did not load"
    if live:
        assert wait_until(lambda: page.evaluate(
            "!!document.querySelector('#frame canvas.pic[data-drawn]') && "
            "document.getElementById('player-state').innerText.trim() === 'LIVE'"), 30.0), "no live picture"
    assert wait_until(lambda: not page.evaluate("document.documentElement.classList.contains('enter')"), 3.0)
    return page


def state(page: Page) -> dict[str, Any]:
    return page.evaluate(STATE)


def press(page: Page, selector: str) -> None:
    page.evaluate(f"document.querySelector({selector!r}).click()")


def resize(page: Page, width: int, height: int) -> None:
    page.viewport(width, height)
    assert wait_until(lambda: state(page)["window"] == [width, height], 3.0)


def into_view(page: Page, selector: str, *, whole: bool = True) -> None:
    """Scrolls the page until the element is in the middle of the window. Where the page lies under the window
    changes nothing of the picture's size, of its bars or of the marks on it. ``whole``: the element is then inside
    the window from its top to its bottom, so that a screenshot of the window shows every row of it."""
    top, bottom, high = page.evaluate(
        f"(() => {{ const e = document.querySelector({selector!r});"
        " e.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});"
        " const r = e.getBoundingClientRect(); return [r.top, r.bottom, innerHeight]; })()")
    assert not whole or (top >= 0 and bottom <= high), (selector, top, bottom, high)


def box_from_element(shown: dict[str, Any]) -> tuple[float, float, float, float]:
    """The picture's own box, from its element's box and its proportions (object-fit: contain, centred). The same
    arithmetic as the page's: what checks it is the screenshot (Shot)."""
    left, top, width, height = shown["pic"]
    wide, high = shown["size"]
    scale = min(width / wide, height / high)
    return left + (width - wide * scale) / 2, top + (height - high * scale) / 2, wide * scale, high * scale


class Shot:
    """A screenshot of the window, read by pixel. Independent of the page's arithmetic and of the test's: the
    picture's element is black behind the picture (the bars), the synthetic picture one grey, the zones' outline
    yellow, a point in a zone a green disc."""

    def __init__(self, page: Page, shown: dict[str, Any]) -> None:
        self.wide, self.high = shown["window"]
        self.png = page.screenshot(view=True)  # taken now; read later (reading takes seconds, the picture is live for 2)
        self._pixels: list[tuple[int, int, int]] | None = None

    @property
    def pixels(self) -> list[tuple[int, int, int]]:
        if self._pixels is None:
            self._pixels = rgb_pixels(self.png)
            assert len(self._pixels) == self.wide * self.high
        return self._pixels

    def at(self, x: float, y: float) -> tuple[int, int, int] | None:
        x, y = round(x), round(y)
        return self.pixels[y * self.wide + x] if 0 <= x < self.wide and 0 <= y < self.high else None

    def seen(self, y: float) -> bool:
        return 0 <= round(y) < self.high

    def across(self, shown: dict[str, Any]) -> tuple[int, int]:
        """Where the picture begins and ends in the row a tenth down its element: all that is not the black bar."""
        left, top, width, height = shown["pic"]
        row = round(top + height * 0.1)
        assert self.seen(row), "the row measured is not in the window"
        inside = [x for x in range(max(0, round(left)), min(self.wide, round(left + width))) if max(self.at(x, row)) > 40]
        assert inside and inside == list(range(inside[0], inside[-1] + 1)), "the picture's row is not one run of pixels"
        return inside[0], inside[-1] + 1

    def down(self, x: float, top: float, bottom: float) -> tuple[int, int | None]:
        """Where the picture's grey begins and (if the window shows it) ends in the column at ``x``."""
        def grey(pixel: tuple[int, int, int] | None) -> bool:  # the picture's grey, also under a zone's faint tint
            return pixel is not None and all(90 < channel < 180 for channel in pixel)

        rows = [y for y in range(max(0, round(top) - 12), min(self.high, round(bottom) + 12)) if grey(self.at(x, y))]
        assert rows, "no picture pixels in the measured column"
        return rows[0], rows[-1] + 1 if self.seen(bottom + 12) else None

    def yellow(self, x: float, y: float) -> bool:
        """The zones' outline (#ffe600) at ``x`` or a pixel beside it, in row ``y``."""
        return any(p is not None and p[0] > 180 and p[1] > 160 and p[2] < 110
                   for p in (self.at(x + d, y) for d in (-1, 0, 1)))

    def green(self, x: float, y: float) -> bool:
        pixel = self.at(x, y)
        return pixel is not None and pixel[1] > pixel[0] + 40 and pixel[1] > pixel[2] + 40


def near(a: float, b: float, by: float = 0.05) -> bool:
    return abs(a - b) <= by


def decided(tracked: Tracked, token: str) -> list[Any]:
    return [d for d in tracked.decisions[token] if d.anchor is not None]


def words(decisions: list[Any]) -> str:
    """The first line under the picture, for the rule's decisions on a frame: its first three people, then the rest."""
    said = []
    for track in (1, 2, 3):
        own = {d.zone_id: d for d in decisions if d.track.track_id == track}
        foot = own["Doorway"].anchor
        said.append(f"#{track} foot ({foot[0]:.3f}, {foot[1]:.3f}): " + ", ".join(
            f"{'IN' if own[zone].inside else 'OUT of'} {zone}" for zone in ("Doorway", "All", "Mid")))
    return "; ".join(said) + "; and 1 more."


def check_marks(shown: dict[str, Any], tracked: Tracked, label: str) -> None:
    """Every saved corner and every tested point as drawn, against the configuration and the rule's own trace of the
    frame whose result is drawn. DOM geometry only (the browser's own transform of what it draws)."""
    left, top, width, height = box = box_from_element(shown)
    assert all(near(a, b) for a, b in zip(shown["layer"], box)), (label, shown["layer"], box)
    # every saved corner, enabled or not, at (x * width, y * height) of the picture's own box
    assert list(shown["zones"]) == ["Doorway", "All", "Mid", "Yard"] and shown["cases"] == 4
    for zone in ZONES:
        drawn = shown["zones"][zone["zone_id"]]
        assert drawn["enabled"] == ("0" if zone.get("enabled") is False else "1")
        assert drawn["dashed"] is (zone.get("enabled") is False)  # a disabled zone is told apart by its line too
        assert len(drawn["corners"]) == len(zone["polygon"])
        for (x, y), (sx, sy) in zip(zone["polygon"], drawn["corners"]):
            assert near(sx, left + x * width) and near(sy, top + y * height), (label, zone["zone_id"], (x, y), (sx, sy))
    names = [name for name, *_ in shown["labels"]]
    assert names == ["Doorway", "All", "Mid", "Yard (disabled)"]
    for name, x, y, w, h in shown["labels"]:  # every name inside the picture
        assert x >= left - 0.5 and x + w <= left + width + 0.5 and y >= top - 0.5, (label, name, (x, y, w, h))
    # every point drawn is the rule's, of the frame whose result is drawn, and is in the drawn polygon exactly when
    # the rule said so
    decisions = decided(tracked, shown["marksFrame"])
    assert len(decisions) == 12  # four people, three enabled zones
    marks = {(mark["track"], float(mark["x"]), float(mark["y"])): mark for mark in shown["feet"]}
    assert len(marks) == len(shown["feet"]) == 8  # each person: the bottom centre (Doorway, All) and the centre (Mid)
    for decision in decisions:
        mark = marks[decision.track.track_id, decision.anchor[0], decision.anchor[1]]  # the same number, exactly
        zone = decision.zone_id
        assert (zone in mark["in"].split()) is decision.inside and (zone in mark["out"].split()) is not decision.inside
        assert mark["idle"] == "" and mark["cased"] == 2
        sx, sy = mark["centre"]
        assert near(sx, left + decision.anchor[0] * width) and near(sy, top + decision.anchor[1] * height), (label, mark)
        if decision.anchor[1] < 1.0:  # (a point on the drawn outline itself is the browser's to classify either way)
            assert mark["drawnIn"][zone] is decision.inside, (label, zone, mark)
        assert mark["state"] == ("uncounted" if not decision.confirmed else "in" if mark["in"] else "out"), (label, mark)
    cut = next(d for d in decisions if d.track.track_id == 3 and d.zone_id == "All")
    mark = marks[3, cut.anchor[0], cut.anchor[1]]  # cut off by the bottom edge: outside the doorway and the whole view
    assert cut.anchor[1] == 1.0 and cut.inside is False
    assert mark["state"] == "out" and mark["out"].split() == ["Doorway", "All"] and mark["in"] == ""
    assert near(mark["centre"][1], top + height)
    assert sorted(track for track, *_ in shown["boxes"]) == [1, 2, 3, 4], (label, shown["boxes"])
    for track, x, y, w, h in shown["boxes"]:
        person = next(d.box for d in decisions if d.track.track_id == track)
        assert near(x, left + person.x1 * width) and near(y, top + person.y1 * height), (label, track)
        assert near(w, (person.x2 - person.x1) * width) and near(h, (person.y2 - person.y1) * height), (label, track)
    assert shown["said"] == words(decisions) and shown["lines"] == 2, (label, shown["said"])


def check_alignment(page: Page, served: dict[str, Any], label: str, *, bars: float | None = None, pixels: bool = True,
                    own: bool = True) -> dict[str, Any]:
    """The whole claim, for the live picture as it is shown now. Returns the state it was checked on, with the width
    of the bar beside the picture (``bar``). ``bars``: the least bar expected, in pixels (0: none at all).
    ``pixels``: False where the picture is not wholly in the window's width, so that a screenshot cannot show where
    it begins and ends. ``own``: the marks are of the very frame shown."""
    tracked = served["tracked"]

    def ready(shown: dict[str, Any]) -> bool:
        return bool(shown["layer"] and len(shown["feet"]) == 8 and shown["marksFrame"] in tracked.decisions
                    and (shown["marksFrame"] == shown["frame"]) is own and shown["player"] == "LIVE"
                    and shown["picOpacity"] == 1 and shown["layerOpacity"] == 1
                    and all(near(a, b) for a, b in zip(shown["layer"], box_from_element(shown))))

    def settled() -> tuple[dict[str, Any], Shot | None] | None:
        """The state, once the layout has stopped moving (the sidebar and the focus view change size over a moment),
        with a screenshot taken while the same picture stood still and was live."""
        before = state(page)
        time.sleep(0.3)
        if not ready(before) or state(page)["pic"] != before["pic"]:
            return None
        served["running"].clear()  # the camera's picture stands still for the screenshot (it stays live for 2 s)
        try:
            time.sleep(0.35)  # a picture already on its way is drawn
            first = state(page)
            shot = Shot(page, first) if pixels else None
            after = state(page)
        finally:
            served["running"].set()
        if (ready(first) and ready(after) and after["pic"] == first["pic"] == before["pic"]
                and after["frame"] == first["frame"]):
            return after, shot
        return None

    found = None
    deadline = time.monotonic() + 40.0
    while found is None and time.monotonic() < deadline:
        found = settled()
    assert found is not None, (label, "the picture and its marks did not settle", state(page))
    shown, shot = found
    page.save_screenshot(f"zone-view-{label}", view=True)
    left, top, width, height = box = box_from_element(shown)
    assert shown["size"] == [640, 480] and shown["tag"] == "CANVAS" and shown["layers"] == 1
    check_marks(shown, tracked, label)
    bar = left - shown["pic"][0]
    if bars:
        assert bar >= bars, (label, bar, shown["pic"])
    elif bars == 0:
        assert near(bar, 0, 0.5), (label, bar)
    if shot is not None:
        # the picture's own box in the screenshot: where the bars end (within two pixels: the whole-view zone's 2 px
        # outline is centred on the picture's edge, so one pixel of it lies on the bar, and the edge itself can fall
        # inside a pixel), and where its grey begins and ends in a column near its right edge (the outline again)
        first, last = shot.across(shown)
        assert abs(first - left) <= 2 and abs(last - (left + width)) <= 2, (label, first, last, box)
        up, down = shot.down(left + 0.97 * width, top, top + height)
        assert abs(up - top) <= 4 and (down is None or abs(down - (top + height)) <= 4), (label, up, down, box)
        # what is painted: the doorway's left edge, in a row where nothing else crosses it, is yellow at the picture's
        # (x * width), and not where the element's box would put it
        row = top + 0.36 * height  # (below the zone's name, which is yellow too)
        if shot.seen(row):
            assert shot.yellow(left + 0.55 * width, row), (label, "the doorway's outline is not painted in its place")
            naive = shown["pic"][0] + 0.55 * shown["pic"][2]
            if bar >= 40:
                assert abs(naive - (left + 0.55 * width)) >= 4 and not shot.yellow(naive, row), (label, naive)
        # ... and the point of the person in the doorway is a green disc there (sampled two pixels from its centre:
        # clear of the cross through the centre and of the ring around the disc, wherever the centre falls in a pixel).
        # (25 December 2026) The third person's box is drawn after this disc, with a dark casing 4.5 px wide, and the
        # point stands inside that box, a little elsewhere on every frame: in a picture narrower than about 400 px
        # the box's right edge came within the casing's reach of a sample taken on its side (two frames of forty at
        # 800 x 450). The sample is taken on the side of that box's centre, still two pixels from each arm of the cross.
        point = next(d.anchor for d in decided(tracked, shown["marksFrame"])
                     if d.track.track_id == 1 and d.zone_id == "Doorway")
        if shot.seen(top + point[1] * height + 2):
            later = PEOPLE[3][0]
            side = -2 if point[0] > (later.x1 + later.x2) / 2 else 2
            assert shot.green(left + point[0] * width + side, top + point[1] * height + 2), (
                label, "no disc at the point", point, shown["marksFrame"], shown["frame"],
                [shot.at(left + point[0] * width + dx, top + point[1] * height + 2) for dx in range(-12, 13, 2)])
            assert not shot.green(left + point[0] * width + side, top + point[1] * height - 40), label
    return {**shown, "bar": bar, "painted": shot is not None and shot.seen(top + 0.36 * height)}


def test_the_drawn_polygon_and_tested_point_line_up_with_the_rule_at_every_size_of_a_4_3_picture(
        browser: Browser, zoned: dict[str, Any]) -> None:
    tracked = zoned["tracked"]
    page = opened(browser, zoned["url"], 1600, 900)  # a 16:9 window
    try:
        before = state(page)
        assert before["pressed"] == "false" and before["layer"] is None and before["readoutHidden"] is True
        press(page, "#zones-toggle")
        first = check_alignment(page, zoned, "16x9-1600", bars=0)  # here the panel is narrow enough: no bars
        assert first["pressed"] == "true" and first["readoutHidden"] is False and first["painted"]
        assert first["source"] == "Tracking result of this picture's own frame."
        assert first["order"][:2] == ["canvas.pic", "svg.zone-marks"]  # the layer: on the picture, under its captions
        # the window is resized while the marks are shown, and they follow the picture. In this smaller 16:9 window
        # the picture is capped in height and its element is wider than it: bars beside the 4:3 picture
        resize(page, 1024, 576)
        barred = check_alignment(page, zoned, "16x9-1024", bars=30)
        assert barred["painted"]
        # the focus view caps the height further: wider bars
        press(page, "#focus-toggle")
        assert wait_until(lambda: state(page)["focus"] == "live", 3.0)
        focused = check_alignment(page, zoned, "16x9-1024-focus", bars=80)
        assert focused["bar"] > barred["bar"] and focused["painted"]
        resize(page, 800, 450)  # each bar wider than half the picture
        # (25 December 2026) Where the default sans-serif font is a wide one (DejaVu Sans on the hosted runner), the
        # text above the picture wraps into more lines, and in this small window the picture then begins at 383 px
        # of 450: the rows read in the screenshot lay below the window, the pixel checks were skipped, and
        # "painted" said so. The picture is brought into the window for this check, and the page is put back.
        home = page.evaluate("window.scrollY")
        into_view(page, "#frame canvas.pic")
        narrow = check_alignment(page, zoned, "16x9-800-focus", bars=150)
        assert narrow["bar"] > narrow["pic"][2] / 4 and narrow["painted"]
        page.evaluate(f"window.scrollTo({{top: {home}, behavior: 'instant'}})")
        # a large 16:9 window with the sidebar collapsed to its rail: whatever bars there are, the marks are in place
        resize(page, 1920, 1080)
        press(page, "#rail-toggle")
        check_alignment(page, zoned, "16x9-1920-focus-rail")
        press(page, "#rail-toggle")
        # out of the focus view, in a square window: the picture fills its element (no bars), and the marks follow
        press(page, "#focus-toggle")
        page.viewport(1000, 1000)
        assert wait_until(lambda: state(page)["focus"] == "" and state(page)["window"] == [1000, 1000], 3.0)
        check_alignment(page, zoned, "square-1000", bars=0)
        # Actual size: the picture at its own 640x480 pixels
        page.viewport(1366, 768)
        press(page, "button[data-view=actual]")
        assert wait_until(lambda: state(page)["view"] == "actual", 3.0)
        # (wider than its panel here: its right part is scrolled out of sight inside its frame, so no screenshot)
        actual = check_alignment(page, zoned, "16x9-1366-actual", bars=0, pixels=False)
        assert near(actual["pic"][2], 640, 0.01) and near(actual["pic"][3], 480, 0.01)
        # ... and in a window smaller than the picture, scrolled inside its frame
        resize(page, 520, 420)
        # (with the wide font the whole player lies below this window, and a player out of the window pauses: the
        # frame is brought into it, which leaves the frame's own sideways scroll alone; it is taller than the window)
        into_view(page, "#frame figure.frame", whole=False)
        page.evaluate("document.querySelector('#frame figure.frame').scrollTo({left: 70, top: 0, behavior: 'instant'})")
        assert page.evaluate("document.querySelector('#frame figure.frame').scrollLeft") > 30
        scrolled = check_alignment(page, zoned, "small-520-actual-scrolled", pixels=False)
        assert near(scrolled["pic"][2], 640, 0.01) and scrolled["pic"][0] < 0  # part of it is scrolled out to the left
        # the person in the doorway steps out of it: the next picture's point is the rule's new one, drawn outside
        press(page, "button[data-view=fit]")
        page.viewport(1600, 900)
        page.evaluate(f"window.scrollTo({{top: {home}, behavior: 'instant'}})")
        tracked.place({**PEOPLE, 1: (box_at(0.52, 0.60), TrackStatus.CONFIRMED)})
        assert wait_until(lambda: "OUT of Doorway, IN All" in state(page)["said"].split(";")[0], 8.0), state(page)
        stepped = check_alignment(page, zoned, "16x9-1600-stepped-out", bars=0)
        [decision] = [d for d in decided(tracked, stepped["marksFrame"]) if d.track.track_id == 1 and d.zone_id == "Doorway"]
        assert decision.inside is False and stepped["said"].startswith("#1 foot (0.520, 0.600): OUT of Doorway, IN All")
        # switched off: the layer is gone, the picture is as it was
        press(page, "#zones-toggle")
        assert wait_until(lambda: state(page)["layer"] is None, 3.0)
        after = state(page)
        assert after["pressed"] == "false" and after["readoutHidden"] is True and after["layers"] == 0
        assert after["player"] == "LIVE"
    finally:
        page.close()


def test_the_marks_follow_a_resize_with_no_new_picture_and_an_old_picture_s_marks_are_named_and_dimmed(
        browser: Browser, zoned: dict[str, Any]) -> None:
    """With the pictures and the page's updates held (as when the device cannot be reached), nothing redraws the
    layer but its own watch of the picture's and the window's size: the marks still follow every resize. The picture
    then is an old one: its marks dim with it, lie under its caption, and the words say that they are the old
    frame's. When pictures come again, so do current marks."""
    tracked = zoned["tracked"]
    page = opened(browser, zoned["url"], 1600, 900)
    try:
        press(page, "#zones-toggle")
        check_alignment(page, zoned, "held-before", bars=0)
        page.call("Fetch.enable", HOLD)  # every further picture and status request waits, unanswered
        time.sleep(0.5)  # (a picture already on its way is drawn)
        held = state(page)
        for step, change in enumerate((lambda: resize(page, 1024, 576), lambda: press(page, "#focus-toggle"),
                                       lambda: resize(page, 800, 450), lambda: press(page, "#rail-toggle"),
                                       lambda: press(page, "button[data-view=actual]"))):
            change()

            def followed() -> bool:
                shown = state(page)
                return bool(shown["layer"]) and all(near(a, b) for a, b in zip(shown["layer"], box_from_element(shown)))

            assert wait_until(followed, 4.0), (step, state(page))
            time.sleep(0.4)  # the focus view and the rail change size over a moment
            assert wait_until(followed, 4.0), (step, state(page))
            shown = state(page)
            assert shown["frame"] == held["frame"] and shown["marksFrame"] == held["marksFrame"], step  # no new picture
            assert shown["pic"] != held["pic"] or step == 3, (step, shown["pic"])  # the picture's box did change
            check_marks(shown, tracked, f"held-{step}")
        # the picture is now an old one (the player gave up asking after its limit)
        assert wait_until(lambda: state(page)["figure"] in ("failed", "retained"), 12.0), state(page)
        old = state(page)
        assert old["player"] != "LIVE" and old["frame"] == held["frame"]
        assert old["source"] == "OLD FRAME: these are the marks of the old picture shown, not of now."
        assert old["picOpacity"] == pytest.approx(0.3) and old["layerOpacity"] == pytest.approx(0.3)  # dimmed together
        assert old["order"] == ["canvas.pic", "svg.zone-marks", "figcaption.pic-old", "figcaption.kept"]
        assert page.evaluate("getComputedStyle(document.querySelector('#frame figcaption.kept')).display") == "flex"
        assert page.evaluate("Number(getComputedStyle(document.getElementById('zone-readout')).opacity)") < 1
        check_marks(old, tracked, "held-old")  # still the old frame's own marks, in place
        # pictures come again
        page.call("Fetch.disable", {})
        press(page, "button[data-view=fit]")
        resize(page, 1600, 900)
        again = check_alignment(page, zoned, "held-after")
        assert again["frame"] != held["frame"] and again["source"] == "Tracking result of this picture's own frame."
        assert again["layerOpacity"] == 1
    finally:
        page.close()


def test_a_picture_whose_own_frame_has_no_result_yet_shows_an_earlier_frame_s_marks_and_says_so(
        browser: Browser, zoned: dict[str, Any]) -> None:
    """In a run the live view takes a frame before the tracker has processed it, so a picture can come with an
    earlier frame's result. Its marks are drawn where that frame's numbers put them, the line under them says that
    they are an earlier frame's, and the lines keep their height from picture to picture, whichever of the two they
    say (the words change length only when the people do)."""
    tracked = zoned["tracked"]
    page = opened(browser, zoned["url"], 1600, 900)
    try:
        press(page, "#zones-toggle")
        own = check_alignment(page, zoned, "own-frame", bars=0)
        tracked.late = True
        late = check_alignment(page, zoned, "earlier-frame", bars=0, own=False, pixels=False)
        assert late["marksFrame"] != late["frame"]
        assert late["source"] == "Tracking result of an earlier frame, about 100 ms before this picture."
        heights, tops = {round(own["readout"][3], 1), round(late["readout"][3], 1)}, {round(own["below"], 1), round(late["below"], 1)}
        for index in range(12):  # own and earlier results in turn: nothing under the lines moves
            tracked.late = index % 2 == 0
            time.sleep(0.25)
            shown = state(page)
            heights.add(round(shown["readout"][3], 1))
            tops.add(round(shown["below"], 1))
            assert shown["lines"] == 2
        assert len(heights) == 1 and len(tops) == 1, (heights, tops)
        assert own["readout"][3] >= 2 * 0.86 * 16 * 1.5 - 1  # room for its two lines
    finally:
        page.close()


def test_a_missed_person_is_shown_as_not_detected_and_an_empty_scene_as_empty(browser: Browser, zoned: dict[str, Any]) -> None:
    """The detector stops finding everyone: for the tracks' last second the boxes are their last detections', shown
    as not detected on the frame and not counted (the rule counts each detection once); then nobody is there, and the
    zones stay."""
    tracked = zoned["tracked"]
    page = opened(browser, zoned["url"], 1600, 900)
    try:
        press(page, "#zones-toggle")
        check_alignment(page, zoned, "before-missed", bars=0)
        tracked.place({})

        def missed() -> bool:
            shown = state(page)
            return bool(shown.get("feet")) and all(mark["state"] == "uncounted" for mark in shown["feet"])

        assert wait_until(missed, 5.0), state(page)
        shown = state(page)
        assert "#1 foot (" in shown["said"] and "not counted, not detected on this frame (the box of its last detection)" in shown["said"]
        assert " IN " not in shown["said"] and len(shown["boxes"]) == 4
        assert wait_until(lambda: state(page).get("said") == "No person box on this frame.", 8.0), state(page)
        empty = state(page)
        assert empty["feet"] == [] and empty["boxes"] == [] and list(empty["zones"]) == ["Doorway", "All", "Mid", "Yard"]
        assert empty["source"] == "Tracking result of this picture's own frame." and empty["lines"] == 2
    finally:
        page.close()


def test_the_zones_are_drawn_on_the_page_s_first_picture_before_any_live_picture(browser: Browser, zoned: dict[str, Any]) -> None:
    """The page as served shows its first picture as an image; the player replaces it once its own pictures come.
    With those held, Zones draws the saved zones on that image's own box (no person box yet, and it says why); when
    the player's picture arrives the one layer moves to it, with that picture's marks."""
    tracked = zoned["tracked"]
    page = opened(browser, zoned["url"], 1024, 576, live=False)
    try:
        assert wait_until(lambda: state(page)["tag"] == "IMG" and state(page)["size"] == [640, 480], 10.0), state(page)
        press(page, "#zones-toggle")
        assert wait_until(lambda: bool(state(page)["layer"]), 5.0)
        shown = state(page)
        left, top, width, height = box = box_from_element(shown)
        assert shown["tag"] == "IMG" and left - shown["pic"][0] >= 30  # bars beside the image too
        assert all(near(a, b) for a, b in zip(shown["layer"], box)), (shown["layer"], box)
        for zone in ZONES:
            for (x, y), (sx, sy) in zip(zone["polygon"], shown["zones"][zone["zone_id"]]["corners"]):
                assert near(sx, left + x * width) and near(sy, top + y * height), zone["zone_id"]
        assert shown["feet"] == [] and shown["boxes"] == [] and shown["marksFrame"] == ""
        assert shown["said"] == "The zones are drawn as this run loaded them."
        assert shown["source"] == "Person boxes and the points tested come with the next picture."
        assert shown["order"][:2] == ["img.pic", "svg.zone-marks"]
        page.call("Fetch.disable", {})
        live = check_alignment(page, zoned, "after-first-image", bars=30)
        assert live["tag"] == "CANVAS" and live["layers"] == 1
    finally:
        page.close()


def test_with_no_zone_the_dashboard_says_so_and_still_shows_the_point_that_would_be_tested(
        browser: Browser, unzoned: dict[str, Any]) -> None:
    """Skipping zone setup: the decision's sentence, tracking goes on, and Zones shows each person's foot point (the
    point a zone would test) with no verdict, since no zone decides."""
    page = opened(browser, unzoned["url"], 1600, 900)
    try:
        assert ZONES_NONE in " ".join(page.evaluate("document.querySelector('[data-region=zones]').innerText").split())
        assert page.evaluate("document.querySelectorAll('[data-region=zones] li.zone').length") == 0
        press(page, "#zones-toggle")
        assert wait_until(lambda: len(state(page).get("feet") or []) == 4, 8.0), state(page)
        shown = state(page)
        left, top, width, height = box_from_element(shown)
        assert shown["zones"] == {} and all(near(a, b) for a, b in zip(shown["layer"], (left, top, width, height)))
        assert sorted(track for track, *_ in shown["boxes"]) == [1, 2, 3, 4]
        for mark in shown["feet"]:
            sx, sy = mark["centre"]
            assert near(sx, left + float(mark["x"]) * width) and near(sy, top + float(mark["y"]) * height)
            assert mark["state"] == ("uncounted" if mark["track"] == 4 else "none") and mark["in"] == mark["out"] == ""
        for track, x, y, w, h in shown["boxes"]:
            person = (scene_box(unzoned, shown, track))
            assert near(x + w / 2, left + (person.x1 + person.x2) / 2 * width, 0.6) and near(y + h, top + person.y2 * height, 0.6)
        assert shown["said"].startswith("#1 foot (0.") and ": no zone is enabled; #2 foot (0.300, 0.900)" in shown["said"]
    finally:
        page.close()


def scene_box(site_: dict[str, Any], shown: dict[str, Any], track: int) -> Any:
    """The test's box for ``track`` on the frame whose result is drawn (no zone: no trace to read it from)."""
    _, seq = shown["marksFrame"].split("-")
    frame = type("Frame", (), {"frame_seq": int(seq)})()
    return scene(frame)[track][0]
