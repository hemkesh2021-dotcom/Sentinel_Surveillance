"""Beta.2 fix16, fix19: how the packaged launcher starts visual chat, by the runtime's own decision and by nothing
else, for each of the build's two setups (A: the substream without face recognition; B: the main stream with it).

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

Beta.2 fix19, setup B (the installation with face recognition and visual chat on the main stream): the same four,
with what stays as it is in every face launch: ``--face-validation`` and ``--identity-retention`` are passed, the
experimental face and retention notice is said, and the run's cases stay in validation history. The launcher takes
"supported" only for the setup its own configuration selects: an answer that names the other setup's record, or
none, supports nothing. And the defect: with face recognition selected the launcher forced ``--chat-validation``
whatever the check said.

Synthetic throughout: no camera, no model, no device run; the record's id is a test's.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from beta_install_fixture import REPO, said  # noqa: E402
from test_beta_install_core import (  # noqa: E402, F401 - blank is the fixture
    ENOUGH,
    GUARD_WITHOUT_A_RESULT,
    SCENE_ADAPTER,
    SUB_URL,
    Blank,
    blank,
    guard_reads_later,
    needs_the_llama_build_step,
    to_core_start,
)
from test_beta_install_launch import ADMITTED as FULL_UNQUALIFIED  # noqa: E402
from test_beta_install_launch import (  # noqa: E402, F401
    Launch,
    Terminal,
    features_summary,
    launch,
    to_the_start_prompt,
)

from sentinel.scene.chat import CHAT_ADMISSION, ChatAdmission  # noqa: E402
from sentinel.scene.chat_admission import SUPPORTED as STATE_SUPPORTED  # noqa: E402
from sentinel.scene.chat_admission import VALIDATION_ONLY, ChatDecision  # noqa: E402

RID = "chatqual-obs-20261224t100000z"  # SYNTHETIC: a record of setup A
RID_B = "chatqual-obs-20261224t120000z"  # SYNTHETIC: a record of setup B
A, B = "sub_core_chat", "main_face_chat"
COMMON = ("profile=core,chat\nstream_profile=sub\nnotification_channels=0\ndetector_engine=the_pinned_engine\n"
          "scene_admission=admitted\n")
UNQUALIFIED = (COMMON + "chat_admitted=False\nchat_validation_run_allowed=True\n"
               f"chat_reason={CHAT_ADMISSION.reason}\nadmission_check=as_expected\n")


NOT_EXACT = ("options", "notification_channels", "face_validation", "face_retention", "face_pipeline", "settings")


def answer(setup: str, rid: str | None, *, supported: bool, difference: str | None = None,
           settings: str = "") -> str:
    """What lib/admission_check.py prints of chat's decision on a build that carries records (finish()), with which
    setup the launch is, exactly (chat_launch_lines): its setup, unless ``difference`` says it is not that setup."""
    letter = "A" if setup == A else "B"
    launch = (f"chat_launch_not_a_setup={difference}\n" if difference in NOT_EXACT else f"chat_launch_setup={setup}\n")
    launch += f"chat_settings={settings}\n" if settings else ""
    if supported:
        return ("chat_admitted=True\nchat_validation_run_allowed=False\n"
                f"chat_reason=admitted: chat qualification {rid} covers this build, model, device and setup {letter}\n"
                f"chat_decision=supported\nchat_setup={setup}\nchat_qualification={rid}\n{launch}"
                "admission_check=as_expected\n")
    return ("chat_admitted=False\nchat_validation_run_allowed=True\nchat_reason=not admitted: (a reason)\n"
            f"chat_decision=validation_only\nchat_setup={setup}\n"
            + ("" if rid is None else f"chat_qualification={rid}\n")
            + f"chat_difference={difference}\n{launch}admission_check=as_expected\n")


SUPPORTED = COMMON + answer(A, RID, supported=True)
NOT_COVERED = COMMON + answer(A, RID, supported=False, difference="platform")
PENDING = COMMON + answer(A, None, supported=False, difference="no_record_for_setup")  # this build, as it stands
# Setup B: the full installation's own lines (the launcher tests' answer without chat's), then chat's decision
FULL = FULL_UNQUALIFIED.split("chat_admitted=")[0]
SUPPORTED_B = FULL + answer(B, RID_B, supported=True)
PENDING_B = FULL + answer(B, None, supported=False, difference="no_record_for_setup")


# ---------------------------------------------------------------- the review of 24 December 2026


@pytest.mark.parametrize(("difference", "settings"), [("settings", "scene.job_timeout_s,scene.evidence_ttl_s"),
                                                      ("face_pipeline", ""), ("options", "")])
def test_a_qualification_run_is_refused_before_the_camera_when_the_launch_is_not_exactly_its_setup(
        launch: Launch, difference: str, settings: str) -> None:  # noqa: F811
    """A record of a setup can only be made from that setup. The check knows before START that this launch is not
    exactly setup B (a changed scene deadline, a tuned face rule); the launcher went on to open the camera and load
    both models, and only the guard then refused the run."""
    launch.fixture("admission.out", FULL + answer(B, None, supported=False, difference=difference, settings=settings))
    check = launch.check("--chat-qualification")
    assert check.returncode == 1, said(check)
    assert "--chat-qualification: this launch is not exactly setup B" in check.stdout
    assert f"first difference: {difference}" in check.stdout
    assert (f"({settings})" in check.stdout) is bool(settings)
    assert launch.observations() == [] and not (launch.tmp / "runtime-check.json").exists()
    # an answer that does not say which setup the launch is (an earlier check's) is no ground for it either
    launch.fixture("admission.out", FULL_UNQUALIFIED)
    silent = launch.check("--chat-qualification")
    assert silent.returncode == 1 and "this launch is not exactly setup B" in silent.stdout
    # and outside a qualification run such a launch is the validation run it always was, said as not covered
    launch.fixture("admission.out", FULL + answer(B, None, supported=False, difference=difference, settings=settings))
    ordinary = launch.check()
    assert ordinary.returncode == 0, said(ordinary)
    assert (f"chat_support=validation_run (experimental: this launch is not covered by a chat qualification record "
            f"of this build; first difference: {difference}") in ordinary.stdout
    assert "pending: the approval of setup B" not in ordinary.stdout


def in_effect(device, seen: bool = True, last: str | None = None) -> None:
    """What the runtime's stop line says of the approved setup (cli.py, chat_supported): in effect at some time of
    the run or never, and what was not at its end."""
    device.fixture("chat-supported.json", json.dumps({"in_effect_seen": seen, "last": last}))


def test_chat_is_said_to_have_run_as_supported_only_when_the_run_became_ready_as_the_approved_setup(
        launch: Launch) -> None:  # noqa: F811
    """The decision before START is made before anything loads. The runtime takes an approval back when what loaded
    is not the setup (two enrollments, say), and the guard then refuses the approved setup's readiness. The launcher
    said "chat ran as supported under qualification ..." all the same."""
    launch.fixture("admission.out", SUPPORTED_B)
    launch.fixture("guard.not-ready", "chat_not_available_as_admitted:unavailable\n")
    run = launched_full(launch)
    closing = flat(run["text"])
    assert "chat ran as supported" not in closing
    assert (f"chat was STARTED as supported under qualification {RID_B} (setup B), and this run did not become "
            "ready as that approved setup (the guard's record: ready=False "
            "ready_reason=chat_not_available_as_admitted:unavailable)") in closing
    assert "Nothing ran as supported." in closing
    assert "chat_supported_confirmed=no" in run["record"] and "chat_mode=supported" in run["record"]
    before = flat(run["before_start"])
    assert "Decided before anything is loaded: the runtime confirms it once the models have loaded" in before


def test_a_run_that_became_ready_as_the_approved_setup_is_recorded_as_confirmed(blank: Blank) -> None:
    chat_ready(blank, SUPPORTED)
    in_effect(blank)
    run = launched(blank)
    assert "chat_supported_confirmed=yes" in run["record"]
    assert f"chat ran as supported under qualification {RID}, so this was a monitoring run" in flat(run["text"])


def test_a_run_whose_approved_setup_was_never_in_effect_is_not_said_to_have_run_as_supported(blank: Blank) -> None:
    """Review 2, the false pass: the starting line states the approval before any picture is read, and the guard
    judges readiness from that line. A camera whose substream delivers another picture than the measured one is
    admitted, loaded, ready, and waits for the whole run; the launcher closed with "chat ran as supported" and
    wrote chat_supported_confirmed=yes. The runtime's own stop line now says whether the setup was ever in effect."""
    chat_ready(blank, SUPPORTED)
    in_effect(blank, seen=False, last="frame_size")
    run = launched(blank)
    closing = flat(run["text"])
    assert "chat ran as supported" not in closing
    assert (f"chat was admitted under qualification {RID} (setup A), and by the runtime's own stop line the approved "
            "setup was never in effect in this run (the dashboard said which part was not: the camera's picture, "
            "the detector, the scene model). Chat waited: nothing was answered as supported.") in closing
    assert "face recognition or the enrollment" not in closing  # setup A has no face part to name
    assert "chat_supported_confirmed=not_in_effect" in run["record"]
    assert "chat_supported_confirmed=yes" not in run["record"]


