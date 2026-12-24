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
does not claim that a cued long question was interrupted. Both setups of this build are pending until a run of
each, on this build, has been read twice, audited and approved.

An entry is added by a commit that changes this file alone among the runtime's files (with its test and the
documents): this file is the one file of the package that ``chat_admission.code_identity`` leaves out, so the commit
that adds a record does not change the build the record names. An entry is never edited afterwards; a record that no
longer holds is marked WITHDRAWN and kept.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from .chat_admission import ChatQualification, PlatformFacts, QualificationStatus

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
})
