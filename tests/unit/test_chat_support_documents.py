"""Beta.2 fix16, fix19: what the guides, the package's version text and the command's help say of visual chat is
what the build's registry of chat qualification records says OF THIS BUILD, and nothing more.

The registry (``sentinel.scene.chat_qualifications``) is the one source, read against the build that carries it. A
record approves one of the build's two setups only when it is approved, sound and names this very build
(``chat_admission.code_identity``). Every other entry is history: an earlier build's record (Check 23's is one in
this build) may be named, as history, and no document, version line or help text may present it as what this
build supports. The stale assumption this guards against: "an entry in the registry means the build is supported".
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from chat_approvals import both, record_a, record_b

from sentinel.scene import chat_admission as ca

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "packaging" / "beta-install"
NOTES = REPO / "docs" / "RELEASE_NOTES_v2.0.0-beta.2.md"
README = REPO / "README.md"
RECORD_ID = re.compile(r"chatqual-[a-z0-9][a-z0-9-]{2,60}")
EXTENSION_ID = re.compile(r"chatext-[a-z0-9][a-z0-9-]{2,70}")
CHECK_23 = "chatqual-obs-20261223t153101z"
# What would present a record as this build's own approval. None of it may stand beside a record that is history.
CURRENT_CLAIMS = ("supported visual chat in beta.2", "chat is supported on this build", "chat is supported in this build",
                  "this build is qualified for chat", "chat is admitted in this build", "supported on the reference setup",
                  "confirm `chat_support=supported`", "covers the reference jetson orin nano")


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def builder():
    import beta_install_fixture

    return beta_install_fixture.build_archive


def current_records() -> dict[str, list[str]]:
    """For each setup, the ids of the records that approve it IN THIS BUILD."""
    identity = ca.code_identity()
    approved: dict[str, list[str]] = {key: [] for key in ca.CHAT_PROFILES}
    for rid, record in sorted(ca.registry().items()):
        if (record.qualification_id == rid and record.status is ca.QualificationStatus.QUALIFIED
                and record.profile in approved and record.code_identity == identity
                and ca.record_problem(record) is None):
            approved[record.profile].append(rid)
    return approved


def extended_setups() -> dict[str, tuple[str, str]]:
    """For each setup the owner's extension supports IN THIS BUILD (25 December 2026): the extension's id and the
    record it extends, by the runtime's own check of the entry against this build's own files."""
    identity, files = ca.code_identity(), ca.runtime_files()
    extended: dict[str, tuple[str, str]] = {}
    held = ca.registry_extensions()
    for eid, entry in held.items():
        record = ca.registry().get(entry.source)
        if (len(held) == 1 and entry.extension_id == eid and record is not None
                and record.qualification_id == entry.source and ca.record_problem(record) is None
                and ca.extension_problem(entry, record, identity, files) is None):
            extended[entry.profile] = (eid, entry.source)
    return extended


def entry_text(record: ca.ChatQualification, *, key: str | None = None, without: tuple[str, ...] = ()) -> str:
    """SYNTHETIC: one registry entry for ``record``, in the form the reading prints an entry (the fields the
    package's builder reads; ``without``: fields left out)."""
    fields = {
        "qualification_id": f'"{record.qualification_id}"', "status": f"QualificationStatus.{record.status.name}",
        "profile": f'"{record.profile}"', "criteria_id": f'"{record.criteria_id}"',
        "code_identity": f'"{record.code_identity}"', "criteria_passed": repr(record.criteria_passed),
        "evidence_sha256": repr(tuple(record.evidence_sha256)), "decision": repr(record.decision)}
    return (f'    "{key or record.qualification_id}": ChatQualification(\n'
            + "".join(f"        {name}={value},\n" for name, value in fields.items() if name not in without)
            + "    ),\n")


def registry_text(*records: ca.ChatQualification) -> bytes:
    """SYNTHETIC: a registry file's text holding ``records``."""
    return ("CHAT_QUALIFICATIONS: Mapping[str, ChatQualification] = MappingProxyType({\n"
            + "".join(map(entry_text, records)) + "})\n").encode()


def a_registry(*entries: str) -> bytes:
    return ("CHAT_QUALIFICATIONS: Mapping[str, ChatQualification] = MappingProxyType({\n" + "".join(entries)
            + "})\n").encode()


def test_every_document_says_of_chat_what_the_registry_says_of_this_build() -> None:
    build = builder()
    guide, readme, launcher = flat(PACKAGE / "QUICKSTART.md"), flat(PACKAGE / "README.md"), flat(PACKAGE / "start.sh")
    notes, top = flat(NOTES), flat(README)
    _, members = build.package_members(0, worktree=True)
    (line,) = [entry for entry in members["VERSION"].decode().splitlines() if entry.startswith("chat_support=")]
    written = " ".join((guide, readme, launcher, notes, top))
    approved = current_records()
    extended = extended_setups()
    history = sorted(set(ca.registry()) - {rid for ids in approved.values() for rid in ids}
                     - {source for _, source in extended.values()})
    said = ca.support_statement()
    for profile in ca.CHAT_PROFILES.values():
        ids = approved[profile.key]
        if ids:  # a setup this build approves: every document names its record
            for rid in ids:
                for name, text in (("QUICKSTART.md", guide), ("README.md", readme), ("VERSION", line),
                                   ("the help", said), ("the release notes", notes)):
                    assert rid in text, (rid, name)
        elif profile.key in extended:
            # (25 December 2026) supported by the owner's extension: every document names the extension and the
            # record it extends and says that this build was not retested live; none says pending or approved
            eid, source = extended[profile.key]
            for name, text in (("QUICKSTART.md", guide), ("README.md", readme), ("VERSION", line),
                               ("the help", said), ("the release notes", notes)):
                assert eid in text and source in text, (eid, name)
                assert "not retested live" in text.lower(), name
            assert re.search(rf"setup {profile.letter} \([^)]*\): supported by extension {eid} of {source}", line), line
            assert re.search(rf"setup {profile.letter} \([^)]*\) is supported for chat by the owner-approved "
                             rf"extension {eid} of {source}", said), said
            for text in (line, said):
                assert not re.search(rf"setup {profile.letter} \([^)]*\)(?:: pending| is pending| is approved)", text)
            for name, text in (("QUICKSTART.md", guide), ("README.md", readme), ("the release notes", notes)):
                assert f"Setup {profile.letter} is supported by an owner-approved extension" in text, name
                assert f"Setup {profile.letter} is pending" not in text, name
        else:  # a pending setup is said as pending, by its letter, wherever the build speaks of itself
            assert f"setup {profile.letter} (" in line and f"setup {profile.letter} (" in said
            assert re.search(rf"setup {profile.letter} \([^)]*\): pending", line), line
            assert re.search(rf"setup {profile.letter} \([^)]*\) is pending", said), said
    if extended:
        assert line.startswith("chat_support=supported by the owner's extension of a measured chat approval, said as "
                               "an extension and never as an approval record of this build: ")
        assert "THIS BUILD WAS NOT RETESTED LIVE" in line and "is approved for chat by" not in said
        assert "Both are pending" not in guide + notes and "both pending" not in readme
        for claim in CURRENT_CLAIMS:  # nor is the record presented as this build's own approval anywhere
            assert claim not in written.lower() and claim not in line.lower(), claim
        # where a guide gives the launcher's or the page's words for this build's chat, they are the extension's
        assert "chat_support=supported_by_extension" in guide and "chat_support=supported_by_extension" in readme
        assert "Supported by extension" in guide and "Supported by extension" in notes
    if not any(approved.values()) and not extended:
        assert line.startswith("chat_support=experimental validation run only: this build has no approved chat setup")
        assert said.startswith("this build has no approved chat setup")
        assert "Both are pending for this build" in guide and "both pending for this build" in readme
        assert "Both are pending for this candidate" in notes
        for claim in CURRENT_CLAIMS:
            assert claim not in written.lower() and claim not in line.lower(), claim
    # a record that is history is named only as history: never without saying whose it was
    for rid in history:
        for name, text in (("VERSION", line), ("the help", said)):
            assert rid in text.split("Kept as history")[1], (rid, name)
            assert rid not in text.split("Kept as history")[0], (rid, name)
        for name, text in (("QUICKSTART.md", guide), ("README.md", readme), ("the release notes", notes)):
            for found in re.finditer(re.escape(rid), text):
                around = text[max(0, found.start() - 700):found.end() + 700]
                assert "history" in around and ("earlier build" in around or "earlier" in around), (rid, name)
    assert set(RECORD_ID.findall(written)) <= set(ca.registry())  # no id that the registry does not hold
    assert set(EXTENSION_ID.findall(written + line)) <= set(extended_ids := {eid for eid, _ in extended.values()}), (
        extended_ids)  # nor an extension that does not hold in this build


def test_check_23_s_record_is_history_in_this_build_and_is_said_with_its_exact_scope() -> None:
    record = ca.registry()[CHECK_23]
    assert record.code_identity == "3cfc98a43fc201b503139434d8105944206733df29f43418474becb01b12e65f"
    assert record.code_identity != ca.code_identity() and ca.is_history(record)
    assert CHECK_23 not in [rid for ids in current_records().values() for rid in ids]
    notes = flat(NOTES)
    scope = notes[notes.index("**What Check 23 covers, exactly.**"):notes.index("**Check 23, 23 December 2026.**")]
    for part in (CHECK_23, "558ccc5", "Jetson Orin Nano Super", "L4T 36.4.7", "5.15.148-tegra", "640 × 480",
                 "without face recognition", "does not cover this candidate", "kept unchanged as history"):
        assert part in scope, part
    # the measured figures and the maintainer's decision stay as they were written
    for part in ("the model answered 233 requests", "4.018 GB", "1,035.3 ms", "accepted the uncued return"):
        assert part in notes, part
    for text in (notes, flat(PACKAGE / "QUICKSTART.md"), flat(PACKAGE / "README.md"), flat(README)):
        lowered = text.lower()
        for claim in ("face recognition is supported", "recognition accuracy is", "ready for release",
                      "release-ready", "production-ready"):
            assert claim not in lowered, claim


def test_package_file_status_tracks_each_setup_across_a_dashboard_change() -> None:
    build = builder()
    identity = "a" * 64
    changed = "b" * 64
    a, b = record_a(code_identity=identity), record_b(code_identity=identity)
    for held in ((), (a,), (b,), (a, b)):
        for fingerprint in (identity, changed):
            current, history = build.chat_approvals(registry_text(*held), fingerprint)
            status = build.chat_file_status(current)
            for record, letter in ((a, "A"), (b, "B")):
                approved = record in held and fingerprint == identity
                assert (record.qualification_id in status) == approved
                assert (f"setup {letter} is pending" in status) != approved
                assert (record.qualification_id in history) == (record in held and not approved)


def test_the_packages_version_line_counts_a_record_only_for_the_build_it_names() -> None:
    build = builder()
    mine, other = "a" * 64, "b" * 64
    a, b = record_a(code_identity=mine), record_b(code_identity=mine)
    none = build.chat_support_line(registry_text(), mine)
    assert none.startswith("chat_support=experimental validation run only: this build has no approved chat setup")
    assert none.endswith("\n") and "Kept as history" not in none
    assert build.chat_support_line(b"", mine) == none  # a registry that is not there is no record either
    for setup, record in (("A", a), ("B", b)):  # one setup approved: the other is still said as pending
        line = build.chat_support_line(registry_text(record), mine)
        pending = "B" if setup == "A" else "A"
        assert line.startswith("chat_support=chat approval record(s) of this build as its registry states them, "
                               "each for exactly one setup: ")
        assert "as the runtime decides at each launch, where it checks the whole record again" in line
        assert re.search(rf"setup {setup} \([^)]*\): {record.qualification_id}", line), line
        assert re.search(rf"setup {pending} \([^)]*\): pending", line), line
        assert "In setup B face recognition and identity retention stay experimental" in line
    line = build.chat_support_line(registry_text(*both(code_identity=mine).values()), mine)
    assert "pending" not in line and a.qualification_id in line and b.qualification_id in line
    # THE STALE ASSUMPTION: the same sound records, carried by another build, approve nothing there. Listed as
    # history, never as this build's.
    stale = build.chat_support_line(registry_text(a, b), other)
    assert stale.startswith("chat_support=experimental validation run only: this build has no approved chat setup")
    head, kept = stale.split("Kept as history")
    assert a.qualification_id not in head and b.qualification_id not in head
    assert a.qualification_id in kept and b.qualification_id in kept
    # so are a withdrawn record, a pending one, one of no setup, and one filed under another id than its own
    for record in (dataclasses.replace(a, status=ca.QualificationStatus.WITHDRAWN),
                   dataclasses.replace(a, status=ca.QualificationStatus.PENDING),
                   dataclasses.replace(a, profile=""), dataclasses.replace(a, profile="core_chat")):
        line = build.chat_support_line(registry_text(record), mine)
        assert line.startswith("chat_support=experimental validation run only"), record
        assert record.qualification_id in line.split("Kept as history")[1]
    misfiled = registry_text(a).replace(b'qualification_id="' + a.qualification_id.encode(),
                                        b'qualification_id="chatqual-obs-20261224t999999z')
    assert build.chat_support_line(misfiled, mine).startswith("chat_support=experimental validation run only")
    # an id in a comment or a string that is no entry is no record at all
    commented = registry_text() + b'# "chatqual-synthetic-0001" was withdrawn\nX = "chatqual-other-0001"\n'
    assert build.chat_support_line(commented, mine) == none
    for text in (none, line, stale):  # the package's version text never claims what its tests forbid it to
        for claim in ("validated on", "admitted", "private", "redistribution"):
            assert claim not in text, claim


def test_the_version_line_never_counts_an_entry_that_does_not_state_a_whole_approval() -> None:
    """(The review of 24 December 2026.) The line listed an entry as this build's approval on four facts: its
    status, its setup, its build and its key. The reading's own PENDING proposal with the status flipped, an entry
    under the earlier criteria given a setup, one without a pass, a decision or its evidence: the runtime admits
    nothing by any of them, and VERSION said "approval record of this build". Each is now kept apart, as what it is."""
    build = builder()
    mine = "a" * 64
    a = record_a(code_identity=mine)
    whole = build.chat_support_line(a_registry(entry_text(a)), mine)
    assert a.qualification_id in whole.split("Kept as history")[0] and "setup A" in whole
    incomplete = [
        entry_text(a, without=("decision",)), entry_text(a, without=("criteria_passed",)),
        entry_text(a, without=("evidence_sha256",)), entry_text(a, without=("criteria_id",)),
        entry_text(dataclasses.replace(a, decision="")), entry_text(dataclasses.replace(a, decision="  ")),
        entry_text(dataclasses.replace(a, criteria_passed=False)),
        entry_text(dataclasses.replace(a, criteria_id=ca.LEGACY_CRITERIA_ID)),  # Check 23's kind, given a setup
        entry_text(dataclasses.replace(a, criteria_id=ca.SETUP_B.criteria_id)),  # the other setup's criteria
        entry_text(dataclasses.replace(a, evidence_sha256=a.evidence_sha256[:2])),  # one reading, no audit
        entry_text(dataclasses.replace(a, status=ca.QualificationStatus.PENDING)),  # the reading's own proposal
    ]
    for text in incomplete:
        line = build.chat_support_line(a_registry(text), mine)
        assert line.startswith("chat_support=experimental validation run only"), text
        head, kept = line.split("Kept as history")
        assert a.qualification_id not in head and a.qualification_id in kept
        # said as what it may be, never as "a record of another build" alone: it names this very build
        assert "or one that is not an approval: pending, withdrawn or incomplete" in kept
    # and the builder is never more generous than the runtime: whatever it counts, the runtime finds sound
    for record in (a, record_b(code_identity=mine)):
        (counted,) = [r for r in build.chat_records(a_registry(entry_text(record)))]
        assert counted["key"] == record.qualification_id and ca.record_problem(record) is None
    assert sorted(build.CHAT_EVIDENCE) == sorted(ca.EVIDENCE_NAMES)
    assert [(key, criteria) for key, _, _, criteria in build.CHAT_SETUPS] == [
        (profile.key, profile.criteria_id) for profile in ca.CHAT_PROFILES.values()]
    assert build.CHAT_REGISTRY_NAME == "CHAT_QUALIFICATIONS"


@pytest.mark.parametrize(("registry", "told"), [
    (b"not ( python", "does not parse"),
    (b"X = 1\n", "binds CHAT_QUALIFICATIONS 0 times"),
    (b"CHAT_QUALIFICATIONS = MappingProxyType({})\nCHAT_QUALIFICATIONS = MappingProxyType({})\n", "2 times"),
    (b"CHAT_QUALIFICATIONS = MappingProxyType(dict(a=1))\n", "is not one mapping written out in full"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"not-an-id": ChatQualification()})\n', "is not a record's id"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": make()})\n',
     "is not a plain ChatQualification(...)"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": mod.ChatQualification()})\n',
     "is not a plain ChatQualification(...)"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": ChatQualification("x")})\n',
     "is not a plain ChatQualification(...)"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": ChatQualification(**values)})\n',
     "is not a plain ChatQualification(...)"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": ChatQualification(profile=SETUP)})\n',
     "gives profile as something else than a text written out"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": ChatQualification(status=GOOD)})\n',
     "gives its status as something else than QualificationStatus.<NAME>"),
    (b'CHAT_QUALIFICATIONS = MappingProxyType({"chatqual-obs-20261224t100000z": ChatQualification(evidence_sha256=E)})\n',
     "gives its evidence as something else than pairs written out"),
])
def test_a_registry_that_the_builder_cannot_read_exactly_as_the_runtime_does_stops_the_build(registry: bytes,
                                                                                            told: str) -> None:
    """(The review of 24 December 2026.) The builder reads the registry's text; the runtime runs it. Wherever the
    two could differ, the build stops: it never guesses, and never files what it cannot read under "history"."""
    with pytest.raises(SystemExit) as stopped:
        builder().chat_support_line(registry, "a" * 64)
    assert str(stopped.value).startswith("STOP: ") and told in str(stopped.value)


