"""Beta.2 fix16, fix19: the runs of the two chat setups, assembled end to end by the runtime's own ``assemble`` on
recording devices (tests/support/chat_setups.py).

- **supported, setup A and setup B**: ``--scene --chat`` on a run that a chat qualification record OF ITS OWN SETUP
  covers exactly. Chat is admitted: its plain reason, no word of a validation run for chat anywhere, the page says
  "Visual chat · Supported", and the guard's requirement for that setup is met. Setup A is a monitoring run. Setup B
  still needs ``--face-validation`` and ``--identity-retention``, keeps its experimental face and retention
  notices, and is a validation run whose cases stay out of monitoring history.
- **the other setup's record**: admits nothing, and the run says which setup's approval is pending.
- **not exactly the setup**: no retention, an experiment, snapshots, the zone diagnostic, a notification channel.
- **what loaded is not the setup**: a detector, a scene server or, in setup B, a face stage or an enrollment that
  did not load as asked takes the admission back.
- **while the run goes on**: a part turned off is said and the page no longer says Supported; another picture or
  another enrollment makes chat wait.
- **experimental**: ``--chat --chat-validation``. A validation run on any build, also beside a record that would
  cover the run: it says that it is one, of which setup, and whether that setup's approval is recorded.
- **core only**: no scene model and no chat. Nothing of chat exists, is read or is said.

Every record here is SYNTHETIC (made for a synthetic accepted profile, passed explicitly, never in the registry):
it shows the wiring, and is evidence of nothing.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from chat_approvals import PLATFORM  # noqa: E402
from chat_setups import PLAIN, SCENE_PROFILE, World, frame_read, world  # noqa: E402
from face_runs import GALLERY  # noqa: E402
from status_fixtures import incident_store  # noqa: E402

from sentinel import cli  # noqa: E402
from sentinel.contracts import PixelFormat  # noqa: E402
from sentinel.media.capture import DecodedFrame  # noqa: E402
from sentinel.media.clock import SystemClock  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.chat import CHAT_ADMISSION, VALIDATION_NOTE, ChatQuestion  # noqa: E402
from sentinel.status_page import (  # noqa: E402
    CHAT_FACE_STAYS,
    CHAT_NOT_IN_EFFECT,
    CHAT_SUPPORTED,
    FACE_FLAG,
    FEATURE_VALIDATION,
    FEATURES_COMBINED,
    FEATURES_SETUP_B,
    FEATURES_SETUP_B_BEFORE,
    RETENTION_FLAG,
    build_status,
    read_store,
    status_regions,
)

ROOT = Path(__file__).resolve().parents[2]
SETUPS = [ca.SETUP_A, ca.SETUP_B]
IDS = ["setup A", "setup B"]


def guard():
    if str(ROOT / "benchmarks" / "runner") not in sys.path:  # the guard imports its own neighbours by name
        sys.path.insert(0, str(ROOT / "benchmarks" / "runner"))
    spec = importlib.util.spec_from_file_location("step5_guard_for_chat", ROOT / "benchmarks/runner/step5_guard.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def worlds(tmp_path: Path, accepted_scene):
    """``worlds(setup)``: that setup's synthetic world (made once per test)."""
    made: dict[str, World] = {}

    def of(setup: ca.ChatProfile) -> World:
        if setup.key not in made:
            (tmp_path / setup.key).mkdir()
            made[setup.key] = world(tmp_path / setup.key, accepted_scene, setup)
        return made[setup.key]

    yield of
    for item in made.values():
        item.close()


def layer(html: str, text: str) -> str | None:
    """How ``text`` stands in ``html``: "current" (in a claim's current layer, shown while the page is current),
    "old" (in what replaces a claim once the page is not current), "plain", or None when it is not there."""
    at = html.find(text)
    if at < 0:
        return None
    current, old = html.rfind("class=cur>", 0, at), html.rfind("class=old>", 0, at)
    return "plain" if current < 0 and old < 0 else "current" if current > old else "old"


def page(tmp_path: Path, status: dict[str, Any], view: dict[str, str]) -> dict[str, str]:
    """The page's regions as the page server writes them for this run's own status."""
    folder = tmp_path / "page"
    folder.mkdir(exist_ok=True)
    if not (folder / "sentinel.db").exists():
        incident_store(folder / "sentinel.db", count=1)
    built = build_status(status, read_store(folder / "sentinel.db"), datetime.now(timezone.utc))
    return status_regions({**built, "chat": view, "controls": {"enabled": True}})


# ---------------------------------------------------------------- supported: each setup, by its own record


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_a_supported_run_is_admitted_without_the_validation_flag_and_the_page_says_supported(worlds, setup) -> None:
    w = worlds(setup)
    assembly, calls, status = w.run("supported", records={w.rid: w.covering})
    start, chat = assembly.startup, assembly.runtime.chat
    assert ("chat_request", "lfm3-vl") in calls and chat.usable
    assert start["chat"] == {"state": "available", "reason": PLAIN}
    decided = start["chat_admission"]
    assert {key: decided[key] for key in ("state", "criteria", "profile", "qualification")} == {
        "state": "supported", "criteria": setup.criteria_id, "profile": setup.key, "qualification": w.rid}
    assert "difference" not in decided and "approval" not in decided
    assert decided["facts"] == {
        "features": list(setup.features), "stream_profile": setup.stream_profile, "profile_id": SCENE_PROFILE,
        "model_set": "lfm3-vl", "device_artifacts": False, "code_identity": ca.code_identity(),
        "platform": {"device_model": PLATFORM.device_model, "l4t": "36.4.7", "kernel": "5.15.148-tegra"},
        "options": ["feature_controls", "live_preview"], "notification_channels": 0,
        "face": None if setup.face is None else setup.face.record(), "settings": []}
    summary = status["components"]["chat"]
    assert summary["state"] == "available" and summary["validation_run"] is False
    assert summary["admission"] == {"state": "supported", "criteria": setup.criteria_id, "profile": setup.key,
                                    "qualification": w.rid, "in_effect": True,
                                    "picture": list(w.covering.stream_size)}
    assert VALIDATION_NOTE not in str(start["chat"]) + str(summary)
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["validation"]) == ("running", "qualified")
    assert FEATURE_VALIDATION["qualified"].startswith("Visual chat · Supported: a qualification record of this build")
    regions = page(w.tmp, status, chat.availability())
    row = regions["chat-state"]
    assert CHAT_SUPPORTED == "Visual chat · Supported" and CHAT_SUPPORTED in row and "Available" in row
    assert "Experimental" not in row and CHAT_NOT_IN_EFFECT not in row
    assert f"<code>{w.rid}</code>" in regions["chat-about"] and f"approves setup {setup.letter} (" in regions["chat-about"]
    assert FEATURE_VALIDATION["qualified"] in regions["features"].replace("&#x27;", "'")
    g = guard()
    assert g.readiness_problem(setup.supported_readiness, start, "25/25") is None
    assert g.readiness_problem(setup.qualification_readiness, start, "25/25") == (
        "chat_not_available_as_validation_run:available")
    other = ca.SETUP_B if setup is ca.SETUP_A else ca.SETUP_A  # the other setup's requirement is never met by it
    assert g.readiness_problem(other.supported_readiness, start, "25/25") == f"stream_profile_{setup.stream_profile}"
    assert g.readiness_problem(setup.supported_readiness, start, "17/17") == "scene_server_not_ready"


def test_setup_a_is_a_monitoring_run_without_any_face_recognition(worlds) -> None:
    w = worlds(ca.SETUP_A)
    assembly, calls, status = w.run("supported", records={w.rid: w.covering})
    assert "face" not in assembly.startup and "face_problem" not in assembly.startup
    assert status["components"]["face"]["state"] == "disabled"
    assert not any(call[0] in ("face_load", "window_detection") for call in calls)
    regions = page(w.tmp, status, assembly.runtime.chat.availability())
    assert CHAT_FACE_STAYS not in regions["chat-about"] and FEATURES_SETUP_B not in regions["features"]
    # a monitoring run like any other: the command line that started it carries no validation flag
    assert ca.SETUP_A.history == "monitoring"
    assert cli.earlier_runs_records(w.tmp / "obs" / "obs-20261224T100000Z" / "db",
                                    validation=False).history == "monitoring"


