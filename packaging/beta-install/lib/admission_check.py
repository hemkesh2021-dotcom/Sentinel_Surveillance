"""No camera, no credentials, no model: the admission decisions this package relies on, made by the runtime's own
functions on this device's real files. Prints fixed labels; exit 0 only when every line is as the package expects.
Nothing is admitted, changed or bypassed here: a refusal is reported and the launch stops.

usage: PYTHONPATH=src python -B admission_check.py LIVE_YAML IDENTITY_DIR --engine FILE
           --llama-server FILE --scene-model FILE --scene-mmproj FILE --weights-dir DIR [--device-artifacts FILE]
           [--features core[,face][,chat]] [--zone-overlay]
The five paths are this installation's own (the accepted launcher used the same files at their default places).
The detector engine is compared with the accepted build's own pin, as the detector does when it loads: the accepted
launcher left that to the run itself; here it is said before anything starts.

--features names what the launch starts (the default is everything, as before the option existed, and then every
line is what it was). Core monitoring is always decided: the stream profile, the notification channels and the
detector engine. Face recognition's and visual chat's decisions are made only when the launch starts them: a core
launch reads no face weights, no llama.cpp build, no scene model and no enrollment, and none of them can refuse it.
The stream profile must be the one the selection runs on: main_single only with face recognition (the runtime
refuses it otherwise), the substream for every other selection.

With --device-artifacts FILE (the opt-in route for experimental validation runs on the tester's own device): the
same decisions, made as the runtime makes them for a run on that record. The default admission's own answers are
printed beside them and are not changed by the record; the record is read by the runtime's own strict reader; the
files are compared with it by the runtime's own startup rule; and what is expected is different in one way only:
the engine, the llama.cpp build and the model files are this device's, as recorded. Face recognition and retention
must still be refused without their validation flag, and chat is never admitted on that route. It ends with
resource_validation=pending: a record identifies files, and no decision here is a measurement of this device.

Visual chat (beta.2 fix16, fix19): its decision is the runtime's own, for the launch as the launcher starts it: the
selection, the live view and the feature controls on, the zone diagnostic only with --zone-overlay, and face
recognition as a validation run with identity retention (the only way the launcher starts it). The lines say which
of the build's two setups the launch is (chat_setup=), whether a record of THAT setup admits it
(chat_decision=supported with chat_qualification=) or what differs (chat_difference=). Where the decision rests on
the owner's one extension of that record to this build (25 December 2026; scene.chat_admission.EXTENSION_RULE), the
line chat_extension= follows chat_qualification=, and the launcher then says "Supported by extension" and that this
build was not retested live. Nothing here loads a model:
the runtime confirms what it loaded when it starts, and takes an admission back that its loaded parts do not meet.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sentinel.config import STREAM_MAIN_SINGLE, STREAM_SUB, load_config
from sentinel.demo_runtime import FaceOptions, RunOptions, SceneOptions, chat_run_facts, device_engine_problem
from sentinel.demo_runtime import face_admission, scene_admission
from sentinel.device_artifacts import CHAT, CORE, FACE, FEATURES, RESOURCE_VALIDATION_PENDING, DeviceArtifactsError
from sentinel.device_artifacts import feature_problem
from sentinel.device_artifacts import load as load_device_artifacts
from sentinel.identity.retention import reported_numbers
from sentinel.identity.vault import Secret
from sentinel.inference.legacy_ultralytics import LEGACY_ENGINE_SHA256, file_sha256
from sentinel.memory_policy import CANDIDATE_POLICY
from sentinel.scene.chat import CHAT_ADMISSION
from sentinel.scene.chat_admission import NO_RECORD, ChatDecision, RunFacts, setup_of
from sentinel.scene.chat_admission import decide as decide_chat
from sentinel.scene.models import scene_model_set

SET = "lfm3-vl"
THRESHOLDS = {"match_threshold": 0.70, "margin": 0.05, "min_quality": 0.6, "confirmations": 2, "vote_ttl_s": 30.0}
# Track retention (--identity-retention; PROPOSED, experimental): the rule this launcher's run reports, as the code's own
# defaults give it. A changed value is refused here: this launcher was verified with these.
RETENTION = {"max_since_match_s": 300.0, "contradiction_votes": 10, "contradiction_span_s": 10.0,
             "min_face_width_fraction": 0.03, "conflict_votes": 2, "conflict_window_s": 30.0,
             "max_gap_s": 0.5, "overlap_iou": 0.3, "min_step_iou": 0.4}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("identity_dir", type=Path)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--llama-server", type=Path, required=True)
    parser.add_argument("--scene-model", type=Path, required=True)
    parser.add_argument("--scene-mmproj", type=Path, required=True)
    parser.add_argument("--weights-dir", type=Path, required=True)
    parser.add_argument("--device-artifacts", type=Path, default=None)
    parser.add_argument("--features", default=",".join(FEATURES))
    parser.add_argument("--zone-overlay", action="store_true")  # beta.2 fix19: the launch's zone diagnostic, if any
    args = parser.parse_args()
    named = args.features.replace(",", " ").split()
    if not named or any(name not in FEATURES for name in named):
        print(f"admission_check=failed:features (they are named: {', '.join(FEATURES)})")
        return 1
    features = tuple(feature for feature in FEATURES if feature == CORE or feature in named)
    face, chat = FACE in features, CHAT in features
    record = None
    if args.device_artifacts is not None:
        try:
            record = load_device_artifacts(args.device_artifacts)
        except DeviceArtifactsError as exc:
            print("device_artifacts=refused")
            print(f"device_artifacts_refusal: {exc.label}", file=sys.stderr)
            print("admission_check=failed:device_artifacts")
            return 1
    config = load_config(args.config)
    identity_dir = args.identity_dir
    failed: list[str] = []

    def line(name: str, value: object, ok: bool) -> None:
        print(f"{name}={value}")
        if not ok:
            failed.append(name)

    if features != FEATURES:  # said only for a selection that is not everything: the full profile's lines are unchanged
        print(f"profile={','.join(features)}")
    wanted_stream = STREAM_MAIN_SINGLE if face else STREAM_SUB
    line("stream_profile", config.capture.stream_profile, config.capture.stream_profile == wanted_stream)
    if config.capture.stream_profile != wanted_stream:
        print(f"stream_refusal: this selection runs on capture.stream_profile {wanted_stream}: "
              + ("face recognition reads the camera's main stream (main_single)" if face else
                 "main_single is for face recognition only, and the runtime refuses it without; core monitoring and "
                 "visual chat read the substream (sub, the default: leave the capture line out)"), file=sys.stderr)
    line("notification_channels", len(config.notifications.channels), not config.notifications.channels)
    if face:
        numbers = {key: getattr(config.identity, key) for key in THRESHOLDS}
        line("thresholds", "unchanged" if numbers == THRESHOLDS else "CHANGED", numbers == THRESHOLDS)

    try:
        pinned = file_sha256(args.engine) == LEGACY_ENGINE_SHA256
    except OSError:
        pinned = False
    chosen = scene_model_set(SET)
    options = SceneOptions(args.llama_server, args.scene_model, args.scene_mmproj, model_set=chosen.key)
    problem = scene_admission(config, options, policy=CANDIDATE_POLICY)[0] if chat else None
    if record is None:
        line("detector_engine", "the_pinned_engine" if pinned else "refused", pinned)
        if not pinned:
            print("detector_refusal: engine_hash_mismatch: the accepted build loads only the engine with SHA-256 "
                  f"{LEGACY_ENGINE_SHA256}; an engine built on this device is another file", file=sys.stderr)
        if chat:
            line("scene_admission", "admitted" if problem is None else "refused", problem is None)
            if problem is not None:
                print(f"scene_refusal: {problem}", file=sys.stderr)
    else:  # the default admission's own answers, as they are; then the run on the record, as the runtime decides it
        print(f"default_admission_detector_engine={'the_pinned_engine' if pinned else 'refused'}")
        if chat:
            print(f"default_admission_scene={'admitted' if problem is None else 'refused'}")
        print(f"device_artifacts_record_sha256={record.record_sha256}")
        # A record covers only the features it names, as the runtime decides at startup: asked of the record first.
        uncovered = [feature for feature in features if feature_problem(record, feature) is not None]
        if features != FEATURES or uncovered:
            line("device_artifacts_features", ",".join(record.features) if not uncovered else "refused", not uncovered)
        for feature in uncovered:
            print(f"device_artifacts_refusal: {feature_problem(record, feature)}", file=sys.stderr)
        problem = device_engine_problem(args.engine, record)
        # an optional feature on a record is an experimental validation run; the detector alone is core monitoring
        recorded_engine = "the_recorded_engine_validation_run_only" if face or chat else "the_recorded_engine"
        line("detector_engine", recorded_engine if problem is None else "refused", problem is None)
        if problem is not None:
            print(f"detector_refusal: {problem}", file=sys.stderr)
        if chat and CHAT not in uncovered:
            problem, _ = scene_admission(config, options, policy=CANDIDATE_POLICY, artifacts=record)
            line("scene_admission", "files_as_recorded_validation_run_only" if problem is None else "refused", problem is None)
            if problem is not None:
                print(f"scene_refusal: {problem}", file=sys.stderr)
        if FACE in uncovered:
            face = False  # refused above; its weights are not in the record and are not compared with it

    # Beta.2 fix16: chat's decision for this launch (only when it starts chat, and its scene files were not refused)
    decided = chat_decision(config, args, options, face=face, record=record) if chat else None
    launch = chat_launch_lines(launch_facts(config, args, options, face=face, record=record)) if chat else []
    if not face:
        return finish(failed, record, chat, decided, launch)
    weights = args.weights_dir
    secret = Secret("not-the-passphrase-no-gallery-is-opened")
    plain = face_admission(config, FaceOptions(identity_dir, secret, validation_run=False), policy=CANDIDATE_POLICY,
                           weights_dir=weights, artifacts=record)
    validated = face_admission(config, FaceOptions(identity_dir, secret, validation_run=True), policy=CANDIDATE_POLICY,
                               weights_dir=weights, artifacts=record)
    line("face_admission_without_validation_flag", "refused" if plain is not None else "ALLOWED", plain is not None)
    line("face_admission_validation_run", "allowed" if validated is None else "refused", validated is None)
    if validated is not None:
        print(f"face_refusal: {validated}", file=sys.stderr)

    retention = reported_numbers(config.identity.retention_policy(), config.identity.continuity_policy())
    line("identity_retention_rule", "proposed_defaults" if retention == RETENTION else "CHANGED", retention == RETENTION)
    plain_retention = face_admission(config, FaceOptions(identity_dir, secret, validation_run=False, retention=True),
                                     policy=CANDIDATE_POLICY, weights_dir=weights, artifacts=record)
    line("identity_retention_without_validation_flag", "refused" if plain_retention is not None else "ALLOWED",
         plain_retention is not None)
    labels = len(config.identity.display_labels)
    line("display_labels", labels, labels == 0)  # nobody is named in chat's answers: "an enrolled person"
    return finish(failed, record, chat, decided, launch)


def chat_decision(config: object, args: argparse.Namespace, scene: SceneOptions, *, face: bool,
                  record: object) -> ChatDecision:
    """Beta.2 fix16: chat's one decision for the launch this check is made for, by the runtime's own function over
    what that launch is (demo_runtime.chat_run_facts: the selection, the stream, the scene profile and model set, the
    device as it reports itself, this build's own files). Nothing the launcher or its operator says takes part.

    Beta.2 fix19: the launch exactly as start.sh starts it, so that this check and the run state the same facts:
    the live view and the feature controls on, no snapshots, the zone diagnostic only when the launch has it, and
    face recognition as the validation run with identity retention that every packaged face launch is."""
    return decide_chat(launch_facts(config, args, scene, face=face, record=record))


def launch_facts(config: object, args: argparse.Namespace, scene: SceneOptions, *, face: bool,
                 record: object) -> RunFacts:
    """What the launch is, exactly as start.sh starts it (see ``chat_decision``)."""
    run = RunOptions(Path("."), args.engine, scene=scene, chat=True, device_artifacts=record,  # type: ignore[arg-type]
                     live_preview=True, feature_controls=True, zone_overlay=bool(args.zone_overlay),
                     face=(FaceOptions(args.identity_dir, Secret("not-the-passphrase-no-gallery-is-opened"),
                                       validation_run=True, retention=True) if face else None))
    return chat_run_facts(config, run)  # type: ignore[arg-type]


def chat_launch_lines(facts: RunFacts) -> list[str]:
    """Beta.2 fix19: which setup the launch IS, by the runtime's own rule (scene.chat_admission.setup_of), whatever
    the registry holds: ``chat_launch_setup=<setup>`` only when it is that setup exactly, else
    ``chat_launch_not_a_setup=<the first difference>``; and the names (never the values) of the configuration
    values that are not the measured ones. The launcher makes a chat qualification run only of a launch that is its
    setup exactly."""
    setup, why = setup_of(facts)
    lines = ([f"chat_launch_setup={setup.key}"] if setup is not None and why is None
             else [f"chat_launch_not_a_setup={why}"])
    if facts.settings:
        lines.append("chat_settings=" + ",".join(facts.settings))
    return lines


def finish(failed: list[str], record: object, chat: bool, decision: ChatDecision | None = None,
           launch: tuple[str, ...] | list[str] = ()) -> int:
    """Chat's own decision when the launch starts it, then the verdict.

    Beta.2 fix16: the three lines are the decision's own (``decision``; a build that carries no chat qualification
    record decides what every build before it decided, and its three decision lines are what they were). Either
    outcome is as expected: not admitted with a validation run allowed, or admitted by a record with no validation run needed. A
    build that carries a record also says which decision it is, by which record, or the first difference; the
    launcher starts chat without the validation flag only on ``chat_decision=supported``.

    Beta.2 fix19: and for which of the two setups (``chat_setup=``: the setup whose features and stream the launch
    selects; whether its approval is pending, or what differs, the launcher says from ``chat_difference=`` and the
    launch lines below). The launcher takes ``supported`` only for the setup its own configuration
    selects, so a record of the other setup can support nothing through it. For every launch that starts chat,
    whatever the registry holds, the lines ``main`` passes as ``launch`` follow: which setup the launch is, exactly
    (``chat_launch_lines``). No earlier build printed those."""
    if chat:
        admission = CHAT_ADMISSION if decision is None else decision.admission
        print(f"chat_admitted={admission.admitted}")
        print(f"chat_validation_run_allowed={admission.validation_allowed}")
        refused = admission.admitted is False and admission.validation_allowed is True
        by_record = (admission.admitted is True and admission.validation_allowed is False
                     and decision is not None and decision.supported)
        if not (refused or by_record):  # anything else is no decision this package knows how to launch
            failed.append("chat_admitted")
        print(f"chat_reason={admission.reason}")
        if decision is not None and decision.difference != NO_RECORD:  # only a build that carries a record
            print(f"chat_decision={decision.state}")
            if decision.profile is not None:
                print(f"chat_setup={decision.profile}")
            if decision.qualification_id is not None:
                print(f"chat_qualification={decision.qualification_id}")
            if decision.extension is not None:  # by the owner's extension of that record: said, never implied
                print(f"chat_extension={decision.extension}")
            if decision.difference is not None:
                print(f"chat_difference={decision.difference}")
        for line in launch:  # which setup the launch is, exactly (chat_launch_lines)
            print(line)
    if failed:
        print("admission_check=failed:" + ",".join(failed))
        return 1
    if record is not None:
        print(f"resource_validation={RESOURCE_VALIDATION_PENDING}")
        print("admission_check=as_expected_for_device_artifacts")
        return 0
    print("admission_check=as_expected")
    return 0


if __name__ == "__main__":
    sys.exit(main())
