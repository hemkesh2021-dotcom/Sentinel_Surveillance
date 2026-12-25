"""Beta.2, the owner's decision of 25 December 2026: ONE extension of a measured chat approval to one later build.

A chat qualification record names one build. The record of 24 December 2026 (``chatqual-obs-20261224t151503z``,
setup B) names the build that was measured, and that build's dashboard has changed since. The owner decided that
its approval also holds for the one build that differs from the measured build in five files named by checksum:
the dashboard's two files, and the three files that hold this rule and state it. That build was not retested live.

Shown here, with SYNTHETIC entries only (``entry_for``: the entry that would be right for a given set of files;
nobody decided it, and no test adds one to the registry):

- the files of this checkout's runtime differ from the measured build in exactly the rule's five files: the
  measured build's identity is computed again from them with the earlier checksums put back;
- with the right entry the run of 24 December's own setup, model and device is admitted, and the decision states
  the extension beside the record, in its summary, its reason and its evidence;
- every other case is told ``build`` or what it was told before, and is never admitted: one more changed byte in
  any file, a file added or removed, a listed file changed further, a wrong earlier checksum, a path that is not
  on the rule's list, another dashboard than the published one, a second extension, an extension of another
  record or setup, a withdrawn, unsound or repeated record, an entry that is withdrawn, misfiled or malformed,
  files that cannot be read, and a run that differs in its model, device, options, settings or face workload;
- the record still approves its own build, the ordinary way, and nothing of the environment takes part;
- what loaded and what is in effect are checked for an extended chat exactly as for any admitted chat;
- the build's statement, the page, the launcher's check and the package's builder say "by extension" and "not
  retested live", and never the plain "Supported".
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from chat_approvals import LOADED_B, PLATFORM, RID_B, facts_a, facts_b, record_a, record_b  # noqa: E402

from sentinel import status_page as sp  # noqa: E402
from sentinel.scene import chat_admission as ca  # noqa: E402
from sentinel.scene.chat_qualifications import CHAT_QUALIFICATIONS  # noqa: E402

SOURCE = "chatqual-obs-20261224t151503z"
CHECK23 = "chatqual-obs-20261223t153101z"
MEASURED = "10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e"
RECORD = CHAT_QUALIFICATIONS[SOURCE]
RULE = ca.EXTENSION_RULE
EID = "chatext-obs-20261224t151503z-20261225"
FIVE = ("cli.py", "scene/chat_admission.py", "status_page.py", "web/dashboard.css", "web/dashboard.js")
PLAIN_SUPPORTED = re.compile(r"Visual chat · Supported(?! by extension)")


def here() -> tuple[tuple[str, str], ...]:
    """This checkout's runtime files, each with its SHA-256, as the runtime itself reads them."""
    return ca.runtime_files()


def entry_for(tree: tuple[tuple[str, str], ...], /, **changes: Any) -> ca.ChatExtension:
    """SYNTHETIC: the entry that would be right for a build whose runtime files are ``tree``: the rule's own
    record, files and measured checksums, and each listed file's checksum as ``tree`` has it. Nobody decided it."""
    actual = dict(tree)
    measured = {**{path: before for path, before, _ in RULE.fixed}, **dict(RULE.own)}
    values: dict[str, Any] = dict(
        extension_id=ca.extension_id_for(RULE.source, RULE.approved_on), status=ca.ExtensionStatus.APPROVED,
        source=RULE.source, profile=RULE.profile, measured_identity=RULE.measured_identity,
        extended_identity=ca.identity_of(tree), extended_commit="c" * 40,
        files=tuple((path, measured[path], actual.get(path, "0" * 64)) for path in RULE.paths),
        approved_on=RULE.approved_on, decision=f"{RULE.approved_on}. SYNTHETIC: a test fixture; nobody decided anything",
        not_retested="SYNTHETIC: nothing was measured")
    values.update(changes)
    return ca.ChatExtension(**values)


def changed(files: tuple[tuple[str, str], ...], digests: dict[str, str | None]) -> tuple[tuple[str, str], ...]:
    """``files`` with other checksums for the named paths, a path added, or one removed (None)."""
    out = dict(files)
    for path, digest in digests.items():
        if digest is None:
            del out[path]  # a path that is there: a KeyError is a mistake in the test
        else:
            out[path] = digest
    return tuple(sorted(out.items()))


