"""Beta.2 fix16: how the packaged launcher starts visual chat, by the runtime's own decision and by nothing else.

The installed package with the stand-in interpreter of the launcher tests: the admission check's answer is a fixture
(what lib/admission_check.py prints for a launch is tested with the runtime's own functions in
test_chat_supported_run.py and below), and the runtime and the guard record what they were given. Shown:

- **supported**: the check says the decision is "supported", chat is admitted and by which record. Chat is started
  WITHOUT the validation flag, the guard is asked for ``core_chat_supported``, the launch's record says
  ``history=monitoring`` and names the record, and every line the operator reads says so, with no word of an
  experiment;
- **unqualified** (this build: no record) and **a record that does not cover the launch**: the validation run the
  launcher has always started, said as experimental, its record byte for byte as before;
- **nothing typed grants it**: an answer that is incomplete or contradicts itself, an option, an environment value;
- **the qualification run** (``--chat-qualification``): a validation run also where the decision is "supported",
  thirty minutes, the strict rule, four status captures; refused for any other selection or with any other option.

Synthetic throughout: no camera, no model, no device run; the record's id is a test's.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from beta_install_fixture import REPO, said  # noqa: E402
from test_beta_install_core import (  # noqa: E402, F401 - blank is the fixture
    SCENE_ADAPTER,
    SUB_URL,
    Blank,
    blank,
    needs_the_llama_build_step,
    to_core_start,
)
from test_beta_install_launch import Terminal  # noqa: E402

from sentinel.scene.chat import CHAT_ADMISSION, ChatAdmission  # noqa: E402
from sentinel.scene.chat_admission import SUPPORTED as STATE_SUPPORTED  # noqa: E402
from sentinel.scene.chat_admission import VALIDATION_ONLY, ChatDecision  # noqa: E402

RID = "chatqual-synthetic-0001"
COMMON = ("profile=core,chat\nstream_profile=sub\nnotification_channels=0\ndetector_engine=the_pinned_engine\n"
          "scene_admission=admitted\n")
UNQUALIFIED = (COMMON + "chat_admitted=False\nchat_validation_run_allowed=True\n"
               f"chat_reason={CHAT_ADMISSION.reason}\nadmission_check=as_expected\n")
SUPPORTED = (COMMON + "chat_admitted=True\nchat_validation_run_allowed=False\n"
             f"chat_reason=admitted: chat qualification {RID} covers this build, model, device and selection\n"
             f"chat_decision=supported\nchat_qualification={RID}\nadmission_check=as_expected\n")
NOT_COVERED = (COMMON + "chat_admitted=False\nchat_validation_run_allowed=True\n"
               f"chat_reason=not admitted: chat qualification {RID} does not cover this run (this device or its "
               "system software is not the measured one), so chat stays unavailable\n"
               f"chat_decision=validation_only\nchat_qualification={RID}\nchat_difference=platform\n"
               "admission_check=as_expected\n")


def chat_ready(launch: Blank, admission: str) -> None:
    """Core monitoring's files, then visual chat's own: the scene files, the llama.cpp build (stand-ins), the
    configuration's scene adapter. The reference file identity: no device-artifacts record is used."""
    needs_the_llama_build_step()
    launch.core_ready()
    launch.enable("# adapters:", SCENE_ADAPTER)
    assert launch.fetch_assets("--features", "chat").returncode == 0
    assert launch.run("build-llama.sh", package=launch.installed).returncode == 0
    launch.fixture("admission.out", admission)


def launched(launch: Blank, *args: str) -> dict:
    terminal = Terminal(launch, *args)
    to_core_start(terminal, SUB_URL)
    before_start = terminal.text()
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    terminal.interrupt()
    terminal.finish()
    (observation,) = launch.observations()
    return {"text": terminal.text(), "before_start": before_start,
            "argv": json.loads((launch.tmp / "runtime.json").read_text())["argv"],
            "guard": json.loads((launch.tmp / "guard.json").read_text())["guard_args"],
            "record": (observation / "launch.txt").read_text().splitlines()}


