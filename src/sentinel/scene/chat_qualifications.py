"""The chat qualification records this build carries (beta.2 fix16, fix19): data only.

One entry per measured run that the maintainer approved (``scene.chat_admission.ChatQualification``; the reading is
``benchmarks/runner/chat_qualify.py``, which prints the entry to propose, as PENDING, and never adds it).
``chat_admission.decide`` admits chat in a run only when a sound entry here covers that run exactly, and only an
entry of the run's own setup is looked at (``chat_admission.CHAT_PROFILES``):

- setup A, ``sub_core_chat`` (criteria ``chat-core-v2``): one 640 x 480 substream, core monitoring with scene
  analysis and chat, face recognition off;
- setup B, ``main_face_chat`` (criteria ``chat-face-v1``): one main stream, core monitoring with face recognition,
  scene analysis and chat, on the head-window pipeline with track-once identity retention and one enrollment. Its
  entry covers chat alone; face recognition and identity retention stay experimental.

An entry covers this build only: it names the build's identity (``chat_admission.code_identity``), and a change to
any file of the runtime or its page makes the build another one. An entry that names another build, or the earlier
criteria, is HISTORY: it is kept exactly as it was written, it is listed as history, and it admits nothing and is
never said to qualify this build.

Check 23 (``chatqual-obs-20261223t153101z``) is such an entry in this build. It measured what is now setup A, on
the build before the two setups existed (identity ``3cfc98a4...``, package 558ccc5) and under the earlier criteria
(``chat-core-v1``). Its recorded approval accepts a real, unscripted doorway interruption, for that build only; it
does not claim that a cued long question was interrupted. The 24 December trial covered setup B chat on the earlier runtime at 7c0fa5c.
The dashboard has since changed. Both records name other builds than this one, and neither approves this build by
itself. Recognition and retention remain experimental.

``CHAT_EXTENSIONS`` holds the owner's one extension of a record to a later build
(``chat_admission.ChatExtension``; the rule it must meet is ``chat_admission.EXTENSION_RULE``, in a file of the
runtime). On 25 December 2026 the owner extended the 24 December approval of setup B's chat, once, to one build:
the entry names that build's identity and every file of the runtime that differs between the measured build and
it, each with its SHA-256 before and after (the dashboard's two files, the status page and the command line as
they word the extension, and the module that holds the rule). It is not a record of a run. The extended build was
not retested live, every figure of the 24 December entry is of the build that entry names, and that entry is not
edited. The extension holds for no other build: ``chat_admission.extension_problem`` compares each checksum with
the files a build runs from, and a build that differs in any other file, or further in a listed one, is told that
its approval is pending.

An entry is added by a commit that changes this file alone among the runtime's files (with its test and the
documents): this file is the one file of the package that ``chat_admission.code_identity`` leaves out, so the commit
that adds a record does not change the build the record names. An entry is never edited afterwards; a record that no
longer holds is marked WITHDRAWN and kept.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from .chat_admission import ChatExtension, ChatQualification, ExtensionStatus, PlatformFacts, QualificationStatus

CHAT_QUALIFICATIONS: Mapping[str, ChatQualification] = MappingProxyType({
    "chatqual-obs-20261223t153101z": ChatQualification(
        qualification_id="chatqual-obs-20261223t153101z",
        status=QualificationStatus.QUALIFIED,
        code_identity="3cfc98a43fc201b503139434d8105944206733df29f43418474becb01b12e65f",
        tested_commit="558ccc5f1c75a3de6da3c10295a7d3c6d2528184",
        profile_id="step4cand-lfm3cap-20261028T174508Z",
        model_set="lfm3-vl",
        llm_sha256="621c455376cb96a20891697deb9975c6fb47dd5ea98ed3ad1f3b7e8f24f0b1e6",
        mmproj_sha256="c5c5b58d544a18da919172d2d0368090ea1a4a351b6feb7f8a326a264a5918ab",
        llama_commit="19cce6919992fdffd92e0ac152caaf1e2b8f254e",
        platform=PlatformFacts('NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super', '36.4.7', '5.15.148-tegra'),
        criteria_passed=True,  # the reading's own verdict: every item PASS
        run_dir="obs-20261223T153101Z",
        boot_id="799221d7-ed0e-4519-9025-0a1bf00c8ca9",
        evidence_sha256=(("chat-qualification.json", "1b1dfcde99bac2765f6df916e2dfbe7893f0c9a02a342f62a5a0ad5494e7438e"), ("SHA256SUMS", "f03992ef3b3758d46495b384c7a0665440a53706f27db1b7907e7b3e69ca8cf0")),
        chat_delay_max_ms=1035.3,
        chat_grace_ms=1500,
        deliveries_attempted=0,
        detector_failures=0,
        duration_s=1800.0,
        gate_samples=1723,
        gate_unreadable=0,
        guard_status='duration_stop',
        peak_bytes=4018229248,
        processed_fps_min=14.94,
        questions_answered=233,
        questions_cancelled_for_incident=1,
        questions_cancelled_for_scene=1,
        scene_deadline_missed=0,
        scene_enrichment_skipped=0,
        signals_lost=0,
        steady_max_bytes=4018229248,
        decision="Check 23, 2026-12-23. Maintainer approved the uncued incident interruption for beta.2.",
        note=("The three cued questions finished normally. An uncued return interrupted a short question. "
              "The maintainer accepted this deviation and the earlier merged entry without another trial. "
              "The automated reading and Fix18 audit both passed. See the beta.2 release notes."),
    ),
    "chatqual-obs-20261224t151503z": ChatQualification(
        qualification_id="chatqual-obs-20261224t151503z",
        status=QualificationStatus.QUALIFIED,
        profile="main_face_chat",  # setup B
        features=('core', 'face', 'scene', 'chat'),
        stream_profile="main_single",
        options=('feature_controls', 'live_preview'),
        criteria_id="chat-face-v1",
        code_identity="10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e",
        tested_commit="7c0fa5cc75020b6b2f54d5214bd04d8d9ae3dbcc",  # the launcher's record of the tested package
        profile_id="step4cand-lfm3cap-20261028T174508Z",
        model_set="lfm3-vl",
        llm_sha256="621c455376cb96a20891697deb9975c6fb47dd5ea98ed3ad1f3b7e8f24f0b1e6",
        mmproj_sha256="c5c5b58d544a18da919172d2d0368090ea1a4a351b6feb7f8a326a264a5918ab",
        llama_commit="19cce6919992fdffd92e0ac152caaf1e2b8f254e",
        engine_sha256="08370639f961d2c67148c19562718ef80527c7085e88d2d923176180f1b98637",
        face_admission_id="step4cand-demo-20261007T090339Z",
        face_model_sha256="3f76b5117a9ca574d536af8199e6720089eb4ad3dc7e93534496d88265de864f",
        face_detector_sha256="8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
        platform=PlatformFacts('NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super', '36.4.7', '5.15.148-tegra'),
        stream_size=(2304, 1296),
        criteria_passed=True,  # the reading's own verdict: every item PASS
        run_dir="obs-20261224T151503Z",
        boot_id="5f36a725-6bd3-4cc5-99c0-eac8a3533d64",
        evidence_sha256=(("chat-qualification.json", "13d5003423166041c114a95a5b99ccd761adcd310f3b3ea238894f48ce95dcdf"), ("chat-qualification-second-reading.json", "13d5003423166041c114a95a5b99ccd761adcd310f3b3ea238894f48ce95dcdf"), ("SHA256SUMS", "279baf7719fe31688cac3c31b3fb65079055061e20711094b02882bffd52bf74"), ("chat-qualification-audit.json", "14a6b52ffd6dfea4c865d6dc0a77ef015af027a7a8ac80605f12ac54bf99eef9")),
        chat_delay_max_ms=1501.5,
        chat_grace_ms=1500,
        deliveries_attempted=0,
        detector_failures=0,
        duration_s=1800.0,
        face_enrolled=1,
        feature_changes=0,
        gate_samples=1735,
        gate_unreadable=0,
        guard_pressure_stop_bytes=4800000000,
        guard_status='duration_stop',
        load_every_s=6,
        load_span_s=1501.105,
        peak_bytes=4547338240,
        processed_fps_min=19.61,
        questions_answered=201,
        questions_cancelled_for_incident=2,
        questions_cancelled_for_scene=3,
        scene_deadline_missed=0,
        scene_enrichment_skipped=0,
        signals_lost=0,
        steady_max_bytes=4547338240,
        swap_rule='strict',
        workloads_running_captures=4,
        captures=(('steady', 120.0, 19.93), ('c10', 600.0, 19.89), ('c20', 1200.0, 19.76), ('end', 1790.0, 19.61)),
        decision="2026-12-24. Maintainer approved setup B chat only, accepting the documented cue timing deviations.",
        note=("Three cued long requests completed normally. The first delayed walk coincided with a later long "
              "request. An uncued crossing interrupted a short request. Both additional crossings were confirmed. "
              "Two case interruptions, five stored reports. The result does not establish repeatable cue timing, "
              "recognition accuracy or chat support without recognition."),
        limitations=("advisory answers about one frame: their accuracy is not established by this record; chat's response to memory pressure (no new question, a running one cancelled, re-admission) is shown with scripted readings and never by pressing the device; it covers setup B exactly: chat beside core monitoring, scene analysis and face recognition on one camera main stream, with the head-window face pipeline, track-once identity retention and one enrollment, this model, this llama.cpp build, this device and this build of Sentinel, and nothing else; it approves chat only: face recognition and identity retention stay experimental, and nothing in it is evidence of recognition accuracy, false matches, crossings, occlusion, lost or reused tracks or revocation",),
    ),
})

CHAT_EXTENSIONS: Mapping[str, ChatExtension] = MappingProxyType({
    "chatext-obs-20261224t151503z-20261225": ChatExtension(
        extension_id="chatext-obs-20261224t151503z-20261225",
        status=ExtensionStatus.APPROVED,
        source="chatqual-obs-20261224t151503z",
        profile="main_face_chat",
        measured_identity="10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e",
        extended_identity="9c34b3f0bc073218a4f780a80a9f9e0971a5f3e3d9c90ea89ef5335625d9ecda",
        extended_commit="891707a9ba3c6a2cb90aa47e1aeb73e60ad040bc",
        files=(
            ("cli.py", "dc676f84f715803a9a98518eb1a8b3e4fd28f8b6d5a777cffd3d33310a1a94e2",
             "9f1a3ccd5a61a132af56790626a1bbaba34ef15a282c7b79b81e346af8ef4f37"),
            ("scene/chat_admission.py", "f3d3284bfb6d7cca096bf3563fc5e7894096a70f84e8edf2808d2aadac7d19a0",
             "f497e5c26d121af641afa4f7bcc918b700fe2f4dc15f47f9395ae555176fc55f"),
            ("status_page.py", "810d182856d83e9d18410de09272cd92e87eb1d8a22f30bdced5498b6156c1a4",
             "53a5c624858e0057d4a83e152f13921c141c1bd3d572fa8629dcea54c6a36f2c"),
            ("web/dashboard.css", "c7f1b845d590312062916df40c20813f1a0a87404f2bada06d64bf0c2c1ff137",
             "7bc58fafbcdf90525648f9b528004d6d868ff71f920b7fd750dad0cf0a9d0b52"),
            ("web/dashboard.js", "16abaf617c043f6b53d635a3c10de22e08760f5480c5773b781e6913a6103a75",
             "e273d57b3bff90a5e35720799ae4d9eac91484e657181a92b73dae7bfa7be634"),
        ),
        approved_on="2026-12-25",
        decision=("2026-12-25. The owner answered: Yes, extend the existing Setup B approval for these verified "
                  "changes only. One extension, to this build alone."),
        not_retested=("Nothing was measured on this build: no walk, no camera, no model session and no live trial "
                      "used it. Every figure of the record of 24 December is of the build that record names. The "
                      "changed files were checked by automated tests with synthetic stand-ins only."),
    ),
})
