"""Beta.2 S3, first part: the saved zones and the point each zone's rule tests, as the dashboard is given them.

The page draws the zones itself (zone_overlay.ZoneView; the opt-in diagnostic draws into the picture instead). What it
is given must be the rule's own numbers: the polygon as saved, the point the rule tested in each person's box and the
rule's verdict on it. The oracle here is the rule's trace (rules.zones: written beside its logic). Synthetic frames and
boxes; no camera, no model, no browser (the page's own placement is tests/unit/test_zone_view_browser.py).
"""

from __future__ import annotations

import http.client
import json
import random
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from status_fixtures import Camera, Runtime
from zone_scene import Tracked, box_at

from sentinel.config import parse_config
from sentinel.contracts import NormalizedBox, PixelFormat, TrackObservation, TrackStatus
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.identity.state import IdentityState
from sentinel.rules.geometry import MAX_VERTICES
from sentinel.rules.zones import NOT_NEW, OUTSIDE_SCHEDULE, PREDICTION
from sentinel.runtime import EdgeCore
from sentinel.status_page import ZONE_MARKS_HEADER, ZONE_MARKS_MAX, ZONES_NONE, StatusServer
from sentinel.storage.database import Database
from sentinel.zone_overlay import MARKS_MAX_LAG_MS, MARKS_WAIT_S, MAX_PEOPLE, ZoneView, saved

DOORWAY = [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]]
WHOLE_VIEW = [[0, 0], [1, 0], [1, 1], [0, 1]]  # as the guide writes it: integers
ZONES = [
    {"zone_id": "Doorway", "rule": "restricted", "polygon": DOORWAY, "min_duration_s": 1.0},
    {"zone_id": "All", "rule": "dwell", "polygon": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], "min_duration_s": 2.5},
    {"zone_id": "Mid", "rule": "restricted", "anchor": "center",
     "polygon": [[0.2, 0.2], [0.5, 0.2], [0.5, 0.7], [0.2, 0.7]]},
    {"zone_id": "Yard", "rule": "restricted", "polygon": [[0.05, 0.6], [0.3, 0.6], [0.2, 0.98]], "enabled": False},
]


def config(zones: list[dict[str, Any]] | None = None):
    return parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "zones": ZONES if zones is None else zones})


def rig(zones: list[dict[str, Any]] | None = None):
    made = config(zones)
    clock = FakeClock()
    stamper = FrameStamper("cam-1", clock)
    stream = stamper.connect()
    core = EdgeCore(made, clock, None, zone_trace=True)

    def step(people: dict[int, tuple[NormalizedBox, TrackStatus]], dt: float = 0.05, predicted=()):
        """One frame: ``people`` detected on it; ``predicted``: (an earlier observation, a box) pairs the tracker
        only predicted on it."""
        clock.advance(dt)
        frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
        persons = [TrackObservation.detected(frame, track_id=track, box=box, confidence=0.9, status=status)
                   for track, (box, status) in sorted(people.items())]
        persons += [earlier.predicted_on(frame, box=box) for earlier, box in predicted]
        return frame, core.on_frame(frame, persons, stream)

    return made, stamper, clock, step


def test_the_saved_zones_are_given_point_for_point_enabled_or_not() -> None:
    made = config()
    listed = saved(made.zones)
    assert [zone["zone_id"] for zone in listed] == ["Doorway", "All", "Mid", "Yard"]  # the configuration's order
    assert [zone["enabled"] for zone in listed] == [True, True, True, False]
    assert listed[0] == {"zone_id": "Doorway", "rule": "restricted", "enabled": True, "anchor": "bottom_center",
                         "polygon": DOORWAY, "min_duration_s": 1.0, "gap_tolerance_s": 1.0, "severity": "warning",
                         "scheduled": False, "revision": made.zones[0].revision}
    assert listed[2]["anchor"] == "center" and listed[1]["min_duration_s"] == 2.5
    for zone, source in zip(listed, made.zones):  # the polygon the rule holds, not a rounded or reordered copy
        assert [tuple(point) for point in zone["polygon"]] == list(source.points)
    assert json.loads(json.dumps(listed)) == listed  # plain numbers, labels and the zone's own name
    assert saved(()) == []


