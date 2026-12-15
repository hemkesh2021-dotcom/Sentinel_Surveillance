"""`sentinel run --face` (V2-25 demo form): admission, the sealed gallery, load order, the loop and the CLI's secret.

Fakes stand in for the camera, the detector and DeepFace; the profile and face admission used here are SYNTHETIC
fixtures passed explicitly (never the registry). One startup test opens a gallery sealed with the real helper.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sentinel import demo_runtime
from sentinel.adapters import FACE_ADAPTER_ID, FaceAdmission, FaceAdmissionStatus, FileFacts
from sentinel.cli import main
from sentinel.config import parse_config
from sentinel.contracts import NormalizedBox, PixelFormat, ResizeTransform
from sentinel.demo_runtime import (
    DemoRuntime,
    Devices,
    FaceOptions,
    FaceRuntime,
    RunOptions,
    StartupRefused,
    assemble,
    file_facts,
)
from sentinel.identity.association import FaceObservation
from sentinel.identity.gallery import (
    CONSENT_SCOPE,
    FaceCompatibility,
    GalleryDocument,
    GalleryIdentity,
    IdentityStore,
    unit,
)
from sentinel.identity.legacy_deepface import FaceBackendError, FaceRun, static_compatibility_fields
from sentinel.identity.vault import SECRET_ENV, Sealer, Secret, VaultError
from sentinel.identity.worker import FaceWorker
from sentinel.incidents.service import IncidentService
from sentinel.live_state import Capability
from sentinel.media.capture import CapturedFrame, CaptureState, CaptureStatus, LatestFrame, SourceError
from sentinel.media.clock import FakeClock
from sentinel.media.frames import FrameStamper
from sentinel.memory_policy import CANDIDATE_POLICY
from sentinel.storage.database import Database
from sentinel.tracking.tracker import PersonTracker, RawTrack, TrackerError

SECRET = Secret("a long synthetic passphrase")
NOW = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
PERSON = [RawTrack(1, 100.0, 100.0, 200.0, 400.0, 0.9)]  # on a 640x480 frame
SQUEEZE = ResizeTransform(output_width=640, output_height=480, scale_x=640 / 2304, scale_y=480 / 1296)  # route B


class MainPicture:
    """Route B: a decoded 2304x1296 picture's stand-in; never copied whole (only its windows are)."""

    shape = (1296, 2304, 3)

    def copy(self):
        raise AssertionError("route B never copies the decoded picture whole")
FACE_BOX = NormalizedBox(x1=0.19, y1=0.22, x2=0.28, y2=0.35)  # inside that person's head region


def vec(*head: float) -> tuple[float, ...]:
    return unit(tuple(head) + (0.0,) * (512 - len(head)))


A = vec(1.0)
COMPAT = FaceCompatibility(**static_compatibility_fields(), opencv_version="4.13.0",
                           tensorflow_version="2.21.0", tf_keras_version="2.21.0", numpy_version="2.2.6")
GALLERY = GalleryDocument(compatibility=COMPAT, identities=(GalleryIdentity(
    identity_id="idn-00000000000a", enrolled_utc=NOW, consent_date="2026-10-07", consent_scope=CONSENT_SCOPE,
    prototypes=(A,)),))


class Image:
    shape = (480, 640, 3)

    def copy(self) -> "Image":
        return Image()


class Tracker:
    def __init__(self, calls: list[str] | None = None) -> None:
        self.script: list[list[RawTrack]] = []
        self.calls = calls if calls is not None else []

    def load(self) -> None:
        self.calls.append("tracker_load")

    def track(self, image: Any) -> list[RawTrack]:
        return self.script.pop(0) if self.script else []

    def reset(self) -> None:
        pass


def analyze_with(embedding):
    def analyze(frame, image):
        return FaceRun((FaceObservation(frame=frame.key, box=FACE_BOX, quality=0.9, embedding=embedding),), 1, 0)
    return analyze


class Held:
    """A matching analysis whose first call waits for ``deliver``: that result reaches the loop exactly when the test
    says, while the loop goes on (Loop.frame with settle=False). Later calls return at once."""

    def __init__(self) -> None:
        self._release = threading.Event()
        self._started = threading.Event()
        self._analyze = analyze_with(vec(0.97, 0.1, 0.0, 0.05))
        self._first = True

    def __call__(self, frame, image):
        if self._first:
            self._first = False
            self._started.set()
            assert self._release.wait(5)
        return self._analyze(frame, image)

    def running(self) -> None:
        """Wait until the held analysis has started (a waiting job could still be discarded)."""
        assert self._started.wait(5)

    def deliver(self, loop: "Loop") -> None:
        """The held result reaches the worker's outbox (the loop takes it at its next step)."""
        self._release.set()
        loop.settle()


# ---------------------------------------------------------------- the loop


class Capture:
    def __init__(self, clock: FakeClock, slot: LatestFrame) -> None:
        self.clock, self.slot = clock, slot
        self.stamper = FrameStamper("cam-1", clock)
        self.stamper.connect()

    @property
    def connected(self):
        return self.stamper.current_stream

    def status(self) -> CaptureStatus:
        return CaptureStatus(CaptureState.STREAMING, self.connected, 0, 1, 0, 0, None, None)

    def start(self) -> None:
        pass

    def stop(self, timeout_s: float) -> bool:
        return True


class Loop:
    def __init__(self, tmp_path: Path, *, analyze=analyze_with(vec(0.97, 0.1, 0.0, 0.05)), face_problem=None,
                 with_face: bool = True, validation: bool = True, comparator=None,
                 detection: str = "deepface", shadow=None, capture=None, continuity=None,
                 feature_controls: bool = False, perf_counter=None, prepare=None, windows=None, retention=None,
                 chat: bool = False, identity: dict | None = None) -> None:
        self.clock = FakeClock(utc=NOW)
        self.main = windows is not None  # route B: main-stream frames with their working copy
        self.config = parse_config({"config_version": 1, "camera": {"id": "cam-1"},
                                    **({"identity": identity} if identity else {}),
                                    **({"capture": {"stream_profile": "main_single"}} if self.main else {})})
        self.slot = LatestFrame()
        self.capture = Capture(self.clock, self.slot)
        self.tracker = Tracker()
        self.db = Database.open(tmp_path / "sentinel.db")
        timing = {} if perf_counter is None else {"perf_counter": perf_counter}  # the worker's own timer by default
        self.worker = FaceWorker(analyze, self.clock, comparator=comparator, prepare=prepare, **timing)
        face = (FaceRuntime(self.worker, 1, validation, comparator is not None, detection, shadow, capture, continuity,
                            windows=windows, retention=retention)
                if with_face else None)
        self.runtime = DemoRuntime(
            self.config, self.clock, capture=self.capture, slot=self.slot,
            incidents=IncidentService(self.db, self.clock, incidents=self.config.incidents,
                                      notifications=self.config.notifications),
            tracker=PersonTracker(self.tracker), face=face, face_problem=face_problem,
            enrollment=GALLERY.enrollment(), status_refresh_s=0.0, feature_controls=feature_controls, chat=chat)
        self.runtime.start()

    def frame(self, persons=PERSON, *, settle: bool = True) -> None:
        """One processed frame. ``settle``: wait for the face worker and apply its result before returning; without
        it, a held analysis (Held) keeps running while the loop goes on."""
        self.tracker.script.append(list(persons))
        self.clock.advance(1 / 15)
        if self.main:  # route B: the decoded 2304x1296 picture and its 640x480 working copy, one frame
            frame = self.capture.stamper.stamp(native_width=2304, native_height=1296, pixel_format=PixelFormat.BGR,
                                               resize=SQUEEZE)
            self.slot.publish(CapturedFrame(frame, Image(), MainPicture()))
        else:
            frame = self.capture.stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
            self.slot.publish(CapturedFrame(frame, Image()))
        self.runtime.step(timeout_s=0)
        if settle:
            self.settle()
            self.runtime.step(timeout_s=0)  # takes the face result, if any

    def settle(self) -> None:
        deadline = time.monotonic() + 5
        while self.worker.status()["busy"] or self.worker.status()["waiting"]:
            assert time.monotonic() < deadline
            time.sleep(0.002)

    def close(self) -> dict:
        result = self.runtime.shutdown()
        self.db.close()
        return result


def test_the_loop_samples_live_frames_and_reports_opaque_identity_transitions(tmp_path) -> None:
    loop = Loop(tmp_path)
    for _ in range(40):  # about 2.7 s at 15 fps: three face ticks
        loop.frame()
    records = loop.runtime.drain_identity_records()
    transitions = [r for r in records if r["identity"] == "transition"]
    assert [(t["from"], t["to"], t["identity_id"], t["basis"]) for t in transitions] == [
        ("unresolved", "known", "idn-00000000000a", "fresh")]
    ticks = [r for r in records if r["identity"] == "tick"]
    results = [r for r in records if r["identity"] == "result"]
    assert [(r["tick"], r["tracks"]) for r in ticks] == [("offered", [1])] * 3
    assert [r["outcome"] for r in results] == ["applied"] * 3
    assert [r["frame_mono_ns"] for r in results] == [r["frame_mono_ns"] for r in ticks]  # votes at their frame time
    assert all(r["persons"][0]["vote"] == "match" and r["processing_ms"] is not None for r in results)
    assert records.index(transitions[0]) > records.index(results[1])  # known only after the second match
    snapshot = loop.runtime.snapshot()
    face = snapshot["components"]["face"]
    assert face["state"] == "available" and face["identities_enrolled"] == 1 and face["validation_run"] is True
    assert (face["worker"]["counters"]["ticks"], face["worker"]["counters"]["offered"]) == (3, 3)
    assert face["results"]["results_applied"] == 3 and face["results"]["votes_match"] == 3
    assert snapshot["live"]["identity"]["known"] == 1 and snapshot["live"]["identity"]["fresh"] == 1
    text = json.dumps(snapshot)
    assert "embedding" not in text and "0.97" not in text and "idn-00000000000a" not in text  # counts only
    assert loop.runtime.drain_identity_records() == []
    assert loop.close()["stopped"]["face_worker"] is True


@pytest.mark.parametrize(("validation", "schema"), [(True, 3), (False, 1)])
def test_only_a_validation_runs_records_carry_diagnostic_numbers(tmp_path, validation, schema) -> None:
    """D84: a --face-validation run's identity records are schema 2, each result person with its numbers (the person's
    box and confidence, its face's size and score, its similarity); any other face run keeps schema 1 unchanged."""
    loop = Loop(tmp_path, validation=validation)
    for _ in range(20):  # two face ticks: a known identity, so a transition too
        loop.frame()
    records = loop.runtime.drain_identity_records()
    assert {r["identity"] for r in records} == {"tick", "result", "transition"}
    assert {r["schema"] for r in records} == {schema}
    result = next(r for r in records if r["identity"] == "result")
    person = result["persons"][0]
    assert result.get("full_scale", "absent") == (None if validation else "absent")  # D86: none from this fake
    plain = {"track_id": 1, "ownership": "assigned", "vote": "match", "identity_id": "idn-00000000000a",
             "label": "match"}
    if validation:  # PERSON is 100-200 x 100-400 px of 640x480; FACE_BOX is 0.09 x 0.13 of it
        assert person == {**plain, "box": [0.156, 0.208, 0.312, 0.833], "confidence": 0.9,
                          "face": {"w_px": 58, "h_px": 62, "score": 0.9}, "similarity": 0.993}
    else:
        assert person == plain
    loop.close()


def test_an_empty_room_runs_no_face_analysis(tmp_path) -> None:
    loop = Loop(tmp_path)
    for _ in range(40):
        loop.frame(persons=[])
    counters = loop.runtime.snapshot()["components"]["face"]["worker"]["counters"]
    assert (counters["ticks"], counters["skipped_no_person"], counters.get("offered", 0)) == (3, 3, 0)
    loop.close()