def test_setup_b_keeps_face_recognition_and_retention_experimental_and_its_cases_in_validation_history(worlds) -> None:
    """Only chat is approved in setup B. The run still is a face validation run with identity retention: both
    notices stay, the pair's own notice says what is and is not approved, and its history is the validation one."""
    w = worlds(ca.SETUP_B)
    assembly, calls, status = w.run("supported", records={w.rid: w.covering})
    start = assembly.startup
    assert ("face_load",) in calls and ("window_detection",) in calls
    assert start["face"] == {"validation_run": True, "identities_enrolled": 1, "detection": "head_windows",
                             "stage": dict(ca.MAIN_FACE.stage)} and start["face_problem"] is None
    assert start["identity_retention"] == dict(ca.MAIN_FACE.retention) and start["identity_track_once"] is True
    face = status["components"]["face"]
    assert face["validation_run"] is True and face["identities_enrolled"] == 1
    assert face["policy"]["track_once"] is True and face["policy"]["retention"]["experimental"] is True
    items = status["features"]["items"]
    assert items["face"]["validation"] == "pending_validation" and items["chat"]["validation"] == "qualified"
    regions = page(w.tmp, {**status, "live": {**(status.get("live") or {}), "faces": []}}, assembly.runtime.chat.availability())
    assert FACE_FLAG in regions["faces"] and RETENTION_FLAG in regions["faces"]  # each its own, whatever chat is
    assert FACE_FLAG == "Experimental · pending validation" and RETENTION_FLAG == "Experimental · track retention"
    assert CHAT_FACE_STAYS in regions["chat-about"]
    assert FEATURE_VALIDATION["pending_validation"] in regions["features"]
    assert layer(regions["features"], FEATURES_SETUP_B) == "current"
    assert layer(regions["features"], FEATURES_SETUP_B_BEFORE) == "old"
    assert FEATURES_COMBINED not in regions["features"]  # "checked separately only" is not true of this run
    # the run is a validation run: --face-validation makes it one, whatever admits its chat
    assert ca.SETUP_B.history == "validation"
    assert cli.earlier_runs_records(w.tmp / "obs" / "obs-20261224T120000Z" / "db",
                                    validation=True).history == "validation"
    g = guard()
    assert g.readiness_problem("face_chat_windows_supported", start, "25/25") is None
    assert g.readiness_problem("face_chat_windows", start, "25/25") == "chat_not_available_as_validation_run:available"
    assert g.readiness_problem("core_chat_supported", start, "25/25") == "stream_profile_main_single"


# ---------------------------------------------------------------- pending: no record, or the other setup's


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_an_unqualified_run_leaves_chat_unavailable_says_why_and_reaches_no_model(worlds, setup) -> None:
    w = worlds(setup)
    assembly, calls, status = w.run("unqualified")  # no record at all
    start, chat = assembly.startup, assembly.runtime.chat
    assert start["chat"] == {"state": "unavailable", "reason": CHAT_ADMISSION.reason} and not chat.usable
    assert start["chat_admission"]["state"] == "validation_only"
    assert start["chat_admission"]["difference"] == "no_qualification_record"
    assert start["chat_admission"]["profile"] == setup.key and "qualification" not in start["chat_admission"]
    assert chat.ask(ChatQuestion("Is the door open?")) == (503, {"state": "unavailable",
                                                                "reason": CHAT_ADMISSION.reason})
    assert chat.hold()[0] == 503 and chat.counters["accepted"] == 0
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["why"], item["validation"]) == ("unavailable", "not_admitted", "not_admitted")
    assert status["components"]["chat"]["admission"]["state"] == "validation_only"
    g = guard()
    assert g.readiness_problem(setup.supported_readiness, start, "25/25") == "chat_not_available_as_admitted:unavailable"
    assert g.readiness_problem(setup.qualification_readiness, start, "25/25") == (
        "chat_not_available_as_validation_run:unavailable")
    row = page(w.tmp, status, chat.availability())["chat-state"]
    assert "Unavailable" in row and "operator-run resource and interference checks" in row
    assert CHAT_SUPPORTED not in row


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_the_other_setup_s_record_admits_nothing_and_the_run_names_the_setup_that_is_pending(worlds, setup) -> None:
    """The defect: with face recognition selected the launch was told ``features_face`` against setup A's record,
    and nothing could ever cover it. Now each run is decided by a record of its own setup, or told that its own
    setup's approval is pending; the other setup's record is not looked at, and admits nothing here."""
    w = worlds(setup)
    other = worlds(ca.SETUP_B if setup is ca.SETUP_A else ca.SETUP_A)
    assembly, _, status = w.run("pending", records={other.rid: other.covering})
    start, chat = assembly.startup, assembly.runtime.chat
    reason = (f"not admitted: no approval of setup {setup.letter} is recorded in this build (its qualification is "
              "pending), so chat stays unavailable")
    assert start["chat"] == {"state": "unavailable", "reason": reason} and not chat.usable
    assert {key: start["chat_admission"].get(key) for key in ("state", "profile", "difference", "qualification")} == {
        "state": "validation_only", "profile": setup.key, "difference": "no_record_for_setup", "qualification": None}
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    regions = page(w.tmp, status, chat.availability())
    assert f"no approval of setup {setup.letter} is recorded" in regions["chat-state"]
    assert CHAT_SUPPORTED not in "".join(regions.values()) and "Supported" not in regions["features"]
    assert guard().readiness_problem(setup.supported_readiness, start, "25/25") == (
        "chat_not_available_as_admitted:unavailable")
    # and with both records each setup is admitted by its own
    both = {w.rid: w.covering, other.rid: other.covering}
    assembly, _, _ = w.run("both", records=both)
    assert assembly.startup["chat_admission"]["qualification"] == w.rid


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
@pytest.mark.parametrize(("change", "difference"), [
    ({"platform": dataclasses.replace(PLATFORM, l4t="36.4.4")}, "platform"),
    ({"platform": ca.PlatformFacts(None, None, "6.8.0-generic")}, "platform"),  # a machine that is no Jetson
    ({"record": {"code_identity": "0" * 64}}, "build"),  # a stale record: another build's
    ({"record": {"profile_id": "step4cand-lfm3cap-20261028T174508Z"}}, "record_invalid"),
    ({"record": {"status": ca.QualificationStatus.PENDING}}, "record_invalid"),
    ({"record": {"status": ca.QualificationStatus.WITHDRAWN}}, "record_invalid"),
    ({"record": {"questions_cancelled_for_scene": 0}}, "record_invalid"),
    ({"record": {"feature_changes": 1}}, "record_invalid"),
    ({"record": {"workloads_running_captures": 3}}, "record_invalid"),
])
def test_a_record_that_does_not_cover_the_run_admits_nothing_and_the_run_says_the_first_difference(
        worlds, setup, change: dict, difference: str) -> None:
    w = worlds(setup)
    held = w.record(**change.get("record", {}))
    assembly, _, _ = w.run("mismatch", records={w.rid: held}, platform=change.get("platform", PLATFORM))
    start, chat = assembly.startup, assembly.runtime.chat
    assert not chat.usable and start["chat"]["state"] == "unavailable"
    assert start["chat"]["reason"] == (f"not admitted: chat qualification {w.rid} of setup {setup.letter} does not "
                                       f"cover this run ({ca.NOT_COVERED[difference]}), so chat stays unavailable")
    assert (start["chat_admission"]["state"], start["chat_admission"]["difference"]) == ("validation_only", difference)
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    assert guard().readiness_problem(setup.supported_readiness, start, "25/25") == (
        "chat_not_available_as_admitted:unavailable")


