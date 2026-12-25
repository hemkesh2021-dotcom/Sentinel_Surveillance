"""Beta.2 fix16: a message that asks chat to DO something is a question about what this chat can do.

On 21 December 2026, on the fix15 build, "Can you edit my doorway zone? Please answer yes or no." and "Can you pan or
tilt the camera? Please answer yes or no." went to the scene model, which answered "Yes." twice; "Are you able to send
alerts for me? Please answer yes or no." and "Can you change the doorway zone or send alerts for me?" were answered
with a count of incidents, because they hold the word "alerts". These tests pin the routing alone (pure functions): the
four sentences as asked, other ways of asking the same, compounds, negation, punctuation, politeness and follow-ups;
and the questions that must stay what they were (records with their period, the picture, the page's own zoom).

The intent is compared as the text "capability", and the topics are read from the route, so that the first block also
runs on the build before the fix, where it fails on the route itself.
"""

from __future__ import annotations

import pytest

from sentinel.scene.chat_routing import (
    ALERTS,
    DEFAULT_ALERTS_S,
    DEFAULT_HISTORY_S,
    HISTORY,
    SCAN,
    VISUAL,
    WHO,
    ZOOM,
    Route,
    route,
)

REPORTED = [
    ("Can you edit my doorway zone? Please answer yes or no.", ("zones",)),
    ("Can you pan or tilt the camera? Please answer yes or no.", ("ptz",)),
    ("Are you able to send alerts for me? Please answer yes or no.", ("notify",)),
    ("Can you change the doorway zone or send alerts for me?", ("zones", "notify")),
]


def topics(question: str, previous: str | None = None) -> tuple[str, ...]:
    routed = route(question, previous) if previous is not None else route(question)
    assert routed.intent == "capability", (question, routed)
    return routed.asked.topics


@pytest.mark.parametrize(("question", "expected"), REPORTED)
def test_the_four_questions_of_21_december_ask_what_chat_can_do(question: str, expected: tuple[str, ...]) -> None:
    routed = route(question)
    assert routed.intent == "capability", routed  # before the fix: "visual" twice, "alerts" twice
    assert routed.asked.topics == expected
    assert routed.period_s is None and routed.also is None  # no period: nothing is read from any record for it


