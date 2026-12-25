"""Beta.2 fix16: verifying a large pinned file no longer leaves a copy of it in the page cache.

On 21 December 2026 the launcher said NOT READY on a device whose page cache had just been released: its own
verification of the two model files (1.25 GB, read to compare their SHA-256) had put them back into the cache, and
MemFree, which the launch floor and the guard's start rule read, does not count cached pages as free.
``lib/beta.py`` now reads a large file past the page cache (direct reads) when it verifies it. The checksum, the
size check and every answer are what they were. Where the filesystem gives no direct reads, the file is read as
before and the verification says so in a line of its own: nothing is released or dropped in its place.

Synthetic files only. What is measured is the page cache of the synthetic file itself, with the package's own
measuring helper (``lib/startup_aid.py``); nothing is asserted of this machine's memory.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from beta_install_fixture import World, said

REPO = Path(__file__).resolve().parents[2]
# Direct reads and the measuring of a file's cached pages are Linux's (the Jetson launcher's): elsewhere the package's
# verification reads a file the ordinary way, which the tests of the installer cover, and these tests skip.
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not hasattr(os, "O_DIRECT"),
                                reason="direct reads and the page cache's measurement are for Linux")
LIB = REPO / "packaging" / "beta-install" / "lib"
LARGE = 24 * 1024 * 1024 + 4321  # above the size from which a file is read past the cache; not a whole block


def load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"packaged_{name}", LIB / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def beta_lib() -> Any:
    return load("beta")


@pytest.fixture(scope="module")
def aid() -> Any:
    return load("startup_aid")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def cached(aid: Any, path: Path) -> int:
    descriptor, size = aid.open_model(str(path))
    try:
        return aid.cached_bytes(descriptor, size)
    finally:
        os.close(descriptor)


def uncached_file(aid: Any, path: Path, content: bytes) -> None:
    """``content`` at ``path``, on the disk and out of the page cache: as a model file is after the cache was released."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    descriptor, _ = aid.open_model(str(path))
    try:
        aid.advise_not_needed(descriptor)
    finally:
        os.close(descriptor)


def direct_reads_work(folder: Path) -> bool:
    """Whether this filesystem gives direct reads at all (ext4 and xfs do; tmpfs on older kernels does not)."""
    probe = folder / "direct-probe"
    probe.write_bytes(b"\0" * 8192)
    try:
        os.close(os.open(probe, os.O_RDONLY | os.O_DIRECT))
        return True
    except OSError:
        return False
    finally:
        probe.unlink()


def manifest(world: World, content: bytes, **changes: Any) -> Path:
    asset = {"id": "scene_model", "kind": "download", "path": "models/lfm3-vl/model.gguf",
             "url": (world.tmp / "nowhere.gguf").as_uri(), "size": len(content),
             "sha256": hashlib.sha256(content).hexdigest(), "how": "Run: bash fetch-assets.sh", **changes}
    path = world.tmp / "assets.json"
    path.write_text(json.dumps({"schema": "sentinel-beta-assets/1", "assets": [asset]}))
    return path


def verify(world: World, listing: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(world.bin / "python3"), "-I", "-B", str(world.installed / "lib/beta.py"), "verify-assets",
                           "--package", str(world.installed), "--manifest", str(listing), "--features", "core,chat"],
                          env=world.env, capture_output=True, text=True, timeout=180)


def test_verifying_a_large_model_file_leaves_none_of_it_in_the_page_cache(world: World, aid: Any) -> None:
    """The trigger of 21 December: the file is on the disk and not cached; the launcher's verification reads all of
    it. Before this change every byte of it was then in the page cache. Now none is, where direct reads exist; where
    they do not, the verification says in its own line that it read the file through the cache."""
    assert world.install().returncode == 0
    content = os.urandom(LARGE)
    model = world.prefix / "assets/models/lfm3-vl/model.gguf"
    uncached_file(aid, model, content)
    before = cached(aid, model)
    done = verify(world, manifest(world, content))
    assert done.returncode == 0 and "asset scene_model: ok" in done.stdout.splitlines(), said(done)
    after = cached(aid, model)
    if direct_reads_work(model.parent):
        assert before == 0, before  # the fixture: nothing of the file was cached when the verification began
        assert after == 0, f"{after} of {LARGE} bytes were left in the page cache by the verification"
        assert "through the page cache" not in done.stdout
    else:
        assert ("asset scene_model: read through the page cache (this filesystem gives no direct reads): its "
                f"{LARGE} bytes may now count as cache, not as free memory") in done.stdout.splitlines()


