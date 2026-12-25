"""The required-tests command (tests/support/required_tests.py): CI's designated browser job and its local replay.

A skipped test leaves pytest's exit status at 0, and so does a test that was deselected, renamed or never collected
while others ran: a job that runs the browser tests where no browser starts is green although nothing ran in a
browser. The command runs pytest on the files of the tests a list names and exits 0 only when each named test
executed and passed.

Shown here three ways. On synthetic results (what a run did, by node ID): all passed, one skipped, one missing, one
failed, and a skipped test that is not required, which is reported with its reason and fails nothing. Through the
command itself on a small synthetic test tree: real pytest in a child process, no browser, no device. And on the
repository's own files: the browser job's list names tests that exist, the packaged dashboard journey among them,
and the workflow's browser job installs its browser, prints its version and runs that command, while the portable
job stays as it was.
"""

from __future__ import annotations

import ast
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import required_tests as rt
import yaml

REPO = Path(__file__).resolve().parents[2]
SUPPORT = REPO / "tests/support"
SCRIPT = SUPPORT / "required_tests.py"
WORKFLOW = REPO / ".github/workflows/v2-portable.yml"
BROWSER_LIST = "tests/support/required_browser_tests.txt"
JOB_COMMAND = f"python tests/support/required_tests.py {BROWSER_LIST}"  # the job's step, and the local replay
JOURNEY = ("tests/unit/test_core_journey_browser.py::"
           "test_the_tester_finds_a_doorway_case_again_after_a_restart_in_a_real_browser")

ONE, TWO, OTHER = "tests/test_page.py::test_one", "tests/test_page.py::test_two", "tests/test_page.py::test_other"
NO_BROWSER = "no Chromium-family browser found (set SENTINEL_TEST_BROWSER)"


def ran(outcomes: dict[str, tuple[str, str] | str], *, deselected: tuple[str, ...] = (),
        collected: tuple[str, ...] | None = None, collection: tuple[tuple[str, str], ...] = (),
        exit_status: int | None = 0) -> rt.Run:
    """A synthetic run: each test's state (and reason), as the command's recorder would have noted them."""
    noted = {test: rt.Outcome(*((value,) if isinstance(value, str) else value)) for test, value in outcomes.items()}
    return rt.Run(outcomes=noted, collected=tuple(noted) if collected is None else collected,
                  deselected=frozenset(deselected), collection=collection, exit_status=exit_status)


def said(verdict: rt.Verdict) -> str:
    return "\n".join(verdict.lines)


# ---------------------------------------------------------------- synthetic results

def test_the_command_passes_when_every_required_test_executed_and_passed() -> None:
    verdict = rt.judge((ONE, TWO), ran({ONE: rt.PASSED, TWO: rt.PASSED}))
    assert verdict.ok and verdict.exit_status == 0
    assert "required tests: 2 named, 2 executed and passed" in said(verdict)
    assert said(verdict).endswith("required-tests: PASS: all 2 required tests executed and passed")


def test_a_skipped_required_test_fails_the_command_and_its_reason_is_shown() -> None:
    verdict = rt.judge((ONE, TWO), ran({ONE: rt.PASSED, TWO: (rt.SKIPPED, NO_BROWSER)}))  # pytest's own status: 0
    assert not verdict.ok and verdict.exit_status == 1
    assert f"SKIPPED        {TWO}: {NO_BROWSER}" in said(verdict)
    assert "required tests: 2 named, 1 executed and passed" in said(verdict)
    assert said(verdict).endswith("required-tests: FAIL: 1 of 2 required tests did not execute and pass")


def test_a_required_test_that_pytest_did_not_collect_fails_the_command() -> None:
    """Renamed, removed, or in a file that was not there: the run holds other tests, all passed, and not this one."""
    verdict = rt.judge((ONE, TWO), ran({ONE: rt.PASSED, OTHER: rt.PASSED}))
    assert not verdict.ok and verdict.exit_status == 1
    assert f"NOT COLLECTED  {TWO}: pytest collected no test of this name" in said(verdict)
    assert said(verdict).endswith("required-tests: FAIL: 1 of 2 required tests did not execute and pass")


def test_a_required_test_whose_file_could_not_be_collected_says_why() -> None:
    broken = ran({}, collection=(("tests/test_page.py", "collection error: ModuleNotFoundError: No module named 'x'"),),
                 exit_status=2)
    verdict = rt.judge((ONE,), broken)
    assert not verdict.ok
    assert f"NOT COLLECTED  {ONE}: collection error: ModuleNotFoundError: No module named 'x'" in said(verdict)


