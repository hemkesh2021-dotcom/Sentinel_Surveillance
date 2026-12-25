"""Beta.2 fix19: the defect and each false-pass risk, as tests that fail on the build before the fix (05b7702).

Each test states what fix19 requires through an interface that exists both before and after the fix (the packaged
launcher with stand-ins, the runtime's decision, the build's statement of itself, the package's version line, the
guard's requirement, the reading of a simulated qualification run), so the same file runs on both builds: on
05b7702 every test fails at its assertion, on this build every test passes. Only how an input is BUILT differs
where the two builds differ (``NEW``); what is asserted does not.

The defect (the owner's report): with face recognition selected, the first difference to the one record was
``features_face``, the launcher forced ``--chat-validation``, and the dashboard said what that run was: an
experimental validation run. No record could ever cover such a run.

The false-pass risks (found by tracing the decision end to end): an answer of the admission check for another
setup, or for none, taken as support; any sound record said to qualify the build that carries it, whichever build
it names, in the command's help and in the package's version text, a withdrawn or pending one included; a
statement of support that names no setup meeting the guard's requirement; a typed line that turned a qualification
launch into a launch without chat; and in the reading: an interruption
credited though no case opened while the question ran, a feature switched off and on between two captures, an
open-ended launch read as a qualification run, whatever the starting line carried copied into the report, and a
record printed from one reading alone.

Synthetic throughout: stand-ins, a simulated run, records that no maintainer approved. No camera, model or device.
"""

from __future__ import annotations

import dataclasses
import importlib
import inspect
import json
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from beta_install_fixture import said  # noqa: E402
from chat_runs import Trial, build_run  # noqa: E402
from test_beta_install_chat_supported import COMMON, chat_ready  # noqa: E402
from test_beta_install_core import blank  # noqa: E402, F401 - the fixture
from test_beta_install_launch import ADMITTED, Launch, Terminal, launch  # noqa: E402, F401 - launch is the fixture

from sentinel.scene import chat_admission as ca  # noqa: E402

NEW = hasattr(ca, "CHAT_PROFILES")  # this build knows the two setups; 05b7702 does not. Used to BUILD inputs only.
REPO = Path(__file__).resolve().parents[2]
RUNNERS = REPO / "benchmarks" / "runner"
A, B = "sub_core_chat", "main_face_chat"
RID_A, RID_B = "chatqual-obs-20261224t100000z", "chatqual-obs-20261224t120000z"  # SYNTHETIC
CHECK_23 = "chatqual-obs-20261223t153101z"
FULL = ADMITTED.split("chat_admitted=")[0]  # the full installation's own lines of the check, without chat's
BOOT = "1b4460d8-15de-478e-9d16-93769eb5b2e1"
CAPTURES = ((120.0, "steady"), (600.0, "c10"), (1200.0, "c20"), (1790.0, "end"))


def supported_answer(setup: str | None, rid: str) -> str:
    """The admission check's lines for a launch that a record covers: as this build prints them, which are also
    every line 05b7702 printed (it had no line for the setup)."""
    return ("chat_admitted=True\nchat_validation_run_allowed=False\n"
            f"chat_reason=admitted: chat qualification {rid} covers this build, model, device and selection\n"
            "chat_decision=supported\n" + (f"chat_setup={setup}\n" if setup else "")
            + f"chat_qualification={rid}\nadmission_check=as_expected\n")


def asked_of_the_runtime(device: Any) -> list[str]:
    return json.loads((device.tmp / "runtime-check.json").read_text())["argv"]


# ---------------------------------------------------------------- the defect: the packaged launcher

def test_face_and_chat_with_an_approval_of_their_setup_start_chat_without_the_validation_flag(launch: Launch) -> None:  # noqa: F811
    launch.fixture("admission.out", FULL + supported_answer(B, RID_B))
    check = launch.check()
    assert check.returncode == 0, said(check)
    argv = asked_of_the_runtime(launch)
    assert "--chat" in argv and "--chat-validation" not in argv, argv  # 05b7702: forced whenever a face was selected
    assert "--face-validation" in argv and "--identity-retention" in argv  # recognition stays the experimental run
    assert "chat_support=supported" in check.stdout and RID_B in check.stdout, check.stdout[-1500:]


