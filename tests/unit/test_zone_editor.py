"""Beta.2 S3, the editor, without a browser: where the zones drawn on the dashboard are kept, how a launch reads
them, how a save is composed and guarded, and the page's route for it.

- The tester's configuration file is never written. Saved zones are a file of their own beside it (live.yaml ->
  live.zones.json); while it exists, its list is the list a launch starts with, whole, and `sentinel config validate`
  says so. A saved file this build cannot use stops the check and the launch, naming that file; the commands that use
  no zone do not read it.
- A save is the editor's whole list, composed on the device from the list in force: an untouched zone stays exactly
  itself (the same rule revision), a changed one keeps every setting the page does not show, a new one is a default
  restricted zone. A zone can be disabled, not removed. Whatever is written is what the next launch's own reader
  reads back. One writer at a time; a list that changed underneath is refused.
- POST /zones needs what a feature change needs (this page, the operator's key); the run's own zones never change.
- The editor's draft goes with a picture's request and its marks are made for the draft, by the rule's functions.

Temporary folders and synthetic boxes only; no camera, no model. The page itself: tests/unit/test_zone_editor_browser.py.
"""

from __future__ import annotations

import html
import http.client
import json
import re
import math
import os
import stat
import threading
from pathlib import Path
from typing import Any

import pytest
from status_fixtures import Camera, Runtime
from zone_scene import Tracked, box_at

from sentinel import cli, config, status_page
from sentinel.config import (
    SAVED_ZONES_SCHEMA,
    ConfigError,
    ZonesProblem,
    compose_zones,
    load_config,
    load_with_zones,
    read_saved_zones,
    save_zones,
    saved_zones_path,
    zones_digest,
)
from sentinel.contracts import TrackStatus
from sentinel.features import FEATURES, FeatureControls
from sentinel.media.clock import FakeClock
from sentinel.status_page import (
    ZONE_DRAFT_HEADER,
    ZONE_DRAFT_MAX,
    ZONE_MARKS_HEADER,
    ZONES_MAX_BODY,
    ZONES_NEXT_SAME,
    StatusServer,
    ZoneStore,
    new_control_key,
)
from sentinel.storage.database import Database

DOORWAY = [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]]
YAML = """config_version: 1
camera: {id: cam-1}
# the tester's own comment, which no program removes
zones:
  - {zone_id: Yard, rule: dwell, polygon: [[0, 0], [1, 0], [0.3333333, 1]], min_duration_s: 2.5, severity: critical,
     anchor: center, schedule: {timezone: Asia/Kolkata, windows: [{start: "22:00", end: "06:00"}]}}
  - {zone_id: Gate, polygon: [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4]], enabled: false}
"""
KEEP = [{"zone_id": "Yard", "from": "Yard"}, {"zone_id": "Gate", "from": "Gate"}]
NEW = {"zone_id": "Doorway", "from": None, "polygon": DOORWAY}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    made = tmp_path / "config"
    made.mkdir(mode=0o700)
    (made / "live.yaml").write_text(YAML)
    return made


def base_of(path: Path) -> str:
    return zones_digest(load_with_zones(path).config.zones)


# ---------------------------------------------------------------- where they are kept, and how a launch reads them


def test_the_saved_zones_lie_beside_the_configuration_file_named_after_it() -> None:
    assert saved_zones_path("/data/config/live.yaml") == Path("/data/config/live.zones.json")
    assert saved_zones_path("conf/site.YML").name == "site.zones.json"
    assert saved_zones_path("plain").name == "plain.zones.json" and saved_zones_path(".yaml").name == ".yaml.zones.json"


def test_without_a_saved_file_the_configuration_is_as_before(folder: Path) -> None:
    path = folder / "live.yaml"
    loaded = load_with_zones(path)
    assert loaded.saved is None and loaded.config == load_config(path) == load_config(path, saved_zones=True)
    assert [zone.zone_id for zone in loaded.config.zones] == ["Yard", "Gate"] and loaded.own == tuple(loaded.config.zones)
    assert read_saved_zones(path) is None