def test_the_point_given_is_the_point_the_rule_tested_and_inside_is_the_rule_s_verdict() -> None:
    """For 400 frames of boxes anywhere in the picture (on its edges too), in every zone: the marks' point is the
    trace's anchor, number for number, and ``inside`` is the rule's own result. A disabled zone has no rule and no
    mark; a tentative track's point is given, and marked as not counted."""
    made, _, _, step = rig()
    view = ZoneView(made.zones)
    rng = random.Random(20261201)
    compared = {"inside": 0, "outside": 0, "edge": 0, "tentative": 0}
    for index in range(400):
        people = {}
        for track in (1, 2, 3):
            x, y = rng.choice([0.0, 0.3, 0.55, 0.7, 0.85, 1.0, rng.random()]), rng.choice([1.0, 0.95, 0.25, rng.random()])
            status = TrackStatus.TENTATIVE if track == 3 and index % 4 == 0 else TrackStatus.CONFIRMED
            people[track] = (box_at(x, max(0.02, y), width=rng.choice([0.04, 0.1, 0.3]), height=rng.choice([0.1, 0.5])),
                             status)
        frame, output = step(people)
        view.record(frame, output.state.people, frozenset(people))
        marks = view.marks(frame)
        assert marks is not None and marks["own"] is True and marks["lag_ms"] == 0 and marks["more"] == 0
        assert marks["frame"] == f"{frame.stream_epoch}-{frame.frame_seq}"
        by_track = {person["track_id"]: person for person in marks["people"]}
        assert sorted(by_track) == [1, 2, 3]
        decided = [d for d in output.zone_trace if d.anchor is not None]
        assert len(decided) == 9, [d.label for d in output.zone_trace]  # three people, the three enabled zones
        for decision in decided:
            person = by_track[decision.track.track_id]
            [tested] = [zone for zone in person["zones"] if zone["zone_id"] == decision.zone_id]
            assert tuple(tested["point"]) == decision.anchor, (decision, tested)  # the same floats
            assert tested["inside"] is decision.inside and tested["active"] is True, (decision, tested)
            assert person["detected"] is True
            assert person["box"] == [decision.box.x1, decision.box.y1, decision.box.x2, decision.box.y2]
            assert person["confirmed"] is decision.confirmed and person["predicted"] is False
            assert person["counted"] is decision.confirmed
            compared["inside" if decision.inside else "outside"] += 1
            compared["edge"] += decision.anchor[1] == 1.0
            compared["tentative"] += not decision.confirmed
        for person in marks["people"]:
            assert [zone["zone_id"] for zone in person["zones"]] == ["Doorway", "All", "Mid"]  # never the disabled one
            assert person["foot"] == [(person["box"][0] + person["box"][2]) / 2, person["box"][3]]
    assert min(compared.values()) > 50, compared


def test_a_box_cut_off_by_the_bottom_edge_is_shown_outside_every_zone_as_the_rule_has_it() -> None:
    """The open decision, shown truthfully and not changed: a box that reaches the picture's bottom edge has its
    bottom centre on the edge, which is outside the whole view too. Just above the edge it is inside."""
    made, _, _, step = rig([{"zone_id": "All", "rule": "restricted", "polygon": WHOLE_VIEW}])
    view = ZoneView(made.zones)
    frame, output = step({1: (box_at(0.5, 1.0), TrackStatus.CONFIRMED), 2: (box_at(0.5, 0.999), TrackStatus.CONFIRMED)})
    view.record(frame, output.state.people)
    cut, standing = view.marks(frame)["people"]
    assert cut["zones"] == [{"zone_id": "All", "point": [0.5, 1.0], "inside": False, "active": True}]
    assert standing["zones"] == [{"zone_id": "All", "point": [0.5, 0.999], "inside": True, "active": True}]
    assert [d.inside for d in output.zone_trace] == [False, True]  # the rule's own verdicts, the same


