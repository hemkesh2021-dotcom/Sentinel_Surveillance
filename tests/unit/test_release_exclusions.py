"""Beta.2 fix19: what the tester package must not hold, checked on the package as it is built.

- No private option: no owner-gallery option, no Keychain helper, and no path of a developer's machine (a home
  directory, a mounted volume, a user's folder).
- Registry isolation: the registry of chat qualification records is packaged exactly as the source holds it; the
  synthetic approvals that this repository's tests build (``tests/support/chat_approvals.py`` and the launcher
  tests' stand-in answers) exist in test code only: none of their ids is in any packaged file, no test file is
  packaged, and placing them in a registry in memory changes nothing the packaged build says of itself.

The package is built from the working files here (as the package's other tests build it); the same holds for an
archive built from a commit, whose members are the same files.
"""

from __future__ import annotations

import re

from chat_approvals import RID_A, RID_B, both

from sentinel.scene import chat_admission as ca

# A path of somebody's machine at the start of a path (not ``sentinel/media/...``, the package's own folder, and
# not the path of an address): /home/<name>, /media/<name>, /Users/<name>.
MACHINE_PATH = re.compile(r"(?:^|(?<=[\s\"'=:(\[,]))/(?:home|media|Users)/[A-Za-z0-9_.-]+")
PRIVATE = re.compile(r"keychain|owner[-_ ]gallery|find-generic-password|829275d", re.IGNORECASE)
# the ids of this repository's synthetic approvals: the helpers' two, the launcher tests' two, and "synthetic" ones
SYNTHETIC_ID = re.compile("|".join(map(re.escape, sorted({RID_A, RID_B, "chatqual-obs-20261224t100000z",
                                                          "chatqual-obs-20261224t120000z"})))
                          + r"|chatqual-synthetic-[a-z0-9-]+")
CHECK_23 = "chatqual-obs-20261223t153101z"
CHECK_24 = "chatqual-obs-20261224t151503z"


def package() -> tuple[object, dict[str, bytes]]:
    import beta_install_fixture

    build = beta_install_fixture.build_archive
    return build, build.package_members(0, worktree=True)[1]


def test_the_package_holds_no_private_option_no_keychain_helper_and_no_machine_path() -> None:
    _, members = package()
    assert len(members) > 100  # the whole package was looked at
    for path, content in members.items():
        assert not PRIVATE.search(path), path
        text = content.decode("utf-8", errors="replace")
        assert not PRIVATE.search(text), (path, PRIVATE.search(text).group(0))
        found = MACHINE_PATH.search(text)
        assert found is None, (path, found.group(0))


def test_the_packaged_registry_is_the_source_s_and_no_synthetic_approval_is_packaged() -> None:
    build, members = package()
    packaged = members[f"app/{build.CHAT_REGISTRY}"].decode()
    assert [record["key"] for record in build.chat_records(packaged.encode())] == list(ca.registry()) == [CHECK_23, CHECK_24]
    for path, content in members.items():
        assert not path.startswith(("tests/", "app/tests/")) and "/tests/" not in path, path  # no test code at all
        found = SYNTHETIC_ID.search(content.decode("utf-8", errors="replace"))
        assert found is None, (path, found.group(0))
    # the synthetic approvals exist, and would approve both setups of a build that carried them ...
    synthetic = both(code_identity=ca.code_identity())
    assert all(SYNTHETIC_ID.fullmatch(rid) for rid in synthetic)
    said = ca.support_statement(synthetic)
    assert ") is pending:" not in said and all(rid in said for rid in synthetic)
    # ... and saying so of them changes nothing the build says of itself: its own registry is read each time
    assert set(ca.registry()) == {CHECK_23, CHECK_24} and not set(synthetic) & set(ca.registry())
    statement, old = ca.support_statement().split("Kept as history")
    assert "setup A (" in statement and "setup B (" in statement and statement.count(") is pending:") == 1
    # (25 December 2026) setup B's chat rests on the owner's extension of the record of 24 December, said as that
    assert f"is supported for chat by the owner-approved extension chatext-obs-20261224t151503z-20261225 of {CHECK_24}" in statement
    assert "is approved for chat by" not in statement and "was not retested live" in statement
    assert CHECK_23 in old and CHECK_24 not in old and CHECK_23 not in statement
    (line,) = [entry for entry in members["VERSION"].decode().splitlines() if entry.startswith("chat_support=")]
    assert line.startswith("chat_support=supported by the owner's extension of a measured chat approval, said as an "
                           "extension and never as an approval record of this build: ")
    current, history = line.split("Kept as history")
    assert "setup A (" in current and "setup B (" in current and current.count("): pending") == 1
    assert f"): supported by extension chatext-obs-20261224t151503z-20261225 of {CHECK_24}" in current
    assert "THIS BUILD WAS NOT RETESTED LIVE" in current
    assert CHECK_23 in history and CHECK_24 not in history and CHECK_23 not in current
    # Render this same registry against the earlier, matching identity as a positive control.
    then = build.chat_support_line(packaged.encode(), ca.registry()[CHECK_24].code_identity)
    prior, historical = then.split("Kept as history")
    assert f"): {CHECK_24}" in prior and "identity retention stay experimental" in prior
    assert CHECK_23 in historical and CHECK_23 not in prior and CHECK_24 not in historical
    assert not SYNTHETIC_ID.search(line)