def test_a_saved_file_is_the_list_of_zones_whole_and_only_where_zones_are_read(folder: Path, capsys) -> None:
    path = folder / "live.yaml"
    before = path.read_bytes()
    result = save_zones(path, base_of(path), [*KEEP, NEW], saved_utc="2026-12-02T03:04:05Z")
    saved = folder / "live.zones.json"
    assert result["state"] == "saved" and stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert path.read_bytes() == before and sorted(p.name for p in folder.iterdir()) == ["live.yaml", "live.zones.json"]
    document = json.loads(saved.read_text())
    assert document["schema"] == SAVED_ZONES_SCHEMA and document["saved_utc"] == "2026-12-02T03:04:05Z"
    assert [zone["zone_id"] for zone in document["zones"]] == ["Yard", "Gate", "Doorway"]
    assert set(document["zones"][2]) == set(document["zones"][0])  # every zone complete: all of a zone's settings
    loaded = load_with_zones(path)
    assert [zone.zone_id for zone in loaded.config.zones] == ["Yard", "Gate", "Doorway"]
    assert [zone.zone_id for zone in loaded.own] == ["Yard", "Gate"] and loaded.saved.saved_utc == "2026-12-02T03:04:05Z"
    assert load_config(path, saved_zones=True).zones == loaded.config.zones
    assert [zone.zone_id for zone in load_config(path).zones] == ["Yard", "Gate"]  # a reader of the file alone
    # the check of what a launch would start says which file the zones come from, in a line of its own kind
    assert cli.main(["config", "validate", str(path)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("  zone ")] == [
        "  zone Yard: dwell, enabled, critical, 22:00-06:00 Asia/Kolkata", "  zone Gate: restricted, disabled, warning, always active",
        "  zone Doorway: restricted, enabled, warning, always active"]
    assert out[-1] == ("  saved zones: the 3 above are read from live.zones.json (saved from the dashboard, "
                       "2026-12-02T03:04:05Z); the zones: list of the configuration file itself (2 listed) is not used "
                       "while that file exists")
    saved.unlink()  # deleting it returns to the file's own list
    assert cli.main(["config", "validate", str(path)]) == 0
    assert "saved zones" not in capsys.readouterr().out


@pytest.mark.parametrize(("content", "said"), [
    (b"{", "is not valid JSON"),
    (b"\xff\xfe", "is not valid UTF-8"),
    (b"[]", "was not written by this revision (this build reads sentinel-zones/1"),
    (b'{"schema": "sentinel-zones/2", "saved_utc": "2026-12-02T00:00:00Z", "zones": []}', "was not written by this revision"),
    (b'{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T00:00:00Z", "zones": [], "more": 1}', "holds exactly schema, saved_utc and zones"),
    (b'{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T00:00:00Z", "zones": [], "zones": []}', "duplicate key 'zones'"),
    (b'{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T00:00:00Z", "zones": [{"zone_id": "A", "polygon": [[0, 0], [1, 1]]}]}',
     "zones.0.polygon: a zone polygon needs at least 3 points"),
    (b'{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T00:00:00Z", "zones": [{"zone_id": "A", "polygon": [[0, 0], [1, 0], [1, 1]], "colour": "red"}]}',
     "zones.0.colour: unknown setting"),
    (b"[" * 100000, "is not valid JSON: nested too deeply"),
    # the time of the save is printed by the check and shown on the page: only as the writer writes it
    (b'{"schema": "sentinel-zones/1", "saved_utc": "x\\n  zone a: restricted, enabled, warning", "zones": []}',
     "saved_utc is not a time as it is written there"),
    (b'{"schema": "sentinel-zones/1", "saved_utc": "0001-01-01T00:00:00+10:00", "zones": []}', "saved_utc is not a time"),
    (b'{"schema": "sentinel-zones/1", "saved_utc": "2026-13-02T00:00:00Z", "zones": []}', "saved_utc is not a time"),
    (b" " * 300000, "is larger than 262144 bytes"),
])
def test_a_saved_file_this_build_cannot_use_stops_the_check_and_names_that_file(folder: Path, capsys, content, said) -> None:
    path = folder / "live.yaml"
    (folder / "live.zones.json").write_bytes(content)
    with pytest.raises(ConfigError) as refused:
        load_with_zones(path)
    assert refused.value.source == str(folder / "live.zones.json") and said in str(refused.value)
    assert cli.main(["config", "validate", str(path)]) == 1
    assert str(folder / "live.zones.json") in capsys.readouterr().err
    assert [zone.zone_id for zone in load_config(path).zones] == ["Yard", "Gate"]  # the file itself is still valid
    # a command that uses no zone reads the configuration file alone: here, the probe gets as far as its own work
    seen = []

    def source(capture: Any) -> Any:
        seen.append(capture)
        raise RuntimeError("the probe got as far as opening the camera")

    with pytest.raises(RuntimeError, match="as far as opening the camera"):
        cli.main(["capture", "probe", str(path), "--seconds", "1"], capture_source=source)
    assert len(seen) == 1
    capsys.readouterr()


def test_only_a_regular_file_is_read_as_the_saved_zones(folder: Path) -> None:
    path = folder / "live.yaml"
    (folder / "live.zones.json").mkdir()
    with pytest.raises(ConfigError, match="cannot be read|not a regular file"):
        load_with_zones(path)
    (folder / "live.zones.json").rmdir()
    (folder / "elsewhere.json").write_text('{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T00:00:00Z", "zones": []}')
    (folder / "live.zones.json").symlink_to(folder / "elsewhere.json")
    with pytest.raises(ConfigError, match="cannot be read"):  # a link is not followed
        load_with_zones(path)
    (folder / "live.zones.json").unlink()
    os.mkfifo(folder / "live.zones.json")
    with pytest.raises(ConfigError, match="not a regular file"):  # and a pipe does not hold the launch
        load_with_zones(path)


# ---------------------------------------------------------------- composing the list


def test_an_untouched_zone_stays_exactly_itself_and_a_changed_one_keeps_what_the_page_does_not_show(folder: Path) -> None:
    base = load_with_zones(folder / "live.yaml").config.zones
    yard, gate = base
    same = compose_zones(base, KEEP)
    assert same[0] is yard and same[1] is gate  # the very same zones: integers, seven decimals and all
    assert yard.polygon == [[0.0, 0.0], [1.0, 0.0], [0.3333333, 1.0]]
    # sending an untouched zone's own values back is still untouched
    again = compose_zones(base, [{"zone_id": "Yard", "from": "Yard", "enabled": True, "polygon": [[0, 0], [1, 0], [0.3333333, 1]]},
                                 {"zone_id": "Gate", "from": "Gate"}])
    assert again[0].revision == yard.revision and again[0].polygon == yard.polygon
    # a moved corner: kept to four decimals; everything the page does not show is kept
    moved = compose_zones(base, [{"zone_id": "Yard", "from": "Yard", "polygon": [[0.123456, 0.0], [1, -0.0], [0.5, 0.99996]]}, KEEP[1]])[0]
    assert moved.polygon == [[0.1235, 0.0], [1.0, 0.0], [0.5, 1.0]] and "-0.0" not in moved.model_dump_json()
    for name in ("rule", "anchor", "min_duration_s", "gap_tolerance_s", "severity", "schedule", "enabled"):
        assert getattr(moved, name) == getattr(yard, name), name
    assert moved.revision != yard.revision
    # disabled, then enabled again: the original revision returns
    off = compose_zones(base, [{"zone_id": "Yard", "from": "Yard", "enabled": False}, KEEP[1]])
    assert off[0].enabled is False and off[0].revision != yard.revision
    on = compose_zones(off, [{"zone_id": "Yard", "from": "Yard", "enabled": True}, KEEP[1]])
    assert on[0].revision == yard.revision and on[0] == yard
    # renamed: the same settings under the new name (a new zone for the incident records)
    renamed = compose_zones(base, [{"zone_id": "Back-yard", "from": "Yard"}, KEEP[1]])[0]
    assert renamed.zone_id == "Back-yard" and renamed.schedule == yard.schedule and renamed.severity == "critical"
    # two zones exchange names in one save; the order is the list's
    swapped = compose_zones(base, [{"zone_id": "Yard", "from": "Gate"}, {"zone_id": "Gate", "from": "Yard"}])
    assert [(zone.zone_id, zone.rule) for zone in swapped] == [("Yard", "restricted"), ("Gate", "dwell")]
    # a new zone: restricted, the default settings, enabled unless said otherwise
    new = compose_zones(base, [*KEEP, NEW, {"zone_id": "Off", "from": None, "polygon": DOORWAY, "enabled": False}])
    assert (new[2].rule, new[2].anchor, new[2].min_duration_s, new[2].enabled, new[2].schedule) == (
        "restricted", "bottom_center", 1.0, True, None)
    assert new[2].polygon == DOORWAY and new[3].enabled is False


@pytest.mark.parametrize(("entries", "said"), [
    ("zones", "a list of at most 16 zones is expected"),
    ([KEEP[0]], "a zone of the list in force is missing: from this page a zone can be disabled, not removed"),
    ([KEEP[0], KEEP[1], {"zone_id": "Copy", "from": "Yard"}], "zone 3: it must come from one zone of the list in force, and each of those once"),
    ([KEEP[0], {"zone_id": "Gate", "from": "Nowhere"}], "zone 2: it must come from one zone"),
    ([KEEP[0], {"zone_id": "Yard", "from": "Gate"}], "zone 2: another zone already has this name"),
    ([{"zone_id": "bad name <b>", "from": "Yard"}, KEEP[1]], "zone 1: a zone's name is 1 to 32 letters, digits"),
    ([{"zone_id": "x" * 33, "from": "Yard"}, KEEP[1]], "zone 1: a zone's name is 1 to 32"),
    ([{"zone_id": "Yard", "from": "Yard", "rule": "dwell"}, KEEP[1]], "zone 1: a name and where the zone comes from are expected"),
    ([{"zone_id": "Yard"}, KEEP[1]], "zone 1: a name and where the zone comes from are expected"),
    ([*KEEP, {"zone_id": "New", "from": None}], "zone 3: a new zone needs its corners"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0], [1, 1]]}], "zone 3, polygon: a zone polygon needs at least 3 points"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0], [1, 0], [0.2, 1], [0.8, 1]]}], "zone 3, polygon: the side after corner 2 and the side after corner 4 cross; the polygon must not intersect itself"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0], [1.2, 0], [1, 1]]}],
     "zone 3: a corner is two numbers, each a fraction of the picture from 0 to 1"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0], [True, 0], [1, 1]]}], "zone 3: a corner is two numbers"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0], [float("nan"), 0], [1, 1]]}], "zone 3: a corner is two numbers"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0], [float("inf"), 0], [1, 1]]}], "zone 3: a corner is two numbers"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0, 0, 0], [1, 0], [1, 1]]}], "zone 3: its corners are a list of [x, y] pairs"),
    # two corners that the four decimals make one: named as the page numbers its corners, from 1
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0.2, 0.2], [0.20004, 0.2], [0.2, 0.3]]}],
     "zone 3, polygon: corners 1 and 2 are the same"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.20004]]}],
     "zone 3, polygon: corners 4 and 1 are the same"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": DOORWAY, "enabled": "yes"}], "zone 3: enabled is true or false"),
    ([*KEEP, {"zone_id": "New", "from": None, "polygon": [[k / 40, (k % 2) / 2] for k in range(33)]}], "zone 3, polygon: a zone polygon has at most 32 points"),
    ([*KEEP, *({"zone_id": f"n{k}", "from": None, "polygon": DOORWAY} for k in range(15))], "a list of at most 16 zones is expected"),
])
def test_a_list_that_cannot_be_saved_is_refused_in_the_validator_s_own_words(folder: Path, entries, said) -> None:
    base = load_with_zones(folder / "live.yaml").config.zones
    with pytest.raises(ZonesProblem) as refused:
        compose_zones(base, entries)
    assert said in refused.value.reason, refused.value.reason
    assert "<b>" not in refused.value.reason and "bad name" not in refused.value.reason  # a typed name is never echoed
    assert len(refused.value.reason) <= 400