def test_a_track_the_detector_missed_on_a_frame_is_given_as_not_detected_and_not_counted() -> None:
    """A person detected in the doorway and then missed stays a current track, with the box of the last detection,
    until the track expires. The rule counts each detection once: on the frames without one it decides nothing new
    (the trace's NOT_NEW). The marks must not show that old box as a detection of the frame, in the zone and counted."""
    made, _, _, step = rig([ZONES[0]])
    view = ZoneView(made.zones)
    there = {3: (box_at(0.7, 0.6), TrackStatus.CONFIRMED)}
    frame, output = step(there)
    view.record(frame, output.state.people, frozenset(there))
    [person] = view.marks(frame)["people"]
    assert (person["detected"], person["counted"], person["zones"][0]["inside"]) == (True, True, True)
    for _ in range(5):  # five frames on which the detector did not find the person
        frame, output = step({})
        assert [d.label for d in output.zone_trace] == [NOT_NEW]  # the rule: no new detection of this track
        assert [p.track_id for p in output.state.people] == [3] and output.state.people[0].predicted is False
        view.record(frame, output.state.people, frozenset())
        marks = view.marks(frame)
        [person] = marks["people"]
        last = there[3][0]
        assert marks["own"] is True and person["box"] == [last.x1, last.y1, last.x2, last.y2]  # the last detection's
        assert (person["detected"], person["counted"]) == (False, False)  # not this frame's, and the rule counts nothing
        assert person["confirmed"] is True and person["zones"][0]["inside"] is True  # where that old box was
    # without the frame's detections named (a caller that has none), every published person is taken as detected
    view.record(frame, output.state.people)
    assert view.marks(frame)["people"][0]["detected"] is True


def test_a_tracker_prediction_is_given_as_predicted_and_not_counted() -> None:
    made, _, _, step = rig([ZONES[0]])
    view = ZoneView(made.zones)
    there = {3: (box_at(0.7, 0.6), TrackStatus.CONFIRMED)}
    frame, output = step(there)
    earlier = TrackObservation.detected(frame, track_id=3, box=box_at(0.7, 0.6), confidence=0.9,
                                        status=TrackStatus.CONFIRMED)
    frame, output = step({}, predicted=[(earlier, box_at(0.72, 0.6))])
    assert [d.label for d in output.zone_trace] == [PREDICTION]  # the rule: a prediction is not a measurement
    view.record(frame, output.state.people, frozenset())
    [person] = view.marks(frame)["people"]
    assert (person["predicted"], person["confirmed"], person["counted"]) == (True, True, False)


def test_a_zone_outside_its_schedule_is_given_as_not_active_though_the_point_is_in_its_polygon() -> None:
    """The rule counts nothing for a zone outside its schedule (the trace's OUTSIDE_SCHEDULE); the marks say whether
    each zone's schedule is active at the frame's time, so that "in the polygon" is not read as counted."""
    _, _, clock, _ = rig([ZONES[0]])
    hour = clock.utc_now().hour
    always = {"timezone": "UTC", "windows": [{"start": f"{hour:02d}:00", "end": f"{(hour + 1) % 24:02d}:00"}]}
    off = {"timezone": "UTC", "windows": [{"start": f"{(hour + 2) % 24:02d}:00", "end": f"{(hour + 3) % 24:02d}:00"}]}
    made = config([{**ZONES[0], "zone_id": "Night", "schedule": off}, {**ZONES[0], "zone_id": "Always", "schedule": always},
                   ZONES[0]])
    core = EdgeCore(made, clock, None, zone_trace=True)
    stamper = FrameStamper("cam-1", clock)
    stream = stamper.connect()
    view = ZoneView(made.zones)
    clock.advance(0.05)
    frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
    output = core.on_frame(frame, [TrackObservation.detected(frame, track_id=1, box=box_at(0.7, 0.6), confidence=0.9,
                                                             status=TrackStatus.CONFIRMED)], stream)
    view.record(frame, output.state.people, frozenset({1}))
    labels = {d.zone_id: d.label for d in output.zone_trace}
    assert labels["Night"] == OUTSIDE_SCHEDULE and labels["Always"] != OUTSIDE_SCHEDULE != labels["Doorway"]
    [person] = view.marks(frame)["people"]
    assert [(z["zone_id"], z["inside"], z["active"]) for z in person["zones"]] == [
        ("Night", True, False), ("Always", True, True), ("Doorway", True, True)]
    assert [zone["scheduled"] for zone in view.saved()] == [True, True, False]


