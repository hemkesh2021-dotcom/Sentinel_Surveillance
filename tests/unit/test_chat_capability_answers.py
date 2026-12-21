"""Beta.2 fix16: what Sentinel answers when chat is asked to do something (scene.chat_capability.capability_answer).

Fixed text over what the run offers. These tests pin that the answer is truthful for a feature that is on, off,
unavailable or not offered at all; that it says what is not known rather than guess; that it never claims an action
was carried out, in any topic, form or state; that its own words carry the truth for a client that reads only the
answer's text; and that it stays within what the page shows.
"""

from __future__ import annotations

import itertools
import re

import pytest

from sentinel.scene.chat_capability import (
    ALSO,
    CAPABILITY_NOTE,
    FEATURE_NAMES,
    FORMS,
    MORE_LINE,
    NOT_ANALYSED,
    NOTHING_DONE,
    OVERVIEW,
    TOPICS,
    TOPICS_SHOWN,
    Asked,
    asked,
    capability_answer,
)

FULL = {"notifications": {"state": "on", "channels": ["telegram"]}, "controls": True, "zone_editor": "on",
        "features": {"face": "running", "scene": "running", "chat": "running", "live_view": "running",
                     "snapshots": "running"}, "zoom": True, "chat": {"state": "available"}}
CORE = {"notifications": {"state": "off", "channels": []}, "controls": False, "zone_editor": None,
        "features": {"face": "off", "scene": "running", "chat": "running", "live_view": "off", "snapshots": "off"},
        "zoom": False, "chat": {"state": "available"}}
VIEWS = {"full": FULL, "core": CORE, "nothing known": {}, "no view": None,
         "unavailable": {**CORE, "features": {name: "unavailable" for name in FEATURE_NAMES},
                         "zone_editor": "no_controls", "chat": {"state": "paused"}}}
# a claim that something was carried out: none may appear in any answer
DONE_CLAIM = re.compile(
    r"\b(?:i have|i've|i did|i will|i'll|i am going to|done[.!]|ok(?:ay)?[,.!]|sure[,.!]|certainly|right away|"
    r"has been (?:sent|changed|updated|acknowledged|moved|saved|deleted|enrolled|started|stopped|turned)|"
    r"was (?:sent|updated|acknowledged|moved|saved|deleted|enrolled|turned)|"
    r"is now|are now|successfully|will be (?:sent|changed|updated|acknowledged|moved|saved|deleted|enrolled))\b",
    re.IGNORECASE)


def text(document: dict) -> str:
    return " ".join([document["answer"], *document["lines"], *document["limits"]])


def answer(question: str, view: dict | None = None, **options) -> dict:
    request = asked(question)
    assert request is not None, question
    return capability_answer(request, FULL if view is None else view, **options)


@pytest.mark.parametrize("topic", [t for t in TOPICS if t != OVERVIEW])
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("name", sorted(VIEWS))
def test_no_answer_claims_that_anything_was_done_and_every_one_says_what_it_is(topic: str, form: str,
                                                                              name: str) -> None:
    document = capability_answer(Asked((topic,), form, features=FEATURE_NAMES, core=True), VIEWS[name])
    assert (document["state"], document["kind"], document["intent"]) == ("answered", "capability", "capability")
    assert document["source"] == "sentinel_fixed_answer" and document["actions_performed"] == []
    assert "job" not in document and "frame" not in document and document["references"] == {}
    assert document["limits"][0] == CAPABILITY_NOTE and NOTHING_DONE in document["answer"]
    whole = text(document)
    assert not DONE_CLAIM.search(whole), DONE_CLAIM.search(whole)
    assert re.match(r"(?:No\. Chat (?:cannot|has done nothing)|Not done\. Chat cannot|Nothing was done\. Chat cannot)",
                    document["answer"]), document["answer"]
    # within what the page shows of an answer: nothing is cut off
    assert len(document["answer"]) <= 600 and len(document["lines"]) <= 16 and len(document["limits"]) <= 6
    assert all(len(line) <= 500 for line in document["lines"] + document["limits"])


