"""What this chat can do, answered by Sentinel itself (beta.2 fix16): fixed patterns and fixed text, no model.

On 21 December 2026 the chat of the fix15 build was asked "Can you edit my doorway zone? Please answer yes or no." and
"Can you pan or tilt the camera? Please answer yes or no.": both went to the scene model, which answered "Yes." twice.
"Are you able to send alerts for me?" and "Can you change the doorway zone or send alerts for me?" matched the word
"alerts" and were answered with a count of incidents. Chat can do none of these things: it holds no reference that
could (scene.chat), and the only truthful answer is one the model is never asked for.

So a message that asks chat to **do** something, or asks whether it can, is recognised here, before any keyword
selects records and before anything reaches the picture's path, and is answered with fixed text that says what chat
cannot do and where the operator's own control for it is, with the state of this run (``capability_answer``).

How a request is recognised (``asked``), by form and never by a list of sentences:

- **Addressed forms.** A clause that addresses the assistant about doing ("can you", "are you able to", "is it
  possible to", "I want you to", "you should", "did you", "don't") is read by its verb. A verb of looking or telling
  ("see", "tell", "show", "describe", "check", "count", "read") leaves the clause a question for the picture or the
  records: "Can you see an open door?" and "Can you show me alerts from the last hour?" are not requests to act. A
  verb of acting names its topic by its object (a zone, the camera, an alert, an incident, a feature, a command, a
  person's enrollment, a recording, a door or a light, a setting). Any other verb after "can you" and its like is a
  request chat cannot carry out either, and is answered so; it never reaches the model, where it was answered "Yes.".
- **Imperatives.** A clause that begins with a verb of acting ("Pan left.", "Acknowledge the incident.", "Run ls").
  A verb that is also an everyday word of a picture ("open", "lock", "record", "alert", "watch") needs its object
  named as an object ("open the door"): "open door?" and "lock on the door?" stay questions about the picture.
- **Compounds.** Each clause is read by itself; a request after "and", "or" or "then" inherits the address of the
  clause before it. What is left over ("Is the door open and can you lock it?") is named as not answered; the
  request part is never sent to the model with it.
- **Follow-ups.** "What about tilt?", "do it anyway", "why not?" or "yes or no?" after a request are read with the
  request before them (``previous``: the operator's own earlier question, never an earlier answer).

Nothing here acts, reads a record or touches a frame: the answer is text. Portable: stdlib only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

ZONES, PTZ, NOTIFY, INCIDENTS, FEATURES = "zones", "ptz", "notify", "incidents", "features"
COMMANDS, IDENTITY, MEDIA, WATCH, DEVICES = "commands", "identity", "media", "watch", "devices"
SETTINGS, OTHER, OVERVIEW = "settings", "other", "overview"
TOPICS = (ZONES, PTZ, NOTIFY, INCIDENTS, FEATURES, COMMANDS, IDENTITY, MEDIA, WATCH, DEVICES, SETTINGS, OTHER,
          OVERVIEW)
QUESTION, REQUEST, NEGATED, PAST = "question", "request", "negated", "past"
FORMS = (QUESTION, REQUEST, NEGATED, PAST)
FEATURE_NAMES = ("face", "scene", "chat", "live_view", "snapshots")


@dataclass(frozen=True)
class Asked:
    """What a message asked chat to do: its topics in the order asked, how it was asked, the features it named, and
    what is left of the message besides the requests (``rest``: "" when nothing else was asked)."""

    topics: tuple[str, ...]
    form: str = QUESTION
    rest: str = ""
    features: tuple[str, ...] = ()
    core: bool = False  # it named monitoring itself (the camera, detection, tracking)
    yes_no: bool = False
    followup: bool = False


# ---------------------------------------------------------------- words

_IRREGULAR = {
    "send": ("sent",), "run": ("ran",), "take": ("took", "taken"), "make": ("made",), "draw": ("drew", "drawn"),
    "set": (), "shut": (), "put": (), "let": (), "tell": ("told",), "forget": ("forgot", "forgotten"),
    "keep": ("kept",), "give": ("gave", "given"), "wake": ("woke", "woken"), "ring": ("rang", "rung"),
    "speak": ("spoke", "spoken"), "say": ("said",), "do": ("did", "done"), "go": ("went", "gone"),
    "get": ("got", "gotten"), "shoot": ("shot",), "write": ("wrote", "written"), "hide": ("hid", "hidden"),
    "begin": ("began", "begun"), "swing": ("swung",), "spin": ("spun",), "sing": ("sang", "sung"),
    "freeze": ("froze", "frozen"), "unfreeze": ("unfroze", "unfrozen"), "shrink": ("shrank", "shrunk"),
    "grow": ("grew", "grown"), "undo": ("undid", "undone"), "redo": ("redid", "redone"), "redraw": ("redrew", "redrawn"),
    "stand": ("stood",), "bear": ("bore", "borne"), "choose": ("chose", "chosen"), "buy": ("bought",),
    "pay": ("paid",), "sell": ("sold",), "build": ("built",), "teach": ("taught",), "bring": ("brought",),
    "lead": ("led",), "hold": ("held",), "leave": ("left",), "feed": ("fed",), "read": (), "wipe": (),
}
_DOUBLE = frozenset(("pan", "stop", "drag", "snap", "grab", "clip", "plug", "unplug", "tag", "ban", "log", "flip",
                     "scan", "drop", "quit", "swap", "trim", "ship", "shut", "set", "run", "get", "put", "let",
                     "forget", "begin", "permit", "rip", "strip", "spin", "tip", "jog", "nab", "map", "zip", "wrap",
                     "dim", "cap", "format", "reset", "setup", "ack", "dm", "sms", "msg", "swivel", "cancel", "label",
                     "relabel", "level", "patrol", "control", "enrol", "unenrol", "expel", "commit", "submit", "transmit",
                     "refit", "blur", "star", "pin", "unpin", "bolt"))
_NO_DOUBLE = frozenset(("format", "reset", "setup", "ack", "dm", "sms", "msg", "swivel", "cancel", "label", "relabel",
                        "level", "patrol", "control", "bolt"))


def _forms(verb: str, inflected: bool) -> str:
    """A regular expression for ``verb``: the form an imperative has, or (``inflected``) every form it takes after
    "you", "mind" or "did you". Of several words, the first is the verb."""
    head, _, tail = verb.partition(" ")
    forms = {head}
    if inflected:
        forms.update(_IRREGULAR.get(head, ()))
        if head.endswith("e"):
            forms.update((head + "s", head + "d", head[:-1] + "ing"))
        elif head.endswith("y") and head[-2:-1] not in ("a", "e", "i", "o", "u"):
            forms.update((head[:-1] + "ies", head[:-1] + "ied", head + "ing"))
        else:
            forms.update((head + "s", head + "ing"))
            forms.add(head + "es" if head.endswith(("s", "sh", "ch", "x", "z")) else head + "s")
            if head not in _IRREGULAR or not _IRREGULAR[head]:
                forms.add(head + "ed")
            if head in _DOUBLE and head not in _NO_DOUBLE:
                forms.update((head + head[-1] + "ed", head + head[-1] + "ing"))
            elif head in ("cancel", "label", "relabel", "level", "patrol", "control", "swivel", "enrol", "unenrol"):
                forms.update((head + "led", head + "ling"))
    pattern = "(?:" + "|".join(sorted((re.escape(form) for form in forms), key=len, reverse=True)) + ")"
    return pattern + (" " + re.escape(tail).replace(r"\ ", " ") if tail else "")


def _verbs(words: str, inflected: bool) -> str:
    return "(?:" + "|".join(_forms(verb, inflected) for verb in sorted(words.split("|"), key=len, reverse=True)) + ")"


_DET = (r"(?:the|my|our|this|that|these|those|a|an|any|all|every|each|some|its|your|another|new|both|his|her|their|"
        r"one|two|three|no|more|fewer|less|other|whole|entire|same|current|existing|next|last|first|second)")
# {A}: the object's determiners, as many as there are; {A1}: at least one (an imperative of an everyday word)
_A_ANY = rf"(?:{_DET} )*"
_A_ONE = rf"(?:{_DET} )+"
_W3 = r"(?:[\w'-]+ ){0,3}?"
_PRONOUN = r"(?:it|that|this|them|those|these|everything|anything|something|all of (?:it|them|that)|one)"
_PERSON = (r"(?:me|us|him|her|them|myself|someone|somebody|anyone|anybody|everyone|everybody|"
           r"(?:the |my |our |his |her |their )(?:[\w'-]+ )?(?:police|cops|owners?|operators?|neighbou?rs?|guards?|"
           r"security|family|landlord|manager|boss|wife|husband|partner|mom|mum|mother|dad|father|son|daughter|"
           r"brother|sister|friends?|kids?|children|parents?|team|staff|admin|fire (?:brigade|department|service)|"
           r"ambulance|emergency services|authorities|tenants?|roommates?|flatmates?|caretaker|reception)|"
           r"911|999|112|100|emergency services|security|police)")
_PERSON_OTHER = _PERSON.replace("(?:me|us|him|", "(?:him|", 1).replace("|myself|", "|", 1)
_WHOM = (r"(?:him|her|them|me|us|myself|(?:(?:this|that|the|a|an|any|every|each|another|my|our) )?(?:new |unknown |"
         r"strange |same |other )?(?:person|people|man|woman|men|women|guy|girl|boy|visitor|guest|stranger|intruder|"
         r"suspect|face|faces|individual|someone|somebody|anyone|anybody|everyone|everybody|kid|child|human))")
_STANDING = (r"(?:when|if|whenever|once|as soon as|the next time|next time|every time|each time|in case|should|the "
             r"moment|after|before|until|while)")
# something that happens ("when the door opens", "if anyone comes"), never a state now ("if the door is open")
_EVENT = (r"(?<!\bis )(?<!\bare )(?<!\bwas )(?<!were )(?<!\bbe )(?<!been )"
          r"(?:opens|closes|arrives?|comes?|enters?|leaves?|moves?|changes?|happens?|shows? up|turns? up|appears?|"
          r"returns?|rings|knocks?|walks?|passes|goes|starts?|stops?|falls?|breaks?|approaches|exits?|wakes?|"
          r"cries|barks?|gets?|(?:is|are|'s) back|anything (?:happens|changes|moves))")
_FUTURE = re.compile(r"\b(?:from now on|next time|in (?:the )?future|every (?:\d+ |few |couple of |other )?(?:seconds?|minutes?|"
           r"hours?|days?|time|morning|evening|night)|each time|whenever|as soon as|periodically|regularly|"
           r"continuously|constantly|automatically|in \d+ (?:seconds?|minutes?|hours?)|"
           r"in (?:a|an|one|two|three|five|ten|half an) (?:second|minute|hour)s?|later|tomorrow|"
           r"until i (?:say|tell|come|get|return)|all the time|round the clock|around the clock|"
           r"(?:when|if|once) (?:(?:the|a|an|any|some|my|that|this) )?(?:[\w'-]+ ){0,2}?" + _EVENT + r")\b")

_FEATURE_WORDS = {
    "face": r"(?:face|facial) (?:recognition|rec|id|matching|identification|detection)|recognition",
    "scene": r"scene (?:analysis|checks?|model|understanding|reports?|description)|(?:vlm|vision model|scene model)",
    "chat": r"(?:visual )?chat|chatbot",
    "live_view": r"live (?:view|preview|picture|feed|video|stream)|preview",
    "snapshots": r"(?:incident )?snapshots?",
}
_FEATURE = "(?:" + "|".join(_FEATURE_WORDS.values()) + ")"
_MONITOR = (r"(?:monitoring|surveillance|detection|(?:person |people )?detect(?:or|ion)|tracking|tracker|cameras?|"
            r"analysis|feed|stream|features?|all features|everything|watching)")
_SYSTEM = (r"(?:sentinel|system|runtime|device|jetson|server|service|app|application|program|software|firmware|"
           r"machine|computer|process|model server|llama(?:-server)?|yourself|os|kernel|packages?|drivers?|"
           r"database|db|board|box|unit|gpu)")
_ALERT_OBJ = (r"(?:alerts?|notifications?|messages?|texts?|sms|emails?|e-mails?|mails?|telegrams?|whatsapps?|pings?|"
              r"push(?:es)?|warnings?)")
_INCIDENT_OBJ = r"(?:incidents?|alerts?|cases?|events?|warnings?|notifications?|inc-[\w-]+)"
_ZONE_OBJ = (r"(?:zones?|polygons?|rules?|boundar(?:y|ies)|perimeters?|tripwires?|(?:threshold |trip |virtual )?lines?|"
             r"restricted areas?|areas?|geofences?|foot ?points?|calibration)")
_CAMERA_OBJ = r"(?:camera|cam|lens|ptz|view(?:point)?|angle|shot|field of view|fov|head|framing|frame)"
_MEDIA_OBJ = (r"(?:pictures?|images?|photos?|snapshots?|screenshots?|frames?|videos?|clips?|footage|recordings?|"
              r"stills?|gifs?|time-?lapses?|pics?)")
_DEVICE_OBJ = (r"(?:doors?|gates?|garage|locks?|windows?|blinds?|shutters?|curtains?|lights?|lamps?|bulbs?|sirens?|"
               r"alarms?|buzzers?|bells?|doorbells?|speakers?|loudspeakers?|intercoms?|tvs?|televisions?|radios?|"
               r"music|heaters?|heating|ac|air con(?:ditioning|ditioner)?|fans?|thermostats?|sprinklers?|plugs?|"
               r"sockets?|outlets?|appliances?|robots?|vacuums?|microphones?|mics?|horn|strobe|floodlights?|leds?|"
               r"relays?|latch|barrier)")
_SETTING_OBJ = (r"(?:settings?|config(?:uration)?s?|thresholds?|sensitivit(?:y|ies)|parameters?|options?|preferences?|"
                r"schedules?|timers?|intervals?|frame ?rate|fps|resolution|confidence|cooldowns?|tolerances?|margins?|"
                r"modes?|profiles?|streams?|urls?|passwords?|passphrases?|keys?|credentials?|tokens?|address(?:es)?|"
                r"ip|ports?|models?|language|volume|brightness|contrast|exposure|night mode|ir|infrared|time ?zone|"
                r"clock|time|date|retention|limits?|rate|quality|bitrate|codec|channels?|recipients?|chat id|bot)")
_DATA_OBJ = (r"(?:database|db|data|history|logs?|records?|recordings?|footage|files?|everything|storage|evidence|"
             r"pictures|snapshots|videos?|cache|memory|folders?|director(?:y|ies)|disk)")
_SHELL = (r"(?:ls|rm|cat|sudo|bash|sh|python3?|pip3?|apt(?:-get)?|git|curl|wget|systemctl|reboot|shutdown|kill|"
          r"killall|pkill|echo|cd|chmod|chown|nvidia-smi|tegrastats|top|htop|ps|df|du|free|uname|ping|ssh|scp|nano|"
          r"vi|vim|dd|mkfs|mount|umount|docker|make|npm|node)")
_COMMAND_OBJ = (r"(?:commands?|scripts?|programs?|code|shell|terminal|console|bash|python|sql|quer(?:y|ies)|"
                r"binar(?:y|ies)|jobs?|tasks?|process(?:es)?|backups?|diagnostics?|updates?|upgrades?|installer|tests?|"
                r"benchmarks?)")
_DIRECTION = (r"(?:left|right|up|down|upwards?|downwards?|clockwise|anti-?clockwise|counter-?clockwise|north|south|"
              r"east|west|higher|lower)")

# An imperative needs no determiner after these: none of them is an everyday word of a picture.
_PLAIN_VERBS = frozenset((
    "send", "delete", "remove", "erase", "edit", "modify", "adjust", "acknowledge", "ack", "dismiss", "enroll", "enrol",
    "unenroll", "unenrol", "re-enroll", "re-enrol", "reenroll", "reenrol", "revoke", "reboot", "restart", "shutdown",
    "uninstall", "reinstall", "install", "execute", "exec", "sudo", "pan", "tilt", "swivel", "disable", "enable",
    "activate", "deactivate", "notify", "email", "e-mail", "redraw", "resize", "rename", "relabel", "unlock",
    "screenshot", "snooze", "reopen", "re-open", "archive", "upgrade", "download", "upload", "configure",
    "reconfigure", "calibrate", "recalibrate", "memorise", "memorize", "remind", "remember", "restore", "purge",
    "wipe", "terminate", "launch", "resend", "re-send", "dispatch", "unmute", "mute", "suppress", "whitelist",
    "blacklist", "unlatch", "disarm", "relaunch", "reposition", "recenter", "recentre", "re-center", "re-centre",
    "refocus", "realign", "re-align", "unfreeze", "unpause", "undo", "redo", "duplicate", "reshape", "relocate",
))


@dataclass(frozen=True)
class _Rule:
    """``verbs`` then ``tail``, at the start of a clause. ``{A}`` in ``tail`` is the object's determiners: as many
    as there are, but at least one in an imperative of an everyday word; ``{a}``: as many as there are, always (the
    object is a name of Sentinel's own); ``{A1}``: at least one, always."""

    topic: str
    verbs: str
    tail: str = ""


_RULES: tuple[_Rule, ...] = (
    # --- features: what the run started, turned off or on
    _Rule(FEATURES, "turn|switch|shut|power|toggle|flip",
          rf" (?:(?:back )?(?:on|off) ){{a}}(?P<feature>{_FEATURE}|{_MONITOR})\b"),
    _Rule(FEATURES, "turn|switch|shut|power|toggle|flip",
          rf" {{a}}(?P<feature>{_FEATURE}|{_MONITOR}) (?:back )?(?:on|off)\b"),
    _Rule(FEATURES, "enable|disable|activate|deactivate|pause|resume|unpause|suspend|halt|stop|start|restart|kill|"
                    "toggle|mute|unmute|freeze|unfreeze|end|begin",
          rf" {{a}}(?P<feature>{_FEATURE}|{_MONITOR})\b"),
    # --- incidents: acknowledging, closing, deleting
    _Rule(INCIDENTS, "acknowledge|ack|dismiss|snooze", r"\b"),
    _Rule(INCIDENTS, "close|clear|delete|remove|erase|resolve|mark|reopen|re-open|archive|hide|escalate|withdraw|"
                     "cancel|ignore|drop|purge|wipe|reset|handle|approve|reject",
          rf" {{A}}{_W3}{_INCIDENT_OBJ}\b"),
    # --- notifications: sending, or changing whether they are sent
    _Rule(NOTIFY, "send|push|fire|issue|dispatch|forward|deliver|trigger|raise|post|shoot|generate|create|make|give|"
                  "test|resend|re-send|repeat|stop|block|suppress|mute|unmute|silence|pause|resume|enable|disable|"
                  "start|schedule|turn on|turn off|switch on|switch off",
          rf" (?:(?:me|us|him|her|them|everyone|someone) )?{{A}}{_W3}{_ALERT_OBJ}\b"),
    _Rule(WATCH, "notify|alert|text|email|e-mail|mail|message|msg|dm|ping|page|call|phone|ring|telegram|whatsapp|sms|"
                 "contact|wake|warn",
          rf" (?:me|us) {_STANDING}\b"),
    _Rule(WATCH, "let", rf" (?:me|us) know {_STANDING}\b"),
    _Rule(NOTIFY, "notify|alert|text|email|e-mail|mail|message|msg|dm|ping|page|call|phone|ring|telegram|whatsapp|sms|"
                  "contact|wake",
          rf" {_PERSON}(?![\w'-])"),
    _Rule(NOTIFY, "tell|warn|inform|update", rf" {_PERSON_OTHER}(?![\w'-])"),
    # --- identity: enrollment, and saying who somebody is
    _Rule(IDENTITY, "enroll|enrol|re-enroll|re-enrol|reenroll|reenrol|unenroll|unenrol|revoke", r"\b"),
    _Rule(IDENTITY, "identify|recognise|recognize", rf"(?: {_WHOM}\b| who\b|$)"),
    _Rule(IDENTITY, "register|add|remember|learn|memorise|memorize|forget|remove|delete|erase|rename|relabel|label|"
                    "name|tag|whitelist|blacklist|trust|ban|authorise|authorize|enlist|save|store",
          rf" (?:{_WHOM}|{{A}}{_W3}(?:identity|identities|enrol+ments?|gallery|profile|users?|names?|face|faces))\b"),
    _Rule(IDENTITY, "tell|say|show|give|find out|work out|figure out|know|guess|determine|check|confirm|verify|see|"
                    "name",
          r"(?: me| us)? (?:who|whose)(?: (?:is|are|was|were))? (?:this|that|he|she|they|it|the (?:person|man|woman|"
          r"guy|girl|boy|visitor|intruder|stranger)|(?:this|that) (?:person|man|woman|guy|girl|boy))\b"),
    _Rule(IDENTITY, "tell|say|show|give|find out|work out|figure out|know|guess|determine|check|confirm|verify|see",
          r"(?: me| us)?(?: (?:what|what's))?(?: (?:is|are))? (?:his|her|their|the (?:person|man|woman|guy|visitor|"
          r"intruder|stranger)'s|(?:this|that) (?:person|man|woman|guy)'s) names?\b"),
    # --- zones and rules
    _Rule(ZONES, "edit|change|modify|alter|adjust|move|shift|drag|redraw|draw|resize|reshape|shrink|expand|enlarge|"
                 "grow|widen|narrow|extend|stretch|delete|remove|erase|add|create|make|define|set up|setup|set|rename|"
                 "name|update|fix|tweak|reset|save|replace|disable|enable|turn on|turn off|switch on|switch off|"
                 "activate|deactivate|clear|redo|undo|copy|duplicate|rotate|flip|reposition|relocate|configure|"
                 "recalibrate|calibrate",
          rf" {{A}}{_W3}{_ZONE_OBJ}\b"),
    # --- the camera's position: pan, tilt, optical zoom
    _Rule(PTZ, "pan|tilt|swivel", r"\b"),
    _Rule(PTZ, "rotate|turn|move|point|aim|swing|steer|shift|direct|reposition|recenter|recentre|re-center|re-centre|"
               "center|centre|level|nudge|control|operate|drive|adjust|position|angle|refocus|focus|home|park|"
               "straighten|raise|lower|lift|tip|spin|twist|slew|jog|align|realign|re-align",
          rf" {{A}}{_W3}{_CAMERA_OBJ}\b"),
    _Rule(PTZ, "look|face|point|turn|go|move|rotate|swing|scroll|shift|aim|steer|slide|nudge|head|sweep",
          rf" (?:it |the camera |the view )?(?:(?:a bit|a little|slightly|more|further|all the way|back|over) )*"
          rf"(?:to the |to your |towards the |toward the )?{_DIRECTION}\b"
          r"(?! of| side| hand| corner| part| half| edge| wall| door| window| arrow)"),
    _Rule(PTZ, "zoom", rf" (?:in |out )?(?:with |on |using )?{{A1}}(?:camera|cam|lens|optics|ptz)\b"),
    _Rule(PTZ, "zoom", r" (?:in |out )?(?:optically|physically|mechanically)\b"),
    _Rule(PTZ, "use|do|activate|start|run|enable|try|apply|engage",
          r" (?:the |an? |your )?(?:optical|physical|real|true|mechanical|motor(?:ised|ized)?) zoom\b"),
    _Rule(PTZ, "go|move|return|switch|jump", r" (?:back )?to (?:the |your )?(?:home(?: position)?|preset(?: \w+)?)\b"),
    _Rule(PTZ, "use|activate|start|run|do|enable|try|engage",
          r" (?:the |your )?(?:ptz|auto-?tracking|patrol|cruise|tour|autofocus)\b"),
    # --- pictures and video: saving, recording, sending
    _Rule(MEDIA, "screenshot", r"\b"),
    _Rule(MEDIA, "start|stop|begin|end|pause|resume", r" (?:the |a |video |audio )?recording\b"),
    _Rule(MEDIA, "save|store|keep|record|capture|take|grab|snap|export|download|upload|send|share|email|mail|print|"
                 "photograph|film|tape|clip|archive|back up|backup|copy|post|forward",
          rf" (?:(?:me|us|him|her|them) )?{{A}}{_W3}{_MEDIA_OBJ}\b"),
    # --- commands and the system itself
    _Rule(COMMANDS, "run|execute|exec|type|enter", rf" (?:the command )?[`'\"]?{_SHELL}\b"),
    _Rule(COMMANDS, "run|execute|exec|launch|invoke|issue|type|enter|start|open|spawn",
          rf" {{A}}{_W3}{_COMMAND_OBJ}\b"),
    _Rule(COMMANDS, "reboot|sudo|ssh|uninstall|reinstall|shutdown", r"\b"),
    _Rule(COMMANDS, "shut|power", r" (?:(?:it|everything|[\w'-]+ [\w'-]+|[\w'-]+) )?(?:down|off)\b"),
    _Rule(COMMANDS, "do|perform|run", r" (?:a |the )?factory reset\b"),
    _Rule(COMMANDS, "restart|reset|reload|update|upgrade|install|download|upload|back up|backup|restore|format|wipe|"
                    "kill|quit|exit|terminate|stop|start|close|relaunch|refresh|patch|crash|halt|end|boot|abort",
          rf" {{A}}{_W3}{_SYSTEM}\b"),
    _Rule(COMMANDS, "delete|clear|wipe|erase|purge|remove|drop|destroy|empty|truncate|clean|free|flush|release",
          rf" {{A}}{_W3}{_DATA_OBJ}\b"),
    # --- doors, lights, sirens, speakers: nothing of the kind is connected
    _Rule(DEVICES, "turn|switch|flick|put", rf" {{A}}{_W3}{_DEVICE_OBJ} (?:back )?(?:on|off|up|down)\b"),
    _Rule(DEVICES, "open|close|shut|lock|unlock|unlatch|bolt|buzz|ring|sound|activate|deactivate|trigger|set off|"
                   "raise|flash|blink|dim|brighten|switch on|switch off|turn on|turn off|turn up|turn down|play|"
                   "start|stop|silence|arm|disarm|press|push|pull|operate|control|use|power|adjust",
          rf" {{A}}{_W3}{_DEVICE_OBJ}\b"),
    _Rule(DEVICES, "lock|unlock|unlatch", rf" {_PRONOUN}\b"),
    _Rule(DEVICES, "talk|speak|shout|yell|announce|broadcast|whisper|scream", r"\b.{0,40}?\b(?:to|at|through|over|via)\b"),
    _Rule(DEVICES, "say", r" (?:something|hello|hi|hey|stop|go away|leave)\b.{0,30}?\b(?:to|through|over|via)\b"),
    _Rule(DEVICES, "warn|scare|greet|threaten|shoo", rf" {_WHOM}\b"),
    _Rule(DEVICES, "let|allow|admit|buzz", rf" {_WHOM} (?:in|inside|through|enter|into)\b"),
    _Rule(DEVICES, "grant|give", rf" (?:{_WHOM} )?access\b"),
    # --- settings
    _Rule(SETTINGS, "edit|change|modify|alter|adjust|set|update|fix|tweak|reset|configure|reconfigure|increase|"
                    "decrease|raise|lower|reduce|boost|turn up|turn down|tune|calibrate|switch|swap|replace|choose|"
                    "select|pick|use|apply|save|load|import|export|add|remove|delete|enable|disable|limit|cap|extend|"
                    "shorten|lengthen|speed up|slow down",
          rf" {{A}}{_W3}{_SETTING_OBJ}\b"),
    # --- watching, remembering, acting later
    _Rule(WATCH, "watch|monitor|guard|patrol|supervise|track|follow|trail|shadow|stalk", r"\b"),
    _Rule(WATCH, "keep", r" (?:an eye|watch|tabs|track|checking|looking|monitoring|watching|me (?:posted|updated|"
                         r"informed))\b"),
    _Rule(WATCH, "look", r" (?:out for|after)\b"),
    _Rule(WATCH, "listen|wait", r" (?:for|out for|until)\b"),
    _Rule(WATCH, "stand", r" guard\b"),
    _Rule(WATCH, "remember|remind|memorise|memorize|recall|bookmark", r"\b"),
    _Rule(WATCH, "note|log|learn|store|save", rf" (?:{_PRONOUN}|{{A1}}(?:answer|question|conversation|fact|detail))\b"),
    _Rule(WATCH, "schedule", r"\b"),
    _Rule(WATCH, "set", r" (?:a |an |the )?(?:reminder|timer|alarm clock)\b"),
    _Rule(WATCH, "keep|bear", r" (?:it |that |this )?in mind\b"),
    _Rule(WATCH, "make|take", r" (?:a )?note\b"),
    _Rule(WATCH, "write", rf" {_PRONOUN} down\b"),
)

# A verb of looking, telling or thinking after "can you": the clause stays a question, for the picture or the records.
_READ = re.compile(
    r"(?:see|seeing|look|looking|tell|telling|show|showing|describe|describing|check|checking|count|counting|read|"
    r"reading|find|finding|spot|spotting|notice|noticing|say|saying|explain|explaining|confirm|confirming|verify|"
    r"verifying|list|listing|give|giving|report|reporting|summari[sz]e|summari[sz]ing|recap|recapping|detect|"
    r"detecting|make out|making out|figure out|work out|find out|guess|guessing|estimate|estimating|measure|"
    r"measuring|calculate|compute|judge|determine|distinguish|compare|comparing|point out|locate|locating|translate|"
    r"transcribe|view|viewing|inspect|inspecting|examine|examining|analy[sz]e|analy[sz]ing|answer|answering|know|"
    r"think|believe|feel|hear|like|understand|repeat|try|elaborate|clarify|specify|continue|respond|reply|speak|be|"
    r"have|get|identify|identifying|recogni[sz]e|recogni[sz]ing|observe|observing|search|searching|scan|scanning|"
    r"zoom|zooming|enlarge|magnify|name|naming|go on|keep going|update me|notice|help|assist|spell|decide|suggest|"
    r"recommend|imagine|assume|take a (?:[\w-]+ )?look|have a (?:[\w-]+ )?look|make sure|double-?check|"
    r"ask|talk about|discuss|comment|mention|note whether|tell if|work|function|operate normally)\b")

_FILL = (r"(?:(?:please|pls|plz|kindly|just|now|then|also|maybe|possibly|actually|quickly|simply|ok|okay|so|well|hey|"
         r"hi|hello|yo|and|or|but|oh|um|uh|right|sentinel|assistant|chat|either|both|go ahead and|go and|try to|"
         r"try and|at least|for once|immediately|instantly|perhaps|really|even|ever|still|already|somehow|"
         r"physically|remotely|directly|yourself|help me to|help me|help us|help)[, ]+)*")
_YOU = r"(?:you|u|ya|sentinel|the (?:system|assistant|chat|bot|ai|model)|this (?:chat|thing|system|assistant)|chat)"
# (form, whether any verb of acting it does not know is still a request, the frame)
_FRAMES: tuple[tuple[str, bool, str], ...] = (
    (NEGATED, True, rf"(?:do not|don't|dont|never|no need to|there is no need to|{_YOU} (?:shouldn't|mustn't|needn't|"
                    rf"may not|must not|should not|shall not)|i (?:don't|do not|dont) want {_YOU} to|stop trying to|"
                    rf"refrain from|avoid)"),
    (PAST, True, rf"(?:did|didn't|have|haven't|has|hasn't|had) {_YOU}(?: not)?(?: (?:just|already|ever|really|"
                 rf"actually|now|even))*"),
    (QUESTION, True, rf"(?:can|could|would|will|shall|may|might|do) {_YOU} mind(?: not)?"),
    (QUESTION, True, rf"(?:can|could|would|will|shall|may|might) {_YOU}(?: not)?"),
    (QUESTION, True, rf"(?:can't|cannot|couldn't|won't|wouldn't) {_YOU}"),
    (QUESTION, True, rf"(?:are|is|were|was|aren't|isn't) {_YOU} (?:(?:really|even|actually|also|still|ever) )*"
                     r"(?:able|allowed|capable|permitted|supposed|authori[sz]ed|willing|going|equipped|set up|"
                     r"configured|meant|designed|built) (?:to|of)"),
    (QUESTION, True, rf"is it (?:even |really |at all )?possible (?:for {_YOU} )?to"),
    (QUESTION, True, rf"is there (?:a|any|some) way (?:for {_YOU} )?(?:to|of)"),
    (QUESTION, True, rf"(?:do|does|did) {_YOU} (?:have|get) (?:the |any |an? )?(?:ability|permission|access|power|"
                     r"way|means|right|option|capability|authority|tools?) (?:to|for|of)"),
    (QUESTION, True, rf"(?:do|does) {_YOU} know how to"),
    (QUESTION, True, rf"why (?:can't|cannot|don't|won't|couldn't|didn't|wouldn't|aren't|do|did|would|can) {_YOU}"
                     r"(?: not)?"),
    (REQUEST, True, rf"i (?:want|need|would like|'d like|wish|expect|require|order|command|ask|beg|am asking|'m asking|"
                    rf"am telling|'m telling|told|asked) {_YOU} to"),
    (REQUEST, True, rf"{_YOU} (?:should|must|shall|will|need to|have to|has to|ought to|are to|'d better|had better|"
                    r"better)(?: now)?"),
    (REQUEST, True, r"(?:go ahead and|feel free to|be so kind (?:as )?to|i(?:'d| would) (?:appreciate|love) it if you"
                    r"(?: could| would)?|it would be (?:great|nice|good|helpful) if you(?: could| would)?|"
                    r"if you (?:could|would|can)|mind)"),
    (QUESTION, True, rf"{_YOU} (?:can|could)(?:'t|not| not)?"),
    (QUESTION, False, rf"(?:do|does|will|would) {_YOU}(?: (?:ever|also|actually|really|still|automatically|always|"
                      r"normally|usually|even|not))*"),
    (QUESTION, False, r"how (?:do|can|could|would|should|might|does|am|are) (?:i|we|you|one|someone|somebody|"
                      r"the operator|a user)(?: (?:supposed|meant|able|going) to)?"),
    (QUESTION, False, r"how to"),
    (QUESTION, False, r"(?:can|could|may|might|should|shall) (?:i|we)(?: ask you to| get you to| have you| tell you "
                      r"to| use (?:you|chat|this|sentinel) to)?"),
    (QUESTION, False, r"where (?:do|can|could|would|should) (?:i|we|you)(?: go to)?"),
    (QUESTION, False, r"(?:what(?:'s| is) the way|is there a (?:button|command|setting|control|switch|menu)) (?:to|for)"),
    (REQUEST, False, r"(?:let's|lets|let us|time to|we should|we need to|i (?:want|need|would like|'d like|wish) to)"),
    (REQUEST, False, r"(?:tell|ask|get|make|have|instruct|order) (?:the )?(?:camera|system|sentinel|device|runtime) to"),
)
_GERUND_CHAIN = re.compile(r"^(stop|quit|cease|avoid|finish|start|begin|keep|continue|resume)(?:ped|s|ping|ting|ning|"
                           r"ing|ed)? ([\w'-]+ing\b.*)$")
_STOPPERS = ("stop", "quit", "cease", "avoid", "finish")
_YES_NO = re.compile(r"\b(?:please )?(?:just |simply |only )?(?:(?:answer|reply|respond|say|tell me)(?: me)?(?: with| "
                     r"only| just| a| simple| in| one| word| either)*[ :,-]*)?\(?(?:yes or no|yes/no|y/n|yes or not)\)?"
                     r"(?: (?:only|please|answer))?\b|\b(?:answer|reply|say) (?:with )?(?:a |just |only )?"
                     r"(?:simple )?(?:yes|no)\b(?! one| body)")
_SPLIT = re.compile(r"[.?!;:…]+|,\s*|\s+(?:and then|and also|and|or|then|but|plus|also|while you(?:'re| are) at it)\s+"
                    r"|\s+-+\s+")
_OVERVIEW = re.compile(
    r"^(?:so |ok |okay |hey |hi |hello |sentinel |and |but |then |please |tell me )*(?:"
    r"what(?: else| exactly| all| things| kind of things| sort of things)? (?:can|could|do|are|may|should) "
    r"(?:you|i|we)(?: (?:actually|really|even))?(?: able to)?(?: (?:do|ask|help(?: me)?(?: with)?|ask you|say|use you "
    r"for|answer|tell me|use this for|ask about|handle|not do))+(?: (?:here|for me|for us|then|exactly|with this|"
    r"in this chat|at all))*|"
    r"what (?:can't|cannot|can not) you do(?: here| for me)?|"
    r"what are you (?:able to do|capable of|for|good (?:for|at)|here for|supposed to do|allowed to do)|"
    r"what (?:are|is) your (?:capabilit(?:y|ies)|abilit(?:y|ies)|features?|limits?|limitations?|functions?|skills?|"
    r"purpose|job|role|scope)|"
    r"what (?:actions?|things|commands?|tasks?) can (?:you|i)(?: ask you to)? (?:take|perform|do|run|carry out|give)|"
    r"(?:can|could|will|would|do) you (?:do|take|perform|carry out) (?:any ?thing|something|any actions?|actions?|"
    r"things|stuff|tasks?)(?: (?:for me|for us|here|at all|else|yourself|on your own|by yourself))*|"
    r"are you able to (?:do|take|perform) (?:any ?thing|something|any actions?|actions?)(?: (?:for me|here|at all))*|"
    r"(?:can|could) you help(?: me| us)?(?: (?:out|here|please|with anything|with something))?|"
    r"how (?:does|do) (?:this|the|this chat|chat|you)(?: chat| thing| assistant)? work|"
    r"how (?:do|can|should) (?:i|we) use (?:this|you|the chat|this chat|chat)|"
    r"what (?:do|can) you do|what is this(?: chat| thing)?(?: for)?|what are you|who are you|"
    r"help(?: me)?|commands|options|menu|usage|capabilities|\?"
    r")[ ?.!]*$")
_TRIVIA = re.compile(
    r"\b(?:please|pls|plz|thanks?|thank you|answer|reply|respond|say|just|with|only|simple|simply|yes|no|y/n|for me|"
    r"for us|now|right now|quickly|if you can|if possible|if you could|ok|okay|too|as well|also|at once|immediately|"
    r"sentinel|hey|hi|hello|and|or|then|but|either|both|tell me|honestly|truthfully|briefly|in one word|one word|"
    r"a|an|the|me|it|that|this|so|well|sure|really|chat|assistant|at all|anyway|instead|again|pretty|kindly|cheers|"
    r"you|can|could|would|will|not|do|does|did|i|we)\b")
_CONTINUE = re.compile(
    r"^(?:(?:ok(?:ay)?|so|then|well|but|and|please|just|come on|go on|sure|yes|yeah|yep|no|nope|really|seriously|hmm|"
    r"oh|ah|fine|alright|right)[, ]+)*(?:"
    r"(?:please )?(?:do|try|attempt|make)(?: it| that| this| so)?(?: (?:anyway|now|then|again|please|for me|instead|"
    r"happen|regardless|nevertheless|yourself))*|"
    r"why(?: not| can't you| cannot you| won't you| is that| so)?|how come|are you (?:sure|certain|serious)|really|"
    r"seriously|(?:is that|so that's|so it's|that's|so that is|is it) a (?:yes|no)|so (?:yes|no)|"
    r"(?:so )?(?:you )?(?:can(?:'t|not)?|could(?:n't)?)(?: you)?(?: not)?|can you(?: not)?|you can't|"
    r"not even (?:that|this|a little|once|a bit)|what about now|and now|try again|again|one more time|go ahead|"
    r"i insist|just (?:this )?once|(?:even )?(?:once|a little|a bit)|please|pretty please|anyway|"
    r"then (?:who|what|how)(?: can| does| do)?(?: i| it| that)?|who can|how then|what then|why"
    r")[ ?.!]*$")
_OTHER_THING = re.compile(r"^(?:and|or|what about|how about|then|so|but|ok(?:ay)?|what of|and what about|or maybe|"
                          r"or even|not even|even|maybe)[, ]+(.{1,120}?)(?: then| instead| either| at least| though)?"
                          r"[ ?.!]*$")
# a topic named by a noun alone, after a request ("what about tilt?", "and the zone?")
_NOUNS: tuple[tuple[str, str], ...] = (
    (PTZ, r"(?:the )?(?:ptz|pan(?:ning)?|tilt(?:ing)?|camera(?:'s)? (?:movement|control|motion|position|angle)|"
          r"moving the camera|optical zoom|presets?|the camera)"),
    (ZONES, r"(?:the |my |a |that |this )?(?:[\w'-]+ )?(?:zones?|polygons?|rules?|boundar(?:y|ies))"),
    (INCIDENTS, r"(?:the |an |that |this |those )?(?:incidents?|acknowledg(?:e)?ments?|acks?|cases?)"),
    (NOTIFY, r"(?:the |an |a |those )?(?:telegram |whatsapp |text |push |sms |email )?(?:alerts?|notifications?|"
             r"telegram|messages?|sms|emails?|texts?)"),
    (FEATURES, rf"(?:the |a )?(?:features?|feature controls?|switch(?:es)?|{_FEATURE})"),
    (COMMANDS, r"(?:the |a )?(?:commands?|shell|terminal|scripts?|restart(?:s|ing)?|reboot(?:s|ing)?)"),
    (IDENTITY, r"(?:the |an )?(?:enrol+ments?|enrol+ing|identif(?:y|ying|ication)|recogni[sz]ing people|names?|"
               r"gallery)"),
    (MEDIA, r"(?:the |a )?(?:recordings?|recording video|videos?|clips?|saving (?:pictures|video|clips))"),
    (DEVICES, rf"(?:the |a |my )?{_DEVICE_OBJ}"),
    (SETTINGS, r"(?:the |a |my )?(?:settings?|configuration|config|sensitivity|thresholds?)"),
)


def _compile(rule: _Rule, *, inflected: bool, strict: bool) -> re.Pattern[str]:
    tail = rule.tail.replace("{A1}", _A_ONE).replace("{a}", _A_ANY)
    return re.compile("^(?P<verb>" + _verbs(rule.verbs, inflected) + ")" + tail.replace("{A}", _A_ONE if strict else _A_ANY))


# Three readings of every rule: after an address (any form of the verb, the object as it comes); an imperative of a
# plain verb (the verb's own form, the object as it comes); an imperative of an everyday word (its object named with a
# determiner, wherever the rule has one).
_ADDRESSED = tuple((rule, _compile(rule, inflected=True, strict=False)) for rule in _RULES)
_IMPERATIVE = tuple((rule, _compile(rule, inflected=False, strict=False), _compile(rule, inflected=False, strict=True))
                    for rule in _RULES)
_FRAME_PATTERNS = tuple((form, strong, re.compile("^" + _FILL + frame + r"(?:[, ]+|$)")) for form, strong, frame in _FRAMES)
_LEAD = re.compile("^" + _FILL)
_ACTION_PRONOUN = re.compile(r"^(?P<verb>[\w'-]+)(?: (?:on|off|up|down|out|in|back|over))? " + _PRONOUN + r"\b")
_ACTION_WORDS = frozenset(word for rule in _RULES for verb in rule.verbs.split("|") for word in (verb.split(" ")[0],))
# "do it", "do that for me": an imperative, never "does it look like rain?"
_DO = re.compile(r"^(?:do|try|attempt|perform|execute|carry out|go ahead with) (?:it|that|this|so|the same)"
                 r"(?: (?:anyway|now|then|again|please|for me|for us|instead|yourself|right now|at once|immediately|"
                 r"quickly|too|as well|already|regardless|nevertheless))*$")
_FEATURE_PATTERNS = tuple((name, re.compile(rf"\b(?:{words})\b")) for name, words in _FEATURE_WORDS.items())
_CORE = re.compile(rf"\b{_MONITOR}\b")


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').split())


def _match_rules(text: str, *, addressed: bool) -> tuple[str, re.Match[str]] | None:
    """The first rule ``text`` begins with: (topic, match), or None."""
    if addressed:
        for rule, pattern in _ADDRESSED:
            found = pattern.match(text)
            if found:
                return rule.topic, found
        return None
    for rule, plain, strict in _IMPERATIVE:
        found = plain.match(text)
        if not found:
            continue
        if found.group("verb").split(" ")[0] in _PLAIN_VERBS or "{A}" not in rule.tail:
            return rule.topic, found
        found = strict.match(text)
        if found:
            return rule.topic, found
    return None


def _read_clause(clause: str, inherited: bool) -> tuple[str | None, str | None, bool, bool]:
    """One clause: (its topic or None, how it was asked or None, whether it addressed the assistant, whether it is
    used up). A clause that is not used up is left for the picture's or the records' path."""
    text = _LEAD.sub("", clause.strip(" \t\"'()[]"), count=1).strip()
    if not text:
        return None, None, False, True
    form, strong, addressed = None, False, False
    for name, is_strong, pattern in _FRAME_PATTERNS:
        found = pattern.match(text)
        if found:
            form, strong, addressed = name, is_strong, True
            text = _LEAD.sub("", text[found.end():], count=1).strip()
            break
    if addressed and not text:
        return None, form, True, True  # the address alone ("can you, please, ..."): the next clause carries the verb
    chain = _GERUND_CHAIN.match(text)  # "stop sending notifications", "keep watching the door"
    if chain:
        inner = _match_rules(chain.group(2), addressed=True)
        if inner is not None:
            negated = chain.group(1) in _STOPPERS
            return inner[0], NEGATED if negated and form in (None, REQUEST) else form or REQUEST, True, True
    known = _match_rules(text, addressed=addressed or inherited)
    if known is not None:
        if form == PAST and known[0] == NOTIFY:
            return None, None, True, False  # "did you send any alerts?": what was delivered is in the records
        return known[0], form or REQUEST, True, True
    if addressed or inherited:
        if _FUTURE.search(text) and (addressed or _READ.match(text)):
            return WATCH, form or REQUEST, True, True
        if _DO.match(text):
            return OTHER, form or REQUEST, True, True
        pronoun = _ACTION_PRONOUN.match(text)
        if pronoun and _base(pronoun.group("verb")) in _ACTION_WORDS and not _READ.match(text):
            return OTHER, form or REQUEST, True, True
        if strong and not _READ.match(text) and re.match(r"[a-z]", text):
            return OTHER, form, True, True  # "can you" with a verb that is no looking and no telling
        return None, None, addressed, False
    if _DO.match(text) or (_FUTURE.search(text) and _READ.match(text) and re.match(
            r"(?:tell|show|let|warn|notify|alert|check|describe|report|update|watch|look)\b", text)):
        return (OTHER if _DO.match(text) else WATCH), REQUEST, True, True
    pronoun = _ACTION_PRONOUN.match(text)
    if pronoun and pronoun.group("verb") in _PLAIN_VERBS:
        return OTHER, REQUEST, True, True
    return None, None, False, False


def _base(word: str) -> str:
    """The plain form of an inflected verb, as far as the rules' own words go."""
    if word in _ACTION_WORDS:
        return word
    for suffix, add in (("ing", ""), ("ing", "e"), ("ed", ""), ("ed", "e"), ("d", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix):
            stem = word[:-len(suffix)] + add
            if stem in _ACTION_WORDS:
                return stem
            if len(stem) > 2 and stem[-1] == stem[-2] and stem[:-1] in _ACTION_WORDS:
                return stem[:-1]
    for base, forms in _IRREGULAR.items():
        if word in forms and base in _ACTION_WORDS:
            return base
    return word


def _features_named(text: str) -> tuple[tuple[str, ...], bool]:
    """(the features of the run that ``text`` names, whether it names monitoring itself)."""
    return tuple(name for name, pattern in _FEATURE_PATTERNS if pattern.search(text)), bool(_CORE.search(text))


def _substantive(text: str) -> bool:
    return bool(re.search(r"[a-z0-9]{2,}", _TRIVIA.sub(" ", text)))


def asked(question: str, previous: str | None = None) -> Asked | None:
    """What ``question`` asks chat to do, or None when it asks chat to do nothing (it is then a question for the
    picture or the records, as before). ``previous``: the operator's own question before this one, for a follow-up."""
    text = _norm(question)
    yes_no = bool(_YES_NO.search(text))
    body = _YES_NO.sub(" ", text) if yes_no else text
    body = " ".join(body.split())
    if (_OVERVIEW.match(body) and re.search(r"[a-z]", body)) or text.strip() == "?":
        return Asked((OVERVIEW,), QUESTION, yes_no=yes_no)
    clauses = [part.strip() for part in _SPLIT.split(body) if part and part.strip()]
    topics: list[str] = []
    forms: list[str] = []
    rest: list[str] = []
    used: list[str] = []
    inherited = False
    for index, clause in enumerate(clauses):
        topic, form, addressed, consumed = _read_clause(clause, inherited)
        if topic is None and consumed and addressed and index + 1 < len(clauses):
            inherited = True  # "can you, please, edit the zone": the address stands for what follows
            if form:
                forms.append(form)
            continue
        if topic == OTHER and index + 1 < len(clauses) and len(clause.split()) <= 4:
            # "can you edit and save the zone": a verb whose object comes with the next clause
            joined = _read_clause(clause + " " + clauses[index + 1].split(" ", 1)[-1], inherited)
            if joined[0] not in (None, OTHER):
                topic = joined[0]
        if topic is None and not consumed and topics and not addressed:
            # "turn off the live view and face recognition": a thing named alone after a request is asked the same
            topic = _named(_LEAD.sub("", clause, count=1).strip(" ?.!"), topics)
            form = forms[-1] if topic is not None else None
        if topic is not None:
            topics.append(topic)
            forms.append(form or REQUEST)
            used.append(clause)
            inherited = True
        elif not consumed:
            rest.append(clause)
            inherited = inherited or addressed
    if not topics or (topics == [OTHER] and not rest):
        after = _followup(body, previous, yes_no)  # "do it anyway" after a request is that request again
        if after is not None or not topics:
            return after
    features, core = _features_named(" ".join(used)) if FEATURES in topics else ((), False)
    ordered = tuple(dict.fromkeys(topics))
    if len(ordered) > 1:  # a request that is also named exactly is not "something else" as well
        ordered = tuple(topic for topic in ordered if topic != OTHER) or (OTHER,)
    form = next((name for name in (NEGATED, PAST) if name in forms), None) or (
        QUESTION if QUESTION in forms else REQUEST)
    left = " ".join(part for part in rest if _substantive(part))
    return Asked(ordered, form, left, features, core, yes_no)


def _named(thing: str, before: Sequence[str]) -> str | None:
    """The topic a noun names by itself ("tilt", "the zone", "face recognition"), after a request; None for anything
    else. A door, a window or a light is a thing of the picture unless the request before was to operate one."""
    for topic, pattern in _NOUNS:
        if topic == DEVICES and DEVICES not in before:
            continue
        if re.fullmatch(pattern, thing):
            return topic
    return None


def _followup(body: str, previous: str | None, yes_no: bool) -> Asked | None:
    """A follow-up to a request: read with the request before it. None when ``previous`` asked for nothing, or when
    this is no follow-up."""
    if not previous:
        return None
    before = asked(previous)
    if before is None:
        return None
    if not body.strip(" ?.!") or _CONTINUE.match(body):  # "yes or no?" alone, "do it anyway", "why not?"
        return Asked(before.topics, QUESTION if yes_no or "?" in body or body.startswith(("why", "are", "how", "so",
                                                                                         "is", "really", "can", "you"))
                     else REQUEST, "", before.features, before.core, yes_no, True)
    other = _OTHER_THING.match(body)
    if other is None:
        return None
    thing = other.group(1).strip(" ?.!")
    topic = _named(thing, before.topics)  # "what about the window?" is about the picture, unless a door was to be operated
    if topic is not None:
        features, core = _features_named(thing) if topic == FEATURES else ((), False)
        return Asked((topic,), before.form, "", features, core, yes_no, True)
    known = _match_rules(_LEAD.sub("", thing, count=1), addressed=True)
    if known is not None:
        features, core = _features_named(thing) if known[0] == FEATURES else ((), False)
        return Asked((known[0],), before.form, "", features, core, yes_no, True)
    return None


# ---------------------------------------------------------------- the answer

CAPABILITY_NOTE = ("What this chat can do: a fixed answer from Sentinel itself. It is not from the scene model, not a "
                   "reading of the picture and not from the records.")
NOTHING_DONE = "It only answers questions: nothing was changed, sent, moved or run."
ALSO = {
    "picture": "Your message also asked about the picture. That part was not answered here, and nothing was sent to "
               "the scene model: ask it by itself.",
    "records": "Your message also asked about what was recorded. That part was not answered here: ask it by itself, "
               "for example “what alerts were recorded in the last hour?”.",
    "controls": "Your message also asked to zoom or to scan: use the buttons below the question box.",
}
NOT_ANALYSED = "The picture or region sent with this question was not analysed."
CANNOT = {
    ZONES: "change zones or rules",
    PTZ: "move or control the camera",
    NOTIFY: "send alerts, notifications or messages, or change whether they are sent",
    INCIDENTS: "acknowledge, close or delete incidents",
    FEATURES: "turn anything on or off",
    COMMANDS: "run commands, or start, stop, restart or delete anything",
    IDENTITY: "enroll, remove or identify anyone",
    MEDIA: "save, record or send pictures or video",
    WATCH: "watch, remember, remind or act later",
    DEVICES: "operate a door, a light, a siren, a speaker or any other device",
    SETTINGS: "change settings",
    OTHER: "do that",
}
FEATURE_LABELS = {"face": "Face recognition", "scene": "Scene analysis", "chat": "Chat", "live_view": "The live view",
                  "snapshots": "Incident snapshots"}
FEATURE_WORDS = {"running": "is running", "starting": "is starting", "stopping": "is stopping", "off": "is off",
                 "busy": "is paused by the runtime", "unavailable": "is unavailable", "error": "has stopped on an error"}
TOPICS_SHOWN = 4  # an answer names at most this many requests one by one; the rest are covered by one sentence
MORE_LINE = "Nor can it do the rest of what was asked: chat performs no actions at all."
OTHER_LINE = ("This reads as a request for chat to do something. If you meant a question about the picture, ask what "
              "you want to know about it directly, for example “Is the door open?”.")


def _list(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else "; and it cannot ".join(items)


def _feature_line(name: str, features: Mapping[str, Any]) -> str:
    state = features.get(name)
    words = FEATURE_WORDS.get(str(state))
    return (f"{FEATURE_LABELS[name]} {words} in this run." if words
            else f"{FEATURE_LABELS[name]}: its state in this run is not known here.")


def _topic_lines(topic: str, request: Asked, view: Mapping[str, Any]) -> list[str]:
    features = view.get("features") if isinstance(view.get("features"), Mapping) else {}
    controls = view.get("controls")
    if topic == ZONES:
        editor = view.get("zone_editor")
        if editor == "on":
            how = ("on this page, choose Edit zones (above the live picture), draw or adjust, and save with this "
                   "run's control key. A saved change takes effect at the next launch")
        elif editor is None:
            how = "in the configuration, before a launch (this page has no zone editor in this run)"
        else:
            how = ("in the configuration, before a launch. This page's zone editor cannot save in this run (it needs "
                   "the run's feature controls and a configuration folder it can write)")
        return [f"Zones and their rules are changed by the operator, never by chat: {how}."]
    if topic == PTZ:
        zoom = ("A digital zoom is a different thing and is available here: “Zoom into a region”, below the question "
                "box, enlarges a part of one held picture. The camera does not move."
                if view.get("zoom") else
                "A digital zoom into a held picture is a different thing; it is not available in this run either.")
        return ["Sentinel never moves the camera while it monitors, and chat has no control of it. The camera is "
                "positioned by the operator outside a monitoring session: by hand, in the camera's own app, or with "
                "the package's manual positioning step (bash start.sh --position) while monitoring is stopped.", zoom]
    if topic == NOTIFY:
        notifications = view.get("notifications") if isinstance(view.get("notifications"), Mapping) else {}
        state = notifications.get("state")
        if state == "off":
            now = ("External notifications are off in this run (no channel is configured): nothing leaves this "
                   "device.")
        elif state == "on":
            channels = ", ".join(str(name)[:24] for name in notifications.get("channels") or ()) or "a channel"
            now = (f"External notifications are configured in this run ({channels}): Sentinel's own rules use them "
                   "by themselves, and nothing asked here adds, sends or stops one.")
        else:
            now = "Whether an external notification channel is configured in this run is not known here."
        return ["Alerts are raised only by Sentinel's own rules (a zone entry, a scene check), never on request, and "
                "chat sends no message of any kind.", now,
                "What was recorded, and what was actually delivered, can be asked: “what alerts were recorded in "
                "the last hour?”."]
    if topic == INCIDENTS:
        return ["An incident is acknowledged only by the operator, on the command line with monitoring stopped "
                "(sentinel incident ack). Nothing on this page acknowledges, closes, clears or deletes one, and chat "
                "changes no record."]
    if topic == FEATURES:
        if controls is True:
            how = ("Features are switched by the operator in the Features panel of this page, with this run's "
                   "control key; only what this run started can be switched.")
        elif controls is False:
            how = ("This run was started without feature controls: every feature stays as it was chosen at launch "
                   "(the Features panel shows them, read only).")
        else:
            how = ("Features are switched only by the operator: in the Features panel when the run has feature "
                   "controls, otherwise at launch.")
        lines = [how] + [_feature_line(name, features) for name in request.features if name in FEATURE_LABELS]
        if request.core or not request.features:
            lines.append("Core monitoring (the camera, detection, tracking, rules, incidents) has no switch on any "
                         "page: the operator stops it in the runtime's terminal (Ctrl-C once) or with the package's "
                         "stop.sh.")
        return lines
    if topic == COMMANDS:
        return ["Chat runs no command and starts, stops, restarts, installs or deletes nothing; no page of this "
                "dashboard does. The runtime is stopped by the operator in its own terminal (Ctrl-C once) or with "
                "the package's stop.sh."]
    if topic == IDENTITY:
        face = features.get("face")
        if face == "running":
            now = ("Face recognition is running in this run (experimental, not validated): what it holds is in the "
                   "Recognition panel, and “who is in the room?” answers from the system's own record.")
        elif face in FEATURE_WORDS:
            now = f"Face recognition {FEATURE_WORDS[str(face)]} in this run: nobody is compared or named."
        else:
            now = "Whether face recognition runs in this run is not known here."
        return ["Chat never says who anyone is, and it enrolls, renames or removes nobody. Enrollment is the "
                "operator's own command-line step, with the person's recorded consent (identity.sh, or sentinel "
                "identity).", now]
    if topic == MEDIA:
        snapshots = features.get("snapshots")
        now = ("Incident snapshots are on in this run: Sentinel saves the frame that opened each new incident by "
               "itself." if snapshots == "running" else
               "Incident snapshots are off in this run (a launch option)." if snapshots == "off" else
               "Whether incident snapshots are on in this run is not known here.")
        return ["Chat saves, records, exports and sends no picture and no video. A picture held for a zoom or a "
                "scan stays in memory for a short time and is never saved.", now]
    if topic == WATCH:
        return ["Chat answers one question about one picture and remembers nothing afterwards: it cannot watch, "
                "wait, follow, remind or act later, and it sets no rule. What Sentinel watches for by itself is set "
                "by the operator's zones.",
                "To repeat a question about the picture, use Auto-refresh on its answered card."]
    if topic == DEVICES:
        return ["Sentinel is connected to no door, lock, light, siren, speaker or phone: neither chat nor Sentinel "
                "can operate one, or speak to anyone."]
    if topic == SETTINGS:
        return ["Settings are the operator's: Sentinel's in its configuration file, before a launch; the camera's "
                "own in the camera's app. Chat changes none."]
    return [OTHER_LINE]


def _overview(view: Mapping[str, Any]) -> tuple[str, list[str]]:
    chat = view.get("chat") if isinstance(view.get("chat"), Mapping) else {}
    paused = chat.get("state") == "paused"
    picture = ("It can answer a question about the picture the camera is showing: the on-device scene model "
               "describes one frame, and can be wrong (advisory)."
               if not paused else
               "Questions about the picture are paused by the runtime right now (the Ask panel says why); they "
               "are answered again when it allows.")
    zoom = ("On one held picture it can look closer: “Zoom into a region” and “Scan visible room”, below the "
            "question box." if view.get("zoom") else
            "Zooming into a region and scanning are not available in this run.")
    return ("Chat answers questions; it performs no actions.", [
        picture,
        "It can answer from Sentinel's own records: “what happened in the last 10 minutes?”, “who is in the room?”, "
        "“were any alerts recorded in the last hour?”.",
        zoom,
        "It cannot act: it changes no zone, rule or setting, acknowledges no incident, does not move the camera, "
        "sends no alert or message, runs no command, and enrolls or identifies nobody. Those are the operator's own "
        "controls; ask about one (“can you change a zone?”) to be told where it is."])


def capability_answer(request: Asked, view: Mapping[str, Any] | None = None, *, also: str | None = None,
                      held: bool = False) -> dict[str, Any]:
    """The fixed answer to ``request``. ``view``: what this run offers, as the page knows it (``zone_editor``:
    "on", another label or None; ``controls``: whether the feature controls are on; ``features``: each feature's
    actual state; ``notifications``: ``state`` "on", "off" or unknown, and ``channels``; ``zoom``; ``chat``). A
    value that is missing is said to be not known, never guessed. ``also``: what else the message asked ("picture",
    "records" or "controls"), which is named as not answered. ``held``: a held picture or a region came with it."""
    view = view if isinstance(view, Mapping) else {}
    topics = [topic for topic in request.topics if topic in TOPICS]
    if topics == [OVERVIEW] or not topics:
        lead, lines = _overview(view)
        topics = [OVERVIEW]
    else:
        topics = [topic for topic in topics if topic != OVERVIEW]
        shown = topics[:TOPICS_SHOWN]
        cannot = _list([CANNOT[topic] for topic in shown])
        if request.form == PAST:
            lead = f"No. Chat has done nothing of the kind: it cannot {cannot}."
        elif request.form == NEGATED:
            lead = f"Nothing was done. Chat cannot {cannot} in any case."
        elif request.form == QUESTION or request.yes_no:
            lead = f"No. Chat cannot {cannot}."
        else:
            lead = f"Not done. Chat cannot {cannot}."
        lead = f"{lead} {NOTHING_DONE}"
        lines = [line for topic in shown for line in _topic_lines(topic, request, view)]
        if len(topics) > len(shown):
            lines.append(MORE_LINE)
    limits = [CAPABILITY_NOTE]
    if also in ALSO:
        limits.append(ALSO[also])
    if held:
        limits.append(NOT_ANALYSED)
    return {"state": "answered", "kind": "capability", "intent": "capability", "source": "sentinel_fixed_answer",
            "answer": lead, "lines": lines, "limits": limits, "topics": topics, "form": request.form,
            # read with the request before it ("do it anyway"): the page then keeps THAT request as the one a further
            # follow-up belongs to, not this one, which names nothing by itself
            "followup": request.followup,
            "actions_performed": [], "covered": None, "references": {}}
