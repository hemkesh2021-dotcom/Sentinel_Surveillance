"""Beta.2 fix15: the supervised trial's swap rule needs supervision that is shown, not assumed (the independent review
of 20 December 2026, findings 3, 4 and 10).

Fix14 took the trial rule when one line could be written to the operator's stream and the dashboard's notice could be
written, and let a run go on when either took the warning. A redirected stream, another terminal, a terminal that is
kept alive after its SSH session is gone, and a dashboard that nobody has open all take what is written and show it to
nobody. Here: the rule is taken only on a terminal that is the one typed on and connected; a page is let pass only
while that terminal is connected and a visible dashboard tab has acknowledged the guard's notice within
``SEEN_FRESH_S``; the warning is provisional until that tab acknowledges it within ``ACKNOWLEDGE_WITHIN_S``; and
whichever of the acknowledgement and the deadline comes first is the only thing said afterwards. Everything else is the
strict outcome: the run is stopped on the swap-counter change, with why. The strict rule itself is never touched.

Scripted backends and clocks, real pseudo-terminals for the terminal checks, synthetic files. No device is read.
"""

from __future__ import annotations

import importlib
import json
import os
import pty
import signal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from test_guard_swap_trial import QUIET, TRIAL, Telemetry  # noqa: E402  (the scripted runtime, backend and memory)

from sentinel import guard_notice  # noqa: E402

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks/runner"
PAGE_AT = 60.0  # seconds after the launch at which one page is swapped in
ONE_PAGE = ((PAGE_AT, {"pswpin": QUIET["pswpin"] + 1}),)


@pytest.fixture
def guard(monkeypatch):
    """The real guard module: nothing of supervision is stood in for (test_guard_swap_trial.py does that)."""
    monkeypatch.syspath_prepend(str(RUNNERS))
    return importlib.import_module("step5_guard")


class Dashboard:
    """The runtime and a dashboard page, as far as the guard can tell: each time it is asked, and while ``open(age)``
    says that the page is open in a visible tab (``age``: seconds after the launch), it reads the guard's notice
    and, ``delay_s`` after it first saw that state, writes the acknowledgement the runtime would write
    (``guard_notice.GuardNotice.seen``'s document)."""

    def __init__(self, out: Path, module, *, open=lambda now: True, delay_s: float = 0.0, boot: str | None = None,
                 ahead_s: float = 0.0, seq_ahead: int = 0) -> None:
        self.out, self.module, self.open, self.delay_s = out, module, open, delay_s
        self.boot, self.ahead_s, self.seq_ahead = boot, ahead_s, seq_ahead
        self.first_saw: dict[str, float] = {}
        self.written = 0

    def poll(self, now: float, age: float | None = None) -> None:
        if not self.open(-1.0 if age is None else age):
            return
        try:
            notice = json.loads((self.out / self.module.SWAP_NOTICE).read_text())
        except (OSError, ValueError):
            return
        state = notice["state"]
        if now - self.first_saw.setdefault(state, now) < self.delay_s:
            return
        document = {"schema": self.module.SEEN_SCHEMA, "boot_id": self.boot or notice["renewed"]["boot_id"],
                    "mono_s": round(now + self.ahead_s, 3), "seq": notice["renewed"]["seq"] + self.seq_ahead,
                    "state": state, "utc": "2026-12-20T00:00:00+00:00"}
        (self.out / self.module.SWAP_NOTICE_SEEN).write_text(json.dumps(document))
        self.written += 1


class Watched(Telemetry):
    """The scripted backend with a dashboard that is asked before every reading, and things that happen at a time."""

    def __init__(self, dashboard=None, at=(), **script) -> None:
        super().__init__(**script)
        self.dashboard, self.at = dashboard, sorted(at, key=lambda item: item[0])

    def sample(self):
        age = self.now - self.children[0].started if self.children else None
        while self.at and age is not None and age >= self.at[0][0]:
            self.at.pop(0)[1]()
        if self.dashboard is not None:
            self.dashboard.poll(self.now, age)
        return super().sample()


