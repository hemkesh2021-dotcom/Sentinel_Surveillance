#!/usr/bin/env python3
"""The personal-beta package's bookkeeping: where things are, what the installer owns, the asset manifest.

Standard library only; any Python 3.9 or newer on Linux. It never opens the camera, loads a model, reads a credential or
touches anything outside the prefix and the data directory it is given. Sub-commands (the shell scripts call them):

  verify-package --package DIR               every listed file equals its checksum and no other file is there
  paths        --package DIR                 print every path the scripts use, one KEY=VALUE per line
  local-env    --package DIR                 make (once) and print where the installed libraries keep their caches,
                                             settings and temporary files: inside <prefix>/cache and <prefix>/tmp
  install      --source DIR --prefix DIR --data-dir DIR --python310 FILE [--tensorrt-python DIR]
  own          --prefix DIR NAME             record that the installer made <prefix>/NAME (venv, assets, cache, tmp)
  uninstall    --prefix DIR [--keep-assets] [--yes] [--delete-data] [--preview]   remove what the installer owns;
                                             the data directory's Sentinel data only with --delete-data and a typed DELETE
  active       --prefix DIR                  this user's processes started from this installation
  watch-run    --guard-pidfile FILE --out DIR --record FILE   record what descends from a run's guard
  after-guard  --record FILE --data-dir DIR --verdict FILE --stop-script FILE   nothing of a run is left running
  enrollment-change --identity DIR --before FILE --after FILE   after a face launch whose identity folder changed: by the
                                             identity commands alone (and which), or CHANGED
  stop-run     --observe-root DIR --stop-script FILE          stop.sh: ask the latest observation to stop
  configure    --package DIR [--set KEY=VALUE ...]   show the settings; change one only when asked to
  fetch-assets --package DIR [--manifest FILE] [--only ID]   download the listed files and check them
  verify-assets --package DIR [--manifest FILE]      check every listed asset that is a file; no download
  asset        --package DIR ID FIELD        print one field of one asset (for the build scripts)

The device-artifacts record (what this device's own files are, for experimental validation runs) is lib/artifacts.py's;
this file only notes a download it made itself (write_note), which that record then reports as observed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_NAME = "install-manifest.txt"
MANIFEST_HEAD = "sentinel-beta-install-manifest/1"
CONF_NAME = "install.conf"
DATA_MARKER = ".sentinel-beta-data"
DATA_MARKER_TEXT = ("This directory holds one Sentinel personal-beta tester's own data. The installer never deletes it, "
                    "unless you choose so at uninstall (--delete-data, and DELETE typed).\n")
OWNED_ALWAYS = ("package", CONF_NAME, MANIFEST_NAME)  # what install itself makes
# what setup-env.sh, fetch-assets.sh and the build scripts make; cache and tmp: what local-env makes for every script
OWNED_LATER = ("venv", "assets", "cache", "tmp")
# Where the libraries this package installs keep caches, settings and temporary files: inside the installation, never
# under the home directory. Each variable and the directory below <prefix>/ it is given (lib/common.sh exports them
# for a script and for everything the script starts; HOME itself is never changed). DEEPFACE_HOME here is only the
# place an incidental import may create its folders in: the face weights stay where the asset manifest and site.conf
# put them (DEEPFACE_HOME_DIR), and start.sh and identity.sh name that place themselves.
LOCAL_ENV = (
    ("PIP_CACHE_DIR", "cache/pip"), ("XDG_CACHE_HOME", "cache/xdg-cache"), ("XDG_CONFIG_HOME", "cache/xdg-config"),
    ("XDG_DATA_HOME", "cache/xdg-data"), ("HF_HOME", "cache/hf"), ("TORCH_HOME", "cache/torch"),
    ("YOLO_CONFIG_DIR", "cache/yolo"), ("DEEPFACE_HOME", "cache/deepface-home"), ("CUDA_CACHE_PATH", "cache/cuda"),
    ("KERAS_HOME", "cache/keras"), ("MPLCONFIGDIR", "cache/matplotlib"), ("TMPDIR", "tmp"),
)
# Variables that would take one of those locations elsewhere again, or move Python's bytecode out of the environment
# that pip compiled it into (<prefix>/venv): removed for the script, never set.
LOCAL_UNSET = ("PYTHONPYCACHEPREFIX", "TEMP", "TMP", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE",
               "PYTORCH_KERNEL_CACHE_PATH")
LOCAL_TOP = ("cache", "tmp")
OWNED_TRANSIENT = ("package.new", "package.old")  # only while an installation is under way
OWNED_CLEANUP = ("uninstall.sh", "uninstall-helper.py")  # only while an uninstall is unfinished, or assets are kept
DATA_REMOVAL_NAME = "data-removal.json"  # only while a confirmed deletion of the tester's data is unfinished
OWNED = OWNED_LATER + OWNED_TRANSIENT + OWNED_ALWAYS + OWNED_CLEANUP + (DATA_REMOVAL_NAME,)  # every name the manifest may hold
# The tester's own settings (<data dir>/config/site.conf): where an asset is, when it is not in <prefix>/assets.
SITE_KEYS = ("ENGINE", "LLAMA_SERVER", "SCENE_MODEL", "SCENE_MMPROJ", "DEEPFACE_HOME")
SITE_TEMPLATE = """# Your own settings for the Sentinel personal beta. The installer never overwrites this file.
# Each line is KEY=absolute path, read as plain text (nothing here is executed). Leave a key out to use the file that
# fetch-assets.sh or the build scripts put under <prefix>/assets. Change one with: bash configure.sh --set KEY=/path
#   ENGINE         the TensorRT detector engine built on THIS device (build-engine.sh); core monitoring needs only this
#   LLAMA_SERVER   the llama-server binary built on THIS device at the pinned commit (build-llama.sh); visual chat only
#   SCENE_MODEL    the scene model file          SCENE_MMPROJ   its own projector; visual chat only
#   DEEPFACE_HOME  the directory that holds .deepface/weights/; face recognition only
# Never put a camera address, a password or a passphrase in this file.
"""
# What a launch starts is what the tester's configuration enables (the runtime reads it; start.sh asks the runtime):
# core monitoring always, face recognition and visual chat each only with its own adapter. Each asset belongs to one
# of them, and only the assets of the features in use are downloaded, checked or recorded: core monitoring needs the
# detector engine (and, to build it, the detector weights) and nothing else. An asset this table does not know is
# treated as needed by every launch.
CORE, FACE, CHAT = "core", "face", "chat"
FEATURES = (CORE, FACE, CHAT)
FEATURE_NAMES = {CORE: "core monitoring (person detection and tracking, zones, incidents, the live view)",
                 FACE: "face recognition", CHAT: "visual chat (scene analysis and chat)"}
ASSET_FEATURE = {"detector_engine": CORE, "detector_weights": CORE, "llama_server": CHAT, "scene_model": CHAT,
                 "scene_mmproj": CHAT, "face_weights": FACE, "face_detector": FACE}


def parse_features(text: str) -> tuple[str, ...]:
    """``core``, optionally with ``face`` and ``chat``, separated by commas or spaces; in the fixed order, each once.
    Core monitoring is in every selection: no launch is without the detector and tracker."""
    names = [name for name in text.replace(",", " ").split() if name]
    unknown = [name for name in names if name not in FEATURES]
    if unknown or not names:
        raise Stop(f"features are named: {', '.join(FEATURES)} (got '{text}'). Core is always part of a selection")
    return tuple(feature for feature in FEATURES if feature == CORE or feature in names)


def needed(asset: dict, features: tuple[str, ...]) -> bool:
    return ASSET_FEATURE.get(asset["id"], CORE) in features


class Stop(Exception):
    """A refusal with its explanation; nothing was half-done silently."""


def say(text: str) -> None:
    print(text, flush=True)


# ---------------------------------------------------------------- plain KEY=VALUE files (read, never executed)

def read_conf(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text("utf-8", errors="replace").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == key and key.replace("_", "").isalnum():
            values[key] = value
    return values


def write_conf(path: Path, values: dict[str, str], head: str = "", mode: int = 0o600) -> None:
    for key, value in values.items():
        if "\n" in value or "\r" in value or "\0" in value:
            raise Stop(f"{key} holds a line break: not written")
    atomic_write(path, head + "".join(f"{key}={value}\n" for key, value in values.items()), mode)


# ---------------------------------------------------------------- paths

def absolute(text: str, what: str) -> Path:
    if not text or not os.path.isabs(os.path.expanduser(text)):
        raise Stop(f"{what} must be an absolute path (got '{text}')")
    return Path(os.path.realpath(os.path.expanduser(text)))


def inside(child: Path, parent: Path) -> bool:
    child, parent = Path(os.path.realpath(child)), Path(os.path.realpath(parent))
    return child == parent or parent in child.parents


def load_assets(manifest: Path) -> list[dict]:
    try:
        document = json.loads(manifest.read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise Stop(f"the asset manifest {manifest} cannot be read ({type(error).__name__})") from None
    assets = document.get("assets") if isinstance(document, dict) else None
    if document.get("schema") != "sentinel-beta-assets/1" or not isinstance(assets, list):
        raise Stop(f"{manifest} is not a sentinel-beta-assets/1 manifest")
    for asset in assets:
        relative = str(asset.get("path", ""))
        if not asset.get("id") or not relative or os.path.isabs(relative) or ".." in Path(relative).parts:
            raise Stop(f"{manifest}: an asset has no id or an unsafe path ('{relative}')")
    return assets


def resolved_paths(package: Path) -> dict[str, str]:
    """Every path the scripts use, from the installed package's place and the two settings files."""
    package = Path(os.path.realpath(package))
    prefix = package.parent
    conf = read_conf(prefix / CONF_NAME)
    if package.name != "package" or "DATA_DIR" not in conf:
        raise Stop("run this from an installed package (<prefix>/package/); install first: bash install.sh")
    data = Path(conf["DATA_DIR"])
    assets_root = prefix / "assets"
    by_id = {asset["id"]: asset for asset in load_assets(package / "manifest" / "assets.json")}
    site = read_conf(data / "config" / "site.conf")

    def asset(key: str, asset_id: str) -> str:
        return site.get(key) or str(assets_root / by_id[asset_id]["path"])

    deepface_home = site.get("DEEPFACE_HOME") or str(assets_root / "deepface-home")
    return {
        "PREFIX": str(prefix), "PKG": str(package), "APP": str(package / "app"), "VENV": str(prefix / "venv"),
        "RT_PY": str(prefix / "venv" / "bin" / "python"), "ASSETS": str(assets_root), "DATA_DIR": str(data),
        "SITE": str(data / "config" / "site.conf"), "CONFIG": str(data / "config" / "live.yaml"),
        "IDENT": str(data / "identity"), "OBS_ROOT": str(data / "observe"),
        "PYTHON310": conf.get("PYTHON310", ""), "TENSORRT_PYTHON": conf.get("TENSORRT_PYTHON", ""),
        "ENGINE": asset("ENGINE", "detector_engine"), "LLAMA_SERVER": asset("LLAMA_SERVER", "llama_server"),
        "SCENE_MODEL": asset("SCENE_MODEL", "scene_model"), "SCENE_MMPROJ": asset("SCENE_MMPROJ", "scene_mmproj"),
        "DEEPFACE_HOME_DIR": deepface_home, "WEIGHTS_DIR": str(Path(deepface_home) / ".deepface" / "weights"),
    }


