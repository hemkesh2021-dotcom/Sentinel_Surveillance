"""Following the sealed gallery while the runtime runs (beta.2 E1: a revocation takes effect during the run).

Until beta.2 the runtime read the gallery once at startup, so a person revoked with ``sentinel identity revoke`` (or
purged) was still recognized until the next start. ``GalleryFollower`` lets the runtime's loop notice that the gallery
file is no longer the one it loaded, and load the current one:

- ``poll()`` runs on the loop thread, every step. It only reads the gallery file's identity (``IdentityStore.
  fingerprint``: one ``lstat``; a commit renames a new file over the gallery, a purge deletes it), so it costs
  microseconds and never waits.
- A difference is a ``Changed`` event: the gallery in effect is no longer the one on disk. The runtime suspends identity
  output at once (every vote and every current and retained label is dropped, face results are ignored) and the
  follower starts **one** load on its own thread: opening a sealed gallery runs the sealing helper (scrypt, about a
  second), which must never hold the loop.
- When the load ends, the next ``poll()`` returns ``Loaded`` (the enrollment to decide with from now on, how many
  identities it holds and, when it cannot be used, why: nobody enrolled, or a pipeline that differs) or ``Failed``
  (the fixed label of why it could not be read: a wrong passphrase, tampering, permissions, a helper that did not
  answer). After ``Failed`` identity output stays suspended; the load is tried again when the file changes again, and
  otherwise every ``retry_ns``.
- A gallery that changed again while it was being loaded is loaded again before anything is returned: what a load
  read is only ever put in effect for the file it was read from.

The follower decides nothing about identity and holds no face data beyond the enrollment it hands over once. The
passphrase stays in the ``Secret`` the runtime was started with, as the D91 experiments already keep it. Core
monitoring (capture, detection, tracking, zones, incidents) never waits for any of this.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .matching import Enrollment
from .vault import Secret, VaultError

RETRY_NS = 15_000_000_000  # a load that failed is tried again this long after it failed, the file unchanged
NO_IDENTITIES = "no_identities_enrolled"  # the startup's own label for a missing or empty gallery
UNREADABLE = ("unreadable",)  # the fingerprint of a gallery file whose identity could not even be read


@dataclass(frozen=True)
class Changed:
    """The gallery on disk is not the one in effect: identity output must stop until ``Loaded``."""


@dataclass(frozen=True)
class Loaded:
    """The current gallery, read and checked. ``problem`` None: recognition may continue, against ``enrollment`` alone.
    Otherwise it stays unavailable for that fixed reason (``enrollment`` is then None): nothing is enrolled, or the
    gallery was made by a different face pipeline."""

    enrollment: Enrollment | None
    identities: int
    problem: str | None


@dataclass(frozen=True)
class Failed:
    """The current gallery could not be read; ``label`` says why (a fixed label, never a path or a secret)."""

    label: str


Event = Changed | Loaded | Failed


class GalleryFollower:
    def __init__(
        self,
        store: Any,  # IdentityStore: fingerprint(), exists(), load(secret)
        secret: Secret,
        in_effect: Any,  # store.fingerprint() as read BEFORE the gallery in effect was loaded
        *,
        usable: Callable[[Any], str | None] = lambda document: None,  # why a loaded gallery cannot be used, or None
        monotonic_ns: Callable[[], int],
        retry_ns: int = RETRY_NS,
    ) -> None:
        self._store = store
        self._secret = secret
        self._usable = usable
        self._monotonic_ns = monotonic_ns
        self._retry_ns = retry_ns
        self._in_effect = in_effect
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._done: tuple[Any, Loaded | Failed] | None = None
        self._failed: tuple[Any, int] | None = None  # the fingerprint whose load failed, and when to try it again
        self._closed = False
        self.generation = 1  # the gallery in effect: 1 is the one read at startup
        self.changes = 0  # times the gallery on disk was found different from the one in effect
        self.failures = 0

    @property
    def loading(self) -> bool:
        """A load is under way, or has ended and the loop has not taken its outcome yet."""
        with self._lock:
            return self._thread is not None

    def wait(self, timeout_s: float) -> bool:
        """Wait for a load under way to end (tests, and nothing else: the loop never waits). True when none runs."""
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(timeout_s)
        return not thread.is_alive()

    def close(self) -> None:
        """No further load starts (the runtime is stopping). One under way ends by itself; nothing reads its result."""
        with self._lock:
            self._closed = True

    def poll(self) -> Event | None:
        """On the loop thread, every step: the next event, or None. Never waits."""
        with self._lock:
            if self._closed:
                return None
            done, self._done = self._done, None
            if done is not None:
                self._thread = None
            elif self._thread is not None:
                return None  # a load is under way: identity output is already suspended
        current = self._fingerprint()
        if done is not None:
            read_from, outcome = done
            if current != read_from:  # changed again meanwhile: what was read is not the gallery on disk
                self._start(current)
                return None
            if isinstance(outcome, Failed):
                self.failures += 1
                self._failed = (read_from, self._monotonic_ns() + self._retry_ns)
                return outcome
            self._in_effect, self._failed = read_from, None
            self.generation += 1
            return outcome
        if self._failed is not None:
            failed_for, retry_at = self._failed
            if current != failed_for or self._monotonic_ns() >= retry_at:
                self._start(current)
            return None
        if current != self._in_effect:
            self.changes += 1
            self._start(current)
            return Changed()
        return None

    def _fingerprint(self) -> Any:
        try:
            return self._store.fingerprint()
        except (OSError, VaultError):
            return UNREADABLE

    def _start(self, fingerprint: Any) -> None:
        thread = threading.Thread(target=self._load, args=(fingerprint,), name="sentinel-gallery", daemon=True)
        with self._lock:
            if self._closed:
                return
            self._thread = thread
        thread.start()

    def _load(self, fingerprint: Any) -> None:
        outcome: Loaded | Failed
        try:
            if not self._store.exists():  # purged, or never there: nothing to open, and nobody is enrolled
                outcome = Loaded(None, 0, NO_IDENTITIES)
            else:
                document = self._store.load(self._secret)
                problem = NO_IDENTITIES if not document.identities else self._usable(document)
                outcome = Loaded(None if problem is not None else document.enrollment(), len(document.identities),
                                 problem)
        except VaultError as exc:
            outcome = Failed(exc.label)
        except Exception as exc:  # noqa: BLE001 - named by class; identity output stays suspended, monitoring runs
            outcome = Failed(f"failed:{type(exc).__name__}")
        with self._lock:
            self._done = (fingerprint, outcome)
