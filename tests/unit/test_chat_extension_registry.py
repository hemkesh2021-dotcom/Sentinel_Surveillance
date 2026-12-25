"""Beta.2, the owner's decision of 25 December 2026: the ONE extension this build's registry holds, as decided.

test_chat_extension.py shows the rule with synthetic entries. This file reads the build's own registry and files:

- the registry's two records are, as text, byte for byte what they were before the extension was recorded;
- the entry is exactly the rule's: the record of 24 December, setup B, the measured build, this very build's
  identity, and the five changed files with both checksums, each equal to the file on disk;
- so this build's own decision for the measured setup on the measured device and model is "supported", by that
  extension and stated as such; setup A, every other device or model and every other build are as pending as before;
- the package built from this checkout says the same in VERSION, and its launcher's own check prints the
  extension beside the record.

A later commit that changes any file of the runtime makes this build another build: the extension then holds for
nothing, the statement says pending again, and these tests say so by failing until they are brought up to date.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from chat_approvals import PLATFORM, facts_a, facts_b  # noqa: E402

import sentinel  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.chat_qualifications import CHAT_EXTENSIONS, CHAT_QUALIFICATIONS  # noqa: E402

SOURCE = "chatqual-obs-20261224t151503z"
CHECK23 = "chatqual-obs-20261223t153101z"
EID = "chatext-obs-20261224t151503z-20261225"
MEASURED = "10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e"
# the registry's two records as text (from the mapping's first line to the line before the extensions), as they
# were at f019c281, before anything of the extension existed
RECORDS_SHA256, RECORDS_BYTES = "e45ff5b5e42647ed862523908daf118a023d9b0011f194ef94540d948abb1ff2", 6435


def test_the_two_records_are_byte_for_byte_what_they_were_before_the_extension() -> None:
    text = (Path(sentinel.__file__).resolve().parent / ca.REGISTRY_FILE).read_text(encoding="utf-8")
    records = text[text.index("CHAT_QUALIFICATIONS: Mapping[str, ChatQualification] = MappingProxyType({"):
                   text.index("CHAT_EXTENSIONS: Mapping")]
    assert (hashlib.sha256(records.encode()).hexdigest(), len(records.encode())) == (RECORDS_SHA256, RECORDS_BYTES)
    assert list(CHAT_QUALIFICATIONS) == [CHECK23, SOURCE]
    record = CHAT_QUALIFICATIONS[SOURCE]
    assert (record.code_identity, record.tested_commit, record.status) == (
        MEASURED, "7c0fa5cc75020b6b2f54d5214bd04d8d9ae3dbcc", ca.QualificationStatus.QUALIFIED)
    assert (record.questions_answered, record.questions_cancelled_for_incident, record.duration_s) == (201, 2, 1800.0)
    assert ca.record_problem(record) is None


def test_the_registry_holds_the_owner_s_one_extension_exactly_as_decided() -> None:
    assert list(CHAT_EXTENSIONS) == [EID] and ca.registry_extensions() is CHAT_EXTENSIONS
    entry = CHAT_EXTENSIONS[EID]
    rule, files = ca.EXTENSION_RULE, ca.runtime_files()
    actual = dict(files)
    assert (entry.extension_id, entry.status, entry.source, entry.profile, entry.measured_identity,
            entry.approved_on) == (EID, ca.ExtensionStatus.APPROVED, SOURCE, "main_face_chat", MEASURED, "2026-12-25")
    assert entry.extended_identity == ca.code_identity() == ca.identity_of(files) != MEASURED
    assert ca.HEX40.fullmatch(entry.extended_commit)
    # the five changed files: each with the checksum the measured build had and the one this build has on disk
    measured = {**{path: before for path, before, _ in rule.fixed}, **dict(rule.own)}
    assert entry.files == tuple((path, measured[path], actual[path]) for path in rule.paths)
    assert [path for path, _, _ in entry.files] == ["cli.py", "scene/chat_admission.py", "status_page.py",
                                                    "web/dashboard.css", "web/dashboard.js"]
    assert {(path, before, after) for path, before, after in entry.files} >= set(rule.fixed)
    # with only those five earlier checksums put back, this build's files give the measured build's identity
    earlier = {path: before for path, before, _ in entry.files}
    assert ca.identity_of(tuple((path, earlier.get(path, digest)) for path, digest in files)) == MEASURED
    assert ca.extension_problem(entry, CHAT_QUALIFICATIONS[SOURCE], ca.code_identity(), files) is None
    # the decision is the owner's, by its day, and what it did not measure is said
    assert entry.decision.startswith("2026-12-25. The owner answered: Yes, extend the existing Setup B approval for "
                                     "these verified changes only.")
    assert entry.not_retested.startswith("Nothing was measured on this build: no walk, no camera, no model session "
                                         "and no live trial used it.")
    assert "Every figure of the record of 24 December is of the build that record names." in entry.not_retested


def test_this_build_s_own_decision_is_setup_b_by_extension_and_nothing_more() -> None:
    here = ca.code_identity()
    b = ca.decide(facts_b(code_identity=here))  # the build's own registry and its own files, as sentinel run reads them
    assert b.supported and (b.qualification_id, b.extension, b.profile, b.frame) == (
        SOURCE, EID, "main_face_chat", (2304, 1296))
    assert b.summary() == {"state": "supported", "criteria": "chat-face-v1", "profile": "main_face_chat",
                           "qualification": SOURCE, "extension": EID}
    assert "this build was not retested live" in b.admission.reason and "covers this build" not in b.admission.reason
    # setup A is pending, as before; so is setup B on another device, system software or model, and without the entry
    a = ca.decide(facts_a(code_identity=here))
    assert not a.supported and a.difference == "no_record_for_setup" and a.extension is None
    for change in (dict(platform=ca.PlatformFacts("NVIDIA Jetson Orin Nano Developer Kit", "36.4.7", "5.15.148-tegra")),
                   dict(platform=ca.PlatformFacts(PLATFORM.device_model, "36.4.4", PLATFORM.kernel)),
                   dict(model_set="lfm2-vl"), dict(profile_id="another-profile")):
        other = ca.decide(facts_b(code_identity=here, **change))
        assert not other.supported and other.difference == "build" and other.extension is None, change
    alone = ca.decide(facts_b(code_identity=here), extensions={})
    assert not alone.supported and alone.difference == "build"
    # any other build is another build: the measured one is approved the ordinary way, and no third build at all
    measured = ca.decide(facts_b(code_identity=MEASURED))
    assert measured.supported and measured.extension is None and measured.qualification_id == SOURCE
    third = ca.decide(facts_b(code_identity="ab" * 32))
    assert not third.supported and third.difference == "build" and third.extension is None
    statement = ca.support_statement()
    current, history = statement.split("Kept as history")
    assert f"setup A ({ca.SETUP_A.says}) is pending: no record of this build approves it" in current
    assert f"is supported for chat by the owner-approved extension {EID} of {SOURCE} (" in current
    assert "and was not retested live" in current and "is approved for chat by" not in statement
    assert CHECK23 in history and SOURCE not in history and EID not in history


def test_the_package_built_from_this_checkout_says_the_same_in_its_version_text() -> None:
    import beta_install_fixture

    build = beta_install_fixture.build_archive
    _, members = build.package_members(0, worktree=True)
    version = members["VERSION"].decode().splitlines()
    (line,) = [entry for entry in version if entry.startswith("chat_support=")]
    (identity,) = [entry for entry in version if entry.startswith("runtime_identity=")]
    entry = CHAT_EXTENSIONS[EID]
    assert identity.split("=", 1)[1].split(" ", 1)[0] == entry.extended_identity == ca.code_identity()
    assert line.startswith("chat_support=supported by the owner's extension of a measured chat approval, said as an "
                           "extension and never as an approval record of this build: setup A (")
    assert f"): supported by extension {EID} of {SOURCE}. By the owner's decision of 2026-12-25" in line
    assert f"(runtime identity {MEASURED}) is extended, once, to this build (runtime identity {ca.code_identity()}; "\
           f"the runtime of commit {entry.extended_commit})" in line
    for path, before, after in entry.files:
        assert f"{path} {before} -> {after}" in line, path
    assert "THIS BUILD WAS NOT RETESTED LIVE" in line and "): pending; setup B (" in line
    others = [entry for entry in version if entry != line]
    assert not [entry[:90] for entry in others if "setup B is pending" in entry or "setup B has not been measured" in entry]
    told = [entry for entry in others if "two chat setups" in entry]
    assert len(told) >= 12
    for said in told:
        assert f"setup B chat is supported by the owner-approved extension {EID} of {SOURCE} (that record measured an "\
               "earlier build; this build was not retested live)" in said, said[:90]
        assert "setup A is pending (setup A has not been measured on this build)" in said, said[:90]
    # the packaged registry is this checkout's, entry and records alike
    assert members[f"app/{build.CHAT_REGISTRY}"] == (
        Path(sentinel.__file__).resolve().parent / ca.REGISTRY_FILE).read_bytes()
