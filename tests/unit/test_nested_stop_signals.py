"""A second stop signal that arrives while the first one's handler is running (beta.2 P1/E26: the launcher's stop
after Ctrl-C that intermittently did not end).

Python runs a signal's handler between two bytecodes of the main thread, and that can be inside the handler of an
earlier signal. In the core launcher tests one Ctrl-C reaches `sentinel run` twice at once: the runtime is in the
launcher's process group (the guard stand-in starts it there) and the guard forwards the signal too. The handlers
called ``threading.Event.set()``, which holds the event's own lock, and that lock is not reentrant: a second ``set()``
inside the first waited for it forever. The runtime then never stopped or wrote its stop line, and the launcher
waited for its guard; the journey test gave up after 60 s ("the launcher did not end").

Each test runs the command in a child process, with the event's ``set()`` exactly as the standard library writes it
plus one more SIGINT delivered while it holds the lock, the moment that hung. Nothing else of the command is changed;
a child that does not end is killed and the test fails. No camera, no model: synthetic frames and a fake detector.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
HERE = Path(__file__).resolve().parent
FAKE_URL = "rtsp://admin:hunter2@192.0.2.10:554/cam/realmonitor?channel=1&subtype=1"  # synthetic, as the runtime tests'

SECOND_SIGNAL = r'''
import os, signal, threading

class SecondSignalWhileHeld(threading.Event):
    """threading.Event, its set() the standard library's with one more SIGINT while it holds the event's lock."""
    sent = False

    def set(self):
        with self._cond:
            self._flag = True
            if not SecondSignalWhileHeld.sent and threading.current_thread() is threading.main_thread():
                SecondSignalWhileHeld.sent = True
                os.kill(os.getpid(), signal.SIGINT)
                for _ in range(100):  # bytecode boundaries: the second signal's handler runs here, the lock held
                    pass
            self._cond.notify_all()
'''

RUNTIME_CHILD = SECOND_SIGNAL + r'''
import json, sys
sys.path[:0] = sys.argv[1:3]  # the application's src, and the runtime tests' folder (their fake devices)
import test_demo_runtime as t
from sentinel import demo_runtime
from sentinel.cli import main

calls = []
request_stop, init = demo_runtime.DemoRuntime.request_stop, demo_runtime.DemoRuntime.__init__

def counted(self):  # counted, not changed
    calls.append("request_stop")
    return request_stop(self)

def made(self, *args, **kwargs):
    init(self, *args, **kwargs)
    self._stop = SecondSignalWhileHeld()

demo_runtime.DemoRuntime.request_stop, demo_runtime.DemoRuntime.__init__ = counted, made

def first_ctrl_c(reads):
    if reads == 20:
        os.kill(os.getpid(), signal.SIGINT)

work = sys.argv[3]
code = main(["run", os.path.join(work, "config.yaml"), "--data-dir", os.path.join(work, "data"), "--engine",
             os.path.join(work, "x.engine"), "--status-interval-s", "1", "--status-port", "0"],
            devices=t.fake_devices(t.ThreadedSource(on_read=first_ctrl_c)))
print(json.dumps({"second_signal_sent": SecondSignalWhileHeld.sent, "request_stop_calls": len(calls)}), file=sys.stderr)
sys.exit(code)
'''

PROBE_CHILD = SECOND_SIGNAL + r'''
import json, socket, sys, time
from types import SimpleNamespace
sys.path[:0] = sys.argv[1:2]
from sentinel import cli
from sentinel.contracts import PixelFormat
from sentinel.media.capture import DecodedFrame
from sentinel.tracking.tracker import RawTrack

cli.threading = SimpleNamespace(**{**vars(threading), "Event": SecondSignalWhileHeld})  # the probe's stop event

class Source:
    endpoint = None
    reads = 0
    def open(self):
        pass
    def read(self):
        Source.reads += 1
        time.sleep(0.01)
        if Source.reads == 40:
            os.kill(os.getpid(), signal.SIGINT)  # the first Ctrl-C
        return DecodedFrame(SimpleNamespace(shape=(480, 640, 3)), 640, 480, PixelFormat.BGR, Source.reads * 66_667)
    def close(self):
        pass

class Backend:
    def load(self):
        pass
    def track(self, image):
        return [RawTrack(1, 64, 48, 320, 480, 0.8)]
    def reset(self):
        pass

work = sys.argv[2]
os.environ["SENTINEL_PREVIEW_TOKEN"] = "Nested_token-0123456789abcdef"  # synthetic
with socket.socket() as free:
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
code = cli.main(["track", "probe", os.path.join(work, "config.yaml"), "--engine", os.path.join(work, "x.engine"),
                 "--seconds", "30", "--preview"],
                capture_source=lambda config: Source(), tracker_backend=lambda engine: Backend(),
                meminfo=lambda: {"MemFree": 4_000_000_000, "MemAvailable": 5_000_000_000}, preview_port=port,
                preview_render=lambda update: b"frame")
print(json.dumps({"second_signal_sent": SecondSignalWhileHeld.sent}), file=sys.stderr)
sys.exit(code)
'''


def run_child(script: str, *args: str, timeout: float = 60.0) -> tuple[int, str, str]:
    child = subprocess.Popen([sys.executable, "-c", script, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env={**os.environ, "SENTINEL_RTSP_URL": FAKE_URL})
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        out, err = child.communicate()
        raise AssertionError(f"the command did not stop after the second signal:\n{out[-800:]}\n{err[-800:]}") from None
    return child.returncode, out, err


def test_a_second_stop_signal_inside_the_first_still_stops_sentinel_run(tmp_path: Path) -> None:
    """Both signals are handled, the run stops cleanly and writes its stop line. Before, it never stopped."""
    (tmp_path / "config.yaml").write_text("config_version: 1\ncamera: {id: cam-1}\n")
    code, out, err = run_child(RUNTIME_CHILD, str(SRC), str(HERE), str(tmp_path))
    assert code == 0, err
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    assert lines[0]["run"] == "starting" and lines[-1]["run"] == "stopped"
    assert lines[-1]["shutdown"]["all_stopped"] is True and lines[-1]["database_closed"] is True
    assert json.loads(err.strip().splitlines()[-1]) == {"second_signal_sent": True, "request_stop_calls": 2}


def test_a_second_stop_signal_inside_the_first_still_stops_the_track_probe_with_its_preview(tmp_path: Path) -> None:
    """The neighbouring path: `sentinel track probe --preview` sets its own stop event from its signal handler. It
    ends as an interrupted probe, with its summary. Before, it never stopped."""
    (tmp_path / "config.yaml").write_text("config_version: 1\ncamera: {id: cam-1}\n")
    code, out, err = run_child(PROBE_CHILD, str(SRC), str(tmp_path))
    assert code == 130, err  # the probe's own status for an interrupt
    summary = json.loads(out)
    assert summary["preview"]["ended_by"] == "signal" and summary["worker"]["stopped"] is True
    assert json.loads(err.strip().splitlines()[-1]) == {"second_signal_sent": True}
