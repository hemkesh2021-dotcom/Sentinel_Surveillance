"""Beta.2 R10: the orders incidents are listed in are read from indexes, not sorted from the whole history.

The dashboard polls ``status_page.read_store`` every ``REFRESH_S`` seconds for each viewer, for the newest
``MAX_INCIDENTS`` incidents (``ORDER BY created_utc DESC, rowid DESC``). Up to schema 4 no index gave that order, so
every poll read and sorted every incident ever recorded (``USE TEMP B-TREE FOR ORDER BY``), and so did the chat's
list, an earlier run's list, an incident page's list of its later incidents, and the lookup that every recorded
observation makes for the latest incident of its rule and zone. Schema 5 adds an index for each order. The stores
are those of ``benchmarks/runner/incident_query_check.py``: the beta.1 store with a synthetic history whose recording
times tie in pairs, step back, and tie across the boundary of the pages compared. What is tested:

- **The plans.** Each statement as the code issues it (traced, not a copy of its text) names its index on the
  upgraded store, sorts nothing, and does the same work on four times the history.
- **The pages.** The whole ordered, limited page is the same before and after the upgrade, ties at the page boundary
  included, for several page sizes and every reader that lists incidents, and equal to the order computed apart.
- **The upgrade.** From schema 4 (an earlier build of this branch) one transaction that adds the three indexes and
  changes no row; from beta.1's schema 3, that build's own upgrade and then the same one. A new database has the same
  indexes as an upgraded one.
- **The builds around it.** The storage layer of schema 4 refuses to write the upgraded store, as every build refuses
  a newer schema, and the pages read it as before. The pages never migrate: a store no schema-5 build has opened is
  read as it is, with the sort.
- **The tool.** Its own requirements hold on two small histories.
"""

from __future__ import annotations

import contextlib
import importlib
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from sentinel import status_page
from sentinel.storage import database
from sentinel.storage.database import Database, DatabaseError

RUNNERS = Path(__file__).resolve().parents[2] / "benchmarks" / "runner"
SMALL, LARGE = 400, 1600
INDEXES = {  # schema 5: each order's index
    "incidents_created": "CREATE INDEX incidents_created ON incidents (created_utc)",
    "incidents_linked": "CREATE INDEX incidents_linked ON incidents (linked_incident_id, created_utc)",
    "incidents_correlation_recorded": "CREATE INDEX incidents_correlation_recorded ON incidents (correlation_key)",
}


@pytest.fixture(scope="module")
def check() -> Any:
    sys.path.insert(0, str(RUNNERS))
    try:
        yield importlib.import_module("incident_query_check")
    finally:
        sys.path.remove(str(RUNNERS))


def upgraded(check: Any, folder: Path, size: int, *, schema: int | None = None) -> Path:
    """A beta.1 store with ``size`` more incidents, opened and closed once by this build (or, with ``schema``, by the
    storage layer of the build whose newest schema that was)."""
    store = check.older_store(folder, size)
    with check.earlier_build(schema) if schema is not None else contextlib.nullcontext():
        Database.open(store, create=False).close()
    return store


def listings(check: Any, store: Path, reader: str) -> list[dict[str, Any]]:
    """The statements that list incidents among those ``reader`` issues on ``store``, each examined there."""
    if reader == "recording":
        return [item for item in check.examine(store, check.recording_statements()) if item["lists"]]
    read = check.readers(store)[reader]
    with check.issued() as statements:
        read()
    return [item for item in check.examine(store, statements) if item["lists"]]


def assert_read_from(check: Any, folder: Path, reader: str, index: str, statements: int = 1) -> None:
    """On an upgraded store, each statement ``reader`` lists incidents with names ``index``, sorts nothing, and takes
    no more steps on four times the history."""
    small, large = (listings(check, upgraded(check, folder / str(size), size), reader) for size in (SMALL, LARGE))
    assert len(small) == len(large) == statements, [item["sql"] for item in large]
    for few, many in zip(small, large):
        for item in (few, many):
            assert item["error"] is None
            assert not any(check.SORTS in row for row in item["plan"]), (item["sql"], item["plan"])
            assert any(index in row for row in item["plan"]), (item["sql"], item["plan"])
        assert many["steps"] <= check.STEPS_SLACK * few["steps"], (many["sql"], few["steps"], many["steps"])