def run(guard, tmp_path, name, *, dashboard=None, at=(), terminal=lambda: None, say=None, memory=ONE_PAGE,
        duration_s=120.0, **options):
    """One guarded run under the trial rule on the scripted clock (which is also the guard's monotonic clock)."""
    out = tmp_path / name
    made = dashboard(out) if dashboard is not None else None
    backend = Watched(made, at, ready_s=5.0, stop_s=2.0, memory=memory)
    said: list[str] = []
    result = guard.supervise(["sentinel", "run"], out, backend=backend, duration_s=duration_s, stop_grace_s=30.0,
                             ready_timeout_s=60.0, require_ready="core", say=say or said.append, swap_policy=TRIAL,
                             delivery_inline=True, mono=lambda: backend.now, terminal=terminal, **options)
    return result, said, out, made


def always(guard, **more):
    return lambda out: Dashboard(out, guard, **more)


# ---------------------------------------------------------------- an allowance needs live supervision at that moment


def test_with_a_connected_terminal_and_a_visible_dashboard_one_page_is_a_warning_that_is_acknowledged(guard,
                                                                                                    tmp_path) -> None:
    """The supervised case, with nothing stood in for but the terminal's check: the page is let pass, its warning is
    provisional, the dashboard acknowledges it, and only then does a line say that the run goes on."""
    result, said, out, _ = run(guard, tmp_path, "supervised", dashboard=always(guard))
    assert result["status"] == "duration_stop" and result["guard"]["trigger"] is None
    policy = result["swap_policy"]
    (warning,) = policy["warnings"]
    assert warning["verdict"] == "acknowledged" and warning["delivered"] == {"notice": True, "operator": True}
    assert policy["not_applied"] is None and policy["supervision_at_end"] == {"live": True, "why": None}
    lines = [text for text in said if text.startswith(("Memory guard", "\aSWAP", "SWAP"))]
    assert lines[0] == guard.LINE_RULE and lines[1] == guard.LINE_LIVE
    assert lines[2].startswith("\aSWAP WARNING (supervised trial rule, PROVISIONAL): pswpin 5204 -> 5205 at 60.")
    assert "The run goes on ONLY IF the dashboard's visible tab acknowledges this warning within 6 s" in lines[2]
    assert lines[3] == guard.LINE_ACKNOWLEDGED and len(lines) == 4
    notice = json.loads((out / "swap-notice.json").read_text())
    assert (notice["state"], notice["allowance"], notice["withdrawn_why"]) == ("warned", "acknowledged", None)
    stats = policy["delivery"]["supervision"]
    assert stats["checks"] > 100 and stats["changes"] == 1 and [event["live"] for event in stats["events"]] == [True]
    assert result["guard"]["largest_gap_s"] <= 0.2  # nothing of it held a reading up


@pytest.mark.parametrize("name, dashboard, why", [
    ("never-opened", None, "dashboard_not_seen"),
    ("hidden-tab", {"open": lambda now: False}, "dashboard_not_seen"),  # a hidden tab says nothing: as closed
    ("closed-ten-seconds-before", {"open": lambda now: now < PAGE_AT - 10.0}, "dashboard_seen_too_long_ago"),
    ("another-boots-file", {"boot": "ffffffff-0000-4000-8000-000000000000"}, "dashboard_not_seen"),
    ("stamped-in-the-future", {"ahead_s": 30.0}, "dashboard_acknowledgement_not_of_this_notice"),
    ("a-number-the-guard-never-wrote", {"seq_ahead": 50}, "dashboard_acknowledgement_not_of_this_notice"),
])
def test_without_a_visible_dashboard_no_page_is_let_pass_and_the_run_is_stopped_as_under_the_strict_rule(
        guard, tmp_path, name: str, dashboard, why: str) -> None:
    """The notice file is written throughout, and proves nothing: nobody has the dashboard open (or its tab is
    hidden, or it was closed ten seconds ago, or the acknowledgement is another boot's, from the future, or of a
    notice this guard never wrote). The page that the trial rule would have let pass stops the run on the reading
    that shows it; no allowance is given, no warning is written, and the record says why."""
    made = None if dashboard is None else always(guard, **dashboard)
    result, said, out, _ = run(guard, tmp_path, name, dashboard=made)
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert PAGE_AT <= result["stop"]["requested_at_s"] < PAGE_AT + 0.21  # the first reading that shows it
    policy = result["swap_policy"]
    assert (policy["selected"], policy["warnings"]) == (TRIAL, [])
    assert policy["not_applied"] == f"supervision_not_live:{why}"
    assert policy["supervision_at_end"] == {"live": False, "why": why}
    assert not any("SWAP WARNING" in text for text in said)
    notice = json.loads((out / "swap-notice.json").read_text())
    assert notice["state"] == "watching" and notice["allowance"] is None  # it never says that a page was let pass
    assert notice["supervision"] == {"live": False, "why": why}
    page = " ".join(text for _, text in guard_notice.page_notes(
        {**guard_notice.parse((out / "swap-notice.json").read_bytes()), "current": True, "age_s": 1.0}))
    assert "The guard does NOT see live supervision now" in page and "no page would be let pass" in page