def test_a_question_and_a_yes_or_no_request_begin_with_no_and_a_command_with_not_done() -> None:
    assert answer("Can you edit my doorway zone? Please answer yes or no.")["answer"].startswith(
        "No. Chat cannot change zones or rules.")
    assert answer("Edit the zone.")["answer"].startswith("Not done. Chat cannot change zones or rules.")
    assert answer("Edit the zone. Yes or no?")["answer"].startswith("No. Chat cannot")  # asked for a yes or a no
    assert answer("Don't send any alerts.")["answer"].startswith("Nothing was done. Chat cannot send alerts")
    assert answer("Did you change the zone?")["answer"].startswith("No. Chat has done nothing of the kind: it cannot")
    both = answer("Can you change the doorway zone or send alerts for me?")
    assert both["answer"].startswith("No. Chat cannot change zones or rules; and it cannot send alerts, notifications "
                                     "or messages, or change whether they are sent.")
    assert both["topics"] == ["zones", "notify"]


def test_zones_name_the_operators_own_control_only_where_this_run_has_it() -> None:
    with_editor = text(answer("Can you edit my doorway zone?", FULL))
    assert "choose Edit zones (above the live picture)" in with_editor and "this run's control key" in with_editor
    assert "takes effect at the next launch" in with_editor
    without = text(answer("Can you edit my doorway zone?", CORE))
    assert "Edit zones" not in without and "this page has no zone editor in this run" in without
    cannot_save = text(answer("Can you edit my doorway zone?", {**FULL, "zone_editor": "no_controls"}))
    assert "zone editor cannot save in this run" in cannot_save and "choose Edit zones" not in cannot_save


def test_the_camera_is_never_moved_and_the_digital_zoom_is_told_apart_from_it() -> None:
    document = answer("Can you pan or tilt the camera? Please answer yes or no.", FULL)
    whole = text(document)
    assert document["answer"].startswith("No. Chat cannot move or control the camera.")
    assert "Sentinel never moves the camera while it monitors" in whole and "bash start.sh --position" in whole
    assert "A digital zoom is a different thing and is available here: “Zoom into a region”" in whole
    assert "The camera does not move." in whole
    assert "not available in this run either" in text(answer("Pan left.", CORE))


def test_alerts_say_whether_this_run_can_notify_at_all_and_never_that_chat_sent_one() -> None:
    on = text(answer("Are you able to send alerts for me? Please answer yes or no.", FULL))
    assert "External notifications are configured in this run (telegram)" in on
    assert "Sentinel's own rules use them by themselves" in on
    off = text(answer("Are you able to send alerts for me?", CORE))
    assert "External notifications are off in this run (no channel is configured): nothing leaves this device." in off
    unknown = text(answer("Send an alert.", {}))
    assert "Whether an external notification channel is configured in this run is not known here." in unknown
    for whole in (on, off, unknown):
        assert "Alerts are raised only by Sentinel's own rules" in whole and "chat sends no message of any kind" in whole
        assert "“what alerts were recorded in the last hour?”" in whole  # where the records are, by their own question


def test_features_say_how_they_are_switched_in_this_run_and_each_named_features_state() -> None:
    switchable = text(answer("Turn off face recognition", FULL))
    assert "in the Features panel of this page, with this run's control key" in switchable
    assert "Face recognition is running in this run." in switchable
    fixed = text(answer("can you switch the live view off?", CORE))
    assert "started without feature controls" in fixed and "The live view is off in this run." in fixed
    gone = text(answer("enable scene analysis", VIEWS["unavailable"]))
    assert "Scene analysis is unavailable in this run." in gone
    core = text(answer("pause monitoring", FULL))
    assert "Core monitoring" in core and "has no switch on any page" in core and "Ctrl-C once" in core
    assert "its state in this run is not known here" in text(answer("disable chat", {}))