def test_the_qualification_run_is_offered_for_face_and_chat_too_as_a_timed_validation_run(launch: Launch) -> None:  # noqa: F811
    # the check's answer for a launch that is the setup with face recognition, exactly, on a build without an
    # approval of it (this build's line for "which setup the launch is"; 05b7702's check printed no such line)
    launch.fixture("admission.out", ADMITTED.replace("admission_check=", f"chat_launch_setup={B}\nadmission_check="))
    check = launch.check("--chat-qualification")
    assert check.returncode == 0, said(check)  # 05b7702: refused, "for core monitoring with visual chat and nothing else"
    argv = asked_of_the_runtime(launch)
    assert "--chat-validation" in argv and "--face-validation" in argv
    assert "chat_support=validation_run (the chat qualification run" in check.stdout and "1800 s" in check.stdout


# ---------------------------------------------------------------- false pass: an answer for another setup, or for none

@pytest.mark.parametrize("setup", [B, None], ids=["the other setup's record", "no setup named"])
def test_an_approval_answer_that_is_not_for_this_launch_s_setup_supports_nothing(blank, setup) -> None:  # noqa: F811
    """A launch of core monitoring with visual chat. The check's answer says "supported", by a record of the setup
    with face recognition, or of no setup at all (as a record of the earlier criteria would be said)."""
    chat_ready(blank, COMMON + supported_answer(setup, RID_B if setup else CHECK_23))
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout  # 05b7702: taken as support, the validation flag dropped
    assert "--chat-validation" in asked_of_the_runtime(blank)


def test_a_typed_line_cannot_turn_a_qualification_launch_into_a_launch_without_chat(blank) -> None:  # noqa: F811
    """A false pass older than fix19, found by the review of 24 December 2026. A qualification run offers no
    lighter profile; with memory short it offers WAIT. A typed line that itself held " LIGHTER:LIGHTER" was taken
    for the LIGHTER choice, and the launch went on WITHOUT visual chat, as a monitoring run under the qualification
    run's clock. What is typed is compared whole with the words that were offered."""
    chat_ready(blank, COMMON + "chat_admitted=False\nchat_validation_run_allowed=True\n"
               "chat_reason=not admitted: (a reason)\n" + f"chat_launch_setup={A}\nadmission_check=as_expected\n")
    blank.fixture("meminfo", "MemTotal: 7802736 kB\nMemFree: 4000000 kB\nMemAvailable: 6600000 kB\n")
    terminal = Terminal(blank, "--chat-qualification")
    assert terminal.wait_for(r"No lighter profile is offered: the chat qualification run"), terminal.text()
    assert terminal.wait_for(r"type WAIT to wait for memory"), terminal.text()
    blank.fixture("meminfo", "MemTotal: 7802736 kB\nMemFree: 6300000 kB\nMemAvailable: 6600000 kB\n")
    terminal.type("x LIGHTER:LIGHTER")
    assert terminal.wait_for(r"STOP: not ready", 20), terminal.text()  # 05b7702: "This launch: ..., without visual chat"
    assert "This launch:" not in terminal.text()


# ---------------------------------------------------------------- the defect and a false pass: the runtime's decision

def check_23() -> Any:
    return ca.registry()[CHECK_23]


def test_a_run_with_face_recognition_can_be_covered_by_a_record_made_for_exactly_such_a_run() -> None:
    """The defect at its root. The best record either build can hold for a main-stream run with face recognition,
    for this very build, model and device: on 05b7702 the decision still reads "features_face"."""
    if NEW:
        from chat_approvals import facts_b, record_b

        facts = facts_b(code_identity=ca.code_identity())
        record = record_b(code_identity=ca.code_identity())
    else:
        record = dataclasses.replace(check_23(), code_identity=ca.code_identity())
        facts = ca.RunFacts(("core", "face", "scene", "chat"), "main_single", record.profile_id, record.model_set,
                            False, record.platform, ca.code_identity())
    decision = ca.decide(facts, {record.qualification_id: record})
    assert decision.supported, decision.summary()


