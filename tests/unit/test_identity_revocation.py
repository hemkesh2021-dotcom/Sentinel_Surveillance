"""Beta.2 E1: a revocation takes effect while the runtime runs.

Until now ``sentinel identity revoke`` only rewrote the sealed gallery on disk: a running runtime kept the gallery it had
read at startup, so the revoked person was still shown as recognized (current, then retained) until the next start.

Now the runtime follows the gallery file (identity.follow.GalleryFollower, DemoRuntime._follow_gallery,
EdgeCore.set_enrollment). At its first loop step after the change it drops every vote and every current and retained
label, ignores face results, and recognizes again only once it has loaded the gallery now on disk; a result sampled
before that moment is rejected whenever it arrives. While it has not loaded it, or if it cannot, nobody is shown as
recognized; capture, detection, tracking, zones and incidents go on.

Through the REAL runtime loop (two_person_runtime.World: DemoRuntime.step, PersonTracker, the FaceWorker's own thread,
association, IdentityResolver, the retention ledger, the status a page reads, chat's occupants view), in both face
selections: "retention" (the personal-beta launcher's: head windows, track retention, the occupants view) and "plain"
(``--face`` alone). The gallery is a real IdentityStore on disk, changed by the real ``IdentityStore.revoke`` / ``purge``
/ ``commit`` (one test: by ``sentinel identity revoke`` itself, sealed with the real helper). Scored against the
physical people, never against track numbers: synthetic A and B are both enrolled, A is revoked; "shown" is the badge
the dashboard draws (status_page._person, as overlap_scenes.label reads it), in the published state and in what a page
request would read. Only model outputs are synthetic: no camera, no model.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from overlap_scenes import CURRENT, LEFT, RETAINED, RIGHT, label, walker, walker_face
from plain_sealer import PlainSealer
from two_person_runtime import NS, Det, Face, Scene, World, vec

from sentinel import cli, status_page
from sentinel.contracts import NormalizedBox, TrackObservation, TrackStatus
from sentinel.identity.association import FaceObservation, associate
from sentinel.identity.experiment import RawCapture
from sentinel.identity.gallery import (
    CONSENT_SCOPE,
    FaceCompatibility,
    GalleryDocument,
    GalleryIdentity,
    IdentityStore,
)
from sentinel.identity.matching import EnrolledIdentity, Enrollment
from sentinel.identity.state import IdentityResolver, IdentityState
from sentinel.identity.vault import SECRET_ENV, Sealer, Secret, VaultError
from sentinel.live_state import Capability
from sentinel.media.clock import MonoInstant

try:  # a tree before beta.2 E1 has no follower: the behavioural tests then fail on what the runtime shows
    from sentinel.identity import follow
except ImportError:
    follow = None  # type: ignore[assignment]

# "followed": the launcher's selection as the package starts it since the beta.2 owner trial: the same as "retention",
# with the name following the confirmed, measured track and no further comparison of that person (track once). Every
# test below that names a mode runs for it too, so a revocation, an unloadable gallery, another enrollment, turning
# recognition off and on, a reconnect and a reused track number are each shown for a person who is no longer compared.
FOLLOWED = "followed"
MODES = ("retention", "plain", FOLLOWED)
RETAINING = ("retention", FOLLOWED)  # the selections with the occupants view and an association above the raw votes
# How a known person is shown while they face the camera. Compared about once a second, their match stays current;
# in the followed selection nothing compares them again, so the badge passes from the current match to the kept name.
SHOWN = {"retention": (CURRENT,), "plain": (CURRENT,), FOLLOWED: (CURRENT, RETAINED)}
SECRET = Secret("a long synthetic passphrase")
NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)
IDS = {"A": "idn-aaaaaaaaaaaa", "B": "idn-bbbbbbbbbbbb", "C": "idn-cccccccccccc"}
LABELS = {IDS["A"]: "label-of-A", IDS["B"]: "label-of-B", IDS["C"]: "label-of-C"}
PROTOTYPE = {"A": vec(1.0), "B": vec(0.0, 1.0), "C": vec(0.0, 0.0, 1.0)}  # the harness's A, B, C faces match these
COMPAT = FaceCompatibility(
    deepface_version="0.0.99", model_name="Facenet512", model_sha256="a" * 64, detector_backend="yunet",
    detector_sha256="b" * 64, opencv_version="4.13.0", align=True, normalization="base", expand_percentage=0,
    color_order="BGR", dimension=512, prototype_normalization="l2", tensorflow_version="2.21.0",
    tf_keras_version="2.21.0", numpy_version="2.2.6",
)
ZONE = {"zone_id": "room", "rule": "restricted", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
        "min_duration_s": 0.2, "gap_tolerance_s": 1.0, "severity": "warning"}
MIDDLE = 0.5


def document(*people: str) -> GalleryDocument:
    return GalleryDocument(compatibility=COMPAT, identities=tuple(
        GalleryIdentity(identity_id=IDS[who], enrolled_utc=NOW, consent_date="2026-11-29", consent_scope=CONSENT_SCOPE,
                        prototypes=(PROTOTYPE[who],)) for who in people))


def room(*people: str, hidden: str = "", tracks: dict[str, int] | None = None) -> Scene:
    """A at the left, B at the right, C in the middle, apart: nobody's body or face overlaps another's. ``hidden``:
    whose face is turned away."""
    place = {"A": LEFT, "B": RIGHT, "C": MIDDLE}
    number = tracks or {"A": 1, "B": 2, "C": 3}
    return Scene(tuple(Det(number[who], walker(place[who]), who) for who in people),
                 tuple(Face(who, walker_face(place[who])) for who in people if who not in hidden))


class RuntimeView:
    """The gallery as the RUNNING runtime reads it: the real store, whose loads a test can hold (a slow sealing helper)
    or fail (a gallery it cannot open). The test's own revoke goes to the real store, as another process's would."""

    def __init__(self, store: IdentityStore) -> None:
        self.store = store
        self.hold: threading.Event | None = None
        self.fail: str | None = None
        self.loads = 0

    def fingerprint(self) -> Any:
        return getattr(self.store, "fingerprint", lambda: None)()

    def exists(self) -> bool:
        return self.store.exists()

    def load(self, secret: Secret) -> GalleryDocument:
        self.loads += 1
        if self.hold is not None and not self.hold.wait(30):
            raise VaultError("helper_timeout")
        if self.fail is not None:
            raise VaultError(self.fail)
        return self.store.load(secret)


class Session:
    def __init__(self, tmp_path: Path, mode: str, *enrolled: str, store: IdentityStore | None = None, **world: Any) -> None:
        if store is None:
            store = IdentityStore(tmp_path / "identity", PlainSealer(), utc_now=lambda: NOW)
            store.ensure_directory()
            store.save(document(*(enrolled or ("A", "B"))), SECRET)
        self.store, self.view = store, RuntimeView(store)
        if mode == FOLLOWED:
            mode, world = "retention", {**world, "track_once": True}
        self.world = World("e1", mode, fps=10, latency_s=0.7, work=tmp_path / "work", gallery=(self.view, SECRET),
                           labels=LABELS, **world)
        self.policy = self.world.runtime.snapshot()["components"]["face"]["policy"]
        self.identities: list[dict[int, str | None]] = []  # per step: the core's own identity ID per track (never shown)

    @property
    def steps(self) -> list[Any]:
        return self.world.run.steps

    def frames(self, seconds: float, scene: Scene, *, settle: bool = True) -> None:
        """``settle``: before each frame, wait for a gallery load under way (the loop itself never waits for it)."""
        for _ in range(round(seconds * 10)):
            if settle:
                self.world.gallery_settled()
            self.world.frame(scene)
            state = self.world.runtime._live
            self.identities.append({} if state is None else {p.track_id: p.identity_id for p in state.people})

    def shown(self, index: int, who: str, rows: str = "rows") -> str | None:
        """The label ``who``'s row is drawn with after step ``index`` (CURRENT, RETAINED or None)."""
        return next((label(row, self.policy) for row in getattr(self.steps[index], rows) if row["owner"] == who), None)

    def until_shown(self, who: str, scene: Scene, wanted: str = CURRENT, limit_s: float = 8.0) -> int:
        """Frames until ``who`` is shown with ``wanted``; the step's index."""
        for _ in range(round(limit_s * 10)):
            self.frames(0.1, scene)
            if self.shown(-1, who) == wanted:
                return len(self.steps) - 1
        raise AssertionError(f"{who} was not shown as {wanted} within {limit_s} s: {self.steps[-1].rows}")

    def results(self) -> list[dict[str, Any]]:
        return [record for record in self.world.run.records if record.get("identity") == "result"]

    def never_again(self, who: str, since: int) -> None:
        """From step ``since`` on, at every published update and in what a page would read: ``who`` has no current and no
        retained label, chat's occupants view never says their label, and the core holds their identity for no track."""
        for index in range(since, len(self.steps)):
            step = self.steps[index]
            for rows in ("rows", "status_rows"):
                assert self.shown(index, who, rows) is None, (step.t, rows, getattr(step, rows))
            assert LABELS[IDS[who]] not in step.labels.values(), (step.t, step.labels)
            assert IDS[who] not in self.identities[index].values(), (step.t, self.identities[index])

    def nobody_shown(self, index: int) -> None:
        step = self.steps[index]
        for rows in ("rows", "status_rows"):
            assert [label(row, self.policy) for row in getattr(step, rows)] == [None] * len(getattr(step, rows)), step
        assert set(step.labels.values()) <= {None} and set(self.identities[index].values()) <= {None}, step

    def close(self) -> dict[str, int]:
        if self.view.hold is not None:
            self.view.hold.set()
        return self.world.close().counters


