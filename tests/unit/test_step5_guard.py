"""Checklist step 5's guarded wrapper (D59): the existing memory guard around `sentinel run`, a bounded duration, the
runtime's own Ctrl-C path, leftover cleanup and numbers-only evidence. Fake backends; one real subprocess."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import signal
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks/runner"
GB = 1_000_000_000
HEALTHY = {"MemTotal": 7_990_009_856, "MemFree": 4 * GB, "MemAvailable": 5 * GB, "pswpin": 8, "pswpout": 22}
REFUSAL = ("scene_not_admitted: llama-lfm2-vl-scene: resource profile step4cand-demo-20261007T090339Z measured memory "
           "policy (THP workload_disabled, model-file release post_load), not the runtime's (THP system, model-file "
           "release none)")
STARTING = {"run": "starting", "startup": {
    "memory_policy": {"thp": "workload_disabled", "model_file_release": "post_load"},
    "thp_scope": {"before_launch": {"runtime": 1}, "llama_ready": {"runtime": 1, "scene_server": 1},
                  "workload_verified": {"runtime": 0, "scene_server": 1}},
    "thp_disable": {"verified": True, "reason": None, "set_rc": 0, "thp_enabled": 0, "t_mono": 1.0},
    "releases": {"scene": {"files": {"llm": {"result": "returned_0", "bytes": 1}, "mmproj": {"result": "returned_0"}}},
                 "detector": {"files": {"engine": {"result": "returned_0"}}}},
    "scene_server": {"state": "ready", "problem": None, "layers": "17/17", "vision_on_gpu": True},
    "scene_problem": None, "detector_problem": None, "notifier_problems": {},
    "status_page": "http://127.0.0.1:18090/"}}
STOPPED = {"run": "stopped", "shutdown": {"stopped": {"capture": True, "scene_server": True}, "all_stopped": True,
                                          "signals_not_recorded": 0}, "database_closed": True}


@pytest.fixture
def mod(monkeypatch):
    monkeypatch.syspath_prepend(str(RUNNERS))
    return importlib.import_module("step5_guard")


class FakeChild:
    """A scripted runtime: ready after ``ready_s``, stops ``stop_s`` after SIGINT, or exits at ``exit_s``."""

    def __init__(self, backend, argv, stdout: Path, stderr: Path) -> None:
        self.b, self.stdout, self.stderr = backend, stdout, stderr
        self.pid, self.argv = 4242, argv
        self.started = backend.now
        self.rc = None
        self.stop_at = None
        self.alive_group = True
        self.signals = []
        stdout.write_bytes(b"")
        stderr.write_bytes(b"")
        self.ready_written = False

    def _write(self, item) -> None:
        with open(self.stdout, "a") as handle:
            handle.write((item if isinstance(item, str) else json.dumps(item)) + "\n")

    def poll(self):
        b = self.b
        age = b.now - self.started
        if self.rc is None:
            if b.script.get("exit_s") is not None and age >= b.script["exit_s"]:
                if b.script.get("stderr"):
                    self.stderr.write_text(b.script["stderr"] + "\n")
                self.rc, self.alive_group = b.script.get("exit_rc", 1), False
            elif b.script.get("ready_s") is not None and age >= b.script["ready_s"] and not self.ready_written:
                for line in b.script.get("noise", ()):
                    self._write(line)
                self._write(b.script.get("starting", STARTING))
                self.ready_written = True
            if self.stop_at is not None and b.now >= self.stop_at:
                self._write(STOPPED)
                self.rc, self.alive_group = 0, False
        return self.rc

    def signal(self, signum) -> None:
        self.signals.append(signum)
        if signum == signal.SIGINT and self.stop_at is None and self.b.script.get("stop_s") is not None:
            self.stop_at = self.b.now + self.b.script["stop_s"]

    def signal_group(self, signum) -> bool:
        self.signals.append(("group", signum))
        if signum == signal.SIGKILL:
            self.alive_group = False
            self.rc = -9 if self.rc is None else self.rc
        return self.alive_group

    def group_alive(self) -> bool:
        return self.alive_group


class FakeBackend:
    """``processes``: what else runs once the runtime has been launched, each a dict with ``pid``, ``start``,
    ``owned`` (this run started it, or somebody else did), ``appears`` (seconds after launch, or ``after_exit``),
    ``term_s`` and ``kill_s`` (how long after SIGTERM or SIGKILL it has gone; None: that signal is ignored) and
    ``comm`` (llama-server unless given). ``orphan_after_exit`` is one owned llama-server left by the runtime."""

    def __init__(self, **script) -> None:
        self.now = 100.0
        self.script = script
        self.children = []
        self.signalled = []  # (pid, signal, seconds after launch): every signal sent to anything but the runtime
        self.llama = list(script.get("llama_before", ()))
        self.fetched = []
        self.processes = [dict(item) for item in script.get("processes", ())]
        if script.get("orphan_after_exit"):
            self.processes.append({"pid": 5151, "start": 900, "owned": True})
        self.owning = self.disowned = 0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def utc(self):
        return "2026-10-07T12:00:00Z"

    def sample(self):
        values = dict(HEALTHY)
        for at, changes in self.script.get("memory", ()):
            if self.children and self.now - self.children[0].started >= at:
                values.update(changes)
        fail_at = self.script.get("guard_fails_at")
        if fail_at is not None and self.children and self.now - self.children[0].started >= fail_at:
            raise RuntimeError("the guard's own failure")
        return {"t_mono": self.now, **values}

    def spawn(self, argv, stdout, stderr):
        assert self.owning == 1 and self.disowned == 0  # ownership is set up before anything is launched
        child = FakeChild(self, argv, stdout, stderr)
        self.children.append(child)
        return child

    def _running(self, item) -> bool:
        if not self.children:
            return False
        appears = item.get("appears", "after_exit")
        shown = (self.children[0].rc is not None if appears == "after_exit"
                 else self.now - self.children[0].started >= appears)
        return shown and not (item.get("gone_at") is not None and self.now >= item["gone_at"])

    @staticmethod
    def _info(item) -> dict:
        return {"pid": item["pid"], "start": item["start"], "comm": item.get("comm", "llama-server")}

    def llama_pids(self):
        if not self.children:
            return self.llama
        return sorted(item["pid"] for item in self.processes
                      if self._running(item) and item.get("comm", "llama-server") == "llama-server")

    def own(self):
        self.owning += 1
        return self.script.get("own_problem")

    def disown(self):
        self.disowned += 1

    def owned(self):
        return [self._info(item) for item in self.processes if item["owned"] and self._running(item)]

    def unresolved_servers(self):
        return [self._info(item) for item in self.processes if not item["owned"] and self._running(item)
                and item.get("comm", "llama-server") == "llama-server"]

    def signal(self, info, signum):
        self.signalled.append((info["pid"], signum, round(self.now - self.children[0].started, 1)))
        for item in self.processes:  # the real backend sends only to a process this run owns, still that process
            if item["owned"] and self._running(item) and (item["pid"], item["start"]) == (info["pid"], info["start"]):
                delay = item.get("term_s", 0.3) if signum == signal.SIGTERM else item.get("kill_s", 0.1)
                if delay is not None:
                    item["gone_at"] = min(item.get("gone_at", float("inf")), self.now + delay)
                return True
        return False

    def listeners(self):
        return list(self.script.get("listeners", ()))

    def fetch(self):
        self.fetched.append(self.now)
        return "saved", b'{"runtime": {"state": "running"}}'

    def thp_self(self):
        return self.script.get("thp", 1)


def run(mod, tmp_path, backend, **kwargs):
    out = tmp_path / "part"
    params = dict(duration_s=10.0, stop_grace_s=30.0, ready_timeout_s=60.0)
    params.update(kwargs)
    return mod.supervise(["sentinel", "run"], out, backend=backend, **params), out


@pytest.mark.parametrize(("script", "reason"), [
    ({"thp": 0}, "thp_enabled_not_1"),
    ({"llama_before": [77]}, "llama_server_running"),
    ({"listeners": [{"port": 18090, "family": "tcp", "scope": "loopback"}]}, "port_in_use"),
])
def test_preflight_refuses_before_anything_starts(mod, tmp_path, script, reason) -> None:
    backend = FakeBackend(ready_s=1, stop_s=1, **script)
    result, out = run(mod, tmp_path, backend)
    assert result["status"] == f"refused:{reason}" and backend.children == []
    assert out.is_dir() and list(out.iterdir()) == []  # the directory holds the refusal's result.json (main)


def test_preflight_refuses_an_existing_directory_and_a_guard_already_met(mod, tmp_path, monkeypatch) -> None:
    (tmp_path / "part").mkdir()
    backend = FakeBackend(ready_s=1, stop_s=1)
    assert run(mod, tmp_path, backend)[0]["status"] == "refused:out_exists"
    assert list((tmp_path / "part").iterdir()) == []
    (tmp_path / "part").rmdir()
    monkeypatch.setattr(backend, "sample", lambda: {"t_mono": 1.0, **HEALTHY, "MemAvailable": 1 * GB})
    assert run(mod, tmp_path, backend)[0]["status"] == "refused:memory_guard_already_met"
    assert backend.children == []


def test_the_duration_counts_from_readiness_and_stops_with_sigint_to_the_runtime_alone(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=40.0, stop_s=3.0)
    result, out = run(mod, tmp_path, backend, status_at=((5.0, "start"), (8.0, "end")))
    child = backend.children[0]
    assert child.signals == [signal.SIGINT]  # the runtime's Ctrl-C path; never its group, never llama-server
    assert result["status"] == "duration_stop" and result["child"]["returncode"] == 0
    assert result["stop"]["requested_by"] == "duration_elapsed" and not result["stop"]["forced"]
    assert 50.0 <= result["stop"]["requested_at_s"] <= 50.8 and 2.8 <= result["stop"]["exited_after_stop_s"] <= 3.4
    assert 40.0 <= result["child"]["ready_after_s"] <= 40.6  # seen on the next 0.2 s sample at most
    assert sorted(c["name"] for c in result["captures"]) == ["end", "start"]
    assert all(c["status"] == "saved" for c in result["captures"])
    assert json.loads((out / "status-start.json").read_text()) == {"runtime": {"state": "running"}}
    for capture in result["captures"]:  # beta.2 fix19: each saved capture is sealed with the SHA-256 of its bytes
        body = (out / f"status-{capture['name']}.json").read_bytes()
        assert capture["sha256"] == hashlib.sha256(body).hexdigest() and capture["bytes"] == len(body)
    assert result["guard"]["samples"] > 250 and result["guard"]["trigger"] is None
    assert result["guard"]["largest_gap_s"] <= 0.5 and result["guard"]["min_mem_available_bytes"] == 5 * GB
    assert (out / "guard.jsonl").read_text().count("\n") == result["guard"]["samples"]
    summary = result["run_output"]["starting"]
    assert summary["memory_policy"] == {"thp": "workload_disabled", "model_file_release": "post_load"}
    assert summary["thp_scope"]["workload_verified"] == {"runtime": 0, "scene_server": 1}
    assert summary["thp_disable"] == {"verified": True, "reason": None, "set_rc": 0, "thp_enabled": 0}
    assert summary["releases"] == {"scene": {"llm": "returned_0", "mmproj": "returned_0"},
                                   "detector": {"engine": "returned_0"}}
    assert summary["scene_server"]["state"] == "ready" and summary["scene_server"]["vision_on_gpu"] is True
    assert result["run_output"]["stopped"] == {"all_stopped": True, "stopped": {"capture": True, "scene_server": True},
                                               "database_closed": True, "signals_not_recorded": 0}
    assert result["run_output"]["non_json_lines"] == 0 and result["cleanup_clear"] is True
    assert "status_page" not in json.dumps(result)  # only the summarised keys are copied


def test_from_launch_counts_the_duration_and_the_offsets_from_launch(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=40.0, stop_s=1.0)
    result, _ = run(mod, tmp_path, backend, duration_s=60.0, from_launch=True, status_at=((30.0, "idle"),))
    assert 60.0 <= result["stop"]["requested_at_s"] <= 60.4
    assert 30.0 <= result["captures"][0]["taken_after_launch_s"] <= 30.4  # before readiness, as the operator timed it


def test_the_guard_stops_the_runtime_the_same_way_and_records_its_trigger(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=5.0, stop_s=2.0, memory=((20.0, {"MemTotal": 7_990_009_856,
                                                                    "MemAvailable": 3_100_000_000}),))
    result, _ = run(mod, tmp_path, backend, duration_s=600.0)
    assert result["status"] == "guard_stop" and backend.children[0].signals == [signal.SIGINT]
    assert result["guard"]["trigger"]["stop"] == "sampled_pressure_stop"
    assert result["guard"]["trigger_after_stop_request"] is False
    assert 20.0 <= result["stop"]["requested_at_s"] <= 20.4 and result["guard"]["peak_pressure_bytes"] >= 4_800_000_000


def test_a_swap_counter_change_is_a_guard_stop_as_in_step_4(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=5.0, stop_s=2.0, memory=((12.0, {"pswpout": 23}),))
    result, _ = run(mod, tmp_path, backend, duration_s=600.0)
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"


def test_a_runtime_that_refuses_exits_on_its_own_and_its_label_is_kept(mod, tmp_path) -> None:
    backend = FakeBackend(exit_s=2.0, exit_rc=1, stderr="some diagnostic\nrun: " + REFUSAL)
    result, out = run(mod, tmp_path, backend, duration_s=60.0, from_launch=True)
    assert result["status"] == "child_exited" and result["child"]["returncode"] == 1
    assert result["run_error_label"] == REFUSAL and result["stop"]["requested_by"] is None
    assert result["run_output"]["starting"] is None and backend.children[0].signals == []
    assert result["cleanup_clear"] is True and not (out / "sentinel.db").exists()


def test_a_runtime_that_ignores_the_stop_is_terminated_then_killed_after_the_grace(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=1.0)  # no stop_s: SIGINT is ignored
    result, _ = run(mod, tmp_path, backend, duration_s=5.0, stop_grace_s=20.0)
    signals = backend.children[0].signals
    assert signals[0] == signal.SIGINT and ("group", signal.SIGTERM) in signals and ("group", signal.SIGKILL) in signals
    assert result["status"] == "forced_stop" and result["stop"]["forced"] is True


def test_a_llama_server_left_after_exit_is_stopped_and_reported(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, orphan_after_exit=True)
    result, _ = run(mod, tmp_path, backend, duration_s=2.0)
    assert result["leftovers"]["llama_server_after_exit"] == 1 and result["leftovers"]["llama_server_left"] == 0
    assert [(pid, signum) for pid, signum, _ in backend.signalled] == [(5151, signal.SIGTERM)]
    assert result["leftovers"]["llama_server_unresolved"] == 0 and result["cleanup_clear"] is False
    assert result["status"] == "duration_stop" and backend.disowned == 1


UNRELATED = {"pid": 6262, "start": 950, "owned": False, "appears": 1.5}  # somebody else's, started during the run


def test_an_unrelated_llama_server_of_the_same_user_is_reported_and_never_signalled(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, processes=[UNRELATED])
    result, _ = run(mod, tmp_path, backend, duration_s=5.0)
    left = result["leftovers"]
    assert backend.signalled == [] and backend.children[0].signals == [signal.SIGINT]
    assert (left["llama_server_after_exit"], left["llama_server_left"], left["llama_server_unresolved"]) == (0, 0, 1)
    assert left["runtime_group_left"] is False
    assert result["status"] == "duration_stop" and result["cleanup_clear"] is False  # ended as usual; not clear
    # beside this run's own leftover: that one is stopped, the other still is not touched
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, orphan_after_exit=True, processes=[UNRELATED])
    result, _ = mod.supervise(["sentinel", "run"], tmp_path / "second", backend=backend, duration_s=5.0), None
    left = result["leftovers"]
    assert [(pid, signum) for pid, signum, _ in backend.signalled] == [(5151, signal.SIGTERM)]
    assert (left["llama_server_after_exit"], left["llama_server_left"], left["llama_server_unresolved"]) == (1, 0, 1)
    assert 6262 in backend.llama_pids() and 5151 not in backend.llama_pids()


def test_an_owned_llama_server_keeps_the_same_two_deadlines(mod, tmp_path) -> None:
    """SIGTERM at the runtime's exit, SIGKILL KILL_GRACE_S later, KILL_GRACE_S more to go: as before."""
    stubborn = {"pid": 5151, "start": 900, "owned": True, "term_s": None}  # ignores SIGTERM
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, processes=[stubborn, UNRELATED])
    result, _ = run(mod, tmp_path, backend, duration_s=5.0)
    (first, term, at_term), (second, kill, at_kill) = backend.signalled
    assert (first, term, second, kill) == (5151, signal.SIGTERM, 5151, signal.SIGKILL)
    assert mod.KILL_GRACE_S == 5.0 and 5.0 <= at_kill - at_term <= 5.2
    assert result["leftovers"]["llama_server_left"] == 0 and result["status"] == "duration_stop"
    immortal = {"pid": 5151, "start": 900, "owned": True, "term_s": None, "kill_s": None}
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, processes=[immortal])
    before = backend.now
    result, _ = mod.supervise(["sentinel", "run"], tmp_path / "second", backend=backend, duration_s=5.0), None
    assert [signum for _, signum, _ in backend.signalled] == [signal.SIGTERM, signal.SIGKILL]
    assert result["leftovers"]["llama_server_left"] == 1 and result["status"] == "cleanup_failed"
    assert backend.now - before <= 1.0 + 5.0 + 1.0 + 2 * 5.0 + 1.0  # readiness, duration, stop, both deadlines