def test_a_deselected_required_test_fails_the_command() -> None:
    verdict = rt.judge((ONE, TWO), ran({ONE: rt.PASSED}, deselected=(TWO,)))
    assert not verdict.ok and verdict.exit_status == 1
    assert f"DESELECTED     {TWO}: deselected by an option of this run (-k, -m or --deselect)" in said(verdict)


def test_a_failed_required_test_fails_the_command() -> None:
    verdict = rt.judge((ONE, TWO), ran({ONE: rt.PASSED, TWO: (rt.FAILED, "call: AssertionError: no case opened")},
                                       exit_status=1))
    assert not verdict.ok and verdict.exit_status == 1
    assert f"FAILED         {TWO}: call: AssertionError: no case opened" in said(verdict)


def test_a_skipped_test_that_is_not_required_is_reported_with_its_reason_and_fails_nothing() -> None:
    """A platform skip elsewhere in the run stays what it is: shown, with its reason, and not judged."""
    reason = "build-llama.sh stops where the CUDA 12.6 compiler's path does not exist"
    verdict = rt.judge((ONE,), ran({ONE: rt.PASSED, OTHER: (rt.SKIPPED, reason)}))
    assert verdict.ok and verdict.exit_status == 0
    text = said(verdict)
    assert "tests of this run that are not required and did not run to a pass (shown, not judged): 1" in text
    assert f"SKIPPED        {OTHER}: {reason}" in text
    assert text.endswith("required-tests: PASS: the 1 required test executed and passed")


def test_a_required_test_that_was_collected_and_never_ran_fails_the_command() -> None:
    """A run that only collects, or stops before the test: no result is not a pass."""
    verdict = rt.judge((ONE,), ran({}, collected=(ONE,)))
    assert not verdict.ok
    assert f"NOT RUN        {ONE}: collected, and pytest reported no result for it" in said(verdict)


@pytest.mark.parametrize("state", [rt.XFAILED, rt.XPASSED])
def test_an_expected_failure_is_not_a_pass_for_a_required_test(state: str) -> None:
    reason = "marked as an expected failure (known)"
    verdict = rt.judge((ONE,), ran({ONE: (state, reason)}))
    assert not verdict.ok and f"{state:<14} {ONE}: {reason}" in said(verdict)


def test_every_case_of_a_parametrized_required_test_must_pass() -> None:
    cases = {f"{ONE}[light]": rt.PASSED, f"{ONE}[dark]": rt.PASSED}
    assert rt.judge((ONE,), ran(cases)).ok
    one_skipped = rt.judge((ONE,), ran({**cases, f"{ONE}[dark]": (rt.SKIPPED, NO_BROWSER)}))
    assert not one_skipped.ok and f"SKIPPED        {ONE}[dark]: {NO_BROWSER}" in said(one_skipped)
    assert not rt.judge((ONE,), ran({f"{ONE}_more": rt.PASSED})).ok  # a longer name is another test


def test_another_tests_failure_fails_the_command_although_the_required_tests_passed() -> None:
    verdict = rt.judge((ONE,), ran({ONE: rt.PASSED, OTHER: (rt.FAILED, "call: AssertionError")}, exit_status=1))
    assert not verdict.ok and verdict.exit_status == 1
    assert said(verdict).endswith("required-tests: FAIL: the 1 required test executed and passed, but pytest's own "
                                  "exit status was 1 (another test of this run failed, or pytest stopped)")


def test_no_run_at_all_is_not_a_pass() -> None:
    """No listed file was there, so pytest was not started: nothing ran, and that is not a pass either."""
    verdict = rt.judge((ONE,), ran({}, collection=(("tests/test_page.py", rt.ABSENT),), exit_status=None))
    assert not verdict.ok and verdict.exit_status == 1
    assert f"NOT COLLECTED  {ONE}: its file is not here" in said(verdict)
    assert said(verdict).endswith("required-tests: FAIL: the 1 required test did not execute and pass")


@pytest.mark.parametrize("status, why", [
    (4, "pytest started no run: it refused its options or arguments"),
    (3, "pytest stopped on an internal error before it collected a test"),
    (2, "pytest was interrupted before it collected a test"),
])
def test_a_run_that_ended_before_it_collected_anything_is_red_and_the_line_says_what_ended_it(status: int,
                                                                                            why: str) -> None:
    """pytest's own exit status says that no test was collected at all (4: an option or an argument it refused).
    The required test was neither renamed nor removed, and its line does not say that it was."""
    verdict = rt.judge((ONE,), ran({}, exit_status=status))
    assert not verdict.ok and verdict.exit_status == 1
    assert f"NOT COLLECTED  {ONE}: {why} (pytest's exit status: {status}; its own message says more)" in said(verdict)
    assert "renamed" not in said(verdict)
    # a run that did collect tests, and not this one, is still told as before: the name is what is missing
    others = rt.judge((ONE,), ran({OTHER: rt.PASSED}, exit_status=status))
    assert f"NOT COLLECTED  {ONE}: pytest collected no test of this name" in said(others)