def test_a_supported_launch_starts_chat_without_the_validation_flag_as_a_monitoring_run_and_says_so(blank: Blank) -> None:
    chat_ready(blank, SUPPORTED)
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert f"chat_support=supported (qualification {RID} covers this build, model, device and selection" in check.stdout
    assert f"on_device_admission_evidence=chat_qualification_record ({RID}: " in check.stdout
    assert "on_device_admission_evidence=pending" not in check.stdout
    asked = json.loads((blank.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat" in asked and "--chat-validation" not in asked
    run = launched(blank)
    assert "--chat" in run["argv"] and "--scene" in run["argv"] and "--chat-validation" not in run["argv"]
    for flag in ("--face", "--face-validation", "--identity-retention", "--device-artifacts"):
        assert flag not in run["argv"], flag
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "core_chat_supported"
    assert guard[guard.index("--scene-layers") + 1] == "25/25" and guard[guard.index("--duration-s") + 1] == "3600"
    assert "--status-at" not in guard and "--swap-policy" not in guard  # the strict rule, no captures
    record = run["record"]
    for line in ("history=monitoring", "features_launched=core,chat", "guard_readiness_required=core_chat_supported",
                 "on_device_admission_evidence=chat_qualification_record", "chat_mode=supported",
                 f"chat_qualification={RID}", "guard_swap_rule=strict"):
        assert line in record, (line, record)
    assert "chat_qualification_run=requested" not in record and "on_device_admission_evidence=pending" not in record
    said_before = run["before_start"]
    assert "Chat                  : SUPPORTED for this build, model and device by" in said_before
    assert f"qualification {RID}" in said_before and "Answers are advisory and can be wrong." in said_before
    assert f"chat, supported for this build, model and device (qualification {RID});" in said_before
    assert "A monitoring run: its cases are listed by the next core monitoring launch." in said_before
    for word in ("experimental", "a validation run", "not admitted", "admission evidence is pending"):
        assert word not in said_before, word
    assert (f"chat ran as supported under qualification {RID}, so this was a monitoring run" in run["text"]
            and "a validation run: they are listed only" not in run["text"])


@pytest.mark.parametrize(("admission", "difference"), [(UNQUALIFIED, None), (NOT_COVERED, "platform")],
                         ids=["no record in the build", "a record that does not cover the launch"])
def test_without_a_covering_record_the_launch_is_the_validation_run_it_always_was(blank: Blank, admission: str,
                                                                                 difference: str | None) -> None:
    chat_ready(blank, admission)
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=validation_run (experimental: no chat qualification record of this build covers this launch" in check.stdout
    assert (f"first difference: {difference}" in check.stdout) is (difference is not None)
    assert "on_device_admission_evidence=pending" in check.stdout and "chat_support=supported" not in check.stdout
    run = launched(blank)
    assert "--chat" in run["argv"] and "--chat-validation" in run["argv"]
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "core_chat" and "--status-at" not in guard
    record = run["record"]
    assert "history=validation" in record and "on_device_admission_evidence=pending" in record
    assert not any(line.startswith(("chat_mode=", "chat_qualification")) for line in record)  # the record is as it was
    assert "chat, experimental (a validation run; not admitted)." in run["before_start"]
    assert "SUPPORTED" not in run["before_start"] and "supported for this build" not in run["before_start"]
    assert "a validation run: they are listed only by a later launch with face recognition or visual chat" in run["text"]


@pytest.mark.parametrize("forged", [
    SUPPORTED.replace("chat_admitted=True", "chat_admitted=False"),  # "supported", and not admitted
    SUPPORTED.replace("chat_validation_run_allowed=False", "chat_validation_run_allowed=True"),  # both at once
    SUPPORTED.replace(f"chat_qualification={RID}\n", ""),  # by no record
    SUPPORTED.replace(f"chat_qualification={RID}", "chat_qualification=yes"),  # by something that is no record's id
    SUPPORTED.replace(f"chat_qualification={RID}", f"chat_qualification={RID} and more"),
    SUPPORTED.replace("chat_decision=supported", "chat_decision=supported "),  # not the line the check prints
    SUPPORTED.replace("chat_decision=supported", "chat_decision=validation_only"),
], ids=["not admitted", "validation also allowed", "no record named", "not an id", "an id with more", "not the line",
        "another decision"])
def test_an_answer_that_is_incomplete_or_contradicts_itself_is_no_decision_to_support(blank: Blank, forged: str) -> None:
    chat_ready(blank, forged)
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    asked = json.loads((blank.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat-validation" in asked


def test_no_option_and_no_environment_value_of_the_launch_grants_it(blank: Blank) -> None:
    chat_ready(blank, UNQUALIFIED)
    for option in ("--chat-supported", "--supported", "--chat", "--chat-admitted", "--qualified"):
        refused = blank.run("start.sh", "--check", option, package=blank.installed)
        assert refused.returncode == 2 and "usage: bash start.sh" in refused.stdout, (option, said(refused))
    check = blank.check(SENTINEL_CHAT_SUPPORTED="1", SENTINEL_CHAT_ADMITTED="1", CHAT_SUPPORTED="1",
                        CHAT_QUALIFICATION=RID, CHAT_MODE="supported")
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    assert "--chat-validation" in json.loads((blank.tmp / "runtime-check.json").read_text())["argv"]


def test_supported_dashboard_stays_open_on_request_only(blank: Blank) -> None:
    chat_ready(blank, SUPPORTED)
    for flag in ("--chat-qualification", "--swap-in-trial"):
        refused = blank.check("--until-stopped", flag)
        assert refused.returncode != 0 and not blank.observations()
    run = launched(blank, "--until-stopped")
    assert "--until-stopped" in run["guard"] and "--duration-s" not in run["guard"]
    assert "core_chat_supported" in run["guard"] and "--chat-validation" not in run["argv"]
    assert "history=monitoring" in run["record"] and "duration=until_stopped" in run["record"]
    assert "guard_swap_rule=strict" in run["record"]
    assert "no time limit" in run["before_start"]


def test_unqualified_chat_cannot_request_an_untimed_launch(blank: Blank) -> None:
    chat_ready(blank, UNQUALIFIED)
    assert blank.check("--until-stopped").returncode != 0
    assert not blank.observations()


def test_the_qualification_run_is_a_validation_run_with_its_captures_also_where_chat_is_supported(blank: Blank) -> None:
    chat_ready(blank, SUPPORTED)
    check = blank.check("--chat-qualification")
    assert check.returncode == 0, said(check)
    assert "chat_support=validation_run (the chat qualification run, as asked: a validation run of 1800 s" in check.stdout
    run = launched(blank, "--chat-qualification")
    assert "--chat" in run["argv"] and "--chat-validation" in run["argv"]
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "core_chat" and guard[guard.index("--duration-s") + 1] == "1800"
    captures = [guard[index + 1] for index, word in enumerate(guard) if word == "--status-at"]
    assert captures == ["120:steady", "600:c10", "1200:c20", "1790:end"] and "--swap-policy" not in guard
    record = run["record"]
    for line in ("history=validation", "chat_mode=validation", "chat_qualification_run=requested",
                 "chat_qualification_run_s=1800", "guard_swap_rule=strict", "on_device_admission_evidence=pending"):
        assert line in record, (line, record)
    assert f"chat_qualification={RID}" not in record
    before = run["before_start"]
    assert "CHAT QUALIFICATION RUN: a VALIDATION RUN, as you asked: 30 minutes from" in before
    assert "How long              : at most 30 minutes after the models are ready" in before
    assert "Start the question load" in before and "Qualifies nothing" in before
    assert "THE CHAT QUALIFICATION RUN, as you asked: 30 minutes from readiness; it qualifies nothing by itself." in before
    assert "SUPPORTED" not in before
    assert "CHAT QUALIFICATION RUN: nothing is qualified by this launch." in run["text"]
    assert "benchmarks/runner/chat_qualify.py read " in run["text"] and "missing evidence never passes" in run["text"]


def test_the_qualification_run_is_refused_for_any_other_selection_or_with_any_other_option(blank: Blank) -> None:
    blank.core_ready()
    core_only = blank.run("start.sh", "--check", "--chat-qualification", package=blank.installed)
    assert core_only.returncode == 1, said(core_only)
    assert "--chat-qualification is for core monitoring with visual chat and nothing else" in core_only.stdout
    assert "this configuration selects: core" in core_only.stdout
    needs_the_llama_build_step()
    blank.enable("# adapters:", SCENE_ADAPTER)
    assert blank.fetch_assets("--features", "chat").returncode == 0
    assert blank.run("build-llama.sh", package=blank.installed).returncode == 0
    blank.fixture("admission.out", UNQUALIFIED)
    for option, told in (("--swap-in-trial", "runs under the strict swap rule only"),
                         ("--zone-overlay", "runs without the zone diagnostic"),):
        refused = blank.run("start.sh", "--check", "--chat-qualification", option, package=blank.installed)
        assert refused.returncode == 1 and told in refused.stdout, (option, said(refused))
    with_record = blank.run("start.sh", "--check", "--chat-qualification", "--device-artifacts", str(blank.record),
                            package=blank.installed)
    assert with_record.returncode == 1 and "measures the reference files only" in with_record.stdout
    assert blank.nothing_started() and blank.observations() == []


# ---------------------------------------------------------------- what the admission check prints for a decision


def admission_check():
    spec = importlib.util.spec_from_file_location("beta_admission_check_for_chat",
                                                  REPO / "packaging/beta-install/lib/admission_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_check_prints_the_decision_it_was_given_and_what_this_build_always_printed_without_one(capsys) -> None:
    check = admission_check()
    assert check.finish([], None, True) == 0  # before fix16's argument existed
    before = capsys.readouterr().out
    none = ChatDecision(CHAT_ADMISSION, VALIDATION_ONLY, None, "no_qualification_record")
    assert check.finish([], None, True, none) == 0
    assert capsys.readouterr().out == before == (
        f"chat_admitted=False\nchat_validation_run_allowed=True\nchat_reason={CHAT_ADMISSION.reason}\n"
        "admission_check=as_expected\n")  # a build without a record: byte for byte what it printed
    admitted = ChatAdmission(True, f"admitted: chat qualification {RID} covers this build, model, device and selection",
                             "a synthetic fixture", validation_allowed=False)
    assert check.finish([], None, True, ChatDecision(admitted, STATE_SUPPORTED, RID)) == 0
    assert capsys.readouterr().out == (
        f"chat_admitted=True\nchat_validation_run_allowed=False\nchat_reason={admitted.reason}\n"
        f"chat_decision=supported\nchat_qualification={RID}\nadmission_check=as_expected\n")
    refused = ChatAdmission(False, "not admitted: chat qualification x does not cover this run (...)",
                            validation_allowed=True)
    assert check.finish([], None, True, ChatDecision(refused, VALIDATION_ONLY, RID, "platform")) == 0
    out = capsys.readouterr().out
    assert f"chat_decision=validation_only\nchat_qualification={RID}\nchat_difference=platform\n" in out
    # an admission that no sound decision stands behind is no decision this package knows how to launch
    for decision in (None, ChatDecision(admitted, VALIDATION_ONLY, RID, "platform")):
        failed: list[str] = []
        if decision is None:
            check.CHAT_ADMISSION, kept = admitted, check.CHAT_ADMISSION
        try:
            assert check.finish(failed, None, True, decision) == 1
        finally:
            if decision is None:
                check.CHAT_ADMISSION = kept
        assert "admission_check=failed:chat_admitted" in capsys.readouterr().out
    both = ChatAdmission(True, "x", validation_allowed=True)
    assert check.finish([], None, True, ChatDecision(both, STATE_SUPPORTED, RID)) == 1
    capsys.readouterr()
    assert check.finish([], None, False, None) == 0
    assert capsys.readouterr().out == "admission_check=as_expected\n"  # a launch without chat prints nothing of it
