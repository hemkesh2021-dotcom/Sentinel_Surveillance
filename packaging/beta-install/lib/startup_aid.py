"""What the launcher can measure, and the one thing it can do on the operator's typed word, when memory is short for
a launch with visual chat (beta.2 fix16). Standard library only; nothing here needs more rights than reading the
files it is given; it prints fixed ``key=value`` lines.

usage: python3 -I -B startup_aid.py cache-measure FILE [FILE...]
       python3 -I -B startup_aid.py cache-release FILE [FILE...]
       python3 -I -B startup_aid.py host [--proc DIR]

Why it exists. On 21 December 2026 the reference device had its display manager stopped and its page cache released,
and the launcher still said NOT READY. Two things held the memory. Verifying the two pinned model files (reading
1.25 GB to compare their SHA-256) had just put those bytes back into the page cache, which MemFree does not count as
free; and an idle virtual desktop that no display manager owns was running. The operator gave back the two files'
clean pages by hand in another shell, and the launch then fitted with every limit unchanged.

``cache-measure`` says how many bytes of the page cache are pages of exactly the files named (``mincore`` on a
read-only mapping: nothing is read into memory and nothing is changed). ``cache-release`` measures, then tells the
kernel that those files' cached pages are not needed (``posix_fadvise(POSIX_FADV_DONTNEED)`` on a read-only
descriptor: the advice the runtime gives for its own model files once they are loaded), and measures again. What was
given back and what is left are both said. A page the kernel keeps (another process maps it, or it is not yet
written to the disk) is left and counted: nothing is forced, nothing is synced, and nothing is tried in its place
when the advice fails. Only regular files, opened read-only, are touched, and only those named: the launcher names
the two model files it has just verified. No other file's cache, no system-wide cache and no system setting is
touched or read for writing.

``host`` reads, and changes nothing: the X, VNC and compositor processes running on this device, each with its
display, owner, process number and resident memory (a virtual desktop that the display manager does not own is found
only this way), and who is logged in. Whether such a desktop stays or goes is its owner's decision: nothing here
signals a process, and no line here is an instruction to the launcher to end one.
"""

from __future__ import annotations

import ctypes
import errno
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

PAGE = os.sysconf("SC_PAGE_SIZE")
PROT_READ, MAP_SHARED = 0x1, 0x01
MAP_FAILED = ctypes.c_void_p(-1).value
# The programs that are a desktop's display or compositor, by their exact process name. VIRTUAL: a desktop that runs
# without the display manager (so the display manager's own state says nothing about it).
VIRTUAL = ("Xvnc", "Xtigervnc", "Xtightvnc", "x11vnc", "Xvfb", "Xrdp", "xrdp", "Xnest", "Xephyr")
DESKTOP_SERVERS = (*VIRTUAL, "Xorg", "X", "Xwayland", "gnome-shell", "kwin_x11", "kwin_wayland", "sway", "weston",
                   "xfwm4", "openbox", "lxsession", "xfce4-session", "gnome-session-b", "plasmashell")
DISPLAY = re.compile(r"(?:^|\s)(:\d{1,3})(?:\.\d+)?(?=\s|$)")
LISTED = 16  # processes and logins listed at most; the count says how many there are


def _libc() -> ctypes.CDLL:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mmap.restype = ctypes.c_void_p
    libc.mmap.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int64)
    libc.mincore.restype = ctypes.c_int
    libc.mincore.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_ubyte))
    libc.munmap.restype = ctypes.c_int
    libc.munmap.argtypes = (ctypes.c_void_p, ctypes.c_size_t)
    return libc


def open_model(path: str) -> tuple[int, int]:
    """(a read-only descriptor of ``path``, its size); OSError unless it is a regular file."""
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)  # NONBLOCK: a FIFO never holds this up
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "not a regular file")
        return descriptor, info.st_size
    except BaseException:
        os.close(descriptor)
        raise


def cached_bytes(descriptor: int, size: int) -> int:
    """How many bytes of the file are in the page cache now (whole pages; the last one as far as the file goes)."""
    if size == 0:
        return 0
    libc = _libc()
    address = libc.mmap(None, size, PROT_READ, MAP_SHARED, descriptor, 0)
    if address is None or address == MAP_FAILED:
        raise OSError(ctypes.get_errno() or errno.EIO, "mmap")
    try:
        pages = (size + PAGE - 1) // PAGE
        vector = (ctypes.c_ubyte * pages)()
        if libc.mincore(address, size, vector) != 0:
            raise OSError(ctypes.get_errno() or errno.EIO, "mincore")
        resident = sum(flag & 1 for flag in bytes(vector))
        return min(size, resident * PAGE)
    finally:
        libc.munmap(address, size)


def advise_not_needed(descriptor: int) -> None:
    """The whole file's cached pages are not needed by this process: clean, unmapped ones are given back."""
    os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)


def label(path: str) -> str:
    """A file's own name, made printable: never its folder."""
    return re.sub(r"[^A-Za-z0-9._+-]", "_", os.path.basename(path))[:80] or "unnamed"


