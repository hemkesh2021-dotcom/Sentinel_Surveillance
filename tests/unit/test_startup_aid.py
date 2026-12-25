"""Beta.2 fix16: the launcher's startup aid (packaging/beta-install/lib/startup_aid.py), by itself.

What it measures and what it does on the operator's word: the page cache held by exactly the files named, the advice
that those pages are not needed, and a second measurement; and, read only, the desktop processes and logins of the
device. Synthetic files and a synthetic process tree only: no model file, no real desktop, and nothing of this
machine's own memory is asserted (a filesystem may keep or give back pages as it likes: what is asserted of the real
calls is that the numbers agree with each other).
"""

from __future__ import annotations

import errno
import hashlib
import importlib.util
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
AID = REPO / "packaging" / "beta-install" / "lib" / "startup_aid.py"
# The aid is the Jetson launcher's: the page cache of a file (mincore), the advice (posix_fadvise) and /proc are
# Linux's. Elsewhere the file imports and does nothing useful, and these tests say so by skipping, with the reason.
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not hasattr(os, "posix_fadvise"),
                                reason="the launcher's startup aid is for Linux: mincore, posix_fadvise and /proc")


@pytest.fixture(scope="module")
def aid() -> Any:
    spec = importlib.util.spec_from_file_location("packaged_startup_aid", AID)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(*arguments: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """As the launcher runs it: the system interpreter, isolated, writing no bytecode."""
    return subprocess.run([sys.executable, "-I", "-B", str(AID), *arguments], capture_output=True, text=True,
                          timeout=60, env=env)


def values(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        out.setdefault(key, []).append(value)
    return out


def model_file(folder: Path, name: str, size: int) -> Path:
    path = folder / name
    with path.open("wb") as handle:
        handle.write(os.urandom(size))
        handle.flush()
        os.fsync(handle.fileno())  # written to the disk: its pages are clean, as a verified model file's are
    return path


# ---------------------------------------------------------------- the real calls, on synthetic files


def test_measuring_reads_nothing_in_and_changes_nothing(tmp_path: Path) -> None:
    first, second = model_file(tmp_path, "model.gguf", 300_000), model_file(tmp_path, "mmproj.gguf", 70_000)
    before = [(path.stat().st_mtime_ns, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
              for path in (first, second)]
    done = run("cache-measure", str(first), str(second))
    assert done.returncode == 0 and done.stderr == "", done
    said = values(done.stdout)
    assert list(said) == ["model_cache_file", "model_cache_bytes", "model_cache"] and said["model_cache"] == ["measured"]
    files = [entry.split("|") for entry in said["model_cache_file"]]
    assert [(name, int(size)) for name, size, _ in files] == [("model.gguf", 300_000), ("mmproj.gguf", 70_000)]
    assert all(0 <= int(cached) <= int(size) for _, size, cached in files)
    assert int(said["model_cache_bytes"][0]) == sum(int(cached) for _, _, cached in files)
    assert str(tmp_path) not in done.stdout  # a file's own name, never its folder
    assert before == [(path.stat().st_mtime_ns, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
                      for path in (first, second)]


def test_a_release_says_what_was_cached_what_was_given_back_and_what_is_left(tmp_path: Path) -> None:
    """The numbers of one release agree with each other, whatever this filesystem keeps: given back = before - left,
    "done" exactly when nothing is left, and a second measurement afterwards finds no more than was left... plus what
    reading the file for this test's own comparison put back, so the file is not read in between."""
    path = model_file(tmp_path, "model.gguf", 1_048_576)
    path.chmod(0o444)  # a model file is only read
    content = hashlib.sha256(path.read_bytes()).hexdigest()
    stamp = (path.stat().st_mtime_ns, path.stat().st_size, stat.S_IMODE(path.stat().st_mode))
    done = run("cache-release", str(path))
    assert done.returncode == 0 and done.stderr == "", done
    said = values(done.stdout)
    assert list(said) == ["model_cache_file", "model_cache_bytes", "model_cache_released_bytes",
                          "model_cache_left_bytes", "model_cache_release"]
    name, size, before, after = said["model_cache_file"][0].split("|")
    assert (name, int(size)) == ("model.gguf", 1_048_576) and 0 <= int(after) <= int(before) <= 1_048_576
    assert int(said["model_cache_bytes"][0]) == int(before) and int(said["model_cache_left_bytes"][0]) == int(after)
    assert int(said["model_cache_released_bytes"][0]) == int(before) - int(after)
    assert said["model_cache_release"] == ["done" if int(after) == 0 else "partial"]
    again = values(run("cache-measure", str(path)).stdout)
    assert int(again["model_cache_bytes"][0]) <= int(after)  # nothing read it back in
    assert stamp == (path.stat().st_mtime_ns, path.stat().st_size, stat.S_IMODE(path.stat().st_mode))
    assert hashlib.sha256(path.read_bytes()).hexdigest() == content  # the file is what it was: only cache was advised


def test_only_regular_files_that_can_be_read_are_touched_and_each_other_one_is_named(tmp_path: Path) -> None:
    good = model_file(tmp_path, "model.gguf", 8192)
    (tmp_path / "a folder").mkdir()
    os.mkfifo(tmp_path / "a pipe")
    done = run("cache-release", str(good), str(tmp_path / "absent.gguf"), str(tmp_path / "a folder"),
               str(tmp_path / "a pipe"))
    said = values(done.stdout)
    assert done.returncode == 3
    assert said["model_cache_unreadable"] == ["absent.gguf:ENOENT", "a_folder:EINVAL", "a_pipe:EINVAL"]
    assert [entry.split("|")[0] for entry in said["model_cache_file"]] == ["model.gguf"]  # the good one is still done
    assert said["model_cache_release"] == ["failed:absent.gguf,a_folder,a_pipe"]
    nothing = run("cache-release")
    assert nothing.returncode == 2 and nothing.stdout == "model_cache=failed:no_file_named\n"
    assert run("drop-everything").returncode == 2 and run().returncode == 2  # there is no other command


# ---------------------------------------------------------------- the decision, with the two calls given


class Calls:
    """The two system calls, scripted: what each named file has cached before and after the advice, and whether the
    advice is refused. Records which files (by inode) were measured and advised."""

    def __init__(self, cached: dict[int, list[int]], refuse: dict[int, int] | None = None) -> None:
        self.cached, self.refuse = cached, refuse or {}
        self.measured: list[int] = []
        self.advised: list[int] = []
        self.flags: list[int] = []

    def measure(self, descriptor: int, size: int) -> int:
        inode = os.fstat(descriptor).st_ino
        self.measured.append(inode)
        left = self.cached[inode]
        return left.pop(0) if len(left) > 1 else left[0]

    def advise(self, descriptor: int) -> None:
        import fcntl

        inode = os.fstat(descriptor).st_ino
        self.advised.append(inode)
        self.flags.append(fcntl.fcntl(descriptor, fcntl.F_GETFL) & os.O_ACCMODE)
        if inode in self.refuse:
            raise OSError(self.refuse[inode], "refused")


def decide(aid: Any, paths: list[Path], calls: Calls, release: bool = True) -> tuple[int, dict[str, list[str]]]:
    lines: list[str] = []
    code = aid.command_cache([str(path) for path in paths], release, measure=calls.measure, advise=calls.advise,
                             say=lines.append)
    return code, values("\n".join(lines))


def test_everything_given_back_is_done_and_the_two_files_named_are_the_only_ones_advised(aid, tmp_path: Path) -> None:
    model, projector = model_file(tmp_path, "model.gguf", 4096), model_file(tmp_path, "mmproj.gguf", 4096)
    other = model_file(tmp_path, "another-file.bin", 4096)
    calls = Calls({model.stat().st_ino: [790_000_000, 0], projector.stat().st_ino: [460_000_000, 0]})
    code, said = decide(aid, [model, projector], calls)
    assert code == 0 and said["model_cache_release"] == ["done"]
    assert said["model_cache_bytes"] == ["1250000000"] and said["model_cache_released_bytes"] == ["1250000000"]
    assert said["model_cache_left_bytes"] == ["0"]
    assert calls.advised == [model.stat().st_ino, projector.stat().st_ino]  # once each; `other` never
    assert other.stat().st_ino not in calls.measured and calls.flags == [os.O_RDONLY, os.O_RDONLY]


def test_pages_the_kernel_keeps_are_left_counted_and_said_as_partial_never_forced(aid, tmp_path: Path) -> None:
    model = model_file(tmp_path, "model.gguf", 4096)
    calls = Calls({model.stat().st_ino: [790_000_000, 120_000_000]})
    code, said = decide(aid, [model], calls)
    assert code == 0 and said["model_cache_release"] == ["partial"]
    assert (said["model_cache_released_bytes"], said["model_cache_left_bytes"]) == (["670000000"], ["120000000"])
    assert calls.advised == [model.stat().st_ino]  # one advice; no second try, and nothing in its place


def test_a_refused_advice_is_said_with_its_reason_and_nothing_else_is_tried(aid, tmp_path: Path) -> None:
    model, projector = model_file(tmp_path, "model.gguf", 4096), model_file(tmp_path, "mmproj.gguf", 4096)
    calls = Calls({model.stat().st_ino: [790_000_000], projector.stat().st_ino: [460_000_000, 0]},
                  refuse={model.stat().st_ino: errno.ESPIPE})
    code, said = decide(aid, [model, projector], calls)
    assert code == 3 and said["model_cache_advice_failed"] == ["model.gguf:ESPIPE"]
    assert said["model_cache_release"] == ["failed:model.gguf"]
    assert (said["model_cache_released_bytes"], said["model_cache_left_bytes"]) == (["460000000"], ["790000000"])
    assert calls.advised == [model.stat().st_ino, projector.stat().st_ino]  # each once; the refused one not again


def test_a_file_that_cannot_be_measured_is_named_and_never_advised_blind(aid, tmp_path: Path) -> None:
    model = model_file(tmp_path, "model.gguf", 4096)

    class Unmeasurable(Calls):
        def measure(self, descriptor: int, size: int) -> int:
            raise OSError(errno.ENOMEM, "mincore")

    calls = Unmeasurable({})
    code, said = decide(aid, [model], calls)
    assert code == 3 and said["model_cache_unreadable"] == ["model.gguf:ENOMEM"]
    assert calls.advised == [] and said["model_cache_release"] == ["failed:model.gguf"]
    assert said["model_cache_released_bytes"] == ["0"]


def test_measuring_alone_never_advises(aid, tmp_path: Path) -> None:
    model = model_file(tmp_path, "model.gguf", 4096)
    calls = Calls({model.stat().st_ino: [790_000_000]})
    code, said = decide(aid, [model], calls, release=False)
    assert code == 0 and calls.advised == [] and said["model_cache"] == ["measured"]
    assert "model_cache_release" not in said and "model_cache_released_bytes" not in said


# ---------------------------------------------------------------- the device's desktops and logins, read only


def process(proc: Path, pid: int, name: str, arguments: list[str], rss_kb: int | None) -> None:
    folder = proc / str(pid)
    folder.mkdir(parents=True)
    (folder / "comm").write_text(name + "\n")
    (folder / "cmdline").write_bytes(b"\0".join(argument.encode() for argument in arguments) + b"\0")
    (folder / "status").write_text(f"Name:\t{name}\nVmPeak:\t  999999 kB\n"
                                   + (f"VmRSS:\t  {rss_kb} kB\n" if rss_kb is not None else "") + "Threads:\t3\n")


def who_stand_in(folder: Path, text: str, code: int = 0) -> dict[str, str]:
    bin_ = folder / "bin"
    bin_.mkdir(exist_ok=True)
    (bin_ / "who").write_text("#!/bin/sh\ncat <<'EOF'\n" + text + "EOF\nexit " + str(code) + "\n")
    (bin_ / "who").chmod(0o755)
    return {"PATH": f"{bin_}:/usr/bin:/bin", "LC_ALL": "C"}


def test_a_virtual_desktop_no_display_manager_owns_is_found_with_its_display_owner_and_memory(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    process(proc, 4321, "Xtigervnc", ["/usr/bin/Xtigervnc", ":2", "-geometry", "1280x800", "-rfbport", "5902"], 61_532)
    process(proc, 4400, "xfwm4", ["xfwm4", "--display", ":2"], 20_000)
    process(proc, 812, "bash", ["bash"], 4_000)  # not a desktop: never listed
    process(proc, 900, "Xorg", ["/usr/lib/xorg/Xorg", "vt2", "-displayfd", "3"], None)  # no display word; no RSS line
    (proc / "meminfo").write_text("MemTotal: 1 kB\n")  # the tree's other files are not processes
    env = who_stand_in(tmp_path, "tester   pts/0        2026-12-21 14:41 (192.0.2.44)\n"
                                 "tester   :2           2026-12-21 14:40 (:2)\n"
                                 "tester   tty1         2026-12-21 14:39\n")
    done = run("host", "--proc", str(proc), env=env)
    assert done.returncode == 0 and done.stderr == "", done
    owner = __import__("pwd").getpwuid(os.getuid()).pw_name
    assert done.stdout.splitlines() == [
        f"desktop_process=Xorg|display_or_compositor|unknown|{owner}|900|unread",
        f"desktop_process=Xtigervnc|virtual|:2|{owner}|4321|{61_532 * 1024}",
        f"desktop_process=xfwm4|display_or_compositor|:2|{owner}|4400|{20_000 * 1024}",
        "desktop_processes=3",
        "login=tester|pts/0|remote", "login=tester|:2|local", "login=tester|tty1|local", "logins=3"]
    assert "192.0.2.44" not in done.stdout  # where a login is from: local or remote, never an address


def test_a_headless_device_says_none_and_an_unreadable_reading_says_unread(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    process(proc, 812, "bash", ["bash"], 4_000)
    done = run("host", "--proc", str(proc), env=who_stand_in(tmp_path, ""))
    assert done.stdout.splitlines() == ["desktop_processes=0", "logins=0"] and done.returncode == 0
    failed = run("host", "--proc", str(tmp_path / "not there"), env=who_stand_in(tmp_path, "", code=1))
    assert failed.stdout.splitlines() == ["desktop_processes=unread", "logins=unread"] and failed.returncode == 0
    missing = run("host", "--proc", str(proc), env={"PATH": str(tmp_path / "empty"), "LC_ALL": "C"})  # no `who` at all
    assert missing.stdout.splitlines() == ["desktop_processes=0", "logins=unread"] and missing.returncode == 0


def test_it_contains_no_way_to_end_a_process_drop_a_cache_write_a_file_or_ask_for_more_rights() -> None:
    code = AID.read_text(encoding="utf-8")
    body = code.split('"""', 2)[2]  # the code after the module's description
    for never in ("sudo", "drop_caches", "/proc/sys", "os.kill", "killpg", "import signal", "signal.", "pkill",
                  "systemctl", "loginctl", "os.sync", "fsync", "O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC",
                  '"w"', '"wb"', '"a"', "write_text", "write_bytes", "unlink", "os.remove", "POSIX_FADV_WILLNEED",
                  "os.environ", "shell=True", "MADV_", "mlock"):
        assert never not in body, never
    assert body.count("posix_fadvise(") == 1 and body.count("POSIX_FADV_DONTNEED") == 1
    assert body.count("os.open(") == 1 and "os.O_RDONLY" in body  # one way in, read-only
    assert body.count("subprocess.run(") == 1 and 'subprocess.run(["who"]' in body  # the one program it starts
    # standard library only, and what it imports is what it needs
    imported = sorted(line.split()[1].split(".")[0] for line in body.splitlines()
                      if line.startswith(("import ", "from ")))
    assert imported == ["__future__", "collections", "ctypes", "errno", "os", "pathlib", "re", "stat", "subprocess",
                        "sys"]
