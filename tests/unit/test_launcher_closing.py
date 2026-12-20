"""What the launcher's closing lines say of the memory guard, for every order of the guard's condition and the
operator's stop (beta.2 fix14; the independent review of 19 December 2026, findings 2 and 7).

The closing lines are made by two small programs inside ``start.sh`` that read the guard's ``result.json``. Here those
programs are taken out of the script as they stand and run on records that the REAL guard code wrote for scripted
telemetry (``test_guard_swap_trial.stopped``: a fake backend, a scripted clock) and on records that are missing or
damaged. No launch, no camera: what is tested is that the launcher's words follow the guard's own record of who asked
for the stop (``stop.requested_by``) and of whether its condition came after that request
(``guard.trigger_after_stop_request``). The launcher itself, with the real guard and a terminal, is in
``test_beta_install_core.py``.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from test_guard_swap_trial import TRIAL, mod, stopped  # noqa: E402,F401  (the fixture and the scripted runs)

START = Path(__file__).resolve().parents[2] / "packaging/beta-install/start.sh"
PAGE_IN = ("the system's count of pages swapped in (pswpin) was 5204 when this run began and read 5205: a change of +1")
YOU = "you (Ctrl-C or stop.sh)"


def programs() -> tuple[str, str]:
    """The two programs of start.sh's closing, as the script holds them: the result line, and what the guard said."""
    script = START.read_text()
    found = [re.search(name + r'="\$\(python3 -I -B - "\$OBS/guard/result\.json" <<\'PY\'\n(.*?)\nPY\n\)"', script,
                       re.S) for name in ("RESULT", "GUARD_SAID")]
    assert all(found), "the closing's programs are not where this test looks for them"
    return found[0][1], found[1][1]  # type: ignore[index]


def closing(tmp_path: Path, record: object) -> tuple[str, str]:
    """(the "Observation ended:" line's content, the guard's lines) for a result.json holding ``record`` (text is
    written as it is; None: no file)."""
    path = tmp_path / "result.json"
    if record is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(record if isinstance(record, str) else json.dumps(record))
    out = []
    for program in programs():
        done = subprocess.run([sys.executable, "-I", "-B", "-", str(path)], input=program, text=True,
                              capture_output=True, timeout=30)
        assert done.returncode == 0 and done.stderr == "", done.stderr
        out.append(" ".join(done.stdout.split()))
    return out[0], out[1]


def test_a_condition_first_read_after_the_operators_stop_is_not_called_a_guard_stop(mod, tmp_path) -> None:  # noqa: F811
    """The review's finding 2. Ctrl-C at 720 s; one page swapped in while the run shuts down. Before, the closing
    said "status=operator_interrupt ... memory_stop=swap_counter_change", "ended_by=you" and then "GUARD STOP: the
    memory guard stopped monitoring 720 s after the launch", with the Ctrl-C's time for the guard's stop."""
    record, _ = stopped(mod, tmp_path, "ctrl-c-then-page", interrupt_at=720.0, memory=((721.0, {"pswpin": 5205}),))
    line, said = closing(tmp_path, record)
    assert line.startswith("status=operator_interrupt returncode=0 ready=True")
    assert "memory_stop=None" in line and "guard_condition_not_the_stop=swap_counter_change" in line
    assert line.endswith("clean=yes")  # the operator's own clean stop: the condition changes nothing of that
    assert "GUARD STOP" not in said and "stopped monitoring" not in said
    asked, read = record["stop"]["requested_at_s"], record["guard"]["trigger_after_launch_s"]
    assert said.startswith(
        f"GUARD CONDITION DURING SHUTDOWN (not what stopped this run): the stop was asked for by {YOU}, {asked:g} s "
        f"after the launch; {read:g} s after the launch, while the run was shutting down, the memory guard read: "
        f"{PAGE_IN}. Memory at that reading:")
    assert "The guard stopped nothing for it: the run was already being stopped." in said
    assert ("Under the guard's strict swap rule, the default, such a change stops a run that is going on. The "
            "counters are the whole system's: whose page moved is not known.") in said
    assert "That is the guard's strict swap rule" not in said and read > asked >= 720.0


