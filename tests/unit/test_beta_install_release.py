"""The tester package as a public pre-release asset (session 116, part 48): its licence, its notices, its entry page,
the installation issue form and the version it names.

Documents and the builder's output only: nothing is installed, downloaded, built or launched here. A pass says the
files say what they must and name what the manifests pin; it says nothing about any licence's meaning.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from shutil import copytree

from beta_install_fixture import REPO, build_archive

PACKAGE = REPO / "packaging/beta-install"
ISSUES = "https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/issues/new?template=installation-issue.md"


def flat(path: Path) -> str:
    return " ".join(path.read_text().split())


def pins() -> dict[str, str]:
    found: dict[str, str] = {}
    for name in ("requirements-pypi.txt", "requirements-jetson.txt"):
        for match in re.finditer(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", (PACKAGE / "manifest" / name).read_text(), re.M):
            found[match.group(1)] = match.group(2)
    return found


def test_the_archive_carries_the_repositorys_security_policy_unchanged() -> None:
    _, members = build_archive.package_members(build_archive.DEFAULT_REVISION, worktree=True)
    policy = (REPO / "SECURITY.md").read_bytes()
    assert members["SECURITY.md"] == policy
    assert f"{hashlib.sha256(policy).hexdigest()}  SECURITY.md" in members["SHA256SUMS"].decode().splitlines()
    assert not (PACKAGE / "SECURITY.md").exists()  # one policy file, the repository's, put in by the builder


def test_the_readme_and_the_quickstart_point_private_security_reports_to_the_policy() -> None:
    policy = "https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/blob/master/SECURITY.md"
    _, members = build_archive.package_members(build_archive.DEFAULT_REVISION, worktree=True)
    for document in ("README.md", "QUICKSTART.md"):
        reporting = members[document].decode().split("Reporting a problem\n", 1)[1].split("\n## ", 1)[0]
        assert "privately" in reporting and "`SECURITY.md`" in reporting, document
        assert f"]({policy})" in reporting, document
        assert ISSUES in reporting, document


def test_the_archive_carries_the_repositorys_licence_and_says_what_it_does_not_cover() -> None:
    name, members = build_archive.package_members(build_archive.DEFAULT_REVISION, worktree=True)
    assert members["LICENSE"] == (REPO / "LICENSE").read_bytes()
    assert b"Permission is hereby granted, free of charge" in members["LICENSE"]
    for document in ("README.md", "QUICKSTART.md", "THIRD_PARTY_NOTICES.md"):
        assert document in members, document
    assert not (PACKAGE / "LICENSE").exists()  # one licence file, the repository's; the builder puts it in
    version = members["VERSION"].decode()
    assert "status=experimental tester pre-release; validates and admits nothing; not accepted for production\n" in version
    assert "license=MIT for the files in this package (LICENSE, sha256 " in version
    # nothing third-party is inside: the archive is text the project wrote, plus the licence
    assert all(b"\0" not in content for content in members.values())
    assert not [path for path in members if re.search(r"\.(whl|gguf|pt|onnx|engine|h5|so|deb|tar|gz|zip)$", path)]
    # no file still calls the package private or forbids passing it on
    for path, content in members.items():
        if path.startswith("app/") or path == "SHA256SUMS":
            continue
        text = " ".join(content.decode().split())
        for gone in ("not for redistribution", "for the maintainer's testers only", "Private, for"):
            assert gone not in text, (path, gone)


def test_the_notices_name_every_pinned_package_and_every_download_with_its_source() -> None:
    notices = (PACKAGE / "THIRD_PARTY_NOTICES.md").read_text()
    rows = dict(re.findall(r"^\| ([A-Za-z0-9_.-]+) \| ([0-9][^ |]*) \| [^|]+ \|$", notices, re.M))
    pinned = pins()
    assert len(pinned) == 95 and rows == pinned  # every pin with its version, and no package that is not pinned
    agpl = {name for name in rows if re.search(rf"^\| {re.escape(name)} \| [^|]+ \| AGPL-3\.0 \|$", notices, re.M)}
    assert agpl == {"ultralytics", "ultralytics-thop"}
    assets = json.loads((PACKAGE / "manifest/assets.json").read_text())["assets"]
    for asset in assets:
        if asset["kind"] == "download":
            assert Path(asset["path"]).name in notices, asset["id"]
            assert asset["revision"] in notices, asset["id"]
        elif "commit" in asset:
            assert asset["commit"] in notices and asset["repo"] in notices, asset["id"]
    said = " ".join(notices.split())
    for statement in ("**None of what is listed here is inside this package.**",
                      "It grants no permission, changes no licence and is not legal advice",
                      "GNU Affero General Public License version 3", "https://www.ultralytics.com/license",
                      "LFM Open License v1.0", "10 million US dollars", "This package does not redistribute the files.",
                      "NVIDIA's software licence agreements", "The package contains none of them and downloads none of them",
                      "License types will be inherited when you intend to utilize those models.",
                      "https://pypi.jetson-ai-lab.io/jp6/cu126", "https://github.com/ggml-org/llama.cpp"):
        assert statement in said, statement
    # the manifest's own licence words agree with the notices
    by_id = {asset["id"]: asset for asset in assets}
    assert by_id["detector_weights"]["license"].startswith("AGPL-3.0")
    assert by_id["scene_model"]["license"].startswith("LFM Open License v1.0")
    assert by_id["llama_server"]["license"] == "MIT" and by_id["face_detector"]["license"].startswith("MIT")


def test_the_entry_page_says_what_ran_what_did_not_and_what_a_tester_supplies() -> None:
    page = flat(PACKAGE / "README.md")
    for statement in (
            "**Start with [`QUICKSTART.md`](QUICKSTART.md).**",
            "**Experimental, and it validates nothing.**",
            "**The default check and launch refuse on your device.**",
            "Revision 5 of this package completed a camera-free build rehearsal on the reference device",
            "were checked offline with tests, temporary directories, stand-ins and a browser.",
            "A separate 30-minute trial covered Setup B chat on the same runtime at `7c0fa5c`.",
            "The three cued questions finished normally.",
            "Two other questions were interrupted by real cases. The maintainer accepted those timing deviations.",
            "It has had no live launch since registration.",
            "A trial on another Jetson remains outstanding.",
            "**Stock JetPack is unverified.**", "NOT VERIFIED", "`--accept-unverified-platform`",
            "**Device resource validation is pending.**",
            "**A new installation starts core monitoring, and nobody is enrolled for it.**",
            "Only for face recognition: your enrollment (photos of yourself, sealed with your own passphrase)",
            "Earlier revision 10 builds ran core monitoring on the reference Jetson",
            "**yes, only after you type START**", "**yes: reads your photos and writes your sealed enrollment**",
            "ssh -N -o ExitOnForwardFailure=yes -L 18090:127.0.0.1:18090 <user>@<jetson>",
            "http://127.0.0.1:18090/dashboard", "Ctrl-C once, or `bash stop.sh`",
            "see `LICENSE`, the repository's own licence file, at the top of the archive",
            "[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)", "AGPL-3.0",
            "experimental pre-release **v2.0.0-beta.2** of Sentinel (application version `2.0.0b2`)",
            "**The beta name is a release designation, not a validation result.**",
            "**The issue tracker is public.**", ISSUES):
        assert statement in page, statement
    for claim in ("validated on", "works on any", "supported on stock", "has been admitted"):
        assert claim not in page, claim
    guide = flat(PACKAGE / "QUICKSTART.md")
    assert "## 15. Licences" in guide and ISSUES in guide and "**The tracker is public.**" in guide
    assert "An experimental tester pre-release (Sentinel v2.0.0-beta.2, application version `2.0.0b2`)" in guide
    assert "**The beta name is a release designation, not a validation result.**" in guide
    assert "https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases" in guide


def test_the_issue_form_asks_for_versions_and_errors_and_for_nothing_private() -> None:
    form = (REPO / ".github/ISSUE_TEMPLATE/installation-issue.md").read_text()
    head, _, body = form.partition("\n---\n")
    assert head.startswith("---\nname: Installation issue (tester package)\n") and "\nabout: " in head
    assert ISSUES.endswith("template=installation-issue.md")
    for asked in ("**Package** (the first line of `VERSION`", "**Platform** (the `ok`, `NOT VERIFIED` and `FAIL` lines of `bash preflight.sh`",
                  "**Step**", "**What happened** (the exact `STOP:` line", "`--accept-unverified-platform`"):
        assert asked in body, asked
    warning = " ".join(body[body.index("<!--"):body.index("-->")].split())
    for kept_out in ("This tracker is PUBLIC.", "the camera's address, user name or password", "the gallery passphrase",
                     "the feature-control key", "photos, footage", "your enrollment", "whole log files or run folders"):
        assert kept_out in warning, kept_out
    # outside that warning it requests no secret, picture or whole log
    asks = body[:body.index("<!--")] + body[body.index("-->"):]
    for never in ("passphrase", "password", "control key", "photo", "footage", "attach", "upload", "run.err", "RTSP", "URL"):
        assert never.lower() not in asks.lower(), never
    assert len(form.splitlines()) <= 40  # concise


def test_one_version_everywhere() -> None:
    import sentinel

    project = re.search(r'^version = "([^"]+)"$', (REPO / "pyproject.toml").read_text(), re.M).group(1)
    _, members = build_archive.package_members(build_archive.DEFAULT_REVISION, worktree=True)
    assert sentinel.__version__ == project == "2.0.0b2"
    assert f"application_version={project}\n" in members["VERSION"].decode()
    readme = (REPO / "README.md").read_text()
    assert "git clone --branch v2.0.0-beta.2 " in readme and "# sentinel 2.0.0b2" in readme
    assert "docs/RELEASE_NOTES_v2.0.0-beta.2.md" in readme and "packaging/beta-install/QUICKSTART.md" in readme
    assert "v2.0.0-beta.2 / 2.0.0b2 / tester package r10" in (REPO / ".github/ISSUE_TEMPLATE/bug_report.yml").read_text()
    assert "2.0.0b2" in (REPO / "docs/RELEASE_NOTES_v2.0.0-beta.2.md").read_text()
    assert "see [`LICENSE`](LICENSE)" in readme
    assert "The beta name is a release designation, not a validation" in " ".join(readme.split())
    for stale in ("alpha.3", "2.0.0a3"):  # the name that was prepared first and never published
        for path in ("README.md", "pyproject.toml", "src/sentinel/__init__.py", "packaging/build_archive.py",
                     "packaging/beta-install/README.md", "packaging/beta-install/QUICKSTART.md",
                     "packaging/beta-install/THIRD_PARTY_NOTICES.md", "docs/ALPHA_CANDIDATE_NOTES.md"):
            assert stale not in (REPO / path).read_text(), (path, stale)


def test_chat_qualification_is_bound_to_the_packaged_version_and_runtime(tmp_path: Path) -> None:
    from sentinel.scene.chat_admission import code_identity

    _, members = build_archive.package_members(build_archive.DEFAULT_REVISION, worktree=True)
    prefix = "app/src/sentinel/"
    packaged = tmp_path / "packaged"
    for path, data in members.items():
        if path.startswith(prefix):
            target = packaged / path.removeprefix(prefix)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    identity = code_identity(packaged)
    assert identity == code_identity(REPO / "src/sentinel")
    # Compare different roots because identity is cached per immutable installation.
    other = copytree(packaged, tmp_path / "earlier")
    version = other / "__init__.py"
    version.write_bytes(version.read_bytes().replace(b'__version__ = "2.0.0b2"', b'__version__ = "2.0.0b1"'))
    assert code_identity(other) != identity


def test_every_link_in_the_packages_documents_leads_somewhere_in_the_repository_and_in_the_archive() -> None:
    """A packaged document is read in two places: in the repository's folder and in the extracted archive. A relative
    link must exist in both. The licence file is at the top of each, so the documents name it without a link."""
    _, members = build_archive.package_members(build_archive.DEFAULT_REVISION, worktree=True)
    checked = 0
    for document in ("README.md", "THIRD_PARTY_NOTICES.md", "QUICKSTART.md"):
        text = (PACKAGE / document).read_text()
        assert members[document].decode() == text
        for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text):
            if re.match(r"https://", target):
                continue
            checked += 1
            assert (PACKAGE / target).is_file(), (document, target, "missing in the repository's folder")
            assert target in members, (document, target, "missing in the archive")
        assert "](LICENSE)" not in text, document
    assert checked == 2 and "LICENSE" in members  # the entry page's two links were looked at; the licence file travels
