"""Review R7: validation runs and E16's copies are kept out of normal monitoring history, and a genuine case of an
older monitoring run still opens, named by its original run and case IDs.

The package's launcher gives every launch a records folder of its own, and every launch is given the folder of all of
them (``--earlier-runs``), so the dashboard of a core monitoring run listed, and opened, the cases of every earlier
run: the guarded face- and chat-validation runs' too, and beta.1's launches, all of which were full-profile
validation runs. Now each run belongs to one history: a run with face recognition or visual chat (their
``--face-validation`` and ``--chat-validation`` runs) is a validation run; every other is a monitoring run. A
monitoring run lists and opens only earlier monitoring runs' cases, a validation run only validation runs'. Which a
run was is read from its own launch record (``launch.txt``): this revision's ``history=`` line, or for a run of an
earlier revision what that record already says (``features_launched=``; a full-profile launch, which wrote no
features line, is a validation run). A folder without a launch record is not the launcher's and is read as before.

Disposable fixtures only: synthetic databases written by the product's own incident service in temporary folders,
launch records as the launchers wrote them, and E16's copies made by its own code. Nothing real is read.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from beta1_store import SMOKE_INCIDENTS, ZONE_INCIDENTS, beta1_store
from beta_install_fixture import tree
from status_fixtures import incident_store

from sentinel import status_page
from sentinel.cli import earlier_runs_records
from sentinel.status_page import RunRecords, StatusServer, read_earlier, run_history

RUNTIME = {"runtime": {"state": "running", "camera_id": "cam-1"}}
# launch.txt as each launcher wrote it (the lines that decide; the others are as the launcher writes them)
COMMON = ("kind=live_observation_validates_nothing\nprepared_utc=2026-11-20T09:00:00Z\n"
          "camera_start_typed_utc=2026-11-20T09:00:05Z\npackage=sentinel-personal-beta-949da67-modxxxxxxx-r10\n"
          "memfree_before_launch_bytes=6451200000\nin_use_before_launch_bytes=1231601664\n"
          "display_manager_stopped_by_launcher=0\n")
BEFORE_R7_CORE = COMMON + ("features_configured=core\nfeatures_launched=core\nguard_readiness_required=core\n"
                           "on_device_admission_evidence=pending\n")
BEFORE_R7_CHAT = COMMON + ("features_configured=core,chat\nfeatures_launched=core,chat\n"
                           "guard_readiness_required=core_chat\non_device_admission_evidence=pending\n")
BEFORE_R7_LIGHTER = COMMON + ("features_configured=core,face,chat\nfeatures_launched=core,face\n"
                              "guard_readiness_required=face_windows\non_device_admission_evidence=pending\n")
FULL_PROFILE = COMMON  # the full selection (beta.1's only launch, and this branch's before R7) wrote no features line
NOW_MONITORING = "history=monitoring\n" + BEFORE_R7_CORE
NOW_VALIDATION = "history=validation\n" + COMMON + "features_configured=core,face\nfeatures_launched=core,face\n"

OLDER_MONITORING = "obs-20261120T090000Z"   # a core monitoring run of an earlier revision (no history line)
FACE_VALIDATION = "obs-20261121T090000Z"    # this revision's face validation run
BETA1_FULL = "obs-20261122T090000Z"         # a beta.1 launch: the full profile, face and chat validation
CHAT_BEFORE_R7 = "obs-20261123T090000Z"     # an earlier revision's launch with visual chat
LIGHTER_BEFORE_R7 = "obs-20261124T090000Z"  # an earlier revision's launch with face recognition, chat left out
MONITORING_WITH_COPIES = "obs-20261125T090000Z"  # this revision's monitoring run whose database was upgraded (E16)
NOT_THE_LAUNCHERS = "obs-20261125T100000Z"  # a records folder with a database and no launch record
THIS_RUN = "obs-20261126T090000Z"


def records(root: Path, run: str, launch: str | None) -> Path:
    (root / run / "db").mkdir(parents=True, mode=0o700)
    if launch is not None:
        (root / run / "launch.txt").write_text(launch)
    return root / run / "db" / "sentinel.db"


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


@pytest.fixture
def installation(tmp_path: Path):
    """One installation's records folder: monitoring and validation runs of this and earlier revisions, an upgraded
    run's verified copy and an unfinished one, a copy left at the top of the folder, and this run."""
    root = tmp_path / "observe"
    cases = {
        OLDER_MONITORING: incident_store(records(root, OLDER_MONITORING, BEFORE_R7_CORE), count=2),
        FACE_VALIDATION: incident_store(records(root, FACE_VALIDATION, NOW_VALIDATION), count=1, snapshot=None),
        CHAT_BEFORE_R7: incident_store(records(root, CHAT_BEFORE_R7, BEFORE_R7_CHAT), count=1, snapshot=None),
        LIGHTER_BEFORE_R7: incident_store(records(root, LIGHTER_BEFORE_R7, BEFORE_R7_LIGHTER), count=1, snapshot=None),
        NOT_THE_LAUNCHERS: incident_store(records(root, NOT_THE_LAUNCHERS, None), count=1, snapshot=None),
        THIS_RUN: incident_store(records(root, THIS_RUN, NOW_MONITORING), count=1, snapshot=None),
    }
    beta1_store(records(root, BETA1_FULL, FULL_PROFILE).parent)  # schema 3, as a stopped beta.1 launch left it
    cases[BETA1_FULL] = list(SMOKE_INCIDENTS + ZONE_INCIDENTS)
    # E16: a beta.1 database upgraded by this build, which kept a verified copy of it and an unfinished one; the copy
    # holds the cases the database held before its upgrade. Its own (upgraded) database holds one more case.
    upgraded = records(root, MONITORING_WITH_COPIES, NOW_MONITORING)
    beta1_store(upgraded.parent)
    from sentinel.storage.database import Database

    Database.open(upgraded).close()  # this build's own upgrade: the copy is made, verified and kept before it
    copies = upgraded.parent / "upgrade-backups"
    (kept,) = sorted(copies.glob("*.backup"))
    shutil.copy2(kept, copies / (kept.name + ".incomplete"))  # an unfinished copy beside it, as an interruption leaves
    cases[MONITORING_WITH_COPIES] = list(SMOKE_INCIDENTS + ZONE_INCIDENTS)  # the upgraded database keeps them
    # a copy that someone left at the top of the records folder, and a folder of copies there: neither is a run
    (root / "copies-made-by-hand").mkdir(mode=0o700)
    stray = incident_store(root / "copies-made-by-hand" / "sentinel.db", count=1, snapshot=None)
    shutil.copy2(kept, root / kept.name)
    servers: list[StatusServer] = []

    def serve(runs: RunRecords) -> str:
        server = StatusServer(0, lambda: RUNTIME, root / runs.current / "db/sentinel.db", runs=runs)
        server.start()
        servers.append(server)
        return f"http://127.0.0.1:{server.address[1]}"

    yield {"root": root, "cases": cases, "copy": kept, "stray": stray, "serve": serve}
    for server in servers:
        server.stop(3.0)