def test_the_guards_own_stop_is_a_guard_stop_and_a_later_ctrl_c_is_kept_beside_it(mod, tmp_path) -> None:  # noqa: F811
    for name, interrupt_at in (("alone", None), ("then-ctrl-c", 101.0), ("at-once", 100.0)):
        record, _ = stopped(mod, tmp_path, name, interrupt_at=interrupt_at, memory=((100.0, {"pswpin": 5205}),))
        line, said = closing(tmp_path, record)
        assert line.startswith("status=guard_stop") and "memory_stop=swap_counter_change" in line
        assert "guard_condition_not_the_stop" not in line and line.endswith("clean=no")
        asked = record["stop"]["requested_at_s"]
        assert said.startswith(f"GUARD STOP: the memory guard stopped monitoring {asked:g} s after the launch: {PAGE_IN}.")
        assert "That is the guard's strict swap rule, the default: any change of those counters stops the run" in said
        also = "A stop was also asked for by you (Ctrl-C or stop.sh), "
        if interrupt_at is None:
            assert also not in said
        else:
            later = record["stop"]["interrupt_after_request_s"]
            assert f"{also}{later:g} s after the launch: the guard's stop was the first and is what ended this run." in said
        assert "DURING SHUTDOWN" not in said and "AT THE END" not in said


def test_an_operators_stop_with_no_condition_says_nothing_of_the_guard(mod, tmp_path) -> None:  # noqa: F811
    record, _ = stopped(mod, tmp_path, "ctrl-c", interrupt_at=50.0)
    line, said = closing(tmp_path, record)
    assert line.startswith("status=operator_interrupt") and "memory_stop=None" in line and said == ""
    assert "guard_condition_not_the_stop" not in line and line.endswith("clean=yes")


def test_under_the_trial_rule_the_closing_keeps_the_warning_and_says_when_it_came(mod, tmp_path) -> None:  # noqa: F811
    record, _ = stopped(mod, tmp_path, "trial", interrupt_at=100.0, memory=((101.0, {"pswpin": 5205}),), policy=TRIAL)
    line, said = closing(tmp_path, record)
    assert "status=operator_interrupt" in line and "swap_rule=one_page_in_supervised_core_trial swap_warnings=1" in line
    assert "guard_condition_not_the_stop" not in line and "GUARD" not in said.replace("guard_swap_rule", "")
    after = record["swap_policy"]["warnings"][0]["after_launch_s"]
    assert (f"SWAP WARNING (supervised trial rule): one page was swapped in {after:g} s after the launch, while the "
            f"run was already being stopped by {YOU} (swap-in count 5204 to 5205; nothing swapped out).") in said
    assert "could not be" not in said  # it reached the terminal and the notice
    # a warning that reached only one place says which it did not reach; one that reached neither stopped the run
    record["swap_policy"]["warnings"][0]["delivered"] = {"notice": False, "operator": True}
    assert "When it happened it could not be put into the dashboard's notice." in closing(tmp_path, record)[1]
    record["swap_policy"]["warnings"][0]["delivered"] = {"notice": True, "operator": False}
    assert "When it happened it could not be written to this terminal." in closing(tmp_path, record)[1]
    # a second page during the same shutdown: a condition, said as one, and why the trial rule did not let it pass
    record, _ = stopped(mod, tmp_path, "trial-two", interrupt_at=100.0,
                        memory=((100.6, {"pswpin": 5205}), (101.2, {"pswpin": 5206})), policy=TRIAL)
    line, said = closing(tmp_path, record)
    assert "status=operator_interrupt" in line and "guard_condition_not_the_stop=swap_counter_change" in line
    assert "GUARD CONDITION DURING SHUTDOWN (not what stopped this run)" in said and "GUARD STOP" not in said
    assert said.endswith("The trial rule did not let this change pass: the one page of this run had already been let pass.")
    assert "It stopped the run as the strict rule does" not in said


