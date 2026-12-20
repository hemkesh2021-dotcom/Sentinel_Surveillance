#!/usr/bin/env python3
"""Checks, BEFORE anything is installed, that an installation archive is the one that was tested: its bytes, its
SHA-256 and the commit its own VERSION names. Standard library only; nothing is extracted, changed or downloaded.

    python3 -I -B packaging/verify_candidate.py ARCHIVE --record CANDIDATE.json
    python3 -I -B packaging/verify_candidate.py ARCHIVE --sha256 HEX --package-commit FULL_COMMIT [--bytes N]

Why (beta.2 fix15; the independent review of 20 December 2026, finding 9): an archive's file name carries the accepted
commit, the modification mark and the revision, and none of them changes when only tests change. Three archives of one
batch had the same file name and different contents; only the SHA-256 and VERSION's ``package_commit`` told them
apart. A file name therefore proves nothing here. ``packaging/build_archive.py --candidate-dir DIR`` writes the
archive into ``DIR/<full commit>/`` with ``CANDIDATE.json``, the record that binds the file name, the bytes, the
SHA-256 and the full tested commit; this program holds an archive against that record, or against values given by
hand, and refuses it on the first thing that differs:

- the file's size and SHA-256 (any changed byte, and any other archive of the same name);
- the archive's one top-level folder, and that ``<folder>/VERSION`` exists once, is a regular file of plausible size,
  begins with that folder's name and has exactly one ``package_commit=`` line, which names the expected commit in
  full (a record or a digest that was mixed up with another archive's);
- with a record: the record's own form, the file name it was made for, and the package name it states;
- a ``.sha256`` file beside the archive, when there is one, must name this file and this digest.

Exit 0 and one line ``CANDIDATE VERIFIED: ...`` only when everything holds; otherwise exit 1 and ``REFUSED: ...`` on
standard error. It says nothing about what the archive contains beyond that: the tested commit's own checks did.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path

SCHEMA = "sentinel-candidate/1"  # packaging/build_archive.py: CANDIDATE_SCHEMA (a test keeps them equal)
RECORD_NAME = "CANDIDATE.json"
MAX_ARCHIVE = 64 << 20  # a tester archive is about 1 MB; nothing larger is read
MAX_VERSION = 1 << 20
COMMIT = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")


class Refused(Exception):
    """Why this archive is not the tested candidate."""


def read_record(path: Path) -> dict:
    try:
        raw = path.read_bytes()
        record = json.loads(raw) if len(raw) <= 65536 else None
    except (OSError, ValueError) as error:
        raise Refused(f"the record {path} cannot be read ({type(error).__name__})") from None
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise Refused(f"{path} is not a candidate record of this form ({SCHEMA})")
    if (not isinstance(record.get("archive"), str) or not NAME.fullmatch(record["archive"])
            or not isinstance(record.get("package"), str) or not NAME.fullmatch(record["package"])
            or type(record.get("bytes")) is not int or record["bytes"] <= 0
            or not isinstance(record.get("sha256"), str) or not DIGEST.fullmatch(record["sha256"])
            or not isinstance(record.get("package_commit"), str) or not COMMIT.fullmatch(record["package_commit"])):
        raise Refused(f"{path} does not state a file name, a package name, a size, a SHA-256 and a full commit")
    return record


def package_commit_of(content: bytes) -> tuple[str, str]:
    """(the archive's one top-level folder, the commit its VERSION names), read from the archive's bytes in memory."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(content), mode="r:gz")
    except (tarfile.TarError, OSError, EOFError) as error:
        raise Refused(f"it is not a gzip-compressed tar archive ({type(error).__name__})") from None
    tops: set[str] = set()
    versions: list[tarfile.TarInfo] = []
    try:
        with archive:
            for member in archive:
                parts = member.name.split("/")
                if member.name.startswith("/") or ".." in parts or not parts[0]:
                    raise Refused(f"it holds a member outside its own folder ({member.name[:80]!r})")
                tops.add(parts[0])
                if len(parts) == 2 and parts[1] == "VERSION":
                    versions.append(member)
            if len(tops) != 1:
                raise Refused(f"it has {len(tops)} top-level folders, not one")
            (top,) = tops
            if len(versions) != 1 or not versions[0].isreg() or not 0 < versions[0].size <= MAX_VERSION:
                raise Refused(f"it has no single regular file {top}/VERSION")
            handle = archive.extractfile(versions[0])
            text = handle.read(MAX_VERSION + 1).decode("utf-8", "replace") if handle is not None else ""
    except (tarfile.TarError, OSError, EOFError) as error:
        raise Refused(f"its contents cannot be read ({type(error).__name__})") from None
    lines = text.splitlines()
    if not lines or lines[0] != top:
        raise Refused(f"its VERSION does not begin with its own folder's name ({top})")
    named = [line[len("package_commit="):] for line in lines if line.startswith("package_commit=")]
    if len(named) != 1 or not COMMIT.fullmatch(named[0]):
        raise Refused("its VERSION does not name one full package_commit (a build of a working tree, or none)")
    return top, named[0]


def verify(archive: Path, *, sha256: str, package_commit: str, size: int | None = None, record: dict | None = None) -> str:
    """The line that says the archive is the candidate; raises ``Refused`` with the first thing that differs."""
    if record is not None and archive.name != record["archive"]:
        raise Refused(f"the record is for a file named {record['archive']}, and this file is named {archive.name}")
    try:
        if not archive.is_file():
            raise Refused(f"{archive} is not a file")
        if archive.stat().st_size > MAX_ARCHIVE:
            raise Refused(f"{archive} is larger than any tester archive ({archive.stat().st_size} bytes)")
        content = archive.read_bytes()
    except OSError as error:
        raise Refused(f"{archive} cannot be read ({type(error).__name__})") from None
    if size is not None and len(content) != size:
        raise Refused(f"it has {len(content)} bytes, and the tested candidate has {size}: ANOTHER ARCHIVE, whatever its name")
    digest = hashlib.sha256(content).hexdigest()
    if digest != sha256:
        raise Refused(f"its SHA-256 is {digest}, and the tested candidate's is {sha256}: ANOTHER ARCHIVE, or a changed "
                      "one, whatever its name")
    top, commit = package_commit_of(content)
    if commit != package_commit:
        raise Refused(f"its VERSION says package_commit={commit}, and the tested commit is {package_commit}: the digest "
                      "given belongs to another build")
    if record is not None and top != record["package"]:
        raise Refused(f"its folder is {top}, and the record's package is {record['package']}")
    beside = archive.with_name(archive.name + ".sha256")
    if beside.is_file():
        try:
            words = beside.read_text(encoding="utf-8", errors="replace").split()
        except OSError:
            words = []
        if words[:2] != [digest, archive.name]:
            raise Refused(f"{beside.name} beside it does not name this file with this digest")
    return (f"CANDIDATE VERIFIED: {archive.name} ({len(content)} bytes) sha256 {digest} package_commit {commit} "
            f"package {top}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--record", type=Path, help=f"the candidate record ({RECORD_NAME}) written when the archive was built")
    parser.add_argument("--sha256", help="the tested candidate's SHA-256 (64 hexadecimal characters)")
    parser.add_argument("--package-commit", help="the tested commit, in full (40 hexadecimal characters)")
    parser.add_argument("--bytes", type=int, default=None, help="the tested candidate's size")
    args = parser.parse_args(argv)
    try:
        if args.record is not None:
            if args.sha256 or args.package_commit or args.bytes is not None:
                parser.error("give --record, or --sha256 with --package-commit: not both")
            record = read_record(args.record)
            line = verify(args.archive, sha256=record["sha256"], package_commit=record["package_commit"],
                          size=record["bytes"], record=record)
        else:
            if not args.sha256 or not args.package_commit:
                parser.error("give --record, or --sha256 with --package-commit")
            if not DIGEST.fullmatch(args.sha256) or not COMMIT.fullmatch(args.package_commit):
                raise Refused("--sha256 is 64 and --package-commit 40 lowercase hexadecimal characters: a shortened "
                              "commit or digest proves nothing")
            line = verify(args.archive, sha256=args.sha256, package_commit=args.package_commit, size=args.bytes)
    except Refused as why:
        print(f"REFUSED: {why}. Do not install this archive.", file=sys.stderr)
        return 1
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