# ---------------------------------------------------------------- not exactly the setup; not what loaded


@pytest.mark.parametrize(("setup", "options", "sections", "difference"), [
    (ca.SETUP_A, {"snapshots": True}, {}, "options"),
    (ca.SETUP_A, {"zone_overlay": True}, {}, "options"),
    (ca.SETUP_A, {"feature_controls": False}, {}, "options"),
    (ca.SETUP_A, {}, {"notifications": {"channels": ["telegram"]}}, "notification_channels"),
    (ca.SETUP_B, {"snapshots": True}, {}, "options"),
    (ca.SETUP_B, {"face": {"retention": False}}, {}, "face_retention"),  # no --identity-retention
    (ca.SETUP_B, {}, {"identity": {"retention_max_since_match_s": 120.0}}, "face_retention"),
    (ca.SETUP_B, {}, {"identity": {"match_threshold": 0.6}}, "face_pipeline"),  # a tuned threshold
    (ca.SETUP_B, {}, {"identity": {"confirmations": 3}}, "face_retention"),  # (it is retention's conflict count too)
    (ca.SETUP_B, {}, {"notifications": {"channels": ["telegram"]}}, "notification_channels"),
])
def test_a_run_that_is_not_exactly_its_setup_is_not_admitted_by_that_setup_s_record(
        worlds, setup, options: dict, sections: dict, difference: str) -> None:
    w = worlds(setup)
    assembly, _, _ = w.run("not-exactly", records={w.rid: w.covering}, config=w.config(**sections), **options)
    start, chat = assembly.startup, assembly.runtime.chat
    assert not chat.usable and start["chat"]["state"] == "unavailable"
    assert start["chat"]["reason"] == (f"not admitted: this run is not exactly setup {setup.letter} "
                                       f"({ca.NOT_THE_SETUP[difference]}), so chat stays unavailable")
    assert start["chat_admission"]["difference"] == difference and "qualification" not in start["chat_admission"]


def two_enrolled() -> Any:
    second = GALLERY.identities[0].model_copy(update={"identity_id": "idn-00000000000b"})
    return GALLERY.model_copy(update={"identities": (*GALLERY.identities, second)})


@pytest.mark.parametrize(("setup", "broken", "difference"), [
    (ca.SETUP_A, {"detector_fails": True}, "detector_not_loaded"),
    (ca.SETUP_A, {"layers": "24/25"}, "scene_not_loaded"),
    (ca.SETUP_A, {"vision_on_gpu": False}, "scene_not_loaded"),
    (ca.SETUP_B, {"detector_fails": True}, "detector_not_loaded"),
    (ca.SETUP_B, {"layers": "17/17"}, "scene_not_loaded"),
    (ca.SETUP_B, {"face_fails": True}, "face_not_loaded"),  # the weights did not load
    (ca.SETUP_B, {"gallery": None}, "face_not_loaded"),  # nobody is enrolled: no face workload runs
    (ca.SETUP_B, {"gallery": "two"}, "enrollment_count"),  # two enrollments: not the one this setup measures
])
def test_what_was_asked_for_is_not_what_loaded_the_admission_is_taken_back(worlds, setup, broken: dict,
                                                                         difference: str) -> None:
    """The decision is made before anything loads. A run that asked for the setup and did not load it (the
    detector, the scene server on the GPU, the face stage, exactly one enrollment) is not that setup."""
    w = worlds(setup)
    for name, value in broken.items():
        setattr(w, name, two_enrolled() if value == "two" else value)
    assembly, _, status = w.run("not-loaded", records={w.rid: w.covering})
    start, chat = assembly.startup, assembly.runtime.chat
    assert not chat.usable and start["chat"]["state"] == "unavailable"
    assert start["chat"]["reason"] == (
        f"not admitted: chat qualification {w.rid} of setup {setup.letter} covers that setup as loaded, and here "
        f"{ca.NOT_LOADED[difference]}, so chat stays unavailable")
    assert (start["chat_admission"]["state"], start["chat_admission"]["difference"]) == ("validation_only", difference)
    assert "in_effect" not in status["components"]["chat"]["admission"]
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    regions = page(w.tmp, status, chat.availability())
    assert CHAT_SUPPORTED not in "".join(regions.values())
    assert guard().readiness_problem(setup.supported_readiness, start, "25/25") is not None


# ---------------------------------------------------------------- while the run goes on


def refreshed(assembly: Any, w: World) -> tuple[dict[str, Any], dict[str, str]]:
    assembly.runtime._refresh_status(force=True)
    status = assembly.runtime.snapshot()
    return status, page(w.tmp, status, assembly.runtime.chat.availability())


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_another_picture_than_the_measured_one_makes_chat_wait_until_it_is_the_measured_one_again(worlds,
                                                                                               setup) -> None:
    """Setup A reads the 640 x 480 substream. A camera address that delivers another picture under the same stream
    profile is another setup than the one that was measured: chat waits, and the page does not say Supported."""
    w = worlds(setup)
    assembly, _, _ = w.run("picture", records={w.rid: w.covering})
    runtime, chat, measured = assembly.runtime, assembly.runtime.chat, w.covering.stream_size
    frame_read(runtime, measured)
    status, regions = refreshed(assembly, w)
    assert status["components"]["chat"]["admission"]["in_effect"] is True
    assert status["components"]["chat"]["admission"]["picture"] == list(measured)
    assert chat.availability()["state"] == "available"
    frame_read(runtime, (1920, 1080))
    status, regions = refreshed(assembly, w)
    admission = status["components"]["chat"]["admission"]
    assert (admission["in_effect"], admission["not_in_effect"], admission["picture"]) == (False, "frame_size", [1920, 1080])
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["frame_size"]}
    # (the third review) not "paused_by_gate": the memory gate is open, and the status says which pause this is
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["why"], item["problem"]) == ("busy", "setup_not_in_effect", ca.HOLD_REASON["frame_size"])
    assert status["components"]["chat"]["gate"]["open"] is True
    assert "Paused: the approved setup is not in effect" in regions["features"]
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    assert status["features"]["items"]["chat"]["validation"] == "not_in_effect"
    assert CHAT_SUPPORTED not in regions["chat-state"] and CHAT_NOT_IN_EFFECT in regions["chat-state"]
    assert "Paused" in regions["chat-state"] and "picture is not the size this setup was approved with" in regions["chat-state"]
    frame_read(runtime, measured)
    status, regions = refreshed(assembly, w)
    assert chat.availability()["state"] == "available" and status["components"]["chat"]["admission"]["in_effect"] is True
    assert status["features"]["items"]["chat"]["why"] == "running"


def test_a_part_of_the_setup_turned_off_is_said_and_the_page_no_longer_says_supported(worlds) -> None:
    w = worlds(ca.SETUP_B)
    assembly, _, _ = w.run("parts", records={w.rid: w.covering})
    runtime, chat = assembly.runtime, assembly.runtime.chat
    try:
        status, regions = refreshed(assembly, w)
        assert status["components"]["chat"]["admission"]["in_effect"] is True
        assert CHAT_SUPPORTED in regions["chat-state"]
        # the pair as setup B is a current claim; what replaces it on a page that is not current is the pair's caution
        assert layer(regions["features"], FEATURES_SETUP_B) == "current"
        assert layer(regions["features"], FEATURES_SETUP_B_BEFORE) == "old"
        runtime._face_on = False  # turned off in Features (the loop's own switch)
        runtime._core.set_face_recognition(runtime._face_capability())
        status, regions = refreshed(assembly, w)
        admission = status["components"]["chat"]["admission"]
        assert (admission["in_effect"], admission["not_in_effect"]) == (False, "face_off")
        # (the review of 24 December 2026) the approval is of the setup exactly: chat waits, it does not go on as
        # an admitted chat in a run that is for now neither setup
        assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["face_off"]}
        assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
        assert status["features"]["items"]["chat"]["validation"] == "not_in_effect"
        assert CHAT_SUPPORTED not in regions["chat-state"] and CHAT_NOT_IN_EFFECT in regions["chat-state"]
        assert "Paused" in regions["chat-state"]
        assert "face recognition is turned off, so this is not the whole approved setup." in regions["chat-state"]
        assert FEATURE_VALIDATION["not_in_effect"] in regions["features"]
        assert CHAT_SUPPORTED not in regions["features"] and regions["chat-about"] == ""
        runtime._face_on = True
        runtime._core.set_face_recognition(runtime._face_capability())
        runtime._core.set_scene_analysis(False)  # scene analysis turned off
        status, regions = refreshed(assembly, w)
        assert status["components"]["chat"]["admission"]["not_in_effect"] == "scene_off"
        assert CHAT_SUPPORTED not in regions["chat-state"]
        runtime._core.set_scene_analysis(True)
        status, regions = refreshed(assembly, w)
        assert status["components"]["chat"]["admission"]["in_effect"] is True and CHAT_SUPPORTED in regions["chat-state"]
    finally:
        pass