def test_owned_processes_are_never_signalled_while_the_runtime_runs(mod, tmp_path) -> None:
    during = {"pid": 5151, "start": 900, "owned": True, "appears": 0.5}  # the runtime's own scene server
    helper = {"pid": 5152, "start": 901, "owned": True, "appears": 0.5, "comm": "python"}
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, processes=[during, helper])
    result, _ = run(mod, tmp_path, backend, duration_s=5.0)
    launched = [at for _, _, at in backend.signalled]
    assert launched and min(launched) >= 1.0 + 5.0 + 1.0  # only after the runtime's exit
    assert {pid for pid, _, _ in backend.signalled} == {5151}  # an owned process that is no llama-server: reported
    assert result["leftovers"]["runtime_group_left"] is True and result["status"] == "cleanup_failed"


@pytest.mark.parametrize(("script", "status"), [
    ({"exit_s": 2.0, "exit_rc": 1}, "child_exited"),  # the runtime fails on its own
    ({"ready_s": 1.0}, "forced_stop"),  # it ignores the stop: its group is terminated, then killed
    ({"ready_s": 1.0, "stop_s": 2.0, "memory": ((3.0, {"MemAvailable": 3_100_000_000}),)}, "guard_stop"),
])
def test_after_a_runtime_failure_only_this_runs_llama_server_is_stopped(mod, tmp_path, script, status) -> None:
    backend = FakeBackend(orphan_after_exit=True, processes=[UNRELATED], **script)
    result, _ = run(mod, tmp_path, backend, duration_s=60.0, from_launch=status == "child_exited", stop_grace_s=20.0)
    assert result["status"] == status
    assert [(pid, signum) for pid, signum, _ in backend.signalled] == [(5151, signal.SIGTERM)]
    left = result["leftovers"]
    assert (left["llama_server_after_exit"], left["llama_server_left"], left["llama_server_unresolved"]) == (1, 0, 1)
    assert result["cleanup_clear"] is False and backend.disowned == 1