def in_view(mode: str, *people: str) -> Scene:
    """The room of a test that needs a comparison in flight. In the followed selection a known person is not
    compared again, so with only known people in view no face job is ever offered: there a stranger (C, not enrolled)
    stands in the middle, and is the one whose comparison is in flight."""
    return room(*people, "C") if mode == FOLLOWED else room(*people)


def job_in_flight(s: "Session", scene: Scene, limit_s: float = 6.0) -> int:
    """Frames until a face job is in flight (offered to the worker, its result not back yet): its frame's number.
    Bounded: a selection that offers no job fails here, instead of never returning."""
    for _ in range(round(limit_s * 10)):
        if s.world._due:
            break
        s.frames(0.1, scene)
    assert s.world._due, f"no face job was offered within {limit_s} s: {s.steps[-1].rows}"
    (job,) = s.world._due
    return job


@pytest.fixture
def session(tmp_path: Path):
    made: list[Session] = []

    def make(mode: str, *enrolled: str, **world: Any) -> Session:
        made.append(Session(tmp_path, mode, *enrolled, **world))
        return made[-1]

    yield make
    for one in made:
        one.close()


# ---------------------------------------------------------------- a revocation with a comparison in flight


@pytest.mark.parametrize("mode", MODES)
def test_a_revocation_with_a_comparison_in_flight_ends_the_name_and_the_late_result_is_rejected(session, mode) -> None:
    s = session(mode)
    both = in_view(mode, "A", "B")
    s.until_shown("A", both)
    s.until_shown("B", both)
    assert s.shown(-1, "A") in SHOWN[mode] and s.shown(-1, "B") in SHOWN[mode]
    if mode in RETAINING:
        assert set(s.steps[-1].labels.values()) - {None} == {LABELS[IDS["A"]], LABELS[IDS["B"]]}
        assert (None in s.steps[-1].labels.values()) is (mode == FOLLOWED)  # the stranger, there: never a label
    in_flight = job_in_flight(s, both)
    assert s.shown(-1, "A") in SHOWN[mode]

    assert s.store.revoke(IDS["A"], SECRET) is True  # as `sentinel identity revoke` does it, while that job runs

    s.frames(0.1, both, settle=False)  # the runtime's next step
    effect = len(s.steps) - 1
    s.nobody_shown(effect)  # not A, and not B either: nothing decided against the old gallery stands
    assert s.steps[effect].face == {"state": "unavailable", "problem": "gallery_changed_loading"}
    assert s.steps[effect].tracked == len(both.dets)  # everybody is still tracked
    s.frames(0.1, both)  # the gallery now on disk is loaded
    reloaded = len(s.steps) - 1
    assert s.steps[reloaded].face == {"state": "available", "problem": None}
    s.nobody_shown(reloaded)  # every track starts unresolved

    back = s.until_shown("B", both)  # B, still enrolled, is recognized again from fresh faces
    s.frames(4.0, both)
    s.never_again("A", effect)
    [late] = [r for r in s.results() if r["frame_seq"] == in_flight]
    assert late["outcome"] == "rejected_gallery_changed" and late["persons"] == []  # sampled under the old gallery
    assert s.world.runtime.core.identity_counters["results_rejected_gallery_changed"] >= 1
    # A is then a person whose faces match nobody enrolled: unknown, never a name
    assert [row["state"] for row in s.steps[-1].rows if row["owner"] == "A"] == ["unknown"]
    assert s.shown(-1, "B") in SHOWN[mode]  # still B's own name: current, or (followed) the kept one
    if mode in RETAINING:
        assert set(s.steps[-1].labels.values()) == {None, LABELS[IDS["B"]]}
    gallery = s.world.runtime.snapshot()["components"]["face"]["gallery"]
    assert gallery == {"generation": 2, "changes": 1, "load_failures": 0, "loading": False}
    assert s.world.runtime.snapshot()["components"]["face"]["identities_enrolled"] == 1
    # two fresh results a second apart, each 0.7 s after its frame, from the reload: B is back within 3 s
    assert s.steps[back].t - s.steps[reloaded].t <= 3.0