# ---------------------------------------------------------------- the plans


def test_the_dashboard_poll_reads_the_newest_incidents_from_an_index_instead_of_sorting_the_history(
        check: Any, tmp_path: Path) -> None:
    assert_read_from(check, tmp_path, "dashboard", "incidents_created")


@pytest.mark.parametrize("reader", ["earlier_runs", "chat_alerts", "chat_alerts_hour"])
def test_the_earlier_runs_list_and_the_chat_read_the_same_order_from_the_same_index(
        check: Any, tmp_path: Path, reader: str) -> None:
    """An earlier run's store that a schema-5 build recorded; the chat's window from the history's start and its
    last hour (a range on the index, read from its newest end)."""
    assert_read_from(check, tmp_path, reader, "incidents_created")


@pytest.mark.parametrize("reader", ["incident_page", "incident_page_hub"])
def test_an_incident_page_finds_its_later_incidents_from_an_index_instead_of_reading_every_incident(
        check: Any, tmp_path: Path, reader: str) -> None:
    """An incident one later incident is linked to, and the one most are (beta.1 linked many to one)."""
    assert_read_from(check, tmp_path, reader, "incidents_linked")


def test_recording_an_observation_finds_the_latest_incident_of_its_rule_and_zone_without_sorting_them(
        check: Any, tmp_path: Path) -> None:
    """``IncidentService._correlated`` and ``_create`` look up the incident recorded last with the key, inside the
    write transaction of every observation: up to schema 4 they sorted every incident of the key."""
    assert_read_from(check, tmp_path, "recording", "incidents_correlation_recorded", statements=2)


# ---------------------------------------------------------------- the pages


def test_an_upgraded_store_lists_the_same_complete_pages_ties_at_the_page_boundary_included(
        check: Any, tmp_path: Path) -> None:
    older = check.older_store(tmp_path / "older", SMALL)
    stores = {"older": older, "before": check.copy_store(older, tmp_path / "before"),
              "after": check.copy_store(older, tmp_path / "after")}
    with check.earlier_build(4):
        Database.open(stores["before"], create=False).close()
    Database.open(stores["after"], create=False).close()
    stores["from_before"] = check.copy_store(stores["before"], tmp_path / "from-before")
    Database.open(stores["from_before"], create=False).close()

    # The history ties across the boundary of the pages compared: incidents recorded at the same instant as a page's
    # last one are left off it, one of them the incident recorded last.
    ties = {limit: check.cut_ties(older, limit) for limit in check.LIMITS}
    assert all(ties[limit]["page"] >= 1 for limit in (1, 4, 19, 20, 50)), ties
    assert ties[4]["later"] >= 1, ties
    wanted = check.expected(older)
    assert all(len(set(page)) == len(page) for pages in wanted.values() for page in pages.values())
    for variant, store in stores.items():
        assert check.listed(store) == wanted, variant
    whole = {variant: check.documents(stores[variant]) for variant in ("before", "after", "from_before")}
    assert whole["before"] == whole["after"] == whole["from_before"]
    assert [item["incident_id"] for item in whole["after"]["dashboard"]["incidents"]["recent"]] == \
        wanted[str(status_page.MAX_INCIDENTS)]["dashboard"]


# ---------------------------------------------------------------- the upgrade


def rows(store: Path) -> dict[str, list[tuple[Any, ...]]]:
    c = sqlite3.connect(store)
    try:
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {table: c.execute(f"SELECT rowid, * FROM {table} ORDER BY rowid").fetchall() for table in tables}
    finally:
        c.close()


def indexes(store: Path) -> dict[str, str]:
    c = sqlite3.connect(store)
    try:
        return dict(c.execute("SELECT name, sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"))
    finally:
        c.close()


def transactions(statements: list[str]) -> list[list[str]]:
    """The write transactions among ``statements``: each from BEGIN IMMEDIATE to its COMMIT, whitespace and a final
    semicolon folded."""
    found, current = [], None
    for sql in (" ".join(s.split()).rstrip(";") for s in statements):
        if sql == "BEGIN IMMEDIATE":
            current = [sql]
        elif current is not None:
            current.append(sql)
            if sql in ("COMMIT", "ROLLBACK"):
                found.append(current)
                current = None
    return found