def test_a_ready_run_without_the_runtime_s_stop_line_is_not_said_either_way(blank: Blank) -> None:
    """What is not known is said as that: a run that became ready and left no stop line of the runtime (a runtime
    that was killed, an older one) neither ran as supported nor did not."""
    chat_ready(blank, SUPPORTED)
    run = launched(blank)  # the stand-in runtime's stop line says nothing of the approved setup
    closing = flat(run["text"])
    assert "chat ran as supported" not in closing and "did not become ready" not in closing
    assert (f"chat was decided as supported under qualification {RID} (setup A) before START. This run left no "
            "record that says whether it then ran as that approved setup (no guard result, or no stop line of the "
            "runtime): nothing is said of it either way.") in closing
    assert "chat_supported_confirmed=unknown" in run["record"]


def test_a_ready_run_whose_runtime_left_no_last_line_at_all_is_not_said_either_way(blank: Blank) -> None:
    """The third review: the test above leaves out the statement, not the line. A runtime that was killed, or that
    crashed while it stopped, prints no last line at all, and that case rested on a default nothing tested: with
    it changed to "yes" every test passed, and such a run would have closed with "chat ran as supported"."""
    chat_ready(blank, SUPPORTED)
    in_effect(blank)  # what the runtime WOULD have said, had it printed its last line
    blank.fixture("runtime.no-stop-line", "")
    run = launched(blank)
    closing = flat(run["text"])
    assert "chat ran as supported" not in closing and "did not become ready" not in closing
    assert "nothing is said of it either way" in closing
    assert "chat_supported_confirmed=unknown" in run["record"] and "chat_supported_confirmed=yes" not in run["record"]


def test_a_supported_launch_that_the_guard_refused_is_said_as_not_started(blank: Blank) -> None:
    """Review 2: for a launch the guard refused, the closing said "chat was STARTED as supported ... did not become
    ready" and "whatever this run recorded is in db/sentinel.db", right after "The camera was not opened"."""
    chat_ready(blank, SUPPORTED)
    in_effect(blank)  # (no runtime runs: nothing reads it)
    guard_reads_later(blank, ENOUGH)
    blank.fixture("guard.port-in-use", "")
    terminal = Terminal(blank)
    to_core_start(terminal, SUB_URL)
    terminal.type("START")
    assert terminal.finish() == 1
    closing = flat(terminal.text())
    assert "Observation ended: status=refused:port_in_use" in closing and "The camera was not opened." in closing
    assert "visual chat did not run: the launch was refused before the runtime started (above)." in closing
    assert ("(the launcher's and the guard's own records of a launch that was refused before the runtime started: "
            "nothing ran and no incident was recorded;") in closing
    for wrong in ("chat was STARTED as supported", "did not become ready", "chat ran as supported",
                  "Nothing ran as supported", "whatever this run recorded is in db/sentinel.db"):
        assert wrong not in closing, wrong
    (observation,) = blank.observations()
    record = (observation / "launch.txt").read_text().splitlines()
    assert "chat_supported_confirmed=not_started" in record and not (blank.tmp / "runtime.json").exists()


def test_a_supported_launch_whose_guard_left_no_record_is_said_as_not_known(blank: Blank) -> None:
    """Review 2: with no guard result the closing said "did not become ready ... Nothing ran as supported" and wrote
    chat_supported_confirmed=no, of a run that may have been ready and answering."""
    chat_ready(blank, SUPPORTED)
    (blank.tmp / "standin/step5_guard.py").write_text(GUARD_WITHOUT_A_RESULT)
    terminal = Terminal(blank)
    to_core_start(terminal, SUB_URL)
    terminal.type("START")
    assert terminal.finish(90) == 1
    closing = flat(terminal.text())
    assert "Observation ended: status=no_result_written camera_opened=unknown clean=no" in closing
    assert "nothing is said of it either way" in closing
    for wrong in ("did not become ready", "chat ran as supported", "Nothing ran as supported"):
        assert wrong not in closing, wrong
    (observation,) = blank.observations()
    assert "chat_supported_confirmed=unknown" in (observation / "launch.txt").read_text().splitlines()