def test_an_allowance_taken_back_is_a_guard_stop_that_says_why(mod, tmp_path, monkeypatch) -> None:  # noqa: F811
    from test_guard_swap_trial import FailingLater

    def say(text: str) -> None:
        if "SWAP WARNING" in text:
            raise BrokenPipeError("the terminal is gone")

    backend = FailingLater(mod, monkeypatch, ("replace",), ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    record = mod.supervise(["sentinel", "run"], tmp_path / "nobody", backend=backend, duration_s=600.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=say, swap_policy=TRIAL,
                           delivery_inline=True)
    monkeypatch.undo()
    line, said = closing(tmp_path, record)
    assert line.startswith("status=guard_stop") and "swap_warnings=1" in line
    assert "GUARD STOP: the memory guard stopped monitoring" in said
    assert ("When it happened it could not be written to this terminal or put into the dashboard's notice.") in said
    # beta.2 fix15: the guard names the place that failed first, and the terminal is asked first (fix14's guard said
    # "written neither to this terminal nor to the dashboard's notice"; the sentence above still says both places)
    assert ("The warning was NOT delivered and the allowance was withdrawn (the warning of the page that had been let "
            "pass could not be written on this terminal): the run was stopped as under the strict rule.") in said
    assert ("The trial rule did not let this change pass: the warning of the page that had been let pass could not be "
            "written on this terminal, so the allowance was taken back. It stopped the run as the strict rule "
            "does.") in said


def test_a_condition_read_when_the_runtime_had_ended_by_itself_is_not_called_a_guard_stop(mod, tmp_path) -> None:  # noqa: F811
    """A record in which no stop was asked for and the guard holds a condition (the runtime ended in the reading that
    showed it): "at the end", never "the guard stopped monitoring". Made from a guard stop's record by taking the
    request out, as such a run records it."""
    record, _ = stopped(mod, tmp_path, "ended", memory=((100.0, {"pswpin": 5205}),))
    record.update(status="child_exited", stop={"requested_by": None, "requested_at_s": None,
                                               "exited_after_stop_s": None, "forced": False})
    line, said = closing(tmp_path, record)
    assert line.startswith("status=child_exited") and "memory_stop=None" in line
    assert "guard_condition_not_the_stop=swap_counter_change" in line
    read = record["guard"]["trigger_after_launch_s"]
    assert said.startswith("GUARD CONDITION AT THE END (not what stopped this run): no stop had been asked for by the "
                           f"guard: the runtime ended by itself; {read:g} s after the launch the memory guard read: "
                           f"{PAGE_IN}.")
    assert "GUARD STOP" not in said


@pytest.mark.parametrize("record", [None, "", "{", "[]", '"a string"', "null", '{"status": 7, "guard": "x", "stop": []}',
                                    '{"guard": {"trigger": {"stop": "swap_counter_change", "conditions": "x"}}}'])
def test_a_missing_or_damaged_result_claims_nothing(tmp_path, record) -> None:
    """No file, an empty one, half a document, another type, wrong types inside: the result line says what it can and
    nothing of the guard is made up. In particular no count of swap warnings appears (the launcher writes
    ``guard_swap_warnings=unknown`` from that: the review's finding 7)."""
    line, said = closing(tmp_path, record)
    assert "swap_warnings=" not in line and "SWAP WARNING" not in said
    if record in (None, "", "{"):
        assert line == "status=no_result_written camera_opened=unknown clean=no" and said == ""
    else:
        assert line.endswith("clean=no")
    assert "GUARD STOP" not in said and "stopped monitoring" not in said
    # the launcher's own rule for the count, on that line: a number only when the record gives one
    count = re.search(r" swap_warnings=([0-9]+) ", f" {line} ")
    assert count is None


def test_the_launcher_writes_the_count_of_warnings_from_the_record_and_unknown_without_it() -> None:
    script = START.read_text()
    assert "grep -c '^SWAP WARNING'" not in script  # (fix13: an unreadable record was counted as 0 warnings)
    assert 'echo "guard_swap_warnings=${SWAP_WARNINGS:-unknown}" >> "$OBS/launch.txt"' in script
    assert script.count("SWAP_WARNINGS=") == 1 and "swap_warnings=\\([0-9][0-9]*\\)" in script