def test_a_picture_asked_about_before_its_frame_was_processed_waits_a_moment_for_its_own_result() -> None:
    """In a run the live view takes a frame before the tracker has processed it. A picture's request waits, at most
    MARKS_WAIT_S, for its own frame's result, and only while that can still come: not once a later frame has one."""
    made, _, _, step = rig([ZONES[0]])
    view = ZoneView(made.zones)
    there = {3: (box_at(0.7, 0.6), TrackStatus.CONFIRMED)}
    first, output = step(there)
    view.record(first, output.state.people, frozenset(there))
    second, later = step(there)  # its picture is asked about while the tracker still works on it
    assert view.marks(second)["own"] is False  # without a wait: the earlier frame's, named
    timer = threading.Timer(0.03, lambda: view.record(second, later.state.people, frozenset(there)))
    timer.start()
    began = time.monotonic()
    marks = view.marks(second, wait_s=MARKS_WAIT_S)
    timer.join()
    assert marks["own"] is True and marks["frame"] == f"1-{second.frame_seq}" and time.monotonic() - began < MARKS_WAIT_S
    third, _ = step(there)  # never processed: the wait ends at its bound with the earlier result
    began = time.monotonic()
    marks = view.marks(third, wait_s=10.0)  # a longer wait asked for is cut to the bound
    waited = time.monotonic() - began
    assert marks["own"] is False and marks["frame"] == f"1-{second.frame_seq}" and MARKS_WAIT_S * 0.8 < waited < 1.0
    fourth, output = step(there)
    view.record(fourth, output.state.people, frozenset(there))
    began = time.monotonic()  # the third frame was skipped: a later one has its result, so nothing is waited for
    assert view.marks(third, wait_s=MARKS_WAIT_S)["own"] is False and time.monotonic() - began < MARKS_WAIT_S / 2


def test_marks_are_a_picture_s_own_frame_s_or_an_earlier_one_s_named_never_a_later_or_another_stream_s() -> None:
    made, stamper, clock, step = rig()
    view = ZoneView(made.zones, frames_kept=3)
    assert view.marks() is None
    frames = []
    for index in range(5):
        frame, output = step({1: (box_at(0.1 + index / 10, 0.9), TrackStatus.CONFIRMED)})
        frames.append(frame)
        if index != 3:  # the fourth frame was not processed (the tracker was not asked about it)
            view.record(frame, output.state.people)
    assert view.marks(frames[0]) is None  # no longer kept (three frames), and nothing older to give
    own = view.marks(frames[2])
    assert own["own"] is True and own["frame"] == f"1-{frames[2].frame_seq}"
    assert own["people"][0]["foot"] == [(box_at(0.1 + 2 / 10, 0.9).x1 + box_at(0.1 + 2 / 10, 0.9).x2) / 2, 0.9]
    earlier = view.marks(frames[3])  # its own frame has no result: the newest one not later than it, and it says so
    assert earlier["own"] is False and earlier["frame"] == f"1-{frames[2].frame_seq}" and earlier["lag_ms"] == 50
    assert earlier["people"] == own["people"]
    assert view.marks()["frame"] == f"1-{frames[4].frame_seq}"
    # a picture more than MARKS_MAX_LAG_MS newer than the newest result gets none, nor does another stream's picture
    clock.advance(MARKS_MAX_LAG_MS / 1000 + 0.01)
    late = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
    assert view.marks(late) is None
    stamper.disconnect()
    stamper.connect()
    clock.advance(0.01)
    other = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
    assert other.stream_epoch == 2 and view.marks(other) is None
    with pytest.raises(ValueError):
        ZoneView(made.zones, frames_kept=0)


def test_what_is_kept_of_a_frame_is_bounded_holds_no_identity_and_says_what_it_leaves_out() -> None:
    made, _, _, step = rig()
    view = ZoneView(made.zones)
    frame, output = step({track: (box_at(0.05 + track / 40, 0.9, width=0.02), TrackStatus.CONFIRMED)
                          for track in range(1, MAX_PEOPLE + 6)})
    known = output.state.people[0].model_copy(update={"identity": IdentityState.KNOWN, "identity_id": "idn-secret"})
    view.record(frame, (known, *output.state.people[1:]))
    marks = view.marks(frame)
    assert len(marks["people"]) == MAX_PEOPLE and marks["more"] == 5
    [kept] = view._kept.values()  # noqa: SLF001 - what the view holds between requests
    assert len(kept.people) == MAX_PEOPLE and kept.total == MAX_PEOPLE + 5  # no more than it will ever give
    assert "idn-secret" not in repr(kept) and "identity" not in repr(kept)  # a number, a box and three flags each
    assert set(vars(kept.people[0])) == {"track_id", "box", "confirmed", "predicted", "detected"}


# ---------------------------------------------------------------- the status page