def test_a_guard_failure_stops_what_the_run_started_and_nothing_else(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=1.0, stop_s=2.0, guard_fails_at=4.0, orphan_after_exit=True, processes=[UNRELATED])
    with pytest.raises(RuntimeError, match="the guard's own failure"):
        run(mod, tmp_path, backend, duration_s=600.0)
    child = backend.children[0]
    assert child.signals == [signal.SIGINT] and child.rc == 0  # the runtime's own clean stop, as for any stop
    assert [(pid, signum) for pid, signum, _ in backend.signalled] == [(5151, signal.SIGTERM)]
    assert backend.disowned == 1 and backend.llama_pids() == [6262]
    # a runtime that ignores the request: its group after the same grace, then this run's server
    backend = FakeBackend(ready_s=1.0, guard_fails_at=4.0, orphan_after_exit=True, processes=[UNRELATED])
    with pytest.raises(RuntimeError):
        mod.supervise(["sentinel", "run"], tmp_path / "second", backend=backend, duration_s=600.0, stop_grace_s=20.0)
    child = backend.children[0]
    assert child.signals == [signal.SIGINT, ("group", signal.SIGTERM), ("group", signal.SIGKILL)]
    assert 4.0 + 20.0 <= backend.signalled[0][2] <= 4.0 + 20.0 + 5.0 + 1.5
    assert [(pid, signum) for pid, signum, _ in backend.signalled] == [(5151, signal.SIGTERM)]


def test_the_evidence_profile_knows_every_leftover_field_the_guard_writes(mod, tmp_path) -> None:
    evidence = importlib.import_module("face_evidence")
    result, _ = run(mod, tmp_path, FakeBackend(ready_s=1.0, stop_s=1.0, processes=[UNRELATED]), duration_s=2.0)
    assert sorted(result["leftovers"]) == ["listeners_after", "llama_server_after_exit", "llama_server_left",
                                           "llama_server_unresolved", "runtime_group_left"]
    assert all(evidence.RESULT.known(f"leftovers.{name}") for name in result["leftovers"])
    assert all(type(result["leftovers"][name]) is int for name in result["leftovers"] if name.startswith("llama"))
    refused = FakeBackend(ready_s=1.0, stop_s=1.0, own_problem="ownership_unavailable")
    status = mod.supervise(["sentinel", "run"], tmp_path / "refused", backend=refused, duration_s=1.0)["status"]
    assert status == "refused:ownership_unavailable" and evidence.GUARD_STATUS.fit(status)[0] is True


def test_without_ownership_nothing_is_launched(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, own_problem="ownership_unavailable", processes=[UNRELATED])
    result, out = run(mod, tmp_path, backend)
    assert result["status"] == "refused:ownership_unavailable" and backend.children == []
    assert backend.signalled == [] and backend.disowned == 1 and list(out.iterdir()) == []
    backend = FakeBackend(ready_s=1.0, stop_s=1.0, thp=0)  # an earlier refusal never reaches the ownership step
    assert mod.supervise(["sentinel", "run"], tmp_path / "other", backend=backend,
                         duration_s=1.0)["status"] == "refused:thp_enabled_not_1"
    assert backend.owning == 0 and backend.disowned == 1


def test_readiness_has_a_bound_and_an_operator_interrupt_stops_cleanly(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=None, stop_s=1.0)
    result, _ = run(mod, tmp_path, backend, duration_s=60.0, ready_timeout_s=30.0)
    assert result["status"] == "ready_timeout" and 30.0 <= result["stop"]["requested_at_s"] <= 30.4
    backend = FakeBackend(ready_s=1.0, stop_s=1.0)
    calls = {"n": 0}

    def interrupted():
        calls["n"] += 1
        return calls["n"] > 20

    result, _ = mod.supervise(["sentinel", "run"], tmp_path / "second", backend=backend, duration_s=60.0,
                              interrupted=interrupted), None
    assert result["status"] == "operator_interrupt" and backend.children[0].signals == [signal.SIGINT]


def test_listeners_are_classified_by_scope_without_addresses(mod, tmp_path) -> None:
    net = tmp_path / "net"
    net.mkdir()
    head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    (net / "tcp").write_text(head + "".join(f"   0: {local} 00000000:0000 {state} 0 0 0 0 0 0\n" for local, state in (
        ("0100007F:46AA", "0A"),  # 127.0.0.1:18090
        ("00000000:46A1", "0A"),  # 0.0.0.0:18081
        ("6400A8C0:46AA", "0A"),  # another address:18090
        ("0100007F:46AA", "01"),  # established, not a listener
        ("0100007F:0016", "0A"),  # another port
    )))
    (net / "tcp6").write_text(head + "".join(f"   0: {local} {'0' * 32}:0000 0A 0 0 0 0 0 0\n" for local in (
        "00000000000000000000000001000000:46AA",  # ::1
        "00000000000000000000000000000000:46A1",  # ::
        "0000000000000000FFFF00000100007F:46AA",  # ::ffff:127.0.0.1
    )))
    found = mod.listeners(net)
    assert found == [
        {"port": 18081, "family": "tcp", "scope": "any"}, {"port": 18081, "family": "tcp6", "scope": "any"},
        {"port": 18090, "family": "tcp", "scope": "loopback"}, {"port": 18090, "family": "tcp", "scope": "other"},
        {"port": 18090, "family": "tcp6", "scope": "loopback"}, {"port": 18090, "family": "tcp6", "scope": "loopback"},
    ]
    assert "127.0.0.1" not in json.dumps(found) and mod.listeners(tmp_path / "missing") == []


def test_run_output_counts_non_json_lines_for_d48(mod, tmp_path) -> None:
    path = tmp_path / "run.jsonl"
    path.write_text("engine banner\n" + json.dumps(STARTING) + "\n" + json.dumps({"state": "running"}) + "\n")
    output = mod.read_run_output(path)
    assert (output["lines"], output["json_lines"], output["non_json_lines"]) == (3, 2, 1)
    assert output["starting"]["detector_problem"] is None and output["stopped"] is None


def test_the_command_line_validates_its_offsets_and_needs_a_command(mod, tmp_path, capsys) -> None:
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "10", "--status-at", "nope"])
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "3601", "--", "true"])
    with pytest.raises(SystemExit):  # the readiness wait keeps its 900 s bound (session 109)
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "3600", "--ready-timeout-s", "901", "--", "true"])
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "10"])
    assert not (tmp_path / "x").exists()


def test_a_real_runtime_stand_in_stops_on_sigint_and_leaves_nothing(mod, tmp_path, monkeypatch) -> None:
    """A real child process in its own session: SIGINT to it alone, its clean exit, numbers-only result.json."""
    script = tmp_path / "runtime.py"
    script.write_text(textwrap.dedent(f"""
        import json, signal, sys, time
        stop = []
        signal.signal(signal.SIGINT, lambda *_: stop.append(1))
        print("not json: a library banner", flush=True)
        print({json.dumps(json.dumps(STARTING))}, flush=True)
        while not stop:
            time.sleep(0.05)
        print({json.dumps(json.dumps(STOPPED))}, flush=True)
        sys.exit(0)
    """))

    class Backend(mod.SystemBackend):
        def sample(self):
            return {"t_mono": self.clock(), **HEALTHY}

        @staticmethod
        def llama_pids():
            return []

        def unresolved_servers(self):  # as llama_pids: whatever else this user runs is not this test's subject
            return []

        @staticmethod
        def listeners():
            return []

        @staticmethod
        def fetch():
            return "unavailable:URLError", b""

        @staticmethod
        def thp_self():
            return 1

    monkeypatch.setattr(mod, "SystemBackend", Backend)
    out = tmp_path / "part"
    code = mod.main(["--out", str(out), "--duration-s", "1", "--stop-grace-s", "10", "--status-at", "0.2:start",
                     "--", sys.executable, str(script)])
    result = json.loads((out / "result.json").read_text())
    assert code == 0 and result["status"] == "duration_stop" and result["child"]["returncode"] == 0
    assert result["run_output"]["non_json_lines"] == 1 and result["run_output"]["stopped"]["database_closed"] is True
    assert result["captures"][0]["status"] == "unavailable:URLError" and not (out / "status-start.json").exists()
    assert result["captures"][0]["sha256"] is None  # nothing was saved: nothing is sealed
    assert result["stop"]["exited_after_stop_s"] < 5 and result["cleanup_clear"] is True
    assert sorted(p.name for p in out.iterdir()) == ["guard.jsonl", "result.json", "run.err", "run.jsonl"]


FRESH_BOOT = {"MemTotal": 7_990_009_856, "MemFree": 5_600_000_000, "MemAvailable": 6_900_000_000, "pswpin": 8,
              "pswpout": 22}


@pytest.mark.parametrize(("changes", "admitted"), [
    ({}, True),
    ({"MemAvailable": 5_990_009_856}, False),  # pressure exactly 2.0 GB
    ({"MemFree": 3_499_999_999}, False),
    ({"MemAvailable": 3_999_999_999}, False),
])
def test_step4_headroom_refuses_before_launch_with_the_unchanged_admission_values(mod, tmp_path, monkeypatch,
                                                                                  changes, admitted) -> None:
    backend = FakeBackend(ready_s=1.0, stop_s=1.0)
    monkeypatch.setattr(backend, "sample", lambda: {"t_mono": backend.now, **FRESH_BOOT, **changes})
    result, out = run(mod, tmp_path, backend, duration_s=2.0, step4_headroom=True)
    if admitted:
        assert result["status"] == "duration_stop" and result["parameters"]["step4_headroom"] is True
    else:
        assert result["status"] == "refused:initial_headroom_refused" and backend.children == [] and out.is_dir()
        assert result["preflight_sample"]["MemFree"] == {**FRESH_BOOT, **changes}["MemFree"]  # recorded, numbers only