def test_an_enrollment_that_changed_closes_chat_until_the_next_start(worlds) -> None:
    """A revocation, a purge or a second enrollment while the run goes on: the one enrollment the setup was
    approved with is not what is in effect. (The second review.) The texts said "chat waits until it is in effect
    again", and this test set the enrollment back and asserted that chat went on in the same run. With the real
    gallery follower that never happens: its count of changes only grows. The run now keeps the change itself,
    says that it lasts until the next start, and the next start decides anew."""
    w = worlds(ca.SETUP_B)
    assembly, _, _ = w.run("enrollment", records={w.rid: w.covering})
    runtime, chat = assembly.runtime, assembly.runtime.chat
    assert refreshed(assembly, w)[0]["components"]["chat"]["admission"]["in_effect"] is True
    # the enrollment changes: two, none, and one again (the second removed): each is another setup's enrollment,
    # and the last is still not the gallery the run was approved and started with
    for identities, problem in ((2, None), (0, "no_identities_enrolled"), (1, None)):
        runtime._face.identities, runtime._gallery_problem = identities, problem
        status, regions = refreshed(assembly, w)
        admission = status["components"]["chat"]["admission"]
        assert (admission["in_effect"], admission["not_in_effect"]) == (False, "enrollment_changed"), identities
        assert CHAT_SUPPORTED not in regions["chat-state"] and CHAT_NOT_IN_EFFECT in regions["chat-state"]
        assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["enrollment_changed"]}
        assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503
    # said as what it is: not a wait that ends by itself
    reason = ca.HOLD_REASON["enrollment_changed"]
    assert reason.startswith("picture questions are closed until Sentinel is started again: ")
    assert "closed until Sentinel is started again" in regions["chat-state"]
    assert "until Sentinel is started again" in FEATURE_VALIDATION["not_in_effect"]
    assert runtime.chat_supported_summary() == {"in_effect_seen": True, "last": "enrollment_changed"}
    # the next start decides anew, from the gallery as it is then
    again, _, status = w.run("enrollment-again", records={w.rid: w.covering})
    assert status["components"]["chat"]["admission"]["in_effect"] is True
    assert again.runtime.chat.availability()["state"] == "available"


def test_the_runtime_s_own_gallery_follower_closes_an_approved_chat_when_the_gallery_file_changes(worlds) -> None:
    """The wiring a device has, with the runtime's own follower (identity.follow.GalleryFollower, unchanged) on a
    store whose fingerprint the test changes: the gallery on disk is found different once, and the one that is
    loaded holds exactly one usable enrollment again. Recognition resumes; chat does not, in this run. (The third
    review: an earlier form of this test wrote the follower's state by hand, in a combination the follower cannot
    produce, and asserted a recovery.)"""
    from sentinel.identity.follow import GalleryFollower

    w = worlds(ca.SETUP_B)
    w.fingerprint = "the gallery file as the run found it"
    assembly, _, _ = w.run("follower", records={w.rid: w.covering})
    runtime, chat = assembly.runtime, assembly.runtime.chat
    follower = runtime._face.gallery
    assert isinstance(follower, GalleryFollower) and follower.changes == 0
    assert refreshed(assembly, w)[0]["components"]["chat"]["admission"]["in_effect"] is True
    # Isolate the gallery transition from the host's memory load and from missing /proc on macOS.
    runtime._pressure = lambda: 3_000_000_000
    runtime.step(timeout_s=0)  # a step that finds the gallery as it was changes nothing
    assert follower.changes == 0 and chat.availability()["state"] == "available"
    w.fingerprint = "the gallery file written again"  # the same single enrollment, another file
    runtime.step(timeout_s=0)  # the step's first act: the gallery on disk is not the one in effect
    assert follower.changes == 1
    admission = runtime.snapshot()["components"]["chat"]["admission"]
    assert (admission["in_effect"], admission["not_in_effect"]) == (False, "enrollment_changed")
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["enrollment_changed"]}
    assert follower.wait(10.0)  # its load of the gallery now on disk, on its own thread
    runtime.step(timeout_s=0)  # the step that takes what was loaded
    assert runtime._face.identities == 1 and runtime._gallery_problem is None  # one enrollment, usable: recognition
    status, regions = refreshed(assembly, w)                                   # resumes; chat stays closed
    assert status["components"]["face"]["state"] == "available"
    assert status["components"]["chat"]["admission"]["not_in_effect"] == "enrollment_changed"
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["enrollment_changed"]}
    assert "closed until Sentinel is started again" in regions["chat-state"]
    assert runtime.chat_supported_summary() == {"in_effect_seen": True, "last": "enrollment_changed"}


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_before_a_picture_is_read_and_while_the_detector_or_the_scene_model_is_gone_nothing_says_supported(
        worlds, setup) -> None:
    """(The review of 24 December 2026.) The approved setup is in effect only when it is shown to be: a picture of
    the measured size has been read, the detector answers, the scene model runs. Before the first picture (a camera
    that never connects stays there), with a detector that fails every frame, or with a scene server that has
    exited, the status says which, the page does not say Supported, and chat waits."""
    w = worlds(setup)
    assembly, _, status = w.run("live", records={w.rid: w.covering}, seen=False)
    runtime, chat = assembly.runtime, assembly.runtime.chat
    assert assembly.startup["chat"] == {"state": "available", "reason": PLAIN}  # the decision, as loaded
    admission = status["components"]["chat"]["admission"]
    assert (admission["state"], admission["in_effect"], admission["not_in_effect"], admission["picture"]) == (
        "supported", False, "no_picture", None)
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["no_picture"]}
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    regions = page(w.tmp, status, chat.availability())
    assert CHAT_SUPPORTED not in "".join(regions.values()) and CHAT_NOT_IN_EFFECT in regions["chat-state"]
    assert status["features"]["items"]["chat"]["validation"] == "not_in_effect"
    # the first picture, of the measured size, before the detector has answered for it: read, and the setup is
    # not yet shown to run (the third review: "in effect" was said from this frame on, whatever the detector did)
    runtime._picture_size = tuple(w.covering.stream_size)
    status, regions = refreshed(assembly, w)
    assert status["components"]["chat"]["admission"]["not_in_effect"] == "detector_unavailable"
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["detector_unavailable"]}
    assert runtime.chat_supported_summary() == {"in_effect_seen": False, "last": "detector_unavailable"}
    frame_read(runtime, w.covering.stream_size)  # the detector answered for it
    status, regions = refreshed(assembly, w)
    assert status["components"]["chat"]["admission"]["in_effect"] is True and CHAT_SUPPORTED in regions["chat-state"]
    assert chat.availability()["state"] == "available"
    server = runtime._scene.server.status()
    for break_it, label, ends in (
            (lambda: frame_read(runtime, w.covering.stream_size, detector_problem="detector_failed (RuntimeError)"),
             "detector_unavailable", True),
            (lambda: setattr(server.state, "value", "exited"),  # llama-server has gone (the out-of-memory killer)
             "scene_unavailable", False)):
        break_it()
        status, regions = refreshed(assembly, w)
        admission = status["components"]["chat"]["admission"]
        assert (admission["in_effect"], admission["not_in_effect"]) == (False, label)
        assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON[label]}
        assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
        everything = "".join(regions.values())
        assert CHAT_SUPPORTED not in everything and CHAT_NOT_IN_EFFECT in regions["chat-state"]
        assert status["features"]["items"]["chat"]["validation"] == "not_in_effect"
        if ends:  # the detector answers for the next frame: the wait ends by itself, and is said as a wait
            assert ca.HOLD_REASON[label].startswith("picture questions wait: ")
            frame_read(runtime, w.covering.stream_size)
            status, regions = refreshed(assembly, w)
            assert status["components"]["chat"]["admission"]["in_effect"] is True
            assert chat.availability()["state"] == "available" and CHAT_SUPPORTED in regions["chat-state"]
        else:  # nothing restarts a scene model that stopped: said as closed until the next start, never as a wait
            assert ca.HOLD_REASON[label].startswith("picture questions are closed until Sentinel is started again: ")
            assert "closed until Sentinel is started again" in regions["chat-state"]