def test_a_sound_record_of_another_build_is_never_said_to_qualify_this_one() -> None:
    """The stale assumption: "an entry in the registry means this build is supported". The record of Check 23 as it
    is, but naming another build than the one that carries it."""
    record = dataclasses.replace(check_23(), code_identity="ab" * 32)
    text = ca.support_statement({record.qualification_id: record})
    assert "is qualified for chat" not in text, text  # 05b7702: "this build is qualified for chat on exactly: ..."
    assert "no approved chat setup" in text or "carries no chat qualification record" in text, text
    assert record.qualification_id not in text.split("history")[0], text  # named, if at all, as history


def test_the_record_of_check_23_does_not_cover_this_build_whose_runtime_files_have_changed() -> None:
    """Changing runtime code or web assets invalidates the old approval: on 05b7702 the build IS the one Check 23
    measured (this test documents that by failing there); on this build it is not, and nothing says otherwise."""
    record = check_23()
    assert record.code_identity == "3cfc98a43fc201b503139434d8105944206733df29f43418474becb01b12e65f"
    assert ca.code_identity() != record.code_identity
    text = ca.support_statement()
    assert "is qualified for chat" not in text
    facts = ca.RunFacts(("core", "scene", "chat"), "sub", record.profile_id, record.model_set, False, record.platform,
                        ca.code_identity())
    assert not ca.decide(facts).supported


# ---------------------------------------------------------------- false pass: the package's version text

def support_line(registry: bytes, identity: str) -> str:
    import beta_install_fixture

    function = beta_install_fixture.build_archive.chat_support_line
    return function(registry, identity) if len(inspect.signature(function).parameters) == 2 else function(registry)


@pytest.mark.parametrize("status,names", [("QUALIFIED", "ab" * 32), ("WITHDRAWN", "cd" * 32), ("PENDING", "cd" * 32)],
                         ids=["another build's", "withdrawn", "pending"])
def test_the_package_text_presents_only_approved_records_of_its_own_build_as_support(status: str, names: str) -> None:
    registry = ('CHAT_QUALIFICATIONS = MappingProxyType({\n'
                f'    "{RID_A}": ChatQualification(\n        qualification_id="{RID_A}",\n'
                f'        status=QualificationStatus.{status},\n        profile="{A}",\n'
                f'        code_identity="{names}",\n    ),\n}})\n').encode()
    line = support_line(registry, "cd" * 32)  # the build that carries the registry is cd..cd
    assert line.startswith("chat_support=experimental validation run only"), line[:300]
    assert RID_A not in line.split("Kept as history")[0], line[:300]


# ---------------------------------------------------------------- the guard's requirement

@pytest.fixture
def guard(monkeypatch):
    monkeypatch.syspath_prepend(str(RUNNERS))
    return importlib.import_module("step5_guard")


def test_the_guard_has_a_requirement_for_each_kind_of_run_of_the_setup_with_face_recognition(guard) -> None:
    for name in ("face_chat_windows_qualification", "face_chat_windows_supported"):
        assert name in guard.READINESS, name  # 05b7702: face and chat had the validation run's requirement only


def test_a_statement_of_support_that_names_no_setup_does_not_meet_the_supported_requirement(guard) -> None:
    from test_step5_guard import CORE_STARTING

    server = {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True}
    startup = {**CORE_STARTING["startup"], "scene_server": server, "chat": dict(guard.CHAT_SUPPORTED_AVAILABLE),
               "chat_admission": {"state": "supported", "criteria": "chat-core-v1", "qualification": CHECK_23,
                                  "facts": {"features": ["core", "scene", "chat"]}}}
    # as an earlier runtime states a record of the earlier criteria: no setup. 05b7702's guard was met by it
    assert guard.readiness_problem("core_chat_supported", startup, "25/25") is not None