def test_identity_records_are_capped_and_counted(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(demo_runtime, "MAX_IDENTITY_RECORDS", 4)
    loop = Loop(tmp_path)
    for _ in range(40):
        loop.frame()
    assert len(loop.runtime.drain_identity_records()) == 4
    assert loop.runtime.snapshot()["components"]["face"]["records"] == {"kept": 4, "dropped": 3, "limit": 4}
    loop.close()


def test_unavailable_face_recognition_is_shown_and_degrades(tmp_path) -> None:
    loop = Loop(tmp_path, with_face=False, face_problem="no_identities_enrolled")
    loop.frame()
    snapshot = loop.runtime.snapshot()
    assert snapshot["components"]["face"] == {"state": "unavailable", "problem": "no_identities_enrolled"}
    assert "face recognition unavailable (no_identities_enrolled)" in snapshot["degraded"]
    assert snapshot["live"]["face_recognition"] == "unavailable"
    loop.close()


# ---------------------------------------------------------------- assemble()


class FaceBackend:
    def __init__(self, weights: Path, calls: list[str], *, error: Exception | None = None,
                 compatibility: FaceCompatibility = COMPAT) -> None:
        self.weights, self.calls, self.error, self._compatibility = weights, calls, error, compatibility

    @property
    def weight_files(self) -> dict[str, Path]:
        return {name: self.weights / name for name in ("facenet512_weights.h5", "face_detection_yunet_2023mar.onnx")}

    def load(self) -> None:
        self.calls.append("face_load")
        if self.error is not None:
            raise self.error

    def compatibility(self) -> FaceCompatibility:
        return self._compatibility

    def faces(self, frame, width, height, image):
        return FaceRun((), 0, 0)


class Store:
    def __init__(self, document: GalleryDocument | None = GALLERY, error: VaultError | None = None) -> None:
        self.document, self.error = document, error

    def exists(self) -> bool:
        return self.document is not None or self.error is not None

    def load(self, secret: Secret) -> GalleryDocument:
        if self.error is not None:
            raise self.error
        return self.document  # type: ignore[return-value]


@pytest.fixture
def face_setup(tmp_path, accepted_scene):
    scene = accepted_scene()
    weights = tmp_path / "weights"
    weights.mkdir()
    facts = {}
    for name, content in (("facenet512_weights.h5", b"model"), ("face_detection_yunet_2023mar.onnx", b"detector")):
        (weights / name).write_bytes(content)
        facts[name] = dataclasses.replace(file_facts(weights / name), sha256=hashlib.sha256(content).hexdigest())
    admission = FaceAdmission(profile_id=scene.profile.profile_id, status=FaceAdmissionStatus.PENDING_VALIDATION,
                              face_hz=1.0, model_weights=facts["facenet512_weights.h5"],
                              detector_weights=facts["face_detection_yunet_2023mar.onnx"], deepface_version="0.0.99")
    manifest = {"adapter_id": FACE_ADAPTER_ID, "contract_version": 1, "implementation_revision": "1",
                "enabled": True, "input_kinds": ["frame"], "output_kinds": ["face.observation"],
                "model_revision": "facenet512-yunet", "resource_profile_id": scene.profile.profile_id,
                "timeout_ms": 3000}
    return SimpleNamespace(scene=scene, weights=weights, admissions={admission.profile_id: admission},
                           manifest=manifest, tmp=tmp_path)


def start(setup, *, store=None, backend_error=None, compatibility=COMPAT, validation=True, memfree=7e9,
          identity=None, policy=None, manifests=None, comparison=False, backend_class=None, detection=None,
          stores=None, face_extra=None, tracker_backend=None, capture=None):
    calls: list[str] = []
    data = setup.tmp / "data"
    data.mkdir(exist_ok=True)
    config = parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "identity": identity or {},
                           "adapters": [setup.manifest] if manifests is None else manifests,
                           **({"capture": capture} if capture is not None else {})})
    devices = Devices(
        capture_source=lambda capture: SimpleNamespace(),
        tracker_backend=lambda engine: Tracker(calls) if tracker_backend is None else tracker_backend(calls),
        scene_server=lambda options, port: None,
        scene_request=lambda port, timeout, model: None,
        meminfo=lambda: {"MemFree": int(memfree), "MemAvailable": 7_000_000_000},
        notifiers=lambda config: ({}, {}),
        face_backend=lambda weights_dir: (backend_class or FaceBackend)(setup.weights, calls, error=backend_error,
                                                                        compatibility=compatibility),
        identity_store=lambda directory: ((stores or {}).get(Path(directory))
                                          or (store if store is not None else Store())),
    )
    options = RunOptions(data, setup.tmp / "x.engine", face=FaceOptions(setup.tmp / "identity", SECRET,
                                                                       validation_run=validation,
                                                                       comparison=comparison,
                                                                       **({"detection": detection} if detection
                                                                          else {}), **(face_extra or {})),
                         **({"memory_policy": policy} if policy is not None else {}))
    assembly = assemble(config, options, devices, FakeClock(), profiles=setup.scene.profiles,
                        face_admissions=setup.admissions)
    return assembly, calls


def test_a_validation_run_loads_face_after_the_detector(face_setup) -> None:
    assembly, calls = start(face_setup)
    assert calls == ["tracker_load", "face_load"]
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1}
    assert assembly.startup["face_problem"] is None and assembly.startup["face_memory_before"]["MemFree"] == 7_000_000_000
    assert assembly.runtime.snapshot()["components"]["face"]["state"] == "available"
    assembly.database.close()


@pytest.mark.parametrize(("change", "label"), [
    ({"validation": False}, "pending validation; only a guarded --face-validation run may use it"),
    ({"manifests": []}, f"no {FACE_ADAPTER_ID} adapter in the configuration"),
    ({"identity": {"face_interval_s": 2.0}}, "measured 1 Hz, not the configured 2 s interval"),
    ({"policy": CANDIDATE_POLICY}, "measured memory policy"),
])
def test_face_is_refused_before_anything_starts_without_its_admission(face_setup, change, label) -> None:
    with pytest.raises(StartupRefused) as refused:
        start(face_setup, **change)
    assert refused.value.label.startswith("face_not_admitted: ") and label in refused.value.label
    assert not (face_setup.tmp / "data" / "sentinel.db").exists()


def test_changed_face_weights_are_refused(face_setup) -> None:
    (face_setup.weights / "face_detection_yunet_2023mar.onnx").write_bytes(b"another detector")
    with pytest.raises(StartupRefused, match="does not have the profiled SHA-256"):
        start(face_setup)


def test_a_sealing_error_refuses_startup_before_the_database_opens(face_setup) -> None:
    with pytest.raises(StartupRefused) as refused:
        start(face_setup, store=Store(error=VaultError("authentication_failed")))
    assert refused.value.label == "identity_gallery: authentication_failed"
    assert not (face_setup.tmp / "data" / "sentinel.db").exists()


@pytest.mark.parametrize(("kwargs", "problem", "loaded"), [
    ({"store": Store(document=None)}, "no_identities_enrolled", False),
    ({"store": Store(document=GALLERY.model_copy(update={"identities": ()}))}, "no_identities_enrolled", False),
    ({"store": Store(document=GALLERY.model_copy(update={"compatibility": COMPAT.model_copy(
        update={"detector_backend": "retinaface"})}))}, "gallery_incompatible:detector_backend", False),
    ({"memfree": 1e9}, "memfree_below_minimum", False),
    ({"backend_error": FaceBackendError("tensorflow_gpu_visible")}, "tensorflow_gpu_visible", True),
    ({"compatibility": COMPAT.model_copy(update={"opencv_version": "4.12.0"})}, "gallery_incompatible:opencv_version",
     True),
])
def test_face_is_unavailable_with_its_reason_and_core_monitoring_starts(face_setup, kwargs, problem, loaded) -> None:
    assembly, calls = start(face_setup, **kwargs)
    assert assembly.startup["face_problem"] == problem and ("face_load" in calls) is loaded
    component = assembly.runtime.snapshot()["components"]["face"]
    assert component == {"state": "unavailable", "problem": problem}
    assert assembly.runtime.core.tick(None).state.face_recognition is Capability.UNAVAILABLE
    assembly.database.close()


def test_startup_opens_a_gallery_sealed_with_the_real_helper(face_setup) -> None:
    sealer = Sealer(kdf_n=2**14)
    try:
        sealer.check()
    except VaultError as exc:
        pytest.skip(f"the system Python's cryptography is not usable here ({exc.label})")
    store = IdentityStore(face_setup.tmp / "identity", sealer)
    store.ensure_directory()
    store.save(GALLERY, SECRET)
    assembly, _ = start(face_setup, store=store)
    assert assembly.runtime.snapshot()["components"]["face"]["identities_enrolled"] == 1
    assembly.database.close()
    wrong = IdentityStore(face_setup.tmp / "identity", sealer)
    with pytest.raises(StartupRefused, match="identity_gallery: authentication_failed"):
        start(face_setup, store=SimpleNamespace(exists=wrong.exists,
                                                load=lambda secret: wrong.load(Secret("another long passphrase"))))


def test_a_run_started_by_assemble_follows_the_gallery_file(face_setup) -> None:
    """Beta.2 E1 through ``assemble()`` (what ``sentinel run --face`` starts): the gallery file is identified before it is
    read, the run follows it, and a gallery loaded later is checked as the startup's was (who is enrolled, and the
    pipeline it was made with)."""
    from plain_sealer import PlainSealer

    store = IdentityStore(face_setup.tmp / "identity", PlainSealer())
    store.ensure_directory()
    other = GalleryIdentity(identity_id="idn-00000000000b", enrolled_utc=NOW, consent_date="2026-10-07",
                            consent_scope=CONSENT_SCOPE, prototypes=GALLERY.identities[0].prototypes)
    store.save(GALLERY.with_identity(other), SECRET)
    assembly, _ = start(face_setup, store=store)
    runtime = assembly.runtime
    follower = runtime._face.gallery

    def after_a_step(*, loaded: bool = False) -> dict[str, Any]:
        if loaded:
            assert follower.wait(10)
        runtime.step(timeout_s=0)
        return runtime.snapshot()["components"]["face"]

    face = after_a_step()
    assert (face["state"], face["problem"], face["identities_enrolled"]) == ("available", None, 2)
    assert "gallery" not in face  # nothing changed: the status of a run is as it was

    assert store.revoke("idn-00000000000b", SECRET) is True  # e.g. between the startup's read and the first frames
    face = after_a_step()
    assert (face["state"], face["problem"]) == ("unavailable", "gallery_changed_loading")
    assert runtime.snapshot()["live"]["face_recognition"] == "unavailable"
    face = after_a_step(loaded=True)
    assert (face["state"], face["problem"], face["identities_enrolled"]) == ("available", None, 1)
    assert face["gallery"] == {"generation": 2, "changes": 1, "load_failures": 0, "loading": False}

    made_elsewhere = COMPAT.model_copy(update={"opencv_version": "4.12.0"})  # a gallery of another face pipeline
    store.save(GalleryDocument(compatibility=made_elsewhere, identities=GALLERY.identities), SECRET)
    assert after_a_step()["problem"] == "gallery_changed_loading"
    face = after_a_step(loaded=True)
    assert (face["state"], face["problem"]) == ("unavailable", "gallery_incompatible:opencv_version")
    assert "face recognition unavailable (gallery_incompatible:opencv_version)" in runtime.snapshot()["degraded"]

    store.save(GALLERY, SECRET)
    after_a_step()
    assert after_a_step(loaded=True)["state"] == "available"
    assert store.revoke("idn-00000000000a", SECRET) is True  # the last identity
    after_a_step()
    face = after_a_step(loaded=True)
    assert (face["state"], face["problem"], face["identities_enrolled"]) == ("unavailable", "no_identities_enrolled", 0)
    runtime.shutdown()
    assembly.database.close()


def test_a_stand_in_store_without_a_fingerprint_is_read_once_as_before(face_setup) -> None:
    assembly, _ = start(face_setup)
    assert assembly.runtime._face.gallery is None
    assembly.runtime.step(timeout_s=0)
    assert "gallery" not in assembly.runtime.snapshot()["components"]["face"]
    assembly.database.close()


# ---------------------------------------------------------------- the CLI's secret


def _cli(tmp_path, *extra: str) -> list[str]:
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    return ["run", str(config), "--data-dir", str(tmp_path / "data"), "--engine", str(tmp_path / "x.engine"),
            "--status-port", "0", *extra]


def _refusing_devices() -> Devices:
    def refuse(capture):
        raise SourceError("rtsp_url_missing")
    return Devices(capture_source=refuse, tracker_backend=lambda e: None, scene_server=lambda o, p: None,
                   scene_request=lambda p, t, m: None, meminfo=lambda: None)


def test_the_passphrase_is_removed_from_the_environment_even_without_face(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path), devices=_refusing_devices()) == 1
    assert SECRET_ENV not in os.environ
    assert "typed silently" not in capsys.readouterr().err