# ---------------------------------------------------------------- saving


def test_a_save_writes_nothing_when_nothing_differs_and_refuses_a_list_that_changed_underneath(folder: Path) -> None:
    path = folder / "live.yaml"
    base = base_of(path)
    result = save_zones(path, base, KEEP, saved_utc="2026-12-02T00:00:00Z")
    assert result["state"] == "unchanged" and result["base"] == base and not (folder / "live.zones.json").exists()
    with pytest.raises(ZonesProblem) as refused:
        save_zones(path, "0" * 16, [*KEEP, NEW], saved_utc="2026-12-02T00:00:00Z")
    assert refused.value.conflict is True and not (folder / "live.zones.json").exists()
    # the tester edits live.yaml while the editor is open: the editor's list is no longer the list in force
    path.write_text(YAML.replace("zone_id: Gate", "zone_id: Gate2"))
    with pytest.raises(ZonesProblem) as refused:
        save_zones(path, base, [*KEEP, NEW], saved_utc="2026-12-02T00:00:00Z")
    assert refused.value.conflict is True and "were changed after this page read them" in refused.value.reason
    # a second save needs the first one's list as its base
    path.write_text(YAML)
    first = save_zones(path, base, [*KEEP, NEW], saved_utc="2026-12-02T00:00:01Z")
    with pytest.raises(ZonesProblem):
        save_zones(path, base, [*KEEP, {**NEW, "zone_id": "Other"}], saved_utc="2026-12-02T00:00:02Z")
    second = save_zones(path, first["base"], [*KEEP, {"zone_id": "Doorway", "from": "Doorway", "enabled": False}], saved_utc="2026-12-02T00:00:02Z")
    assert second["state"] == "saved" and load_with_zones(path).config.zones[2].enabled is False
    assert load_with_zones(path).saved.saved_utc == "2026-12-02T00:00:02Z"
    # what was saved is what the launch's reader reads: the same revisions, the untouched zones their own
    own = load_config(path).zones
    assert [zone.revision for zone in load_with_zones(path).config.zones[:2]] == [zone.revision for zone in own]


