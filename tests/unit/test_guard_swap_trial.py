"""The memory guard's swap rule (beta.2 fix13): the strict rule as it stopped two core-monitoring runs on the reference
device, and the off-by-default candidate for a supervised core-only trial, judged on the same synthetic traces.

The two stops are reproduced from their recorded figures only: one page of ``pswpin`` (5204 to 5205 at 165.111 s, and
in another run 5205 to 5206 at 107.516 s), ``pswpout`` 48013 throughout, more than 5.26 GB available, pressure below
2.73 GB, no observation left unrecorded. MemFree was not among the figures given; the traces below use a synthetic one.
Whose page moved is not known from the counters, and nothing here claims it. Fake backends; no device is read.
"""

from __future__ import annotations

import importlib
import json
import signal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from test_step5_guard import CORE_STARTING, STARTING, FakeBackend  # noqa: E402  (the scripted runtime and backend)

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks/runner"
GIB = 1 << 30
PAGE = 4096
TOTAL = 7_990_009_856
# A core-monitoring run as the two stopped runs reported it: at least 5.26 GB available (so pressure below 2.73 GB)
QUIET = {"MemTotal": TOTAL, "MemFree": 4_400_000_000, "MemAvailable": 5_270_000_000, "pswpin": 5204, "pswpout": 48013}
TRIAL = "one_page_in_supervised_core_trial"


@pytest.fixture
def mod(monkeypatch):
    """The guard, with live supervision stood in for (beta.2 fix15). Since the review of 20 December 2026 the guard
    lets a page pass only while the operator's stream is a connected terminal and a visible dashboard tab has
    acknowledged its notice, and a warning stays provisional until that tab acknowledges it. The tests of this file
    are about what the rule counts, so each runs as a supervised launch would: a terminal that is connected (unless
    the test gives its own check) and a dashboard that acknowledges every notice as soon as it is written.
    ``tests/unit/test_guard_supervision.py`` takes each of the two away and shows the strict outcome."""
    monkeypatch.syspath_prepend(str(RUNNERS))
    module = importlib.import_module("step5_guard")

    class Supervised(module.TrialDelivery):
        def __init__(self, *args, **kwargs):
            if kwargs.get("terminal") is None:
                kwargs["terminal"] = lambda: None
            super().__init__(*args, **kwargs)

        def _read_seen(self):
            return {"seq": self.seq, "mono_s": float(self.mono()), "state": self.document.get("state")}

    monkeypatch.setattr(module, "TrialDelivery", Supervised)
    return module


class Telemetry(FakeBackend):
    """FakeBackend with its own quiet reading. ``memory``: ((seconds after launch, changes), ...), each in force from
    then on. ``late``: {seconds after launch: extra seconds}, one sample taken that much late (a sampling gap)."""

    def __init__(self, quiet=None, late=None, **script) -> None:
        super().__init__(starting=CORE_STARTING, **script)
        self.quiet = dict(QUIET if quiet is None else quiet)
        self.late = dict(late or {})

    def sample(self):
        values = dict(self.quiet)
        age = self.now - self.children[0].started if self.children else None
        for at, changes in self.script.get("memory", ()):
            if age is not None and age >= at:
                values.update(changes)
        for at in sorted(self.late):
            if age is not None and age >= at:
                self.now += self.late.pop(at)
        return {"t_mono": self.now, **values}


def guarded(mod, tmp_path, name, *, policy=None, duration_s=600.0, require_ready="core", quiet=None, late=None,
            interrupted=lambda: False, **script):
    backend = Telemetry(quiet=quiet, late=late, ready_s=script.pop("ready_s", 5.0), stop_s=2.0, **script)
    # (beta.2 fix14) under the trial rule the notice and the operator's line are written in the caller here, so that
    # a scripted clock decides everything; the worker thread is the launcher tests' (the real guard, the real clock)
    options = {} if policy is None else {"swap_policy": policy, "delivery_inline": True}
    result = mod.supervise(["sentinel", "run"], tmp_path / name, backend=backend, duration_s=duration_s,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready=require_ready,
                           step4_headroom=False, interrupted=interrupted, say=lambda text: None, **options)
    return result, backend, tmp_path / name


THE_TWO_STOPS = [("first", 165.111, 5204), ("second", 107.516, 5205)]


@pytest.mark.parametrize(("name", "at_s", "before"), THE_TWO_STOPS)
def test_one_page_swapped_in_stops_core_monitoring_under_the_strict_rule_as_it_did_twice(mod, tmp_path, name, at_s,
                                                                                        before) -> None:
    """The reproduction. With memory far from every limit and swap-out unchanged, one page of pswpin ends monitoring:
    the runtime gets its Ctrl-C, exactly as on the device."""
    quiet = {**QUIET, "pswpin": before}
    result, backend, out = guarded(mod, tmp_path, name, quiet=quiet, memory=((at_s, {"pswpin": before + 1}),))
    assert result["status"] == "guard_stop" and backend.children[0].signals == [signal.SIGINT]
    trigger = result["guard"]["trigger"]
    assert trigger["stop"] == "swap_counter_change"
    assert trigger["conditions"] == [{"stop": "swap_counter_change", "condition": f"pswpin != {before}",
                                      "field": "pswpin", "comparison": "!=", "threshold": before, "value": before + 1}]
    assert at_s <= result["stop"]["requested_at_s"] < at_s + 0.21  # on the first 0.2 s sample that shows it
    assert trigger["sample"]["pswpout"] == result["baseline"]["pswpout"] == 48013
    assert result["guard"]["min_mem_available_bytes"] > 5_260_000_000
    assert result["guard"]["peak_pressure_bytes"] < 2_730_000_000
    assert result["run_output"]["stopped"]["signals_not_recorded"] == 0 and result["cleanup_clear"] is True
    assert "swap_policy" not in result and result["limits"]["swap_counters"] == "unchanged"
    assert not (out / "swap-notice.json").exists()


