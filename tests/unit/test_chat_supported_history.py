"""Beta.2 fix16, fix19: a run of setup A whose chat a qualification record admitted is a monitoring run; a run of
setup B (with face recognition) stays a validation run also when its chat is admitted; nothing else changed.

The launcher writes ``history=monitoring`` for such a launch (core monitoring with visual chat, started without the
validation flag), with how chat ran and by which record. Shown here with launch records as this revision's launcher
writes them, synthetic databases written by the product's own incident service, and the durable queue's own files:

- after a restart, a core monitoring launch and a further supported launch list that run's cases under Earlier runs
  and open them, named by their own run; a validation dashboard does not;
- the chat qualification run and every earlier chat launch stay validation runs: listed only by validation runs,
  whatever build reads them (an earlier revision's chat launch has no ``history`` line and stays what it was);
- what such a run left waiting in its queue is recorded once, into ITS database, by the next monitoring launch: no
  alert is attempted or sent for it by that launch, a second start records nothing again, and a validation run's
  queue is not touched by it.

Beta.2 fix19, setup B: a launch with face recognition and an approved chat writes ``history=validation`` (face
recognition and identity retention are experimental), is listed only by validation runs, and its queue is never
recorded by a monitoring launch. A record that names face recognition among what was launched is read as a
validation run whatever its history line says: a wrong or edited line never moves a face run's cases, or the
names in them, into core monitoring's history.

Nothing real is read: disposable folders only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from beta_install_fixture import tree  # noqa: E402
from queue_runs import visit  # noqa: E402
from status_fixtures import incident_store  # noqa: E402
from test_history_kept_apart import (  # noqa: E402, F401 - installation is the fixture
    BEFORE_R7_CHAT,
    CHAT_BEFORE_R7,
    COMMON,
    FACE_VALIDATION,
    NOW_VALIDATION,
    THIS_RUN,
    get,
    installation,
    records,
    under,
)
from test_observation_queue_recovery import (  # noqa: E402
    LATER,
    NEW,
    A,
    V,
    count,
    earlier_of,
    fingerprint,
    launch,
    left_waiting,
    stored,
)

from sentinel.status_page import connect_finished, run_history, stated_history  # noqa: E402

RID = "chatqual-synthetic-0001"
# launch.txt as this revision's launcher writes it for visual chat, by how chat ran (start.sh, beta.2 fix16)
SUPPORTED_CHAT = ("history=monitoring\n" + COMMON + "features_configured=core,chat\nfeatures_launched=core,chat\n"
                  "guard_readiness_required=core_chat_supported\n"
                  "on_device_admission_evidence=chat_qualification_record\nchat_mode=supported\n"
                  f"chat_setup=sub_core_chat\nchat_qualification={RID}\nguard_swap_rule=strict\n")
RID_B = "chatqual-synthetic-0002"
# setup B as this revision's launcher writes it: chat by a record, face recognition experimental, a validation run
SUPPORTED_CHAT_B = ("history=validation\n" + COMMON + "features_configured=core,face,chat\n"
                    "features_launched=core,face,chat\nguard_readiness_required=face_chat_windows_supported\n"
                    "on_device_admission_evidence=chat_qualification_record\nchat_mode=supported\n"
                    f"chat_setup=main_face_chat\nchat_qualification={RID_B}\nguard_swap_rule=strict\n")
QUALIFICATION_RUN_B = ("history=validation\n" + COMMON + "features_configured=core,face,chat\n"
                       "features_launched=core,face,chat\nguard_readiness_required=face_chat_windows_qualification\n"
                       "on_device_admission_evidence=pending\nchat_mode=validation\nchat_setup=main_face_chat\n"
                       "chat_qualification_run=requested\nchat_qualification_run_s=1800\nguard_swap_rule=strict\n")
SUPPORTED_B, QUALIFYING_B = "obs-20261125T140000Z", "obs-20261125T150000Z"
QUALIFICATION_RUN = ("history=validation\n" + COMMON + "features_configured=core,chat\nfeatures_launched=core,chat\n"
                     "guard_readiness_required=core_chat\non_device_admission_evidence=pending\nchat_mode=validation\n"
                     "chat_qualification_run=requested\nchat_qualification_run_s=1800\nguard_swap_rule=strict\n")
VALIDATION_CHAT = ("history=validation\n" + COMMON + "features_configured=core,chat\nfeatures_launched=core,chat\n"
                   "guard_readiness_required=core_chat\non_device_admission_evidence=pending\nguard_swap_rule=strict\n")
SUPPORTED, QUALIFYING, VALIDATING = "obs-20261125T110000Z", "obs-20261125T120000Z", "obs-20261125T130000Z"


def listed_by(url: str) -> dict[str, str]:
    page = json.loads(get(f"{url}/status.json?page=1")[1])
    return {item["incident_id"]: item["run"] for item in page["earlier_runs"]["recent"]}


def test_each_chat_launch_is_read_as_the_history_its_own_record_states(tmp_path: Path) -> None:
    for run, text, history in ((SUPPORTED, SUPPORTED_CHAT, "monitoring"), (QUALIFYING, QUALIFICATION_RUN, "validation"),
                               (VALIDATING, VALIDATION_CHAT, "validation"), (CHAT_BEFORE_R7, BEFORE_R7_CHAT, "validation")):
        records(tmp_path, run, text)
        assert run_history(tmp_path / run) == history, run
    assert stated_history(tmp_path / SUPPORTED) == "monitoring"  # stated, so its waiting observations may be recorded
    assert stated_history(tmp_path / CHAT_BEFORE_R7) == "validation"  # an earlier revision's chat launch: as it was
    # what else the record says of chat never decides: the launcher's history line does
    (tmp_path / SUPPORTED / "launch.txt").write_text(SUPPORTED_CHAT.replace("history=monitoring", "history=validation"))
    assert run_history(tmp_path / SUPPORTED) == "validation"
    (tmp_path / VALIDATING / "launch.txt").write_text(VALIDATION_CHAT + f"chat_mode=supported\nchat_qualification={RID}\n")
    assert run_history(tmp_path / VALIDATING) == "validation"


def test_setup_b_is_a_validation_run_also_with_chat_approved_whatever_its_history_line_says(tmp_path: Path) -> None:
    for run, text in ((SUPPORTED_B, SUPPORTED_CHAT_B), (QUALIFYING_B, QUALIFICATION_RUN_B)):
        records(tmp_path, run, text)
        assert run_history(tmp_path / run) == "validation" and stated_history(tmp_path / run) == "validation", run
    # the defence: a record that names face recognition among what was launched is a validation run's, even when
    # its history line was written, or edited, to say monitoring
    for text in (SUPPORTED_CHAT_B, QUALIFICATION_RUN_B):
        (tmp_path / SUPPORTED_B / "launch.txt").write_text(text.replace("history=validation", "history=monitoring"))
        assert run_history(tmp_path / SUPPORTED_B) == "validation"
        assert stated_history(tmp_path / SUPPORTED_B) == "validation"  # so no monitoring launch records its queue
    # and setup A's own record is not caught by that: no face recognition was launched
    records(tmp_path, SUPPORTED, SUPPORTED_CHAT)
    assert run_history(tmp_path / SUPPORTED) == "monitoring"


def test_setup_b_s_cases_are_listed_only_by_validation_runs_after_a_restart(installation) -> None:
    root, cases = installation["root"], installation["cases"]
    cases[SUPPORTED_B] = incident_store(records(root, SUPPORTED_B, SUPPORTED_CHAT_B), count=2, snapshot=None)
    cases[SUPPORTED] = incident_store(records(root, SUPPORTED, SUPPORTED_CHAT), count=1, snapshot=None)
    kept = lambda: {path: entry for path, entry in tree(root).items()  # noqa: E731
                    if path.startswith((SUPPORTED_B, SUPPORTED))}
    before = kept()
    # a core monitoring launch, and a supported launch of setup A: neither lists or opens setup B's cases
    again = "obs-20261126T110000Z"
    incident_store(records(root, again, SUPPORTED_CHAT), count=1, snapshot=None)
    for current in (THIS_RUN, again):
        url = installation["serve"](under(root, current, "monitoring"))
        listed = listed_by(url)
        assert SUPPORTED_B not in listed.values() and SUPPORTED in listed.values(), current
        for incident in cases[SUPPORTED_B]:
            assert get(f"{url}/incidents/{incident}")[0] == 404, current
    # a further launch of setup B (a validation run) lists them, named by their own run; never setup A's
    current = "obs-20261126T130000Z"
    incident_store(records(root, current, SUPPORTED_CHAT_B), count=1, snapshot=None)
    url = installation["serve"](under(root, current, "validation"))
    listed = listed_by(url)
    for incident in cases[SUPPORTED_B]:
        assert listed.get(incident) == SUPPORTED_B
    for incident in cases[SUPPORTED]:
        assert incident not in listed and get(f"{url}/incidents/{incident}")[0] == 404
    assert kept() == before


def test_a_supported_chat_runs_cases_reopen_after_a_restart_and_validation_runs_stay_apart(installation) -> None:
    root, cases = installation["root"], installation["cases"]
    cases[SUPPORTED] = incident_store(records(root, SUPPORTED, SUPPORTED_CHAT), count=2)
    cases[QUALIFYING] = incident_store(records(root, QUALIFYING, QUALIFICATION_RUN), count=1, snapshot=None)
    cases[VALIDATING] = incident_store(records(root, VALIDATING, VALIDATION_CHAT), count=1, snapshot=None)
    kept = lambda: {path: entry for path, entry in tree(root).items()  # noqa: E731
                    if path.startswith((SUPPORTED, QUALIFYING, VALIDATING, CHAT_BEFORE_R7))}
    before = kept()
    # after a restart: a core monitoring launch (THIS_RUN), and a further supported launch; each a monitoring run
    again = "obs-20261126T110000Z"
    incident_store(records(root, again, SUPPORTED_CHAT), count=1, snapshot=None)
    for current in (THIS_RUN, again):
        url = installation["serve"](under(root, current, "monitoring"))
        listed = listed_by(url)
        for incident in cases[SUPPORTED]:
            assert listed.get(incident) == SUPPORTED, (current, incident)
        case = cases[SUPPORTED][0]
        code, html = get(f"{url}/incidents/{case}")
        assert code == 200 and f"<tr><th>run</th><td>{SUPPORTED} (an earlier run)</td></tr>" in html
        detail = json.loads(get(f"{url}/incidents/{case}.json")[1])
        assert detail["incident"]["incident_id"] == case and detail["run"] == {"name": SUPPORTED, "this_run": False}
        assert get(f"{url}/incidents/{case}/snapshot.jpg")[0] == 200  # with its evidence, as it was recorded there
        for run in (QUALIFYING, VALIDATING, CHAT_BEFORE_R7, FACE_VALIDATION):
            for incident in cases[run]:
                assert incident not in listed and get(f"{url}/incidents/{incident}")[0] == 404, (current, run)
    # a validation dashboard: the qualification run's and the validation launches' cases, never the supported run's
    current = "obs-20261126T120000Z"
    incident_store(records(root, current, NOW_VALIDATION), count=1, snapshot=None)
    url = installation["serve"](under(root, current, "validation"))
    listed = listed_by(url)
    assert {QUALIFYING, VALIDATING, CHAT_BEFORE_R7} <= set(listed.values())
    for incident in cases[SUPPORTED]:
        assert incident not in listed and get(f"{url}/incidents/{incident}")[0] == 404
    assert kept() == before  # listing and opening wrote nothing into any of those runs' records


def test_what_a_supported_chat_run_left_waiting_is_recorded_once_into_its_own_records_and_alerts_nothing(
        tmp_path: Path) -> None:
    """The supported run had a notification channel configured (so its own policy queues an alert row), stopped with
    two observations waiting. The next core monitoring launch has none."""
    waiting = left_waiting(tmp_path, A, [*visit(1, 40, "yardgate")], notifications={"channels": ["telegram"]})
    (tmp_path / A / "launch.txt").write_text(SUPPORTED_CHAT)  # as the launcher wrote it for that launch
    validation = left_waiting(tmp_path, V, [*visit(2, 60)], history="validation")
    (tmp_path / V / "launch.txt").write_text(QUALIFICATION_RUN)
    untouched = fingerprint(tmp_path / V)
    store = tmp_path / A / "db" / "sentinel.db"
    assert count(store, "outbox") == 1  # the run's own alert row for what it had recorded itself
    new = launch(tmp_path, NEW)
    assert [run["run"] for run in earlier_of(new)["runs"]] == [A] and earlier_of(new)["runs"][0]["replayed"] == 2
    assert stored(store)[-2:] == waiting
    connection = connect_finished(store)
    rows = connection.execute("SELECT status, attempts, message_kind FROM outbox ORDER BY outbox_id").fetchall()
    attempts = connection.execute("SELECT count(*) FROM delivery_attempts").fetchone()[0]
    connection.close()
    # recorded as that run would have: its alert row queued in ITS database, never attempted, never sent
    assert rows == [("pending", 0, "opened"), ("pending", 0, "opened")] and attempts == 0
    assert new.counts()["outbox"] == 0 and new.counts()["incidents"] == 0 and new.stored() == []
    assert fingerprint(tmp_path / V) == untouched  # the qualification run's queue: a validation run's, not read
    assert not set(validation) & set(stored(store))
    new.stop()
    again = launch(tmp_path, LATER)  # a second start: nothing is recorded or queued again
    assert earlier_of(again)["runs"] == [] and earlier_of(again)["replayed"] == 0
    assert count(store, "outbox") == 2 and count(store, "incident_evidence") == 4 and count(store, "delivery_attempts") == 0
    assert fingerprint(tmp_path / V) == untouched
    again.stop()