def test_a_refusal_records_the_sample_it_was_decided_on_and_not_a_later_one(mod, tmp_path, monkeypatch) -> None:
    """The independent review of 17 December 2026, finding 3: the launcher reports the guard's deciding reading. The
    guard recorded a sample it took after it had refused; memory moves, so that was another reading."""
    backend = FakeBackend(ready_s=1.0, stop_s=1.0)
    readings = iter([{"MemAvailable": 5_990_009_856},  # the one judged: memory in use exactly 2.0 GB
                     {"MemAvailable": 5_990_009_856 - 4096, "MemFree": 5_599_995_904}, {"MemFree": 5_599_991_808}])
    monkeypatch.setattr(backend, "sample", lambda: {"t_mono": backend.now, **FRESH_BOOT, **next(readings)})
    result, _ = run(mod, tmp_path, backend, duration_s=2.0, step4_headroom=True)
    assert result["status"] == "refused:initial_headroom_refused"
    judged = result["preflight_sample"]
    assert (judged["MemAvailable"], judged["MemFree"], judged["pressure_bytes"]) == (5_990_009_856, 5_600_000_000, 2_000_000_000)


def test_without_step4_headroom_only_the_guard_limits_apply_before_launch(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=1.0, stop_s=1.0)  # HEALTHY: pressure 2.99 GB, under the guard's 4.8 GB
    assert run(mod, tmp_path, backend, duration_s=2.0)[0]["status"] == "duration_stop"
    backend = FakeBackend(ready_s=1.0, stop_s=1.0)
    (tmp_path / "x").mkdir()
    assert run(mod, tmp_path / "x", backend, duration_s=2.0, step4_headroom=True)[0]["status"] == (
        "refused:initial_headroom_refused")


def test_main_saves_a_refusal_but_never_writes_into_an_existing_directory(mod, tmp_path, monkeypatch, capsys) -> None:
    class Refusing(FakeBackend):
        def __init__(self):
            super().__init__(thp=0)

    monkeypatch.setattr(mod, "SystemBackend", Refusing)
    out = tmp_path / "part"
    assert mod.main(["--out", str(out), "--duration-s", "5", "--", "true"]) == 1
    assert json.loads((out / "result.json").read_text())["status"] == "refused:thp_enabled_not_1"
    (out / "result.json").write_text("earlier evidence")
    monkeypatch.setattr(mod, "SystemBackend", lambda: FakeBackend())
    assert mod.main(["--out", str(out), "--duration-s", "5", "--", "true"]) == 1
    assert (out / "result.json").read_text() == "earlier evidence"


def test_cues_print_at_offsets_from_readiness_and_record_when(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=5, stop_s=1)
    said = []
    result, _ = run(mod, tmp_path, backend, duration_s=10.0,
                    cues=((0.0, "t0", "START THE STOPWATCH"), (4.0, "turn", "turn away"), (30.0, "late", "never")),
                    say=said.append)
    ready = result["child"]["ready_mono_s"]
    assert ready == pytest.approx(100.0 + result["child"]["ready_after_s"], abs=1e-6)
    assert [line.split("] ", 1)[1] for line in said] == ["START THE STOPWATCH", "turn away"]
    assert said[0].startswith("\a[0:00] ") and said[1].startswith("\a[0:04] ")
    t0, turn, late = result["cues"]
    assert t0["name"] == "t0" and 0 <= t0["printed_mono_s"] - ready < 0.25
    assert 4.0 <= turn["printed_mono_s"] - ready < 4.25
    assert late == {"name": "late", "at_s": 30.0, "printed_after_launch_s": None, "printed_mono_s": None}
    assert result["parameters"]["cues"] == [{"at_s": 0.0, "name": "t0"}, {"at_s": 4.0, "name": "turn"},
                                            {"at_s": 30.0, "name": "late"}]
    assert "START" not in json.dumps(result)  # cue texts are printed, not stored


def test_no_cue_before_readiness_and_none_without_cues(mod, tmp_path) -> None:
    said = []
    result, _ = run(mod, tmp_path, FakeBackend(stop_s=1), ready_timeout_s=3.0, cues=((0.0, "t0", "go"),),
                    say=said.append)
    assert said == [] and result["status"] == "ready_timeout" and result["cues"][0]["printed_mono_s"] is None
    (tmp_path / "plain").mkdir()
    plain, _ = run(mod, tmp_path / "plain", FakeBackend(ready_s=1, stop_s=1))
    assert plain["cues"] == [] and plain["parameters"]["cues"] == []


@pytest.mark.parametrize("bad", ["5:t0", "5::text", "x:t0:text", "5:t 0:text", "5:t0:" + "x" * 161,
                                 "5:t0:café", "3601:t0:late"])
def test_cue_arguments_are_checked(mod, bad) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        mod._cue_at(bad)
    assert mod._cue_at("120:k1:sit at the Mac, facing the camera") == (120.0, "k1", "sit at the Mac, facing the camera")
    # session 109: offsets up to the one-hour trial's duration
    assert mod._cue_at("3590:stop:stopping") == (3590.0, "stop", "stopping")
    assert mod._status_at("3585:end") == (3585.0, "end")


def test_the_starting_summary_keeps_the_face_fields(mod, tmp_path) -> None:
    path = tmp_path / "run.jsonl"
    startup = {**STARTING["startup"], "face": {"validation_run": True, "identities_enrolled": 1},
               "face_problem": None, "face_memory_before": {"MemFree": 5}, "releases": {
                   **STARTING["startup"]["releases"],
                   "face": {"files": {"facenet512_weights.h5": {"result": "returned_0"},
                                      "face_detection_yunet_2023mar.onnx": {"result": "returned_0"}}}}}
    path.write_text(json.dumps({"run": "starting", "startup": startup}) + "\n")
    starting = mod.read_run_output(path)["starting"]
    assert starting["face"] == {"validation_run": True, "identities_enrolled": 1} and starting["face_problem"] is None
    assert starting["releases"]["face"] == {"facenet512_weights.h5": "returned_0",
                                            "face_detection_yunet_2023mar.onnx": "returned_0"}


# ---------------------------------------------------------------- session 80: readiness before T0 (--require-ready)

TRACKER = {"conf": 0.4, "match_thresh": 0.8, "track_high_thresh": 0.25, "track_low_thresh": 0.1,
           "new_track_thresh": 0.25, "track_buffer": 30, "max_time_lost": 30, "fuse_score": True,
           "unconfirmed_thresh": 0.7, "shadow_conf": 0.1, "shadow_max_nms": 30000, "max_det": 300, "iou": 0.7}
BOUNDS = {"shadow_conf": 0.1, "max_records": 20000, "max_bytes": 32000000, "max_line_bytes": 4096, "max_det": 16,
          "max_shadow": 12, "max_lost": 8, "max_assign_tracks": 8, "max_assign_dets": 16}
# The device run trk-20261016T032337Z's starting line (its detector and face entries as sealed): the detector refused
# the diagnostic, the marker's tracker is null, and the session-79 guard then printed every cue against no detector.
DEVICE_NOT_READY = {"run": "starting", "startup": {
    **STARTING["startup"], "detector_problem": "diagnostic_unsupported (callback_order)",
    "face": {"validation_run": True, "identities_enrolled": 1, "tracking_diagnostic": {**BOUNDS, "tracker": None}},
    "face_problem": None}}
READY = {"run": "starting", "startup": {
    **STARTING["startup"],
    "face": {"validation_run": True, "identities_enrolled": 1, "tracking_diagnostic": {**BOUNDS, "tracker": TRACKER}},
    "face_problem": None}}
REQUIRE = "tracking_diagnostic"


def test_the_devices_starting_line_is_refused_before_t0_no_cue_printed_no_status_saved(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=5, stop_s=1, starting=DEVICE_NOT_READY)
    said = []
    result, out = run(mod, tmp_path, backend, duration_s=60.0, require_ready=REQUIRE, status_at=((2.0, "e1"),),
                      cues=((0.0, "t0", "T0 - leave the camera view now"), (4.0, "k1", "come back")), say=said.append)
    assert result["status"] == "readiness_refused" and result["stop"]["requested_by"] == "readiness_refused"
    assert result["readiness"] == {"required": REQUIRE, "met": False,
                                   "reason": "detector_problem:diagnostic_unsupported (callback_order)",
                                   "starting_after_s": result["stop"]["requested_at_s"]}
    assert 5.0 <= result["stop"]["requested_at_s"] < 5.5  # stopped on the tick that read the starting line
    assert backend.children[0].signals == [signal.SIGINT]  # the runtime's own Ctrl-C path, at once
    assert said == [] and all(c["printed_mono_s"] is None for c in result["cues"])
    assert "ready_mono_s" not in result["child"] and "ready_after_s" not in result["child"]
    assert [c["status"] for c in result["captures"]] == ["not_reached"] and backend.fetched == []
    assert result["child"]["returncode"] == 0 and result["cleanup_clear"] is True  # a clean exit, still refused
    assert result["run_output"]["starting"]["detector_problem"] == "diagnostic_unsupported (callback_order)"
    assert result["parameters"]["require_ready"] == REQUIRE and not (out / "status-e1.json").exists()


def test_readiness_met_counts_the_cues_from_the_starting_line_as_before(mod, tmp_path) -> None:
    backend = FakeBackend(ready_s=5, stop_s=1, starting=READY)
    said = []
    result, _ = run(mod, tmp_path, backend, duration_s=10.0, require_ready=REQUIRE,
                    cues=((0.0, "t0", "go"), (4.0, "k1", "sit")), say=said.append)
    assert result["status"] == "duration_stop" and result["stop"]["requested_by"] == "duration_elapsed"
    assert result["readiness"] == {"required": REQUIRE, "met": True, "reason": None,
                                   "starting_after_s": result["child"]["ready_after_s"]}
    assert [line.split("] ", 1)[1] for line in said] == ["go", "sit"]
    assert 0 <= result["cues"][0]["printed_mono_s"] - result["child"]["ready_mono_s"] < 0.25