def test_a_followed_person_is_not_compared_again_a_stranger_beside_them_still_is_and_a_revocation_ends_it(session) -> None:
    """Beta.2 owner trial, through the real loop, scored against the physical people. A is enrolled and known; C, not
    enrolled, stands beside A. While A's track stays confirmed and measured: no further result compares A (no repeat
    recognition), C is still compared about once a second and never gets a name (no transfer), and A's name is the
    kept one. A's revocation then ends the name at the next step although nothing compares A any more, and it does
    not come back: compared afresh against the gallery now on disk, A is a person who matches nobody."""
    s = session(FOLLOWED, "A")
    pair = room("A", "C")
    first = s.until_shown("A", pair)
    s.frames(1.5, pair)  # a job offered before the confirmation was applied comes back; nothing is in flight for A after it

    def compared(who: str) -> list[dict[str, Any]]:
        track = next(det.track_id for det in pair.dets if det.owner == who)
        return [row for result in s.results() for row in result["persons"]
                if row["track_id"] == track and row["label"] in ("match", "unknown")]

    of_a, of_c, settled = len(compared("A")), len(compared("C")), len(s.steps)
    assert of_a >= s.policy["confirmations"] and s.policy.get("track_once") is True
    s.frames(6.0, pair)
    assert len(compared("A")) == of_a, compared("A")[of_a:]  # six seconds in view, facing the camera: not compared once
    assert len(compared("C")) >= of_c + 4  # the stranger: about once a second, as before
    assert {row["label"] for row in compared("C")} == {"unknown"}
    for index in range(first, len(s.steps)):
        assert s.shown(index, "A") in (CURRENT, RETAINED), s.steps[index].rows
    assert s.shown(-1, "A") == RETAINED and s.shown(-1, "A", "status_rows") == RETAINED  # kept, not a fresh match
    track_of = {det.owner: det.track_id for det in pair.dets}
    for index, step in enumerate(s.steps):  # never a name on the stranger, anywhere
        assert s.shown(index, "C") is None and s.shown(index, "C", "status_rows") is None, step.rows
        assert s.identities[index].get(track_of["C"]) is None and step.labels.get(track_of["C"]) is None
        assert s.identities[index].get(track_of["A"]) in (None, IDS["A"])
    assert settled < len(s.steps)

    assert s.store.revoke(IDS["A"], SECRET) is True
    s.frames(0.1, pair, settle=False)
    effect = len(s.steps) - 1
    s.nobody_shown(effect)
    s.frames(5.0, pair)
    s.never_again("A", effect)
    assert s.world.runtime.snapshot()["components"]["face"]["identities_enrolled"] == 0
    assert len(compared("A")) == of_a  # nobody is enrolled: no face is analysed at all