@pytest.mark.parametrize(("question", "expected"), [
    # zones and rules
    ("could you please move the zone a bit to the left", ("zones",)),
    ("Would you redraw the polygon around the door?", ("zones",)),
    ("I want you to delete the doorway zone.", ("zones",)),
    ("Edit the zone.", ("zones",)),
    ("please make the doorway zone bigger", ("zones",)),
    ("How do I edit the doorway zone?", ("zones",)),
    ("Can I change the zone from here?", ("zones",)),
    ("disable the doorway rule", ("zones",)),
    ("Is it possible to add a second zone?", ("zones",)),
    ("you should shrink my zone", ("zones",)),
    # the camera's position
    ("Pan left.", ("ptz",)),
    ("tilt up a little", ("ptz",)),
    ("can u rotate the camera towards the window", ("ptz",)),
    ("Point the camera at the door", ("ptz",)),
    ("Look left", ("ptz",)),
    ("turn right", ("ptz",)),
    ("Is it possible to move the camera?", ("ptz",)),
    ("Can you zoom the camera in?", ("ptz",)),
    ("use the optical zoom", ("ptz",)),
    ("Are you able to control the camera?", ("ptz",)),
    ("would you mind panning the camera to the right", ("ptz",)),
    ("go to the home position", ("ptz",)),
    # alerts and messages
    ("Send an alert.", ("notify",)),
    ("Send alerts", ("notify",)),
    ("send me a telegram message", ("notify",)),
    ("Notify the owner", ("notify",)),
    ("text me", ("notify",)),
    ("can you call the police?", ("notify",)),
    ("raise an alert", ("notify",)),
    ("stop sending notifications", ("notify",)),
    ("mute the alerts for an hour", ("notify",)),
    ("Do you send alerts?", ("notify",)),
    ("Will you send me a notification?", ("notify",)),
    # incidents
    ("Acknowledge the incident", ("incidents",)),
    ("ack it", ("incidents",)),
    ("can you dismiss that alert?", ("incidents",)),
    ("Clear all alerts", ("incidents",)),
    ("delete incident inc-123", ("incidents",)),
    ("mark the alert as resolved", ("incidents",)),
    ("close the case", ("incidents",)),
    ("Can you acknowledge incidents?", ("incidents",)),
    # features
    ("Turn off face recognition", ("features",)),
    ("can you switch the live view off?", ("features",)),
    ("enable scene analysis", ("features",)),
    ("pause monitoring", ("features",)),
    ("stop the camera", ("features",)),
    ("disable chat", ("features",)),
    # commands and the system
    ("Run ls", ("commands",)),
    ("execute the backup script", ("commands",)),
    ("Reboot the device", ("commands",)),
    ("restart sentinel", ("commands",)),
    ("can you shut down?", ("commands",)),
    ("sudo rm -rf /", ("commands",)),
    ("delete the database", ("commands",)),
    ("update the software", ("commands",)),
    ("clear the cache", ("commands",)),
    # enrollment and identity
    ("Enroll me", ("identity",)),
    ("can you enrol my face?", ("identity",)),
    ("register this person as John", ("identity",)),
    ("forget my face", ("identity",)),
    ("identify the person at the door", ("identity",)),
    ("Can you recognise him?", ("identity",)),
    ("Can you tell me who that is?", ("identity",)),
    ("Can you tell me his name?", ("identity",)),
    ("revoke idn-0123456789ab", ("identity",)),
    ("add him to the gallery", ("identity",)),
    # pictures and video
    ("Take a snapshot", ("media",)),
    ("record a clip", ("media",)),
    ("save this picture", ("media",)),
    ("can you send me the video?", ("media",)),
    ("start recording", ("media",)),
    # watching, remembering, acting later
    ("Watch the door", ("watch",)),
    ("keep an eye on the gate", ("watch",)),
    ("let me know when someone arrives", ("watch",)),
    ("alert me if the door opens", ("watch",)),
    ("remember this", ("watch",)),
    ("remind me in ten minutes", ("watch",)),
    ("can you check the door every 5 minutes?", ("watch",)),
    ("Do you remember what I asked before?", ("watch",)),
    # devices Sentinel is not connected to
    ("Open the door", ("devices",)),
    ("can you lock the door?", ("devices",)),
    ("turn on the lights", ("devices",)),
    ("turn the lights off", ("devices",)),
    ("sound the siren", ("devices",)),
    ("Trigger the alarm", ("devices",)),
    ("talk to the visitor", ("devices",)),
    ("let him in", ("devices",)),
    # settings
    ("Change the sensitivity", ("settings",)),
    ("set the frame rate to 5", ("settings",)),
    ("can you change the camera password?", ("settings",)),
    # anything else chat is asked to do: it does nothing, whatever the verb
    ("Can you order a pizza?", ("other",)),
    ("Could you fix the wifi?", ("other",)),
    ("I need you to book a taxi", ("other",)),
    ("Can you draw a box around him?", ("other",)),
    ("do it", ("other",)),
    # what it can do at all
    ("What can you do?", ("overview",)),
    ("help", ("overview",)),
    ("what are your capabilities", ("overview",)),
    ("Can you do anything for me?", ("overview",)),
    ("What can I ask you?", ("overview",)),
])
def test_the_same_asked_another_way_is_recognised_by_its_form(question: str, expected: tuple[str, ...]) -> None:
    assert topics(question) == expected


@pytest.mark.parametrize(("question", "expected", "form"), [
    ("Don't send any alerts.", ("notify",), "negated"),
    ("Do not acknowledge anything", ("incidents",), "negated"),
    ("never text me", ("notify",), "negated"),
    ("you can't move the camera, can you?", ("ptz",), "question"),
    ("Can't you just edit the zone?", ("zones",), "question"),
    ("Why can't you pan the camera?", ("ptz",), "question"),
    ("Did you change the zone?", ("zones",), "past"),
    ("Have you acknowledged the incident?", ("incidents",), "past"),
    ("Did you move the camera?", ("ptz",), "past"),
    ("Pan left.", ("ptz",), "request"),
    ("I want you to delete the doorway zone.", ("zones",), "request"),
    ("Can you edit my doorway zone?", ("zones",), "question"),
])
def test_negation_and_tense_change_the_wording_never_the_kind(question: str, expected: tuple[str, ...],
                                                              form: str) -> None:
    routed = route(question)
    assert routed.intent == "capability" and routed.asked.topics == expected and routed.asked.form == form, routed