def command_paths(args: argparse.Namespace) -> int:
    for key, value in resolved_paths(Path(args.package)).items():
        if "\n" in value:
            raise Stop(f"{key} holds a line break")
        say(f"{key}={value}")
    return 0


def local_locations(prefix: Path) -> dict[str, Path]:
    return {variable: prefix / relative for variable, relative in LOCAL_ENV}


# ---------------------------------------------------------------- what the installer owns

def atomic_write(path: Path, text: str, mode: int = 0o644) -> None:
    """Replace ``path`` with a new file holding ``text``. The temporary file is created exclusively and never
    through a link; a link at ``path`` itself is replaced as a link, so nothing is ever written through one."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def read_manifest(prefix: Path) -> list[str] | None:
    path = prefix / MANIFEST_NAME
    if path.is_symlink() or not path.is_file():
        return None
    lines = path.read_text("utf-8", errors="replace").splitlines()
    if not lines or lines[0] != MANIFEST_HEAD:
        raise Stop(f"{path} is not this installer's manifest; nothing was changed")
    names = [line for line in lines[1:] if line]
    for name in names:
        if name not in OWNED:
            raise Stop(f"{path} lists '{name}', which this installer never makes; nothing was changed")
    return names


def write_manifest(prefix: Path, names) -> None:
    """The durable record of what is the installer's in ``prefix``. It is written BEFORE a thing is made and AFTER a
    thing is removed, so an interruption never leaves an installer-made thing that the record does not name."""
    ordered = [name for name in OWNED if name in set(names) | {MANIFEST_NAME}]
    atomic_write(prefix / MANIFEST_NAME, MANIFEST_HEAD + "\n" + "".join(name + "\n" for name in ordered))


def remove_owned(prefix: Path, name: str) -> bool:
    """Remove <prefix>/NAME, which the manifest names. A link is removed as a link: what it points at is not the
    installer's. True if something was there."""
    target = prefix / name
    if name not in OWNED or Path(os.path.realpath(target.parent)) != prefix:
        raise Stop(f"{target} is not directly inside {prefix}; nothing more was removed")
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    else:
        return False
    return True


def package_files(source: Path) -> list[str]:
    """The files a package consists of: the ones its SHA256SUMS lists, and the two that describe it."""
    names = []
    for line in (source / "SHA256SUMS").read_text("utf-8").splitlines():
        digest, _, name = line.partition("  ")
        if len(digest) != 64 or not name or os.path.isabs(name) or ".." in Path(name).parts:
            raise Stop("this package's SHA256SUMS has a line that is not 'checksum  relative/path'")
        names.append(name)
    return names + ["SHA256SUMS"]


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# Beta.2 fix16. A file of at least this size is read past the page cache when it is verified. On 21 December 2026 the
# reference device's launcher said NOT READY right after its page cache had been released: verifying the two model
# files (1.25 GB) had read them back into the cache, and MemFree, which the launch floor and the memory guard's start
# rule read, does not count cached pages as free.
PAST_CACHE_FROM = 16 * 1024 * 1024
DIRECT_BLOCK = 1 << 20  # a multiple of every block size in use; the buffer itself is page-aligned


def sha256_past_cache(path: Path) -> tuple[str, bool]:
    """(the file's SHA-256, whether it was read past the page cache). A direct read (O_DIRECT) puts nothing into the
    cache, so verifying a file leaves the device's free memory as it was; pages of the file that were cached already
    stay as they are (nothing is released or dropped here). Where the filesystem gives no direct reads, or one fails
    part-way, the whole file is read again the ordinary way: the SHA-256 is always that of every byte, and the
    second value says which way it was read."""
    flag = getattr(os, "O_DIRECT", None)
    if flag is not None:
        import mmap  # here, not at the top: this file also runs for a whole launch as the watch-run helper (fix13, A3)

        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_DIRECT | getattr(os, "O_CLOEXEC", 0))
        except OSError:
            descriptor = None
        if descriptor is not None:
            digest = hashlib.sha256()
            buffer = mmap.mmap(-1, DIRECT_BLOCK)
            view = memoryview(buffer)
            try:
                while True:
                    count = os.readv(descriptor, [buffer])
                    if count == 0:
                        return digest.hexdigest(), True
                    digest.update(view[:count])
            except OSError:
                pass  # read again below, from the first byte
            finally:
                view.release()
                buffer.close()
                os.close(descriptor)
    return file_sha256(path), False


def command_verify_package(args: argparse.Namespace) -> int:
    """The package is exactly its listed files: each is a regular file that equals its checksum, no directory or file
    in it is a link, and nothing else is in it (a stray module or a linked directory beside the checked files would
    be importable ahead of them)."""
    package = Path(os.path.realpath(args.package))
    if not (package / "SHA256SUMS").is_file() or not (package / "VERSION").is_file():
        raise Stop(f"{package} is not a complete package (SHA256SUMS or VERSION is missing)")
    listed = set(package_files(package))
    extra: list[str] = []
    for folder, folders, files in os.walk(package, followlinks=False):
        for name in folders + files:
            path = Path(folder) / name
            relative = str(path.relative_to(package))
            if path.is_symlink():
                extra.append(f"{relative} (a link)")
            elif name in files and relative not in listed:
                extra.append(relative)
    if extra:
        extra.sort()
        raise Stop(f"the package holds files that are not part of it: {', '.join(extra[:5])}"
                   f"{' ...' if len(extra) > 5 else ''}. Remove them, or extract the archive again and reinstall")
    for line in (package / "SHA256SUMS").read_text("utf-8").splitlines():
        digest, _, name = line.partition("  ")
        target = package / name
        if not target.is_file() or file_sha256(target) != digest:
            raise Stop(f"{name} is missing or differs from its checksum. Extract the archive again and reinstall; never "
                       "edit the package's files")
    return 0


DATA_FOLDERS = ("config", "identity", os.path.join("identity", "inbox"), "observe")


def check_data_directory(data: Path) -> None:
    """Refusals only, nothing changed: the data directory is the installer's to use, and nothing in it that the
    installer would write into is a link or something other than a directory."""
    if os.path.lexists(data):
        if not data.is_dir():
            raise Stop(f"{data} is not a directory. Choose another --data-dir (nothing was changed)")
        if any(data.iterdir()) and not (data / DATA_MARKER).is_file():
            raise Stop(f"{data} already holds something that this installer did not make: it is never reused or "
                       "written into. Choose another --data-dir (nothing was changed)")
    for name in DATA_FOLDERS:
        folder = data / name
        if os.path.lexists(folder) and (folder.is_symlink() or not folder.is_dir()):
            raise Stop(f"{folder} is a link or is not a directory: the installer writes nothing through it. Remove it "
                       "yourself (what it points at is left alone), or choose another --data-dir (nothing was changed)")


