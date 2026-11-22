"""Stand-in for the venv interpreter's ``-m sentinel.cli run`` in the core package tests (test_beta_install_core.py).

Unlike the launch tests' stand-in, which only records what it was given, this one runs the REAL runtime from the
installed package's own application tree: ``sentinel.cli.main`` with the launcher's own arguments, so the
configuration, the device-artifacts record and the detector engine's checksum, the zone rules, the incident
database and the status page are the package's code. Only the device side is synthetic, and it is passed in the way
the runtime's own tests pass it (``Devices``): a source that delivers small synthetic pictures, a detector stand-in
that reports one person standing in the lower right of the picture, memory readings and memory-policy calls that
answer as a device answers them. No camera, no model, no GPU, no network.

Three things differ from a device, all on purpose and all visible here:
  - the status page listens on a free port chosen now (written to $FIXTURE/status.port), not on 18090, so that a
    test never meets whatever else this machine runs;
  - the package's test fixture reads platform facts from a synthetic tree, and a record made there says so; the real
    runtime refuses to run on such a record (tested in test_device_artifacts.py). This stand-in removes that one
    marker after the runtime's strict reader has read the record, and nothing else of it;
  - the fixture's detector weights are a small synthetic file, not the pinned yolov8n.pt, and the real runtime
    refuses an engine exported from any other weights (tested there too). The runtime's pin of that one file is
    set to the synthetic file's checksum, as the fixture's own asset manifest has it. Every other pin and rule,
    the export settings and tool versions among them, is the runtime's.

It records what it was given (digests of secrets, never the secrets) in $FIXTURE/runtime.json, like the other
stand-in, and exits with the runtime's own status.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

sys.path.insert(0, os.path.join(os.getcwd(), "src"))  # the launcher starts it in the package's application tree

from sentinel import cli, device_artifacts  # noqa: E402
from sentinel.contracts import PixelFormat  # noqa: E402
from sentinel.demo_runtime import Devices, MemoryOps  # noqa: E402
from sentinel.inference.legacy_ultralytics import file_sha256  # noqa: E402
from sentinel.media.capture import DecodedFrame  # noqa: E402
from sentinel.media.opencv_source import rtsp_url_from_environment  # noqa: E402
from sentinel.tracking.tracker import RawTrack, TrackerError  # noqa: E402

FIXTURE = Path(os.environ["FIXTURE"])
PICTURE = SimpleNamespace(shape=(480, 640, 3))  # no pixels: nothing here looks at one
PERSON = RawTrack(1, 400.0, 150.0, 520.0, 430.0, 0.9)  # feet at (0.72, 0.90) of the picture: the lower right


def digest(name: str) -> str | None:
    value = os.environ.get(name)
    return None if value is None else hashlib.sha256(value.encode()).hexdigest()


class Source:
    """About fifteen synthetic pictures a second, for as long as the runtime reads."""

    def open(self) -> None:
        pass

    def read(self) -> DecodedFrame:
        time.sleep(1 / 15)
        return DecodedFrame(PICTURE, 640, 480, PixelFormat.BGR)

    def close(self) -> None:
        pass


def capture_source(config: object) -> Source:
    rtsp_url_from_environment()  # the runtime's own check of the camera address: SourceError when it is missing
    return Source()


class Detector:
    """Reports one person in the lower right of every picture, or nobody ($FIXTURE/scene: "empty"). As the real
    detector does, it refuses an engine whose checksum is not the one it was given."""

    def __init__(self, engine: Path, expected_sha256: str | None = None) -> None:
        self.engine, self.expected = engine, expected_sha256

    def load(self) -> None:
        if self.expected is None or file_sha256(self.engine) != self.expected:
            raise TrackerError("engine_hash_mismatch")
        (FIXTURE / "detector.loaded").write_text(f"{self.expected}\n")

    def track(self, image: object) -> list[RawTrack]:
        try:
            scene = (FIXTURE / "scene").read_text().strip()
        except OSError:
            scene = "person"
        return [] if scene == "empty" else [PERSON]

    def reset(self) -> None:
        pass


def memory_ops() -> MemoryOps:
    """The memory-policy calls, answered as a device answers them, in the records' real shape (memory_policy.py):
    what the runtime writes of them in its starting line is then what a run writes, and fits the evidence profile."""
    thp = {"off": False}
    return MemoryOps(
        disable_thp=lambda: thp.update(off=True) or {
            "t_mono": round(time.monotonic(), 3), "requested": True, "model_modules_loaded": [], "set_rc": 0,
            "set_errno": None, "get_value": 1, "thp_enabled": 0, "anon_huge_pages_bytes": 0, "verified": True,
            "reason": None},
        thp_enabled=lambda who: (0 if thp["off"] else 1) if who == "self" else 1,
        release=lambda path: {"result": "returned_0", "returncode": 0, "bytes": 1, "elapsed_s": 0.0, "error": None},
        sleep=lambda seconds: None)


def without_fixture_marker(load):
    def read(path: Path):
        record = load(path)
        platform = {key: value for key, value in record.platform.items() if key != "test_fixture"}
        return dataclasses.replace(record, platform=MappingProxyType(platform))
    return read


def main() -> int:
    argv = sys.argv[1:]
    assert argv[:3] == ["-m", "sentinel.cli", "run"], argv
    url = os.environ.get("SENTINEL_RTSP_URL")
    record = {"argv": argv, "url_sha256": digest("SENTINEL_RTSP_URL"),
              "passphrase_sha256": digest("SENTINEL_IDENTITY_PASSPHRASE"),
              "deepface_home": os.environ.get("DEEPFACE_HOME"), "ld_preload": os.environ.get("LD_PRELOAD"),
              "telegram": bool(os.environ.get("SENTINEL_TELEGRAM_BOT_TOKEN")), "cwd": os.getcwd(),
              "hup_ignored": signal.getsignal(signal.SIGHUP) == signal.SIG_IGN, "runtime": "real, synthetic devices"}
    (FIXTURE / ("runtime.json" if url else "runtime-check.json")).write_text(json.dumps(record))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (FIXTURE / "status.port").write_text(f"{port}\n")
    cli.load_device_artifacts = without_fixture_marker(cli.load_device_artifacts)
    device_artifacts.DETECTOR_WEIGHTS_SHA256 = hashlib.sha256((FIXTURE / "upstream" / "yolov8n.pt").read_bytes()).hexdigest()
    devices = Devices(
        capture_source=capture_source, tracker_backend=Detector,
        scene_server=lambda options, port: (_ for _ in ()).throw(AssertionError("a scene server was asked for")),
        scene_request=lambda port, timeout, model: (_ for _ in ()).throw(AssertionError("a scene request was made")),
        meminfo=lambda: {"MemFree": 7_000_000_000, "MemAvailable": 7_000_000_000},
        notifiers=lambda config: ({}, {}), memory=memory_ops())
    return cli.main([*argv[2:], "--status-port", str(port)], devices=devices)


if __name__ == "__main__":
    sys.exit(main())