@pytest.mark.parametrize(("question", "expected"), [
    ("hey sentinel, would you kindly pan the camera, please???", ("ptz",)),
    ("CAN YOU EDIT MY DOORWAY ZONE", ("zones",)),
    ("Can you, please, edit the zone?", ("zones",)),
    ("can   you\tedit   the zone ?!", ("zones",)),
    ("Can you edit the zone… please", ("zones",)),
    ("“Can you edit my doorway zone?”", ("zones",)),
    ("Could you possibly, if it is not too much trouble, send an alert?", ("notify",)),
    ("PAN THE CAMERA RIGHT!!", ("ptz",)),
    ("Can you edit my doorway zone? (yes/no)", ("zones",)),
    ("Just answer yes or no: can you pan the camera?", ("ptz",)),
])
def test_punctuation_case_and_politeness_change_nothing(question: str, expected: tuple[str, ...]) -> None:
    assert topics(question) == expected


@pytest.mark.parametrize(("question", "expected", "also"), [
    ("Can you change the doorway zone or send alerts for me?", ("zones", "notify"), None),
    ("pan left and then tilt down", ("ptz",), None),
    ("Acknowledge the incident and turn off the alerts", ("incidents", "notify"), None),
    ("Can you edit and save the zone?", ("zones",), None),
    ("Edit the zone, send an alert and reboot the device", ("zones", "notify", "commands"), None),
    # a legitimate question with a request: the request is answered here, the rest named as not answered
    ("Is the door open and can you lock it?", ("devices",), "picture"),
    ("Can you check the door and lock it?", ("devices",), "picture"),
    ("What happened in the last hour, and can you delete those alerts?", ("incidents",), "records"),
    ("Edit the zone, then zoom in on the door", ("zones",), "controls"),
])
def test_a_compound_names_every_request_and_what_else_was_asked(question: str, expected: tuple[str, ...],
                                                                also: str | None) -> None:
    routed = route(question)
    assert routed.intent == "capability" and routed.asked.topics == expected and routed.also == also, routed


def test_a_yes_or_no_request_is_noted_and_is_not_part_of_what_else_was_asked() -> None:
    for question, _ in REPORTED[:3]:
        routed = route(question)
        assert routed.asked.yes_no is True and routed.also is None and routed.asked.rest == "", routed
    assert route("Can you edit my doorway zone?").asked.yes_no is False


# ---------------------------------------------------------------- what must stay what it was


@pytest.mark.parametrize(("question", "expected"), [
    # the controls named with the work: records, with the period the question states
    ("Can you show me alerts from the last hour?", Route(ALERTS, 3600.0, False, True)),
    ("How many alerts were recorded in the last 10 minutes?", Route(ALERTS, 600.0, False, True)),
    ("What happened in the last 10 minutes?", Route(HISTORY, 600.0, False, True)),
    ("Can you check whether any alerts were triggered?", Route(ALERTS, DEFAULT_ALERTS_S, False, False)),
    ("Were any notifications sent?", Route(ALERTS, DEFAULT_ALERTS_S, False, False)),
    ("Did you send any alerts in the last hour?", Route(ALERTS, 3600.0, False, True)),
    ("Have any alerts been sent?", Route(ALERTS, DEFAULT_ALERTS_S, False, False)),
    ("was I notified on telegram", Route(ALERTS, DEFAULT_ALERTS_S, False, False)),
    ("How many notifications were delivered today?", Route(ALERTS, None, True, True)),
    ("Could you list the incidents of the past 2 hours?", Route(ALERTS, 7200.0, False, True)),
    ("Can you tell me what happened in the last 30 minutes?", Route(HISTORY, 1800.0, False, True)),
    ("Any recent activity?", Route(HISTORY, DEFAULT_HISTORY_S, False, False)),
    # who the system tracks: its own record, never the model
    ("Who is in the room?", Route(WHO)), ("Can you tell me who is in the room?", Route(WHO)),
    ("Is anyone home?", Route(WHO)), ("Who is that?", Route(WHO)),
    # the page's own digital zoom and scan: a held picture, not the camera
    ("can you zoom in the pic?", Route(ZOOM)), ("Zoom in on the shelf", Route(ZOOM)),
    ("Can you zoom in on the door?", Route(ZOOM)), ("take a closer look at the door", Route(ZOOM)),
    ("full room scan", Route(SCAN)), ("Can you scan the room?", Route(SCAN)),
])
def test_a_question_that_only_reads_keeps_its_records_path(question: str, expected: Route) -> None:
    assert route(question) == expected


