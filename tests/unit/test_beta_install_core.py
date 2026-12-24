"""Enrollment-free core monitoring from a blank installation (beta.2 P1/E26/O2/O1), driven as a tester would, with
Linux stand-ins.

A blank installation is set up for core monitoring: person detection and tracking, the tester's zones, incidents on
the device. This file follows its normal path: install, the selected assets, the engine build, the record, check.sh,
an explicit START, the guard's readiness, one zone entry in the local history, a clean stop, an ordinary uninstall.
Then what must refuse (bad core artifacts, occupied resources, a shortage of memory, a cancelled or lost wait, an
unadmitted selection), with nothing started in any of them; an existing full-profile installation and its
earlier record; and each optional feature added by itself.

Nothing real is started. The launcher scripts are the package's own, with the launch tests' three substitutions
(test_beta_install_launch.py) and two more that the shipped package does not have: the two wait figures of start.sh
are shortened (300 s and 5 s there) so that a bounded wait ends within a test. The memory guard is a stand-in that
judges readiness with the package's own guard function; the camera, the detector and sudo are stand-ins. In the
journey test the runtime is the package's real one with synthetic devices (tests/support/core_runtime_standin.py);
everywhere else it is the launch tests' recorder, which starts nothing and records what it was given.

A pass here says the launcher's and the runtime's own logic behaves as written with stand-ins. It is not a launch,
and it measures nothing about any device.
"""

from __future__ import annotations

import json
import os
import pty
import re
import select
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest
import yaml
from beta_install_fixture import BETA1_LIVE_YAML, RELEASED_BETA1, REPO, said, tree

sys.path.insert(0, str(Path(__file__).parent))  # the launch tests' device and terminal, beside this file
from test_beta_install_launch import NVCC, PASSPHRASE, Launch, Terminal, sealed_again, sha  # noqa: E402

SUB_URL = "rtsp://tester:s3cret-pw@10.9.8.7:554/sub-stream-XYZ"
MAIN_URL = "rtsp://tester:s3cret-pw@10.9.8.7:554/main-stream-XYZ"
ENOUGH = "MemTotal: 7802736 kB\nMemFree: 6300000 kB\nMemAvailable: 6600000 kB\n"
SHORT = "MemTotal: 7802736 kB\nMemFree: 2000000 kB\nMemAvailable: 6600000 kB\n"  # MemFree below the guard's start headroom
# With visual chat: enough for the guard to start, and below the accepted launcher's floor for the scene model.
BELOW_THE_CHAT_FLOOR = "MemTotal: 7802736 kB\nMemFree: 4000000 kB\nMemAvailable: 6600000 kB\n"
# A reading the launcher cannot use: the value is far beyond what a device has, and what awk prints for it is not a
# whole number of bytes (mawk prints 1.024e+23).
UNUSABLE_AVAILABLE = "MemTotal: 7802736 kB\nMemFree: 6300000 kB\nMemAvailable: 99999999999999999999 kB\n"
UNUSABLE_FREE = "MemTotal: 7802736 kB\nMemFree: 99999999999999999999 kB\nMemAvailable: 6600000 kB\n"
# Readings the kernel never writes (it writes "Key: <digits> kB"), which awk would still turn into a number: 0 for a
# missing or non-numeric figure, the numeric prefix of "6300000abc", 1024 times an MB figure. Each must be refused.
NOT_WHAT_THE_KERNEL_WRITES = {
    "MemTotal without a figure": "MemTotal: kB\nMemFree: 6300000 kB\nMemAvailable: 6600000 kB\n",
    "MemTotal not a number": "MemTotal: abc kB\nMemFree: 6300000 kB\nMemAvailable: 6600000 kB\n",
    "MemTotal zero": "MemTotal: 0 kB\nMemFree: 6300000 kB\nMemAvailable: 6600000 kB\n",
    "MemFree in another unit": "MemTotal: 7802736 kB\nMemFree: 6300000 MB\nMemAvailable: 6600000 kB\n",
    "MemFree not a whole number": "MemTotal: 7802736 kB\nMemFree: 6300000.5 kB\nMemAvailable: 6600000 kB\n",
    "MemFree with junk after it": "MemTotal: 7802736 kB\nMemFree: 6300000abc kB\nMemAvailable: 6600000 kB\n",
    "MemFree above MemTotal": "MemTotal: 7802736 kB\nMemFree: 9000000 kB\nMemAvailable: 6600000 kB\n",
}
ZONE = ("zones:\n  - {zone_id: door, rule: restricted, polygon: [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]], "
        "min_duration_s: 1.0}\n")
SCENE_ADAPTER = "#   - {adapter_id: llama-lfm2-vl-scene,"
FACE_ADAPTER = "#   - {adapter_id: legacy-deepface-facenet512-yunet,"
# What the admission check prints for each selection on a record (the runtime's own decisions are tested with the
# real script in test_device_artifacts.py; here the stand-in interpreter prints these).
ADMISSION = {
    "core": ("profile=core\nstream_profile=sub\nnotification_channels=0\ndefault_admission_detector_engine=refused\n"
             "device_artifacts_features=core\ndetector_engine=the_recorded_engine\nresource_validation=pending\n"
             "admission_check=as_expected_for_device_artifacts\n"),
    "core,chat": ("profile=core,chat\nstream_profile=sub\nnotification_channels=0\n"
                  "detector_engine=the_recorded_engine_validation_run_only\n"
                  "scene_admission=files_as_recorded_validation_run_only\nchat_admitted=False\n"
                  "chat_validation_run_allowed=True\nresource_validation=pending\n"
                  "admission_check=as_expected_for_device_artifacts\n"),
    "core,face": ("profile=core,face\nstream_profile=main_single\nnotification_channels=0\nthresholds=unchanged\n"
                  "detector_engine=the_recorded_engine_validation_run_only\nface_admission_validation_run=allowed\n"
                  "resource_validation=pending\nadmission_check=as_expected_for_device_artifacts\n"),
}
# The memory guard's stand-in for this file: it starts the command, and judges readiness as the guard does, with the
# package's own function on the runtime's own starting line. A run that is not ready is stopped at once.
GUARD = r'''"""Stand-in for the memory guard: runs the command after "--", judges readiness with step5_guard.readiness_problem."""
import ctypes, json, os, signal, subprocess, sys, time
sys.path.insert(0, os.path.join(os.getcwd(), "benchmarks", "runner"))
import step5_guard as real
def own_session():
    # As the real guard (step5_guard.Child: start_new_session): the runtime gets a session of its own, so a Ctrl-C in the
    # launcher's window reaches it once, as this guard forwards it, never also directly (beta.2 P1/E26). It is killed if
    # this stand-in dies first (PR_SET_PDEATHSIG), so a failed test leaves no runtime running.
    os.setsid()
    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)
args = sys.argv[1:]
head, command = args[:args.index("--")], args[args.index("--") + 1:]
out = head[head.index("--out") + 1]
required = head[head.index("--require-ready") + 1] if "--require-ready" in head else None
layers = head[head.index("--scene-layers") + 1] if "--scene-layers" in head else real.SCENE_LAYERS
os.makedirs(out, mode=0o700)
json.dump({"guard_args": head}, open(os.path.join(os.environ["FIXTURE"], "guard.json"), "w"))
state = {"interrupted": False, "refused": False}
readiness = {"required": required, "met": False, "reason": "no_starting_line"}
run = os.path.join(out, "run.jsonl")
with open(run, "wb") as stdout, open(os.path.join(out, "run.err"), "wb") as stderr:
    child = subprocess.Popen(command, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL, preexec_fn=own_session)
    def stop(*_):
        state["interrupted"] = True
        child.send_signal(signal.SIGINT)
    signal.signal(signal.SIGINT, stop)
    started = time.monotonic()
    while child.poll() is None:
        if time.monotonic() - started > 180.0:  # a test's run never lasts this long: nothing is left running
            child.kill()
            break
        if readiness["reason"] == "no_starting_line":
            for line in open(run, errors="replace").read().splitlines():
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and item.get("run") == "starting":
                    problem = real.readiness_problem(required, item.get("startup"), layers)
                    readiness.update(met=problem is None, reason=problem)
                    if problem is not None:
                        state["refused"] = True
                        child.send_signal(signal.SIGINT)
                    break
        time.sleep(0.05)
    code = child.wait()
errors = [line for line in open(os.path.join(out, "run.err"), errors="replace").read().splitlines() if line.startswith("run: ")]
status = "readiness_refused" if state["refused"] else "operator_interrupt" if state["interrupted"] else "child_exited"
json.dump({"status": status, "child": {"returncode": code}, "readiness": readiness,
           "guard": {"trigger": None, "peak_pressure_bytes": 1}, "cleanup_clear": True,
           "run_error_label": errors[-1][len("run: "):] if errors else None}, open(os.path.join(out, "result.json"), "w"))
sys.exit(0 if status == "child_exited" and code == 0 else 1)
'''


class Blank(Launch):
    """A device on which nothing of Sentinel exists yet: the package is installed into an empty prefix with a new data
    directory. No optional file is there, nobody is enrolled, and the configuration is the one the installer wrote."""

    EXISTING_FULL_PROFILE = False
    OPTIONAL_FILES = False
    ENROLLED = False
    START_SUBSTITUTIONS = (("WAIT_MAX_S=300 ", "WAIT_MAX_S=6 "), ("WAIT_STEP_S=5 ", "WAIT_STEP_S=1 "))

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        self.fixture("meminfo", ENOUGH)
        self.fixture("admission.out", ADMISSION["core"])

    @property
    def config(self) -> Path:
        return self.data / "config/live.yaml"

    def enable(self, *starts: str) -> None:
        """Uncomment the lines of the installed configuration that begin so, as its own comments tell the tester to."""
        text = self.config.read_text()
        for start in starts:
            assert sum(line.startswith(start) for line in text.splitlines()) == 1, start
        self.config.write_text(uncommented(text, *starts))

    def core_ready(self, zone: bool = False) -> Path:
        """The core path up to its record: the detector weights fetched, the engine built by the package's step (a
        stand-in export), the record written. Returns the record."""
        if zone:
            self.config.write_text(self.config.read_text() + ZONE)
        for step in (self.fetch_assets(), self.build_engine(), self.record_artifacts()):
            assert step.returncode == 0, said(step)
        return self.record

    def real_runtime(self) -> None:
        """From here on `sentinel run` is the package's real runtime with synthetic devices, under a guard stand-in
        that judges readiness with the package's own guard function."""
        (self.tmp / "standin/runtime.py").write_text((REPO / "tests/support/core_runtime_standin.py").read_text())
        (self.tmp / "standin/step5_guard.py").write_text(GUARD)

    def nothing_started(self) -> bool:
        return (not (self.tmp / "runtime.json").exists() and not (self.tmp / "guard.json").exists()
                and not (self.tmp / "detector.loaded").exists())

    def nothing_changed_on_the_device(self) -> bool:
        """No sudo, no desktop command, no process closed: the stand-ins write each to calls.log."""
        return self.calls() == []


def uncommented(text: str, *starts: str) -> str:
    lines = []
    for line in text.splitlines():
        if any(line.startswith(start) for start in starts):
            line = line[2:]
        lines.append(line)
    return "\n".join(lines) + "\n"


def device(kind: type, tmp_path: Path):
    status = Path("/proc/self/status")
    if not status.exists() or not re.search(r"^THP_enabled:\s*1$", status.read_text(), re.M):
        pytest.skip("the launcher requires transparent huge pages enabled for the shell (Linux)")
    return kind(tmp_path)


@pytest.fixture
def blank(tmp_path: Path):
    made = device(Blank, tmp_path)
    yield made
    made.end_terminals()  # a test that failed half-way leaves no launcher, guard or runtime behind


@pytest.fixture
def full(tmp_path: Path):
    made = device(Launch, tmp_path)
    yield made
    made.end_terminals()


def needs_the_llama_build_step() -> None:
    """build-llama.sh itself stops where the CUDA 12.6 compiler's path does not exist (it is never run as a compiler
    here): on a machine that is not a Jetson, a test that runs that step is skipped, as the launch tests' are."""
    if not os.access(NVCC, os.X_OK):
        pytest.skip("build-llama.sh stops where the CUDA 12.6 compiler's path does not exist")


def to_core_start(terminal: Terminal, url: str = SUB_URL) -> None:
    assert terminal.wait_for(r"What opens the camera : only typing START"), terminal.text()
    assert terminal.wait_for(r"READY: memory is sufficient for this launch on a fresh reading"), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(url)
    assert terminal.wait_for(r"THE NEXT STEP OPENS THE CAMERA"), terminal.text()
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")