@pytest.mark.parametrize("mode", MODES)
def test_a_retained_label_ends_at_the_revocation_too(session, mode) -> None:
    s = session(mode)
    s.until_shown("A", room("A", "B"))
    away = room("A", "B", hidden="A")  # A turns away: no usable face, so the name is kept from the earlier matches
    s.until_shown("A", away, RETAINED)
    s.frames(1.0, away)
    assert s.shown(-1, "A") == RETAINED and s.shown(-1, "A", "status_rows") == RETAINED
    assert s.store.revoke(IDS["A"], SECRET) is True
    s.frames(0.1, away, settle=False)
    effect = len(s.steps) - 1
    s.nobody_shown(effect)
    s.frames(3.0, away)
    s.frames(4.0, room("A", "B"))  # A faces the camera again
    s.never_again("A", effect)
    assert s.shown(-1, "B") in SHOWN[mode]  # still B's own name: current, or (followed) the kept one


# ---------------------------------------------------------------- the gallery cannot be confirmed


@pytest.mark.parametrize("mode", MODES)
def test_while_the_current_gallery_cannot_be_loaded_nobody_is_named_and_core_monitoring_continues(session, mode) -> None:
    s = session(mode, config={"zones": [ZONE]}, gallery_retry_s=2.0)
    both = room("A", "B")
    s.until_shown("A", both)
    s.until_shown("B", both)
    s.view.fail = "authentication_failed"  # the runtime cannot open what is now on disk
    assert s.store.revoke(IDS["A"], SECRET) is True
    s.frames(0.1, both, settle=False)
    effect = len(s.steps) - 1
    s.frames(0.2, both)
    problem = "gallery_changed_not_loaded:authentication_failed"
    assert s.steps[-1].face == {"state": "unavailable", "problem": problem}
    counts = lambda: (s.world.runtime.counters["frames_processed"],  # noqa: E731
                      s.world.db.connection.execute("SELECT count(*) FROM observations").fetchone()[0])
    frames_before, recorded_before = counts()
    s.frames(3.0, room("A", "B", "C"))  # a third person walks into the zone while recognition is suspended
    frames_after, recorded_after = counts()
    assert frames_after == frames_before + 30 and recorded_after > recorded_before  # tracked, and its entry recorded
    for index in range(effect, len(s.steps)):
        s.nobody_shown(index)  # B is enrolled and in view, and still not named: the gallery is not confirmed
        assert s.steps[index].face["state"] == "unavailable"
    assert s.steps[-1].tracked == 3 and s.view.loads >= 2  # tried again, every 2 s here
    offered = s.world.worker.counters["offered"]
    s.frames(1.0, room("A", "B", "C"))
    assert s.world.worker.counters["offered"] == offered  # and no face is analysed meanwhile
    html = status_page._faces(s.world.runtime.snapshot())
    assert "the enrollment changed" in html and "Core monitoring continues" in html and "class=person" not in html

    s.view.fail = None  # the gallery can be opened again
    s.until_shown("B", room("A", "B", "C"), limit_s=8.0)
    s.frames(3.0, room("A", "B", "C"))
    s.never_again("A", effect)
    face = s.world.runtime.snapshot()["components"]["face"]
    assert face["state"] == "available" and face["problem"] is None and face["gallery"]["load_failures"] >= 2