def test_setup_b_never_in_effect_names_its_face_part_and_its_enrollment_among_what_may_not_have_been(
        launch: Launch) -> None:  # noqa: F811
    """Setup B is where a changed enrollment or a stopped face stage can be why the setup was never in effect; the
    sentence names them only for a launch with face recognition (the third review: only setup A's was tested)."""
    launch.fixture("admission.out", SUPPORTED_B)
    in_effect(launch, seen=False, last="enrollment_changed")
    run = launched_full(launch)
    closing = flat(run["text"])
    assert "chat ran as supported" not in closing
    assert (f"chat was admitted under qualification {RID_B} (setup B), and by the runtime's own stop line the "
            "approved setup was never in effect in this run (the dashboard said which part was not: the camera's "
            "picture, the detector, the scene model, face recognition or the enrollment). Chat waited: nothing was "
            "answered as supported.") in closing
    assert "chat_supported_confirmed=not_in_effect" in run["record"]
    assert "a validation run: its incidents are listed only by a later launch" in closing  # setup B's history, as ever


def test_a_record_of_another_build_is_history_and_its_setup_s_approval_is_pending(blank: Blank) -> None:
    """The third review: a sound record of the launch's setup that names an EARLIER build (the commonest state
    after an approval: one runtime file changed since) was said as "this launch is not covered by an approval",
    while VERSION, the runtime's starting line and the dashboard of the same launch all say that the approval for
    this build is pending and the record is history."""
    chat_ready(blank, COMMON + answer(A, RID, supported=False, difference="build"))
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "pending: the approval of setup A" in check.stdout and "first difference: build" in check.stdout
    assert "not covered by a chat qualification record" not in check.stdout
    assert "chat_support=supported" not in check.stdout


def test_the_lines_at_the_start_say_that_supported_was_decided_before_any_picture_and_never_pending_of_an_approval(
        tmp_path: Path) -> None:
    """The third review: "chat: on. Visual chat · Supported ..." was printed from the starting line alone, which is
    the decision before any picture is read; a run that then waits for its setup was never told so on the
    terminal. And "pending: the approval of setup A" was printed for a build that holds an approval which does
    not cover this device."""
    available = {"state": "available", "reason": "ask about the picture the camera is showing now"}
    server = {"state": "ready", "layers": "25/25", "vision_on_gpu": True}
    supported = features_summary(tmp_path / "supported", {
        "scene_server": server, "chat": available,
        "chat_admission": {"state": "supported", "profile": A, "qualification": RID}}, "core,chat")
    assert f"chat: on. Visual chat · Supported for this build, model and device by qualification {RID} (setup A;" in supported
    assert ("decided at the start: picture questions are answered only while that approved setup is in effect (a "
            "picture of the measured size read, every part of the setup running); the dashboard says when it is "
            "not, and the closing lines say what this run was") in supported.splitlines()
    validation = {"state": "available", "reason": "ask about the picture the camera is showing now (a validation run)"}
    for approval, expected, absent in (
            ("pending", "; pending: the approval of setup A (", "exists for this build"),
            ("not_covering", "; an approval of setup A (one 640 x 480 substream: core monitoring with visual chat, "
                             "face recognition off) exists for this build and does not cover this run (another "
                             "device, system software or model)", "pending: the approval"),
            ("recorded", "chat: on, EXPERIMENTAL (", "pending: the approval")):
        said_at_start = features_summary(tmp_path / approval, {
            "scene_server": server, "chat": validation,
            "chat_admission": {"state": "validation_run", "profile": A, "approval": approval}}, "core,chat")
        line = next(text for text in said_at_start.splitlines() if text.startswith("chat: on, EXPERIMENTAL"))
        assert expected in line and absent not in line, (approval, line)
        assert "decided at the start" not in said_at_start


def test_a_setup_whose_only_record_is_not_an_approval_is_said_as_pending(blank: Blank) -> None:
    """Review 2: a registry that holds, for setup A, only a record that is not an approval (the reader's proposal
    pasted as printed: PENDING, or a WITHDRAWN one) gives chat_difference=record_invalid. The launcher said "this
    launch is not covered by an approval", although no approval exists: VERSION and the runtime both say pending."""
    chat_ready(blank, COMMON + answer(A, None, supported=False, difference="record_invalid"))
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "pending: the approval of setup A" in check.stdout
    assert "not covered by a chat qualification record" not in check.stdout


def test_a_launch_that_is_not_its_setup_is_never_said_to_wait_for_an_approval(blank: Blank) -> None:
    """Review 2, the other half: with nothing in the registry the check prints no difference at all, and a launch
    that is not exactly its setup (a changed setting) was said as "pending: the approval of setup A", as if a
    record of setup A could ever cover it. The check's own chat_launch_not_a_setup line decides."""
    not_a_setup = (COMMON + "chat_admitted=False\nchat_validation_run_allowed=True\n"
                   "chat_reason=chat is not admitted for this build\n"
                   "chat_launch_not_a_setup=settings\nchat_settings=scene.deadline_s\n"
                   "admission_check=as_expected\n")
    chat_ready(blank, not_a_setup)
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "pending: the approval of setup A" not in check.stdout
    assert "first difference: settings (scene.deadline_s)" in check.stdout


def test_a_typed_line_is_taken_only_as_a_word_that_was_offered(launch: Launch) -> None:  # noqa: F811
    """A qualification run offers no lighter profile. A typed line that itself held " LIGHTER:LIGHTER" was taken
    as the LIGHTER choice all the same, and the launch went on without chat: a qualification launch that ran as
    another run. What is typed is compared whole, with the words that were offered."""
    launch.fixture("admission.out", SUPPORTED_B)
    launch.fixture("meminfo", "MemTotal: 7802736 kB\nMemFree: 4000000 kB\nMemAvailable: 6600000 kB\n")
    for typed in ("x LIGHTER:LIGHTER", "LIGHTER", " WAIT:WAIT", "RELEASE"):
        terminal = Terminal(launch, "--chat-qualification")
        assert terminal.wait_for(r"No lighter profile is offered: the chat qualification run"), terminal.text()
        assert terminal.wait_for(r"type WAIT to wait for memory"), terminal.text()
        launch.fixture("meminfo", "MemTotal: 7802736 kB\nMemFree: 6300000 kB\nMemAvailable: 6600000 kB\n")
        terminal.type(typed)
        assert terminal.finish() == 1, (typed, terminal.text())
        text = terminal.text()
        assert "STOP: not ready" in text and "Nothing was started" in text, (typed, text)
        assert "This launch:" not in text and "without visual chat" not in text
        assert launch.observations() == [] and not (launch.tmp / "runtime.json").exists()
        launch.fixture("meminfo", "MemTotal: 7802736 kB\nMemFree: 4000000 kB\nMemAvailable: 6600000 kB\n")


# ---------------------------------------------------------------- the real check's decision, with synthetic registries