def test_a_dashboard_that_is_closed_and_opened_again_is_said_on_the_terminal_each_time(guard, tmp_path) -> None:
    """Supervision is live, lost (the tab closed between 20 and 40 s) and live again: each change is one line on the
    terminal and one event in the record; the page at 60 s, under live supervision again, is let pass."""
    result, said, _, _ = run(guard, tmp_path, "reopened",
                             dashboard=always(guard, open=lambda now: not 20.0 <= now < 40.0))
    events = result["swap_policy"]["delivery"]["supervision"]["events"]
    assert [(event["live"], event["why"]) for event in events] == [
        (True, None), (False, "dashboard_seen_too_long_ago"), (True, None)]
    lost = guard.LINE_LOST.format(why=guard.SUPERVISION_WORDS["dashboard_seen_too_long_ago"])
    assert [text for text in said if text in (guard.LINE_LIVE, lost)] == [guard.LINE_LIVE, lost, guard.LINE_LIVE]
    assert result["status"] == "duration_stop" and result["swap_policy"]["warnings"][0]["verdict"] == "acknowledged"


# ---------------------------------------------------------------- the operator's stream must be the terminal typed on


def a_terminal() -> tuple[int, int, Path]:
    master, slave = pty.openpty()
    return master, slave, Path(f"/proc/{os.getpid()}/fd/{slave}")


@pytest.mark.parametrize("stream, fallback", [
    ("file", "operator_stream_not_a_terminal"),  # start.sh --swap-in-trial 2>err.txt (the review's finding 3)
    ("pipe", "operator_stream_not_a_terminal"),  # ... 2> >(tee log)
    ("another-terminal", "operator_stream_is_not_the_terminal_typed_on"),  # ... 2>/dev/pts/7
    ("hung-up", "operator_stream_not_writable"),  # the SSH session was lost before START: it cannot be opened
])
def test_a_stream_that_is_not_the_connected_terminal_that_was_typed_on_leaves_the_strict_rule(guard, tmp_path, stream,
                                                                                             fallback) -> None:
    """Fix14 opened whatever the launcher's standard error was and took the rule when one line could be written to
    it: a file, a pipe and another terminal take the line. The guard now checks the destination itself. Each of
    these leaves the strict rule, the notice written a moment before is taken away again, and one page stops the
    run."""
    typed_master, typed_slave, typed = a_terminal()
    opened = [typed_master, typed_slave]
    try:
        if stream == "file":
            place = tmp_path / "err.txt"
            place.write_text("")
        elif stream == "pipe":
            place = tmp_path / "err.fifo"
            os.mkfifo(place)
            opened.append(os.open(place, os.O_RDONLY | os.O_NONBLOCK))
        elif stream == "another-terminal":
            other_master, other_slave, place = a_terminal()
            opened += [other_master, other_slave]
        else:
            place = typed
            os.close(typed_master)  # the terminal's other end is gone
            opened.remove(typed_master)
        result, said, out, _ = run(guard, tmp_path, stream, dashboard=always(guard), terminal=None,
                                   operator_notice=place, operator_input=typed)
    finally:
        for descriptor in opened:
            os.close(descriptor)
    policy = result["swap_policy"]
    assert (policy["requested"], policy["selected"], policy["fallback"]) == (TRIAL, "strict", fallback)
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert "warnings" not in policy and result["limits"]["swap_counters"] == "unchanged"  # the strict rule's own
    assert not (out / "swap-notice.json").exists()
    assert any(text.startswith(f"swap rule: strict (the requested rule was not taken: {fallback}") for text in said)
    if stream == "file":
        assert place.read_text() == ""  # nothing was written into the file