@pytest.mark.parametrize("mode", MODES)
def test_the_loop_never_waits_for_the_load_and_a_result_arriving_meanwhile_is_ignored(session, mode) -> None:
    s = session(mode)
    both = in_view(mode, "A", "B")
    s.until_shown("A", both)
    in_flight = job_in_flight(s, both)
    s.view.hold = threading.Event()  # the sealing helper takes its time (scrypt: about a second on the device)
    assert s.store.revoke(IDS["A"], SECRET) is True
    s.frames(0.1, both, settle=False)
    effect = len(s.steps) - 1
    processed = s.world.runtime.counters["frames_processed"]
    s.frames(2.0, both, settle=False)  # twenty more steps while the load has not ended: each returns at once
    assert s.world.follower.loading and s.world.runtime.counters["frames_processed"] == processed + 20
    for index in range(effect, len(s.steps)):
        s.nobody_shown(index)
        assert s.steps[index].face == {"state": "unavailable", "problem": "gallery_changed_loading"}
        assert s.steps[index].tracked == len(both.dets)
    [late] = [r for r in s.results() if r["frame_seq"] == in_flight]
    assert late["outcome"] == "ignored_face_unavailable" and late["persons"] == []
    s.view.hold.set()
    s.until_shown("B", both)
    s.frames(2.0, both)
    s.never_again("A", effect)


# ---------------------------------------------------------------- nobody left, a purge, another enrollment


@pytest.mark.parametrize("how", ["revoke", "purge"])
@pytest.mark.parametrize("mode", MODES)
def test_when_nobody_is_enrolled_any_more_recognition_stops_and_no_face_is_analysed(session, mode, how) -> None:
    s = session(mode, "A")
    alone = room("A")
    s.until_shown("A", alone)
    if how == "revoke":
        assert s.store.revoke(IDS["A"], SECRET) is True
    else:
        assert s.store.purge()["deletion"] == "complete"
    s.frames(0.1, alone, settle=False)
    effect = len(s.steps) - 1
    s.frames(0.2, alone)
    offered = s.world.worker.counters["offered"]
    s.frames(4.0, alone)
    s.never_again("A", effect)
    assert s.steps[-1].face == {"state": "unavailable", "problem": "no_identities_enrolled"}
    assert s.world.worker.counters["offered"] == offered and s.steps[-1].tracked == 1
    assert s.world.runtime.snapshot()["components"]["face"]["identities_enrolled"] == 0
    assert s.world.runtime.core.tick(s.world.capture.connected).state.face_recognition is Capability.UNAVAILABLE


