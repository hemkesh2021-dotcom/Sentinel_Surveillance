"""What the memory guard says of its swap rule, read for the dashboard (beta.2 fix13). It decides nothing.

The memory guard is a process of its own that supervises this runtime (``benchmarks/runner/step5_guard.py``). Its
rule for the system's swap counters is strict, and under that rule this module is never used: nothing is passed to
the runtime and the page says nothing of it, as before. Only when a launch names the guard's supervised-trial rule
(one page swapped in, once in the run, is a recorded warning and not a stop) does the guard write
``swap-notice.json`` in its own folder: once before it starts the runtime, and again if it lets that page pass.
``sentinel run --guard-notice FILE`` gives that file's place, and the status page then shows, in System health,
which rule the run is under and the warning with its figures. A warning the operator could only find in a record
afterwards would be a silent change of policy; this is what keeps it in view while the run goes on.

The file is another process's: it is only read, never written, whole or not at all (the guard replaces it in one
step), at most ``MAX_BYTES``, and only when it changed. Every value shown is checked here: fixed labels, whole numbers
within plain bounds, one time. Anything else, and a file that is missing or cannot be read, is shown as "the guard's
notice could not be read", never as "no page was swapped in". The counters are the whole system's: nothing here says
whose page moved.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "sentinel-guard-swap-notice/1"  # benchmarks/runner/step5_guard.py: SWAP_NOTICE_SCHEMA (a test keeps them equal)
POLICY = "one_page_in_supervised_core_trial"  # step5_guard.SWAP_TRIAL, likewise
MAX_BYTES = 4096
WATCHING, WARNED, UNREADABLE = "watching", "warned", "unreadable"
_BYTES_MAX = 1 << 50  # a plausible bound for a byte count or a counter read from the file
_LIMIT_KEYS = ("pressure_below_bytes", "mem_free_at_least_bytes", "mem_available_at_least_bytes")
_WARNING_NUMBERS = ("pswpin_baseline", "pswpin", "mem_free_bytes", "mem_available_bytes", "pressure_bytes")


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= _BYTES_MAX


def parse(raw: bytes) -> dict[str, Any] | None:
    """The notice as the page may show it, or None when ``raw`` is not one this build reads."""
    if len(raw) > MAX_BYTES:
        return None
    try:
        document = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if (not isinstance(document, dict) or document.get("schema") != SCHEMA or document.get("policy") != POLICY
            or type(document.get("pages_allowed")) is not int or document["pages_allowed"] != 1
            or document.get("state") not in (WATCHING, WARNED)):
        return None
    healthy = document.get("healthy")
    if not isinstance(healthy, dict) or not all(_whole(healthy.get(key)) for key in _LIMIT_KEYS):
        return None
    view: dict[str, Any] = {"policy": POLICY, "pages_allowed": 1, "state": document["state"],
                            "healthy": {key: healthy[key] for key in _LIMIT_KEYS}, "warning": None}
    warning = document.get("warning")
    if document["state"] == WATCHING:
        return view if warning is None else None
    if not isinstance(warning, dict) or not all(_whole(warning.get(key)) for key in _WARNING_NUMBERS):
        return None
    after, stamp = warning.get("after_launch_s"), warning.get("utc")
    if (isinstance(after, bool) or not isinstance(after, (int, float)) or not 0 <= after <= 1_000_000
            or warning.get("pswpout_unchanged") is not True or not isinstance(stamp, str) or len(stamp) > 40
            or warning["pswpin"] - warning["pswpin_baseline"] != 1):
        return None
    try:
        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    view["warning"] = {"utc": stamp, "after_launch_s": round(float(after), 3),
                       **{key: warning[key] for key in _WARNING_NUMBERS}}
    return view


class GuardNotice:
    """The guard's notice at ``path``, read again only when the file changed. ``view()`` is what the page shows:
    the notice, or ``{"state": "unreadable"}`` when the file is missing, too long or not a notice."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._seen: tuple[int, int, int] | None = None
        self._view: dict[str, Any] = {"state": UNREADABLE}

    def view(self) -> dict[str, Any]:
        with self._lock:
            try:
                facts = self._path.stat()
                signature = (facts.st_mtime_ns, facts.st_size, facts.st_ino)
                if signature != self._seen:
                    with open(self._path, "rb") as handle:
                        raw = handle.read(MAX_BYTES + 1)
                    self._view = parse(raw) or {"state": UNREADABLE}
                    self._seen = signature
            except OSError:
                self._seen, self._view = None, {"state": UNREADABLE}
            return dict(self._view)


def _gb(count: int) -> str:
    return f"{count / 1e9:.2f} GB"


def _at(stamp: str) -> str:
    when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.strftime("%H:%M:%S UTC")


def page_notes(view: object) -> list[tuple[str, str]]:
    """(level, sentence) for the status page: "note" while nothing happened, "warn" for the warning and for a notice
    that cannot be read. Empty without a view (the strict rule: the page is as it was)."""
    if not isinstance(view, dict):
        return []
    state = view.get("state")
    if state == WATCHING:
        healthy = view["healthy"]
        return [("note", "Memory guard: this run is under the SUPERVISED TRIAL swap rule, a candidate that is not "
                 "validated. One page swapped in, once in the whole run, is recorded as a warning and monitoring goes "
                 "on, but only with nothing swapped out and memory healthy in every reading so far (memory in use "
                 f"below {_gb(healthy['pressure_below_bytes'])}, MemFree at least "
                 f"{_gb(healthy['mem_free_at_least_bytes'])}, MemAvailable at least "
                 f"{_gb(healthy['mem_available_at_least_bytes'])}). Anything else stops monitoring as under the strict "
                 "rule. No page has been let pass in this run.")]
    if state == WARNED:
        warning = view["warning"]
        return [("warn", "Memory guard WARNING (supervised trial swap rule): one page was swapped in at "
                 f"{_at(warning['utc'])}, {warning['after_launch_s']:g} s after the launch (swap-in count {warning['pswpin_baseline']} to "
                 f"{warning['pswpin']}; nothing swapped out; MemAvailable {_gb(warning['mem_available_bytes'])}, MemFree "
                 f"{_gb(warning['mem_free_bytes'])}, memory in use {_gb(warning['pressure_bytes'])}). The strict rule "
                 "would have stopped monitoring there; under the trial rule this run went on. That was the whole "
                 "allowance: any further change of the swap counters stops this run. The counters are the whole "
                 "system's: whose page moved is not known.")]
    return [("warn", "Memory guard: this run was started under the supervised trial swap rule, but the guard's notice "
             "could not be read. Whether a page was let pass is not known here; the guard's own record says "
             "(guard/result.json in this run's folder).")]