@pytest.mark.parametrize(("setup", "sections", "names"), [
    (ca.SETUP_A, {"scene": {"job_timeout_s": 120.0, "evidence_ttl_s": 120.0},
                  "scene_server": {"request_timeout_s": 120.0}},
     ["scene.evidence_ttl_s", "scene.job_timeout_s", "scene_server.request_timeout_s"]),
    (ca.SETUP_A, {"freshness": {"stale_after_s": 4.0, "offline_after_s": 12.0}},
     ["freshness.offline_after_s", "freshness.stale_after_s"]),
    (ca.SETUP_A, {"incidents": {"merge_window_s": 10.0}}, ["incidents.merge_window_s"]),
    (ca.SETUP_B, {"identity": {"face_pending_max_age_s": 30.0, "face_result_max_age_s": 60.0}},
     ["identity.face_pending_max_age_s", "identity.face_result_max_age_s"]),
    (ca.SETUP_B, {"capture": {"stream_profile": "main_single", "main_decode_threads": 4}},
     ["capture.main_decode_threads"]),
    (ca.SETUP_B, {"scene": {"job_timeout_s": 60.0, "evidence_ttl_s": 60.0},
                  "scene_server": {"request_timeout_s": 60.0}},
     ["scene.evidence_ttl_s", "scene.job_timeout_s", "scene_server.request_timeout_s"]),
])
def test_a_configuration_that_changes_a_measured_value_is_not_the_setup_and_the_run_names_what_was_changed(
        worlds, setup, sections: dict, names: list[str]) -> None:
    """(The review of 24 December 2026.) A scene deadline of two minutes makes "no missed scene deadline" empty,
    and a face result accepted a minute late is another face pipeline: the run is not the setup, with or without
    a record, and its starting line names the changed values (their names, never their values)."""
    w = worlds(setup)
    assembly, _, _ = w.run("settings", records={w.rid: w.covering}, config=w.config(**sections))
    start, chat = assembly.startup, assembly.runtime.chat
    assert not chat.usable and start["chat"]["state"] == "unavailable"
    assert start["chat"]["reason"] == (f"not admitted: this run is not exactly setup {setup.letter} "
                                       f"({ca.NOT_THE_SETUP['settings']}), so chat stays unavailable")
    assert start["chat_admission"]["difference"] == "settings" and "qualification" not in start["chat_admission"]
    assert start["chat_admission"]["facts"]["settings"] == names
    # as a validation run it states that it is no run of the setup: nothing a record could be made from
    validation, _, _ = w.run("settings-validation", config=w.config(**sections), validation=True)
    stated = validation.startup["chat_admission"]
    assert (stated["state"], stated["profile"], stated["criteria"], stated["difference"]) == (
        "validation_run", None, None, "settings")
    assert guard().readiness_problem(setup.qualification_readiness, validation.startup, "25/25") == (
        "chat_validation_run_of_another_setup")


def test_what_a_setup_binds_of_the_configuration_is_every_section_the_measured_behaviour_rests_on() -> None:
    """No knob is left out silently: every section of the configuration is either bound to its measured values,
    stated elsewhere in the run's facts, or one of the site's own (the camera's id, the zones, the adapters)."""
    from sentinel import demo_runtime
    from sentinel.config import IdentityConfig, SentinelConfig, parse_config

    bound = set(demo_runtime.CHAT_SETTINGS_SECTIONS) | set(demo_runtime.CHAT_SETTINGS_WITH_FACE)
    sites_own = {"config_version", "camera", "zones", "adapters"}
    counted = {"notifications"}  # its channels are counted in the facts; without one, its other values do nothing
    assert bound | sites_own | counted == set(SentinelConfig.model_fields)
    assert set(demo_runtime.CHAT_SETTINGS_STATED_ELSEWHERE) <= bound
    plain = parse_config({"config_version": 1, "camera": {"id": "cam-1"}})
    assert demo_runtime.chat_settings(plain, face=True) == () == demo_runtime.chat_settings(plain, face=False)
    # every identity value is bound in a run with face recognition, and none in a run without it
    for name, field in IdentityConfig.model_fields.items():
        if name == "display_labels":
            continue  # counted in the face facts
        default = field.default
        other = (not default) if isinstance(default, bool) else default / 2 if isinstance(default, float) else default + 1
        try:
            changed = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "identity": {name: other}})
        except Exception:  # noqa: BLE001 - a value the configuration itself refuses is no run at all
            continue
        assert demo_runtime.chat_settings(changed, face=True) == (f"identity.{name}",), name
        assert demo_runtime.chat_settings(changed, face=False) == (), name


def test_the_features_panel_names_each_feature_and_says_supported_only_of_a_running_chat_in_effect(worlds) -> None:
    """(The review of 24 December 2026, a regression of this fix found before any release.) Each row of the
    Features panel is titled with the feature's own name, never with its validation word; and the row for chat
    says Supported only while chat is running and the approved setup is in effect."""
    import re

    from sentinel.status_page import FEATURE_INFO, FEATURE_SUPPORTED_BEFORE

    w = worlds(ca.SETUP_B)
    assembly, _, status = w.run("panel", records={w.rid: w.covering})
    regions = page(w.tmp, status, assembly.runtime.chat.availability())
    titles = re.findall(r'data-key="f-([a-z_]+)"[^>]*>.*?<span class=fname>([^<]*)</span>', regions["features"], re.S)
    assert dict(titles) == {name: info[0] for name, info in FEATURE_INFO.items()}
    for word in ("qualified", "not_in_effect", "pending_validation", "None", "validation_run", "not_admitted"):
        assert f"<span class=fname>{word}</span>" not in regions["features"], word
    supported = FEATURE_VALIDATION["qualified"]
    assert supported in regions["features"] and FEATURE_SUPPORTED_BEFORE in regions["features"]  # a current claim
    assert FEATURES_SETUP_B in regions["features"]
    assert "Supported for this build, model and device by qualification" in regions["chat-about"]
    assert "Last reported as supported by qualification" in regions["chat-about"]  # what a stale page shows instead
    # the block's word alone shows nothing: an off, busy or failed chat says nothing of support
    for actual in ("off", "busy", "error", "starting", "unavailable"):
        doctored = {**status, "features": {**status["features"], "items": {
            **status["features"]["items"], "chat": {**status["features"]["items"]["chat"], "actual": actual}}}}
        features = page(w.tmp, doctored, assembly.runtime.chat.availability())["features"]
        assert supported not in features and FEATURE_SUPPORTED_BEFORE not in features, actual
        assert FEATURES_SETUP_B not in features, actual