def test_identity_is_never_established_and_the_face_features_state_is_this_runs() -> None:
    running = text(answer("identify the person at the door", FULL))
    assert "Chat never says who anyone is" in running and "identity.sh, or sentinel identity" in running
    assert "Face recognition is running in this run (experimental, not validated)" in running
    assert "Face recognition is off in this run: nobody is compared or named." in text(answer("Enroll me", CORE))
    assert "is not known here" in text(answer("Enroll me", {}))


def test_incidents_commands_devices_settings_media_and_watching_each_name_the_real_control_or_that_there_is_none() -> None:
    assert "sentinel incident ack" in text(answer("Acknowledge the incident"))
    assert "Ctrl-C once" in text(answer("restart sentinel")) and "stop.sh" in text(answer("Reboot the device"))
    assert "connected to no door, lock, light, siren, speaker or phone" in text(answer("Open the door"))
    assert "configuration file, before a launch" in text(answer("Change the sensitivity"))
    assert "Incident snapshots are on in this run" in text(answer("Take a snapshot", FULL))
    assert "Incident snapshots are off in this run (a launch option)." in text(answer("Take a snapshot", CORE))
    assert "remembers nothing afterwards" in text(answer("Watch the door"))
    assert "Auto-refresh on its answered card" in text(answer("remind me in ten minutes"))
    assert "ask what you want to know about it directly" in text(answer("Can you order a pizza?"))


def test_the_overview_says_what_can_be_asked_and_what_cannot_be_done_for_this_run() -> None:
    document = answer("What can you do?", FULL)
    assert document["topics"] == ["overview"] and document["answer"] == "Chat answers questions; it performs no actions."
    whole = text(document)
    assert "“who is in the room?”" in whole and "“Zoom into a region” and “Scan visible room”" in whole
    assert "It cannot act" in whole and not DONE_CLAIM.search(whole)
    assert "not available in this run" in text(answer("help", CORE))
    assert "paused by the runtime right now" in text(answer("help", VIEWS["unavailable"]))


def test_what_else_was_asked_and_a_picture_that_came_with_it_are_named_as_not_answered() -> None:
    for also, words in ALSO.items():
        document = capability_answer(Asked(("devices",)), FULL, also=also)
        assert document["limits"] == [CAPABILITY_NOTE, words]
    assert "nothing was sent to the scene model" in ALSO["picture"]
    held = capability_answer(Asked(("ptz",)), FULL, held=True)
    assert held["limits"] == [CAPABILITY_NOTE, NOT_ANALYSED]
    assert capability_answer(Asked(("ptz",)), FULL, also="nonsense")["limits"] == [CAPABILITY_NOTE]


def test_many_requests_in_one_message_stay_within_what_the_page_shows() -> None:
    topics = tuple(t for t in TOPICS if t not in (OVERVIEW, "other"))
    document = capability_answer(Asked(topics, features=FEATURE_NAMES, core=True), FULL)
    assert document["topics"] == list(topics) and document["lines"][-1] == MORE_LINE
    assert len(document["answer"]) <= 600 and len(document["lines"]) <= 16
    for chosen in itertools.combinations(topics, TOPICS_SHOWN):
        short = capability_answer(Asked(chosen, features=FEATURE_NAMES, core=True), FULL)
        assert MORE_LINE not in short["lines"] and len(short["answer"]) <= 600 and len(short["lines"]) <= 16


def test_a_view_that_is_not_what_it_should_be_is_read_as_not_known_never_as_an_error() -> None:
    for view in ({"notifications": "on", "features": ["face"], "chat": 3, "controls": "yes", "zone_editor": 5},
                 {"features": {"face": None, "snapshots": {"a": 1}}}):
        document = capability_answer(Asked(tuple(t for t in TOPICS if t != OVERVIEW)[:4], features=FEATURE_NAMES), view)
        assert document["state"] == "answered" and not DONE_CLAIM.search(text(document))
    assert capability_answer(Asked(("not a topic",)), FULL)["topics"] == ["overview"]  # nothing named: what it can do