# ---------------------------------------------------------------- the reading of a qualification run

@pytest.fixture(scope="module")
def mods():
    sys.path.insert(0, str(RUNNERS))
    try:
        yield type("Mods", (), {"load": importlib.import_module("alpha_load"),
                                "guard": importlib.import_module("step5_guard"),
                                "qualify": importlib.import_module("chat_qualify")})
    finally:
        sys.path.remove(str(RUNNERS))


def launch_record() -> str:
    """The launcher's own record of setup A's qualification run, as each build's launcher writes it."""
    common = ("kind=live_observation_validates_nothing\nhistory=validation\nprepared_utc=2026-12-24T09:59:40Z\n"
              "camera_start_typed_utc=2026-12-24T09:59:55Z\npackage=sentinel-personal-beta-949da67-modxxxxxxx-r10\n"
              "features_configured=core,chat\nfeatures_launched=core,chat\n"
              f"guard_readiness_required={ca.CHAT_PROFILES[A].qualification_readiness if NEW else 'core_chat'}\n"
              "on_device_admission_evidence=pending\nchat_mode=validation\nchat_qualification_run=requested\n"
              "chat_qualification_run_s=1800\nguard_swap_rule=strict\n")
    return common + (f"chat_setup={A}\npackage_commit={'c' * 40}\nenrollment=not_used\n" if NEW else "")


@pytest.fixture(scope="module")
def made(mods, tmp_path_factory) -> Path:
    """A sound qualification run of core monitoring with visual chat, in the launcher's own layout: one case, opened
    while a question ran, with its scene report stored. Built as each build's own tests build it."""
    root = tmp_path_factory.mktemp("fix19-proofs")
    obs = root / "obs-20261224T100000Z"
    (obs / "db").mkdir(parents=True)
    built = build_run(mods, root, fps=2.0, duration=1800.0, captures_at=CAPTURES,
                      trial=Trial(obs / "db" / "sentinel.db", boot_id=BOOT))
    guard_dir = obs / "guard"
    built.rename(guard_dir)
    (obs / "launch.txt").write_text(launch_record())
    if not NEW:  # 05b7702's simulation left these two to its test (tests/unit/test_chat_qualify.trial_run)
        platform = {"device_model": "NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super",
                    "l4t": "36.4.7", "kernel": "5.15.148-tegra"}
        stated = {"state": "validation_run", "criteria": "chat-core-v1", "boot_id": BOOT, "facts": {
            "features": ["core", "scene", "chat"], "stream_profile": "sub",
            "profile_id": "step4cand-lfm3cap-20261028T174508Z", "model_set": "lfm3-vl", "device_artifacts": False,
            "code_identity": ca.code_identity(), "platform": platform}}
        restate(mods, guard_dir, lambda startup: startup.update(chat_admission=stated))
        edit_json(guard_dir / "result.json", lambda result: result.update(
            readiness={"required": "core_chat", "met": True, "reason": None, "starting_after_s": 60.0}))
    for path in sorted(guard_dir.glob("status-*.json")):  # SET BY THE TEST: a device's processed rate
        edit_json(path, lambda status: status["rates"].update(processed_fps=14.7, captured_fps=15.0))
    if NEW:  # this build's guard seals each capture it saves; the rate set above is sealed as the guard would have
        from chat_runs import reseal

        reseal(guard_dir)
    return obs


def edit_json(path: Path, change) -> None:
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document))


def restate(mods, guard_dir: Path, change) -> None:
    lines = (guard_dir / "run.jsonl").read_text().splitlines()
    first = json.loads(lines[0])
    change(first["startup"])
    (guard_dir / "run.jsonl").write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
    edit_json(guard_dir / "result.json",
              lambda result: result.update(run_output=mods.guard.read_run_output(guard_dir / "run.jsonl")))