@pytest.mark.parametrize("mode", MODES)
def test_another_enrollment_is_followed_too_and_earlier_results_do_not_count_for_it(session, mode) -> None:
    s = session(mode, "A")
    pair = room("A", "C")
    s.until_shown("A", pair)
    s.frames(3.0, pair)
    assert [row["state"] for row in s.steps[-1].rows if row["owner"] == "C"] == ["unknown"]  # matched nobody, twice
    current, base = s.store.read_for_update(SECRET)
    s.store.commit(document("A", "C"), SECRET, "enroll", IDS["C"], base=base, prototypes=1)
    s.frames(0.1, pair, settle=False)
    s.nobody_shown(len(s.steps) - 1)
    s.frames(0.1, pair)
    assert [row["state"] for row in s.steps[-1].rows] == ["unresolved", "unresolved"]  # "unknown" was the old gallery's
    s.until_shown("C", pair)
    s.until_shown("A", pair)
    assert s.world.runtime.snapshot()["components"]["face"]["identities_enrolled"] == 2
    assert current is not None and len(current.identities) == 1


# ---------------------------------------------------------------- what else could bring the name back


@pytest.mark.parametrize("mode", MODES)
def test_turning_recognition_off_and_on_a_reconnect_and_a_reused_track_number_do_not_bring_it_back(session, mode) -> None:
    s = session(mode, feature_controls=True)
    both = room("A", "B")
    s.until_shown("A", both)
    s.view.hold = threading.Event()
    assert s.store.revoke(IDS["A"], SECRET) is True
    s.frames(0.1, both, settle=False)
    effect = len(s.steps) - 1
    controls = s.world.runtime.controls
    assert controls.request("face", "off")[0] == 202
    s.frames(0.2, both, settle=False)
    assert controls.request("face", "on")[0] == 202  # the operator turns it on while the gallery is not loaded yet
    s.frames(0.5, both, settle=False)
    assert s.steps[-1].face == {"state": "unavailable", "problem": "gallery_changed_loading"}  # on is not available
    s.view.hold.set()
    s.until_shown("B", both)
    assert controls.request("face", "off")[0] == 202
    s.frames(0.5, both)
    assert s.steps[-1].face["state"] == "disabled"
    s.world.clock.advance(seconds=11)  # the controls take at most a few changes every ten seconds
    assert controls.request("face", "on")[0] == 202
    s.until_shown("B", both)
    s.world.reconnect()  # a new stream epoch
    swapped = room("A", "B", tracks={"A": 2, "B": 1})  # and the tracker gives A the number B had
    s.until_shown("B", swapped)
    s.frames(3.0, swapped)
    s.never_again("A", effect)


def test_sentinel_identity_revoke_reaches_a_running_runtime_through_the_real_sealing_helper(tmp_path, monkeypatch,
                                                                                            capsys) -> None:
    """The product's own path: the gallery sealed by the helper (scrypt, AES-GCM), revoked by the command."""
    sealer = Sealer(kdf_n=2**14)
    try:
        sealer.check()
    except VaultError as exc:
        pytest.skip(f"the system Python's cryptography is not usable here ({exc.label})")
    store = IdentityStore(tmp_path / "identity", sealer, utc_now=lambda: NOW)
    store.ensure_directory()
    store.save(document("A", "B"), SECRET)
    s = Session(tmp_path, "retention", store=store)
    try:
        both = room("A", "B")
        s.until_shown("A", both)
        s.until_shown("B", both)
        config = tmp_path / "config.yaml"
        config.write_text("config_version: 1\ncamera: {id: synthetic-cam}\n")
        monkeypatch.setenv(SECRET_ENV, SECRET.reveal())
        assert cli.main(["identity", "revoke", str(config), IDS["A"], "--identity-dir", str(tmp_path / "identity")]) == 0
        assert '"revoked": true' in capsys.readouterr().out
        s.frames(0.1, both, settle=False)
        effect = len(s.steps) - 1
        s.nobody_shown(effect)
        s.until_shown("B", both)
        s.frames(3.0, both)
        s.never_again("A", effect)
        assert s.view.loads == 2  # the startup's, and the one after the revocation
    finally:
        s.close()