def test_only_an_admitted_chat_is_ever_held_and_a_restart_decides_anew(worlds) -> None:
    w = worlds(ca.SETUP_A)
    first, _, _ = w.run("first", records={w.rid: w.covering})
    assert first.startup["chat_admission"]["state"] == "supported"
    # the next launch of a build whose record no longer covers it (withdrawn): nothing of the earlier run remains
    second, _, status = w.run("second", records={w.rid: w.record(status=ca.QualificationStatus.WITHDRAWN)})
    assert second.startup["chat"]["state"] == "unavailable" and second.startup["chat_admission"]["state"] == "validation_only"
    frame_read(second.runtime, (1920, 1080))
    status, regions = refreshed(second, w)
    assert "in_effect" not in status["components"]["chat"]["admission"]
    assert second.runtime.chat.availability()["state"] == "unavailable"  # not admitted: never "paused" by a hold
    assert CHAT_SUPPORTED not in "".join(regions.values()) and CHAT_NOT_IN_EFFECT not in "".join(regions.values())


# ---------------------------------------------------------------- a run that is really started (the second review)


class Camera:
    """A VideoSource for the real capture worker, whose picture the test sets. ``size`` None: connected, and no
    frame yet (the read waits). A connection keeps one size, as the capture worker requires: after a change it
    ends the connection, and the next one delivers the new size."""

    def __init__(self) -> None:
        self.size: tuple[int, int] | None = None
        self.ended = False

    def open(self) -> None:
        pass

    def read(self) -> DecodedFrame | None:
        time.sleep(1 / 60)
        while self.size is None and not self.ended:
            time.sleep(0.005)
        size = self.size
        if self.ended or size is None:
            return None
        return DecodedFrame(SimpleNamespace(shape=(size[1], size[0], 3)), size[0], size[1], PixelFormat.BGR)

    def close(self) -> None:
        pass