def test_the_terminal_that_was_typed_on_takes_the_rule_and_its_loss_is_seen_without_writing_to_it(guard,
                                                                                                tmp_path) -> None:
    """A real pseudo-terminal as all three of the launcher's streams: the rule is taken and the first line is on it.
    At 30 s the terminal's other end goes away (the SSH session is lost; the launcher ignores the hang-up by
    design): the guard sees it by asking, not by writing, supervision is lost, and the page at 60 s stops the run."""
    master, slave, place = a_terminal()
    try:
        result, _, _, _ = run(guard, tmp_path, "lost", dashboard=always(guard), terminal=None, operator_notice=place,
                              operator_input=place, at=[(30.0, lambda: os.close(master))])
        policy = result["swap_policy"]
        assert policy["selected"] == TRIAL and policy["fallback"] is None  # taken at the start
        assert result["status"] == "guard_stop" and policy["warnings"] == []
        assert policy["not_applied"] == "supervision_not_live:operator_terminal_hung_up"
        events = policy["delivery"]["supervision"]["events"]
        assert [(event["live"], event["why"]) for event in events] == [(True, None),
                                                                      (False, "operator_terminal_hung_up")]
    finally:
        os.close(slave)


def test_the_terminal_shows_the_lines_in_order_and_nothing_else(guard, tmp_path) -> None:
    master, slave, place = a_terminal()
    try:
        result, _, _, _ = run(guard, tmp_path, "shown", dashboard=always(guard), terminal=None, operator_notice=place,
                              operator_input=place)
        os.set_blocking(master, False)
        shown = os.read(master, 65536).decode().replace("\r\n", "\n").splitlines()
    finally:
        os.close(master)
        os.close(slave)
    assert result["swap_policy"]["warnings"][0]["verdict"] == "acknowledged"
    assert shown[0] == guard.LINE_RULE and shown[1] == guard.LINE_LIVE and shown[3] == guard.LINE_ACKNOWLEDGED
    assert shown[2].startswith("\aSWAP WARNING (supervised trial rule, PROVISIONAL)") and len(shown) == 4
    assert result["swap_policy"]["delivery"]["operator"] == {"stream": "given", "lines": 4, "failed": 0,
                                                             "last_error": None}


# ---------------------------------------------------------------- a warning is provisional: one verdict, said once


@pytest.mark.parametrize("delay_s, verdict", [(0.0, "acknowledged"), (5.6, "acknowledged"),
                                              (6.4, "warning_not_acknowledged"), (30.0, "warning_not_acknowledged")])