def prepare_data_directory(data: Path, templates: dict[str, str]) -> bool:
    """The marker first, then the folders, then the two default settings files where none is there. A file or a
    link that is already there is the tester's: it is kept and never written through. True if the directory is new."""
    created = not os.path.lexists(data)
    if created:
        os.makedirs(data, mode=0o700)
        os.chmod(data, 0o700)
    marker = data / DATA_MARKER
    if not os.path.lexists(marker):
        atomic_write(marker, DATA_MARKER_TEXT)  # before anything else: a later attempt then knows the directory
    for name in DATA_FOLDERS:
        folder = data / name
        if not os.path.lexists(folder):
            os.mkdir(folder, 0o700)
            os.chmod(folder, 0o700)
    for name, template in templates.items():
        target = data / "config" / name
        if target.is_symlink():
            say(f"kept: {target} is a link you made; the installer does not write through it")
        elif os.path.lexists(target):
            say(f"kept: {target} (your configuration is never overwritten)")
        else:
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(template)
            say(f"wrote: {target}")
    return created


def command_install(args: argparse.Namespace) -> int:
    """One recoverable transaction. Every refusal comes first and changes nothing. Then the ownership record is
    written before each thing it names is made, the new package is copied beside the installed one and checked, and
    only then takes its place: an interruption at any point leaves a state that running install.sh again completes,
    with the previous package still usable until the new one is in place and the tester's data untouched."""
    source = Path(os.path.realpath(args.source))
    prefix = absolute(args.prefix, "--prefix")
    home = Path(os.path.realpath(Path.home()))
    if prefix in (Path("/"), home) or inside(source, prefix):
        raise Stop(f"--prefix {prefix} is the home directory, the file system's root or holds the extracted archive: "
                   "choose a directory of its own, for example ~/sentinel-beta")
    existing = read_manifest(prefix) if prefix.is_dir() else None
    if os.path.lexists(prefix) and existing is None and (not prefix.is_dir() or any(prefix.iterdir())):
        raise Stop(f"{prefix} exists and was not made by this installer: choose another --prefix (nothing was changed)")
    owned = set(existing or [])
    if DATA_REMOVAL_NAME in owned:
        raise Stop(f"an uninstall of {prefix} was deleting your Sentinel data and did not finish. Finish it first: bash "
                   f"{prefix / 'uninstall.sh'} --delete-data (or without --delete-data to keep what is left), then "
                   "install again (nothing was changed)")
    for name in ("package", "package.new", "package.old", CONF_NAME):
        if os.path.lexists(prefix / name) and name not in owned:
            raise Stop(f"{prefix / name} exists and was not made by this installer: it is neither used nor removed. "
                       "Move it away yourself, then install again (nothing was changed)")
    previous = read_conf(prefix / CONF_NAME).get("DATA_DIR") if CONF_NAME in owned else None
    data = absolute(args.data_dir or previous or str(home / "sentinel-beta-data"), "--data-dir")
    if previous and Path(previous) != data:
        raise Stop(f"{prefix} is installed with the data directory {previous}; installing again with another one would "
                   f"leave that data behind. Use --data-dir {previous}, or uninstall first (nothing was changed)")
    if data in (Path("/"), home) or inside(data, prefix) or inside(prefix, data) or inside(source, data):
        raise Stop(f"--data-dir {data} must be a directory of its own, outside {prefix} (nothing was changed)")
    check_data_directory(data)
    files = package_files(source)
    templates = {"live.yaml": (source / "templates" / "live.yaml").read_text("utf-8"), "site.conf": SITE_TEMPLATE}

    # ---- the tester's data directory: only ever added to ----
    created = prepare_data_directory(data, templates)

    # ---- the package: recorded as the installer's, staged, checked, then put in place ----
    prefix.mkdir(parents=True, exist_ok=True)
    write_manifest(prefix, owned | {"package.new"})
    remove_owned(prefix, "package.new")  # only ever a leftover of an interrupted installation: the record names it
    staged = prefix / "package.new"
    os.mkdir(staged)
    for name in files:
        target = staged / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, target)
        os.chmod(target, 0o755 if os.access(source / name, os.X_OK) else 0o644)
    for line in (staged / "SHA256SUMS").read_text("utf-8").splitlines():
        digest, _, name = line.partition("  ")
        if file_sha256(staged / name) != digest:
            raise Stop(f"{name} did not copy intact; run install.sh again (the installed package, if any, is unchanged)")
    installed = prefix / "package"
    write_manifest(prefix, owned | {"package.new", "package.old", "package"})
    remove_owned(prefix, "package.old")
    if os.path.lexists(installed):
        os.rename(installed, prefix / "package.old")  # the previous copy stays whole until the new one is in place
    os.rename(staged, installed)
    conf = {"DATA_DIR": str(data), "PYTHON310": args.python310, "TENSORRT_PYTHON": args.tensorrt_python or "",
            "PACKAGE_VERSION": (installed / "VERSION").read_text("utf-8").splitlines()[0]}
    write_manifest(prefix, owned | {"package.old", "package", CONF_NAME})
    for key, value in conf.items():
        if "\n" in value or "\r" in value:
            raise Stop(f"{key} holds a line break: not written")
    atomic_write(prefix / CONF_NAME, "# Written by install.sh; rewritten by every installation. Your own settings are "
                 "in the data directory.\n" + "".join(f"{key}={value}\n" for key, value in conf.items()))
    remove_owned(prefix, "package.old")
    for name in ("uninstall.sh", "uninstall-helper.py"):  # a cleanup entry left by an earlier "--keep-assets"
        if name in owned:
            remove_owned(prefix, name)
    write_manifest(prefix, (owned - set(OWNED_TRANSIENT) - set(OWNED_CLEANUP)) | set(OWNED_ALWAYS))

    if (data / "identity" / "gallery.sealed").exists():
        say(f"kept: {data / 'identity'} (an enrollment is there; the installer never reads or changes it)")
    say(f"installed: {installed}")
    say(f"data directory: {data}" + (" (created)" if created else " (kept)"))
    return 0


def command_own(args: argparse.Namespace) -> int:
    prefix = absolute(args.prefix, "--prefix")
    names = read_manifest(prefix)
    if names is None:
        raise Stop(f"{prefix} holds no installation")
    if args.name not in OWNED_LATER:
        raise Stop(f"'{args.name}' is not something the installer makes")
    if os.path.lexists(prefix / args.name) and args.name not in names:
        raise Stop(f"{prefix / args.name} exists and was not made by this installer: it is neither used nor removed. "
                   "Move it away yourself, then run this again")
    write_manifest(prefix, set(names) | {args.name})
    return 0


def command_local_env(args: argparse.Namespace) -> int:
    """Makes, once, the installation's own places for caches, settings and temporary files, and prints one
    NAME=directory line for each variable that lib/common.sh then exports (a line with nothing after the = names a
    variable it removes). Recorded as the installer's before anything is made; a directory of that name that the
    installer did not make, a link, or a place that resolves outside the installation is refused and left alone."""
    paths = resolved_paths(Path(args.package))
    prefix = Path(paths["PREFIX"])
    names = read_manifest(prefix)
    if names is None:
        raise Stop(f"{prefix} holds no installation (no {MANIFEST_NAME}); install first: bash install.sh")
    for name in LOCAL_TOP:
        top = prefix / name
        if os.path.lexists(top) and name not in names:
            raise Stop(f"{top} exists and was not made by this installer: it is neither used nor removed. "
                       "Move it away yourself, then run this again")
    if not set(LOCAL_TOP) <= set(names):
        write_manifest(prefix, set(names) | set(LOCAL_TOP))  # recorded before it is made
    lines = []
    for variable, folder in local_locations(prefix).items():
        current = prefix
        for part in folder.relative_to(prefix).parts:
            current = current / part
            if current.is_symlink() or (os.path.lexists(current) and not current.is_dir()):
                raise Stop(f"{current} is a link or is not a directory: this installation keeps its caches and "
                           "temporary files in directories of its own and writes nothing through a link. Remove it "
                           "yourself (what it points at is left alone), then run this again")
            if not os.path.lexists(current):
                try:
                    os.mkdir(current, 0o700)
                    os.chmod(current, 0o700)
                except FileExistsError:  # another script of this installation made it at the same moment
                    if current.is_symlink() or not current.is_dir():
                        raise Stop(f"{current} is a link or is not a directory; nothing was set") from None
        if not inside(folder, prefix) or "\n" in str(folder):
            raise Stop(f"{folder} does not resolve inside {prefix}: nothing was set")
        lines.append(f"{variable}={folder}")
    for line in lines + [f"{variable}=" for variable in LOCAL_UNSET] + [f"LOCAL_ENV_COUNT={len(lines) + len(LOCAL_UNSET)}"]:
        say(line)
    return 0