def test_face_needs_the_passphrase_and_validation_needs_face(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.delenv(SECRET_ENV, raising=False)
    assert main(_cli(tmp_path, "--face"), devices=_refusing_devices()) == 1
    assert f"identity_secret_missing ({SECRET_ENV} is not set)" in capsys.readouterr().err
    assert main(_cli(tmp_path, "--face-validation"), devices=_refusing_devices()) == 1
    assert "--face-validation needs --face" in capsys.readouterr().err


def test_a_secret_in_the_options_never_prints(tmp_path) -> None:
    options = FaceOptions(tmp_path, Secret("never printed passphrase"))
    assert "never printed" not in repr(options) and "never printed" not in str(RunOptions(tmp_path, tmp_path,
                                                                                            face=options))


def test_a_failing_face_worker_stop_is_reported(tmp_path) -> None:
    release = threading.Event()

    def slow(frame, image):
        release.wait(5)
        return FaceRun((), 0, 0)

    loop = Loop(tmp_path, analyze=slow)
    loop.tracker.script.append(list(PERSON))
    loop.clock.advance(1 / 15)
    frame = loop.capture.stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
    loop.slot.publish(CapturedFrame(frame, Image()))
    loop.runtime.step(timeout_s=0)
    deadline = time.monotonic() + 5
    while not loop.worker.status()["busy"]:
        assert time.monotonic() < deadline
        time.sleep(0.002)
    original = demo_runtime.FACE_STOP_TIMEOUT_S
    demo_runtime.FACE_STOP_TIMEOUT_S = 0.05
    try:
        result = loop.runtime.shutdown()
    finally:
        demo_runtime.FACE_STOP_TIMEOUT_S = original
        release.set()
        loop.db.close()
    assert result["stopped"]["face_worker"] is False and result["all_stopped"] is False


def test_the_adapters_full_scale_pass_reaches_the_validation_record(tmp_path) -> None:
    """D86: the worker carries the adapter's full-scale pass from its FaceRun to the result record (schema 3)."""
    from sentinel.identity.legacy_deepface import FullScale

    def analyze(frame, image):
        full = FullScale(((0.97, FACE_BOX), (0.42, NormalizedBox(x1=0.5, y1=0.5, x2=0.6, y2=0.6))), 21.0)
        return FaceRun((), 0, 1, full)  # the production pass found nothing; the full-scale pass found a face

    loop = Loop(tmp_path, analyze=analyze)
    for _ in range(3):
        loop.frame()
    result = next(r for r in loop.runtime.drain_identity_records() if r["identity"] == "result")
    assert result["schema"] == 3 and result["faces"] == 0
    assert result["full_scale"] == {"faces": 1, "assigned": 1, "best_score": 0.97, "best_w_px": 58, "ms": 21.0}
    loop.close()


# ---------------------------------------------------------------- D87: the full-scale comparison


class ComparingBackend(FaceBackend):
    """A face backend with D86's pass and D87's comparison (enable order recorded)."""

    def enable_full_scale(self) -> None:
        self.calls.append("enable_full_scale")

    def enable_comparison(self) -> None:
        self.calls.append("enable_comparison")

    def embed_full_scale(self, width, height, image, row):
        return vec(0.97, 0.1, 0.0, 0.05)


def test_a_comparison_run_writes_schema_4_with_comparison_records_and_changes_no_identity(tmp_path) -> None:
    """D87: a full-scale-only face is embedded after its frame's production result, within the budget (one in 4 s),
    and recorded with its similarity; production found no face, so the identity stays unresolved."""
    from sentinel.identity.association import AssociationGeometry
    from sentinel.identity.comparison import FullScaleComparator
    from sentinel.identity.legacy_deepface import FullScale, FullScaleRow

    row = FullScaleRow(121.0, 106.0, 58.0, 62.0, (135.0, 125.0), (160.0, 126.0), 0.97)

    def analyze(frame, image):
        return FaceRun((), 0, 1, FullScale(((0.97, FACE_BOX),), 21.0, (row,)))

    comparator = FullScaleComparator(lambda frame, image, r: vec(0.97, 0.1, 0.0, 0.05), AssociationGeometry())
    loop = Loop(tmp_path, analyze=analyze, comparator=comparator)
    for _ in range(40):  # three face ticks in about 2.7 s of frame time
        loop.frame()
    records = loop.runtime.drain_identity_records()
    assert {r["schema"] for r in records} == {4}
    assert [r["identity"] for r in records].count("result") == 3 and "transition" not in {r["identity"] for r in records}
    comparisons = [r for r in records if r["identity"] == "comparison"]
    assert [(c["kind"], c["disposition"]) for c in comparisons] == [
        ("full_scale_only", "completed"), ("full_scale_only", "skipped_interval"),
        ("full_scale_only", "skipped_interval")]
    assert comparisons[0]["similarity"] == 0.993 and comparisons[0]["w_px"] == 58 and comparisons[0]["ms"] >= 0
    results = [r for r in records if r["identity"] == "result"]
    assert [r["frame_seq"] for r in results] == [c["frame_seq"] for c in comparisons]
    assert all(records.index(c) > records.index(r) for c, r in zip(comparisons, results))  # production first
    snapshot = loop.runtime.snapshot()
    face = snapshot["components"]["face"]
    assert face["comparison_results"] == {"full_scale_only:completed": 1, "full_scale_only:skipped_interval": 2}
    assert face["worker"]["comparison"]["counters"]["attempted_full_scale_only"] == 1
    assert face["results"].get("votes_match", 0) == 0 and snapshot["live"]["identity"]["known"] == 0
    assert "embedding" not in json.dumps(snapshot) and "0.993" not in json.dumps(snapshot)
    loop.close()


def test_the_comparison_is_enabled_after_the_full_scale_pass_and_before_the_load(face_setup) -> None:
    assembly, calls = start(face_setup, comparison=True, backend_class=ComparingBackend)
    assert calls == ["tracker_load", "enable_full_scale", "enable_comparison", "face_load"]
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1, "comparison": True}
    assembly.database.close()
    plain, _ = start(face_setup, backend_class=ComparingBackend)
    assert plain.startup["face"] == {"validation_run": True, "identities_enrolled": 1}  # unchanged without it
    plain.database.close()


def test_the_comparison_is_refused_outside_validation_runs_and_without_support(face_setup) -> None:
    with pytest.raises(StartupRefused, match="face_comparison_needs_validation"):
        start(face_setup, comparison=True, validation=False, backend_class=ComparingBackend)
    with pytest.raises(StartupRefused, match="face_comparison_unavailable"):
        start(face_setup, comparison=True)  # this backend has no comparison


def test_the_comparison_flag_needs_validation(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-comparison"), devices=_refusing_devices()) == 1
    assert "--face-comparison needs --face-validation" in capsys.readouterr().err


# ---------------------------------------------------------------- D88: the full-scale detection candidate


class CandidateBackend(FaceBackend):
    """A face backend with D86's pass, D87's comparison and D88's candidate (each call recorded)."""

    def enable_full_scale(self) -> None:
        self.calls.append("enable_full_scale")

    def enable_comparison(self) -> None:
        self.calls.append("enable_comparison")

    def select_full_scale_detection(self) -> None:
        self.calls.append("select_full_scale_detection")


def test_the_candidate_replaces_the_detection_before_the_load_and_is_marked_at_startup(face_setup) -> None:
    assembly, calls = start(face_setup, detection="full_scale", backend_class=CandidateBackend)
    assert calls == ["tracker_load", "select_full_scale_detection", "face_load"]  # D86's pass is not enabled with it
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1, "detection": "full_scale"}
    assert assembly.runtime.snapshot()["components"]["face"]["detection"] == "full_scale"
    assembly.database.close()
    plain, calls = start(face_setup, backend_class=CandidateBackend)  # without the selection: production unchanged
    assert calls == ["tracker_load", "enable_full_scale", "face_load"]
    assert plain.startup["face"] == {"validation_run": True, "identities_enrolled": 1}
    assert "detection" not in plain.runtime.snapshot()["components"]["face"]
    plain.database.close()


def test_the_candidate_is_refused_outside_validation_runs_with_the_comparison_and_without_support(face_setup) -> None:
    with pytest.raises(StartupRefused, match="face_detection_needs_validation"):
        start(face_setup, detection="full_scale", validation=False, backend_class=CandidateBackend)
    with pytest.raises(StartupRefused, match="face_detection_excludes_comparison"):
        start(face_setup, detection="full_scale", comparison=True, backend_class=CandidateBackend)
    with pytest.raises(StartupRefused, match="face_detection_unavailable"):
        start(face_setup, detection="full_scale")  # this backend has no candidate
    with pytest.raises(StartupRefused, match="face_detection_unknown"):
        start(face_setup, detection="half_scale", backend_class=CandidateBackend)


def test_the_candidate_flag_needs_validation_and_excludes_the_comparison(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-full-scale-detection"), devices=_refusing_devices()) == 1
    assert "--face-full-scale-detection needs --face-validation" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-validation", "--face-comparison", "--face-full-scale-detection"),
                devices=_refusing_devices()) == 1
    assert "use one" in capsys.readouterr().err


def test_a_candidate_run_writes_schema_6_with_its_numbers_and_the_same_identity_rules(tmp_path) -> None:
    """D88: the worker carries the candidate's numbers from its FaceRun to the result record; the faces go through the
    unchanged association and votes (a match, then a face that does not match). D90: from the same FaceRun, each
    person's prototype position and the assigned face's geometry (schema 6; no working gallery, so no shadow)."""
    from sentinel.identity.legacy_deepface import CandidateDetection, FaceGeometry

    embeddings = [vec(0.97, 0.1, 0.0, 0.05), vec(0.97, 0.1, 0.0, 0.05), vec(0.0, 0.1, 0.99)]
    geometry = FaceGeometry((121.0, 104.0, 58.5, 63.0), (138.0, 128.0), (161.5, 126.5))

    def analyze(frame, image):
        embedding = embeddings.pop(0)
        face = FaceObservation(frame=frame.key, box=FACE_BOX, quality=0.93, embedding=embedding)
        below = (0.71, NormalizedBox(x1=0.5, y1=0.5, x2=0.55, y2=0.56))
        return FaceRun((face,), 1, 0, detection=CandidateDetection(below, 48.5, 870.25), geometry=(geometry,))

    loop = Loop(tmp_path, analyze=analyze, detection="full_scale")
    for _ in range(40):  # three face ticks
        loop.frame()
    records = loop.runtime.drain_identity_records()
    assert {r["schema"] for r in records} == {6}
    results = [r for r in records if r["identity"] == "result"]
    assert [r["persons"][0]["label"] for r in results] == ["match", "match", "unknown"]
    for result in results:
        person = result["persons"][0]
        assert person["prototype"] == 0 and person["shadow"] is None  # one prototype enrolled; no working gallery
        assert person["geometry"] == {"box": [0.19, 0.22, 0.28, 0.35],
                                      "raw_box": [round(121.0 / 640, 3), round(104.0 / 480, 3),
                                                  round(179.5 / 640, 3), round(167.0 / 480, 3)],
                                      "overhang_px": [0.0, 0.0, 0.0, 0.0],
                                      "eyes": {"roll_deg": round(math.degrees(math.atan2(-1.5, 23.5)), 1),
                                               "spacing_px": round(math.hypot(23.5, -1.5), 1)}}
    assert all(r["detection"] == {"best_below_score": 0.71, "best_below_w_px": 32, "detect_ms": 48.5,
                                  "embed_ms": 870.2} for r in results)  # rounded to 0.1 ms
    assert all("full_scale" not in r for r in results)
    assert [(t["from"], t["to"]) for t in records if t["identity"] == "transition"] == [
        ("unresolved", "known"), ("known", "uncertain")]
    face = loop.runtime.snapshot()["components"]["face"]
    assert face["detection"] == "full_scale" and "comparison_results" not in face
    loop.close()


# ---------------------------------------------------------------- D91: the camera-side enrollment experiment


WORK = Path("/synthetic/identity-experiment")  # a working gallery's directory (the stores are fakes or tmp)
CANDIDATE = {"detection": "full_scale", "backend_class": None}


def _candidate(face_setup, **kwargs):
    return start(face_setup, detection="full_scale", backend_class=CandidateBackend, **kwargs)