def test_an_acknowledgement_on_either_side_of_the_deadline(guard, tmp_path, delay_s: float, verdict: str) -> None:
    """The dashboard acknowledges the WARNING (the notice in its warned state) ``delay_s`` after the guard wrote it.
    Within 6 s: the allowance stands and the terminal says that the run goes on. After it: the allowance is
    withdrawn at 6 s, the terminal says so, the next reading stops the run, and an acknowledgement that arrives
    later changes nothing. In neither case does any line or notice say the other."""
    seen_watching = {"since": None}

    def dashboard(out):
        made = Dashboard(out, guard, delay_s=0.0)
        original = made.poll

        def poll(now: float, age: float | None = None) -> None:  # the delay is for the warned notice alone
            try:
                state = json.loads((out / guard.SWAP_NOTICE).read_text())["state"]
            except (OSError, ValueError):
                return
            if state == "warned":
                seen_watching["since"] = seen_watching["since"] or now
                if now - seen_watching["since"] < delay_s:
                    return
            original(now)

        made.poll = poll
        return made

    result, said, out, _ = run(guard, tmp_path, f"ack-{delay_s}", dashboard=dashboard)
    policy = result["swap_policy"]
    (warning,) = policy["warnings"]
    assert warning["verdict"] == verdict and warning["delivered"] == {"notice": True, "operator": True}
    promised = [text for text in said if text == guard.LINE_ACKNOWLEDGED]
    retracted = [text for text in said if text.startswith("SWAP WARNING NOT DELIVERED")]
    notice = json.loads((out / "swap-notice.json").read_text())
    if verdict == "acknowledged":
        assert result["status"] == "duration_stop" and policy["not_applied"] is None
        assert len(promised) == 1 and retracted == [] and notice["allowance"] == "acknowledged"
    else:
        assert result["status"] == "guard_stop" and policy["not_applied"] == "warning_not_acknowledged"
        assert PAGE_AT + 6.0 <= result["stop"]["requested_at_s"] < PAGE_AT + 6.61
        assert promised == [] and retracted == [
            "SWAP WARNING NOT DELIVERED (no visible dashboard tab acknowledged it within 6 s): the allowance is "
            "withdrawn and the run is being stopped as the strict rule stops it."]
        assert (notice["allowance"], notice["withdrawn_why"]) == ("withdrawn", "warning_not_acknowledged")
        page = " ".join(text for _, text in guard_notice.page_notes(
            {**guard_notice.parse((out / "swap-notice.json").read_bytes()), "current": True, "age_s": 1.0}))
        assert "the allowance was withdrawn and this run is being stopped" in page and "this run went on" not in page
    assert not any("the run goes on." in text for text in said if "PROVISIONAL" in text)  # the warning promises nothing


def test_the_deadline_and_a_late_acknowledgement_cannot_both_win(guard, tmp_path) -> None:
    """The race of the review's finding 10, made to happen: the loop reaches the deadline, and the acknowledgement is
    read in the same moment. One lock decides. Whichever is asked first is the verdict, and the other finds it
    decided: no acknowledgement line after a withdrawal, no withdrawal after an acknowledgement."""
    for first in ("deadline", "acknowledgement"):
        out = tmp_path / first
        out.mkdir()
        clock = [100.0]
        said: list[str] = []
        delivery = guard.TrialDelivery(out, {"schema": guard.SWAP_NOTICE_SCHEMA, "policy": TRIAL, "pages_allowed": 1,
                                             "state": "watching", "healthy": guard.trial_healthy_limits(),
                                             "warning": None},
                                       operator=None, say=said.append, mono=lambda: clock[0], inline=True,
                                       terminal=lambda: None)
        assert delivery.establish() is None
        delivery.warn(clock[0], {"after_launch_s": 60.0}, "\aSWAP WARNING (supervised trial rule, PROVISIONAL): x")
        assert delivery.outcome == {"notice": True, "operator": True} and delivery.verdict is None
        clock[0] += guard.ACKNOWLEDGE_WITHIN_S  # exactly the deadline; the acknowledgement lies on disk already
        (out / guard.SWAP_NOTICE_SEEN).write_text(json.dumps({
            "schema": guard.SEEN_SCHEMA, "boot_id": delivery.boot, "mono_s": clock[0], "seq": delivery.seq,
            "state": "warned"}))
        if first == "deadline":
            assert delivery.decide(clock[0]) == "warning_not_acknowledged"
            delivery._once()  # the worker reads the acknowledgement a moment later
            assert delivery.verdict == "warning_not_acknowledged" and delivery.decide(clock[0]) is None  # said once
        else:
            delivery._once()
            assert delivery.verdict == "acknowledged" and delivery.decide(clock[0]) is None
        delivery.close()
        assert sum(text == guard.LINE_ACKNOWLEDGED for text in said) == (first == "acknowledgement")
        assert sum(text.startswith("SWAP WARNING NOT DELIVERED") for text in said) == (first == "deadline")
        allowance = json.loads((out / guard.SWAP_NOTICE).read_text())["allowance"]
        assert allowance == ("withdrawn" if first == "deadline" else "acknowledged")