def test_the_checksum_and_the_size_decide_exactly_as_before(world: World, aid: Any) -> None:
    assert world.install().returncode == 0
    content = os.urandom(LARGE)
    model = world.prefix / "assets/models/lfm3-vl/model.gguf"
    uncached_file(aid, model, content)
    changed = bytearray(content)
    changed[-1] ^= 0x01  # the last byte, in the file's last, partial block
    uncached_file(aid, model, bytes(changed))
    wrong = verify(world, manifest(world, content))
    assert wrong.returncode == 1 and "asset scene_model: WRONG CHECKSUM" in wrong.stdout, said(wrong)
    changed = bytearray(content)
    changed[0] ^= 0x80  # and the first
    uncached_file(aid, model, bytes(changed))
    assert "asset scene_model: WRONG CHECKSUM" in verify(world, manifest(world, content)).stdout
    uncached_file(aid, model, content[:-1])
    short = verify(world, manifest(world, content))
    assert short.returncode == 1 and f"asset scene_model: WRONG SIZE ({LARGE - 1} bytes, expected {LARGE})" in short.stdout
    model.unlink()
    assert "asset scene_model: MISSING" in verify(world, manifest(world, content)).stdout
    uncached_file(aid, model, content)
    assert verify(world, manifest(world, content)).returncode == 0


@pytest.mark.parametrize("size", [0, 1, 4095, 4096, 4097, 1 << 20, (1 << 20) + 1, 3 * (1 << 20) + 123])
def test_a_direct_read_gives_the_same_sha256_as_an_ordinary_one_at_every_block_boundary(
        beta_lib: Any, tmp_path: Path, size: int) -> None:
    path = tmp_path / "file.bin"
    content = os.urandom(size)
    path.write_bytes(content)
    digest, direct = beta_lib.sha256_past_cache(path)
    assert digest == hashlib.sha256(content).hexdigest() == beta_lib.file_sha256(path)
    assert direct is direct_reads_work(tmp_path) or direct is False  # never claimed where it was not done


def test_where_direct_reads_fail_the_file_is_still_verified_and_that_is_said(beta_lib: Any, tmp_path: Path,
                                                                           monkeypatch) -> None:
    """A filesystem without direct reads, and one whose direct read fails half-way: the SHA-256 is that of the whole
    file read the ordinary way, and the answer says that it was not read past the cache."""
    path = tmp_path / "file.bin"
    content = os.urandom(3 * (1 << 20) + 77)
    path.write_bytes(content)
    real_open, real_readv = os.open, os.readv

    def no_direct(file: Any, flags: int, *rest: Any, **more: Any) -> int:
        if flags & os.O_DIRECT:
            raise OSError(22, "Invalid argument")
        return real_open(file, flags, *rest, **more)

    monkeypatch.setattr(beta_lib.os, "open", no_direct)
    assert beta_lib.sha256_past_cache(path) == (hashlib.sha256(content).hexdigest(), False)
    monkeypatch.setattr(beta_lib.os, "open", real_open)
    reads = []

    def fails_half_way(descriptor: int, buffers: Any) -> int:
        reads.append(1)
        if len(reads) == 2:
            raise OSError(5, "Input/output error")
        return real_readv(descriptor, buffers)

    monkeypatch.setattr(beta_lib.os, "readv", fails_half_way)
    assert beta_lib.sha256_past_cache(path) == (hashlib.sha256(content).hexdigest(), False)
    assert len(reads) == 2 or not direct_reads_work(tmp_path)  # it stopped there and read the whole file again


def test_a_small_file_is_read_as_it_always_was_and_no_line_is_added(world: World, aid: Any) -> None:
    assert world.install().returncode == 0
    model = world.prefix / "assets/models/lfm3-vl/model.gguf"
    uncached_file(aid, model, b"model bytes")
    done = verify(world, manifest(world, b"model bytes"))
    assert done.returncode == 0 and done.stdout.splitlines() == ["asset scene_model: ok"], said(done)


def test_verification_gives_no_advice_about_any_cache_and_drops_nothing() -> None:
    """Reading past the cache is all it does: the library that verifies holds no call that releases or drops one."""
    code = (LIB / "beta.py").read_text(encoding="utf-8")
    for never in ("posix_fadvise", "POSIX_FADV", "drop_caches", "madvise", "os.sync("):
        assert never not in code, never
    assert code.count("os.O_DIRECT") == 1