def under(root: Path, current: str, history: str) -> RunRecords:
    return RunRecords(root=root, current=current, data="db", database="sentinel.db", history=history)


def test_each_run_is_read_as_the_history_its_launch_record_names() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for run, launch, history in ((OLDER_MONITORING, BEFORE_R7_CORE, "monitoring"),
                                     (FACE_VALIDATION, NOW_VALIDATION, "validation"),
                                     (BETA1_FULL, FULL_PROFILE, "validation"),
                                     (CHAT_BEFORE_R7, BEFORE_R7_CHAT, "validation"),
                                     (LIGHTER_BEFORE_R7, BEFORE_R7_LIGHTER, "validation"),
                                     (MONITORING_WITH_COPIES, NOW_MONITORING, "monitoring"),
                                     (NOT_THE_LAUNCHERS, None, "monitoring")):
            records(root, run, launch)
            assert run_history(root / run) == history, run
        # the launcher's own line decides, whatever else the record holds
        (root / OLDER_MONITORING / "launch.txt").write_text("history=validation\n" + BEFORE_R7_CORE)
        assert run_history(root / OLDER_MONITORING) == "validation"
        # a link in the record's place is not the launcher's record: the folder is read as before, never through it
        (root / FACE_VALIDATION / "launch.txt").unlink()
        (root / FACE_VALIDATION / "launch.txt").symlink_to(root / BETA1_FULL / "launch.txt")
        assert run_history(root / FACE_VALIDATION) == "monitoring"