def test_a_terminal_lost_after_the_warning_was_written_still_needs_the_dashboards_acknowledgement(guard,
                                                                                                tmp_path) -> None:
    """Loss of the SSH session DURING a warning: the line was written, then the terminal's other end goes away. With
    the dashboard's tunnel gone as well nothing acknowledges the warning, and the allowance is withdrawn at the
    deadline. With the dashboard still open and visible its acknowledgement stands: the warning was shown there."""
    for tunnel_lost in (True, False):
        master, slave, place = a_terminal()
        try:
            gone = {"at": None}

            def lose(master=master, gone=gone) -> None:
                os.close(master)
                gone["at"] = True

            made = always(guard, open=(lambda now, gone=gone: gone["at"] is None) if tunnel_lost else (lambda now: True),
                          delay_s=1.0)
            result, _, _, _ = run(guard, tmp_path, f"during-{tunnel_lost}", dashboard=made, terminal=None,
                                  operator_notice=place, operator_input=place, at=[(PAGE_AT + 0.4, lose)])
        finally:
            os.close(slave)
        (warning,) = result["swap_policy"]["warnings"]
        assert warning["delivered"] == {"notice": True, "operator": True}  # the line was written before the loss
        if tunnel_lost:
            assert warning["verdict"] == "warning_not_acknowledged" and result["status"] == "guard_stop"
        else:
            assert warning["verdict"] == "acknowledged" and result["status"] == "duration_stop"
        assert result["swap_policy"]["supervision_at_end"]["why"] == "operator_terminal_hung_up"


def test_after_an_acknowledged_warning_the_loss_of_supervision_is_recorded_and_a_second_page_stops(guard,
                                                                                                tmp_path) -> None:
    """Loss AFTER a warning: the one allowance was given and acknowledged. Losing the dashboard afterwards stops
    nothing by itself (the run is strict from there on in any case) and is recorded; a second page stops the run."""
    memory = (*ONE_PAGE, (90.0, {"pswpin": QUIET["pswpin"] + 2}))
    result, said, _, _ = run(guard, tmp_path, "after", dashboard=always(guard, open=lambda now: now < 70.0),
                             memory=memory)
    policy = result["swap_policy"]
    assert policy["warnings"][0]["verdict"] == "acknowledged" and policy["not_applied"] == "allowance_already_used"
    assert result["status"] == "guard_stop" and 90.0 <= result["stop"]["requested_at_s"] < 90.21
    assert policy["supervision_at_end"] == {"live": False, "why": "dashboard_seen_too_long_ago"}
    assert sum(text == guard.LINE_ACKNOWLEDGED for text in said) == 1


def test_a_check_that_is_late_is_no_knowledge_of_now(guard, tmp_path) -> None:
    out = tmp_path / "late"
    out.mkdir()
    clock = [100.0]
    delivery = guard.TrialDelivery(out, {"schema": guard.SWAP_NOTICE_SCHEMA, "policy": TRIAL, "pages_allowed": 1,
                                         "state": "watching", "healthy": guard.trial_healthy_limits(), "warning": None},
                                   operator=None, say=lambda text: None, mono=lambda: clock[0], inline=False,
                                   terminal=lambda: None)
    assert delivery.supervised() == "supervision_check_stalled"  # before any check
    delivery.established = True
    (out / guard.SWAP_NOTICE_SEEN).write_text(json.dumps({"schema": guard.SEEN_SCHEMA, "boot_id": delivery.boot,
                                                          "mono_s": 100.0, "seq": 0, "state": "watching"}))
    delivery.seq = 1
    (out / guard.SWAP_NOTICE_SEEN).write_text(json.dumps({"schema": guard.SEEN_SCHEMA, "boot_id": delivery.boot,
                                                          "mono_s": 100.0, "seq": 1, "state": "watching"}))
    delivery._check_supervision()
    assert delivery.supervised() is None
    clock[0] += guard.SUPERVISION_MAX_AGE_S + 0.1  # the worker has not checked since
    assert delivery.supervised() == "supervision_check_stalled"


