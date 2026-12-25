"""The two chat setups, assembled by the runtime's own ``assemble`` on recording devices (beta.2 fix19).

``world(tmp_path, accepted_scene, setup)`` gives a SYNTHETIC world for setup A or setup B: an accepted scene profile
for the LFM3-VL-2B model set with its (empty) model files, a scene server that reports 25/25 layers on the GPU, and
for setup B a face adapter on the main stream with a face admission for synthetic weight files, a head-window face
backend and a gallery of one enrollment. ``covering`` is a SYNTHETIC sound record of that setup for THIS checkout's
build and that world; ``run`` assembles one run and returns it with its status. Nothing here is a measurement, and
no record made here enters the build's registry.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from chat_approvals import PLATFORM, record_a, record_b
from face_runs import COMPAT, GALLERY

from sentinel.adapters import FACE_ADAPTER_ID, FaceAdmission, FaceAdmissionStatus
from sentinel.config import parse_config
from sentinel.demo_runtime import Devices, FaceOptions, RunOptions, SceneOptions, assemble, file_facts
from sentinel.identity.legacy_deepface import FaceRun
from sentinel.identity.vault import Secret
from sentinel.incidents.snapshots import SnapshotPolicy
from sentinel.media.clock import FakeClock
from sentinel.memory_policy import RELEASE_FILE_ROLES
from sentinel.scene import chat_admission as ca
from sentinel.scene.llama_server import PROFILED_FLAGS, PROMPT_CACHE_FLAGS
from sentinel.scene.models import SCENE_MODEL_SETS

LFM3 = SCENE_MODEL_SETS["lfm3-vl"]
PLAIN = "ask about the picture the camera is showing now"
SCENE_REPORT = ('{"persons_visible": 0, "fire_or_smoke": false, "threat": "low", "observations": ["an empty room"], '
                '"uncertainty": "low", "summary": "An empty room."}')  # SYNTHETIC: what a started run's scene lane gets
SCENE_PROFILE = "synthetic-lfm3-cache-off"
# ``records=BUILD_REGISTRY``: the run decides as ``sentinel run`` does, from the build's own registry (which a test
# has replaced with stand-ins), and not from records handed to ``assemble``
BUILD_REGISTRY: Any = object()


def frame_read(runtime: Any, size: tuple[int, int], *, detector_problem: str | None = None) -> None:
    """What the runtime notes of a frame it read and gave to the detector (its own ``_on_frame``), written here for
    the worlds in which no frame flows: the decoded picture's size, and whether the detector answered for it.
    (Two tests let real frames flow instead and write none of this: the ones that start their run.)"""
    runtime._picture_size = tuple(size)
    runtime._detector_answered = detector_problem is None
    runtime._last_frame_problem = detector_problem


class World:
    """One setup's synthetic world. ``layers``, ``detector_fails``, ``face_fails`` and ``gallery`` may be changed
    before a run to make what loads differ from what was asked for; ``track_fails`` makes the detector fail on
    every frame of a started run; ``fingerprint`` (not None) makes the gallery one that the run follows, with the
    runtime's own follower."""

    def __init__(self, tmp_path: Path, accepted_scene: Any, setup: ca.ChatProfile) -> None:
        self.tmp, self.setup = tmp_path, setup
        scene = accepted_scene(profile_id=SCENE_PROFILE, llama_flags=PROFILED_FLAGS + PROMPT_CACHE_FLAGS
                               + LFM3.server_flags, scene_request_sha256=LFM3.scene_request_sha256)
        self.scene = scene
        self.scene_options = SceneOptions(scene.binary, scene.model, scene.mmproj, model_set="lfm3-vl")
        self.profiles = dict(scene.profiles)
        self.face_admissions: dict[str, FaceAdmission] = {}
        self.adapters = [{**scene.manifest, "model_revision": LFM3.model_revision}]
        self.layers, self.vision_on_gpu = "25/25", True
        self.detector_fails = self.face_fails = self.track_fails = False
        self.gallery = GALLERY  # one enrollment (tests/support/face_runs.py)
        self.fingerprint: str | None = None  # what the gallery on disk looks like; None: a store nothing follows
        self.calls: list[tuple[str, ...]] = []
        self.made: list[Any] = []
        self.started: list[Any] = []
        build = record_a
        values: dict[str, Any] = dict(profile_id=SCENE_PROFILE, llm_sha256=scene.profile.llm.sha256,
                                      mmproj_sha256=scene.profile.mmproj.sha256,
                                      engine_sha256=scene.profile.engine_sha256, code_identity=ca.code_identity())
        if setup.face is not None:
            build = record_b
            weights = tmp_path / "weights"
            weights.mkdir(exist_ok=True)
            facts = {}
            for name in RELEASE_FILE_ROLES["face"]:
                (weights / name).write_bytes(name.encode())
                facts[name] = dataclasses.replace(file_facts(weights / name),
                                                  sha256=hashlib.sha256(name.encode()).hexdigest())
            self.weights = weights
            # the face adapter names the profile the setup pins; here a synthetic accepted one under that name
            self.profiles[setup.face.admission_id] = dataclasses.replace(scene.profile,
                                                                         profile_id=setup.face.admission_id)
            admission = FaceAdmission(profile_id=setup.face.admission_id, status=FaceAdmissionStatus.PENDING_VALIDATION,
                                      face_hz=1.0, model_weights=facts["facenet512_weights.h5"],
                                      detector_weights=facts["face_detection_yunet_2023mar.onnx"],
                                      deepface_version="0.0.99")
            self.face_admissions = {admission.profile_id: admission}
            self.adapters.append({
                "adapter_id": FACE_ADAPTER_ID, "contract_version": 1, "implementation_revision": "1", "enabled": True,
                "input_kinds": ["frame"], "output_kinds": ["face.observation"], "model_revision": "facenet512-yunet",
                "resource_profile_id": admission.profile_id, "timeout_ms": 3000})
            values.update(face_model_sha256=admission.model_weights.sha256,
                          face_detector_sha256=admission.detector_weights.sha256)
        self.covering = build(**values)
        self.rid = self.covering.qualification_id
        assert ca.record_problem(self.covering, self.profiles, self.face_admissions) is None

    def record(self, **changes: Any) -> ca.ChatQualification:
        return dataclasses.replace(self.covering, **changes)

    def config(self, **sections: Any) -> Any:
        capture = {"capture": {"stream_profile": "main_single"}} if self.setup.face is not None else {}
        return parse_config({"config_version": 1, "camera": {"id": "cam-1"}, "adapters": self.adapters,
                             **capture, **sections})

    def devices(self, source: Any = None) -> Devices:
        """``source``: a VideoSource for the real capture worker (a run that is started and reads frames)."""
        world = self

        class Backend:
            def load(self) -> None:
                world.calls.append(("detector_load",))
                if world.detector_fails:
                    from sentinel.tracking.tracker import TrackerError

                    raise TrackerError("engine_hash_mismatch")

            def track(self, image: object) -> list:
                if world.track_fails:
                    raise RuntimeError("the detector failed on this frame (synthetic)")
                return []

            def reset(self) -> None:
                pass

        status = SimpleNamespace(state=SimpleNamespace(value="ready"), problem=None, layers=self.layers,
                                 vision_on_gpu=self.vision_on_gpu)

        def scene_server(options: Any, port: int) -> Any:
            world.calls.append(("scene_server", options.model_set))
            return SimpleNamespace(start=lambda timeout: status, status=lambda: status, stop=lambda grace: True)

        def chat_request(port: int, timeout: float, chosen: Any) -> Any:
            world.calls.append(("chat_request", chosen.request_model))
            return lambda *args, **kwargs: ("A chair stands by the window.", False)

        def face_load() -> None:
            world.calls.append(("face_load",))
            if world.face_fails:
                from sentinel.identity.legacy_deepface import FaceBackendError

                raise FaceBackendError("weights_hash_mismatch")

        face = {}
        if self.setup.face is not None:
            backend = SimpleNamespace(
                weight_files={name: self.weights / name for name in RELEASE_FILE_ROLES["face"]}, load=face_load,
                compatibility=lambda: COMPAT, faces=lambda *a: FaceRun((), 0, 0),
                select_window_detection=lambda: world.calls.append(("window_detection",)),
                window_faces=lambda *a: FaceRun((), 0, 0))
            # with a fingerprint the store is one the runtime follows (its own GalleryFollower, unchanged)
            followed = {} if self.fingerprint is None else {"fingerprint": lambda: world.fingerprint}
            face = {"face_backend": lambda weights_dir: backend,
                    "identity_store": lambda directory: SimpleNamespace(exists=lambda: world.gallery is not None,
                                                                        load=lambda secret: world.gallery,
                                                                        **followed)}
        def scene_request(port: int, timeout: float, chosen: Any) -> Any:
            from sentinel.jobs import WorkerOutcome

            return lambda job, image: WorkerOutcome.completed(job.job_id, SCENE_REPORT)

        return Devices(capture_source=lambda config: object() if source is None else source,
                       tracker_backend=lambda engine: Backend(),
                       scene_server=scene_server, scene_request=scene_request,
                       chat_request=chat_request,
                       meminfo=lambda: {"MemFree": 7_000_000_000, "MemAvailable": 7_000_000_000},
                       notifiers=lambda config: ({}, {}), **face)

    def options(self, name: str, *, validation: bool = False, face: dict[str, Any] | None = None,
                **changes: Any) -> RunOptions:
        """The run as the package's launcher starts this setup: the live view and the feature controls on, and in
        setup B face recognition as a validation run with identity retention."""
        values: dict[str, Any] = dict(scene=self.scene_options, chat=True, chat_validation=validation,
                                      live_preview=True, feature_controls=True)
        if self.setup.face is not None:
            values["face"] = FaceOptions(self.tmp / "identity", Secret("a long synthetic passphrase"),
                                         **{"validation_run": True, "retention": True, **(face or {})})
        if changes.pop("snapshots", False):
            values["snapshots"] = SnapshotPolicy()
        values.update(changes)
        return RunOptions(self.tmp / name, self.tmp / "x.engine", **values)

    def run(self, name: str, *, records: dict | None = None, platform: ca.PlatformFacts = PLATFORM,
            config: Any = None, seen: bool = True, **options: Any) -> Any:
        """Assemble one run: (the assembly, what its devices were asked for, its status). ``seen``: the camera's
        first picture has been read, of the size the setup's record measured (no frame flows in these worlds; the
        runtime notes a picture's size in its own ``_on_frame``). ``seen=False``: the run as it is before any
        picture, when an approved setup is not yet shown to be in effect."""
        self.calls = []
        assembly = assemble(self.config() if config is None else config, self.options(name, **options),
                            self.devices(), FakeClock(), profiles=self.profiles, face_admissions=self.face_admissions,
                            chat_qualifications=(None if records is BUILD_REGISTRY else {} if records is None
                                                 else records), chat_platform=platform)
        self.made.append(assembly)
        face = assembly.runtime._face
        if face is not None:  # as the runtime's own start does: the status then says the worker is running
            face.worker.start()
        if seen and assembly.runtime._chat_approval is not None:
            frame_read(assembly.runtime, self.covering.stream_size)
        assembly.runtime._chat_effect_live = True  # as start() sets it: the live check of the approved setup begins
        assembly.runtime._refresh_status(force=True)
        return assembly, list(self.calls), assembly.runtime.snapshot()

    def assembled(self, name: str, *, records: dict | None = None, source: Any, clock: Any,
                  platform: ca.PlatformFacts = PLATFORM, **options: Any) -> Any:
        """One run assembled, and nothing of what the code under test writes is written here. For a test that
        starts the run itself (``runtime.start()``) and lets the real capture worker read ``source``. One thing of
        the test host is replaced: the memory reading chat's pressure gate samples once the run is started (never
        this machine's own /proc/meminfo: a loaded device, or a host without that file, would close the gate)."""
        assembly = assemble(self.config(), self.options(name, **options), self.devices(source), clock,
                            profiles=self.profiles, face_admissions=self.face_admissions,
                            chat_qualifications={} if records is None else records, chat_platform=platform)
        assembly.runtime._pressure = lambda: 3_000_000_000
        self.started.append(assembly)
        return assembly

    def close(self) -> None:
        for assembly in self.started:  # a test that started one stops it itself; its store is closed here if not
            try:
                assembly.database.close()
            except Exception:  # noqa: BLE001 - already closed by the test's own stop
                pass
        for assembly in self.made:
            if assembly.runtime._face is not None:
                assembly.runtime._face.worker.stop(2.0)
            assembly.database.close()


def world(tmp_path: Path, accepted_scene: Any, setup: ca.ChatProfile) -> World:
    return World(tmp_path, accepted_scene, setup)
