"""Beta.2, the owner's decision of 25 December 2026: what the packaged launcher says and records when the runtime's
decision rests on the owner's extension of a measured record (``chat_extension=`` beside ``chat_qualification=`` in
the admission check's answer).

The installed package with the stand-in interpreter of the launcher tests; the check's answer is a fixture, as in
test_beta_install_chat_supported.py. Shown for the installation with face recognition and visual chat (setup B):

- chat starts without the validation flag and the guard is asked for the approved setup's readiness, exactly as
  with a record of this very build; face recognition and identity retention stay experimental;
- every line the operator reads says "Supported by extension" and that this build was not retested live, never the
  plain "Supported", and the launch's record names the extension beside the record;
- an extension line that is not exactly one extension's id, or more than one line, supports nothing: the launch is
  the validation run it always was.

Synthetic throughout: no camera, no model, no device run; the ids are a test's.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from beta_install_fixture import said  # noqa: E402
from test_beta_install_chat_supported import (  # noqa: E402
    A,
    B,
    RID_B,
    SUPPORTED_B,
    UNQUALIFIED,
    admission_check,
    chat_ready,
    decided_by_the_real_check,
    flat,
    in_effect,
    launched_full,
)
from test_beta_install_core import Blank, blank  # noqa: E402, F401 - blank is the fixture
from test_beta_install_launch import Launch, launch  # noqa: E402, F401 - launch is the fixture

from sentinel.scene.chat import ChatAdmission  # noqa: E402
from sentinel.scene.chat_admission import SUPPORTED as STATE_SUPPORTED  # noqa: E402
from sentinel.scene.chat_admission import ChatDecision  # noqa: E402

EID = "chatext-obs-20261224t120000z-20261225"  # SYNTHETIC: an extension of the synthetic record of setup B
EXTENDED_B = SUPPORTED_B.replace(f"chat_qualification={RID_B}\n", f"chat_qualification={RID_B}\nchat_extension={EID}\n")
PLAIN_SUPPORTED = re.compile(r"Visual chat · Supported(?! by extension)")
UNDER = (f"the owner's extension {EID} of qualification {RID_B} (that record measured an earlier build; this build "
         "was not retested live)")


def test_the_fixture_is_the_supported_answer_with_one_line_more() -> None:
    assert EXTENDED_B != SUPPORTED_B and EXTENDED_B.count("chat_extension=") == 1
    assert EXTENDED_B.replace(f"chat_extension={EID}\n", "") == SUPPORTED_B


def test_an_extended_setup_b_starts_as_the_approved_setup_and_is_said_as_an_extension_everywhere(
        launch: Launch) -> None:  # noqa: F811 - the launcher tests' fixture
    launch.fixture("admission.out", EXTENDED_B)
    check = launch.check()
    assert check.returncode == 0, said(check)
    assert (f"chat_support=supported_by_extension (Visual chat · Supported by extension: the owner's extension {EID} "
            f"extends qualification {RID_B}, which measured an earlier build, to this build, for this model, device "
            "and setup B (one main stream: core monitoring with face recognition and visual chat). This build was "
            "NOT retested live") in check.stdout
    assert "chat_support=supported (" not in check.stdout and not PLAIN_SUPPORTED.search(check.stdout)
    assert "face recognition and identity retention stay experimental" in check.stdout
    assert (f"on_device_admission_evidence=chat_qualification_record_extended ({RID_B}: a measured run of an EARLIER "
            f"build, on this model, device and setup B, extended to this build by the owner's decision {EID}; nothing "
            "was measured on this build") in check.stdout
    assert "on_device_admission_evidence=chat_qualification_record (" not in check.stdout
    assert "a measured run of this build" not in check.stdout
    asked = json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat" in asked and "--chat-validation" not in asked
    in_effect(launch)
    run = launched_full(launch)
    argv = run["argv"]
    assert "--chat" in argv and "--scene" in argv and "--chat-validation" not in argv
    for flag in ("--face", "--face-validation", "--identity-retention"):  # as in every launch with face recognition
        assert flag in argv, flag
    assert not [word for word in argv if "extension" in word or "chatext" in word]  # nothing of it is passed on
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "face_chat_windows_supported"
    assert guard[guard.index("--scene-layers") + 1] == "25/25" and "--swap-policy" not in guard
    record = run["record"]
    for line in ("history=validation", "features_launched=core,face,chat",
                 "guard_readiness_required=face_chat_windows_supported",
                 "on_device_admission_evidence=chat_qualification_record_extended", "chat_mode=supported",
                 f"chat_setup={B}", f"chat_qualification={RID_B}", f"chat_extension={EID}", "guard_swap_rule=strict",
                 "chat_supported_confirmed=yes"):
        assert line in record, (line, record)
    assert "on_device_admission_evidence=chat_qualification_record" not in record
    assert record.index(f"chat_extension={EID}") == record.index(f"chat_qualification={RID_B}") + 1
    before = flat(run["before_start"])
    assert not PLAIN_SUPPORTED.search(before)
    assert ("Chat : Visual chat · Supported by extension The owner extended the approval that qualification "
            f"{RID_B} measured on an EARLIER build to this build (extension {EID}; setup B: one main stream: core "
            "monitoring with face recognition and visual chat). THIS BUILD WAS NOT RETESTED LIVE. Decided before "
            "anything is loaded: the runtime confirms it once the models have loaded") in before
    assert "for this build, model and device by" not in before
    assert ("Experimental : face recognition and identity retention stay experimental validation features. The "
            "approval is of chat alone") in before
    assert (f"Visual chat · Supported by extension for this model and device (setup B: the owner's extension {EID} of "
            f"qualification {RID_B}, which measured an earlier build; THIS BUILD WAS NOT RETESTED LIVE)") in before
    assert "main-stream head-window recognition, experimental" in before
    for word in ("chat, experimental", "not admitted", "A monitoring run"):
        assert word not in before, word
    closing = flat(run["text"])
    assert (f"chat ran as supported under {UNDER} (setup B). Face recognition and identity retention were "
            "experimental, so this was a validation run and its cases stay out of core monitoring's history.") in closing
    assert f"under qualification {RID_B}" not in closing


def test_an_extended_run_that_did_not_become_ready_is_not_said_to_have_run_and_names_the_extension(
        launch: Launch) -> None:  # noqa: F811
    launch.fixture("admission.out", EXTENDED_B)
    launch.fixture("guard.not-ready", "chat_not_available_as_admitted:unavailable\n")
    run = launched_full(launch)
    closing = flat(run["text"])
    assert "chat ran as supported" not in closing
    assert (f"chat was STARTED as supported under {UNDER} (setup B), and this run did not become ready as that "
            "approved setup") in closing and "Nothing ran as supported." in closing
    assert "chat_supported_confirmed=no" in run["record"] and f"chat_extension={EID}" in run["record"]


@pytest.mark.parametrize("forged", [
    EXTENDED_B.replace(f"chat_extension={EID}", "chat_extension="),
    EXTENDED_B.replace(f"chat_extension={EID}", f"chat_extension={RID_B}"),
    EXTENDED_B.replace(f"chat_extension={EID}", "chat_extension=CHATEXT-OBS-20261224T120000Z-20261225"),
    EXTENDED_B.replace(f"chat_extension={EID}", "chat_extension=chatext-a"),
    EXTENDED_B.replace(f"chat_extension={EID}", f"chat_extension={EID} and more"),
    EXTENDED_B.replace(f"chat_extension={EID}", f"chat_extension= {EID}"),
    EXTENDED_B.replace(f"chat_extension={EID}", f"chat_extension={EID}\nchat_extension={EID}"),
    EXTENDED_B.replace(f"chat_extension={EID}", f"chat_extension={EID}\nchat_extension=chatext-another-20261225"),
    EXTENDED_B.replace(f"chat_qualification={RID_B}\n", ""),
    EXTENDED_B.replace("chat_admitted=True", "chat_admitted=False"),
    EXTENDED_B.replace("admission_check=", "chat_difference=build\nadmission_check="),
], ids=["no id", "a record's id", "upper case", "too short", "words after the id", "a space before the id",
        "the line twice", "two extensions", "no record named", "not admitted", "a difference beside it"])
def test_an_extension_line_that_is_not_exactly_one_extension_supports_nothing(launch: Launch, forged: str) -> None:  # noqa: F811
    launch.fixture("admission.out", forged)
    check = launch.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    assert "Supported by extension" not in check.stdout and "chat_qualification_record" not in check.stdout
    asked = json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat-validation" in asked and "--face-validation" in asked


def test_the_check_prints_the_extension_beside_the_record_only_when_the_decision_rests_on_it(capsys) -> None:
    check = admission_check()
    admitted = ChatAdmission(admitted=True, reason="admitted: (a reason)", evidence="(evidence)",
                             validation_allowed=False)
    assert check.finish([], None, True, ChatDecision(admitted, STATE_SUPPORTED, RID_B, None, B, (2304, 1296), EID)) == 0
    out = capsys.readouterr().out
    assert f"chat_decision=supported\nchat_setup={B}\nchat_qualification={RID_B}\nchat_extension={EID}\n" in out
    assert out.count("chat_extension=") == 1 and "chat_difference=" not in out
    assert check.finish([], None, True, ChatDecision(admitted, STATE_SUPPORTED, RID_B, None, B, (2304, 1296))) == 0
    out = capsys.readouterr().out
    assert f"chat_qualification={RID_B}\n" in out and "chat_extension" not in out


def test_the_real_check_on_this_build_s_own_registry_says_setup_b_by_extension_and_setup_a_pending(
        blank: Blank, tmp_path: Path, monkeypatch, capsys) -> None:  # noqa: F811
    """The packaged path's own decision (lib/admission_check.chat_decision over the launch as start.sh starts it),
    with the build's OWN registry and files, on the reference device's description of itself: the installation
    with face recognition and visual chat is setup B and is supported by the owner's extension, printed beside the
    record; the installation without face recognition is setup A and pending; the zone diagnostic is no setup."""
    from sentinel.scene import chat_admission as ca
    from sentinel.scene.chat_qualifications import CHAT_QUALIFICATIONS

    source, extension = "chatqual-obs-20261224t151503z", "chatext-obs-20261224t151503z-20261225"
    chat_ready(blank, UNQUALIFIED)
    (tmp_path / "full").mkdir()
    full = Launch(tmp_path / "full")
    own = dict(CHAT_QUALIFICATIONS)  # the helper puts these back as the registry: the build's own, unchanged
    check, decision = decided_by_the_real_check(monkeypatch, full.data / "config" / "live.yaml", face=True, records=own)
    assert decision.supported and (decision.profile, decision.qualification_id, decision.extension) == (
        B, source, extension), decision.summary()
    assert check.finish([], None, True, decision) == 0
    out = capsys.readouterr().out
    assert f"chat_decision=supported\nchat_setup={B}\nchat_qualification={source}\nchat_extension={extension}\n" in out
    assert "chat_admitted=True\nchat_validation_run_allowed=False\n" in out and "chat_difference=" not in out
    assert (f"chat_reason=admitted: chat extension {extension} extends chat qualification {source} of setup B to this "
            "build, for this model and device; this build was not retested live") in out
    # the installation without face recognition: setup A, whose approval is pending
    check, decision = decided_by_the_real_check(monkeypatch, blank.data / "config" / "live.yaml", face=False,
                                                records=own)
    assert not decision.supported and (decision.profile, decision.difference, decision.extension) == (
        A, "no_record_for_setup", None)
    assert check.finish([], None, True, decision) == 0
    out = capsys.readouterr().out
    assert "chat_decision=supported" not in out and "chat_extension=" not in out
    # the zone diagnostic is not the setup that was measured: nothing is extended to it
    check, decision = decided_by_the_real_check(monkeypatch, full.data / "config" / "live.yaml", face=True,
                                                records=own, zone_overlay=True)
    assert not decision.supported and decision.extension is None and decision.difference == "options"
    assert ca.registry_extensions() and list(ca.registry_extensions()) == [extension]