def get(server: StatusServer, path: str, headers: dict[str, str] | None = None):
    connection = http.client.HTTPConnection("127.0.0.1", server.address[1], timeout=10)
    try:
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


@pytest.fixture
def served(tmp_path: Path):
    """A status page with the live view (a 640x480 picture) and a zone source the test sets."""
    Database.open(tmp_path / "sentinel.db").close()
    camera = Camera(size=(640, 480))
    state: dict[str, Any] = {"runtime": Runtime(), "camera": camera, "source": None}
    server = StatusServer(0, lambda: state["runtime"].snapshot(), tmp_path / "sentinel.db",
                          preview=lambda: camera.preview, zones=lambda: state["source"])
    server.start()
    state["server"] = server
    try:
        yield state
    finally:
        assert server.stop(3.0)
        camera.preview.close(2.0)


class Layers(HTMLParser):
    """The page's visible text as it reads while the page is current (D71: the ``cur`` layers, without their ``old``
    replacements) and once it is not, and the classes around every text."""

    VOID = {"meta", "img", "br", "hr", "input", "link", "use", "path", "rect", "circle"}

    def __init__(self, fragment: str) -> None:
        super().__init__()
        self.stack: list[tuple[str, frozenset[str]]] = []
        self.texts: list[tuple[str, frozenset[str]]] = []
        self.feed(fragment)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.VOID:
            self.stack.append((tag, frozenset((dict(attrs).get("class") or "").split())))

    def handle_endtag(self, tag: str) -> None:
        if tag in self.VOID or not any(name == tag for name, _ in self.stack):
            return
        while self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.texts.append((data, frozenset().union(*(classes for _, classes in self.stack))))

    def reads(self, *, current: bool) -> str:
        hidden = "old" if current else "cur"
        return " ".join(" ".join(text for text, classes in self.texts if hidden not in classes).split())


def zones_region(server: StatusServer) -> str:
    return json.loads(get(server, "/status.json?page=1")[2])["page"]["regions"]["zones"]


def test_with_no_zone_the_page_says_tracking_is_active_and_none_is_configured(served) -> None:
    """Skipping zone setup: the decision's own sentence, on the dashboard, while people are tracked. "Tracking is
    active" is a claim about now: it is made only while the core can say who is there (fresh video and a detector
    that processed a recent frame), and it is replaced once the page itself is no longer current (D71)."""
    assert ZONES_NONE == "Person tracking is active. No alert zones are configured."
    served["source"] = Tracked(config([]), served["camera"])
    code, _, body = get(served["server"], "/dashboard")
    page = body.decode()
    assert code == 200 and "<p class=zone-lead data-zones=0 data-enabled=0>" in page
    assert "<li class=zone " not in page and "id=zones-toggle" in page
    document = json.loads(get(served["server"], "/status.json?page=1")[2])
    # (with the framing guidance of the beta.2 doorway batch: no sample yet, and nothing said of a zone there is not)
    framing = document["zones"].pop("framing")
    assert (framing["state"], framing["samples"], framing["warnings"], framing["zones"]) == ("no_samples", 0, [], [])
    assert document["zones"] == {"state": "running", "zones": []}
    assert document["live"]["people"] == 1  # tracking goes on
    region = Layers(document["page"]["regions"]["zones"])
    assert region.reads(current=True).startswith(
        f"Alert zones: active now (this run) {ZONES_NONE} These are the zones this run loaded when it started; they do "
        "not change while it runs.")
    assert region.reads(current=False).startswith(
        "Alert zones: active now (this run) Person tracking was active at the last report. No alert zones are configured.")
    assert [classes & {"cur", "old"} for text, classes in region.texts if "Person tracking" in text] == [{"cur"}, {"old"}]
    # no fresh video, or a detector that has stopped processing frames: nobody is tracked, and the page says why
    for reason in ("no fresh video", "detector has not processed a recent frame"):
        served["runtime"] = type("Unknown", (Runtime,), {"snapshot": lambda self, reason=reason: {
            **Runtime.snapshot(self), "live": {**Runtime.snapshot(self)["live"], "occupancy": "unknown",
                                               "occupancy_reason": reason}}})()
        said = Layers(zones_region(served["server"])).reads(current=True)
        assert ZONES_NONE not in said and "tracking is active" not in said
        assert f"Person tracking is not running now ({reason}). No alert zones are configured." in said