def test_an_approved_run_that_is_really_started_is_in_effect_only_while_it_reads_the_measured_picture(
        worlds, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second review: no test drove an approved run through ``start()`` and a frame. Every other test here
    writes the picture's size and the "the live check has begun" mark by hand, so the code that should write them
    (``start()``, ``_on_frame`` and its immediate check) could be deleted and the suite stayed green. Here the run
    is assembled and nothing of it is written: the real capture worker reads a camera whose picture the test sets,
    and the run is stepped as the command steps it."""
    from sentinel.status_page import FEATURE_CHAT_APPROVED, FEATURE_INFO, FEATURE_TURNED_OFF, FEATURE_TURNED_OFF_APPROVED

    w = worlds(ca.SETUP_A)
    camera = Camera()
    assembly = w.assembled("live", records={w.rid: w.covering}, source=camera, clock=SystemClock())
    runtime, chat, measured = assembly.runtime, assembly.runtime.chat, tuple(w.covering.stream_size)
    offered: list[tuple[tuple[int, int], str, str]] = []  # each frame as it became chat's newest; chat then
    put = runtime._recent.put

    def becomes_the_newest(frame: Any, image: Any) -> None:  # looked at only: nothing of the run is written
        available = chat.availability()
        offered.append(((frame.native_width, frame.native_height), available["state"], available["reason"]))
        put(frame, image)

    runtime._recent.put = becomes_the_newest  # type: ignore[method-assign]

    def admission() -> dict[str, Any]:
        return runtime.snapshot()["components"]["chat"]["admission"]

    def until(condition: Any, timeout_s: float = 30.0) -> None:
        deadline = time.monotonic() + timeout_s
        while not condition():
            assert time.monotonic() < deadline, (admission(), chat.availability(), offered[-3:])
            runtime.step(timeout_s=0.02)

    # the starting line is the decision's: made before anything is read, and nothing waits yet
    assert assembly.startup["chat_admission"]["state"] == "supported"
    assert assembly.startup["chat"]["state"] == "available"
    assert runtime.chat_supported_summary() == {"in_effect_seen": False, "last": "no_picture"}
    result, closed = None, False
    runtime.start()
    try:
        # started, and no picture read: admitted, not yet shown to be the approved setup
        assert (admission()["in_effect"], admission()["not_in_effect"]) == (False, "no_picture")
        assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["no_picture"]}
        assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503
        camera.size = measured
        until(lambda: chat.availability()["state"] == "available")
        until(lambda: admission().get("in_effect") is True)
        assert admission()["picture"] == list(measured)
        assert runtime.chat_supported_summary() == {"in_effect_seen": True, "last": None}
        # scene analysis turned off in Features, as an operator turns it off: chat waits, and the panel says so
        # (it said "The model stays loaded, so chat can still use it" and "either can be off while the other runs")
        assert runtime.controls.request("scene", "off")[0] == 202
        until(lambda: admission().get("not_in_effect") == "scene_off")
        assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["scene_off"]}
        regions = page(w.tmp, runtime.snapshot(), chat.availability())
        assert FEATURE_TURNED_OFF_APPROVED["scene"] in regions["features"]
        assert FEATURE_TURNED_OFF["scene"] not in regions["features"]
        assert FEATURE_CHAT_APPROVED in regions["features"] and FEATURE_INFO["chat"][1] not in regions["features"]
        assert runtime.controls.request("scene", "on")[0] == 202
        until(lambda: admission().get("in_effect") is True)
        assert chat.availability()["state"] == "available"
        # the camera now delivers another picture than the measured one
        camera.size = (704, 576)
        until(lambda: chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["frame_size"]}, 60.0)
        until(lambda: admission().get("not_in_effect") == "frame_size")
        assert admission()["picture"] == [704, 576]
        assert runtime.chat_supported_summary() == {"in_effect_seen": True, "last": "frame_size"}
        status = runtime.snapshot()
    finally:
        camera.ended = True
        runtime.request_stop()
        result = runtime.shutdown()
        closed = assembly.close(result)
    assert result["all_stopped"] and closed
    # At once, both ways. The first measured picture became chat's newest while chat still waited for the
    # detector's answer about it (the third review: "in effect" was said before the detector had processed one
    # frame), and the second found chat available: the wait ended with that answer, not at a later status refresh.
    # And no frame of another size was ever chat's newest while chat was available: that wait began before the
    # frame was anybody's.
    sizes = [size for size, _, _ in offered]
    assert offered[0] == (measured, "paused", ca.HOLD_REASON["detector_unavailable"])
    assert offered[1][:2] == (measured, "available") and (704, 576) in sizes
    assert {(state, reason) for size, state, reason in offered if size != measured} == {
        ("paused", ca.HOLD_REASON["frame_size"])}
    # the run's last line says it, in the declared form, and the launcher reads nothing else for "ran as supported"
    last = cli.stopped_line(runtime, result, closed)
    assert last["chat_supported"] == {"in_effect_seen": True, "last": "frame_size"}
    monkeypatch.syspath_prepend(str(ROOT / "benchmarks/runner"))
    import face_evidence  # the evidence profiles declare every field exactly

    (w.tmp / "run.jsonl").write_text(json.dumps({"run": "starting", "startup": assembly.startup}) + "\n"
                                     + json.dumps(last) + "\n")
    reading = face_evidence.read(w.tmp / "run.jsonl", "f2")
    assert reading.nonconforming == [], reading.content
    assert status["components"]["chat"]["admission"]["not_in_effect"] == "frame_size"


def test_a_run_whose_camera_never_delivers_the_measured_picture_says_at_its_stop_that_it_never_was_in_effect(
        worlds) -> None:
    """The false pass of the second review, at its source: admitted, loaded, ready by its starting line, and for
    the whole run another picture than the measured one. The stop line is what tells the launcher."""
    w = worlds(ca.SETUP_A)
    camera = Camera()
    camera.size = (640, 360)
    assembly = w.assembled("never", records={w.rid: w.covering}, source=camera, clock=SystemClock())
    runtime, chat = assembly.runtime, assembly.runtime.chat
    assert assembly.startup["chat_admission"]["state"] == "supported" and assembly.startup["chat"]["state"] == "available"
    runtime.start()
    try:
        deadline = time.monotonic() + 30.0
        while runtime.snapshot()["components"]["chat"]["admission"].get("not_in_effect") != "frame_size":
            assert time.monotonic() < deadline, runtime.snapshot()["components"]["chat"]["admission"]
            runtime.step(timeout_s=0.02)
            assert chat.availability()["state"] == "paused"  # at no step of this run
    finally:
        camera.ended = True
        runtime.request_stop()
        result = runtime.shutdown()
        closed = assembly.close(result)
    assert cli.stopped_line(runtime, result, closed)["chat_supported"] == {"in_effect_seen": False, "last": "frame_size"}


def test_a_run_whose_detector_never_answers_was_never_in_effect_though_it_read_the_measured_picture(worlds) -> None:
    """The third review's false pass: the "was in effect" mark was set at the first frame of the measured size,
    before the detector had processed any frame. A detector that loads and then fails on every frame gave a
    starting line without a problem (ready), a first frame that opened chat and set the mark, and a stop line the
    launcher turned into "chat ran as supported"."""
    w = worlds(ca.SETUP_A)
    w.track_fails = True
    camera = Camera()
    camera.size = tuple(w.covering.stream_size)
    assembly = w.assembled("no-detector", records={w.rid: w.covering}, source=camera, clock=SystemClock())
    runtime, chat = assembly.runtime, assembly.runtime.chat
    assert assembly.startup["chat_admission"]["state"] == "supported" and assembly.startup["detector_problem"] is None
    runtime.start()
    try:
        deadline = time.monotonic() + 30.0
        while runtime.snapshot()["frames"]["failed"] < 5:
            assert time.monotonic() < deadline, runtime.snapshot()["frames"]
            runtime.step(timeout_s=0.02)
            assert chat.availability()["state"] == "paused"  # at no step of this run
        runtime._refresh_status(force=True)
        admission = runtime.snapshot()["components"]["chat"]["admission"]
        assert (admission["in_effect"], admission["not_in_effect"], admission["picture"]) == (
            False, "detector_unavailable", list(w.covering.stream_size))
    finally:
        camera.ended = True
        runtime.request_stop()
        result = runtime.shutdown()
        closed = assembly.close(result)
    assert cli.stopped_line(runtime, result, closed)["chat_supported"] == {
        "in_effect_seen": False, "last": "detector_unavailable"}


def test_a_frame_the_detector_fails_on_makes_chat_wait_from_the_next_frame_on_and_its_answer_ends_the_wait(
        worlds) -> None:
    """The fourth review: the wait for the detector ended at once and began only at the next status refresh, up to
    half a second later. With a detector that fails now and then, questions were accepted about frames it had not
    answered for, and a wait that did begin was lifted by the next good frame. Both ways are immediate now."""
    w = worlds(ca.SETUP_A)
    camera = Camera()
    camera.size = tuple(w.covering.stream_size)
    assembly = w.assembled("flaky-detector", records={w.rid: w.covering}, source=camera, clock=SystemClock())
    runtime, chat = assembly.runtime, assembly.runtime.chat
    offered: list[tuple[str, str]] = []  # chat's state and reason as each frame became its newest
    put = runtime._recent.put

    def becomes_the_newest(frame: Any, image: Any) -> None:  # looked at only
        available = chat.availability()
        offered.append((available["state"], available["reason"]))
        put(frame, image)

    runtime._recent.put = becomes_the_newest  # type: ignore[method-assign]

    def steps_until(count: int) -> None:
        deadline = time.monotonic() + 30.0
        while len(offered) < count:
            assert time.monotonic() < deadline, (len(offered), count, chat.availability())
            runtime.step(timeout_s=0.02)

    waits = ("paused", ca.HOLD_REASON["detector_unavailable"])
    runtime.start()
    try:
        steps_until(3)
        assert offered[1][0] == offered[2][0] == "available"
        w.track_fails = True  # set between two steps of this loop: the next frame is the first the detector fails on
        failed_from = len(offered)
        steps_until(failed_from + 3)
        # that frame became chat's newest before the detector was asked; every frame after it finds chat waiting
        assert offered[failed_from][0] == "available"
        assert offered[failed_from + 1] == waits and offered[failed_from + 2] == waits
        w.track_fails = False  # the detector answers again from the next frame on
        mended_from = len(offered)
        steps_until(mended_from + 3)
        assert offered[mended_from] == waits  # became the newest before the detector answered for it
        assert offered[mended_from + 1][0] == offered[mended_from + 2][0] == "available"
    finally:
        camera.ended = True
        runtime.request_stop()
        result = runtime.shutdown()
        closed = assembly.close(result)
    assert result["all_stopped"] and closed


def test_a_healthy_approved_run_s_last_line_says_in_effect_to_its_end(worlds) -> None:
    """The third review: the last line's ``last`` was read after the runtime had stopped its own scene server and
    face worker, so a run that answered as supported until Ctrl-C ended with "scene model not running". What the
    runtime stops while it stops is no part of the setup that "was not in effect at the run's end"."""
    w = worlds(ca.SETUP_A)
    camera = Camera()
    camera.size = tuple(w.covering.stream_size)
    assembly = w.assembled("healthy", records={w.rid: w.covering}, source=camera, clock=SystemClock())
    runtime, chat = assembly.runtime, assembly.runtime.chat
    stopped: list[str] = []
    stop = runtime._scene.server.stop

    def server_stops(grace: Any) -> Any:  # as the real server: stopped, and it says so from then on
        stopped.append("scene_server")
        runtime._scene.server.status().state.value = "stopped"
        return stop(grace)

    runtime._scene.server.stop = server_stops
    runtime.start()
    try:
        deadline = time.monotonic() + 30.0
        while chat.availability()["state"] != "available":
            assert time.monotonic() < deadline, (chat.availability(), runtime.snapshot()["components"]["chat"])
            runtime.step(timeout_s=0.02)
        assert runtime.chat_supported_summary() == {"in_effect_seen": True, "last": None}
    finally:
        camera.ended = True
        runtime.request_stop()
        result = runtime.shutdown()
        closed = assembly.close(result)
    assert stopped == ["scene_server"] and result["all_stopped"] and closed
    assert cli.stopped_line(runtime, result, closed)["chat_supported"] == {"in_effect_seen": True, "last": None}


def test_the_stop_line_says_nothing_of_support_for_a_run_that_no_record_admitted(worlds) -> None:
    w = worlds(ca.SETUP_A)
    for name, options in (("validation", {"validation": True, "records": {w.rid: w.covering}}),
                          ("unqualified", {"records": {}})):
        assembly, _, _ = w.run(name, **options)
        assert assembly.runtime.chat_supported_summary() is None, name
        assert "chat_supported" not in cli.stopped_line(assembly.runtime, {"all_stopped": True}, True), name
    approved, _, _ = w.run("approved", records={w.rid: w.covering})
    assert cli.stopped_line(approved.runtime, {"all_stopped": True}, True)["chat_supported"] == {
        "in_effect_seen": True, "last": None}


def test_what_the_features_panel_says_of_a_part_that_is_off_follows_the_setup_that_was_approved() -> None:
    from sentinel.status_page import FEATURE_TURNED_OFF, FEATURE_TURNED_OFF_APPROVED, _feature_why

    off = {"why": "turned_off"}
    for name in ("scene", "face"):
        assert _feature_why(name, off) == FEATURE_TURNED_OFF[name]  # a validation run, or no chat: as before
        assert _feature_why(name, off, ca.SETUP_B) == FEATURE_TURNED_OFF_APPROVED[name]
        assert "questions about the picture wait until it is turned on again" in FEATURE_TURNED_OFF_APPROVED[name]
    assert _feature_why("scene", off, ca.SETUP_A) == FEATURE_TURNED_OFF_APPROVED["scene"]
    assert _feature_why("face", off, ca.SETUP_A) == FEATURE_TURNED_OFF["face"]  # setup A has no face part
    assert _feature_why("chat", off, ca.SETUP_B) == FEATURE_TURNED_OFF["chat"]
    assert "chat can still use it" not in "".join(FEATURE_TURNED_OFF_APPROVED.values())


def test_the_pair_s_line_above_the_page_is_a_claim_with_the_pair_s_caution_behind_it(worlds) -> None:
    """The second review, a regression of this fix: for the approved pair the line above the page (the Features
    panel lives in the Settings dialog) was dropped altogether, so a page that was no longer current said nothing
    of the pair there, while the Features block behind the closed dialog had switched to the pair's caution."""
    w = worlds(ca.SETUP_B)
    assembly, _, status = w.run("strip", records={w.rid: w.covering})
    regions = page(w.tmp, status, assembly.runtime.chat.availability())
    assert layer(regions["hidden"], FEATURES_SETUP_B) == "current"
    # (the third review) not current, it says what was last reported: "checked separately only; together they are
    # not validated" is not true of a run that a record of exactly this pair admitted
    assert layer(regions["hidden"], FEATURES_SETUP_B_BEFORE) == "old" and FEATURES_COMBINED not in regions["hidden"]
    assert 'data-key="hw-features-setup-b"' in regions["hidden"]
    assert 'data-key="hw-features-setup-b-before"' in regions["hidden"]
    assert CHAT_FACE_STAYS in regions["hidden"] and "this page is not current" in FEATURES_SETUP_B_BEFORE
    # the experimental pair (a validation run): the caution alone, plain, as it always was
    pair, _, status = w.run("strip-validation", validation=True)
    regions = page(w.tmp, status, pair.runtime.chat.availability())
    assert layer(regions["hidden"], FEATURES_COMBINED) == "plain" and FEATURES_SETUP_B not in regions["hidden"]


# ---------------------------------------------------------------- the validation run, and the others


@pytest.mark.parametrize("setup", SETUPS, ids=IDS)
def test_a_validation_run_stays_one_on_any_build_also_beside_a_record_that_would_cover_it(worlds, setup) -> None:
    w = worlds(setup)
    elsewhere = dataclasses.replace(PLATFORM, kernel="5.15.999-another")  # SYNTHETIC: another device's kernel
    earlier = w.record(code_identity="0" * 64)  # SYNTHETIC: the same record, naming another build
    for name, records, approval, platform in (
            ("experimental", {}, "pending", PLATFORM),
            ("experimental-with-record", {w.rid: w.covering}, "recorded", PLATFORM),
            # (the third review) an approval of this very build that does not cover this device is not "pending"
            ("experimental-other-device", {w.rid: w.covering}, "not_covering", elsewhere),
            # and a record that names another build is history: for this build the approval is pending
            ("experimental-earlier-build", {w.rid: earlier}, "pending", PLATFORM)):
        assembly, _, status = w.run(name, validation=True, records=records, platform=platform)
        start, chat = assembly.startup, assembly.runtime.chat
        assert start["chat"] == {"state": "available", "reason": f"{PLAIN} ({VALIDATION_NOTE})"} and chat.usable
        decided = start["chat_admission"]
        assert {key: decided.get(key) for key in ("state", "criteria", "profile", "approval", "qualification")} == {
            "state": "validation_run", "criteria": setup.criteria_id, "profile": setup.key, "approval": approval,
            "qualification": None}
        assert decided["facts"]["code_identity"] == ca.code_identity()  # what a record would name
        summary = status["components"]["chat"]
        assert summary["validation_run"] is True and summary["admission"]["state"] == "validation_run"
        assert "in_effect" not in summary["admission"] and summary["admission"]["approval"] == approval
        assert status["features"]["items"]["chat"]["validation"] == "validation_run"
        regions = page(w.tmp, status, chat.availability())
        row = regions["chat-state"]
        assert "Experimental</span>" in row and CHAT_SUPPORTED not in "".join(regions.values())
        assert (f"Validation run of setup {setup.letter}: its approval for this build is pending." in row) is (
            approval == "pending")
        assert (f"Validation run of setup {setup.letter}, as asked: this run is not the approved one." in row) is (
            approval == "recorded")
        assert (f"Validation run of setup {setup.letter}: an approval of this build exists and does not cover this "
                "run (another device, system software or model)." in row) is (approval == "not_covering")
        g = guard()
        assert g.readiness_problem(setup.qualification_readiness, start, "25/25") is None
        assert g.readiness_problem(setup.supported_readiness, start, "25/25") == (
            "chat_not_available_as_admitted:available")
    assert cli.earlier_runs_records(w.tmp / "obs" / "obs-20261224T110000Z" / "db",
                                    validation=True).history == "validation"


def test_a_validation_run_that_is_not_exactly_a_setup_says_so_and_is_no_qualification_run(worlds) -> None:
    w = worlds(ca.SETUP_B)
    assembly, _, _ = w.run("no-retention", validation=True, face={"retention": False})
    decided = assembly.startup["chat_admission"]
    assert (decided["state"], decided["profile"], decided["criteria"], decided["difference"]) == (
        "validation_run", None, None, "face_retention")
    # (the fourth review) a run that is no setup states nothing of an approval: none could cover it, and "pending"
    # was recorded in its starting line and every status all the same
    assert "approval" not in decided
    assert "approval" not in assembly.runtime.snapshot()["components"]["chat"]["admission"]
    g = guard()
    assert g.readiness_problem("face_chat_windows", assembly.startup, "25/25") is None  # the experimental pair, as before
    assert g.readiness_problem("face_chat_windows_qualification", assembly.startup, "25/25") == (
        "identity_retention_not_the_measured_rule")


def test_core_monitoring_alone_starts_reads_and_says_nothing_of_chat(worlds, monkeypatch: pytest.MonkeyPatch) -> None:
    w = worlds(ca.SETUP_A)
    asked: list[str] = []
    monkeypatch.setattr("sentinel.demo_runtime.decide_chat", lambda *a, **k: asked.append("decide"))
    monkeypatch.setattr("sentinel.demo_runtime.code_identity", lambda *a, **k: asked.append("identity") or "0" * 64)
    w.adapters = []
    assembly, calls, status = w.run("core", scene=None, chat=False, records={w.rid: w.covering})
    assert calls == [("detector_load",)] and asked == []  # no scene server, no chat request, no decision, no hashing
    assert assembly.runtime.chat is None
    assert "chat" not in assembly.startup and "chat_admission" not in assembly.startup
    assert "chat" not in status["components"]
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["why"], item["validation"]) == ("off", "not_started", None)
    assert guard().readiness_problem("core", assembly.startup) is None


