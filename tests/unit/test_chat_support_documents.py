"""Beta.2 fix16: what the guides, the package's version text and the command's help say of visual chat is what the
build's registry of chat qualification records says, and nothing more.

The registry (``sentinel.scene.chat_qualifications``) is the one source. This build's is empty, so every document
must say that chat from this build is an experimental validation run, and none may name a record or call chat
supported on this build. The day a record is added, this test asks every one of them to name it: a document cannot
be left behind, in either direction.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sentinel.scene import chat_admission as ca

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "packaging" / "beta-install"
NOTES = REPO / "docs" / "RELEASE_NOTES_v2.0.0-beta.2.md"
RECORD_ID = re.compile(r"chatqual-[a-z0-9][a-z0-9-]{2,60}")


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def builder():
    import beta_install_fixture

    return beta_install_fixture.build_archive


def sound_records() -> list[str]:
    return [rid for rid, record in sorted(ca.registry().items())
            if record.qualification_id == rid and ca.record_problem(record) is None]


def test_every_document_says_of_chat_what_the_registry_says() -> None:
    build = builder()
    guide, readme, launcher = flat(PACKAGE / "QUICKSTART.md"), flat(PACKAGE / "README.md"), flat(PACKAGE / "start.sh")
    notes = flat(NOTES) if NOTES.exists() else ""
    line = build.chat_support_line((REPO / build.CHAT_REGISTRY).read_bytes())
    written = guide + " " + readme + " " + launcher + " " + notes
    records = sound_records()
    if not records:  # this build
        assert ("This package's build carries no chat qualification record: every launch of chat from it is an "
                "experimental validation run**") in guide
        assert "**this package's build carries no chat qualification record**" in readme
        assert "this build carries no such record, so every launch of chat # from it is a validation run." in launcher
        assert line.startswith("chat_support=experimental validation run only: this build carries no chat "
                               "qualification record")
        assert "this build carries no chat qualification record" in ca.support_statement()
        assert RECORD_ID.findall(written) == []  # no record's id is written anywhere: none exists
        for claim in ("chat is supported on this build", "chat is supported in this build",
                      "this build is qualified for chat", "chat is admitted in this build"):
            assert claim not in written.lower(), claim
        if notes:
            assert "carries no chat qualification record" in notes
    else:  # a build whose registry holds a sound record: every document names it, and none says there is none
        for rid in records:
            for name, text in (("QUICKSTART.md", guide), ("README.md", readme), ("VERSION", line),
                               ("the help", ca.support_statement()), ("the release notes", notes)):
                assert rid in text, (rid, name)
        assert "carries no chat qualification record" not in written + line


def test_the_packages_version_line_is_read_from_the_registry_as_it_is_packaged() -> None:
    build = builder()
    none = build.chat_support_line(b"CHAT_QUALIFICATIONS: Mapping[str, ChatQualification] = MappingProxyType({})\n")
    assert none.startswith("chat_support=experimental validation run only:") and none.endswith("\n")
    assert build.chat_support_line(b"") == none  # a registry that is not there is no record either
    held = build.chat_support_line(
        b'CHAT_QUALIFICATIONS = MappingProxyType({\n    "chatqual-synthetic-0001": ChatQualification(\n'
        b'        qualification_id="chatqual-synthetic-0001",\n    ),\n'
        b'    "chatqual-synthetic-0002":\n        ChatQualification(\n    ),\n})\n')
    assert held.startswith("chat_support=chat qualification record(s) in this build: chatqual-synthetic-0001, "
                           "chatqual-synthetic-0002. ")
    assert "only in a launch that one of them covers exactly" in held and "as the runtime decides at each launch" in held
    # an id in a comment or a string that is no entry is no record
    assert build.chat_support_line(b'# "chatqual-synthetic-0001" was withdrawn\nX = "chatqual-other-0001"\n') == none
    for text in (none, held):  # the package's version text never claims what its tests forbid it to
        for claim in ("validated on", "admitted", "private", "redistribution"):
            assert claim not in text, claim


def test_the_built_package_carries_that_line_and_the_registry_it_was_read_from() -> None:
    build = builder()
    _, members = build.package_members(0, worktree=True)
    version = members["VERSION"].decode().splitlines()
    (line,) = [entry for entry in version if entry.startswith("chat_support=")]
    packaged = members[f"app/{build.CHAT_REGISTRY}"]
    assert line + "\n" == build.chat_support_line(packaged)
    assert packaged == (REPO / build.CHAT_REGISTRY).read_bytes()
    assert version.index(line) < len(version) - 1  # the line of what this revision verified stays the last


@pytest.mark.parametrize("name", ["QUICKSTART.md", "README.md"])
def test_the_guides_say_that_nothing_a_tester_sets_stands_for_a_record(name: str) -> None:
    text = flat(PACKAGE / name)
    assert ("no option, file or setting of yours can change that" in text
            or "nothing you set can stand for one" in text), name
