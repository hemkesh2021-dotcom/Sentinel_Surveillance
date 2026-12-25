"""Uninstall's two data choices (beta.2 P3's delete path, with E14): keep the data, or remove the app AND delete the
local Sentinel data, after a preview and DELETE typed; found by location, nothing read or decrypted, so it runs
without the runtime's Python environment and without python3-cryptography.

Synthetic data only, in the fixture's device: a sealed-gallery placeholder and its leftover copies, an inbox of
photo copies, run records with an incident database and its write-ahead files, build records, the configuration and
the device-artifacts record, and the temporary files an interrupted write leaves; beside and among them, the tester's
own files that Sentinel did not make. Where a test needs python3-cryptography to be missing, it runs the command in a
private user and mount namespace in which `import cryptography` fails for every interpreter (its package's
``__init__.py`` is covered by one that raises ImportError); nothing outside the namespace changes.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from beta_install_fixture import REPO, World, said, tree


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


RUN_A, RUN_B = "obs-20261126T101500Z", "obs-20261126T111500Z"


def sentinel_data(world: World) -> tuple[list[Path], list[Path]]:
    """Synthetic Sentinel data where Sentinel writes it, and the tester's own files beside and among it.
    Returns (what of Sentinel's the preview should list, the tester's own files)."""
    data, ident = world.data, world.data / "identity"
    observe, builds, config = data / "observe", data / "builds", data / "config"
    builds.mkdir()  # as guarded-build.sh makes it
    files = {
        ident / "gallery.sealed": "a synthetic sealed gallery (placeholder bytes)",
        ident / ".gallery.sealed.staged": "a staged copy left by an interrupted commit",
        ident / ".gallery.sealed.previous": "the previous gallery left by an interrupted commit",
        ident / ".gallery.lock": "",
        ident / "audit.jsonl": '{"action": "enroll"}\n',
        ident / "inbox" / "me" / "1.jpg": "synthetic photo 1",
        ident / "inbox" / "me" / "2.jpg": "synthetic photo 2",
        ident / "inbox" / "loose.jpg": "a photo copied straight into the inbox",
        observe / RUN_A / "launch.txt": "kind=live_observation_validates_nothing\n",
        observe / RUN_A / "db" / "sentinel.db": "synthetic incident database",
        observe / RUN_A / "db" / "sentinel.db-wal": "committed pages not yet checkpointed",
        observe / RUN_A / "db" / "sentinel.db-shm": "shared memory index",
        observe / RUN_A / "db" / "snapshots" / "inc-1.jpg": "a synthetic incident picture",
        observe / RUN_A / "guard" / "run.jsonl": '{"run": "stopped"}\n',
        observe / RUN_B / "launch.txt": "a second run's record\n",
        # beta.2 O2: what prepare-headless.sh did (the desktop stopped, the cache dropped), kept beside the runs
        observe / "headless-preparation.txt": "desktop_stopped_by_prepare_headless utc=2026-11-30T01:00:00Z\n",
        builds / "engine-20261120T090000Z" / "RESULT.txt": "BUILD_RESULT=ok\n",
        builds / "refused-llama-20261121T090000Z.txt": "refused: memory\n",
        builds / "state.json": "{}\n",
        builds / "lock": "",
        builds / ".state.json.4242.tmp": "an interrupted state write",
        config / "device-artifacts.json": '{"schema": "sentinel-device-artifacts/2"}\n',
        config / ".live.yaml.4343.tmp": "an interrupted configuration write",
        # beta.2 S3: the zones saved from the dashboard's editor (they describe the tester's home), and an
        # interrupted save of them
        config / "live.zones.json": '{"schema": "sentinel-zones/1", "saved_utc": "2026-12-02T00:00:00Z", "zones": []}\n',
        config / ".live.zones.json.4343.tmp": "an interrupted save of the zones",
    }
    own = {
        data / "my notes.txt": "the tester's own notes",
        data / "exports" / "incidents.csv": "an export the tester made",
        ident / "what I enrolled.txt": "the tester's own note",
        observe / "notes on run A.txt": "the tester's own note",
        config / "live.yaml.bak": "the tester's backup copy of the configuration",
        builds / "engine-notes" / "todo.txt": "not a build record",
        world.data.parent / "beside the data": "not the tester's data directory",
    }
    for path, text in {**files, **own}.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    listed = [ident / name for name in ("gallery.sealed", ".gallery.sealed.staged", ".gallery.sealed.previous",
                                        ".gallery.lock", "audit.jsonl")]
    listed += [ident / "inbox" / "loose.jpg", ident / "inbox" / "me", observe / RUN_A, observe / RUN_B,
               observe / "headless-preparation.txt",
               builds / "engine-20261120T090000Z", builds / "refused-llama-20261121T090000Z.txt",
               builds / "state.json", builds / "lock", builds / ".state.json.4242.tmp",
               config / "live.yaml", config / "site.conf", config / "device-artifacts.json",
               config / ".live.yaml.4343.tmp", config / "live.zones.json", config / ".live.zones.json.4343.tmp"]
    return listed, list(own)


def installed(world: World) -> None:
    assert world.install().returncode == 0
    for name in ("venv", "assets"):  # as setup-env.sh and fetch-assets.sh do: recorded first, then made
        assert beta(world, "own", "--prefix", str(world.prefix), name).returncode == 0
        (world.prefix / name / "sub").mkdir(parents=True)
        (world.prefix / name / "sub" / "file").write_text(name)


def beta(world: World, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(world.bin / "python3"), "-I", "-B", str(world.installed / "lib/beta.py"), *args],
                          env=world.env, capture_output=True, text=True, timeout=120)


def gone(path: Path) -> bool:
    return not os.path.lexists(path)


# ---------------------------------------------------------------- python3-cryptography missing, for real

def cryptography_init() -> str | None:
    """Where /usr/bin/python3 imports cryptography from; None if it cannot (it is missing already)."""
    done = subprocess.run(["/usr/bin/python3", "-I", "-c", "import cryptography; print(cryptography.__file__)"],
                          capture_output=True, text=True, timeout=30)
    return done.stdout.strip() if done.returncode == 0 else None


NAMESPACE = r'''
set -e
fake="$1"; init="$2"; user="$3"; group="$4"; shift 4
[ -z "$init" ] || /usr/bin/mount --bind "$fake" "$init"
exec /usr/bin/unshare --user --map-user="$user" --map-group="$group" -- "$@"
'''


def namespace_problem() -> str | None:
    if not os.path.exists("/usr/bin/unshare") or not os.path.exists("/usr/bin/mount"):
        return "no unshare or mount command"
    try:
        done = subprocess.run(["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--", "/usr/bin/bash", "-c",
                               NAMESPACE, "bash", "/dev/null", "", str(os.getuid()), str(os.getgid()), "/usr/bin/true"],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unshare failed: {type(exc).__name__}"
    if done.returncode != 0:
        return f"an unprivileged user and mount namespace mapped back to this user is refused: {done.stderr.strip()[:200]}"
    return None


def without_cryptography(world: World, script: str, *args: str, package: Path, stdin: str = "") -> subprocess.CompletedProcess:
    """``bash <package>/<script> args`` as world.run does, but where `import cryptography` fails for every
    interpreter, /usr/bin/python3 included, as on a device without python3-cryptography."""
    problem = namespace_problem()
    if problem:
        pytest.skip(problem)
    fake = world.tmp / "no-cryptography" / "__init__.py"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text('raise ImportError("python3-cryptography is not installed (this test hides it)")\n')
    init = cryptography_init() or ""
    command = ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--", "/usr/bin/bash", "-c", NAMESPACE, "bash",
               str(fake), init, str(os.getuid()), str(os.getgid()), "bash", str(package / script), *args]
    return subprocess.run(command, env=world.env, input=stdin, capture_output=True, text=True, timeout=120, cwd=world.tmp)


def test_the_namespace_hides_cryptography_from_every_interpreter_and_changes_nothing_outside(world: World) -> None:
    """The way the tests below take python3-cryptography away: inside the namespace the system Python cannot import
    it, as identity.sh asks; outside, nothing changed."""
    probe = world.tmp / "probe.sh"
    probe.write_text("/usr/bin/python3 -I -c 'import cryptography' 2>/dev/null && echo importable || echo missing\n"
                     "python3 -I -c 'import cryptography' 2>/dev/null && echo importable || echo missing\nid -u\n")
    inside = without_cryptography(world, probe.name, package=world.tmp)
    assert inside.returncode == 0, said(inside)
    assert inside.stdout.split() == ["missing", "missing", str(os.getuid())]  # and the same user, not root
    assert cryptography_init() is None or subprocess.run(
        ["/usr/bin/python3", "-I", "-c", "import cryptography"], capture_output=True).returncode == 0


# ---------------------------------------------------------------- the two choices, shown

def test_the_preview_shows_either_choice_lists_every_item_and_everything_kept_and_changes_nothing(world: World) -> None:
    installed(world)
    listed, own = sentinel_data(world)
    before = tree(world.tmp)
    keep = world.run("uninstall.sh", "--preview", package=world.installed)
    assert keep.returncode == 0, said(keep)
    assert f"It does NOT remove your data at {world.data}" in keep.stdout
    assert "The other choice, to remove the app and delete your local Sentinel data: add --delete-data" in keep.stdout
    assert "PREVIEW: nothing was removed or changed." in keep.stdout and "DELETES" not in keep.stdout
    shown = world.run("uninstall.sh", "--delete-data", "--preview", package=world.installed)
    assert shown.returncode == 0, said(shown)
    out = shown.stdout
    assert f"It also DELETES your local Sentinel data in {world.data}" in out and "nothing is read or decrypted" in out
    for path in listed:
        assert re.search(rf"^    {re.escape(str(path))}  \(", out, re.M), path
    for path in own[:-1]:  # the one beside the data directory is not in it, and is not even named
        top = path if path.parent in (world.data, *[world.data / k for k in ("identity", "observe", "config", "builds")]) else path.parent
        assert f"  KEPT: {top} (not made by Sentinel)" in out, top
    assert str(own[-1]) not in out
    assert f"{world.data / 'observe' / RUN_A}  (a folder: 6 file(s)," in out
    assert "Not on this device, so not deleted here: copies or exports you made, backups" in out
    assert out.rstrip().endswith("PREVIEW: nothing was removed or changed.")
    assert tree(world.tmp) == before


def test_by_default_the_data_is_kept_and_its_place_and_the_other_choice_are_shown(world: World) -> None:
    installed(world)
    sentinel_data(world)
    data = tree(world.data)
    result = world.run("uninstall.sh", package=world.installed, stdin="UNINSTALL\n")
    assert result.returncode == 0, said(result)
    assert not world.prefix.exists() and tree(world.data) == data
    assert f"NOT removed, yours to keep or delete: {world.data}" in result.stdout
    assert "add --delete-data" in result.stdout


def test_deletion_goes_on_only_when_delete_is_typed_and_yes_never_answers_it(world: World) -> None:
    installed(world)
    sentinel_data(world)
    before = tree(world.tmp)
    for stdin, args in (("", ("--delete-data",)), ("UNINSTALL\n", ("--delete-data",)), ("delete\n", ("--delete-data",)),
                        ("", ("--delete-data", "--yes")), ("yes\n", ("--delete-data", "--yes"))):
        refused = world.run("uninstall.sh", *args, package=world.installed, stdin=stdin)
        assert refused.returncode == 1 and "nothing was removed or deleted" in said(refused), (stdin, args)
        assert tree(world.tmp) == before, (stdin, args)


# ---------------------------------------------------------------- the confirmed deletion

def test_the_confirmed_deletion_removes_sentinels_data_by_location_without_cryptography_or_the_environment(
        world: World) -> None:
    """python3-cryptography missing and no Python environment: every item the preview listed is gone, each looked at
    again where it was; everything that Sentinel did not make is still there, byte for byte, the file beside the
    data directory included; the app is removed."""
    installed(world)
    listed, own = sentinel_data(world)
    shutil.rmtree(world.prefix / "venv")  # the runtime's environment is gone too: the deletion needs none of it
    kept = {path: path.read_bytes() for path in own}
    result = without_cryptography(world, "uninstall.sh", "--delete-data", package=world.installed, stdin="DELETE\n")
    assert result.returncode == 0, said(result)
    assert all(gone(path) for path in listed), [str(path) for path in listed if not gone(path)]
    assert {path: path.read_bytes() for path in own} == kept
    assert gone(world.data / ".sentinel-beta-data") and gone(world.data / "identity" / "inbox")  # emptied: removed
    assert sorted(str(p.relative_to(world.data)) for p in world.data.rglob("*")) == [
        "builds", "builds/engine-notes", "builds/engine-notes/todo.txt", "config", "config/live.yaml.bak",
        "exports", "exports/incidents.csv", "identity", "identity/what I enrolled.txt", "my notes.txt", "observe",
        "observe/notes on run A.txt"]
    assert not world.prefix.exists()
    out = result.stdout
    assert f"deleted: your Sentinel data in {world.data} ({len(listed)} item(s), each looked at again where it was)" in out
    assert f"kept: {world.data / 'my notes.txt'} (not made by Sentinel)" in out
    assert "NOT removed, yours to keep" not in out and "sudo" not in said(result)


def test_a_data_directory_with_nothing_else_in_it_is_removed_entirely(world: World) -> None:
    installed(world)
    (world.data / "identity/gallery.sealed").write_text("a synthetic sealed gallery")
    (world.data / f"observe/{RUN_A}").mkdir()
    (world.data / f"observe/{RUN_A}/launch.txt").write_text("a run's record")
    (world.data / "observe/headless-preparation.txt").write_text("page_cache_dropped utc=2026-11-30T01:00:00Z\n")
    beside = world.data.parent / "beside the data"
    beside.write_text("not the tester's data directory")
    result = world.run("uninstall.sh", "--delete-data", "--yes", package=world.installed, stdin="DELETE\n")
    assert result.returncode == 0, said(result)
    assert gone(world.data) and not world.prefix.exists() and beside.read_text() == "not the tester's data directory"


def helper(world: World, name: str = "beta_data_removal_under_test"):
    """The installed package's helper as a module, so that an interruption can be injected into one of its steps.
    Imported as the scripts run it (``python3 -I -B``): no bytecode is written beside it."""
    spec = importlib.util.spec_from_file_location(name, world.installed / "lib" / "beta.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    written, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = written
    return module


class Interrupted(Exception):
    pass


def interrupted_deletion(world: World, monkeypatch: pytest.MonkeyPatch, after: int) -> None:
    """A confirmed deletion that stops after ``after`` of its items, as a power cut or a kill would leave it."""
    module = helper(world)
    original, calls = module.delete_by_location, {"n": 0}

    def stopping(path: Path):
        calls["n"] += 1
        if calls["n"] > after:
            raise Interrupted(f"while deleting {path}")
        return original(path)

    with monkeypatch.context() as patch:
        patch.setattr(module, "delete_by_location", stopping)
        patch.setattr(sys, "stdin", io.StringIO("DELETE\n"))
        with pytest.raises(Interrupted):
            module.command_uninstall(module.build_parser().parse_args(
                ["uninstall", "--prefix", str(world.prefix), "--delete-data"]))


def test_an_interrupted_deletion_is_said_install_refuses_and_the_same_command_finishes_it(
        world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    installed(world)
    listed, own = sentinel_data(world)
    kept = {path: path.read_bytes() for path in own}
    interrupted_deletion(world, monkeypatch, after=6)  # the enrollment is gone, the runs and the rest are not
    assert all(gone(path) for path in listed[:6]) and not any(gone(path) for path in listed[7:])
    assert (world.prefix / "package").is_dir() and (world.prefix / "install.conf").is_file()  # nothing of the app yet
    record = json.loads((world.prefix / "data-removal.json").read_text())
    assert record["data_dir"] == str(world.data) and record["schema"] == "sentinel-beta-data-removal/1"
    assert "data-removal.json" in (world.prefix / "install-manifest.txt").read_text().splitlines()
    again = world.install()
    assert again.returncode == 1 and "was deleting your Sentinel data and did not finish" in said(again)
    shown = world.run("uninstall.sh", "--delete-data", "--preview", package=world.prefix)  # the entry it left
    assert shown.returncode == 0, said(shown)
    assert "An earlier uninstall was deleting your Sentinel data (confirmed " in shown.stdout
    assert f"    {world.data / 'observe' / RUN_A}  (" in shown.stdout and "gallery.sealed  (" not in shown.stdout
    finish = world.run("uninstall.sh", "--delete-data", package=world.prefix, stdin="DELETE\n")
    assert finish.returncode == 0, said(finish)
    assert all(gone(path) for path in listed) and {path: path.read_bytes() for path in own} == kept
    assert not world.prefix.exists()


def test_after_an_interrupted_deletion_the_tester_may_keep_what_is_left(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    installed(world)
    listed, own = sentinel_data(world)
    interrupted_deletion(world, monkeypatch, after=6)
    left = tree(world.data)
    keep = world.run("uninstall.sh", "--yes", package=world.prefix)
    assert keep.returncode == 0, said(keep)
    assert "The earlier deletion stays unfinished: what is left of your data at" in keep.stdout
    assert tree(world.data) == left and not world.prefix.exists()


def test_an_item_that_cannot_be_deleted_is_named_and_nothing_of_the_app_is_removed_until_it_can(world: World) -> None:
    installed(world)
    listed, own = sentinel_data(world)
    stuck = world.data / "observe" / RUN_A / "db"
    stuck.chmod(0o500)  # its files cannot be unlinked
    try:
        result = world.run("uninstall.sh", "--delete-data", package=world.installed, stdin="DELETE\n")
        assert result.returncode == 1, said(result)
        assert f"NOT DELETED: {world.data / 'observe' / RUN_A} (Permission denied)" in result.stdout
        assert "The deletion of your Sentinel data is INCOMPLETE: 1 item(s) above are still there. Nothing of the app " \
               "was removed." in result.stdout
        assert (world.prefix / "package").is_dir() and (world.prefix / "data-removal.json").is_file()
        assert (world.data / ".sentinel-beta-data").is_file()  # the marker goes last
        assert all(gone(path) for path in listed if path != world.data / "observe" / RUN_A)
    finally:
        stuck.chmod(0o700)
    finish = world.run("uninstall.sh", "--delete-data", package=world.prefix, stdin="DELETE\n")
    assert finish.returncode == 0, said(finish)
    assert all(gone(path) for path in listed) and all(path.exists() for path in own) and not world.prefix.exists()


def test_links_are_removed_as_links_or_not_followed_and_what_they_point_at_survives(world: World) -> None:
    installed(world)
    elsewhere = world.tmp / "elsewhere"
    (elsewhere / RUN_A).mkdir(parents=True)
    (elsewhere / RUN_A / "launch.txt").write_text("a run kept on another disk")
    (elsewhere / "photo.jpg").write_text("a photo kept elsewhere")
    (world.data / "identity/inbox/linked.jpg").symlink_to(elsewhere / "photo.jpg")  # in the inbox: a link, removed as one
    shutil.rmtree(world.data / "observe")
    (world.data / "observe").symlink_to(elsewhere)  # where Sentinel's folder would be: never followed
    (world.data / "config/live.yaml").unlink()
    (world.data / "config/live.yaml").symlink_to(elsewhere / "photo.jpg")  # one of Sentinel's names: the link itself
    shown = world.run("uninstall.sh", "--delete-data", "--preview", package=world.installed)
    assert f"  KEPT: {world.data / 'observe'} (a link or a file where Sentinel's folder would be: not followed, " \
           "not deleted)" in shown.stdout
    before = tree(elsewhere)
    result = world.run("uninstall.sh", "--delete-data", package=world.installed, stdin="DELETE\n")
    assert result.returncode == 0, said(result)
    assert gone(world.data / "identity/inbox/linked.jpg") and gone(world.data / "config/live.yaml")
    assert (world.data / "observe").is_symlink() and tree(elsewhere) == before


def test_nothing_below_a_linked_enrollment_folder_is_reached_its_inbox_included(world: World) -> None:
    """identity is a link to a folder elsewhere that has an inbox of its own: neither the gallery there nor anything in
    that inbox is listed or deleted, and the inbox there is not removed when empty."""
    installed(world)
    elsewhere = world.tmp / "another disk"
    (elsewhere / "inbox" / "me").mkdir(parents=True)
    (elsewhere / "inbox" / "me" / "1.jpg").write_text("a photo on another disk")
    (elsewhere / "gallery.sealed").write_text("a gallery on another disk")
    (elsewhere / "empty inbox").mkdir()
    shutil.rmtree(world.data / "identity")
    (world.data / "identity").symlink_to(elsewhere)
    before = tree(elsewhere)
    shown = world.run("uninstall.sh", "--delete-data", "--preview", package=world.installed)
    assert shown.returncode == 0, said(shown)
    assert f"  KEPT: {world.data / 'identity'} (a link or a file where Sentinel's folder would be" in shown.stdout
    assert str(elsewhere) not in shown.stdout and "1.jpg" not in shown.stdout
    result = world.run("uninstall.sh", "--delete-data", package=world.installed, stdin="DELETE\n")
    assert result.returncode == 0, said(result)
    assert tree(elsewhere) == before and (world.data / "identity").is_symlink()


def test_without_the_marker_nothing_in_the_data_directory_is_deleted(world: World) -> None:
    installed(world)
    sentinel_data(world)
    (world.data / ".sentinel-beta-data").unlink()
    before = tree(world.tmp)
    result = world.run("uninstall.sh", "--delete-data", package=world.installed, stdin="DELETE\n")
    assert result.returncode == 1 and "is not marked as this installer's data directory" in said(result)
    assert "nothing was removed" in said(result) and tree(world.tmp) == before


def test_every_build_step_names_records_the_deletion_finds() -> None:
    """The build records' names come from guarded_build.py's steps: each step's records are among the deletion's."""
    steps = re.findall(r'^    "([a-z]+)": \{"script"', (REPO / "packaging/beta-install/lib/guarded_build.py").read_text(), re.M)
    text = (REPO / "packaging/beta-install/lib/beta.py").read_text()
    assert steps == ["engine", "llama"] and "(engine|llama)-{STAMP}" in text and "refused-(engine|llama)-{STAMP}" in text


# ---------------------------------------------------------------- E21: diagnostic raw embedding captures

RAW = "raw-capture.sealed"


def raw_captures(world: World) -> tuple[list[Path], dict[Path, bytes], Path]:
    """Synthetic diagnostic raw captures where `sentinel run --face-capture-raw NAME` writes them (E21): two whole ones,
    one left by an interrupted write (only its temporary file), a link where a capture's file would be, and beside and
    among them the tester's own: a note in one capture's folder, a folder of notes, a link to a folder elsewhere that
    holds a capture of its own. Returns (what the preview should list, the tester's files and link targets with their
    bytes, the folder elsewhere)."""
    root = world.data / "identity" / "raw-captures"
    elsewhere = world.tmp / "another disk"
    (elsewhere / "kept capture").mkdir(parents=True)
    files = {root / "mpe-b" / RAW: b"synthetic sealed capture B (placeholder bytes)",
             root / "mpe-b2" / RAW: b"synthetic sealed capture B2",
             root / "partial" / f".{RAW}.4242.tmp": b"the temporary file of an interrupted capture write"}
    own = {root / "mpe-b" / "README.txt": b"the tester's note on capture B",
           root / "notes" / "what I captured.txt": b"the tester's own notes",
           elsewhere / "kept capture" / RAW: b"a capture the tester keeps on another disk",
           elsewhere / "photo.jpg": b"a file a link points at"}
    for path, data in {**files, **own}.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (root / "linked").symlink_to(elsewhere / "kept capture")  # a link where a capture's folder would be: not followed
    (root / "link-only").mkdir()
    (root / "link-only" / RAW).symlink_to(elsewhere / "photo.jpg")  # one of Sentinel's names: the link itself
    listed = [root / "link-only" / RAW, root / "mpe-b" / RAW, root / "mpe-b2" / RAW, root / "partial" / f".{RAW}.4242.tmp"]
    return listed, own, elsewhere


def test_raw_captures_are_listed_in_the_preview_and_the_keep_choice_keeps_them_byte_for_byte(world: World) -> None:
    installed(world)
    listed, own, elsewhere = raw_captures(world)
    before = tree(world.tmp)
    shown = world.run("uninstall.sh", "--delete-data", "--preview", package=world.installed)
    assert shown.returncode == 0, said(shown)
    out = shown.stdout
    assert "  your diagnostic raw embedding captures (sentinel run --face-capture-raw, validation runs only): the " \
           "sealed capture in each capture's folder:" in out
    for path in listed:
        assert re.search(rf"^    {re.escape(str(path))}  \(", out, re.M), path
    root = world.data / "identity" / "raw-captures"
    assert f"  KEPT: {root / 'mpe-b' / 'README.txt'} (not made by Sentinel)" in out
    assert f"  KEPT: {root / 'notes' / 'what I captured.txt'} (not made by Sentinel)" in out
    assert f"  KEPT: {root / 'linked'} (a link or a file where a capture's folder would be: not followed, not " \
           "deleted)" in out
    assert str(elsewhere) not in out and "a raw capture written with --face-capture-raw to a folder of your own" in out
    assert tree(world.tmp) == before
    data = tree(world.data)
    keep = world.run("uninstall.sh", package=world.installed, stdin="UNINSTALL\n")  # the default choice: data kept
    assert keep.returncode == 0, said(keep)
    assert not world.prefix.exists() and tree(world.data) == data
    assert all(path.read_bytes() == data for path, data in own.items())
    assert all(os.path.lexists(path) for path in listed)


def test_raw_captures_are_deleted_on_delete_and_the_testers_files_and_link_targets_survive(world: World) -> None:
    installed(world)
    listed, own, elsewhere = raw_captures(world)
    target = tree(elsewhere)
    result = without_cryptography(world, "uninstall.sh", "--delete-data", package=world.installed, stdin="DELETE\n")
    assert result.returncode == 0, said(result)
    root = world.data / "identity" / "raw-captures"
    assert all(gone(path) for path in listed), [str(path) for path in listed if not gone(path)]
    assert all(path.read_bytes() == data for path, data in own.items()) and tree(elsewhere) == target
    assert gone(root / "mpe-b2") and gone(root / "partial") and gone(root / "link-only")  # emptied: removed
    assert (root / "linked").is_symlink() and (root / "mpe-b").is_dir() and (root / "notes").is_dir()
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == [
        "linked", "mpe-b", "mpe-b/README.txt", "notes", "notes/what I captured.txt"]
    assert not world.prefix.exists()


def test_an_interrupted_raw_capture_cleanup_needs_delete_typed_afresh_and_then_finishes(
        world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    installed(world)
    listed, own, elsewhere = raw_captures(world)
    interrupted_deletion(world, monkeypatch, after=1)  # the first capture item gone, the others not
    assert gone(listed[0]) and not any(gone(path) for path in listed[1:])
    assert (world.prefix / "data-removal.json").is_file() and (world.prefix / "package").is_dir()
    left = tree(world.tmp)
    for stdin, args in (("", ()), ("UNINSTALL\n", ()), ("", ("--yes",)), ("yes\n", ("--yes",))):
        refused = world.run("uninstall.sh", "--delete-data", *args, package=world.prefix, stdin=stdin)
        assert refused.returncode == 1 and "nothing was removed or deleted" in said(refused), (stdin, args)
        assert tree(world.tmp) == left, (stdin, args)  # the earlier DELETE does not answer the retry
    shown = world.run("uninstall.sh", "--delete-data", "--preview", package=world.prefix)
    assert "An earlier uninstall was deleting your Sentinel data (confirmed " in shown.stdout
    assert f"    {listed[1]}  (" in shown.stdout and str(listed[0]) not in shown.stdout
    finish = world.run("uninstall.sh", "--delete-data", package=world.prefix, stdin="DELETE\n")
    assert finish.returncode == 0, said(finish)
    assert all(gone(path) for path in listed) and all(path.read_bytes() == data for path, data in own.items())
    assert not world.prefix.exists()


def test_the_deletion_names_the_runtime_s_own_saved_zones_file() -> None:
    """Beta.2 S3: the zones saved from the dashboard are the tester's data like the configuration beside them: the
    standard-library helper names the file, and the temporary file of an interrupted save, as the runtime writes them
    (sentinel.config.saved_zones_path, save_zones)."""
    import inspect

    from sentinel import config

    name = config.saved_zones_path("live.yaml").name
    text = (REPO / "packaging/beta-install/lib/beta.py").read_text()
    assert name == "live.zones.json" and f'CONFIG_FILES = ("live.yaml", "{name}", "site.conf", "device-artifacts.json")' in text
    assert 'f".{file.name}.{os.getpid()}.tmp"' in inspect.getsource(config.save_zones)  # the form _temporary() matches


def test_the_deletion_names_the_runtimes_own_raw_capture_files() -> None:
    """The raw capture's folder and file names and its interrupted write's temporary file, as the runtime writes them
    (identity.experiment, identity.vault.write_private_atomic): the standard-library helper repeats them."""
    from sentinel.identity import experiment, vault

    text = (REPO / "packaging/beta-install/lib/beta.py").read_text()
    assert f'RAW_CAPTURE_FILE = "{experiment.RAW_FILE}"' in text
    assert f'RAW_CAPTURES = os.path.join("identity", "{experiment.RAW_CAPTURES}")' in text
    assert 'temporary = directory / f".{path.name}.{os.getpid()}.tmp"' in (Path(vault.__file__)).read_text()


# ---------------------------------------------------------------- the enrollment's own purge (identity.sh)

def test_identity_purge_runs_without_cryptography_and_the_other_commands_say_what_is_missing(world: World) -> None:
    """Without python3-cryptography, `identity.sh purge --yes` reaches the runtime's purge (it deletes files and
    decrypts nothing); list, revoke and enroll still stop and say what to install. Before, purge stopped too."""
    installed(world)
    runtime = world.prefix / "venv" / "bin" / "python"
    runtime.parent.mkdir(parents=True)
    runtime.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$FIXTURE/identity-call.txt"\n')
    runtime.chmod(0o755)
    purge = without_cryptography(world, "identity.sh", "purge", "--yes", package=world.installed)
    assert purge.returncode == 0, said(purge)
    assert (world.tmp / "identity-call.txt").read_text().splitlines() == [
        "-m", "sentinel.cli", "identity", "purge", str(world.data / "config/live.yaml"), "--yes",
        "--identity-dir", str(world.data / "identity")]
    (world.tmp / "identity-call.txt").unlink()
    for command in (("list",), ("revoke", "idn-000000000000")):
        refused = without_cryptography(world, "identity.sh", *command, package=world.installed)
        assert refused.returncode == 1 and "python3-cryptography, which is missing" in said(refused), said(refused)
        assert "deleting your enrollment does not need it: bash identity.sh purge --yes" in said(refused)
        assert not (world.tmp / "identity-call.txt").exists()
