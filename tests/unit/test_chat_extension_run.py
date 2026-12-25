"""Beta.2, the owner's decision of 25 December 2026: a run whose chat the owner's extension supports, assembled end
to end by the runtime's own ``assemble`` on recording devices (tests/support/chat_setups.py), and what its page
says while the run goes on.

Everything here is a STAND-IN. The world's record is synthetic, and so that it can be extended at all, the rule the
runtime knows is replaced for the test by one that names that record, with made-up earlier checksums for the five
files of the real rule (``extended``). The runtime's own files are read from disk as always, so the checksums that
are compared are real ones. Shown:

- the run is admitted without the validation flag, with chat's plain reason, and the guard's requirement for an
  approved setup B is met as it is: the starting line and the status state the extension beside the record;
- the page says "Supported by extension" and that this build was not retested live, in the Ask row, its
  information card and Features, and never the plain "Supported";
- while the run goes on the approved setup must be in effect exactly as for any admitted chat: face recognition or
  scene analysis turned off, another picture and a changed enrollment make chat wait, and the page says that;
- what loaded is confirmed as for any admitted chat, and files that are not the identified build extend nothing.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from chat_setups import BUILD_REGISTRY, PLAIN, World, frame_read  # noqa: E402
from test_chat_supported_run import guard, layer, page, refreshed, worlds  # noqa: E402, F401 - worlds is the fixture

from sentinel import status_page as sp  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.chat import ChatQuestion  # noqa: E402

PLAIN_SUPPORTED = re.compile(r"Visual chat · Supported(?! by extension)")
PLAIN_BEFORE = re.compile(r"last reported as supported(?! by extension)")


def extended(monkeypatch: pytest.MonkeyPatch, w: World) -> tuple[ca.ChatQualification, ca.ChatExtension]:
    """SYNTHETIC: this world's record as the record of an EARLIER build, and a stand-in rule and entry that extend
    it to this checkout's build: the five files of the build's own rule, with made-up earlier checksums. Nobody
    decided it and nothing was measured."""
    files, rule = ca.runtime_files(), ca.EXTENSION_RULE
    actual = dict(files)
    earlier = {path: hashlib.sha256(f"an earlier {path}".encode()).hexdigest() for path in rule.paths}
    measured = ca.identity_of(tuple((path, earlier.get(path, digest)) for path, digest in files))
    stand_in = dataclasses.replace(
        rule, source=w.rid, profile=w.setup.key, measured_identity=measured,
        fixed=tuple((path, earlier[path], actual[path]) for path, _, _ in rule.fixed),
        own=tuple((path, earlier[path]) for path, _ in rule.own))
    eid = ca.extension_id_for(w.rid, rule.approved_on)
    entry = ca.ChatExtension(
        extension_id=eid, status=ca.ExtensionStatus.APPROVED, source=w.rid, profile=w.setup.key,
        measured_identity=measured, extended_identity=ca.code_identity(), extended_commit="c" * 40,
        files=tuple((path, earlier[path], actual[path]) for path in rule.paths), approved_on=rule.approved_on,
        decision=f"{rule.approved_on}. SYNTHETIC: a test fixture; nobody decided anything",
        not_retested="SYNTHETIC: nothing was measured")
    record = w.record(code_identity=measured)
    monkeypatch.setattr(ca, "EXTENSION_RULE", stand_in)
    monkeypatch.setattr(ca, "registry", lambda: {w.rid: record})  # the build's registry, as a stand-in: the
    monkeypatch.setattr(ca, "registry_extensions", lambda: {eid: entry})  # record and the one extension of it
    monkeypatch.setattr(sp, "registry_extensions", lambda: {eid: entry})
    return record, entry


def unescaped(html: str) -> str:
    return html.replace("&#x27;", "'")


def test_an_extended_run_is_admitted_like_any_approved_run_and_says_by_extension_everywhere(worlds, monkeypatch) -> None:
    w = worlds(ca.SETUP_B)
    earlier = w.record(code_identity="ab" * 32)
    # before the decision: the record names another build, and the run is the validation-only run it was
    _, _, before = w.run("pending", records={w.rid: earlier})
    told = before["components"]["chat"]["admission"]
    assert (told["state"], told["difference"], told["qualification"]) == ("validation_only", "build", w.rid)
    assert "extension" not in told and before["components"]["chat"]["state"] == "unavailable"

    record, entry = extended(monkeypatch, w)
    eid = entry.extension_id
    # records handed to a run are the whole registry of that run: the build's own extension is not read beside them
    _, _, alone = w.run("handed", records={w.rid: record})
    assert alone["components"]["chat"]["admission"]["difference"] == "build"
    assembly, calls, status = w.run("extended", records=BUILD_REGISTRY)
    start, chat = assembly.startup, assembly.runtime.chat
    assert ("chat_request", "lfm3-vl") in calls and chat.usable
    assert start["chat"] == {"state": "available", "reason": PLAIN}  # the plain reason: no word of a validation run
    decided = start["chat_admission"]
    assert {key: decided[key] for key in ("state", "criteria", "profile", "qualification", "extension")} == {
        "state": "supported", "criteria": "chat-face-v1", "profile": "main_face_chat", "qualification": w.rid,
        "extension": eid}
    assert "difference" not in decided and "approval" not in decided
    assert decided["facts"]["code_identity"] == ca.code_identity() != record.code_identity  # not the measured build
    summary = status["components"]["chat"]
    assert summary["state"] == "available" and summary["validation_run"] is False
    assert summary["admission"] == {"state": "supported", "criteria": "chat-face-v1", "profile": "main_face_chat",
                                    "qualification": w.rid, "extension": eid, "in_effect": True,
                                    "picture": list(record.stream_size)}
    # the guard, unchanged: its requirement for an approved setup B is met, and never the qualification run's
    g = guard()
    assert g.readiness_problem("face_chat_windows_supported", start, "25/25") is None
    assert g.readiness_problem("face_chat_windows_qualification", start, "25/25") == (
        "chat_not_available_as_validation_run:available")
    assert g.readiness_problem("core_chat_supported", start, "25/25") == "stream_profile_main_single"
    # face recognition and retention are the experimental validation features they are in every face run
    assert start["face"]["validation_run"] is True and start["identity_track_once"] is True
    assert status["features"]["items"]["face"]["validation"] == "pending_validation"

    regions = page(w.tmp, {**status, "live": {**(status.get("live") or {}), "faces": []}}, chat.availability())
    everything = unescaped("".join(regions.values()))
    assert not PLAIN_SUPPORTED.search(everything) and not PLAIN_BEFORE.search(everything)
    row = regions["chat-state"]
    assert sp.CHAT_EXTENDED in row and "Available" in row and "Not retested live on this build." in row
    assert layer(row, sp.CHAT_EXTENDED) == "current" and layer(row, sp.CHAT_EXTENDED_BEFORE) == "old"
    assert "Experimental" not in row and sp.CHAT_NOT_IN_EFFECT not in row
    about = unescaped(regions["chat-about"])
    assert f"Supported by extension <code>{eid}</code> of qualification <code>{w.rid}</code>" in about
    assert "The owner extended its approval to this build, which was not retested live." in about
    assert "Supported for this build, model and device by qualification" not in about
    assert f"The owner's decision of 2026-12-25 ({eid}) extends chat qualification {w.rid}" in about
    assert "in 5 files (cli.py, scene/chat_admission.py, status_page.py, web/dashboard.css, web/dashboard.js)" in about
    assert sp.CHAT_FACE_STAYS in about
    features = unescaped(regions["features"])
    assert sp.FEATURE_EXTENDED in features and layer(features, sp.FEATURE_EXTENDED) == "current"
    assert layer(features, sp.FEATURE_EXTENDED_BEFORE) == "old"
    assert sp.FEATURE_VALIDATION["qualified"] not in features and sp.FEATURE_SUPPORTED_BEFORE not in features
    assert layer(features, sp.FEATURES_SETUP_B_EXTENDED) == "current"
    assert layer(features, sp.FEATURES_SETUP_B_EXTENDED_BEFORE) == "old"
    assert sp.FEATURES_SETUP_B not in features and sp.FEATURES_SETUP_B_BEFORE not in features
    assert sp.FEATURES_COMBINED not in features and sp.FEATURE_VALIDATION["pending_validation"] in features
    # the run's stop line says what any admitted run's says, and nothing more
    assert assembly.runtime.chat_supported_summary() == {"in_effect_seen": True, "last": None}


def test_while_an_extended_run_goes_on_the_approved_setup_must_be_in_effect_as_for_any_admitted_chat(
        worlds, monkeypatch) -> None:
    w = worlds(ca.SETUP_B)
    record, entry = extended(monkeypatch, w)
    assembly, _, _ = w.run("live", records=BUILD_REGISTRY)
    runtime, chat, measured = assembly.runtime, assembly.runtime.chat, record.stream_size

    def said() -> tuple[dict, dict[str, str]]:
        status, regions = refreshed(assembly, w)
        assert not PLAIN_SUPPORTED.search("".join(regions.values()))  # never the plain word, in any state
        return status["components"]["chat"]["admission"], regions

    admission, regions = said()
    assert admission["in_effect"] is True and admission["extension"] == entry.extension_id
    assert sp.CHAT_EXTENDED in regions["chat-state"]
    # another picture than the measured one: chat waits, and the page says that instead
    frame_read(runtime, (1920, 1080))
    admission, regions = said()
    assert (admission["in_effect"], admission["not_in_effect"], admission["extension"]) == (
        False, "frame_size", entry.extension_id)
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["frame_size"]}
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    assert sp.CHAT_EXTENDED not in regions["chat-state"] and sp.CHAT_NOT_IN_EFFECT in regions["chat-state"]
    assert regions["chat-about"] == "" and sp.FEATURE_EXTENDED not in unescaped(regions["features"])
    assert sp.FEATURE_VALIDATION["not_in_effect"] in regions["features"]
    frame_read(runtime, measured)
    admission, regions = said()
    assert admission["in_effect"] is True and sp.CHAT_EXTENDED in regions["chat-state"]
    assert chat.availability()["state"] == "available"
    # face recognition turned off in Features, then scene analysis
    runtime._face_on = False
    runtime._core.set_face_recognition(runtime._face_capability())
    admission, regions = said()
    assert (admission["in_effect"], admission["not_in_effect"]) == (False, "face_off")
    assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["face_off"]}
    assert sp.CHAT_EXTENDED not in regions["chat-state"] and sp.CHAT_NOT_IN_EFFECT in regions["chat-state"]
    assert sp.FEATURES_SETUP_B_EXTENDED not in unescaped(regions["features"])
    runtime._face_on = True
    runtime._core.set_face_recognition(runtime._face_capability())
    runtime._core.set_scene_analysis(False)
    admission, regions = said()
    assert admission["not_in_effect"] == "scene_off" and sp.CHAT_EXTENDED not in regions["chat-state"]
    runtime._core.set_scene_analysis(True)
    admission, regions = said()
    assert admission["in_effect"] is True and sp.CHAT_EXTENDED in regions["chat-state"]
    assert layer(unescaped(regions["features"]), sp.FEATURES_SETUP_B_EXTENDED) == "current"
    # the enrollment changes: closed until the next start, whatever the gallery holds afterwards
    for identities, problem in ((2, None), (0, "no_identities_enrolled"), (1, None)):
        runtime._face.identities, runtime._gallery_problem = identities, problem
        admission, regions = said()
        assert (admission["in_effect"], admission["not_in_effect"]) == (False, "enrollment_changed"), identities
        assert sp.CHAT_EXTENDED not in regions["chat-state"] and sp.CHAT_NOT_IN_EFFECT in regions["chat-state"]
        assert chat.availability() == {"state": "paused", "reason": ca.HOLD_REASON["enrollment_changed"]}
        assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503
    assert runtime.chat_supported_summary() == {"in_effect_seen": True, "last": "enrollment_changed"}


def test_what_loaded_and_which_files_are_on_disk_are_checked_for_an_extended_chat_too(worlds, monkeypatch) -> None:
    w = worlds(ca.SETUP_B)
    record, entry = extended(monkeypatch, w)
    # a scene server that did not load with every layer: the admission is taken back, extension or not
    w.layers = "17/25"
    assembly, _, status = w.run("not-loaded", records=BUILD_REGISTRY)
    told = status["components"]["chat"]["admission"]
    assert (told["state"], told["difference"]) == ("validation_only", "scene_not_loaded") and "extension" not in told
    assert not assembly.runtime.chat.usable and assembly.runtime.chat_supported_summary() is None
    regions = page(w.tmp, status, assembly.runtime.chat.availability())
    assert "Supported" not in regions["chat-state"] and "by extension" not in "".join(regions.values())
    w.layers = "25/25"
    # files on disk that are not the build that was identified: nothing is extended
    files = ca.runtime_files()
    later = tuple((path, "0" * 64 if path == "demo_runtime.py" else digest) for path, digest in files)
    monkeypatch.setattr(ca, "runtime_files", lambda root=None: later)
    _, _, status = w.run("other-files", records=BUILD_REGISTRY)
    told = status["components"]["chat"]["admission"]
    assert (told["state"], told["difference"], told["qualification"]) == ("validation_only", "build", w.rid)
    assert "extension" not in told
    monkeypatch.setattr(ca, "runtime_files", lambda root=None: files)
    # a validation run stays a validation run beside the extension: it is admitted by nothing
    assembly, _, status = w.run("validation", records=BUILD_REGISTRY, validation=True)
    told = status["components"]["chat"]["admission"]
    assert (told["state"], told["profile"], told["approval"]) == ("validation_run", "main_face_chat", "recorded")
    assert "extension" not in told and "qualification" not in told
    regions = page(w.tmp, status, assembly.runtime.chat.availability())
    assert "Supported" not in regions["chat-state"]
    # and the other setup's world is as pending as it was: the stand-in extension is of setup B's record alone
    a = worlds(ca.SETUP_A)
    earlier_a = a.record(code_identity="ab" * 32)
    monkeypatch.setattr(ca, "registry", lambda: {a.rid: earlier_a, w.rid: record})
    _, _, status = a.run("setup-a", records=BUILD_REGISTRY)
    told = status["components"]["chat"]["admission"]
    assert (told["state"], told["difference"]) == ("validation_only", "build") and "extension" not in told
