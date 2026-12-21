"""Beta.2 fix16: the four runs, assembled end to end by the runtime's own ``assemble`` on recording devices.

- **supported**: ``--scene --chat`` on a run that a chat qualification record covers exactly. Chat is admitted: its
  plain reason, no word of a validation run anywhere (the starting line, the status, the Features panel, the page's
  flag), the guard's ``core_chat_supported`` requirement met, and the run is a monitoring run.
- **unqualified**: the same command where no record covers the run (this build carries none; or the device, the
  build or the model is another): chat is unavailable and says why, and no question reaches a model.
- **experimental**: ``--chat --chat-validation``. A validation run on any build, also beside a record that would
  cover the run: it says that it is one, everywhere, and the guard's ``core_chat`` is the requirement it meets.
- **core only**: no scene model and no chat. Nothing of chat exists, is read or is said.

Every record here is SYNTHETIC (made in the test for the synthetic accepted profile of tests/unit/conftest.py, passed
explicitly, never in the registry): it shows the wiring, and is evidence of nothing.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from conftest import SYNTHETIC_PROFILE_ID  # noqa: E402
from status_fixtures import incident_store  # noqa: E402
from test_chat_admission import PLATFORM, record  # noqa: E402 - the SYNTHETIC sound record
from test_scene_models import Recorder, config_with  # noqa: E402

from sentinel import cli  # noqa: E402
from sentinel.demo_runtime import RunOptions, assemble  # noqa: E402
from sentinel.media.clock import FakeClock  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.chat import CHAT_ADMISSION, VALIDATION_NOTE, ChatQuestion  # noqa: E402
from sentinel.status_page import FEATURE_VALIDATION, build_status, read_store, status_regions  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PLAIN = "ask about the picture the camera is showing now"
RID = "chatqual-synthetic-0001"
LLAMA_B8932 = "98dc1418e" + "0" * 31  # the synthetic profile's set (lfm2-vl) is served by b8932 (98dc1418e)


def guard():
    spec = importlib.util.spec_from_file_location("step5_guard_for_chat", ROOT / "benchmarks/runner/step5_guard.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def world(tmp_path: Path, accepted_scene):
    """The synthetic accepted scene profile with its files, a record that covers a run on it, and ``run``, which
    assembles one run and returns it with what its devices were asked for."""
    fixture = accepted_scene()
    covering = record(qualification_id=RID, profile_id=SYNTHETIC_PROFILE_ID, model_set="lfm2-vl",
                      llm_sha256=fixture.profile.llm.sha256, mmproj_sha256=fixture.profile.mmproj.sha256,
                      llama_commit=LLAMA_B8932, code_identity=ca.code_identity())
    assert ca.record_problem(covering, fixture.profiles) is None
    made: list[Any] = []

    def run(name: str, *, scene: bool = True, chat: bool = True, validation: bool = False,
            records: dict | None = None, platform: ca.PlatformFacts = PLATFORM) -> Any:
        recorder = Recorder()
        options = RunOptions(tmp_path / name, tmp_path / "x.engine", scene=fixture.options if scene else None,
                             chat=chat, chat_validation=validation, live_preview=True, feature_controls=True)
        assembly = assemble(config_with(fixture.manifest) if scene else config_with(), options, recorder.devices(),
                            FakeClock(), profiles=fixture.profiles,
                            chat_qualifications={} if records is None else records, chat_platform=platform)
        made.append(assembly)
        assembly.runtime._refresh_status(force=True)
        return assembly, recorder.calls, assembly.runtime.snapshot()

    yield {"run": run, "record": covering, "fixture": fixture, "tmp": tmp_path}
    for assembly in made:
        assembly.database.close()


def flag_on_page(tmp_path: Path, status: dict[str, Any], view: dict[str, str]) -> str:
    """The Ask panel's state row as the page server writes it for this run's own status."""
    folder = tmp_path / "page"
    folder.mkdir(exist_ok=True)
    if not (folder / "sentinel.db").exists():
        incident_store(folder / "sentinel.db", count=1)
    built = build_status(status, read_store(folder / "sentinel.db"), datetime.now(timezone.utc))
    return status_regions({**built, "chat": view})["chat-state"]


def test_a_supported_run_is_admitted_without_the_validation_flag_and_says_nothing_of_an_experiment(world) -> None:
    assembly, calls, status = world["run"]("supported", records={RID: world["record"]})
    start, chat = assembly.startup, assembly.runtime.chat
    assert ("chat_request", "lfm2-vl") in calls and chat.usable
    assert start["chat"] == {"state": "available", "reason": PLAIN}
    decided = start["chat_admission"]
    assert (decided["state"], decided["criteria"], decided["qualification"]) == ("supported", "chat-core-v1", RID)
    assert "difference" not in decided
    assert decided["facts"] == {
        "features": ["core", "scene", "chat"], "stream_profile": "sub", "profile_id": SYNTHETIC_PROFILE_ID,
        "model_set": "lfm2-vl", "device_artifacts": False, "code_identity": ca.code_identity(),
        "platform": {"device_model": PLATFORM.device_model, "l4t": "36.4.7", "kernel": "5.15.148-tegra"}}
    summary = status["components"]["chat"]
    assert summary["state"] == "available" and summary["validation_run"] is False
    assert summary["admission"] == {"state": "supported", "criteria": "chat-core-v1", "qualification": RID}
    assert VALIDATION_NOTE not in str(start) + str(summary)
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["validation"]) == ("running", "qualified")
    assert FEATURE_VALIDATION["qualified"].startswith("Supported: a qualification record of this build covers")
    row = flag_on_page(world["tmp"], status, chat.availability())
    assert "Available" in row and "Experimental" not in row and "class=flag" not in row
    g = guard()
    assert g.readiness_problem("core_chat_supported", start) is None  # (17/17 layers: the recording devices' server)
    assert g.readiness_problem("core_chat", start) == "chat_not_available_as_validation_run:available"
    # a monitoring run like any other: the command line that started it carries no validation flag
    assert cli.earlier_runs_records(world["tmp"] / "obs" / "obs-20261224T100000Z" / "db",
                                    validation=False).history == "monitoring"


def test_an_unqualified_run_leaves_chat_unavailable_says_why_and_reaches_no_model(world) -> None:
    assembly, calls, status = world["run"]("unqualified")  # no record: as this build is
    start, chat = assembly.startup, assembly.runtime.chat
    assert start["chat"] == {"state": "unavailable", "reason": CHAT_ADMISSION.reason} and not chat.usable
    assert start["chat_admission"]["state"] == "validation_only"
    assert start["chat_admission"]["difference"] == "no_qualification_record"
    assert "qualification" not in start["chat_admission"]
    assert chat.ask(ChatQuestion("Is the door open?")) == (503, {"state": "unavailable",
                                                                "reason": CHAT_ADMISSION.reason})
    assert chat.hold()[0] == 503 and chat.counters["accepted"] == 0
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["why"], item["validation"]) == ("unavailable", "not_admitted", "not_admitted")
    assert status["components"]["chat"]["admission"]["state"] == "validation_only"
    g = guard()
    assert g.readiness_problem("core_chat_supported", start) == "chat_not_available_as_admitted:unavailable"
    assert g.readiness_problem("core_chat", start) == "chat_not_available_as_validation_run:unavailable"
    row = flag_on_page(world["tmp"], status, chat.availability())
    assert "Unavailable" in row and "operator-run resource and interference checks" in row


@pytest.mark.parametrize(("change", "difference"), [
    ({"platform": dataclasses.replace(PLATFORM, l4t="36.4.4")}, "platform"),
    ({"platform": ca.PlatformFacts(None, None, "6.8.0-generic")}, "platform"),  # a machine that is no Jetson
    ({"record": {"code_identity": "0" * 64}}, "build"),
    ({"record": {"profile_id": "step4cand-lfm3cap-20261028T174508Z", "model_set": "lfm3-vl"}}, "record_invalid"),
    ({"record": {"status": ca.QualificationStatus.PENDING}}, "record_invalid"),
    ({"record": {"questions_cancelled_for_scene": 0}}, "record_invalid"),
])
def test_a_record_that_does_not_cover_the_run_admits_nothing_and_the_run_says_the_first_difference(
        world, change: dict, difference: str) -> None:
    held = dataclasses.replace(world["record"], **change.get("record", {}))
    assembly, _, status = world["run"]("mismatch", records={RID: held}, platform=change.get("platform", PLATFORM))
    start, chat = assembly.startup, assembly.runtime.chat
    assert not chat.usable and start["chat"]["state"] == "unavailable"
    assert start["chat"]["reason"] == (f"not admitted: chat qualification {RID} does not cover this run "
                                       f"({ca.DIFFERENCES[difference]}), so chat stays unavailable")
    assert (start["chat_admission"]["state"], start["chat_admission"]["difference"]) == ("validation_only", difference)
    assert chat.ask(ChatQuestion("Is the door open?"))[0] == 503 and chat.counters["accepted"] == 0
    assert guard().readiness_problem("core_chat_supported", start) == "chat_not_available_as_admitted:unavailable"


def test_a_validation_run_stays_one_on_any_build_also_beside_a_record_that_would_cover_it(world) -> None:
    for name, records in (("experimental", {}), ("experimental-with-record", {RID: world["record"]})):
        assembly, _, status = world["run"](name, validation=True, records=records)
        start, chat = assembly.startup, assembly.runtime.chat
        assert start["chat"] == {"state": "available", "reason": f"{PLAIN} ({VALIDATION_NOTE})"} and chat.usable
        assert start["chat_admission"]["state"] == "validation_run" and "qualification" not in start["chat_admission"]
        assert start["chat_admission"]["facts"]["code_identity"] == ca.code_identity()  # what a record would name
        summary = status["components"]["chat"]
        assert summary["validation_run"] is True and "admission" not in summary
        assert status["features"]["items"]["chat"]["validation"] == "validation_run"
        row = flag_on_page(world["tmp"], status, chat.availability())
        assert "Experimental</span>" in row
        g = guard()
        assert g.readiness_problem("core_chat", start) is None
        assert g.readiness_problem("core_chat_supported", start) == "chat_not_available_as_admitted:available"
    assert cli.earlier_runs_records(world["tmp"] / "obs" / "obs-20261224T110000Z" / "db",
                                    validation=True).history == "validation"


def test_core_monitoring_alone_starts_reads_and_says_nothing_of_chat(world, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr("sentinel.demo_runtime.decide_chat", lambda *a, **k: asked.append("decide"))
    monkeypatch.setattr("sentinel.demo_runtime.code_identity", lambda *a, **k: asked.append("identity") or "0" * 64)
    assembly, calls, status = world["run"]("core", scene=False, chat=False, records={RID: world["record"]})
    assert calls == [("detector_load",)] and asked == []  # no scene server, no chat request, no decision, no hashing
    assert assembly.runtime.chat is None
    assert "chat" not in assembly.startup and "chat_admission" not in assembly.startup
    assert "chat" not in status["components"]
    item = status["features"]["items"]["chat"]
    assert (item["actual"], item["why"], item["validation"]) == ("off", "not_started", None)
    assert guard().readiness_problem("core", assembly.startup) is None


def test_scene_analysis_without_chat_asks_for_no_decision_either(world) -> None:
    assembly, calls, _ = world["run"]("scene-only", chat=False, records={RID: world["record"]})
    assert ("scene_server", "lfm2-vl") in calls and not any(call[0] == "chat_request" for call in calls)
    assert "chat" not in assembly.startup and "chat_admission" not in assembly.startup


def test_the_command_has_no_option_that_could_stand_for_a_record(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["run", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    options = {word.rstrip(",.;:)") for word in text.split() if word.startswith("--") and "chat" in word.lower()}
    assert options == {"--chat", "--chat-validation"}  # nothing that admits, qualifies or supports
    assert not any(word in text for word in ("--chat-admit", "--chat-qualif", "--chat-support", "--qualification"))
    assert ca.support_statement().split(":")[0] in text  # the help says what THIS build carries: no record
    assert "no option, file or environment value stands for one" in text