def decided_by_the_real_check(monkeypatch, config_file: Path, *, face: bool, records: dict, zone_overlay: bool = False):
    """``lib/admission_check.chat_decision`` itself (the runtime's own decision over the launch as start.sh starts
    it) for an installed configuration, against a registry that holds ``records`` (SYNTHETIC) and on the reference
    device's own description of itself. No file is checked and nothing is loaded: the check's file and weight
    verifications are other functions, exercised by the package's other tests."""
    import argparse

    import chat_approvals

    from sentinel import demo_runtime
    from sentinel.config import load_config
    from sentinel.demo_runtime import SceneOptions
    from sentinel.scene import chat_qualifications

    check = admission_check()
    monkeypatch.setattr(chat_qualifications, "CHAT_QUALIFICATIONS", dict(records))
    monkeypatch.setattr(demo_runtime, "read_platform", lambda *args, **kwargs: chat_approvals.PLATFORM)
    args = argparse.Namespace(engine=Path("yolov8n.engine"), identity_dir=Path("identity"), zone_overlay=zone_overlay)
    scene = SceneOptions(Path("llama-server"), Path("model.gguf"), Path("mmproj.gguf"), model_set="lfm3-vl")
    return check, check.chat_decision(load_config(str(config_file)), args, scene, face=face, record=None)


def launched_as(check, config_file: Path, *, face: bool, zone_overlay: bool = False):
    """What the launch is, as the real check reads it (lib/admission_check.launch_facts)."""
    import argparse

    from sentinel.config import load_config
    from sentinel.demo_runtime import SceneOptions

    args = argparse.Namespace(engine=Path("yolov8n.engine"), identity_dir=Path("identity"), zone_overlay=zone_overlay)
    scene = SceneOptions(Path("llama-server"), Path("model.gguf"), Path("mmproj.gguf"), model_set="lfm3-vl")
    return check.launch_facts(load_config(str(config_file)), args, scene, face=face, record=None)


