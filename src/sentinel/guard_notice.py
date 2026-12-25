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

**A notice is what the guard said when it last renewed it (beta.2 fix14; the independent review of 19 December 2026,
finding 3).** The first notice says that no page has been let pass; if the guard then lets one pass and cannot
replace the file, that first notice went on saying so. The guard therefore renews the notice every two seconds
(``step5_guard.NOTICE_RENEW_S``) and stamps each renewal with the boot and the system's monotonic clock, which this
process reads too. A notice of another boot, one stamped in the future, and one not renewed for ``STALE_AFTER_S`` is
**not renewed**: the page then says that what the guard has done since is not known here, and never "no page has
been let pass". That covers a failed write, a guard that has died, and the file of another run alike. A warning
that was read stays shown: it happened.

**Written is not seen (beta.2 fix15; the independent review of 20 December 2026, findings 3, 4 and 10).** A notice
that this page could show proves that a file was written, not that anybody had the page open. The guard therefore
lets a page pass only while it has evidence of live supervision, and one part of that evidence comes from here: each
time the dashboard has shown the notice in a VISIBLE browser tab, the page says so (``POST /guard/notice/seen``,
from this page only), and ``GuardNotice.seen`` writes ``swap-notice-seen.json`` beside the notice with the boot, the
monotonic clock, the notice's number and its state. The guard reads that file; nothing else is written for it, and
nothing of the guard's is. The notice (schema 3) in turn says whether the guard would let a page pass now
(``supervision``) and, after a warning, what became of its allowance (``allowance``: provisional until a visible tab
has acknowledged the warning itself, then acknowledged, or withdrawn with why). The page says exactly that: a
provisional warning promises nothing, and a withdrawn one says that the run is being stopped.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "sentinel-guard-swap-notice/3"  # benchmarks/runner/step5_guard.py: SWAP_NOTICE_SCHEMA (a test keeps them equal)
POLICY = "one_page_in_supervised_core_trial"  # step5_guard.SWAP_TRIAL, likewise
MAX_BYTES = 4096
WATCHING, WARNED, UNREADABLE = "watching", "warned", "unreadable"
RENEW_S = 2.0  # step5_guard.NOTICE_RENEW_S (a test keeps them equal): how often the guard renews its notice
# After this long without a renewal a notice is not what the guard says now (beta.2 fix14): five renewals missed
STALE_AFTER_S = 10.0
BOOT_ID = "/proc/sys/kernel/random/boot_id"
_BYTES_MAX = 1 << 50  # a plausible bound for a byte count or a counter read from the file
_LIMIT_KEYS = ("pressure_below_bytes", "mem_free_at_least_bytes", "mem_available_at_least_bytes")
_WARNING_NUMBERS = ("pswpin_baseline", "pswpin", "mem_free_bytes", "mem_available_bytes", "pressure_bytes")
# Beta.2 fix15 (each a test keeps equal to step5_guard's): the acknowledgement this process writes for the guard
SEEN_NAME = "swap-notice-seen.json"  # step5_guard.SWAP_NOTICE_SEEN: beside the notice, in the guard's own folder
SEEN_SCHEMA = "sentinel-guard-swap-notice-seen/1"  # step5_guard.SEEN_SCHEMA
SEEN_FRESH_S = 6.0  # step5_guard.SEEN_FRESH_S: how old an acknowledgement may be for the guard
ACKNOWLEDGE_WITHIN_S = 6.0  # step5_guard.ACKNOWLEDGE_WITHIN_S
SEEN_EVERY_S = 0.5  # the same number and state is written again at most this often
PROVISIONAL, ACKNOWLEDGED, WITHDRAWN = "provisional", "acknowledged", "withdrawn"
# Why the guard does not see live supervision, or took an allowance back (step5_guard.SUPERVISION_WORDS: the same
# labels, a test keeps them equal), as this page says them
WHY_WORDS = {
    "not_checked_yet": "it has not checked yet",
    "supervision_check_stalled": "its own check is late",
    "operator_stream_not_open": "the launching terminal is not open to it",
    "operator_stream_not_a_terminal": "the launcher's output is not a terminal",
    "operator_stream_is_not_the_terminal_typed_on": "the launcher's output is not the terminal that was typed on",
    "operator_input_not_readable": "the terminal that was typed on cannot be read",
    "operator_terminal_hung_up": "the launching terminal is disconnected",
    "operator_terminal_check_failed": "the launching terminal could not be checked",
    "dashboard_not_seen": "no visible tab of this dashboard had acknowledged its notice",
    "dashboard_seen_too_long_ago": f"no visible tab of this dashboard had acknowledged its notice for {SEEN_FRESH_S:g} s",
    "dashboard_acknowledgement_not_of_this_notice": "the dashboard's acknowledgement was not of this run's notice",
    "warning_not_written_to_the_terminal": "it could not be written on the launching terminal",
    "warning_notice_not_written": "this notice could not be written",
    "warning_not_written_in_time": "it was not written in time",
    "warning_not_acknowledged": (f"no visible tab of this dashboard acknowledged it within "
                                 f"{ACKNOWLEDGE_WITHIN_S:g} s"),
}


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
    renewed = document.get("renewed")
    if (not isinstance(renewed, dict) or not isinstance(renewed.get("boot_id"), str) or not renewed["boot_id"]
            or len(renewed["boot_id"]) > 64 or isinstance(renewed.get("mono_s"), bool)
            or not isinstance(renewed.get("mono_s"), (int, float)) or not 0 <= renewed["mono_s"] <= 1e9
            or not _whole(renewed.get("seq")) or not isinstance(renewed.get("utc"), str) or len(renewed["utc"]) > 40):
        return None  # a notice that does not say when it was renewed says nothing of now
    try:
        datetime.fromisoformat(renewed["utc"].replace("Z", "+00:00"))
    except ValueError:
        return None
    # beta.2 fix15: whether the guard would let a page pass now, and what became of a warning's allowance
    supervision, allowance, why = document.get("supervision"), document.get("allowance"), document.get("withdrawn_why")
    if (not isinstance(supervision, dict) or type(supervision.get("live")) is not bool
            or (supervision["live"] and supervision.get("why") is not None)
            or (not supervision["live"] and supervision.get("why") not in WHY_WORDS)):
        return None
    if allowance not in ((None,) if document["state"] == WATCHING else (PROVISIONAL, ACKNOWLEDGED, WITHDRAWN)):
        return None
    if (allowance == WITHDRAWN) != (why is not None) or (why is not None and why not in WHY_WORDS):
        return None
    view: dict[str, Any] = {"policy": POLICY, "pages_allowed": 1, "state": document["state"],
                            "healthy": {key: healthy[key] for key in _LIMIT_KEYS}, "warning": None,
                            "supervision": {"live": supervision["live"], "why": supervision.get("why")},
                            "allowance": allowance, "withdrawn_why": why,
                            "renewed": {"boot_id": renewed["boot_id"], "mono_s": float(renewed["mono_s"]),
                                        "utc": renewed["utc"], "seq": renewed["seq"]}}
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


