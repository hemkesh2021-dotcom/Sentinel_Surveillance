#!/usr/bin/env python3
"""Run pytest and require that the tests a list names executed and passed (pytest and the standard library only).

    python tests/support/required_tests.py LIST [pytest options...]

Why. pytest's exit status is 0 when a test was skipped, and when a test was deselected, renamed or never collected
while others ran. The browser tests skip, with the reason, where no browser is found or it does not start
(tests/support/browser_harness.py): right for a developer's machine, and kept as it is. But a CI job that runs them
on such a machine is green although nothing ran in a browser. This command is for the job whose purpose is that
certain tests run: CI's browser job runs it with tests/support/required_browser_tests.txt, and the same command
from the repository's root replays that job locally.

LIST is a text file (UTF-8): one pytest node ID per line (``tests/unit/test_x.py::test_name``), written as pytest
prints it from the project's root, which is where the command is run; ``#`` starts a comment. An ID without
``[...]`` covers every case of a parametrized test. The IDs are explicit, one test each, and never a whole file: a
listed test that is renamed or removed is then missed, where "every test of this file" would shrink in silence.
pytest runs with the project's own configuration on the files those IDs name (each file whole), with any options
given after LIST, and each test's outcome is noted as pytest reports it. It runs in a child process of its own (this
script's internal form, ``--pytest-child RECORD``), which writes that record when pytest returns; this process
judges the record. So a test or a conftest that ends the process (``os._exit(0)``, ``SystemExit`` while pytest
loads it) or a signal ends pytest's process and not the judgement: no record, nothing is known to have run, and
that process's exit status, 0 or not, is no result.

The exit status is
  0  only when every listed test executed and passed and pytest's own status was 0. Nothing else gives 0;
  1  when a listed test was skipped (for any reason), failed (in its set-up, call or tear-down), was an expected
     failure, was deselected, was not collected (renamed, removed, its file missing or not importable, or pytest
     refused an option and started no run) or was collected and never called; when pytest's process ended before it
     reported what ran; and when anything else in the run made pytest's own status non-zero;
  2  when the list cannot be used (unreadable, not text, a line that is not a test's ID, a test named twice, or no
     test at all: an empty list would pass without running anything), and for -h, which prints this text. pytest
     is not started.

Tests of the same files that are not listed are not judged. One that is skipped for a condition of the platform is
shown with its reason, as pytest shows it, and fails nothing: only the listed tests are required here.

A pass says that the listed tests ran and passed in this run, on this machine, with the browser it has. It
says nothing about another machine or about any test that is not listed.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

PASSED, FAILED, SKIPPED, XFAILED, XPASSED = "PASSED", "FAILED", "SKIPPED", "XFAILED", "XPASSED"
NOT_RUN, DESELECTED, NOT_COLLECTED = "NOT RUN", "DESELECTED", "NOT COLLECTED"
# A test has up to three reports (set-up, call, tear-down), and the one that says most decides: a failure anywhere
# is a failure, a skip in the set-up is a skip, and a passed call is a pass only when nothing else was reported.
WEIGHT = {PASSED: 1, XPASSED: 2, XFAILED: 3, SKIPPED: 4, FAILED: 5}
REASON_CHARS = 300  # a reason is one line, at most this long
OTHERS_SHOWN = 50  # tests that are not required and did not pass: at most this many are listed
EXIT_PASS, EXIT_FAIL, EXIT_LIST = 0, 1, 2
USAGE = "usage: required_tests.py LIST [pytest options...]"
# The internal form that runs pytest (python required_tests.py --pytest-child RECORD [pytest arguments...]). An
# argument, not an environment variable, so that no test that starts this command again inherits it.
CHILD = "--pytest-child"
COMMENT = re.compile(r"(^|\s)#.*$")
ABSENT = "its file is not here (paths in the list are relative to the directory the command is run from)"
# pytest's own exit statuses for a run that ended before it collected one test: then no listed test is there, and
# the reason is the run's, not a name that changed.
NO_RUN = {2: "pytest was interrupted before it collected a test",
          3: "pytest stopped on an internal error before it collected a test",
          4: "pytest started no run: it refused its options or arguments"}


class ListError(ValueError):
    """The list of required tests cannot be used."""


@dataclass(frozen=True)
class Outcome:
    state: str
    reason: str = ""


@dataclass(frozen=True)
class Run:
    """What one pytest run did, by node ID: a state and one line of reason per test, and nothing else of the run.

    ``collection`` holds the files that could not give their tests, each with the reason (not there, an error on
    import, a skip of the whole module). ``exit_status`` is that of pytest's process (negative: the signal that
    ended it); None: pytest was not started. ``reported`` is False when that process ended without its record.
    """

    outcomes: dict[str, Outcome] = field(default_factory=dict)
    collected: tuple[str, ...] = ()
    deselected: frozenset[str] = frozenset()
    collection: tuple[tuple[str, str], ...] = ()
    exit_status: int | None = 0
    reported: bool = True


@dataclass(frozen=True)
class Verdict:
    ok: bool
    lines: tuple[str, ...]

    @property
    def exit_status(self) -> int:
        return EXIT_PASS if self.ok else EXIT_FAIL


def read_required(path: Path) -> tuple[str, ...]:
    """The test IDs a list names, in its order. A list that names nothing, or the same test twice, is refused.

    A byte-order mark at the file's start, which some editors write, is no part of its first line.
    """
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as problem:
        raise ListError(f"the list {path} cannot be read ({type(problem).__name__})") from None
    tests: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        test = COMMENT.sub("", line).strip()
        if not test:
            continue
        file, separator, name = test.partition("::")
        if not (separator and file.endswith(".py") and name):
            raise ListError(f"{path}, line {number}: {test!r} is not a test's ID (path/to/test_file.py::test_name)")
        if test in tests:
            raise ListError(f"{path}, line {number}: the list names a test twice: {test}")
        tests.append(test)
    if not tests:
        raise ListError(f"the list {path} names no test: nothing would be required")
    return tuple(tests)


def one_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return (lines[0] if lines else "")[:REASON_CHARS]


def reason(report: Any) -> str:
    """Why pytest reports this, in one bounded line: the skip's reason, or the error's own message."""
    longrepr = report.longrepr
    if isinstance(longrepr, tuple) and len(longrepr) == 3:  # a skip: (file, line, "Skipped: <reason>")
        return one_line(str(longrepr[2]).removeprefix("Skipped: "))
    crash = getattr(longrepr, "reprcrash", None)
    if crash is not None:
        return one_line(str(crash.message))
    text = str(longrepr)
    raised = [line[1:] for line in text.splitlines() if line.startswith("E ")]  # a collection error's own lines
    return one_line(raised[-1] if raised else text)


def expected_failure(report: Any) -> str:
    return one_line(f"marked as an expected failure ({report.wasxfail})" if report.wasxfail
                    else "marked as an expected failure")


def outcome_of(report: Any) -> Outcome | None:
    """What one report of a test (its set-up, call or tear-down) says; None for a set-up or tear-down that passed."""
    marked = hasattr(report, "wasxfail")
    if report.failed:
        return Outcome(FAILED, f"{report.when}: {reason(report)}")
    if report.skipped:
        return Outcome(XFAILED, expected_failure(report)) if marked else Outcome(SKIPPED, reason(report))
    if report.when == "call":
        return Outcome(XPASSED, expected_failure(report)) if marked else Outcome(PASSED)
    return None


class Recorder:
    """A pytest plugin for one run: each test's outcome, what was deselected, which files gave no tests and why.

    It keeps one short record per test of the run and no report, traceback or captured output.
    """

    def __init__(self) -> None:
        self.outcomes: dict[str, Outcome] = {}
        self.collected: tuple[str, ...] = ()
        self.deselected: set[str] = set()
        self.collection: list[tuple[str, str]] = []

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.collection.append((report.nodeid, f"collection error: {reason(report)}"))
        elif report.skipped:
            self.collection.append((report.nodeid, f"skipped at collection: {reason(report)}"))

    def pytest_deselected(self, items: Sequence[Any]) -> None:
        self.deselected.update(item.nodeid for item in items)

    def pytest_collection_finish(self, session: Any) -> None:
        self.collected = tuple(item.nodeid for item in session.items)

    def pytest_runtest_logreport(self, report: Any) -> None:
        noted, earlier = outcome_of(report), self.outcomes.get(report.nodeid)
        if noted is not None and (earlier is None or WEIGHT[noted.state] > WEIGHT[earlier.state]):
            self.outcomes[report.nodeid] = noted


def write_record(record: Path, recorder: Recorder) -> None:
    """What the recorder noted, as one JSON document, in place at once (written beside it, then renamed)."""
    part = record.with_name(record.name + ".part")
    part.write_text(json.dumps({
        "outcomes": {test: [noted.state, noted.reason] for test, noted in recorder.outcomes.items()},
        "collected": list(recorder.collected), "deselected": sorted(recorder.deselected),
        "collection": [list(entry) for entry in recorder.collection]}), encoding="utf-8")
    os.replace(part, record)


def read_record(record: Path, status: int) -> Run:
    """The run that pytest's process (ended with ``status``) recorded; one that left no record, or not one that this
    script writes, reported nothing."""
    try:
        noted = json.loads(record.read_text(encoding="utf-8"))
        return Run(outcomes={str(test): Outcome(*map(str, value)) for test, value in noted["outcomes"].items()},
                   collected=tuple(map(str, noted["collected"])), deselected=frozenset(map(str, noted["deselected"])),
                   collection=tuple((str(node), str(why)) for node, why in noted["collection"]), exit_status=status)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return Run(exit_status=status, reported=False)


def run_pytest(arguments: Sequence[str]) -> Run:
    """pytest in a child process (this script's internal form), on this terminal's output; its record read back.

    A Ctrl-C reaches both processes (one process group): pytest ends its run as it does on one, reports and writes
    its record, and this process waits for that, then judges it. A second Ctrl-C stops the wait.
    """
    with tempfile.TemporaryDirectory(prefix="required-tests-") as folder:
        record = Path(folder) / "record.json"
        with subprocess.Popen([sys.executable, str(Path(__file__).resolve()), CHILD, str(record), *arguments]) as child:
            try:
                status = child.wait()
            except KeyboardInterrupt:
                status = child.wait()
        return read_record(record, status)


def pytest_child(record: Path, arguments: Sequence[str]) -> int:
    """The child's part: pytest in this process with the recorder, and the record written only when pytest returns.
    Its exit status is pytest's own."""
    recorder = Recorder()
    status = int(pytest.main(list(arguments), plugins=[recorder]))
    write_record(record, recorder)
    return status


def ended(status: int) -> str:
    if status < 0:
        try:
            return f"signal {-status}, {signal.Signals(-status).name}"
        except ValueError:
            return f"signal {-status}"
    return f"exit status {status}"


def state_of(test: str, run: Run) -> Outcome:
    if test in run.deselected:
        return Outcome(DESELECTED, "deselected by an option of this run (-k, -m or --deselect)")
    return run.outcomes.get(test) or Outcome(NOT_RUN, "collected, and pytest reported no result for it")


def name_of(node: str) -> tuple[str, str]:
    """(the file's own name, the test's name without a case) of a node ID."""
    file, _, name = node.partition("::")
    return file.rpartition("/")[2], name.partition("[")[0]


def not_collected(test: str, run: Run, known: Sequence[str] = ()) -> Outcome:
    """Why ``test`` is not among the run's tests: its file gave none, or pytest's process reported nothing, or the run
    ended before it collected any test, or the run knows the test by another ID (the list says ./tests/..., or the
    command was run from another directory), or no test has that name."""
    file = test.partition("::")[0]
    for node, why in run.collection:
        if node == file:
            return Outcome(NOT_COLLECTED, why)
    if not run.reported:
        return Outcome(NOT_RUN, f"pytest's process ended before it reported what ran ({ended(run.exit_status or 0)}); "
                                "its own output above says more")
    if not known and run.exit_status in NO_RUN:
        return Outcome(NOT_COLLECTED, f"{NO_RUN[run.exit_status]} (pytest's exit status: {run.exit_status}; its own "
                                      "message says more)")
    for node in known:
        if name_of(node) == name_of(test):
            return Outcome(NOT_COLLECTED, f"no test has this ID in this run; pytest's ID for a test of this name is "
                                          f"{node.partition('[')[0]} (the list takes IDs as pytest prints them)")
    return Outcome(NOT_COLLECTED, "pytest collected no test of this name (renamed, removed, or not in a file that ran)")


def shown(test: str, outcome: Outcome) -> str:
    return f"  {outcome.state:<14} {test}" + (f": {outcome.reason}" if outcome.reason else "")


def judge(required: Sequence[str], run: Run) -> Verdict:
    """Whether every required test executed and passed in ``run``, with the lines that say so.

    Each required test is shown with its state, and so is every case of a parametrized one. Tests that are not
    required are never judged; those that did not pass are listed with their reasons (at most OTHERS_SHOWN).
    """
    known = list(dict.fromkeys((*run.collected, *run.outcomes, *run.deselected)))
    judged: set[str] = set()
    rows: list[str] = []
    passed = 0
    for test in required:
        cases = [node for node in known if node == test or node.startswith(f"{test}[")]
        judged.update(cases)
        found = [(node, state_of(node, run)) for node in cases] or [(test, not_collected(test, run, known))]
        passed += all(outcome.state == PASSED for _, outcome in found)
        rows += [shown(node, outcome) for node, outcome in found]
    lines = [f"required tests: {len(required)} named, {passed} executed and passed", *rows]

    others = [(node, run.outcomes[node]) for node in known
              if node not in judged and node in run.outcomes and run.outcomes[node].state != PASSED]
    if others:
        lines.append("tests of this run that are not required and did not run to a pass (shown, not judged): "
                     f"{len(others)}")
        lines += [shown(node, outcome) for node, outcome in others[:OTHERS_SHOWN]]
        if len(others) > OTHERS_SHOWN:
            lines.append(f"  ... and {len(others) - OTHERS_SHOWN} more (pytest's -rs summary lists every one)")

    every = f"the {len(required)} required test" if len(required) == 1 else f"all {len(required)} required tests"
    missed = len(required) - passed
    if missed:
        some = every if len(required) == 1 else f"{missed} of {len(required)} required tests"
        return Verdict(False, (*lines, f"required-tests: FAIL: {some} did not execute and pass"))
    if run.exit_status is not None and run.exit_status < 0:
        return Verdict(False, (*lines, f"required-tests: FAIL: {every} executed and passed, but pytest's process "
                                       f"then ended by {ended(run.exit_status)}"))
    if run.exit_status != 0:
        return Verdict(False, (*lines, f"required-tests: FAIL: {every} executed and passed, but pytest's own exit "
                                       f"status was {run.exit_status} (another test of this run failed, or pytest "
                                       "stopped)"))
    return Verdict(True, (*lines, f"required-tests: PASS: {every} executed and passed"))


def main(argv: Sequence[str]) -> int:
    if len(argv) >= 2 and argv[0] == CHILD:
        return pytest_child(Path(argv[1]), argv[2:])
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return EXIT_LIST  # not 0: that status is kept for a run in which the listed tests executed and passed
    if not argv or argv[0].startswith("-"):
        print(USAGE, file=sys.stderr)
        return EXIT_LIST
    try:
        required = read_required(Path(argv[0]))
    except ListError as problem:
        print(f"required-tests: {problem}", file=sys.stderr)
        return EXIT_LIST
    files = list(dict.fromkeys(test.partition("::")[0] for test in required))
    here = [file for file in files if Path(file).is_file()]
    absent = tuple((file, ABSENT) for file in files if file not in here)
    print(f"required-tests: {argv[0]} names {len(required)} required test(s) in {len(files)} file(s); "
          f"pytest runs on {len(here)} of them", flush=True)
    run = run_pytest([*here, *argv[1:]]) if here else Run(exit_status=None)
    run = dataclasses.replace(run, collection=(*run.collection, *absent))
    verdict = judge(required, run)
    print("\n".join(verdict.lines), flush=True)
    return verdict.exit_status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