def test_the_real_check_decides_each_setup_by_its_own_record_of_this_build_and_by_nothing_else(
        blank: Blank, tmp_path: Path, monkeypatch, capsys) -> None:
    """The packaged path's own decision, for both installed configurations (core monitoring with visual chat on the
    substream; face recognition and visual chat on the main stream), with A only, B only, both, neither, a stale
    fingerprint, a withdrawn record and the zone diagnostic. The registry entries are synthetic approvals."""
    import chat_approvals

    from sentinel.scene import chat_admission as ca

    chat_ready(blank, UNQUALIFIED)
    (tmp_path / "full").mkdir()
    full = Launch(tmp_path / "full")  # the installation with face recognition and visual chat (a folder of its own)
    configs = {A: (blank.data / "config" / "live.yaml", False), B: (full.data / "config" / "live.yaml", True)}
    mine = ca.code_identity()
    record = {A: chat_approvals.record_a(code_identity=mine), B: chat_approvals.record_b(code_identity=mine)}
    letter = {A: "A", B: "B"}

    def decided(setup: str, records: dict, **options):
        path, face = configs[setup]
        return decided_by_the_real_check(monkeypatch, path, face=face, records=records, **options)

    for held in ((A,), (B,), (A, B), ()):
        records = {record[key].qualification_id: record[key] for key in held}
        for setup in (A, B):
            check, decision = decided(setup, records)
            assert decision.profile == setup, (held, setup, decision.summary())  # the launch IS that setup
            path, face = configs[setup]
            facts = launched_as(check, path, face=face)
            assert facts.settings == () and check.chat_launch_lines(facts) == [f"chat_launch_setup={setup}"]
            if setup in held:  # its own record, for this build: supported, by that record and no other
                assert decision.supported and decision.qualification_id == record[setup].qualification_id
                assert check.finish([], None, True, decision) == 0
                out = capsys.readouterr().out
                assert f"chat_decision=supported\nchat_setup={setup}\nchat_qualification={decision.qualification_id}\n" in out
                assert "chat_difference=" not in out and "chat_admitted=True" in out
                assert f"setup {letter[setup]}" in out
            else:  # the other setup's record is never looked at: this setup is pending
                assert not decision.supported and decision.qualification_id is None
                assert decision.difference == ("no_record_for_setup" if held else "no_qualification_record")
                assert check.finish([], None, True, decision) == 0
                out = capsys.readouterr().out
                assert "chat_admitted=False\nchat_validation_run_allowed=True\n" in out
                assert "chat_decision=supported" not in out and "chat_qualification=" not in out
                if held:
                    assert f"chat_setup={setup}\nchat_difference=no_record_for_setup\n" in out
    for setup in (A, B):
        rid = record[setup].qualification_id
        # a stale fingerprint: the record names the build before a runtime file changed (Check 23's build)
        stale = dataclasses.replace(record[setup], code_identity="3cfc98a43fc201b503139434d8105944206733df29f43418474becb01b12e65f")
        _, decision = decided(setup, {rid: stale})
        assert not decision.supported and decision.difference == "build"
        withdrawn = dataclasses.replace(record[setup], status=ca.QualificationStatus.WITHDRAWN)
        _, decision = decided(setup, {rid: withdrawn})
        assert not decision.supported and decision.difference == "record_invalid"
        # the launch with the zone diagnostic is not the measured setup, whatever the registry holds
        _, decision = decided(setup, {rid: record[setup]}, zone_overlay=True)
        assert not decision.supported and decision.difference == "options"
        # (the review of 24 December 2026) and so is a launch whose configuration changes a measured value: a
        # scene deadline of a minute, here. The check names what was changed, never the values
        path, face = configs[setup]
        changed = tmp_path / f"changed-{setup}.yaml"
        changed.write_text(path.read_text() + "\nscene: {job_timeout_s: 60.0, evidence_ttl_s: 60.0}\n"
                           "scene_server: {request_timeout_s: 60.0}\n")
        _, decision = decided_by_the_real_check(monkeypatch, changed, face=face, records={rid: record[setup]})
        assert not decision.supported and decision.difference == "settings"
        assert check.chat_launch_lines(launched_as(check, changed, face=face)) == [
            "chat_launch_not_a_setup=settings",
            "chat_settings=scene.evidence_ttl_s,scene.job_timeout_s,scene_server.request_timeout_s"]
        assert check.chat_launch_lines(launched_as(check, path, face=face, zone_overlay=True)) == [
            "chat_launch_not_a_setup=options"]
    # The earlier main-stream record stays in the registry, but its dashboard differs.
    monkeypatch.undo()
    from sentinel.scene import chat_qualifications
    from sentinel.scene.chat_qualifications import CHAT_QUALIFICATIONS as real

    rid = "chatqual-obs-20261224t151503z"
    extension = "chatext-obs-20261224t151503z-20261225"
    assert list(real) == ["chatqual-obs-20261223t153101z", rid]
    _, a = decided(A, dict(real))
    assert not a.supported and a.profile == A and a.qualification_id is None
    assert a.difference == "no_record_for_setup" and a.extension is None
    # By itself that record names the build that was measured, and this build is another one: with NO extension in
    # the registry (an explicitly empty CHAT_EXTENSIONS) the launch is refused as it always was, by the record's id.
    monkeypatch.setattr(chat_qualifications, "CHAT_EXTENSIONS", {})
    check, b = decided(B, dict(real))
    assert not b.supported and b.profile == B and b.qualification_id == rid and b.difference == "build"
    assert b.extension is None and check.finish([], None, True, b) == 0
    out = capsys.readouterr().out
    assert "chat_admitted=False\nchat_validation_run_allowed=True\n" in out
    assert f"chat_decision=validation_only\nchat_setup={B}\nchat_qualification={rid}\nchat_difference=build\n" in out
    assert "chat_extension=" not in out and "chat_decision=supported" not in out
    # (25 December 2026) With the registry as this build carries it, the owner's ONE extension of that record
    # covers this build: the real check says supported, by that record and by exactly that extension.
    monkeypatch.undo()
    assert list(chat_qualifications.CHAT_EXTENSIONS) == [extension]
    check, b = decided(B, dict(real))
    assert b.supported and (b.profile, b.qualification_id, b.extension, b.difference) == (B, rid, extension, None)
    assert check.finish([], None, True, b) == 0
    out = capsys.readouterr().out
    assert "chat_admitted=True\nchat_validation_run_allowed=False\n" in out
    assert f"chat_decision=supported\nchat_setup={B}\nchat_qualification={rid}\nchat_extension={extension}\n" in out
    assert "chat_difference=" not in out and out.count("chat_extension=") == 1
    # and still for nothing else: setup A, the zone diagnostic and any other extension than that one
    _, a = decided(A, dict(real))
    assert not a.supported and a.difference == "no_record_for_setup" and a.extension is None
    _, b = decided(B, dict(real), zone_overlay=True)
    assert not b.supported and b.difference == "options" and b.extension is None
    entry = chat_qualifications.CHAT_EXTENSIONS[extension]
    for held in ({extension: dataclasses.replace(entry, extended_identity="ab" * 32)},
                 {extension: dataclasses.replace(entry, status=ca.ExtensionStatus.WITHDRAWN)},
                 {extension: entry, extension + "-2": entry}):
        monkeypatch.setattr(chat_qualifications, "CHAT_EXTENSIONS", held)
        _, b = decided(B, dict(real))
        assert not b.supported and b.difference == "build" and b.extension is None, list(held)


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
    assert (f"chat_support=supported (Visual chat · Supported: qualification {RID} covers this build, model, device "
            "and setup A (") in check.stdout and "as a monitoring run" in check.stdout
    assert f"on_device_admission_evidence=chat_qualification_record ({RID}: " in check.stdout
    assert "on_device_admission_evidence=pending" not in check.stdout
    asked = json.loads((blank.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat" in asked and "--chat-validation" not in asked
    in_effect(blank)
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
                 f"chat_setup={A}", f"chat_qualification={RID}", "guard_swap_rule=strict"):
        assert line in record, (line, record)
    assert any(line.startswith("package_commit=") for line in record)
    assert "chat_qualification_run=requested" not in record and "on_device_admission_evidence=pending" not in record
    said_before = run["before_start"]
    assert "Chat                  : Visual chat · Supported" in said_before
    assert f"qualification {RID}" in said_before and "Answers are advisory and can be wrong." in said_before
    assert "(setup A: one 640 x 480 substream: core monitoring with visual chat, face recognition off)." in said_before
    assert "Visual chat · Supported for this build, model and device (setup A," in said_before
    assert "A monitoring run: its cases are listed by the next" in said_before
    for word in ("experimental", "Experimental", "a validation run", "not admitted", "admission evidence is pending"):
        assert word not in said_before, word
    assert (f"chat ran as supported under qualification {RID}, so this was a monitoring run" in run["text"]
            and "a validation run: they are listed only" not in run["text"])


@pytest.mark.parametrize(("admission", "difference"), [(UNQUALIFIED, None), (NOT_COVERED, "platform"),
                                                       (PENDING, "no_record_for_setup")],
                         ids=["no record in the build", "a record that does not cover the launch",
                              "no record of this setup"])
def test_without_a_covering_record_the_launch_is_the_validation_run_it_always_was(blank: Blank, admission: str,
                                                                                 difference: str | None) -> None:
    chat_ready(blank, admission)
    check = blank.check()
    assert check.returncode == 0, said(check)
    pending = ("pending: the approval of setup A (one 640 x 480 substream: core monitoring with visual chat, face "
               "recognition off)")
    assert (f"first difference: {difference}" in check.stdout) is (difference is not None)
    if difference == "platform":
        # (the review of 24 December 2026) an approval that exists and does not cover this launch is not "pending"
        assert ("chat_support=validation_run (experimental: this launch is not covered by a chat qualification record "
                "of this build; first difference: platform; an approval covers setup A only exactly as it was "
                "measured, for this build, model and device)") in check.stdout
        assert pending not in check.stdout and "nothing typed here can change that" not in check.stdout
    else:  # a missing approval says which setup is pending
        assert ("chat_support=validation_run (experimental: no chat qualification record of this build covers this "
                "launch") in check.stdout and pending in check.stdout
    assert "on_device_admission_evidence=pending" in check.stdout and "chat_support=supported" not in check.stdout
    run = launched(blank)
    assert "--chat" in run["argv"] and "--chat-validation" in run["argv"]
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "core_chat" and "--status-at" not in guard
    record = run["record"]
    assert "history=validation" in record and "on_device_admission_evidence=pending" in record
    assert not any(line.startswith(("chat_mode=", "chat_qualification", "chat_setup=")) for line in record)  # as it was
    assert "chat, experimental (a validation run; not admitted)." in run["before_start"]
    if difference == "platform":
        assert ("experimental validation run. This launch is not covered by an approval (first difference: "
                "platform).") in " ".join(run["before_start"].split())
        assert "Pending: the approval" not in run["before_start"]
    else:
        assert "experimental validation run. Pending: the approval of setup A (" in run["before_start"]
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
    # beta.2 fix19: the setup the decision was made for must be THIS launch's own, said once, with one record and
    # no difference beside it
    SUPPORTED.replace(f"chat_setup={A}\n", ""),  # for no setup (an earlier record's answer)
    SUPPORTED.replace(f"chat_setup={A}", f"chat_setup={B}"),  # setup B's record, on a launch without face recognition
    SUPPORTED.replace(f"chat_setup={A}", f"chat_setup={A}\nchat_setup={B}"),
    SUPPORTED.replace(f"chat_qualification={RID}", f"chat_qualification={RID}\nchat_qualification={RID_B}"),
    SUPPORTED.replace("admission_check=", "chat_difference=platform\nadmission_check="),
    SUPPORTED.replace("chat_decision=supported", "chat_decision=supported\nchat_decision=validation_only"),
    # (the review of 24 December 2026) every line once: the opposite of a line beside it is a contradiction
    SUPPORTED.replace("admission_check=", "chat_admitted=False\nadmission_check="),
    SUPPORTED.replace("admission_check=", "chat_validation_run_allowed=True\nadmission_check="),
], ids=["not admitted", "validation also allowed", "no record named", "not an id", "an id with more", "not the line",
        "another decision", "no setup named", "the other setup's", "two setups", "two records", "a difference beside it",
        "two decisions", "admitted and not admitted", "validation allowed and not"])