@pytest.mark.parametrize("change, label", [
    (dict(face_extra={"shadow_dir": WORK}, detection=None), "face_experiment_needs_candidate"),
    (dict(face_extra={"shadow_dir": WORK, "capture_dir": WORK, "capture_consent_date": "2026-10-14"}),
     "face_experiment_one_kind"),
    (dict(face_extra={"shadow_dir": "SELF"}), "face_experiment_same_gallery"),
    (dict(face_extra={"capture_dir": WORK}), "face_capture_consent_date"),
    (dict(face_extra={"capture_dir": WORK, "capture_consent_date": "14 October"}), "face_capture_consent_date"),
    # Accepted by date.fromisoformat on Python 3.11+, never by the gallery: refused before the capture collects.
    (dict(face_extra={"capture_dir": WORK, "capture_consent_date": "20261019"}), "face_capture_consent_date"),
    (dict(face_extra={"capture_dir": WORK, "capture_consent_date": "2026-W42-1"}), "face_capture_consent_date"),
    (dict(face_extra={"shadow_dir": WORK}, stores={WORK: Store(None)}), "face_shadow_missing"),
    (dict(face_extra={"shadow_dir": WORK}, stores={WORK: Store(GALLERY.model_copy(update={
        "compatibility": COMPAT.model_copy(update={"numpy_version": "2.3.0"})}))}),
     "face_shadow_incompatible:numpy_version"),
    (dict(face_extra={"shadow_dir": WORK}, stores={WORK: Store(GALLERY.model_copy(update={"identities": (
        GALLERY.identities[0].model_copy(update={"identity_id": "idn-00000000000b"}),)}))}),
     "face_shadow_unknown_identity"),
    (dict(face_extra={"capture_dir": WORK, "capture_consent_date": "2026-10-14"}, stores={WORK: Store(GALLERY)}),
     "face_capture_target_has_gallery"),
    (dict(face_extra={"shadow_dir": WORK}, store=Store(None), stores={WORK: Store(GALLERY)}),
     "face_experiment_needs_enrollment"),
])
def test_the_experiment_is_refused_before_anything_loads_unless_it_fits(face_setup, change, label) -> None:
    change = dict(change)
    if change.get("face_extra", {}).get("shadow_dir") == "SELF":
        change["face_extra"] = {"shadow_dir": face_setup.tmp / "identity" / "." }  # the original's own directory
    detection = change.pop("detection", "full_scale")
    with pytest.raises(StartupRefused, match=label):
        start(face_setup, detection=detection, backend_class=CandidateBackend, **change)
    assert not (face_setup.tmp / "data" / "sentinel.db").exists()  # refused before the database opens


@pytest.mark.parametrize("kind", ["shadow", "capture"])
def test_an_experiment_run_is_marked_at_startup_and_in_the_status(face_setup, kind) -> None:
    extra = {"shadow_dir": WORK} if kind == "shadow" else {"capture_dir": WORK, "capture_consent_date": "2026-10-14"}
    assembly, calls = _candidate(face_setup, face_extra=extra, stores={WORK: Store(GALLERY if kind == "shadow"
                                                                                   else None)})
    assert calls == ["tracker_load", "select_full_scale_detection", "face_load"]
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1, "detection": "full_scale",
                                        kind: True}
    assert assembly.runtime.snapshot()["components"]["face"]["experiment"] == kind
    assembly.database.close()
    plain, _ = _candidate(face_setup)
    assert "experiment" not in plain.runtime.snapshot()["components"]["face"]
    plain.database.close()


def _candidate_analyze(embeddings, people_per_result=None):
    from sentinel.identity.legacy_deepface import CandidateDetection, FaceGeometry

    geometry = FaceGeometry((121.0, 104.0, 58.5, 63.0), (138.0, 128.0), (161.5, 126.5))

    def analyze(frame, image):
        embedding = embeddings(frame) if callable(embeddings) else embeddings.pop(0)
        face = FaceObservation(frame=frame.key, box=FACE_BOX, quality=0.93, embedding=embedding)
        return FaceRun((face,), 1, 0, detection=CandidateDetection(None, 48.0, 861.0), geometry=(geometry,))
    return analyze


def _step_timer(step_s: float):
    """A deterministic stand-in for the worker's wall-clock timer: each reading is `step_s` after the one before, so
    every face job (one reading at its start, one at its end) measures exactly `step_s`."""
    readings = iter(range(1, 1_000_000))
    return lambda: next(readings) * step_s


def test_a_shadow_run_records_the_working_gallerys_numbers_and_votes_only_from_the_original(tmp_path) -> None:
    from sentinel.identity.experiment import Shadow
    from sentinel.identity.matching import EnrolledIdentity, Enrollment

    near, other = vec(0.97, 0.1, 0.0, 0.05), vec(0.0, 0.1, 0.99)
    work = Enrollment(model_revision="synthetic", dimension=512, identities=(EnrolledIdentity(
        identity_id="idn-00000000000a", prototypes=(vec(0.0, 0.0, 0.0, 1.0), near)),))
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    # Each run gets the same deterministic timer: processing_ms is the worker's wall-clock measurement, which differs
    # between any two real runs (0.0 against 0.1 ms on a CI runner) and says nothing about the shadow's isolation.
    shadowed = Loop(tmp_path / "a", analyze=_candidate_analyze([near, near, other]), detection="full_scale",
                    shadow=Shadow(work, 2), perf_counter=_step_timer(0.0025))
    plain = Loop(tmp_path / "b", analyze=_candidate_analyze([near, near, other]), detection="full_scale",
                 perf_counter=_step_timer(0.0025))
    for _ in range(40):  # three face ticks
        shadowed.frame()
        plain.frame()
    with_shadow, without = shadowed.runtime.drain_identity_records(), plain.runtime.drain_identity_records()
    strip = [{**r, "persons": [{**p, "shadow": None} for p in r["persons"]]} if r["identity"] == "result" else r
             for r in with_shadow]
    assert strip == without  # only the shadow numbers differ: the votes, labels, states, transitions and times are the same
    assert [r["processing_ms"] for r in with_shadow if r["identity"] == "result"] == [2.5] * 3  # the measurement, carried
    shadows = [r["persons"][0]["shadow"] for r in with_shadow if r["identity"] == "result"]
    assert shadows[:2] == [{"similarity": 1.0, "prototype": 1, "decision": "match"}] * 2  # its own copy of that face
    assert shadows[2]["prototype"] in (0, 1) and shadows[2]["similarity"] < 0.70 and shadows[2]["decision"] == "unknown"
    assert [r["persons"][0]["label"] for r in with_shadow if r["identity"] == "result"] == ["match", "match", "unknown"]
    shadowed.close()
    plain.close()


def test_a_capture_run_offers_only_the_one_persons_compared_faces_and_writes_once_at_the_stop(tmp_path) -> None:
    from sentinel.identity.experiment import CAPTURE_SEGMENTS, Capture
    from sentinel.identity.gallery import IdentityStore

    sealer = Sealer(kdf_n=2**14)
    try:
        sealer.check()
    except VaultError as exc:
        pytest.skip(f"the system Python's cryptography is not usable here ({exc.label})")
    store = IdentityStore(tmp_path / "work", sealer)
    capture = Capture(store, SECRET, GALLERY, "2026-10-14", 0.70)
    (tmp_path / "run").mkdir()
    faces = {"n": 0}

    def embedding(frame):
        faces["n"] += 1
        return vec(0.97, 0.1, 0.0, 0.05 + 0.001 * (faces["n"] % 7))

    loop = Loop(tmp_path / "run", analyze=_candidate_analyze(embedding), detection="full_scale", capture=capture)
    for _ in range(int(80 * 15)):  # 80 s at 15 fps: a face tick a second
        loop.frame()
    kept = capture.kept
    assert 75 <= kept <= 81 and not store.exists()  # nothing written while the run lasts
    two = PERSON + [RawTrack(2, 400.0, 100.0, 500.0, 400.0, 0.9)]
    for _ in range(45):  # three ticks with two people: the face is not the only person's, so it is not kept
        loop.frame(persons=two)
    assert capture.kept == kept
    loop.close()
    (record,) = [r for r in loop.runtime.drain_identity_records() if r["identity"] == "capture"]
    assert record["written"] is True and record["verified"] is True and record["refused"] is None
    assert record["schema"] == 6 and record["prototypes"] == CAPTURE_SEGMENTS and record["faces_kept"] == kept
    (identity,) = store.load(SECRET).identities
    assert identity.identity_id == "idn-00000000000a" and len(identity.prototypes) == CAPTURE_SEGMENTS
    assert "embedding" not in json.dumps(record) and capture.kept == 0


@pytest.mark.parametrize("fault", ["completed-line-unreadable", "completed-line-and-undo-fail"])
def test_a_capture_says_written_exactly_when_its_working_gallery_stays_on_disk(tmp_path, monkeypatch, fault) -> None:
    # Follow-up review A, findings 5 and 6, at the runtime's stop. An EIO from the audit's fstat on the completed line
    # escaped as a bare OSError: no undo, and the record said written=False with the gallery in place. A completed
    # line that cannot be written and an undo that fails too (AuditIncomplete) were also recorded as nothing written.
    import errno

    import sentinel.identity.gallery as gallery_module
    from sentinel.identity.experiment import Capture
    from sentinel.identity.gallery import IdentityStore

    sealer = Sealer(kdf_n=2**14)
    try:
        sealer.check()
    except VaultError as exc:
        pytest.skip(f"the system Python's cryptography is not usable here ({exc.label})")
    store = IdentityStore(tmp_path / "work", sealer)
    capture = Capture(store, SECRET, GALLERY, "2026-10-14", 0.70)
    (tmp_path / "run").mkdir()
    faces = {"n": 0}

    def embedding(frame):
        faces["n"] += 1
        return vec(0.97, 0.1, 0.0, 0.05 + 0.001 * (faces["n"] % 7))

    loop = Loop(tmp_path / "run", analyze=_candidate_analyze(embedding), detection="full_scale", capture=capture)
    for _ in range(int(80 * 15)):
        loop.frame()
    calls = {"fstat": 0, "write": 0}

    class Faulty:  # ``os`` as gallery.py sees it; only the audit calls fstat and write there
        def __getattr__(self, name: str):
            return getattr(os, name)

        def fstat(self, fd: int):
            calls["fstat"] += 1
            if fault == "completed-line-unreadable" and calls["fstat"] == 2:
                raise OSError(errno.EIO, "Input/output error")
            return os.fstat(fd)

        def write(self, fd: int, data) -> int:
            calls["write"] += 1
            if fault == "completed-line-and-undo-fail" and calls["write"] == 2:
                raise OSError(errno.ENOSPC, "No space left on device")
            return os.write(fd, data)

    monkeypatch.setattr(gallery_module, "os", Faulty())
    if fault == "completed-line-and-undo-fail":
        real_unlink = Path.unlink

        def unlink(self, *args, **kwargs):  # the undo removes the new gallery: that fails too
            if self == store.gallery_path:
                raise OSError(errno.EIO, "Input/output error")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink)
    assert "face_capture" not in loop.close()["stopped"]  # finish() refused or wrote; it never raised
    (record,) = [r for r in loop.runtime.drain_identity_records() if r["identity"] == "capture"]
    actions = [json.loads(line)["action"] for line in store.audit_path.read_text().splitlines()]
    if fault == "completed-line-unreadable":  # undone: nothing written, and the log says so
        assert (record["written"], record["refused"], record["verified"]) == (False, "capture_write_failed", False)
        assert not store.exists() and actions == ["capture_started", "capture_aborted"]
    else:  # in place, verified, its completed line missing: written, and refused for use
        assert (record["written"], record["refused"], record["verified"]) == (True, "capture_audit_incomplete", True)
        assert store.exists() and actions == ["capture_started"]
        assert len(store.load(SECRET).identities[0].prototypes) == record["prototypes"]


def test_a_capture_that_raises_at_the_stop_is_reported_and_the_rest_of_the_stop_still_runs(tmp_path) -> None:
    class Raising:  # a capture whose write raises: Capture.finish refuses instead, so this is the backstop
        def offer(self, frame_ns, embedding, **frame_numbers) -> None:
            pass

        def finish(self):
            raise RuntimeError("synthetic")

    loop = Loop(tmp_path, capture=Raising())
    for _ in range(20):
        loop.frame()
    result = loop.close()
    assert result["stopped"]["face_capture"] is False and result["all_stopped"] is False
    assert result["stopped"]["capture"] is True and result["stopped"]["face_worker"] is True
    assert loop.runtime.snapshot()["runtime"]["state"] == "stopped"
    assert not [r for r in loop.runtime.drain_identity_records() if r["identity"] == "capture"]


def test_the_experiment_flags_need_the_candidate_and_go_one_at_a_time(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-validation", "--face-shadow-gallery", str(tmp_path / "w")),
                devices=_refusing_devices()) == 1
    assert "--face-shadow-gallery needs --face-validation and --face-full-scale-detection" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-validation", "--face-full-scale-detection", "--face-shadow-gallery",
                     str(tmp_path / "w"), "--face-capture-gallery", str(tmp_path / "x"), "--face-capture-consent-date",
                     "2026-10-14"), devices=_refusing_devices()) == 1
    assert "separate runs" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-validation", "--face-full-scale-detection", "--face-capture-gallery",
                     str(tmp_path / "x")), devices=_refusing_devices()) == 1
    assert "run: --face-capture-gallery and --face-capture-consent-date go together" in capsys.readouterr().err