def test_a_record_written_twice_or_outside_the_registry_stops_the_build() -> None:
    build = builder()
    mine = "a" * 64
    a = record_a(code_identity=mine)
    withdrawn = dataclasses.replace(a, status=ca.QualificationStatus.WITHDRAWN)
    twice = a_registry(entry_text(a), entry_text(withdrawn))  # Python keeps the last: the runtime sees WITHDRAWN
    with pytest.raises(SystemExit, match="writes the record chatqual-obs-20261224t100000z twice"):
        build.chat_support_line(twice, mine)
    drafts = registry_text() + ("_DRAFTS = {\n" + entry_text(a) + "}\n").encode()  # not the registry's mapping
    with pytest.raises(SystemExit, match="holds a record's id outside CHAT_QUALIFICATIONS"):
        build.chat_support_line(drafts, mine)


def test_the_built_package_carries_that_line_its_registry_and_its_own_runtime_identity() -> None:
    build = builder()
    _, members = build.package_members(0, worktree=True)
    version = members["VERSION"].decode().splitlines()
    (line,) = [entry for entry in version if entry.startswith("chat_support=")]
    (identity,) = [entry for entry in version if entry.startswith("runtime_identity=")]
    packaged = members[f"app/{build.CHAT_REGISTRY}"]
    application = {path[len("app/"):]: content for path, content in members.items() if path.startswith("app/")}
    # the identity the package states is the one the packaged runtime computes of itself, and the source's
    assert build.packaged_identity(application) == ca.code_identity()
    assert identity.split("=", 1)[1].split(" ", 1)[0] == ca.code_identity()
    # (25 December 2026) the line is made on the files as packaged: the owner's extension holds only for them
    assert line + "\n" == build.chat_support(packaged, ca.code_identity(), application)
    if not extended_setups():
        assert line + "\n" == build.chat_support_line(packaged, ca.code_identity())
    else:  # without the files nothing is shown to be extended, and the line would say pending
        assert build.chat_support_line(packaged, ca.code_identity()).startswith(
            "chat_support=experimental validation run only")
    assert packaged == (REPO / build.CHAT_REGISTRY).read_bytes()
    assert version.index(line) < len(version) - 1  # the line of what this revision verified stays the last
    # the builder imports nothing of the runtime: its copies of the two setups and of the identity's rule are equal
    assert [(key, letter, criteria) for key, letter, _, criteria in build.CHAT_SETUPS] == [
        (profile.key, profile.letter, profile.criteria_id) for profile in ca.CHAT_PROFILES.values()]
    assert (build.IDENTITY_SUFFIXES, build.CHAT_REGISTRY) == (
        ca.IDENTITY_SUFFIXES, "src/sentinel/" + ca.REGISTRY_FILE)