@pytest.mark.parametrize("status, how", [(0, "exit status 0"), (1, "exit status 1"), (-9, "signal 9, SIGKILL")])
def test_a_run_whose_process_ended_before_it_reported_is_red_whatever_its_status(status: int, how: str) -> None:
    """No record from pytest's process: nothing is known to have run, and an exit status of 0 says nothing more."""
    verdict = rt.judge((ONE, TWO), rt.Run(exit_status=status, reported=False))
    assert not verdict.ok and verdict.exit_status == 1
    for test in (ONE, TWO):
        assert f"NOT RUN        {test}: pytest's process ended before it reported what ran ({how})" in said(verdict)
    assert said(verdict).endswith("required-tests: FAIL: 2 of 2 required tests did not execute and pass")
    # a listed file that was not there is still told as such: pytest never had it
    gone = rt.judge(("tests/test_gone.py::test_one",),
                    rt.Run(collection=(("tests/test_gone.py", rt.ABSENT),), exit_status=status, reported=False))
    assert "NOT COLLECTED  tests/test_gone.py::test_one: its file is not here" in said(gone)


def test_the_record_of_pytests_process_is_read_back_as_it_was_written(tmp_path: Path) -> None:
    """What the child process noted is what the command judges; a record that is missing or not one is no report."""
    recorder = rt.Recorder()
    recorder.outcomes = {ONE: rt.Outcome(rt.PASSED), TWO: rt.Outcome(rt.SKIPPED, NO_BROWSER)}
    recorder.collected, recorder.deselected = (ONE, TWO, OTHER), {OTHER}
    recorder.collection = [("tests/test_gone.py", rt.ABSENT)]
    record = tmp_path / "record.json"
    rt.write_record(record, recorder)
    assert rt.read_record(record, 0) == rt.Run(outcomes=recorder.outcomes, collected=(ONE, TWO, OTHER),
                                               deselected=frozenset({OTHER}), collection=(("tests/test_gone.py",
                                                                                           rt.ABSENT),),
                                               exit_status=0)
    assert not (tmp_path / "record.json.part").exists()
    for text in (None, "", "[1, 2]", '{"outcomes": {"x": ["PASSED"]}}', '{"outcomes": 3}'):
        if text is None:
            record.unlink()
        else:
            record.write_text(text)
        assert rt.read_record(record, 0) == rt.Run(exit_status=0, reported=False), text


def test_the_list_of_other_tests_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rt, "OTHERS_SHOWN", 3)
    others = {f"tests/test_page.py::test_device_{n}": (rt.SKIPPED, "only on the device") for n in range(10)}
    text = said(rt.judge((ONE,), ran({ONE: rt.PASSED, **others})))
    assert text.count("only on the device") == 3 and "... and 7 more (pytest's -rs summary lists every one)" in text
    assert "(shown, not judged): 10" in text and text.endswith("PASS: the 1 required test executed and passed")


def report(when: str, outcome: str, **more: object) -> SimpleNamespace:
    """A pytest test report, as far as the recorder reads one."""
    return SimpleNamespace(**{"nodeid": ONE, "when": when, "outcome": outcome, "passed": outcome == "passed",
                              "failed": outcome == "failed", "skipped": outcome == "skipped", "longrepr": None, **more})


@pytest.mark.parametrize("reports, state, reason", [
    ([report("setup", "passed"), report("call", "passed"), report("teardown", "passed")], rt.PASSED, ""),
    # the browser fixture skips in the test's set-up: the call never happens, and the tear-down still passes
    ([report("setup", "skipped", longrepr=("browser_harness.py", 285, f"Skipped: {NO_BROWSER}")),
      report("teardown", "passed")], rt.SKIPPED, NO_BROWSER),
    ([report("setup", "passed"), report("call", "passed"),
      report("teardown", "failed", longrepr="OSError: the launcher did not end")], rt.FAILED,
     "teardown: OSError: the launcher did not end"),
    ([report("setup", "failed", longrepr="E   RuntimeError: no terminal")], rt.FAILED,
     "setup: RuntimeError: no terminal"),
    ([report("setup", "passed"), report("call", "skipped", wasxfail="flaky on this image"),
      report("teardown", "passed")], rt.XFAILED, "marked as an expected failure (flaky on this image)"),
    ([report("setup", "passed"), report("call", "passed", wasxfail=""), report("teardown", "passed")],
     rt.XPASSED, "marked as an expected failure"),
    ([report("setup", "passed")], None, None),  # interrupted before its call: no result at all
])
def test_the_recorder_keeps_for_each_test_the_report_that_says_most(reports: list, state: str | None,
                                                                    reason: str | None) -> None:
    recorder = rt.Recorder()
    for one in reports:
        recorder.pytest_runtest_logreport(one)
    assert recorder.outcomes.get(ONE) == (None if state is None else rt.Outcome(state, reason))