def test_on_main_single_the_experiment_flags_need_validation_only_and_the_raw_capture_is_route_bs(tmp_path,
                                                                                               monkeypatch,
                                                                                               capsys) -> None:
    def cli(*extra: str, main_single: bool = True) -> list[str]:
        args = _cli(tmp_path, *extra)
        if main_single:
            (tmp_path / "config.yaml").write_text("config_version: 1\ncamera: {id: cam-1}\n"
                                                  "capture: {stream_profile: main_single}\n")
        return args

    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(cli("--face", "--face-shadow-gallery", str(tmp_path / "w")), devices=_refusing_devices()) == 1
    assert "--face-shadow-gallery needs --face-validation" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(cli("--face", "--face-validation", "--face-capture-raw", str(tmp_path / "r"),
                    "--face-capture-consent-date", "2026-11-07", main_single=False), devices=_refusing_devices()) == 1
    assert "needs --face-validation and --face-full-scale-detection" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(cli("--face", "--face-validation", "--face-full-scale-detection", "--face-capture-raw",
                    str(tmp_path / "r"), "--face-capture-consent-date", "2026-11-07", main_single=False),
                devices=_refusing_devices()) == 1
    assert "--face-capture-raw is for the main_single profile (route B) only" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(cli("--face", "--face-validation", "--face-capture-raw", str(tmp_path / "r")),
                devices=_refusing_devices()) == 1
    assert "run: --face-capture-raw and --face-capture-consent-date go together" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")  # the gallery capture: D91's rule, unchanged
    assert main(cli("--face", "--face-validation", "--face-capture-gallery", str(tmp_path / "g"),
                    "--face-capture-consent-date", "2026-11-07"), devices=_refusing_devices()) == 1
    assert "--face-capture-gallery needs --face-validation and --face-full-scale-detection" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(cli("--face", "--face-validation", "--face-capture-raw", str(tmp_path / "r"), "--face-shadow-gallery",
                    str(tmp_path / "w"), "--face-capture-consent-date", "2026-11-07"),
                devices=_refusing_devices()) == 1
    assert "separate runs" in capsys.readouterr().err


# ---------------------------------------------------------------- D95: each person's state for the dashboard


def test_the_status_lists_each_tracked_persons_state_on_its_track_with_no_identity_id(tmp_path) -> None:
    """D95: the dashboard's rows are the core's own per-track identity (state, basis, newest vote's age), keyed by the
    track, with the configured rule's numbers; no identity ID, embedding or similarity (D61); bounded, the rest
    counted; a track that ends takes its row with it."""
    loop = Loop(tmp_path)
    for _ in range(40):  # three matching face ticks: known on track 1
        loop.frame()
    live = loop.runtime.snapshot()["live"]
    (row,) = live["faces"]
    assert {k: row[k] for k in ("track_id", "stream_epoch", "track_status", "predicted", "state", "basis")} == {
        "track_id": 1, "stream_epoch": 1, "track_status": "confirmed", "predicted": False, "state": "known",
        "basis": "fresh"}
    assert row["reason"] == "2 consistent matches" and 0 <= row["vote_age_ms"] <= 3000
    assert set(row) == {"track_id", "stream_epoch", "track_status", "predicted", "last_measured_age_ms", "state",
                        "basis", "vote_age_ms", "reason"} and live["faces_not_shown"] == 0
    assert datetime.fromisoformat(live["published_utc"]) <= datetime.fromisoformat(
        loop.runtime.snapshot()["runtime"]["updated_utc"])
    assert loop.runtime.snapshot()["components"]["face"]["policy"] == {"confirmations": 2, "vote_ttl_s": 30.0,
                                                                       "fresh_window_s": 3.0}
    text = json.dumps(loop.runtime.snapshot())
    assert "idn-" not in text and "embedding" not in text and "similarity" not in text
    for _ in range(40):  # nobody: the track expires and its row goes; nothing moves to another track
        loop.frame(persons=[])
    assert loop.runtime.snapshot()["live"]["faces"] == []
    loop.close()


def test_the_rows_are_bounded_and_ordered_by_track(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(demo_runtime, "MAX_FACE_ROWS", 2)
    loop = Loop(tmp_path, analyze=analyze_with(None))
    people = [RawTrack(n, 40.0 + 60 * n, 100.0, 90.0 + 60 * n, 400.0, 0.9) for n in (5, 2, 3)]
    for _ in range(5):
        loop.frame(persons=people)
    live = loop.runtime.snapshot()["live"]
    assert [row["track_id"] for row in live["faces"]] == [2, 3] and live["faces_not_shown"] == 1
    assert all(row["state"] == "unresolved" and row["basis"] is None for row in live["faces"])
    loop.close()


def test_without_face_recognition_the_status_has_no_rows(tmp_path) -> None:
    loop = Loop(tmp_path, with_face=False)
    loop.frame()
    live = loop.runtime.snapshot()["live"]
    assert "faces" not in live and "faces_not_shown" not in live and "published_utc" in live
    loop.close()


# ---------------------------------------------------------------- D97: the continuity rule (validation runs only)


def test_the_continuity_rule_is_refused_outside_plain_validation_runs(face_setup) -> None:
    with pytest.raises(StartupRefused, match="face_continuity_needs_validation"):
        start(face_setup, validation=False, face_extra={"continuity": True})
    with pytest.raises(StartupRefused, match="face_continuity_production_only"):
        start(face_setup, detection="full_scale", backend_class=CandidateBackend, face_extra={"continuity": True})
    with pytest.raises(StartupRefused, match="face_continuity_production_only"):
        start(face_setup, comparison=True, backend_class=ComparingBackend, face_extra={"continuity": True})


def test_the_continuity_flag_needs_validation_and_production_detection(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-continuity"), devices=_refusing_devices()) == 1
    assert "--face-continuity needs --face-validation" in capsys.readouterr().err
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-validation", "--face-continuity", "--face-full-scale-detection"),
                devices=_refusing_devices()) == 1
    assert "production detection" in capsys.readouterr().err


def test_a_continuity_run_is_marked_at_startup_with_its_rule(face_setup) -> None:
    assembly, _ = start(face_setup, face_extra={"continuity": True})
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1, "continuity": {
        "max_gap_s": 0.5, "overlap_iou": 0.3, "min_step_iou": 0.4, "retention_s": 120.0}}
    policy = assembly.runtime.snapshot()["components"]["face"]["policy"]
    assert policy["continuity"] == assembly.startup["face"]["continuity"] and policy["vote_ttl_s"] == 30.0
    assembly.database.close()
    plain, _ = start(face_setup)  # without the flag: the startup and the status exactly as before
    assert plain.startup["face"] == {"validation_run": True, "identities_enrolled": 1}
    assert "continuity" not in plain.runtime.snapshot()["components"]["face"]["policy"]
    plain.database.close()


