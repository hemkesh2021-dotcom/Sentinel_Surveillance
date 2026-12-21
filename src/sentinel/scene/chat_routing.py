"""Which kind of question the operator asked (session 116, part 28): fixed patterns, no model.

A question about what was **recorded** (what happened lately, who is in the room, whether alerts were triggered) is
answered from the system's own records (``sentinel.chat_evidence``), never by the scene model, which sees one still
picture and remembers nothing. Everything else is a question about the picture and takes the existing path unchanged.

Conservative on purpose: a question is routed away from the picture only when it clearly asks for records. "Is the
door open?", "is anyone at the door?" or "what is on the desk?" stay questions about the picture. A wrong guess toward
the picture costs a model answer that says what it sees; a wrong guess toward records would answer a different
question than the one asked.

Beta.2 fix16: before any of that, a message that asks chat to DO something, or whether it can ("can you edit my
doorway zone?", "pan left", "are you able to send alerts for me?"), is a question about what this chat can do
(``CAPABILITY``; ``scene.chat_capability`` recognises it by its form): it is answered by Sentinel's own fixed text,
never by the scene model (which answered "Yes.") and never by a count of incidents (which the word "alerts" selected).
A question that only reads ("can you show me alerts from the last hour?", "can you see an open door?") is not one.

Pure functions over the cleaned question text; nothing here is an instruction to anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import chat_capability

VISUAL, HISTORY, WHO, ALERTS = "visual", "history", "who", "alerts"
# Asking to zoom or to scan names no place the system could ground: the reply points to the page's own controls, where
# the viewer selects the region; no coordinates are ever guessed (scene.roi)
ZOOM, SCAN = "zoom", "scan"
# Beta.2 fix16: asked to act, or whether it can: Sentinel's own fixed answer (scene.chat_capability); no model, no
# record and no frame
CAPABILITY = "capability"
INTENTS = (VISUAL, HISTORY, WHO, ALERTS, ZOOM, SCAN, CAPABILITY)
RECORDED = (HISTORY, WHO, ALERTS)
GUIDES = (ZOOM, SCAN)

DEFAULT_HISTORY_S = 600.0  # "what happened?" with no period: the last 10 minutes
DEFAULT_ALERTS_S = 86400.0  # "any alerts?" with no period: the last 24 hours
MAX_PERIOD_S = 7 * 86400.0  # a longer period is read as this; the answer states what was actually covered

_UNITS = {"second": 1.0, "sec": 1.0, "minute": 60.0, "min": 60.0, "hour": 3600.0, "hr": 3600.0, "day": 86400.0}
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15,
          "twenty": 20, "thirty": 30, "half an": 0.5, "half a": 0.5}
_PERIOD = re.compile(
    r"\b(?:last|past|previous|within|in the last|in the past|over the last|over the past)\s+"
    r"(?:(\d{1,4}|half an|half a|an|a|one|two|three|four|five|ten|fifteen|twenty|thirty)\s+)?"
    r"(second|sec|minute|min|hour|hr|day)s?\b")
_SINCE_START = re.compile(r"\bsince (?:the )?(?:start(?:up)?|boot|launch|it started|you started|this run started)\b|"
                          r"\bthis (?:run|session)\b")
_TODAY = re.compile(r"\b(?:today|tonight|so far)\b")
_PICTURE = re.compile(r"\b(?:picture|image|photo|frame|pic|snapshot|screenshot)\b")  # names the picture: about it
# Beta.2 fix16: an alert that is IN the picture (on a screen, a sign, a phone) is a thing to look at, not the alert
# history; a question that names a period, or what was recorded, sent or triggered, is still about the records
_SHOWN = re.compile(r"\b(?:on|in|at) (?:the|a|an|that|this|his|her|my|their) (?:[\w'-]+ )?(?:screen|display|monitor|tv|"
                    r"television|phone|laptop|tablet|sign|poster|label|banner|panel|picture|image|photo|frame)\b")
# "can you tell me who is in the room?" asks who is in the room
_ASKED_POLITELY = re.compile(r"^(?:(?:can|could|would|will) you (?:please |kindly |just )?)?(?:please |kindly |just )?"
                             r"(?:tell|show|say|give|let) (?:me|us)(?: know)? ")
_RECORD_WORDS = re.compile(r"\b(?:recorded|triggered|sent|delivered|notified|queued|raised|logged|history|"
                           r"(?:were|was|have|has) there|how many|any new)\b")

_ZOOM = re.compile(r"\bzoom(?:ed|ing)?\b|\benlarge\b|\bmagnif(?:y|ied)\b|\b(?:a )?closer look\b|\bclose[- ]up\b")
_SCAN = re.compile(r"\b(?:full|whole|entire|complete) (?:room |area )?scan\b|\broom scan\b|"
                   r"\bscan (?:of )?(?:the |this |my |visible |whole |entire |full )*(?:room|area|scene|place|view)\b|"
                   r"\bsweep (?:of )?the room\b")
_ALERTS = re.compile(r"\b(?:alerts?|incidents?|notifications?|notified|telegram)\b|"
                     r"\b(?:was|were|has|have|did|is|are)\b.*\btriggered\b|\bany(?:thing)? triggered\b")
_WHO = re.compile(
    r"^(?:who(?:'s| is| was|s| are)?\b.*\b(?:room|here|there|home|present|in view|on camera|around)\b|"
    r"who(?:'s| is)? (?:it|that|there)\b|"
    # beta.2 fix16: who somebody is, or their name, is never asked of the scene model: the system's own record of
    # tracked people answers (it names nobody but by the operator's own label)
    r"who(?:'s| is| are| was) (?:he|she|they|this(?: person| man| woman| guy)?|that (?:person|man|woman|guy)|"
    r"the (?:person|man|woman|guy|visitor|intruder|stranger))\b|"
    r"what(?:'s| is| are) (?:his|her|their|(?:the|this|that) (?:person|man|woman|guy|visitor|intruder|stranger)'s) "
    r"names?\b|"
    r"(?:is|are) (?:there )?(?:anyone|anybody|someone|somebody|any people|people) "
    r"(?:here|home|present|in the room|in view|on camera|around)\b|"
    r"how many (?:people|persons) (?:are |is )?(?:there |here |present |in the room|in view|on camera))")
# Beta.2 fix16 (three real trips through a doorway gave one case with four presences, of which the record can show
# at least two visits and leaves two undecided). How many people or visits there WERE, in the past or over a period,
# is asked of the records, which say what they hold and what they cannot tell. Before, such a question went to the
# scene model with one current frame, whose answer is a number about that frame. A question about the picture, or in
# the present tense with no period ("how many people are there?"), is read as before.
_COUNT_PEOPLE = re.compile(
    r"\bhow (?:many|often)\b[^?]*\b(?:people|persons?|visitors?|visits?|guests?|intruders?|strangers?|someone|"
    r"somebody|anyone|anybody|entries|entrances|trips?|presences)\b|"
    r"\b(?:number|count|total) of (?:people|persons|visitors|visits|guests|entries|entrances|trips|presences)\b")
# (the past only: "have", "left" and a verb's plain form are also said of the picture now, "how many people have a
# hat on?", "how many are on the left?", and "can be seen" is the present)
_PAST = re.compile(r"\b(?:came|come|gone|entered|visited|passed|walked|went|arrived|been|were|was|did|showed up|"
                   r"stopped by|dropped by|saw|counted|recorded|triggered)\b|(?<!be )\bseen\b")
# the past, or "has been happening"; "what is happening?" asks about the picture now
_HISTORY = re.compile(
    r"\bwhat(?:'s| has| have)? happened\b|\bwhat(?:'s| has| have| is) been happening\b|"
    r"\b(?:did|has) any ?thing happen(?:ed)?\b|\bany ?thing happen(?:ed)?\b|"
    r"\b(?:recent|any|latest) (?:activity|events?)\b|\b(?:summary|recap|timeline|log) of\b|"
    r"\bwhat (?:did|have) (?:you|we|the camera) (?:see|seen|record|recorded)\b")


@dataclass(frozen=True)
class Route:
    """``period_s``: the period the question named, or its intent's default; ``since_start``: it asked for everything
    since the runtime started; ``period_stated``: the question named the period itself."""

    intent: str
    period_s: float | None = None
    since_start: bool = False
    period_stated: bool = False
    # Beta.2 fix16, for CAPABILITY only: what chat was asked to do (scene.chat_capability.Asked), and what else the
    # message asked that this answer does not cover ("picture", "records" or "controls"; None: nothing else)
    asked: chat_capability.Asked | None = None
    also: str | None = None
    # Beta.2 fix16, for ALERTS only: the question asked how many people or visits there were. The answer then says
    # what the records hold of presences in zones and that no count of people or visits is recorded.
    counting: bool = False


def period(text: str) -> tuple[float | None, bool]:
    """(seconds, since the start) a question names; (None, False) when it names neither."""
    if _SINCE_START.search(text) or _TODAY.search(text):
        return None, True
    found = _PERIOD.search(text)
    if not found:
        return None, False
    count, unit = found.group(1), found.group(2)
    number = 1.0 if count is None else float(_WORDS[count]) if count in _WORDS else float(count)
    return min(MAX_PERIOD_S, max(1.0, number * _UNITS[unit])), False


def route(question: str, previous: str | None = None) -> Route:
    """The intent of one cleaned question. First whether it asks chat to act (beta.2 fix16; ``previous`` is the
    operator's own question before it, for a follow-up such as "do it anyway"). Then alerts (an alert question may
    also say "what happened"), then who, then history; anything else is about the picture."""
    text = " ".join(question.lower().replace("’", "'").split())
    request = chat_capability.asked(text, previous)
    if request is not None:
        also = None
        if request.rest:  # what the message asked besides: named in the answer as not covered, never sent on
            other = _route_reading(request.rest).intent
            also = "records" if other in RECORDED else "controls" if other in GUIDES else "picture"
        return Route(CAPABILITY, asked=request, also=also)
    return _route_reading(text)


def _route_reading(text: str) -> Route:
    """A question that asks chat to do nothing: about the records, or about the picture."""
    seconds, since_start = period(text)
    stated = seconds is not None or since_start
    counting = bool(_COUNT_PEOPLE.search(text)) and (stated or bool(_PAST.search(text)))
    if _ALERTS.search(text) and not (not stated and not _RECORD_WORDS.search(text)
                                     and (_SHOWN.search(text) or _PICTURE.search(text))):
        return Route(ALERTS, None if since_start else seconds or DEFAULT_ALERTS_S, since_start, stated,
                     counting=counting)
    if _SCAN.search(text):
        return Route(SCAN)
    if _ZOOM.search(text):
        return Route(ZOOM)
    if _PICTURE.search(text):
        return Route(VISUAL)
    if counting:  # beta.2 fix16: the records' own figures, never a number read off one frame
        return Route(ALERTS, None if since_start else seconds or DEFAULT_ALERTS_S, since_start, stated, counting=True)
    if _WHO.search(_ASKED_POLITELY.sub("", text, count=1)):
        return Route(WHO)
    if _HISTORY.search(text):
        return Route(HISTORY, None if since_start else seconds or DEFAULT_HISTORY_S, since_start, stated)
    return Route(VISUAL)


# ---------------------------------------------------------------- follow-ups to a question about the picture

SUBJECT_MAX = 80
_PLACES = ("near", "next to", "by", "beside", "on", "in", "inside", "under", "underneath", "behind", "above", "below",
           "left of", "right of", "to the left of", "to the right of", "around", "at", "in front of", "on top of",
           "close to")
# a state asked of the subject ("is the door open?"): not part of the subject
_STATES = ("open", "closed", "shut", "off", "empty", "full", "visible", "locked", "unlocked", "running", "lit", "dark",
           "clean", "dirty", "present", "standing", "sitting", "moving", "wet", "dry", "broken", "there", "here")
_PLACE = re.compile(r"^(?:and |or |what about |how about )?((?:" + "|".join(sorted(_PLACES, key=len, reverse=True))
                    + r") .{1,120}?)\??$")
_OTHER = re.compile(r"^(?:and|or|what about|how about)(?: is there| are there)? (?:an? |the |any |some )?(.{1,80}?)\??$")
_PRONOUN = re.compile(r"\b(it|they|them|that one|this one)\b")
# the earlier question's subject: "is there a phone on the desk?" -> "a phone"; the place after it is dropped
_SUBJECT = re.compile(
    r"^(?:is there|are there|do you see|can you see|is|are|where is|where are|where's)\s+"
    r"((?:an? |the |any |some |my |his |her |their )?[\w' -]{1,60}?)"
    r"(?:\s+(?:" + "|".join(sorted(_PLACES, key=len, reverse=True)) + r")\b.*|\s+(?:" + "|".join(_STATES) + r")\b.*)?\??$")
_EXISTENCE = re.compile(r"^(is there|are there|do you see|can you see)\b")


def subject_of(question: str) -> str | None:
    """The thing an earlier question about the picture asked about, by fixed patterns; None when none can be read."""
    text = " ".join(question.lower().replace("’", "'").split())
    found = _SUBJECT.match(text)
    if not found:
        return None
    subject = found.group(1).strip()
    return subject[:SUBJECT_MAX] if subject and subject not in ("it", "there", "anyone", "anybody") else None


def resolve_followup(question: str, earlier: str | None) -> tuple[str | None, str | None]:
    """(how to read a follow-up, the active subject), from the question before it about the picture; (None, subject)
    when the question stands by itself. Deterministic and conservative:

    - a place alone ("near the water bottle?") continues the earlier question at that place:
      "Is there a phone on the desk?" then "near the water bottle?" reads "Is there a phone near the water bottle?";
    - "what about X?" / "and X?" asks the earlier question about X instead (said in those words, never rebuilt
      into a sentence of its own);
    - a pronoun ("is it on the table?") is read with the earlier subject named.

    The earlier *answer* is never used here: only the operator's own earlier question decides how the next is read."""
    if not earlier:
        return None, None
    subject = subject_of(earlier)
    text = " ".join(question.lower().replace("’", "'").split())
    if subject is None:
        return None, None
    lead = _EXISTENCE.match(" ".join(earlier.lower().split()))
    opener = lead.group(1).capitalize() if lead else "Is"
    place = _PLACE.match(text)
    if place and len(text) <= 140:
        return f"{opener} {subject} {place.group(1)}?", subject
    other = _OTHER.match(text)
    if other and lead and not _PLACE.match(text):
        thing = other.group(1).strip()
        return f"The earlier question (“{earlier.strip()[:200]}”), asked about {thing} instead.", thing[:SUBJECT_MAX]
    if _PRONOUN.search(text) and len(text) <= 160:
        named = _PRONOUN.sub(subject if subject.split()[0] in ("the", "my", "his", "her", "their")
                             else "the " + subject.split(" ", 1)[-1] if subject.split()[0] in ("a", "an", "any", "some")
                             else subject, text, count=1)
        return named[:1].upper() + named[1:] + ("" if named.endswith("?") else "?"), subject
    return None, subject