def incidents(db: Path) -> list[tuple]:
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return connection.execute("SELECT kind, zone_id, severity, status, notifiable_severity FROM incidents").fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def wait_until(check, seconds: float = 40.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    return check()


# ---------------------------------------------------------------- the journey


def test_a_blank_installation_is_core_monitoring_and_needs_no_enrollment_or_optional_file(blank: Blank) -> None:
    launch = blank
    # what the installer wrote and said: core monitoring, and no step of enrollment in its path
    said_at_install = launch.installed_said
    assert f"wrote: {launch.config}" in said_at_install
    for told in ("A new installation is set up for CORE MONITORING", "It needs no enrollment, no passphrase and no optional model",
                 "Next, for core monitoring, in this order", "bash fetch-assets.sh    the detector weights",
                 "Optional, each by itself, each an experimental validation-run feature"):
        assert told in said_at_install, told
    core_steps = said_at_install[said_at_install.index("Next, for core monitoring"):said_at_install.index("Optional, each by itself")]
    assert "identity.sh" not in core_steps and "llama" not in core_steps and "enroll" not in core_steps
    text = launch.config.read_text()
    assert text == (REPO / "packaging/beta-install/templates/live.yaml").read_text()
    assert "adapters:" not in [line.strip() for line in text.splitlines()] and "\ncapture:" not in text
    # the settings: each path under the feature that needs it; nobody is told to enroll for core monitoring
    shown = launch.run("configure.sh", package=launch.installed)
    assert shown.returncode == 0, said(shown)
    assert "core monitoring (person detection and tracking, zones, incidents, the live view):" in shown.stdout
    assert "face recognition:  (optional; only if your configuration enables it)" in shown.stdout
    assert "enrollment    none (needed for face recognition only" in shown.stdout
    assert "enroll yourself first" not in shown.stdout and "MISSING" in shown.stdout  # the engine, not built yet
    # the selected assets: the detector weights, and nothing of an optional feature
    fetched = launch.fetch_assets()
    assert fetched.returncode == 0, said(fetched)
    assert "asset detector_weights: ok" in fetched.stdout
    for other, feature in (("scene_model", "chat"), ("scene_mmproj", "chat"), ("face_weights", "face"), ("face_detector", "face")):
        assert f"asset {other}: not downloaded: only" in fetched.stdout, other
        assert f"bash fetch-assets.sh --features {feature})" in fetched.stdout
    assets = sorted(str(path.relative_to(launch.prefix / "assets")) for path in (launch.prefix / "assets").rglob("*") if path.is_file())
    assert assets == ["engine/yolov8n.pt", "provenance/detector_weights.json"]
    # before the engine is built, the check says what is missing, and for core monitoring only that
    early = launch.check()
    assert early.returncode == 1 and "asset detector_engine: MISSING" in said(early)
    for name in ("scene_model", "scene_mmproj", "llama_server", "face_weights", "face_detector"):
        assert f"asset {name}: not needed (" in said(early), name
    assert "enrollment" not in said(early) and "llama.cpp build this package needs" not in said(early)


def test_the_core_journey_install_check_start_ready_one_zone_entry_stop_uninstall(blank: Blank) -> None:
    launch = blank
    beside_prefix, beside_data = launch.prefix.parent / "beside the prefix", launch.data.parent / "beside the data"
    beside_prefix.write_text("not the installer's")
    beside_data.write_text("not the tester's data directory")
    outside = tree(launch.home)
    record = launch.core_ready(zone=True)  # the tester configured one zone: the lower right of the picture

    # the record: made for core monitoring, and it holds the detector engine alone
    document = json.loads(record.read_text())
    assert document["schema"] == "sentinel-device-artifacts/2" and document["features"] == ["core"]
    assert sorted(document["artifacts"]) == ["detector_engine"]
    assert document["artifacts"]["detector_engine"]["provenance"]["observed"] == "built_by_package_step"
    assert document["resource_validation"] == "pending"

    # check.sh: everything offline, and nothing of an optional feature is asked for
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    out = check.stdout
    assert "BETA_CHECK_PROFILE=core (core monitoring; not selected, and nothing of it is needed: face recognition, visual chat)" in out
    assert "camera stream: SUB; zones configured: 1" in out
    assert "record_features=core" in out and "launch_features=core" in out
    assert "artifact detector_engine: ok (" in out and "artifact_verification=passed" in out
    assert "launch_memory_now=sufficient" in out
    assert out.count("on_device_admission_evidence=pending") == 1 and "resource_validation=pending" in out
    assert out.rstrip().endswith("BETA_CHECK=passed (no credentials asked, no sudo, the camera was not opened, no model was loaded)")
    asked = json.loads((launch.tmp / "runtime-check.json").read_text())
    for flag in ("--scene", "--face", "--face-validation", "--chat", "--identity-retention", "--identity-dir",
                 "--llama-server", "--scene-model"):
        assert flag not in asked["argv"], flag
    for flag in ("--engine", "--workload-thp-disable", "--post-load-release", "--live-preview", "--feature-controls",
                 "--device-artifacts"):
        assert flag in asked["argv"], flag
    assert asked["passphrase_sha256"] is None  # no passphrase exists for core monitoring, not even a placeholder
    given = (launch.tmp / "admission.args").read_text().split("\n")
    assert given[given.index("--features") + 1] == "core"
    assert launch.observations() == [] and launch.nothing_changed_on_the_device()

    # the launch: read only until START; the package's real runtime with synthetic devices from here on
    launch.real_runtime()
    (launch.tmp / "runtime-check.json").unlink()
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    shown = terminal.text()
    assert "What starts           : core monitoring" in shown
    assert "Not selected          : face recognition, visual chat (nothing of it is needed)" in shown
    assert "gallery passphrase" not in shown and "PREPARE" not in shown and "CLOSE" not in shown
    assert "No face recognition: nobody is enrolled, compared or named, and no gallery is opened." in shown
    assert launch.nothing_started() and launch.observations() == []  # nothing yet, not even a folder: START was not typed
    terminal.type("START")
    assert terminal.wait_for(r"Start nothing else on this device until OBS_exit"), terminal.text()
    (observation,) = wait_until(launch.observations)
    # the detector loaded the recorded engine, and the guard counted the run as ready on the runtime's own starting line
    assert wait_until((launch.tmp / "detector.loaded").exists)
    recorded_engine = document["artifacts"]["detector_engine"]["file"]["sha256"]
    assert (launch.tmp / "detector.loaded").read_text().strip() == recorded_engine
    # one zone entry reaches the local history: the person stands in the configured zone
    found = wait_until(lambda: incidents(observation / "db/sentinel.db"))
    assert found == [("zone.restricted_entry", "door", "warning", "open", "warning")], terminal.text()
    port = int((launch.tmp / "status.port").read_text())
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json", timeout=5) as response:
        status = json.loads(response.read())
    assert status["incidents"]["unresolved"] == 1 and status["incidents"]["recent"][0]["zone_id"] == "door"
    assert status["delivery"]["totals"] == {"queued": 0, "attempted": 0, "delivered": 0, "failed": 0, "ambiguous": 0}
    (launch.tmp / "status-n1.json").write_text(json.dumps(status))  # kept: read against the evidence profile below
    time.sleep(1.5)  # the person stays: still one incident, the entry is not recorded again
    assert len(incidents(observation / "db/sentinel.db")) == 1
    # a clean stop from the window. Beta.2 P1/E26: as on a device, the runtime runs in a session of its own (the guard
    # gives it one), so this one Ctrl-C reaches it once, as the guard forwards it; until beta.2 the guard stand-in left
    # it in the launcher's group, where the same Ctrl-C also reached it directly (test_nested_stop_signals.py keeps
    # that double signal covered on its own)
    started = json.loads((launch.tmp / "runtime.json").read_text())
    assert started["session"] != os.getsid(terminal.process.pid)
    assert started["process_group"] != os.getpgid(terminal.process.pid)
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    assert (launch.tmp / "stop-requests.txt").read_text() == "1\n"  # one stop request, handled once
    text = terminal.text()
    assert re.search(r"Observation ended: status=operator_interrupt returncode=0 ready=True ready_reason=None .* camera_opened=yes clean=yes", text), text
    assert "ended_by=you (Ctrl-C or stop.sh)" in text and "enrollment=not_used" in text and "OBS_exit=0" in text
    assert "the incidents of this run are in db/sentinel.db" in text
    # what the launch says it started: core monitoring is on, and what was not selected is not called unavailable
    summary = text[text.index("Features this run started with:"):text.index("Observation ended:")]
    assert "core monitoring (person detection and tracking, your zones, incidents on this device): on" in summary
    assert "face recognition: not selected for this launch (nobody is enrolled, compared or named)" in summary
    assert "visual chat (scene analysis and chat): not selected for this launch" in summary
    assert "UNAVAILABLE" not in summary and "identity retention" not in summary and "chat extras" not in summary
    assert "live view: on" in summary and "feature controls: on (live_view)" in summary
    lines = [json.loads(line) for line in (observation / "guard/run.jsonl").read_text().splitlines()]
    startup = lines[0]["startup"]
    assert startup["detector_problem"] is None and "face" not in startup and "scene_server" not in startup
    assert startup["device_artifacts"]["run"] == "core_monitoring"
    assert startup["device_artifacts"]["compared_with_the_record"] == ["detector_engine"]
    assert startup["device_artifacts"]["resource_validation"] == "pending"
    assert lines[-1]["run"] == "stopped" and lines[-1]["database_closed"] is True
    # what the real runtime wrote in a core run, every line, key and value, and the status page it served with the
    # incident open, fit the strict evidence profile: a core run's evidence can be read by the tools that read a run
    runner = str(REPO / "benchmarks/runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence
    assert face_evidence.read(observation / "guard/run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(launch.tmp / "status-n1.json", "f2").nonconforming == []
    guard = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert guard[guard.index("--require-ready") + 1] == "core" and "--scene-layers" not in guard
    assert "--step4-headroom" in guard and guard[guard.index("--duration-s") + 1] == "3600"
    result = json.loads((observation / "guard/result.json").read_text())
    assert result["readiness"] == {"required": "core", "met": True, "reason": None}
    seen = json.loads((launch.tmp / "runtime.json").read_text())
    assert seen["url_sha256"] == sha(SUB_URL) and seen["passphrase_sha256"] is None and seen["hup_ignored"]
    assert seen["argv"][seen["argv"].index("--device-artifacts") + 1] == str(observation / "device-artifacts.json")
    for flag in ("--scene", "--face", "--chat"):
        assert flag not in seen["argv"], flag
    launched = (observation / "launch.txt").read_text()
    for line in ("features_configured=core", "features_launched=core", "guard_readiness_required=core",
                 "on_device_admission_evidence=pending", "resource_validation=pending", "enrollment=not_used",
                 "display_manager_stopped_by_launcher=0", "history=monitoring"):  # review R7: core is monitoring
        assert line in launched.splitlines(), line
    assert not (observation / "identity-before.txt").exists() and not (observation / "desktop.txt").exists()
    # nowhere: the camera address; nothing of the desktop or of another process was touched
    assert SUB_URL not in text and "s3cret-pw" not in text and launch.secrets_in_files() == []
    assert launch.nothing_changed_on_the_device() and "stand-in scan" not in text
    # the incident is still there after the stop, with its evidence, readable by this build
    assert incidents(observation / "db/sentinel.db") == [("zone.restricted_entry", "door", "warning", "open", "warning")]

    # an ordinary uninstall: the installation goes, the tester's data stays as it is, the neighbours were never written
    data = tree(launch.data)
    removed = launch.run("uninstall.sh", "--yes", package=launch.installed)
    assert removed.returncode == 0, said(removed)
    assert not (launch.prefix / "package").exists() and not (launch.prefix / "assets").exists()
    assert tree(launch.data) == data and (observation / "db/sentinel.db").is_file() and launch.config.is_file()
    assert f"NOT removed, yours to keep or delete: {launch.data}" in removed.stdout
    assert beside_prefix.read_text() == "not the installer's" and beside_data.read_text() == "not the tester's data directory"
    assert tree(launch.home) == outside


def test_tracking_with_no_zone_runs_ready_and_records_no_incident(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()  # the configuration as installed: no zone
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "zones configured: 0" in check.stdout
    assert f"zones=none (people are detected and tracked; no zone alert can occur until you add a zone to {launch.config})" in check.stdout
    launch.real_runtime()
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    assert "Zones: none configured. People are detected and tracked; no zone alert can occur" in terminal.text()
    terminal.type("START")
    assert terminal.wait_for(r"Start nothing else on this device until OBS_exit"), terminal.text()
    (observation,) = wait_until(launch.observations)
    port = int(wait_until((launch.tmp / "status.port").exists) and (launch.tmp / "status.port").read_text())

    def tracked() -> dict | None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json", timeout=5) as response:
                status = json.loads(response.read())
        except OSError:
            return None
        return status if (status.get("live") or {}).get("people") else None

    status = wait_until(tracked)
    assert status is not None, terminal.text()
    assert status["live"]["people"] == 1 and status["incidents"] == {"unresolved": 0, "recent": []}  # one tracked person
    # beta.2 S3: the packaged dashboard says so itself, and gives the page the tracked person's box with the point a
    # zone's rule would test (through `sentinel run` as the launcher starts it: the status page reads the runtime's zones)
    assert "zones" not in status
    page, zones = zone_documents(port)
    assert (zones["state"], zones["zones"]) == ("running", [])
    assert zones["editor"] == "on" and (zones["next"]["source"], zones["next"]["differs"]) == ("configuration", False)
    assert "Person tracking is active.</span>" in page and "</span> No alert zones are configured.</p>" in page
    assert "id=zones-toggle" in page and "<li class=zone " not in page
    marks = zone_marks(port, page)
    [person] = marks["people"]
    assert marks["frame"].startswith("1-") and marks["lag_ms"] < 1000 and person["zones"] == []
    assert (person["track_id"], person["counted"], person["detected"]) == (1, True, True)
    assert person["foot"] == [pytest.approx(460 / 640), pytest.approx(430 / 480)]  # the stand-in's person, bottom centre
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    assert incidents(observation / "db/sentinel.db") == []
    result = json.loads((observation / "guard/result.json").read_text())
    assert result["readiness"]["met"] is True and "OBS_exit=0" in terminal.text()


def zone_documents(port: int) -> tuple[str, dict]:
    """The packaged dashboard as served, and the zones its own documents carry (beta.2 S3)."""
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/dashboard", timeout=5) as response:
        page = response.read().decode()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json?page=1", timeout=5) as response:
        return page, json.loads(response.read())["zones"]


def zone_marks(port: int, page: str) -> dict:
    """A live picture asked for as the page asks (its token, zones=1): the marks that come with it."""
    token = re.search(r'id=frame data-live=on data-token="([0-9a-f]{32})"', page)[1]
    request = urllib.request.Request(f"http://127.0.0.1:{port}/live/frame?zones=1", headers={"X-Sentinel-Token": token})
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.headers["Content-Type"] == "image/jpeg"
        return json.loads(response.headers["X-Zone-Marks"])


SAVED_ZONE = ('{"zone_id": "Doorway", "rule": "restricted", "polygon": [[0.55, 0.25], [0.85, 0.25], [0.85, 0.95], [0.55, 0.95]], '
              '"anchor": "bottom_center", "min_duration_s": 1.0, "gap_tolerance_s": 1.0, "severity": "warning", "schedule": null, '
              '"enabled": %s}')


def saved_zones(launch: Blank, zones: str) -> Path:
    """The dashboard's saved zones file beside the installed configuration, with ``zones`` (JSON) as its list."""
    path = launch.config.with_name("live.zones.json")
    path.write_text('{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T03:04:05Z", "zones": [%s]}\n' % zones)
    path.chmod(0o600)
    return path


def test_the_check_reports_the_zones_saved_from_the_dashboard_and_stops_on_a_saved_file_it_cannot_use(blank: Blank) -> None:
    """Beta.2 S3: the zones a launch starts with are those of the dashboard's saved file when there is one. check.sh
    says where they come from and how many are enabled; when none can alert it says so and what changes that; and a
    saved file this build cannot use stops the check, naming that file, although live.yaml itself is in order."""
    launch = blank
    record = launch.core_ready()
    source = ("zones_source=saved_file (live.zones.json (saved from the dashboard, 2026-12-02T03:04:05Z); the zones: list "
              "of the configuration file itself (0 listed) is not used while that file exists)")
    path = saved_zones(launch, SAVED_ZONE % "true")
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "zones configured: 1; zones enabled: 1" in check.stdout and source in check.stdout.splitlines()
    assert "zones=none" not in check.stdout
    saved_zones(launch, SAVED_ZONE % "false")  # kept, disabled: nothing can alert
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0 and "zones configured: 1; zones enabled: 0" in check.stdout and source in check.stdout.splitlines()
    assert ("zones=none enabled: of the 1 configured, every one is disabled. People are detected and tracked; no zone "
            "alert can occur until one is enabled (Edit zones on the dashboard; it takes effect at the next launch).") in check.stdout.splitlines()
    saved_zones(launch, "")  # a saved file that lists none: live.yaml's own list is not what would change that
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0 and "zones configured: 0; zones enabled: 0" in check.stdout
    assert (f"zones=none: the zones are read from {path}, which lists none. People are detected and tracked; no zone alert can "
            f"occur until you draw one (Edit zones on the dashboard; it takes effect at the next launch), or delete that file to "
            f"return to the zones: list of {launch.config}.") in check.stdout.splitlines()
    assert "zones=none (people are detected and tracked" not in check.stdout and "zones_source=saved_file (" in check.stdout
    for content, why in ((b"{", "the saved zones file is not valid JSON"),
                         (b'{"schema": "sentinel-zones/9", "saved_utc": "2026-12-02T03:04:05Z", "zones": []}',
                          "the saved zones file was not written by this revision")):
        path.write_bytes(content)
        check = launch.check("--device-artifacts", str(record))
        assert check.returncode == 1 and "BETA_CHECK=passed" not in check.stdout, said(check)
        shown = check.stdout + check.stderr
        assert str(path) in shown and why in shown and "delete live.zones.json to return to the configuration file's own zones" in shown
        assert "the configuration did not validate" in shown and "or the zones saved beside it did not" in shown
    path.unlink()  # deleted, as the message says: the installed configuration's own list again
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0 and "zones=none (people are detected and tracked" in check.stdout and "zones_source" not in check.stdout


# The beta.2 rehearsal's doorway (r10, Run B, 2026-11-23), as zone-line.py wrote it into live.yaml.
DOORWAY = ("zones:\n  - {zone_id: Doorway, rule: restricted, polygon: [[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], "
           "[0.41, 0.967]], min_duration_s: 1.0}\n")


def test_the_zone_diagnostic_is_one_launch_s_option_and_draws_the_rule_s_own_decisions(blank: Blank) -> None:
    """check.sh and start.sh --zone-overlay ask the runtime for the zone diagnostic for that launch only; the launch
    says so and records it; the live view's picture shows the rule's own decision. The rehearsal's doorway zone, with
    a person standing on its tiles: the entry is recorded once, as without the diagnostic, and the run's records still
    fit the evidence profile."""
    launch = blank
    launch.config.write_text(launch.config.read_text() + DOORWAY)
    record = launch.core_ready()
    check = launch.check("--device-artifacts", str(record), "--zone-overlay")
    assert check.returncode == 0, said(check)
    assert "diagnostic=zone_overlay (the live view's pictures show the zones, each person's box" in check.stdout
    assert json.loads((launch.tmp / "runtime-check.json").read_text())["argv"].count("--zone-overlay") == 1
    plain = launch.check("--device-artifacts", str(record))
    assert plain.returncode == 0 and "diagnostic=" not in plain.stdout
    assert "--zone-overlay" not in json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    launch.real_runtime()
    launch.fixture("scene", "person 1 0.45 0.935\n")  # feet on the doorway's tiles
    (launch.tmp / "runtime-check.json").unlink()
    terminal = Terminal(launch, "--device-artifacts", str(record), "--zone-overlay")
    to_core_start(terminal)
    assert "ZONE DIAGNOSTIC (opt-in, this launch only)" in terminal.text()
    terminal.type("START")
    assert terminal.wait_for(r"Start nothing else on this device until OBS_exit"), terminal.text()
    (observation,) = wait_until(launch.observations)
    assert wait_until((launch.tmp / "detector.loaded").exists), terminal.text()  # the database exists by then
    found = wait_until(lambda: incidents(observation / "db/sentinel.db"))
    assert found == [("zone.restricted_entry", "Doorway", "warning", "open", "warning")], terminal.text()
    port = int((launch.tmp / "status.port").read_text())

    def counted() -> dict | None:  # the status is refreshed on its own interval: wait until a frame after the entry
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json", timeout=5) as response:
                status = json.loads(response.read())
        except OSError:
            return None
        overlay = ((status.get("components") or {}).get("preview") or {}).get("zone_overlay") or {}
        return status if (overlay.get("decisions") or {}).get("inside") else None

    status = wait_until(counted)
    assert status is not None, terminal.text()
    overlay = status["components"]["preview"]["zone_overlay"]
    assert overlay["decisions"]["entered"] == 1 and overlay["frames_recorded"] > 0 and overlay["holds"] == []
    assert (status["preview"]["frame"]["native_width"], status["preview"]["frame"]["native_height"]) == (640, 480)
    (launch.tmp / "status-n1.json").write_text(json.dumps(status))
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/dashboard", timeout=5) as response:  # a picture is made
        response.read()
    drawn = (launch.tmp / "zone-overlay.txt").read_text().splitlines()
    assert drawn[0].startswith("ZONE CHECK (diagnostic; nothing saved)  frame 1-") and drawn[0].endswith("640x480")
    assert drawn[1] == "zone Doorway: (0.427,0.913) (0.480,0.900) (0.479,0.955) (0.410,0.967) min 1s gap 1s"
    assert any(line.startswith("#1 C 0.90 foot (0.450,0.935) IN Doorway (entered;") for line in drawn), drawn
    # beta.2 S3: the same zone and the same point as numbers, for the page's own drawing (the diagnostic draws them
    # into the picture as well; both come from the rule)
    page, zones = zone_documents(port)
    [zone] = zones["zones"]
    assert zones["state"] == "running" and (zone["zone_id"], zone["enabled"], zone["anchor"]) == ("Doorway", True, "bottom_center")
    assert zone["polygon"] == [[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], [0.41, 0.967]]
    assert ('data-zone="Doorway" data-enabled="1" data-anchor="bottom_center" '
            'data-polygon="[[0.427, 0.913], [0.48, 0.9], [0.479, 0.955], [0.41, 0.967]]"') in page
    marks = zone_marks(port, page)
    [person] = marks["people"]
    assert marks["own"] is True  # with the diagnostic, a picture is made only of a frame the rules have decided on
    assert person["zones"] == [{"zone_id": "Doorway", "point": [pytest.approx(0.45), pytest.approx(0.935)],
                                "inside": True, "active": True}] and person["counted"] is True
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    text = terminal.text()
    assert "zone diagnostic: on, this launch only" in text and "OBS_exit=0" in text
    assert "diagnostic=zone_overlay" in (observation / "launch.txt").read_text().splitlines()
    lines = [json.loads(line) for line in (observation / "guard/run.jsonl").read_text().splitlines()]
    assert lines[0]["startup"]["zone_overlay"] == {"annotated_live_view": True, "frames_kept": 64,
                                                  "max_decisions": 12, "holds_kept": 8, "hold_feet_kept": 600,
                                                  "zones": 1}
    assert not any("zone_overlay" in json.dumps(line) for line in lines[1:])  # memory only: not in later records
    runner = str(REPO / "benchmarks/runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import face_evidence
    assert face_evidence.read(observation / "guard/run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(launch.tmp / "status-n1.json", "f2").nonconforming == []
    assert incidents(observation / "db/sentinel.db") == found  # once, as without the diagnostic


# ---------------------------------------------------------------- refusals: nothing is started


def refused(launch: Blank, *args: str, expected: str) -> str:
    """check.sh and start.sh both stop with ``expected``, before any prompt, and nothing is started or changed."""
    check = launch.check(*args)
    assert check.returncode == 1 and expected in said(check), said(check)
    assert "The camera was not opened." in check.stdout and "BETA_CHECK=passed" not in check.stdout
    terminal = Terminal(launch, *args)
    assert terminal.finish() == 1
    text = terminal.text()
    assert expected in text and "type START" not in text and "camera SUB-stream URL" not in text
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()
    return said(check)


def test_bad_core_artifacts_refuse_the_check_and_the_launch(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    engine = launch.prefix / "assets/engine/yolov8n.engine"
    original = engine.read_bytes()
    # the engine was rebuilt or replaced after it was recorded
    engine.write_bytes(b"another engine, built later")
    told = refused(launch, "--device-artifacts", str(record), expected="this device's files are not as the record says")
    assert "artifact detector_engine: NOT AS RECORDED" in told and "has CHANGED since it was recorded" in told
    # the engine is gone
    engine.unlink()
    refused(launch, "--device-artifacts", str(record), expected="asset detector_engine: MISSING")
    engine.write_bytes(original)
    os.utime(engine, (1_900_000_000, 1_900_000_000))  # the recorded bytes, written again: not the recorded file
    told = refused(launch, "--device-artifacts", str(record), expected="this device's files are not as the record says")
    assert "another modification time" in told
    # a record somebody edited to claim a validation
    document = json.loads(record.read_text())
    record.write_text(json.dumps({**document, "resource_validation": "passed"}))
    refused(launch, "--device-artifacts", str(record), expected='resource_validation is not "pending"')
    # no record at all, and the default admission: an engine built here is not the reference device's
    refused(launch, "--device-artifacts", str(launch.data / "config/absent.json"), expected="there is no device-artifacts record at")
    launch.fixture("admission.out", "profile=core\nstream_profile=sub\nnotification_channels=0\ndetector_engine=refused\n"
                                    "admission_check=failed:detector_engine\n")
    launch.fixture("admission.rc", "1\n")
    told = refused(launch, expected="an admission decision is not as this package expects")
    assert "detector_engine=refused" in told and "the opt-in device-artifacts route" in told


def test_an_engine_the_packages_step_did_not_build_is_never_recorded(blank: Blank) -> None:
    launch = blank
    assert launch.fetch_assets().returncode == 0
    (launch.prefix / "assets/engine/yolov8n.engine").write_bytes(b"an engine copied from somewhere")
    recorded = launch.record_artifacts()
    assert recorded.returncode == 1 and not launch.record.exists()
    assert "artifact detector_engine: yolov8n.engine SHA-256" in recorded.stdout and "[inspected_only]" in recorded.stdout
    assert "NOT USABLE FOR A LAUNCH: detector_engine: its build was not observed by this package's step" in recorded.stdout
    assert "llama_server" not in said(recorded)  # nothing of an optional feature is looked for or missed


def test_a_record_covers_only_the_features_it_names(blank: Blank) -> None:
    needs_the_llama_build_step()
    launch = blank
    record = launch.core_ready()
    # the tester then enables visual chat and puts its files in place, without making a new record
    launch.enable("# adapters:", SCENE_ADAPTER)
    assert launch.fetch_assets("--features", "chat").returncode == 0
    built = launch.run("build-llama.sh", package=launch.installed)
    assert built.returncode == 0, said(built)
    launch.fixture("admission.out", ADMISSION["core,chat"])
    told = refused(launch, "--device-artifacts", str(record), expected="this device's files are not as the record says")
    assert ("REFUSED: features: the record was made for core only: it does not identify the files of visual chat "
            "(scene analysis and chat). Make a record that names it") in told
    assert "record_features=core" in told and "launch_features=core,chat" in told
    # the earlier record is never replaced; moved away, a new one names both
    kept = launch.record_artifacts()
    assert kept.returncode == 1 and "is already there (it was made for: core) and describes other files, other features" in kept.stderr
    record.rename(record.with_suffix(".core"))
    assert launch.record_artifacts().returncode == 0
    assert json.loads(record.read_text())["features"] == ["core", "chat"]
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "BETA_CHECK_PROFILE=core,chat (core monitoring + visual chat; not selected, and nothing of it is needed: face recognition)" in check.stdout
    # and the core record still starts core monitoring once the configuration is core again
    launch.config.write_text((REPO / "packaging/beta-install/templates/live.yaml").read_text())
    launch.fixture("admission.out", ADMISSION["core"])
    again = launch.check("--device-artifacts", str(record.with_suffix(".core")))
    assert again.returncode == 0 and "BETA_CHECK_PROFILE=core (core monitoring;" in again.stdout
    # the record that names more also covers the launch of less: only what the launch uses is checked
    more = launch.check("--device-artifacts", str(record))
    assert more.returncode == 0, said(more)
    assert "record_features=core,chat" in more.stdout and "launch_features=core" in more.stdout
    assert "artifact llama_server: recorded; not used by this launch, not checked" in more.stdout


@pytest.mark.parametrize(("case", "expected"), [
    ("port", "port 18090 or 18081 is already in use"),
    ("runtime", "a Sentinel runtime is running: stop it first"),
    ("model_server", "a llama-server is running: stop it first"),
])
def test_occupied_resources_refuse_before_any_prompt(blank: Blank, case: str, expected: str) -> None:
    launch = blank
    record = launch.core_ready()
    if case == "port":
        launch.command("ss", 'echo "LISTEN 0 5 127.0.0.1:18090 0.0.0.0:*"')
    elif case == "runtime":
        launch.command("pgrep", 'case " $* " in *" -f "*) exit 0 ;; esac; exit 1')
    else:
        launch.command("pgrep", 'case " $* " in *" -x llama-server "*) exit 0 ;; esac; exit 1')
    refused(launch, "--device-artifacts", str(record), expected=expected)


def test_a_shortage_of_memory_is_said_and_nothing_is_closed_stopped_or_started(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", SHORT)
    launch.fixture("desktop", "active\n")  # a desktop is running: the launcher leaves it alone
    check = launch.check("--device-artifacts", str(record))  # the offline check still passes, and says how memory stands
    assert check.returncode == 0, said(check)
    assert ("launch_memory_now=short: MemFree is 2048000000 B; the guard starts with it at least 3500000000 B "
            "(the memory guard's own start conditions)") in check.stdout
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"NOT READY: MemFree is 2048000000 B; the guard starts with it at least 3500000000 B"), terminal.text()
    # every reading, with what the launch needs, and the one that limits it (review O2)
    assert terminal.wait_for(r"Readings, and what this launch needs:"), terminal.text()
    assert terminal.wait_for(r"memory in use \(MemTotal - MemAvailable\) +1231601664 B +needs below 2000000000 B +ok")
    assert terminal.wait_for(r"MemFree +2048000000 B +needs at least 3500000000 B +LIMITING")
    assert terminal.wait_for(r"MemAvailable +6758400000 B +needs at least 4000000000 B +ok")
    assert terminal.wait_for(r"type WAIT to wait for memory \(at most 6 s; a fresh reading every 1 s\), or press Enter to stop: ")
    terminal.type("")
    assert terminal.finish() == 1
    text = terminal.text()
    assert "STOP: not ready: MemFree is 2048000000 B" in text and "Nothing was started" in text
    assert "The camera was not opened." in text and "Nothing was started, closed or changed." in text
    for never in ("PREPARE", "CLOSE", "LIGHTER", "camera SUB-stream URL", "type START", "sudo", "desktop session"):
        assert never not in text, never
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()


def test_a_wait_returns_to_ready_when_memory_recovers_and_start_is_still_the_operators(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", SHORT)
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"type WAIT to wait for memory"), terminal.text()
    terminal.type("WAIT")
    assert terminal.wait_for(r"Waiting for memory, at most 6 s, with a fresh reading every 1 s\. Nothing is closed or changed\."), terminal.text()
    assert terminal.wait_for(r"still short: MemFree is 2048000000 B"), terminal.text()
    launch.fixture("meminfo", ENOUGH)  # the tester closed something in another shell
    assert terminal.wait_for(r"READY: memory is sufficient for this launch on a fresh reading \(MemFree 6451200000 B"), terminal.text()
    assert launch.nothing_started()  # ready is not started: the address and START are still asked for
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): ")
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    terminal.type("")
    assert terminal.finish() == 1 and "STOP: you did not type START" in terminal.text()
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()


def test_a_wait_is_bounded_and_can_be_cancelled(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", SHORT)
    # it ends by itself: memory never recovers
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"type WAIT to wait for memory")
    started = time.monotonic()
    terminal.type("WAIT")
    assert terminal.finish(30.0) == 1
    assert 5.0 <= time.monotonic() - started < 20.0
    text = terminal.text()
    assert "Memory did not recover within 6 s." in text and "STOP: not ready: MemFree is 2048000000 B" in text
    assert text.count("still short:") >= 4 and "type START" not in text
    # Enter cancels it at once
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"type WAIT to wait for memory")
    terminal.type("WAIT")
    assert terminal.wait_for(r"Press Enter to stop waiting\.")
    started = time.monotonic()
    terminal.type("")
    assert terminal.finish() == 1 and time.monotonic() - started < 4.0
    assert "The wait was cancelled." in terminal.text() and "type START" not in terminal.text()
    # so does Ctrl-C
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"type WAIT to wait for memory")
    terminal.type("WAIT")
    assert terminal.wait_for(r"Press Enter to stop waiting\.")
    terminal.interrupt()
    assert terminal.finish() == 1
    assert "STOP: interrupted before the camera was opened; nothing was started" in terminal.text()
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()
    # and so does it when the test runner was started with SIGINT ignored (a background job of a script): the
    # launcher starts with it at its default, as from a login shell, whatever the runner inherited
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        terminal = Terminal(launch, "--device-artifacts", str(record))
    finally:
        signal.signal(signal.SIGINT, previous)
    assert terminal.wait_for(r"type WAIT to wait for memory")
    terminal.type("WAIT")
    assert terminal.wait_for(r"Press Enter to stop waiting\.")
    terminal.interrupt()
    assert terminal.finish() == 1
    assert "STOP: interrupted before the camera was opened; nothing was started" in terminal.text()
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()


@pytest.mark.parametrize("lost", ["hangup", "closed", "hangup_ignored_then_closed", "hangup_ignored_closed_while_short"])
def test_losing_the_controlling_shell_while_waiting_starts_nothing_even_when_memory_then_recovers(
        blank: Blank, lost: str) -> None:
    """Four ways a session is lost while the launcher waits for memory. A hang-up: the launcher's own trap ends it.
    The terminal going away: the kernel hangs up the session whose controlling terminal it was, and the same trap
    ends it. A launcher started with the hang-up signal ignored (a shell cannot trap a signal it was started
    ignoring; nohup does that): the hang-up does nothing, the launcher goes on to READY when memory recovers, and
    still starts nothing, because nobody can type; when the terminal is gone its next read ends it. And the same
    launcher when the terminal goes away during the wait: the wait's own read sees the end of input and ends it at
    once, not at the time limit."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", SHORT)
    terminal = Terminal(launch, "--device-artifacts", str(record), hangup_ignored=lost.startswith("hangup_ignored"))
    assert terminal.wait_for(r"type WAIT to wait for memory")
    terminal.type("WAIT")
    assert terminal.wait_for(r"still short: MemFree"), terminal.text()
    if lost == "hangup_ignored_closed_while_short":  # memory stays short: only the wait's read can notice
        closed = time.monotonic()
        terminal.close()
        while terminal.process.poll() is None and time.monotonic() - closed < 10.0:
            time.sleep(0.05)
        assert terminal.process.poll() == 1 and time.monotonic() - closed < 3.0  # the time limit is 6 s
    elif lost == "closed":  # the terminal itself goes away under the launcher
        terminal.close()
    else:  # the SSH session ends: its processes are hung up
        os.killpg(terminal.process.pid, signal.SIGHUP)
    launch.fixture("meminfo", ENOUGH)  # memory recovers just afterwards: nobody is there to start anything
    if lost == "hangup_ignored_then_closed":
        assert terminal.wait_for(r"READY: memory is sufficient"), terminal.text()  # it could not be told to stop
        assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): ")
        time.sleep(1.0)
        assert terminal.process.poll() is None and launch.nothing_started()  # ready, waiting, and nothing started
        terminal.close()  # the terminal goes away too, as it does when a session is lost
    deadline = time.monotonic() + 20.0
    while terminal.process.poll() is None and time.monotonic() < deadline:
        if lost == "hangup":
            terminal.pump()
        else:
            time.sleep(0.1)
    assert terminal.process.poll() == 1
    time.sleep(1.5)  # nothing follows it
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()
    if lost == "hangup":
        while terminal.pump(0.2):  # what it said as it ended
            pass
        assert "the terminal was lost before the camera was opened; nothing was started" in terminal.text()


def test_memory_is_read_again_after_start_and_a_spike_opens_no_camera(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    launch.fixture("meminfo", SHORT)  # something else took the memory between Ready and START
    terminal.type("START")
    assert terminal.finish() == 1
    text = terminal.text()
    assert "STOP: MemFree is 2048000000 B; the guard starts with it at least 3500000000 B" in text
    assert "The camera was not opened." in text
    assert launch.nothing_started() and launch.nothing_changed_on_the_device()
    assert SUB_URL not in text and launch.secrets_in_files() == []


# ---------------------------------------------------------------- a READY that is provisional (beta.2 doorway batch,
# launch reliability). Two launches on the reference device read READY with 1,969,135,616 and 1,965,555,712 bytes in
# use and were refused at the final admission with 2,006,630,400 and 2,003,828,736: the guard starts with memory in
# use below 2,000,000,000. Reproduced here with controlled memory files; no device memory is read.
START_LIMIT_IN_USE = 2_000_000_000


def in_use(bytes_in_use: int, free_kb: int = 5_000_000) -> str:
    """A memory file whose memory in use (MemTotal - MemAvailable) is exactly ``bytes_in_use`` (a whole number of kB)."""
    assert bytes_in_use % 1024 == 0
    return f"MemTotal: 7802736 kB\nMemFree: {free_kb} kB\nMemAvailable: {7802736 - bytes_in_use // 1024} kB\n"


WHAT_IN_USE = "memory in use (MemTotal - MemAvailable)"


@pytest.mark.parametrize("ready, final", [(1_969_135_616, 2_006_630_400), (1_965_555_712, 2_003_828_736)])
def test_a_ready_reading_is_said_to_be_provisional_with_its_margin_and_the_final_check_decides(
        blank: Blank, ready: int, final: int) -> None:
    """READY states that it is one reading, names the start figure closest to its limit with the bytes to spare,
    keeps the start limits apart from the guard's stop limits for a run under way, and offers a recheck before the
    camera URL is typed. When the figure has risen past the limit by START, the final check refuses, says by how much
    it rose since READY, opens no camera, keeps no URL and retries nothing."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(ready))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"READY: memory is sufficient for this launch on a fresh reading"), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    said = " ".join(terminal.text().split())
    assert "PROVISIONAL: this is one reading, not a reservation" in said
    assert (f"The tightest start figure: {WHAT_IN_USE} is {ready} B, and this launch needs it below "
            f"{START_LIMIT_IN_USE} B: {START_LIMIT_IN_USE - ready} B to spare.") in said
    assert "Start limits apply only before the camera is opened" in said
    for stop_limit in ("at or above 4800000000", "MemFree below 1073741824", "MemAvailable below 2147483648"):
        assert stop_limit in said, stop_limit  # the guard's own figures for a run under way: not start limits
    assert "type RECHECK at the URL prompt" in said
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    launch.fixture("meminfo", in_use(final))  # by the final admission
    terminal.type("START")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert (f"FINAL CHECK: the provisional READY no longer holds. {WHAT_IN_USE} was {ready} B at READY and is {final} B "
            f"now: it changed by {final - ready} B.") in text
    assert f"STOP: {WHAT_IN_USE} is {final} B; the guard starts with it below {START_LIMIT_IN_USE} B" in text
    assert "The camera was not opened." in text and "Nothing is retried for you" in text
    assert launch.nothing_started() and launch.nothing_changed_on_the_device()
    assert SUB_URL not in text and launch.secrets_in_files() == []
    for never in ("sudo", "drop_caches", "swapoff", "pkill", "systemctl stop"):
        assert never not in text, never


def test_a_recheck_before_the_url_reads_memory_again_measures_the_movement_and_asks_for_no_url_once_it_no_longer_fits(
        blank: Blank) -> None:
    """RECHECK at the URL prompt reads memory again, before any address is typed. The launcher says how much the
    figure moved since its previous reading and warns, from that measurement alone, when the movement is as large as
    what is left to spare. A recheck that no longer fits ends the launch there: no URL is asked for again."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(1_969_135_616))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    first = " ".join(terminal.text().split())
    assert "Measured: memory in use moved by 0 B" in first and "WARNING (measured)" not in first
    launch.fixture("meminfo", in_use(1_990_000_640))  # still below the limit, 9,999,360 B to spare
    terminal.type("RECHECK")
    assert terminal.wait_for(r"9999360 B to spare\."), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()  # asked again
    again = " ".join(terminal.text().split())
    assert "Measured: memory in use moved by 20865024 B" in again and "(1969135616 B then, 1990000640 B now)" in again
    assert "WARNING (measured): that movement is as large as the 9999360 B now to spare" in again
    launch.fixture("meminfo", in_use(2_006_630_400))
    terminal.type("RECHECK")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert f"NOT READY on the recheck: {WHAT_IN_USE} is 2006630400 B; the guard starts with it below 2000000000 B" in text
    assert text.count("camera SUB-stream URL (hidden, never saved):") == 2 and "type START" not in text
    assert "The camera was not opened." in text
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()
    assert launch.secrets_in_files() == [] and "RECHECK" not in " ".join(str(path) for path in launch.tmp.rglob("*"))


def test_the_check_says_the_tightest_start_figure_and_its_margin(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(1_965_555_712))
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert (f"launch_memory_tightest={WHAT_IN_USE} is 1965555712 B; needs below 2000000000 B; margin 34444288 B "
            "(a reading, not a reservation)") in check.stdout, said(check)


def test_the_gate_prints_each_start_figures_margin_and_the_guards_own_stop_limits(blank: Blank) -> None:
    """The helper defines no limit: the margins are the readings against the guard's start figures, and the stop
    limits are the guard's constants."""
    launch = blank
    launch.core_ready()
    launch.fixture("meminfo", in_use(1_969_135_616))
    package = launch.package / "lib" / "launch_gate.py"  # the package's own helper, beside the guard it asks
    app = launch.package / "app"
    gate = subprocess.run([sys.executable, "-I", "-B", str(package), "--app", str(app), "--meminfo", str(launch.tmp / "meminfo")],
                          capture_output=True, text=True, timeout=60)
    assert gate.returncode == 0, gate.stdout + gate.stderr
    lines = gate.stdout.splitlines()
    assert f"guard_gate_margin={WHAT_IN_USE}|30864384" in lines
    assert "guard_gate_margin=MemFree|1620000000" in lines  # 5,120,000,000 read, 3,500,000,000 needed
    # the guard's own constants, read from the packaged guard in a process of its own
    constants = subprocess.run(
        [sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import operator_check as g; "
         "print(g.PRESSURE_STOP, g.FREE_FLOOR, g.AVAILABLE_FLOOR)", str(app / "benchmarks" / "runner")],
        capture_output=True, text=True, timeout=60)
    assert constants.returncode == 0, constants.stderr
    pressure_stop, free_floor, available_floor = (int(value) for value in constants.stdout.split())
    assert f"guard_stop_limit={WHAT_IN_USE}|at or above {pressure_stop}" in lines
    assert f"guard_stop_limit=MemFree|below {free_floor}" in lines
    assert f"guard_stop_limit=MemAvailable|below {available_floor}" in lines
    over = subprocess.run([sys.executable, "-I", "-B", str(package), "--app", str(app), "--meminfo", str(launch.tmp / "meminfo")],
                          capture_output=True, text=True, timeout=60) if launch.fixture("meminfo", in_use(2_006_630_400)) is None else None
    assert over.returncode == 3 and f"guard_gate_margin={WHAT_IN_USE}|-6630400" in over.stdout.splitlines()


# ---------------------------------------------------------------- the reading that decides is the guard's, and it comes
# later (the independent review of 17 December 2026, finding 3). The owner's two launches of 16 December passed this
# launcher's own final check and were refused by the guard, which reads memory itself after the launcher has started
# its helpers and the guard: 1,969,135,616 then 2,006,630,400 bytes in use (+37,494,784), and 1,965,555,712 then
# 2,003,828,736 (+38,273,024), both "refused:initial_headroom_refused" before the camera was opened. What added the
# memory is not known. The tests of entry 21 changed the memory file before the launcher's final check, which is not
# the check that refused. Here the guard stand-in decides with the package's own preflight on the memory the fixture
# gives when the guard reads (meminfo.guard), while the launcher's readings stay what they were.
GUARD_BY_PREFLIGHT = r"""import json as _json, os as _os, sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, _os.path.join(_os.getcwd(), "benchmarks", "runner"))
import demo_profile as _profile
import operator_check as _oc
import step5_guard as _real
_fixture = _Path(_os.environ["FIXTURE"])
class _Backend:
    # the guard's own start conditions (step5_guard.preflight, unchanged) on the fixture's memory at this moment
    taken = []
    def thp_self(self): return 1
    def llama_pids(self): return []
    def listeners(self): return [{"port": 18090}] if (_fixture / "guard.port-in-use").exists() else []
    def sample(self):
        later = _fixture / "meminfo.guard"
        sample = {**_profile.read_meminfo(later if later.exists() else _fixture / "meminfo"), "pswpin": 0, "pswpout": 0,
                  "t_mono": 1.0}
        self.taken.append(sample)
        return sample
_head = _sys.argv[1:_sys.argv.index("--")]
_out = _Path(_head[_head.index("--out") + 1])
_backend = _Backend()
_refused = _real.preflight(_backend, _out, "--step4-headroom" in _head)
if _refused:
    _json.dump({"guard_args": _head}, open(_fixture / "guard.json", "w"))
    _out.mkdir(mode=0o700)
    _json.dump({"status": f"refused:{_refused}",
                "preflight_sample": _oc.safe_sample(_backend.taken[0] if _backend.taken else _backend.sample())},
               open(_out / "result.json", "w"))
    _sys.exit(2)
"""


def guard_reads_later(launch: Blank, reading: str) -> None:
    """From here on the guard decides as the package's guard does, on ``reading`` (the memory once the launcher has
    started it); when it starts, the run is the plain stand-in's."""
    from test_beta_install_launch import GUARD as plain

    (launch.tmp / "standin/step5_guard.py").write_text(GUARD_BY_PREFLIGHT + plain)
    launch.fixture("meminfo.guard", reading)


def earlier_launch(launch: Blank, name: str, launcher_in_use: int, guard_in_use: int, refused: bool = True,
                   launcher_free: int | None = 5_120_000_000, guard_free: int = 5_120_000_000) -> None:
    """A synthetic record of an earlier launch of this installation, as start.sh and the guard leave it: the launcher's
    final reading in launch.txt, the guard's own first reading in guard/result.json. ``launcher_free`` None: a record
    without the launcher's MemFree."""
    run = launch.data / "observe" / name
    (run / "guard").mkdir(parents=True, mode=0o700)
    free = "" if launcher_free is None else f"memfree_before_launch_bytes={launcher_free}\n"
    (run / "launch.txt").write_text("kind=live_observation_validates_nothing\nhistory=monitoring\n"
                                    f"{free}in_use_before_launch_bytes={launcher_in_use}\n")
    sample = {"MemTotal": 7_990_001_664, "MemFree": guard_free, "MemAvailable": 7_990_001_664 - guard_in_use,
              "pswpin": 0, "pswpout": 0, "t_mono": 1.0, "pressure_bytes": guard_in_use}
    result = ({"status": "refused:initial_headroom_refused", "preflight_sample": sample} if refused
              else {"status": "operator_interrupt", "baseline": sample, "child": {"returncode": 0}})
    (run / "guard" / "result.json").write_text(json.dumps(result))


@pytest.mark.parametrize("ready, guard_read", [
    (1_969_135_616, 2_006_630_400), (1_965_555_712, 2_003_828_736),  # 16 December
    (1_966_833_664, 2_000_113_664), (1_966_542_848, 2_000_556_032),  # beta.2 fix13: the two refusals since, as recorded
])
def test_the_guards_own_later_reading_refuses_and_the_launcher_says_what_the_guard_read_and_by_how_much_it_rose(
        blank: Blank, ready: int, guard_read: int) -> None:
    """The owner's two launches, as they happened: READY, RECHECK and this launcher's final check all read the
    earlier figure and pass; the guard reads later, more, and refuses. READY must have said that the guard's reading
    comes after this launcher has started its helpers and the guard; the closing must say that the provisional READY
    did not hold, give the guard's own reading with the condition that refused, and the measured rise since this
    launcher's final check, without naming a cause."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(ready))
    guard_reads_later(launch, in_use(guard_read))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    said_ready = " ".join(terminal.text().split())
    assert "PROVISIONAL: this is one reading, not a reservation" in said_ready
    assert ("The memory guard takes its own reading after START, once this launcher has started its helpers and the "
            "guard itself: later than every reading here, and it alone decides") in said_ready
    assert f"{START_LIMIT_IN_USE - ready} B to spare." in said_ready
    terminal.type("RECHECK")  # reads the same: a recheck cannot see what the launch itself will add
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    terminal.type("START")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "FINAL CHECK:" not in text  # this launcher's own final check passed, as on the device
    assert "Observation ended: status=refused:initial_headroom_refused" in text and "camera_opened=no" in text
    assert ("GUARD CHECK: the provisional READY did not hold. The memory guard read memory itself, after this launcher "
            "had started it, and refused to start (initial_headroom_refused): "
            f"{WHAT_IN_USE} is {guard_read} B; the guard starts with it below {START_LIMIT_IN_USE} B.") in text
    assert (f"The guard's reading: MemFree 5120000000 B, MemAvailable {7802736 * 1024 - guard_read} B, memory in use "
            f"{guard_read} B.") in text
    assert (f"Measured: memory in use was {ready} B at READY, {ready} B at this launcher's final check and {guard_read} B "
            f"in the guard's reading: {guard_read - ready} B more than at the final check. These readings do not say "
            "what added it.") in text
    assert "The camera was not opened." in text and "Nothing is retried for you" in text
    assert not (launch.tmp / "runtime.json").exists() and launch.nothing_changed_on_the_device()
    assert SUB_URL not in text and launch.secrets_in_files() == []
    for never in ("sudo", "drop_caches", "swapoff", "pkill", "systemctl stop"):
        assert never not in text, never


def test_ready_says_what_this_installations_earlier_launches_measured_and_warns_when_such_a_rise_exceeds_the_margin(
        blank: Blank) -> None:
    """Nothing is assumed about what a launch adds: the launcher reads what this installation's own earlier launches
    recorded (its final reading, and the guard's own first reading) and says the measured rises. It warns, from those
    measurements alone, when the largest is as large as what is now to spare; with room to spare it only says them;
    with no launch on record it says that nothing was measured here."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(1_969_135_616))  # 30,864,384 B to spare
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    none_yet = " ".join(terminal.text().split())
    assert ("No earlier launch of this installation is on record: how much memory in use rises between this "
            "launcher's final check and the guard's own reading has not been measured here.") in none_yet
    assert "WARNING (measured): a rise" not in none_yet
    terminal.type("")
    assert terminal.finish() == 1
    earlier_launch(launch, "obs-20261216T101500Z", 1_969_135_616, 2_006_630_400)
    earlier_launch(launch, "obs-20261216T113000Z", 1_965_555_712, 2_003_828_736)
    earlier_launch(launch, "obs-20261216T120000Z", 1_500_000_256, 1_537_000_448, refused=False)  # one that started
    (launch.data / "observe" / "obs-20261216T130000Z").mkdir(mode=0o700)  # a folder without records: not counted
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    tight = " ".join(terminal.text().split())
    assert ("Measured in this installation's 3 earlier launches on record: from this launcher's final check to the "
            "guard's own first reading, memory in use rose by 37000192 B to 38273024 B.") in tight
    assert ("WARNING (measured): a rise of 38273024 B, as measured then, is as large as the 30864384 B now to spare: "
            "the guard would refuse this launch after START. Nothing is opened if it does, and nothing is retried "
            "for you.") in tight
    terminal.type("")
    assert terminal.finish() == 1
    launch.fixture("meminfo", in_use(1_200_000_000 - 1_200_000_000 % 1024))  # about 800 MB to spare
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    roomy = " ".join(terminal.text().split())
    assert "memory in use rose by 37000192 B to 38273024 B." in roomy and "WARNING (measured): a rise" not in roomy
    terminal.type("")
    assert terminal.finish() == 1
    assert launch.nothing_started() and launch.nothing_changed_on_the_device()


@pytest.mark.parametrize("launcher_reads, guard_reads, outcome", [
    (2_000_000_000, 2_000_000_000, "not ready"),          # the limit itself is not below the limit
    (1_999_998_976, 2_000_000_000, "refused by the guard"),  # 1,024 B to spare at READY; the guard reads the limit
    (1_999_998_976, 1_999_998_976, "started"),            # one kilobyte under it, at both: it starts
])
def test_the_start_limit_is_strict_at_the_launcher_and_at_the_guard(blank: Blank, launcher_reads: int, guard_reads: int,
                                                                     outcome: str) -> None:
    """The guard starts with memory in use below 2,000,000,000 bytes: at the limit it refuses, one kilobyte under it
    it starts. The launcher's readings use the same condition, and the guard's own decides."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(launcher_reads))
    guard_reads_later(launch, in_use(guard_reads))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    if outcome == "not ready":
        assert terminal.wait_for(r"NOT READY"), terminal.text()
        terminal.type("")
        assert terminal.finish() == 1
        text = " ".join(terminal.text().split())
        assert f"{WHAT_IN_USE} is 2000000000 B; the guard starts with it below 2000000000 B" in text
        assert "camera SUB-stream URL" not in text and launch.nothing_started()
        return
    assert terminal.wait_for(r"1024 B to spare\."), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    terminal.type("START")
    if outcome == "started":
        assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
        assert (launch.tmp / "runtime.json").exists()
        terminal.interrupt()
        assert terminal.finish() == 0, terminal.text()
        text = " ".join(terminal.text().split())
        assert "GUARD CHECK" not in text and "Observation ended: status=operator_interrupt" in text
        return
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=refused:initial_headroom_refused" in text
    assert f"{WHAT_IN_USE} is 2000000000 B; the guard starts with it below 2000000000 B." in text
    assert "1024 B more than at the final check" in text and not (launch.tmp / "runtime.json").exists()


def test_a_guard_refusal_that_is_not_about_memory_is_not_called_a_ready_that_did_not_hold(blank: Blank) -> None:
    """The guard also refuses when a port it needs is in use, a model server already runs or its folder exists. READY
    was a statement about memory: such a refusal is named as what it is, with no memory reading beside it."""
    launch = blank
    record = launch.core_ready()
    guard_reads_later(launch, ENOUGH)
    launch.fixture("guard.port-in-use", "")
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    terminal.type("START")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=refused:port_in_use" in text and "camera_opened=no" in text
    assert ("GUARD CHECK: the memory guard refused to start (port_in_use). That is not one of its memory conditions, "
            "and no memory reading decided it.") in text
    assert "the provisional READY did not hold" not in text and "The guard's reading:" not in text
    assert "The camera was not opened." in text and not (launch.tmp / "runtime.json").exists()
    assert SUB_URL not in text and launch.secrets_in_files() == []


def test_a_launch_with_room_to_spare_starts_although_the_guard_reads_more_than_the_launcher_did(blank: Blank) -> None:
    """The healthy launch: the guard reads 37 MB more than the launcher's final check, as on the device, and there is
    room for it. It starts; nothing is said of a refusal, and the next launch has this one's measured rise on record."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(1_500_000_256))
    guard_reads_later(launch, in_use(1_537_000_448))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    assert (launch.tmp / "runtime.json").exists()
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    text = " ".join(terminal.text().split())
    assert "GUARD CHECK" not in text and "FINAL CHECK" not in text and "WARNING (measured)" not in text
    assert "WARNING (forecast" not in text and "Measured: MemFree moved by 0 B" in text  # beta.2 fix13
    assert "Observation ended: status=operator_interrupt" in text and "camera_opened=yes" in text
    assert SUB_URL not in text and launch.secrets_in_files() == []


def test_every_figure_of_one_ready_block_comes_from_one_reading_of_the_memory(blank: Blank) -> None:
    """The memory file gives a different reading every time it is opened (each one whole, as the kernel writes it).
    READY's MemFree, MemAvailable, the tightest start figure with its margin, and the "now" of the measured movement
    must all be the same reading. Before, one block mixed the shell's own three reads with the helper's."""
    import threading

    launch = blank
    record = launch.core_ready()
    pipe = launch.tmp / "meminfo"
    pipe.unlink()
    os.mkfifo(pipe)
    total_kb, stop = 7802736, threading.Event()

    def serve() -> None:
        index = 0
        while not stop.is_set():
            with open(pipe, "w") as out:  # waits for a reader; one whole reading per opening
                if stop.is_set():
                    return
                index += 1
                out.write(f"MemTotal: {total_kb} kB\nMemFree: {5_000_000 + index} kB\n"
                          f"MemAvailable: {total_kb - 1_464_844 - 1000 * index} kB\n")
            time.sleep(0.05)  # the reader has seen the end of this reading before the next opening

    server = threading.Thread(target=serve, daemon=True)
    server.start()
    try:
        terminal = Terminal(launch, "--device-artifacts", str(record))
        assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): ", timeout=60.0), terminal.text()
        block = " ".join(terminal.text().split())
        terminal.type("")
        assert terminal.finish() == 1
    finally:
        stop.set()
        closer = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)  # lets the server's pending opening return
        server.join(timeout=10)
        os.close(closer)
    ready = re.search(r"READY: memory is sufficient for this launch on a fresh reading \(MemFree (\d+) B, MemAvailable (\d+) B\)", block)
    tight = re.search(r"The tightest start figure: memory in use \(MemTotal - MemAvailable\) is (\d+) B", block)
    moved = re.search(r"\((\d+) B then, (\d+) B now\)", block)
    assert ready and tight and moved, block
    by_free = int(ready[1]) // 1024 - 5_000_000
    by_available = (total_kb - 1_464_844 - int(ready[2]) // 1024) // 1000
    by_tightest = (int(tight[1]) // 1024 - 1_464_844) // 1000
    by_now = (int(moved[2]) // 1024 - 1_464_844) // 1000
    assert by_free == by_available == by_tightest == by_now >= 1, (by_free, by_available, by_tightest, by_now)


@pytest.mark.parametrize("reading", [UNUSABLE_AVAILABLE, UNUSABLE_FREE, "MemTotal: 7802736 kB\nMemFree: 6300000 kB\n", "",
                                     NOT_WHAT_THE_KERNEL_WRITES["MemTotal without a figure"],
                                     NOT_WHAT_THE_KERNEL_WRITES["MemFree above MemTotal"]])
def test_a_memory_reading_the_launcher_cannot_use_is_never_ready(blank: Blank, reading: str) -> None:
    """The reading must be understood before it can pass: a figure that is missing, or is not a whole number, is a
    refusal, never a silent pass (the released launcher stopped on one; so must this)."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", reading)
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"NOT READY: memory could not be read"), terminal.text()
    assert terminal.wait_for(r"type WAIT to wait for memory")
    terminal.type("")
    assert terminal.finish() == 1
    text = terminal.text()
    assert "READY: memory is sufficient" not in text and "type START" not in text and "camera SUB-stream URL" not in text
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0 and "launch_memory_now=short: memory could not be read" in check.stdout, said(check)


def test_a_reading_that_becomes_unusable_after_ready_opens_no_camera(blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    launch.fixture("meminfo", UNUSABLE_AVAILABLE)  # between Ready and START the reading stops making sense
    terminal.type("START")
    assert terminal.finish() == 1, terminal.text()
    text = terminal.text()
    assert "STOP: memory could not be read" in text and "The camera was not opened." in text
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()


@pytest.mark.parametrize("reading", [UNUSABLE_FREE, *NOT_WHAT_THE_KERNEL_WRITES.values()],
                         ids=["MemFree beyond any device", *NOT_WHAT_THE_KERNEL_WRITES])
def test_with_visual_chat_an_unusable_reading_is_never_ready_either(full: Launch, reading: str) -> None:
    """With visual chat the launcher's own figures decide (gate 1): a reading the kernel never writes is not taken
    for a number, and a total that is zero or below what it says is free is not a total."""
    launch = full
    launch.fixture("meminfo", reading)
    terminal = Terminal(launch)
    assert terminal.wait_for(r"NOT READY: memory could not be read"), terminal.text()
    assert terminal.wait_for(r"type WAIT to wait for memory")
    terminal.type("")
    assert terminal.finish() == 1
    text = terminal.text()
    assert "READY: memory is sufficient" not in text and "type START" not in text and "LIGHTER" not in text
    assert not (launch.tmp / "runtime.json").exists() and not (launch.tmp / "guard.json").exists()
    assert not any(call.startswith("sudo") for call in launch.calls())


# ---------------------------------------------------------------- a lighter profile: only once validated (review O2)

VALIDATED_WITH = {"memfree_bytes_at_least": 3_500_000_000, "memavailable_bytes_at_least": 4_000_000_000,
                  "in_use_bytes_below": 2_000_000_000}


def validated(launch: Launch, profile: str = "face-without-chat", **change) -> None:
    """The installed package's profile record, as a later revision would carry it once a profile was validated on the
    target hardware: synthetic here (a test fixture), then sealed again so that every check of the package still runs."""
    path = launch.installed / "manifest/profiles.json"
    record = json.loads(path.read_text())
    (item,) = [item for item in record["lighter"] if item["id"] == profile]
    item["validation"] = {"state": "validated", "hardware": "a synthetic Jetson (test fixture)",
                          "evidence": "a synthetic comparison (test fixture)", "desktop_session": "allowed",
                          "needs": dict(VALIDATED_WITH)}
    for key, value in change.items():
        if key in ("features", "instead_of"):
            item[key] = value
        elif value is None:
            del item["validation"][key]
        else:
            item["validation"][key] = value
    path.write_text(json.dumps(record, indent=1) + "\n")
    sealed_again(launch.installed)


def to_the_lighter_prompt(launch: Launch, prompt: str) -> Terminal:
    terminal = Terminal(launch)
    assert terminal.wait_for(r"NOT READY: "), terminal.text()
    assert terminal.wait_for(prompt), terminal.text()
    return terminal


def test_a_lighter_profile_that_is_not_validated_is_never_offered_even_when_it_would_fit(full: Launch) -> None:
    """The shipped record validates no lighter profile: no supervised comparison has run on a compatible Jetson. The
    launch without visual chat would fit the guard's start conditions here, and it is still not offered."""
    launch = full
    launch.fixture("meminfo", BELOW_THE_CHAT_FLOOR)
    check = launch.check()
    assert check.returncode == 0, said(check)
    assert "headless_session=yes" in check.stdout and "lighter_offer_now=none" in check.stdout
    assert ("lighter_not_offered=face-without-chat (core,face): not validated on the target hardware (no supervised "
            "comparison of this profile has run on a compatible Jetson (hardware check 3)") in check.stdout
    terminal = to_the_lighter_prompt(launch, r"type WAIT to wait for memory \(at most 300 s; a fresh reading every 5 s\), or press Enter to stop: ")
    text = terminal.text()
    assert re.search(r"MemFree +4096000000 B +needs at least 5680693248 B +LIMITING", text), text
    assert "No lighter profile is offered:" in text and "face-without-chat (core,face): not validated on the target hardware" in text
    assert "A validated lighter profile fits now" not in text and "type LIGHTER" not in text
    terminal.type("LIGHTER")  # not offered: the word is not taken
    assert terminal.finish() == 1
    assert "STOP: not ready: MemFree 4096000000 B is below the launch floor 5680693248 B" in terminal.text()
    assert "This launch:" not in terminal.text()
    assert not (launch.tmp / "runtime.json").exists() and not (launch.tmp / "guard.json").exists()
    assert not any(call.startswith("sudo") for call in launch.calls())


def test_a_validated_lighter_profile_that_fits_is_offered_with_what_it_leaves_out_and_only_the_operator_chooses_it(
        full: Launch) -> None:
    launch = full
    validated(launch)
    launch.fixture("meminfo", BELOW_THE_CHAT_FLOOR)
    prompt = r"type LIGHTER to launch face-without-chat this once, WAIT to wait for memory \(at most 300 s\), or press Enter to stop: "
    terminal = to_the_lighter_prompt(launch, prompt)
    text = terminal.text()
    assert ("A validated lighter profile fits now: face-without-chat, which starts core monitoring, face recognition "
            "and leaves out visual chat.") in text, text
    assert ("Not available in it: scene analysis, chat. Validated: a synthetic Jetson (test fixture); a synthetic "
            "comparison (test fixture); desktop session allowed. Nothing is chosen for you") in text
    terminal.type("")  # not chosen: nothing is launched in its place
    assert terminal.finish() == 1 and "STOP: not ready: MemFree 4096000000 B" in terminal.text()
    assert not (launch.tmp / "runtime.json").exists() and not (launch.tmp / "guard.json").exists()
    time.sleep(1.1)  # observation folders are named by the second
    terminal = to_the_lighter_prompt(launch, prompt)
    terminal.type("LIGHTER")
    assert terminal.wait_for(r"This launch: face-without-chat, without visual chat \(your configuration is unchanged; the next launch asks again\)\."), terminal.text()
    assert terminal.wait_for(r"READY: memory is sufficient for this launch on a fresh reading"), terminal.text()
    assert terminal.wait_for(r"camera MAIN-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(MAIN_URL)
    assert terminal.wait_for(r"gallery passphrase \(hidden, never saved\): ")
    terminal.type(PASSPHRASE)
    assert terminal.wait_for(r"LIGHTER LAUNCH, as you chose: face-without-chat; visual chat is left out this once\.")
    assert terminal.wait_for(r"type START to open the camera now")
    assert not (launch.tmp / "runtime.json").exists()  # START is still the operator's
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    seen = json.loads((launch.tmp / "runtime.json").read_text())
    for flag in ("--face", "--face-validation", "--identity-retention"):
        assert flag in seen["argv"], flag
    for flag in ("--scene", "--chat", "--chat-validation", "--llama-server"):
        assert flag not in seen["argv"], flag
    guard = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert guard[guard.index("--require-ready") + 1] == "face_windows" and "--scene-layers" not in guard
    launched = (launch.observations()[-1] / "launch.txt").read_text().splitlines()
    assert "features_configured=core,face,chat" in launched and "features_launched=core,face" in launched
    assert "lighter_profile=face-without-chat" in launched and "history=validation" in launched  # R7: face is validation
    assert ("lighter_profile_validated=a synthetic Jetson (test fixture); a synthetic comparison (test fixture); "
            "desktop session allowed") in launched
    assert (launch.data / "config/live.yaml").read_text() == BETA1_LIVE_YAML  # the configuration is the tester's
    assert set(launch.calls()) == {"systemctl is-active display-manager"}, launch.calls()  # no sudo, nothing stopped


def test_with_a_desktop_running_a_validated_desktop_profile_is_offered_and_no_wait_is(full: Launch) -> None:
    """The busy owner's case: the desktop runs, so visual chat cannot launch, and the validated lighter profile, which
    allows a desktop session, fits. It is offered; a wait is not, because a running desktop does not pass by itself."""
    launch = full
    validated(launch)
    launch.fixture("desktop", "active\n")
    terminal = to_the_lighter_prompt(launch, r"type LIGHTER to launch face-without-chat this once, or press Enter to stop: ")
    text = terminal.text()
    assert "NOT READY: visual chat needs a headless session, and the desktop (display-manager) is active" in text
    assert "A validated lighter profile fits now: face-without-chat" in text and "type WAIT" not in text
    terminal.type("WAIT")  # not offered: not taken
    assert terminal.finish() == 1 and "STOP: not ready: visual chat needs a headless session" in terminal.text()
    assert "Waiting for memory" not in terminal.text() and not (launch.tmp / "runtime.json").exists()
    time.sleep(1.1)
    terminal = to_the_lighter_prompt(launch, r"type LIGHTER to launch face-without-chat this once, or press Enter to stop: ")
    terminal.type("LIGHTER")
    assert terminal.wait_for(r"READY: memory is sufficient for this launch"), terminal.text()
    assert terminal.wait_for(r"camera MAIN-stream URL \(hidden, never saved\): ")
    terminal.type(MAIN_URL)
    assert terminal.wait_for(r"gallery passphrase \(hidden, never saved\): ")
    terminal.type(PASSPHRASE)
    assert terminal.wait_for(r"type START to open the camera now")
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    assert "--scene" not in json.loads((launch.tmp / "runtime.json").read_text())["argv"]
    assert set(launch.calls()) == {"systemctl is-active display-manager"}, launch.calls()  # the desktop was left running


@pytest.mark.parametrize("case", ["below_its_own_figure", "headless_only_with_a_desktop", "guard_refuses",
                                  "incomplete_record", "another_selection"])
def test_an_ineligible_lighter_profile_is_not_offered_and_the_reason_is_given(full: Launch, case: str) -> None:
    launch = full
    launch.fixture("meminfo", BELOW_THE_CHAT_FLOOR)
    expected = {
        "below_its_own_figure": "face-without-chat (core,face): MemAvailable is 6758400000 B; it was validated with it "
                                "at least 7000000000 B",
        "headless_only_with_a_desktop": "face-without-chat (core,face): it was validated only without a desktop session, "
                                        "and the desktop is active",
        "guard_refuses": "face-without-chat (core,face): the memory guard's own start conditions are not met: MemFree is "
                         "2048000000 B; the guard starts with it at least 3500000000 B",
        "incomplete_record": "face-without-chat (core,face): its validation record is incomplete, so it cannot be used",
        "another_selection": "face-without-chat (core): this launcher starts only the selection without visual chat "
                             "(core,face)",
    }[case]
    if case == "below_its_own_figure":
        validated(launch, needs={**VALIDATED_WITH, "memavailable_bytes_at_least": 7_000_000_000})
    elif case == "headless_only_with_a_desktop":
        validated(launch, desktop_session="not_allowed")
        launch.fixture("desktop", "active\n")
    elif case == "guard_refuses":
        validated(launch)
        launch.fixture("meminfo", SHORT)
    elif case == "incomplete_record":
        validated(launch, needs=None)
    else:  # a record that would leave face recognition out too: this launcher never starts less than it is told to
        validated(launch, features="core")
    terminal = Terminal(launch)
    assert terminal.wait_for(r"No lighter profile is offered:"), terminal.text()
    if case == "headless_only_with_a_desktop":
        assert terminal.finish() == 1  # the desktop is the limit and no wait helps: it stops, with the one step named
    else:
        assert terminal.wait_for(r"type WAIT to wait for memory"), terminal.text()
        terminal.type("LIGHTER")
        assert terminal.finish() == 1
    text = terminal.text()
    assert expected in text, text
    assert "A validated lighter profile fits now" not in text and "This launch:" not in text
    assert not (launch.tmp / "runtime.json").exists() and not (launch.tmp / "guard.json").exists()


def test_a_chosen_lighter_profile_is_read_again_when_chosen_and_after_start(full: Launch) -> None:
    """READY says it was decided on a fresh reading: after LIGHTER is typed the profile is judged again, on a new
    reading, and again immediately before the camera would open."""
    launch = full
    validated(launch)
    launch.fixture("meminfo", BELOW_THE_CHAT_FLOOR)
    terminal = to_the_lighter_prompt(launch, r"type LIGHTER to launch face-without-chat this once")
    launch.fixture("meminfo", SHORT)  # something else took the memory while the operator read the choice
    terminal.type("LIGHTER")
    assert terminal.finish() == 1, terminal.text()
    text = terminal.text()
    assert ("STOP: not ready for face-without-chat either: the lighter profile face-without-chat no longer fits: the "
            "memory guard's own start conditions are not met: MemFree is 2048000000 B") in text, text
    assert "READY: memory is sufficient" not in text and "camera MAIN-stream URL" not in text
    time.sleep(1.1)
    launch.fixture("meminfo", BELOW_THE_CHAT_FLOOR)
    terminal = to_the_lighter_prompt(launch, r"type LIGHTER to launch face-without-chat this once")
    terminal.type("LIGHTER")
    assert terminal.wait_for(r"camera MAIN-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(MAIN_URL)
    assert terminal.wait_for(r"gallery passphrase \(hidden, never saved\): ")
    terminal.type(PASSPHRASE)
    assert terminal.wait_for(r"type START to open the camera now")
    validated(launch, needs={**VALIDATED_WITH, "memavailable_bytes_at_least": 7_000_000_000})  # judged on what it records
    terminal.type("START")
    assert terminal.finish() == 1, terminal.text()
    assert ("STOP: the lighter profile face-without-chat no longer fits: MemAvailable is 6758400000 B; it was "
            "validated with it at least 7000000000 B") in terminal.text()
    assert "The camera was not opened." in terminal.text()
    assert not (launch.tmp / "runtime.json").exists() and not (launch.tmp / "guard.json").exists()
    assert launch.observations() == []


def test_fetch_assets_takes_one_selection_and_says_so(blank: Blank) -> None:
    both = blank.fetch_assets("--features", "face", "--only", "scene_model")
    assert both.returncode == 2 and "usage: bash fetch-assets.sh [--features face|chat|face,chat | --only ID]" in said(both)
    assert not (blank.prefix / "assets").exists()  # nothing was fetched for a command that was not understood
    assert blank.fetch_assets("--only").returncode == 1 and blank.fetch_assets("--features").returncode == 1
    for after_an_empty_one in (("--only", "scene_model"), ("--features", "chat")):  # an empty first argument
        refused = blank.fetch_assets("", *after_an_empty_one)
        assert refused.returncode == 2 and "usage: bash fetch-assets.sh" in said(refused), said(refused)
    assert not (blank.prefix / "assets").exists()


@pytest.mark.parametrize("answer", ["", "start", "START now", "WAIT", "LIGHTER"])
def test_core_monitoring_opens_no_camera_unless_start_is_typed(blank: Blank, answer: str) -> None:
    launch = blank
    record = launch.core_ready()
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    terminal.type(answer)
    assert terminal.finish() == 1
    assert "STOP: you did not type START" in terminal.text() and "The camera was not opened." in terminal.text()
    assert launch.nothing_started() and launch.observations() == [] and launch.nothing_changed_on_the_device()


def test_a_detector_that_does_not_load_never_counts_as_ready(blank: Blank) -> None:
    """The record is right and every check passes; then the engine the runtime is given at launch is not the recorded
    one (replaced after the launcher's last look). The real runtime's detector refuses it, the guard's own readiness
    function sees a detector problem on the starting line, and the run is stopped at once."""
    launch = blank
    record = launch.core_ready(zone=True)
    launch.real_runtime()
    guard = launch.tmp / "standin/step5_guard.py"
    engine = launch.prefix / "assets/engine/yolov8n.engine"
    guard.write_text(guard.read_text().replace(
        'os.makedirs(out, mode=0o700)', f'os.makedirs(out, mode=0o700)\nopen({str(engine)!r}, "wb").write(b"X" * 40)'))
    runtime = launch.tmp / "standin/runtime.py"
    # the runtime's own refusal of a changed engine comes before anything loads; to reach the detector's own check
    # the stand-in lets that first comparison pass, as if the file changed between the two
    runtime.write_text(runtime.read_text().replace(
        "    cli.load_device_artifacts = without_fixture_marker(cli.load_device_artifacts)\n",
        "    cli.load_device_artifacts = without_fixture_marker(cli.load_device_artifacts)\n"
        "    from sentinel import demo_runtime\n"
        "    demo_runtime.device_engine_problem = lambda engine, artifacts: None\n"))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    to_core_start(terminal)
    terminal.type("START")
    assert terminal.finish() == 1, terminal.text()
    text = terminal.text()
    assert re.search(r"Observation ended: status=readiness_refused .* ready=False ready_reason=detector_problem:engine_hash_mismatch", text), text
    assert "ended_by=the guard: the run did not become ready" in text and "OBS_exit=1" in text
    (observation,) = launch.observations()
    assert not (launch.tmp / "detector.loaded").exists() and incidents(observation / "db/sentinel.db") == []


# ---------------------------------------------------------------- an existing full-profile installation


def as_revision_9_wrote_it(record: Path) -> None:
    """Rewrite a record as revision 9 (v2.0.0-beta.1) wrote one: schema 1, no feature list, every file."""
    document = json.loads(record.read_text())
    assert document["features"] == ["core", "face", "chat"]
    del document["features"]
    document["schema"] = "sentinel-device-artifacts/1"
    document["purpose"] = ("identifies this device's own files for experimental validation runs; it is not a resource "
                           "profile and measures nothing")
    record.write_text(json.dumps(document, indent=1, sort_keys=True) + "\n")


def test_the_configuration_revision_9_wrote_is_the_full_profile_and_is_kept(full: Launch) -> None:
    released = subprocess.run(["git", "-C", str(REPO), "show", f"{RELEASED_BETA1}:packaging/beta-install/templates/live.yaml"],
                              capture_output=True, check=True).stdout.decode()
    assert BETA1_LIVE_YAML == released  # the fixture's configuration is the released template
    assert (full.data / "config/live.yaml").read_text() == BETA1_LIVE_YAML  # installing over it changed nothing
    check = full.check()
    assert check.returncode == 0, said(check)
    assert "BETA_CHECK_PROFILE=core,face,chat (core monitoring + face recognition + visual chat); camera stream: MAIN" in check.stdout
    argv = json.loads((full.tmp / "runtime-check.json").read_text())["argv"]
    for flag in ("--scene", "--face", "--face-validation", "--identity-retention", "--chat", "--chat-validation"):
        assert flag in argv, flag
    given = (full.tmp / "admission.args").read_text().split("\n")
    assert given[given.index("--features") + 1] == "core,face,chat"


def test_installing_again_keeps_the_configuration_the_enrollment_the_record_and_the_runs(full: Launch) -> None:
    needs_the_llama_build_step()
    launch = full
    record = launch.recorded()
    (launch.data / "observe/obs-20261116T090000Z").mkdir(parents=True)
    (launch.data / "observe/obs-20261116T090000Z/launch.txt").write_text("an earlier run's record\n")
    (launch.data / "config/site.conf").write_text(f"ENGINE={launch.prefix / 'assets/engine/yolov8n.engine'}\n")
    before = tree(launch.data)
    again = launch.install()
    assert again.returncode == 0, said(again)
    assert tree(launch.data) == before  # nothing of the tester's was rewritten, the core template least of all
    assert f"kept: {launch.data / 'config/live.yaml'} (your configuration is never overwritten)" in again.stdout
    assert f"kept: {launch.data / 'identity'} (an enrollment is there; the installer never reads or changes it)" in again.stdout
    assert "An installation that was already configured keeps its configuration, and with it what it starts." in " ".join(again.stdout.split())
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0 and "BETA_CHECK_PROFILE=core,face,chat" in check.stdout, said(check)


def test_an_existing_full_profile_record_is_still_verified_and_launched_as_the_full_profile(full: Launch) -> None:
    needs_the_llama_build_step()
    launch = full
    record = launch.recorded()
    as_revision_9_wrote_it(record)
    check = launch.check("--device-artifacts", str(record))
    assert check.returncode == 0, said(check)
    assert "record_features=core,face,chat (a record of an earlier revision: the full profile's)" in check.stdout
    assert "launch_features=core,face,chat" in check.stdout
    for role in ("detector_engine", "llama_server", "scene_model", "scene_mmproj", "face_model_weights", "face_detector_weights"):
        assert f"artifact {role}: ok (" in check.stdout, role
    assert "artifact_verification=passed" in check.stdout
    # the runtime's own reader takes it as it always did
    from sentinel import device_artifacts

    read = device_artifacts.load(record)
    assert (read.schema, read.features) == ("sentinel-device-artifacts/1", ("core", "face", "chat"))
    # the launch is the full profile's, with the accepted launcher's prompts and the guard's full requirement
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"What starts           : core monitoring \+ face recognition \+ visual chat"), terminal.text()
    assert terminal.wait_for(r"camera MAIN-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(MAIN_URL)
    assert terminal.wait_for(r"gallery passphrase \(hidden, never saved\): ")
    terminal.type(PASSPHRASE)
    assert terminal.wait_for(r"type START to open the camera now")
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    terminal.interrupt()
    assert terminal.finish() == 0, terminal.text()
    guard = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert guard[guard.index("--require-ready") + 1] == "face_chat_windows" and guard[guard.index("--scene-layers") + 1] == "25/25"
    seen = json.loads((launch.tmp / "runtime.json").read_text())
    for flag in ("--scene", "--face", "--face-validation", "--identity-retention", "--chat", "--chat-validation"):
        assert flag in seen["argv"], flag
    assert seen["passphrase_sha256"] == sha(PASSPHRASE) and "enrollment=unchanged" in terminal.text()
    (observation,) = launch.observations()
    assert "features_launched" not in (observation / "launch.txt").read_text()  # the full selection: its record is as it was


# ---------------------------------------------------------------- each optional feature, by itself


def test_visual_chat_is_added_by_itself_with_its_own_files_and_no_enrollment(blank: Blank) -> None:
    needs_the_llama_build_step()
    launch = blank
    launch.core_ready()
    launch.enable("# adapters:", SCENE_ADAPTER)
    launch.fixture("admission.out", ADMISSION["core,chat"])
    # its own requirements, each said by itself: the scene files, then the llama.cpp build
    missing = launch.check()
    assert missing.returncode == 1 and "asset scene_model: MISSING" in said(missing)
    assert "asset face_weights: not needed (face recognition is not selected)" in said(missing)
    fetched = launch.fetch_assets("--features", "chat")
    assert fetched.returncode == 0 and "asset scene_model: ok" in fetched.stdout, said(fetched)
    assert "asset face_weights: not downloaded" in fetched.stdout
    missing = launch.check()
    assert missing.returncode == 1 and "asset llama_server: MISSING" in said(missing)
    assert launch.run("build-llama.sh", package=launch.installed).returncode == 0
    launch.record.rename(launch.record.with_suffix(".core"))
    assert launch.record_artifacts().returncode == 0
    document = json.loads(launch.record.read_text())
    assert document["features"] == ["core", "chat"]
    assert sorted(document["artifacts"]) == ["detector_engine", "llama_server", "scene_mmproj", "scene_model"]
    check = launch.check("--device-artifacts", str(launch.record))
    assert check.returncode == 0, said(check)
    assert "camera stream: SUB" in check.stdout and "launch_floor_bytes=5680693248" in check.stdout
    argv = json.loads((launch.tmp / "runtime-check.json").read_text())["argv"]
    for flag in ("--scene", "--chat", "--chat-validation", "--llama-server", "--scene-model", "--scene-mmproj"):
        assert flag in argv, flag
    for flag in ("--face", "--face-validation", "--identity-retention", "--identity-dir"):
        assert flag not in argv, flag
    terminal = Terminal(launch, "--device-artifacts", str(launch.record))
    assert terminal.wait_for(r"What starts           : core monitoring \+ visual chat"), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now")
    assert "gallery passphrase" not in terminal.text()
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()  # the stand-ins handle Ctrl-C
    terminal.interrupt()
    terminal.finish()
    guard = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert guard[guard.index("--require-ready") + 1] == "core_chat" and guard[guard.index("--scene-layers") + 1] == "25/25"
    assert json.loads((launch.tmp / "runtime.json").read_text())["passphrase_sha256"] is None


def test_face_recognition_is_added_by_itself_with_its_own_enrollment_and_no_scene_model(blank: Blank) -> None:
    launch = blank
    launch.core_ready()
    launch.enable("# adapters:", FACE_ADAPTER)
    launch.fixture("admission.out", ADMISSION["core,face"].replace("stream_profile=main_single", "stream_profile=sub"))
    # its own requirements, each said by itself: the face weights, the enrollment, the main stream
    missing = launch.check()
    assert missing.returncode == 1 and "asset face_weights: MISSING" in said(missing)
    assert "asset scene_model: not needed (visual chat (scene analysis and chat) is not selected)" in said(missing)
    assert launch.fetch_assets("--features", "face").returncode == 0
    unenrolled = launch.check()
    assert unenrolled.returncode == 1 and "there is no enrollment at" in said(unenrolled)
    assert "Core monitoring needs none: remove the face adapter's line" in said(unenrolled)
    launch.enroll()
    # the main stream is face recognition's: without its line the selection is refused, and it says which stream
    told = launch.check()
    assert told.returncode == 1 and "the stream profile is 'sub' in" in said(told)
    assert "reads 'main_single'" in said(told)
    launch.enable("# capture: {stream_profile: main_single}")
    launch.fixture("admission.out", ADMISSION["core,face"])
    launch.record.rename(launch.record.with_suffix(".core"))
    assert launch.record_artifacts().returncode == 0
    document = json.loads(launch.record.read_text())
    assert document["features"] == ["core", "face"]
    assert sorted(document["artifacts"]) == ["detector_engine", "face_detector_weights", "face_model_weights"]
    check = launch.check("--device-artifacts", str(launch.record))
    assert check.returncode == 0, said(check)
    assert "BETA_CHECK_PROFILE=core,face (core monitoring + face recognition; not selected, and nothing of it is needed: visual chat); camera stream: MAIN" in check.stdout
    argv = json.loads((launch.tmp / "runtime-check.json").read_text())
    assert argv["passphrase_sha256"] == sha("check-only-not-a-passphrase")
    for flag in ("--face", "--face-validation", "--identity-retention", "--identity-dir"):
        assert flag in argv["argv"], flag
    for flag in ("--scene", "--chat", "--llama-server"):
        assert flag not in argv["argv"], flag
    terminal = Terminal(launch, "--device-artifacts", str(launch.record))
    assert terminal.wait_for(r"What starts           : core monitoring \+ face recognition"), terminal.text()
    assert terminal.wait_for(r"camera MAIN-stream URL \(hidden, never saved\): "), terminal.text()
    terminal.type(MAIN_URL)
    assert terminal.wait_for(r"gallery passphrase \(hidden, never saved\): ")
    terminal.type(PASSPHRASE)
    assert terminal.wait_for(r"type START to open the camera now")
    assert "PREPARE" not in terminal.text() and "CLOSE" not in terminal.text()  # no launch has that preparation (review O2)
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()  # the stand-ins handle Ctrl-C
    terminal.interrupt()
    terminal.finish()
    guard = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert guard[guard.index("--require-ready") + 1] == "face_windows" and "--scene-layers" not in guard
    assert "enrollment=unchanged" in terminal.text() and launch.nothing_changed_on_the_device()


def test_the_installed_configuration_enables_each_feature_by_its_own_lines() -> None:
    """The template's comment lines, uncommented as it says, are valid and select exactly what they name."""
    from sentinel.config import parse_config

    template = (REPO / "packaging/beta-install/templates/live.yaml").read_text()
    core = parse_config(yaml.safe_load(template))
    assert core.adapters == [] and core.capture.stream_profile == "sub" and core.zones == [] and not core.notifications.channels
    chat = parse_config(yaml.safe_load(uncommented(template, "# adapters:", SCENE_ADAPTER)))
    assert [a.adapter_id for a in chat.adapters] == ["llama-lfm2-vl-scene"] and chat.capture.stream_profile == "sub"
    face = parse_config(yaml.safe_load(uncommented(template, "# adapters:", FACE_ADAPTER, "# capture: {stream_profile")))
    assert [a.adapter_id for a in face.adapters] == ["legacy-deepface-facenet512-yunet"]
    assert face.capture.stream_profile == "main_single"
    both = parse_config(yaml.safe_load(uncommented(template, "# adapters:", SCENE_ADAPTER, FACE_ADAPTER, "# capture: {stream_profile")))
    released = parse_config(yaml.safe_load(BETA1_LIVE_YAML))
    assert both.adapters == released.adapters and both.capture == released.capture  # the full profile, as revision 9 had it
    zoned = parse_config(yaml.safe_load(uncommented(template, "# zones:", "#   - {zone_id: door")))
    assert [zone.zone_id for zone in zoned.zones] == ["door"] and zoned.adapters == []


def test_the_guide_says_what_the_launcher_does_for_core_monitoring() -> None:
    """The tester's guide and the launcher are changed together: the figures and words a tester is told are the ones
    the script has."""
    package = REPO / "packaging/beta-install"
    script, guide = (package / "start.sh").read_text(), " ".join((package / "QUICKSTART.md").read_text().split())
    assert "WAIT_MAX_S=300 " in script and "WAIT_STEP_S=5 " in script
    assert "reads memory again every 5 s for at most 300 s and returns to READY as soon as a reading fits" in guide
    for told in ("**A new installation starts core monitoring:**", "**Nobody is enrolled for it:**",
                 "**Core monitoring** is then two questions: the camera's **sub-stream URL** (hidden, never saved), and last **START**.",
                 "it closes no program, stops no desktop, drops no cache and never asks for sudo",
                 "Before START the launcher changes nothing on your device, whatever you selected",
                 "marking the one that limits it (`LIMITING`)",
                 "offers no wait for it (it is not a shortage that passes)",
                 "**In this revision no lighter profile is validated**",
                 "**STOP-DESKTOP** (`sudo systemctl stop display-manager`; nothing is disabled)",
                 "**DROP-CACHE** (`sync; sudo sysctl -w vm.drop_caches=1`, once)",
                 "`--restore` starts only a desktop that this step stopped",
                 "Enter, Ctrl-C or a lost SSH session ends the wait; so does the time limit.",
                 "After START memory is read once more, immediately before the camera is opened.",
                 "offers **LIGHTER** for this one launch", "It never makes that choice for you, your configuration is not changed",
                 "A reading that cannot be understood (a figure missing or not a whole number of kB, or more memory free or available than the total) is NOT READY, never a pass.",
                 # beta.2 fix14 (the review's finding 5): earlier builds were launched on the reference device, and the
                 # guide no longer says that no figure was measured and that core monitoring was never launched
                 "**no start figure has been established for core monitoring alone**",
                 "MemFree ≥ 3,500,000,000 B, MemAvailable ≥ 4,000,000,000 B and memory in use below 2,000,000,000 B",
                 "**A record covers only the features it names:**",
                 "`bash fetch-assets.sh --features face`", "`bash fetch-assets.sh --features chat`",
                 "**Core monitoring and visual chat need no enrollment: skip this section unless you enable face recognition**",
                 "`on_device_admission_evidence=chat_qualification_record` with the matching record.",
                 "Every other check ends with `on_device_admission_evidence=pending`",
                 "Core monitoring alone, the device-artifacts route and a start with a desktop running have no new measurements"):
        assert told in guide, told
    for word in ("READY: memory is sufficient", "NOT READY: ", "type WAIT to wait for memory", "type LIGHTER to launch $LIGHTER_ID this once",
                 'echo "on_device_admission_evidence=pending', "BETA_CHECK_PROFILE="):
        assert word in script, word
    # no launch path has a command that changes the device (review O2): those are the separate headless step's only
    headless = (package / "prepare-headless.sh").read_text()
    for changing in ("sudo systemctl stop display-manager", "sudo sysctl -w vm.drop_caches=1", "sudo -v",
                     "sudo systemctl start display-manager"):
        assert changing in headless and changing not in script, changing


# ---------------------------------------------------------------- the guard's swap rule (beta.2 fix13)
# Two core-monitoring runs on the reference device were stopped by the guard on one page of pswpin each, with nothing
# swapped out and memory far from every limit. Here the launcher starts the REAL guard (step5_guard.main, its rules and
# its supervision unchanged) with a backend that reads the fixture's memory file and swap counters ($FIXTURE/swap.counters,
# "pswpin pswpout", which the test changes while the run goes on) and reports no other llama-server and no listener, so
# that a test never meets what this machine runs. The runtime is the package's real one with synthetic devices.
GUARD_REAL_RULES = r'''"""Stand-in for the memory guard: the real step5_guard.main with the fixture's memory and swap counters."""
import ctypes, os, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.join(os.getcwd(), "benchmarks", "runner"))
import demo_profile as profile
import step5_guard as real
fixture = Path(os.environ["FIXTURE"])
def own_session():  # as the real Child (a session of its own), and killed if this stand-in dies first
    os.setsid()
    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)
class Child(real.Child):
    def __init__(self, argv, stdout, stderr):
        with open(stdout, "wb") as out, open(stderr, "wb") as err:
            self.process = subprocess.Popen(argv, stdout=out, stderr=err, stdin=subprocess.DEVNULL, preexec_fn=own_session)
        self.pid = self.process.pid
    def signal(self, signum):  # the guard has asked the runtime to stop: said for the test, then as the real one
        (fixture / "stop.requested").write_text(str(int(signum)))
        return super().signal(signum)
class Backend(real.SystemBackend):
    listeners = staticmethod(lambda: [])
    llama_pids = staticmethod(lambda: [])
    def sample(self):
        later = fixture / "meminfo.guard"
        counters = fixture / "swap.counters"
        after_stop = fixture / "swap.counters.after-stop"  # (beta.2 fix14) what the counters read once a stop was asked for
        if after_stop.exists() and (fixture / "stop.requested").exists():
            counters = after_stop
        counts = counters.read_text().split()
        return {"t_mono": time.monotonic(), **profile.read_meminfo(later if later.exists() else fixture / "meminfo"),
                "pswpin": int(counts[0]), "pswpout": int(counts[1])}
    def spawn(self, argv, stdout, stderr):
        return Child(argv, stdout, stderr)
args = sys.argv[1:]
(fixture / "guard.json").write_text(__import__("json").dumps({"guard_args": args[:args.index("--")]}))
real.SystemBackend = Backend
sys.exit(real.main(args))
'''


def swap_counters(launch: Blank, pswpin: int, pswpout: int = 48013) -> None:
    """What the guard's next reading of the system's swap counters gives (replaced whole, as /proc/vmstat changes)."""
    partial = launch.tmp / "swap.counters.partial"
    partial.write_text(f"{pswpin} {pswpout}\n")
    partial.replace(launch.tmp / "swap.counters")


def real_guard(launch: Blank) -> None:
    launch.real_runtime()
    (launch.tmp / "standin/step5_guard.py").write_text(GUARD_REAL_RULES)
    swap_counters(launch, 5204)


def health(launch: Blank) -> str:
    """The dashboard's System health region as its own page document carries it."""
    port = int((launch.tmp / "status.port").read_text())
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json?page=1", timeout=5) as response:
        return " ".join(json.loads(response.read())["page"]["regions"]["health"].split())


class Viewer:
    """A dashboard page in a visible browser tab, as far as the runtime can tell (beta.2 fix15). Since the review of
    20 December 2026 the guard lets a page of swap pass only while somebody is shown to have the dashboard open: the
    page's script says so each time it has shown the guard's notice. This does what that script does, every 0.3 s:
    it asks for the page's own document and posts back the notice's number and state, with this page's origin and
    token (``POST /guard/notice/seen``). ``close`` is the tab closed, or the SSH tunnel gone."""

    def __init__(self, launch: Blank, every_s: float = 0.3) -> None:
        self.launch, self.every_s, self.sent = launch, every_s, 0
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        while not self.stopped.wait(self.every_s):
            try:
                port = int((self.launch.tmp / "status.port").read_text())
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json?page=1", timeout=5) as response:
                    page = json.loads(response.read())["page"]
                shown = re.search(r"data-notice-seq='(\d+)' data-notice-state='(watching|warned)'",
                                  page["regions"]["health"])
                if shown is None or not page.get("token"):
                    continue
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/guard/notice/seen", method="POST",
                    data=json.dumps({"seq": int(shown[1]), "state": shown[2]}).encode(),
                    headers={"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
                             "X-Sentinel-Token": page["token"]})
                urllib.request.urlopen(request, timeout=5).close()
                self.sent += 1
            except (OSError, ValueError, KeyError):
                continue

    def close(self) -> None:
        self.stopped.set()
        self.thread.join(10)


def started(launch: Blank, terminal: Terminal) -> Path:
    to_core_start(terminal)
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 60), terminal.text()
    assert wait_until(lambda: (launch.tmp / "status.port").exists(), 30)
    (run,) = launch.observations()
    return run


def test_one_page_swapped_in_stops_core_monitoring_under_the_default_strict_rule_and_the_closing_says_why(
        blank: Blank) -> None:
    """The reproduction of the two stops through the launcher: no option given, the guard's strict rule, unchanged.
    One page of pswpin, nothing swapped out, memory far from every limit: monitoring stops, and the closing names the
    counter, both readings and the memory at that reading, and says that this is the strict rule, not a memory limit."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Terminal(launch, "--device-artifacts", str(record))
    run = started(launch, terminal)
    box = " ".join(terminal.text().split())
    assert "Guard's swap rule : strict: any change of the system's swap counters stops the run." in box
    assert "SUPERVISED TRIAL" not in box
    assert "--swap-policy" not in json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert "--guard-notice" not in json.loads((launch.tmp / "runtime.json").read_text())["argv"]
    assert "guard-notice" not in health(launch) and "swap rule" not in health(launch)
    swap_counters(launch, 5205)
    assert terminal.finish(90) == 1
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=guard_stop" in text and "memory_stop=swap_counter_change" in text
    assert "swap_rule=" not in text and "SWAP WARNING" not in text
    assert "ended_by=the guard (a memory or sampling limit; see memory_stop above)" in text
    assert re.search(r"GUARD STOP: the memory guard stopped monitoring [0-9.]+ s after the launch: the system's count "
                     r"of pages swapped in \(pswpin\) was 5204 when this run began and read 5205: a change of \+1\. "
                     r"Memory at that reading: MemAvailable 6758400000 B, MemFree 6451200000 B, memory in use "
                     r"1231601664 B\.", text), text
    assert ("That is the guard's strict swap rule, the default: any change of those counters stops the run, whatever "
            "the memory reading. The counters are the whole system's: whose page moved is not known.") in text
    assert "guard_swap_rule=strict" in (run / "launch.txt").read_text().splitlines()
    assert not (run / "guard" / "swap-notice.json").exists()
    result = json.loads((run / "guard" / "result.json").read_text())
    assert "swap_policy" not in result and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert SUB_URL not in text and launch.secrets_in_files() == []


def test_the_supervised_trial_rule_is_asked_for_by_name_and_one_page_is_a_warning_on_the_dashboard_and_in_the_closing(
        blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Terminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    run = started(launch, terminal)
    box = " ".join(terminal.text().split())
    assert "Guard's swap rule : SUPERVISED TRIAL, as you asked (below)." in box
    assert "SUPERVISED TRIAL: the guard's swap rule (opt-in, this launch only)" in box
    assert "a CANDIDATE, not validated and never the default" in box
    assert "The start limits and the explicit START are unchanged" in box
    guard_args = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert guard_args[guard_args.index("--swap-policy") + 1] == "one_page_in_supervised_core_trial"
    assert guard_args[guard_args.index("--require-ready") + 1] == "core" and "--step4-headroom" in guard_args
    argv = json.loads((launch.tmp / "runtime.json").read_text())["argv"]
    assert argv[argv.index("--guard-notice") + 1] == str(run / "guard" / "swap-notice.json")
    assert wait_until(lambda: "SUPERVISED TRIAL swap rule" in health(launch), 20), health(launch)
    assert "No page had been let pass when the guard last renewed this notice (it renews it every 2 s" in health(launch)
    # beta.2 fix14 (the review's finding 4): the operator's terminal is told at once. The guard's own output goes to
    # guard-console.log; its line for the operator is written to this launcher's terminal, when the rule is taken ...
    assert guard_args[guard_args.index("--operator-notice") + 1] == f"/proc/{terminal.process.pid}/fd/2"
    # beta.2 fix15: and the terminal that is typed on, which the guard compares with it
    assert guard_args[guard_args.index("--operator-input") + 1] == f"/proc/{terminal.process.pid}/fd/0"
    assert "Memory guard: the SUPERVISED TRIAL swap rule is in force for this run" in " ".join(terminal.text().split())
    assert "SWAP WARNING" not in terminal.text().replace("writes a SWAP WARNING on this terminal", "")
    notice = run / "guard" / "swap-notice.json"
    first = json.loads(notice.read_text())["renewed"]
    # beta.2 fix15: nobody has the dashboard open yet, and the guard says so on the dashboard itself: no page would
    # be let pass. Then a page in a visible tab acknowledges the notice (the Viewer), and supervision is live.
    assert wait_until(lambda: "The guard does NOT see live supervision now (no visible tab of this dashboard had "
                              "acknowledged its notice)" in health(launch), 20), health(launch)
    viewer = Viewer(launch)
    try:
        assert terminal.wait_for(r"Memory guard: supervision is live \(this terminal, and a visible dashboard tab", 30), (
            terminal.text())
        assert wait_until(lambda: "The guard sees live supervision now" in health(launch), 20), health(launch)
        swap_counters(launch, 5205)
        # ... and when the page is let pass, while the run goes on (before fix14: nothing here until the closing
        # lines). Fix15: the line is provisional and promises nothing; the line after it says what became of it
        assert terminal.wait_for(r"SWAP WARNING \(supervised trial rule, PROVISIONAL\): pswpin 5204 -> 5205 at "
                                 r"[0-9.]+ s; pswpout unchanged; MemAvailable 6758400000 B\. The strict rule would "
                                 r"have stopped here\. The run goes on ONLY IF the dashboard's visible tab "
                                 r"acknowledges this warning within 6 s", 20), terminal.text()
        assert terminal.wait_for(r"SWAP WARNING acknowledged by the dashboard: the run goes on\.", 20), terminal.text()
        assert terminal.process.poll() is None
        assert wait_until(lambda: json.loads(notice.read_text())["allowance"] == "acknowledged", 20)
        renewed = json.loads(notice.read_text())["renewed"]
        assert renewed["seq"] > first["seq"] and renewed["boot_id"] == first["boot_id"]  # renewed, by the same guard
        said = wait_until(lambda: "under the trial rule this run went on" in health(launch) and health(launch), 20)
        assert said and "one page was swapped in at" in said and "swap-in count 5204 to 5205; nothing swapped out" in said
        assert "any further change of the swap counters stops this run" in said
        time.sleep(1.0)  # the run goes on: still running a second later, with nothing more said by the guard
        assert terminal.process.poll() is None
        terminal.interrupt()
        assert terminal.finish(90) == 0, terminal.text()
    finally:
        viewer.close()
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=operator_interrupt" in text and "memory_stop=None" in text
    assert "swap_rule=one_page_in_supervised_core_trial swap_warnings=1" in text and "clean=yes" in text
    assert ("guard_swap_rule=SUPERVISED TRIAL (a candidate, not validated): one page swapped in, once in the run, is a "
            "recorded warning; everything else stops the run as under the strict rule.") in text
    assert re.search(r"SWAP WARNING \(supervised trial rule\): one page was swapped in [0-9.]+ s after the launch "
                     r"\(swap-in count 5204 to 5205; nothing swapped out\)\. Memory at that reading: MemAvailable "
                     r"6758400000 B, MemFree 6451200000 B, memory in use 1231601664 B\. The strict rule would have "
                     r"stopped monitoring there\. A visible dashboard tab acknowledged the warning, and under the "
                     r"trial rule the run went on\.", text), text
    assert "GUARD STOP" not in text and "GUARD CONDITION" not in text and "OBS_exit=0" in text
    assert "could not be written to this terminal" not in text and "guard_swap_warnings=unknown" not in text
    assert "NOT DELIVERED" not in text and "withdrawn" not in text
    lines = (run / "launch.txt").read_text().splitlines()
    assert "guard_swap_rule=one_page_in_supervised_core_trial" in lines and "guard_swap_warnings=1" in lines
    result = json.loads((run / "guard" / "result.json").read_text())
    assert result["swap_policy"]["selected"] == "one_page_in_supervised_core_trial"
    assert len(result["swap_policy"]["warnings"]) == 1 and result["swap_policy"]["not_applied"] is None
    assert result["swap_policy"]["warnings"][0]["delivered"] == {"notice": True, "operator": True}
    assert result["swap_policy"]["warnings"][0]["verdict"] == "acknowledged"
    operator = result["swap_policy"]["delivery"]["operator"]  # the rule, live, the warning, its acknowledgement
    assert operator["stream"] == "given" and operator["lines"] >= 4 and operator["failed"] == 0
    events = result["swap_policy"]["delivery"]["supervision"]["events"]
    assert (events[0]["live"], events[0]["why"]) == (False, "dashboard_not_seen") and events[1]["live"] is True
    assert result["guard"]["largest_gap_s"] < 0.5  # the checks, renewals and lines are off the sampling loop
    assert viewer.sent >= 3 and (run / "guard" / "swap-notice-seen.json").exists()
    # the guard's own console keeps the line too, and nothing of the runtime's output went to the terminal
    assert "SWAP WARNING (supervised trial rule, PROVISIONAL): pswpin 5204 -> 5205" in (
        run / "guard-console.log").read_text()
    assert '"run": "starting"' not in terminal.text()
    assert result["baseline"]["pswpin"] == 5204  # never moved
    assert SUB_URL not in text and launch.secrets_in_files() == []


def test_under_the_trial_rule_a_second_page_stops_monitoring_and_the_closing_says_the_allowance_was_used(
        blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Terminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    run = started(launch, terminal)
    viewer = Viewer(launch)  # beta.2 fix15: a visible dashboard tab, without which no page is let pass at all
    try:
        assert terminal.wait_for(r"Memory guard: supervision is live", 30), terminal.text()
        swap_counters(launch, 5205)
        notice = run / "guard" / "swap-notice.json"
        assert wait_until(lambda: json.loads(notice.read_text())["allowance"] == "acknowledged", 20)
        swap_counters(launch, 5206)
        assert terminal.finish(90) == 1
    finally:
        viewer.close()
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=guard_stop" in text and "memory_stop=swap_counter_change" in text
    assert "swap_rule=one_page_in_supervised_core_trial swap_warnings=1" in text
    assert "SWAP WARNING (supervised trial rule): one page was swapped in" in text
    assert re.search(r"GUARD STOP: the memory guard stopped monitoring [0-9.]+ s after the launch: the system's count "
                     r"of pages swapped in \(pswpin\) was 5204 when this run began and read 5206: a change of \+2\.",
                     text), text
    assert ("The trial rule did not let this change pass: the one page of this run had already been let pass. It "
            "stopped the run as the strict rule does.") in text
    assert "That is the guard's strict swap rule, the default" not in text
    assert "guard_swap_warnings=1" in (run / "launch.txt").read_text().splitlines()


def test_the_check_says_which_swap_rule_a_core_launch_would_use(blank: Blank) -> None:
    record = blank.core_ready()
    strict = blank.check("--device-artifacts", str(record))
    assert strict.returncode == 0, said(strict)
    assert "guard_swap_rule=strict (any change of the system's swap counters stops the run)" in strict.stdout
    trial = blank.check("--device-artifacts", str(record), "--swap-in-trial")
    assert trial.returncode == 0, said(trial)
    assert ("guard_swap_rule=one_page_in_supervised_core_trial (a supervised trial for this launch only, as asked: one "
            "page swapped in, once in the run, is a recorded warning; a candidate, not validated; every other limit "
            # beta.2 fix15: and what the launch will ask before it takes the rule or lets a page pass
            "stops the run as before; taken at the launch only with its warning on the terminal that is typed on, "
            "and a page is let pass only under live supervision: that terminal connected and the dashboard open in "
            "a visible tab)") in trial.stdout
    assert blank.check("--swap-in-trial=yes").returncode == 2  # only the exact option


def test_the_trial_rule_is_for_core_monitoring_alone(full: Launch) -> None:
    """With face recognition or visual chat selected the launcher uses the strict rule and says so: the trial rule's
    healthy-memory figures are not those of a run with models beside the detector."""
    other = full.check("--swap-in-trial")
    assert other.returncode == 0, said(other)
    assert ("guard_swap_rule=strict (any change of the system's swap counters stops the run; --swap-in-trial is for "
            "core monitoring alone, and this configuration also selects face,chat: the strict rule is used)") in other.stdout


# ---------------------------------------------------------------- each start figure on its own (beta.2 fix13)
# The second independent review (defect 5): the warning from earlier launches compared memory in use's rise with what
# memory in use and MemAvailable had to spare, and never looked at MemFree. With MemFree 10 MB above the guard's
# 3,500,000,000 B and 800 MB of memory in use to spare it said nothing, and the guard refuses on MemFree. A rise of
# memory in use is not a fall of MemFree: each figure is followed by its own readings.
FLOOR_FREE = 3_500_000_000
TIGHT_FREE_KB = 3_427_735  # MemFree 3,510,000,640 B: 10,000,640 B above the guard's start figure
PLENTY_IN_USE = 1_200_000_000  # 800,000,000 B to spare


def test_ready_forecasts_memfree_from_its_own_earlier_movement_and_the_guards_refusal_on_memfree_is_said_on_its_own(
        blank: Blank) -> None:
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(PLENTY_IN_USE, free_kb=TIGHT_FREE_KB))
    # one earlier launch: memory in use rose by 38,273,024 B and MemFree fell by 41,000,000 B between the launcher's
    # final check and the guard's first reading
    earlier_launch(launch, "obs-20261217T101500Z", 1_500_000_256, 1_538_273_280, refused=False,
                   launcher_free=3_600_000_000, guard_free=3_559_000_000)
    guard_free_kb = 3_387_695  # the guard's own reading later: MemFree 3,468,999,680 B
    guard_reads_later(launch, in_use(1_238_273_024, free_kb=guard_free_kb))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    ready = " ".join(terminal.text().split())
    assert "The tightest start figure: MemFree is 3510000640 B, and this launch needs it at least 3500000000 B: 10000640 B to spare." in ready
    assert "Measured: MemFree moved by 0 B in the same" in ready
    assert ("Measured in this installation's 1 earlier launch on record: from this launcher's final check to the "
            "guard's own first reading, memory in use rose by 38273024 B.") in ready
    assert "WARNING (measured): a rise" not in ready  # 38 MB of 800 MB: memory in use's own margin is not at risk
    assert ("Measured in this installation's 1 earlier launch on record, MemFree on its own: from this launcher's "
            "final check to the guard's own first reading it fell by 41000000 B.") in ready
    assert ("WARNING (forecast from earlier launches): MemFree fell by up to 41000000 B then, and it has 10000640 B to "
            "spare now: if it falls as much again, the guard would refuse this launch after START. Nothing is opened "
            "if it does, and nothing is retried for you.") in ready
    # beta.2 fix14: said for each figure, by the count of launches that recorded that figure
    assert ("Few launches are on record for memory in use (1): how much its rise varies from launch to launch is not "
            "known, so that figure is no bound.") in ready
    assert ("Few launches are on record for MemFree (1): how much its fall varies from launch to launch is not known, "
            "so that figure is no bound.") in ready
    assert ("Those are forecasts from earlier launches, not the guard's reading: the guard decides on its own reading "
            "after START.") in ready
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    terminal.type("START")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "FINAL CHECK:" not in text and "Observation ended: status=refused:initial_headroom_refused" in text
    assert ("GUARD CHECK: the provisional READY did not hold. The memory guard read memory itself, after this launcher "
            "had started it, and refused to start (initial_headroom_refused): MemFree is 3468999680 B; the guard "
            "starts with it at least 3500000000 B.") in text
    assert ("Measured: memory in use was 1200000000 B at READY, 1200000000 B at this launcher's final check and "
            "1238273024 B in the guard's reading: 38273024 B more than at the final check.") in text
    assert ("Measured: MemFree was 3510000640 B at READY, 3510000640 B at this launcher's final check and 3468999680 B "
            "in the guard's reading: 41000960 B less than at the final check.") in text
    (run,) = launch.observations()[-1:]
    lines = (run / "launch.txt").read_text().splitlines()
    assert "memfree_before_launch_bytes=3510000640" in lines and "in_use_before_launch_bytes=1200000000" in lines
    assert f"memavailable_before_launch_bytes={7802736 * 1024 - 1_200_000_000}" in lines
    assert not (launch.tmp / "runtime.json").exists() and launch.nothing_changed_on_the_device()
    assert SUB_URL not in text and launch.secrets_in_files() == []


def test_a_rise_of_memory_in_use_on_record_is_never_taken_for_a_fall_of_memfree(blank: Blank) -> None:
    """Earlier launches that recorded no MemFree of their own: their 38 MB rise of memory in use says nothing of
    MemFree, however little MemFree has to spare. Said as not on record; no forecast for MemFree is made."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(PLENTY_IN_USE, free_kb=TIGHT_FREE_KB))
    for name in ("obs-20261216T101500Z", "obs-20261216T113000Z", "obs-20261217T090000Z"):
        earlier_launch(launch, name, 1_500_000_256, 1_538_273_280, refused=False, launcher_free=None)
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    ready = " ".join(terminal.text().split())
    assert "memory in use rose by 38273024 B." in ready and "WARNING" not in ready
    assert ("MemFree's own movement between this launcher's final check and the guard's own reading is not on record "
            "for any earlier launch.") in ready
    assert "Few launches are on record" not in ready  # three are
    assert "Those are forecasts from earlier launches, not the guard's reading" in ready
    terminal.type("")
    assert terminal.finish() == 1 and launch.nothing_started()


def test_a_fall_of_memfree_since_the_previous_reading_is_warned_about_against_memfrees_own_margin(blank: Blank) -> None:
    """Between READY and RECHECK MemFree falls by as much as it then has to spare, and memory in use does not move: the
    warning is MemFree's, against MemFree's margin (before, the movement of memory in use alone was measured)."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(PLENTY_IN_USE, free_kb=3_447_266))  # MemFree 3,530,000,384 B
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    launch.fixture("meminfo", in_use(PLENTY_IN_USE, free_kb=TIGHT_FREE_KB))
    terminal.type("RECHECK")
    assert terminal.wait_for(r"10000640 B to spare\."), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    again = " ".join(terminal.text().split())
    assert "Measured: memory in use moved by 0 B" in again
    assert "(3530000384 B then, 3510000640 B now)" in again and "Measured: MemFree moved by -19999744 B" in again
    assert ("WARNING (measured): MemFree fell by 19999744 B, as much as the 10000640 B it has now to spare. The final "
            "check may refuse this launch; if it does, nothing is opened and nothing is retried for you.") in again
    assert "WARNING (measured): that movement is as large" not in again  # memory in use did not move
    terminal.type("")
    assert terminal.finish() == 1 and launch.nothing_started()


def test_the_helper_follows_each_start_figure_with_its_own_readings(blank: Blank) -> None:
    launch = blank
    launch.core_ready()
    earlier_launch(launch, "obs-20261216T101500Z", 1_969_135_616, 2_006_630_400)  # MemFree 5,120,000,000 at both
    earlier_launch(launch, "obs-20261217T101500Z", 1_500_000_256, 1_538_273_280, refused=False,
                   launcher_free=3_600_000_000, guard_free=3_559_000_000)
    earlier_launch(launch, "obs-20261218T090000Z", 1_966_833_664, 2_000_113_664, launcher_free=None)
    run = launch.data / "observe" / "obs-20261218T120000Z"  # this build's launch.txt also records MemAvailable
    earlier_launch(launch, run.name, 1_966_542_848, 2_000_556_032, launcher_free=5_000_001_536, guard_free=4_990_001_152)
    (run / "launch.txt").write_text((run / "launch.txt").read_text()
                                    + f"memavailable_before_launch_bytes={7_990_001_664 - 1_966_542_848}\n")
    package = launch.package / "lib" / "launch_gate.py"
    done = subprocess.run([sys.executable, "-I", "-B", str(package), "--app", str(launch.package / "app"),
                           "--earlier-launches", str(launch.data / "observe")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert [line for line in lines if line.startswith("launch_rise")] == [
        "launch_rise=1966542848|2000556032|34013184|refused", "launch_rise=1966833664|2000113664|33280000|refused",
        "launch_rise=1500000256|1538273280|38273024|started", "launch_rise=1969135616|2006630400|37494784|refused",
        "launch_rises=4"]
    assert [line for line in lines if line.startswith("launch_move") and "MemFree|" in line] == [
        "launch_move=MemFree|5000001536|4990001152|10000384|refused",
        "launch_move=MemFree|3600000000|3559000000|41000000|started",
        "launch_move=MemFree|5120000000|5120000000|0|refused", "launch_moves=MemFree|3"]
    assert [line for line in lines if line.startswith("launch_move") and "MemAvailable|" in line] == [
        f"launch_move=MemAvailable|{7_990_001_664 - 1_966_542_848}|{7_990_001_664 - 2_000_556_032}|34013184|refused",
        "launch_moves=MemAvailable|1"]
    assert "launch_moves=in_use|4" in lines


# ---------------------------------------------------------------- beta.2 fix14: the review of 19 December 2026
# Findings 2, 3, 4 and 7 through the launcher. The closing's words for every order of the guard's condition and the
# operator's stop are tested on the guard's own records in test_launcher_closing.py; here the launcher runs.


def test_a_page_swapped_in_during_the_shutdown_after_ctrl_c_is_a_condition_and_not_the_guards_stop(blank: Blank) -> None:
    """The review's finding 2, with the real guard under the default strict rule: the operator presses Ctrl-C, and
    while the run shuts down the system's swap-in count goes up by one. The operator stopped the run; the closing
    says so, and says the guard's condition as a condition met during the shutdown. Before: "ended_by=you" and then
    "GUARD STOP: the memory guard stopped monitoring ... after the launch", with the Ctrl-C's time."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    (launch.tmp / "swap.counters.after-stop").write_text("5205 48013\n")
    terminal = Terminal(launch, "--device-artifacts", str(record))
    run = started(launch, terminal)
    terminal.interrupt()
    assert terminal.finish(90) == 0, terminal.text()
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=operator_interrupt" in text and "ended_by=you (Ctrl-C or stop.sh)" in text
    assert "memory_stop=None" in text and "guard_condition_not_the_stop=swap_counter_change" in text
    assert "clean=yes" in text and "OBS_exit=0" in text
    assert "GUARD STOP" not in text and "stopped monitoring" not in text
    assert re.search(r"GUARD CONDITION DURING SHUTDOWN \(not what stopped this run\): the stop was asked for by you "
                     r"\(Ctrl-C or stop\.sh\), [0-9.]+ s after the launch; [0-9.]+ s after the launch, while the run "
                     r"was shutting down, the memory guard read: the system's count of pages swapped in \(pswpin\) "
                     r"was 5204 when this run began and read 5205: a change of \+1\.", text), text
    assert "The guard stopped nothing for it: the run was already being stopped." in text
    result = json.loads((run / "guard" / "result.json").read_text())
    assert result["status"] == "operator_interrupt" and result["guard"]["trigger_after_stop_request"] is True
    assert result["guard"]["trigger_after_launch_s"] > result["stop"]["requested_at_s"]
    recorded = (run / "launch.txt").read_text()
    assert "guard_condition_not_the_stop=swap_counter_change" in recorded and "ended_by=you" in recorded
    assert SUB_URL not in text and launch.secrets_in_files() == []


class SlowTerminal(Terminal):
    """A terminal whose standard error is a pipe of one page that this test reads: prompts and whatever else the
    launcher writes there are taken as they come, until ``stop_reading`` fills the pipe to the brim, as a reader that
    has stopped reading does."""

    def __init__(self, launch: Launch, *args: str) -> None:
        import fcntl

        self.read_end, self.write_end = os.pipe()
        fcntl.fcntl(self.write_end, fcntl.F_SETPIPE_SZ, 4096)
        os.set_blocking(self.read_end, False)
        self.reading = True
        super().__init__(launch, *args, stderr=self.write_end)

    def pump(self, wait: float = 0.1) -> bool:
        got = False
        if self.reading:
            try:
                data = os.read(self.read_end, 65536)
            except BlockingIOError:
                data = b""
            self.seen += data
            got = bool(data)
        return super().pump(wait) or got

    def stop_reading(self) -> None:
        self.pump(0.2)
        self.reading = False
        os.set_blocking(self.write_end, False)
        try:
            while True:
                os.write(self.write_end, b"x" * 512)
        except BlockingIOError:
            pass  # full: the next writer is not served

    def read_again(self) -> None:
        os.read(self.read_end, 65536)
        self.reading = True


def test_a_terminal_that_takes_no_line_means_the_strict_rule_and_the_closing_says_so(blank: Blank) -> None:
    """Fail closed (fix14: the review of 19 December, finding 4), through the launcher with the real guard: the
    launcher's standard error is a pipe whose reader has stopped reading, so nobody could be told of a page let pass.
    CORRECTED in beta.2 fix15 (the review of 20 December 2026, finding 3): fix14's launcher handed that pipe to the
    guard, which found out by failing to write to it. The launcher now sees for itself that standard error is not
    the terminal that is typed on: the trial rule is not taken, the box before START says so, the guard is not
    asked for it at all, the page stops the run under the strict rule, and no reading waits for the reader."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = SlowTerminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    try:
        to_core_start(terminal)
        before = " ".join(terminal.text().split())
        assert ("Swap rule: --swap-in-trial needs its warning on the terminal that is typed on, and standard error is "
                "not a terminal (it is redirected or piped): the strict rule is used.") in before
        assert "Guard's swap rule : strict: any change of the system's swap counters stops the run." in before
        assert "SUPERVISED TRIAL: the guard's swap rule" not in before
        terminal.stop_reading()
        terminal.type("START")
        assert terminal.wait_for(r"Features this run started with:", 60), terminal.text()
        assert wait_until(lambda: (launch.tmp / "status.port").exists(), 30)
        (run,) = launch.observations()
        terminal.read_again()
        swap_counters(launch, 5205)
        assert terminal.finish(90) == 1
    finally:
        os.close(terminal.read_end)
        os.close(terminal.write_end)
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=guard_stop" in text and "memory_stop=swap_counter_change" in text
    assert "swap_rule=" not in text and "SWAP WARNING" not in text and "Memory guard: the SUPERVISED TRIAL" not in text
    assert "That is the guard's strict swap rule, the default" in text
    guard_args = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
    assert "--swap-policy" not in guard_args and "--operator-notice" not in guard_args  # the guard was never asked
    assert "--guard-notice" not in json.loads((launch.tmp / "runtime.json").read_text())["argv"]
    result = json.loads((run / "guard" / "result.json").read_text())
    assert "swap_policy" not in result
    assert result["limits"]["swap_counters"] == "unchanged" and result["guard"]["largest_gap_s"] < 0.5
    assert not (run / "guard" / "swap-notice.json").exists()  # nothing is left that says "no page has been let pass"
    assert "guard_swap_rule=strict" in (run / "launch.txt").read_text().splitlines()


class Redirected(Terminal):
    """start.sh on a pseudo-terminal with its standard error somewhere else, as ``start.sh --swap-in-trial 2>FILE``
    (``to="file"``) or ``2>/dev/pts/N`` (``to="terminal"``: another terminal than the one that is typed on) gives
    it. What goes there (bash writes its prompts to standard error) is read into the same text, so the test can
    follow the launch."""

    def __init__(self, launch: Launch, to: str, *args: str) -> None:
        self.to = to
        if to == "file":
            self.place = launch.tmp / "launcher.stderr"
            self.other = os.open(self.place, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            self.read_from, self.offset = None, 0
        else:
            self.read_from, self.other = pty.openpty()
        super().__init__(launch, *args, stderr=self.other)

    def pump(self, wait: float = 0.1) -> bool:
        got = False
        if self.to == "file":
            data = self.place.read_bytes()[self.offset:]
            self.offset += len(data)
        else:
            ready, _, _ = select.select([self.read_from], [], [], 0)
            try:
                data = os.read(self.read_from, 65536) if ready else b""
            except OSError:
                data = b""
        if data:
            self.seen += data
            got = True
        return super().pump(wait) or got

    def end(self) -> None:
        for descriptor in (self.other, self.read_from):
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass


@pytest.mark.parametrize("to", ["file", "terminal"])
def test_with_standard_error_redirected_or_on_another_terminal_the_trial_rule_is_not_taken(blank: Blank,
                                                                                         to: str) -> None:
    """The review's finding 3: ``start.sh --swap-in-trial 2>err.txt`` took the trial rule, and the guard's warning
    went into the file. Standard input and output are the terminal, as the launch always asked; standard error is a
    file, or another terminal. The launcher says before START that the strict rule is used, and why; the guard is
    not asked for the trial rule; nothing of a warning is ever written to the file or the other terminal; one page
    stops the run under the strict rule."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Redirected(launch, to, "--device-artifacts", str(record), "--swap-in-trial")
    try:
        run = started(launch, terminal)
        before = " ".join(terminal.text().split())
        why = ("standard error is not a terminal (it is redirected or piped)" if to == "file" else
               "standard error is another terminal than the one that is typed on")
        assert (f"Swap rule: --swap-in-trial needs its warning on the terminal that is typed on, and {why}: the "
                "strict rule is used.") in before
        assert "Guard's swap rule : strict: any change of the system's swap counters stops the run." in before
        guard_args = json.loads((launch.tmp / "guard.json").read_text())["guard_args"]
        assert "--swap-policy" not in guard_args and "--operator-notice" not in guard_args
        assert "guard-notice" not in health(launch)
        swap_counters(launch, 5205)
        assert terminal.finish(90) == 1
    finally:
        terminal.end()
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=guard_stop" in text and "memory_stop=swap_counter_change" in text
    assert "SWAP WARNING" not in text and "SUPERVISED TRIAL swap rule is in force" not in text
    assert "guard_swap_rule=strict" in (run / "launch.txt").read_text().splitlines()
    assert "swap_policy" not in json.loads((run / "guard" / "result.json").read_text())


def test_under_the_trial_rule_a_page_with_no_dashboard_open_stops_the_run_and_the_closing_says_why(
        blank: Blank) -> None:
    """The review's finding 4, the dashboard's half: the notice file is written and renewed, and nobody has the
    dashboard open. Fix14 let the page pass (its warning "delivered" to a file). Now the guard has no evidence of a
    visible dashboard tab: no page is let pass, the run is stopped on the swap-counter change as under the strict
    rule, and the closing says that nobody was shown to be supervising."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Terminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    run = started(launch, terminal)
    assert "Memory guard: the SUPERVISED TRIAL swap rule is in force for this run" in " ".join(terminal.text().split())
    notice = run / "guard" / "swap-notice.json"
    assert wait_until(lambda: json.loads(notice.read_text())["renewed"]["seq"] >= 3, 20)  # written and renewed
    assert json.loads(notice.read_text())["supervision"] == {"live": False, "why": "dashboard_not_seen"}
    swap_counters(launch, 5205)
    assert terminal.finish(90) == 1
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=guard_stop" in text and "memory_stop=swap_counter_change" in text
    assert "swap_rule=one_page_in_supervised_core_trial swap_warnings=0" in text
    assert "SWAP WARNING" not in text.replace("writes a SWAP WARNING on this terminal", "")
    assert "supervision is live" not in text
    assert ("The trial rule did not let this change pass: nobody was shown to be supervising when the page was "
            "swapped in (no visible dashboard tab had acknowledged the guard's notice), so no page was let pass. It "
            "stopped the run as the strict rule does.") in text
    result = json.loads((run / "guard" / "result.json").read_text())
    assert result["swap_policy"]["warnings"] == []
    assert result["swap_policy"]["not_applied"] == "supervision_not_live:dashboard_not_seen"
    assert result["guard"]["largest_gap_s"] < 0.5
    assert json.loads(notice.read_text())["state"] == "watching"  # it never said that a page was let pass


def test_a_lost_ssh_session_before_a_page_means_no_page_is_let_pass(blank: Blank) -> None:
    """The review's finding 4, the terminal's half: the SSH session that carries the terminal is lost while the run
    goes on (the launcher ignores the hang-up by design, so that the guard is never separated from the camera). The
    dashboard is still open elsewhere. The guard sees the lost terminal by asking it, not by writing to it:
    supervision is not live, and the page that follows stops the run as under the strict rule."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Terminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    run = started(launch, terminal)
    viewer = Viewer(launch)
    try:
        assert terminal.wait_for(r"Memory guard: supervision is live", 30), terminal.text()
        terminal.close()  # the terminal's other end is gone
        notice = run / "guard" / "swap-notice.json"
        assert wait_until(lambda: json.loads(notice.read_text())["supervision"] == {
            "live": False, "why": "operator_terminal_hung_up"}, 20), notice.read_text()
        assert terminal.process.poll() is None  # the run goes on, under what is now the strict outcome for any page
        swap_counters(launch, 5205)
        deadline = time.monotonic() + 90
        while terminal.process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        assert terminal.process.poll() is not None
    finally:
        viewer.close()
    result = json.loads((run / "guard" / "result.json").read_text())
    assert result["status"] == "guard_stop" and result["guard"]["trigger"]["stop"] == "swap_counter_change"
    assert result["swap_policy"]["warnings"] == []
    assert result["swap_policy"]["not_applied"] == "supervision_not_live:operator_terminal_hung_up"
    assert result["guard"]["largest_gap_s"] < 0.5 and result["cleanup_clear"] is True


def test_a_guard_folder_that_takes_no_more_writes_means_no_page_is_let_pass(blank: Blank) -> None:
    """The review of 19 December's finding 3 through the launcher, the guard's own worker and the real clock, with
    its outcome CORRECTED in beta.2 fix15. The first notice is written and a visible dashboard tab acknowledges it;
    then the guard's folder takes no more writes: the notice can be neither renewed nor removed, and the page's
    acknowledgement can no longer be written either. The dashboard stops saying that no page has been let pass and
    says that the notice is not renewed (as since fix14). Fix14 then let a page pass because the terminal took the
    line. Now the guard has no fresh acknowledgement: supervision is not live, the terminal says so, and the page
    stops the run as under the strict rule."""
    launch = blank
    record = launch.core_ready()
    real_guard(launch)
    terminal = Terminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    run = started(launch, terminal)
    viewer = Viewer(launch)
    folder = run / "guard"
    try:
        assert terminal.wait_for(r"Memory guard: supervision is live", 30), terminal.text()
        folder.chmod(0o500)
        try:
            said = wait_until(lambda: "has not been renewed" in health(launch) and health(launch), 40)
            assert said and "NOT KNOWN here" in said and "No page ha" not in said, said
            assert terminal.wait_for(r"Memory guard: supervision is NOT live \(no visible dashboard tab has "
                                     r"acknowledged the guard's notice for 6 s\)", 30), terminal.text()
            swap_counters(launch, 5205)
            # the guard has asked the runtime to stop (the stand-in says so): only then does the folder take
            # writes again, so that the guard can leave its record
            assert wait_until(lambda: (launch.tmp / "stop.requested").exists(), 30)
        finally:
            folder.chmod(0o700)
        assert terminal.finish(90) == 1
    finally:
        viewer.close()
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=guard_stop" in text
    assert "SWAP WARNING" not in text.replace("writes a SWAP WARNING on this terminal", "")
    assert ("The trial rule did not let this change pass: nobody was shown to be supervising when the page was "
            "swapped in (no visible dashboard tab had acknowledged the guard's notice for 6 s), so no page was let "
            "pass.") in text
    result = json.loads((run / "guard" / "result.json").read_text())
    assert result["swap_policy"]["warnings"] == []
    assert result["swap_policy"]["not_applied"] == "supervision_not_live:dashboard_seen_too_long_ago"
    assert result["swap_policy"]["delivery"]["notice"]["failed"] >= 3
    assert result["guard"]["largest_gap_s"] < 0.5


GUARD_WITHOUT_A_RESULT = r'''"""Stand-in for a memory guard that ends without a record: it makes its folder and exits."""
import os, sys
args = sys.argv[1:]
os.makedirs(args[args.index("--out") + 1], mode=0o700)
sys.exit(1)
'''


def test_a_trial_launch_whose_guard_left_no_record_does_not_write_zero_warnings(blank: Blank) -> None:
    """The review's finding 7: with the guard's result unreadable, launch.txt said ``guard_swap_warnings=0``. Whether
    a page was let pass is then not known, and the launcher says so, there and on the terminal."""
    launch = blank
    record = launch.core_ready()
    launch.real_runtime()
    (launch.tmp / "standin/step5_guard.py").write_text(GUARD_WITHOUT_A_RESULT)
    terminal = Terminal(launch, "--device-artifacts", str(record), "--swap-in-trial")
    to_core_start(terminal)
    terminal.type("START")
    assert terminal.finish(90) == 1
    text = " ".join(terminal.text().split())
    assert "Observation ended: status=no_result_written camera_opened=unknown clean=no" in text
    assert ("guard_swap_warnings=unknown: this launch asked for the supervised trial swap rule, and the guard's "
            "record of the run says nothing readable of it. Whether a page was let pass is NOT KNOWN from it") in text
    (run,) = launch.observations()
    lines = (run / "launch.txt").read_text().splitlines()
    assert "guard_swap_warnings=unknown" in lines and "guard_swap_warnings=0" not in lines
    assert "guard_swap_rule=one_page_in_supervised_core_trial" in lines


@pytest.mark.parametrize("in_use_records, free_records, caveats", [
    (3, 1, ("MemFree (1)",)),  # the review's case: the larger count, three, hid that MemFree has one record
    (2, 2, ("memory in use (2)", "MemFree (2)")),
    (3, 3, ()),  # exactly three of each: enough for both
    (3, 2, ("MemFree (2)",)),
    (1, 0, ("memory in use (1)",)),  # MemFree not on record at all: said as that, with no caveat about a count of none
])
def test_few_launches_are_said_for_each_figure_by_the_count_of_its_own_records(blank: Blank, in_use_records: int,
                                                                              free_records: int, caveats) -> None:
    """The review's finding 7: the caveat used the larger of the two counts, so three launches that recorded memory
    in use and one that recorded MemFree carried no caveat, and MemFree's one figure read as if it were a bound."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", in_use(PLENTY_IN_USE, free_kb=TIGHT_FREE_KB))
    for index in range(in_use_records):
        earlier_launch(launch, f"obs-2026121{index + 1}T101500Z", 1_500_000_256, 1_538_273_280, refused=False,
                       launcher_free=3_600_000_000 if index < free_records else None,
                       **({"guard_free": 3_559_000_000} if index < free_records else {}))
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): "), terminal.text()
    ready = " ".join(terminal.text().split())
    said = re.findall(r"Few launches are on record for (memory in use \(\d+\)|MemFree \(\d+\)):", ready)
    assert tuple(said) == caveats, ready
    assert "Few launches are on record (" not in ready  # the one line for both figures is gone
    if free_records == 0:
        assert "MemFree's own movement between this launcher's final check and the guard's own reading is not on record" in ready
    assert "Those are forecasts from earlier launches, not the guard's reading" in ready
    terminal.type("")
    assert terminal.finish() == 1 and launch.nothing_started()
