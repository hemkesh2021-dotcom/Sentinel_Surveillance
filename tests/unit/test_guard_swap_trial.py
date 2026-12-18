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
    monkeypatch.syspath_prepend(str(RUNNERS))
    return importlib.import_module("step5_guard")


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
    options = {} if policy is None else {"swap_policy": policy}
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
    assert (notice["schema"], notice["policy"], notice["state"]) == ("sentinel-guard-swap-notice/1", TRIAL, "warned")
    assert notice["warning"]["pswpin_baseline"] == before and notice["warning"]["pswpin"] == before + 1
    assert notice["warning"]["pswpout_unchanged"] is True and notice["warning"]["mem_available_bytes"] == 5_270_000_000
    # said aloud once at the launch and once at the warning
    assert said[0].startswith(f"swap rule: {TRIAL}") and sum("SWAP WARNING" in text for text in said) == 1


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
                                        "peak_pressure_bytes", "samples", "trigger", "trigger_after_stop_request"]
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


def test_the_notice_is_there_before_the_launch_and_a_notice_that_cannot_be_written_changes_no_decision(
        mod, tmp_path, monkeypatch) -> None:
    seen = {}

    class Looking(Telemetry):
        def spawn(self, argv, stdout, stderr):
            seen["at_launch"] = json.loads((stdout.parent / "swap-notice.json").read_text())
            return super().spawn(argv, stdout, stderr)

    backend = Looking(ready_s=5.0, stop_s=2.0)
    mod.supervise(["sentinel", "run"], tmp_path / "quiet", backend=backend, duration_s=30.0, stop_grace_s=30.0,
                  ready_timeout_s=60.0, require_ready="core", say=lambda text: None, swap_policy=TRIAL)
    assert seen["at_launch"]["state"] == "watching" and seen["at_launch"]["warning"] is None
    assert seen["at_launch"]["pages_allowed"] == 1 and seen["at_launch"]["policy"] == TRIAL
    assert json.loads((tmp_path / "quiet" / "swap-notice.json").read_text())["state"] == "watching"
    # the file cannot be written: the rule decides as it would, and the result holds the warning
    monkeypatch.setattr(mod.os, "replace", lambda *names: (_ for _ in ()).throw(OSError("read-only")))
    result, _, out = guarded(mod, tmp_path, "unwritable", policy=TRIAL, memory=((60.0, {"pswpin": 5205}),))
    assert result["status"] == "duration_stop" and len(result["swap_policy"]["warnings"]) == 1
    assert not (out / "swap-notice.json").exists()