def test_scene_analysis_without_chat_asks_for_no_decision_either(worlds) -> None:
    w = worlds(ca.SETUP_A)
    assembly, calls, _ = w.run("scene-only", chat=False, records={w.rid: w.covering})
    assert ("scene_server", "lfm3-vl") in calls and not any(call[0] == "chat_request" for call in calls)
    assert "chat" not in assembly.startup and "chat_admission" not in assembly.startup


def test_the_command_has_no_option_that_could_stand_for_a_record(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["run", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    options = {word.rstrip(",.;:)") for word in text.split() if word.startswith("--") and "chat" in word.lower()}
    assert options == {"--chat", "--chat-validation"}  # nothing that admits, qualifies or supports
    assert not any(word in text for word in ("--chat-admit", "--chat-qualif", "--chat-support", "--qualification",
                                             "--chat-setup", "--chat-profile"))
    assert "no option, file, environment value or earlier record stands for one" in text
    # the help names the two setups and claims nothing of this build: that is decided at the start of a run
    assert f"setup A: {ca.SETUP_A.says}" in text and f"setup B: {ca.SETUP_B.says}" in text
    assert "is approved for chat" not in text and "this build is qualified" not in text
    assert "chatqual-" not in text  # no record's id: an earlier build's record is not this command's to advertise
