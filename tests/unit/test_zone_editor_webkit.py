"""Beta.2 S3 in WebKit: the zones on the picture and the editor's drawing, on Safari's engine where the device has it.

The zone tests run on headless Chromium. This is the same page in WebKitGTK (tests/support/webkit_harness.py: the
system's WebKitGTK in a private headless compositor), for what an engine can differ in: where the layer and its marks
lie over a 4:3 picture with bars beside it, holding a frame, drawing a box and moving a zone whole, the device's
verdict for the draft, and a save. The runner has no input device: pointer and key events are dispatched by script, at
the picture's own places (the page's handlers are the same). Skipped, with the reason, where WebKitGTK 6.0, its Python
bindings or Weston are missing. No camera and no model.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import pytest
from webkit_harness import webkit_page

sys.path.insert(0, str(Path(__file__).parent))  # the Chromium test's page and people, beside this file
from test_zone_editor_browser import foot_on, offsets, site  # noqa: E402, F401 - site is the fixture

from sentinel.config import load_config  # noqa: E402
from sentinel.rules.geometry import contains  # noqa: E402

STATE = """(() => {
  const $ = (id) => document.getElementById(id);
  const rect = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
  const pic = document.querySelector('#frame figure.frame .pic');
  const layer = document.querySelector('#frame svg.zone-marks');
  const lines = [...document.querySelectorAll('#zone-readout span')].map((s) => s.textContent);
  const under = $('zone-readout').getBoundingClientRect();
  const figure = pic ? pic.closest('figure') : null;
  const box = (() => { if (!pic || pic.tagName !== 'CANVAS') return null; const r = pic.getBoundingClientRect();
    const s = Math.min(r.width / pic.width, r.height / pic.height);
    return [r.left + (r.width - pic.width * s) / 2, r.top + (r.height - pic.height * s) / 2, pic.width * s, pic.height * s]; })();
  return {
    ready: document.readyState, player: $('player-state').innerText.replace(/\\s+/g, ' ').trim(), box,
    underVisible: under.top < innerHeight && under.bottom > 0,
    verdict: $('zone-draft-verdict').textContent,
    layer: layer && layer.isConnected ? rect(layer) : null, frame: figure ? (figure.dataset.frameShown || '') : '',
    figure: figure ? (figure.dataset.state || '') : '', marksFrame: layer ? layer.dataset.marks : '',
    pixel: pic && pic.tagName === 'CANVAS' ? pic.getContext('2d').getImageData(5, 5, 1, 1).data[0] : null,
    feet: layer ? [...layer.querySelectorAll('g.zone-foot')].map((m) => { const r = m.querySelector('circle.zone-ring').getBoundingClientRect();
      return {x: Number(m.dataset.x), y: Number(m.dataset.y), at: [r.left + r.width / 2, r.top + r.height / 2], 'in': m.dataset.in, out: m.dataset.out}; }) : [],
    shapes: layer ? [...layer.querySelectorAll('polygon.zone-shape')].map((s) => [s.dataset.zone, s.classList.contains('zone-draft'), ...rect(s)]) : [],
    said: lines[0] || '', source: lines[1] || '', open: !$('zone-editor').hidden, note: $('zone-editor-note').textContent,
    editor: $('zone-draft-source') ? $('zone-draft-source').dataset.editor : null,
    list: [...document.querySelectorAll('#zone-pick-list label')].map((l) => l.innerText.replace(/\\s+/g, ' ').trim()),
    corners: [...document.querySelectorAll('#zone-corner-list .zone-corner-row')].map((row) => [...row.querySelectorAll('input')].map((i) => Number(i.value))),
    handles: [...document.querySelectorAll('#frame button.zone-handle')].map((b) => { const r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }),
    hold: $('zone-hold') ? $('zone-hold').getAttribute('aria-pressed') : null, unlocked: $('controls-unlocked') ? !$('controls-unlocked').hidden : false,
    window: [innerWidth, innerHeight],
  };
})()"""
POINTER = """(() => {
  const target = document.querySelector(%(selector)r);
  const box = %(box)s;
  const at = (f) => ({clientX: box[0] + f[0] * box[2], clientY: box[1] + f[1] * box[3]});
  const send = (type, f, buttons) => target.dispatchEvent(new PointerEvent(type, {...at(f), pointerId: 7, pointerType: 'mouse',
    button: 0, buttons, bubbles: true, cancelable: true, isPrimary: true}));
  const path = %(path)s;
  send('pointerdown', path[0], 1);
  for (const f of path.slice(1)) send('pointermove', f, 1);
  send('pointerup', path[path.length - 1], 0);
  return true;
})()"""


def state(page: Any) -> dict[str, Any]:
    return page.evaluate(STATE)


def until(page: Any, check: Any, seconds: float = 15.0) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    shown = state(page)
    while not check(shown) and time.monotonic() < deadline:
        time.sleep(0.15)
        shown = state(page)
    assert check(shown), {key: shown[key] for key in ("player", "said", "source", "note", "list", "corners", "frame", "figure")}
    return shown


def click(page: Any, selector: str) -> None:
    assert page.evaluate(f"(() => {{ const e = document.querySelector({selector!r}); if (!e || e.disabled) return false; "
                         "e.click(); return true; })()"), selector


def pointer(page: Any, selector: str, box: list[float], *path: tuple[float, float]) -> None:
    """A pointer pressed at the first place of ``path`` (fractions of the picture), moved along it and released."""
    page.evaluate(POINTER % {"selector": selector, "box": list(box), "path": [list(point) for point in path]})


def near(a: float, b: float, by: float = 0.75) -> bool:
    return abs(a - b) <= by


@pytest.mark.parametrize("site", ["changing"], indirect=True)
def test_the_zones_and_the_editor_s_drawing_in_webkit(site: dict[str, Any]) -> None:  # noqa: F811 - the fixture
    with webkit_page(site["url"], 1024, 576) as page:  # a 16:9 window: bars beside the 4:3 picture
        until(page, lambda s: s["ready"] == "complete" and s["player"] == "LIVE" and s["box"] is not None, 40.0)
        page.evaluate("document.querySelector('#frame').scrollIntoView({block: 'center', behavior: 'instant'})")
        # the zones on the picture: the layer on the picture's own box, the tested point at (x * width, y * height)
        click(page, "#zones-toggle")
        shown = until(page, lambda s: s["layer"] is not None and s["feet"] and s["marksFrame"] == s["frame"])
        left, top, width, height = shown["box"]
        assert near(width / height, 4 / 3, 0.01) and all(near(a, b) for a, b in zip(shown["layer"], shown["box"])), shown["layer"]
        for mark in shown["feet"]:
            assert near(mark["at"][0], left + mark["x"] * width) and near(mark["at"][1], top + mark["y"] * height), mark
        name, draft, x, y, w, h = shown["shapes"][0]  # Yard, as saved: its box on the picture
        assert (name, draft) == ("Yard", False)
        assert near(x, left + 0.05 * width, 2.5) and near(y, top + 0.1 * height, 2.5) and near(w, 0.35 * width, 4) and near(h, 0.4 * height, 4)
        # the editor: hold the frame; the picture and its marks stay that frame's while the camera goes on
        until(page, lambda s: s["editor"] == "on")
        click(page, "#zones-edit")
        until(page, lambda s: s["open"])
        click(page, "#zone-hold")
        held = until(page, lambda s: s["hold"] == "true" and s["figure"] == "held")
        frame, pixel, made = held["frame"], held["pixel"], len(site["frames"])
        assert held["player"].startswith(f"HELD frame {frame}, received at ")
        foot = foot_on(frame)
        time.sleep(1.2)
        still = state(page)
        assert (still["frame"], still["pixel"], still["figure"]) == (frame, pixel, "held") and len(site["frames"]) >= made + 8
        # The readout under the picture is intentionally frozen when offscreen.
        # The fields must always describe the right frame. Check both locations.
        assert f"HELD FRAME {frame}" in still["verdict"], still["verdict"]
        if not still["underVisible"]:
            page.evaluate("document.getElementById('zone-readout').scrollIntoView({block:'center',behavior:'instant'})")
            still = until(page, lambda s: s["underVisible"] and s["source"].startswith(f"HELD FRAME {frame}"))
        assert still["source"].startswith(f"HELD FRAME {frame}") and still["marksFrame"] == frame
        # draw a box around that frame's person; the device's verdict for the draft, for that frame's person
        click(page, "#zone-draw")
        pointer(page, "#frame .zone-handles", still["box"], (foot[0] - 0.1, 0.35), (foot[0], 0.6), (foot[0] + 0.1, 0.8))
        drawn = until(page, lambda s: len(s["list"]) == 2 and len(s["handles"]) == 4)
        assert contains([tuple(c) for c in drawn["corners"]], foot)
        left, top, width, height = drawn["box"]  # (one reading: the page may have scrolled to the name field)
        for (hx, hy), (cx, cy) in zip(drawn["handles"], drawn["corners"]):  # each corner's handle on its corner
            assert near(hx, left + cx * width) and near(hy, top + cy * height), (hx, hy, cx, cy)
        inside = until(page, lambda s: "would be IN zone-1" in s["said"])
        assert inside["frame"] == frame and [(m["x"], m["y"]) for m in inside["feet"] if m["in"] == "zone-1"] == [foot]
        # the whole zone, dragged from inside it, then by the arrow keys: every corner by the same amount
        start = drawn["corners"]
        middle = ((start[0][0] + start[2][0]) / 2, (start[0][1] + start[2][1]) / 2)
        pointer(page, "#frame .zone-grab-shape", inside["box"], middle, (middle[0] - 0.15, middle[1]), (middle[0] - 0.3, middle[1] + 0.05))
        moved = until(page, lambda s: s["corners"] != start)
        [by] = offsets(moved["corners"], start)
        assert near(by[0], -0.3, 0.004) and near(by[1], 0.05, 0.004) and not contains([tuple(c) for c in moved["corners"]], foot)
        until(page, lambda s: "would be OUT of zone-1" in s["said"])
        # by the keyboard, in pixels of the camera's own 640 x 480 picture (beta.2 doorway batch): nineteen coarse steps
        # of ten pixels and two of one are 192 pixels, 0.3 of its width (the first step goes to a whole pixel column)
        page.evaluate("(() => { const g = document.querySelector('#frame .zone-grab-shape'); g.focus(); for (let i = 0; i < 21; i += 1) "
                      "g.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', shiftKey: i < 19, bubbles: true, cancelable: true})); return true; })()")

        def back(shown: dict) -> bool:
            moved_by = offsets(shown["corners"], moved["corners"])
            return len(moved_by) == 1 and near(next(iter(moved_by))[0], 0.3, 0.004) and next(iter(moved_by))[1] == 0.0

        keyed = until(page, back)
        assert contains([tuple(c) for c in keyed["corners"]], foot)
        until(page, lambda s: "would be IN zone-1" in s["said"] and s["frame"] == frame)
        # return to live view, then save with the operator's key: what the next launch reads is what the page showed
        click(page, "#zone-hold")
        until(page, lambda s: s["hold"] == "false" and s["player"] == "LIVE" and s["frame"] != frame, 20.0)
        page.evaluate(f"(() => {{ document.getElementById('control-key').value = {site['key']!r}; "
                      "document.getElementById('controls-unlock').requestSubmit(); return true; })()")
        until(page, lambda s: s["unlocked"])
        click(page, "#zone-save")
        until(page, lambda s: s["note"].startswith("Saved for the next launch at "))
        launch = load_config(site["path"], saved_zones=True).zones
        assert [zone.zone_id for zone in launch] == ["Yard", "zone-1"] and launch[1].polygon == keyed["corners"]
        print(f"S3 WebKitGTK {page.version} (headless Weston)")