def test_no_line_of_the_built_version_says_of_a_setup_what_its_chat_support_line_does_not() -> None:
    """Release B (24 December 2026). The archive that registered setup B's approval still carried the wording of the
    build before the trial: the reasons of ten files said "both setups are pending" for this build, the reasons of
    the two guides said they describe both as pending, and nine files were said to belong to a build with which
    "neither setup has been measured", beside the same VERSION's chat_support line that names setup B's record.
    Whatever VERSION says of the two setups, anywhere, is what the registry holds for this build: a setup with an
    approval is never said to be pending or unmeasured, and each line that tells of the two setups names the record
    of an approved one and says of the other that it is pending."""
    build = builder()
    _, members = build.package_members(0, worktree=True)
    version = members["VERSION"].decode().splitlines()
    (support,) = [line for line in version if line.startswith("chat_support=")]
    others = [line for line in version if line != support]
    approved = current_records()
    extended = extended_setups()
    if any(approved.values()) or extended:
        for stale in ("both setups are pending", "both pending for this build", "both are pending for this build",
                      "Neither setup has been measured"):
            assert not [line[:80] for line in others if stale in line], stale
    told = [line for line in others if "two chat setups" in line]
    assert len(told) >= 12  # the eight application files, the guard, the launcher's check and start, the two guides
    for line in told:
        for key, letter, _, _ in build.CHAT_SETUPS:
            pending = re.search(rf"setup {letter}(?:'s chat)?(?: is)? pending", line)
            if approved[key]:
                assert all(rid in line for rid in approved[key]) and not pending, (letter, line[:80])
            elif key in extended:  # by the owner's extension: named with its record, never pending, never unsaid
                assert all(part in line for part in (*extended[key], "was not retested live")), (letter, line[:80])
                assert not pending and f"setup {letter} chat approved by" not in line, (letter, line[:80])
            else:
                assert pending and not any(rid in line for rid in sum(approved.values(), [])
                                           if re.search(rf"setup {letter}[^.;]*{rid}", line)), (letter, line[:80])
    # what the files were run with: the one measured run is named with its record, and nothing is said to be unmeasured
    ran = [line for line in others if line.startswith("changed_file_run_with=") and "Beta.2 fix19: synthetic records" in line]
    assert len(ran) >= 9
    for line in ran:
        for key, letter, _, _ in build.CHAT_SETUPS:
            if approved[key]:
                assert all(rid in line for rid in approved[key]), (letter, line[:80])
            elif key in extended:
                assert all(part in line for part in (*extended[key], "was not retested live")), (letter, line[:80])
            else:
                assert f"setup {letter} has not been measured" in line, (letter, line[:80])