def _boot_id() -> str | None:
    try:
        with open(BOOT_ID, encoding="ascii", errors="replace") as handle:
            return handle.read(80).strip() or None
    except OSError:
        return None


class GuardNotice:
    """The guard's notice at ``path``, read again only when the file changed. ``view()`` is what the page shows:
    the notice, or ``{"state": "unreadable"}`` when the file is missing, too long or not a notice. Beta.2 fix14:
    each view also says whether the notice is still being renewed (``current``: renewed by this boot's guard within
    ``STALE_AFTER_S``) and how long ago it was (``age_s``; None when that cannot be said)."""

    def __init__(self, path: Path, *, mono=time.monotonic, boot=_boot_id) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._seen: tuple[int, int, int] | None = None
        self._view: dict[str, Any] = {"state": UNREADABLE}
        self._mono, self._boot = mono, boot()
        self._said: tuple[int, str, float] | None = None  # the latest acknowledgement written: number, state, when

    def seen(self, seq: object, state: object) -> bool:
        """A dashboard page in a visible tab says that it has shown the notice numbered ``seq`` in ``state`` (beta.2
        fix15). Written for the guard beside its notice, whole or not at all, only when it can be true: the notice
        this process read is being renewed by this boot's guard, ``seq`` is that notice's number or one of the few
        before it and never a later one, and a page cannot have shown a warning that this process never read. True
        when the acknowledgement is on disk (also when the same one was written a moment ago). Never raises."""
        view = self.view()
        renewed = view.get("renewed")
        if (view.get("current") is not True or not isinstance(renewed, dict) or self._boot is None
                or isinstance(seq, bool) or not isinstance(seq, int) or state not in (WATCHING, WARNED)
                or seq < 1 or not renewed["seq"] - 10 <= seq <= renewed["seq"]
                or (state == WARNED and view["state"] != WARNED)):
            return False
        now = self._mono()
        with self._lock:
            if self._said is not None and self._said[:2] == (seq, state) and now - self._said[2] < SEEN_EVERY_S:
                return True
            document = {"schema": SEEN_SCHEMA, "boot_id": self._boot, "mono_s": round(now, 3), "seq": seq,
                        "state": state, "utc": datetime.now(timezone.utc).isoformat()}
            target = self._path.with_name(SEEN_NAME)
            partial = target.with_name(SEEN_NAME + ".partial")
            try:
                partial.write_text(json.dumps(document) + "\n")
                partial.replace(target)
            except OSError:
                return False
            self._said = (seq, state, now)
        return True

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
            view = dict(self._view)
        renewed = view.get("renewed")
        if isinstance(renewed, dict):
            age = self._mono() - renewed["mono_s"]
            same_boot = self._boot is not None and renewed["boot_id"] == self._boot
            # a renewal "in the future" by more than a rounding is not this clock's: nothing of now is known from it
            view["age_s"] = round(age, 1) if same_boot and age >= -1.0 else None
            view["current"] = bool(same_boot and -1.0 <= age <= STALE_AFTER_S)
        return view