@pytest.mark.parametrize(("name", "at_s", "before"), THE_TWO_STOPS)
def test_the_same_two_traces_under_the_trial_rule_are_one_recorded_warning_and_monitoring_goes_on(mod, tmp_path, name,
                                                                                                  at_s, before) -> None:
    quiet = {**QUIET, "pswpin": before}
    said = []
    backend = Telemetry(quiet=quiet, ready_s=5.0, stop_s=2.0, memory=((at_s, {"pswpin": before + 1}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / name, backend=backend, duration_s=600.0, stop_grace_s=30.0,
                           ready_timeout_s=60.0, require_ready="core", say=said.append, swap_policy=TRIAL)
    assert result["status"] == "duration_stop" and result["child"]["returncode"] == 0  # the whole ten minutes
    assert result["guard"]["trigger"] is None and result["cleanup_clear"] is True
    assert result["baseline"]["pswpin"] == before  # the baseline is the run's own first reading, never moved
    policy = result["swap_policy"]
    assert (policy["requested"], policy["selected"], policy["fallback"]) == (TRIAL, TRIAL, None)
    assert policy["pages_allowed"] == 1 and policy["baseline"] == {"pswpin": before, "pswpout": 48013}
    assert policy["healthy"] == {"pressure_below_bytes": 4_800_000_000 - GIB, "mem_free_at_least_bytes": 2 * GIB,
                                 "mem_available_at_least_bytes": 3 * GIB}
    assert policy["not_applied"] is None and "unknown" in policy["attribution"]
    (warning,) = policy["warnings"]
    assert warning["decision"] == "warned_and_continued" and warning["policy"] == TRIAL
    assert warning["pswpin"] == {"baseline": before, "value": before + 1, "delta": 1}
    assert warning["pswpout"] == {"baseline": 48013, "value": 48013, "delta": 0}
    assert at_s <= warning["after_launch_s"] < at_s + 0.21 and warning["strict_rule_would"] == "swap_counter_change"
    assert warning["sample"]["MemAvailable"] == 5_270_000_000 and warning["sample"]["pressure_bytes"] == TOTAL - 5_270_000_000
    assert warning["extremes_so_far"] == {"peak_pressure_bytes": TOTAL - 5_270_000_000,
                                          "min_mem_free_bytes": 4_400_000_000, "min_mem_available_bytes": 5_270_000_000}
    assert result["limits"]["swap_counters"] == "one_page_in_once_then_unchanged"
    # the stop limits themselves are the strict guard's
    assert (result["limits"]["pressure_stop_bytes"], result["limits"]["mem_free_floor_bytes"],
            result["limits"]["mem_available_floor_bytes"], result["limits"]["max_sample_gap_s"]) == (
        4_800_000_000, GIB, 2 * GIB, 0.5)
    # the line of guard.jsonl it names is the sample that showed the page, recorded as read
    lines = (tmp_path / name / "guard.jsonl").read_text().splitlines()
    assert json.loads(lines[warning["guard_jsonl_line"] - 1])["pswpin"] == before + 1
    assert json.loads(lines[warning["guard_jsonl_line"] - 2])["pswpin"] == before
    # the dashboard's notice: the rule from the start, then the warning
    notice = json.loads((tmp_path / name / "swap-notice.json").read_text())
    assert (notice["schema"], notice["policy"], notice["state"]) == ("sentinel-guard-swap-notice/3", TRIAL, "warned")
    # beta.2 fix15: the warning was provisional until the dashboard acknowledged it, and the notice says what became of it
    assert (notice["allowance"], notice["withdrawn_why"], notice["supervision"]) == (
        "acknowledged", None, {"live": True, "why": None})
    assert notice["warning"]["pswpin_baseline"] == before and notice["warning"]["pswpin"] == before + 1
    assert notice["warning"]["pswpout_unchanged"] is True and notice["warning"]["mem_available_bytes"] == 5_270_000_000
    # said aloud at the launch (beta.2 fix14: first the line that shows the operator's stream can be written, then
    # the rule) and once at the warning
    assert said[0].startswith("Memory guard: the SUPERVISED TRIAL swap rule is in force for this run")
    assert said[1].startswith(f"swap rule: {TRIAL}")
    # beta.2 fix15: the warning's line is provisional and promises nothing; the line after it says what became of it
    warned = [text for text in said if "SWAP WARNING" in text]
    assert len(warned) == 2 and "PROVISIONAL" in warned[0] and "The run goes on ONLY IF" in warned[0], warned
    assert "the run goes on." not in warned[0] and warned[1].startswith("SWAP WARNING acknowledged by the dashboard")
    assert warning["delivered"] == {"notice": True, "operator": True} and warning["after_stop_request"] is None
    assert warning["verdict"] == "acknowledged" and policy["supervision_at_end"] == {"live": True, "why": None}


# One trace, both rules. (name, the changes over time, late samples, the strict rule's stop, the trial rule's stop
# (None: it runs its whole time), warnings under the trial rule, why the trial rule did not let a swap change pass)
UNHEALTHY_FREE = 2 * GIB - PAGE
TRACES = [
    ("nothing in half an hour", (), None, None, None, 0, None),
    ("one page", ((300.0, {"pswpin": 5205}),), None, "swap_counter_change", None, 1, None),
    ("one page then a quiet half hour then another", ((60.0, {"pswpin": 5205}), (1500.0, {"pswpin": 5206})), None,
     "swap_counter_change", "swap_counter_change", 1, "allowance_already_used"),
    ("a page every ten minutes", ((600.0, {"pswpin": 5205}), (1200.0, {"pswpin": 5206}), (1800.0, {"pswpin": 5207})),
     None, "swap_counter_change", "swap_counter_change", 1, "allowance_already_used"),
    ("two pages in the next two samples", ((60.0, {"pswpin": 5205}), (60.2, {"pswpin": 5206})), None,
     "swap_counter_change", "swap_counter_change", 1, "allowance_already_used"),
    ("two pages at once", ((60.0, {"pswpin": 5206}),), None, "swap_counter_change", "swap_counter_change", 0,
     "more_than_one_page"),
    ("a burst after a long quiet time", ((1700.0, {"pswpin": 5304}),), None, "swap_counter_change",
     "swap_counter_change", 0, "more_than_one_page"),
    ("one page swapped out", ((60.0, {"pswpout": 48014}),), None, "swap_counter_change", "swap_counter_change", 0, None),
    ("a page in and a page out in one sample", ((60.0, {"pswpin": 5205, "pswpout": 48014}),), None,
     "swap_counter_change", "swap_counter_change", 0, "another_stop_condition_in_the_same_sample"),
    ("a page in, then a page out", ((60.0, {"pswpin": 5205}), (90.0, {"pswpout": 48014})), None,
     "swap_counter_change", "swap_counter_change", 1, None),
    ("the count falls by one", ((60.0, {"pswpin": 5203}),), None, "swap_counter_change", "swap_counter_change", 0,
     "count_fell"),
    ("the count is reset", ((60.0, {"pswpin": 0}),), None, "swap_counter_change", "swap_counter_change", 0,
     "count_fell"),
    ("the count falls back after the page", ((60.0, {"pswpin": 5205}), (90.0, {"pswpin": 5204})), None,
     "swap_counter_change", "swap_counter_change", 1, "count_fell_after_the_allowed_page"),
    ("the count is missing in the sample", ((60.0, {"pswpin": None}),), None, "telemetry_unavailable",
     "telemetry_unavailable", 0, None),
    ("the page and a missing figure", ((60.0, {"pswpin": 5205, "MemFree": None}),), None, "telemetry_unavailable",
     "telemetry_unavailable", 0, None),
    ("the page and an impossible figure", ((60.0, {"pswpin": 5205, "MemFree": TOTAL + 1}),), None,
     "telemetry_invalid", "telemetry_invalid", 0, None),
    ("the page in a sample that came late", ((60.0, {"pswpin": 5205}),), {60.0: 0.4}, "sampling_gap", "sampling_gap",
     0, "samples_not_timely"),
    ("a late sample with nothing else", (), {60.0: 0.4}, "sampling_gap", "sampling_gap", 0, None),
    ("the page with pressure at its stop", ((60.0, {"pswpin": 5205, "MemAvailable": TOTAL - 4_800_000_000}),), None,
     "sampled_pressure_stop", "sampled_pressure_stop", 0, "another_stop_condition_in_the_same_sample"),
    ("the page with MemFree under its floor", ((60.0, {"pswpin": 5205, "MemFree": GIB - PAGE}),), None,
     "free_or_available_stop", "free_or_available_stop", 0, "another_stop_condition_in_the_same_sample"),
    ("the page, then pressure at its stop", ((60.0, {"pswpin": 5205}), (90.0, {"MemAvailable": TOTAL - 4_800_000_000})),
     None, "swap_counter_change", "sampled_pressure_stop", 1, None),
    ("the page with MemFree above its floor but not healthy", ((60.0, {"pswpin": 5205, "MemFree": UNHEALTHY_FREE}),),
     None, "swap_counter_change", "swap_counter_change", 0, "mem_free_not_healthy"),
    ("MemFree not healthy for one sample, long before the page",
     ((30.0, {"MemFree": UNHEALTHY_FREE}), (30.2, {"MemFree": 4_400_000_000}), (900.0, {"pswpin": 5205})), None,
     "swap_counter_change", "swap_counter_change", 0, "mem_free_not_healthy"),
    ("the page with pressure not healthy", ((60.0, {"pswpin": 5205, "MemAvailable": TOTAL - (4_800_000_000 - GIB)}),),
     None, "swap_counter_change", "swap_counter_change", 0, "pressure_not_healthy"),
]


@pytest.mark.parametrize(("name", "memory", "late", "strict_stop", "trial_stop", "warnings", "not_applied"), TRACES,
                         ids=[trace[0] for trace in TRACES])
def test_the_strict_rule_and_the_trial_rule_on_the_same_trace(mod, tmp_path, name, memory, late, strict_stop,
                                                              trial_stop, warnings, not_applied) -> None:
    strict, _, _ = guarded(mod, tmp_path, "strict", duration_s=1800.0, memory=memory, late=late)
    trial, backend, _ = guarded(mod, tmp_path, "trial", policy=TRIAL, duration_s=1800.0, memory=memory, late=late)
    for result, stop in ((strict, strict_stop), (trial, trial_stop)):
        if stop is None:
            assert result["status"] == "duration_stop" and result["guard"]["trigger"] is None, result["guard"]
        else:
            assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == stop, result["guard"]
    assert len(trial["swap_policy"]["warnings"]) == warnings and trial["swap_policy"]["not_applied"] == not_applied
    assert "swap_policy" not in strict
    if strict_stop is not None and trial_stop is not None and warnings == 0:
        # where the trial rule lets nothing pass it stops on the same sample, for the same conditions, as the strict one
        assert trial["guard"]["trigger"] == strict["guard"]["trigger"]
        assert trial["stop"]["requested_at_s"] == strict["stop"]["requested_at_s"]
    if trial_stop is not None:
        assert backend.children[0].signals == [signal.SIGINT]  # stopped the same way: the runtime's own Ctrl-C path


def test_a_second_page_stops_at_once_and_is_measured_from_the_first_baseline(mod, tmp_path) -> None:
    trial, _, _ = guarded(mod, tmp_path, "trial", policy=TRIAL, duration_s=1800.0,
                          memory=((60.0, {"pswpin": 5205}), (1500.0, {"pswpin": 5206})))
    trigger = trial["guard"]["trigger"]
    assert trigger["conditions"] == [{"stop": "swap_counter_change", "condition": "pswpin != 5204", "field": "pswpin",
                                      "comparison": "!=", "threshold": 5204, "value": 5206}]
    assert 1500.0 <= trial["stop"]["requested_at_s"] < 1500.21
    # a count that falls back to the baseline after the page is a change too, named against the allowed count
    fell, _, _ = guarded(mod, tmp_path, "fell", policy=TRIAL, duration_s=1800.0,
                         memory=((60.0, {"pswpin": 5205}), (90.0, {"pswpin": 5204})))
    assert fell["guard"]["trigger"]["conditions"] == [
        {"stop": "swap_counter_change", "condition": "pswpin != 5205", "field": "pswpin", "comparison": "!=",
         "threshold": 5205, "value": 5204}]


@pytest.mark.parametrize(("changes", "passes", "why_not"), [
    ({"MemFree": 2 * GIB}, True, None), ({"MemFree": 2 * GIB - PAGE}, False, "mem_free_not_healthy"),
    # pressure one page under its healthy limit, and exactly at it (MemAvailable is then far above its own)
    ({"MemFree": 3_000_000_000, "MemAvailable": TOTAL - (4_800_000_000 - GIB) + PAGE}, True, None),
    ({"MemFree": 3_000_000_000, "MemAvailable": TOTAL - (4_800_000_000 - GIB)}, False, "pressure_not_healthy"),
    # a device with less memory, where MemAvailable's own healthy limit is the one reached first: at it, and under it
    ({"MemTotal": 6_000_000_000, "MemFree": 2 * GIB, "MemAvailable": 3 * GIB}, True, None),
    ({"MemTotal": 6_000_000_000, "MemFree": 2 * GIB, "MemAvailable": 3 * GIB - PAGE}, False,
     "mem_available_not_healthy"),
])
def test_healthy_memory_has_exact_limits_apart_from_the_stop_limits(mod, tmp_path, changes, passes, why_not) -> None:
    quiet = {**QUIET, **changes}
    assert mod.oc.memory_conditions(quiet) == []  # none of these readings meets a stop condition
    trial, _, _ = guarded(mod, tmp_path, "trial", policy=TRIAL, quiet=quiet, memory=((60.0, {"pswpin": 5205}),))
    assert (trial["status"] == "duration_stop") is passes, trial["swap_policy"]
    assert len(trial["swap_policy"]["warnings"]) == (1 if passes else 0)
    assert trial["swap_policy"]["not_applied"] == why_not
    if not passes:  # not let pass: the strict rule's own stop, on the sample that showed the page
        assert trial["guard"]["trigger"]["stop"] == "swap_counter_change"
        assert 60.0 <= trial["stop"]["requested_at_s"] < 60.21


def test_samples_exactly_at_the_sampling_limit_apart_count_and_a_page_on_the_first_sample_does_not(mod, tmp_path) -> None:
    quiet = dict(QUIET)
    guard = mod.OnePageInTrial({**quiet, "t_mono": 10.0})
    assert guard.observe({**quiet, "t_mono": 10.2}) is None
    assert guard.observe({**quiet, "t_mono": 10.7, "pswpin": 5205}) is None  # 0.5 s after the sample before: timely
    assert guard.allowance["pswpin"]["delta"] == 1 and guard.trigger is None
    first = mod.OnePageInTrial({**quiet, "t_mono": 10.0})
    assert first.observe({**quiet, "t_mono": 10.2, "pswpin": 5205}) == "swap_counter_change"  # no sample before it
    assert first.refusal == "samples_not_timely" and first.allowance is None
    unseen = mod.OnePageInTrial({**quiet, "t_mono": 10.0})
    assert unseen.observe({**quiet, "t_mono": 10.2, "pswpin": 5203}) == "swap_counter_change"
    # the strict class is what it was: no allowance, no refusal, the same stop
    strict = mod.oc.PressureGuard({**quiet, "t_mono": 10.0})
    assert strict.observe({**quiet, "t_mono": 10.2}) is None
    assert strict.observe({**quiet, "t_mono": 10.4, "pswpin": 5205}) == "swap_counter_change"
    assert not hasattr(strict, "allowance")


def test_an_operator_stop_is_an_operator_stop_under_either_rule_and_keeps_the_warning(mod, tmp_path) -> None:
    for policy, warnings in ((None, None), (TRIAL, 1)):
        calls = {"n": 0}

        def interrupted():
            calls["n"] += 1
            return calls["n"] > 400  # Ctrl-C about 80 s in

        memory = ((60.0, {"pswpin": 5205}),) if policy else ()
        result, backend, _ = guarded(mod, tmp_path, f"run-{policy}", policy=policy, memory=memory,
                                     interrupted=interrupted)
        assert result["status"] == "operator_interrupt" and backend.children[0].signals == [signal.SIGINT]
        assert result["guard"]["trigger"] is None and result["cleanup_clear"] is True
        if policy:
            assert len(result["swap_policy"]["warnings"]) == warnings


def test_the_trial_rule_is_taken_only_for_a_core_only_run_and_anything_else_is_the_strict_rule(mod, tmp_path) -> None:
    assert mod.resolve_swap_policy(None, "core") == ("strict", None)
    assert mod.resolve_swap_policy("strict", "core") == ("strict", None)
    assert mod.resolve_swap_policy(TRIAL, "core") == (TRIAL, None)
    for other in (None, "core_chat", "face_chat", "face_windows", "face_chat_windows", "tracking_diagnostic"):
        assert mod.resolve_swap_policy(TRIAL, other) == ("strict", "not_a_core_only_run")
    assert mod.resolve_swap_policy("one_page", "core") == ("strict", "unknown_policy")
    assert mod.SWAP_POLICIES == ("strict", TRIAL) and mod.TRIAL_PAGES == 1
    # asked for on a run with visual chat: the strict rule, said in the result, and the page stops the run
    said = []
    backend = Telemetry(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    backend.script["starting"] = STARTING
    result = mod.supervise(["sentinel", "run"], tmp_path / "chat", backend=backend, duration_s=600.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, say=said.append, swap_policy=TRIAL)
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert result["swap_policy"] == {"requested": TRIAL, "selected": "strict", "fallback": "not_a_core_only_run"}
    assert result["limits"]["swap_counters"] == "unchanged" and not (tmp_path / "chat" / "swap-notice.json").exists()
    assert "not taken: not_a_core_only_run" in said[0]
    # a core run that turns out not to be one is stopped before it counts, as before, whatever the rule
    broken = {"run": "starting", "startup": {**CORE_STARTING["startup"], "face": {"validation_run": True,
                                                                               "identities_enrolled": 1}}}
    backend = Telemetry(ready_s=5.0, stop_s=2.0)
    backend.script["starting"] = broken
    result = mod.supervise(["sentinel", "run"], tmp_path / "face", backend=backend, duration_s=600.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=lambda text: None,
                           swap_policy=TRIAL)
    assert result["status"] == "readiness_refused" and result["readiness"]["reason"] == "face_started"


def test_the_strict_rule_is_the_default_and_its_result_is_what_it_was(mod, tmp_path, monkeypatch, capsys) -> None:
    memory = ((60.0, {"pswpin": 5205}),)
    default, _, _ = guarded(mod, tmp_path, "default", memory=memory)
    named, _, _ = guarded(mod, tmp_path, "named", policy="strict", memory=memory)
    assert json.dumps(default, sort_keys=True) == json.dumps(named, sort_keys=True)
    assert sorted(default) == ["baseline", "captures", "child", "cleanup_clear", "cues", "guard", "leftovers", "limits",
                               "mode", "parameters", "readiness", "run_error_label", "run_output", "schema_version",
                               "status", "stop"]
    assert sorted(default["guard"]) == ["largest_gap_s", "min_mem_available_bytes", "min_mem_free_bytes",
                                        "peak_pressure_bytes", "samples", "trigger", "trigger_after_launch_s",
                                        "trigger_after_stop_request"]  # trigger_after_launch_s: beta.2 fix14
    assert sorted(default["stop"]) == ["exited_after_stop_s", "forced", "requested_at_s", "requested_by"]
    quiet, _, _ = guarded(mod, tmp_path, "quiet-default", duration_s=30.0)  # a run without a stop condition
    assert "trigger_after_launch_s" not in quiet["guard"] and quiet["guard"]["trigger"] is None
    evidence = importlib.import_module("face_evidence")
    assert evidence.RESULT.known("limits.swap_counters") and not evidence.RESULT.known("swap_policy.selected")
    # the command line: strict unless the rule is named, and only the two names
    seen = {}
    monkeypatch.setattr(mod, "supervise", lambda command, out, **options: seen.update(options) or {
        "status": "refused:out_exists"})
    mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--require-ready", "core", "--", "true"])
    assert seen["swap_policy"] == "strict"
    mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--require-ready", "core", "--swap-policy", TRIAL,
              "--", "true"])
    assert seen["swap_policy"] == TRIAL
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--swap-policy", "relaxed", "--", "true"])
    capsys.readouterr()


def test_the_notice_is_there_before_the_launch_and_without_it_the_trial_rule_is_not_taken(mod, tmp_path,
                                                                                          monkeypatch) -> None:
    """Beta.2 fix14 (the review of 19 December 2026, findings 3 and 4). fix13 let the run go on under the trial rule
    when the notice could not be written ("changes no decision"): a page let pass was then known to nobody until the
    closing. The trial rule is now taken only when its warning can be delivered; else the run is under the strict
    rule, says so, and the page stops it."""
    seen = {}

    class Looking(Telemetry):
        def spawn(self, argv, stdout, stderr):
            seen["at_launch"] = json.loads((stdout.parent / "swap-notice.json").read_text())
            return super().spawn(argv, stdout, stderr)

    backend = Looking(ready_s=5.0, stop_s=2.0)
    mod.supervise(["sentinel", "run"], tmp_path / "quiet", backend=backend, duration_s=30.0, stop_grace_s=30.0,
                  ready_timeout_s=60.0, require_ready="core", say=lambda text: None, swap_policy=TRIAL,
                  delivery_inline=True)
    assert seen["at_launch"]["state"] == "watching" and seen["at_launch"]["warning"] is None
    assert seen["at_launch"]["pages_allowed"] == 1 and seen["at_launch"]["policy"] == TRIAL
    assert seen["at_launch"]["renewed"]["seq"] == 1
    assert json.loads((tmp_path / "quiet" / "swap-notice.json").read_text())["state"] == "watching"
    # the file cannot be written: the strict rule, said as such, and the page stops the run
    monkeypatch.setattr(mod.os, "replace", lambda *names: (_ for _ in ()).throw(OSError("read-only")))
    said = []
    backend = Telemetry(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "unwritable", backend=backend, duration_s=600.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=said.append,
                           swap_policy=TRIAL, delivery_inline=True)
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    policy = result["swap_policy"]
    assert (policy["requested"], policy["selected"], policy["fallback"]) == (TRIAL, "strict", "notice_not_written")
    assert "warnings" not in policy and result["limits"]["swap_counters"] == "unchanged"
    assert policy["delivery"]["notice"]["last_error"] == "replace_failed:OSError"
    assert not (tmp_path / "unwritable" / "swap-notice.json").exists()
    assert any("not taken: notice_not_written" in text for text in said)


# ---------------------------------------------------------------- beta.2 fix14: who stopped the run (finding 2)


def stopped(mod, tmp_path, name, *, interrupt_at=None, memory=(), policy=None, said=None):
    """A core run of up to 900 s whose operator presses Ctrl-C ``interrupt_at`` seconds after the launch (None: never)
    and whose memory changes as ``memory`` says; the runtime takes 2 s to stop."""
    backend = Telemetry(ready_s=5.0, stop_s=2.0, memory=memory)

    def interrupted() -> bool:
        return bool(interrupt_at is not None and backend.children
                    and backend.now - backend.children[0].started >= interrupt_at)

    options = {} if policy is None else {"swap_policy": policy, "delivery_inline": True}
    result = mod.supervise(["sentinel", "run"], tmp_path / name, backend=backend, duration_s=900.0, stop_grace_s=30.0,
                           ready_timeout_s=60.0, require_ready="core", step4_headroom=False, interrupted=interrupted,
                           say=(said.append if said is not None else lambda text: None), **options)
    return result, tmp_path / name


def test_a_page_swapped_in_while_the_run_shuts_down_after_ctrl_c_is_not_the_guards_stop(mod, tmp_path) -> None:
    """The review's finding 2, at the guard: Ctrl-C at 720 s, one page swapped in during the shutdown. The record
    says who asked for the stop (the operator), that the condition came after that request, and when each was."""
    result, _ = stopped(mod, tmp_path, "ctrl-c-then-page", interrupt_at=720.0, memory=((721.0, {"pswpin": 5205}),))
    assert result["status"] == "operator_interrupt" and result["stop"]["requested_by"] == "operator_interrupt"
    assert 720.0 <= result["stop"]["requested_at_s"] < 720.21
    guard = result["guard"]
    assert guard["trigger"]["stop"] == "swap_counter_change" and guard["trigger_after_stop_request"] is True
    assert 721.0 <= guard["trigger_after_launch_s"] < 721.21 and "interrupt_after_request_s" not in result["stop"]
    assert result["child"]["returncode"] == 0 and result["cleanup_clear"] is True


def test_ctrl_c_after_the_guards_stop_and_in_the_same_reading_keeps_both(mod, tmp_path) -> None:
    """The reverse order, and both at once: the guard's stop is the first cause and stays the status; the operator's
    own stop is kept beside it with its time."""
    result, _ = stopped(mod, tmp_path, "page-then-ctrl-c", interrupt_at=101.0, memory=((100.0, {"pswpin": 5205}),))
    assert result["status"] == "guard_stop" and result["stop"]["requested_by"] == "guard_stop"
    assert 100.0 <= result["stop"]["requested_at_s"] < 100.21
    assert 101.0 <= result["stop"]["interrupt_after_request_s"] < 101.21
    assert result["guard"]["trigger_after_stop_request"] is False
    assert result["guard"]["trigger_after_launch_s"] == result["stop"]["requested_at_s"]
    result, _ = stopped(mod, tmp_path, "both-at-once", interrupt_at=100.0, memory=((100.0, {"pswpin": 5205}),))
    assert result["status"] == "guard_stop" and result["guard"]["trigger_after_stop_request"] is False
    assert result["stop"]["interrupt_after_request_s"] == result["stop"]["requested_at_s"]
    # an operator's stop with no condition at all says nothing of the guard
    result, _ = stopped(mod, tmp_path, "ctrl-c-alone", interrupt_at=50.0)
    assert result["status"] == "operator_interrupt" and result["guard"]["trigger"] is None
    assert "trigger_after_launch_s" not in result["guard"] and "interrupt_after_request_s" not in result["stop"]


def test_under_the_trial_rule_a_page_during_the_shutdown_is_a_warning_that_says_so(mod, tmp_path) -> None:
    said = []
    result, out = stopped(mod, tmp_path, "trial-ctrl-c-then-page", interrupt_at=100.0,
                          memory=((101.0, {"pswpin": 5205}),), policy=TRIAL, said=said)
    assert result["status"] == "operator_interrupt" and result["guard"]["trigger"] is None
    (warning,) = result["swap_policy"]["warnings"]
    assert warning["after_stop_request"] == "operator_interrupt" and 101.0 <= warning["after_launch_s"] < 101.21
    assert json.loads((out / "swap-notice.json").read_text())["state"] == "warned"
    # and a second page during the same shutdown is a condition, not a stop of the guard's
    result, _ = stopped(mod, tmp_path, "trial-two-pages-in-shutdown", interrupt_at=100.0,
                        memory=((100.6, {"pswpin": 5205}), (101.2, {"pswpin": 5206})), policy=TRIAL)
    assert result["status"] == "operator_interrupt" and result["guard"]["trigger_after_stop_request"] is True
    assert result["swap_policy"]["not_applied"] == "allowance_already_used"


# ---------------------------------------------------------------- beta.2 fix14: the warning reaches the operator (3, 4)


def test_the_notice_is_renewed_while_the_run_goes_on_and_says_when(mod, tmp_path) -> None:
    clock = iter(range(5000, 10**7))
    backend = Telemetry(ready_s=5.0, stop_s=2.0)
    result = mod.supervise(["sentinel", "run"], tmp_path / "renewed", backend=backend, duration_s=30.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=lambda text: None,
                           swap_policy=TRIAL, delivery_inline=True, mono=lambda: float(next(clock)))
    notice = json.loads((tmp_path / "renewed" / "swap-notice.json").read_text())
    stats = result["swap_policy"]["delivery"]["notice"]
    assert notice["state"] == "watching" and notice["renewed"]["seq"] == stats["written"] >= 15  # 37 s, every 2 s
    assert stats == {"renew_every_s": 2.0, "written": notice["renewed"]["seq"], "failed": 0, "last_error": None}
    assert notice["renewed"]["mono_s"] >= 5000.0 and notice["renewed"]["utc"] == backend.utc()
    assert notice["renewed"]["boot_id"] == mod.boot_id()
    # (beta.2 fix15: the rule's line, and the line that says supervision is live)
    assert result["swap_policy"]["delivery"]["operator"] == {"stream": "stderr", "lines": 2, "failed": 0,
                                                             "last_error": None}
    assert notice["supervision"] == {"live": True, "why": None} and notice["allowance"] is None


def test_the_reviews_case_a_failed_warning_update_never_leaves_no_page_has_been_let_pass(mod, tmp_path,
                                                                                         monkeypatch) -> None:
    """The review's finding 3 as it was found, through the guard as a launch runs it (its own worker, no option of
    this batch): the first notice is written, a page is let pass, and putting the new notice in place fails. What
    the dashboard's reader then makes of the folder must not say that no page has been let pass. On fix13 the first
    notice stayed and the page said "No page has been let pass in this run." beside a recorded warning."""
    from sentinel import guard_notice

    class Later(Telemetry):
        def spawn(self, argv, stdout, stderr):  # the folder stops taking the notice once the runtime is launched
            monkeypatch.setattr(mod.os, "replace", lambda *names: (_ for _ in ()).throw(PermissionError("no")))
            return super().spawn(argv, stdout, stderr)

    backend = Later(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "review", backend=backend, duration_s=120.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=lambda text: None,
                           swap_policy=TRIAL)
    monkeypatch.undo()
    assert len(result["swap_policy"]["warnings"]) == 1  # the page was let pass, and recorded
    text = " ".join(sentence for _, sentence in guard_notice.page_notes(
        guard_notice.GuardNotice(tmp_path / "review" / "swap-notice.json").view()))
    assert "No page ha" not in text, text
    assert "could not be read" in text and "is not known here" in text


class FailingLater(Telemetry):
    """The run's folder stops taking writes once the runtime has been launched: ``broken`` names what fails then."""

    def __init__(self, mod, monkeypatch, broken, **script) -> None:
        super().__init__(**script)
        self.mod, self.monkeypatch, self.broken = mod, monkeypatch, broken

    def spawn(self, argv, stdout, stderr):
        def fails(*names, **more):
            raise PermissionError("the folder takes no writes")

        if "replace" in self.broken:
            self.monkeypatch.setattr(self.mod.os, "replace", fails)
        if "unlink" in self.broken:
            self.monkeypatch.setattr(Path, "unlink", fails)
        if "write" in self.broken:
            self.monkeypatch.setattr(Path, "write_text", fails)
        return super().spawn(argv, stdout, stderr)


@pytest.mark.parametrize("broken", [("replace",), ("write",)])
def test_a_warning_whose_notice_cannot_be_written_takes_the_old_notice_away(mod, tmp_path, monkeypatch, broken) -> None:
    """The review's finding 3: the first notice was written ("no page has been let pass"); then a page is let pass
    and the update fails (the partial file cannot be written, or cannot be put in place). The old notice is taken
    away, so its reader says "could not be read". CORRECTED in beta.2 fix15 (the review of 20 December 2026, finding
    4): fix14 let the run go on because the operator's line had been written; a line written proves nobody read it,
    and a dashboard that cannot be told cannot acknowledge. The allowance is withdrawn, the terminal says so, and the
    next reading stops the run as the strict rule would have."""
    said = []
    backend = FailingLater(mod, monkeypatch, broken, ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "failed", backend=backend, duration_s=120.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=said.append,
                           swap_policy=TRIAL, delivery_inline=True)
    monkeypatch.undo()
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert result["swap_policy"]["not_applied"] == "warning_notice_not_written"
    (warning,) = result["swap_policy"]["warnings"]
    assert warning["delivered"] == {"notice": False, "operator": True}
    assert warning["verdict"] == "warning_notice_not_written"
    stats = result["swap_policy"]["delivery"]["notice"]
    assert stats["failed"] >= 1 and stats["last_error"] == f"{broken[0]}_failed:PermissionError"
    assert not (tmp_path / "failed" / "swap-notice.json").exists()  # never the notice of before the page
    warned = [text for text in said if "SWAP WARNING" in text]
    assert len(warned) == 2 and "PROVISIONAL" in warned[0], warned
    assert warned[1] == ("SWAP WARNING NOT DELIVERED (the dashboard's notice could not be written): the allowance is "
                         "withdrawn and the run is being stopped as the strict rule stops it.")


def test_a_notice_that_can_be_neither_replaced_nor_removed_is_read_as_not_renewed(mod, tmp_path, monkeypatch) -> None:
    """Cleanup fails too: the notice of before the page stays in the folder. It carries the moment of its latest
    renewal, and its reader says "not renewed" after ``STALE_AFTER_S``; it never says that no page has been let pass
    once that time is over."""
    from sentinel import guard_notice

    clock = [5000.0]
    backend = FailingLater(mod, monkeypatch, ("replace", "unlink"), ready_s=5.0, stop_s=2.0,
                           memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "stuck", backend=backend, duration_s=120.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=lambda text: None,
                           swap_policy=TRIAL, delivery_inline=True, mono=lambda: clock[0])
    monkeypatch.undo()
    # (beta.2 fix15: the notice could not be written, so the allowance was withdrawn and the run stopped)
    assert result["status"] == "guard_stop" and len(result["swap_policy"]["warnings"]) == 1
    stats = result["swap_policy"]["delivery"]["notice"]
    assert stats["last_error"] == "replace_failed:PermissionError;remove_failed:PermissionError"
    stale = json.loads((tmp_path / "stuck" / "swap-notice.json").read_text())
    assert stale["state"] == "watching" and stale["renewed"] == {"boot_id": mod.boot_id(), "mono_s": 5000.0,
                                                               "utc": backend.utc(), "seq": 1}
    reader = guard_notice.GuardNotice(tmp_path / "stuck" / "swap-notice.json", mono=lambda: clock[0])
    assert reader.view()["current"] is True  # at the very moment it was written
    clock[0] += guard_notice.STALE_AFTER_S + 0.5
    text = " ".join(sentence for _, sentence in guard_notice.page_notes(reader.view()))
    assert "has not been renewed for 10.5 s" in text and "NOT KNOWN here" in text and "No page ha" not in text


def test_a_warning_that_reaches_neither_the_terminal_nor_the_notice_takes_the_allowance_back(mod, tmp_path,
                                                                                         monkeypatch) -> None:
    """Fail closed: the page was let pass, and nobody could be told. The allowance is taken back, and the next
    reading stops the run as the strict rule would have: a swap-counter stop, with why the trial rule did not
    apply."""
    said = []

    def say(text: str) -> None:
        if "SWAP WARNING" in text:
            raise BrokenPipeError("the terminal is gone")
        said.append(text)

    backend = FailingLater(mod, monkeypatch, ("replace",), ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "nobody", backend=backend, duration_s=600.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=say, swap_policy=TRIAL,
                           delivery_inline=True)
    monkeypatch.undo()
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert 60.0 <= result["stop"]["requested_at_s"] < 60.5  # on the reading after the one that showed the page
    policy = result["swap_policy"]
    # (beta.2 fix15: the label says which delivery failed; the terminal's failure is named first)
    assert policy["not_applied"] == "warning_not_written_to_the_terminal" and len(policy["warnings"]) == 1
    assert policy["warnings"][0]["delivered"] == {"notice": False, "operator": False}
    assert policy["warnings"][0]["verdict"] == "warning_not_written_to_the_terminal"
    assert policy["delivery"]["operator"]["last_error"] == "write_failed:BrokenPipeError"
    assert not (tmp_path / "nobody" / "swap-notice.json").exists()


def test_the_operators_stream_is_a_file_given_by_the_launcher_and_must_take_the_first_line(mod, tmp_path) -> None:
    """The launcher gives its own terminal's place. Fixed lines go there: when the rule is taken, when supervision
    becomes live, at the warning (provisional) and when the dashboard acknowledges it (beta.2 fix15: two lines
    before); the rest of what the guard says stays in its own console. A place that cannot be opened is no channel:
    the strict rule, and the notice written a moment before is taken away again. (The stand-in of this file says
    that the stream is a connected terminal; that a plain file is none is test_guard_supervision.py's.)"""
    terminal, console = tmp_path / "terminal.txt", []
    terminal.write_text("")
    backend = Telemetry(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "given", backend=backend, duration_s=120.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=console.append,
                           swap_policy=TRIAL, operator_notice=terminal, delivery_inline=True)
    lines = terminal.read_text().splitlines()
    assert len(lines) == 4 and lines[0].startswith("Memory guard: the SUPERVISED TRIAL swap rule is in force")
    assert lines[1].startswith("Memory guard: supervision is live")
    assert lines[2].startswith("\aSWAP WARNING (supervised trial rule, PROVISIONAL): pswpin 5204 -> 5205 at 60.")
    assert lines[3].startswith("SWAP WARNING acknowledged by the dashboard: the run goes on.")
    assert all(ord(ch) < 128 for line in lines for ch in line)
    assert result["swap_policy"]["delivery"]["operator"] == {"stream": "given", "lines": 4, "failed": 0,
                                                             "last_error": None}
    assert sum("SWAP WARNING" in text for text in console) == 1  # the guard's own console keeps the line as well
    assert result["swap_policy"]["warnings"][0]["delivered"] == {"notice": True, "operator": True}
    backend = Telemetry(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    result = mod.supervise(["sentinel", "run"], tmp_path / "nowhere", backend=backend, duration_s=120.0,
                           stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=lambda text: None,
                           swap_policy=TRIAL, operator_notice=tmp_path / "no-such-folder" / "fd", delivery_inline=True)
    assert result["status"] == "guard_stop"
    assert (result["swap_policy"]["selected"], result["swap_policy"]["fallback"]) == ("strict",
                                                                                      "operator_stream_not_writable")
    assert result["swap_policy"]["delivery"]["operator"]["last_error"] == "open_failed:FileNotFoundError"
    assert not (tmp_path / "nowhere" / "swap-notice.json").exists()


@pytest.mark.parametrize("reader", ["slow", "gone"])
def test_a_reader_that_is_slow_or_gone_is_a_failed_delivery_and_never_a_held_up_reading(mod, tmp_path, reader) -> None:
    """The operator's stream is a pipe whose reader stops reading (its buffer is full) or has gone away when the page
    is let pass. The line is not written and nothing waits for it. CORRECTED in beta.2 fix15 (the review of 20
    December 2026, finding 4: "withdraw when the terminal write fails"): fix14 let the run go on because the
    dashboard's notice had been written. Now the allowance is withdrawn and the next reading stops the run as the
    strict rule would have; no reading is held up, and the record says the terminal did not take the line."""
    import fcntl
    import os

    fifo = tmp_path / "terminal.fifo"
    os.mkfifo(fifo)
    read_end = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)

    class Reader(Telemetry):
        def spawn(self, argv, stdout, stderr):  # after the first line was taken, before the page
            os.read(read_end, 65536)
            if reader == "gone":
                os.close(read_end)
            else:
                filler = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                size = fcntl.fcntl(filler, fcntl.F_GETPIPE_SZ)
                os.write(filler, b"x" * size)  # nobody reads: the pipe is full
                self.filler = filler
            return super().spawn(argv, stdout, stderr)

    backend = Reader(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    try:
        result = mod.supervise(["sentinel", "run"], tmp_path / reader, backend=backend, duration_s=120.0,
                               stop_grace_s=30.0, ready_timeout_s=60.0, require_ready="core", say=lambda text: None,
                               swap_policy=TRIAL, operator_notice=fifo, delivery_inline=True)
    finally:
        for descriptor in ([] if reader == "gone" else [read_end, backend.filler]):
            os.close(descriptor)
    assert result["status"] == "guard_stop" and result["guard"]["largest_gap_s"] <= 0.2
    assert result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert 60.0 <= result["stop"]["requested_at_s"] < 60.5  # on the reading after the one that showed the page
    assert result["swap_policy"]["not_applied"] == "warning_not_written_to_the_terminal"
    assert result["swap_policy"]["warnings"][0]["delivered"] == {"notice": True, "operator": False}
    assert result["swap_policy"]["warnings"][0]["verdict"] == "warning_not_written_to_the_terminal"
    operator = result["swap_policy"]["delivery"]["operator"]
    assert operator["lines"] == 1 and operator["failed"] >= 2  # only the first line was taken
    assert operator["last_error"] == ("write_failed:BlockingIOError" if reader == "slow" else
                                      "write_failed:BrokenPipeError")
    assert json.loads((tmp_path / reader / "swap-notice.json").read_text())["state"] == "warned"


def test_the_guards_own_failure_after_a_warning_leaves_the_warned_notice_and_stops_what_it_started(mod, tmp_path) -> None:
    """The crash path: the guard fails after it has let a page pass. What it started is stopped as before; the
    notice it wrote says "warned" and is not renewed any more, which its reader says after ``STALE_AFTER_S``."""
    backend = Telemetry(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),), guard_fails_at=None)

    class Failing(Telemetry):
        def sample(self):
            if self.children and self.now - self.children[0].started >= 70.0:
                raise RuntimeError("the guard's own failure")
            return super().sample()

    backend = Failing(ready_s=5.0, stop_s=2.0, memory=((60.0, {"pswpin": 5205}),))
    with pytest.raises(RuntimeError):
        mod.supervise(["sentinel", "run"], tmp_path / "crash", backend=backend, duration_s=600.0, stop_grace_s=30.0,
                      ready_timeout_s=60.0, require_ready="core", say=lambda text: None, swap_policy=TRIAL,
                      delivery_inline=True)
    assert backend.children[0].signals[0] == signal.SIGINT  # what it started does not go on without it
    notice = json.loads((tmp_path / "crash" / "swap-notice.json").read_text())
    assert notice["state"] == "warned" and notice["warning"]["pswpin"] == 5205


def test_the_operators_place_is_named_only_with_the_trial_rule(mod, tmp_path, monkeypatch, capsys) -> None:
    seen = {}
    monkeypatch.setattr(mod, "supervise", lambda command, out, **options: seen.update(options) or {
        "status": "refused:out_exists"})
    mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--require-ready", "core", "--swap-policy", TRIAL,
              "--operator-notice", "/proc/1/fd/2", "--", "true"])
    assert seen["operator_notice"] == Path("/proc/1/fd/2") and seen["swap_policy"] == TRIAL
    mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--require-ready", "core", "--", "true"])
    assert seen["operator_notice"] is None and seen["swap_policy"] == "strict"
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--operator-notice", "/dev/null", "--", "true"])
    capsys.readouterr()