def test_a_continuity_runs_breaks_come_before_the_transitions_they_cause_and_fit_the_evidence_profile(
        tmp_path, monkeypatch) -> None:
    from sentinel.config import parse_config as _parse

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence

    policy = _parse({"config_version": 1, "camera": {"id": "cam-1"}}).identity.continuity_policy()
    loop = Loop(tmp_path, continuity=policy)
    for _ in range(40):  # three matching face ticks: known on track 1
        loop.frame()
    (row,) = loop.runtime.snapshot()["live"]["faces"]
    assert row["state"] == "known" and row["followed_ms"] >= 2000
    loop.frame(persons=[RawTrack(1, 420.0, 100.0, 520.0, 400.0, 0.9)])  # the same number on a box far away: a jump
    records = loop.runtime.drain_identity_records()
    kinds = [(r["identity"], r.get("cause") or r.get("to")) for r in records if r["identity"] in ("break", "transition")]
    assert kinds[-2:] == [("break", "jump"), ("transition", "unresolved")]
    transition = records[-1] if records[-1]["identity"] == "transition" else next(
        r for r in reversed(records) if r["identity"] == "transition")
    assert transition["reason"] == "not carried over a break in tracking (the box jumped)"
    status = loop.runtime.snapshot()
    (row,) = status["live"]["faces"]
    assert row["state"] == "unresolved" and row["reason"] == transition["reason"] and row["followed_ms"] < 1000
    out = tmp_path / "evidence"
    out.mkdir()
    (out / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    from sentinel.status_page import build_status, read_store

    (out / "status-n1.json").write_text(json.dumps(build_status(status, read_store(tmp_path / "sentinel.db"), NOW)))
    assert face_evidence.read(out / "run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(out / "status-n1.json", "f2").nonconforming == []
    loop.close()


def test_a_run_whose_face_analysis_failed_still_fits_the_evidence_profile(tmp_path, monkeypatch) -> None:
    # The worker counts each failure by its class (error:<class>); the status written after it must stay conforming,
    # so a reading names the analysis error, not the evidence files.
    from sentinel.identity.legacy_deepface import FaceBackendError
    from sentinel.status_page import build_status, read_store

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence

    failures = [FaceBackendError("inconsistent_output"), MemoryError()]
    working = analyze_with(vec(0.97, 0.1, 0.0, 0.05))

    def analyze(frame, image):
        if failures:
            raise failures.pop(0)
        return working(frame, image)

    loop = Loop(tmp_path, analyze=analyze)
    for _ in range(60):  # four face ticks: two failures, then matches
        loop.frame()
    status = loop.runtime.snapshot()
    counters = status["components"]["face"]["worker"]["counters"]
    assert (counters["errors"], counters["error:FaceBackendError"], counters["error:MemoryError"]) == (2, 1, 1)
    out = tmp_path / "evidence"
    out.mkdir()
    (out / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in loop.runtime.drain_identity_records()))
    (out / "status-n1.json").write_text(json.dumps(build_status(status, read_store(tmp_path / "sentinel.db"), NOW)))
    assert face_evidence.read(out / "run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(out / "status-n1.json", "f2").nonconforming == []
    loop.close()


# ---------------------------------------------------------------- D99: face recognition turned off and on at runtime


def test_face_turned_off_presents_nothing_earlier_as_current_and_on_again_starts_unresolved(tmp_path) -> None:
    loop = Loop(tmp_path, feature_controls=True)
    for _ in range(40):  # three matching face ticks: known on track 1
        loop.frame()
    assert loop.runtime.snapshot()["live"]["faces"][0]["state"] == "known"
    loop.runtime.drain_identity_records()
    assert loop.runtime.controls.request("face", "off")[0] == 202
    loop.frame()
    status = loop.runtime.snapshot()
    assert status["components"]["face"]["state"] == "disabled" and status["components"]["face"]["paused"] is True
    assert "faces" not in status["live"] and status["live"]["face_recognition"] == "disabled"
    assert status["live"]["identity"]["known"] == 0  # nothing earlier is presented as current
    ended = [r for r in loop.runtime.drain_identity_records() if r["identity"] == "transition"]
    assert [(r["from"], r["to"], r["reason"]) for r in ended] == [("known", "unresolved", "face recognition disabled")]
    offered = loop.worker.status()["counters"]["offered"]
    for _ in range(30):  # two seconds: no frame is offered, so no face is analysed
        loop.frame()
    assert loop.worker.status()["counters"]["offered"] == offered
    assert status["features"]["items"]["face"]["validation"] == "pending_validation"
    assert loop.runtime.controls.request("face", "on")[0] == 202
    loop.frame()
    (row,) = loop.runtime.snapshot()["live"]["faces"]
    assert row["state"] == "unresolved"  # every earlier vote was forgotten
    for _ in range(40):
        loop.frame()
    assert loop.runtime.snapshot()["live"]["faces"][0]["state"] == "known"  # from new matches only
    loop.close()


def test_a_face_result_in_flight_when_face_is_turned_off_is_ignored() -> None:
    from sentinel.contracts import TrackStatus
    from sentinel.contracts import TrackObservation as Observation
    from sentinel.identity.matching import EnrolledIdentity, Enrollment
    from sentinel.runtime import EdgeCore

    clock = FakeClock()
    stamper = FrameStamper("cam-1", clock)
    stream = stamper.connect()
    enrollment = Enrollment(model_revision="synthetic", dimension=4, identities=(
        EnrolledIdentity(identity_id="idn-00000000000a", prototypes=((1.0, 0.0, 0.0, 0.0),)),))
    core = EdgeCore(parse_config({"config_version": 1, "camera": {"id": "cam-1"}}), clock, None,
                    face_recognition=Capability.AVAILABLE, enrollment=enrollment)
    clock.advance(0.1)
    frame = stamper.stamp(native_width=640, native_height=480, pixel_format=PixelFormat.BGR)
    person = Observation.detected(frame, track_id=1, box=NormalizedBox(x1=0.15, y1=0.2, x2=0.32, y2=0.85),
                                  confidence=0.9, status=TrackStatus.CONFIRMED)
    core.on_frame(frame, [person], stream)
    core.set_face_recognition(Capability.DISABLED)  # turned off while that frame's analysis runs
    face = FaceObservation(frame=frame.key, box=FACE_BOX, quality=0.95, embedding=(0.99, 0.1, 0.0, 0.0))
    output = core.on_face_outcome(frame, [person], [face], stream)
    assert output.face_result.outcome == "ignored_face_unavailable" and output.face_result.persons == ()
    core.set_face_recognition(Capability.AVAILABLE)
    clock.advance(0.1)
    assert core.tick(stream).state.people[0].identity.value == "unresolved"


def _state(loop: Loop, track_id: int = 1) -> str | None:
    """Track ``track_id``'s identity state on the status page now, or None while it is not a current track."""
    rows = [row for row in loop.runtime.snapshot()["live"].get("faces", []) if row["track_id"] == track_id]
    return rows[0]["state"] if rows else None


def _until_analysed(loop: Loop, completed: int) -> None:
    """Frames with track 1 until the worker has completed ``completed`` analyses, each result applied."""
    for _ in range(40):
        if loop.worker.status()["counters"].get("completed", 0) >= completed:
            return
        loop.frame()
    raise AssertionError("no face tick")


def test_a_result_from_before_face_was_turned_off_never_votes_once_it_is_on_again_while_new_ones_do(tmp_path) -> None:
    # Review A, finding 7 (D99): turning face off and on forgets every vote and every track starts unresolved. A
    # running analysis cannot be interrupted; its frame is from before the switch, so its result must not vote,
    # whether it arrives after face is on again or waits in the worker's outbox until the step that turns it on.
    for arrives in ("after_on", "while_off"):
        held = Held()
        loop = Loop(tmp_path / arrives, analyze=held, feature_controls=True)
        loop.frame(settle=False)  # the first face tick: track 1's frame, its analysis held
        held.running()
        loop.frame(settle=False)
        assert loop.runtime.controls.request("face", "off")[0] == 202
        loop.frame(settle=False)  # applied: every vote forgotten; the running analysis goes on
        if arrives == "while_off":
            held.deliver(loop)  # waits in the outbox; no step takes it while face is off
        assert loop.runtime.controls.request("face", "on")[0] == 202
        loop.frame(settle=False)  # applied first; then this step takes a waiting result
        if arrives == "after_on":
            held.deliver(loop)
            loop.runtime.step(timeout_s=0)
        (late,) = [r for r in loop.runtime.drain_identity_records() if r["identity"] == "result"]
        assert (late["outcome"], late["persons"]) == ("ignored_face_unavailable", []), arrives
        assert _state(loop) == "unresolved"
        _until_analysed(loop, 2)  # the first analysis after face is on again: one match
        assert _state(loop) == "unresolved", arrives  # one vote; the one from before the switch never counts
        _until_analysed(loop, 3)
        assert _state(loop) == "known", arrives  # earned from new matches only
        loop.close()


def test_a_late_result_for_an_expired_track_never_votes_for_the_track_that_returns_with_its_number(
        tmp_path, monkeypatch) -> None:
    # Review A, finding 6 (identity.state): a track no longer current loses its votes, even if the tracker later
    # reuses its ID. ByteTrack gives a lost track its number back for 30 frames (2 s at 15 fps); a track here expires
    # 1 s after its last detection. A result for a frame from before that expiry must not vote for the track that
    # returned, though it is within the result age bound (3 s).
    from sentinel.status_page import build_status, read_store

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence

    held = Held()
    loop = Loop(tmp_path, analyze=held)
    loop.frame(settle=False)  # the first face tick at 0.07 s, its analysis held
    held.running()
    for _ in range(2):
        loop.frame(settle=False)  # track 1 last detected at 0.2 s
    for _ in range(20):
        loop.frame(persons=[], settle=False)  # nobody until 1.53 s: track 1 expires at 1.2 s
    assert _state(loop) is None
    for _ in range(2):
        loop.frame(settle=False)  # track 1 again, the same number: a new track's life, from 1.6 s
    held.deliver(loop)
    loop.runtime.step(timeout_s=0)  # the result for the 0.07 s frame, 1.53 s old, is applied to its people
    records = loop.runtime.drain_identity_records()
    (late,) = [r for r in records if r["identity"] == "result"]
    assert late["outcome"] == "applied" and [(p["track_id"], p["vote"], p["label"]) for p in late["persons"]] == [
        (1, "none", "before_expiry")]
    assert loop.runtime.snapshot()["components"]["face"]["results"]["persons_before_expiry"] == 1
    _until_analysed(loop, 2)  # the returned track's first analysis: one match
    assert _state(loop) == "unresolved"  # the earlier life's vote does not make two
    _until_analysed(loop, 3)
    assert _state(loop) == "known"  # from the returned track's own matches
    out = tmp_path / "evidence"  # the new label and counter fit the evidence profile
    out.mkdir()
    records += loop.runtime.drain_identity_records()
    (out / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    status = build_status(loop.runtime.snapshot(), read_store(tmp_path / "sentinel.db"), NOW)
    (out / "status-n1.json").write_text(json.dumps(status))
    assert face_evidence.read(out / "run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(out / "status-n1.json", "f2").nonconforming == []
    loop.close()


# ---------------------------------------------------------------- session 79: the tracking diagnostic (validation runs only)


def test_the_tracking_diagnostic_is_refused_outside_plain_validation_runs_and_without_a_reading_backend(
        face_setup) -> None:
    from face_runs import DiagnosticTracker

    with pytest.raises(StartupRefused, match="tracking_diagnostic_needs_validation"):
        start(face_setup, validation=False, face_extra={"tracking_diagnostic": True})
    with pytest.raises(StartupRefused, match="tracking_diagnostic_plain_only"):
        start(face_setup, face_extra={"tracking_diagnostic": True, "continuity": True})
    with pytest.raises(StartupRefused, match="tracking_diagnostic_plain_only"):
        start(face_setup, detection="full_scale", backend_class=CandidateBackend,
              face_extra={"tracking_diagnostic": True})
    with pytest.raises(StartupRefused, match="tracking_diagnostic_plain_only"):
        start(face_setup, comparison=True, backend_class=ComparingBackend, face_extra={"tracking_diagnostic": True})
    with pytest.raises(StartupRefused, match="tracking_diagnostic_unavailable"):  # the plain test Tracker reads nothing
        start(face_setup, face_extra={"tracking_diagnostic": True})
    assembly, _ = start(face_setup, face_extra={"tracking_diagnostic": True},
                        tracker_backend=lambda calls: DiagnosticTracker())
    assembly.database.close()


def test_a_tracking_diagnostic_run_is_marked_at_startup_and_f2s_marker_is_otherwise_unchanged(face_setup) -> None:
    from face_runs import TRACKER_SETTINGS, DiagnosticTracker

    backends: list[DiagnosticTracker] = []

    def make(calls):
        backends.append(DiagnosticTracker())
        return backends[-1]

    assembly, _ = start(face_setup, face_extra={"tracking_diagnostic": True}, tracker_backend=make)
    face = assembly.startup["face"]
    assert {k: v for k, v in face.items() if k != "tracking_diagnostic"} == {"validation_run": True,
                                                                             "identities_enrolled": 1}
    marker = face["tracking_diagnostic"]
    assert marker["tracker"] == TRACKER_SETTINGS and marker["shadow_conf"] == 0.1
    assert marker["max_records"] == 20_000 and marker["max_line_bytes"] == 4096 and marker["max_bytes"] == 32_000_000
    assert backends[-1].enabled == 0.1  # enabled before the backend loaded
    status = assembly.runtime.snapshot()["components"]["detector"]["tracking"]
    assert status == {"kept": 0, "dropped": 0, "truncated_lines": 0, "bytes": 0, "max_line_bytes_seen": 0,
                      "limit": 20_000, "byte_limit": 32_000_000, "problems": {}}
    assembly.database.close()
    plain, _ = start(face_setup)  # without the flag: the startup and the status exactly as before
    assert plain.startup["face"] == {"validation_run": True, "identities_enrolled": 1}
    assert "tracking" not in plain.runtime.snapshot()["components"]["detector"]
    plain.database.close()


def test_a_tracking_diagnostic_run_refuses_to_start_unless_its_detector_loaded_with_the_hooks_and_settings(
        face_setup) -> None:
    """Session 80: the device run trk-20261016T032337Z started with detector_problem set and ran its cues against no
    detector. A diagnostic run now refuses at startup (tracking_diagnostic_not_ready:<reason>), before the face model
    loads, whenever the detector cannot load with the diagnostic's hooks or the tracker's settings are incomplete."""
    from face_runs import TRACKER_SETTINGS, DiagnosticTracker

    class Backend(DiagnosticTracker):
        def __init__(self, calls, *, error=None, settings=TRACKER_SETTINGS):
            super().__init__()
            self.calls, self.error, self.settings = calls, error, settings

        def load(self):
            self.calls.append("tracker_load")
            if self.error is not None:
                raise self.error

        def diagnostic_settings(self):
            return None if self.settings is None else dict(self.settings)

    flag = {"tracking_diagnostic": True}
    seen: dict[str, list[str]] = {}

    def make(calls, **kwargs):
        seen["calls"] = calls
        return Backend(calls, **kwargs)

    with pytest.raises(StartupRefused, match=r"tracking_diagnostic_not_ready:diagnostic_unsupported \(callback_order\)"):
        start(face_setup, face_extra=flag,
              tracker_backend=lambda calls: make(calls, error=TrackerError("diagnostic_unsupported", "callback_order")))
    assert seen["calls"] == ["tracker_load"]  # the face model never loaded: the refusal came first
    with pytest.raises(StartupRefused, match=r"tracking_diagnostic_not_ready:load_failed \(RuntimeError\)"):
        start(face_setup, face_extra=flag,
              tracker_backend=lambda calls: make(calls, error=TrackerError("load_failed", "RuntimeError")))
    seen.clear()
    with pytest.raises(StartupRefused, match="tracking_diagnostic_not_ready:memfree_below_minimum"):
        start(face_setup, face_extra=flag, memfree=0, tracker_backend=make)
    assert seen == {}  # no backend made, nothing loaded: the detector's memory check refused first
    with pytest.raises(StartupRefused, match="tracking_diagnostic_not_ready:tracker_settings_missing"):
        start(face_setup, face_extra=flag, tracker_backend=lambda calls: make(calls, settings=None))
    assert seen["calls"] == ["tracker_load"]
    with pytest.raises(StartupRefused, match="tracking_diagnostic_not_ready:tracker_settings_incomplete:iou"):
        start(face_setup, face_extra=flag, tracker_backend=lambda calls: make(
            calls, settings={k: v for k, v in TRACKER_SETTINGS.items() if k != "iou"}))
    assembly, calls = start(face_setup, face_extra=flag, tracker_backend=make)  # ready: as in session 79
    assert calls == ["tracker_load", "face_load"] and assembly.startup["detector_problem"] is None
    assert assembly.startup["face"]["tracking_diagnostic"]["tracker"] == TRACKER_SETTINGS
    assembly.database.close()


def test_without_the_diagnostic_a_detector_that_fails_to_load_still_starts_as_before(face_setup) -> None:
    class Failing:
        def __init__(self, calls):
            self.calls = calls

        def load(self):
            self.calls.append("tracker_load")
            raise TrackerError("diagnostic_unsupported", "callback_order")

        def track(self, image):
            return []

        def reset(self):
            pass

    assembly, calls = start(face_setup, tracker_backend=Failing)
    assert calls == ["tracker_load", "face_load"]  # the detector unavailable with its reason; everything else loads
    assert assembly.startup["detector_problem"] == "diagnostic_unsupported (callback_order)"
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1}
    detector = assembly.runtime.snapshot()["components"]["detector"]
    assert detector == {"state": "unavailable", "problem": "diagnostic_unsupported (callback_order)"}
    assembly.database.close()


def test_the_tracking_diagnostic_flag_needs_validation_and_the_plain_rules(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--tracking-diagnostic"), devices=_refusing_devices()) == 1
    assert "--tracking-diagnostic needs --face-validation" in capsys.readouterr().err
    for extra in (("--face-continuity",), ("--face-full-scale-detection",), ("--face-comparison",)):
        monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
        assert main(_cli(tmp_path, "--face", "--face-validation", "--tracking-diagnostic", *extra),
                    devices=_refusing_devices()) == 1
        assert "plain identity rules" in capsys.readouterr().err


# ---------------------------------------------------------------- session 90: the landmark diagnostic


class LandmarkBackend(FaceBackend):
    """A face backend with D86's pass and the landmark diagnostic's opt-in (each call recorded)."""

    def enable_full_scale(self) -> None:
        self.calls.append("enable_full_scale")

    def enable_landmarks(self) -> None:
        self.calls.append("enable_landmarks")


def test_the_landmark_diagnostic_is_enabled_after_the_full_scale_pass_and_marked_at_startup(face_setup) -> None:
    from sentinel.identity.landmarks import marker
    from sentinel.runtime import IDENTITY_FULL_SCALE_SCHEMA, IDENTITY_LANDMARK_SCHEMA

    assembly, calls = start(face_setup, backend_class=LandmarkBackend, face_extra={"landmark_diagnostic": True})
    assert calls == ["tracker_load", "enable_full_scale", "enable_landmarks", "face_load"]
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1, "landmark_diagnostic": marker()}
    assert assembly.runtime._identity_schema == IDENTITY_LANDMARK_SCHEMA
    assembly.database.close()
    plain, calls = start(face_setup, backend_class=LandmarkBackend)  # without it: D86's pass alone, as before
    assert calls == ["tracker_load", "enable_full_scale", "face_load"]
    assert plain.startup["face"] == {"validation_run": True, "identities_enrolled": 1}
    assert plain.runtime._identity_schema == IDENTITY_FULL_SCALE_SCHEMA
    plain.database.close()


@pytest.mark.parametrize(("extra", "label"), [
    ({"validation": False}, "landmark_diagnostic_needs_validation"),
    ({"comparison": True}, "landmark_diagnostic_plain_only"),
    ({"detection": "full_scale"}, "landmark_diagnostic_plain_only"),
    ({"face_extra": {"continuity": True}}, "landmark_diagnostic_plain_only"),
    ({"face_extra": {"tracking_diagnostic": True}}, "landmark_diagnostic_plain_only"),
    ({"backend_class": FaceBackend}, "landmark_diagnostic_unavailable"),
])
def test_the_landmark_diagnostic_is_refused_outside_plain_validation_runs_and_without_support(face_setup, extra,
                                                                                              label) -> None:
    options = {"backend_class": LandmarkBackend, **extra}
    options["face_extra"] = {"landmark_diagnostic": True, **options.get("face_extra", {})}
    with pytest.raises(StartupRefused, match=label):
        start(face_setup, **options)


def test_the_landmark_diagnostic_flag_needs_validation_and_the_plain_rules(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--face-landmark-diagnostic"), devices=_refusing_devices()) == 1
    assert "--face-landmark-diagnostic needs --face-validation" in capsys.readouterr().err
    for extra in (("--face-continuity",), ("--face-full-scale-detection",), ("--face-comparison",),
                  ("--tracking-diagnostic",)):
        monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
        assert main(_cli(tmp_path, "--face", "--face-validation", "--face-landmark-diagnostic", *extra),
                    devices=_refusing_devices()) == 1
        assert "plain identity rules" in capsys.readouterr().err


# ---------------------------------------------------------------- route B (session 116, part 15): main_single


MAIN = {"stream_profile": "main_single"}


class WindowBackend(FaceBackend):
    """A face backend with route B's head-window stage; it records what assemble() selects."""

    def select_window_detection(self) -> None:
        self.calls.append("select_windows")

    def enable_full_scale(self) -> None:
        self.calls.append("enable_full_scale")

    def window_faces(self, frame, images):
        return FaceRun((), 0, 0)


def test_main_single_is_refused_outside_a_face_validation_run(face_setup) -> None:
    with pytest.raises(StartupRefused, match="stream_profile_needs_validation"):
        start(face_setup, validation=False, capture=MAIN, backend_class=WindowBackend)
    assert not (face_setup.tmp / "data" / "sentinel.db").exists()


@pytest.mark.parametrize("extra", [
    {"comparison": True}, {"detection": "full_scale"}, {"face_extra": {"continuity": True}},
    {"face_extra": {"tracking_diagnostic": True}}, {"face_extra": {"landmark_diagnostic": True}},
])
def test_main_single_runs_only_the_plain_window_stage(face_setup, extra) -> None:
    with pytest.raises(StartupRefused, match="stream_profile_plain_only"):
        start(face_setup, capture=MAIN, backend_class=WindowBackend, **extra)


@pytest.mark.parametrize("kind", ["shadow", "capture_raw"])
def test_main_single_runs_the_experiment_on_its_own_window_faces_in_validation_runs(face_setup, kind) -> None:
    """The multi-pose comparison: D91's shadow comparison and the raw capture on route B's head-window stage, never
    with the full-scale candidate; marked at startup; the original alone votes."""
    extra = ({"shadow_dir": WORK} if kind == "shadow" else
             {"capture_dir": WORK, "capture_consent_date": "2026-11-07", "capture_raw": kind == "capture_raw"})
    stores = {WORK: Store(GALLERY if kind == "shadow" else None)}
    if kind == "capture_raw":
        stores = {WORK: SimpleNamespace(directory=face_setup.tmp / "raw-new", sealer=None)}
    assembly, calls = start(face_setup, capture=MAIN, backend_class=WindowBackend, face_extra=extra, stores=stores)
    assert calls == ["tracker_load", "select_windows", "face_load"]  # never the candidate
    face = assembly.startup["face"]
    assert face["detection"] == "head_windows" and face.get("shadow" if kind == "shadow" else "capture") is True
    assert face.get("capture_raw", False) is (kind == "capture_raw")
    from sentinel.identity.experiment import prototypes_digest

    expected = prototypes_digest(GALLERY.identities[0].prototypes) if kind == "shadow" else None
    assert face.get("shadow_digest") == expected  # route B: which working gallery was compared (a digest only)
    assert assembly.runtime.snapshot()["components"]["face"]["experiment"] == ("shadow" if kind == "shadow"
                                                                              else "capture")


@pytest.mark.parametrize("change, label", [
    (dict(validation=False), "stream_profile_needs_validation"),  # main_single itself is validation only
    (dict(detection="full_scale"), "stream_profile_plain_only"),  # the candidate stays refused on route B
    (dict(face_extra={"shadow_dir": WORK, "continuity": True}), "face_continuity_production_only"),
    # the ordinary gallery capture stays the substream's: the multi-pose comparison needs only the two above
    (dict(face_extra={"shadow_dir": None, "capture_dir": WORK, "capture_consent_date": "2026-11-07"}),
     "face_capture_gallery_substream_only"),
])
def test_main_single_refuses_the_experiment_outside_its_plain_validation_run(face_setup, change, label) -> None:
    change = dict(change)
    extra = {"shadow_dir": WORK, **change.pop("face_extra", {})}
    with pytest.raises(StartupRefused, match=label):
        start(face_setup, capture=MAIN, backend_class=WindowBackend, face_extra=extra,
              stores={WORK: Store(GALLERY)}, **change)


def test_the_raw_capture_is_refused_on_the_substream_and_needs_its_directory(face_setup) -> None:
    with pytest.raises(StartupRefused, match="face_capture_raw_route_b_only"):
        start(face_setup, detection="full_scale", backend_class=CandidateBackend,
              face_extra={"capture_dir": WORK, "capture_consent_date": "2026-11-07", "capture_raw": True})
    with pytest.raises(StartupRefused, match="face_capture_raw_needs_directory"):
        start(face_setup, capture=MAIN, backend_class=WindowBackend, face_extra={"capture_raw": True})


def _guard():
    import importlib
    import sys

    runners = str(Path(__file__).resolve().parents[2] / "benchmarks" / "runner")
    sys.path.insert(0, runners)
    try:
        return importlib.import_module("step5_guard")
    finally:
        sys.path.remove(runners)


def test_the_guard_admits_each_multi_pose_run_only_with_its_own_requirement(face_setup) -> None:
    """The real startups of a raw capture run and a shadow run on route B against the guard's two readiness values:
    each meets only its own, the shadow run only with the frozen candidate's digest, and route B's plain values still
    refuse both (nothing loosened)."""
    from sentinel.identity.experiment import prototypes_digest

    guard = _guard()
    def started(**kwargs):  # each startup alone: the assembly's database released before the next one
        assembly, _ = start(face_setup, capture=MAIN, backend_class=WindowBackend, **kwargs)
        assembly.database.close()
        return assembly

    raw = started(face_extra={"capture_dir": face_setup.tmp / "raw-new", "capture_consent_date": "2026-11-07",
                              "capture_raw": True},
                  stores={face_setup.tmp / "raw-new": SimpleNamespace(directory=face_setup.tmp / "raw-new",
                                                                      sealer=None)})
    shadow = started(face_extra={"shadow_dir": WORK}, stores={WORK: Store(GALLERY)})
    plain = started()
    digest = prototypes_digest(GALLERY.identities[0].prototypes)
    assert raw.startup["face"] == guard.WINDOWS_CAPTURE_RAW_FACE  # kept equal to the runtime's
    assert shadow.startup["face"] == {**guard.WINDOWS_FACE, "shadow": True, "shadow_digest": digest, "lives": True}
    problem = guard.readiness_problem
    assert problem("face_windows_capture_raw", raw.startup) is None
    assert problem("face_windows_shadow", shadow.startup, shadow_digest=digest) is None
    assert problem("face_windows_shadow", shadow.startup, shadow_digest="0" * 64) == \
        "shadow_digest_not_the_frozen_candidate"
    assert problem("face_windows_capture_raw", shadow.startup) == "face_not_the_raw_capture_run"
    assert problem("face_windows_shadow", raw.startup, shadow_digest=digest) == "face_not_the_shadow_run"
    assert problem("face_windows_shadow", plain.startup, shadow_digest=digest) == "face_not_the_shadow_run"
    for startup in (raw.startup, shadow.startup):  # the plain route B values refuse both: nothing loosened
        assert problem("face_windows", startup) == "face_not_the_windows_validation_run"
        assert problem("face_chat_windows", startup) == "face_not_the_windows_validation_run"
    assert problem("face_windows", plain.startup) is None


def test_main_single_refuses_an_inside_share_below_the_windows_precondition(face_setup) -> None:
    with pytest.raises(StartupRefused, match="stream_profile_geometry"):
        start(face_setup, capture=MAIN, backend_class=WindowBackend, identity={"min_face_inside": 0.5})


def test_main_single_needs_a_backend_with_the_window_stage(face_setup) -> None:
    with pytest.raises(StartupRefused, match="stream_profile_unavailable"):
        start(face_setup, capture=MAIN)


def test_main_single_selects_the_window_stage_records_it_and_the_substream_records_nothing_new(face_setup) -> None:
    from sentinel.identity.window_stage import WindowSettings
    from sentinel.runtime import IDENTITY_WINDOWS_SCHEMA

    assembly, calls = start(face_setup, capture=MAIN, backend_class=WindowBackend)
    assert calls == ["tracker_load", "select_windows", "face_load"]  # the windows chosen before the load; never D86
    stage = WindowSettings().numbers()
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1, "detection": "head_windows",
                                        "stage": stage}
    stream = assembly.startup["stream"]
    assert (stream["profile"], stream["decode_threads"], stream["working"], stream["resize"]) == (
        "main_single", 2, [640, 480], "area")
    assert stream["tracker_frame_counted"]["frames"]["bytetrack_lost_track"] == 30
    assert stream["tracker_frame_counted"]["seconds"] is None  # no rate measured before the first frame
    runtime = assembly.runtime
    assert runtime._identity_schema == IDENTITY_WINDOWS_SCHEMA and runtime._face.windows == WindowSettings()
    assert (runtime._capture._working.width, runtime._capture._working.height) == (640, 480)
    assert runtime.snapshot()["components"]["capture"]["stream"]["profile"] == "main_single"
    assembly.database.close()
    plain, _ = start(face_setup, backend_class=WindowBackend)
    assert "stream" not in plain.startup and "stream" not in plain.runtime.snapshot()["components"]["capture"]
    assert plain.runtime._capture._working is None and plain.runtime._face.windows is None
    plain.database.close()


def test_route_b_offers_the_decoded_picture_and_applies_the_result_to_that_frames_people(tmp_path) -> None:
    """The loop hands the face stage the decoded picture of the frame the tracker processed as a working copy, the
    worker prepares its windows from that frame's people, and the result goes to those people on that frame."""
    from sentinel.identity.window_stage import WindowNumbers, WindowSettings

    prepared: list = []

    def prepare(frame, persons, image):
        prepared.append((frame.key, tuple(p.frame for p in persons), type(image).__name__))
        return "windows"

    def analyze(frame, part):
        assert part == "windows"
        return dataclasses.replace(analyze_with(vec(0.97, 0.1, 0.0, 0.05))(frame, part), windows=WindowNumbers(
            1, ((640, 640),), (1.0,), 1, 0, 0, (), 1, 0, 0, 640 * 640 * 3))

    loop = Loop(tmp_path, analyze=analyze, prepare=prepare, windows=WindowSettings())
    for _ in range(3):
        loop.frame()
        loop.clock.advance(1.0)
    assert [(p[2], p[0] == p[1][0]) for p in prepared] == [("MainPicture", True)] * 3
    records = loop.runtime.drain_identity_records()
    results = [r for r in records if r["identity"] == "result"]
    assert {r["schema"] for r in records} == {8} and [r["outcome"] for r in results] == ["applied"] * 3
    assert [r["frame_seq"] for r in results] == [key.frame_seq for key, _, _ in prepared]  # each result its frame
    person = results[0]["persons"][0]
    assert (person["ownership"], person["label"]) == ("assigned", "match")
    assert person["face"]["w_px"] == round(0.09 * 2304)  # face pixels are the decoded picture's
    assert results[0]["windows"]["windows"] == 1
    stream = loop.runtime.snapshot()["components"]["capture"]["stream"]
    assert stream["decoded"] == [2304, 1296] and stream["working"] == [640, 480]
    loop.close()


# ---------------------------------------------------------------- track retention (session 116, part 28; PROPOSED)


RETENTION_NUMBERS = {"max_since_match_s": 300.0, "contradiction_votes": 10, "contradiction_span_s": 10.0,
                     "min_face_width_fraction": 0.03, "conflict_votes": 2, "conflict_window_s": 30.0,
                     "max_gap_s": 0.5, "overlap_iou": 0.3, "min_step_iou": 0.4}  # the last three: the monitor's


def test_retention_is_refused_outside_a_validation_run(face_setup) -> None:
    with pytest.raises(StartupRefused, match="identity_retention_needs_validation"):
        start(face_setup, validation=False, face_extra={"retention": True})


@pytest.mark.parametrize("extra", [
    {"comparison": True}, {"detection": "full_scale"}, {"face_extra": {"continuity": True}},
    {"face_extra": {"tracking_diagnostic": True}}, {"face_extra": {"landmark_diagnostic": True}},
    {"face_extra": {"shadow_dir": WORK}},
    {"face_extra": {"capture_dir": WORK, "capture_consent_date": "2026-10-07"}},
])
def test_retention_runs_only_with_the_plain_identity_rules(face_setup, extra) -> None:
    extra = dict(extra)
    face = {**extra.pop("face_extra", {}), "retention": True}
    with pytest.raises(StartupRefused, match="identity_retention_plain_only"):
        start(face_setup, face_extra=face, **extra)


def test_the_retention_flag_needs_validation_and_the_plain_rules(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
    assert main(_cli(tmp_path, "--face", "--identity-retention"), devices=_refusing_devices()) == 1
    assert "--identity-retention needs --face-validation" in capsys.readouterr().err
    for flag in ("--face-continuity", "--face-full-scale-detection", "--face-comparison", "--tracking-diagnostic",
                 "--face-landmark-diagnostic"):
        monkeypatch.setenv(SECRET_ENV, "typed silently before the launch")
        assert main(_cli(tmp_path, "--face", "--face-validation", "--identity-retention", flag),
                    devices=_refusing_devices()) == 1, flag
        assert "plain identity rules" in capsys.readouterr().err, flag


def test_a_retention_run_is_marked_at_the_top_level_and_leaves_the_face_entry_exact(face_setup) -> None:
    assembly, _ = start(face_setup, face_extra={"retention": True})
    assert assembly.startup["identity_retention"] == RETENTION_NUMBERS
    assert assembly.startup["face"] == {"validation_run": True, "identities_enrolled": 1}  # the guard compares it exactly
    policy = assembly.runtime.snapshot()["components"]["face"]["policy"]
    assert policy["retention"] == {**RETENTION_NUMBERS, "experimental": True, "values": "proposed"}
    assert policy["vote_ttl_s"] == 30.0 and "continuity" not in policy  # the plain vote expiry; not --face-continuity
    assembly.database.close()
    plain, _ = start(face_setup)  # without the flag: the startup and the status exactly as before
    assert "identity_retention" not in plain.startup
    assert "retention" not in plain.runtime.snapshot()["components"]["face"]["policy"]
    plain.database.close()


def test_a_retention_run_reports_the_monitors_values_that_decide_its_breaks_and_only_those(face_setup) -> None:
    assembly, _ = start(face_setup, identity={"continuity_max_gap_s": 2.0, "continuity_overlap_iou": 0.2,
                                              "vote_ttl_s": 45.0}, face_extra={"retention": True})
    numbers = assembly.startup["identity_retention"]
    assert (numbers["max_gap_s"], numbers["overlap_iou"], numbers["min_step_iou"], numbers["conflict_window_s"]) == (
        2.0, 0.2, 0.4, 45.0)
    assert "retention_s" not in numbers  # this mode does not use it: the raw votes keep the plain expiry
    policy = assembly.runtime.snapshot()["components"]["face"]["policy"]
    assert policy["retention"] == {**numbers, "experimental": True, "values": "proposed"}
    assert "continuity" not in policy and "continuity" not in assembly.startup["face"]
    assembly.database.close()


def test_the_starting_line_says_when_the_time_bound_is_replaced_by_the_followed_track(face_setup, tmp_path, monkeypatch) -> None:
    """Beta.2 owner trial. On the main stream a retention run follows a confirmed track without a time bound (track
    once), but its starting line carried only the retention marker, which states ``max_since_match_s``: the run's own
    record named a bound that was not in force, and the launcher told the operator a name is kept "for at most 300 s
    after its last match". The starting line now says so itself, beside the marker (which stays exact: the launcher's
    admission check compares it), and the strict run profile declares the flag as exactly true."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence

    def starting_line(startup: dict, name: str) -> Path:
        path = tmp_path / name / "run.jsonl"
        path.parent.mkdir()
        path.write_text(json.dumps({"run": "starting", "startup": {
            "identity_retention": startup["identity_retention"],
            **({"identity_track_once": startup["identity_track_once"]} if "identity_track_once" in startup else {})}}) + "\n")
        return path

    followed, _ = start(face_setup, capture=MAIN, backend_class=WindowBackend, face_extra={"retention": True})
    assert followed.runtime.snapshot()["components"]["face"]["policy"].get("track_once") is True
    assert followed.startup["identity_retention"] == RETENTION_NUMBERS  # the marker itself is unchanged
    assert followed.startup.get("identity_track_once") is True
    assert face_evidence.read(starting_line(followed.startup, "followed"), "f2").nonconforming == []
    followed.database.close()
    bounded, _ = start(face_setup, face_extra={"retention": True})  # the substream: the time bound holds, as before
    assert "track_once" not in bounded.runtime.snapshot()["components"]["face"]["policy"]
    assert "identity_track_once" not in bounded.startup
    assert face_evidence.read(starting_line(bounded.startup, "bounded"), "f2").nonconforming == []
    bounded.database.close()
    plain, _ = start(face_setup, capture=MAIN, backend_class=WindowBackend)  # the main stream without retention
    assert "identity_track_once" not in plain.startup and "identity_retention" not in plain.startup
    plain.database.close()
    for wrong in (False, 1, "true", None):  # written only when it holds, and then as true
        line = starting_line({"identity_retention": RETENTION_NUMBERS, "identity_track_once": wrong}, f"wrong-{wrong!r}")
        assert face_evidence.read(line, "f2").nonconforming == ["line 1: startup.identity_track_once"], wrong


def test_the_retention_flags_help_says_where_the_time_bound_does_not_apply(capsys) -> None:
    """Beta.2 owner trial: the flag's help named the time bound as the rule everywhere; on the main stream there is
    none. Both are said, each for its stream."""
    with pytest.raises(SystemExit) as shown:
        main(["run", "--help"])
    assert shown.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    start = text.rindex("--identity-retention")  # the option's own entry, after the usage line
    entry = text[start:text.index("--tracking-diagnostic", start)]
    assert "for at most identity.retention_max_since_match_s after its last successful match" in entry  # the substream
    assert "main_single" in entry and "no time bound" in entry and "no further face comparison" in entry


def test_route_b_accepts_retention_and_its_face_entry_stays_the_guards_exact_one(face_setup) -> None:
    plain, _ = start(face_setup, capture=MAIN, backend_class=WindowBackend)
    face = plain.startup["face"]
    plain.database.close()
    assembly, _ = start(face_setup, capture=MAIN, backend_class=WindowBackend, face_extra={"retention": True})
    assert assembly.startup["face"] == face and assembly.startup["identity_retention"] == RETENTION_NUMBERS
    from sentinel.status_page import _retention_paragraph
    policy = assembly.runtime.snapshot()["components"]["face"]["policy"]
    explanation = _retention_paragraph(policy["retention"], policy)
    assert "ByteTrack" in explanation and "at most 5 min" not in explanation
    assembly.database.close()


def test_a_retention_runs_records_status_and_page_fit_the_evidence_profile_and_carry_no_identity_id(
        tmp_path, monkeypatch) -> None:
    from sentinel.cli import status_line
    from sentinel.status_page import build_status, read_store, status_regions

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks/runner"))
    import face_evidence

    seen_face = {"on": True}
    matching = analyze_with(vec(0.97, 0.1, 0.0, 0.05))

    def analyze(frame, image):
        return matching(frame, image) if seen_face["on"] else FaceRun((), 0, 0)

    loop = Loop(tmp_path, analyze=analyze, retention=parse_config(
        {"config_version": 1, "camera": {"id": "cam-1"}}).identity.retention_policy())
    for _ in range(40):  # three matching face ticks: an established association on track 1
        loop.frame()
    (row,) = loop.runtime.snapshot()["live"]["faces"]
    assert row["association"]["state"] == "current" and row["association_ended"] is None and row["followed_ms"] >= 2000
    seen_face["on"] = False  # the face turns away; the person stays
    for _ in range(90):  # six seconds: beyond the fresh window, within the raw expiry and the bound
        loop.frame()
    snapshot = loop.runtime.snapshot()
    (row,) = snapshot["live"]["faces"]
    assert row["association"]["state"] == "retained" and row["association"]["evidence"] == "no_face"
    assert (row["state"], row["basis"]) == ("known", "retained")  # the raw fields keep saying what the votes say
    assert row["association"]["last_match_age_ms"] >= 3000 and row["association"]["contradictions"] == 0
    assert snapshot["live"]["identity"]["associations_retained"] == 1
    records = loop.runtime.drain_identity_records()
    kinds = [r["identity"] for r in records]
    assert "association" in kinds and "life" in kinds and "break" not in kinds
    changes = [(r["from"], r["to"], r["reason"]) for r in records if r["identity"] == "association"]
    assert changes == [("none", "current", "established"), ("current", "retained", "no_current_match")]
    assert all(r["schema"] == 3 for r in records)  # the validation run's schema, unchanged
    assert "idn-" not in json.dumps(snapshot["live"]) and "similarity" not in json.dumps(snapshot["live"])
    document = build_status(snapshot, read_store(tmp_path / "sentinel.db"), NOW)
    panel = status_regions(document)["faces"]
    assert "Known — retained from an earlier match" in panel and "Experimental · track retention" in panel
    assert "idn-" not in panel and 'data-association="retained"' in panel and 'data-evidence="no_face"' in panel
    out = tmp_path / "evidence"
    out.mkdir()
    starting = {"run": "starting", "startup": {"face": {"validation_run": True, "identities_enrolled": 1},
                                               "identity_retention": RETENTION_NUMBERS}}
    (out / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [starting, *records, status_line(snapshot)]))
    (out / "status-n1.json").write_text(json.dumps(document))
    assert face_evidence.read(out / "run.jsonl", "f2").nonconforming == []
    assert face_evidence.read(out / "status-n1.json", "f2").nonconforming == []
    loop.close()