def test_a_save_goes_only_into_a_folder_that_is_the_user_s_own_and_leaves_nothing_behind(folder: Path, monkeypatch) -> None:
    path = folder / "live.yaml"
    base = base_of(path)
    os.chmod(folder, 0o770)
    with pytest.raises(ZonesProblem, match="can be written by other users"):
        save_zones(path, base, [*KEEP, NEW], saved_utc="2026-12-02T00:00:00Z")
    os.chmod(folder, 0o700)
    linked = folder.parent / "linked"
    linked.symlink_to(folder)
    with pytest.raises(ZonesProblem, match="not a directory of its own"):
        save_zones(linked / "live.yaml", base, [*KEEP, NEW], saved_utc="2026-12-02T00:00:00Z")
    # a temporary file left by an interrupted save of a process with this number does not stop the next save
    stale = folder / f".live.zones.json.{os.getpid()}.tmp"
    stale.write_text("half a file")
    assert save_zones(path, base, [*KEEP, NEW], saved_utc="2026-12-02T00:00:00Z")["state"] == "saved"
    assert sorted(p.name for p in folder.iterdir()) == ["live.yaml", "live.zones.json"]
    # a write that fails changes nothing and leaves no temporary file
    kept = (folder / "live.zones.json").read_bytes()
    monkeypatch.setattr(config.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(ZonesProblem, match=r"could not be written \(OSError\); nothing was changed"):
        save_zones(path, base_of(path), [*KEEP, {"zone_id": "Doorway", "from": "Doorway", "enabled": False}], saved_utc="2026-12-02T00:00:03Z")
    assert (folder / "live.zones.json").read_bytes() == kept
    assert sorted(p.name for p in folder.iterdir()) == ["live.yaml", "live.zones.json"]


def test_two_saves_at_once_cannot_both_take_the_same_list(folder: Path) -> None:
    path = folder / "live.yaml"
    base = base_of(path)
    outcomes: list[str] = []
    start = threading.Barrier(8)

    def one(index: int) -> None:
        start.wait()
        try:
            outcomes.append(save_zones(path, base, [*KEEP, {**NEW, "zone_id": f"Door-{index}"}], saved_utc="2026-12-02T00:00:00Z")["state"])
        except ZonesProblem as exc:
            outcomes.append("conflict" if exc.conflict else exc.reason)

    threads = [threading.Thread(target=one, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert sorted(outcomes) == ["conflict"] * 7 + ["saved"]
    assert len(load_with_zones(path).config.zones) == 3


# ---------------------------------------------------------------- the page's store and its route


class Rig:
    """A status page with the live view, a zone source, the zone store and the operator's controls."""

    def __init__(self, folder: Path, tmp_path: Path, *, controls: bool = True, editor: bool = True) -> None:
        Database.open(tmp_path / "sentinel.db").close()
        self.path = folder / "live.yaml"
        self.running = load_with_zones(self.path).config
        self.camera = Camera(size=(640, 480))
        self.tracked = Tracked(self.running, self.camera)
        self.tracked.place({1: (box_at(0.70, 0.60), TrackStatus.CONFIRMED)})
        self.store = ZoneStore(self.path, self.running.zones)
        self.controls = FeatureControls(FakeClock(), {name: True for name in FEATURES})
        self.key = new_control_key()
        self.server = StatusServer(0, Runtime().snapshot, tmp_path / "sentinel.db", preview=lambda: self.camera.preview,
                                   zones=lambda: self.tracked, zone_store=self.store if editor else None)
        if controls:
            self.server.enable_controls(lambda: self.controls, self.key)
        self.server.start()
        self.port = self.server.address[1]

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            data = response.read()
            return response.status, dict(response.getheaders()), data
        finally:
            connection.close()

    def good(self) -> dict[str, str]:
        return {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                "X-Sentinel-Token": self.server.chat_token, "Sec-Fetch-Site": "same-origin", "X-Sentinel-Control": self.key}

    def save(self, zones: object, base: str | None = None, *, raw: bytes | None = None, **headers: Any):
        body = raw if raw is not None else json.dumps({"base": self.base() if base is None else base, "zones": zones}).encode()
        sent = {key: value for key, value in {**self.good(), **headers}.items() if value is not None}
        code, _, data = self.request("POST", "/zones", body, sent)
        return code, json.loads(data) if data.startswith(b"{") else {}

    def base(self) -> str:
        return self.document()["zones"]["next"]["base"]

    def document(self) -> dict[str, Any]:
        return json.loads(self.request("GET", "/status.json?page=1")[2])

    def picture(self, draft: object = None, text: str | None = None):
        self.camera.frame()
        headers = {"X-Sentinel-Token": self.server.chat_token}
        if draft is not None or text is not None:
            headers[ZONE_DRAFT_HEADER] = text if text is not None else json.dumps(draft)
        code, answered, _ = self.request("GET", "/live/frame?zones=1", headers=headers)
        assert code == 200 and answered["Content-Type"] == "image/jpeg"
        return json.loads(answered[ZONE_MARKS_HEADER]) if ZONE_MARKS_HEADER in answered else None

    def close(self) -> None:
        assert self.server.stop(3.0)
        self.camera.preview.close(2.0)


@pytest.fixture
def rig(folder: Path, tmp_path: Path):
    made: list[Rig] = []

    def make(**options: Any) -> Rig:
        made.append(Rig(folder, tmp_path, **options))
        return made[-1]

    yield make
    for one in made:
        one.close()


def test_the_page_s_documents_say_what_the_next_launch_would_start_with_apart_from_this_run_s(rig, folder: Path) -> None:
    r = rig()
    zones = r.document()["zones"]
    assert zones["editor"] == "on" and [zone["zone_id"] for zone in zones["zones"]] == ["Yard", "Gate"]
    following = zones["next"]
    assert following["state"] == "ok" and following["source"] == "configuration" and following["differs"] is False
    assert following["zones"] == zones["zones"] and following["base"] == zones_digest(r.running.zones)
    assert (following["file"], following["configuration"], following["own"], following["folder"]) == (
        "live.zones.json", "live.yaml", 2, None)
    region = r.document()["page"]["regions"]["zones-next"]
    assert f"<p class=zone-lead>{ZONES_NEXT_SAME}</p>" in region and "<li class=zone-next" not in region
    assert 'id=zone-draft-source hidden data-editor="on"' in region
    page = r.request("GET", "/dashboard")[2].decode()
    assert "id=zones-edit" in page and "id=zone-editor" in page and "Alert zones: active now (this run)" in page
    assert " style=" not in page and "<li class=zone " in page  # the run's list keeps its own rows
    plain = json.loads(r.request("GET", "/status.json")[2])
    assert "zones" not in plain
    # a save: the next launch's list differs, this run's does not
    code, answer = r.save([*KEEP, NEW])
    assert code == 200 and answer["state"] == "saved" and answer["next"]["differs"] is True
    zones = r.document()["zones"]
    assert [zone["zone_id"] for zone in zones["zones"]] == ["Yard", "Gate"]  # active now: unchanged
    assert [zone["zone_id"] for zone in zones["next"]["zones"]] == ["Yard", "Gate", "Doorway"]
    assert zones["next"]["source"] == "saved_file" and zones["next"]["differs"] is True
    region = r.document()["page"]["regions"]["zones-next"]
    assert "3 zones saved for the next launch, 2 enabled. This run keeps the zones it started with; the zones below take" in region
    assert region.count("<li class=zone-next") == 3 and "Next launch: enabled" in region and "Next launch: disabled" in region
    assert "same as now · revision" in region and "new · revision" in region
    assert "the zones: list of <span class=mono>live.yaml</span> (2 listed) is not used while that file exists" in region
    assert "<li class=zone " not in region  # never a row the page would draw as active
    active = r.document()["page"]["regions"]["zones"]
    assert "Doorway" not in active and active.count("<li class=zone ") == 2
    marks = r.picture()
    assert [tested["zone_id"] for tested in marks["people"][0]["zones"]] == ["Yard"]  # this run's rules: unchanged


def test_without_the_operator_s_controls_the_page_says_so_and_has_no_save_route(rig) -> None:
    r = rig(controls=False)
    zones = r.document()["zones"]
    assert zones["editor"] == "no_controls" and zones["next"]["state"] == "ok"
    assert "only in a run with the operator&#x27;s feature controls" in r.document()["page"]["regions"]["zones-next"]
    code, answer = r.save([*KEEP, NEW], base=zones["next"]["base"])
    assert code == 404 and answer["state"] == "off" and not saved_zones_path(r.path).exists()


def test_a_save_needs_this_page_and_the_operator_s_key_and_answers_in_the_validator_s_words(rig, folder: Path) -> None:
    r = rig()
    saved = folder / "live.zones.json"
    for headers, code in (({"X-Sentinel-Token": "0" * 32}, 403), ({"Origin": "http://evil.example"}, 403),
                          ({"Sec-Fetch-Site": "cross-site"}, 403), ({"Content-Type": "text/plain"}, 415),
                          ({"X-Sentinel-Control": "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA"}, 403), ({"X-Sentinel-Control": None}, 403)):
        assert r.save([*KEEP, NEW], **headers)[0] == code, headers
        assert not saved.exists()
    counted = {name: count for name, count in r.controls.view()["counters"].items() if name.startswith("refused_")}
    assert counted == {"refused_not_this_page": 4, "refused_wrong_key": 2}  # counted under the existing names
    assert r.save([*KEEP, NEW], raw=b"x" * (ZONES_MAX_BODY + 1))[0] == 413
    assert r.request("GET", "/zones")[0] == 404 and r.request("PUT", "/zones", b"{}", r.good())[0] == 405
    for raw in (b"not json", b"[]", b'{"base": "x"}', b'{"base": "x", "zones": [], "more": 1}', b'{"base": 5, "zones": []}'):
        code, answer = r.save(None, raw=raw)
        assert (code, answer["state"]) == (400, "invalid") and not saved.exists(), raw
    code, answer = r.save([KEEP[0], {"zone_id": "Gate <script>", "from": "Gate"}])
    assert code == 400 and answer["reason"].startswith("zone 2: a zone's name is 1 to 32 letters") and "script" not in answer["reason"]
    code, answer = r.save([*KEEP, {"zone_id": "Bow", "from": None, "polygon": [[0, 0], [1, 0], [0.2, 1], [0.8, 1]]}])
    assert (code, answer["reason"]) == (400, "zone 3, polygon: the side after corner 2 and the side after corner 4 cross; "
                                             "the polygon must not intersect itself")
    code, answer = r.save([*KEEP, NEW], base="0" * 16)
    assert code == 409 and answer["state"] == "changed" and answer["next"]["base"] == r.base()
    assert not saved.exists() and r.save(KEEP) == (200, {"state": "unchanged", "next": r.document()["zones"]["next"]})
    assert not saved.exists()
    code, answer = r.save([*KEEP, NEW])
    assert code == 200 and answer["state"] == "saved" and stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert [zone["zone_id"] for zone in answer["next"]["zones"]] == ["Yard", "Gate", "Doorway"]
    # what the device cannot do now is not a refusal of the request: said as an error, and not counted against the page
    before = dict(r.controls.view()["counters"])
    os.chmod(folder, 0o770)
    code, answer = r.save([*KEEP, NEW, {"zone_id": "Second", "from": None, "polygon": DOORWAY}])
    assert (code, answer) == (503, {"state": "error", "reason": "zones cannot be saved here: the configuration's folder "
                                                                "can be written by other users"})
    assert r.document()["zones"]["editor"] == "folder"  # the page says so, and again offers the editor once it is put right
    os.chmod(folder, 0o700)
    assert r.document()["zones"]["editor"] == "on" and r.controls.view()["counters"] == before
    # a body's length that is not a plain number is refused before anything is read
    code, _, _ = r.request("POST", "/zones", b"{}", {**r.good(), "Origin": "http://evil.example", "Content-Length": "\xb2"})
    assert code == 411 and r.request("GET", "/status.json")[0] == 200
    # saving a change to a zone this run is using changes nothing in this run: the same zone, tested as before
    code, answer = r.save([{"zone_id": "Yard", "from": "Yard", "enabled": False, "polygon": [[0.6, 0.2], [0.9, 0.2], [0.9, 0.5]]},
                           KEEP[1], {"zone_id": "Doorway", "from": "Doorway"}])
    assert code == 200 and answer["next"]["zones"][0]["enabled"] is False
    running = r.document()["zones"]
    assert [(zone["zone_id"], zone["enabled"], zone["revision"]) for zone in running["zones"]] == [
        ("Yard", True, r.running.zones[0].revision), ("Gate", False, r.running.zones[1].revision)]
    marks = r.picture()
    assert [(t["zone_id"], t["point"], t["inside"]) for t in marks["people"][0]["zones"]] == [("Yard", [0.7, 0.35], True)]  # in the running Yard, as before the save moved the saved one
    assert [d.zone_id for d in r.tracked.decisions[marks["frame"]]] == ["Yard"]  # the run's rule still decides on it
    # five wrong keys lock the controls, zone saves with them
    for _ in range(5):
        r.save(KEEP, **{"X-Sentinel-Control": "BBBB-BBBB-BBBB-BBBB-BBBB-BBBB"})
    code, answer = r.save(KEEP)
    assert code == 429 and answer["state"] == "locked"


def test_a_picture_asked_for_with_a_draft_carries_marks_made_for_the_draft_and_keeps_nothing(rig, folder: Path) -> None:
    r = rig()
    plain = r.picture()
    assert "draft" not in plain and [t["zone_id"] for t in plain["people"][0]["zones"]] == ["Yard"]
    draft = {"n": 7, "zones": [{"zone_id": "z0", "from": "Yard"}, {"zone_id": "z1", "from": "Gate", "enabled": True},
                               {"zone_id": "z2", "from": None, "polygon": DOORWAY}]}
    marks = r.picture(draft)
    assert marks["draft"] == {"n": 7, "problem": None}
    tested = {t["zone_id"]: t for t in marks["people"][0]["zones"]}
    assert sorted(tested) == ["z0", "z1", "z2"]  # the draft's zones, the disabled one enabled in it
    assert tested["z2"] == {"zone_id": "z2", "point": [0.7, 0.6], "inside": True, "active": True}
    assert tested["z1"]["inside"] is False and tested["z0"]["point"] == [0.7, 0.35]  # Yard keeps its own tested point
    # a draft the validator refuses: its words, the same number, and no verdict
    bad = r.picture({"n": 8, "zones": [*draft["zones"][:2], {"zone_id": "z2", "from": None, "polygon": [[0, 0], [1, 0], [0.2, 1], [0.8, 1]]}]})
    assert bad["draft"] == {"n": 8, "problem": "zone 3, polygon: the side after corner 2 and the side after corner 4 "
                                               "cross; the polygon must not intersect itself"}
    assert bad["people"][0]["zones"] == [] and bad["people"][0]["foot"] == [0.7, 0.6]
    for text in ("{", "[" * 5000, json.dumps({"n": True, "zones": []}), json.dumps({"n": 1}), "x" * (ZONE_DRAFT_MAX + 1)):
        answered = r.picture(text=text)
        assert answered["draft"]["problem"] == "the draft could not be read" and answered["people"][0]["zones"] == []
    assert r.picture()["people"][0]["zones"][0]["zone_id"] == "Yard"  # the next picture without one: the run's zones
    assert not (folder / "live.zones.json").exists() and r.document()["zones"]["next"]["differs"] is False
    # with no tracking result at all, a draft still gets its answer
    r.tracked.view._kept.clear()  # noqa: SLF001
    r.tracked._newest = (10**9, 10**9)  # noqa: SLF001 - the stand-in processes nothing more
    answered = r.picture(draft)
    assert answered["none"] is True and answered["draft"] == {"n": 7, "problem": None} and answered["people"] == []
    assert r.picture() is None


def test_a_held_frame_s_people_get_the_device_s_marks_for_the_draft_and_nothing_is_kept(rig, folder: Path) -> None:
    """The editor can hold a frame while a zone is drawn. The device keeps a frame's people for a few seconds only, so
    the page sends back the boxes the device gave it with that frame, and the device makes the marks for the draft:
    the same functions as for a live picture, the zone's schedule judged at the held frame's time. Only this page may
    ask; it computes, and keeps nothing."""
    r = rig()
    live = r.picture({"n": 1, "zones": [*KEEP, {"zone_id": "z2", "from": None, "polygon": DOORWAY}]})
    held = [{key: person[key] for key in ("track_id", "box", "confirmed", "predicted", "detected")} for person in live["people"]]
    at = "2026-12-02T12:00:00.066667Z"

    def preview(body: object, **headers: Any):
        sent = {key: value for key, value in {**r.good(), "X-Sentinel-Control": None, **headers}.items() if value is not None}
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        code, _, data = r.request("POST", "/zones/preview", raw, sent)
        return code, json.loads(data) if data.startswith(b"{") else {}

    draft = [*KEEP, {"zone_id": "z2", "from": None, "polygon": DOORWAY}]
    code, answer = preview({"n": 7, "zones": draft, "people": held, "at": at})  # no operator key is needed to look
    assert code == 200 and answer["draft"] == {"n": 7, "problem": None}
    def without_schedule(people: list) -> list:  # (Yard's schedule is judged at each frame's own time: below)
        return [{**person, "zones": [{k: v for k, v in tested.items() if k != "active"} for tested in person["zones"]]}
                for person in people]

    # for the same boxes and draft: exactly the marks a live picture carried
    assert without_schedule(answer["people"]) == without_schedule(live["people"]) and len(answer["people"]) == 1
    moved = [*KEEP, {"zone_id": "z2", "from": None, "polygon": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]}]
    code, answer = preview({"n": 8, "zones": moved, "people": held, "at": at})
    tested = {t["zone_id"]: t for t in answer["people"][0]["zones"]}
    assert code == 200 and tested["z2"] == {"zone_id": "z2", "point": [0.7, 0.6], "inside": False, "active": True}
    assert answer["people"][0]["box"] == held[0]["box"] and answer["draft"]["n"] == 8
    # Yard has a schedule (22:00 to 06:00 in Kolkata): judged at the held frame's time, not at the time of asking
    night = preview({"n": 9, "zones": draft, "people": held, "at": "2026-12-02T18:00:00Z"})[1]  # 23:30 there
    day = preview({"n": 9, "zones": draft, "people": held, "at": "2026-12-02T06:00:00Z"})[1]  # 11:30 there
    assert [t["active"] for t in night["people"][0]["zones"] if t["zone_id"] == "Yard"] == [True]
    assert [t["active"] for t in day["people"][0]["zones"] if t["zone_id"] == "Yard"] == [False]
    # a draft the validator refuses: its words, no verdict; what is not a held frame's people is refused
    code, answer = preview({"n": 10, "zones": [*KEEP, {"zone_id": "z2", "from": None, "polygon": [[0, 0], [1, 0], [0.2, 1], [0.8, 1]]}],
                            "people": held, "at": at})
    assert code == 200 and answer["draft"]["problem"].startswith("zone 3, polygon: the side after corner 2")
    assert answer["people"][0]["zones"] == [] and answer["people"][0]["foot"] == [0.7, 0.6]
    for body in ({"n": 1, "zones": draft, "people": held}, {"n": 1, "zones": draft, "people": held, "at": "noon"},
                 {"n": 1, "zones": draft, "people": held, "at": "2026-12-02T12:00:00"},
                 {"n": 1, "zones": draft, "people": [{**held[0], "box": [0.9, 0.1, 0.2, 0.5]}], "at": at},
                 {"n": 1, "zones": draft, "people": [{**held[0], "box": [0.1, 0.1, 0.2, 1.5]}], "at": at},
                 {"n": 1, "zones": draft, "people": [{**held[0], "identity": "idn-1"}], "at": at},
                 {"n": 1, "zones": draft, "people": held * 13, "at": at}, b"not json", b"[]"):
        code, answer = preview(body)
        assert (code, answer["state"]) == (400, "invalid"), body
        assert answer["reason"] == "a draft, the held frame's people and its time are expected"
    assert preview({"n": 1, "zones": draft, "people": held, "at": at}, **{"X-Sentinel-Token": "0" * 32})[0] == 403
    assert preview({"n": 1, "zones": draft, "people": held, "at": at}, Origin="http://evil.example")[0] == 403
    assert preview(b"x" * 30000)[0] == 413 and r.request("GET", "/zones/preview")[0] == 404
    assert not (folder / "live.zones.json").exists() and r.document()["zones"]["next"]["differs"] is False


def test_a_draft_that_fits_the_live_pictures_limit_fits_the_held_frames_too(rig, folder: Path) -> None:
    """The preview of a held frame passed the draft on to the same reader as a live picture's draft header, but wrote
    it again with spaces after every comma and colon first: a draft of many corners that fits the header's limit as
    the page writes it (no spaces) went over it there, and the held frame got no verdict where a live picture did."""
    r = rig()
    ring = [[round(0.5 + 0.3123 * math.cos(2 * math.pi * k / 32), 4),
             round(0.5 + 0.3123 * math.sin(2 * math.pi * k / 32), 4)] for k in range(32)]  # 32 corners each
    named = [(f"z{i:02d}-" + "x" * 32)[:32] for i in range(2, 16)]  # the longest names a zone may have
    draft = {"n": 3, "zones": [*KEEP, *({"zone_id": name, "from": None, "enabled": True, "polygon": ring} for name in named)]}
    compact = json.dumps(draft, separators=(",", ":"))
    assert len(compact) <= status_page.ZONE_DRAFT_MAX < len(json.dumps(draft)), (len(compact), len(json.dumps(draft)))
    live = r.picture(text=compact)  # a live picture with this draft, as the page writes it: its verdict
    assert live["draft"] == {"n": 3, "problem": None}
    held = [{key: person[key] for key in ("track_id", "box", "confirmed", "predicted", "detected")} for person in live["people"]]
    body = json.dumps({"n": 3, "zones": draft["zones"], "people": held, "at": "2026-12-02T12:00:00Z"}, separators=(",", ":"))
    headers = {key: value for key, value in r.good().items() if key != "X-Sentinel-Control"}
    code, _, data = r.request("POST", "/zones/preview", body.encode(), headers)
    answer = json.loads(data)
    assert code == 200, answer
    assert answer["draft"] == {"n": 3, "problem": None} and len(answer["people"][0]["zones"]) == len(live["people"][0]["zones"])


def test_the_store_follows_a_linked_configuration_file_as_the_loader_reads_it(tmp_path: Path) -> None:
    """A tester may keep live.yaml as a link to a file elsewhere. The loader reads through it, so the store must
    notice a change of the file it points to: otherwise every save would be refused as changed, for the whole run."""
    folder = tmp_path / "config"
    folder.mkdir(mode=0o700)
    target = tmp_path / "elsewhere.yaml"
    target.write_text(YAML)
    (folder / "live.yaml").symlink_to(target)
    path = folder / "live.yaml"
    store = ZoneStore(path, load_with_zones(path).config.zones)
    first = store.next()
    assert [zone.zone_id for zone in first["zones"]] == ["Yard", "Gate"]
    target.write_text(YAML.replace("zone_id: Gate", "zone_id: Gate2"))
    second = store.next()
    assert [zone.zone_id for zone in second["zones"]] == ["Yard", "Gate2"] and second["base"] != first["base"]
    assert second["differs"] is True
    code, answer = store.save({"base": second["base"], "zones": [{"zone_id": "Yard", "from": "Yard"},
                                                                 {"zone_id": "Gate2", "from": "Gate2"}, NEW]})
    assert code == 200 and answer["state"] == "saved"  # beside the link, in the folder that is the user's own
    assert (folder / "live.zones.json").exists() and target.read_text().count("Doorway") == 0
    # a conflict's answer always carries what is on disk now
    code, answer = store.save({"base": first["base"], "zones": []})
    assert code == 409 and answer["next"]["base"] == store.next()["base"]


def test_the_store_reads_the_disk_again_only_when_a_file_changed(folder: Path, monkeypatch) -> None:
    path = folder / "live.yaml"
    running = load_with_zones(path).config.zones
    store = ZoneStore(path, running)
    reads = []
    real = config.load_with_zones
    monkeypatch.setattr("sentinel.status_page.load_with_zones", lambda p: reads.append(p) or real(p))
    first = store.next()
    assert store.next() == first and len(reads) == 1 and first["differs"] is False and first["folder"] is None
    text = json.dumps({"n": 1, "zones": [*KEEP, {"zone_id": "z2", "from": None, "polygon": DOORWAY}]})
    assert store.draft(text) is store.draft(text) and store.draft(text)["problem"] is None
    save_zones(path, first["base"], [*KEEP, NEW], saved_utc="2026-12-02T00:00:00Z")
    second = store.next()
    assert second != first and len(reads) == 2 and second["differs"] is True and second["source"] == "saved_file"
    assert store.draft(text)["problem"] == ("a zone of the list in force is missing: from this page a zone can be "
                                            "disabled, not removed")  # the same text against the new list: composed anew
    (folder / "live.zones.json").write_text("{}")
    assert store.next()["state"] == "problem" and "was not written by this revision" in store.next()["problem"]
    assert store.draft(json.dumps({"n": 2, "zones": []}))["problem"] == "the zones for the next launch cannot be read now"


# ---------------------------------------------------------------- framing guidance and the calibration trail (beta.2
# doorway batch, items 2 and 4): recent measured foot points, read for the page


def standing(r: Rig, x: float, y: float, frames: int = 36) -> None:
    """A confirmed person whose box's bottom centre is (x, y), for ``frames`` pictures of the live view."""
    r.tracked.place({1: (box_at(x, y), TrackStatus.CONFIRMED)})
    for _ in range(frames):
        r.picture()


def calibration(r: Rig, body: object, path: str = "/zones/calibration", **headers: Any):
    sent = {key: value for key, value in {**r.good(), "X-Sentinel-Control": None, **headers}.items() if value is not None}
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    code, _, data = r.request("POST", path, raw, sent)
    return code, json.loads(data) if data.startswith(b"{") else {}


def test_the_page_says_what_recent_foot_points_show_of_the_framing_with_their_count_and_age(rig, folder: Path) -> None:
    """A person stands with their box's bottom centre three pixels above the picture's bottom edge. The page's zones
    document carries the guidance made from the measured samples, and the dashboard says it under the zones: how
    many samples, how old, that they lie at the bottom edge, and what to do. Before any sample it says that too."""
    r = rig()
    before = r.document()["zones"]["framing"]
    assert before["state"] == "no_samples" and before["samples"] == 0
    assert "Framing: no samples yet" in r.request("GET", "/dashboard")[2].decode()
    standing(r, 0.50, 0.994)
    guide = r.document()["zones"]["framing"]
    assert guide["state"] == "ok" and guide["samples"] >= 8 and guide["frame"] == {"width": 640, "height": 480}
    [edge] = [item for item in guide["warnings"] if item["kind"] == "edge"]
    assert (edge["side"], edge["near"], edge["px"]) == ("bottom", guide["samples"], 5)
    page = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", r.request("GET", "/dashboard")[2].decode())).split())
    assert "Framing: 1 thing to check" in page
    assert f"{guide['samples']} of {guide['samples']} samples lie within 5 px of the picture's bottom edge" in page
    assert "aim the camera lower" in page and "measured foot points" in page and "newest" in page
    assert "feet are visible" not in page
    # the plain status document, which tools read, is as it was: the guidance is in the page's documents only
    assert "zones" not in json.loads(r.request("GET", "/status.json")[2])


def test_the_same_samples_are_compared_with_the_active_zones_and_with_the_draft(rig, folder: Path) -> None:
    """While the editor is open the device compares its recent samples with the zones active in this run and with the
    draft it is sent, by the rule's own test: spatial inclusion only. Only this page may ask, the operator's key is
    not needed to look, and nothing is kept or written."""
    r = rig()
    standing(r, 0.70, 0.60)  # in the draft's doorway; not in Gate; Yard's rule tests the box's centre, not the foot
    files = sorted(path.name for path in folder.iterdir())
    draft = [*KEEP, {"zone_id": "z2", "from": None, "polygon": DOORWAY}]
    code, answer = calibration(r, {"n": 3, "zones": draft})
    assert code == 200 and answer["draft"] == {"n": 3, "problem": None} and answer["basis"] == "spatial_only"
    count = answer["count"]
    assert count >= 8 and len(answer["samples"]) == count and answer["frame"] == {"width": 640, "height": 480}
    assert all(len(sample) == 4 and sample[:3] == [0.7, 0.6, False] for sample in answer["samples"])
    assert isinstance(answer["newest_ms"], int) and answer["oldest_ms"] >= answer["newest_ms"]
    active = {zone["zone_id"]: zone for zone in answer["active"]}
    drafted = {zone["zone_id"]: zone for zone in answer["drafted"]}
    assert set(active) == {"Yard", "Gate"} and (active["Gate"]["inside"], active["Gate"]["basis"]) == (0, "spatial_only")
    # a zone whose rule tests the centre of the box is not compared with foot points, and says so
    assert (active["Yard"]["inside"], active["Yard"]["basis"]) == (None, "other_point")
    assert drafted["z2"]["inside"] == count and drafted["z2"]["basis"] == "spatial_only"
    assert isinstance(answer["made_in_ms"], (int, float)) and answer["made_in_ms"] < 250
    assert "accuracy" not in json.dumps(answer) and "track" not in json.dumps(answer)
    # a draft moved off the samples: the same samples, none inside it
    moved = [*KEEP, {"zone_id": "z2", "from": None, "polygon": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]}]
    code, answer = calibration(r, {"n": 4, "zones": moved})
    assert code == 200 and {zone["zone_id"]: zone["inside"] for zone in answer["drafted"]}["z2"] == 0
    # a draft the validator refuses: the samples and the active zones' counts, and why the draft has none
    code, answer = calibration(r, {"n": 5, "zones": [*KEEP, {"zone_id": "z2", "from": None, "polygon": [[0, 0], [1, 1]]}]})
    assert code == 200 and answer["drafted"] is None and "at least 3 points" in answer["draft"]["problem"]
    assert len(answer["active"]) == 2
    # only this page, and never more than a draft
    assert calibration(r, {"n": 6, "zones": draft}, **{"X-Sentinel-Token": "0" * 32})[0] == 403
    assert calibration(r, {"n": 6, "zones": draft}, Origin="http://example.com")[0] == 403
    assert calibration(r, {"n": 6, "zones": draft, "extra": 1})[0] == 400
    assert calibration(r, b"x" * 20000)[0] in (400, 413)
    assert sorted(path.name for path in folder.iterdir()) == files  # nothing was written


def test_the_editor_is_told_which_edge_of_a_draft_decides_before_anything_is_saved(rig, folder: Path) -> None:
    """Beta.2 fix13 (B5), the preview: a person stands with the foot point one pixel left of a draft's left edge. The
    device's answer to the editor names that edge with the counts for the edge alone moved 2 px out and 2 px in, on
    the very samples, in the lines the editor shows for the draft; every other edge changes nothing. It is an answer
    about a draft: no zone of this run is changed and nothing is written."""
    r = rig()
    standing(r, 0.70, 0.60)  # every sample at 448 of 640 px across
    files = sorted(path.name for path in folder.iterdir())
    before = json.dumps(r.document()["zones"]["next"], sort_keys=True)  # what the next launch would read
    left = 449 / 640
    draft = [*KEEP, {"zone_id": "z2", "from": None, "polygon": [[left, 0.5], [0.9, 0.5], [0.9, 0.7], [left, 0.7]]}]
    code, answer = calibration(r, {"n": 3, "zones": draft})
    assert code == 200 and answer["draft"] == {"n": 3, "problem": None}
    count = answer["count"]
    z2 = {zone["zone_id"]: zone for zone in answer["drafted"]}["z2"]
    assert count >= 8 and z2["inside"] == 0
    edges = {edge["side"]: (edge["inside"], edge["out_2px"], edge["in_2px"]) for edge in z2["edges"]}
    assert edges == {"left": (0, count, 0), "top": (0, 0, 0), "right": (0, 0, 0), "bottom": (0, 0, 0)}
    said = " ".join(answer["lines"])
    assert (f"Zone z2, its left edge: 0 of {count} samples are inside the zone; with that edge alone 2 px further out, "
            f"{count}; 2 px further in, 0.") in said
    assert "more samples inside is not proof that the zone works better" in said and "Nothing is changed for you" in said
    assert isinstance(answer["made_in_ms"], (int, float)) and answer["made_in_ms"] < 250
    assert {zone["zone_id"] for zone in answer["active"]} == {"Yard", "Gate"}  # this run's zones, as they were
    assert json.dumps(r.document()["zones"]["next"], sort_keys=True) == before  # and nothing was saved for the next
    assert sorted(path.name for path in folder.iterdir()) == files  # nothing was written
    assert "zones" not in json.loads(r.request("GET", "/status.json")[2])  # and the plain status is as it was


def test_a_page_without_the_zone_editor_neither_compares_nor_clears_the_samples(rig) -> None:
    """Beta.2 doorway batch (review of 17a24f2..fa1e672): clearing the samples is the editor's button. A page that
    shows the zones without the editor answers its request as it answers the comparison's and the preview's."""
    r = rig(editor=False)
    standing(r, 0.50, 0.994)
    kept = r.document()["zones"]["framing"]["samples"]
    assert kept >= 8
    assert calibration(r, {"n": 1, "zones": KEEP})[0] == 404
    assert calibration(r, {}, path="/zones/calibration/clear")[0] == 404
    assert r.document()["zones"]["framing"]["samples"] == kept  # nothing was cleared


def test_the_samples_start_again_when_the_operator_says_the_camera_was_moved(rig) -> None:
    r = rig()
    standing(r, 0.50, 0.994)
    assert r.document()["zones"]["framing"]["samples"] >= 8
    assert calibration(r, {"unexpected": 1}, path="/zones/calibration/clear")[0] == 400
    assert calibration(r, {}, path="/zones/calibration/clear", **{"X-Sentinel-Token": "0" * 32})[0] == 403
    assert r.document()["zones"]["framing"]["samples"] >= 8  # a refused request clears nothing
    code, answer = calibration(r, {}, path="/zones/calibration/clear")
    assert (code, answer) == (200, {"state": "cleared"})
    cleared = r.document()["zones"]["framing"]
    assert (cleared["state"], cleared["samples"], cleared["reset_why"]) == ("no_samples", 0, "operator")
    assert "since the samples were cleared" in r.request("GET", "/dashboard")[2].decode()