def test_a_reason_is_one_bounded_line() -> None:
    long = report("call", "failed", longrepr="AssertionError: " + "x" * 5000 + "\nsecond line")
    noted = rt.outcome_of(long)
    assert noted.state == rt.FAILED and "second" not in noted.reason
    assert len(noted.reason) == len("call: ") + rt.REASON_CHARS


def test_a_list_names_at_least_one_test_each_once_by_its_file_and_name(tmp_path: Path) -> None:
    listed = tmp_path / "required.txt"
    listed.write_text(f"# the browser job's tests\n\n{ONE}\n  {TWO}  # the second\n")
    assert rt.read_required(listed) == (ONE, TWO)
    for text, problem in (("# nothing\n", "names no test"),
                          (f"{ONE}\n{ONE}\n", "names a test twice"),
                          ("tests/test_page.py\n", "is not a test's ID"),
                          ("tests/test_page.txt::test_one\n", "is not a test's ID"),
                          ("tests/test_page.py::\n", "is not a test's ID")):
        listed.write_text(text)
        with pytest.raises(rt.ListError, match=problem):
            rt.read_required(listed)
    with pytest.raises(rt.ListError, match="cannot be read"):
        rt.read_required(tmp_path / "absent.txt")


def test_a_list_that_is_not_utf8_text_is_refused_like_any_list_that_cannot_be_read(tmp_path: Path) -> None:
    listed = tmp_path / "required.txt"
    listed.write_bytes(ONE.encode() + b"  # caf\xe9\n")  # Latin-1, saved by an editor with another encoding
    with pytest.raises(rt.ListError, match=r"cannot be read \(UnicodeDecodeError\)"):
        rt.read_required(listed)


def test_a_list_saved_with_a_byte_order_mark_is_the_same_list(tmp_path: Path) -> None:
    """Some editors put U+FEFF at the start of a UTF-8 file. It is no part of the first line's comment or test ID."""
    listed = tmp_path / "required.txt"
    for first in ("# the browser job's tests\n", ""):
        listed.write_bytes(b"\xef\xbb\xbf" + f"{first}{ONE}\n".encode())
        assert rt.read_required(listed) == (ONE,)


def test_a_test_that_ran_under_another_spelling_of_its_id_is_red_and_the_line_names_the_id_it_has() -> None:
    """The list says ./tests/..., or the command was run from a subfolder: pytest's ID for the test is another, so
    the listed one is not found. Still red; but the test was neither renamed nor removed, and the line says so."""
    verdict = rt.judge((f"./{ONE}",), ran({ONE: rt.PASSED, TWO: rt.PASSED}))
    assert not verdict.ok and verdict.exit_status == 1
    assert (f"NOT COLLECTED  ./{ONE}: no test has this ID in this run; pytest's ID for a test of this name "
            f"is {ONE} (the list takes IDs as pytest prints them)") in said(verdict)
    assert "renamed" not in said(verdict)
    # a test of that name in another file is not this test: nothing is suggested
    other_file = rt.judge((ONE,), ran({"tests/test_other_page.py::test_one": rt.PASSED}))
    assert f"NOT COLLECTED  {ONE}: pytest collected no test of this name" in said(other_file)


# ---------------------------------------------------------------- the command, on a synthetic test tree