def test_without_the_requirement_the_devices_starting_line_still_counts_as_ready(mod, tmp_path) -> None:
    said = []
    result, _ = run(mod, tmp_path, FakeBackend(ready_s=5, stop_s=1, starting=DEVICE_NOT_READY), duration_s=10.0,
                    cues=((0.0, "t0", "go"),), say=said.append)  # as the session-79 package ran it: unchanged
    assert result["status"] == "duration_stop" and len(said) == 1 and "readiness" not in result
    assert result["parameters"]["require_ready"] is None


@pytest.mark.parametrize(("startup", "reason"), [
    (None, "startup_missing"),
    (STARTING["startup"], "marker_missing"),
    ({**STARTING["startup"], "face": {"validation_run": True, "identities_enrolled": 1}}, "marker_missing"),
    (DEVICE_NOT_READY["startup"], "detector_problem:diagnostic_unsupported (callback_order)"),
    ({**READY["startup"], "detector_problem": "memfree_below_minimum"}, "detector_problem:memfree_below_minimum"),
    ({**READY["startup"], "face": {**READY["startup"]["face"], "tracking_diagnostic": {**BOUNDS, "tracker": None}}},
     "tracker_settings_missing"),
    ({**READY["startup"], "face": {**READY["startup"]["face"], "tracking_diagnostic": {
        **BOUNDS, "tracker": {k: v for k, v in TRACKER.items() if k != "iou"}}}}, "tracker_settings_incomplete:iou"),
    ({**READY["startup"], "face": {**READY["startup"]["face"], "tracking_diagnostic": {
        **BOUNDS, "tracker": {**TRACKER, "fuse_score": 1}}}}, "tracker_settings_incomplete:fuse_score"),
    ({**READY["startup"], "face": {**READY["startup"]["face"], "tracking_diagnostic": {
        **BOUNDS, "tracker": {**TRACKER, "conf": "0.4"}}}}, "tracker_settings_incomplete:conf"),
])
def test_each_unmet_readiness_reason_is_a_fixed_label(mod, startup, reason) -> None:
    assert mod.readiness_problem(REQUIRE, startup) == reason
    assert mod.readiness_problem(None, startup) is None  # no requirement: the starting line is readiness


def test_readiness_met_needs_the_whole_marker_and_the_keys_are_the_runtimes(mod) -> None:
    from sentinel.tracking.diagnostic import SETTING_KEYS

    assert mod.readiness_problem(REQUIRE, READY["startup"]) is None
    assert mod.readiness_problem("something_else", READY["startup"]) == "unknown_requirement"
    assert mod.TRACKING_SETTING_KEYS == SETTING_KEYS
    assert mod.READINESS == ("tracking_diagnostic", "landmark_diagnostic", "face_chat",  # sessions 90 and 103 added two
                             "face_windows", "face_chat_windows",  # route B (session 116, part 17) added two
                             "face_windows_capture_raw", "face_windows_shadow",  # the multi-pose comparison's two
                             "core", "core_chat",  # beta.2: the detector and tracker alone, or with visual chat
                             "core_chat_supported",  # beta.2 fix16: with chat admitted by a qualification record
                             "core_chat_qualification",  # beta.2 fix19: setup A's qualification run
                             # beta.2 fix19: setup B's qualification run, and its run with chat admitted
                             "face_chat_windows_qualification", "face_chat_windows_supported")


# ---------------------------------------------------------------- beta.2: core readiness (no face, no enrollment)

CORE_STARTING = {"run": "starting", "startup": {
    "memory_policy": {"thp": "workload_disabled", "model_file_release": "post_load"},
    "detector_memory_before": {"MemFree": 4_000_000_000}, "detector_problem": None, "scene_problem": None,
    "notifier_problems": {}, "live_preview": {"max_width": 640}, "feature_controls": {"live_view": True}}}


def test_until_stopped_outlives_one_hour_and_keeps_monitoring(mod, tmp_path, monkeypatch) -> None:
    monkeypatch.setitem(HEALTHY, "MemAvailable", 6500000000)
    backend = FakeBackend(ready_s=1, stop_s=1, starting=CORE_STARTING)
    result, out = run(mod, tmp_path, backend, duration_s=None, require_ready="core",
                      step4_headroom=True, interrupted=lambda: backend.now > 3710)
    assert result["parameters"]["duration_s"] is None
    assert result["stop"]["requested_at_s"] > 3600
    assert result["status"] == "operator_interrupt" and result["cleanup_clear"]
    assert result["guard"]["samples"] > 18000
    assert (out / "guard.previous.jsonl").stat().st_size > 0
    assert 0 < len((out / "guard.jsonl").read_text().splitlines()) < 18000


def test_untimed_face_and_chat_require_both_models_and_preserve_swap_stop(mod, tmp_path, monkeypatch) -> None:
    monkeypatch.setitem(HEALTHY, "MemAvailable", 6500000000)
    stream = {"profile": "main_single", "decode_threads": 2, "working": mod.WORKING_SIZE, "resize": "area",
              "tracker_frame_counted": {"frames": {"bytetrack_lost_track": mod.BYTETRACK_LOST_TRACK_FRAMES}}}
    startup = {**CORE_STARTING["startup"], "face": dict(mod.WINDOWS_FACE), "stream": stream,
               "scene_server": {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True},
               "chat": dict(mod.CHAT_VALIDATION_AVAILABLE)}
    assert mod.readiness_problem("face_chat_windows", startup, "25/25") is None
    for key in ("face", "chat", "scene_server", "stream"):
        assert mod.readiness_problem("face_chat_windows", {**startup, key: None}, "25/25")
    backend = FakeBackend(ready_s=1, stop_s=1, starting={"run": "starting", "startup": startup},
                          memory=[(3610, {"pswpout": 23})])
    result, _ = run(mod, tmp_path, backend, duration_s=None, require_ready="face_chat_windows",
                    scene_layers="25/25", step4_headroom=True, interrupted=lambda: backend.now > 3800)
    assert result["readiness"]["met"] and result["stop"]["requested_at_s"] > 3600
    assert result["status"] == "guard_stop" and result["cleanup_clear"]
    assert result["guard"]["trigger"]["stop"] == "swap_counter_change"


def test_until_stopped_keeps_the_swap_stop_and_readiness_timeout(mod, tmp_path, monkeypatch) -> None:
    monkeypatch.setitem(HEALTHY, "MemAvailable", 6500000000)
    backend = FakeBackend(ready_s=1, stop_s=1, starting=CORE_STARTING, memory=[(105, {"pswpin": 9})])
    result, _ = run(mod, tmp_path, backend, duration_s=None, require_ready="core",
                    step4_headroom=True, interrupted=lambda: backend.now > 250)
    assert result["status"] == "guard_stop" and result["cleanup_clear"]
    assert result["guard"]["trigger"]["stop"] == "swap_counter_change"
    waiting = mod.supervise(["sentinel", "run"], tmp_path / "wait", backend=FakeBackend(stop_s=1),
                            duration_s=None, require_ready="core", step4_headroom=True, ready_timeout_s=3)
    assert waiting["status"] == "ready_timeout"


@pytest.mark.parametrize("options", [
    ["--require-ready", "core_chat"], ["--require-ready", "face_chat"], [],
    ["--require-ready", "face_windows"], ["--require-ready", "face_chat_windows"],
    ["--require-ready", "face_chat_windows", "--scene-layers", "25/25", "--from-launch"],
    ["--require-ready", "core", "--duration-s", "3600"],
    ["--require-ready", "core", "--from-launch"],
    ["--require-ready", "core_chat_supported", "--status-at", "120:steady"],
    # beta.2 fix19: a qualification run is never open-ended, of either setup, and setup B's admitted run needs its
    # layer count and takes no capture, cue or launch-relative clock
    ["--require-ready", "face_chat_windows_qualification", "--scene-layers", "25/25"],
    ["--require-ready", "face_chat_windows_qualification", "--scene-layers", "25/25", "--status-at", "120:steady"],
    ["--require-ready", "face_chat_windows_supported"],
    ["--require-ready", "face_chat_windows_supported", "--scene-layers", "17/17"],
    ["--require-ready", "face_chat_windows_supported", "--scene-layers", "25/25", "--status-at", "120:steady"],
    ["--require-ready", "face_chat_windows_supported", "--scene-layers", "25/25", "--from-launch"],
    ["--require-ready", "face_chat_windows_supported", "--scene-layers", "25/25", "--swap-policy",
     "one_page_in_supervised_core_trial"],
])
def test_until_stopped_is_only_for_monitoring(mod, tmp_path, options) -> None:
    with pytest.raises(SystemExit) as error:
        mod.main(["--out", str(tmp_path / "not-started"), "--step4-headroom", "--until-stopped",
                  *options, "--", "true"])
    assert error.value.code == 2 and not (tmp_path / "not-started").exists()