def test_the_page_lists_each_zone_as_saved_and_the_plain_status_document_is_as_it_was(served) -> None:
    made = config()
    served["source"] = Tracked(made, served["camera"])
    page = get(served["server"], "/dashboard")[2].decode()
    assert "<p class=zone-lead data-zones=4 data-enabled=3>3 alert zones active in this run; 1 disabled.</p>" in page
    region = Layers(zones_region(served["server"]))
    # D71: a zone is "active" (green) only in a current layer; once the page is not current it "was active"
    assert all("cur" in classes and "old" not in classes for _, classes in region.texts if "k-ok" in classes)
    assert sum("k-ok" in classes for _, classes in region.texts) == 3
    assert region.reads(current=True).count("Active in this run") == 3 and "Was active" not in region.reads(current=True)
    assert region.reads(current=False).count("Was active in this run") == 3
    assert "Active in this run" not in region.reads(current=False)
    assert ('<li class=zone data-key="zone-Doorway" data-zone="Doorway" data-enabled="1" data-anchor="bottom_center" '
            'data-polygon="[[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]]">') in page
    assert "corners (x, y): (0.55, 0.25) (0.85, 0.25) (0.85, 0.95) (0.55, 0.95)</span>" in page
    assert f"restricted zone · an entry after 1 s in it · tests the bottom centre of a person&#x27;s box (the foot " \
           f"point) · revision {made.zones[0].revision}" in page
    assert "dwell zone · an entry after 2.5 s in it" in page and "tests the centre of a person&#x27;s box" in page
    assert page.count("Active in this run</span>") == 3 and page.count("<li class=zone ") == 4
    assert page.count('data-zone="Yard" data-enabled="0"') == 1 and page.count("Disabled</span>") == 1
    assert ("on frames the person was detected on, once the track is confirmed, and during the zone&#x27;s schedule if "
            "it has one") in page
    assert "which is outside every zone that tests that point, the whole view included." in page
    document = json.loads(get(served["server"], "/status.json?page=1")[2])
    assert document["zones"].pop("framing")["state"] in ("no_samples", "limited", "ok")  # the doorway batch's part
    assert document["zones"] == {"state": "running", "zones": saved(made.zones)}
    plain = json.loads(get(served["server"], "/status.json")[2])
    assert "zones" not in plain and "page" not in plain  # the plain document never gains them
    # every zone disabled: nothing can alert, and the page says that rather than "active"
    served["source"] = Tracked(config([{**ZONES[3]}]), served["camera"])
    said = Layers(zones_region(served["server"])).reads(current=True)
    assert "Person tracking is active. No alert zone is enabled: the 1 configured is disabled." in said
    served["source"] = None  # the runtime is still starting
    page = get(served["server"], "/dashboard")[2].decode()
    assert "The zones are listed once the runtime is running." in page and "<li class=zone " not in page
    assert json.loads(get(served["server"], "/status.json?page=1")[2])["zones"] == {"state": "starting", "zones": []}


def test_a_page_served_without_a_zone_source_has_no_zones_part(tmp_path: Path) -> None:
    Database.open(tmp_path / "sentinel.db").close()
    camera = Camera(size=(640, 480))
    server = StatusServer(0, Runtime().snapshot, tmp_path / "sentinel.db", preview=lambda: camera.preview)
    server.start()
    try:
        page = get(server, "/dashboard")[2].decode()
        assert '<div class="report zones" data-region=zones></div>' in page
        assert "id=zones-toggle" not in page and "Alert zones" not in page
        document = json.loads(get(server, "/status.json?page=1")[2])
        assert "zones" not in document and document["page"]["regions"]["zones"] == ""
        headers = {"X-Sentinel-Token": server.chat_token}
        code, answered, _ = get(server, "/live/frame?zones=1", headers)
        assert code == 200 and answered["Content-Type"] == "image/jpeg" and ZONE_MARKS_HEADER not in answered
    finally:
        assert server.stop(3.0)
        camera.preview.close(2.0)


