"""Beta.2 fix15: which archive is the candidate (the independent review of 20 December 2026, finding 9).

Three archives of fix14 had one file name (``sentinel-personal-beta-949da67-mod84a87b2-r10.tar.gz``: built from three
commits that differ in tests only, so the name's parts are the same) and different contents; only the SHA-256 and
``package_commit`` in VERSION told them apart. Here: the builder writes a candidate into a folder named by its full
commit, with a record that binds the file name, the bytes, the SHA-256 and that commit, and never replaces one; and
``packaging/verify_candidate.py`` refuses, before anything is installed, an archive whose digest or whose
``package_commit`` is another's, however it is named. Synthetic archives, and the real builder on this checkout.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
VERIFY = REPO / "packaging/verify_candidate.py"
NAME = "sentinel-personal-beta-949da67-mod84a87b2-r10"  # the name the three fix14 archives shared
COMMITS = {"first": "67e7c8b" + "0" * 33, "second": "cb4eb58" + "1" * 33, "tested": "f50fd76" + "2" * 33}


def an_archive(commit: str, *, name: str = NAME, version: str | None = None,
               members: dict[str, bytes] | None = None) -> bytes:
    """A small archive of the builder's shape: one folder, VERSION with its name and ``package_commit``.
    ``members``: further members by their whole names in the archive (for one that lies outside the folder)."""
    held = {f"{name}/VERSION": (version if version is not None else f"{name}\npackage_commit={commit}\n").encode(),
            f"{name}/start.sh": b"#!/bin/bash\n", **(members or {})}
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(held):
            info = tarfile.TarInfo(path)
            info.size = len(held[path])
            archive.addfile(info, io.BytesIO(held[path]))
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode="wb", mtime=0, filename="") as out:
        out.write(raw.getvalue())
    return packed.getvalue()


def record_of(content: bytes, commit: str, name: str = NAME) -> dict:
    return {"schema": "sentinel-candidate/1", "archive": f"{name}.tar.gz", "package": name, "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(), "package_commit": commit}


def verify(*arguments: object) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-B", str(VERIFY), *map(str, arguments)], capture_output=True,
                          text=True, timeout=60)


def placed(folder: Path, content: bytes, record: dict | None = None, name: str = NAME) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}.tar.gz"
    target.write_bytes(content)
    if record is not None:
        (folder / "CANDIDATE.json").write_text(json.dumps(record))
    return target


def test_the_tested_archive_is_verified_by_its_record_and_by_values_given_by_hand(tmp_path: Path) -> None:
    content = an_archive(COMMITS["tested"])
    target = placed(tmp_path / "a folder with spaces", content, record_of(content, COMMITS["tested"]))
    digest = hashlib.sha256(content).hexdigest()
    expected = (f"CANDIDATE VERIFIED: {NAME}.tar.gz ({len(content)} bytes) sha256 {digest} package_commit "
                f"{COMMITS['tested']} package {NAME}\n")
    by_record = verify(target, "--record", target.with_name("CANDIDATE.json"))
    assert (by_record.returncode, by_record.stdout, by_record.stderr) == (0, expected, "")
    by_hand = verify(target, "--sha256", digest, "--package-commit", COMMITS["tested"], "--bytes", len(content))
    assert (by_hand.returncode, by_hand.stdout) == (0, expected)
    assert verify(target, "--sha256", digest, "--package-commit", COMMITS["tested"]).returncode == 0  # the size is optional


def test_three_archives_of_one_name_are_told_apart_and_only_the_tested_one_is_accepted(tmp_path: Path) -> None:
    """The review's finding, as it was: one file name, three commits. The record of the tested one accepts that one
    alone; each stale archive is refused by its digest; and a stale archive's own digest, given by mistake with the
    tested commit, is refused by what its VERSION says."""
    archives = {which: an_archive(commit) for which, commit in COMMITS.items()}
    assert len({hashlib.sha256(content).hexdigest() for content in archives.values()}) == 3
    record = record_of(archives["tested"], COMMITS["tested"])
    (tmp_path / "CANDIDATE.json").write_text(json.dumps(record))
    for which, content in archives.items():
        target = placed(tmp_path / which, content)
        assert target.name == f"{NAME}.tar.gz"  # the same name, every time
        done = verify(target, "--record", tmp_path / "CANDIDATE.json")
        if which == "tested":
            assert done.returncode == 0 and done.stdout.startswith("CANDIDATE VERIFIED:")
            continue
        assert done.returncode == 1 and done.stdout == ""
        assert "ANOTHER ARCHIVE" in done.stderr and "Do not install this archive." in done.stderr
        mixed = verify(target, "--sha256", hashlib.sha256(content).hexdigest(), "--package-commit", COMMITS["tested"])
        assert mixed.returncode == 1 and mixed.stdout == ""
        assert (f"its VERSION says package_commit={COMMITS[which]}, and the tested commit is {COMMITS['tested']}"
                in mixed.stderr)


def test_a_changed_byte_a_forged_sidecar_and_a_renamed_file_are_refused(tmp_path: Path) -> None:
    content = an_archive(COMMITS["tested"])
    record = record_of(content, COMMITS["tested"])
    tampered = bytearray(content)
    tampered[len(tampered) // 2] ^= 0x01
    target = placed(tmp_path / "tampered", bytes(tampered), record)
    done = verify(target, "--record", target.with_name("CANDIDATE.json"))
    assert done.returncode == 1 and "its SHA-256 is" in done.stderr
    # a .sha256 beside it that was rewritten to match the tampered bytes does not help: the record decides
    target.with_name(target.name + ".sha256").write_text(f"{hashlib.sha256(bytes(tampered)).hexdigest()}  {target.name}\n")
    assert verify(target, "--record", target.with_name("CANDIDATE.json")).returncode == 1
    # appended bytes: another size
    longer = placed(tmp_path / "longer", content + b"\0", record)
    done = verify(longer, "--record", longer.with_name("CANDIDATE.json"))
    assert done.returncode == 1 and f"it has {len(content) + 1} bytes, and the tested candidate has {len(content)}" in done.stderr
    # the right bytes under another name: the record names its file
    other = placed(tmp_path / "renamed", content, record, name="something-else")
    done = verify(other, "--record", other.with_name("CANDIDATE.json"))
    assert done.returncode == 1 and "the record is for a file named" in done.stderr
    # the right archive with a sidecar that names another digest: said, not passed over
    good = placed(tmp_path / "good", content, record)
    good.with_name(good.name + ".sha256").write_text(f"{'0' * 64}  {good.name}\n")
    done = verify(good, "--record", good.with_name("CANDIDATE.json"))
    assert done.returncode == 1 and ".sha256 beside it does not name this file with this digest" in done.stderr
    good.with_name(good.name + ".sha256").write_text(f"{record['sha256']}  {good.name}\n")
    assert verify(good, "--record", good.with_name("CANDIDATE.json")).returncode == 0


@pytest.mark.parametrize("why, version", [
    ("no package_commit line", f"{NAME}\naccepted_code_commit=x\n"),
    ("two package_commit lines", f"{NAME}\npackage_commit={COMMITS['tested']}\npackage_commit={COMMITS['first']}\n"),
    ("a working tree's build", f"{NAME}\npackage_commit={COMMITS['tested']} (working tree, not a release)\n"),
    ("a shortened commit", f"{NAME}\npackage_commit=f50fd76\n"),
    ("another folder's name first", f"another-name\npackage_commit={COMMITS['tested']}\n"),
])
def test_an_archive_whose_version_does_not_name_one_full_commit_is_refused(tmp_path: Path, why: str, version: str) -> None:
    content = an_archive(COMMITS["tested"], version=version)
    target = placed(tmp_path, content)
    done = verify(target, "--sha256", hashlib.sha256(content).hexdigest(), "--package-commit", COMMITS["tested"])
    assert done.returncode == 1 and done.stderr.startswith("REFUSED: its VERSION"), (why, done.stderr)


def test_what_is_not_an_archive_or_not_a_record_is_refused_and_nothing_is_ever_extracted(tmp_path: Path) -> None:
    content = an_archive(COMMITS["tested"])
    digest = hashlib.sha256(content).hexdigest()
    target = placed(tmp_path, content, record_of(content, COMMITS["tested"]))
    before = sorted(path.name for path in tmp_path.iterdir())
    text = tmp_path / "notes.tar.gz"
    text.write_text("not an archive")
    done = verify(text, "--sha256", hashlib.sha256(b"not an archive").hexdigest(), "--package-commit", COMMITS["tested"])
    assert done.returncode == 1 and "not a gzip-compressed tar archive" in done.stderr
    assert verify(tmp_path / "missing.tar.gz", "--sha256", digest, "--package-commit", COMMITS["tested"]).returncode == 1
    assert verify(target, "--sha256", digest[:12], "--package-commit", COMMITS["tested"]).returncode == 1  # shortened
    assert verify(target, "--sha256", digest, "--package-commit", "f50fd76").returncode == 1
    for broken in ("{", json.dumps({"schema": "other"}), json.dumps({**record_of(content, COMMITS["tested"]), "bytes": "many"}),
                   json.dumps({**record_of(content, COMMITS["tested"]), "package_commit": "f50fd76"})):
        (tmp_path / "CANDIDATE.json").write_text(broken)
        done = verify(target, "--record", tmp_path / "CANDIDATE.json")
        assert done.returncode == 1 and done.stderr.startswith("REFUSED: ")
    assert verify(target).returncode == 2 and verify(target, "--record", "x", "--sha256", digest).returncode == 2
    text.unlink()
    for members, why in (({"another-folder/file": b"1"}, "top-level folders, not one"),
                         ({f"{NAME}/../escape": b"1"}, "a member outside its own folder")):
        bad = an_archive(COMMITS["tested"], members=members)
        other = tmp_path / "bad.tar.gz"
        other.write_bytes(bad)
        done = verify(other, "--sha256", hashlib.sha256(bad).hexdigest(), "--package-commit", COMMITS["tested"])
        assert done.returncode == 1 and why in done.stderr, done.stderr
        other.unlink()
    assert sorted(path.name for path in tmp_path.iterdir()) == before  # nothing was unpacked or left beside it


def test_the_builder_writes_a_candidate_into_its_commits_own_folder_and_never_replaces_one(tmp_path: Path) -> None:
    """The real builder on this checkout's HEAD. ``--candidate-dir`` gives ``<dir>/<full commit>/`` with the archive,
    its .sha256 and CANDIDATE.json; the same commit built again is found identical and nothing is rewritten; another
    archive under the same commit's name is refused; ``--out`` alone is what it always was (existing consumers)."""
    import beta_install_fixture

    build = beta_install_fixture.build_archive
    import importlib.util

    spec = importlib.util.spec_from_file_location("verify_candidate", VERIFY)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    assert build.CANDIDATE_SCHEMA == checker.SCHEMA and build.CANDIDATE_RECORD == checker.RECORD_NAME
    head = build.git("rev-parse", "HEAD").decode().strip()
    plain = build.build(tmp_path / "plain", build.DEFAULT_REVISION)  # as before: one archive and its .sha256
    assert sorted(path.name for path in (tmp_path / "plain").iterdir()) == [plain.name, plain.name + ".sha256"]
    candidates = tmp_path / "candidates with spaces"
    folder = build.record_candidate(plain, candidates)
    assert folder == candidates / head and len(head) == 40
    record = json.loads((folder / "CANDIDATE.json").read_text())
    content = plain.read_bytes()
    assert record == {"schema": "sentinel-candidate/1", "archive": plain.name, "package": plain.name[:-len(".tar.gz")],
                      "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "package_commit": head,
                      "modification_mark": record["modification_mark"], "revision": build.DEFAULT_REVISION,
                      "files": record["files"]}
    assert plain.name.split("-mod")[1].startswith(record["modification_mark"][:7]) and record["files"] > 100
    assert (folder / plain.name).read_bytes() == content
    assert sorted(path.name for path in folder.iterdir()) == ["CANDIDATE.json", plain.name, plain.name + ".sha256"]
    assert all(not path.stat().st_mode & 0o222 for path in folder.iterdir())  # read-only: a candidate is not edited
    done = verify(folder / plain.name, "--record", folder / "CANDIDATE.json")
    assert done.returncode == 0 and f"package_commit {head}" in done.stdout, done.stderr
    # the same commit built a second time: the same bytes, found identical, nothing rewritten
    stamps = {path.name: path.stat().st_mtime_ns for path in folder.iterdir()}
    again = build.build(tmp_path / "again", build.DEFAULT_REVISION)
    assert again.read_bytes() == content and build.record_candidate(again, candidates) == folder
    assert {path.name: path.stat().st_mtime_ns for path in folder.iterdir()} == stamps
    # another archive of the same name for the same commit is not put in its place
    forged = tmp_path / "forged" / plain.name
    forged.parent.mkdir()
    forged.write_bytes(content + b"\0")
    with pytest.raises(SystemExit) as stop:
        build.record_candidate(forged, candidates)
    assert "already holds another archive" in str(stop.value) and (folder / plain.name).read_bytes() == content
    assert plain.read_bytes() == content  # and the archive in --out was never touched