def test_core_readiness_is_a_loaded_detector_on_the_substream_with_nothing_else_started(mod, tmp_path) -> None:
    startup = CORE_STARTING["startup"]
    assert mod.readiness_problem("core", startup) is None
    for change, told in (
            ({"detector_problem": "engine_hash_mismatch"}, "detector_problem:engine_hash_mismatch"),
            ({"detector_problem": "memfree_below_minimum"}, "detector_problem:memfree_below_minimum"),
            ({"face": {"validation_run": True, "identities_enrolled": 1}}, "face_started"),
            ({"face_problem": "no_identities_enrolled"}, "face_started"),
            ({"scene_server": {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True}},
             "scene_or_chat_started"),
            ({"chat": dict(mod.CHAT_VALIDATION_AVAILABLE)}, "scene_or_chat_started"),
            ({"stream": {"profile": "main_single"}}, "stream_profile_inconsistent")):
        assert mod.readiness_problem("core", {**startup, **change}) == told, change
    assert mod.readiness_problem("core", None) == "startup_missing"
    # a full-profile run is not a core run, and a core run is none of the others
    full = {**startup, "face": dict(mod.WINDOWS_FACE), "stream": {"profile": "main_single"}}
    assert mod.readiness_problem("core", full) == "stream_profile_main_single"
    for other in ("face_chat", "face_windows", "face_chat_windows", "tracking_diagnostic", "landmark_diagnostic"):
        assert mod.readiness_problem(other, startup) is not None, other
    # supervised: met counts from the starting line; a detector that did not load is stopped at once, exit 1
    for name in ("met", "broken"):
        (tmp_path / name).mkdir()
    result, _ = run(mod, tmp_path / "met", FakeBackend(ready_s=3, stop_s=1, starting=CORE_STARTING), duration_s=10.0,
                    require_ready="core")
    assert result["status"] == "duration_stop" and result["readiness"] == {
        "required": "core", "met": True, "reason": None, "starting_after_s": result["readiness"]["starting_after_s"]}
    broken = {"run": "starting", "startup": {**startup, "detector_problem": "engine_hash_mismatch"}}
    result, _ = run(mod, tmp_path / "broken", FakeBackend(ready_s=3, stop_s=1, starting=broken), duration_s=10.0,
                    require_ready="core")
    assert result["status"] == "readiness_refused"
    assert result["readiness"]["reason"] == "detector_problem:engine_hash_mismatch"


def test_core_chat_readiness_adds_the_scene_server_and_chat_and_still_no_face(mod) -> None:
    server = {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True}
    startup = {**CORE_STARTING["startup"], "scene_server": server, "chat": dict(mod.CHAT_VALIDATION_AVAILABLE)}
    assert mod.readiness_problem("core_chat", startup, "25/25") is None
    assert mod.readiness_problem("core_chat", startup) == "scene_server_not_ready"  # 17/17 unless the count is given
    assert mod.readiness_problem("core", startup) == "scene_or_chat_started"
    for change, told in (
            ({"scene_problem": "server_failed:exit"}, "scene_problem:server_failed:exit"),
            ({"scene_server": {**server, "vision_on_gpu": False}}, "scene_server_not_ready"),
            ({"scene_server": None}, "scene_server_not_ready"),
            ({"chat": None}, "chat_missing"),
            ({"chat": {"state": "paused", "reason": "x"}}, "chat_not_available_as_validation_run:paused"),
            ({"face": {"validation_run": True, "identities_enrolled": 1}}, "face_started")):
        assert mod.readiness_problem("core_chat", {**startup, **change}, "25/25") == told, change


def test_the_admitted_chat_run_and_the_validation_run_never_stand_for_one_another(mod) -> None:
    """Beta.2 fix16: ``core_chat_supported`` is met only by chat available with its plain reason AND the starting
    line's own statement that a qualification record covers the run; ``core_chat`` only by the validation run."""
    server = {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True}
    decided = {"state": "supported", "criteria": "chat-core-v2", "profile": "sub_core_chat",
               "qualification": "chatqual-synthetic-0001", "facts": {"features": ["core", "scene", "chat"]}}
    admitted = {**CORE_STARTING["startup"], "scene_server": server, "chat": dict(mod.CHAT_SUPPORTED_AVAILABLE),
                "chat_admission": decided}
    validation = {**CORE_STARTING["startup"], "scene_server": server, "chat": dict(mod.CHAT_VALIDATION_AVAILABLE),
                  "chat_admission": {"state": "validation_run", "criteria": "chat-core-v2",
                                     "profile": "sub_core_chat", "facts": {}}}
    assert mod.readiness_problem("core_chat_supported", admitted, "25/25") is None
    assert mod.readiness_problem("core_chat", validation, "25/25") is None
    assert mod.readiness_problem("core_chat", admitted, "25/25") == "chat_not_available_as_validation_run:available"
    assert mod.readiness_problem("core_chat_supported", validation, "25/25") == "chat_not_available_as_admitted:available"
    assert mod.readiness_problem("core", admitted) == "scene_or_chat_started"
    for change, told in (
            ({"chat_admission": None}, "chat_not_qualified"),  # the plain reason alone proves nothing
            ({"chat_admission": {**decided, "state": "validation_only"}}, "chat_not_qualified"),
            ({"chat_admission": {**decided, "state": "validation_run"}}, "chat_not_qualified"),
            ({"chat_admission": {"state": "supported"}}, "chat_not_qualified"),
            ({"chat_admission": {**decided, "qualification": "anything else"}}, "chat_not_qualified"),
            ({"chat_admission": {**decided, "qualification": 7}}, "chat_not_qualified"),
            # beta.2 fix19: a record of the other setup, of no setup, or under the earlier criteria is not this run's
            ({"chat_admission": {**decided, "profile": "main_face_chat", "criteria": "chat-face-v1"}},
             "chat_qualified_for_another_setup"),
            ({"chat_admission": {**decided, "profile": None}}, "chat_qualified_for_another_setup"),
            ({"chat_admission": {key: value for key, value in decided.items() if key != "profile"}},
             "chat_qualified_for_another_setup"),
            ({"chat_admission": {**decided, "criteria": "chat-core-v1"}}, "chat_qualified_for_another_setup"),
            ({"chat": {"state": "unavailable", "reason": "x"}}, "chat_not_available_as_admitted:unavailable"),
            ({"chat": {"state": "paused", "reason": "x"}}, "chat_not_available_as_admitted:paused"),
            ({"chat": None}, "chat_missing"),
            ({"scene_server": None}, "scene_server_not_ready"),
            ({"scene_problem": "server_failed:exit"}, "scene_problem:server_failed:exit"),
            ({"face": {"validation_run": True, "identities_enrolled": 1}}, "face_started")):
        assert mod.readiness_problem("core_chat_supported", {**admitted, **change}, "25/25") == told, change


def setup_b_startup(mod, *, admitted: bool) -> dict:
    """A starting line of setup B (SYNTHETIC): the head-window face stage with one enrollment, the main stream, the
    retention marker with its track-once flag, the scene server on the GPU, and chat admitted or as a validation run."""
    stream = {"profile": "main_single", "decode_threads": 2, "working": mod.WORKING_SIZE, "resize": "area",
              "tracker_frame_counted": {"frames": {"bytetrack_lost_track": mod.BYTETRACK_LOST_TRACK_FRAMES}}}
    statement = ({"state": "supported", "qualification": "chatqual-obs-20261224t120000z"} if admitted
                 else {"state": "validation_run", "approval": "pending"})
    return {**CORE_STARTING["startup"], "face": dict(mod.WINDOWS_FACE), "face_problem": None, "stream": stream,
            "identity_retention": dict(mod.RETENTION_MARKER), "identity_track_once": True,
            "scene_server": {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True},
            "chat": dict(mod.CHAT_SUPPORTED_AVAILABLE if admitted else mod.CHAT_VALIDATION_AVAILABLE),
            "chat_admission": {**statement, "criteria": "chat-face-v1", "profile": "main_face_chat", "facts": {}}}


def test_setup_b_has_its_own_admitted_and_qualification_requirements_and_no_other_run_meets_them(mod) -> None:
    """Beta.2 fix19. The defect: no requirement existed for the main stream with chat admitted, so every launch with
    face recognition had to be a validation run. ``face_chat_windows_supported`` is met only by setup B with chat
    admitted by a record of setup B; ``face_chat_windows_qualification`` only by setup B's validation run. Neither
    is met by the other, by setup A's run, by the experimental pair without the retention marker, by fewer layers
    on the GPU, by another enrollment count, or by a statement that contradicts the chat entry beside it."""
    admitted, validation = setup_b_startup(mod, admitted=True), setup_b_startup(mod, admitted=False)
    problem = mod.readiness_problem
    assert problem("face_chat_windows_supported", admitted, "25/25") is None
    assert problem("face_chat_windows_qualification", validation, "25/25") is None
    assert problem("face_chat_windows", validation, "25/25") is None  # the experimental pair's own, as before
    assert problem("face_chat_windows_supported", validation, "25/25") == "chat_not_available_as_admitted:available"
    assert problem("face_chat_windows_qualification", admitted, "25/25") == "chat_not_available_as_validation_run:available"
    assert problem("face_chat_windows", admitted, "25/25") == "chat_not_available_as_validation_run:available"
    for other in ("core", "core_chat", "core_chat_supported", "core_chat_qualification"):  # setup A's: the substream
        assert problem(other, admitted, "25/25") == "stream_profile_main_single", other
    for change, told in (
            ({"chat_admission": None}, "chat_not_qualified"),  # the plain reason alone proves nothing
            ({"chat_admission": {**admitted["chat_admission"], "state": "validation_run"}}, "chat_not_qualified"),
            ({"chat_admission": {**admitted["chat_admission"], "profile": "sub_core_chat", "criteria": "chat-core-v2"}},
             "chat_qualified_for_another_setup"),  # setup A's record on a face run: the cross-setup false pass
            ({"chat_admission": {**admitted["chat_admission"], "criteria": "chat-core-v1"}},
             "chat_qualified_for_another_setup"),
            ({"chat_admission": {"state": "supported", "qualification": "chatqual-obs-20261223t153101z"}},
             "chat_qualified_for_another_setup"),  # an earlier record's statement names no setup
            ({"identity_retention": None}, "identity_retention_not_the_measured_rule"),
            ({"identity_track_once": False}, "identity_retention_not_the_measured_rule"),
            ({"identity_retention": {**mod.RETENTION_MARKER, "max_since_match_s": 120.0}},
             "identity_retention_not_the_measured_rule"),
            ({"face": {**mod.WINDOWS_FACE, "identities_enrolled": 2}}, "face_not_the_windows_validation_run"),
            ({"face": {**mod.WINDOWS_FACE, "identities_enrolled": 0}}, "face_not_the_windows_validation_run"),
            ({"face": {**mod.WINDOWS_FACE, "validation_run": False}}, "face_not_the_windows_validation_run"),
            ({"face": None}, "stream_profile_inconsistent"),  # a main-stream entry without its face workload
            ({"face_problem": "no_identities_enrolled"}, "face_problem:no_identities_enrolled"),
            ({"stream": None}, "stream_profile_inconsistent"),
            ({"scene_server": {**admitted["scene_server"], "layers": "24/25"}}, "scene_server_not_ready"),
            ({"scene_server": {**admitted["scene_server"], "vision_on_gpu": False}}, "scene_server_not_ready"),
            ({"chat": {"state": "paused", "reason": "x"}}, "chat_not_available_as_admitted:paused"),
            ({"chat": None}, "chat_missing")):
        assert problem("face_chat_windows_supported", {**admitted, **change}, "25/25") == told, change
    assert problem("face_chat_windows_supported", admitted, "17/17") == "scene_server_not_ready"
    for change, told in (
            ({"chat_admission": None}, "chat_admission_not_a_validation_run"),  # a qualification run states its setup
            ({"chat_admission": {**validation["chat_admission"], "state": "supported"}},
             "chat_admission_not_a_validation_run"),  # the validation words beside an admission: contradictory
            ({"chat_admission": {**validation["chat_admission"], "profile": "sub_core_chat", "criteria": "chat-core-v2"}},
             "chat_validation_run_of_another_setup"),
            ({"chat_admission": {**validation["chat_admission"], "profile": None, "criteria": None,
                                 "difference": "face_retention"}}, "chat_validation_run_of_another_setup"),
            ({"identity_retention": None}, "identity_retention_not_the_measured_rule"),
            ({"face": {**mod.WINDOWS_FACE, "identities_enrolled": 2}}, "face_not_the_windows_validation_run")):
        assert problem("face_chat_windows_qualification", {**validation, **change}, "25/25") == told, change
    # a validation run's statement may be absent where no setup is asked for (an earlier build's line), never contrary
    assert problem("face_chat_windows", {**validation, "chat_admission": {"state": "supported"}}, "25/25") == (
        "chat_admission_not_a_validation_run")
    assert mod.CHAT_SETUP_A == ("sub_core_chat", "chat-core-v2") and mod.CHAT_SETUP_B == ("main_face_chat", "chat-face-v1")