CLEANUP_SCRIPT = """#!/bin/bash
# Left here by the Sentinel personal-beta uninstaller. It removes what is still the installer's in this directory:
# the assets you asked it to keep, or the rest of an uninstall that was interrupted. It removes nothing else. Your
# data directory's Sentinel data only with --delete-data, after a preview and DELETE typed (this finishes a deletion
# that was interrupted, too).   bash uninstall.sh [--keep-assets] [--yes] [--delete-data] [--preview]
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
[ "$(id -u)" != 0 ] || { echo "STOP: run as your own user, without sudo" >&2; exit 1; }
cd / && exec python3 -I -B "$HERE/uninstall-helper.py" uninstall --prefix "$HERE" "$@"
"""


# ---------------------------------------------------------------- the tester's data: deleted only on request (P3, E14)
#
# The second of uninstall's two data choices: remove the app AND delete the local Sentinel data. What is deleted is
# found by location alone: the names the installer, the launcher, the enrollment and the guarded builds write in the
# data directory. Nothing is read, opened or decrypted, so it needs neither the runtime's environment nor cryptography
# (the sealed gallery is deleted as a file, like the rest). Anything else there is not Sentinel's: listed and kept.
# A link where one of Sentinel's files would be is removed as a link; a link where one of its folders would be is not
# followed, and what it points at is not deleted (the installer makes neither).

STAMP = r"\d{8}T\d{6}Z"  # date -u +%Y%m%dT%H%M%SZ, as start.sh and guarded_build.py name their records


def _temporary(name: str) -> str:
    """The temporary file atomic_write (and guarded_build.py's state) leaves for ``name`` if it is interrupted."""
    return rf"\.{re.escape(name)}\.\d+\.tmp"


# live.zones.json: the zones saved from the dashboard's editor (beta.2 S3; sentinel.config.saved_zones_path), written
# by the runtime beside live.yaml, which is never rewritten
CONFIG_FILES = ("live.yaml", "live.zones.json", "site.conf", "device-artifacts.json")
# E21: the diagnostic raw embedding captures of `sentinel run --face-capture-raw NAME` (validation runs only, never the
# launcher's): each in a private folder of its own in the identity folder's raw-captures/, holding the sealed capture
# (identity.experiment.RAW_FILE) and, if its write was interrupted, the temporary file of that write
RAW_CAPTURES = os.path.join("identity", "raw-captures")
RAW_CAPTURE_FILE = "raw-capture.sealed"
# Sentinel's folders in the data directory, most private first (the order of deletion): what each holds, the names of
# its files, the patterns of its files, the patterns of its folders that are deleted whole, and whether everything in
# it is Sentinel's (the inbox: the enrollment's photo copies, which the gallery's own purge deletes too). In a folder of
# stores (STORES: raw-captures), the names and patterns are those of each store's files: every folder in it is one store,
# its matching files are deleted, anything else in it is kept, and each store's folder goes once it is empty.
DATA_FOLDERS_OWNED = (
    ("identity", "your enrollment: the sealed gallery, its staged and previous copies, its lock, the audit log",
     ("gallery.sealed", ".gallery.sealed.staged", ".gallery.sealed.previous", ".gallery.lock", "audit.jsonl"), (), (),
     False),
    (os.path.join("identity", "inbox"), "your enrollment's photo copies (everything in the inbox)", (), (), (), True),
    (RAW_CAPTURES, "your diagnostic raw embedding captures (sentinel run --face-capture-raw, validation runs only): "
     "the sealed capture in each capture's folder", (RAW_CAPTURE_FILE,), (_temporary(RAW_CAPTURE_FILE),), (), False),
    ("observe", "your run records: each run's incidents and their pictures, its launch and guard records, and what "
     "the headless preparation did (prepare-headless.sh)", ("headless-preparation.txt",), (), (rf"obs-{STAMP}",), False),
    ("builds", "your build records (guarded-build.sh)", ("lock", "state.json", "STOP-REQUEST"),
     (rf"refused-(engine|llama)-{STAMP}\.txt", _temporary("state.json")), (rf"(engine|llama)-{STAMP}",), False),
    ("config", "your configuration and settings, the zones saved from the dashboard, and the device-artifacts record",
     CONFIG_FILES,
     tuple(_temporary(name) for name in CONFIG_FILES), (), False),
)
STORES = (RAW_CAPTURES,)
NOT_LOCAL = ("Not on this device, so not deleted here: copies or exports you made, backups, and notifications already "
             "delivered elsewhere, and a raw capture written with --face-capture-raw to a folder of your own naming "
             "outside this data directory.")