def test_the_strict_rule_reads_writes_and_checks_nothing_of_this(guard, tmp_path) -> None:
    """Ordinary strict monitoring is not disturbed: no notice, no acknowledgement file, no supervision record, no
    line, and the result is the strict guard's own."""
    backend = Watched(None, (), ready_s=5.0, stop_s=2.0)
    said: list[str] = []
    result = guard.supervise(["sentinel", "run"], tmp_path / "strict", backend=backend, duration_s=60.0,
                             stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=said.append)
    assert result["status"] == "duration_stop" and "swap_policy" not in result
    assert result["limits"]["swap_counters"] == "unchanged" and said == []
    assert sorted(path.name for path in (tmp_path / "strict").iterdir()) == ["guard.jsonl", "run.err", "run.jsonl"]


# ---------------------------------------------------------------- the runtime's side: the acknowledgement it writes


def reader(path: Path, at: float, boot: str = "0f0e0d0c-0b0a-4908-8706-050403020100") -> guard_notice.GuardNotice:
    return guard_notice.GuardNotice(path, mono=lambda: at, boot=lambda: boot)


def a_notice(state: str = "watching", seq: int = 7, mono_s: float = 1000.0, **more) -> dict:
    warning = None if state == "watching" else {
        "after_launch_s": 60.2, "utc": "2026-12-20T02:00:05Z", "pswpin_baseline": 5204, "pswpin": 5205,
        "pswpout_unchanged": True, "mem_free_bytes": 4_400_000_000, "mem_available_bytes": 5_270_000_000,
        "pressure_bytes": 2_720_009_856}
    return {"schema": guard_notice.SCHEMA, "policy": guard_notice.POLICY, "pages_allowed": 1, "state": state,
            "healthy": {"pressure_below_bytes": 3_726_258_176, "mem_free_at_least_bytes": 2 << 30,
                        "mem_available_at_least_bytes": 3 << 30},
            "warning": warning, "supervision": {"live": True, "why": None},
            "allowance": None if state == "watching" else "provisional", "withdrawn_why": None,
            "renewed": {"boot_id": "0f0e0d0c-0b0a-4908-8706-050403020100", "mono_s": mono_s,
                        "utc": "2026-12-20T02:00:00Z", "seq": seq}, **more}


def test_the_runtime_writes_an_acknowledgement_only_for_a_notice_a_page_can_have_shown(tmp_path) -> None:
    path = tmp_path / "swap-notice.json"
    path.write_text(json.dumps(a_notice()))
    notice = reader(path, at=1001.0)
    seen = tmp_path / guard_notice.SEEN_NAME
    assert notice.seen(7, "watching") is True
    assert json.loads(seen.read_text()) == {"schema": guard_notice.SEEN_SCHEMA,
                                            "boot_id": "0f0e0d0c-0b0a-4908-8706-050403020100", "mono_s": 1001.0,
                                            "seq": 7, "state": "watching", "utc": json.loads(seen.read_text())["utc"]}
    assert notice.seen(5, "watching") is True  # a page a few renewals behind is still this run's page
    for seq, state in ((8, "watching"), (700, "watching"), (-1, "watching"), (7, "warned"), (7, "acknowledged"),
                       ("7", "watching"), (True, "watching"), (7.0, "watching"), (None, None)):
        seen.unlink(missing_ok=True)
        assert notice.seen(seq, state) is False and not seen.exists(), (seq, state)  # nothing is written for it
    path.write_text(json.dumps(a_notice("warned", seq=9)))
    assert notice.seen(9, "warned") is True and json.loads(seen.read_text())["state"] == "warned"
    # a notice that is no longer renewed, of another boot, or unreadable is acknowledged by nobody
    for stale in (reader(path, at=1000.0 + guard_notice.STALE_AFTER_S + 1.0), reader(path, at=1001.0, boot="another")):
        seen.unlink(missing_ok=True)
        assert stale.seen(9, "warned") is False and not seen.exists()
    path.write_text("{")
    assert reader(path, at=1001.0).seen(9, "warned") is False