def test_setup_a_s_qualification_run_must_state_exactly_that_setup_and_an_ordinary_validation_run_need_not(mod) -> None:
    """(The review of 24 December 2026.) ``core_chat`` is met by any validation run of core monitoring with chat,
    also one that states no setup or a difference: so it was no requirement for a QUALIFICATION run of setup A,
    which must be that setup exactly. ``core_chat_qualification`` is: the runtime's own statement of a validation
    run of setup A under its criteria, with no difference; nothing else meets it, and it is never the requirement
    of an open-ended launch."""
    server = {"state": "ready", "problem": None, "layers": "25/25", "vision_on_gpu": True}
    stated = {"state": "validation_run", "criteria": "chat-core-v2", "profile": "sub_core_chat", "approval": "pending",
              "facts": {}}
    validation = {**CORE_STARTING["startup"], "scene_server": server, "chat": dict(mod.CHAT_VALIDATION_AVAILABLE),
                  "chat_admission": stated}
    problem = mod.readiness_problem
    assert problem("core_chat_qualification", validation, "25/25") is None
    assert problem("core_chat", validation, "25/25") is None
    for statement, told in (
            (None, "chat_admission_not_a_validation_run"),  # a qualification run states its setup
            ({**stated, "profile": None, "criteria": None, "difference": "settings"},
             "chat_validation_run_of_another_setup"),  # a changed scene deadline: not the setup
            ({**stated, "difference": "options"}, "chat_validation_run_of_another_setup"),
            ({**stated, "profile": "main_face_chat", "criteria": "chat-face-v1"}, "chat_validation_run_of_another_setup"),
            ({**stated, "criteria": "chat-core-v1"}, "chat_validation_run_of_another_setup"),
            ({**stated, "state": "supported", "qualification": "chatqual-obs-20261224t100000z"},
             "chat_admission_not_a_validation_run")):
        assert problem("core_chat_qualification", {**validation, "chat_admission": statement}, "25/25") == told, statement
        if statement is None or statement.get("state") == "validation_run":
            assert problem("core_chat", {**validation, "chat_admission": statement}, "25/25") is None  # as before
    admitted = {**validation, "chat": dict(mod.CHAT_SUPPORTED_AVAILABLE),
                "chat_admission": {**stated, "state": "supported", "qualification": "chatqual-obs-20261224t100000z"}}
    assert problem("core_chat_qualification", admitted, "25/25") == "chat_not_available_as_validation_run:available"
    assert problem("core_chat_qualification", {**validation, "face": {"validation_run": True}}, "25/25") == "face_started"
    assert problem("core_chat_qualification", validation, "17/17") == "scene_server_not_ready"
    # a qualification run is timed: neither setup's qualification requirement is an open-ended launch's
    for required in ("core_chat_qualification", "face_chat_windows_qualification", "core_chat"):
        assert mod._untimed_profile(required, "25/25") is False, required
    for required in ("core", "core_chat_supported", "face_chat_windows", "face_chat_windows_supported"):
        assert mod._untimed_profile(required, "25/25") is True, required


def test_the_guard_s_pinned_setups_and_retention_marker_are_the_runtime_s(mod) -> None:
    """The guard imports nothing from the runtime: what it pins is kept equal here."""
    from sentinel.config import IdentityConfig
    from sentinel.identity.retention import reported_numbers
    from sentinel.scene import chat_admission as ca

    assert mod.CHAT_SETUP_A == (ca.SETUP_A.key, ca.SETUP_A.criteria_id)
    assert mod.CHAT_SETUP_B == (ca.SETUP_B.key, ca.SETUP_B.criteria_id)
    identity = IdentityConfig()
    assert mod.RETENTION_MARKER == reported_numbers(identity.retention_policy(), identity.continuity_policy())
    assert mod.RETENTION_MARKER == dict(ca.MAIN_FACE.retention)
    assert mod.WINDOWS_FACE["stage"] == dict(ca.MAIN_FACE.stage) and mod.WINDOWS_FACE["detection"] == ca.MAIN_FACE.detection
    assert {ca.SETUP_A.qualification_readiness, ca.SETUP_A.supported_readiness, ca.SETUP_B.qualification_readiness,
            ca.SETUP_B.supported_readiness} <= set(mod.READINESS)
    assert set(mod.SETUP_B_READINESS) == {ca.SETUP_B.qualification_readiness, ca.SETUP_B.supported_readiness}
    assert ca.SETUP_A.scene_layers == ca.SETUP_B.scene_layers == "25/25"


def test_setup_b_admitted_may_run_until_stopped_and_its_qualification_run_never(mod, tmp_path, monkeypatch) -> None:
    monkeypatch.setitem(HEALTHY, "MemAvailable", 6500000000)
    admitted = {"run": "starting", "startup": setup_b_startup(mod, admitted=True)}
    backend = FakeBackend(ready_s=1, stop_s=1, starting=admitted, memory=[(3610, {"pswpout": 23})])
    result, _ = run(mod, tmp_path, backend, duration_s=None, require_ready="face_chat_windows_supported",
                    scene_layers="25/25", step4_headroom=True, interrupted=lambda: backend.now > 3800)
    assert result["readiness"]["met"] and result["status"] == "guard_stop"  # the strict swap rule still stops it
    assert result["guard"]["trigger"]["stop"] == "swap_counter_change" and "swap_policy" not in result
    assert result["limits"]["pressure_stop_bytes"] == 4_800_000_000 and result["limits"]["swap_counters"] == "unchanged"
    kept = result["run_output"]["starting"]
    assert kept["chat_admission"] == {"state": "supported", "qualification": "chatqual-obs-20261224t120000z",
                                      "criteria": "chat-face-v1", "profile": "main_face_chat", "code_identity": None}
    assert kept["identity_retention"] == mod.RETENTION_MARKER and kept["identity_track_once"] is True
    with pytest.raises(ValueError, match="Untimed monitoring requires a permitted profile"):
        mod.supervise(["sentinel", "run"], tmp_path / "never", backend=FakeBackend(stop_s=1), duration_s=None,
                      require_ready="face_chat_windows_qualification", scene_layers="25/25", step4_headroom=True)
    assert not (tmp_path / "never").exists()


def test_a_clean_exit_before_the_starting_line_never_meets_the_requirement(mod, tmp_path, monkeypatch) -> None:
    result, _ = run(mod, tmp_path, FakeBackend(exit_s=2.0, exit_rc=0), duration_s=60.0, require_ready=REQUIRE)
    assert result["status"] == "child_exited" and result["child"]["returncode"] == 0
    assert result["readiness"] == {"required": REQUIRE, "met": False, "reason": "no_starting_line",
                                   "starting_after_s": None}
    # main: exit 1 whenever the requirement is unmet (a clean process exit alone never implies readiness); 0 when met
    for name, script, expected in (("exit0", dict(exit_s=1.0, exit_rc=0), 1),
                                   ("device", dict(ready_s=1, stop_s=1, starting=DEVICE_NOT_READY), 1),
                                   ("ready", dict(ready_s=1, stop_s=1, starting=READY), 0)):
        monkeypatch.setattr(mod, "SystemBackend", lambda script=script: FakeBackend(**script))
        out = tmp_path / name
        assert mod.main(["--out", str(out), "--duration-s", "5", "--require-ready", REQUIRE, "--cue-at", "0:t0:go",
                         "--", "true"]) == expected, name
        assert json.loads((out / "result.json").read_text())["readiness"]["met"] is (expected == 0)
    monkeypatch.setattr(mod, "SystemBackend", lambda: FakeBackend(exit_s=1.0, exit_rc=0))
    assert mod.main(["--out", str(tmp_path / "plain"), "--duration-s", "5", "--", "true"]) == 0  # unchanged without it


