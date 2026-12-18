"""The memory guard's supervised-trial swap rule on the dashboard (beta.2 fix13): the runtime reads the guard's notice
file and the status page shows the rule and its warning. Under the strict rule nothing is read and the page is as it
was. Synthetic files only."""

from __future__ import annotations

import importlib
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from sentinel import guard_notice  # noqa: E402
from sentinel.cli import main  # noqa: E402
from sentinel.status_page import StatusServer, status_regions  # noqa: E402
from test_status_page import SNAPSHOT, T0, get, store_with_every_delivery_state  # noqa: E402

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks/runner"
GIB = 1 << 30
HEALTHY = {"pressure_below_bytes": 4_800_000_000 - GIB, "mem_free_at_least_bytes": 2 * GIB,
           "mem_available_at_least_bytes": 3 * GIB}
WATCHING = {"schema": "sentinel-guard-swap-notice/1", "policy": "one_page_in_supervised_core_trial", "pages_allowed": 1,
            "state": "watching", "healthy": HEALTHY, "warning": None}
WARNING = {"after_launch_s": 165.2, "utc": "2026-12-18T02:00:05Z", "pswpin_baseline": 5204, "pswpin": 5205,
           "pswpout_unchanged": True, "mem_free_bytes": 4_400_000_000, "mem_available_bytes": 5_270_000_000,
           "pressure_bytes": 2_720_009_856}
WARNED = {**WATCHING, "state": "warned", "warning": WARNING}


def test_the_notice_is_the_one_the_guard_writes(monkeypatch, tmp_path) -> None:
    monkeypatch.syspath_prepend(str(RUNNERS))
    guard = importlib.import_module("step5_guard")
    assert (guard_notice.SCHEMA, guard_notice.POLICY) == (guard.SWAP_NOTICE_SCHEMA, guard.SWAP_TRIAL)
    assert guard.trial_healthy_limits() == HEALTHY
    # what the guard writes for a run that lets a page pass is read back whole
    quiet = {"MemTotal": 7_990_009_856, "MemFree": 4_400_000_000, "MemAvailable": 5_270_000_000, "pswpin": 5204,
             "pswpout": 48013}
    said = []
    trial = guard.OnePageInTrial({**quiet, "t_mono": 1.0}, notify=said.append)
    assert trial.observe({**quiet, "t_mono": 1.2}) is None
    assert trial.observe({**quiet, "t_mono": 1.4, "pswpin": 5205}) is None and len(said) == 1
    guard.write_swap_notice(tmp_path, WATCHING)
    notice = guard_notice.GuardNotice(tmp_path / guard.SWAP_NOTICE)
    assert notice.view() == {key: WATCHING[key] for key in ("policy", "pages_allowed", "state", "healthy", "warning")}


def test_only_a_whole_well_formed_notice_is_shown() -> None:
    def parsed(document) -> dict | None:
        return guard_notice.parse(json.dumps(document).encode())

    assert parsed(WATCHING)["state"] == "watching" and parsed(WATCHING)["warning"] is None
    shown = parsed(WARNED)
    assert shown["state"] == "warned" and shown["warning"] == {
        "utc": "2026-12-18T02:00:05Z", "after_launch_s": 165.2, "pswpin_baseline": 5204, "pswpin": 5205,
        "mem_free_bytes": 4_400_000_000, "mem_available_bytes": 5_270_000_000, "pressure_bytes": 2_720_009_856}
    for broken in (
            {**WATCHING, "schema": "sentinel-guard-swap-notice/2"}, {**WATCHING, "policy": "strict"},
            {**WATCHING, "pages_allowed": 2}, {**WATCHING, "pages_allowed": True}, {**WATCHING, "state": "stopped"},
            {**WATCHING, "healthy": {**HEALTHY, "mem_free_at_least_bytes": "2 GiB"}},
            {**WATCHING, "healthy": {key: HEALTHY[key] for key in list(HEALTHY)[:2]}},
            {**WATCHING, "warning": WARNING},  # a warning in a notice that says nothing happened
            {**WARNED, "warning": None}, {**WARNED, "warning": {**WARNING, "pswpin": 5206}},
            {**WARNED, "warning": {**WARNING, "pswpin": 5204}},
            {**WARNED, "warning": {**WARNING, "pswpout_unchanged": False}},
            {**WARNED, "warning": {**WARNING, "mem_free_bytes": -1}},
            {**WARNED, "warning": {**WARNING, "mem_available_bytes": 5.27e9}},
            {**WARNED, "warning": {**WARNING, "pressure_bytes": True}},
            {**WARNED, "warning": {**WARNING, "after_launch_s": "soon"}},
            {**WARNED, "warning": {**WARNING, "after_launch_s": -1}},
            {**WARNED, "warning": {**WARNING, "utc": "<b>now</b>"}},
            {**WARNED, "warning": {key: value for key, value in WARNING.items() if key != "utc"}},
            [WATCHING], "watching", None):
        assert parsed(broken) is None, broken
    assert guard_notice.parse(b"{") is None and guard_notice.parse(b"\xff\xfe") is None
    assert guard_notice.parse(json.dumps({**WATCHING, "padding": "x" * guard_notice.MAX_BYTES}).encode()) is None