@pytest.fixture
def run(made: Path, tmp_path: Path) -> Path:
    obs = tmp_path / made.name
    shutil.copytree(made, obs)
    return obs


def reading(mods, obs: Path) -> Any:
    return mods.qualify.read(obs / "guard", **({"setup": A} if NEW else {}))


def command(obs: Path, *more: str) -> list[str]:
    return ["read", str(obs / "guard"), *(["--setup", A] if NEW else []), *more]


def test_the_simulated_run_is_a_sound_one_by_each_build_s_own_reading(mods, run: Path) -> None:
    """The control for the four tests below: unchanged, this evidence is eligible on either build."""
    result, _ = reading(mods, run)
    assert result.ok, "\n".join(line for line in result.lines if not line.startswith(("PASS", "DESCRIPTIVE")))


def test_an_interruption_is_credited_only_when_a_case_opened_while_that_question_ran(mods, run: Path) -> None:
    """Never an out-of-window event. The case's own opening is moved ten minutes on, when no question was being
    ended: the worker's totals still say that an incident's job ended a question."""
    store = run / "db" / "sentinel.db"
    connection = sqlite3.connect(store, isolation_level=None)
    try:
        (observation, payload), = connection.execute(
            "SELECT observation_id, payload FROM incident_evidence WHERE phase = 'entered'").fetchall()
        document = json.loads(payload)
        document["last_mono_ns"] += 600 * 10**9
        connection.execute("UPDATE incident_evidence SET payload = ? WHERE observation_id = ?",
                           (json.dumps(document), observation))
    finally:
        connection.close()
    result, numbers = reading(mods, run)
    assert not result.ok and numbers["measured"]["questions_cancelled_for_incident"] is None


def test_a_feature_switched_during_the_run_makes_it_no_qualification_run(mods, run: Path) -> None:
    """Every capture shows every part on and running; the runtime's own control line says what happened between."""
    with (run / "guard" / "run.jsonl").open("a") as out:
        out.write(json.dumps({"control": "feature", "feature": "scene", "requested": "off", "result": "applied"}) + "\n")
        out.write(json.dumps({"control": "feature", "feature": "scene", "requested": "on", "result": "applied"}) + "\n")
    edit_json(run / "guard" / "result.json", lambda result: result.update(
        run_output=mods.guard.read_run_output(run / "guard" / "run.jsonl")))
    assert not reading(mods, run)[0].ok


def test_an_open_ended_launch_is_never_read_as_a_qualification_run(mods, run: Path) -> None:
    (run / "launch.txt").write_text(launch_record() + "duration=until_stopped\n")
    assert not reading(mods, run)[0].ok


def test_what_a_starting_line_carries_beyond_the_run_s_facts_does_not_reach_the_report(mods, run: Path, tmp_path: Path,
                                                                                       capsys) -> None:
    """No personal details in reports: a name, an identity's ID and a private directory, put where a runtime that
    said too much would put them."""
    restate(mods, run / "guard", lambda startup: startup["chat_admission"]["facts"].update(
        label="Asha", identity="idn-0123abcd4567", identity_dir="/home/asha/identity"))
    report = tmp_path / "report.json"
    mods.qualify.main(command(run, "--out", str(report)))
    text = capsys.readouterr().out + (report.read_text() if report.exists() else "")
    for private in ("Asha", "idn-0123abcd4567", "/home/asha"):
        assert private not in text, private


def test_one_reading_alone_prints_no_record(mods, run: Path, tmp_path: Path, capsys) -> None:
    """Two readings and one independent audit must agree before a record is proposed: the reading of an eligible
    run says that it is eligible, and prints no entry for the registry."""
    assert mods.qualify.main(command(run, "--out", str(tmp_path / "report.json"))) == 0
    out = capsys.readouterr().out
    assert "eligible" in out and "ChatQualification(" not in out and "QualificationStatus." not in out