def test_the_requirement_is_a_fixed_choice_on_the_command_line(mod, tmp_path, monkeypatch, capsys) -> None:
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--require-ready", "detector", "--", "true"])
    assert "invalid choice" in capsys.readouterr().err
    seen = {}
    monkeypatch.setattr(mod, "supervise", lambda command, out, **kw: seen.update(kw) or {"status": "x"})
    mod.main(["--out", str(tmp_path / "y"), "--duration-s", "5", "--require-ready", REQUIRE, "--", "true"])
    assert seen["require_ready"] == REQUIRE


def test_the_shadow_digest_goes_only_with_the_shadow_requirement_and_is_recorded(mod, tmp_path, monkeypatch,
                                                                                     capsys) -> None:
    """Session 116 part 22: --shadow-digest (the frozen candidate's prototypes digest) is required exactly with
    --require-ready face_windows_shadow, as 64 lowercase hex characters; the guard records it in its parameters."""
    digest = "a" * 64
    for given in ([],  # the shadow requirement without its digest
                  ["--shadow-digest", "A" * 64], ["--shadow-digest", "a" * 63], ["--shadow-digest", "g" * 64]):
        with pytest.raises(SystemExit):
            mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--require-ready", "face_windows_shadow",
                      *given, "--", "true"])
        assert "--shadow-digest" in capsys.readouterr().err
    for requirement in ([], ["--require-ready", "face_windows"], ["--require-ready", "face_windows_capture_raw"]):
        with pytest.raises(SystemExit):  # a digest without the shadow requirement
            mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", *requirement, "--shadow-digest", digest,
                      "--", "true"])
        assert "--shadow-digest" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()  # refused before anything was made
    seen = {}
    monkeypatch.setattr(mod, "supervise", lambda command, out, **kw: seen.update(kw) or {"status": "x"})
    mod.main(["--out", str(tmp_path / "y"), "--duration-s", "5", "--require-ready", "face_windows_shadow",
              "--shadow-digest", digest, "--", "true"])
    assert seen["require_ready"] == "face_windows_shadow" and seen["shadow_digest"] == digest
    monkeypatch.undo()
    monkeypatch.setattr(mod, "SystemBackend", lambda: FakeBackend(exit_s=1.0, exit_rc=0))
    out = tmp_path / "z"
    mod.main(["--out", str(out), "--duration-s", "5", "--require-ready", "face_windows_shadow", "--shadow-digest",
              digest, "--", "true"])
    assert json.loads((out / "result.json").read_text())["parameters"]["shadow_digest"] == digest


# ---------------------------------------------------------------- session 103: face_chat readiness before T0


def test_the_runtimes_starting_line_with_face_and_chat_meets_face_chat_and_anything_else_is_refused_before_t0(
        mod, tmp_path) -> None:
    from chat_runs import build_run

    verdict = importlib.import_module("guard_verdict")
    loads = type("Mods", (), {"load": importlib.import_module("alpha_load"), "guard": mod})
    made = build_run(loads, tmp_path, face=True, live=False, duration=10.0, captures_at=())
    starting = next(json.loads(line) for line in (made / "run.jsonl").read_text().splitlines()
                    if json.loads(line).get("run") == "starting")
    assert mod.readiness_problem("face_chat", starting["startup"]) is None  # the real runtime's face and chat entries
    for name in ("met", "paused"):
        (tmp_path / name).mkdir()
    said: list[str] = []
    result, _ = run(mod, tmp_path / "met", FakeBackend(ready_s=5, stop_s=1, starting=starting), duration_s=10.0,
                    require_ready="face_chat", cues=((0.0, "t0", "T0"),), say=said.append)
    assert result["status"] == "duration_stop" and result["readiness"]["met"] is True and len(said) == 1
    assert dict(verdict.verdict(result, 0, ("t0",), "face_chat"))["readiness"] == "met"
    paused = {**starting, "startup": {**starting["startup"], "chat": {"state": "paused", "reason": "x"}}}
    said = []
    result, _ = run(mod, tmp_path / "paused", FakeBackend(ready_s=5, stop_s=1, starting=paused), duration_s=10.0,
                    require_ready="face_chat", cues=((0.0, "t0", "T0"),), say=said.append)
    assert result["status"] == "readiness_refused" and said == []  # stopped at once, no cue printed
    assert result["readiness"]["reason"] == "chat_not_available_as_validation_run:paused"
    lines = dict(verdict.verdict(result, 1, ("t0",), "face_chat"))
    assert lines["readiness"] == "unmet:chat_not_available_as_validation_run:paused"
    assert lines["verdict"].startswith("incomplete:")


# ---------------------------------------------------------------- session 116, part 5: another set's layer count


def test_face_chat_requires_the_layer_count_it_was_given_and_17_of_17_without_one(mod, tmp_path, monkeypatch) -> None:
    """LFM3-VL-2B offloads 25/25 (lfm3check-20261028T103925Z; step4cand-lfm3-20261028T111507Z's G), so its integration
    run could never meet face_chat at a fixed 17/17. --scene-layers names the selected set's count; nothing changes
    without it."""
    from chat_runs import build_run

    loads = type("Mods", (), {"load": importlib.import_module("alpha_load"), "guard": mod})
    made = build_run(loads, tmp_path, face=True, live=False, duration=10.0, captures_at=())
    starting = next(json.loads(line) for line in (made / "run.jsonl").read_text().splitlines()
                    if json.loads(line).get("run") == "starting")
    seventeen = starting["startup"]
    twenty_five = {**seventeen, "scene_server": {**seventeen["scene_server"], "layers": "25/25"}}
    assert mod.readiness_problem("face_chat", seventeen) is None  # the default, unchanged
    assert mod.readiness_problem("face_chat", twenty_five) == "scene_server_not_ready"
    assert mod.readiness_problem("face_chat", twenty_five, "25/25") is None
    assert mod.readiness_problem("face_chat", seventeen, "25/25") == "scene_server_not_ready"
    partial = {**twenty_five, "scene_server": {**twenty_five["scene_server"], "layers": "24/25"}}
    assert mod.readiness_problem("face_chat", partial, "25/25") == "scene_server_not_ready"
    for name, layers, given, met in (("given", "25/25", ["--scene-layers", "25/25"], True),
                                     ("default", "25/25", [], False), ("old", "17/17", [], True)):
        line = {**starting, "startup": {**seventeen, "scene_server": {**seventeen["scene_server"], "layers": layers}}}
        monkeypatch.setattr(mod, "SystemBackend", lambda line=line: FakeBackend(ready_s=1, stop_s=1, starting=line))
        out = tmp_path / name
        assert mod.main(["--out", str(out), "--duration-s", "5", "--require-ready", "face_chat", *given,
                         "--cue-at", "0:t0:go", "--", "true"]) == (0 if met else 1), name
        result = json.loads((out / "result.json").read_text())
        assert result["readiness"]["met"] is met
        assert result["parameters"].get("scene_layers") == ("25/25" if given else None)  # recorded only when given
        assert ("scene_layers" in result["parameters"]) is bool(given)


@pytest.mark.parametrize("text", ["24/25", "0/0", "25", "25/", "/25", "x/y", "025/025", "25/25/25", "+5/+5", " 25/25",
                                  "25/25 ", "10000/10000", "٢/٢"])
def test_the_layer_count_must_be_a_full_offload(mod, tmp_path, text, capsys) -> None:
    with pytest.raises(SystemExit):
        mod.main(["--out", str(tmp_path / "x"), "--duration-s", "5", "--scene-layers", text, "--", "true"])
    assert "fully offloaded layer count" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()


def test_the_reader_s_seal_item_holds_on_what_the_guard_itself_wrote_and_fails_on_a_file_changed_afterwards(
        mod, tmp_path) -> None:
    """Beta.2 fix19, the second review: the guard's capture checksum had no test, and every test of the reader's
    seal item (and of the independent audit's) ran on a seal that test support wrote itself. A later edit of the
    guard (another key, a checksum of something other than the bytes written) would have kept the whole suite
    green and failed every qualification run on the device, after its thirty minutes. Here the real ``supervise``
    writes the captures and their checksums, and the reader's own item reads them."""
    chat_qualify = importlib.import_module("chat_qualify")
    setup = chat_qualify._admission().SETUP_A
    stated = {"runtime": {"state": "running"}, "components": {"chat": {"admission": {
        "state": "validation_run", "profile": setup.key, "criteria": setup.criteria_id}}}}
    backend = FakeBackend(ready_s=1.0, stop_s=1.0)
    backend.fetch = lambda: ("saved", json.dumps(stated).encode())
    names = [name for _, name in chat_qualify.QUALIFY_CAPTURES]
    result, out = run(mod, tmp_path, backend, duration_s=8.0,
                      status_at=tuple((1.0 + index, name) for index, name in enumerate(names)))
    # (each capture is appended by its own thread as it ends: their order in the result is not the order asked)
    assert sorted(c["name"] for c in result["captures"]) == sorted(names)
    assert all(c["status"] == "saved" for c in result["captures"])

    def sealed() -> tuple[bool, str]:
        captures = [(name, json.loads((out / f"status-{name}.json").read_text())) for name in names]
        reading = chat_qualify.s5.Reading()
        chat_qualify._sealed(reading, out, result, captures, setup)
        return reading.ok, "\n".join(reading.lines)

    ok, said = sealed()
    assert ok, said
    assert said.count('"the_file_the_guard_saved": true') == len(names)
    # the same statement, re-serialised: another file than the one the guard saved
    one = out / "status-c10.json"
    one.write_text(json.dumps(json.loads(one.read_text()), indent=1))
    ok, said = sealed()
    assert not ok and said.count('"the_file_the_guard_saved": false') == 1, said