def test_the_notice_says_what_became_of_a_warning_and_never_promises_while_it_is_provisional() -> None:
    def said(document: dict) -> str:
        view = guard_notice.parse(json.dumps(document).encode())
        assert view is not None, document
        return " ".join(text for _, text in guard_notice.page_notes({**view, "current": True, "age_s": 1.0}))

    provisional = said(a_notice("warned"))
    assert "This is PROVISIONAL" in provisional and "this run went on" not in provisional
    assert "acknowledges this warning within 6 s" in provisional
    acknowledged = said(a_notice("warned", allowance="acknowledged"))
    assert "acknowledged the warning, and under the trial rule this run went on" in acknowledged
    withdrawn = said(a_notice("warned", allowance="withdrawn", withdrawn_why="warning_not_acknowledged"))
    assert ("The warning was NOT delivered (no visible tab of this dashboard acknowledged it within 6 s): the allowance "
            "was withdrawn and this run is being stopped as under the strict rule.") in withdrawn
    assert "this run went on" not in withdrawn
    watching = said(a_notice(supervision={"live": False, "why": "operator_terminal_hung_up"}))
    assert "The guard does NOT see live supervision now (the launching terminal is disconnected)" in watching
    # a notice that is not consistent with itself is not shown at all
    for broken in (a_notice(allowance="provisional"), a_notice("warned", allowance=None),
                   a_notice("warned", allowance="withdrawn"), a_notice("warned", withdrawn_why="warning_not_acknowledged"),
                   a_notice(supervision={"live": True, "why": "dashboard_not_seen"}),
                   a_notice(supervision={"live": False, "why": "something else"}), a_notice(supervision=None),
                   {**a_notice(), "schema": "sentinel-guard-swap-notice/2"}):
        assert guard_notice.parse(json.dumps(broken).encode()) is None, broken


def test_the_pages_acknowledgement_is_taken_from_this_page_only(tmp_path) -> None:
    """POST /guard/notice/seen: this page's origin and token, a small JSON body with exactly the two values. A run
    under the strict rule has no such route (404), and what is refused writes nothing."""
    import urllib.error
    import urllib.request
    from datetime import timedelta

    from test_status_page import SNAPSHOT, T0, store_with_every_delivery_state

    from sentinel.status_page import GUARD_SEEN_PATH, StatusServer

    db_path = store_with_every_delivery_state(tmp_path)
    path = tmp_path / "swap-notice.json"
    path.write_text(json.dumps(a_notice()))
    notice = reader(path, at=1001.0)
    trial = StatusServer(0, lambda: SNAPSHOT, db_path, now=lambda: T0 + timedelta(seconds=1),
                         guard_notice=notice.view, guard_seen=notice.seen)
    strict = StatusServer(0, lambda: SNAPSHOT, db_path, now=lambda: T0 + timedelta(seconds=1))

    def post(server, body: bytes, **headers) -> int:
        port = server._httpd.server_address[1]
        sent = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
                "X-Sentinel-Token": server.chat_token, **headers}
        request = urllib.request.Request(f"http://127.0.0.1:{port}{GUARD_SEEN_PATH}", data=body, method="POST",
                                         headers={key: value for key, value in sent.items() if value is not None})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    seen = tmp_path / guard_notice.SEEN_NAME
    good = json.dumps({"seq": 7, "state": "watching"}).encode()
    trial.start()
    strict.start()
    try:
        assert post(trial, good, **{"X-Sentinel-Token": "wrong"}) == 403 and not seen.exists()
        assert post(trial, good, Origin="http://example.org") == 403 and not seen.exists()
        assert post(trial, good, **{"Content-Type": "text/plain"}) == 415 and not seen.exists()
        assert post(trial, b"x" * 400) == 413 and not seen.exists()
        assert post(trial, b"[7]") == 400 and post(trial, json.dumps({"seq": 7}).encode()) == 400
        assert post(trial, json.dumps({"seq": 7, "state": "watching", "more": 1}).encode()) == 400
        assert post(trial, json.dumps({"seq": 8, "state": "watching"}).encode()) == 409 and not seen.exists()
        assert post(trial, good) == 200 and json.loads(seen.read_text())["seq"] == 7
        seen.unlink()
        assert post(strict, good) == 404 and not seen.exists()
    finally:
        trial.stop(5.0)
        strict.stop(5.0)