def test_a_live_picture_carries_its_own_frame_s_marks_only_when_asked(served) -> None:
    made = config()
    tracked = Tracked(made, served["camera"])
    tracked.place({7: (box_at(0.7, 0.6), TrackStatus.CONFIRMED), 9: (box_at(0.3, 0.9), TrackStatus.TENTATIVE)})
    served["source"] = tracked
    headers = {"X-Sentinel-Token": served["server"].chat_token}
    code, plain, _ = get(served["server"], "/live/frame", headers)
    assert code == 200 and plain["Content-Type"] == "image/jpeg" and ZONE_MARKS_HEADER not in plain  # as before
    served["camera"].frame()
    code, answered, body = get(served["server"], f"/live/frame?after={plain['X-Frame']}&zones=1", headers)
    assert code == 200 and answered["Content-Type"] == "image/jpeg" and body
    marks = json.loads(answered[ZONE_MARKS_HEADER])
    assert marks["frame"] == answered["X-Frame"] and marks["own"] is True and marks["lag_ms"] == 0
    seven, nine = marks["people"]
    assert (seven["track_id"], seven["counted"], seven["foot"]) == (7, True, [0.7, 0.6])
    assert seven["zones"] == [{"zone_id": "Doorway", "point": [0.7, 0.6], "inside": True, "active": True},
                              {"zone_id": "All", "point": [0.7, 0.6], "inside": True, "active": True},
                              {"zone_id": "Mid", "point": [0.7, 0.35], "inside": False, "active": True}]
    assert (nine["track_id"], nine["confirmed"], nine["detected"], nine["counted"]) == (9, False, True, False)
    decisions = {(d.track.track_id, d.zone_id): d for d in tracked.decisions[answered["X-Frame"]] if d.anchor}
    for person in marks["people"]:  # the rule's own trace of the same frame says the same
        for tested in person["zones"]:
            decision = decisions[person["track_id"], tested["zone_id"]]
            assert tuple(tested["point"]) == decision.anchor and tested["inside"] is decision.inside
    # the route's other checks are unchanged: no token, no picture; another parameter is not "zones=1"
    assert get(served["server"], "/live/frame?zones=1")[0] == 403
    served["camera"].frame()
    code, answered, _ = get(served["server"], "/live/frame?zones=10", headers)
    assert code == 200 and ZONE_MARKS_HEADER not in answered


def test_the_marks_header_is_bounded_and_counts_the_people_it_leaves_out(served) -> None:
    """Sixteen zones with the longest names and twelve people do not fit the header: people are left out from the end
    and counted; the header is ASCII and at most ZONE_MARKS_MAX characters."""
    zones = [{"zone_id": f"zone-{index:02d}-" + "n" * 24, "rule": "restricted",
              "polygon": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]] + [[0.5 - k / 100, 1.0] for k in range(MAX_VERTICES - 3)]}
             for index in range(16)]
    tracked = Tracked(config(zones), served["camera"])
    tracked.place({track: (box_at(0.05 + track / 20, 0.5 + track / 1000, width=0.031), TrackStatus.CONFIRMED)
                   for track in range(1, 15)})
    served["source"] = tracked
    served["camera"].frame()
    headers = {"X-Sentinel-Token": served["server"].chat_token}
    code, answered, _ = get(served["server"], "/live/frame?zones=1", headers)
    text = answered[ZONE_MARKS_HEADER]
    marks = json.loads(text)
    assert code == 200 and len(text) <= ZONE_MARKS_MAX and text.isascii()
    assert 0 < len(marks["people"]) < MAX_PEOPLE and len(marks["people"]) + marks["more"] == 14
    assert all(len(person["zones"]) == 16 for person in marks["people"])
    # a zone source that fails, or whose marks cannot be written as a header, gives a picture without marks, never
    # an error
    for broken in (lambda self, frame, wait_s=0.0: 1 / 0,
                   lambda self, frame, wait_s=0.0: {"frame": "1-1", "own": True, "lag_ms": 0, "more": 0,
                                                    "people": [{"foot": [float("nan"), 0.5]}]},
                   lambda self, frame, wait_s=0.0: {"frame": "1-1"},
                   lambda self, frame: None):  # (a source of another shape: its error is not the viewer's either)
        served["source"] = type("Broken", (), {"marks": broken, "saved": lambda self: 1 / 0})()
        served["camera"].frame()
        code, answered, body = get(served["server"], "/live/frame?zones=1", headers)
        assert code == 200 and answered["Content-Type"] == "image/jpeg" and body, broken
        assert ZONE_MARKS_HEADER not in answered
    document = json.loads(get(served["server"], "/status.json?page=1")[2])
    assert document["zones"] == {"state": "unavailable", "zones": []}