def _gb(count: int) -> str:
    return f"{count / 1e9:.2f} GB"


def _at(stamp: str) -> str:
    when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc)
    return when.strftime("%H:%M:%S UTC")


def page_notes(view: object) -> list[tuple[str, str]]:
    """(level, sentence) for the status page: "note" while nothing happened, "warn" for the warning, for a notice
    that cannot be read and for one that is no longer renewed. Empty without a view (the strict rule: the page is as
    it was)."""
    if not isinstance(view, dict):
        return []
    state = view.get("state")
    stale: list[tuple[str, str]] = []
    if state in (WATCHING, WARNED) and view.get("current") is not True:
        # beta.2 fix14: the notice is not what the guard says now. Never "no page has been let pass".
        age, renewed = view.get("age_s"), view.get("renewed") or {}
        since = f"for {age:g} s (since {_at(renewed['utc'])})" if isinstance(age, (int, float)) else (
            "by a guard of this start of the device")
        stale = [("warn", "Memory guard: this run was started under the supervised trial swap rule, but the guard's "
                  f"notice has not been renewed {since}; the guard renews it every {RENEW_S:g} s. Whether a page has "
                  "been let pass since is NOT KNOWN here: the guard may have stopped, or could not write its notice. "
                  "The guard's own record says (guard/result.json in this run's folder, and this terminal's closing "
                  "lines).")]
        if state == WATCHING:
            return stale
    supervision = view.get("supervision") or {}
    if supervision.get("live") is True:
        watched = ("The guard sees live supervision now (the launching terminal is connected and a visible tab of this "
                   "dashboard has acknowledged its notice): one page would be let pass.")
    else:
        watched = ("The guard does NOT see live supervision now ("
                   f"{WHY_WORDS.get(supervision.get('why'), 'why is not known here')}): no page would be let pass, "
                   "and a change of the swap counters stops this run as under the strict rule. It needs the launching "
                   "terminal connected and this page open in a visible tab.")
    if state == WATCHING:
        healthy = view["healthy"]
        return [("note" if supervision.get("live") is True else "warn",
                 "Memory guard: this run is under the SUPERVISED TRIAL swap rule, a candidate that is not "
                 "validated. One page swapped in, once in the whole run, is recorded as a warning and monitoring goes "
                 "on, but only with nothing swapped out and memory healthy in every reading so far (memory in use "
                 f"below {_gb(healthy['pressure_below_bytes'])}, MemFree at least "
                 f"{_gb(healthy['mem_free_at_least_bytes'])}, MemAvailable at least "
                 f"{_gb(healthy['mem_available_at_least_bytes'])}). Anything else stops monitoring as under the strict "
                 f"rule. No page had been let pass when the guard last renewed this notice (it renews it every "
                 f"{RENEW_S:g} s; this page says so if it stops). {watched}")]
    if state == WARNED:
        warning = view["warning"]
        allowance = view.get("allowance")
        if allowance == ACKNOWLEDGED:
            became = ("A visible tab of this dashboard acknowledged the warning, and under the trial rule this run "
                      "went on. That was the whole allowance: any further change of the swap counters stops this run.")
        elif allowance == WITHDRAWN:
            became = ("The warning was NOT delivered ("
                      f"{WHY_WORDS.get(view.get('withdrawn_why'), 'why is not known here')}): the allowance was "
                      "withdrawn and this run is being stopped as under the strict rule.")
        else:  # provisional: nothing is promised
            became = ("This is PROVISIONAL: the guard keeps this run going only if a visible tab of this dashboard "
                      f"acknowledges this warning within {ACKNOWLEDGE_WITHIN_S:g} s of it (a tab that shows this "
                      "does so by itself); otherwise the run is stopped as under the strict rule. Any further change "
                      "of the swap counters stops it either way.")
        return [("warn", "Memory guard WARNING (supervised trial swap rule): one page was swapped in at "
                 f"{_at(warning['utc'])}, {warning['after_launch_s']:g} s after the launch (swap-in count {warning['pswpin_baseline']} to "
                 f"{warning['pswpin']}; nothing swapped out; MemAvailable {_gb(warning['mem_available_bytes'])}, MemFree "
                 f"{_gb(warning['mem_free_bytes'])}, memory in use {_gb(warning['pressure_bytes'])}). The strict rule "
                 f"would have stopped monitoring there. {became} The counters are the whole "
                 "system's: whose page moved is not known."), *stale]
    return [("warn", "Memory guard: this run was started under the supervised trial swap rule, but the guard's notice "
             "could not be read. Whether a page was let pass is not known here; the guard's own record says "
             "(guard/result.json in this run's folder).")]