def other(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def decided(*, files: tuple[tuple[str, str], ...] | None = None, entry: ca.ChatExtension | None = None,
            records: dict | None = None, facts: ca.RunFacts | None = None,
            extensions: dict | None = None) -> ca.ChatDecision:
    """The runtime's decision for the run of setup B on the measured model and device, on a build whose runtime
    files are ``files`` (this checkout's), with ``entry`` as the registry's one extension (the right one for those
    files) and the build's own records."""
    files = here() if files is None else files
    entry = entry_for(files) if entry is None else entry
    facts = facts_b(code_identity=ca.identity_of(files)) if facts is None else facts
    return ca.decide(facts, records, extensions={entry.extension_id: entry} if extensions is None else extensions,
                     files=files)


def refused(decision: ca.ChatDecision, difference: str = "build") -> bool:
    return (not decision.supported and not decision.admission.admitted and decision.admission.validation_allowed
            and decision.extension is None and "extension" not in decision.summary()
            and decision.difference == difference and decision.state == ca.VALIDATION_ONLY)


# ---------------------------------------------------------------- the rule, as this build's code knows it


def test_the_rule_names_one_record_one_setup_one_measured_build_and_five_files_by_checksum() -> None:
    assert (RULE.source, RULE.profile, RULE.approved_on, RULE.measured_identity) == (
        SOURCE, "main_face_chat", "2026-12-25", MEASURED)
    assert RULE.paths == FIVE and len(set(FIVE)) == 5  # the closed list: nothing else may differ
    # four files are fixed on both sides; the fifth is the rule's own file, which cannot state its own checksum
    assert [(path, before) for path, before, _ in RULE.fixed] == [
        ("cli.py", "dc676f84f715803a9a98518eb1a8b3e4fd28f8b6d5a777cffd3d33310a1a94e2"),
        ("status_page.py", "810d182856d83e9d18410de09272cd92e87eb1d8a22f30bdced5498b6156c1a4"),
        ("web/dashboard.css", "c7f1b845d590312062916df40c20813f1a0a87404f2bada06d64bf0c2c1ff137"),
        ("web/dashboard.js", "16abaf617c043f6b53d635a3c10de22e08760f5480c5773b781e6913a6103a75")]
    assert dict((path, after) for path, _, after in RULE.fixed)["web/dashboard.css"] == (
        "7bc58fafbcdf90525648f9b528004d6d868ff71f920b7fd750dad0cf0a9d0b52")  # as published in f019c281
    assert dict((path, after) for path, _, after in RULE.fixed)["web/dashboard.js"] == (
        "e273d57b3bff90a5e35720799ae4d9eac91484e657181a92b73dae7bfa7be634")
    assert RULE.own == (
        ("scene/chat_admission.py", "f3d3284bfb6d7cca096bf3563fc5e7894096a70f84e8edf2808d2aadac7d19a0"),)
    assert all(ca.HEX64.fullmatch(value) for row in (*RULE.fixed, *RULE.own) for value in row[1:])
    # the record it names is the registry's own, unchanged: it still names the build it measured, and that build only
    assert RECORD.code_identity == MEASURED and RECORD.profile == RULE.profile
    assert RECORD.tested_commit == "7c0fa5cc75020b6b2f54d5214bd04d8d9ae3dbcc" and ca.record_problem(RECORD) is None
    assert ca.extension_id_for(SOURCE, "2026-12-25") == EID and ca.EXTENSION_ID.fullmatch(EID)
    assert not ca.RECORD_ID.fullmatch(EID) and not ca.EXTENSION_ID.fullmatch(SOURCE)  # never one for the other
    # it is in a file of the runtime, so a commit to the registry alone cannot change it without changing the build
    assert ca.REGISTRY_FILE not in RULE.paths and "scene/chat_admission.py" in RULE.paths
    assert set(RULE.paths) <= {path for path, _ in here()}


def test_this_checkout_differs_from_the_measured_build_in_exactly_the_five_files_of_the_rule() -> None:
    """The proof the decision rests on, made on the files themselves: put back the five earlier checksums and
    nothing else, and the identity is the one the record of 24 December measured."""
    files = here()
    actual = dict(files)
    assert ca.identity_of(files) == ca.code_identity() != MEASURED
    earlier = {**{path: before for path, before, _ in RULE.fixed}, **dict(RULE.own)}
    assert ca.identity_of(tuple((path, earlier.get(path, digest)) for path, digest in files)) == MEASURED
    for path, before, after in RULE.fixed:  # the dashboard, the page and the command line: the files the rule fixes
        assert actual[path] == after != before, path
    for path, before in RULE.own:  # and the rule's own file did change
        assert actual[path] != before, path
    for path in FIVE:  # one file fewer put back is not the measured build
        partly = {name: digest for name, digest in earlier.items() if name != path}
        assert ca.identity_of(tuple((name, partly.get(name, digest)) for name, digest in files)) != MEASURED, path
    assert ca.extension_problem(entry_for(files), RECORD, ca.code_identity(), files) is None


# ---------------------------------------------------------------- the decision


def test_the_right_entry_admits_the_measured_setup_on_this_build_and_the_decision_states_the_extension() -> None:
    decision = decided()
    assert decision.supported and decision.state == ca.SUPPORTED
    assert (decision.qualification_id, decision.extension, decision.profile, decision.difference) == (
        SOURCE, EID, ca.SETUP_B.key, None)
    assert decision.frame == RECORD.stream_size == (2304, 1296)
    assert decision.summary() == {"state": "supported", "criteria": "chat-face-v1", "profile": "main_face_chat",
                                  "qualification": SOURCE, "extension": EID}
    admission = decision.admission
    assert admission.admitted and not admission.validation_allowed
    assert admission.reason == (f"admitted: chat extension {EID} extends chat qualification {SOURCE} of setup B to "
                                "this build, for this model and device; this build was not retested live")
    assert "covers this build" not in admission.reason  # the ordinary words are of a record of this very build
    assert admission.evidence.startswith(f"{EID}: 2026-12-25. SYNTHETIC") and f"it extends {SOURCE}: chat-face-v1" in admission.evidence
    assert "run obs-20261224T151503Z of commit 7c0fa5cc7502" in admission.evidence
    # what loaded and what is in effect are checked as for any admitted chat
    assert ca.confirm(decision, LOADED_B) is decision
    taken_back = ca.confirm(decision, dataclasses.replace(LOADED_B, identities=2))
    assert not taken_back.supported and taken_back.difference == "enrollment_count" and taken_back.extension is None
    live = ca.LiveFacts(frame=(2304, 1296), scene_on=True, detector_running=True, scene_running=True, face_on=True,
                        face_running=True, identities=1)
    assert ca.effect_problem(decision, live) is None
    assert ca.effect_problem(decision, dataclasses.replace(live, frame=(1920, 1080))) == "frame_size"
    assert ca.effect_problem(decision, dataclasses.replace(live, gallery_changed=True)) == "enrollment_changed"
    assert ca.effect_problem(decision, dataclasses.replace(live, face_on=False)) == "face_off"
    assert ca.effect_problem(decision, dataclasses.replace(live, scene_running=False)) == "scene_unavailable"


def test_the_record_still_approves_only_the_build_it_measured_and_the_ordinary_way() -> None:
    files = here()
    entry = entry_for(files)
    measured = ca.decide(facts_b(code_identity=MEASURED), extensions={EID: entry}, files=files)
    assert measured.supported and measured.qualification_id == SOURCE and measured.extension is None
    assert measured.admission.reason == (f"admitted: chat qualification {SOURCE} covers this build, model, device "
                                         "and setup B")
    assert measured.summary() == {"state": "supported", "criteria": "chat-face-v1", "profile": "main_face_chat",
                                  "qualification": SOURCE}
    # the registry's two entries are what they were: nothing about them is read differently
    assert list(ca.registry()) == [CHECK23, SOURCE] and dataclasses.asdict(RECORD)["code_identity"] == MEASURED
    # without an entry this build is what it was before the decision: another build than the measured one
    nothing = ca.decide(facts_b(code_identity=ca.code_identity()), extensions={}, files=files)
    assert refused(nothing) and nothing.qualification_id == SOURCE
    assert nothing.admission.reason == (f"not admitted: chat qualification {SOURCE} of setup B does not cover "
                                        "this run (this is another build of Sentinel than the one that was "
                                        "measured), so chat stays unavailable")
    # and setup A is as pending as it was: no record of it, and the extension is of setup B alone
    a = ca.decide(facts_a(code_identity=ca.code_identity()), extensions={EID: entry}, files=files)
    assert refused(a, "no_record_for_setup") and a.qualification_id is None


FURTHER: dict[str, dict[str, str | None]] = {
    "one byte more in a file that is not listed": {"demo_runtime.py": other("one byte more")},
    "one byte more in the scene analyzer": {"scene/analyzer.py": other("x")},
    "another answer grammar": {"scene/scene_report.gbnf": other("x")},
    "a file added": {"scene/extra.py": other("a new file")},
    "a file removed": {"scene/chat_budget.py": None},
    "a listed file changed once more": {"status_page.py": other("a later status page")},
    "the command line changed once more": {"cli.py": other("a later command line")},
    "another dashboard script than the published one": {"web/dashboard.js": other("a later dashboard")},
    "another style sheet than the published one": {"web/dashboard.css": other("a later style sheet")},
}


@pytest.mark.parametrize("label", list(FURTHER))
def test_any_further_change_to_the_runtime_is_another_build_whatever_the_entry_says(label: str) -> None:
    """A later build: its own identity, and an entry written for it (or the entry of the extended build kept).
    Neither covers it. Only an entry whose listed files are ALL the difference to the measured build does."""
    later = changed(here(), FURTHER[label])
    assert len(later) == len(here()) + (label == "a file added") - (label == "a file removed")
    identity = ca.identity_of(later)
    assert identity != ca.code_identity()
    for entry in (entry_for(later),  # an entry that names the later build and its files as they are
                  entry_for(here()),  # the entry of the extended build, kept
                  entry_for(here(), extended_identity=identity)):  # that entry pointed at the later build
        decision = decided(files=later, entry=entry)
        assert refused(decision) and decision.qualification_id == SOURCE, label
        assert ca.extension_problem(entry, RECORD, identity, later) is not None
    # the files on disk are what is compared: the right entry and identity with other files on disk is refused too
    assert refused(decided(files=later, entry=entry_for(here()), facts=facts_b(code_identity=ca.code_identity())))


def test_the_rule_s_own_file_is_the_one_checksum_that_only_the_entry_states() -> None:
    """A file cannot state its own checksum. Four of the five files are fixed on both sides in the code, so no
    entry can extend the record to a build with another dashboard, status page or command line (above). The fifth
    is the module that holds the rule: its checksum in the extended build is the entry's, and the build's identity
    that the entry must name covers it. Shown exactly, so that nobody assumes more: an entry kept from the
    extended build does not cover a build whose rule file changed again; only an entry that names that later
    build AND that file's later checksum would, which is what the maintainer's commit to the registry writes, and
    a build with another rule file runs another rule."""
    files = here()
    later = changed(files, {"scene/chat_admission.py": other("a later rule")})
    identity = ca.identity_of(later)
    assert refused(decided(files=later, entry=entry_for(files)))
    assert refused(decided(files=later, entry=entry_for(files, extended_identity=identity)))
    rewritten = entry_for(later)
    assert [row for row in rewritten.files if row not in entry_for(files).files] == [
        ("scene/chat_admission.py", dict(RULE.own)["scene/chat_admission.py"], other("a later rule"))]
    assert decided(files=later, entry=rewritten).extension == EID  # the one value that is data
    # and nothing else is: the same for any of the four fixed files is refused, whatever the entry says
    for path, _, _ in RULE.fixed:
        moved = changed(files, {path: other(f"a later {path}")})
        assert refused(decided(files=moved, entry=entry_for(moved))), path


def test_a_path_that_is_not_on_the_rule_s_list_is_refused_even_where_every_checksum_would_agree() -> None:
    """The closed list is the code's. An entry that names a sixth file with both its checksums, for a build in
    which exactly those six differ from the measured one, would reconstruct the measured identity: it is refused
    because the path is not on the list, and for no other reason."""
    files = here()
    mine = dict(files)["demo_runtime.py"]
    later = changed(files, {"demo_runtime.py": other("a sixth file")})
    assert len(later) == len(files)
    six = tuple(sorted((*entry_for(later).files, ("demo_runtime.py", mine, dict(later)["demo_runtime.py"]))))
    entry = entry_for(later, files=six)
    earlier = {path: before for path, before, _ in six}
    assert ca.identity_of(tuple((path, earlier.get(path, digest)) for path, digest in later)) == MEASURED
    assert ca.extension_problem(entry, RECORD, ca.identity_of(later), later) == (
        f"chat extension {EID} does not list exactly the files this build's rule names")
    assert refused(decided(files=later, entry=entry))
    # nor fewer than the list, nor the list in another order
    whole = entry_for(files).files
    for listed in (whole[1:], whole[:-1], tuple(reversed(whole)), whole + whole[:1], ()):
        assert refused(decided(entry=entry_for(files, files=listed))), listed


def entries() -> dict[str, ca.ChatExtension]:
    files = here()
    right = entry_for(files)
    assert [path for path, _, _ in right.files] == list(FIVE)
    css, js = right.files[3], right.files[4]
    return {
        "withdrawn": entry_for(files, status=ca.ExtensionStatus.WITHDRAWN),
        "a status that is none": entry_for(files, status="approved"),
        "filed under another id": entry_for(files, extension_id="chatext-obs-20261224t151503z-20261226"),
        "an id that is a record's": entry_for(files, extension_id=SOURCE),
        "of another day": entry_for(files, approved_on="2026-12-26",
                                    extension_id=ca.extension_id_for(SOURCE, "2026-12-26"),
                                    decision="2026-12-26. SYNTHETIC"),
        "of the earlier record": entry_for(files, source=CHECK23, extension_id=ca.extension_id_for(CHECK23, "2026-12-25")),
        "of setup A": entry_for(files, profile=ca.SETUP_A.key),
        "another measured build": entry_for(files, measured_identity="ab" * 32),
        "no build named": entry_for(files, extended_identity=""),
        "the measured build named as the extended one": entry_for(files, extended_identity=MEASURED),
        "another build named": entry_for(files, extended_identity="cd" * 32),
        "no commit": entry_for(files, extended_commit="c" * 39),
        "no decision": entry_for(files, decision="  "),
        "a decision without its day": entry_for(files, decision="SYNTHETIC: some day"),
        "nothing said of what was not retested": entry_for(files, not_retested=""),
        "an earlier checksum of the rule's own file altered": entry_for(
            files, files=(right.files[0], (right.files[1][0], other("x"), right.files[1][2]), *right.files[2:])),
        "an earlier checksum of the dashboard altered": entry_for(
            files, files=(*right.files[:3], (css[0], other("x"), css[2]), js)),
        "a later checksum of the dashboard altered": entry_for(
            files, files=(*right.files[:4], (js[0], js[1], other("x")))),
        "a later checksum of the command line altered": entry_for(
            files, files=((right.files[0][0], right.files[0][1], other("x")), *right.files[1:])),
        "a later checksum of the status page altered": entry_for(
            files, files=(*right.files[:2], (right.files[2][0], right.files[2][1], other("x")), *right.files[3:])),
        "a later checksum of the rule's own file altered": entry_for(
            files, files=(right.files[0], (right.files[1][0], right.files[1][1], other("x")), *right.files[2:])),
        "a file that did not change": entry_for(
            files, files=((right.files[0][0], right.files[0][1], right.files[0][1]), *right.files[1:])),
        "a checksum that is none": entry_for(files, files=((right.files[0][0], right.files[0][1], "xyz"), *right.files[1:])),
    }


@pytest.mark.parametrize("label", list(entries()))
def test_an_entry_that_is_not_exactly_the_decision_extends_nothing(label: str) -> None:
    entry = entries()[label]
    assert ca.extension_problem(entry, RECORD, ca.code_identity(), here()) is not None, label
    assert refused(decided(entry=entry)), label
    assert refused(decided(entry=entry, extensions={entry.extension_id: entry})), label


@pytest.mark.parametrize("malformed", [
    None, "an entry", 7, {"extension_id": EID}, ("chatext", "x"),
    lambda: entry_for(here(), files=None), lambda: entry_for(here(), files="files"),
    lambda: entry_for(here(), files=(("cli.py", "a"),)), lambda: entry_for(here(), files=(1, 2, 3, 4, 5)),
    lambda: entry_for(here(), extension_id=None), lambda: entry_for(here(), extended_identity=None),
    lambda: entry_for(here(), decision=None), lambda: entry_for(here(), source=None),
])
def test_an_entry_that_is_not_written_as_one_is_refused_and_nothing_is_raised(malformed: Any) -> None:
    entry = malformed() if callable(malformed) else malformed
    assert ca.extension_problem(entry, RECORD, ca.code_identity(), here()) is not None
    for key in (EID, getattr(entry, "extension_id", EID)):
        decision = ca.decide(facts_b(code_identity=ca.code_identity()), extensions={key: entry}, files=here())
        assert refused(decision)
    for held in (None, "extensions", 7, [entry_for(here())], {EID: entry_for(here()), "x": entry_for(here())}):
        if held is None:
            continue
        assert refused(ca.decide(facts_b(code_identity=ca.code_identity()), extensions=held, files=here())), held


def test_one_hop_only_a_second_extension_or_one_beside_the_first_extends_nothing() -> None:
    files = here()
    first = entry_for(files)
    assert decided(extensions={EID: first}).supported
    later = changed(files, {"demo_runtime.py": other("a further build")})
    # a second extension FROM the first: its source is the first extension, its measured build the extended one
    second = entry_for(later, source=EID, measured_identity=first.extended_identity,
                       extension_id=ca.extension_id_for(EID, "2026-12-25"))
    assert ca.extension_problem(second, RECORD, ca.identity_of(later), later) is not None
    for held in ({second.extension_id: second}, {EID: first, second.extension_id: second}):
        assert refused(decided(files=later, extensions=held)), list(held)
    # two entries in the registry: this build's rule knows one, so none is applied, not even the right one
    twin = dataclasses.replace(first, extended_commit="d" * 40)
    for held in ({EID: first, "chatext-another-20261225": twin}, {EID: first, EID + "-2": first},
                 {"chatext-another-20261225": first}):  # nor the right entry under a key that is not its id
        assert refused(decided(extensions=held)), list(held)
    # a record cannot stand for the extended build either: a "record" that names this build with the same run is
    # the same run filed twice, and then neither is sound
    again = dataclasses.replace(RECORD, code_identity=ca.code_identity())
    twice = {CHECK23: CHAT_QUALIFICATIONS[CHECK23], SOURCE: RECORD, SOURCE + "-again": again}
    assert not decided(records=twice).supported


def records() -> dict[str, tuple[dict, str]]:
    check23 = CHAT_QUALIFICATIONS[CHECK23]
    return {
        "withdrawn": ({CHECK23: check23, SOURCE: dataclasses.replace(RECORD, status=ca.QualificationStatus.WITHDRAWN)},
                      "record_invalid"),
        "pending": ({SOURCE: dataclasses.replace(RECORD, status=ca.QualificationStatus.PENDING)}, "record_invalid"),
        "outside a limit": ({SOURCE: dataclasses.replace(RECORD, questions_answered=10)}, "record_invalid"),
        "no recorded pass": ({SOURCE: dataclasses.replace(RECORD, criteria_passed=None)}, "record_invalid"),
        "no evidence": ({SOURCE: dataclasses.replace(RECORD, evidence_sha256=())}, "record_invalid"),
        "its run filed twice": ({SOURCE: RECORD, "chatqual-obs-20261224t151503z-b":
                                 dataclasses.replace(RECORD, qualification_id="chatqual-obs-20261224t151503z-b")},
                                "record_invalid"),
        "filed under another key": ({"chatqual-obs-20261224t999999z": RECORD}, "record_invalid"),
        "another measured build": ({SOURCE: dataclasses.replace(RECORD, code_identity="ab" * 32)}, "build"),
        "the other setup's record only": ({CHECK23: check23, "chatqual-obs-20261224t100000z": record_a()},
                                          "no_record_for_setup"),
        "a synthetic record of setup B": ({RID_B: record_b(code_identity=MEASURED)}, "build"),
        "the earlier record only": ({CHECK23: check23}, "no_record_for_setup"),
    }


@pytest.mark.parametrize("label", list(records()))
def test_a_record_that_is_withdrawn_unsound_repeated_or_another_one_is_not_extended(label: str) -> None:
    held, difference = records()[label]
    decision = decided(records=held)
    assert refused(decision, difference), (label, decision.summary())


RUNS = {
    "another device": (dict(platform=ca.PlatformFacts("NVIDIA Jetson Orin Nano Developer Kit", "36.4.7",
                                                      "5.15.148-tegra")), "build"),
    "another system software": (dict(platform=dataclasses.replace(PLATFORM, l4t="36.4.4")), "build"),
    "a device that cannot be read": (dict(platform=ca.PlatformFacts(None, None, None)), "build"),
    "another scene profile": (dict(profile_id="step4cand-other-20261028T174508Z"), "build"),
    "another model set": (dict(model_set="lfm2-vl"), "build"),
    "snapshots on": (dict(options=("feature_controls", "live_preview", "snapshots")), "options"),
    "the zone diagnostic": (dict(options=("feature_controls", "live_preview", "zone_overlay")), "options"),
    "a changed setting": (dict(settings=("scene.job_timeout_s",)), "settings"),
    "a notification channel": (dict(notification_channels=1), "notification_channels"),
    "face recognition that is no validation run": (dict(face=dataclasses.replace(ca.MAIN_FACE, validation_run=False)),
                                                   "face_validation"),
    "no track-once retention": (dict(face=dataclasses.replace(ca.MAIN_FACE, track_once=False, retention=())),
                                "face_retention"),
    "another face rule": (dict(face=dataclasses.replace(ca.MAIN_FACE, display_labels=1)), "face_pipeline"),
    "the substream": (dict(stream_profile="sub"), "stream_profile"),
    "the device-artifacts route": (dict(device_artifacts=True), "device_artifacts"),
    "no face recognition": (dict(features=ca.SETUP_A.features, face=None), "stream_profile"),
    "files that could not be read": (dict(code_identity=None), "build_unreadable"),
}


@pytest.mark.parametrize("label", list(RUNS))
def test_a_run_that_differs_in_anything_but_the_build_is_not_extended(label: str) -> None:
    """The extension is of the BUILD alone: the record must cover the run in everything else, exactly as measured."""
    change, difference = RUNS[label]
    values = {"code_identity": ca.code_identity(), **change}
    decision = decided(facts=facts_b(**values))
    assert not decision.supported and decision.extension is None and decision.difference == difference, label
    assert decision.admission.admitted is False


def test_files_that_cannot_be_read_and_an_identity_that_is_not_theirs_extend_nothing(monkeypatch) -> None:
    files, entry = here(), entry_for(here())
    assert ca.extension_problem(entry, RECORD, None, files) is not None
    assert ca.extension_problem(entry, RECORD, ca.code_identity(), None) is not None
    assert ca.extension_problem(entry, None, ca.code_identity(), files) is not None
    assert ca.extension_problem(entry, RECORD, ca.code_identity(), files + files[:1]) is not None  # a path twice
    assert ca.extension_problem(entry, RECORD, ca.code_identity(), tuple(reversed(files))) is not None
    assert ca.extension_problem(entry, RECORD, ca.code_identity(), (("cli.py", "x"),)) is not None

    def unreadable(root: Path | None = None) -> tuple[tuple[str, str], ...]:
        raise OSError("the build's files cannot be read")

    monkeypatch.setattr(ca, "runtime_files", unreadable)
    decision = ca.decide(facts_b(code_identity=ca.code_identity()), extensions={EID: entry})  # files: the build's own
    assert refused(decision)
    assert "is pending" in ca.support_statement(extensions={EID: entry}).split("setup B")[1]


def test_nothing_of_the_environment_or_of_a_run_s_options_takes_part(monkeypatch, capsys) -> None:
    files = here()
    later = changed(files, {"demo_runtime.py": other("not the extended build")})
    for name in ("SENTINEL_CHAT_EXTENSION", "SENTINEL_CHAT_ADMITTED", "SENTINEL_CHAT_QUALIFICATION",
                 "SENTINEL_EXTEND_APPROVAL", "SENTINEL_CHAT_SUPPORTED", "CHAT_EXTENSION", "CHAT_SUPPORTED"):
        monkeypatch.setenv(name, EID)
    assert refused(decided(files=later))
    assert decided(files=files).extension == EID
    # the run's facts have no field that could carry an entry, a file list or a grant
    assert [field.name for field in dataclasses.fields(ca.RunFacts)] == [
        "features", "stream_profile", "profile_id", "model_set", "device_artifacts", "platform", "code_identity",
        "options", "notification_channels", "face", "settings"]
    # and the command line has no option that names one: its help says what an admission is, and no more
    from sentinel import cli

    with pytest.raises(SystemExit):
        cli.main(["run", "--help"])
    said = capsys.readouterr().out
    flags = set(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", said))
    assert {"--chat", "--chat-validation", "--scene"} <= flags
    assert not [flag for flag in flags if re.search("extension|extend|approv|qualif", flag)], sorted(flags)
    assert ("One exception, by the owner's decision of 25 December 2026: the one recorded extension of such a "
            "record to this build") in " ".join(said.split())
    assert "the extended build was not retested live" in " ".join(said.split())


# ---------------------------------------------------------------- what the build says of itself


def test_the_statement_says_by_extension_of_which_record_which_files_and_that_nothing_was_retested() -> None:
    files, entry = here(), entry_for(here())
    statement = ca.support_statement(extensions={EID: entry}, files=files)
    current, history = statement.split("Kept as history")
    assert f"setup A ({ca.SETUP_A.says}) is pending: no record of this build approves it" in current
    assert (f"setup B ({ca.SETUP_B.says}) is supported for chat by the owner-approved extension {EID} of {SOURCE} "
            "(NVIDIA Jetson Orin Nano Engineering Reference Developer Kit Super, L4T 36.4.7, scene model set lfm3-vl): "
            "that record measured another build of Sentinel (commit 7c0fa5cc7502), this build differs from it in "
            "the 5 files the extension lists (cli.py, scene/chat_admission.py, status_page.py, web/dashboard.css, "
            "web/dashboard.js) and was not retested live") in current
    assert "is approved for chat by" not in statement  # that is said of a record of this very build only
    assert CHECK23 in history and SOURCE not in history and EID not in history
    assert statement.endswith("A setup supported by extension is said as that wherever chat is said to be supported: "
                              "it is the owner's decision, and no measurement of this build")
    # an entry that does not cover this build is kept as history and says so; the setup is pending
    for label, unused in entries().items():
        said = ca.support_statement(extensions={unused.extension_id: unused}, files=files)
        current, history = said.split("Kept as history")
        assert current.count("is pending:") == 2 and "supported for chat by" not in said, label
        assert SOURCE in history and str(unused.extension_id) in history, label
        assert "an extension that is not this build's extends nothing" in history, label
    none = ca.support_statement(extensions={}, files=files)
    assert none.split("Kept as history")[0].count("is pending:") == 2 and "extension" not in none
    # for the measured build itself the record approves, the ordinary way, and nothing rests on the entry
    measured = ca.support_statement(identity=MEASURED, extensions={EID: entry}, files=files)
    assert f"is approved for chat by {SOURCE}" in measured and "supported for chat by" not in measured
    assert ca.extension_says(entry) == (
        f"the owner's decision of 2026-12-25 ({EID}) extends chat qualification {SOURCE}, which measured an earlier "
        "build of Sentinel, to this build; this build differs from the measured one in 5 files (cli.py, "
        "scene/chat_admission.py, status_page.py, web/dashboard.css, web/dashboard.js) and was not retested live")


# ---------------------------------------------------------------- the package's builder


def builder():
    import beta_install_fixture

    return beta_install_fixture.build_archive


def entry_text(entry: ca.ChatExtension) -> str:
    """One registry entry for ``entry``, in the form the registry file writes an extension."""
    files = "".join(f"            {row!r},\n" for row in entry.files)
    return (f'    "{entry.extension_id}": ChatExtension(\n'
            f"        extension_id={entry.extension_id!r},\n        status=ExtensionStatus.{entry.status.name},\n"
            f"        source={entry.source!r},\n        profile={entry.profile!r},\n"
            f"        measured_identity={entry.measured_identity!r},\n"
            f"        extended_identity={entry.extended_identity!r},\n"
            f"        extended_commit={entry.extended_commit!r},\n        files=(\n{files}        ),\n"
            f"        approved_on={entry.approved_on!r},\n        decision={entry.decision!r},\n"
            f"        not_retested={entry.not_retested!r},\n    ),\n")


def registry_with(packaged: bytes, *held: ca.ChatExtension) -> bytes:
    """SYNTHETIC: the packaged registry's own text with ``held`` as its extensions (its two records as they are)."""
    text = packaged.decode("utf-8")
    start = text.index("CHAT_EXTENSIONS: Mapping[str, ChatExtension] = MappingProxyType({")
    return (text[:start] + "CHAT_EXTENSIONS: Mapping[str, ChatExtension] = MappingProxyType({\n"
            + "".join(map(entry_text, held)) + "})\n").encode()


def test_the_builder_reads_the_extension_as_the_runtime_does_and_version_says_it_as_an_extension() -> None:
    build = builder()
    rule = build.CHAT_EXTENSION_RULE  # its own copy: the builder imports nothing of the runtime
    assert (rule["source"], rule["setup"], rule["approved_on"], rule["measured_identity"], tuple(rule["fixed"]),
            tuple(rule["own"])) == (RULE.source, RULE.profile, RULE.approved_on, RULE.measured_identity, RULE.fixed,
                                    RULE.own)
    assert build.CHAT_EXTENSION_ID.pattern == ca.EXTENSION_ID.pattern and build.CHAT_EXTENSIONS_NAME == "CHAT_EXTENSIONS"
    _, members = build.package_members(0, worktree=True)
    application = {path[len("app/"):]: content for path, content in members.items() if path.startswith("app/")}
    assert tuple(build.packaged_files(application)) == here()  # the package's runtime is this checkout's
    identity = ca.code_identity()
    packaged = application[build.CHAT_REGISTRY]
    right = entry_for(here())
    text = registry_with(packaged, right)
    assert [entry["key"] for entry in build.chat_extensions(text)] == [EID]
    extended = build.chat_extended(text, identity, application)
    assert extended is not None and (extended[0], extended[1]["key"], extended[1]["source"]) == (
        "main_face_chat", EID, SOURCE)
    line = build.chat_support(text, identity, application)
    assert line.startswith("chat_support=supported by the owner's extension of a measured chat approval, said as an "
                           "extension and never as an approval record of this build: setup A (")
    assert re.search(r"setup A \([^)]*\): pending; setup B \([^)]*\): supported by extension " + EID + " of " + SOURCE,
                     line), line
    assert (f"By the owner's decision of 2026-12-25 the approval that {SOURCE} measured on an earlier build (runtime "
            f"identity {MEASURED}) is extended, once, to this build (runtime identity {identity};") in line
    for path, before, after in right.files:  # every changed file, with both checksums
        assert f"{path} {before} -> {after}" in line, path
    assert "The two builds differ in exactly 5 files of the runtime" in line
    assert "THIS BUILD WAS NOT RETESTED LIVE: no walk, camera or live trial used it" in line
    assert "A further change to any file of the runtime ends the extension" in line
    current, history = line.split("Kept as history")
    assert CHECK23 in history and SOURCE not in history and EID not in history
    for word in ("private", "redistribution", "validated on", "verified on another", "admitted", "passes on any"):
        assert word not in line, word  # the words the package's version text never uses
    status = build.chat_file_status(build.chat_approvals(text, identity)[0], extended)
    assert status == (f"On this build, setup A is pending (setup A has not been measured on this build) and setup B "
                      f"chat is supported by the owner-approved extension {EID} of {SOURCE} (that record measured an "
                      "earlier build; this build was not retested live)")
    # without the files, without the entry, or with one byte more anywhere: nothing is extended
    assert build.chat_extended(text, identity, None) is None
    assert build.chat_extended(packaged if b"ChatExtension(" not in packaged else registry_with(packaged),
                               identity, application) is None
    for path in ("src/sentinel/demo_runtime.py", "src/sentinel/status_page.py", "src/sentinel/web/dashboard.js",
                 "src/sentinel/scene/chat_admission.py"):
        later = {**application, path: application[path] + b"\n# one byte more\n"}
        assert build.chat_extended(text, build.packaged_identity(later), later) is None, path
        assert build.chat_extended(text, identity, later) is None, path
    added = {**application, "src/sentinel/scene/extra.py": b"X = 1\n"}
    assert build.chat_extended(text, build.packaged_identity(added), added) is None
    unextended = build.chat_support(text, build.packaged_identity(added), added)
    assert unextended.startswith("chat_support=experimental validation run only: this build has no approved chat setup")
    assert EID in unextended.split("Kept as history")[1] and SOURCE in unextended.split("Kept as history")[1]
    assert "an extension that is not shown to be this build's extends nothing" in unextended
    assert build.chat_support_line(text, identity) == build.chat_support(text, identity, None)  # no files: no extension
    assert build.chat_support_line(text, identity).startswith("chat_support=experimental validation run only")
    # every entry the runtime refuses is refused here too, or the build stops on a registry it cannot read alike
    for label, entry in entries().items():
        if not isinstance(entry.status, ca.ExtensionStatus):
            continue
        try:
            assert build.chat_extended(registry_with(packaged, entry), identity, application) is None, label
        except SystemExit as stop:
            assert str(stop).startswith("STOP: "), label
    for held in ((right, dataclasses.replace(right, extension_id="chatext-another-20261225")),):
        assert build.chat_extended(registry_with(packaged, *held), identity, application) is None
    # a record that is not an approval any more is not extended
    withdrawn = text.replace(b'"chatqual-obs-20261224t151503z",\n        status=QualificationStatus.QUALIFIED',
                             b'"chatqual-obs-20261224t151503z",\n        status=QualificationStatus.WITHDRAWN')
    assert withdrawn != text and build.chat_extended(withdrawn, identity, application) is None


# ---------------------------------------------------------------- the page's own words


def statement(**values: Any) -> dict[str, Any]:
    return {"state": "supported", "criteria": "chat-face-v1", "profile": "main_face_chat", "qualification": SOURCE,
            "in_effect": True, **values}


def test_the_page_says_supported_by_extension_and_not_retested_and_never_the_plain_word(monkeypatch) -> None:
    entry = entry_for(here())
    monkeypatch.setattr(sp, "registry_extensions", lambda: {EID: entry})
    available = {"state": "available", "reason": "ask about the picture the camera is showing now"}
    extended, ordinary = statement(extension=EID), statement()
    assert sp.CHAT_EXTENDED == "Visual chat · Supported by extension"
    assert sp._chat_extension(extended) == EID and sp._chat_extension(ordinary) is None
    assert sp._chat_supported(extended) == (ca.SETUP_B, True) == sp._chat_supported(ordinary)
    row = sp._chat_state(available, decided=extended)
    assert sp.CHAT_EXTENDED in row and "Not retested live on this build." in row and not PLAIN_SUPPORTED.search(row)
    assert "Visual chat · was supported by extension" in row and "last reported as supported<" not in row
    plain = sp._chat_state(available, decided=ordinary)  # a record of this very build: the plain words, as before
    assert PLAIN_SUPPORTED.search(plain) and "by extension" not in plain and "Not retested" not in plain
    about = sp._chat_about(available, extended)
    assert f"Supported by extension <code>{EID}</code> of qualification <code>{SOURCE}</code>" in about
    assert "on an earlier build of Sentinel. The owner extended its approval to this build, which was not retested live." in about
    assert "Supported for this build, model and device by qualification" not in about
    assert "The owner&#x27;s decision of 2026-12-25" in about or "The owner's decision of 2026-12-25" in about
    assert "web/dashboard.css, web/dashboard.js) and was not retested live." in about
    assert sp.CHAT_FACE_STAYS.replace("'", "&#x27;") in about or sp.CHAT_FACE_STAYS in about
    assert "Supported for this build, model and device by qualification" in sp._chat_about(available, ordinary)
    # while a part of the approved setup is not in effect the page says that, of either kind
    waiting = sp._chat_state({"state": "paused", "reason": "it waits"},
                             decided=statement(extension=EID, in_effect=False, not_in_effect="face_off"))
    assert sp.CHAT_NOT_IN_EFFECT in waiting and sp.CHAT_EXTENDED not in waiting
    assert sp._chat_about({"state": "paused", "reason": "it waits"}, extended) == ""
    # a statement that names something that is no extension supports nothing at all
    for forged in ("", "chatqual-obs-20261224t151503z", "supported", None, 7, ["chatext-x"], "chatext-", "CHATEXT-ABC"):
        said = statement(extension=forged)
        assert sp._chat_supported(said) == (None, False), forged
        row = sp._chat_state(available, decided=said)
        assert "Supported" not in row and sp._chat_about(available, said).count("<p") == 1, forged
    # the texts themselves: none of them says that this build was measured
    for text in (sp.FEATURE_EXTENDED, sp.FEATURES_SETUP_B_EXTENDED):
        assert "not retested live" in text and "by a qualification record of this build" not in text
        assert "a qualification record of this build covers" not in text
    assert "extension" in sp.FEATURE_EXTENDED_BEFORE and "extension" in sp.FEATURES_SETUP_B_EXTENDED_BEFORE
    assert "the owner's one recorded extension of a record to this build" in sp.FEATURE_FLAGS["chat"]
