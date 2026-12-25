"""Beta.2 phase 2: a case can be found again after a restart (release plan: "the tester can find the case again after
restarting"). The package's launcher gives every launch its own records folder and database, so a relaunched
dashboard read only its own, empty database: the first run's case was neither listed nor reachable (404), and no case
named the run that recorded it.

With ``sentinel run --earlier-runs DIR`` (the launcher passes its folder of records folders) the dashboard lists the
earlier runs' latest incidents under their own heading, their pages open, and every incident's page names its run.
The earlier runs' databases are only read, in a way that leaves their folders as they were; the plain /status.json
and this run's own list are unchanged.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from beta1_store import SMOKE_INCIDENTS, ZONE_INCIDENTS, beta1_store
from beta_install_fixture import tree
from browser_harness import headless_browser, wait_until
from status_fixtures import incident_store

from sentinel import status_page
from sentinel.cli import main
from sentinel.status_page import MAX_EARLIER_RUNS, RunRecords, StatusServer, connect_finished, read_earlier
from sentinel.storage.database import Database

RUNTIME = {"runtime": {"state": "running", "camera_id": "cam-1"}}


def runs_under(root: Path, current: str = "obs-20261123T120000Z") -> RunRecords:
    return RunRecords(root=root, current=current, data="db", database="sentinel.db")


def database(root: Path, run: str) -> Path:
    (root / run / "db").mkdir(parents=True, mode=0o700)
    return root / run / "db" / "sentinel.db"


@pytest.fixture
def site(tmp_path: Path):
    """Three runs of one installation: two earlier ones, each with its own database, and this one."""
    root = tmp_path / "observe"
    first = incident_store(database(root, "obs-20261123T100000Z"), count=2)
    second = incident_store(database(root, "obs-20261123T110000Z"), count=1, snapshot=None, acknowledge=False)
    this = incident_store(database(root, "obs-20261123T120000Z"), count=1, snapshot=None, acknowledge=False)
    servers: list[StatusServer] = []

    def serve(runs: RunRecords | None) -> str:
        server = StatusServer(0, lambda: RUNTIME, root / "obs-20261123T120000Z/db/sentinel.db", runs=runs)
        server.start()
        servers.append(server)
        return f"http://127.0.0.1:{server.address[1]}"

    yield {"root": root, "first": first, "second": second, "this": this, "serve": serve}
    for server in servers:
        server.stop(3.0)


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode(errors="replace")  # a snapshot is a JPEG
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


def test_the_dashboard_lists_the_earlier_runs_incidents_apart_from_this_runs(site) -> None:
    url = site["serve"](runs_under(site["root"]))
    page = json.loads(get(f"{url}/status.json?page=1")[1])
    earlier = page["earlier_runs"]
    assert earlier["runs"] == 2 and earlier["unreadable"] == []
    assert sorted((i["incident_id"], i["run"]) for i in earlier["recent"]) == sorted(
        [(site["second"][0], "obs-20261123T110000Z"), (site["first"][1], "obs-20261123T100000Z"),
         (site["first"][0], "obs-20261123T100000Z")])
    stamps = [i["created_utc"] for i in earlier["recent"]]
    assert stamps == sorted(stamps, reverse=True)  # the latest first, whichever run recorded it
    shown = {i["incident_id"]: i for i in earlier["recent"]}
    assert shown[site["first"][0]]["status"] == "acknowledged" and shown[site["second"][0]]["status"] == "open"
    assert shown[site["first"][0]]["title"] == "Person in restricted zone 'zone-0'"
    # this run's own list and count are what its own database holds, as before
    assert [i["incident_id"] for i in page["incidents"]["recent"]] == site["this"]
    assert page["incidents"]["unresolved"] == 1
    assert "1 unresolved in this run's database" in page["page"]["regions"]["incidents-meta"]
    region = page["page"]["regions"]["incidents"]
    mine, theirs = region.split("<h3>Earlier runs</h3>")
    assert site["this"][0] in mine and all(i not in mine for i in site["first"] + site["second"])
    for incident_id in site["first"] + site["second"]:
        assert f'href="/incidents/{incident_id}"' in theirs
    assert "run <span class=mono>obs-20261123T100000Z</span>" in theirs
    # the full page carries the same section; the plain /status.json, what tools and evidence read, is unchanged
    assert "<h3>Earlier runs</h3>" in get(f"{url}/dashboard")[1]
    assert "earlier_runs" not in json.loads(get(f"{url}/status.json")[1])


def test_an_earlier_runs_incident_opens_here_and_every_incident_names_its_run(site) -> None:
    url = site["serve"](runs_under(site["root"]))
    earlier, mine = site["first"][0], site["this"][0]
    code, html = get(f"{url}/incidents/{earlier}")
    assert code == 200 and f"<tr><th>run</th><td>obs-20261123T100000Z (an earlier run)</td></tr>" in html
    assert "Saved by an earlier run: the retention above applied only while that run ran." in html  # its snapshot
    assert "Person in restricted zone &#x27;zone-0&#x27;" in html or "Person in restricted zone 'zone-0'" in html
    detail = json.loads(get(f"{url}/incidents/{earlier}.json")[1])
    assert detail["run"] == {"name": "obs-20261123T100000Z", "this_run": False}
    assert detail["incident"]["incident_id"] == earlier and detail["acknowledgment"]["state"] == "acknowledged"
    assert "regions" in json.loads(get(f"{url}/incidents/{earlier}.json?page=1")[1])["page"]  # its page's own updates
    code, html = get(f"{url}/incidents/{mine}")
    assert code == 200 and "<tr><th>run</th><td>obs-20261123T120000Z (this run)</td></tr>" in html
    assert "Saved by an earlier run" not in html
    assert json.loads(get(f"{url}/incidents/{mine}.json")[1])["run"] == {"name": "obs-20261123T120000Z", "this_run": True}
    # the earlier run's saved snapshot is served with its incident, after the same checks; an unknown ID is not found
    code, _ = get(f"{url}/incidents/{earlier}/snapshot.jpg")
    assert code == 200
    assert get(f"{url}/incidents/inc-20261123T000000Z-000000000000")[0] == 404


def test_without_earlier_runs_nothing_differs(site) -> None:
    url = site["serve"](None)
    page = json.loads(get(f"{url}/status.json?page=1")[1])
    assert "earlier_runs" not in page and "Earlier runs" not in page["page"]["regions"]["incidents"]
    assert "1 unresolved in the database" in page["page"]["regions"]["incidents-meta"]
    assert get(f"{url}/incidents/{site['first'][0]}")[0] == 404  # another run's incident: not this database's
    detail = json.loads(get(f"{url}/incidents/{site['this'][0]}.json")[1])
    assert "run" not in detail
    assert "<tr><th>run</th>" not in get(f"{url}/incidents/{site['this'][0]}")[1]


def test_reading_a_run_that_ended_cleanly_leaves_its_records_as_they_were(site) -> None:
    folder = site["root"] / "obs-20261123T100000Z"
    before = tree(folder)
    assert sorted(path.name for path in (folder / "db").iterdir()) == ["sentinel.db", "sentinel.db.lock", "snapshots"]
    url = site["serve"](runs_under(site["root"]))
    for path in ("/status.json?page=1", "/dashboard", f"/incidents/{site['first'][0]}",
                 f"/incidents/{site['first'][0]}.json", f"/incidents/{site['first'][0]}/snapshot.jpg"):
        assert get(url + path)[0] == 200, path
    assert tree(folder) == before  # no -shm or -wal file appeared, and nothing was written


def test_a_run_that_ended_abruptly_is_read_with_what_its_log_holds_and_its_files_kept(tmp_path: Path) -> None:
    root = tmp_path / "observe"
    path = database(root, "obs-20261123T100000Z")
    # a run that stopped without closing its database: the committed incident is still in the -wal file
    code = ("import os, sys; sys.path.insert(0, 'src'); from pathlib import Path; "
            "from status_fixtures import incident_store; import sentinel.storage.database as d; "
            "d.Database.close = lambda self: os._exit(0); incident_store(Path(sys.argv[1]), count=1, snapshot=None)")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(Path(__file__).parents[1] / "support"), "src"])}
    subprocess.run([sys.executable, "-c", code, str(path)], check=True, env=env, cwd=Path(__file__).parents[2])
    names = sorted(p.name for p in path.parent.iterdir())
    assert "sentinel.db-wal" in names and "sentinel.db-shm" in names
    saved = {name: (path.parent / name).read_bytes() for name in ("sentinel.db", "sentinel.db-wal")}
    earlier = read_earlier(runs_under(root))
    assert len(earlier["recent"]) == 1 and earlier["unreadable"] == []  # what the -wal file holds is read
    assert sorted(p.name for p in path.parent.iterdir()) == names  # no file added or removed
    assert {name: (path.parent / name).read_bytes() for name in saved} == saved  # the database and its log only read


def test_an_earlier_database_that_cannot_be_read_is_named_and_the_others_still_listed(site) -> None:
    broken = site["root"] / "obs-20261123T110000Z/db/sentinel.db"
    broken.write_bytes(b"not a database, " * 100)
    url = site["serve"](runs_under(site["root"]))
    page = json.loads(get(f"{url}/status.json?page=1")[1])
    assert page["earlier_runs"]["unreadable"] == [
        {"run": "obs-20261123T110000Z", "problem": "database_unreadable:DatabaseError"}]
    assert sorted(i["incident_id"] for i in page["earlier_runs"]["recent"]) == sorted(site["first"])
    assert "Not read: the records of obs-20261123T110000Z (database_unreadable:DatabaseError)." in \
        page["page"]["regions"]["incidents"]


def test_only_the_latest_earlier_runs_plain_folders_and_databases_are_read(tmp_path: Path) -> None:
    root = tmp_path / "observe"
    names = [f"obs-20261101T{hour:02d}0000Z" for hour in range(MAX_EARLIER_RUNS + 2)]
    for name in names:
        connection = sqlite3.connect(database(root, name))
        connection.execute("CREATE TABLE incidents (x)")
        connection.close()
    database(root, "obs-20261123T120000Z")  # this run's own folder: never an earlier one
    (root / "obs-20261199T000000Z").mkdir()  # a folder without a database
    (root / "obs-20261199T000001Z").symlink_to(root / names[0], target_is_directory=True)  # a link
    (root / ".obs-hidden" / "db").mkdir(parents=True)
    (root / ".obs-hidden" / "db" / "sentinel.db").write_bytes(b"")  # a name no launcher writes
    for copy in (root / f"{names[-1]}.bak", root / "backup" / names[-1]):  # copies of the latest run's records
        (copy / "db").mkdir(parents=True)
        (copy / "db" / "sentinel.db").write_bytes((root / names[-1] / "db" / "sentinel.db").read_bytes())
    found = runs_under(root).earlier()
    assert [name for name, _ in found] == sorted(names, reverse=True)[:MAX_EARLIER_RUNS]
    assert all(path == root / name / "db" / "sentinel.db" for name, path in found)


def test_a_change_in_an_earlier_runs_records_shows_on_the_next_update(site) -> None:
    url = site["serve"](runs_under(site["root"]))
    first = json.loads(get(f"{url}/status.json?page=1")[1])["earlier_runs"]
    assert [i["status"] for i in first["recent"] if i["incident_id"] == site["second"][0]] == ["open"]
    # an operator acknowledges it in that run's own records (sentinel incident ack --data-dir <that run's db>)
    assert main(["incident", "ack", "--data-dir", str(site["root"] / "obs-20261123T110000Z/db"),
                 site["second"][0], "--note", "seen after the restart"]) == 0
    again = json.loads(get(f"{url}/status.json?page=1")[1])["earlier_runs"]
    assert [i["status"] for i in again["recent"] if i["incident_id"] == site["second"][0]] == ["acknowledged"]


@pytest.fixture
def history_server(tmp_path: Path):
    root = tmp_path / "observe"
    runs = runs_under(root)
    server = StatusServer(0, lambda: RUNTIME, root / runs.current / "db/sentinel.db", runs=runs)
    try:
        yield server
    finally:
        server.stop(3.0)


def test_cached_history_counts_changes_beyond_the_latest_runs(tmp_path: Path, monkeypatch, history_server) -> None:
    root = tmp_path / "observe"
    for n in range(MAX_EARLIER_RUNS):
        Database.open(database(root, f"obs-20261102T00{n:02d}00Z")).close()
    server = history_server
    first = server.earlier_view()
    assert first["runs"] == MAX_EARLIER_RUNS and first["older_runs"] == 0

    # Only the total outside the window changes. All the displayed database pages are already cached.
    monkeypatch.setattr(status_page, "connect_finished",
                        lambda path: pytest.fail(f"reopened an unchanged displayed database: {path.name}"))
    old = database(root, "obs-20261101T000000Z")
    Database.open(old).close()
    assert server.earlier_view()["older_runs"] == 1
    folder = old.parent.parent
    marker = folder / "launch.txt"
    marker.write_text("history=validation\n")
    stamp = marker.stat().st_mtime_ns
    assert server.earlier_view()["older_runs"] == 0
    marker.write_text("history=monitoring\n")
    os.utime(marker, ns=(stamp, stamp))  # same inode, byte length and mtime as the earlier version
    assert server.earlier_view()["older_runs"] == 1
    folder.rename(root / "archived-elsewhere")
    assert server.earlier_view()["older_runs"] == 0
    assert first["older_runs"] == 0  # a later reader does not mutate an earlier reader's response



def test_a_cached_history_is_read_again_when_only_the_records_change_time_differs(tmp_path: Path, monkeypatch) -> None:
    """The cached classification of a launch record (``_history_of``) is keyed on its change time too: a record
    rewritten with the same inode, byte length and modification time is classified again. Read here past the settle
    window (set to zero), so that the cache is used: the test above reads inside the window, where the cache is not
    consulted, and passes without the change time in the key."""
    monkeypatch.setattr(status_page, "HISTORY_STAT_SETTLE_NS", 0)
    folder = tmp_path / "obs-20261101T000000Z"
    folder.mkdir()
    marker = folder / "launch.txt"
    marker.write_text("history=validation\n")
    assert status_page.run_history(folder) == status_page.HISTORY_VALIDATION  # read once, and kept
    before = marker.stat()
    time.sleep(0.05)  # past the filesystem's timestamp granularity: the rewrite gets a later change time
    marker.write_text("history=monitoring\n")  # the same length
    os.utime(marker, ns=(before.st_atime_ns, before.st_mtime_ns))  # and the same modification time
    after = marker.stat()
    assert (after.st_ino, after.st_size, after.st_mtime_ns) == (before.st_ino, before.st_size, before.st_mtime_ns)
    assert after.st_ctime_ns != before.st_ctime_ns
    assert status_page.run_history(folder) == status_page.HISTORY_MONITORING

@pytest.mark.parametrize("through_dashboard", [False, True])
def test_earlier_listing_uses_one_catalog_selection_per_request(
        tmp_path: Path, monkeypatch, through_dashboard, history_server) -> None:
    root = tmp_path / "observe"
    old = "obs-20261101T000000Z"
    Database.open(database(root, old)).close()
    runs = runs_under(root)
    scans = []

    def folders(_runs):
        scans.append(None)
        return [old] if len(scans) == 1 else []  # the old folder is retired between two reads

    monkeypatch.setattr(RunRecords, "folders", folders)
    read = history_server.earlier_view if through_dashboard else lambda: read_earlier(runs)
    first = read()
    assert (first["runs"], first["older_runs"]) == (1, 0)
    assert len(scans) == 1
    second = read()
    assert (second["runs"], second["older_runs"]) == (0, 0)
    assert len(scans) == 2


needs_permissions = pytest.mark.skipif(os.geteuid() == 0, reason="file permissions do not bind root")
SECOND = "obs-20261123T110000Z"


def listed(view: dict) -> list[str]:
    return [item["incident_id"] for item in view["recent"]]


@needs_permissions
@pytest.mark.parametrize("start", ["readable", "unreadable"])
def test_a_permission_change_alone_is_followed_both_ways_once_the_view_is_cached(site, start) -> None:
    """Entry 16's follow-up (b): the cached earlier-runs view is read again when only a database's permission
    changed, its size and modification time as they were. Before, a run listed as not read stayed so after access
    returned, and a run that became unreadable went on showing the cases read before. Each case is listed once."""
    root = site["root"]
    path = root / SECOND / "db" / "sentinel.db"
    server = StatusServer(0, lambda: RUNTIME, root / "obs-20261123T120000Z/db/sentinel.db", runs=runs_under(root))
    readable = {"runs": 2, "unreadable": [], "cases": sorted(site["first"] + site["second"])}
    unreadable = {"runs": 1, "unreadable": [{"run": SECOND, "problem": "database_unreadable:OperationalError"}],
                  "cases": sorted(site["first"])}

    def shown(view: dict) -> dict:
        assert len(listed(view)) == len(set(listed(view)))  # no case twice
        return {"runs": view["runs"], "unreadable": view["unreadable"], "cases": sorted(listed(view))}

    try:
        before = path.stat()
        states = [readable, unreadable] if start == "readable" else [unreadable, readable]
        for step, (mode, expected) in enumerate(zip([0o600, 0, 0o600] if start == "readable" else [0, 0o600, 0],
                                                    states + states[:1])):
            changed = path.stat().st_ctime_ns
            time.sleep(0.05)  # the view has settled; past the filesystem's timestamp granularity
            path.chmod(mode)
            after = path.stat()
            assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)  # the permission alone
            assert after.st_ctime_ns != changed
            view = server.earlier_view()
            assert shown(view) == expected, step
            assert server.earlier_view() is view  # settled: unchanged, it is the cached view (nothing is reopened)
    finally:
        path.chmod(0o600)
        server.stop(3.0)


@needs_permissions
def test_a_permission_change_keeps_validation_runs_out_and_the_bound_of_twenty(tmp_path: Path, monkeypatch) -> None:
    """With the latest MAX_EARLIER_RUNS monitoring runs listed, one older beyond them and a validation run among them:
    a permission change on a listed run's database reads the listed ones again (at most MAX_EARLIER_RUNS opened), the
    older one stays counted and not read, and the validation run is never listed, read or counted."""
    root = tmp_path / "observe"
    for n in range(MAX_EARLIER_RUNS + 1):
        Database.open(database(root, f"obs-20261102T00{n:02d}00Z")).close()
    validation = database(root, "obs-20261102T005900Z")
    Database.open(validation).close()
    (validation.parent.parent / "launch.txt").write_text("kind=live_observation_validates_nothing\nhistory=validation\n")
    target = root / f"obs-20261102T00{MAX_EARLIER_RUNS:02d}00Z" / "db" / "sentinel.db"  # the newest listed run
    opened: list[str] = []
    real = status_page.connect_finished
    monkeypatch.setattr(status_page, "connect_finished", lambda path: opened.append(path.parent.parent.name) or real(path))
    server = StatusServer(0, lambda: RUNTIME, root / "obs-20261123T120000Z/db/sentinel.db", runs=runs_under(root))
    try:
        for mode, readable in ((0o600, MAX_EARLIER_RUNS), (0, MAX_EARLIER_RUNS - 1), (0o600, MAX_EARLIER_RUNS)):
            time.sleep(0.05)  # past the filesystem's timestamp granularity
            target.chmod(mode)
            opened.clear()
            view = server.earlier_view()
            assert (view["runs"], view["older_runs"], len(view["unreadable"])) == (
                readable, 1, MAX_EARLIER_RUNS - readable)
            assert len(opened) == MAX_EARLIER_RUNS and "obs-20261102T005900Z" not in opened
            assert "obs-20261102T000000Z" not in opened  # the oldest monitoring run: beyond the bound, counted only
            opened.clear()
            assert server.earlier_view() is view and opened == []
    finally:
        target.chmod(0o600)
        server.stop(3.0)


def test_a_finished_runs_connection_is_read_only(site) -> None:
    connection = connect_finished(site["root"] / "obs-20261123T100000Z/db/sentinel.db")
    try:
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("DELETE FROM incidents")
    finally:
        connection.close()


def test_earlier_runs_need_the_status_page_and_this_runs_records_folder_in_that_folder(tmp_path, capsys,
                                                                                       monkeypatch) -> None:
    monkeypatch.setenv("SENTINEL_RTSP_URL", "rtsp://example.invalid:554/sub")
    config = tmp_path / "config.yaml"
    config.write_text("config_version: 1\ncamera: {id: cam-1}\n")
    observe = tmp_path / "observe"
    argv = ["run", str(config), "--engine", "x"]
    assert main([*argv, "--data-dir", str(observe / "obs-1/db"), "--earlier-runs", str(observe),
                 "--status-port", "0"]) == 1
    assert capsys.readouterr().err.strip() == "run: --earlier-runs needs the status page (--status-port other than 0)"
    for data, given in ((observe / "obs-1/db", tmp_path), (observe / "db", observe), (tmp_path / "elsewhere/db", observe)):
        assert main([*argv, "--data-dir", str(data), "--earlier-runs", str(given)]) == 1, (data, given)
        assert capsys.readouterr().err.strip() == (
            "run: --earlier-runs DIR needs --data-dir DIR/<run>/<folder> (this run's own records folder in DIR)")
    assert not observe.exists()  # refused before anything was created


def test_the_earlier_runs_section_states_what_it_covers() -> None:
    assert status_page.EARLIER_NOTE == (
        "Incidents that this installation's earlier runs recorded, each run in its own records folder: the latest 20 "
        "from the latest 20 runs. They are read only; each opens its page, which names the run that recorded it. A "
        "case of an older run still opens from its address. Runs with face recognition, or with visual chat as a "
        "validation run, are validation runs, kept apart: a monitoring run lists only monitoring runs, and a "
        "validation run only validation runs.")  # beta.2 fix16: chat admitted by a record is a monitoring run's


def test_a_beta1_runs_records_are_listed_as_they_are_and_open_while_this_runs_database_is_not_there(
        tmp_path: Path) -> None:
    root = tmp_path / "observe"
    folder = root / "obs-20261116T090000Z" / "db"
    folder.mkdir(parents=True)
    path = beta1_store(folder)  # schema 3, as a stopped beta.1 (r9) launch left it
    (root / "obs-20261123T120000Z" / "db").mkdir(parents=True)  # this run's: its runtime has not opened it yet
    before = tree(root / "obs-20261116T090000Z")
    server = StatusServer(0, lambda: RUNTIME, root / "obs-20261123T120000Z/db/sentinel.db", runs=runs_under(root))
    server.start()
    try:
        url = f"http://127.0.0.1:{server.address[1]}"
        page = json.loads(get(f"{url}/status.json?page=1")[1])
        assert {i["incident_id"] for i in page["earlier_runs"]["recent"]} == set(SMOKE_INCIDENTS + ZONE_INCIDENTS)
        code, html = get(f"{url}/incidents/{ZONE_INCIDENTS[0]}")
        assert code == 200 and "<tr><th>run</th><td>obs-20261116T090000Z (an earlier run)</td></tr>" in html
        assert get(f"{url}/incidents/inc-20261123T000000Z-000000000000")[0] == 503  # this run's database: not there
    finally:
        server.stop(3.0)
    assert tree(root / "obs-20261116T090000Z") == before  # never migrated, never written
    connection = connect_finished(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
    finally:
        connection.close()


@pytest.mark.skipif(os.geteuid() == 0, reason="the superuser enters any folder: the unreadable folder cannot be made")
def test_a_records_folder_that_cannot_be_entered_is_named_and_the_page_still_works(site) -> None:
    folder = site["root"] / "obs-20261123T110000Z"
    folder.chmod(0o600)  # no search permission: nothing inside can be looked at
    try:
        url = site["serve"](runs_under(site["root"]))
        code, body = get(f"{url}/status.json?page=1")
        assert code == 200, body
        page = json.loads(body)
        assert page["earlier_runs"]["unreadable"] == [
            {"run": "obs-20261123T110000Z", "problem": "database_unreadable:OperationalError"}]
        assert sorted(i["incident_id"] for i in page["earlier_runs"]["recent"]) == sorted(site["first"])
        assert get(f"{url}/dashboard")[0] == 200
        assert get(f"{url}/incidents/{site['first'][0]}")[0] == 200  # a readable run's case still opens
        assert get(f"{url}/incidents/{site['second'][0]}")[0] == 503  # its own run cannot be read: not "not found"
        assert get(f"{url}/incidents/{site['this'][0]}")[0] == 200
    finally:
        folder.chmod(0o700)


def test_a_broken_newer_run_neither_hides_an_older_runs_snapshot_nor_makes_its_case_not_found(site) -> None:
    (site["root"] / "obs-20261123T110000Z/db/sentinel.db").write_bytes(b"not a database, " * 100)
    url = site["serve"](runs_under(site["root"]))
    code, _ = get(f"{url}/incidents/{site['first'][0]}/snapshot.jpg")
    assert code == 200  # the older run's saved snapshot, past the newer run that cannot be read
    assert get(f"{url}/incidents/{site['second'][0]}")[0] == 503  # a case of the broken run: unavailable
    assert get(f"{url}/incidents/{site['this'][0]}/snapshot.jpg")[0] == 404  # this run's case has none: as before
    assert get(f"{url}/incidents/inc-20261123T000000Z-000000000000")[0] == 503  # it may be in the broken run


def test_a_case_from_before_the_latest_runs_still_opens_and_the_list_says_what_it_did_not_read(tmp_path: Path) -> None:
    root = tmp_path / "observe"
    (old,) = incident_store(database(root, "obs-20261101T000000Z"), count=1, snapshot=None, acknowledge=False)
    for n in range(1, MAX_EARLIER_RUNS + 2):  # more later runs, each with an empty database of its own
        Database.open(database(root, f"obs-20261101T{n:02d}0000Z")).close()
    server = StatusServer(0, lambda: RUNTIME, database(root, "obs-20261123T120000Z"), runs=runs_under(root))
    server.start()
    try:
        url = f"http://127.0.0.1:{server.address[1]}"
        page = json.loads(get(f"{url}/status.json?page=1")[1])
        earlier = page["earlier_runs"]
        assert earlier["recent"] == [] and earlier["runs"] == MAX_EARLIER_RUNS and earlier["older_runs"] == 2
        region = page["page"]["regions"]["incidents"]
        assert f"The {MAX_EARLIER_RUNS} earlier runs read here recorded no incident." in region
        assert "2 older run(s) with records are not read for this list; a case of theirs still opens from its address." in region
        code, html = get(f"{url}/incidents/{old}")
        assert code == 200 and "<tr><th>run</th><td>obs-20261101T000000Z (an earlier run)</td></tr>" in html
    finally:
        server.stop(3.0)


def test_the_list_says_only_what_it_read_when_an_unreadable_run_may_hold_a_case(site) -> None:
    (site["root"] / "obs-20261123T100000Z/db/sentinel.db").write_bytes(b"not a database, " * 100)  # held two cases
    (site["root"] / "obs-20261123T110000Z/db/sentinel.db").unlink()
    Database.open(site["root"] / "obs-20261123T110000Z/db/sentinel.db").close()  # readable, and empty
    url = site["serve"](runs_under(site["root"]))
    region = json.loads(get(f"{url}/status.json?page=1")[1])["page"]["regions"]["incidents"]
    assert "The 1 earlier run read here recorded no incident." in region
    assert "Not read: the records of obs-20261123T100000Z (database_unreadable:DatabaseError)." in region
    assert "The earlier runs recorded no incident" not in region
    (site["root"] / "obs-20261123T110000Z/db/sentinel.db").write_bytes(b"not a database, " * 100)
    url = site["serve"](runs_under(site["root"]))
    region = json.loads(get(f"{url}/status.json?page=1")[1])["page"]["regions"]["incidents"]
    assert "The earlier runs' records could not be read (below)." in region
    assert "No earlier run's records were found" not in region


def test_the_dashboard_filter_counts_this_runs_list_only(site) -> None:
    url = site["serve"](runs_under(site["root"]))
    with headless_browser() as browser:
        page = browser.page(width=1280, height=900)
        page.navigate(f"{url}/dashboard")
        assert wait_until(lambda: page.evaluate("document.querySelectorAll('.earlier .inc-list > li').length") == 3, 10.0)
        assert wait_until(lambda: page.evaluate("document.getElementById('f-count').textContent")
                          == "1 loaded incidents (the latest only).", 10.0), page.evaluate(
            "document.getElementById('f-count').textContent")  # this run's one incident, as its header counts
        page.close()