def code_of(exc: BaseException) -> str:
    number = getattr(exc, "errno", None)
    return errno.errorcode.get(number, "error") if isinstance(number, int) else type(exc).__name__


def command_cache(paths: list[str], release: bool, *, measure: Callable[[int, int], int] = cached_bytes,
                  advise: Callable[[int], None] = advise_not_needed, say: Callable[[str], None] = print) -> int:
    """Measure (and with ``release``: advise, then measure again) each named file. 0: every file was measured, and
    with ``release`` advised; 3: one could not be; 2: none was named. ``measure`` and ``advise`` are the two system
    calls, given by the tests where a failure is to be shown."""
    if not paths:
        say("model_cache=failed:no_file_named")
        return 2
    total_before = total_after = 0
    failed: list[str] = []
    for path in paths:
        name = label(path)
        try:
            descriptor, size = open_model(path)
        except OSError as exc:
            say(f"model_cache_unreadable={name}:{code_of(exc)}")
            failed.append(name)
            continue
        try:
            before = after = measure(descriptor, size)
            if release:
                try:
                    advise(descriptor)
                except (OSError, AttributeError) as exc:  # the advice was refused: said, and nothing else is tried
                    say(f"model_cache_advice_failed={name}:{code_of(exc)}")
                    failed.append(name)
                after = measure(descriptor, size)
        except OSError as exc:
            say(f"model_cache_unreadable={name}:{code_of(exc)}")
            failed.append(name)
            continue
        finally:
            os.close(descriptor)
        total_before += before
        total_after += after
        say(f"model_cache_file={name}|{size}|{before}" + (f"|{after}" if release else ""))
    say(f"model_cache_bytes={total_before}")
    if not release:
        say("model_cache=" + ("measured" if not failed else "failed:" + ",".join(failed)))
        return 0 if not failed else 3
    say(f"model_cache_released_bytes={max(0, total_before - total_after)}")
    say(f"model_cache_left_bytes={total_after}")
    if failed:
        say("model_cache_release=failed:" + ",".join(failed))
        return 3
    # pages the kernel kept (mapped elsewhere, or not yet written) are left as they are, and said
    say("model_cache_release=" + ("done" if total_after == 0 else "partial"))
    return 0


def _read(path: Path, limit: int = 4096) -> str:
    try:
        with path.open("rb") as handle:
            return handle.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _owner(entry: Path) -> str:
    try:
        uid = entry.stat().st_uid
    except OSError:
        return "unknown"
    try:
        import pwd

        return re.sub(r"[^A-Za-z0-9._-]", "_", pwd.getpwuid(uid).pw_name)[:32] or str(uid)
    except (KeyError, ImportError):
        return str(uid)


def command_host(proc: Path, say: Callable[[str], None] = print) -> int:
    """The X, VNC and compositor processes that run here, and who is logged in. Read only."""
    found = 0
    try:
        entries = sorted((item for item in proc.iterdir() if item.name.isdigit()), key=lambda item: int(item.name))
    except OSError:
        say("desktop_processes=unread")
        entries = None
    for entry in entries or ():
        name = _read(entry / "comm", 64).strip()
        if name not in DESKTOP_SERVERS:
            continue
        found += 1
        if found > LISTED:
            continue
        display = DISPLAY.search(_read(entry / "cmdline").replace("\0", " "))
        rss = re.search(r"^VmRSS:\s+(\d+) kB$", _read(entry / "status", 8192), re.M)
        kind = "virtual" if name in VIRTUAL else "display_or_compositor"
        say(f"desktop_process={name}|{kind}|{display.group(1) if display else 'unknown'}|{_owner(entry)}|"
            f"{entry.name}|{int(rss.group(1)) * 1024 if rss else 'unread'}")
    if entries is not None:
        say(f"desktop_processes={found}")
    try:
        who = subprocess.run(["who"], capture_output=True, text=True, timeout=5, check=False)
        lines = who.stdout.splitlines() if who.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        lines = None
    if lines is None:
        say("logins=unread")
        return 0
    logins = 0
    for line in lines:
        parts = line.split()
        if len(parts) < 2:
            continue
        logins += 1
        if logins > LISTED:
            continue
        user = re.sub(r"[^A-Za-z0-9._-]", "_", parts[0])[:32]
        terminal = re.sub(r"[^A-Za-z0-9._:/-]", "_", parts[1])[:32]
        # where from: only whether it is this device's own display or console, or elsewhere; never an address
        origin = parts[-1] if parts[-1].startswith("(") and parts[-1].endswith(")") else ""
        where = "local" if not origin or re.fullmatch(r"\(:\d{1,3}(\.\d+)?\)", origin) else "remote"
        say(f"login={user}|{terminal}|{where}")
    say(f"logins={logins}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] in ("cache-measure", "cache-release"):
        return command_cache(argv[2:], release=argv[1] == "cache-release")
    if len(argv) == 2 and argv[1] == "host":
        return command_host(Path("/proc"))
    if len(argv) == 4 and argv[1] == "host" and argv[2] == "--proc":
        return command_host(Path(argv[3]))
    print("usage: startup_aid.py cache-measure FILE... | cache-release FILE... | host [--proc DIR]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
