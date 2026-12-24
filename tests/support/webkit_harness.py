"""WebKit for the dashboard's browser tests (beta.2 F3): WebKitGTK 6.0 in a private headless Wayland compositor.

The status-page browser tests run on headless Chromium (browser_harness). Safari's engine differs where it matters
for a page that rewrites parts of itself under a reader (it has no scroll anchoring), so the F3 test also runs here
where it can: the system's WebKitGTK through its own Python bindings (webkit_driver.py, run by /usr/bin/python3, which
has them; the tests' environments do not), shown in a Weston compositor of its own with the headless backend, in a
private runtime directory: nothing appears on a desktop, nothing outside the temporary directory is written. Tests
skip, with the reason, where WebKitGTK 6.0, its bindings or Weston are missing, or where the compositor or the page
does not start.
"""

from __future__ import annotations

import contextlib
import json
import os
import select
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

SYSTEM_PYTHON = "/usr/bin/python3"
WESTON = shutil.which("weston") or "/usr/bin/weston"
DRIVER = Path(__file__).resolve().with_name("webkit_driver.py")
PROBE = 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("WebKit", "6.0"); from gi.repository import WebKit'
# Ubuntu 24.04's Weston 13 headless backend uses libpng, cairo and libjpeg without linking them (it fails to load with
# "undefined symbol"): the compositor process alone is given them, where the system has them
PRELOAD = tuple(path for path in ("/usr/lib/aarch64-linux-gnu/libpng16.so.16", "/usr/lib/aarch64-linux-gnu/libcairo.so.2",
                                  "/usr/lib/aarch64-linux-gnu/libjpeg.so.8", "/usr/lib/x86_64-linux-gnu/libpng16.so.16",
                                  "/usr/lib/x86_64-linux-gnu/libcairo.so.2", "/usr/lib/x86_64-linux-gnu/libjpeg.so.8")
                if os.path.exists(path))


def problem() -> str | None:
    if not os.path.exists(SYSTEM_PYTHON):
        return "no system Python"
    if not os.path.exists(WESTON):
        return "no Weston compositor (weston)"
    done = subprocess.run([SYSTEM_PYTHON, "-I", "-c", PROBE], capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        return f"no WebKitGTK 6.0 with Python bindings: {done.stderr.strip().splitlines()[-1:]}"
    return None


class WebKitPage:
    def __init__(self, process: subprocess.Popen, version: str) -> None:
        self.process, self.version = process, version

    def _ask(self, item: dict[str, Any], timeout_s: float = 20.0) -> Any:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(item) + "\n")
        self.process.stdin.flush()
        ready, _, _ = select.select([self.process.stdout], [], [], timeout_s)
        if not ready:
            raise AssertionError(f"WebKit did not answer {item!r} within {timeout_s} s")
        answer = json.loads(self.process.stdout.readline() or '{"error": "the driver ended"}')
        if "error" in answer:
            raise AssertionError(f"WebKit: {answer['error']} (for {item!r})")
        return answer["value"]

    def evaluate(self, expression: str) -> Any:
        return self._ask({"eval": expression})

    def size(self, width: int, height: int) -> None:
        self._ask({"size": [width, height]})


@contextlib.contextmanager
def webkit_page(url: str, width: int, height: int) -> Iterator[WebKitPage]:
    why = problem()
    if why:
        pytest.skip(why)
    with tempfile.TemporaryDirectory(prefix="sentinel-webkit-") as folder:
        root = Path(folder)
        runtime, home = root / "runtime", root / "home"
        runtime.mkdir(mode=0o700)
        home.mkdir()
        # Avoid late writes to the temporary shader cache during test cleanup.
        env = {"MESA_SHADER_CACHE_DISABLE": "true",
               "PATH": "/usr/bin:/bin", "HOME": str(home), "XDG_RUNTIME_DIR": str(runtime), "LANG": "C.UTF-8",
               "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
               "XDG_DATA_HOME": str(home / ".local/share")}
        log = open(root / "weston.log", "wb")
        driver_log = open(root / "driver.log", "wb")
        compositor = subprocess.Popen([WESTON, "--backend=headless", "--renderer=pixman", "--socket=wayland-test",
                                       f"--width={width}", f"--height={height}", "--idle-time=0"],
                                      env={**env, "LD_PRELOAD": " ".join(PRELOAD)}, stdout=log, stderr=log,
                                      start_new_session=True)
        driver = None
        try:
            deadline = time.monotonic() + 20
            while not (runtime / "wayland-test").exists():
                if compositor.poll() is not None or time.monotonic() > deadline:
                    pytest.skip(f"the headless compositor did not start: {(root / 'weston.log').read_text()[-300:]}")
                time.sleep(0.1)
            driver = subprocess.Popen([SYSTEM_PYTHON, "-I", "-B", str(DRIVER), url, str(width), str(height)],
                                      env={**env, "WAYLAND_DISPLAY": "wayland-test", "GDK_BACKEND": "wayland",
                                           "GSK_RENDERER": "cairo", "LIBGL_ALWAYS_SOFTWARE": "1"},
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=driver_log, text=True,
                                      start_new_session=True)
            ready, _, _ = select.select([driver.stdout], [], [], 60)
            first = json.loads(driver.stdout.readline() or "{}") if ready else {}
            if not first.get("ready"):
                pytest.skip(f"WebKit did not load the page: {first or (root / 'driver.log').read_text()[-300:]}")
            yield WebKitPage(driver, first["webkit"])
        finally:
            if driver is not None:
                with contextlib.suppress(OSError, ValueError):
                    driver.stdin.write('{"quit": true}\n')
                    driver.stdin.flush()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    driver.wait(5)
                if driver.poll() is None:
                    driver.kill()
                    driver.wait(5)
            compositor.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                compositor.wait(5)
            if compositor.poll() is None:
                compositor.kill()
                compositor.wait(5)
            if driver is not None:
                for stream in (driver.stdin, driver.stdout):
                    with contextlib.suppress(OSError, ValueError):
                        stream.close()
            driver_log.close()
            log.close()