# ---------------------------------------------------------------- an enrollment experiment (validation runs)


def test_a_raw_capture_under_way_discards_the_revoked_persons_faces_and_seals_nothing(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identity", PlainSealer(), utc_now=lambda: NOW)
    store.ensure_directory()
    store.save(document("A"), SECRET)
    target = IdentityStore(tmp_path / "identity" / "raw-captures" / "poses", PlainSealer(), utc_now=lambda: NOW)
    capture = RawCapture(target, SECRET, document("A"), "2026-11-29", utc_now=lambda: NOW)
    s = Session(tmp_path, "retention", store=store, capture=capture)
    try:
        alone = room("A")
        s.until_shown("A", alone)
        s.frames(3.0, alone)
        assert capture.kept >= 3  # A's compared faces, in memory, to be sealed at the stop
        assert s.store.revoke(IDS["A"], SECRET) is True
        s.frames(0.1, alone, settle=False)
        effect = len(s.steps) - 1
        assert capture.kept == 0 and capture.abandoned
        store.save(document("A"), SECRET)  # even enrolled again: this run's experiment was set up against the old one
        s.frames(4.0, alone)
        s.never_again("A", effect)
        assert s.steps[-1].face == {"state": "unavailable", "problem": "gallery_changed_experiment_run"}
        assert capture.kept == 0
    finally:
        s.close()
    assert capture.finished is not None and capture.finished["refused"] == "no_faces"
    assert capture.finished["written"] is False and not os.path.lexists(target.directory)


# ---------------------------------------------------------------- the parts, by themselves


def scripted_store(script: dict[str, Any]) -> Any:
    class Scripted:
        def fingerprint(self) -> Any:
            if script.get("stat_error"):
                raise PermissionError("identity directory")
            return script["file"]

        def exists(self) -> bool:
            return script["file"] is not None

        def load(self, secret: Secret) -> GalleryDocument:
            script["loads"] = script.get("loads", 0) + 1
            if script.get("gate") is not None:
                script["gate"].wait(30)
            if script.get("fail"):
                raise VaultError(script["fail"])
            return script["document"]

    return Scripted()


@pytest.mark.skipif(follow is None, reason="this tree has no gallery follower")
def test_the_follower_reports_a_change_once_loads_off_the_loop_and_retries_a_failed_load() -> None:
    now = [0]
    script: dict[str, Any] = {"file": ("f", 1), "document": document("A", "B")}
    follower = follow.GalleryFollower(scripted_store(script), SECRET, ("f", 1), monotonic_ns=lambda: now[0],
                                      retry_ns=5 * NS, usable=lambda doc: None)
    assert follower.poll() is None and follower.generation == 1 and not follower.loading

    script.update(file=("f", 2), document=document("B"), gate=threading.Event())
    assert follower.poll() == follow.Changed() and follower.loading
    assert follower.poll() is None  # one load; the loop is told once and never waits
    script["file"] = ("f", 3)  # it changes again while that load runs
    script["gate"].set()
    assert follower.wait(10)
    assert follower.poll() is None and follower.loading  # what was read is not what is on disk now: loaded again
    assert follower.wait(10)
    loaded = follower.poll()
    assert isinstance(loaded, follow.Loaded) and loaded.identities == 1 and loaded.problem is None
    assert [i.identity_id for i in loaded.enrollment.identities] == [IDS["B"]]
    assert follower.generation == 2 and follower.changes == 1 and script["loads"] == 2

    script.update(file=("f", 4), fail="authentication_failed")
    assert follower.poll() == follow.Changed() and follower.wait(10)
    assert follower.poll() == follow.Failed("authentication_failed") and follower.failures == 1
    assert follower.poll() is None and not follower.loading  # not tried again at once
    now[0] += 5 * NS
    assert follower.poll() is None and follower.wait(10)  # tried again after the retry interval
    assert follower.poll() == follow.Failed("authentication_failed") and follower.failures == 2
    script.update(file=("f", 5), fail=None, document=document())  # a new file is tried at once: nobody enrolled in it
    assert follower.poll() is None and follower.wait(10)
    assert follower.poll() == follow.Loaded(None, 0, "no_identities_enrolled") and follower.generation == 3

    script["file"], opened = None, script["loads"]  # purged
    assert follower.poll() == follow.Changed() and follower.wait(10)
    assert follower.poll() == follow.Loaded(None, 0, "no_identities_enrolled") and script["loads"] == opened  # none opened
    script["stat_error"] = True  # a gallery that cannot even be looked at is not an unchanged one
    assert follower.poll() == follow.Changed() and follower.wait(10)
    follower.close()
    assert follower.poll() is None


@pytest.mark.skipif(follow is None, reason="this tree has no gallery follower")
def test_a_loaded_gallery_the_pipeline_cannot_use_is_named() -> None:
    script: dict[str, Any] = {"file": ("f", 2), "document": document("B")}
    follower = follow.GalleryFollower(scripted_store(script), SECRET, ("f", 1), monotonic_ns=lambda: 0,
                                      usable=lambda doc: "gallery_incompatible:opencv_version")
    assert follower.poll() == follow.Changed() and follower.wait(10)
    assert follower.poll() == follow.Loaded(None, 1, "gallery_incompatible:opencv_version")


def test_the_gallery_file_s_fingerprint_changes_with_every_change_and_only_then(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identity", PlainSealer(), utc_now=lambda: NOW)
    store.ensure_directory()
    assert store.fingerprint() is None
    store.save(document("A", "B"), SECRET)
    first = store.fingerprint()
    assert first is not None and store.fingerprint() == first and store.load(SECRET) and store.fingerprint() == first
    assert store.revoke(IDS["C"], SECRET) is False and store.fingerprint() == first  # not enrolled: nothing changed
    assert store.revoke(IDS["A"], SECRET) is True
    second = store.fingerprint()
    assert second not in (None, first)
    store.purge()
    assert store.fingerprint() is None


def test_the_resolver_forgets_everything_with_the_gallery_it_was_decided_against(next_frame) -> None:
    def enrollment(*people: str) -> Enrollment:
        return Enrollment(model_revision="synthetic", dimension=512, identities=tuple(
            EnrolledIdentity(identity_id=IDS[who], prototypes=(PROTOTYPE[who],)) for who in people))

    resolver = IdentityResolver(enrollment("A", "B"))

    def see() -> tuple[Any, MonoInstant, str]:
        """One frame with A's face on track 1: the track, that frame's time, and how the face was decided."""
        frame = next_frame(dt=1.0)
        who = TrackObservation.detected(frame, track_id=1, box=NormalizedBox(x1=0.1, y1=0.1, x2=0.3, y2=0.9),
                                        confidence=0.9, status=TrackStatus.CONFIRMED)
        seen = FaceObservation(frame=frame.key, box=NormalizedBox(x1=0.15, y1=0.12, x2=0.25, y2=0.3), quality=0.95,
                               embedding=PROTOTYPE["A"])
        [vote] = resolver.observe([who], [seen], associate([who], [seen]))
        return who.key, MonoInstant(frame.boot_id, frame.ingest_mono_ns), vote.label

    assert see()[2] == "match"
    key, now, decided = see()
    assert decided == "match" and resolver.identity(key, now).identity_id == IDS["A"]
    resolver.set_enrollment(enrollment("B"))
    assert resolver.identity(key, now).state is IdentityState.UNRESOLVED  # the votes went with their gallery
    assert see()[2] == "unknown"  # the same face now matches nobody
    key, now, decided = see()
    assert decided == "unknown" and resolver.identity(key, now).state is IdentityState.UNKNOWN
    resolver.set_enrollment(None)
    key, now, decided = see()
    assert decided == "no_enrollment" and resolver.identity(key, now).reason == "no identities enrolled"


def test_the_page_says_why_recognition_is_paused_and_lists_nobody() -> None:
    def panel(problem: str) -> str:
        return status_page._faces({"components": {"face": {"state": "unavailable", "problem": problem}},
                                   "live": {"faces": [{"track_id": 1, "stream_epoch": 1, "state": "known",
                                                       "basis": "fresh", "track_status": "confirmed"}]}})

    loading = panel("gallery_changed_loading")
    assert "Face recognition is paused: the enrollment changed." in loading and "class=person" not in loading
    assert "until the current enrollment is loaded" in loading and "Core monitoring continues" in loading
    failed = panel("gallery_changed_not_loaded:authentication_failed")
    assert "could not be loaded (authentication_failed)" in failed and "class=person" not in failed
    assert "rest of this run" in panel("gallery_changed_experiment_run")
    assert "Face recognition is unavailable:" in panel("no_identities_enrolled")