def test_an_answer_that_is_incomplete_or_contradicts_itself_is_no_decision_to_support(blank: Blank, forged: str) -> None:
    chat_ready(blank, forged)
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    asked = json.loads((blank.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat-validation" in asked


def test_no_option_and_no_environment_value_of_the_launch_grants_it(blank: Blank) -> None:
    chat_ready(blank, UNQUALIFIED)
    for option in ("--chat-supported", "--supported", "--chat", "--chat-admitted", "--qualified", "--setup",
                   "--chat-setup", "--setup-b"):
        refused = blank.run("start.sh", "--check", option, package=blank.installed)
        assert refused.returncode == 2 and "usage: bash start.sh" in refused.stdout, (option, said(refused))
    check = blank.check(SENTINEL_CHAT_SUPPORTED="1", SENTINEL_CHAT_ADMITTED="1", CHAT_SUPPORTED="1",
                        CHAT_QUALIFICATION=RID, CHAT_MODE="supported", CHAT_SETUP=A, CHAT_SETUP_LETTER="A")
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
    assert ("chat_support=validation_run (the chat qualification run of setup A, as asked: a validation run of "
            "1800 s") in check.stdout
    run = launched(blank, "--chat-qualification")
    assert "--chat" in run["argv"] and "--chat-validation" in run["argv"]
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "core_chat_qualification"
    assert guard[guard.index("--duration-s") + 1] == "1800"
    captures = [guard[index + 1] for index, word in enumerate(guard) if word == "--status-at"]
    assert captures == ["120:steady", "600:c10", "1200:c20", "1790:end"] and "--swap-policy" not in guard
    record = run["record"]
    for line in ("history=validation", "chat_mode=validation", "chat_qualification_run=requested",
                 "chat_qualification_run_s=1800", "guard_swap_rule=strict", "on_device_admission_evidence=pending",
                 f"chat_setup={A}", "features_launched=core,chat",
                 "guard_readiness_required=core_chat_qualification"):
        assert line in record, (line, record)
    assert f"chat_qualification={RID}" not in record and "duration=until_stopped" not in record
    assert any(line.startswith("package_commit=") for line in record)
    before = run["before_start"]
    assert "CHAT QUALIFICATION RUN: a VALIDATION RUN, as you asked: 30 minutes from" in before
    assert "How long              : at most 30 minutes after the models are ready" in before
    assert "Start the question load" in before and "Qualifies nothing" in before
    assert "Setup                 : A (one 640 x 480 substream" in before
    assert ("THE CHAT QUALIFICATION RUN of setup A, as you asked: 30 minutes from readiness; it qualifies nothing by "
            "itself.") in before
    assert "Supported" not in before and "SUPPORTED" not in before
    assert "CHAT QUALIFICATION RUN: nothing is qualified by this launch." in run["text"]
    assert "benchmarks/runner/chat_qualify.py read " in run["text"] and "missing evidence never passes" in run["text"]
    assert f"--setup {A} --load" in " ".join(run["text"].split())


def test_the_qualification_run_is_refused_for_any_other_selection_or_with_any_other_option(blank: Blank) -> None:
    blank.core_ready()
    core_only = blank.run("start.sh", "--check", "--chat-qualification", package=blank.installed)
    assert core_only.returncode == 1, said(core_only)
    assert "--chat-qualification is for one of the two setups an approval can cover, and nothing else" in core_only.stdout
    assert "This configuration selects: core" in core_only.stdout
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


# ---------------------------------------------------------------- beta.2 fix19: setup B, the main stream with face recognition


def launched_full(device: Launch, *args: str) -> dict:
    """A launch of the installation with face recognition and visual chat (the main stream), to its stop."""
    terminal = Terminal(device, *args)
    to_the_start_prompt(terminal)
    before_start = terminal.text()
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    terminal.interrupt()
    terminal.finish()
    (observation,) = device.observations()
    return {"text": terminal.text(), "before_start": before_start,
            "argv": json.loads((device.tmp / "runtime.json").read_text())["argv"],
            "guard": json.loads((device.tmp / "guard.json").read_text())["guard_args"],
            "record": (observation / "launch.txt").read_text().splitlines()}


def flat(text: str) -> str:
    return " ".join(text.split())


def test_setup_b_supported_starts_chat_without_the_validation_flag_and_keeps_face_recognition_experimental(
        launch: Launch) -> None:  # noqa: F811 - the launcher tests' fixture
    """The defect of fix16 to fix18: with face recognition selected this launcher added --chat-validation whatever
    the check said, asked the guard for the validation run's readiness and said "experimental; not admitted". With
    a record of setup B: chat starts without the validation flag and is said as supported; face recognition and
    identity retention are started exactly as before, said as experimental, and the run stays a validation run."""
    launch.fixture("admission.out", SUPPORTED_B)
    check = launch.check()
    assert check.returncode == 0, said(check)
    assert (f"chat_support=supported (Visual chat · Supported: qualification {RID_B} covers this build, model, device "
            "and setup B (one main stream: core monitoring with face recognition and visual chat)") in check.stdout
    assert "face recognition and identity retention stay experimental" in check.stdout
    assert "the run's cases stay in validation history" in check.stdout and "as a monitoring run" not in check.stdout
    assert f"on_device_admission_evidence=chat_qualification_record ({RID_B}: " in check.stdout
    assert "(face recognition and identity retention: pending, experimental)" in check.stdout
    asked = json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat" in asked and "--chat-validation" not in asked
    in_effect(launch)
    run = launched_full(launch)
    argv = run["argv"]
    assert "--chat" in argv and "--scene" in argv and "--chat-validation" not in argv
    for flag in ("--face", "--face-validation", "--identity-retention"):  # as in every launch with face recognition
        assert flag in argv, flag
    assert "--device-artifacts" not in argv and "--zone-overlay" not in argv
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "face_chat_windows_supported"
    assert guard[guard.index("--scene-layers") + 1] == "25/25" and guard[guard.index("--duration-s") + 1] == "3600"
    assert "--status-at" not in guard and "--swap-policy" not in guard and "--until-stopped" not in guard
    record = run["record"]
    for line in ("history=validation", "features_configured=core,face,chat", "features_launched=core,face,chat",
                 "guard_readiness_required=face_chat_windows_supported",
                 "on_device_admission_evidence=chat_qualification_record", "chat_mode=supported", f"chat_setup={B}",
                 f"chat_qualification={RID_B}", "guard_swap_rule=strict"):
        assert line in record, (line, record)
    assert "history=monitoring" not in record and "chat_qualification_run=requested" not in record
    before = flat(run["before_start"])
    assert "Chat : Visual chat · Supported for this build, model and device by" in before
    assert f"qualification {RID_B} (setup B: one main stream: core monitoring with face recognition and visual chat)" in before
    # the separate experimental notice for face recognition and retention, beside the supported chat
    assert ("Experimental : face recognition and identity retention stay experimental validation features. The "
            "approval is of chat alone") in before
    assert "a displayed name is never an access decision" in before and "validation history" in before
    assert f"Visual chat · Supported for this build, model and device (setup B, qualification {RID_B})" in before
    assert "main-stream head-window recognition, experimental" in before
    assert "identity retention on a continuous track, experimental" in before
    for word in ("chat, experimental", "not admitted", "A monitoring run"):
        assert word not in before, word
    closing = flat(run["text"])
    assert (f"chat ran as supported under qualification {RID_B} (setup B). Face recognition and identity retention "
            "were experimental, so this was a validation run and its cases stay out of core monitoring's history.") in closing
    assert "a validation run: its incidents are listed only by a later launch with face recognition or visual chat" in closing


def test_setup_b_without_a_record_is_the_experimental_pair_it_was_and_says_which_approval_is_pending(
        launch: Launch) -> None:  # noqa: F811
    launch.fixture("admission.out", PENDING_B)
    check = launch.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=validation_run (experimental: no chat qualification record of this build covers this launch" in check.stdout
    assert ("pending: the approval of setup B (one main stream: core monitoring with face recognition and visual "
            "chat); first difference: no_record_for_setup") in check.stdout
    assert "on_device_admission_evidence=pending" in check.stdout and "chat_support=supported" not in check.stdout
    run = launched_full(launch)
    for flag in ("--chat", "--chat-validation", "--face-validation", "--identity-retention"):
        assert flag in run["argv"], flag
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "face_chat_windows" and "--status-at" not in guard
    record = run["record"]
    assert "history=validation" in record
    assert not any(line.startswith(("chat_mode=", "chat_qualification", "chat_setup=", "features_launched="))
                   for line in record)  # the full selection's record is as it was
    before = flat(run["before_start"])
    assert "chat, experimental (a validation run; not admitted)" in before and "Supported" not in before
    assert "Chat : experimental validation run. Pending: the approval of setup B (" in before
    assert "Validates nothing : face results and identity retention are experimental; this admits nothing." in before


@pytest.mark.parametrize("forged", [
    FULL + answer(A, RID, supported=True),  # setup A's record on a launch with face recognition: the cross-setup pass
    SUPPORTED_B.replace(f"chat_setup={B}\n", ""),  # "supported" for no setup: an earlier record's kind of answer
    SUPPORTED_B.replace(f"chat_setup={B}", f"chat_setup={A}\nchat_setup={B}"),
    SUPPORTED_B.replace(f"chat_qualification={RID_B}", f"chat_qualification={RID}\nchat_qualification={RID_B}"),
    SUPPORTED_B.replace("chat_admitted=True", "chat_admitted=False"),
    SUPPORTED_B.replace("chat_validation_run_allowed=False", "chat_validation_run_allowed=True"),
    SUPPORTED_B.replace(f"chat_qualification={RID_B}\n", ""),
    SUPPORTED_B.replace("admission_check=", "chat_difference=face_retention\nadmission_check="),
    SUPPORTED_B.replace("admission_check=", "chat_admitted=False\nadmission_check="),
    SUPPORTED_B.replace("admission_check=", "chat_validation_run_allowed=True\nadmission_check="),
], ids=["setup A's record", "no setup named", "two setups", "two records", "not admitted", "validation also allowed",
        "no record named", "a difference beside it", "admitted and not admitted", "validation allowed and not"])
def test_an_answer_for_the_other_setup_or_an_incomplete_one_supports_nothing_on_a_face_launch(
        launch: Launch, forged: str) -> None:  # noqa: F811
    launch.fixture("admission.out", forged)
    check = launch.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    asked = json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat-validation" in asked and "--face-validation" in asked


def test_setup_b_s_record_supports_nothing_on_a_launch_without_face_recognition(blank: Blank) -> None:
    chat_ready(blank, COMMON + answer(B, RID_B, supported=True))
    check = blank.check()
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    assert "--chat-validation" in json.loads((blank.tmp / "runtime-check.json").read_text())["argv"]


def test_no_option_and_no_environment_value_grants_it_on_a_face_launch_either(launch: Launch) -> None:  # noqa: F811
    launch.fixture("admission.out", PENDING_B)
    check = launch.check(SENTINEL_CHAT_SUPPORTED="1", CHAT_SUPPORTED="1", CHAT_QUALIFICATION=RID_B,
                         CHAT_MODE="supported", CHAT_SETUP=B, HAS_FACE="0")
    assert check.returncode == 0, said(check)
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    assert "--chat-validation" in json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]


def test_setup_b_s_qualification_run_is_a_timed_validation_run_with_its_captures_also_where_chat_is_supported(
        launch: Launch) -> None:  # noqa: F811
    """Explicit qualification is always a timed validation run, on any build and for either setup: thirty minutes
    from readiness, the strict swap rule, the four status captures, the setup's own readiness; never open-ended."""
    launch.fixture("admission.out", SUPPORTED_B)
    check = launch.check("--chat-qualification")
    assert check.returncode == 0, said(check)
    assert ("chat_support=validation_run (the chat qualification run of setup B, as asked: a validation run of "
            "1800 s under the strict swap rule") in check.stdout
    assert "--chat-validation" in json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    run = launched_full(launch, "--chat-qualification")
    for flag in ("--chat", "--chat-validation", "--face", "--face-validation", "--identity-retention"):
        assert flag in run["argv"], flag
    guard = run["guard"]
    assert guard[guard.index("--require-ready") + 1] == "face_chat_windows_qualification"
    assert guard[guard.index("--scene-layers") + 1] == "25/25" and guard[guard.index("--duration-s") + 1] == "1800"
    captures = [guard[index + 1] for index, word in enumerate(guard) if word == "--status-at"]
    assert captures == ["120:steady", "600:c10", "1200:c20", "1790:end"]
    assert "--swap-policy" not in guard and "--until-stopped" not in guard
    record = run["record"]
    for line in ("history=validation", "chat_mode=validation", f"chat_setup={B}", "chat_qualification_run=requested",
                 "chat_qualification_run_s=1800", "guard_swap_rule=strict", "on_device_admission_evidence=pending",
                 "features_configured=core,face,chat", "features_launched=core,face,chat",
                 "guard_readiness_required=face_chat_windows_qualification", "enrollment=unchanged"):
        assert line in record, (line, record)
    assert f"chat_qualification={RID_B}" not in record and "duration=until_stopped" not in record
    assert any(line.startswith("package_commit=") for line in record)
    before = flat(run["before_start"])
    assert "CHAT QUALIFICATION RUN: a VALIDATION RUN, as you asked: 30 minutes from" in before
    assert "Setup : B (one main stream: core monitoring with face recognition and visual chat)." in before
    assert "Start the question load from another shell BEFORE you type START." in before
    assert "Experimental : face recognition and identity retention are experimental; this run qualifies chat only" in before
    assert "How long : at most 30 minutes after the models are ready" in before
    assert ("THE CHAT QUALIFICATION RUN of setup B, as you asked: 30 minutes from readiness; it qualifies nothing by "
            "itself.") in before
    assert "Supported" not in before
    closing = flat(run["text"])
    assert "CHAT QUALIFICATION RUN: nothing is qualified by this launch." in closing
    assert f"benchmarks/runner/chat_qualify.py read " in closing and f"--setup {B} --load" in closing
    assert "each predeclared item of setup B" in closing


def test_setup_b_s_qualification_run_is_refused_open_ended_relaxed_diagnostic_or_on_another_route(
        launch: Launch) -> None:  # noqa: F811
    launch.fixture("admission.out", PENDING_B)
    open_ended = launch.run("start.sh", "--check", "--chat-qualification", "--until-stopped", package=launch.installed)
    assert open_ended.returncode == 2 and "--until-stopped requires the strict guard without a timed trial" in (
        open_ended.stdout + open_ended.stderr), said(open_ended)
    for option, told in (("--swap-in-trial", "runs under the strict swap rule only"),
                         ("--zone-overlay", "runs without the zone diagnostic")):
        refused = launch.run("start.sh", "--check", "--chat-qualification", option, package=launch.installed)
        assert refused.returncode == 1 and told in refused.stdout, (option, said(refused))
    with_record = launch.run("start.sh", "--check", "--chat-qualification", "--device-artifacts", str(launch.record),
                             package=launch.installed)
    assert with_record.returncode == 1 and "measures the reference files only" in with_record.stdout
    assert launch.observations() == [] and not (launch.tmp / "runtime.json").exists()


def test_setup_b_supported_may_run_until_stopped_under_the_strict_guard(launch: Launch) -> None:  # noqa: F811
    launch.fixture("admission.out", SUPPORTED_B)
    for flag in ("--chat-qualification", "--swap-in-trial", "--zone-overlay"):
        refused = launch.check("--until-stopped", flag)
        assert refused.returncode != 0 and not launch.observations()
    run = launched_full(launch, "--until-stopped")
    guard = run["guard"]
    assert "--until-stopped" in guard and "--duration-s" not in guard and "--status-at" not in guard
    assert guard[guard.index("--require-ready") + 1] == "face_chat_windows_supported"
    assert "--chat-validation" not in run["argv"] and "--face-validation" in run["argv"]
    assert "history=validation" in run["record"] and "duration=until_stopped" in run["record"]
    assert "guard_swap_rule=strict" in run["record"] and "no time limit" in run["before_start"]


def test_the_zone_diagnostic_is_not_the_approved_setup_the_launch_is_then_a_validation_run(launch: Launch) -> None:  # noqa: F811
    """A launch with the zone diagnostic switches on something no setup was measured with. The check is told of it
    (so that it and the run state the same facts), and the launcher takes no answer as support beside it."""
    launch.fixture("admission.out", SUPPORTED_B)
    check = launch.check("--zone-overlay")
    assert check.returncode == 0, said(check)
    assert "--zone-overlay" in (launch.tmp / "admission.args").read_text().split()
    assert "chat_support=supported" not in check.stdout and "chat_support=validation_run" in check.stdout
    asked = json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    assert "--chat-validation" in asked and "--zone-overlay" in asked
    plain = launch.check()
    assert "--zone-overlay" not in (launch.tmp / "admission.args").read_text().split()
    assert "chat_support=supported" in plain.stdout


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
        "admission_check=as_expected\n")  # a build without a record: its three decision lines are what they were
    # and as main() calls it for every launch that starts chat: with which setup the launch is, whatever the
    # registry holds (review 2: the texts said "prints exactly what it printed" of this output too)
    assert check.finish([], None, True, none, [f"chat_launch_setup={A}"]) == 0
    assert capsys.readouterr().out == (
        f"chat_admitted=False\nchat_validation_run_allowed=True\nchat_reason={CHAT_ADMISSION.reason}\n"
        f"chat_launch_setup={A}\nadmission_check=as_expected\n")
    for setup, rid, letter in ((A, RID, "A"), (B, RID_B, "B")):
        admitted = ChatAdmission(True, f"admitted: chat qualification {rid} covers this build, model, device and "
                                       f"setup {letter}", "a synthetic fixture", validation_allowed=False)
        is_setup = [f"chat_launch_setup={setup}"]  # which setup the launch is, exactly (chat_launch_lines)
        assert check.finish([], None, True, ChatDecision(admitted, STATE_SUPPORTED, rid, None, setup), is_setup) == 0
        assert capsys.readouterr().out == answer(setup, rid, supported=True)  # the fixtures above are these lines
        refused = ChatAdmission(False, "not admitted: (a reason)", validation_allowed=True)
        assert check.finish([], None, True, ChatDecision(refused, VALIDATION_ONLY, rid, "platform", setup),
                            is_setup) == 0
        assert capsys.readouterr().out == answer(setup, rid, supported=False, difference="platform")
        assert check.finish([], None, True, ChatDecision(refused, VALIDATION_ONLY, None, "no_record_for_setup",
                                                         setup), is_setup) == 0
        assert capsys.readouterr().out == answer(setup, None, supported=False, difference="no_record_for_setup")
        # a launch that is not exactly its setup says so, with the names of the changed configuration values
        assert check.finish([], None, True, ChatDecision(refused, VALIDATION_ONLY, None, "settings", setup),
                            ["chat_launch_not_a_setup=settings", "chat_settings=scene.job_timeout_s"]) == 0
        assert capsys.readouterr().out == answer(setup, None, supported=False, difference="settings",
                                                 settings="scene.job_timeout_s")
    neither = ChatDecision(refused, VALIDATION_ONLY, None, "features", None)  # the run is neither setup: none named
    assert check.finish([], None, True, neither) == 0
    assert "chat_setup=" not in capsys.readouterr().out
    # "supported" for no setup of this build is no decision: an earlier record's kind of answer supports nothing
    assert check.finish([], None, True, ChatDecision(admitted, STATE_SUPPORTED, RID, None, None)) == 1
    assert "admission_check=failed:chat_admitted" in capsys.readouterr().out
    # an admission that no sound decision stands behind is no decision this package knows how to launch
    for decision in (None, ChatDecision(admitted, VALIDATION_ONLY, RID, "platform", A)):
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
    assert check.finish([], None, True, ChatDecision(both, STATE_SUPPORTED, RID, None, A)) == 1
    capsys.readouterr()
    assert check.finish([], None, False, None) == 0
    assert capsys.readouterr().out == "admission_check=as_expected\n"  # a launch without chat prints nothing of it