def test_the_upgrade_from_schema_4_is_one_transaction_that_adds_the_indexes_and_changes_no_row(
        check: Any, tmp_path: Path) -> None:
    store = upgraded(check, tmp_path, SMALL, schema=4)  # as an earlier build of this branch left it
    before = rows(store)
    with check.issued() as statements:
        Database.open(store, create=False).close()
    assert transactions(statements) == [["BEGIN IMMEDIATE", *INDEXES.values(), "PRAGMA user_version = 5", "COMMIT"]]
    assert database.SCHEMA_VERSION == 5
    assert rows(store) == before
    c = status_page.connect_finished(store)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 5
    finally:
        c.close()
    fresh = tmp_path / "fresh" / "sentinel.db"
    Database.open(fresh).close()
    assert indexes(store) == indexes(fresh) and set(INDEXES) <= set(indexes(fresh))
    assert {name: indexes(fresh)[name] for name in INDEXES} == INDEXES


def test_a_beta1_store_is_upgraded_by_that_build_s_migration_and_then_the_same_index_transaction(
        check: Any, tmp_path: Path) -> None:
    store = check.older_store(tmp_path, SMALL)
    with check.issued() as statements:
        Database.open(store, create=False).close()
    found = transactions(statements)
    assert [t[-2] for t in found] == ["PRAGMA user_version = 4", "PRAGMA user_version = 5"]
    assert found[1] == ["BEGIN IMMEDIATE", *INDEXES.values(), "PRAGMA user_version = 5", "COMMIT"]
    again = tmp_path / "again"
    reference = upgraded(check, again, SMALL, schema=4)
    Database.open(reference, create=False).close()
    assert indexes(store) == indexes(reference)


# ---------------------------------------------------------------- the builds around it


def test_the_storage_layer_without_the_indexes_refuses_to_write_the_upgraded_store_and_its_pages_read_it_as_before(
        check: Any, tmp_path: Path) -> None:
    store = upgraded(check, tmp_path / "upgraded", SMALL)
    mine, pages = check.documents(store), check.listed(store)
    copy = check.copy_store(store, tmp_path / "copy")
    with check.earlier_build(4):
        with pytest.raises(DatabaseError, match=r"schema version 5 is newer than this build \(4\)"):
            Database.open(copy, create=False)
        assert check.documents(store) == mine and check.listed(store) == pages
    assert rows(copy) == rows(store)


def test_the_pages_never_migrate_and_read_a_store_no_schema_5_build_has_opened_as_it_is(
        check: Any, tmp_path: Path) -> None:
    """An earlier run's store, or one the runtime has not opened since the upgrade: read only, so it keeps its schema
    and has no index for the order; its pages are still the expected ones (the sort is still there)."""
    for schema, folder in ((None, "beta1"), (4, "schema4")):
        if schema is None:
            store = check.older_store(tmp_path / folder, SMALL)
        else:
            store = upgraded(check, tmp_path / folder, SMALL, schema=schema)
        had = indexes(store)
        assert check.listed(store) == check.expected(store)
        check.documents(store)
        assert indexes(store) == had and not set(INDEXES) & set(had)
        [listing] = listings(check, store, "dashboard")
        assert any(check.SORTS in row for row in listing["plan"])


# ---------------------------------------------------------------- the tool


def test_the_query_check_finds_nothing_to_refuse_on_two_small_histories(check: Any, tmp_path: Path) -> None:
    results = [check.check(size, tmp_path / str(size), rounds=1, reads=1, inserts=1) for size in (SMALL, LARGE)]
    assert check.failures(results) == []
    summary, plans = check.summary_markdown(results, []), check.plans_text(results)
    assert "Nothing refused." in summary and "incidents_created" in plans
    assert all(result["stores"]["after"]["schema"] == 5 for result in results)
    assert [m["to"] for m in results[0]["stores"]["after"]["migrations"]] == [4, 5]
    assert [m["to"] for m in results[0]["stores"]["from_before"]["migrations"]] == [5]