def test_the_file_is_read_only_when_it_changed_and_a_missing_or_broken_one_is_said_to_be_unreadable(tmp_path,
                                                                                                    monkeypatch) -> None:
    path = tmp_path / "swap-notice.json"
    notice = guard_notice.GuardNotice(path)
    assert notice.view() == {"state": "unreadable"}  # not there yet: never "nothing happened"
    path.write_text(json.dumps(WATCHING))
    assert notice.view()["state"] == "watching"
    reads = []
    real = guard_notice.parse
    monkeypatch.setattr(guard_notice, "parse", lambda raw: reads.append(len(raw)) or real(raw))
    for _ in range(5):
        assert notice.view()["state"] == "watching"
    assert reads == []  # unchanged: not read again
    partial = tmp_path / "swap-notice.json.partial"
    partial.write_text(json.dumps(WARNED))
    partial.replace(path)  # as the guard replaces it: whole, in one step
    assert notice.view()["state"] == "warned" and len(reads) == 1
    path.write_text("not a notice")
    assert notice.view() == {"state": "unreadable"}
    path.unlink()
    assert notice.view() == {"state": "unreadable"}
    before = sorted(item.name for item in tmp_path.iterdir())
    notice.view()
    assert sorted(item.name for item in tmp_path.iterdir()) == before  # it only reads


def test_the_page_says_which_rule_the_run_is_under_and_shows_the_warning_with_its_figures() -> None:
    (level, text), = guard_notice.page_notes(guard_notice.parse(json.dumps(WATCHING).encode()))
    assert level == "note" and "SUPERVISED TRIAL swap rule" in text and "not validated" in text
    assert "memory in use below 3.73 GB, MemFree at least 2.15 GB, MemAvailable at least 3.22 GB" in text
    assert "No page has been let pass in this run." in text
    (level, text), = guard_notice.page_notes(guard_notice.parse(json.dumps(WARNED).encode()))
    assert level == "warn" and text.startswith("Memory guard WARNING (supervised trial swap rule): one page was swapped "
                                               "in at 02:00:05 UTC, 165.2 s after the launch")
    assert "swap-in count 5204 to 5205; nothing swapped out; MemAvailable 5.27 GB, MemFree 4.40 GB" in text
    assert "The strict rule would have stopped monitoring there" in text
    assert "any further change of the swap counters stops this run" in text and "whose page moved is not known" in text
    (level, text), = guard_notice.page_notes({"state": "unreadable"})
    assert level == "warn" and "could not be read" in text and "is not known here" in text
    assert guard_notice.page_notes(None) == []


def test_the_status_page_shows_it_in_system_health_only_for_a_run_under_the_trial_rule(tmp_path) -> None:
    db_path = store_with_every_delivery_state(tmp_path)
    path = tmp_path / "swap-notice.json"
    path.write_text(json.dumps(WATCHING))
    strict = StatusServer(0, lambda: SNAPSHOT, db_path, now=lambda: T0 + timedelta(seconds=1))
    trial = StatusServer(0, lambda: SNAPSHOT, db_path, now=lambda: T0 + timedelta(seconds=1),
                         guard_notice=guard_notice.GuardNotice(path).view)
    try:
        # the strict rule: nothing is read and no page or document says anything of the guard
        assert "guard_notice" not in strict.status(for_page=True) and "guard_notice" not in strict.status()
        plain = status_regions(strict.status(for_page=True))["health"]
        assert "guard-notice" not in plain and "swap rule" not in plain
        # the trial rule: the page's documents carry it, the plain /status.json does not
        assert "guard_notice" not in trial.status()
        assert trial.status(for_page=True)["guard_notice"]["state"] == "watching"
        health = status_regions(trial.status(for_page=True))["health"]
        assert "<p class='note guard-notice'>Memory guard: this run is under the SUPERVISED TRIAL swap rule" in health
        assert health.replace(health[health.index("<p class='note guard-notice'>"):health.index("<ul class=comp>")],
                              "") == plain  # nothing else of the region changes
        path.write_text(json.dumps(WARNED))
        health = status_regions(trial.status(for_page=True))["health"]
        assert "<div class='alertbox k-warn guard-notice'>" in health and "one page was swapped in at 02:00:05 UTC" in health
        trial.start()
        code, _, body = get(trial, "/")
        assert code == 200 and b"Memory guard WARNING (supervised trial swap rule)" in body
        code, _, body = get(trial, "/status.json?page=1")
        assert code == 200 and "Memory guard WARNING" in json.loads(body)["page"]["regions"]["health"]
        code, _, body = get(trial, "/status.json")
        assert code == 200 and b"guard" not in body
    finally:
        assert trial.stop(2.0) and strict.stop(2.0)


def test_the_run_command_takes_the_notice_only_with_the_status_page(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("SENTINEL_RTSP_URL", "rtsp://example.invalid:554/sub")
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    assert main(["run", str(config), "--engine", "x", "--data-dir", str(tmp_path / "db"), "--guard-notice",
                 str(tmp_path / "swap-notice.json"), "--status-port", "0"]) == 1
    assert capsys.readouterr().err.strip() == "run: --guard-notice needs the status page (--status-port other than 0)"
    assert not (tmp_path / "db").exists()