def test_the_real_registry_is_read_as_its_text_states_it() -> None:
    build = builder()
    read = build.chat_records((REPO / build.CHAT_REGISTRY).read_bytes())
    stated = [{"key": rid, "id": record.qualification_id, "setup": record.profile, "status": record.status.name,
               "identity": record.code_identity, "criteria": record.criteria_id if record.profile else "",
               "passed": record.criteria_passed is True, "decided": bool(record.decision.strip()),
               "evidence": sorted(name for name, _ in record.evidence_sha256)} for rid, record in ca.registry().items()]
    # (an entry of the earlier form states no criteria of its own: the runtime's default for it is the earlier one)
    assert [{**entry, "criteria": entry["criteria"] if entry["setup"] else ""} for entry in read] == stated


@pytest.mark.parametrize("name", ["QUICKSTART.md", "README.md"])
def test_the_guides_say_that_nothing_a_tester_sets_stands_for_a_record(name: str) -> None:
    text = flat(PACKAGE / name)
    assert ("no option, file or setting of yours can change that" in text
            or "nothing you set can stand for one" in text), name


def test_the_guides_keep_face_recognition_experimental_beside_an_approved_chat() -> None:
    guide, notes = flat(PACKAGE / "QUICKSTART.md"), flat(NOTES)
    assert "The record covers **chat alone**. Face recognition and identity retention stay **experimental**" in guide
    assert "`--face-validation` and `--identity-retention`" in guide and "stays a **validation run**" in guide
    assert "It is always timed: never `--until-stopped`, never the trial swap rule" in guide
    for later in ("recognition accuracy", "false matches", "two people crossing", "occlusion",
                  "lost or reused tracks", "revocation"):
        assert later in notes, later  # recorded for beta.3, and claimed nowhere