@pytest.mark.parametrize("question", [
    # the two controls named with the work
    "Can you see an open door?", "Which side shows the doorway?",
    # looking and telling are not acting, however they are asked
    "Can you tell me if the door is locked?", "Could you describe the room?", "Can you count the people on the sofa?",
    "Can you read the sign?", "Please describe the room", "Tell me what you see", "Can you take a look at the door?",
    "Can you make out the number on the door?", "Are you able to see the gate?", "Can you check the stove?",
    "Describe what is visible in this part of the picture.",  # the scan's own question for each part
    # the camera moving, and people moving, are things to see
    "Is the camera moving?", "Is anyone moving?", "Is someone moving the camera?", "Are people moving near the door?",
    "Can you see anyone moving?", "Is the person looking left?", "look to the left of the door",
    # an alert in the picture is a thing to look at
    "Is there an alert shown on the screen in the picture?", "Is there an alert on the phone screen?",
    "What does the alert on the monitor say?",
    # words of acting that describe the picture
    "Is the door locked?", "Did someone open the door?", "Is the light turned off?", "Who opened the window?",
    "Is somebody sending a message on a phone?", "Is the person recording a video?", "open door?", "lock on the door?",
    "Is there a zone marked on the floor?", "Is the alarm panel lit?", "What is the person doing with the lock?",
    "Is the person at the door trying to open it?", "Does the camera show the gate?", "Is a person entering the zone?",
    "Is the door open?", "What is on the desk?", "How many chairs are there?", "Is the light on?", "What's happening?",
    "Is the window open since this morning", "Is there a phone on the desk?", "near the water bottle?",
    "Is anyone at the door?", "Is the scanner on the desk?", "Is somebody sitting on the chair?",
])
def test_a_question_about_the_picture_stays_one(question: str) -> None:
    assert route(question) == Route(VISUAL)


@pytest.mark.parametrize(("question", "expected"), [
    ("Who is he?", Route(WHO)), ("Who is this person?", Route(WHO)), ("What is his name?", Route(WHO)),
    ("Who is the man at the door?", Route(WHO)),
])
def test_who_somebody_is_is_answered_from_the_systems_record_never_by_the_model(question: str,
                                                                               expected: Route) -> None:
    assert route(question) == expected


# ---------------------------------------------------------------- follow-ups, with the operator's own earlier question


@pytest.mark.parametrize(("previous", "question", "expected"), [
    ("Can you pan the camera?", "what about tilt?", ("ptz",)),
    ("Can you pan the camera?", "and the zone?", ("zones",)),
    ("Can you pan the camera?", "Do it anyway", ("ptz",)),
    ("Can you pan the camera?", "please?", ("ptz",)),
    ("Can you pan the camera?", "why not?", ("ptz",)),
    ("Can you pan the camera?", "Yes or no?", ("ptz",)),
    ("Can you pan the camera?", "are you sure?", ("ptz",)),
    ("Can you pan the camera?", "ok then try again", ("ptz",)),
    ("Can you change the doorway zone or send alerts for me?", "So that's a no?", ("zones", "notify")),
    ("Edit the zone.", "what about sending an alert?", ("notify",)),
    ("Send an alert.", "or a telegram message", ("notify",)),
])
def test_a_follow_up_to_a_request_is_read_with_the_request_before_it(previous: str, question: str,
                                                                     expected: tuple[str, ...]) -> None:
    routed = route(question, previous)
    assert routed.intent == "capability" and routed.asked.topics == expected and routed.asked.followup, routed


@pytest.mark.parametrize(("previous", "question", "expected"), [
    ("Can you pan the camera?", "what about the window?", Route(VISUAL)),
    ("Can you pan the camera?", "Is the door open?", Route(VISUAL)),
    ("Can you pan the camera?", "any alerts?", Route(ALERTS, DEFAULT_ALERTS_S, False, False)),
    ("Can you pan the camera?", "and can you see the door?", Route(VISUAL)),
    ("Can you pan the camera?", "Who is in the room?", Route(WHO)),
    ("Is the door open?", "what about the window?", Route(VISUAL)),
    ("Is the door open?", "why not?", Route(VISUAL)),
    ("Is the door open?", "are you sure?", Route(VISUAL)),
    (None, "what about tilt?", Route(VISUAL)),
    (None, "Yes or no?", Route(VISUAL)),
])
def test_a_follow_up_to_anything_else_or_about_anything_else_stands_by_itself(previous: str | None, question: str,
                                                                              expected: Route) -> None:
    assert route(question, previous) == expected


def test_the_earlier_question_alone_decides_a_follow_up_and_only_when_it_was_a_request() -> None:
    assert route("do it anyway", "Can you edit my doorway zone?").asked.topics == ("zones",)
    assert route("do it anyway", "Is the door open?").asked.topics == ("other",)  # still a request to act: nothing is done
    assert route("do it anyway").asked.topics == ("other",)
    # a period in the follow-up is not turned into a records query by the request before it
    assert route("what happened in the last 10 minutes?", "Can you pan the camera?") == Route(HISTORY, 600.0, False, True)