PAGE_TESTS = '''
import os
import signal
import time

import pytest


def test_the_page_opens():
    if os.environ.get("NO_BROWSER"):
        pytest.skip("no browser found")
    if os.environ.get("ENDS_THE_PROCESS"):  # code under test that ends the process it runs in, with status 0
        os._exit(0)
    if os.environ.get("KILLS_THE_PROCESS"):
        os.kill(os.getpid(), signal.SIGKILL)
    if os.environ.get("STARTED"):  # a long test: it says that it started, then waits for a Ctrl-C
        open(os.environ["STARTED"], "w").close()
        time.sleep(120)
    assert not os.environ.get("BROKEN"), "the page did not open"


def test_only_on_the_device():
    pytest.skip("needs the device's own files")
'''
HARNESS_TESTS = '''
import os

import browser_harness
import pytest
from browser_harness import headless_browser

if os.environ.get("NO_SNAP_CHROMIUM"):  # the one fixed path the harness looks at (the Chromium snap's own binary)
    browser_harness.SNAP_CHROMIUM = os.environ["NO_SNAP_CHROMIUM"]
if os.environ.get("NO_WAITID"):  # a Python whose os module has no waitid, as on macOS before Python 3.13
    vars(os).pop("waitid", None)


@pytest.fixture(scope="module")
def browser():  # as the packaged dashboard journey gets its browser
    with headless_browser() as connection:
        yield connection


def test_a_page_in_the_harness_browser(browser):
    browser.page()
'''
PAGE = "tests/test_page.py::test_the_page_opens"
DEVICE = "tests/test_page.py::test_only_on_the_device"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A project of its own: its configuration (the test helpers' folder on the path, as this repository has it)
    and one test file."""
    # (quoted: pytest splits this value as a shell would, and a checkout may lie on a path with spaces; beta.2 fix15:
    # from the second drive, "Internal Part B", the helpers were not found and three tests failed)
    (tmp_path / "pytest.ini").write_text(f"[pytest]\npythonpath = {shlex.quote(str(SUPPORT))}\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_page.py").write_text(PAGE_TESTS)
    return tmp_path


def child_environment(**changes: str) -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")}
    return {**kept, **changes}


def command(tree: Path, required: str, *options: str, listed: Path | None = None,
            **environment: str) -> subprocess.CompletedProcess[str]:
    """The command as the job runs it, from ``tree``, with ``required`` as the text of its list."""
    listed = listed or tree / "required.txt"
    listed.write_text(required)
    return subprocess.run([sys.executable, str(SCRIPT), str(listed), "-p", "no:cacheprovider", *options], cwd=tree,
                          env=child_environment(**environment), capture_output=True, text=True, timeout=300)


def plain_pytest(tree: Path, *arguments: str, **environment: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *arguments], cwd=tree,
                          env=child_environment(**environment), capture_output=True, text=True, timeout=300)


def test_the_command_exits_zero_when_the_required_test_ran_and_reports_the_other_skip(tree: Path) -> None:
    done = command(tree, f"{PAGE}\n")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"  PASSED         {PAGE}\n" in done.stdout
    assert f"  SKIPPED        {DEVICE}: needs the device's own files\n" in done.stdout  # shown, not judged
    assert done.stdout.rstrip().endswith("required-tests: PASS: the 1 required test executed and passed")


def test_the_command_is_red_when_the_required_test_is_skipped_where_plain_pytest_stays_green(tree: Path) -> None:
    plain = plain_pytest(tree, "tests/test_page.py", NO_BROWSER="1")
    assert plain.returncode == 0 and "2 skipped" in plain.stdout  # the defect: nothing ran, and the status is 0
    done = command(tree, f"{PAGE}\n", NO_BROWSER="1")
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  SKIPPED        {PAGE}: no browser found\n" in done.stdout
    assert done.stdout.rstrip().endswith("required-tests: FAIL: the 1 required test did not execute and pass")


def test_the_command_is_red_when_the_required_test_fails(tree: Path) -> None:
    done = command(tree, f"{PAGE}\n", BROKEN="1")
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  FAILED         {PAGE}: call: AssertionError: the page did not open" in done.stdout


@pytest.mark.parametrize("options", [("--deselect", PAGE), ("-k", "only_on_the_device")])
def test_the_command_is_red_when_the_required_test_is_deselected(tree: Path, options: tuple[str, ...]) -> None:
    plain = plain_pytest(tree, "tests/test_page.py", *options)
    assert plain.returncode == 0 and "1 deselected" in plain.stdout  # the other test was still there to "run"
    done = command(tree, f"{PAGE}\n", *options)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  DESELECTED     {PAGE}: deselected by an option of this run" in done.stdout


def test_the_command_is_red_when_the_required_test_was_renamed_or_its_file_is_gone(tree: Path) -> None:
    renamed = command(tree, "tests/test_page.py::test_the_page_opened\n")
    assert renamed.returncode == 1, renamed.stdout + renamed.stderr
    assert ("  NOT COLLECTED  tests/test_page.py::test_the_page_opened: pytest collected no test of this name"
            in renamed.stdout)
    gone = command(tree, f"{PAGE}\ntests/test_gone.py::test_the_page_opens\n")
    assert gone.returncode == 1, gone.stdout + gone.stderr
    assert f"  PASSED         {PAGE}\n" in gone.stdout  # the file that is there still ran
    assert "  NOT COLLECTED  tests/test_gone.py::test_the_page_opens: its file is not here" in gone.stdout
    assert "required tests: 2 named, 1 executed and passed" in gone.stdout


def test_the_command_is_red_when_the_required_tests_file_cannot_be_collected(tree: Path) -> None:
    (tree / "tests/test_page.py").write_text("import a_module_that_is_not_installed\n" + PAGE_TESTS)
    broken = command(tree, f"{PAGE}\n")
    assert broken.returncode == 1, broken.stdout + broken.stderr
    assert f"  NOT COLLECTED  {PAGE}: collection error:" in broken.stdout
    assert "a_module_that_is_not_installed" in broken.stdout
    (tree / "tests/test_page.py").write_text(
        "import pytest\npytest.skip('this platform has no terminal', allow_module_level=True)\n" + PAGE_TESTS)
    skipped = command(tree, f"{PAGE}\n")
    assert skipped.returncode == 1, skipped.stdout + skipped.stderr
    assert f"  NOT COLLECTED  {PAGE}: skipped at collection: this platform has no terminal" in skipped.stdout


@pytest.mark.parametrize("option", ["--collect-only", "--setup-plan", "--setup-only"])
def test_the_command_is_red_when_the_run_does_not_call_the_test(tree: Path, option: str) -> None:
    """A run that only collects, or only plans or performs the set-up: the test's own code was never called."""
    done = command(tree, f"{PAGE}\n", option)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  NOT RUN        {PAGE}: collected, and pytest reported no result for it" in done.stdout


def test_the_command_is_red_when_the_list_spells_the_tests_id_another_way(tree: Path) -> None:
    done = command(tree, f"./{PAGE}\n")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "1 passed, 1 skipped" in done.stdout  # the test itself ran and passed, under pytest's ID for it
    assert (f"  NOT COLLECTED  ./{PAGE}: no test has this ID in this run; pytest's ID for a test of this name "
            f"is {PAGE} (the list takes IDs as pytest prints them)\n") in done.stdout


def test_the_command_is_red_when_pytest_refuses_an_option_and_says_that_no_run_started(tree: Path) -> None:
    done = command(tree, f"{PAGE}\n", "--no-such-option")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "unrecognized arguments: --no-such-option" in done.stderr  # pytest's own message
    assert (f"  NOT COLLECTED  {PAGE}: pytest started no run: it refused its options or arguments (pytest's exit "
            "status: 4; its own message says more)\n") in done.stdout
    assert "renamed" not in done.stdout


ENDED = "pytest's process ended before it reported what ran ({}); its own output above says more"


@pytest.mark.parametrize("where", ["a test", "a conftest"])
def test_the_command_is_red_when_pytests_process_ends_with_status_zero_before_it_reports(tree: Path,
                                                                                         where: str) -> None:
    """A test, or the code it calls, that ends the process with os._exit(0); a conftest that raises SystemExit(0)
    while pytest loads it. pytest's process ends with status 0 and reports nothing, and plain pytest is "green". The
    command's status is its own judgement, never that process's: red, and the line says what happened."""
    if where == "a conftest":
        (tree / "conftest.py").write_text("raise SystemExit(0)\n")
        environment = {}
    else:
        environment = {"ENDS_THE_PROCESS": "1"}
    plain = plain_pytest(tree, "tests/test_page.py", **environment)
    assert plain.returncode == 0 and "passed" not in plain.stdout  # the defect, in plain pytest: nothing ran, status 0
    done = command(tree, f"{PAGE}\n", **environment)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  NOT RUN        {PAGE}: {ENDED.format('exit status 0')}\n" in done.stdout
    assert done.stdout.rstrip().endswith("required-tests: FAIL: the 1 required test did not execute and pass")


def test_the_command_is_red_and_names_the_signal_when_pytests_process_is_killed(tree: Path) -> None:
    """The command's own process outlives pytest's, so the verdict is still given, and it names the signal."""
    done = command(tree, f"{PAGE}\n", KILLS_THE_PROCESS="1")
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  NOT RUN        {PAGE}: {ENDED.format('signal 9, SIGKILL')}\n" in done.stdout


def test_a_ctrl_c_during_a_local_replay_ends_pytests_run_and_the_command_still_gives_its_verdict(tree: Path) -> None:
    """The terminal's Ctrl-C reaches both processes (one process group). pytest ends its run as it does on a
    Ctrl-C and writes its record; the command waits for that, and judges it: red, with the line, not a traceback."""
    started = tree / "started"
    (tree / "required.txt").write_text(f"{PAGE}\n")
    with subprocess.Popen([sys.executable, str(SCRIPT), str(tree / "required.txt"), "-p", "no:cacheprovider"],
                          cwd=tree, env=child_environment(STARTED=str(started)), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, start_new_session=True) as replay:
        try:
            deadline = time.monotonic() + 60.0
            while not started.exists() and replay.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            assert started.exists(), "the long test did not start"
            os.killpg(replay.pid, signal.SIGINT)
            out, err = replay.communicate(timeout=60)
        finally:
            if replay.poll() is None:
                os.killpg(replay.pid, signal.SIGKILL)
    assert replay.returncode == 1, out + err
    assert "KeyboardInterrupt" in out and "Traceback" not in err  # pytest's own account of the interruption
    assert f"  NOT RUN        {PAGE}: collected, and pytest reported no result for it\n" in out
    assert out.rstrip().endswith("required-tests: FAIL: the 1 required test did not execute and pass")


def test_a_list_that_names_nothing_stops_the_command_before_pytest(tree: Path) -> None:
    done = command(tree, "# every line was removed\n")
    assert done.returncode == 2 and "names no test" in done.stderr and "test session starts" not in done.stdout
    usage = subprocess.run([sys.executable, str(SCRIPT)], cwd=tree, env=child_environment(), capture_output=True,
                           text=True)
    assert usage.returncode == 2 and "usage: required_tests.py LIST [pytest options...]" in usage.stderr


def test_a_list_that_is_not_text_stops_the_command_with_the_lists_status_and_no_traceback(tree: Path) -> None:
    listed = tree / "required.txt"
    listed.write_bytes(PAGE.encode() + b"  # caf\xe9\n")
    done = subprocess.run([sys.executable, str(SCRIPT), str(listed)], cwd=tree, env=child_environment(),
                          capture_output=True, text=True)
    assert done.returncode == 2, done.stdout + done.stderr  # 1 would say that a test did not pass
    assert "cannot be read (UnicodeDecodeError)" in done.stderr and "Traceback" not in done.stderr
    assert "test session starts" not in done.stdout


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_asking_for_help_is_not_a_pass(tree: Path, flag: str) -> None:
    """Status 0 says one thing only: the listed tests executed and passed. The help text runs nothing."""
    done = subprocess.run([sys.executable, str(SCRIPT), flag], cwd=tree, env=child_environment(), capture_output=True,
                          text=True)
    assert done.returncode == 2, done.stderr
    assert "python tests/support/required_tests.py LIST [pytest options...]" in done.stdout
    assert "test session starts" not in done.stdout


HARNESS_PAGE = "tests/test_harness_page.py::test_a_page_in_the_harness_browser"
NO_WAITID = "needs os.posix_spawn and os.waitid"  # the harness's own reason


def test_a_browser_that_does_not_start_is_a_skip_in_the_harness_and_red_in_the_command(tree: Path) -> None:
    """The test harness's own behaviour, without any browser: SENTINEL_TEST_BROWSER names a file that is not there,
    the harness skips, as it does where the browser it finds does not start, and the required test's skip is red."""
    (tree / "tests/test_harness_page.py").write_text(HARNESS_TESTS)
    missing = str(tree / "no-browser-here")
    plain = plain_pytest(tree, "tests/test_harness_page.py", SENTINEL_TEST_BROWSER=missing)
    assert plain.returncode == 0 and "1 skipped" in plain.stdout, plain.stdout + plain.stderr
    done = command(tree, f"{HARNESS_PAGE}\n", SENTINEL_TEST_BROWSER=missing)
    assert done.returncode == 1, done.stdout + done.stderr
    # where Python's os module has no waitid (macOS before Python 3.13) the harness skips before it starts a browser
    reason = "the browser did not start (FileNotFoundError)" if hasattr(os, "waitid") else NO_WAITID
    assert f"  SKIPPED        {HARNESS_PAGE}: {reason}\n" in done.stdout


def test_a_machine_without_a_browser_is_a_skip_in_the_harness_and_red_in_the_command(tree: Path) -> None:
    """What a CI image without a browser gives: none is named, none is on the PATH, and the snap's binary is not
    there. The harness finds no browser and skips; plain pytest is green on that, the command is red."""
    (tree / "tests/test_harness_page.py").write_text(HARNESS_TESTS)
    nowhere = {"SENTINEL_TEST_BROWSER": "", "PATH": str(tree / "no-programs"),
               "NO_SNAP_CHROMIUM": str(tree / "no-snap")}
    plain = plain_pytest(tree, "tests/test_harness_page.py", **nowhere)
    assert plain.returncode == 0 and "1 skipped" in plain.stdout, plain.stdout + plain.stderr
    done = command(tree, f"{HARNESS_PAGE}\n", **nowhere)
    assert done.returncode == 1, done.stdout + done.stderr
    assert (f"  SKIPPED        {HARNESS_PAGE}: no Chromium-family browser found (set SENTINEL_TEST_BROWSER)\n"
            in done.stdout)


def test_a_python_the_harness_cannot_drive_a_browser_with_is_a_skip_in_the_harness_and_red_in_the_command(
        tree: Path) -> None:
    """A condition of the platform, not of the browser: where Python's os module has no waitid (macOS before Python
    3.13) the harness skips whatever browser the machine has. For a required test that skip is no pass either."""
    (tree / "tests/test_harness_page.py").write_text(HARNESS_TESTS)
    there = {"SENTINEL_TEST_BROWSER": str(tree / "no-browser-here"), "NO_WAITID": "1"}
    plain = plain_pytest(tree, "tests/test_harness_page.py", **there)
    assert plain.returncode == 0 and "1 skipped" in plain.stdout, plain.stdout + plain.stderr
    done = command(tree, f"{HARNESS_PAGE}\n", **there)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"  SKIPPED        {HARNESS_PAGE}: {NO_WAITID}\n" in done.stdout


# ---------------------------------------------------------------- the repository's list and workflow

def test_the_command_runs_under_this_repositorys_own_pytest_configuration(tmp_path: Path) -> None:
    """From the repository's root, as the job runs it (import mode, strict options, warnings as errors, the helpers'
    folders on the path), on a small test that needs no browser: node IDs are the ones pytest prints from there."""
    clock = "tests/unit/test_clock.py::test_monotonic_time_cannot_run_backwards"
    source = os.pathsep.join(filter(None, (str(REPO / "src"), os.environ.get("PYTHONPATH"))))
    done = command(REPO, f"{clock}\n", listed=tmp_path / "required.txt", PYTHONPATH=source)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"  PASSED         {clock}\n" in done.stdout
    renamed = command(REPO, f"{clock}_at_all\n", listed=tmp_path / "required.txt", PYTHONPATH=source)
    assert renamed.returncode == 1 and f"  NOT COLLECTED  {clock}_at_all: pytest collected no test" in renamed.stdout


def test_the_browser_jobs_list_names_tests_that_exist_and_the_packaged_dashboard_journey_among_them() -> None:
    """Read from the source, without importing or running a listed test: this holds on every platform, with or
    without a browser, so a listed test that is renamed without its line fails the whole suite at once."""
    required = rt.read_required(REPO / BROWSER_LIST)
    assert JOURNEY in required
    for test in required:
        path, _, name = test.partition("::")
        module = ast.parse((REPO / path).read_text(encoding="utf-8"))
        functions = {node.name for node in module.body if isinstance(node, ast.FunctionDef)}
        assert name.partition("[")[0] in functions, test


def test_the_workflows_browser_job_installs_its_browser_prints_its_version_and_runs_the_required_command() -> None:
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["browser-journey"]
    runs = [step.get("run", "") for step in job["steps"]]
    install = next(index for index, run in enumerate(runs) if "SENTINEL_TEST_BROWSER=" in run)
    required = next(index for index, run in enumerate(runs) if run.strip() == JOB_COMMAND)
    assert install < required  # the browser is this job's own, set up before the tests
    assert "google-chrome-stable" in runs[install] and '"$browser" --version' in runs[install]
    assert '>> "$GITHUB_ENV"' in runs[install]  # the tests use the browser this job installed, by its path
    # nothing lets the job pass without the step: no condition, no tolerated failure
    assert "if" not in job and "continue-on-error" not in job
    assert not any("if" in step or "continue-on-error" in step for step in job["steps"])


def test_the_portable_job_still_runs_the_whole_suite_and_requires_no_browser() -> None:
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["portable"]
    runs = [step.get("run", "") for step in job["steps"]]
    assert "python -m pytest" in runs and job["strategy"]["matrix"]["python-version"] == ["3.10", "3.12"]
    assert not any("required_tests" in run or "SENTINEL_TEST_BROWSER" in run or "chrome" in run.lower() for run in runs)