def test_a_monitoring_dashboard_lists_and_opens_only_monitoring_runs_and_never_a_copy(installation) -> None:
    root, cases = installation["root"], installation["cases"]
    earlier = lambda: {path: entry for path, entry in tree(root).items() if not path.startswith(THIS_RUN)}  # noqa: E731
    before = earlier()  # this run's own database is opened by its reader, as every run's is
    url = installation["serve"](under(root, THIS_RUN, "monitoring"))
    page = json.loads(get(f"{url}/status.json?page=1")[1])
    listed = {item["incident_id"]: item["run"] for item in page["earlier_runs"]["recent"]}
    expected = {incident: run for run in (OLDER_MONITORING, MONITORING_WITH_COPIES, NOT_THE_LAUNCHERS)
                for incident in cases[run]}
    assert listed == expected, listed
    assert page["earlier_runs"]["runs"] == 3 and page["earlier_runs"]["unreadable"] == []
    # the genuine case of the older monitoring run opens here, named by its original run and case IDs
    older = cases[OLDER_MONITORING][0]
    code, html = get(f"{url}/incidents/{older}")
    assert code == 200 and f"<tr><th>run</th><td>{OLDER_MONITORING} (an earlier run)</td></tr>" in html
    detail = json.loads(get(f"{url}/incidents/{older}.json")[1])
    assert detail["incident"]["incident_id"] == older and detail["run"] == {"name": OLDER_MONITORING, "this_run": False}
    assert detail["acknowledgment"]["state"] == "acknowledged"  # as it was recorded there
    assert get(f"{url}/incidents/{older}/snapshot.jpg")[0] == 200
    # no validation run's case is listed, and none opens from here
    for run in (FACE_VALIDATION, BETA1_FULL, CHAT_BEFORE_R7, LIGHTER_BEFORE_R7):
        for incident in cases[run]:
            if run == BETA1_FULL and incident in cases[MONITORING_WITH_COPIES]:
                continue  # the same synthetic beta.1 store: those IDs are also the upgraded monitoring run's
            assert incident not in listed, (run, incident)
            assert get(f"{url}/incidents/{incident}")[0] == 404, (run, incident)
    assert get(f"{url}/incidents/{cases[FACE_VALIDATION][0]}.json")[0] == 404
    # E16's copies and the stray ones: never read as a run, never a source of a case
    assert installation["stray"][0] not in listed and get(f"{url}/incidents/{installation['stray'][0]}")[0] == 404
    shown = json.dumps(page)
    assert "upgrade-backups" not in shown and ".backup" not in shown and "copies-made-by-hand" not in shown
    # the upgraded run's cases are its database's, named by its own run (not by the copy)
    zone = ZONE_INCIDENTS[0]
    assert listed[zone] == MONITORING_WITH_COPIES
    assert json.loads(get(f"{url}/incidents/{zone}.json")[1])["run"] == {"name": MONITORING_WITH_COPIES, "this_run": False}
    # this run's own list is its own database's; nothing was imported, written or changed in any earlier run's records
    assert [item["incident_id"] for item in page["incidents"]["recent"]] == cases[THIS_RUN]
    assert earlier() == before


def test_a_validation_dashboard_lists_only_validation_runs(installation) -> None:
    root, cases = installation["root"], installation["cases"]
    current = "obs-20261126T100000Z"
    incident_store(records(root, current, NOW_VALIDATION), count=1, snapshot=None)
    url = installation["serve"](under(root, current, "validation"))
    listed = {item["incident_id"]: item["run"] for item in json.loads(get(f"{url}/status.json?page=1")[1])["earlier_runs"]["recent"]}
    runs = set(listed.values())
    assert runs == {FACE_VALIDATION, BETA1_FULL, CHAT_BEFORE_R7, LIGHTER_BEFORE_R7}, runs
    for run in (OLDER_MONITORING, THIS_RUN, NOT_THE_LAUNCHERS):
        for incident in cases[run]:
            assert incident not in listed and get(f"{url}/incidents/{incident}")[0] == 404, (run, incident)
    # the copy's cases are no validation run's either
    assert MONITORING_WITH_COPIES not in runs


def test_the_older_monitoring_case_is_the_same_record_it_was_and_nothing_is_written_by_reading_it(installation) -> None:
    root, cases = installation["root"], installation["cases"]
    path = root / OLDER_MONITORING / "db/sentinel.db"
    connection = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        before = connection.execute("SELECT incident_id, created_utc, status, title FROM incidents ORDER BY rowid").fetchall()
    finally:
        connection.close()
    listed = read_earlier(under(root, THIS_RUN, "monitoring"))["recent"]
    mine = sorted((item["incident_id"], item["created_utc"], item["status"], item["title"])
                  for item in listed if item["run"] == OLDER_MONITORING)
    assert mine == sorted(before) and [row[0] for row in before] == cases[OLDER_MONITORING]


def test_the_runtime_lists_the_history_of_its_own_kind(tmp_path: Path) -> None:
    data = tmp_path / "observe" / THIS_RUN / "db"
    monitoring = earlier_runs_records(data, validation=False)
    validation = earlier_runs_records(data, validation=True)
    assert (monitoring.root, monitoring.current, monitoring.data, monitoring.database) == (
        tmp_path / "observe", THIS_RUN, "db", "sentinel.db")
    assert (monitoring.history, validation.history) == ("monitoring", "validation")
    assert RunRecords(root=tmp_path, current=THIS_RUN, data="db", database="sentinel.db").history == "monitoring"


def test_the_earlier_runs_section_says_that_validation_runs_are_kept_apart() -> None:
    assert ("Runs with face recognition, or with visual chat as a validation run, are validation runs, kept apart:"
            in status_page.EARLIER_NOTE)  # beta.2 fix16: an admitted chat run is a monitoring run