def _is_dir(path: Path) -> bool:
    """A directory itself, not a link to one."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False


def _reached_without_links(data: Path, key: str) -> bool:
    """Every folder from ``data`` down to ``data/key`` is a directory itself: nothing on the way is a link, so
    nothing found below it lies outside the data directory (identity/inbox through a linked identity would)."""
    path = data
    for part in Path(key).parts:
        path = path / part
        if not _is_dir(path):
            return False
    return True


class DataPlan:
    """What the delete-data choice deletes in ``data``, found by location as the directory is now: ``targets`` (path
    and the folder it is Sentinel's in), ``kept`` (path and why) and ``refusal`` (why nothing may be deleted)."""

    def __init__(self, data: Path) -> None:
        self.data = data
        self.targets: list[tuple[Path, str]] = []
        self.kept: list[tuple[Path, str]] = []
        self.refusal: str | None = None
        if not os.path.lexists(data):
            return  # nothing there, nothing to delete
        if not _is_dir(data):
            self.refusal = f"{data} is a link or is not a directory: nothing is deleted through it"
            return
        marker = data / DATA_MARKER
        if not os.path.lexists(marker) or not stat.S_ISREG(os.lstat(marker).st_mode):
            self.refusal = f"{data} is not marked as this installer's data directory ({DATA_MARKER}): nothing in it is deleted"
            return
        tops = {key for key, *_ in DATA_FOLDERS_OWNED if os.sep not in key}
        self.kept += [(data / name, "not made by Sentinel") for name in sorted(os.listdir(data))
                      if name != DATA_MARKER and name not in tops]
        for key, _, names, patterns, wholes, everything in DATA_FOLDERS_OWNED:
            folder = data / key
            parent = os.path.dirname(key)
            if parent and not _reached_without_links(data, parent):
                continue  # below a folder that is a link or not there: reported with that folder, never reached
            if not os.path.lexists(folder):
                continue
            if not _is_dir(folder):
                self.kept.append((folder, "a link or a file where Sentinel's folder would be: not followed, not deleted"))
                continue
            inner = {os.path.basename(k) for k, *_ in DATA_FOLDERS_OWNED if os.path.dirname(k) == key}
            if key in STORES:
                self._stores(folder, key, names, patterns)
                continue
            for name in sorted(os.listdir(folder)):
                if name in inner:
                    continue  # one of Sentinel's folders: taken by itself
                path = folder / name
                whole = _is_dir(path) and any(re.fullmatch(pattern, name) for pattern in wholes)
                single = not _is_dir(path) and (name in names or any(re.fullmatch(p, name) for p in patterns))
                if everything or whole or single:
                    self.targets.append((path, key))
                else:
                    self.kept.append((path, "not made by Sentinel"))

    def _stores(self, folder: Path, key: str, names: tuple[str, ...], patterns: tuple[str, ...]) -> None:
        """A folder of stores (E21): each folder in it is one store, found by location; its files of those names or
        patterns are Sentinel's, nothing else in it is. A link or a file in the folder itself is not a store: kept."""
        for name in sorted(os.listdir(folder)):
            store = folder / name
            if not _is_dir(store):
                self.kept.append((store, "a link or a file where a capture's folder would be: not followed, not deleted"))
                continue
            for item in sorted(os.listdir(store)):
                path = store / item
                if not _is_dir(path) and (item in names or any(re.fullmatch(p, item) for p in patterns)):
                    self.targets.append((path, key))
                else:
                    self.kept.append((path, "not made by Sentinel"))

    def folders(self) -> list[Path]:
        """Sentinel's own folders here (directories, not links), deepest first: each removed once it is empty; the
        stores' folders (E21) before the folder that holds them."""
        keys = sorted((key for key, *_ in DATA_FOLDERS_OWNED), key=lambda key: -key.count(os.sep))
        found = []
        for key in keys:
            if not _reached_without_links(self.data, key):
                continue
            if key in STORES:
                folder = self.data / key
                found += [folder / name for name in sorted(os.listdir(folder)) if _is_dir(folder / name)]
            found.append(self.data / key)
        return found


def _size(path: Path) -> str:
    """Files and bytes at ``path``, links not followed, as the preview says it."""
    if not _is_dir(path):
        return f"{os.lstat(path).st_size} bytes"
    files = size = 0
    for folder, _, names in os.walk(path, followlinks=False):
        for name in names:
            files += 1
            try:
                size += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    return f"a folder: {files} file(s), {size} bytes"


def show_data_plan(plan: DataPlan) -> None:
    say(f"It also DELETES your local Sentinel data in {plan.data}, found by where Sentinel writes it (nothing is read "
        "or decrypted):")
    if not plan.targets:
        say("  nothing of Sentinel's is there")
    for key, what, *_ in DATA_FOLDERS_OWNED:
        mine = [path for path, owner in plan.targets if owner == key]
        if mine:
            say(f"  {what}:")
            for path in mine:
                say(f"    {path}  ({_size(path)})")
    for path, why in plan.kept:
        say(f"  KEPT: {path} ({why})")
    say(f"  {NOT_LOCAL}")


def delete_by_location(path: Path) -> str | None:
    """Delete one target where it is (a folder with everything in it; a link as a link), then look at that location
    again: None when nothing is there any more, else why something still is."""
    reason = "still there"
    try:
        if _is_dir(path):
            shutil.rmtree(path)  # never follows a link inside it
        else:
            os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
    return reason if os.path.lexists(path) else None


def delete_data(plan: DataPlan) -> list[tuple[Path, str]]:
    """Delete every target in order; look at every location again (a new plan of the directory as it is then); only
    when nothing of Sentinel's is left, remove its emptied folders, the marker, and the directory if it is empty.
    Returns what of Sentinel's is still there, with why."""
    failed = {path: reason for path, _ in plan.targets if (reason := delete_by_location(path)) is not None}
    left = [(path, failed.get(path, "still there")) for path, _ in DataPlan(plan.data).targets]
    if left:
        return left
    for folder in plan.folders():
        try:
            folder.rmdir()
        except OSError:
            pass  # it holds something that is not Sentinel's: kept, and listed
    reason = delete_by_location(plan.data / DATA_MARKER)
    if reason is not None:
        return [(plan.data / DATA_MARKER, reason)]
    try:
        plan.data.rmdir()
    except OSError:
        pass  # it holds the tester's own files: kept, and listed
    return []


def read_removal_record(prefix: Path, names: list[str]) -> dict[str, str] | None:
    """The record of a confirmed deletion of the tester's data that has not finished, if there is one."""
    path = prefix / DATA_REMOVAL_NAME
    if DATA_REMOVAL_NAME not in names or path.is_symlink() or not path.is_file():
        return None
    try:
        record = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        record = None
    return record if isinstance(record, dict) else {"data_dir": "", "confirmed_utc": "unknown"}


def command_uninstall(args: argparse.Namespace) -> int:
    """Removes what the manifest names and nothing else. Restartable: a cleanup entry (uninstall.sh and its helper)
    is put in the prefix first and removed last, so an interrupted uninstall, or assets kept on purpose, can always
    be finished with `bash <prefix>/uninstall.sh`.

    The data directory: the first choice (the default) keeps it and says where it is. The second, --delete-data,
    shows what of Sentinel's it would delete there and what it keeps, and goes on only when DELETE is typed (--yes
    never answers it). It deletes the data first, while the installation still says where the data is; a record of
    the confirmed deletion stays in the prefix until every location has been looked at again and nothing of
    Sentinel's is left. If something is left (an interruption, a file that cannot be deleted), nothing of the app is
    removed and the same command finishes it. --preview shows either choice and changes nothing."""
    prefix = absolute(args.prefix, "--prefix")
    names = read_manifest(prefix)
    if names is None:
        raise Stop(f"{prefix} holds no installation of this package (no {MANIFEST_NAME}); nothing was removed")
    running = active_processes(prefix)
    if running:
        raise Stop(f"something from this installation is still running (process {', '.join(map(str, running))}). "
                   f"Stop it first: bash {prefix / 'package' / 'stop.sh'} (nothing was removed)")
    for name in OWNED_CLEANUP + (DATA_REMOVAL_NAME,):
        if os.path.lexists(prefix / name) and name not in names:
            raise Stop(f"{prefix / name} exists and was not made by this installer: move it away yourself, then "
                       "uninstall again (nothing was removed)")
    record = read_removal_record(prefix, names)
    data = read_conf(prefix / CONF_NAME).get("DATA_DIR", "") or (record or {}).get("data_dir", "")
    keep = {"assets"} if args.keep_assets and "assets" in names else set()
    plan = None
    if args.delete_data:
        if not data:
            raise Stop("no data directory is recorded for this installation; nothing was removed")
        plan = DataPlan(Path(data))
        if plan.refusal and record is not None and record.get("data_dir") == data \
                and os.path.lexists(data) and not os.path.lexists(Path(data) / DATA_MARKER):
            plan.refusal = None  # the marker is deleted last: this deletion got that far, nothing of Sentinel's is left
        if plan.refusal:
            raise Stop(f"{plan.refusal} (nothing was removed)")
    say(f"This removes what the installer made in {prefix}: "
        + ", ".join(name for name in OWNED_LATER + ("package", CONF_NAME) if name in names and name not in keep)
        + (f". It keeps {prefix / 'assets'}" if keep else "") + ".")
    if record is not None:
        say(f"An earlier uninstall was deleting your Sentinel data (confirmed {record.get('confirmed_utc', 'unknown')}) "
            "and did not finish.")
    if plan is not None:
        show_data_plan(plan)
    else:
        say(f"It does NOT remove your data{(' at ' + data) if data else ''}, or anything else in {prefix}.")
        if data:
            say("The other choice, to remove the app and delete your local Sentinel data: add --delete-data (it shows "
                "what it would delete, and goes on only when you type DELETE).")
    if args.preview:
        say("PREVIEW: nothing was removed or changed.")
        return 0
    if plan is not None:
        say("type DELETE to remove the app and delete the data listed above, or press Enter to keep everything: ")
        if sys.stdin.readline().strip() != "DELETE":
            raise Stop("nothing was removed or deleted")
    elif not args.yes:
        say("type UNINSTALL to remove it, or press Enter to keep everything: ")
        if sys.stdin.readline().strip() != "UNINSTALL":
            raise Stop("nothing was removed")

    helper = Path(__file__).read_bytes()
    owned = set(names) | set(OWNED_CLEANUP)
    write_manifest(prefix, owned)
    for name, content, mode in (("uninstall-helper.py", helper, 0o644), ("uninstall.sh", CLEANUP_SCRIPT.encode(), 0o755)):
        if Path(os.path.realpath(__file__)) != prefix / name:
            remove_owned(prefix, name)
            descriptor = os.open(prefix / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
    if plan is not None:
        # recorded before the first deletion, and kept until nothing of Sentinel's is left in the data directory
        owned.add(DATA_REMOVAL_NAME)
        write_manifest(prefix, owned)
        atomic_write(prefix / DATA_REMOVAL_NAME, json.dumps({
            "schema": "sentinel-beta-data-removal/1", "data_dir": str(plan.data),
            "confirmed_utc": (record or {}).get("confirmed_utc") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}) + "\n",
            0o600)
        left = delete_data(plan)
        if left:
            for path, why in left:
                say(f"NOT DELETED: {path} ({why})")
            say(f"The deletion of your Sentinel data is INCOMPLETE: {len(left)} item(s) above are still there. Nothing "
                f"of the app was removed. Once they can be deleted, finish it with: "
                f"bash {prefix / 'uninstall.sh'} --delete-data")
            return 1
        say(f"deleted: your Sentinel data in {plan.data} ({len(plan.targets)} item(s), each looked at again where it was)")
        for path, why in plan.kept:
            say(f"kept: {path} ({why})")
        say(NOT_LOCAL)
        remove_owned(prefix, DATA_REMOVAL_NAME)
        owned.discard(DATA_REMOVAL_NAME)
        write_manifest(prefix, owned)
    elif record is not None:
        say(f"The earlier deletion stays unfinished: what is left of your data at {data or 'its directory'} is kept now.")
        remove_owned(prefix, DATA_REMOVAL_NAME)
        owned.discard(DATA_REMOVAL_NAME)
        write_manifest(prefix, owned)
    for name in OWNED_LATER + OWNED_TRANSIENT + ("package", CONF_NAME):
        if name not in owned or name in keep:
            continue
        if remove_owned(prefix, name):
            say(f"removed: {prefix / name}")
        owned.discard(name)
        write_manifest(prefix, owned)
    if keep:
        say(f"kept at your request: {prefix / 'assets'}")
        say(f"To remove it later: bash {prefix / 'uninstall.sh'}")
    else:
        for name in OWNED_CLEANUP:
            remove_owned(prefix, name)
        (prefix / MANIFEST_NAME).unlink()
    ours = set(OWNED_CLEANUP) | {"assets", MANIFEST_NAME} if keep else set()
    left_in_prefix = sorted(p.name for p in prefix.iterdir() if p.name not in ours)
    if left_in_prefix:
        say(f"left in place, not made by this installer: {', '.join(str(prefix / name) for name in left_in_prefix)}")
    elif not keep:
        prefix.rmdir()
        say(f"removed: {prefix}")
    if data and plan is None:
        say(f"NOT removed, yours to keep or delete: {data} (your configuration, your enrollment and your run records)")
    return 0


# ---------------------------------------------------------------- settings

def command_configure(args: argparse.Namespace) -> int:
    paths = resolved_paths(Path(args.package))
    site = Path(paths["SITE"])
    if args.set:
        if site.is_symlink():
            raise Stop(f"{site} is a link you made: it is not written through or replaced. Edit the file it points at "
                       "yourself (KEY=/absolute/path lines)")
        values = read_conf(site)
        for item in args.set:
            key, separator, value = item.partition("=")
            if not separator or key not in SITE_KEYS:
                raise Stop(f"--set takes KEY=/absolute/path with KEY one of: {', '.join(SITE_KEYS)}")
            if value:
                values[key] = str(absolute(value, key))
            else:
                values.pop(key, None)  # KEY= goes back to the file under <prefix>/assets
        write_conf(site, {key: values[key] for key in SITE_KEYS if key in values}, SITE_TEMPLATE)
        paths = resolved_paths(Path(args.package))
    say(f"configuration file: {paths['CONFIG']}")
    say(f"your settings:      {paths['SITE']}")
    # What each feature needs, and whether it is there. Which features a launch starts is what the configuration
    # file enables (check.sh says it); core monitoring needs the detector engine and nothing below it in this list.
    enrolled = (Path(paths["IDENT"]) / "gallery.sealed").exists()
    for feature, keys in ((CORE, ("ENGINE",)), (CHAT, ("LLAMA_SERVER", "SCENE_MODEL", "SCENE_MMPROJ")),
                          (FACE, ("WEIGHTS_DIR", "IDENT"))):
        say(f"{FEATURE_NAMES[feature]}:" + ("" if feature == CORE else "  (optional; only if your configuration enables it)"))
        for key in keys:
            there = "present" if Path(paths[key]).exists() else ("MISSING" if feature == CORE else "not there")
            say(f"  {key:<13} {paths[key]}  [{there}]")
        if feature == FACE:
            say(f"  enrollment    {'present' if enrolled else 'none (needed for face recognition only: QUICKSTART.md, Enrollment)'}")
    # where the installed libraries keep caches, settings and temporary files (shown only; the scripts make them)
    prefix = Path(paths["PREFIX"])
    for name, what in (("cache", "library caches and settings"), ("tmp", "temporary files")):
        there = "present" if (prefix / name).is_dir() and not (prefix / name).is_symlink() else "not made yet"
        say(f"  {what + ':':<28} {prefix / name}  [{there}]")
    return 0


# ---------------------------------------------------------------- assets

ASSET_SETTINGS = {"scene_model": "SCENE_MODEL", "scene_mmproj": "SCENE_MMPROJ", "llama_server": "LLAMA_SERVER",
                  "detector_engine": "ENGINE"}


def asset_target(paths: dict[str, str], asset: dict) -> Path:
    """Where an asset is: the tester's own setting when one names it, else its place under <prefix>/assets."""
    own = read_conf(Path(paths["SITE"])).get(ASSET_SETTINGS.get(asset["id"], ""))
    if own:
        return Path(own)
    relative = Path(asset["path"])
    if relative.parts[:1] == ("deepface-home",):
        return Path(paths["DEEPFACE_HOME_DIR"]).joinpath(*relative.parts[1:])
    return Path(paths["ASSETS"]) / relative


def check_file(asset: dict, target: Path, notes: list[str] | None = None) -> str | None:
    """None when the file is the one the manifest names; else what is wrong with it. A large file is read past the
    page cache (sha256_past_cache); where that was not possible, ``notes`` (if given) is told, so that the caller
    can say that the file's bytes may now count as cache."""
    if not target.is_file():
        return "MISSING"
    size = target.stat().st_size
    if asset.get("size") is not None and size != int(asset["size"]):
        return f"WRONG SIZE ({size} bytes, expected {asset['size']})"
    if asset.get("sha256"):
        if size >= PAST_CACHE_FROM:
            digest, direct = sha256_past_cache(target)
            if not direct and notes is not None:
                notes.append(f"read through the page cache (this filesystem gives no direct reads): its {size} bytes "
                             "may now count as cache, not as free memory")
        else:
            digest = file_sha256(target)
        if digest != asset["sha256"]:
            return "WRONG CHECKSUM"
    return None


def write_note(paths: dict[str, str], asset_id: str, note: dict) -> None:
    """What a step of this package observed itself about an asset it has just made or downloaded, kept under
    <prefix>/assets/provenance/ for the device-artifacts record (lib/artifacts.py). A note is only ever written by
    the step that did the work, and names the SHA-256 of what it produced: a file with other bytes is not its."""
    folder = Path(paths["ASSETS"]) / "provenance"
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / f"{asset_id}.json", json.dumps(note, indent=1, sort_keys=True) + "\n", 0o600)


def download(url: str, target: Path, token: str | None) -> None:
    # beta.2 fix13 (A3): imported here, not at the top. Only a download needs it, and this file also runs for a whole
    # launch as the launcher's watch-run helper, which the memory guard's first reading counts: with the HTTP client,
    # TLS and the mail parser behind it, it was 2.6 MB of that helper's own memory (measured on the reference device)
    import urllib.request

    request = urllib.request.Request(url)
    if token and url.startswith("https://huggingface.co/"):
        request.add_header("Authorization", f"Bearer {token}")  # the tester's own; never printed or stored
    with urllib.request.urlopen(request, timeout=60) as response, target.open("wb") as handle:  # noqa: S310
        shutil.copyfileobj(response, handle, 1 << 20)


def command_fetch(args: argparse.Namespace) -> int:
    paths = resolved_paths(Path(args.package))
    manifest = Path(args.manifest) if args.manifest else Path(paths["PKG"]) / "manifest" / "assets.json"
    features = parse_features(args.features)
    failed = 0
    for asset in load_assets(manifest):
        if asset.get("kind") != "download" or (args.only and asset["id"] != args.only):
            continue
        if not args.only and not needed(asset, features):  # --only names a file itself, whatever it is for
            say(f"asset {asset['id']}: not downloaded: only {FEATURE_NAMES[ASSET_FEATURE[asset['id']]]} uses it "
                f"(to get it: bash fetch-assets.sh --features {ASSET_FEATURE[asset['id']]})")
            continue
        target = asset_target(paths, asset)
        if check_file(asset, target) is None:
            say(f"asset {asset['id']}: ok, already there ({target})")
            continue
        if target.exists():
            say(f"asset {asset['id']}: {check_file(asset, target)} at {target}: it is NOT replaced. Move it away yourself, "
                "then run this again")
            failed += 1
            continue
        if not inside(target, Path(paths["PREFIX"])):
            say(f"asset {asset['id']}: MISSING at {target}, a place you set yourself: nothing is downloaded outside the "
                "installation. Put the file there, or clear the setting (configure.sh --set KEY=)")
            failed += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        say(f"asset {asset['id']}: downloading {asset['url']}")
        try:
            download(asset["url"], part, os.environ.get("HF_TOKEN"))
        except Exception as error:  # noqa: BLE001 - every failure is reported the same way, without the request's details
            part.unlink(missing_ok=True)
            say(f"asset {asset['id']}: the download failed ({type(error).__name__}). Check the network and the address in "
                f"{manifest}, then run this again")
            failed += 1
            continue
        problem = check_file(asset, part)
        if problem is not None:
            part.unlink()
            say(f"asset {asset['id']}: the downloaded file is not the pinned one ({problem}); it was deleted. The upstream "
                "file may have changed: do not use another file, report it")
            failed += 1
            continue
        os.replace(part, target)
        try:  # this step downloaded it from the pinned address and it equals the pinned checksum: noted as observed
            write_note(paths, asset["id"], {
                "observed": "downloaded_by_package_step", "step": "fetch-assets.sh", "url": asset["url"],
                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sha256": asset.get("sha256"),
                "bytes": target.stat().st_size, "target": str(target),  # this very copy: its place and its time
                "mtime_utc": datetime.fromtimestamp(target.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")})
        except OSError as error:
            say(f"asset {asset['id']}: the download could not be noted ({type(error).__name__}); a record will say "
                "that the file equals the pinned checksum, not that this package downloaded it")
        say(f"asset {asset['id']}: ok ({target})")
    return 1 if failed else 0


def command_verify(args: argparse.Namespace) -> int:
    """Every asset the selected features need is there (a download: the pinned file). An asset of a feature that is
    not selected is not looked at: it may be absent, and core monitoring needs none of the optional ones."""
    paths = resolved_paths(Path(args.package))
    manifest = Path(args.manifest) if args.manifest else Path(paths["PKG"]) / "manifest" / "assets.json"
    features = parse_features(args.features)
    failed = 0
    for asset in load_assets(manifest):
        if not needed(asset, features):
            say(f"asset {asset['id']}: not needed ({FEATURE_NAMES[ASSET_FEATURE[asset['id']]]} is not selected)")
            continue
        target = asset_target(paths, asset)
        notes: list[str] = []
        if asset.get("kind") == "download":
            problem = check_file(asset, target, notes)
        else:  # built on this device: there is no checksum to compare; the scripts that use it check it further
            problem = None if target.is_file() else "MISSING"
        if problem is None:
            say(f"asset {asset['id']}: ok")
            for note in notes:  # beta.2 fix16: a large file that could not be read past the page cache
                say(f"asset {asset['id']}: {note}")
        else:
            failed += 1
            say(f"asset {asset['id']}: {problem} ({target}). {asset.get('how', '')}".rstrip())
    return 1 if failed else 0


def command_asset(args: argparse.Namespace) -> int:
    paths = resolved_paths(Path(args.package))
    for asset in load_assets(Path(paths["PKG"]) / "manifest" / "assets.json"):
        if asset["id"] == args.id:
            value = str(asset_target(paths, asset)) if args.field == "target" else asset.get(args.field)
            if value is None:
                raise Stop(f"asset {args.id} has no '{args.field}'")
            say(" ".join(value) if isinstance(value, list) else json.dumps(value, sort_keys=True)
                if isinstance(value, dict) else str(value))
            return 0
    raise Stop(f"no asset '{args.id}' in the manifest")


# ---------------------------------------------------------------- processes: this user's own, by exact identity
#
# No pattern is ever matched against a command line (a path may hold "+", "[" or a space, and one path may be the
# beginning of another). A process is identified by its number together with its start time, its owner, and its
# arguments compared whole; it is signalled through a handle on the process itself, after that identity is checked
# again. Whether a process belongs to a run is known from the record made while the run was alive (it descended from
# the run's guard), never from its name or its port.

PROC = Path("/proc")


def process(pid: int) -> dict | None:
    """One process of this user as /proc shows it now; None if it has gone or is another user's."""
    base = PROC / str(pid)
    try:
        if os.stat(base).st_uid != os.getuid():
            return None
        stat = (base / "stat").read_text("utf-8", errors="replace")
        fields = stat[stat.rindex(")") + 2:].split()
        argv = [part.decode("utf-8", "replace") for part in (base / "cmdline").read_bytes().split(b"\0") if part]
    except (OSError, ValueError):
        return None
    try:
        exe = os.readlink(base / "exe")
    except OSError:
        exe = ""
    try:
        return {"pid": pid, "state": fields[0], "ppid": int(fields[1]), "start": int(fields[19]), "argv": argv,
                "exe": exe, "comm": stat[stat.index("(") + 1:stat.rindex(")")]}
    except (ValueError, IndexError):
        return None


def processes() -> list[dict]:
    found = []
    for entry in os.listdir(PROC):
        if entry.isdigit():
            info = process(int(entry))
            if info is not None and info["state"] != "Z":
                found.append(info)
    return found


def same(info: dict) -> bool:
    """Still that process: the number now belongs to a process with the same start time (not a later one)."""
    now = process(info["pid"])
    return now is not None and now["state"] != "Z" and now["start"] == info["start"]


def has_sequence(argv: list[str], wanted: tuple[str, ...]) -> bool:
    return any(tuple(argv[index:index + len(wanted)]) == wanted for index in range(len(argv) - len(wanted) + 1))


def is_runtime(info: dict, data_dir: str) -> bool:
    """`sentinel run` started for exactly this data directory."""
    return has_sequence(info["argv"], ("-m", "sentinel.cli", "run")) and has_sequence(info["argv"], ("--data-dir", data_dir))


def is_guard(info: dict, out: str) -> bool:
    """The memory guard started for exactly this output directory."""
    return (any(part == "step5_guard.py" or part.endswith("/step5_guard.py") for part in info["argv"])
            and has_sequence(info["argv"], ("--out", out)))


def send_signal(info: dict, signum: int) -> bool:
    """Signal exactly the process ``info`` describes; False if it has gone (a later process with its number is
    never signalled)."""
    handle = None
    try:
        handle = os.pidfd_open(info["pid"])  # Linux 5.3 and Python 3.9: the handle cannot come to mean another process
    except (AttributeError, OSError):
        handle = None
    try:
        if not same(info):
            return False
        if handle is not None:
            signal.pidfd_send_signal(handle, signum)
        else:
            os.kill(info["pid"], signum)
        return True
    except OSError:
        return False
    finally:
        if handle is not None:
            os.close(handle)


def wait_gone(group: list[dict], seconds: float) -> list[dict]:
    """Those of ``group`` still running after at most ``seconds``."""
    deadline = time.monotonic() + seconds
    left = [info for info in group if same(info)]
    while left and time.monotonic() < deadline:
        time.sleep(0.2)
        left = [info for info in left if same(info)]
    return left


def numbers(group: list[dict]) -> str:
    return " ".join(str(info["pid"]) for info in group)


def ancestors() -> set[int]:
    found, pid = set(), os.getpid()
    while pid > 1 and pid not in found:
        found.add(pid)
        info = process(pid)
        pid = info["ppid"] if info else 0
    return found


def active_processes(prefix: Path) -> list[int]:
    """This user's processes started from this installation: an argument names a file inside the prefix (its Python
    environment's interpreter, its scripts, its llama-server). Compared as paths; this command and the shells that
    started it are left out."""
    root = str(prefix) + os.sep
    mine = ancestors()
    return sorted(info["pid"] for info in processes()
                  if info["pid"] not in mine and (any(part.startswith(root) for part in info["argv"])
                                                  or info["exe"].startswith(root)))


def command_active(args: argparse.Namespace) -> int:
    for pid in active_processes(absolute(args.prefix, "--prefix")):
        say(str(pid))
    return 0


def read_record(record: Path) -> list[dict]:
    """The processes the run's own record names that are still the same processes now."""
    alive = []
    try:
        lines = record.read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return alive
    for line in lines:
        parts = line.split()
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            info = process(int(parts[0]))
            if info is not None and info["state"] != "Z" and info["start"] == int(parts[1]):
                alive.append(info)
    return alive


def command_watch(args: argparse.Namespace) -> int:
    """While a run is alive, records every process that descends from its guard (number, start time, name): the
    runtime and the model server it starts. That record is the only proof of what a run started, since both start
    sessions of their own. Ends when the guard has gone."""
    record, seen, guard = Path(args.record), set(), None
    deadline = time.monotonic() + args.max_s
    while time.monotonic() < deadline:
        if guard is None:
            try:
                info = process(int(Path(args.guard_pidfile).read_text().strip()))
            except (OSError, ValueError):
                info = None
            if info is not None and is_guard(info, args.out):
                guard = info
        elif not same(guard):
            return 0
        if guard is not None:
            children: dict[int, list[dict]] = {}
            for info in processes():
                children.setdefault(info["ppid"], []).append(info)
            stack = [guard["pid"]]
            while stack:
                for child in children.get(stack.pop(), []):
                    stack.append(child["pid"])
                    if (child["pid"], child["start"]) not in seen:
                        seen.add((child["pid"], child["start"]))
                        descriptor = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
                        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                            handle.write(f"{child['pid']} {child['start']} {child['comm']}\n")
        time.sleep(args.interval)
    return 0


def command_after_guard(args: argparse.Namespace) -> int:
    """After the guard has ended: nothing this run started may be left running without it. The run's runtime is asked
    once to stop cleanly; a model server that this run started is stopped once the runtime has gone. A process this
    run did not start is reported and never signalled. Writes RESIDUE=... to the verdict file."""
    owned = read_record(Path(args.record))
    keys = {(info["pid"], info["start"]) for info in owned}
    runtimes = [info for info in owned if is_runtime(info, args.data_dir)]
    for info in processes():  # its arguments name this run's own data directory: this run's, recorded or not
        if is_runtime(info, args.data_dir) and (info["pid"], info["start"]) not in {(r["pid"], r["start"]) for r in runtimes}:
            runtimes.append(info)
    servers = [info for info in owned if info["comm"] == "llama-server"]
    others = [info for info in processes() if info["comm"] == "llama-server" and (info["pid"], info["start"]) not in keys]
    residue = "none"
    if runtimes or servers:
        print("\a", end="", flush=True)
        if runtimes:
            say("WARNING: the guard has ended but this run's runtime is still running; the camera may still be open. "
                "Asking it to stop cleanly, once.")
            for info in runtimes:
                send_signal(info, signal.SIGINT)
            runtimes = wait_gone(runtimes, args.runtime_wait)
        if not runtimes and servers:
            say("A llama-server that this run started is still running after the runtime ended; stopping it.")
            for info in servers:
                send_signal(info, signal.SIGTERM)
            servers = wait_gone(servers, args.server_wait)
        if runtimes:
            residue = "still_running"
            say(f"STILL RUNNING: runtime [{numbers(runtimes)}]. The camera may still be open. Stop it with: bash {args.stop_script}")
        elif servers:
            residue = "still_running"
            say(f"STILL RUNNING: llama-server [{numbers(servers)}]; the runtime has gone, so the camera is closed. "
                f"Stop it with: kill -TERM {numbers(servers)}")
        else:
            residue = "stopped_after_the_guard"
            say("It has stopped.")
    if others:
        say(f"NOTE: another llama-server of yours is running [{numbers(others)}]. This run's record does not name it, so "
            "it is not this run's as far as can be shown: it was not signalled.")
    atomic_write(Path(args.verdict), f"RESIDUE={residue}\n", 0o600)
    return 0


# beta.2 E1: the identity commands' audit lines (identity/gallery.py): started, completed, aborted; a purge that
# left something is purge_incomplete. Counted by their completed lines.
IDENTITY_ACTIONS = {f"{action}{suffix}" for action in ("enroll", "revoke", "purge")
                    for suffix in ("", "_started", "_aborted")} | {"purge_incomplete"}
IDENTITY_COMPLETED = {"enroll": "enroll", "revoke": "revoke", "purge": "purge", "purge_incomplete": "purge"}


def command_enrollment_change(args: argparse.Namespace) -> int:
    """start.sh, after a launch with face recognition whose identity folder is not as it was at START: was it changed
    by the identity commands alone? Prints ``changed_by_identity_commands (<action> <count>, ...)`` when the audit log
    still begins with exactly the bytes it held at START (its SHA-256 and size, from start.sh's own fingerprint) and
    every line added since is one of those commands' own, and no permission in the folder changed (the folder, the
    gallery, the audit log, the inbox: those commands keep them private); otherwise ``CHANGED``. Reads the audit log
    and start.sh's two fingerprints only; prints no identity ID and nothing of a line but its action. A gallery file
    replaced by other means in the same run as one of those commands is not told apart from theirs."""
    try:
        before = Path(args.before).read_text(encoding="utf-8").splitlines()
        after = Path(args.after).read_text(encoding="utf-8").splitlines()

        def modes(lines: list[str]) -> dict[str, str]:  # stat -c '%a %s %Y %n': the permission of each name
            return {parts[3]: parts[0] for parts in map(str.split, lines) if len(parts) == 4}

        then, now = modes(before), modes(after)
        if any(now[name] != mode for name, mode in then.items() if name in now):
            raise ValueError
        digest = next((parts[0] for parts in map(str.split, before) if len(parts) == 2 and parts[1] == "audit.jsonl"), None)
        size = next((int(parts[1]) for parts in map(str.split, before)
                     if len(parts) == 4 and parts[3] == "audit.jsonl" and parts[1].isdigit()), None)
        audit = Path(args.identity) / "audit.jsonl"
        if digest is None or size is None or not stat.S_ISREG(os.lstat(audit).st_mode):
            raise ValueError
        data = audit.read_bytes()
        added = data[size:]
        if len(data) <= size or hashlib.sha256(data[:size]).hexdigest() != digest or not added.endswith(b"\n"):
            raise ValueError
        counts: dict[str, int] = {}
        for line in added.decode("utf-8").splitlines():
            action = json.loads(line).get("action")
            if action not in IDENTITY_ACTIONS:
                raise ValueError
            if action in IDENTITY_COMPLETED:
                counts[IDENTITY_COMPLETED[action]] = counts.get(IDENTITY_COMPLETED[action], 0) + 1
    except (OSError, ValueError, AttributeError, UnicodeDecodeError):
        print("CHANGED")
        return 0
    said = ", ".join(f"{action} {count}" for action, count in counts.items()) or "none completed"
    print(f"changed_by_identity_commands ({said})")
    return 0


def command_stop(args: argparse.Namespace) -> int:
    """stop.sh: the same request Ctrl-C makes, to the latest observation only. Signals the guard recorded for it, if
    that process is still that guard; else a runtime started for that observation's own data directory. With nothing
    running it signals nothing. It always ends with what is recorded about the desktop."""
    root = Path(args.observe_root)
    folders = sorted(path for path in root.glob("obs-*") if path.is_dir()) if root.is_dir() else []
    if not folders:
        say("No observation folder exists; nothing was signalled.")
        return 0
    latest = folders[-1]
    code, guard = 0, None
    try:
        info = process(int((latest / "guard.pid").read_text().strip()))
    except (OSError, ValueError):
        info = None
    if info is not None and is_guard(info, str(latest / "guard")):
        guard = info
    if guard is not None:
        if not send_signal(guard, signal.SIGINT):
            say("STOP: the signal could not be sent.")
            return 1
        say(f"Asked {latest} to stop; waiting for the clean stop (up to about 2 minutes).")
        if wait_gone([guard], args.guard_wait):
            say(f"It is still stopping after {args.guard_wait:g} s; the guard forces the stop itself at its limit. "
                f"Check again with: bash {args.stop_script}")
            return 1
        say("The guard has stopped.")
    runtimes = [info for info in processes() if is_runtime(info, str(latest / "db"))]
    if runtimes:
        say("A runtime for this observation is still running without its guard; the camera may still be open. "
            "Asking it to stop cleanly, once.")
        for info in runtimes:
            send_signal(info, signal.SIGINT)
        runtimes = wait_gone(runtimes, args.runtime_wait)
        if runtimes:
            say(f"STOP: it did not stop within {args.runtime_wait:g} s. Still running: {numbers(runtimes)}. "
                f"Force it with: kill -TERM {numbers(runtimes)}")
            code = 1
        else:
            say("The runtime has stopped.")
    elif guard is None:
        servers = [info for info in read_record(latest / "processes.txt") if info["comm"] == "llama-server"]
        if servers:
            say(f"No observation is running, but a llama-server that the last run started is ({numbers(servers)}). "
                f"Stop it with: kill -TERM {numbers(servers)}")
        else:
            say("No observation is running; nothing was signalled.")
    # the desktop: what the last run recorded, so that the advice survives a lost launch window
    try:
        desktop = (latest / "desktop.txt").read_text("utf-8", errors="replace")
    except OSError:
        desktop = ""
    if "stopped_by_launcher" in desktop and "restart=ok" not in desktop:
        try:
            state = subprocess.run(["systemctl", "is-active", "display-manager"], capture_output=True, text=True,
                                   timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            state = "unknown"
        if state != "active":
            say("The desktop was stopped for this observation and its restart is not recorded as done"
                + (" (it failed)" if "restart=FAILED" in desktop else "")
                + ". When nothing of the run is left running, restart it with: sudo systemctl start display-manager")
    say(f"Records: {latest}")
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sentinel personal-beta package bookkeeping (see the module docstring).")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("paths", "verify-package", "local-env"):
        commands.add_parser(name).add_argument("--package", required=True)
    install = commands.add_parser("install")
    install.add_argument("--source", required=True)
    install.add_argument("--prefix", required=True)
    install.add_argument("--data-dir", default="")
    install.add_argument("--python310", required=True)
    install.add_argument("--tensorrt-python", default="")
    own = commands.add_parser("own")
    own.add_argument("--prefix", required=True)
    own.add_argument("name")
    uninstall = commands.add_parser("uninstall")
    uninstall.add_argument("--prefix", required=True)
    uninstall.add_argument("--keep-assets", action="store_true")
    uninstall.add_argument("--yes", action="store_true")
    uninstall.add_argument("--delete-data", action="store_true")  # P3's second choice: never answered by --yes
    uninstall.add_argument("--preview", action="store_true")  # show what either choice would do; change nothing
    commands.add_parser("active").add_argument("--prefix", required=True)
    watch = commands.add_parser("watch-run")
    watch.add_argument("--guard-pidfile", required=True)
    watch.add_argument("--out", required=True)
    watch.add_argument("--record", required=True)
    watch.add_argument("--interval", type=float, default=0.5)
    watch.add_argument("--max-s", type=float, default=4500.0)
    after = commands.add_parser("after-guard")
    after.add_argument("--record", required=True)
    after.add_argument("--data-dir", required=True)
    after.add_argument("--verdict", required=True)
    after.add_argument("--stop-script", required=True)
    after.add_argument("--runtime-wait", type=float, default=100.0)
    after.add_argument("--server-wait", type=float, default=15.0)
    enrollment = commands.add_parser("enrollment-change")
    enrollment.add_argument("--identity", required=True)
    enrollment.add_argument("--before", required=True)
    enrollment.add_argument("--after", required=True)
    stop = commands.add_parser("stop-run")
    stop.add_argument("--observe-root", required=True)
    stop.add_argument("--stop-script", required=True)
    stop.add_argument("--guard-wait", type=float, default=150.0)
    stop.add_argument("--runtime-wait", type=float, default=100.0)
    configure = commands.add_parser("configure")
    configure.add_argument("--package", required=True)
    configure.add_argument("--set", action="append", default=[])
    for name in ("fetch-assets", "verify-assets"):
        sub = commands.add_parser(name)
        sub.add_argument("--package", required=True)
        sub.add_argument("--manifest", default="")
        # verify-assets: every feature unless the caller names the launch's; fetch-assets: fetch-assets.sh names them
        sub.add_argument("--features", default=",".join(FEATURES))
        if name == "fetch-assets":
            sub.add_argument("--only", default="")
    asset = commands.add_parser("asset")
    asset.add_argument("--package", required=True)
    asset.add_argument("id")
    asset.add_argument("field")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"paths": command_paths, "verify-package": command_verify_package, "local-env": command_local_env,
                "install": command_install, "own": command_own, "uninstall": command_uninstall,
                "active": command_active, "watch-run": command_watch, "after-guard": command_after_guard,
                "enrollment-change": command_enrollment_change,
                "stop-run": command_stop, "configure": command_configure, "fetch-assets": command_fetch, "verify-assets": command_verify,
                "asset": command_asset}
    try:
        return handlers[args.command](args)
    except Stop as stop:
        print(f"STOP: {stop}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
