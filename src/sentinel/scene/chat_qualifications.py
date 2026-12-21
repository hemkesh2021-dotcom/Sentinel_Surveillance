"""The chat qualification records this build carries (beta.2 fix16): data only.

One entry per measured run that the maintainer approved (``scene.chat_admission.ChatQualification``; the reading is
``benchmarks/runner/chat_qualify.py``, which prints the entry to add and never adds it). ``chat_admission.decide``
admits chat in a run only when a sound entry here covers that run exactly: this build, this model and llama.cpp
build, this device and system software, core monitoring with scene analysis and chat and no face recognition.

**This build carries none.** No run of it has been measured. Chat is therefore not admitted: ``--chat`` alone leaves
it unavailable, saying why, and only a guarded validation run (``--chat-validation``) may ask the model. The run of
21 December 2026 on the fix15 build (425 s, 25 of 25 accepted questions answered, peak pressure 3.910 GB) is a
comparison baseline, not an entry: it measured another build, was shorter than the reading asks, and no scene job
ended a running question in it, so the cancellation it would have to show was never exercised.

An entry is added by a commit that changes this file alone among the runtime's files (with its test and the
documents): this file is the one file of the package that ``chat_admission.code_identity`` leaves out, so the commit
that adds a record does not change the build the record names. An entry is never edited afterwards; a record that no
longer holds is marked WITHDRAWN and kept.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from .chat_admission import ChatQualification

CHAT_QUALIFICATIONS: Mapping[str, ChatQualification] = MappingProxyType({})
