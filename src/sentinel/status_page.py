"""Loopback-only status page for ``sentinel run`` (D-2; demo only): read only, except advisory chat (D74) and, in a run
with ``--feature-controls``, the operator's feature controls (D99), each refused unless it comes from this page.

It stands in for V2-17/V2-18 at the Oct 20 demo and replaces neither: there are
no sessions, roles, API or media. It is reached over an SSH port forward.

- **Loopback only.** It binds 127.0.0.1 and nothing else; any other host is
  refused before a socket is opened. Requests must name 127.0.0.1 or localhost
  with the page's port in their Host header, so a web page on another origin
  cannot read it through DNS rebinding.
- **Read only.** GET ``/`` (HTML), GET ``/status.json``, and one incident's
  detail at GET ``/incidents/<id>`` (HTML) and ``/incidents/<id>.json``. Every
  other method is refused. The
  database is read through a new read-only SQLite connection per request
  (``connect_reader``), in one short read transaction, so the page never
  writes, migrates or holds the writer's lock.
- **Live view (D69; only with ``sentinel run --live-preview``).** The main
  page shows the newest frame the runtime already reads, with its state
  (live, stale, offline, starting), its age and its ingest time, and a
  picture only while that frame is live, at GET ``/preview/<epoch>-<seq>.jpg``
  (``live_preview``). The picture refreshes with the page. At most
  MAX_PICTURE_RESPONSES pictures are sent at once.
- **A page that stops updating claims nothing current (D71).** Every claim
  that something is current (the page itself, the runtime's healthy state,
  LIVE, the picture) is shown only for PAGE_CURRENT_S, by CSS alone; after
  that the page says it is NOT CURRENT and shows the runtime's report as last
  reported, dimmed. The claims are hidden unless the animation shows them, so
  a browser that runs no CSS animation never shows them.
- **In-place updates (D73).** The pages never reload themselves. Their one
  script (``SCRIPT_PATH``, same origin) polls ``/status.json?page=1`` every
  REFRESH_S (``/incidents/<id>.json?page=1`` every DETAIL_REFRESH_S): the
  status plus the page's regions, rendered here by the same functions the
  page embeds, numbered by server instance and sequence (``marker``). It
  places only changed fragments, keyed, so focus, expanded sections, the
  selected incident, scroll and the theme are kept; it restarts the watchdog
  only after a valid, newer document, and counts its window from when that
  document's request was sent, so a delayed answer is current for less time
  and a late one not at all. The live picture is loaded and decoded before
  it replaces the shown one, never blanks, has its own timer, and when no
  newer one can be shown the last stays, dimmed and marked as an old frame
  with its time. Without script a page is read-only: it shows what was
  generated and turns NOT CURRENT after the window (the window then counts
  from when the page is shown); reloading updates it.
- **Incident snapshot (D70; saved only by ``sentinel run --snapshots``).**
  The incident page shows the frame the opening observation came from, its
  identity, ingest time and time quality, with GET
  ``/incidents/<id>/snapshot.jpg`` (inline) and ``/incidents/<id>/snapshot/download``
  (attachment). A file is served only by incident ID: its name must be the
  one derived from that ID, it is opened inside the data directory's
  ``snapshots`` folder without following links or blocking, and its size and
  SHA-256 must match the row. A missing, pruned or altered snapshot is stated
  as such, and never replaced by another frame.
- **Styling (D72).** Named colour tokens from five reference colours, light
  and dark themes (the browser's preference, or ``?theme=light|dark``, one of
  two exact values, kept in every link), states shown by a text label and an
  icon as well as colour, incidents beside the live view on wide screens and
  below it on narrow ones, technical provenance behind expandable sections.
  Self-hosted (``sentinel.web``): the stylesheet is inlined in each page, so the
  watchdog rules always arrive with their markup, and the CSP allows it by its
  SHA-256 and no other inline style. Green is used for current claims only.
  Camera frames and snapshots are never filtered or recoloured.
- **Feature controls (D99; only with ``sentinel run --feature-controls``).** POST ``/features/unlock`` and
  ``/features`` pause and resume what the run started (features.FeatureControls; the runtime loop applies each change
  and reports the actual state). Besides everything POST /chat needs from this page, each carries the operator's
  control key, which the runtime writes to its data directory's CONTROL_KEY_NAME file (0600) and never prints, logs
  or puts in a page: reaching the page through the SSH tunnel authorizes nothing. Payloads are exact; KEY_FAILURES_ALLOWED
  wrong keys within KEY_FAILURE_WINDOW_S lock every control for KEY_LOCKOUT_S; refusals are counted, never echoed. Chat
  has no way to reach them.
- **Advisory chat (D74; only with ``sentinel run --chat``).** POST ``/chat``
  asks the admitted scene model about the newest live frame, and GET
  ``/chat/<job>`` reads its answer; both are this page's only non-GET route
  and its only route that is not plain reading. A POST must come from this
  page: the loopback Host, an Origin of exactly this origin (and
  Sec-Fetch-Site same-origin when sent), a JSON body of at most
  CHAT_MAX_BODY bytes with a Content-Length, and the token this server put in
  its page (both chat routes); OPTIONS stays refused, so no cross-origin
  preflight can pass. Chat is advisory (``sentinel.scene.chat``). It is
  admitted only by the runtime's own decision (``scene.chat_admission``:
  a record of this build for the very setup the run is, or the owner's
  one extension of such a record to this build); the page says
  "Visual chat · Supported" for that statement alone, while the approved
  setup is in effect, and never from a flag, the Features block or its
  own state. Where the statement names the extension the page says
  "Supported by extension" and that this build was not retested live,
  never the plain word. Otherwise chat is unavailable and says which setup is
  pending, except in a guarded validation run (``--chat-validation``,
  D77), which says so.
- **Bounded connections.** At most MAX_CONNECTIONS at once (more get 503 and
  are closed); each connection's reads and writes time out after
  HANDLER_TIMEOUT_S, and its kernel send buffer is fixed, so a slow or
  stalled browser holds one thread for a bounded time and never touches the
  runtime loop. Connection errors are counted, never printed.
- **What it shows.** Component readiness, capture and reconnect state, video
  freshness, processing rates, degradation reasons, recent incidents and
  delivery state. Delivery separates *queued* (never attempted), *attempted*
  (sent at least once, not confirmed: retrying or in flight), *delivered* (the
  provider confirmed it) and *failed* (dead-lettered, needs an operator).
  *Ambiguous* marks rows the provider may have accepted although that was not
  confirmed.
- **Incident detail** (guide ch. 15's evidence times, rule reason, VLM summary,
  clip availability, acknowledgment and delivery attempts). It shows the rule
  observations with their source times, track, stream epoch and frames; the
  lifecycle transitions; the worker evidence that annotated the incident, with
  the applicability it was routed with on arrival (only ``current`` could have
  changed live state; anything else is history for this incident only, V2-28);
  and each alert row with its attempts. Every list is bounded (the latest
  rows, with the total). It shows whether, when and by whom the incident was
  acknowledged, but has no acknowledge action: that is ``sentinel incident
  ack``, run while monitoring is stopped (D68). There is no clip: the page says
  so instead of hiding it.
- **Zone entries on the overview (beta.2 incident analytics, increment 1).** A case of a zone rule states, in the
  dashboard's list and on its own page, what its stored rule observations say (``incidents.entries``): how many
  qualifying entries it holds (distinct episodes; two entries that share a case stay two), when each began, the
  measured time in the zone, and how it ended: seen leaving, still in the zone, or with the departure unknown and why
  (lost video, a reconnect, a lost track, a record that ends). It appears when the rule's observation is recorded, at
  the case's own severity, and changes as later observations arrive. A case asks for review only when nobody has
  acknowledged it and an entry's departure is unknown: the page names that question. Nothing is notified for it: the
  channels keep the incident service's policy. The plain ``/status.json`` carries the same facts as numbers, times
  and fixed labels (``incidents.recent[].entries``, ``incidents.zones``, ``incidents.review``).
- **Detector health (beta.2 S11).** A period in which person detection could not report on arriving video is one
  health incident, kept on the device (``incidents.health``). Its case states, in the list and on its page, the
  measured time without a usable result, when it began and how it stands (failing or reporting again at the last
  report, ended after a stable recovery, cut short by a stop, or with no end recorded); the health panel states the
  detector's failures in this run, brief ones included. The plain ``/status.json`` carries the same facts as numbers,
  times and fixed labels (``components.detector.health``, ``incidents.recent[].health``).
- **Earlier runs (beta.2 phase 2; only with ``sentinel run --earlier-runs DIR``).** The personal-beta package keeps
  one records folder per launch, each with its own database (``RunRecords``). The dashboard lists the latest incidents
  of the earlier runs under their own heading, apart from this run's, and their pages open here, so that a case can be
  found again after a restart; every incident's page then names the run that recorded it (its records folder). An
  earlier run's database is only read, in a way that leaves nothing behind in its folder (``connect_finished``). The
  plain ``/status.json`` is unchanged: it reports this run.
- **What it never shows.** Credentials, tokens, chat IDs, stream URLs, hosts,
  exception text, or any image other than the live view's current picture. The runtime snapshot holds numbers and fixed
  labels only; stored delivery errors were redacted when written; every value
  is HTML-escaped. Stored payloads are shown only as fields of a contract this
  build validates (zone and hazard observations, scene evidence); the details
  of any other evidence kind, identity evidence included, are not shown.
  Responses are not cached and may not be framed.

A standard-library HTTP server; the stored contracts are validated with the
project's pydantic models. No new dependency; portable.
"""

from __future__ import annotations

import functools
import base64
import hashlib
import hmac
import html
import itertools
import json
import os
import re
import secrets
import socket
import sqlite3
import stat
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from .contracts import Evidence, EvidenceStatus, SourceTimeQuality
from . import face_rows
from .incidents import entries as zone_entries
from .incidents import health as detector_health
from .incidents.service import UNRESOLVED, latest_acknowledgment
from .incidents.snapshots import SNAPSHOT_DIR, SnapshotPolicy, file_name as snapshot_file_name
from .live_preview import STREAM_WAIT_S, LivePreview, PreviewPicture, frame_facts, parse_token, time_label
from .rules.scene_hazard import FIRE_SMOKE_CANDIDATE, HazardCandidate
from . import framing
from .rules import zones as zone_rules
from .rules.zones import ZONE_KINDS, ZoneObservation
from .config import (
    ConfigError,
    ZonesProblem,
    compose_zones,
    load_with_zones,
    saved_zones_path,
    zones_digest,
    zones_folder_problem,
)
from .config import save_zones
from .zone_overlay import frame_token, line_shown, marks_of_held
from .zone_overlay import saved as saved_zones
from .chat_evidence import guide_answer, recorded_answer
from .scene.chat import ADVISORY, CHAT_MAX_BODY, CHAT_MAX_QUESTION, ChatRequestError, parse_chat_request
from .scene.chat_admission import CHAT_PROFILES, EXTENSION_ID, NOT_IN_EFFECT, RECORD_ID, ChatProfile
from .scene.chat_admission import extension_says, registry_extensions
from .scene.chat_capability import capability_answer
from .scene.chat_routing import CAPABILITY, GUIDES, HISTORY, VISUAL, Route, route
from .scene.roi import SCAN_DEADLINE_S
from .scene.report import SceneReport
from .scene.state import SCENE_STATE_KIND
from .incidents import recovery as queue_recovery
from .storage import spool as observation_queue
from .storage import write_health
from . import guard_notice as guard_notices
from .storage.database import connect_reader
from .web import GRAIN, GRAIN_PATH, SPRITE, TAB_ICON, csp_hash, head_script, icon, script, stylesheet
from .web.palettes import DEFAULT_PALETTE, PRESETS

LOOPBACK_HOST = "127.0.0.1"
MAX_INCIDENTS = 20
# Beta.2 phase 2 (``sentinel run --earlier-runs``): the incidents of an installation's earlier runs, each in its own
# records folder. The latest folders by name (the package's launcher names them by their start, in UTC) and, of their
# incidents, the latest. A folder's name, which the launcher shows the tester ("records: ..."), names its run.
MAX_EARLIER_RUNS = 20
MAX_EARLIER_INCIDENTS = 20
RUN_NAME = re.compile(r"obs-\d{8}T\d{6}Z")  # the launcher's records folders; any other, a copy among them, is not read
EARLIER_COLUMNS = ("incident_id", "kind", "zone_id", "severity", "status", "title", "first_observed_utc",
                   "last_observed_utc", "created_utc")
EARLIER_READ = (*EARLIER_COLUMNS, "last_boot_id", "last_mono_ns")  # the last two for the cases' zone entries only
EARLIER_NOTE = (f"Incidents that this installation's earlier runs recorded, each run in its own records folder: the "
                f"latest {MAX_EARLIER_INCIDENTS} from the latest {MAX_EARLIER_RUNS} runs. They are read only; each opens "
                "its page, which names the run that recorded it. A case of an older run still opens from its address. "
                "Runs with face recognition, or with visual chat as a validation run, are validation runs, kept "
                "apart: a monitoring run lists only monitoring runs, and a validation run only validation runs.")
# Review R7: which history a run's records belong to. A run with face recognition or visual chat (the guarded
# --face-validation and --chat-validation runs) is a validation run; every other run is a monitoring run (beta.2
# fix16: also a run whose chat a qualification record of the build admits, which needs no --chat-validation; beta.2
# fix19: when it has no face recognition, setup A. A run with face recognition is a validation run whatever admits
# its chat: a launcher's record that names face recognition among what it launched, or setup B, is read as a
# validation run's whatever its history line says. That rests on the record: a record that states neither, and a
# folder with no launcher's record at all (as a run started by hand leaves), are read as before). Each run
# lists, and opens, only the earlier runs of its own history. Which one a run was is read from the launcher's own
# record beside its data directory (LAUNCH_RECORD): this revision's "history=" line; for a run of an earlier revision,
# what that record already says ("features_launched=", written for every launch but the full selection; a record
# without it, as beta.1's and the full selection's, is a validation run's). A folder without the launcher's record
# (a plain file, never a link) is not the launcher's, and is read as before.
HISTORY_MONITORING, HISTORY_VALIDATION = "monitoring", "validation"
LAUNCH_RECORD = "launch.txt"
HISTORY_STAT_SETTLE_NS = 2_000_000_000  # a freshly rewritten marker can share its predecessor's filesystem timestamp
LAUNCH_KIND = "kind=live_observation_validates_nothing"  # the first line every revision of the launcher writes
STAMPED_ID = re.compile(r"inc-(\d{8}T\d{6}Z)-[0-9a-f]{12}")  # incidents.service: the second it was recorded, in UTC
MAX_DELIVERIES = 30
REFRESH_S = 2
# Incident detail. IDs with '.' or ':' (allowed by the contracts) get no page; generated IDs never have them.
INCIDENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
INCIDENT_PATH = re.compile(r"/incidents/(?P<id>[A-Za-z0-9][A-Za-z0-9_-]{0,127})(?P<json>\.json)?")
DETAIL_REFRESH_S = 10
PREVIEW_PATH = re.compile(r"/preview/(?P<token>[0-9]{1,9}-[0-9]{1,12})\.jpg")
LIVE_FRAME_PATH = "/live/frame"  # D75: the player's pictures, one per request (needs this server's token)
# Beta.2 S3: the zones as they are saved and the points their rules test, shown by the page itself. The page's
# documents carry the configured zones (``zones``; never the plain /status.json), and a picture asked for with
# ``zones=1`` carries its marks in this header (zone_overlay.ZoneView.marks, as JSON): the published person boxes of
# its frame and, for each, the point each enabled zone's rule tests and whether it is in the zone. Bounded.
ZONE_MARKS_HEADER = "X-Zone-Marks"
ZONE_MARKS_MAX = 8000  # characters; people beyond it are left out and counted ("more")
ZONE_MARKS_WAIT_S = 0.15  # the longest a picture waits for its own frame's tracking result (zone_overlay.MARKS_WAIT_S)
# Beta.2 S3, the editor: POST /zones saves the editor's list as the zones of the next launch (config.save_zones: a
# file beside the configuration file, which is never written). It needs what the feature controls need (this page,
# the operator's key) and exists only with them. A run never changes the zones it started with. While the editor is
# open, a picture's request can carry its draft (ZONE_DRAFT_HEADER: JSON {"n": the draft's number, "zones": the list
# as POST /zones takes it}); the marks are then made for the draft, by the same functions, and carry that number and
# what the zone validator says of the draft. Nothing of a draft is kept.
ZONES_PATH = "/zones"
ZONES_MAX_BODY = 32768
# The editor can hold a frame while a zone is drawn on it (the picture and its marks stay that frame's, in the page's
# memory; nothing is saved). The device keeps a frame's people only for a few seconds, so for a held frame the page
# sends back the boxes the device gave it with that frame, with the draft: POST /zones/preview answers with the marks
# made for them, by the same functions (zone_overlay.marks_of_held). It computes and keeps nothing; it needs this page
# (the token, the origin), not the operator's key.
ZONES_PREVIEW_PATH = "/zones/preview"
ZONES_PREVIEW_MAX_BODY = 24576
# Beta.2 doorway batch (items 2 and 4): the short trail of measured foot points the runtime keeps in memory
# (framing.FootTrail), read for the page. Its guidance is part of the page's zones document (framing.guidance: are
# the samples at a picture edge, were boxes cut off, does a zone decide by a few pixels). While the editor is open,
# POST /zones/calibration answers with the samples themselves and how many lie inside each active zone and inside
# each zone of the draft it was sent, by the rule's own test: spatial inclusion only, never dwell, a prediction or a
# schedule. POST /zones/calibration/clear empties the trail on the operator's word (the camera was moved). Both
# need this page (the token, the origin) and its zone editor, not the operator's key; they keep, save and connect
# to nothing.
ZONES_CALIBRATION_PATH = "/zones/calibration"
ZONES_CALIBRATION_CLEAR_PATH = "/zones/calibration/clear"
ZONES_CALIBRATION_MAX_BODY = 12288
ZONE_DRAFT_HEADER = "X-Zone-Draft"
ZONE_DRAFT_MAX = 9000
ZONE_SAVES_PER_MINUTE = 20
ZONES_NONE = "Person tracking is active. No alert zones are configured."  # the decision's sentence, as the page reads
TRACKING_ACTIVE, NO_ZONES = "Person tracking is active.", "No alert zones are configured."
TRACKING_WAS = "Person tracking was active at the last report."  # once the page is not current (D71)
ZONE_POINTS = {"bottom_center": "the bottom centre of a person's box (the foot point)",
               "center": "the centre of a person's box"}
ZONES_NOTE = ("These are the zones this run loaded when it started; they do not change while it runs. Corners are in "
              "fractions of the picture, x to the right, y downwards. A zone's rule counts a person while the point it tests is inside the polygon, "
              "on frames the person was detected on, once the track is confirmed, and during the zone's schedule if "
              "it has one. A box that reaches the bottom edge of the picture has its bottom centre on that edge, "
              "which is outside every zone that tests that point, the whole view included.")
ZONES_SHOW = ("Zones, above the picture, draws them over the live picture with each tracked person's box and the "
              "point tested, placed by the same fractions at whatever size the picture is shown.")
ZONES_NEXT_SAME = "Next launch: the same zones as now."
ZONES_NEXT_LATER = ("This run keeps the zones it started with; the zones below take effect the next time Sentinel is "
                    "launched (stop it, then start it again).")
ZONE_EDGE_NOTE = ("A person whose box is cut off by the bottom edge of the picture is in no zone that tests the bottom "
                  "centre, the whole view included: keep a zone's lower edge above the picture's.")
ZONE_NO_REMOVE = ("A zone that is saved cannot be removed here: disable it, or redraw and rename it. To start again from "
                  "the configuration file's own zones, delete the saved zones file while Sentinel is stopped.")
MAX_STREAM_REQUESTS = 4  # live picture requests at once, for every viewer together (each holds one connection)
PAGE_CURRENT_S = 5  # current claims are shown only this long after the browser shows the page (D71; CSS only)
PREVIEW_OFF = {"enabled": False, "state": "off",
               "reason": "the live view is off; start sentinel run with --live-preview to show it"}
PREVIEW_STARTING = {"enabled": True, "state": "starting", "reason": "the runtime is starting"}
SNAPSHOT_PATH = re.compile(
    r"/incidents/(?P<id>[A-Za-z0-9][A-Za-z0-9_-]{0,127})/snapshot(?P<kind>\.jpg|/download)")
SNAPSHOT_COLUMNS = (
    "observation_id", "state", "reason", "stream_epoch", "frame_seq", "ingest_utc", "source_time_quality", "width",
    "height", "file_name", "bytes", "sha256", "recorded_utc", "pruned_utc",
)
SNAPSHOT_POLICY = SnapshotPolicy()  # what `sentinel run --snapshots` uses; shown on the page
SNAPSHOT_NONE = (
    "none recorded for this incident: snapshots are saved only by sentinel run --snapshots, for the observation that "
    "opens an incident, and none is left if the runtime stopped before saving it"
)
SNAPSHOT_REASONS = {
    "frame_not_retained": "the frame it came from was no longer held when the incident was recorded",
    "too_many_waiting": "more frames were waiting with unrecorded observations than the limit",
    "queue_full": "the snapshot writer's queue was full",
    "frame_identity_mismatch": "the held frame was not the one the observation came from",
    "incident_id_not_file_safe": "the incident ID cannot name a file",
    "too_large": "the picture was larger than the limit",
    "free_space_reserve": "saving it would have left less free space than the reserve",
    "retention_failed": "older snapshots could not be deleted to make room",
    "unsupported_pixel_format": "the frame's pixel format cannot be encoded",
    "retention_age": "older than the retention period",
    "retention_quota": "the oldest, deleted to stay within the quota",
    "snapshots_off": "snapshots were turned off in Features when this incident was recorded",  # D99
}
SNAPSHOT_NOTE = (
    f"A snapshot is the frame the observation that opened the incident came from, never a later one. Snapshots are "
    f"kept for {SNAPSHOT_POLICY.retention_s / 86400:g} days; the oldest are deleted first beyond "
    f"{SNAPSHOT_POLICY.quota_bytes / 1e6:g} MB or {SNAPSHOT_POLICY.max_count} snapshots, and none is saved while free "
    f"space would fall below the greater of {SNAPSHOT_POLICY.reserve_min_bytes / 1e9:g} GB and "
    f"{SNAPSHOT_POLICY.reserve_fraction:.0%} of the volume. They are private files (0600) in the data directory's "
    "snapshots folder, never in the repository."
)
MAX_CONNECTIONS = 16
MAX_PICTURE_RESPONSES = 2
HANDLER_TIMEOUT_S = 10.0  # per connection: a request must arrive, and each response be written, within this
SEND_BUFFER_BYTES = 262_144
MAX_EVIDENCE = 50
MAX_TRANSITIONS = 20
MAX_ANNOTATIONS = 20
MAX_INCIDENT_DELIVERIES = 10
MAX_ATTEMPTS = 10  # per alert row
MAX_LATER_INCIDENTS = 5
ACKNOWLEDGE_HOW = (
    "this page is read only (D45): stop monitoring, run `sentinel incident ack --data-dir DIR ID`, then start it "
    "again (monitoring is interrupted meanwhile; D68)"
)
CLIP_UNAVAILABLE = "none: event clips are not implemented yet (V2-21)"
UTC_TEXT = "%Y-%m-%dT%H:%M:%S.%fZ"  # incidents.service.utc_text
STALE_SNAPSHOT_S = 5.0  # an older runtime snapshot means the loop is not updating
SECURITY_HEADERS = {  # Content-Security-Policy is added per response: it names the inline stylesheet's hash
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
TAB_ICON_PATH = "/assets/icon.svg"
CHAT_PATH = "/chat"
ZOOM_NOTE = ("Experimental. A zoomed answer is about a crop cut from the held picture's own recorded pixels (the main "
             "stream's where there is one), not an enlargement of the small picture. It can show no more than was "
             "recorded: what is unreadable in the recording stays unreadable. A scan asks about four overlapping parts "
             "of one held picture in turn: it covers what the camera saw in that picture, not areas out of view, and "
             "not a camera movement. A held picture is kept for a short time only and is never saved.")
RECORDED_HINT = ("Questions about what was recorded (“what happened in the last 10 minutes?”, “who is in the room?”, "
                 "“were any alerts triggered?”) are answered from the system's own records, not by the scene model, "
                 "and say what they cover.")
# Beta.2 fix16: a message that asks chat to DO something is answered by Sentinel's fixed text (scene.chat_capability)
CAPABILITY_HINT = ("Asked to do something (move the camera, change a zone, send an alert, acknowledge an incident), "
                   "chat does nothing: Sentinel itself answers, from fixed text, with what chat cannot do and where "
                   "the operator's own control for it is.")
# Part 35: the Ask panel's information key (its accessible name) and the compact flag of a validation run's chat
CHAT_ABOUT_NAME = "About asking and answers"
CHAT_EXPERIMENTAL = "Experimental"
# Beta.2 fix19: what the page says of an approved chat setup. A current claim (D71): once the page is not current
# it reads as what was last reported. Said only for the runtime's own statement (components.chat.admission) of a
# record admitting THIS run's setup, while that setup is in effect and chat is available.
CHAT_SUPPORTED = "Visual chat · Supported"
CHAT_SUPPORTED_BEFORE = "Visual chat · last reported as supported"
# Beta.2, the owner's decision of 25 December 2026: what the page says INSTEAD where the run's chat is supported by
# the owner's extension of a record that measured an earlier build (the runtime's statement names the extension).
# Never the plain "Supported": nothing was measured on this build.
CHAT_EXTENDED = "Visual chat · Supported by extension"
CHAT_EXTENDED_BEFORE = "Visual chat · was supported by extension"
CHAT_EXTENDED_SAYS = "Not retested live on this build."
CHAT_NOT_IN_EFFECT = "Visual chat · approved setup not in effect"
CHAT_FACE_STAYS = ("Face recognition and identity retention stay experimental: the approval is of chat alone. It says "
                   "nothing of who is recognized, and a displayed name is never an access decision.")
# Part 28, the page's automatic refresh of one answered question (off until started): the seconds between cycles a
# viewer may choose. Never below the server's own interval for automatic questions (chat.AUTO_MIN_INTERVAL_S).
AUTO_REFRESH_MIN_S = 15
AUTO_REFRESH_DEFAULT_S = 30
AUTO_REFRESH_MAX_S = 120
RECORDED_PER_S = 2  # part 28: recorded-fact answers a second, for every viewer together (they use no model slot)
CHAT_JOB_PATH = re.compile(r"/chat/(?P<id>[0-9a-f]{16})")
CHAT_HOLD_PATH = "/chat/hold"  # part 28: POST, pins the newest live frame for a zoom or a scan (scene.roi)
# Beta.2 fix15: POST from this page only (its origin and token, as POST /chat), when its script has shown the memory
# guard's notice in a visible tab: {"seq": the notice's number, "state": "watching" or "warned"}. Only for a run under
# the guard's supervised-trial rule; it writes one small file for the guard (guard_notice.GuardNotice.seen), changes
# nothing in this runtime and is answered 404 when the run has no such notice.
GUARD_SEEN_PATH = "/guard/notice/seen"
GUARD_SEEN_MAX_BODY = 128
CHAT_PICTURE_PATH = re.compile(r"/chat/picture/(?P<id>[0-9a-f]{16})")  # GET, the pinned frame's picture, this page only
CHAT_OFF = {"state": "off", "reason": "chat is off; start sentinel run with --chat to offer it"}
CHAT_STARTING = {"state": "unavailable", "reason": "the runtime is starting"}
# D99, feature controls (only with ``sentinel run --feature-controls``): two POST routes, refused unless they come from
# this page (as /chat) AND carry the operator's control key, which the runtime writes to DATA_DIR/CONTROL_KEY_NAME
# (0600) at startup and never prints, logs or puts in a page: the SSH tunnel alone authorizes nothing.
FEATURES_PATH = "/features"
UNLOCK_PATH = "/features/unlock"
CONTROL_KEY_NAME = "control-key"
CONTROL_HEADER = "X-Sentinel-Control"
CONTROL_MAX_BODY = 256
CONTROL_KEY_BYTES = 15  # 120 random bits, shown as six groups of four base32 characters
KEY_FAILURES_ALLOWED = 5  # wrong keys within KEY_FAILURE_WINDOW_S before every control request is refused
KEY_FAILURE_WINDOW_S = 60.0
KEY_LOCKOUT_S = 60.0
SCRIPT_PATH = "/assets/dashboard.js"
SCRIPT = script()
HEAD_SCRIPT_PATH = "/assets/appearance.js"  # D96: the saved appearance, before the first paint
HEAD_SCRIPT = head_script()
PAGE_PATHS = ("/", "/dashboard")  # D96: the dashboard at its own name too; "/" and every existing link unchanged
DELIVERY_STATES = ("queued", "attempted", "delivered", "failed")
# Beta.2 S1/T2: an incident with no evidence that may notify (notifiable_severity NULL) queues no alert, and an alert
# an earlier build queued for one is withdrawn at the upgrade. What says so is in the documents only where it applies
# (a "withdrawn" total and a row's "withdrawn" mark only for withdrawn rows; an incident's "notification" only when
# it is kept on the device), as every new output key: every other document is what it was (evidence profiles are strict).
WITHDRAWN = "withdrawn"
LOCAL_ONLY = ("kept on this device: no detector confirmed it, so no alert is queued for a notification channel")
WITHDRAWN_REASONS = {"model_only": "queued by an earlier build for a scene-model-only advisory; withdrawn at the "
                                   "upgrade and never sent again"}
# Shown even before the runtime publishes its own wording (D43 limitation).
PENDING_DURABILITY_FALLBACK = (
    "rule observations waiting to be recorded are held in memory only; "
    "they are lost if the process stops abruptly: not a crash-safe spool"
)


def new_control_key() -> str:
    """D99: a fresh operator control key for one runtime (never stored but in its 0600 file)."""
    text = base64.b32encode(secrets.token_bytes(CONTROL_KEY_BYTES)).decode("ascii")
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


def normalized_key(text: str) -> bytes:
    """The key as compared: upper case, without the separators an operator may type or omit."""
    return re.sub(r"[\s-]", "", text).upper().encode("ascii", "replace")


def write_control_key(directory: Path, key: str) -> Path:
    """Write the key to DIRECTORY/CONTROL_KEY_NAME, 0600, replacing one an earlier run of this directory left; never
    through a link."""
    path = Path(directory) / CONTROL_KEY_NAME
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise OSError("the control key's path is not a regular file")
        os.unlink(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as file:
        file.write(key + "\n")
    return path


def remove_control_key(path: Path) -> bool:
    """Delete the key at the stop (True if it is gone)."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def delivery_state(status: str, attempts: int, withdrawn: bool = False) -> str:
    """queued, attempted, delivered, failed or withdrawn, from an outbox row's status, attempt count and mark.

    Withdrawn is not failed: the row was taken out of the queue on purpose (an alert for an advisory that is kept
    on the device) and needs nothing from the operator."""
    if status == "sent":
        return "delivered"
    if status == "dead":
        return WITHDRAWN if withdrawn else "failed"
    return "attempted" if attempts > 0 else "queued"


def read_store(db_path: Path, *, presence: Mapping[str, Any] | None = None,
               health: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Recent incidents and deliveries from the database, read only. ``presence``: what the running zone rules hold
    (the runtime status's ``zone_presence``, read before this call), for the cases' zone entries
    (``incidents.entries``); ``health``, likewise what the detector-health rule follows (``detector_health``), for
    the health cases (``incidents.health``)."""
    try:
        connection = connect_reader(db_path)
    except sqlite3.Error as exc:
        return _unavailable(exc)
    try:
        connection.execute("BEGIN")
        try:
            placeholders = ",".join("?" * len(UNRESOLVED))
            unresolved = connection.execute(
                f"SELECT count(*) FROM incidents WHERE status IN ({placeholders})", UNRESOLVED
            ).fetchone()[0]
            incidents = [
                dict(zip(("incident_id", "kind", "zone_id", "severity", "status", "title",
                          "first_observed_utc", "last_observed_utc", "annotations", "_boot", "_mono"), row))
                for row in connection.execute(
                    """SELECT i.incident_id, i.kind, i.zone_id, i.severity, i.status, i.title,
                              i.first_observed_utc, i.last_observed_utc,
                              (SELECT count(*) FROM incident_annotations a WHERE a.incident_id = i.incident_id),
                              i.last_boot_id, i.last_mono_ns
                       FROM incidents i ORDER BY i.created_utc DESC, i.rowid DESC LIMIT ?""",
                    (MAX_INCIDENTS,),
                ).fetchall()
            ]
            for incident in incidents:
                _add_entries(connection, incident, presence=presence, health=health)
            totals = {state: 0 for state in DELIVERY_STATES}
            ambiguous = 0
            columns = _outbox_columns(connection)
            for status, attempted, flagged, withdrawn, count in connection.execute(
                f"SELECT status, attempts > 0, ambiguous, {_withdrawn_mark(connection)} IS NOT NULL, count(*) "
                "FROM outbox GROUP BY 1, 2, 3, 4"
            ):
                state = delivery_state(status, attempted, bool(withdrawn))
                totals[state] = totals.get(state, 0) + count
                ambiguous += count if flagged else 0
            deliveries = [
                _delivery_row(*row) for row in connection.execute(
                    f"SELECT {columns} FROM outbox ORDER BY outbox_id DESC LIMIT ?", (MAX_DELIVERIES,)
                )
            ]
        finally:
            connection.execute("COMMIT")
    except sqlite3.Error as exc:
        return _unavailable(exc)
    finally:
        connection.close()
    return {
        "state": "available",
        "incidents": {"unresolved": unresolved, "recent": incidents, **_entries_totals(incidents)},
        "delivery": {"totals": {**totals, "ambiguous": ambiguous}, "recent": deliveries},
    }


def _add_entries(c: sqlite3.Connection, incident: dict[str, Any], *, presence: Mapping[str, Any] | None = None,
                 health: Mapping[str, Any] | None = None, finished: bool = False) -> None:
    """A zone rule's case gains ``entries`` (``incidents.entries.case_entries``), a detector-health case its
    ``health`` (``incidents.health.case_health``, beta.2 S11); the columns read for them are dropped. A case of any
    other kind is left as it was."""
    boot_id, last_mono_ns = incident.pop("_boot", None), incident.pop("_mono", None)
    entries = zone_entries.case_entries(c, incident["incident_id"], incident["kind"], incident["status"],
                                        boot_id=boot_id, last_mono_ns=last_mono_ns, presence=presence,
                                        finished=finished)
    if entries is not None:
        incident["entries"] = entries
    period = detector_health.case_health(c, incident["incident_id"], incident["kind"], boot_id=boot_id,
                                         last_mono_ns=last_mono_ns, held=health, finished=finished)
    if period is not None:
        incident["health"] = period


def _entries_totals(incidents: list[dict[str, Any]]) -> dict[str, Any]:
    """Over the loaded cases: distinct entries per zone and rule, and how many cases ask for review. Nothing for a
    list without a zone rule's case, so that document is as it was."""
    zones = zone_entries.zone_rollup(incidents)
    return {"zones": zones, "review": sum(zone["review"] for zone in zones)} if zones else {}


OUTBOX_COLUMNS = (
    "outbox_id, incident_id, channel, message_kind, status, attempts, ambiguous, last_error, next_attempt_utc, "
    "updated_utc, provider_message_id IS NOT NULL"
)
NOTIFIABILITY_SCHEMA = 4  # the schema that records which incidents may notify and which alerts were withdrawn


def _records_notifiability(c: sqlite3.Connection) -> bool:
    """The page never migrates. A database no beta.2 runtime has opened yet (schema 3 or older) has neither column:
    no alert reads as withdrawn, and whether an incident is kept on the device is not stated."""
    return c.execute("PRAGMA user_version").fetchone()[0] >= NOTIFIABILITY_SCHEMA


def _withdrawn_mark(c: sqlite3.Connection) -> str:
    """The SQL for an outbox row's withdrawal mark: its column, or NULL where the database does not record one."""
    return "withdrawn" if _records_notifiability(c) else "NULL"


def _outbox_columns(c: sqlite3.Connection) -> str:
    """``OUTBOX_COLUMNS`` and, last, the row's withdrawal mark."""
    return f"{OUTBOX_COLUMNS}, {_withdrawn_mark(c)}"


def _delivery_row(
    outbox_id: int, incident_id: str, channel: str, kind: str, status: str, attempts: int, flagged: int,
    error: str | None, next_utc: str, updated: str, confirmed: int, withdrawn: str | None,
) -> dict[str, Any]:
    """One outbox row as shown (``OUTBOX_COLUMNS``); the provider's message ID itself is never shown."""
    state = delivery_state(status, attempts, withdrawn is not None)
    return {
        "outbox_id": outbox_id, "incident_id": incident_id, "channel": channel, "message_kind": kind,
        "state": state, "in_flight": status == "leased", "attempts": attempts,
        "ambiguous": bool(flagged), "provider_confirmed": bool(confirmed), "last_error": error,
        "next_attempt_utc": next_utc if state in ("queued", "attempted") else None,
        "updated_utc": updated, **({} if withdrawn is None else {WITHDRAWN: withdrawn}),
    }


def _unavailable(exc: Exception) -> dict[str, Any]:
    return {"state": "unavailable", "problem": f"database_unreadable:{type(exc).__name__}",
            "incidents": None, "delivery": None}


# ---------------------------------------------------------------- earlier runs (beta.2 phase 2)


def _read_history(path: str) -> str:
    stated = _stated_history(path)
    # not stated (the record cannot be read, or says nothing of it): kept as a monitoring run's for LISTING, so that
    # reading its database names what is wrong; never for writing into it (stated_history)
    return HISTORY_MONITORING if stated is None else stated


def _stated_history(path: str) -> str | None:
    """The history the launcher's record at ``path`` states, or None when it cannot be read or does not say."""
    try:
        with open(path, "rb") as handle:
            lines = handle.read(65536).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    values: dict[str, str] = {}
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key not in values:
            values[key] = value
    if values.get("history") in (HISTORY_MONITORING, HISTORY_VALIDATION):
        # beta.2 fix19: a record that names face recognition among what it launched is a validation run's, whatever
        # its history line says: face recognition is never part of a monitoring run
        # (what was LAUNCHED decides, not what the configuration selects: a core-only launch from a configuration
        # with face recognition is a monitoring run)
        face = "face" in values.get("features_launched", "").split(",") or values.get("chat_setup") == "main_face_chat"
        return HISTORY_VALIDATION if face else values["history"]
    if "features_launched" in values:  # an earlier revision's launch of less than the full selection
        return HISTORY_MONITORING if values["features_launched"] == "core" else HISTORY_VALIDATION
    if LAUNCH_KIND in lines:  # the full selection, face and chat validation (beta.1's only launch)
        return HISTORY_VALIDATION
    return None


def stated_history(folder: Path) -> str | None:
    """Beta.2 S9: the history of the run whose records folder is ``folder`` only when its launcher's record (a plain
    file, never a link) states it; None otherwise. What may be WRITTEN into a run's records (the recovery of its
    waiting observations) goes by this: a folder whose history is not known is never taken for a monitoring run's.
    Read afresh each time: it is asked once per start, not at every page poll."""
    path = folder / LAUNCH_RECORD
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
    except OSError:
        return None
    return _stated_history(str(path))


@functools.lru_cache(maxsize=1024)
def _history_of(path: str, _device: int, _inode: int, _size: int, _mtime_ns: int, _ctime_ns: int) -> str:
    return _read_history(path)


def run_history(folder: Path) -> str:
    """Review R7: HISTORY_VALIDATION or HISTORY_MONITORING for the run whose records folder is ``folder``, from the
    launcher's record in it (LAUNCH_RECORD, a plain file); a folder without one is a monitoring run's."""
    path = folder / LAUNCH_RECORD
    try:
        info = os.lstat(path)
    except OSError:
        return HISTORY_MONITORING
    if not stat.S_ISREG(info.st_mode):
        return HISTORY_MONITORING  # a link or anything else in its place is not the launcher's record
    if time.time_ns() - info.st_ctime_ns < HISTORY_STAT_SETTLE_NS:
        return _read_history(str(path))
    return _history_of(str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@dataclass(frozen=True)
class RunRecords:
    """An installation that keeps one records folder per run, each holding that run's data directory (the package's
    launcher: ``root``/obs-<UTC>/db). This run's data directory is ``root``/``current``/``data``; an earlier run's is
    ``root``/<its folder>/``data``; ``database`` names the database file in each. ``history`` (review R7): this run's
    own history; only earlier runs of the same history are listed or opened (``run_history``)."""

    root: Path
    current: str
    data: str
    database: str
    history: str = HISTORY_MONITORING

    def folders(self) -> list[str]:
        """Every earlier run's records folder of this run's history, the latest first (by name): only the launcher's
        obs-<UTC> folders, never this run's and never a link."""
        names: list[str] = []
        try:
            with os.scandir(self.root) as entries:
                for entry in entries:
                    if entry.name == self.current or not RUN_NAME.fullmatch(entry.name):
                        continue
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    if run_history(Path(entry.path)) == self.history:
                        names.append(entry.name)
        except OSError:
            return []
        return sorted(names, reverse=True)

    def stated_folders(self) -> tuple[list[str], int]:
        """Beta.2 S9, for the recovery of waiting observations: of ``folders()``, the latest first, those whose
        launch record STATES this run's history and whose data directory is a plain folder (never a link: what the
        dashboard reads, ``earlier``); and how many were left out because their record does not state one."""
        stated: list[str] = []
        unknown = 0
        for name in self.folders():
            history = stated_history(self.root / name)
            if history is None:
                unknown += 1
                continue
            try:
                if history == self.history and stat.S_ISDIR(os.lstat(self.root / name / self.data).st_mode):
                    stated.append(name)
            except OSError:
                continue
        return stated, unknown

    def earlier(self, limit: int | None = MAX_EARLIER_RUNS, *, first: str | None = None) -> list[tuple[str, Path]]:
        """The earlier runs' databases, by run, the latest first (by folder name), at most ``limit`` (None: every
        one); only a plain folder and file, never a link. A run whose records cannot be read is kept, so that reading
        its database names it as unreadable instead of failing the page. ``first``: the runs whose folder is named
        at or before it come first (where an incident recorded at that moment was recorded)."""
        names = self.folders()
        if first is not None:
            names = [name for name in names if name <= first] + [name for name in names if name > first]
        found: list[tuple[str, Path]] = []
        for name in names:
            data = self.root / name / self.data
            path = data / self.database
            try:
                if not (stat.S_ISDIR(os.lstat(data).st_mode) and stat.S_ISREG(os.lstat(path).st_mode)):
                    continue
            except (FileNotFoundError, NotADirectoryError):
                continue  # no database: nothing to read
            except OSError:
                pass  # cannot be read (permissions, a failing disk): kept, and named when it is read
            found.append((name, path))
            if limit is not None and len(found) == limit:
                break
        return found

    def overview(self) -> tuple[list[tuple[str, Path]], int]:
        """The displayed runs and count beyond them from one pass over eligible folders."""
        eligible = self.earlier(None)
        listed = eligible[:MAX_EARLIER_RUNS]
        return listed, len(eligible) - len(listed)


def connect_finished(path: Path) -> sqlite3.Connection:
    """A read-only connection to an earlier run's database that leaves nothing behind in that run's records. SQLite's
    read-only mode (``connect_reader``) still creates the -shm and -wal files beside a database in WAL mode, and they
    would stay there. A run that ended cleanly left neither: its database is opened as immutable. One with a -wal file
    (its run ended abruptly, with committed transactions still in it, or an operator command is writing to it) is
    read through the files that are already there."""
    if os.path.exists(f"{path}-wal"):  # False also when it cannot be checked: the open then fails and says so
        return connect_reader(path)
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True, isolation_level=None)


def read_earlier(runs: RunRecords) -> dict[str, Any]:
    """The latest incidents of the earlier runs, the latest first, each with the run that recorded it; read only
    (``connect_finished``). A database that cannot be read is named, not hidden."""
    return _read_earlier(*runs.overview())


def _read_earlier(listed: list[tuple[str, Path]], older: int) -> dict[str, Any]:
    found: list[dict[str, Any]] = []
    unreadable: list[dict[str, str]] = []
    read = 0
    for name, path in listed:
        try:
            connection = connect_finished(path)
            try:
                rows = connection.execute(
                    f"SELECT {', '.join(EARLIER_READ)} FROM incidents ORDER BY created_utc DESC, rowid DESC LIMIT ?",
                    (MAX_EARLIER_INCIDENTS,)).fetchall()
            finally:
                connection.close()
        except (sqlite3.Error, OSError) as exc:
            unreadable.append({"run": name, "problem": f"database_unreadable:{type(exc).__name__}"})
            continue
        read += 1
        found += [{**dict(zip((*EARLIER_COLUMNS, "_boot", "_mono"), row)), "run": name} for row in rows]
    found.sort(key=lambda item: (str(item["created_utc"]), item["run"]), reverse=True)
    recent = found[:MAX_EARLIER_INCIDENTS]
    _add_earlier_entries(dict(listed), recent)
    return {"runs": read, "unreadable": unreadable, "older_runs": older, "recent": recent}


def _add_earlier_entries(paths: Mapping[str, Path], recent: list[dict[str, Any]]) -> None:
    """The zone entries of the earlier runs' cases that are listed, each from its own run's finished record (an entry
    without a recorded end there stays one whose departure is unknown). A record that can no longer be read leaves
    its cases as they were listed, without entries."""
    by_run: dict[str, list[dict[str, Any]]] = {}
    for item in recent:
        by_run.setdefault(item["run"], []).append(item)
    for name, items in by_run.items():
        try:
            connection = connect_finished(paths[name])
            try:
                for item in items:
                    _add_entries(connection, item, finished=True)
            finally:
                connection.close()
        except (sqlite3.Error, OSError):
            pass
        for item in items:  # whatever happened, the columns read for the entries are not part of the listing
            item.pop("_boot", None)
            item.pop("_mono", None)


def holds(db_path: Path, incident_id: str, connect: Callable[[Path], sqlite3.Connection]) -> str:
    """Whether the database at ``db_path`` has the incident: yes, no, or unavailable (it cannot be read). Read only."""
    try:
        connection = connect(db_path)
    except (sqlite3.Error, OSError):
        return "unavailable"
    try:
        found = connection.execute("SELECT 1 FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
    except sqlite3.Error:
        return "unavailable"
    finally:
        connection.close()
    return "no" if found is None else "yes"


def earlier_signature(runs: RunRecords) -> tuple[tuple[Any, ...], ...]:
    """The displayed runs and their database and WAL file metadata, read without opening SQLite."""
    return _earlier_signature(runs.earlier())


def _earlier_signature(listed: list[tuple[str, Path]]) -> tuple[tuple[Any, ...], ...]:
    # The change time is in it (beta.2 R7, entry 16's follow-up): a permission or owner change alters nothing else
    # of the file, and decides whether the page can read it, in either direction.
    signature: list[tuple[Any, ...]] = []
    for name, path in listed:
        for part in (path, Path(f"{path}-wal")):
            try:
                facts = part.stat()
            except OSError:
                signature.append((name, part.name, None, None, None))
            else:
                signature.append((name, part.name, facts.st_mtime_ns, facts.st_size, facts.st_ctime_ns))
    return tuple(signature)


# ---------------------------------------------------------------- incident detail


def read_incident(db_path: Path, incident_id: str, *,
                  connect: Callable[[Path], sqlite3.Connection] = connect_reader,
                  presence: Mapping[str, Any] | None = None, finished: bool = False,
                  health: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One incident's evidence chain, read only. ``state`` is available, not_found or unavailable. ``connect``: how
    the database is opened (an earlier run's: ``connect_finished``). For a zone rule's case, its entries
    (``incidents.entries``): ``presence`` is what the running zone rules hold (the runtime status's
    ``zone_presence``, read before this call); ``finished`` says the database is a finished run's record. For a
    detector-health case, its period (``incidents.health``): ``health`` is the status's ``detector_health``."""
    if not INCIDENT_ID.fullmatch(incident_id):
        return {"state": "not_found"}
    try:
        connection = connect(db_path)
    except (sqlite3.Error, OSError) as exc:
        return {"state": "unavailable", "problem": f"database_unreadable:{type(exc).__name__}"}
    try:
        connection.execute("BEGIN")
        try:
            detail = _incident_detail(connection, incident_id, presence=presence, finished=finished, health=health)
        finally:
            connection.execute("COMMIT")
    except sqlite3.Error as exc:
        return {"state": "unavailable", "problem": f"database_unreadable:{type(exc).__name__}"}
    finally:
        connection.close()
    snapshot = detail.get("snapshot") or {}
    if "_file" in snapshot:  # checked outside the read transaction
        data = snapshot_bytes(Path(db_path).parent / SNAPSHOT_DIR, incident_id, *snapshot.pop("_file"))
        snapshot["file"] = "verified" if data is not None else "not_verified"
    return detail


INCIDENT_COLUMNS = (
    "incident_id", "camera_id", "kind", "zone_id", "severity", "status", "revision", "title", "linked_incident_id",
    "first_observed_utc", "last_observed_utc", "created_utc", "updated_utc",
    "rule_revision",  # beta.2 E22: the one rule definition the incident's evidence was observed under
)
EVIDENCE_COLUMNS = (
    "evidence_seq", "observation_id", "episode_id", "kind", "phase", "severity", "observed_utc", "reason", "payload",
)
TRANSITION_COLUMNS = ("transition_seq", "from_status", "to_status", "revision", "actor", "reason", "at_utc")
ANNOTATION_COLUMNS = (
    "annotation_seq", "kind", "status", "producer", "producer_revision", "applicability", "observed_utc",
    "recorded_utc", "payload",
)
ATTEMPT_COLUMNS = ("attempt", "started_utc", "finished_utc", "outcome", "detail")


def _incident_detail(c: sqlite3.Connection, incident_id: str, *, presence: Mapping[str, Any] | None = None,
                     finished: bool = False, health: Mapping[str, Any] | None = None) -> dict[str, Any]:
    row = c.execute(
        f"SELECT {', '.join(INCIDENT_COLUMNS)} FROM incidents WHERE incident_id = ?", (incident_id,)
    ).fetchone()
    if row is None:
        return {"state": "not_found"}
    boot_id, last_mono_ns = c.execute(
        "SELECT last_boot_id, last_mono_ns FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
    entries = zone_entries.case_entries(  # None for a case that is not a zone rule's: the document is as it was
        c, incident_id, row[INCIDENT_COLUMNS.index("kind")], row[INCIDENT_COLUMNS.index("status")],
        boot_id=boot_id, last_mono_ns=last_mono_ns, presence=presence, finished=finished, detail=True)
    period = detector_health.case_health(  # beta.2 S11; None for a case of another kind, whose document is as it was
        c, incident_id, row[INCIDENT_COLUMNS.index("kind")], boot_id=boot_id, last_mono_ns=last_mono_ns, held=health,
        finished=finished)
    # Schema 4 records what may notify. NULL: the incident is kept on this device. An older database does not say.
    local_only = _records_notifiability(c) and c.execute(
        "SELECT notifiable_severity IS NULL FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()[0]
    later = [r[0] for r in c.execute(
        "SELECT incident_id FROM incidents WHERE linked_incident_id = ? ORDER BY created_utc, rowid LIMIT ?",
        (incident_id, MAX_LATER_INCIDENTS),
    )]
    evidence = _latest(c, "incident_evidence", EVIDENCE_COLUMNS, incident_id, MAX_EVIDENCE)
    opening = _opening(c, incident_id)
    episodes: dict[str, int] = {}
    for item in evidence["shown"]:
        item["episode"] = episodes.setdefault(item["episode_id"], len(episodes) + 1)  # 1, 2, ... in shown order
        item["source"] = _rule_facts(item["kind"], item.pop("payload"))
    annotations = _latest(c, "incident_annotations", ANNOTATION_COLUMNS, incident_id, MAX_ANNOTATIONS)
    for item in annotations["shown"]:
        item["recorded_after_source_s"] = _seconds_between(item["observed_utc"], item["recorded_utc"])
        item["details"], item["details_problem"] = _annotation_details(item["kind"], item.pop("payload"))
    total = c.execute("SELECT count(*) FROM outbox WHERE incident_id = ?", (incident_id,)).fetchone()[0]
    deliveries = []
    for outbox_row in c.execute(
        f"SELECT {_outbox_columns(c)} FROM outbox WHERE incident_id = ? ORDER BY outbox_id LIMIT ?",
        (incident_id, MAX_INCIDENT_DELIVERIES),
    ).fetchall():
        delivery = _delivery_row(*outbox_row)
        del delivery["incident_id"]
        delivery["attempt_log"] = _latest(
            c, "delivery_attempts", ATTEMPT_COLUMNS, delivery["outbox_id"], MAX_ATTEMPTS, key="outbox_id",
            order="attempt_seq",
        )
        deliveries.append(delivery)
    incident = dict(zip(INCIDENT_COLUMNS, row))
    if local_only:
        incident["notification"] = "local_only"
    seen = latest_acknowledgment(c, incident_id)
    acknowledgment = {"state": "not_acknowledged", "at_utc": None, "by": None, "note": None, "how": ACKNOWLEDGE_HOW}
    if seen is not None:
        acknowledgment.update(state="acknowledged", at_utc=seen.at_utc, by=seen.actor, note=seen.reason)
    return {
        "state": "available",
        "incident": incident,
        "linked": {"previous": incident["linked_incident_id"], "later": later},
        "acknowledgment": acknowledgment,
        "clip": CLIP_UNAVAILABLE,
        "evidence": evidence,
        "opening": opening,
        "transitions": _latest(c, "incident_transitions", TRANSITION_COLUMNS, incident_id, MAX_TRANSITIONS),
        "annotations": annotations,
        "deliveries": {"total": total, "shown": deliveries},
        "snapshot": _snapshot_detail(c, incident_id),
        **({} if entries is None else {"entries": entries}),
        **({} if period is None else {"health": period}),
    }


def _snapshot_detail(c: sqlite3.Connection, incident_id: str) -> dict[str, Any]:
    """The incident's snapshot record (D70); ``_file`` (name, size, SHA-256) is checked after the read."""
    table = c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'incident_snapshots'").fetchone()
    row = None if table is None else c.execute(
        f"SELECT {', '.join(SNAPSHOT_COLUMNS)} FROM incident_snapshots WHERE incident_id = ?", (incident_id,)
    ).fetchone()
    if row is None:  # also a database from before schema 3
        return {"state": "none", "text": SNAPSHOT_NONE}
    item = dict(zip(SNAPSHOT_COLUMNS, row))
    try:
        label = time_label(SourceTimeQuality(item["source_time_quality"])) if item["source_time_quality"] else None
    except ValueError:
        label = None
    state, reason = item["state"], item["reason"]
    explained = SNAPSHOT_REASONS.get(reason, reason) if reason else None
    text = {
        "saved": "saved: the frame the observation that opened this incident came from",
        "missing": f"missing: {explained}; no other frame was substituted",
        "pruned": f"deleted by retention ({explained}) at {item['pruned_utc']}",
    }.get(state, f"unknown state {state!r}")
    detail = {
        "state": state, "reason": reason, "text": text, "observation_id": item["observation_id"],
        "frame": {"stream_epoch": item["stream_epoch"], "frame_seq": item["frame_seq"]},
        "ingest_utc": item["ingest_utc"], "source_time_quality": item["source_time_quality"], "time_label": label,
        "width": item["width"], "height": item["height"], "bytes": item["bytes"], "sha256": item["sha256"],
        "recorded_utc": item["recorded_utc"], "pruned_utc": item["pruned_utc"],
    }
    if state == "saved":
        detail["file"] = None  # set after the read: verified, or not_verified
        detail["view_url"] = f"/incidents/{incident_id}/snapshot.jpg"
        detail["download_url"] = f"/incidents/{incident_id}/snapshot/download"
        detail["_file"] = (item["file_name"], item["bytes"], item["sha256"])
    return detail


def snapshot_bytes(directory: Path, incident_id: str, name: object, size: object, digest: object) -> bytes | None:
    """The snapshot file's bytes if it is exactly what its row records; None otherwise.

    The name must be the one derived from the incident ID (so no row can point elsewhere); it is opened relative to
    the snapshot directory, which is opened without following a link, and neither open follows a link or blocks
    (a FIFO is refused, not waited on); the file must be a regular file of the recorded size and SHA-256.
    """
    if (name != snapshot_file_name(incident_id) or not isinstance(size, int) or isinstance(size, bool)
            or not 0 < size <= SNAPSHOT_POLICY.max_bytes or not isinstance(digest, str)):
        return None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        directory_fd = os.open(directory, flags | os.O_DIRECTORY)
        try:
            fd = os.open(name, flags, dir_fd=directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            return None
        chunks, left = [], size + 1
        while left > 0:
            chunk = os.read(fd, left)
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        data = b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)
    return data if len(data) == size and hashlib.sha256(data).hexdigest() == digest else None


def read_snapshot(db_path: Path, incident_id: str, *,
                  connect: Callable[[Path], sqlite3.Connection] = connect_reader) -> tuple[str, bytes | None]:
    """(ok, bytes), or (none | not_verified | unavailable, None): a saved, verified snapshot's file, read only."""
    if not INCIDENT_ID.fullmatch(incident_id):
        return "none", None
    try:
        connection = connect(db_path)
    except (sqlite3.Error, OSError):
        return "unavailable", None
    try:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'incident_snapshots'").fetchone()
        row = None if table is None else connection.execute(
            "SELECT state, file_name, bytes, sha256 FROM incident_snapshots WHERE incident_id = ?", (incident_id,)
        ).fetchone()
    except sqlite3.Error:
        return "unavailable", None
    finally:
        connection.close()
    if row is None or row[0] != "saved":
        return "none", None
    data = snapshot_bytes(Path(db_path).parent / SNAPSHOT_DIR, incident_id, *row[1:])
    return ("ok", data) if data is not None else ("not_verified", None)


def _opening(c: sqlite3.Connection, incident_id: str) -> dict[str, Any] | None:
    """The rule observation that opened the incident: its first evidence row, written with it in one transaction
    (IncidentService._create), whether or not it is among the latest rows shown; None without an entry."""
    row = c.execute(
        f"SELECT {', '.join(EVIDENCE_COLUMNS)} FROM incident_evidence WHERE incident_id = ? ORDER BY evidence_seq LIMIT 1",
        (incident_id,)).fetchone()
    if row is None or row[EVIDENCE_COLUMNS.index("phase")] != "entered":
        return None
    item = dict(zip(EVIDENCE_COLUMNS, row))
    item["source"] = _rule_facts(item["kind"], item.pop("payload"))
    return item


def _latest(
    c: sqlite3.Connection, table: str, columns: tuple[str, ...], owner: object, limit: int, *,
    key: str = "incident_id", order: str | None = None,
) -> dict[str, Any]:
    """The latest ``limit`` rows of ``table`` owned by ``owner``, oldest first, and how many there are."""
    order = order or columns[0]
    total = c.execute(f"SELECT count(*) FROM {table} WHERE {key} = ?", (owner,)).fetchone()[0]
    rows = c.execute(
        f"SELECT {', '.join(columns)} FROM {table} WHERE {key} = ? ORDER BY {order} DESC LIMIT ?", (owner, limit)
    ).fetchall()
    return {"total": total, "shown": [dict(zip(columns, r)) for r in reversed(rows)]}


def _rule_facts(kind: str, payload: str) -> dict[str, Any] | None:
    """What a stored rule observation says about its source; None if it is not a contract this build reads."""
    try:
        if kind in ZONE_KINDS.values():
            zone = ZoneObservation.model_validate_json(payload)
            return {
                "track_id": zone.track.track_id, "stream_epoch": zone.track.stream_epoch,
                "first_frame_seq": zone.first_source.frame_seq, "last_frame_seq": zone.last_source.frame_seq,
                "in_zone_s": round(zone.duration_ms / 1000, 1), "zone_revision": zone.zone_revision,
            }
        if kind == FIRE_SMOKE_CANDIDATE:
            hazard = HazardCandidate.model_validate_json(payload)
            return {
                "stream_epoch": hazard.last_source.stream_epoch, "first_frame_seq": hazard.first_source.frame_seq,
                "last_frame_seq": hazard.last_source.frame_seq, "scene_reports": len(hazard.evidence_ids),
                "independent_detector_agreed": hazard.primary_signal, "people_count": hazard.people_count,
            }
        if kind == detector_health.HEALTH_KIND:  # beta.2 S11: frames without a usable result, and their time
            return detector_health.rule_facts(payload)
    except ValidationError:
        return None
    return None


def _annotation_details(kind: str, payload: str) -> tuple[dict[str, Any] | None, str | None]:
    """Scene evidence's reason, source frame and validated report; nothing for any other kind."""
    if not kind.startswith("scene."):
        return None, "not_scene_evidence"
    try:
        evidence = Evidence.model_validate_json(payload)
    except ValidationError:
        return None, "unreadable"
    report, report_problem = None, None
    if evidence.kind == SCENE_STATE_KIND and evidence.status is EvidenceStatus.OBSERVED:
        try:
            report = SceneReport.model_validate_json(json.dumps(evidence.value)).model_dump(mode="json")
        except ValidationError:
            report_problem = "not_a_valid_scene_report"
    details = {"reason": evidence.reason, "stream_epoch": evidence.source.stream_epoch,
               "frame_seq": evidence.source.frame_seq, "report": report, "report_problem": report_problem}
    return details, None


def _seconds_between(earlier: str, later: str) -> float | None:
    """Wall-clock seconds between two stored UTC texts, for display only."""
    try:
        return round((datetime.strptime(later, UTC_TEXT) - datetime.strptime(earlier, UTC_TEXT)).total_seconds(), 1)
    except (TypeError, ValueError):
        return None


def build_status(
    snapshot: Mapping[str, Any], store: Mapping[str, Any], now: datetime, preview: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The /status.json document: the runtime snapshot, the stored incidents and deliveries, and the live view."""
    runtime = dict(snapshot.get("runtime") or {"state": "starting"})
    degraded = list(snapshot.get("degraded") or [])
    age = _age_s(runtime.get("updated_utc"), now)
    if age is not None and age > STALE_SNAPSHOT_S and runtime.get("state") == "running":
        degraded.insert(0, f"runtime status not updated for {age:.0f} s")
    if store.get("state") != "available":
        degraded.append(f"incident database unavailable ({store.get('problem')})")
    return {
        "generated_utc": now.isoformat(),
        "runtime": {**runtime, "status_age_s": None if age is None else round(age, 1)},
        "degraded": degraded,
        "components": snapshot.get("components") or {},
        "frames": snapshot.get("frames") or {},
        "rates": snapshot.get("rates") or {},
        "live": snapshot.get("live"),
        "database": {"state": store.get("state"), "problem": store.get("problem")},
        "incidents": store.get("incidents"),
        "delivery": store.get("delivery"),
        **({"preview": dict(preview)} if preview is not None else {}),  # absent while off: the document is unchanged
        **({"features": snapshot["features"]} if snapshot.get("features") is not None else {}),  # D99, likewise
    }


def _age_s(stamp: object, now: datetime) -> float | None:
    if not isinstance(stamp, str):
        return None
    try:
        return (now - datetime.fromisoformat(stamp)).total_seconds()
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------- HTML


class _Markup(str):
    """HTML built here from escaped parts; ``_e`` passes it through."""


def _e(value: object) -> str:
    if isinstance(value, _Markup):
        return value
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return html.escape(str(value), quote=True)


THEMES = ("light", "dark")
PALETTE_KEYS = tuple(preset.key for preset in PRESETS)  # the default first
DENSITIES = ("compact",)  # comfortable is the default


@dataclass(frozen=True)
class Look:
    """The appearance a page's address chose (D96): exact allowlisted values only, so nothing is ever echoed.

    None means the default: the browser's light or dark preference, Carbon & Cream, comfortable spacing. With script,
    the viewer's saved choice (``appearance.js``) applies wherever the address chose nothing."""

    theme: str | None = None
    palette: str | None = None
    density: str | None = None

    @property
    def query(self) -> str:
        return "&".join(f"{key}={value}" for key, value in (("theme", self.theme), ("palette", self.palette),
                                                           ("density", self.density)) if value)


def look_from_query(query: str) -> Look:
    """The appearance a request asks for: ``theme`` light|dark, ``palette`` one of PALETTE_KEYS, ``density`` compact."""
    theme = palette = density = None
    for part in query.split("&")[:8]:
        key, _, value = part.partition("=")
        if key == "theme" and value in THEMES:
            theme = theme or value
        elif key == "palette" and value in PALETTE_KEYS and value != DEFAULT_PALETTE:
            palette = palette or value
        elif key == "density" and value in DENSITIES:
            density = density or value
    return Look(theme, palette, density)


def theme_from_query(query: str) -> str | None:
    """The theme a request asks for (``?theme=light`` or ``dark``); anything else follows the browser's preference.

    Only these two exact values are used, so nothing from the query is ever echoed.
    """
    return look_from_query(query).theme


def _look(theme: Look | str | None) -> Look:
    """A Look from a Look, a bare theme (``light``/``dark``, as before D96) or None."""
    if isinstance(theme, Look):
        return theme
    return Look(theme if theme in THEMES else None)


def _href(path: str, theme: Look | str | None) -> str:
    query = _look(theme).query
    return f"{path}?{query}" if query else path


def _incident_link(incident_id: object, theme: Look | str | None = None) -> object:
    """A link to the incident's detail page; an ID with no page is plain text."""
    if isinstance(incident_id, str) and INCIDENT_ID.fullmatch(incident_id):
        return _Markup(f'<a class=mono href="{_e(_href(f"/incidents/{incident_id}", theme))}">{_e(incident_id)}</a>')
    return incident_id


STYLE = stylesheet(PAGE_CURRENT_S)
STYLE_SOURCE = csp_hash(STYLE)  # the CSP allows this inline stylesheet and no other inline style
CONTENT_SECURITY_POLICY = (  # the only script is SCRIPT_PATH; it talks to this origin only
    f"default-src 'none'; img-src 'self'; style-src {STYLE_SOURCE}; script-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def _document(title: str, body: str, *, theme: Look | str | None, page: str, source: str, refresh_s: int,
              marker: Mapping[str, Any] | None) -> str:
    """A page: no automatic reload (D73). With script, ``source`` is polled every ``refresh_s`` and the page's regions
    are updated in place; without it, the page is read-only and its D71 watchdog marks it NOT CURRENT. The head script
    applies the viewer's saved appearance before the first paint unless the address chose one (data-pref, D96)."""
    look = _look(theme)
    chosen = "".join(f" data-{key}={value}" for key, value in (("theme", look.theme), ("palette", look.palette),
                                                               ("density", look.density)) if value)
    chosen += " data-pref" if look.query else ""
    numbered = (f" data-instance={_e(marker['instance'])} data-sequence={_e(marker['sequence'])}"
                if marker else "")
    return f"""<!doctype html>
<html lang=en data-page={page}{chosen} data-palettes="{' '.join(PALETTE_KEYS)}" data-source="{_e(source)}" data-refresh-ms={refresh_s * 1000} data-current-ms={PAGE_CURRENT_S * 1000}{numbered}><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1"><meta name=color-scheme content="light dark">
<title>{_e(title)}</title>
<link rel=icon href="{TAB_ICON_PATH}" type="image/svg+xml">
<style>{STYLE}</style>
<script src="{HEAD_SCRIPT_PATH}"></script></head><body>
{SPRITE}
{body}
<script src="{SCRIPT_PATH}" defer></script>
</body></html>
"""


def _source(path: str, theme: Look | str | None) -> str:
    """The JSON a page polls for its regions (same origin), with the appearance its address chose."""
    query = _look(theme).query
    return f"{path}?page=1" + (f"&{query}" if query else "")


NOSCRIPT = ("<noscript><p class='note noscript'>Automatic updates need JavaScript, which is off in this browser: this "
            "page shows the state when it was generated. Reload to update it.</p></noscript>")


def _appearance(path: str, theme: Look | str | None) -> str:
    """Theme, palette and density in one compact panel (D96). Each choice is a link to this page with that choice, so
    it works without script; with script the choice applies in place (nothing reloads: the conversation, the draft,
    the selected incident and the reader's place stay) and is saved in this browser. States keep their colours,
    labels and icons in every palette, and pictures are never recoloured."""
    look = _look(theme)

    def choice(cls: str, kind: str, value: str, selected: bool, href_look: Look, inner: str) -> str:
        current = ' aria-current="true"' if selected else ""
        return (f'<a class={cls} href="{_e(_href(path, href_look))}" data-set={kind} data-value={value}{current}>'
                f"{inner}</a>")

    themes = "".join(choice("seg", "theme", value or "auto", value == look.theme,
                            Look(value, look.palette, look.density), f"{icon(glyph)}{label}")
                     for value, label, glyph in ((None, "Auto", "auto"), ("light", "Light", "sun"),
                                                 ("dark", "Dark", "moon")))
    swatches = "".join(choice("swatch", "palette", preset.key, preset.key == (look.palette or DEFAULT_PALETTE),
                              Look(look.theme, None if preset.key == DEFAULT_PALETTE else preset.key, look.density),
                              f"<span class='dots sw-{preset.key}' aria-hidden=true>"
                              + "".join(f"<i class=d{i}></i>" for i in range(1, len(preset.colours) + 1))
                              + f"</span><span>{_e(preset.name)}</span>{icon('check', 'ic tick')}")
                       for preset in PRESETS)
    densities = "".join(choice("seg", "density", value or "comfortable", value == look.density,
                               Look(look.theme, look.palette, value), label)
                        for value, label in ((None, "Comfortable"), ("compact", "Compact")))
    # D100, script only: the picture's size and which optional panels show, in this browser; neither changes what the
    # runtime does (the picture is the same one, and a hidden panel's feature keeps running)
    views = "".join(f'<button type=button class=seg data-view={value} aria-pressed={"true" if value == "fit" else "false"}>'
                    f"{icon(glyph)}{label}</button>" for value, label, glyph in VIEW_CHOICES)
    panels = "".join(f'<button type=button class=seg data-panel={name} aria-pressed=true>{icon("eye")}{label}'
                     f"<span class=pstate>: shown</span></button>" for name, label in OPTIONAL_PANELS)
    return (f"<div class=prefs><div class=pref><span class=pref-label id=pref-theme>Theme</span>"
            f"<div class=segs role=group aria-labelledby=pref-theme>{themes}</div></div>"
            f"<div class=pref><span class=pref-label id=pref-palette>Palette</span>"
            f"<div class=swatches role=group aria-labelledby=pref-palette>{swatches}</div></div>"
            f"<div class=pref><span class=pref-label id=pref-density>Density</span>"
            f"<div class=segs role=group aria-labelledby=pref-density>{densities}</div></div>"
            f"<div class='pref js-only'><span class=pref-label id=pref-view>Live picture</span>"
            f"<div class=segs role=group aria-labelledby=pref-view>{views}</div></div>"
            f"<div class='pref js-only'><span class=pref-label id=pref-panels>Optional panels</span>"
            f"<div class=segs role=group aria-labelledby=pref-panels>{panels}</div></div></div>"
            "<p class=note>Saved in this browser (with JavaScript); without it, the choice is kept in this page's "
            "address. States keep the same meaning, label and icon in every palette; camera pictures and snapshots are "
            "never recoloured.</p>"
            "<p class='note js-only'>The live picture's size and the optional panels are this browser's only: they "
            "change no feature (a hidden panel's feature keeps running; use Features for that), and the freshness bar, "
            "NOT CURRENT and any warning a hidden panel holds always stay in view.</p>")


VIEW_CHOICES = (("fit", "Fit", "fit"), ("actual", "Actual size", "actual"))  # D100
OPTIONAL_PANELS = (("chat", "Ask"), ("health", "Health"), ("delivery", "Alerts"))  # D100: panels a viewer may hide


def _hidden_panels(status: Mapping[str, Any]) -> str:
    """D100: what a hidden panel would warn about, kept in view: one line per optional panel that holds a warning,
    shown (by the stylesheet) only while that panel is hidden in this browser, with a button to show it again."""
    lines = []
    degraded = status.get("degraded") or []
    if degraded:
        first = str(degraded[0])
        more = f" and {len(degraded) - 1} more" if len(degraded) > 1 else ""
        lines.append(("health", f"Health is hidden here, and the runtime reports a problem: {first}{more}."))
    totals = (status.get("delivery") or {}).get("totals") or {}
    failed, ambiguous = totals.get("failed") or 0, totals.get("ambiguous") or 0
    if failed or ambiguous:
        lines.append(("delivery", f"Alerts is hidden here: {failed} failed (needs the operator) and {ambiguous} "
                                  "ambiguous alert deliveries."))
    shown = "".join(f'<div class="hw k-warn" data-key="hw-{name}" data-panel={name}>{icon("warn")}<p>{_e(text)}</p>'
                    f'<button type=button class=ghost data-show={name}>{icon("eye")}Show</button></div>'
                    for name, text in lines)
    return shown + _settings_warnings(status)


def _settings_warnings(status: Mapping[str, Any]) -> str:
    """Part 28: with script, Features lives in the Settings dialog, so what it warns about is kept in view on the page
    too (shown by the stylesheet only then: ``html.sd``), with a button that opens Features there."""
    controls = status.get("controls") or {}
    block = status.get("features")
    lines = []
    if controls.get("enabled") and controls.get("locked_s"):
        lines.append(("locked", f"Feature controls are locked for about {controls['locked_s']} s: too many wrong "
                                "control keys."))
    items = block.get("items") or {} if isinstance(block, Mapping) and controls.get("enabled") else {}
    running = {name for name, item in items.items() if isinstance(item, Mapping) and item.get("actual") == "running"}
    approved_pair = {"face", "chat"} <= running and _pair_approved(status.get("components") or {})
    if {"face", "chat"} <= running and not approved_pair:
        lines.append(("combined", FEATURES_COMBINED))

    def strip(key: str, text: str) -> str:
        return (f'<div class="hw k-warn" data-key="hw-features-{key}" data-panel=features>{icon("warn")}'
                f'<p>{_e(text)}</p><button type=button class=ghost data-open-settings=features>{icon("toggle")}'
                "Open Features</button></div>")

    out = "".join(strip(key, text) for key, text in lines)
    if approved_pair:
        # beta.2 fix19: the pair as setup B with its chat approved. In view, as the pair's caution always was: what
        # stays experimental beside the approved chat, as a claim of now; on a page that is no longer current, what
        # was last reported, as in Features (both layers hold a line: a claim's layers share one place, so an
        # empty one would leave a gap)
        out += _claim(strip("setup-b", FEATURES_SETUP_B), strip("setup-b-before", FEATURES_SETUP_B_BEFORE), block=True)
    return out


def _clock(stamp: object, *, date: bool = False) -> str:
    """A stored UTC time for display, to the millisecond, in a <time> element that keeps the stored text."""
    if not isinstance(stamp, str) or not stamp:
        return _e(None)
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if when.tzinfo is not None:
            when = when.astimezone(timezone.utc)  # (a time at the calendar's edge cannot be moved: shown as stored)
    except (ValueError, OverflowError):
        return f"<span class=mono>{_e(stamp)}</span>"
    text = when.strftime("%Y-%m-%d %H:%M:%S" if date else "%H:%M:%S") + f".{when.microsecond // 1000:03d} UTC"
    return f'<time datetime="{_e(stamp)}">{text}</time>'


KIND_ICONS = {"ok": "check", "warn": "warn", "crit": "crit", "off": "off", "done": "check", "stale": "clock"}


def _badge(kind: str, text: object, *, glyph: str | None = None, big: bool = False) -> _Markup:
    """A state label with its icon; the colour (k-*) is never the only cue."""
    size = " big" if big else ""
    return _Markup(f'<span class="badge k-{kind}{size}">{icon(glyph or KIND_ICONS[kind])}{_e(text)}</span>')


def _claim(current: str, replacement: str, *, block: bool = False) -> _Markup:
    """D71: a claim that something is current, stacked on what replaces it once the page is not current."""
    tag, cls = ("div", "fs") if block else ("span", "fs inl")
    return _Markup(f"<{tag} class='{cls}'><{tag} class=cur>{current}</{tag}><{tag} class=old>{replacement}</{tag}></{tag}>")


OK_STATES = frozenset({"available", "streaming", "ok", "running", "enabled", "live"})
WARN_STATES = frozenset({"degraded", "connecting", "waiting", "starting", "stale"})
CRIT_STATES = frozenset({"unavailable", "failed", "offline"})
STATE_LABELS = {
    "available": "Available", "unavailable": "Unavailable", "disabled": "Off", "streaming": "Streaming",
    "connecting": "Connecting", "waiting": "Waiting to reconnect", "starting": "Starting", "stopped": "Stopped",
    "failed": "Failed", "ok": "Working", "degraded": "Degraded", "running": "Running", "not_started": "Not started",
    "not_configured": "Not configured", "enabled": "On",
}


def _state_kind(state: object, problem: object = None, *, running: bool = True) -> str:
    if state in OK_STATES:
        return "warn" if problem else "ok"
    if state in WARN_STATES:
        return "warn"
    if state in CRIT_STATES or (state == "stopped" and running):
        return "crit"
    return "off"


def _state(state: object, problem: object = None, *, running: bool = True) -> _Markup:
    """A component's state; a healthy one is a current claim (D71)."""
    if state is None:
        return _badge("off", "Not reported", glyph="info")
    kind = _state_kind(state, problem, running=running)
    label = STATE_LABELS.get(str(state), str(state).replace("_", " "))
    if kind == "ok":
        return _claim(_badge("ok", label), _badge("off", f"Was {label.lower()}", glyph="clock"))
    return _badge(kind, label)


def _rows(pairs: list[tuple[str, object]]) -> str:
    return "".join(f"<tr><th>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in pairs)


def _table(headers: list[str], rows: list[list[object]], empty: str) -> str:
    if not rows:
        return f"<p class=muted>{_e(empty)}</p>"
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_e(c)}</td>" for c in row) + "</tr>" for row in rows)
    return f"<div class=wrap><table class=list><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _details(summary: str, body: str, *, key: str, cls: str = "") -> str:
    """Expandable technical detail (closed by default). ``cls``: more classes, such as narrow-only."""
    classes = f'"tech {cls}"' if cls else "tech"
    return (f"<details class={classes} id=d-{key}><summary>{icon('chevron', 'ic chev')}{_e(summary)}</summary>"
            f"<div class=body>{body}</div></details>")


def _narrow(full: object, *, cls: str, summary: str, key: str) -> str:
    """Session 114, part 4: a paragraph of ``full`` text as before on a wide screen; on a phone, the same text behind a
    disclosure labelled ``summary`` (closed until opened, kept as the reader left it through updates)."""
    return (f"<p class='{cls} wide-only'>{_e(full)}</p>"
            + _details(summary, f"<p>{_e(full)}</p>", key=key, cls="narrow-only"))


FACE_EXPERIMENTAL = "experimental: a validation run, not validated"


def _face_experimental(components: Mapping[str, Any]) -> bool:
    """D92: face recognition in a --face-validation run (its admission is PENDING_VALIDATION): what it shows is an
    experiment, and the page says so wherever it shows face recognition."""
    return (components.get("face") or {}).get("validation_run") is True


def _identity_counts(live: dict[str, Any]) -> str | None:
    counts = live.get("identity") if live else None
    if not counts:
        return None
    line = (f"known {counts.get('known')} (fresh {counts.get('fresh')}, retained {counts.get('retained')}) · "
            f"unknown {counts.get('unknown')} · uncertain {counts.get('uncertain')} · unresolved {counts.get('unresolved')}")
    if "associations_retained" in counts:  # part 28: kept apart from the raw counts above, which say the latest evidence
        line += f" · associations retained from an earlier match {counts.get('associations_retained')}"
    return line


# ---------------------------------------------------------------- recognition (D95)

FACE_FLAG = "Experimental · pending validation"
FACE_CONTEXT = ("Context only, never an access decision. Unknown means recent faces matched nobody enrolled, not that "
                "the person is a stranger.")
UNRESOLVED_TEXT = {  # the core's reasons (identity.state), in plain words
    "no face visible": "No face is visible on this track.",
    "no_face": "No face is visible on this track.",
    "face ownership ambiguous": "A face could belong to more than one person, so it is given to none.",
    "ambiguous": "A face could belong to more than one person, so it is given to none.",
    "no face observed yet": "No face has been seen on this track yet.",
    "face quality too low": "The face was too small or unclear to compare.",
    "low_quality": "The face was too small or unclear to compare.",
    "face matches more than one identity": "The face is too close to more than one enrolled identity to choose.",
    "embedding from an incompatible model": "The face could not be compared (a different model made the enrollment).",
    "no identities enrolled": "Nobody is enrolled, so no face can be recognized.",
    "face matched": "One face matched so far; recognition needs consistent matches.",
    "face matched nobody": "One face matched nobody so far; this needs consistent results.",
    "face recognition disabled": "Face recognition is off.",
    "face recognition unavailable": "Face recognition is unavailable.",
    # D97: an identity never crosses a break in a track's continuity (identity.continuity.NOT_CARRIED)
    "not carried over a break in tracking (a detection gap)":
        "The track was lost for a moment, so any earlier identity was dropped; new matches are needed.",
    "not carried over a break in tracking (the box jumped)":
        "The track's box jumped, so any earlier identity was dropped; new matches are needed.",
    "not carried over a break in tracking (it crossed another detection)":
        "This track crossed another detection, where their numbers could have changed hands, so any earlier identity "
        "was dropped; new matches are needed.",
    # beta.2: a face result found this track's face ownership ambiguous (identity.continuity.NOT_CARRIED_AMBIGUOUS)
    "not carried after its face ownership became ambiguous":
        "A face could have belonged to this person or another, so any earlier identity was dropped; new matches of "
        "faces that are this person's alone are needed.",
}


def _seconds_text(ms: object) -> str | None:
    return f"{ms / 1000:.1f} s" if isinstance(ms, int) and not isinstance(ms, bool) and ms >= 0 else None


# Track retention (session 116, part 28; PROPOSED, --identity-retention runs only): an established identity kept on a
# continuously followed track, shown apart from the latest face evidence (identity.retention)
RETAINED_ASSOCIATION = "Known — retained from an earlier match"
RETENTION_FLAG = "Experimental · track retention"
ASSOCIATION_EVIDENCE = {  # identity.retention.Evidence, in plain words
    "none": "no face result since that match",
    "match": "the newest face result matched the same enrolled identity",  # and why it is not current: _matched_but
    "unknown": "the newest face result matched nobody enrolled",
    "different_identity": "the newest face result matched a different enrolled identity",
    "too_small": "the newest face was too small to weigh against this identity",
    "low_quality": "the newest face was too unclear to compare",
    "margin": "the newest face was too close to more than one enrolled identity to choose",
    "incompatible": "the newest face could not be compared (a different model made the enrollment)",
    "no_face": "no face was visible on this track in the newest result",
    "not_analysed": "this track was not analysed in the newest face result",
}
ASSOCIATION_ENDED = {  # identity.retention.EndReason, in plain words
    "continuity_gap": "the track was lost for a moment (a detection gap)",
    "continuity_jump": "the track's box jumped",
    "continuity_crossing": "this track crossed another detection, where their numbers could have changed hands",
    "ambiguous_ownership": "a face could have belonged to more than one person",
    "track_not_current": "the track ended",
    "new_track_life": "this track number began a new track",
    "stream_epoch_change": "the video stream reconnected",
    "video_not_live": "the video was not live",
    "recognition_disabled": "face recognition was turned off",
    "max_since_match": "the time limit after its last successful match was reached",
    "sustained_contradiction": "reliable face results kept contradicting it",
    "conflicting_identity": "consistent faces matched a different enrolled identity",
}


def _matched_but(association: Mapping[str, Any], state: object, basis: object, fresh_window_s: object) -> str:
    """Why a retained association whose newest face result matched its identity is still not a current match, from
    the raw state the row carries beside it (wording only: nothing here decides anything). The raw rule can lack a
    current match for two different reasons, and the row must not give one for the other:

    - raw KNOWN on a retained basis: the consistent matches are there, and the newest of them has aged beyond the
      fresh window (no face result since, for instance while face analysis fails). The row says it is too old, and
      only when the match's own age bears that out;
    - raw UNCERTAIN or UNRESOLVED: the raw rule has no consistent run of matches now (one match after contradicting
      results, or the one match left once the earlier ones expired), however new or old that match is. The row says
      more are needed.

    Any other raw state says only that it is not shown as a current match."""
    age_ms = association.get("evidence_age_ms")
    numeric = isinstance(fresh_window_s, (int, float)) and not isinstance(fresh_window_s, bool)
    window = fresh_window_s if numeric else None
    if (state == "known" and basis == "retained" and window is not None and 0 < window < float("inf")
            and isinstance(age_ms, int) and not isinstance(age_ms, bool) and age_ms >= window * 1000):
        return f", but that match is older than {_number(window)} s, so it no longer counts as a current match"
    if state in ("uncertain", "unresolved"):
        return ", but more consistent results are needed to confirm it now"
    return ", but it is not shown as a current match"


def _association_text(association: Mapping[str, Any], retention: object, state: object = None, basis: object = None,
                      fresh_window_s: object = None) -> str:
    """A retained association's row: its last successful match, the newest evidence in plain words and its age, the
    counts toward the ends when there are any, and the bound. A retained identity says retained; a current one never
    comes here. The contradicting count states the whole rule, votes and span: a count at its number with the span not
    yet reached has not ended it. ``state`` and ``basis`` are the row's raw state, and ``fresh_window_s`` the policy's
    fresh window: a newest result that matched says why it is not a current match by them (_matched_but). Numbers
    and fixed labels only (no identity ID, D61)."""
    evidence = ASSOCIATION_EVIDENCE.get(str(association.get("evidence")), "the newest face result is not known")
    if association.get("evidence") == "match":
        evidence += _matched_but(association, state, basis, fresh_window_s)
    evidence_age = _seconds_text(association.get("evidence_age_ms"))
    bound_ms = association.get("max_since_match_ms")
    if "max_since_match_ms" in association and bound_ms is None:
        return ("Tracked by ByteTrack since the last confirmed match. Face comparisons pause while "
                "the same person is followed continuously. A break requires fresh recognition.")
    minutes = _number(bound_ms / 60_000) if isinstance(bound_ms, int) and not isinstance(bound_ms, bool) else None
    bound = f"{minutes} min" if minutes else "–"
    span = _number(retention.get("contradiction_span_s")) if isinstance(retention, Mapping) else None
    limits = (f" Reliable contradicting results so far: {_e(association.get('contradictions'))} (it ends at "
              f"{_e(association.get('contradiction_limit'))} or more spanning at least {_e(span or '–')} s)."
              if association.get("contradictions") else "")
    limits += (f" {_e(association.get('conflicts'))} of {_e(association.get('conflict_limit'))} consecutive results "
               "for a different enrolled identity." if association.get("conflicts") else "")
    since = f" ({_e(evidence_age)} ago)" if evidence_age else ""
    return ("Kept on this track from an earlier match, not confirmed by the latest faces. "
            f"Latest evidence{since}: {_e(evidence)}.{limits} Kept only while this track stays continuous, at most "
            f"{bound} after the last match.")


def _association_ended_text(ended: Mapping[str, Any]) -> str:
    """Why a track that had an association no longer has one, in one line: the most recent end on this track's life."""
    reason = ASSOCIATION_ENDED.get(str(ended.get("reason")), str(ended.get("reason")))
    age = _seconds_text(ended.get("age_ms"))
    return f" An earlier established identity on this track ended{f' {_e(age)} ago' if age else ''}: {_e(reason)}."


def _vote_time(published: object, vote_age_ms: object, label: str = "Newest face result") -> str:
    """When the newest face result on a track (or, for a retained association, its last successful match, part 28)
    was observed: its age at the report, and the clock time that implies."""
    age = _seconds_text(vote_age_ms)
    if age is None:
        return "No face result on this track yet."
    when = ""
    if isinstance(published, str):  # the report's clock time less a monotonic age: approximate, hence "about"
        try:
            observed = datetime.fromisoformat(published.replace("Z", "+00:00")) - timedelta(milliseconds=vote_age_ms)
            when = f" (about {_clock(observed.isoformat())})"
        except (ValueError, TypeError, OverflowError):
            when = ""
    return f"{label} {age} before this report{when}."


def _person(entry: Mapping[str, Any], published: object, policy: Mapping[str, Any]) -> str:
    """One tracked person's recognition state: the track it lives on, the state with its basis, and when its newest
    face result was observed. A current match is a current claim (D71); a retained identity says it is retained."""
    track, epoch = entry.get("track_id"), entry.get("stream_epoch")
    state, basis = entry.get("state"), entry.get("basis")
    # Part 28: track retention, in --identity-retention runs only: a retained association wins over the raw state's
    # wording below (only that wording: the raw state itself stays in the status and the data attributes)
    association = entry.get("association") if isinstance(entry.get("association"), Mapping) else None
    ended = entry.get("association_ended") if isinstance(entry.get("association_ended"), Mapping) else None
    retained_association = association is not None and association.get("state") == "retained"
    ttl = _number(policy.get("vote_ttl_s"))
    continuity = policy.get("continuity") if isinstance(policy.get("continuity"), Mapping) else None
    fresh_s = _number(policy.get("fresh_window_s"))
    needed = _number(policy.get("confirmations"))
    who = "an enrolled identity"  # the status carries no identity ID (D61, D95)
    if retained_association:
        verdict = _badge("done", RETAINED_ASSOCIATION, glyph="clock")
        what = _association_text(association, policy.get("retention"), state, basis, policy.get("fresh_window_s"))
    elif state == "known" and basis == "fresh":
        verdict = _claim(_badge("ok", "Known · current match", glyph="check"),
                         _badge("off", "Was a current match", glyph="clock"))
        what = f"Matches {who} ({_e(entry.get('reason'))}; the newest within {_e(fresh_s or '–')} s)."
    elif state == "known" and continuity:  # D97: kept only while the track is followed without a break
        verdict = _badge("done", "Known · retained", glyph="clock")
        followed = _seconds_text(entry.get("followed_ms"))
        what = (f"Retained from an earlier match with {who}; no usable face on this track since. This track has been "
                f"followed without a break for {_e(followed or '–')}. Kept until a break in tracking, a different "
                f"result, or {_e(_number(continuity.get('retention_s')) or '–')} s after its confirming matches.")
    elif state == "known":
        verdict = _badge("done", "Known · retained", glyph="clock")
        what = (f"Retained from an earlier match with {who}; no usable face on this track since. Kept on this track "
                f"only, until its confirming matches are {_e(ttl or '–')} s old or a different result arrives.")
    elif state == "unknown":
        verdict = _badge("off", "Unknown" + (" · retained" if basis == "retained" else ""), glyph="help")
        what = "Recent faces on this track matched nobody enrolled. Not a stranger verdict."
    elif state == "uncertain":
        verdict = _badge("warn", "Uncertain", glyph="warn")
        what = "Recent faces on this track disagree; no identity is shown."
    else:
        verdict = _badge("off", "Not recognized", glyph="off")
        reason = entry.get("reason")
        what = UNRESOLVED_TEXT.get(str(reason), f"Not recognized: {_e(reason)}.")
    status = entry.get("track_status")
    track_text = "confirmed" if status == "confirmed" else "not yet confirmed"
    if entry.get("predicted"):
        measured = _seconds_text(entry.get("last_measured_age_ms"))
        track_text += f"; position predicted, last detected {measured or '–'} before"
    rule = f" Recognition needs {_e(needed)} consistent face results." if needed and state == "unresolved" else ""
    if not retained_association and ended is not None:  # part 28: why no association stands now (one line)
        rule += _association_ended_text(ended)
        if state == "known":  # after an end the badge above can only be the raw rule, on votes it still counts
            rule += " The state shown is the raw recognition rule, still counting face results from before that end."
    # Part 28: only in --identity-retention runs, so every other run's rows stay exactly as they were
    # Part 28: a retained association's time line is its last successful match, not the newest raw vote's (which may
    # have expired while the identity is still retained); after an end, a track with no current vote is not one that
    # never had a result
    if retained_association:
        time_line = _vote_time(published, association.get("last_match_age_ms"), "Last successful match")
    elif ended is not None and entry.get("vote_age_ms") is None:
        time_line = "No current face result on this track since that end."
    else:
        time_line = _vote_time(published, entry.get("vote_age_ms"))
    data = ("" if "association" not in entry else
            f' data-association="{_e(association.get("state") if association else "none")}"'
            + (f' data-association-ended="{_e(ended.get("reason"))}"' if ended is not None else "")
            + (f' data-evidence="{_e(association.get("evidence"))}"' if association else ""))
    return (f'<li class=person data-key="p-{_e(epoch)}-{_e(track)}" data-state="{_e(state)}" '
            f'data-basis="{_e(basis or "none")}" data-group="{face_rows.group(entry)}"{data}>'
            f'<div class=who><strong>{icon("user")}Track {_e(track)}</strong>'
            f"<span class=muted>stream epoch {_e(epoch)} · {_e(track_text)}</span></div>"
            f"<div class=verdict>{verdict}</div><p class=what>{what}{rule}</p>"
            f"<p class=when>{time_line}</p></li>")


def _person_brief(entry: Mapping[str, Any]) -> str:
    """Beta.2 F2: a track past the panel's full rows, with the badge its full row would have (face_rows.group)."""
    track, epoch, state = entry.get("track_id"), entry.get("stream_epoch"), entry.get("state")
    kind = face_rows.group(entry)
    if kind == "current":
        verdict = _claim(_badge("ok", "Known · current match", glyph="check"),
                         _badge("off", "Was a current match", glyph="clock"))
    elif kind == "retained":
        association = entry.get("association")
        retained = isinstance(association, Mapping) and association.get("state") == "retained"
        verdict = _badge("done", RETAINED_ASSOCIATION if retained else "Known · retained", glyph="clock")
    elif state == "unknown":
        verdict = _badge("off", "Unknown", glyph="help")
    elif state == "uncertain":
        verdict = _badge("warn", "Uncertain", glyph="warn")
    else:
        verdict = _badge("off", "Not recognized", glyph="off")
    status = "confirmed" if entry.get("track_status") == "confirmed" else "not yet confirmed"
    return (f'<li class=person data-key="b-{_e(epoch)}-{_e(track)}" data-state="{_e(state)}" data-group="{_e(kind)}">'
            f"<div class=who><strong>{icon('user')}Track {_e(track)}</strong><span class=muted>stream epoch {_e(epoch)} · "
            f"{_e(status)}</span></div><div class=verdict>{verdict}</div></li>")


def _faces(status: Mapping[str, Any]) -> str:
    """The recognition panel's region (D95): what the runtime derived for each current person, with its basis and
    observation time, apart from connection health; experimental and pending validation wherever it is shown."""
    components = status.get("components") or {}
    live = status.get("live") or {}
    face = components.get("face") or {}
    state = face.get("state")
    # D92: shown wherever face recognition runs before its validation (a --face-validation run, the only way it can run
    # while its admission is PENDING_VALIDATION); an admitted run would carry no flag.
    flag = f"<span class=flag>{icon('flask')}{FACE_FLAG}</span>" if _face_experimental(components) else ""
    retention = (face.get("policy") or {}).get("retention")
    retention = retention if isinstance(retention, Mapping) else None
    if retention is not None:  # part 28: this run also keeps an established identity on its track, experimentally
        flag += f"<span class=flag>{icon('flask')}{RETENTION_FLAG}</span>"
    if state is None:
        return (f"<p class=empty>{icon('clock')}<span><strong>Not reported yet.</strong> The runtime has not reported "
                "face recognition yet.</span></p>")
    if state != "available" or "faces" not in live:
        if state == "disabled" and face.get("paused"):  # D99: turned off at runtime; nothing earlier is current
            title, glyph = "Face recognition is turned off.", "off"
            text = ("It was turned off in Features: earlier recognition is cleared and nothing is shown as current. "
                    "Core monitoring continues.")
        elif state == "disabled":
            title, text, glyph = "Face recognition is off.", "This run does not use face recognition.", "off"
        elif str(face.get("problem") or "").startswith("gallery_changed"):  # beta.2 E1: revoked, purged or enrolled
            title, glyph = "Face recognition is paused: the enrollment changed.", "clock"
            problem = str(face.get("problem"))
            cleared = ("The enrollment was changed while this run was going (a revocation, a purge or another "
                       "enrollment). Earlier recognition is cleared, and nobody is shown as recognized ")
            if problem == "gallery_changed_loading":
                text = cleared + "until the current enrollment is loaded. Core monitoring continues."
            elif problem == "gallery_changed_experiment_run":
                text = cleared + ("for the rest of this run: its enrollment experiment was set up against the earlier "
                                  "enrollment. Core monitoring continues.")
            else:
                text = cleared + (f"until it is: the current enrollment could not be loaded "
                                  f"({problem.partition(':')[2] or 'no reason reported'}). Core monitoring continues.")
        else:
            title, glyph = "Face recognition is unavailable:", "crit"
            text = f"{face.get('problem') or 'not working'}."
        return (f"{flag}<p class=empty>{icon(glyph)}<span><strong>{_e(title)}</strong> {_e(text)}</span></p>")
    validation = (" Validation run: recognition is not validated." if face.get("validation_run") else "")
    lede = f"<div class=lede>{flag}<p class=muted>{_e(FACE_CONTEXT)}{_e(validation)}</p></div>"
    video = live.get("video")
    published = live.get("published_utc")
    # D71: the panel says so itself once the page is not current (the report below is then dimmed as well); both layers
    # are one line, so switching between them moves nothing.
    context = _claim(f"<div class=context>{icon('clock')}<p>Derived by the runtime at {_clock(published)}.</p></div>",
                     f"<div class='context k-stale'>{icon('clock')}<p>NOT CURRENT: last derived at {_clock(published)}."
                     "</p></div>", block=True)
    if video != "fresh":
        context += (f"<div class='context k-warn'>{icon('warn')}<p>Video is {_e(video or 'not reported')}: what is "
                    "listed is as the runtime last derived it, not the scene now.</p></div>")
    policy = face.get("policy") or {}
    # Beta.2 F2: known people first (face_rows: current matches, then retained ones, then everyone else, each group by
    # stream epoch and track number), by the badge each row is drawn with; the runtime orders before its bound, and the
    # page orders again whatever it is given
    entries = sorted((entry for entry in live.get("faces") or [] if isinstance(entry, Mapping)), key=face_rows.order)
    # Tentative tracks are listed apart (session 68): the tracker has not confirmed them as people, and occupancy does
    # not count them, so they never appear in the same form as a person.
    rows = [_person(entry, published, policy) for entry in entries if entry.get("track_status") == "confirmed"]
    unconfirmed = [_person(entry, published, policy) for entry in entries if entry.get("track_status") != "confirmed"]
    if rows:
        people = f"<ul class=people>{''.join(rows)}</ul>"
    elif unconfirmed:
        people = f"<p class=empty>{icon('user')}<span>No confirmed person is tracked right now.</span></p>"
    else:
        reason = live.get("occupancy_reason")
        people = (f"<p class=empty>{icon('user')}<span>Nobody is tracked right now"
                  + (f" ({_e(reason)})" if reason and live.get("occupancy") == "unknown" else "") + ".</span></p>")
    if unconfirmed:
        people += (f"<div class=unconfirmed><h3>Unconfirmed detections</h3><p class=note>The tracker has not confirmed "
                   "these as people, and occupancy does not count them; what they cover is not known.</p>"
                   f"<ul class=people>{''.join(unconfirmed)}</ul></div>")
    more = live.get("faces_not_shown")
    brief = sorted((entry for entry in live.get("faces_more") or [] if isinstance(entry, Mapping)), key=face_rows.order)
    if brief:  # beta.2 F2: every track stays reachable; past the full rows, each briefly, in the same order
        extra = (f"<details class=tech data-key=faces-more><summary>{icon('chevron', 'ic chev')}{len(brief)} more "
                 f"track{'s' if len(brief) != 1 else ''}, in the same order (known people first)</summary><div class=body>"
                 f"<ul class=people>{''.join(_person_brief(entry) for entry in brief)}</ul></div></details>")
    else:  # a runtime before beta.2 counted them only
        extra = (f"<p class=note>{_e(more)} more tracks are not listed (the first {len(entries)} by track number are).</p>"
                 if isinstance(more, int) and more > 0 else "")
    report = f"<p class=note>Enrolled identities: {_e(face.get('identities_enrolled'))}.</p>"
    continuity = policy.get("continuity") if isinstance(policy.get("continuity"), Mapping) else None
    kept = (f"retained only while its track is followed without a break (no detection gap over "
            f"{_e(_number(continuity.get('max_gap_s')) or '–')} s, no jump of its box, no crossing of another "
            "detection, and no face that could have been someone else's), and "
            f"never longer than {_e(_number(continuity.get('retention_s')) or '–')} s after its confirming results; a "
            "break drops it at once, and a result from before the break no longer counts (continuity rule, validation "
            "runs only)" if continuity else
            f"retained, on that track only, until its confirming results are "
            f"{_e(_number(policy.get('vote_ttl_s')) or '–')} s old")
    rules = _details("How recognition is decided", (
        f"<p>A track becomes known after {_e(_number(policy.get('confirmations')) or '–')} consistent face results "
        "for the same enrolled identity, and unknown after as many that match nobody. \"Current match\" means the "
        f"newest of them is at most {_e(_number(policy.get('fresh_window_s')) or '–')} s old at the report; otherwise "
        f"the result is {kept}. A track that ends takes its result with it; a new "
        "track starts unresolved. Contradicting results make it uncertain at once.</p>"
        f"{_retention_paragraph(retention, policy)}"
        "<p class=muted>Thresholds, tracking and expiry are the runtime's own and are not changed by this page. Face "
        "data, similarities, names and identity IDs are never shown here.</p>"),
        key="faces")
    return f"{lede}{context}{people}{extra}{report}{rules}"


def _retention_paragraph(retention: Mapping[str, Any] | None, policy: Mapping[str, Any]) -> str:
    """Part 28: the track-retention rule, explained apart from raw face recognition, with its limitation stated."""
    if retention is None:
        return ""
    if policy.get("track_once") is True:
        return ("<p><strong>ByteTrack · experimental.</strong> After a confirmed match, "
                "the name follows the continuously measured person without repeated face comparisons. "
                "Other people can still be recognized. A lost or ambiguous track, a stream change or a "
                "change to enrollment clears the association. A fresh match is required to show it again.</p>")
    seconds = retention.get("max_since_match_s")
    minutes = _number(seconds / 60) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else None
    width = retention.get("min_face_width_fraction")
    percent = _number(round(width * 100, 3)) if isinstance(width, float) else None
    gap, step, overlap = (_number(retention.get(name)) or "–" for name in ("max_gap_s", "min_step_iou", "overlap_iou"))
    return (
        "<p><strong>Track retention (experimental, separate from the recognition rule above; PROPOSED values, not "
        f"validated).</strong> A track whose identity was established ({_e(_number(policy.get('confirmations')) or '–')} "
        "consistent matches after its last break) keeps that identity, labelled retained from an earlier match, while "
        "the track stays continuous and for at most "
        f"{_e(minutes or '–')} min after its last successful match of that identity: this is not whole-track retention. "
        f"It ends at once at a break in tracking (a detection gap over {_e(gap)} s, its box overlapping its previous box "
        f"by less than {_e(step)}, or a crossing: another detection overlapping it by at least {_e(overlap)} where the two "
        "numbers could have changed hands or the two have passed each other; overlap alone is no break; overlap is "
        "intersection "
        "over union, geometry only), when a face could belong to more than one person, when the track ends or starts "
        "again, when the video is no longer live (a stall or a stream reconnect) and when face recognition is turned "
        "off; after at least "
        f"{_e(_number(retention.get('contradiction_votes')) or '–')} reliable contradicting results spanning at least "
        f"{_e(_number(retention.get('contradiction_span_s')) or '–')} s since its last match; or at once on "
        f"{_e(_number(retention.get('conflict_votes')) or '–')} consecutive results for a different enrolled identity "
        f"within {_e(_number(retention.get('conflict_window_s')) or '–')} s (the recognition rule's vote expiry), "
        "which is then reported only on its own matches. A non-matching face narrower than "
        f"{_e(percent or '–')} % of the frame's width is degraded evidence and does not count toward the contradicting "
        "results, and neither does no face, a low-quality face or an unanalysed frame. Nothing carries over to a new "
        "track or a restart.</p>"
    )


# ---------------------------------------------------------------- features (D99)

FEATURE_INFO = {  # name, what it does; in page order
    "face": ("Face recognition", "Compares faces on tracked people with the enrolled gallery, about once a second. "
                                 "Detection, rules and alerts never depend on it."),
    "scene": ("Scene analysis", "Asks the on-device scene model about the live picture every few seconds and adds "
                                "its report to new incidents."),
    "chat": ("Chat", "Lets this page ask the scene model about the live picture. Separate from scene analysis: "
                     "either can be off while the other runs."),
    "live_view": ("Live view", "Sends live pictures to this page while someone watches it."),
    "snapshots": ("Incident snapshots", "Saves the frame that opened each new incident."),
}
FEATURE_ACTUAL = {  # actual state: (badge kind, label, glyph)
    "running": ("ok", "Running", "check"), "starting": ("off", "Starting", "clock"),
    "stopping": ("warn", "Stopping", "clock"), "off": ("off", "Off", "off"), "busy": ("warn", "Busy", "clock"),
    "unavailable": ("crit", "Unavailable", "crit"), "error": ("crit", "Error", "crit"),
}
FEATURE_TURNED_OFF = {
    "face": "Turned off: earlier recognition is cleared and nothing is shown as current. The model stays loaded; "
            "turning it on starts every track unresolved.",
    "scene": "Turned off: no scene check runs and no scene result is current. The model stays loaded, so chat can "
             "still use it.",
    "chat": "Turned off: questions are refused. Scene analysis is not affected.",
    "live_view": "Turned off: no picture is made, kept or sent.",
    "snapshots": "Turned off: new incidents record their snapshot as missing, saying so. Saved snapshots are kept "
                 "(their retention still applies).",
}
FEATURE_FINISHING = {
    "face": "Stopping: the face result in progress is discarded when it arrives.",
    "scene": "Stopping: the scene check in progress ends by its own deadline and only annotates its own incident.",
    "snapshots": "Stopping: snapshots already queued are still saved.",
}
FEATURE_RESTART = {
    "face": "This run did not start face recognition. It starts only at launch, because the gallery's passphrase is "
            "typed in the runtime's terminal and never in a page.",
    "scene": "This run did not start scene analysis. It starts only at launch, after its resource admission.",
    "chat": "This run did not offer chat. It starts only at launch, and needs scene analysis.",
    "live_view": "This run did not start the live view. It starts only at launch.",
    "snapshots": "This run did not start incident snapshots. They start only at launch.",
}
FEATURE_FLAGS = {  # added to sentinel run, besides what the run already uses
    "face": "--face --face-validation", "scene": "--scene", "chat": "--chat (with --scene; a flag admits nothing: "
    "chat is supported only where a record of this build, or the owner's one recorded extension of a record to "
    "this build, approves the run's setup, and --chat-validation makes a "
    "validation run)", "live_view": "--live-preview", "snapshots": "--snapshots",
}
FEATURE_VALIDATION = {
    "pending_validation": "Experimental · pending validation: turning it on does not admit or validate it.",
    "validation_run": "Validation run: chat is not admitted, and turning it on does not admit it.",
    "not_admitted": "Not admitted for this run.",
    # beta.2 fix16: admitted by a chat qualification record of this build (scene.chat_admission). Beta.2 fix19: a
    # record of the run's own setup (A without face recognition, B with it), and said only on the runtime's own
    # statement of that decision (_chat_supported), never on this label alone; answers stay advisory
    "qualified": "Visual chat · Supported: a qualification record of this build covers this model, device and setup. "
                 "Answers stay advisory.",
    # beta.2 fix19: admitted, and a part of the approved setup is off or changed now (Ask says which)
    "not_in_effect": "Visual chat · approved setup not in effect: a part of the setup that was approved is off, not "
                     "running or changed, and questions about the picture wait until it is in effect again (when "
                     "the scene model or face recognition has stopped, or the enrollment changed: until Sentinel is "
                     "started again). Ask says which.",
}
FEATURE_SUPPORTED_BEFORE = "Visual chat · last reported as supported (this page is not current)."
# Beta.2, the owner's decision of 25 December 2026: the same row where the approval is the owner's extension
FEATURE_EXTENDED = ("Visual chat · Supported by extension: the owner extended the approval that was measured on an "
                    "earlier build to this build, for this model, device and setup. This build was not retested "
                    "live. Answers stay advisory.")
FEATURE_EXTENDED_BEFORE = "Visual chat · last reported as supported by extension (this page is not current)."
# Beta.2 fix19: with face recognition and chat both on. Either the pair is setup B with its chat approved (then the
# approval is of chat alone, and the page says what stays experimental), or it is the experimental pair.
FEATURES_COMBINED = ("Face recognition and chat are both on. They have been checked separately only; together they "
                     "are not validated.")
FEATURES_SETUP_B = ("Face recognition and chat are both on, as setup B: visual chat is supported beside face "
                    "recognition by a qualification record of this build. " + CHAT_FACE_STAYS)
# What stands in that notice's place once the page is no longer current: what was last reported, as the Ask row says
# it of the label. (Not the experimental pair's caution: "checked separately only" is not true of a run that a
# record of setup B admitted, and the record did not stop existing when the page stopped refreshing.)
FEATURES_SETUP_B_BEFORE = ("Face recognition and chat were last reported as both on, as setup B with its chat "
                           "supported (this page is not current). Face recognition and identity retention are "
                           "experimental.")
# Beta.2, the owner's decision of 25 December 2026: the pair where setup B's chat is supported by the extension
FEATURES_SETUP_B_EXTENDED = ("Face recognition and chat are both on, as setup B: visual chat is supported beside face "
                             "recognition by the owner's extension of a qualification record that measured an "
                             "earlier build. This build was not retested live. " + CHAT_FACE_STAYS)
FEATURES_SETUP_B_EXTENDED_BEFORE = ("Face recognition and chat were last reported as both on, as setup B with its "
                                    "chat supported by extension (this page is not current). Face recognition and "
                                    "identity retention are experimental.")
FEATURES_NOTE = ("These controls change what the runtime does, for every viewer. Appearance changes only this "
                 "browser. Core monitoring (the camera, detection, tracking, rules, incidents and alerts) has no switch "
                 "here, and nothing is loaded, admitted or restarted from this page.")


# Beta.2 fix19: in a run whose chat a record admits, chat is approved as a whole setup and waits while a part of
# it is off. The Features panel then says so of the part, in place of "chat can still use it".
FEATURE_TURNED_OFF_APPROVED = {
    "scene": "Turned off: no scene check runs and no scene result is current. Chat is approved in this run as a "
             "setup that includes scene analysis, so questions about the picture wait until it is turned on again.",
    "face": "Turned off: earlier recognition is cleared and nothing is shown as current. The model stays loaded; "
            "turning it on starts every track unresolved. Chat is approved in this run as a setup that includes face "
            "recognition, so questions about the picture wait until it is turned on again.",
}
FEATURE_CHAT_APPROVED = ("Lets this page ask the scene model about the live picture. In this run chat is approved as "
                         "one whole setup: it waits while a part of that setup is off, not running or changed.")


def _feature_why(name: str, item: Mapping[str, Any], approved: ChatProfile | None = None) -> str:
    """``approved``: the setup a record admits this run's chat for, if any (the runtime's own statement)."""
    why, problem = item.get("why"), item.get("problem")
    if why == "running":
        return {"face": "Recognizing faces on the live stream.", "scene": "Checking the scene on the live stream.",
                "chat": "Questions can be asked below.", "live_view": "Pictures are sent while someone watches.",
                "snapshots": "A new incident's frame is saved."}.get(name, "Running.")
    if why == "pending":
        return "Waiting for the runtime to apply the change (at its next step)."
    if why == "turned_off":
        if approved is not None and (name == "scene" or (name == "face" and approved.face is not None)):
            return FEATURE_TURNED_OFF_APPROVED[name]
        return FEATURE_TURNED_OFF.get(name, "Turned off.")
    if why == "finishing":
        return FEATURE_FINISHING.get(name, "Stopping.")
    if why == "not_started":
        return FEATURE_RESTART.get(name, "This run did not start it.")
    text = {"failed_at_start": "Unavailable since startup", "not_admitted": "Unavailable",
            "paused_by_gate": "Paused by the runtime", "worker_stopped": "Error: the face worker stopped",
            # beta.2 fix19: an admitted chat whose approved setup is not in effect (the reason says which part)
            "setup_not_in_effect": "Paused: the approved setup is not in effect",
            "scene_worker_stopped": "Error: the scene worker stopped",  # beta.2 fix16: scene analysis and chat
            "server_not_ready": "Error: the scene server is not ready", "writer_problem": "Error"}.get(str(why),
                                                                                                   str(why))
    return f"{text}: {problem}." if problem else f"{text}."


def _feature_restart(name: str) -> str:
    return _details(f"Restart required to turn on {FEATURE_INFO[name][0].lower()}", (
        f"<ol class=steps><li>In the runtime's terminal, press Ctrl-C once and wait for it to stop: monitoring is "
        f"interrupted until it runs again.</li><li>Start <code>sentinel run</code> again with what this run used, "
        f"plus <code>{_e(FEATURE_FLAGS[name])}</code>.</li><li>Reload this page; with "
        "<code>--feature-controls</code>, unlock it with the new run's key.</li></ol>"
        "<p class=muted>Nothing restarts by itself; this page never restarts the runtime.</p>"), key=f"restart-{name}")


def _features(status: Mapping[str, Any]) -> str:
    """The Features region (D99): each feature's requested and actual state, why, and its switch. Without
    --feature-controls it is read only and says how each feature is chosen at launch."""
    block = status.get("features")
    controls = status.get("controls") or {}
    runtime_state = (status.get("runtime") or {}).get("state")
    enabled = bool(controls.get("enabled")) and isinstance(block, Mapping)
    items: Mapping[str, Any] = (block or {}).get("items") or {} if isinstance(block, Mapping) else {}
    accepting = enabled and bool((block or {}).get("accepting")) and runtime_state == "running"
    locked_s = controls.get("locked_s") or 0
    meta = (f'<div class=fmeta data-controls={"on" if enabled else "off"} data-accepting={1 if accepting else 0} '
            f'data-locked-s="{_e(locked_s)}">')
    if not enabled:
        meta += (f"<p class=note>{icon('info')}Read only: this run was started without "
                 "<code>--feature-controls</code>, so features stay as they were chosen at launch.</p>")
    elif not accepting:
        meta += f"<p class=note>{icon('clock')}Changes are accepted only while the runtime is running.</p>"
    if locked_s:
        meta += (f"<div class='alertbox k-warn'>{icon('warn')}<p>Too many wrong control keys: every control is "
                 f"locked for about {_e(locked_s)} s.</p></div>")
    meta += "</div>"
    rows = []
    components = status.get("components") or {}
    approved = _chat_supported(_chat_decided(components))[0]  # the setup a record admits this run's chat for
    for name, (label, what) in FEATURE_INFO.items():
        if name == "chat" and approved is not None:
            what = FEATURE_CHAT_APPROVED  # not "either can be off while the other runs": chat waits for its setup
        item = items.get(name) if enabled else None
        if item is None:  # read only: what the run's own status says
            item = _feature_from_components(name, status, components)
        actual = str(item.get("actual"))
        kind, word, glyph = FEATURE_ACTUAL.get(actual, ("off", actual.capitalize(), "info"))
        badge = (_claim(_badge(kind, word, glyph=glyph), _badge("off", f"Was {word.lower()}", glyph="clock"))
                 if kind == "ok" else _badge(kind, word, glyph=glyph))
        requested = item.get("requested")
        switchable = enabled and bool(item.get("switchable"))
        on = requested == "on"
        control = ""
        if enabled:
            control = (f'<button type=button class=switch role=switch aria-checked={"true" if on else "false"} '
                       f'data-feature={name} data-want={"off" if on else "on"} data-allowed={1 if switchable else 0} '
                       f'disabled aria-describedby="fw-{name}"><span class=vh>{_e(label)}: '
                       f'{"on" if on else "off"}</span><span class=knob aria-hidden=true></span></button>')
        said = str(item.get("validation"))  # the validation state the block states (never the row's name)
        if name == "chat" and said in ("qualified", "not_in_effect"):
            # beta.2 fix19: "Supported" is the runtime's decision or nothing. The label a Features block carries is
            # shown only when components.chat.admission says the same, complete: as supported only while chat is
            # running and the approved setup is in effect; as not in effect while chat is on and it is not; and
            # an off, unavailable, busy or failed chat says nothing of support
            setup, in_effect = _chat_supported(_chat_decided(components))
            said = ("" if setup is None else "qualified" if in_effect and actual == "running"
                    else "not_in_effect" if not in_effect and actual not in ("off", "unavailable") else "")
        # (25 December 2026) by the owner's extension: its own words, never the plain "Supported"
        extended = name == "chat" and said == "qualified" and _chat_extension(_chat_decided(components)) is not None
        validation = FEATURE_EXTENDED if extended else FEATURE_VALIDATION.get(said)
        flag = (f"<p class=flag>{icon('check' if said == 'qualified' else 'flask')}{_e(validation)}</p>"
                if validation else "")
        if said == "qualified":  # a current claim (D71): a page that is no longer current says what was last reported
            before = FEATURE_EXTENDED_BEFORE if extended else FEATURE_SUPPORTED_BEFORE
            flag = _claim(_Markup(flag), _Markup(f"<p class=flag>{icon('clock')}{_e(before)}</p>"), block=True)
        restart = _feature_restart(name) if enabled and item.get("why") == "not_started" else ""
        asked = (f"<p class=freq>Requested: <strong>{_e(requested or '–')}</strong> · now: "
                 f"<strong>{_e(word.lower())}</strong></p>") if enabled else ""
        rows.append(f'<li class=feature data-key="f-{name}" data-actual="{_e(actual)}">'
                    f"<div class=fhead><span class=ftitle><span class=fname>{_e(label)}</span>"
                    f"<span class=fstate>{badge}</span></span>{control}</div><p class=fwhat>{_e(what)}</p>"
                    f'<p class=fwhy id="fw-{name}">{_e(_feature_why(name, item, approved))}</p>{asked}{flag}{restart}'
                    "</li>")
    running = {name for name, item in items.items() if isinstance(item, Mapping) and item.get("actual") == "running"}
    combined = ""
    if {"face", "chat"} <= running:
        experimental_pair = f"<div class='alertbox k-warn'>{icon('warn')}<p>{_e(FEATURES_COMBINED)}</p></div>"
        # the pair as setup B with its chat approved is a current claim too: not current, the page says what was
        # last reported (never, of a run that a record of this pair admitted, that the pair was not checked)
        pair, pair_before = ((FEATURES_SETUP_B_EXTENDED, FEATURES_SETUP_B_EXTENDED_BEFORE)
                             if _chat_extension(_chat_decided(components)) is not None
                             else (FEATURES_SETUP_B, FEATURES_SETUP_B_BEFORE))
        combined = (_claim(_Markup(f"<div class='alertbox k-off'>{icon('info')}<p>{_e(pair)}</p></div>"),
                           _Markup(f"<div class='alertbox k-off'>{icon('clock')}<p>{_e(pair_before)}</p>"
                                   "</div>"), block=True)
                    if _pair_approved(components) else experimental_pair)
    log = (block or {}).get("log") if enabled else None
    history = ""
    if log:
        lines = [[entry.get("change"), _clock(entry.get("at_utc")), FEATURE_INFO.get(entry.get("feature"),
                  (entry.get("feature"),))[0], entry.get("requested"), entry.get("result")] for entry in reversed(log)]
        history = _details("Recent changes", _table(["change", "time", "feature", "requested", "result"], lines,
                                                    "No change yet.") +
                           "<p class=muted>Kept in the runtime's memory (the latest 20) and written once each to its "
                           "output. No key or address is ever logged.</p>", key="feature-log")
    launch = "" if enabled else _details("How features are chosen at launch", (
        "<p>Each feature starts only if <code>sentinel run</code> is started with its flag: "
        + ", ".join(f"{_e(FEATURE_INFO[name][0].lower())} <code>{_e(flag)}</code>" for name, flag in FEATURE_FLAGS.items())
        + ". With <code>--feature-controls</code> as well, what a run started can be turned off and on again here, "
        "with the operator's control key.</p><ol class=steps><li>In the runtime's terminal, press Ctrl-C once and wait "
        "for it to stop: monitoring is interrupted until it runs again.</li><li>Start it again with the flags wanted."
        "</li><li>Reload this page.</li></ol><p class=muted>Nothing restarts by itself; this page never restarts the "
        "runtime.</p>"), key="feature-launch")
    return f"{meta}{combined}<ul class=features>{''.join(rows)}</ul>{history}{launch}"


def _pair_approved(components: Mapping[str, Any]) -> bool:
    """Beta.2 fix19: face recognition and chat run together as setup B with its chat approved and in effect: the
    runtime's own statement, complete (_chat_supported), of a setup that has a face workload."""
    setup, in_effect = _chat_supported(_chat_decided(components))
    return setup is not None and setup.face is not None and in_effect


def _feature_from_components(name: str, status: Mapping[str, Any], components: Mapping[str, Any]) -> dict[str, Any]:
    """Read-only state of a feature from the run's own status (no --feature-controls). Beta.2 fix19: with what the
    run's own status says of its validation, so that a page without the controls says the same of an experimental
    face recognition, of a validation run's chat and of an approved chat setup as a page with them."""
    if name in ("face", "scene"):
        part = components.get(name) or {}
        state = part.get("state")
        experimental = {"validation": "pending_validation"} if name == "face" and part.get("validation_run") else {}
        if state == "available":
            return {"actual": "running", "why": "running", "requested": "on", **experimental}
        if state == "unavailable":
            return {"actual": "unavailable", "why": "failed_at_start", "problem": part.get("problem")}
        return {"actual": "off", "why": "not_started"}
    if name == "chat":
        chat = status.get("chat") or {}
        said = ({"validation": "validation_run"} if (components.get("chat") or {}).get("validation_run") is True
                else {"validation": "qualified"} if _chat_supported(_chat_decided(components))[0] is not None else {})
        if chat.get("state") == "available":
            return {"actual": "running", "why": "running", **said}
        if chat.get("state") in ("unavailable", "paused"):
            # (a paused chat keeps what the run states of its validation: an approved setup that is not in effect
            # makes chat wait, and this page says "not in effect" of it as a page with the controls does)
            approved, in_effect = _chat_supported(_chat_decided(components))
            waits = approved is not None and not in_effect  # the run's own statement: admitted, not in effect
            return {"actual": "unavailable" if chat.get("state") == "unavailable" else "busy",
                    "why": ("not_admitted" if chat.get("state") == "unavailable" else
                            "setup_not_in_effect" if waits else "paused_by_gate"),
                    "problem": chat.get("reason"), **(said if chat.get("state") == "paused" else {})}
        return {"actual": "off", "why": "not_started"}
    if name == "live_view":
        view = status.get("preview")
        return ({"actual": "running", "why": "running"} if view is not None and view.get("enabled")
                else {"actual": "off", "why": "not_started"})
    return ({"actual": "running", "why": "running"} if components.get("snapshots") is not None
            else {"actual": "off", "why": "not_started"})


PREVIEW_LABELS = {"live": "LIVE", "stale": "STALE: not current", "offline": "OFFLINE", "starting": "STARTING",
                  "paused": "OFF: turned off in Features"}  # D99
PREVIEW_KINDS = {"live": "ok", "stale": "warn", "offline": "crit", "starting": "off", "paused": "off"}
SEVERITY_KINDS = {"info": "off", "warning": "warn", "critical": "crit"}
SEVERITY_ICONS = {"info": "info", "warning": "warn", "critical": "crit"}
STATUS_KINDS = {"candidate": "off", "open": "warn", "acknowledged": "done", "resolved": "done", "dismissed": "off"}
STATUS_ICONS = {"candidate": "clock", "open": "bell", "acknowledged": "check", "resolved": "check", "dismissed": "off"}


def _number(value: object) -> str | None:
    """A whole or decimal number for display (``15``, ``7.5``); None for anything else."""
    return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _seconds(ms: object) -> str | None:
    return None if not isinstance(ms, int) else f"{ms / 1000:.1f} s"


def _severity(severity: object) -> _Markup:
    text = str(severity)
    return _badge(SEVERITY_KINDS.get(text, "off"), text.capitalize(), glyph=SEVERITY_ICONS.get(text, "info"))


def _status(status: object) -> _Markup:
    text = str(status)
    return _badge(STATUS_KINDS.get(text, "off"), text.capitalize(), glyph=STATUS_ICONS.get(text, "info"))


def _empty_frame(glyph: str, title: str, text: object, *, short: str | None = None) -> str:
    """An empty picture area with its title and why; with ``short``, a phone shows that instead (session 114, part 4;
    the full text then follows behind a disclosure)."""
    why = (f"<p>{_e(text)}</p>" if short is None
           else f"<p class=wide-only>{_e(text)}</p><p class=narrow-only>{_e(short)}</p>")
    return f"<div class=frame><div class=frame-empty>{icon(glyph)}<strong>{_e(title)}</strong>{why}</div></div>"


def _live_head(view: Mapping[str, Any] | None) -> str:
    """The live view's state line: LIVE (a current claim, D71), or why there is no current picture."""
    view = view or PREVIEW_OFF
    if not view.get("enabled"):
        return f"<div class=row>{_badge('off', 'Off', big=True)}<span class=muted>{_e(view.get('reason'))}.</span></div>"
    state = view.get("state")
    label = PREVIEW_LABELS.get(str(state), str(state).upper())
    reason = f"<span class=muted>{_e(view.get('reason'))}</span>"
    if state == "live":  # a claim that the video is current: only while the page is (D71); a missing picture is the
        # frame area's to say (D75: pictures come from the player's own requests, not from this document)
        return _claim(f"<div class=row>{_badge('ok', label, glyph='video', big=True)}{reason}</div>",
                      f"<div class=row>{_badge('stale', 'NOT CURRENT: last reported LIVE', big=True)}<span>when this "
                      f"page was last updated; it has not refreshed for {PAGE_CURRENT_S} s, so what it shows is "
                      "old.</span></div>", block=True)
    return f"<div class=row>{_badge(PREVIEW_KINDS.get(str(state), 'off'), label, big=True)}{reason}</div>"


def _frame_empty(view: Mapping[str, Any] | None) -> str:
    """The frame area when there is no picture to show (and none to keep)."""
    view = view or PREVIEW_OFF
    if not view.get("enabled"):
        return _empty_frame("video", "The live view is off", f"{view.get('reason')}.")
    state = view.get("state")
    if state == "live":
        return _empty_frame("image", "No picture", f"{view.get('problem') or 'none encoded yet'}.")
    if state == "paused":  # D99: nothing is encoded or kept while it is off
        return _empty_frame("off", "The live view is turned off",
                            "Turned off in Features: no picture is made, kept or sent; core monitoring "
                            "continues.")
    label = PREVIEW_LABELS.get(str(state), str(state).upper())
    shown = view.get("picture") or view.get("frame")
    return _empty_frame(KIND_ICONS[PREVIEW_KINDS.get(str(state), "off")], label,
                        "No picture is shown: the last frame is not current." if shown else view.get("reason"))


def _live_frame(view: Mapping[str, Any] | None) -> str:
    """The frame area as first served: the live picture, with its old-picture captions, or the empty frame."""
    picture = (view or {}).get("picture")
    if not picture:
        return _frame_empty(view)
    return (f'<figure class=frame data-frame="{_e(picture["stream_epoch"])}-{_e(picture["frame_seq"])}" '
            f'data-ingest="{_e(picture["ingest_utc"])}" data-age-ms="{_e(picture["age_ms"])}"><img class=pic '
            f'src="{_e(picture["url"])}" width="{_e(picture["width"])}" height="{_e(picture["height"])}" alt="Camera '
            f'picture, stream epoch {_e(picture["stream_epoch"])}, frame {_e(picture["frame_seq"])}">'
            f"<figcaption class=pic-old>{icon('clock')}<span>NOT CURRENT: no newer picture has arrived in time; this one "
            f"was received at {_clock(picture['ingest_utc'])}.</span></figcaption><figcaption class=kept>"
            f"{icon('clock')}<span></span></figcaption></figure>")


class ZoneStore:
    """Beta.2 S3: the zones the next launch would start with, as they are on disk now (the configuration file's own
    list, or the dashboard's saved file in its place), the editor's drafts composed from them, and its saves. The
    list on disk is read again only when one of the two files changed. Thread-safe."""

    def __init__(self, config_path: Path, running: Any, *, now: Callable[[], datetime] | None = None) -> None:
        self._path = Path(config_path)
        self._running = zones_digest(running)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._read: tuple[Any, dict[str, Any]] | None = None  # (the two files' signature, what was read)
        self._drafts: dict[str, dict[str, Any]] = {}
        self._saves: deque[float] = deque(maxlen=ZONE_SAVES_PER_MINUTE)

    def _signature(self) -> tuple[Any, ...]:
        out = []
        # the configuration file as the loader reads it (through a link, if it is one); the saved file itself
        for path, follow in ((self._path, True), (saved_zones_path(self._path), False)):
            try:
                info = os.stat(path, follow_symlinks=follow)
                out.append((info.st_ino, info.st_size, info.st_mtime_ns))
            except OSError:
                out.append(None)
        return tuple(out)

    def next(self) -> dict[str, Any]:
        """What the next launch would start with: {"state": "ok", "zones": the ZoneConfigs, "base": their digest,
        "source": "saved_file" or "configuration", "file", "saved_utc", "own": how many zones the configuration file
        itself lists, "differs": whether they are not this run's, "folder": why nothing can be saved there, or
        None}, or {"state": "problem", "problem": why it cannot be read}."""
        signature = self._signature()
        with self._lock:
            view = self._read[1] if self._read is not None and self._read[0] == signature else None
        if view is None:
            try:
                loaded = load_with_zones(self._path)
            except ConfigError as exc:
                view = {"state": "problem", "problem": "; ".join(exc.problems)[:300]}
            else:
                base = zones_digest(loaded.config.zones)
                view = {"state": "ok", "zones": tuple(loaded.config.zones), "base": base,
                        "source": "saved_file" if loaded.saved is not None else "configuration",
                        "file": saved_zones_path(self._path).name, "configuration": self._path.name,
                        "saved_utc": None if loaded.saved is None else loaded.saved.saved_utc,
                        "own": len(loaded.own), "differs": base != self._running}
            with self._lock:
                self._read = (signature, view)
                self._drafts.clear()  # composed from the list that was on disk before
        if view["state"] != "ok":
            return view
        return {**view, "folder": zones_folder_problem(self._path.parent)}  # judged anew each time: it can be put right

    def draft(self, text: str) -> dict[str, Any]:
        """A draft as a picture's request carries it: {"n": its number, "zones": the composed list, or None,
        "problem": what the validator says, or None}. Composed once for each text (the last few are kept)."""
        with self._lock:
            known = self._drafts.get(text)
        if known is not None:
            return known
        out: dict[str, Any] = {"n": None, "zones": None, "problem": "the draft could not be read"}
        try:
            if len(text) > ZONE_DRAFT_MAX:
                raise ValueError
            request = json.loads(text)
            if (not isinstance(request, dict) or set(request) != {"n", "zones"} or isinstance(request["n"], bool)
                    or not isinstance(request["n"], int) or not 0 <= request["n"] < 2**31):
                raise ValueError
            out["n"] = request["n"]
            current = self.next()
            if current["state"] != "ok":
                out["problem"] = "the zones for the next launch cannot be read now"
            else:
                out.update(zones=compose_zones(current["zones"], request["zones"]), problem=None)
        except ZonesProblem as exc:
            out["problem"] = exc.reason
        except (ValueError, RecursionError):
            pass
        with self._lock:
            if len(self._drafts) >= 4:
                self._drafts.pop(next(iter(self._drafts)))
            self._drafts[text] = out
        return out

    def save(self, request: object) -> tuple[int, dict[str, Any]]:
        """POST /zones' answer for a request that came from this page with the operator's key."""
        if (not isinstance(request, dict) or set(request) != {"base", "zones"} or not isinstance(request["base"], str)
                or len(request["base"]) > 64):
            return 400, {"state": "invalid", "reason": "exactly the list's base and the zones are expected"}
        now = time.monotonic()
        with self._lock:
            if len(self._saves) == ZONE_SAVES_PER_MINUTE and now - self._saves[0] < 60.0:
                return 429, {"state": "busy", "reason": f"at most {ZONE_SAVES_PER_MINUTE} saves a minute"}
            self._saves.append(now)
        saved_utc = self._now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            result = save_zones(self._path, request["base"], request["zones"], saved_utc=saved_utc)
        except ZonesProblem as exc:
            if exc.conflict:
                with self._lock:
                    self._read = None  # the answer carries what is on disk now, as the save itself just read it
                return 409, {"state": "changed", "reason": exc.reason, "next": zones_next_document(self.next())}
            if exc.device:  # the request was in order: the device could not save it here, now
                return 503, {"state": "error", "reason": exc.reason}
            return 400, {"state": "invalid", "reason": exc.reason}
        except Exception:  # noqa: BLE001 - never show exception text
            return 500, {"state": "error", "reason": "the zones could not be saved; nothing was changed"}
        return 200, {"state": result["state"], "next": zones_next_document(self.next())}


def zones_next_document(view: Mapping[str, Any]) -> dict[str, Any]:
    """``ZoneStore.next`` for the page's documents: plain numbers, labels and the zones' own names."""
    if view.get("state") != "ok":
        return {"state": "problem", "problem": view.get("problem")}
    return {**{key: view[key] for key in ("state", "base", "source", "file", "configuration", "saved_utc", "own",
                                           "differs", "folder")},
            "zones": saved_zones(view["zones"])}


LINE_UNCONFIRMED = {  # why a change of side at a threshold line was not a confirmed crossing (rules.line)
    "gap": "detections too far apart", "unmeasured": "a frame without a detection of the track",
    "tentative": "a detection that was not confirmed", "jump": "a jump of the box",
    "overlap": "another person's box over it",
    # beta.2 fix14: a detection whose box was shorter, so that which side the person stood on was not measured;
    # fix15: any box that shows only a part of the person (rule 5)
    "shorter": "a box that showed only a part of the person (a part may have been hidden)",
    "endpoint": "around an end of the line"}


def _line_text(line: Mapping[str, Any], counts: Mapping[str, Any] | None) -> str:
    """A zone's threshold line in words: where it runs, which side is inside, and what it counted in this run, as
    of the runtime's last report (``rules.line``)."""
    (ax, ay), (bx, by) = line.get("a") or (None, None), line.get("b") or (None, None)
    said = (f"threshold line from ({ax!r}, {ay!r}) to ({bx!r}, {by!r}), inside to the {line.get('inside')} of that "
            f"direction (dead band {line.get('dead_band')!r})")
    if not isinstance(counts, Mapping):
        return said
    unconfirmed = [(why, counts.get(f"unconfirmed_{why}") or 0) for why in LINE_UNCONFIRMED]
    not_confirmed = sum(count for _, count in unconfirmed)
    said += (f": {counts.get('crossed_in') or 0} confirmed inward and {counts.get('crossed_out') or 0} outward "
             f"crossing{'s' if (counts.get('crossed_in') or 0) + (counts.get('crossed_out') or 0) != 1 else ''} in this "
             "run, as of the last report")
    if not_confirmed:
        said += (f"; {not_confirmed} change{'' if not_confirmed == 1 else 's'} of side not confirmed ("
                 + ", ".join(f"{count}: {LINE_UNCONFIRMED[why]}" for why, count in unconfirmed if count) + ")")
    return said


def _zone_row(zone: Mapping[str, Any], counts: Mapping[str, Any] | None = None) -> str:
    """One configured zone as it is saved; its polygon and tested point are also data, for the page's own drawing.
    ``counts``: what its threshold line counted in this run, when it has one."""
    polygon = zone.get("polygon") or []
    corners = " ".join(f"({x!r}, {y!r})" for x, y in polygon)
    # D71: green only while the page is current; once it is not, the zone "was active" (the run may have ended)
    state = (_claim(_badge("ok", "Active in this run"), _badge("off", "Was active in this run", glyph="clock"))
             if zone.get("enabled") else _badge("off", "Disabled"))
    least = zone.get("min_duration_s")
    facts = [ZONE_RULE_NAMES.get(zone.get("rule"), zone.get("rule")),
             f"an entry after {least:g} s in it" if isinstance(least, (int, float)) else None,
             f"tests {ZONE_POINTS.get(zone.get('anchor'), zone.get('anchor'))}",
             "only during its schedule" if zone.get("scheduled") else None,
             f"revision {zone.get('revision')}"]
    line = zone.get("line") if isinstance(zone.get("line"), Mapping) else None
    line_data = "" if line is None else f' data-line="{_e(json.dumps(line))}"'
    line_said = "" if line is None else f"<span class=zone-line-said>{_e(_line_text(line, counts))}</span>"
    return (f'<li class=zone data-key="zone-{_e(zone.get("zone_id"))}" data-zone="{_e(zone.get("zone_id"))}" '
            f'data-enabled="{1 if zone.get("enabled") else 0}" data-anchor="{_e(zone.get("anchor"))}" '
            f'data-polygon="{_e(json.dumps(polygon))}"{line_data}><span class=zone-name><strong>{_e(zone.get("zone_id"))}</strong>'
            f"{state}</span><span class=muted>{_e(' · '.join(str(fact) for fact in facts if fact))}</span>"
            f"<span class='mono zone-corners'>corners (x, y): {_e(corners)}</span>{line_said}</li>")


def _zones(view: Mapping[str, Any] | None, live: Mapping[str, Any], preview: Mapping[str, Any] | None) -> str:
    """Beta.2 S3: the configured zones as they are saved, enabled or not, or that there is none while people are still
    tracked. Empty without a zone source: the page then holds an empty region and a hidden line for the marks' words,
    shows nothing of zones and has no Zones button."""
    if view is None:
        return ""
    head = f"<h3>{icon('scan')}Alert zones: active now (this run)</h3>"
    if view.get("state") != "running":
        why = ("The zones are listed once the runtime is running." if view.get("state") == "starting"
               else "The zones cannot be read from the runtime now.")
        return f"{head}<p class=note>{_e(why)}</p>"
    zones = view.get("zones") or []
    enabled = sum(1 for zone in zones if zone.get("enabled"))
    # People are tracked while the core itself can say who is there: fresh video and a detector that processed a
    # recent frame (occupancy is otherwise unknown, with its reason). A claim about now: D71's pair.
    if live.get("occupancy") in ("occupied", "empty"):
        tracking = _claim(_e(TRACKING_ACTIVE), _e(TRACKING_WAS))
    else:
        why = live.get("occupancy_reason")
        tracking = _e("Person tracking is not running now" + (f" ({why})." if why else ": see System health."))
    if not zones:
        lead = f"{tracking} {_e(NO_ZONES)}"
    elif not enabled:
        lead = (f"{tracking} " + _e(f"No alert zone is enabled: the {len(zones)} configured "
                                    f"{'is' if len(zones) == 1 else 'are'} disabled."))
    else:
        lead = (_e(f"{enabled} alert zone{'' if enabled == 1 else 's'} active in this run"
                   + (f"; {len(zones) - enabled} disabled." if len(zones) > enabled else "."))
                + ("" if live.get("occupancy") in ("occupied", "empty") else f" {tracking}"))
    lines = view.get("lines") if isinstance(view.get("lines"), Mapping) else {}
    rows = "".join(_zone_row(zone, lines.get(zone.get("zone_id"))) for zone in zones)
    show = f" <span class=js-only>{_e(ZONES_SHOW)}</span>" if (preview or {}).get("enabled") else ""
    return (f"{head}<p class=zone-lead data-zones={len(zones)} data-enabled={enabled}>{lead}</p>"
            + (f"<ul class=zone-list>{rows}</ul>" if rows else "")
            + f"<p class=note>{_e(ZONES_NOTE)}{show}</p>{_framing(view.get('framing'))}")


def _framing(guide: Mapping[str, Any] | None) -> str:
    """Beta.2 doorway batch, item 2: what the runtime's recent measured foot points say about the framing
    (``framing.guidance``), as of the last report: one line that is always there, with the count of things to check,
    and the sentences behind it (closed by default, so that the lines under it do not move as samples arrive). Empty
    when the runtime reports none."""
    if not isinstance(guide, Mapping):
        return ""
    warnings = guide.get("warnings") or []
    count, state = guide.get("samples") or 0, guide.get("state")
    if state == "no_samples":
        badge = _badge("off", "Framing: no samples yet", glyph="clock")
    elif state == "limited":
        badge = _badge("off", f"Framing: only {count} samples", glyph="clock")
    elif state == "stale":
        badge = _badge("off", f"Framing: {count} samples from before (video not fresh)", glyph="clock")
    elif warnings:
        badge = _badge("warn", f"Framing: {len(warnings)} thing{'' if len(warnings) == 1 else 's'} to check")
    else:
        badge = _badge("off", f"Framing: nothing to change in {count} samples")
    lines = "".join(f"<p class=note>{_e(line)}</p>" for line in framing.guidance_lines(dict(guide)))
    return (f"<div class=framing data-state=\"{_e(state)}\" data-samples={_e(count)} data-warnings={len(warnings)}>"
            f"<p class=inc-meta>{badge}</p>{_details('Framing guidance, from recent measured foot points', lines, key='framing')}</div>")


ZONE_EDITOR_OFF = {
    "no_controls": ("Zones can be changed from this page only in a run with the operator's feature controls "
                    "(sentinel run --feature-controls; the package's launcher starts every run with them)."),
    "problem": "Zones cannot be changed from this page until the zones for the next launch can be read.",
}


def _zones_next(view: Mapping[str, Any] | None) -> str:
    """Beta.2 S3: the zones the next launch would start with, apart from this run's, with whether and why they differ;
    and, for the editor, that list as data (the editor reads it once, when it is opened). Empty without a zone store."""
    following = (view or {}).get("next")
    if not following:
        return ""
    head = f"<h3>{icon('clock')}Alert zones: for the next launch (not active now)</h3>"
    editor = (view or {}).get("editor")
    if following.get("state") != "ok":
        return (f"{head}<p class=note><strong>The zones for the next launch cannot be read:</strong> "
                f"{_e(following.get('problem'))}. A launch is refused until this is corrected.</p>"
                f'<div id=zone-draft-source hidden data-editor="problem"></div>')
    zones = following.get("zones") or []
    running = {zone.get("zone_id"): zone.get("revision") for zone in (view or {}).get("zones") or []}
    source = ""
    if following.get("source") == "saved_file":
        source = (f"<p class=note>Zones are read from <span class=mono>{_e(following.get('file'))}</span>, written by "
                  f"this page (last at {_clock(following.get('saved_utc'), date=True)}); the zones: list of "
                  f"<span class=mono>{_e(following.get('configuration'))}</span> ({_e(following.get('own'))} listed) is "
                  "not used while that file exists.</p>")
    rows = ""
    for zone in zones:
        known = running.get(zone.get("zone_id"))
        change = "same as now" if known == zone.get("revision") else "changed" if known is not None else "new"
        state = _badge("off", "Next launch: enabled" if zone.get("enabled") else "Next launch: disabled",
                       glyph="clock" if zone.get("enabled") else None)
        corners = " ".join(f"({x!r}, {y!r})" for x, y in zone.get("polygon") or [])
        line = (f"<span class=zone-line-said>{_e(_line_text(zone['line'], None))}</span>"
                if isinstance(zone.get("line"), Mapping) else "")
        rows += (f'<li class=zone-next data-key="next-{_e(zone.get("zone_id"))}"><span class=zone-name><strong>'
                 f"{_e(zone.get('zone_id'))}</strong>{state}<span class=muted>{_e(change)} · revision "
                 f"{_e(zone.get('revision'))}</span></span><span class='mono zone-corners'>corners (x, y): "
                 f"{_e(corners)}</span>{line}</li>")
    if following.get("differs"):
        enabled = sum(1 for zone in zones if zone.get("enabled"))
        lead = (f"<p class=zone-lead>{_e(f'{len(zones)} zone' + ('' if len(zones) == 1 else 's'))} saved for the next "
                f"launch, {_e(enabled)} enabled. {_e(ZONES_NEXT_LATER)}</p>"
                + (f"<ul class=zone-list>{rows}</ul>" if rows else ""))
    else:
        lead = f"<p class=zone-lead>{_e(ZONES_NEXT_SAME)}</p>"
    if editor == "on":
        how = "<span class=js-only>Edit zones, above the picture, changes the zones for the next launch.</span>"
    elif editor == "folder":
        how = _e(f"Zones cannot be saved from this page: {following.get('folder')}.")
    else:
        how = _e(ZONE_EDITOR_OFF.get(editor, ZONE_EDITOR_OFF["problem"]))
    draft = [{key: zone.get(key) for key in ("zone_id", "enabled", "anchor", "polygon")}
             | ({"line": {key: zone["line"].get(key) for key in ("a", "b", "inside")}}
                if isinstance(zone.get("line"), Mapping) else {}) for zone in zones]
    return (f"{head}{lead}{source}<p class=note>{how}</p>"
            f'<div id=zone-draft-source hidden data-editor="{_e(editor)}" data-base="{_e(following.get("base"))}" '
            f'data-zones="{_e(json.dumps(draft))}"></div>')


def _zone_editor() -> str:
    """Beta.2 S3: the editor's own part of the page, outside every region (an update never replaces it or what the
    tester typed): shown by the script when Edit zones is pressed. The zones are drawn on the live picture above."""
    return f"""<div id=zone-editor class="zone-editor js-only" role=group aria-labelledby=h-zone-editor hidden>
<h3 id=h-zone-editor tabindex=-1>{icon("scan")}Edit the zones for the next launch</h3>
<p class=note>Draw and adjust on the live picture above; Hold this picture keeps one frame still while you draw (in this page only: nothing is saved). Drag a corner to move it, or drag the zone itself to move it whole. An arrow key, or an arrow button below, moves the selected corner by one pixel of the camera's own picture, whatever size it is shown at. The dots are recent measured foot points (the bottom centre of counted boxes): samples, not persons or visits. Nothing here changes this run: saved zones take effect the next time Sentinel is launched. While this is open, the picture shows this draft, not the zones that are active now, and the lines under the picture say what the zone rule would decide for it; they follow the draft while the picture is in view.</p>
<div class="row zone-new"><button type=button class=ghost id=zone-hold aria-pressed=false>{icon("image")}<span>Hold this picture</span></button><button type=button class=ghost id=zone-draw aria-pressed=false>{icon("scan")}Draw a zone</button><button type=button class=ghost id=zone-add-box>Add a box</button><button type=button class=ghost id=zone-add-whole>Add a whole-view zone</button><span class=muted id=zone-count></span></div>
<fieldset class=zone-pick id=zone-pick><legend>Zone to edit</legend><p class=muted id=zone-pick-empty>No zone yet. Press Draw a zone and drag on the picture, or press Add a box. No zone is needed for tracking: a zone only adds alerts.</p><div id=zone-pick-list></div></fieldset>
<div id=zone-fields class=zone-fields hidden>
<div id=zone-naming class=zone-naming>
<label for=zone-name>Name <span class=muted>(letters, digits, dots, hyphens, underscores; at most 32)</span></label>
<div class=field><input id=zone-name type=text maxlength=32 autocomplete=off spellcheck=false></div>
<div class="row zone-draft-check"><p id=zone-draft-verdict class="note zone-draft-verdict" role=status aria-live=polite></p><button type=button class=ghost id=zone-show-picture hidden>Show the picture</button></div>
</div>
<label class=zone-enabled><input type=checkbox id=zone-enabled> Enabled from the next launch</label>
<fieldset class=zone-corners-edit><legend id=zone-corners-legend>Corners, as fractions of the picture (x to the right, y downwards)</legend><div id=zone-corner-list></div></fieldset>
<fieldset class=zone-line-edit id=zone-line-edit><legend>Threshold line (optional): which way a person crossed</legend>
<p class=note id=zone-line-what>This zone has no threshold line.</p>
<div class=row><button type=button class=ghost id=zone-line-add>Add a line</button><button type=button class=ghost id=zone-line-swap>Swap inside and outside</button><button type=button class=ghost id=zone-line-remove>Remove the line</button></div>
<p class=note>A line is drawn across the way in. A crossing is counted only for a person who was detected on both sides of it, without a break, and whose path went through the line itself; it says how a stay in the zone began or ended, and raises no alert of its own. Drag its two ends on the picture (marked A and B), or select one and use the arrows. Check the words on the picture: the zone's side must read inside.</p>
</fieldset>
<fieldset class=zone-precise id=zone-precise><legend>Fine adjustment, in the camera's own pixels</legend>
<canvas id=zone-loupe class=zone-loupe width=176 height=176 role=img aria-label="The picture around the selected corner, magnified"></canvas>
<div class=zone-nudge>
<p id=zone-nudge-what class=zone-nudge-what>No corner is selected.</p>
<div class=row role=radiogroup aria-label="What the arrows move"><label><input type=radio name=zone-nudge-target id=zone-nudge-corner value=corner checked> This corner</label><label><input type=radio name=zone-nudge-target id=zone-nudge-zone value=zone> The whole zone</label></div>
<div class="row zone-nudge-pick"><button type=button class=ghost id=zone-corner-prev>Previous corner</button><button type=button class=ghost id=zone-corner-next>Next corner</button></div>
<div class=zone-nudge-keys><button type=button class=ghost id=zone-nudge-up data-nudge="0,-1">Up</button><button type=button class=ghost id=zone-nudge-left data-nudge="-1,0">Left</button><button type=button class=ghost id=zone-nudge-right data-nudge="1,0">Right</button><button type=button class=ghost id=zone-nudge-down data-nudge="0,1">Down</button></div>
<label class=zone-coarse><input type=checkbox id=zone-coarse> Coarse steps (10 pixels; Shift with an arrow key does the same)</label>
</div>
</fieldset>
<div class=row><button type=button class=ghost id=zone-undo>Undo changes to this zone</button><button type=button class=ghost id=zone-remove>Remove this new zone</button></div>
</div>
<div class=zone-samples id=zone-samples><p class=zone-samples-head><strong>Recent measured foot points</strong> <button type=button class=ghost id=zone-samples-clear>Clear samples (the camera was moved)</button></p><div id=zone-samples-lines class=zone-samples-lines tabindex=0 role=group aria-label="Recent measured foot points against the active zones and this draft"></div></div>
<p class=note>{_e(ZONE_EDGE_NOTE)} {_e(ZONE_NO_REMOVE)}</p>
<p id=zone-editor-note class=zone-editor-note role=status></p>
<div class="row zone-actions"><button type=button class=button id=zone-save>{icon("check")}Save for the next launch</button><button type=button class=ghost id=zone-reload hidden>Load the saved zones</button><button type=button class=ghost id=zone-unlock data-open-settings=features hidden>Open Features to unlock</button><button type=button class=ghost id=zone-close>Close</button><button type=button class=ghost id=zone-discard hidden>Discard changes and close</button></div>
</div>"""


def _picture_size(shown: Mapping[str, Any], picture: Mapping[str, Any] | None) -> str:
    """Route B: when the preview was given a copy smaller than the camera's picture, which size is which: the picture shown
    (the JPEG's), the copy it was made from, and the camera's own. Nothing under the substream profile."""
    if "processed_width" not in shown:
        return ""
    made = f"{_e(picture['width'])}×{_e(picture['height'])} shown, " if picture else ""
    return (f"<div><dt>Picture size</dt><dd>{made}from a {_e(shown['processed_width'])}×{_e(shown['processed_height'])} "
            f"copy of the camera's {_e(shown['native_width'])}×{_e(shown['native_height'])} picture</dd></div>")


def _live_facts(view: Mapping[str, Any] | None) -> str:
    view = view or PREVIEW_OFF
    if not view.get("enabled"):
        return ""
    picture = view.get("picture")
    shown = picture or view.get("frame")
    facts = ""
    if shown:
        age = picture["age_ms"] if picture else view.get("age_ms")
        facts = ("<dl class=facts>"
                 f"<div><dt>Frame age</dt><dd>{_e(_seconds(age))} <span class=muted>when this update was generated</span></dd></div>"
                 f"<div><dt>Ingest time</dt><dd>{_clock(shown['ingest_utc'])}</dd></div>"
                 f"<div><dt>Frame</dt><dd>stream epoch {_e(shown['stream_epoch'])}, frame {_e(shown['frame_seq'])}</dd></div>"
                 f"{_picture_size(shown, picture)}</dl>")
    bounds = view.get("bounds") or {}
    note = (f"With JavaScript, this page asks the device for one picture at a time, the newest, as soon as it has "
            f"shown the last; a picture is shown as live for at most {_e(_seconds(bounds.get('stale_after_ms')))} after "
            "its frame was received by the device (its age when sent, plus the time since this browser asked for it). "
            f"Pictures are at most {bounds.get('max_width')}×{bounds.get('max_height')}, at most "
            f"{_e(_number(bounds.get('max_encodes_per_s')))} per second for all viewers (fewer while monitoring work "
            "waits), "
            "encoded only while someone watches, from the frames the runtime already reads; nothing is saved. When no "
            "newer picture can be shown, the last one stays, dimmed and marked as an old frame with its time. Without "
            "JavaScript the picture is the one made with the page.")
    about = _details("About this picture", (f"<p>{_e(view.get('time_label'))}</p>" if view.get("time_label") else "")
                     + f"<p class=muted>{_e(note)}</p>", key="picture")
    return f"{facts}{about}"


def _capabilities(live: Mapping[str, Any], components: Mapping[str, Any], running: bool) -> str:
    """What the runtime can do right now: detector, scene analysis, face recognition, alerts."""
    if not live:
        return ""
    channels = (components.get("notifications") or {}).get("channels") or {}
    alerts = ("disabled" if not channels else
              "available" if all(c.get("state") == "available" for c in channels.values()) else "unavailable")
    chips = []
    experimental = _face_experimental(components)
    for name, state in (("Detector", live.get("detector")), ("Scene analysis", live.get("scene_analysis")),
                        ("Face recognition", live.get("face_recognition")), ("Alerts", alerts)):
        kind = _state_kind(state, running=running)
        word = STATE_LABELS.get(str(state), str(state)).lower()
        if name == "Face recognition" and experimental:  # D92: a face validation run is never shown as plain
            word += f" ({FACE_EXPERIMENTAL})"
        label = f"{name}: {word}"
        chips.append(_claim(_badge("ok", label), _badge("off", f"{name}: was {word}", glyph="clock"))
                     if kind == "ok" else _badge(kind, label))
    return f"<div class=caps aria-label=Capabilities>{''.join(chips)}</div>"


def _monitoring(runtime: Mapping[str, Any], degraded: list[str]) -> _Markup:
    state = runtime.get("state")
    if state == "running":
        current = (_badge("ok", "Monitoring", glyph="shield") if not degraded
                   else _badge("warn", "Monitoring, degraded"))
        return _claim(current, _badge("off", "Last reported: monitoring" if not degraded
                                      else "Last reported: degraded", glyph="clock"))
    return _badge("off", STATE_LABELS.get(str(state), str(state).capitalize()), glyph="clock")


def _chat_experimental(components: Mapping[str, Any]) -> bool:
    """Part 35: chat runs as a guarded validation run (D77: --chat-validation), as the runtime's own chat status says;
    the panel then shows a compact experimental flag beside its availability."""
    return (components.get("chat") or {}).get("validation_run") is True


def _chat_decided(components: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Beta.2 fix19: the runtime's own statement of what decided chat in this run (components.chat.admission), or
    None. This alone makes the page say that chat is supported: never a flag of the Features block, a label a
    document carries elsewhere, an earlier document or anything this browser keeps."""
    decided = (components.get("chat") or {}).get("admission")
    return decided if isinstance(decided, Mapping) else None


def _chat_supported(decided: Mapping[str, Any] | None) -> tuple[ChatProfile | None, bool]:
    """(the setup a record admits this run's chat for, whether that setup is in effect now). (None, False) unless
    the statement is complete: the state ``supported``, one of the build's two setups with that setup's own
    criteria, and a record's id. A statement that lacks any of it supports nothing."""
    if decided is None or decided.get("state") != "supported":
        return None, False
    key, record = decided.get("profile"), decided.get("qualification")
    setup = CHAT_PROFILES.get(key) if isinstance(key, str) else None
    if (setup is None or decided.get("criteria") != setup.criteria_id or not isinstance(record, str)
            or not RECORD_ID.fullmatch(record)):
        return None, False
    if "extension" in decided and _chat_extension(decided) is None:
        return None, False  # an extension that is named and is not one: nothing is supported by it
    return setup, decided.get("in_effect") is True


def _chat_extension(decided: Mapping[str, Any] | None) -> str | None:
    """Beta.2, the owner's decision of 25 December 2026: the id of the owner's extension the runtime's statement
    rests on, or None (the statement is then of a record of this very build). With it the page says "Supported by
    extension" and that this build was not retested live: never the plain "Supported"."""
    extension = (decided or {}).get("extension")
    return extension if isinstance(extension, str) and EXTENSION_ID.fullmatch(extension) else None


def _chat_extended_about(setup: ChatProfile, record: str, extension: str) -> str:
    """The information card where the run's chat is supported by the owner's extension (``record``: the measured
    record's id, already markup). It never says that this build was measured: the record is of an earlier build.
    The day of the decision and the files that differ are the registry entry's own words (``extension_says``),
    when this build carries that entry."""
    name = f"<code>{_e(extension)}</code>"
    entry = registry_extensions().get(extension)
    told = "" if entry is None or entry.extension_id != extension else extension_says(entry)
    detail = f"<p class=note>{_e(told[:1].upper() + told[1:])}.</p>" if told else ""
    return _claim(
        _Markup(f"<p class=note>{_e('Supported by extension ')}{name}{_e(' of qualification ')}{record}"
                f"{_e(f': that record measured setup {setup.letter} ({setup.says}) on an earlier build of Sentinel.')}"
                f"{_e(' The owner extended its approval to this build, which was not retested live. Answers are')}"
                f"{_e(' advisory and can be wrong.')}</p>"),
        _Markup(f"<p class=note>{_e('Last reported as supported by extension ')}{name}{_e(' of qualification ')}"
                f"{record}{_e(f' (setup {setup.letter}). This page is not current.')}</p>"), block=True) + detail


def _chat_state(view: Mapping[str, Any] | None, video: object = None, experimental: bool = False,
                decided: Mapping[str, Any] | None = None) -> str:
    """Whether chat can be asked now (D74); available is a current claim (D71). ``video`` (part 28): the runtime's
    video state, carried as data for the page's automatic refresh, which pauses unless it is fresh. Part 35: the
    reason stays here, in view, for every state but available, whose reason (what may be asked, with a validation
    run's note) is in the panel's information card (_chat_about); ``experimental`` adds the compact flag.

    Beta.2 fix19, ``decided`` (the runtime's statement, _chat_decided): "Visual chat · Supported" only while a
    record admits this run's own setup, that setup is in effect and chat is available, as a current claim like
    the badge beside it; with a part of the approved setup off or changed the row says that instead; a validation
    run says which setup it is and whether its approval is pending. Off, paused and unavailable say their reason
    and nothing of support."""
    view = view or CHAT_OFF
    state = str(view.get("state"))
    if state == "available":
        badge = _claim(_badge("ok", "Available", glyph="chat"), _badge("off", "Was available", glyph="clock"))
    elif state == "paused":  # D77: memory pressure or missed scene deadlines (monitoring comes first); beta.2
        # fix19: or an admitted chat whose approved setup is not in effect. The reason shown below says which.
        badge = _badge("warn", "Paused", glyph="clock")
    else:
        badge = _badge("off", {"off": "Off", "unavailable": "Unavailable"}.get(state, state.capitalize()), glyph="off")
    flag = f"<span class=flag>{icon('flask')}{_e(CHAT_EXPERIMENTAL)}</span>" if experimental else ""
    setup, in_effect = (None, False) if experimental else _chat_supported(decided)
    if setup is not None and state == "available" and in_effect:
        flag = _claim(_badge("ok", CHAT_SUPPORTED, glyph="check"), _badge("off", CHAT_SUPPORTED_BEFORE, glyph="clock"))
        if _chat_extension(decided) is not None:  # (25 December 2026) by the owner's extension: never the plain word
            flag = (_claim(_badge("ok", CHAT_EXTENDED, glyph="check"),
                           _badge("off", CHAT_EXTENDED_BEFORE, glyph="clock"))
                    + f"<span class=muted>{_e(CHAT_EXTENDED_SAYS)}</span>")
    elif setup is not None and not in_effect:
        told = NOT_IN_EFFECT.get(str((decided or {}).get("not_in_effect")), "the approved setup is not in effect")
        flag = f"<span class=flag>{icon('info')}{_e(CHAT_NOT_IN_EFFECT)}</span>"
        if state == "available":  # otherwise the reason below already says why chat waits
            flag += f"<span class=muted>{_e(told[:1].upper() + told[1:])}.</span>"
    if experimental and decided is not None and decided.get("state") == "validation_run":
        validated = CHAT_PROFILES.get(decided.get("profile")) if isinstance(decided.get("profile"), str) else None
        if validated is not None:  # which setup this validation run is, and whether its approval is pending
            approval = decided.get("approval")
            flag += ("<span class=muted>" + _e(
                f"Validation run of setup {validated.letter}, as asked: this run is not the approved one."
                if approval == "recorded" else
                # an approval that exists is never said to be pending: it does not cover this device or model
                f"Validation run of setup {validated.letter}: an approval of this build exists and does not cover "
                "this run (another device, system software or model)." if approval == "not_covering" else
                f"Validation run of setup {validated.letter}: its approval for this build is pending.") + "</span>")
    why = "" if state == "available" else f'<span class=muted>{_e(view.get("reason"))}.</span>'
    live = video if video in ("fresh", "stale", "offline", "starting") else "unknown"
    return f'<div class=row data-chat-state="{_e(state)}" data-video={live}>{badge}{flag}{why}</div>'


def _chat_about(view: Mapping[str, Any] | None, decided: Mapping[str, Any] | None = None,
                experimental: bool = False) -> str:
    """Part 35: the runtime's own reason while chat is available (what may be asked, and in a validation run, that
    chat is not admitted), for the panel's information card; empty in every other state, whose reason _chat_state
    keeps in view. Beta.2 fix19: for an admitted chat, by which record and for which setup, and in setup B that
    face recognition and identity retention stay experimental."""
    view = view or CHAT_OFF
    if str(view.get("state")) != "available":
        return ""
    about = f'<p class=note>{_e(view.get("reason"))}.</p>'
    setup, in_effect = (None, False) if experimental else _chat_supported(decided)
    if setup is not None and in_effect:  # a current claim (D71), like the row's badge: never said of what was
        record = f"<code>{_e((decided or {}).get('qualification'))}</code>"
        extension = _chat_extension(decided)
        about += _chat_extended_about(setup, record, extension) if extension is not None else _claim(
            _Markup(f"<p class=note>{_e('Supported for this build, model and device by qualification ')}{record}"
                    f"{_e(f', which approves setup {setup.letter} ({setup.says}) and nothing else. Answers are advisory and can be wrong.')}"
                    "</p>"),
            _Markup(f"<p class=note>{_e('Last reported as supported by qualification ')}{record}"
                    f"{_e(f' (setup {setup.letter}). This page is not current.')}</p>"), block=True)
        if setup.face is not None:
            about += f"<p class=note>{_e(CHAT_FACE_STAYS)}</p>"
    return about


# Beta.2 incident analytics (increment 1): a zone rule's case in words, from ``incidents.entries``. Why a departure is
# unknown, as a clause after "departure not observed:" (the presence ended without one being measured) or "departure
# unknown:" (its record ends).
DEPARTURE_NOT_OBSERVED = {
    zone_entries.VIDEO_LOST: "video was lost (stall, outage or disconnect)",
    zone_entries.RECONNECTED: "the stream reconnected",
    zone_entries.TRACK_LOST: "the track was lost (not detected for the track expiry period)",
    zone_entries.NOT_DETECTED: "the person was no longer detected (longer than the gap tolerance)",
    zone_entries.TRACK_UNCONFIRMED: "the track was no longer confirmed",
    zone_entries.LEFT_UNCONFIRMED: "last measured outside the zone, then no longer detected (no exit was seen)",
    zone_entries.LEFT_BRIEFLY: "measured outside the zone's edge margin only briefly (no exit was seen)",
    zone_entries.EDGE_ONLY: "measured outside the zone only within its edge margin (the person may not have left)",
    zone_entries.NO_STEP: ("measured outside the zone's edge margin, but never beyond twice that margin (the person "
                           "may not have left)"),
    zone_entries.LEFT_BROKEN: "measured outside the zone, but the track was not followed without a break ({lapse})",
    # beta.2 fix14 (the review of 19 December 2026): a box that only got shorter proves no exit; fix15 (the review
    # of 20 December): nor does any box that shows only a part of the person where they stood
    zone_entries.SHORT_BOX: ("measured outside the zone only while its box showed less of the person, as with a part "
                             "of the body hidden (the person may not have left)"),
}
# Why a track was not followed from one detection to the next (rules.zones.LAPSES), as the page says it.
LAPSE_TEXT = {zone_rules.GAP: "a detection gap", zone_rules.JUMP: "its box jumped",
              zone_rules.OVERLAP: "another person's box overlapped it", zone_rules.TENTATIVE: "a tentative detection"}
DEPARTURE_NOT_RECORDED = {
    zone_entries.RECORD_ENDS: "the record ends without one",
    zone_entries.END_NOT_RECORDED: "no end was recorded, and the rule no longer follows this presence",
    zone_entries.END_UNREADABLE: "its end is recorded in a form this build does not read",
}
ZONE_RULE_NAMES = {"restricted": "restricted zone", "dwell": "dwell zone"}
# A presence the rule still holds reads "still in the zone" only if it was measured there this recently; the rule
# keeps a presence for the gap tolerance after its latest in-zone detection, and the page then says for how long the
# person has not been measured in the zone. Both are as of the runtime's last report, never "now" (D71).
SEEN_IN_ZONE_MS = 500
ENTRIES_NOTE = (
    "A presence is one continuous stay of one track in the zone that lasted the zone's minimum time. It is not a "
    "person and not a visit: a tracker that loses a person and finds them again records two presences, and nothing "
    "here joins presences by track number, nearness or time. Time in zone is measured between a presence's first and "
    "latest detections in the zone; it is the whole stay only for a presence that was seen leaving, and a lower bound "
    "otherwise. Outside the zone means clear of it: further from its edge than the edge margin (one hundredth of "
    "the picture), on a track followed without a break (no gap longer than the gap tolerance, no jump of its box, no "
    "other person's box over it). Seen entering: its track had been measured clear of the zone for at least the "
    "zone's gap tolerance before its first detection in it, or it crossed the zone's threshold line inward, "
    "measured on both sides without a break, coming from clear of the zone. Seen leaving: after its last detection "
    "in the zone its track was measured clear of the zone for at least half that tolerance, or it crossed the line "
    "outward and was then measured clear of the zone. A foot point over the edge by less than the margin, a box "
    "that jumped and a track under another person's box are neither. Since the rule of 19 December 2026 a seen "
    "entry or exit also needs one detection beyond twice the margin, and a box that only got shorter (the lower "
    "body hidden) or grew back is neither: it moves the tested point without the person moving. An earlier "
    "build's record says left, or seen entering, for any distance outside the zone, and one of the build of 17 "
    "December for any distance beyond one margin: both are shown as recorded, are not counted as seen, and "
    "separate no two presences. "
    "Separate visits are stated as a minimum, never as an exact number or a maximum: at least as many as the "
    "presences that cannot continue one another (two measured in the zone at once; one seen leaving before the next "
    "began; one seen entering). The other presences may each be a further visit or the continuation of one: the "
    "record cannot tell. Two presences whose boxes were never measured apart may be two boxes of one person, and a "
    "presence first seen where a track measured leaving had stood may be that person under a new number: neither "
    "adds a visit to the minimum. And one presence can be more than one visit: a person who steps out and back within the gap "
    "tolerance, or a track that passes from one person to another, stays one presence (a zone's threshold line counts "
    "every confirmed crossing of the run under Zones). A person who was never detected, or whose feet were below the "
    "picture's edge, is in no presence at all.")
# For a presence whose record states no edge margin and still says that it was seen entering or that it left (an
# earlier build's: any distance outside the zone counted): shown as recorded, and said to be so.
EARLIER_RULE = "as an earlier build recorded it: any distance outside the zone counted"
# Beta.2 fix14 (the review's finding 6): likewise for a record that states an edge margin and no step multiple (the
# build of 17 December: decided on one margin), and for one that states a rule this build does not count. Neither is
# read as this build's evidence; both are shown as recorded.
ONE_MARGIN_RULE = "as a build with one edge margin recorded it: no step beyond twice the margin was asked"
OTHER_RULE = "as recorded under rule {rule}, which this build does not count"
# What a current record was decided under, said once for a case (rules.zones: EDGE_MARGIN, STEP_MARGINS, RULE_VERSION)
RULE_SAID = (f"rule {zone_rules.RULE_VERSION}: edge margin {zone_rules.EDGE_MARGIN:g}, a step beyond "
             f"{zone_rules.STEP_MARGINS:g} margins")
BESIDE_TEXT = "its box was never measured apart from another presence's (may be the same person)"
# The worst state an interruption of the video reached (coverage.CoverageLog), as the page says it.
COVERAGE_WORST = {"stalled": "no frame was processed", "stale": "stale", "offline": "offline", "starting": "starting"}
# How a presence began (rules.zones.BEGINS), as a clause; "{t}" is its measured time, when the record gives one.
BEGAN_TEXT = {
    zone_rules.SEEN_ENTERING: "seen entering",
    zone_rules.BRIEFLY_OUTSIDE: "entry not confirmed: measured outside the zone for only {t} before",
    zone_rules.NEAR_EDGE: "entry not confirmed: measured outside the zone before only within its edge margin",
    zone_rules.NO_STEP_OUTSIDE: ("entry not confirmed: measured outside the zone's edge margin for {t} before, but never "
                                 "beyond twice that margin"),
    zone_rules.NOT_FOLLOWED: "entry not confirmed: not followed into the zone without a break ({lapse})",
    zone_rules.FIRST_SEEN_INSIDE: "entry not observed: first seen in the zone",
    zone_rules.AFTER_GAP: "entry not observed: detected in the zone again after {t} without a detection",
    zone_rules.SCHEDULE_BEGAN: "entry not observed: already in the zone when its schedule began",
    zone_rules.LINE_IN: "seen entering: crossed the line inward",
    # beta.2 fix14: a box that only grew proves no entry; a new number where a presence stood decides nothing
    zone_rules.SHORT_BOX_OUTSIDE: ("entry not confirmed: measured outside the zone before only while its box showed "
                                   "less of the person, as with a part of the body hidden"),
    zone_rules.AT_LEFT_PLACE: ("entry not observed: first seen where a track measured leaving had stood, {t} after "
                               "that track's last detection (may be the same person, who then did not leave: the "
                               "record cannot tell)"),
}
BEGAN_COVERAGE = {zone_rules.COVERAGE_STARTUP: "after video started", zone_rules.COVERAGE_RECONNECT: "after the stream reconnected",
                  zone_rules.COVERAGE_RESUMED: "after video resumed"}
BEGAN_UNRECORDED = "entry not recorded (an earlier build's observation)"
COVERAGE_NOTE = (
    "No case here does not show that nobody was there: a person is recorded only while the video is fresh, the "
    "detector finds them and the point a zone tests (by default the bottom centre of their box) is inside it. "
    "A person during an interruption, one the detector missed, and one whose feet are below the picture's edge are not "
    "recorded.")


def _dwell_text(ms: object) -> str | None:
    """A measured time in the zone: ``3.1 s``, or minutes and seconds from two minutes on."""
    if not isinstance(ms, int) or isinstance(ms, bool):
        return None
    return f"{ms / 1000:.1f} s" if ms < 120_000 else f"{ms // 60_000} min {ms % 60_000 // 1000:02d} s"


def _departure_clause(cause: object, lapse: object = None) -> str:
    if cause in DEPARTURE_NOT_OBSERVED:
        said = DEPARTURE_NOT_OBSERVED[cause].format(lapse=LAPSE_TEXT.get(lapse, "the break is not stated"))
        return f"departure not observed: {said}"
    return f"departure unknown: {DEPARTURE_NOT_RECORDED.get(cause, 'not stated in the record')}"


def _entry_text(entry: Mapping[str, Any]) -> str:
    """What one entry's record says after its start time: the measured time in the zone and how it ended."""
    state, dwell = entry.get("state"), _dwell_text(entry.get("dwell_ms"))
    if state == zone_entries.LEFT:
        how = "then left across the line" if entry.get("line_out") else "then left"
        if entry.get("began") is not None and _earlier_policy(entry):
            how += f" ({_earlier_policy(entry)})"  # (a record without a statement of how it began says so in that column)
        return f"in zone {dwell}, {how}" if dwell else "left; its time in the zone is not readable"
    if state == zone_entries.PRESENT:
        unseen = entry.get("unseen_ms")
        if isinstance(unseen, int) and unseen > SEEN_IN_ZONE_MS:
            return (f"in zone {dwell} so far; not measured in it for the last {_dwell_text(unseen)}, at the last "
                    "report")
        return f"still in the zone at the last report, {dwell} so far"
    if state == zone_entries.SCHEDULE_ENDED:
        return (f"in zone {dwell} until its schedule ended; still in the zone then" if dwell
                else "still in the zone when its schedule ended")
    measured = f"in zone at least {dwell}" if dwell else "time in the zone not readable"
    if state == zone_entries.NO_END_YET:
        return f"{measured}; no departure recorded yet"
    return f"{measured}; {_departure_clause(entry.get('cause'), entry.get('lapse'))}"


def _earlier_policy(entry: Mapping[str, Any]) -> str | None:
    """For a presence whose record was not decided under a rule this build counts: which kind of record it is, in
    words (beta.2 fix14); None for a record of this build's rule."""
    if not entry.get("margin"):
        return EARLIER_RULE
    policy = entry.get("policy")
    if policy == zone_entries.CURRENT_RULE:
        return None
    if policy == zone_entries.OTHER_RULE:
        return OTHER_RULE.format(rule=entry.get("rule"))
    return ONE_MARGIN_RULE  # a margin and no rule (also a document of the build before, which had no "policy")


def _began_text(entry: Mapping[str, Any]) -> str:
    """How one presence began, as its record says (``rules.zones.begin_facts``)."""
    began = entry.get("began")
    if began not in BEGAN_TEXT:
        return BEGAN_UNRECORDED
    measured = _dwell_text(entry.get("began_ms")) or "an unrecorded time"
    text = BEGAN_TEXT[began].format(t=measured, lapse=LAPSE_TEXT.get(entry.get("began_lapse"), "the break is not stated"))
    beside = f"; {BESIDE_TEXT}" if entry.get("beside") else ""  # beta.2 fix14: two boxes on one place
    if began in zone_rules.ENTRIES_SEEN and _earlier_policy(entry):
        return f"entry recorded as seen ({_earlier_policy(entry)})"
    if began == zone_rules.LINE_IN:
        return text + beside
    if began == zone_rules.SEEN_ENTERING and entry.get("began_ms") is not None:
        text += f" (measured outside the zone for {measured} before)"
    if began == zone_rules.FIRST_SEEN_INSIDE and entry.get("coverage") in BEGAN_COVERAGE:
        text += f", {measured} {BEGAN_COVERAGE[entry['coverage']]}"
    return text + beside


def _visits_text(entries: Mapping[str, Any]) -> str:
    """The fewest separate visits a case's presences can be (``incidents.entries``), and how many presences that
    leaves undecided: never an exact count and never a maximum, which the record cannot support."""
    visits = entries.get("visits") or {}
    least, undecided = visits.get("at_least"), visits.get("undecided")
    if not isinstance(least, int):
        return "separate visits: not stated"
    said = f"at least {least} separate visit{'' if least == 1 else 's'}"
    if not isinstance(undecided, int) or isinstance(undecided, bool):
        if isinstance(visits.get("at_most"), int):  # a document of the build before: its most was its presences
            undecided = visits["at_most"] - least
        else:
            return f"{said} (the case holds more rows than are read)"
    if undecided > 0:
        return (f"{said}; {undecided} more presence{'' if undecided == 1 else 's'} may be further visits or "
                "continuations (the record cannot tell)")
    return said


def _entry_start(entry: Mapping[str, Any]) -> str:
    """The time an entry is listed under: its first detection in the zone, or when it qualified."""
    began = zone_entries.began_or_entered(entry)
    return f"from {_clock(began)}" if began else "start not recorded"


def _entries_count(entries: Mapping[str, Any]) -> str:
    count = entries.get("episodes") or 0
    return (f"{'at least ' if entries.get('at_least') else ''}{_e(count)} "
            f"{'presence' if count == 1 else 'presences'} recorded")


def _seen_text(entries: Mapping[str, Any]) -> str:
    """How many of a case's presences were seen entering and seen leaving; apart from them, how many began or ended
    with a confirmed crossing of the zone's threshold line, and how many an earlier build recorded (their entry and
    exit are shown as recorded, and are in neither count)."""
    said = f"seen entering: {entries.get('seen_entering') or 0}; seen leaving: {entries.get('seen_leaving') or 0}"
    crossed_in, crossed_out = entries.get("line_in") or 0, entries.get("line_out") or 0
    if crossed_in or crossed_out:
        said += f"; across the line: {crossed_in} inward, {crossed_out} outward"
    earlier = entries.get("earlier_rule") or 0
    if earlier:
        said += f"; {earlier} recorded by an earlier build"
    one_margin = entries.get("one_margin") or 0
    if one_margin:  # beta.2 fix14: a margin stated and no rule this build counts: shown as recorded, not counted here
        said += f"; {one_margin} recorded under one edge margin or another rule (not counted as seen)"
    return said


def _rule_text(entries: Mapping[str, Any]) -> str:
    """Which rule a case's presences were decided under (beta.2 fix14): this build's, with its margin and step
    multiple, for how many of them; the others are counted by ``_seen_text`` and worded in each presence's row."""
    presences = entries.get("presences")
    if not isinstance(presences, int) or isinstance(presences, bool) or "one_margin" not in entries:
        return "which rule decided these presences is not stated in this document"
    current = presences - (entries.get("earlier_rule") or 0) - (entries.get("one_margin") or 0)
    if current <= 0:
        return (f"none of these presences was decided under this build's rule ({RULE_SAID}): each is shown as "
                "recorded, and none counts as seen entering or seen leaving")
    if current == presences:
        return f"decided under {RULE_SAID}"
    return (f"{current} of {presences} decided under {RULE_SAID}; the others are shown as recorded and do not count "
            "as seen entering or seen leaving")


def _review_text(entries: Mapping[str, Any], zone_id: object) -> str:
    """The question a case asks (``entries['review']``): whether the person of an entry left the zone."""
    review = entries["review"]
    several = review.get("entries", 1) > 1
    last = review.get("last_in_zone_utc")
    return ((f"{_e(review['entries'])} presences have no observed departure from {_e(zone_id)}. The latest: "
             if several else f"Did this person leave {_e(zone_id)}? ")
            + _e(_departure_clause(review.get("cause"), review.get("lapse")).capitalize())
            + (f"; last measured in the zone {_clock(last)}." if last else "."))


def _entries_lines(entries: Mapping[str, Any] | None, zone_id: object) -> str:
    """A zone rule's case in the dashboard's list: the zone and its count of entries, the latest entries with their
    start, measured time and end, and the question it asks, if any. Empty for a case of another kind."""
    if not entries:
        return ""
    shown = entries.get("shown") or []
    earlier = (entries.get("episodes") or 0) - len(shown)
    unknown = entries.get("departure_unknown") or 0
    lines = [f"<span class=inc-meta><span>Zone <strong>{_e(zone_id)}</strong></span><span>{_entries_count(entries)}</span>"
             f"<span class=inc-visits>{_e(_visits_text(entries))}</span><span>{_e(_seen_text(entries))}</span>"
             + (f"<span>{_e(unknown)} without an observed departure</span>" if unknown else "")
             + (f"<span>the latest {len(shown)} listed; every presence is on the case's page</span>" if earlier > 0
                else "") + "</span>"]
    lines += [f"<span class=inc-meta><span>{_entry_start(entry)}</span><span>{_e(_entry_text(entry))}</span>"
              f"<span class=inc-began>{_e(_began_text(entry))}</span></span>" for entry in shown]
    if entries.get("review"):
        lines.append(f"<span class=inc-meta>{_badge('warn', 'Needs review', glyph='bell')}"
                     f"<strong>{_review_text(entries, zone_id)}</strong></span>")
    return "".join(lines)


def _entries_section(entries: Mapping[str, Any] | None, zone_id: object) -> str:
    """The same facts on a case's own page, under "What happened"."""
    if not entries:
        return ""
    shown = entries.get("shown_all") or entries.get("shown") or []  # every presence the page lists, oldest first
    earlier = (entries.get("episodes") or 0) - len(shown)
    review = (f"<div class='alertbox k-warn'>{icon('bell')}<div><strong>Needs review</strong>"
              f"<p>{_review_text(entries, zone_id)}</p></div></div>" if entries.get("review") else "")
    rows = [[_Markup(_entry_start(entry)), _began_text(entry), _dwell_text(entry.get("dwell_ms")), _entry_text(entry)]
            for entry in shown]
    interrupted = entries.get("coverage_interrupted") or 0
    return (f"<h3>Presences</h3><p class=reason>{_entries_count(entries)} in {_e(ZONE_RULE_NAMES.get(entries.get('rule')))} "
            f"{_e(zone_id)}: {_e(_visits_text(entries))}; {_e(_seen_text(entries))}; {_e(_rule_text(entries))}"
            + (f"; {_e(entries['departure_unknown'])} without an observed departure" if entries.get("departure_unknown")
               else "")
            + (f"; {_e(interrupted)} began or ended with an interruption of the video" if interrupted else "")
            + (f"; the latest {len(shown)} are listed here, every one is in the rows below" if earlier > 0 else "")
            + f".</p>{review}"
            + _table(["start (UTC)", "how it began", "measured in zone", "how it ended, as the record says"], rows,
                     "No presence is listed.")
            + f"<p class=note>{_e(ENTRIES_NOTE)}</p>")


def _health_lines(period: Mapping[str, Any] | None) -> str:
    """Beta.2 S11: a detector-health case in the dashboard's list, in sentences (``incidents.health.case_lines``).
    Empty for a case of another kind."""
    return "".join(f"<span class=inc-meta><span>{_e(line)}</span></span>"
                   for line in detector_health.case_lines(period))


def _health_section(period: Mapping[str, Any] | None) -> str:
    """The same facts on a case's own page, under "What happened", with the rule and its settings."""
    if not period:
        return ""
    lines = "".join(f"<p class=reason>{_e(line)}</p>" for line in detector_health.case_lines(period))
    about = (f"<p class=note>{_e(detector_health.about_text(period))}</p>"
             if period.get("state") != detector_health.UNREADABLE else "")
    return f"<h3>Detection</h3>{lines}{about}"


def _zone_totals(incidents: Mapping[str, Any]) -> str:
    """Above the list: distinct entries per zone and rule over the loaded cases, and how many cases ask for review."""
    zones = incidents.get("zones") or []
    if not zones:
        return ""
    parts = "".join(
        f"<span>{_e(zone['zone_id'])} ({_e(ZONE_RULE_NAMES.get(zone['rule']))}): "
        f"{'at least ' if zone['at_least'] else ''}{_e(zone['episodes'])} "
        f"{'presence' if zone['episodes'] == 1 else 'presences'} in {_e(zone['cases'])} "
        f"{'case' if zone['cases'] == 1 else 'cases'} ({_e(zone.get('seen_entering') or 0)} seen entering, "
        f"{_e(zone.get('seen_leaving') or 0)} seen leaving)</span>" for zone in zones)
    review = incidents.get("review") or 0
    call = (f"{_badge('warn', f'{review} need review' if review != 1 else '1 needs review', glyph='bell')}" if review
            else "<span>none needs review</span>")
    return (f"<p class=inc-meta><span>Zone presences in the loaded cases (presences, not visits or people):</span>"
            f"{parts}{call}</p>")


def _coverage_lines(coverage: Mapping[str, Any] | None, cases: int) -> str:
    """Beta.2 doorway batch: what the runtime's video covered since it started (``coverage.CoverageLog``), beside the
    cases or their absence. Empty when the runtime reports none (an earlier build's status, or no runtime)."""
    if not isinstance(coverage, Mapping):
        return ""
    watched, fresh = coverage.get("watched_ms"), coverage.get("fresh_ms")
    if not isinstance(watched, int) or not isinstance(fresh, int):
        return ""
    total, lost = coverage.get("gaps_total") or 0, coverage.get("gap_ms_total") or 0
    lasting = coverage.get("lasting")
    # what counts as an interruption (coverage.CoverageLog): the threshold it was measured with, when the runtime says
    stall = coverage.get("stall_after_ms")
    meant = (f" An interruption is any time longer than {_e(_dwell_text(stall))} without a processed frame, or with "
             "video that was not fresh, measured from the last fresh frame." if isinstance(stall, int) else "")
    if coverage.get("first_fresh_utc") is None:
        said = f"No fresh video yet since this run started at {_clock(coverage.get('since_utc'))}: nothing can be recorded."
    elif not total:
        said = (f"Video coverage in this run, as of the last report: fresh since {_clock(coverage.get('first_fresh_utc'))}, "
                f"with no interruption.{meant}")
    else:
        latest = lasting or (coverage.get("gaps") or [None])[-1]
        when = ""
        if isinstance(latest, Mapping):
            when = (f"; the latest from {_clock(latest.get('began_utc'))}"
                    + (" and still lasting" if lasting else f" to {_clock(latest.get('ended_utc'))}")
                    + f" ({_e(COVERAGE_WORST.get(latest.get('worst'), latest.get('worst')))})")
        said = (f"Video coverage in this run, as of the last report: fresh for {_e(_dwell_text(fresh))} of "
                f"{_e(_dwell_text(watched))} watched; {_e(total)} interruption{'' if total == 1 else 's'}, "
                f"{_e(_dwell_text(lost))} in all{when}. A person in view only during an interruption is not recorded."
                f"{meant}")
    kind = "k-warn" if lasting else ""
    return (f"<p class='note coverage {kind}' data-gaps={_e(total)}>{said} "
            + (_e(COVERAGE_NOTE) if not cases else "") + "</p>")


def _incident_item(i: Mapping[str, Any], theme: Look | str | None, *, run: str | None = None) -> str:
    """One incident in a dashboard list: a link to its page, with a preview button, or plain text for an ID that has
    no page. ``run``: the earlier run that recorded it (beta.2 phase 2), named in its line. A zone rule's case also
    states its entries (``_entries_lines``), a detector-health case its period (``_health_lines``)."""
    incident_id = i["incident_id"]
    # beta.2 S11: a health case's observed times are its opening (its end does not move them), and its sentences give
    # the period's own times, so its line says when the incident opened instead of a second "first"
    times = (f"<span>incident opened {_clock(i['first_observed_utc'])}</span>" if i.get("health") else
             f"<span>first {_clock(i['first_observed_utc'])}</span>"
             f"<span>latest {_clock(i['last_observed_utc'])}</span>")
    meta = (f"<span class=inc-meta>{times}"
            + (f"<span>{_e(i['annotations'])} scene annotation(s)</span>" if i.get("annotations") else "")
            + (f"<span>run <span class=mono>{_e(run)}</span></span>" if run is not None else "")
            + "</span>")
    body = (f"<span class=inc-meta>{_severity(i['severity'])}{_status(i['status'])}</span>"
            f"<span class=inc-title>{_e(i['title'])}</span>{_entries_lines(i.get('entries'), i.get('zone_id'))}"
            f"{_health_lines(i.get('health'))}"
            f"<span class=inc-meta><span class=mono>{_e(incident_id)}</span></span>{meta}")
    fields = f'data-status="{_e(i["status"])}" data-severity="{_e(i["severity"])}"'  # D96: the filters' fields
    if isinstance(incident_id, str) and INCIDENT_ID.fullmatch(incident_id):
        href = _href(f"/incidents/{incident_id}", theme)
        return (f'<li data-key="i-{_e(incident_id)}" {fields}><a class=inc href="{_e(href)}">{body}</a>'
                f'<button type=button class=peek data-select="{_e(incident_id)}" aria-pressed=false>'
                f'{icon("info")}<span>Preview</span></button></li>')
    return f"<li {fields}><div class=inc>{body}</div></li>"  # an ID with no page is plain text


def _earlier_runs(earlier: Mapping[str, Any], theme: Look | str | None) -> str:
    """Beta.2 phase 2: the earlier runs' latest incidents, under their own heading, apart from this run's."""
    recent = earlier.get("recent") or []
    older, read = earlier.get("older_runs") or 0, earlier.get("runs") or 0
    if recent:
        listing = "<ol class=inc-list>" + "".join(_incident_item(i, theme, run=i["run"]) for i in recent) + "</ol>"
    elif read:  # only what was read: not the runs below that could not be read, nor older ones
        listing = (f"<p class=empty>{icon('check')}The {_e(read)} earlier run{'' if read == 1 else 's'} read here "
                   "recorded no incident.</p>")
    elif earlier.get("unreadable"):
        listing = f"<p class=empty>{icon('warn')}The earlier runs' records could not be read (below).</p>"
    else:
        listing = f"<p class=empty>{icon('check')}No earlier run's records were found.</p>"
    unread = "".join(f"<p class=note>Not read: the records of {_e(u['run'])} ({_e(u['problem'])}).</p>"
                     for u in earlier.get("unreadable") or [])
    if older:
        unread += (f"<p class=note>{_e(older)} older run(s) with records are not read for this list; a case of theirs "
                   "still opens from its address.</p>")
    return (f'<section class=earlier aria-label="Earlier runs"><h3>Earlier runs</h3><p class=note>{_e(EARLIER_NOTE)}'
            f"</p>{listing}{unread}</section>")


def status_regions(status: Mapping[str, Any], *, theme: Look | str | None = None) -> dict[str, str]:
    """The main page's updatable regions, by name: the full page embeds them, and ``/status.json?page=1`` carries them
    for in-place updates (D73). One renderer for both, so the two can never disagree."""
    runtime = status["runtime"]
    components = status["components"]
    live = status.get("live") or {}
    rates = status.get("rates") or {}
    frames = status.get("frames") or {}
    degraded = status["degraded"]
    generated = status.get("generated_utc")
    running = runtime.get("state") == "running"
    stale = f"<strong>NOT CURRENT: this page has not refreshed for {PAGE_CURRENT_S} s</strong>"
    fresh = (  # the page's own freshness, apart from what the runtime last reported (D71). On a phone (session 114,
        # part 4) each state is a short line with its time (both layers share one place, so the longer sets its
        # height), and how the page stays current, in either state, is behind a disclosure outside the switch that
        # claims nothing
        f"<div class=fs>"
        f"<div class='cur now'>{icon('clock')}<p class=wide-only>This page is current: updated less than "
        f"{PAGE_CURRENT_S} s ago, generated at {_clock(generated)}; it updates every {REFRESH_S} s without reloading. "
        f"If updates stop, this bar turns NOT CURRENT within {PAGE_CURRENT_S} s and the report below is marked as last "
        f"reported.</p><p class=narrow-only><strong>This page is current</strong> · generated {_clock(generated)}</p>"
        f"</div><div class='old gone'>{icon('clock')}<p class=wide-only>{stale}. Everything below is what the runtime "
        f"had last reported when this page was generated at {_clock(generated)}, and may have changed since. Only a "
        "valid, newer update makes it current again; it is retried automatically (without JavaScript, reload).</p>"
        f"<p class=narrow-only>{stale} · last report {_clock(generated)}</p></div></div>"
        + _details("How this page stays current", f"<p>It is shown as current only within {PAGE_CURRENT_S} s of its "
                   f"last update. It updates every {REFRESH_S} s without reloading; if updates stop, this bar turns NOT "
                   f"CURRENT within {PAGE_CURRENT_S} s and the report below is marked as last reported.</p><p>When it "
                   "is not current, everything below is what the runtime had last reported when this page was "
                   "generated, and may have changed since. Only a valid, newer update makes it current again; it is "
                   "retried automatically (without JavaScript, reload).</p>", key="freshness", cls="narrow-only")
    )
    pills = (f"<span class=updated>Last update {_clock(runtime.get('updated_utc'))}</span>{_monitoring(runtime, degraded)}"
             f"{_claim(_badge('ok', 'Page current'), _badge('stale', 'NOT CURRENT'))}")
    if degraded:
        summary = _badge("warn", "Degraded", big=True)
        problems = ("<div class='alertbox k-warn'>" + icon("warn") + "<div><strong>Degraded</strong><ul>"
                    + "".join(f"<li>{_e(reason)}</li>" for reason in degraded) + "</ul></div></div>")
    else:
        summary = _claim(_badge("ok", "All components working", big=True),
                         _badge("off", "Last reported: all components working. Whether they still are is not known: "
                                "this page is not current.", glyph="clock", big=True))
        problems = ""
    notifications = components.get("notifications") or {}
    parts: list[tuple[str, Mapping[str, Any]]] = [
        (name, components.get(name) or {}) for name in ("capture", "detector", "scene", "face", "incidents")]
    parts += [(f"notifier: {channel}", item) for channel, item in (notifications.get("channels") or {}).items()]
    parts.append(("delivery worker", notifications.get("worker") or {}))
    parts += [(label, components[name]) for name, label in (("preview", "live view"), ("snapshots", "incident snapshots"))
              if components.get(name) is not None]  # listed only when enabled
    database = status.get("database") or {}
    parts.append(("incident database (read)", database))
    component_rows = "".join(
        f"<li data-key=\"c-{_e(name)}\"><span class=name>{_e(name)}</span>"
        f"{_state(item.get('state'), item.get('problem'), running=running)}"
        + (f"<span class=why>{_e(item.get('problem'))}</span>" if item.get("problem") else "") + "</li>"
        for name, item in parts)
    # beta.2 S11: the detector's failures in this run, as of the runtime's last report (none until a frame failed);
    # its open period is called recorded only if a case read here is the one the running rule follows
    followed = any((case.get("health") or {}).get("state") in (detector_health.FAILING, detector_health.RECOVERING)
                   for case in (status.get("incidents") or {}).get("recent") or ())
    detection = "".join(f"<p class=note>{_e(line)}</p>" for line in detector_health.detector_lines(
        (components.get("detector") or {}).get("health"), recorded=followed))
    capture = components.get("capture") or {}
    report = live.get("scene_report") or {}
    scene_rows = [("scene", live.get("scene")), ("reason", live.get("scene_reason"))]
    if report:
        scene_rows += [(key.replace("_", " "), report.get(key))
                       for key in ("persons_visible", "fire_or_smoke", "threat", "uncertainty", "summary")]
    incidents = status.get("incidents") or {}
    recording = components.get("incidents") or {}
    durability = recording.get("durability") or PENDING_DURABILITY_FALLBACK
    delivery = status.get("delivery") or {}
    totals = delivery.get("totals") or {}
    recent = incidents.get("recent") or []
    if recent:
        incident_list = f"<ol class=inc-list>{''.join(_incident_item(i, theme) for i in recent)}</ol>"
    elif database.get("state") == "unavailable":  # R6: not read is not empty
        incident_list = (f"<p class=empty>{icon('warn')}The incident records could not be read "
                         f"({_e(database.get('problem'))}): whether any are recorded is not known here.</p>")
    else:
        incident_list = f"<p class=empty>{icon('check')}No incidents recorded.</p>"
    # R6: whether records can be written, from the runtime's own status (it never depends on reading the database)
    # beta.2 S9: the durable queue of waiting observations, and what this start recorded of earlier runs' queues,
    # likewise from the runtime's own status alone (a run without a queue says nothing of it)
    queue = recording.get("queue") if isinstance(recording.get("queue"), Mapping) else None
    recording_notes = "".join(
        f"<div class='alertbox k-warn'>{icon('warn')}<div><p>{_e(text)}</p></div></div>" if level == "warn"
        else f"<p class=note>{_e(text)}</p>" for level, text in (
            *write_health.page_notes(recording),
            *observation_queue.page_notes(queue, recording.get("pending_limit")),
            *queue_recovery.page_notes((queue or {}).get("earlier_runs"))))
    waiting_where = "" if queue is None else (
        f" ({_e(queue.get('waiting_durable'))} committed to the queue file, "
        f"{_e(queue.get('waiting_memory_only'))} in memory only)")
    earlier = status.get("earlier_runs")  # beta.2 phase 2: only with --earlier-runs, and only in the page's documents
    delivery_rows = [
        [_incident_link(d["incident_id"], theme), d["channel"], d["message_kind"],
         d["state"] + (" (in flight)" if d["in_flight"] else ""), d["attempts"],
         "may have been delivered" if d["ambiguous"] else "", d["next_attempt_utc"], d["last_error"]]
        for d in delivery.get("recent") or []
    ]
    totals_html = "".join(
        _badge(kind, f"{label} {totals.get(key) if totals.get(key) is not None else '–'}", glyph=glyph)
        for key, label, kind, glyph in (
            ("queued", "Queued (never attempted)", "off", "clock"),
            ("attempted", "attempted, not confirmed", "warn", "send"),
            ("delivered", "delivered (provider confirmed)", "done", "check"),
            ("failed", "failed (needs operator)", "crit", "crit"),
            *([(WITHDRAWN, "withdrawn (kept on this device)", "off", "off")] if totals.get(WITHDRAWN) else []),
            ("ambiguous", "ambiguous", "warn", "warn")))
    technical = _details("Capture, processing and live state", f"""<div class=wrap><table class=kv>{_rows([
        ("capture state", capture.get("state")), ("stream epoch", capture.get("stream_epoch")),
        ("connects", capture.get("connects")), ("reconnects", capture.get("reconnects")),
        ("open failures", capture.get("open_failures")), ("stream ends", capture.get("stream_ends")),
        ("retry in (s)", capture.get("retry_delay_s")), ("last problem", capture.get("problem")),
        ("captured fps", rates.get("captured_fps")), ("processed fps", rates.get("processed_fps")),
        ("detector failures /s", rates.get("failed_per_s")), ("window (s)", rates.get("window_s")),
        ("frames captured", frames.get("captured")), ("processed", frames.get("processed")),
        ("failed", frames.get("failed")), ("replaced (skipped by a slow loop)", frames.get("replaced")),
        ("not live (epoch ended)", frames.get("not_live")),
        ("video", live.get("video")), ("last frame age (ms)", live.get("last_frame_age_ms")),
        ("detector", live.get("detector")), ("occupancy", live.get("occupancy")),
        ("why", live.get("occupancy_reason")), ("people (confirmed)",
        None if not live else f"{live.get('people')} ({live.get('confirmed_people')})"),
        ("face recognition", live.get("face_recognition")),
        ("identities (counts only; " + FACE_EXPERIMENTAL + ")" if _face_experimental(components)
         else "identities (counts only)", _identity_counts(live)),
        ("scene analysis", live.get("scene_analysis")), *scene_rows])}</table></div>""", key="technical")
    view = status.get("preview")
    # beta.2 fix13: the memory guard's supervised-trial swap rule and its warning, only for a run launched under it
    # Beta.2 fix15: a notice that is being renewed carries its number and state, which the page's script sends back
    # once it has shown them in a visible tab (GUARD_SEEN_PATH): the guard's evidence that somebody has this page open
    notice_view = status.get("guard_notice")
    shown = ""
    if (isinstance(notice_view, Mapping) and notice_view.get("current") is True
            and notice_view.get("state") in (guard_notices.WATCHING, guard_notices.WARNED)
            and isinstance(notice_view.get("renewed"), Mapping)):
        shown = (f" data-notice-seq='{int(notice_view['renewed']['seq'])}'"
                 f" data-notice-state='{_e(str(notice_view['state']))}'")
    guard_said = "".join(
        f"<div class='alertbox k-warn guard-notice'{shown}>{icon('warn')}<div><p>{_e(text)}</p></div></div>"
        if level == "warn" else f"<p class='note guard-notice'{shown}>{_e(text)}</p>"
        for level, text in guard_notices.page_notes(notice_view))
    return {
        "pills": pills,
        "fresh": fresh,
        "live-head": _live_head(view),
        "live-facts": _live_facts(view),
        "caps": _capabilities(live, components, running),
        "zones": _zones(status.get("zones"), live, view),  # beta.2 S3
        "zones-next": _zones_next(status.get("zones")),
        "incidents-meta": (f"<span class=muted data-loaded={len(recent)}>{_e(incidents.get('unresolved'))} unresolved "
                           f"in {'the' if earlier is None else 'this run' + chr(39) + 's'} database; the latest "
                           f"{len(recent)} of at most {MAX_INCIDENTS} are loaded here</span>"),
        "incidents": (f"{recording_notes}{_zone_totals(incidents)}{incident_list}"
                      f"{_coverage_lines(status.get('coverage'), len(recent))}<p class=note>Waiting to be recorded: "
                      f"{_e(recording.get('pending_signals'))}{waiting_where}. "
                      f"Limitation: {_e(durability)}.</p>" + ("" if earlier is None else _earlier_runs(earlier, theme))),
        "faces": _faces(status),
        "health": (f"<div class=phead><h2>{icon('shield')}System health</h2>{summary}</div>{problems}{guard_said}"
                   f"<ul class=comp>{component_rows}</ul>{detection}<p class=note>Last report from the runtime: "
                   f"{_e(runtime.get('state'))}, updated {_clock(runtime.get('updated_utc'))} "
                   f"({_e(runtime.get('status_age_s'))} s before this page was generated). Read-only, loopback only.</p>"
                   f"{technical}"),
        "delivery": (f"<div class=phead><h2>{icon('send')}Alert delivery</h2></div><div class=totals>{totals_html}</div>"
                     "<p class=note>Delivery is at least once: an ambiguous attempt may have reached the chat, and a "
                     "repeat carries the same incident ID.</p>"
                     + _details("Alert rows", _table(["incident", "channel", "message", "state", "attempts", "ambiguous",
                                                      "next attempt (UTC)", "last error"], delivery_rows, "No alerts."),
                                key="alerts")),
        "chat-state": _chat_state(status.get("chat"), live.get("video"), _chat_experimental(components),
                                  _chat_decided(components)),
        "chat-about": _chat_about(status.get("chat"), _chat_decided(components), _chat_experimental(components)),
        "features": _features(status),
        "hidden": _hidden_panels(status),
        "settings-status": pills,  # part 28: the same line inside the Settings dialog, so it stays in view there
        "foot": (f"Loopback only (D45); read only, except advisory chat (D74) and, with --feature-controls, the "
                 f"operator's feature controls (D99). Generated at {_clock(generated)}."),
    }


def page_document(status: Mapping[str, Any], marker: Mapping[str, Any], *,
                  theme: Look | str | None = None) -> dict[str, Any]:
    """``/status.json?page=1``: the status, plus what the page needs to update itself in place (D73)."""
    return {**status, "page": {**marker, "regions": status_regions(status, theme=theme),
                               "frame_empty": _frame_empty(status.get("preview"))}}


# Navigation (D96, after D82's section links): the dashboard's sections in page order, as plain links that work without
# script. With script the section in view is marked as current, the sidebar collapses to a rail on wide screens and
# becomes a drawer on narrow ones. Every destination is a real section of the page.
NAV_GROUPS = (
    ("Monitor", (("live", "Live view", "video"), ("faces", "Recognition", "scan"), ("incidents", "Incidents", "bell"),
                 ("chat", "Ask", "chat"))),
    ("System", (("features", "Features", "toggle"), ("health", "Health", "shield"), ("delivery", "Alerts", "send"))),
    ("Preferences", (("settings", "Appearance", "sliders"),)),
)
SECTIONS = tuple((target, label) for _, items in NAV_GROUPS for target, label, _ in items)
STATUS_FILTERS = (("open", "Open"), ("acknowledged", "Acknowledged"), ("resolved", "Resolved"),
                  ("candidate", "Candidate"), ("dismissed", "Dismissed"))
SEVERITY_FILTERS = (("critical", "Critical"), ("warning", "Warning"), ("info", "Info"))


def _sidebar(camera: object, look: Look, *, base: str = "", current: str | None = None) -> str:
    """The sidebar: brand, sections and the camera. ``base`` is "" on the dashboard (links to its own sections) or the
    dashboard's address from another page; ``current`` marks that page's section."""
    groups = []
    for group, items in NAV_GROUPS:
        links = "".join(
            f'<li><a href="{_e(base)}#{target}" data-nav={target}'
            + (' aria-current="page"' if target == current else "")
            + f">{icon(glyph)}<span class=label>{label}</span><span class=tip aria-hidden=true>{label}</span></a></li>"
            for target, label, glyph in items)
        groups.append(f"<p class=group>{group}</p><ul>{links}</ul>")
    return (f'<aside class=sidebar id=sidebar aria-label="Dashboard navigation"><div class=side-head>'
            f'<a class=brand href="{_e(_href("/dashboard", look))}"><span class=brand-tile>{icon("logo")}</span>'
            f"<span class=wordmark>Sentinel</span></a>"
            f'<button type=button class="icon-btn rail-toggle js-only" id=rail-toggle aria-controls=sidebar '
            f'aria-expanded=true><span class=vh>Collapse the sidebar</span>{icon("sidebar")}</button>'
            f'<button type=button class="icon-btn drawer-close js-only" id=drawer-close><span class=vh>Close the menu'
            f'</span>{icon("close")}</button></div><nav class=nav aria-label="Dashboard sections">{"".join(groups)}</nav>'
            f'<div class=side-foot><div class=cam-chip>{icon("video")}<span class=cam-text><span>Camera</span>'
            f"<strong class=mono>{_e(camera)}</strong></span></div></div></aside>"
            "<div class=scrim id=scrim hidden></div>")


SETTINGS_SECTIONS = (("settings", "Appearance", "sliders"), ("features", "Features", "toggle"))


def _settings_dialog(state: str) -> str:
    """Part 28: the Settings window. With script, Appearance and Features (the page's own two sections, the same
    elements: one set of controls) are shown inside this dialog, one at a time, chosen on its left; the sidebar's
    Appearance and Features open it. Without script the dialog never opens and both sections stay on the page, reached
    by the sidebar's links. It carries the page's own state line, so NOT CURRENT and a degraded runtime stay in view
    while it is open. Opening or closing it changes nothing: appearance stays this browser's, and a feature changes
    only through its switch, with the operator's key (D99)."""
    tabs = "".join(f'<li><a href="#{target}" data-sd={target}>{icon(glyph)}<span class=label>{label}</span></a></li>'
                   for target, label, glyph in SETTINGS_SECTIONS)
    return (f'<dialog id=settings-dialog class="sdialog js-only" aria-labelledby=sd-title><div class=sd-frame>'
            f'<div class=sd-head><h2 id=sd-title>{icon("sliders")}Settings</h2>'
            f'<div class="pills sd-status" data-region=settings-status>{state}</div>'
            f'<button type=button class=icon-btn id=sd-close><span class=vh>Close settings</span>{icon("close")}'
            f'</button></div><div class=sd-body><nav class="nav sd-nav" aria-label="Settings sections"><ul>{tabs}</ul>'
            f'</nav><div class=sd-panel id=sd-panel tabindex=-1></div></div></div></dialog>')


def _menu_button() -> str:
    return (f'<button type=button class="icon-btn menu js-only" id=menu aria-controls=sidebar aria-expanded=false>'
            f'<span class=vh>Open the menu</span>{icon("menu")}</button>')


def _options(choices: tuple[tuple[str, str], ...], everything: str) -> str:
    return f'<option value="">{everything}</option>' + "".join(f"<option value={v}>{label}</option>" for v, label in choices)


def render_html(status: Mapping[str, Any], *, theme: Look | str | None = None,
                marker: Mapping[str, Any] | None = None, chat_token: str = "", path: str = "/") -> str:
    """The dashboard (served at "/" and "/dashboard"): the live picture first, recognition beside it, incidents below."""
    look = _look(theme)
    regions = status_regions(status, theme=look)
    camera = status["runtime"].get("camera_id")
    view = status.get("preview")
    path = path if path in PAGE_PATHS else "/"
    return _document(f"Sentinel · {camera}", f"""<a class=skip href="#live">Skip to the live view</a>
<div class=app>
{_sidebar(camera, look)}
<div class=shell>
<header class=topbar>
{_menu_button()}
<div class=heading><h1>Dashboard</h1><p class=sub>Camera <strong class=mono>{_e(camera)}</strong> · loopback only · {"feature controls with the operator's key" if (status.get("controls") or {}).get("enabled") else "read only"}</p></div>
<div class=pills data-region=pills>{regions["pills"]}</div>
</header>
<div class=freshbar data-region=fresh>{regions["fresh"]}</div>
<div class="hidden-panels js-only" data-region=hidden>{regions["hidden"]}</div>
<p class=sync id=sync role=status></p>
{NOSCRIPT}
<main class=board id=board>
<section id=live class="panel live" aria-labelledby=h-live>
<div class=phead><h2 id=h-live>{icon("video")}Live view</h2><div class=tools><div class="segs view-size js-only" role=group aria-label="Picture size in this browser"><button type=button class=seg data-view=fit aria-pressed=true>{icon("fit")}Fit</button><button type=button class=seg data-view=actual aria-pressed=false>{icon("actual")}Actual size</button></div>{f'<button type=button class="ghost js-only" id=zones-toggle aria-pressed=false aria-controls=zone-readout>{icon("scan")}<span>Zones</span></button>' if status.get("zones") is not None and (view or {}).get("enabled") else ""}{f'<button type=button class="ghost js-only" id=zones-edit aria-expanded=false aria-controls=zone-editor>{icon("sliders")}<span>Edit zones</span></button>' if (status.get("zones") or {}).get("next") and (view or {}).get("enabled") else ""}<button type=button class="ghost js-only" id=focus-toggle aria-pressed=false>{icon("expand")}<span>Focus</span></button></div></div>
<div id=player-state class=player-state role=status></div>
<div class="report live-report" data-region=live-head>{regions["live-head"]}</div>
<div id=frame data-live={"on" if (view or {}).get("enabled") else "off"} data-token="{_e(chat_token)}" data-stale-after-ms="{_e(((view or {}).get("bounds") or {}).get("stale_after_ms") or 2000)}">{_live_frame(view)}</div>
<details class="tech js-only" id=d-delivery><summary>{icon("chevron", "ic chev")}Picture delivery in this browser</summary><div class=body><dl id=player-facts class="facts player-facts" hidden></dl><p class=note>Measured here, from the pictures this page has shown; never sent anywhere.</p></div></details>
<p id=zone-readout class="zone-readout js-only" hidden></p>
{_zone_editor() if (status.get("zones") or {}).get("next") and (view or {}).get("enabled") else ""}
<div class="report live-report" data-region=live-facts>{regions["live-facts"]}</div>
<div class=report data-region=caps>{regions["caps"]}</div>
<div class="report zones" data-region=zones>{regions["zones"]}</div>
<div class="report zones" data-region=zones-next>{regions["zones-next"]}</div>
</section>
<section id=faces class="panel faces" aria-labelledby=h-faces>
<div class=phead><h2 id=h-faces>{icon("scan")}Recognition</h2></div>
<div class=report data-region=faces>{regions["faces"]}</div>
</section>
<section id=incidents class="panel incidents" aria-labelledby=h-incidents>
<div class=phead><h2 id=h-incidents>{icon("bell")}Incidents</h2><div data-region=incidents-meta>{regions["incidents-meta"]}</div></div>
<div class="filters js-only" id=inc-filters role=group aria-label="Filter the loaded incidents">
<label>Status<span class=pick><select id=f-status>{_options(STATUS_FILTERS, "Any status")}</select></span></label>
<label>Severity<span class=pick><select id=f-severity>{_options(SEVERITY_FILTERS, "Any severity")}</select></span></label>
<p class=count id=f-count aria-live=polite></p>
</div>
<p class=empty id=f-empty hidden>{icon("filter")}<span>No loaded incident matches these filters. Only the latest incidents are loaded on this page; older ones are not searched.</span></p>
<section id=inc-preview class=preview aria-label="Selected incident" aria-live=polite hidden></section>
<div class=report data-region=incidents>{regions["incidents"]}</div>
</section>
<section id=chat class="panel chat" aria-labelledby=h-chat><div class=report>
<div class=phead><h2 id=h-chat>{icon("chat")}Ask about the live picture</h2><div class="about js-only" id=chat-about><button type=button class="icon-btn info-btn" id=chat-info aria-expanded=false aria-controls=chat-about-card aria-label="{_e(CHAT_ABOUT_NAME)}">{icon("info")}</button><div class=about-card id=chat-about-card>
<div class=about-text data-region=chat-about>{regions["chat-about"]}</div>
<p class=note>{_e(ADVISORY)}</p>
<p class=note>{_e(RECORDED_HINT)}</p>
<p class=note>{_e(CAPABILITY_HINT)}</p>
</div></div></div>
<div data-region=chat-state>{regions["chat-state"]}</div>
<ol id=chat-log class=chat-log tabindex=0 aria-label="Conversation history" aria-live=polite></ol>
<form id=chat-form class=chat-form autocomplete=off data-token="{_e(chat_token)}" data-auto-min={AUTO_REFRESH_MIN_S} data-auto-default={AUTO_REFRESH_DEFAULT_S} data-auto-max={AUTO_REFRESH_MAX_S} data-scan-deadline={round(SCAN_DEADLINE_S)}>
<label for=chat-q>Your question <span class=muted>(at most {CHAT_MAX_QUESTION} characters)</span></label>
<div class=field><textarea id=chat-q name=question maxlength={CHAT_MAX_QUESTION} rows=2 placeholder="For example: is the door open?"></textarea></div>
<div class=row><button type=submit class=button id=chat-ask disabled>{icon("send")}Ask</button><span id=chat-note class=muted role=status></span></div>
</form>
<div class="row zoom-tools js-only" id=zoom-tools><button type=button class=ghost id=zoom-open disabled>{icon("expand")}Zoom into a region</button><button type=button class=ghost id=scan-open disabled>{icon("scan")}Scan visible room</button><span id=zoom-note class=muted role=status></span></div>
<div id=zoom-panel class=zoom-panel hidden>
<p class=note id=zoom-facts></p>
<div class=zoom-surface id=zoom-surface tabindex=0 role=group aria-label="The held picture. Drag to select a region, or use the arrow keys and the numbers below."><canvas id=zoom-canvas></canvas><div class=zoom-box id=zoom-box hidden></div></div>
<div class=row id=zoom-people></div>
<fieldset class=zoom-numbers><legend>Region, in percent of the picture</legend>{"".join(f'<label>{label}<span class=field><input type=number id=zoom-{name} min=0 max=100 step=1 inputmode=numeric></span></label>' for name, label in (("x1", "Left"), ("y1", "Top"), ("x2", "Right"), ("y2", "Bottom")))}</fieldset>
<div class=row><button type=button class=button id=zoom-ask disabled>{icon("send")}Ask about this region</button><button type=button class=ghost id=zoom-cancel>Cancel</button><span id=zoom-size class=muted role=status></span></div>
<p class=note>{_e(ZOOM_NOTE)}</p>
</div>
<noscript><p class=note>Chat needs JavaScript.</p></noscript>
</div></section>
<section id=features class="panel features" aria-labelledby=h-features>
<div class=phead><h2 id=h-features>{icon("toggle")}Features</h2></div>
<p class=note>{_e(FEATURES_NOTE)}</p>
<form id=controls-unlock class="unlock js-only" autocomplete=off data-token="{_e(chat_token)}" hidden>
<label for=control-key>Control key <span class=muted>(this run's, in its data directory's <code>{CONTROL_KEY_NAME}</code> file on the device, readable only by its owner; never shown here)</span></label>
<div class=row><span class=field><input id=control-key name=key type=password inputmode=text autocomplete=off autocapitalize=characters spellcheck=false maxlength=40 required></span><button type=submit class=button>{icon("shield")}Unlock</button></div>
</form>
<div class="row unlocked js-only" id=controls-unlocked hidden><span class=muted>Unlocked in this tab only; the key is kept in this tab's memory and forgotten on reload.</span><button type=button class=ghost id=controls-lock>Lock</button></div>
<p class=note id=controls-note role=status aria-live=polite></p>
<div class=report data-region=features>{regions["features"]}</div>
</section>
<section id=health class="panel health" aria-label="System health"><div class=report data-region=health>{regions["health"]}</div></section>
<section id=delivery class="panel delivery" aria-label="Alert delivery"><div class=report data-region=delivery>{regions["delivery"]}</div></section>
<section id=settings class="panel settings" aria-labelledby=h-settings>
<div class=phead><h2 id=h-settings>{icon("sliders")}Appearance</h2></div>
{_appearance(path, look)}
</section>
</main>
{_settings_dialog(regions["settings-status"])}
<footer class=foot data-region=foot>{regions["foot"]}</footer>
</div>
</div>""", theme=look, page="status", source=_source("/status.json", look), refresh_s=REFRESH_S, marker=marker)


APPLICABILITY_NOTE = (
    "Applicability is how the core routed each result when it arrived. Only 'current' could have changed the live "
    "scene; any other value (expired, superseded_epoch, no_live_stream, ...) is history for this incident only and "
    "never changed its status, severity or alerts."
)


def _report_text(details: Mapping[str, Any] | None) -> str | None:
    details = details or {}
    report = details.get("report")
    if details.get("report_problem"):
        return f"not shown ({details['report_problem']})"
    if not report:
        return None
    return (f"threat {report['threat']} · fire or smoke {'yes' if report['fire_or_smoke'] else 'no'} · "
            f"persons {report['persons_visible']} · uncertainty {report['uncertainty']} · {report['summary']}")


def _acknowledgment_text(acknowledgment: Mapping[str, Any]) -> str:
    if acknowledgment["state"] != "acknowledged":
        return f"not acknowledged; {acknowledgment['how']}"
    return f"acknowledged {acknowledgment['at_utc']} by {acknowledgment['by']}: {acknowledgment['note']}"


def _frames(source: Mapping[str, Any] | None) -> str | None:
    if not source:
        return None
    return f"{source['first_frame_seq']}–{source['last_frame_seq']}"


def _snapshot_html(snapshot: Mapping[str, Any] | None) -> str:
    """The snapshot section: the verified picture with a download link, or why there is none."""
    snapshot = snapshot or {"state": "none", "text": SNAPSHOT_NONE}
    state = snapshot["state"]
    if state == "saved" and snapshot.get("file") == "verified":
        frame = snapshot["frame"]
        body = (f'<figure class=frame><img src="{_e(snapshot["view_url"])}" width="{_e(snapshot["width"])}" '
                f'height="{_e(snapshot["height"])}" alt="Snapshot: stream epoch {_e(frame["stream_epoch"])}, frame '
                f'{_e(frame["frame_seq"])}"></figure><div class=row><a class=button href="{_e(snapshot["download_url"])}" '
                f'download>{icon("download")}Download this snapshot</a><span class=muted>JPEG, {_e(snapshot["bytes"])} '
                f'bytes, {_e(snapshot["width"])}×{_e(snapshot["height"])}</span></div>')
    elif state == "saved":
        body = (f"<div class='alertbox k-crit'>{icon('crit')}<p>Saved, but its file is missing or does not match its "
                "record (size or SHA-256), so it is not shown.</p></div>")
    elif state == "none":  # on a phone, a short line; why, and how snapshots are saved, behind a disclosure
        why = f"{snapshot['text']}."
        body = (_empty_frame("off", "No snapshot", why, short="None was saved for this incident.")
                + _details("Why there is no snapshot", f"<p>{_e(why)}</p>", key="snapshot-why", cls="narrow-only"))
    else:
        glyph = "off" if state == "pruned" else "warn"
        body = _empty_frame(glyph, {"missing": "Snapshot missing", "pruned": "Snapshot deleted"}.get(state, "No snapshot"),
                            f"{snapshot['text']}.")
    facts = ""
    if "frame" in snapshot:
        facts = ("<dl class=facts>"
                 f"<div><dt>Frame</dt><dd>stream epoch {_e(snapshot['frame']['stream_epoch'])}, frame "
                 f"{_e(snapshot['frame']['frame_seq'])}</dd></div>"
                 f"<div><dt>Ingest time</dt><dd>{_clock(snapshot['ingest_utc'], date=True) if snapshot['ingest_utc'] else _e('not known: the frame’s record was no longer held')}</dd></div>"
                 "</dl>")
        rows: list[tuple[str, object]] = [
            ("frame", f"stream epoch {snapshot['frame']['stream_epoch']}, frame {snapshot['frame']['frame_seq']}"),
            ("observation", snapshot["observation_id"]),
            ("time (UTC)", snapshot["ingest_utc"] or "not known: the frame's record was no longer held"),
            ("what the time means", snapshot["time_label"]),
            ("recorded (UTC)", snapshot["recorded_utc"]),
        ]
        if snapshot["sha256"]:
            rows += [("size", f"{snapshot['width']}×{snapshot['height']}, {snapshot['bytes']} bytes"),
                     ("SHA-256", _Markup(f"<span class=mono>{_e(snapshot['sha256'])}</span>"))]
        facts += _details("Snapshot provenance", f"<div class=wrap><table class=kv>{_rows(rows)}</table></div>",
                          key="snapshot")
    return body + facts + _narrow(SNAPSHOT_NOTE, cls="note", summary="About snapshots: what is kept, and for how long",
                                  key="snapshot-note")


def _ack_tag(status: object, acknowledgment: Mapping[str, Any]) -> str:
    """The acknowledgment beside the status, unless the status already says it."""
    if acknowledgment["state"] == "acknowledged":
        return "" if status == "acknowledged" else _badge("done", "Acknowledged")
    return _badge("off", "Not acknowledged", glyph="bell")


def incident_regions(detail: Mapping[str, Any], *, theme: Look | str | None = None) -> dict[str, str]:
    """One incident page's updatable regions (D73), from ``read_incident``'s document (state available)."""
    incident = detail["incident"]
    linked = detail["linked"]
    evidence, transitions = detail["evidence"], detail["transitions"]
    annotations, deliveries = detail["annotations"], detail["deliveries"]
    acknowledgment = detail["acknowledgment"]
    evidence_rows = []
    for item in evidence["shown"]:
        source = item["source"] or {}
        evidence_rows.append([
            item["observed_utc"], item["phase"], item["severity"], item["episode"], source.get("track_id"),
            source.get("stream_epoch"), _frames(item["source"]),
            source.get("in_zone_s") if "in_zone_s" in source else source.get("scene_reports"),
            item["reason"] if item["source"] is not None else f"{item['reason']} (source fields not readable)",
        ])
    # the incident's first evidence row (read_incident), not the first entry among the latest rows shown
    opening = detail["opening"] if "opening" in detail else next(
        (item for item in evidence["shown"] if item["phase"] == "entered"), None)
    if opening is not None:
        why = (f"<p class=reason>{_e(opening['reason'])}</p><p class=note>The observation that opened this incident, "
               f"at {_clock(opening['observed_utc'], date=True)} (the ingest time of its source frame).</p>")
    elif evidence["total"]:
        why = "<p class=reason>The observation that opened this incident is not recorded as an entry.</p>"
    else:
        why = "<p class=reason>No rule observation is recorded.</p>"
    timeline = "".join(
        f"<li><strong>{_e(t['from_status'] or 'new')} → {_e(t['to_status'])}</strong>"
        f"<div class=when>{_clock(t['at_utc'], date=True)} · by {_e(t['actor'])} · revision {_e(t['revision'])}</div>"
        f"<div>{_e(t['reason'])}</div></li>"
        for t in transitions["shown"])
    annotation_rows, scene_cards = [], []
    for item in annotations["shown"]:
        details = item["details"] or {}
        annotation_rows.append([
            item["recorded_utc"], item["observed_utc"], item["recorded_after_source_s"], item["applicability"],
            item["kind"], item["status"], f"{item['producer']} {item['producer_revision']}",
            details.get("stream_epoch"), details.get("frame_seq"),
            details.get("reason") if item["details"] is not None else f"not shown ({item['details_problem']})",
            _report_text(item["details"]),
        ])
        text = _report_text(item["details"]) if item["details"] is not None else f"not shown ({item['details_problem']})"
        scene_cards.append(
            f"<div class=card><h3>{_badge('done' if item['applicability'] == 'current' else 'off', item['applicability'], glyph='info')}"
            f"<span>{_e(item['status'])}</span></h3><p>{_e(text or details.get('reason'))}</p>"
            f"<p class=note>Source frame {_clock(item['observed_utc'], date=True)}; recorded "
            f"{_e(item['recorded_after_source_s'])} s later.</p></div>")
    delivery_rows, attempt_rows, delivery_cards = [], [], []
    for d in deliveries["shown"]:
        state = d["state"] + (" (in flight)" if d["in_flight"] else "")
        delivery_rows.append([
            d["channel"], d["message_kind"], state, d["attempts"],
            "may have been delivered" if d["ambiguous"] else "", d["provider_confirmed"], d["next_attempt_utc"],
            d["last_error"],
        ])
        for a in d["attempt_log"]["shown"]:
            attempt_rows.append([f"{d['channel']} {d['message_kind']}", a["attempt"], a["started_utc"],
                                 a["finished_utc"], a["outcome"], a["detail"]])
        kind = {"delivered": "done", "failed": "crit", "attempted": "warn"}.get(d["state"], "off")
        glyph = {"delivered": "check", "failed": "crit", WITHDRAWN: "off"}.get(d["state"], "send")
        withdrawn = d.get(WITHDRAWN)
        delivery_cards.append(
            f"<div class=card><h3>{_badge(kind, state, glyph=glyph)}"
            f"<span>{_e(d['channel'])} · {_e(d['message_kind'])}</span></h3>"
            f"<p>{_e(d['attempts'])} attempt(s); provider confirmed: {_e(d['provider_confirmed'])}"
            + ("; may have been delivered" if d["ambiguous"] else "")
            + (f"; next attempt {_clock(d['next_attempt_utc'], date=True)}" if d["next_attempt_utc"] else "")
            + "</p>"
            + (f"<p class=note>Withdrawn: {_e(WITHDRAWN_REASONS.get(withdrawn, withdrawn))}.</p>" if withdrawn else "")
            + (f"<p class=note>Last error: {_e(d['last_error'])}</p>" if d["last_error"] else "") + "</div>")
    later = _Markup(", ".join(_e(_incident_link(i, theme)) for i in linked["later"])) if linked["later"] else None
    local_only = incident.get("notification") == "local_only"  # only a schema-4 database says so (read_incident)
    # why it is kept on the device: an advisory no detector confirmed, or (beta.2 S11) the device's own health
    kept = detector_health.LOCAL_ONLY if incident["kind"] == detector_health.HEALTH_KIND else LOCAL_ONLY
    run = detail.get("run")  # beta.2 phase 2: the run that recorded it (its records folder), with --earlier-runs only
    summary = _rows([
        *([("run", f"{run['name']} ({'this run' if run['this_run'] else 'an earlier run'})")] if run else []),
        ("rule", incident["kind"]), ("rule revision", incident.get("rule_revision")), ("zone", incident["zone_id"]),
        ("severity", incident["severity"]),
        ("status", incident["status"]), ("revision", incident["revision"]),
        ("first seen (UTC)", _Markup(_clock(incident["first_observed_utc"], date=True))),
        ("latest (UTC)", _Markup(_clock(incident["last_observed_utc"], date=True))),
        ("recorded (UTC)", _Markup(_clock(incident["created_utc"], date=True))),
        ("updated (UTC)", _Markup(_clock(incident["updated_utc"], date=True))),
        ("previous linked incident", _incident_link(linked["previous"], theme)), ("later linked incidents", later),
        *([("notification", kept)] if local_only else []),
        ("clip", detail["clip"]),
    ])
    if acknowledgment["state"] == "acknowledged":
        ack = (f"{_badge('done', 'Acknowledged', big=True)}<p class=reason>{_e(_acknowledgment_text(acknowledgment))}</p>")
    else:  # on a phone, the command-line instructions behind a disclosure (session 114, part 4)
        ack = (f"{_badge('off', 'Not acknowledged', glyph='bell', big=True)}"
               + _narrow(_acknowledgment_text(acknowledgment), cls="reason",
                         summary="How to acknowledge it (this page is read only)", key="ack-how"))

    def shown(part: Mapping[str, Any]) -> str:
        return f"<p class=note>{len(part['shown'])} of {part['total']} shown (the latest).</p>"

    technical = (
        f"<h3>Rule observations</h3>{shown(evidence)}"
        "<p class=note>Source times are the ingest times of the frames each observation came from (UTC, for display). "
        "An episode is one continuous presence of one track; ENDED closes it and changes no status.</p>"
        + _table(["source time (UTC)", "phase", "severity", "episode", "track", "stream epoch", "frames",
                  "in zone (s) / scene reports", "reason"], evidence_rows, "No rule observations.")
        + f"<h3>Lifecycle rows</h3>{shown(transitions)}"
        + _table(["at (UTC)", "from", "to", "revision", "by", "reason"],
                 [[t["at_utc"], t["from_status"], t["to_status"], t["revision"], t["actor"], t["reason"]]
                  for t in transitions["shown"]], "No transitions.")
        + f"<h3>Scene evidence rows</h3>{shown(annotations)}<p class=note>{_e(APPLICABILITY_NOTE)} \"Recorded after "
          "source\" is a wall-clock difference, for display only.</p>"
        + _table(["recorded (UTC)", "source frame (UTC)", "recorded after source (s)", "applicability", "kind",
                  "status", "producer", "stream epoch", "frame", "reason", "report"], annotation_rows,
                 "No scene evidence.")
        + f"<h3>Delivery attempts</h3><p class=note>Attempts: the latest {MAX_ATTEMPTS} per alert row, oldest first; "
          "details were redacted when stored.</p>"
        + _table(["alert", "attempt", "started (UTC)", "finished (UTC)", "outcome", "detail"], attempt_rows,
                 "No delivery attempts.")
        + _table(["channel", "message", "state", "attempts", "ambiguous", "provider confirmed", "next attempt (UTC)",
                  "last error"], delivery_rows, "No alert rows.")
    )
    return {
        "title": (f"<div class=tags>{_severity(incident['severity'])}{_status(incident['status'])}"
                  f"{_ack_tag(incident['status'], acknowledgment)}</div><p class=muted>Read-only, loopback only; "
                  f"updated every {DETAIL_REFRESH_S} s. Generated {_clock(detail.get('generated_utc'), date=True)}.</p>"),
        "snap": _snapshot_html(detail.get("snapshot")) + (
            "<p class=note>Saved by an earlier run: the retention above applied only while that run ran.</p>"
            if (detail.get("run") or {}).get("this_run") is False and (detail.get("snapshot") or {}).get("state") == "saved"
            else ""),
        "summary": (f"{why}{_entries_section(detail.get('entries'), incident['zone_id'])}"
                    f"{_health_section(detail.get('health'))}"
                    f"<div class=wrap><table class=kv>{summary}</table></div>"),
        "ack": ack,
        "delivery": (f"<p class=note>{len(deliveries['shown'])} of {deliveries['total']} alert rows shown. Delivery is at "
                     "least once: an ambiguous attempt may have reached the chat, and a repeat carries the same incident "
                     "ID.</p><div class=cards>" + ("".join(delivery_cards) or "<p class=empty>" + icon("off")
                                                     + ("No alerts for this incident: it is " + kept + "."
                                                        if local_only else "No alerts for this incident.")
                                                     + "</p>") + "</div>"),
        "lifecycle": shown(transitions) + (f"<ol class=timeline>{timeline}</ol>" if timeline else
                                           "<p class=empty>" + icon("off") + "No transitions.</p>"),
        "scene": shown(annotations) + "<div class=cards>" + ("".join(scene_cards) or "<p class=empty>" + icon("off")
                                                              + "No scene evidence.</p>") + "</div>",
        "tech": _details("Technical provenance: every stored row", technical, key="provenance"),
    }


def incident_document(detail: Mapping[str, Any], marker: Mapping[str, Any], *,
                      theme: Look | str | None = None) -> dict[str, Any]:
    """``/incidents/<id>.json?page=1``: the incident, plus its page's regions for in-place updates (D73)."""
    return {**detail, "page": {**marker, "regions": incident_regions(detail, theme=theme)}}


def render_incident_html(detail: Mapping[str, Any], *, theme: Look | str | None = None,
                         marker: Mapping[str, Any] | None = None) -> str:
    """One incident's page, from ``read_incident``'s document (state available), in the dashboard's shell."""
    look = _look(theme)
    incident = detail["incident"]
    regions = incident_regions(detail, theme=look)
    path = f"/incidents/{incident['incident_id']}"
    dashboard = _href("/dashboard", look)
    return _document(f"Sentinel incident {incident['incident_id']}", f"""<a class=skip href="#snapshot">Skip to the snapshot</a>
<div class=app>
{_sidebar(incident["camera_id"], look, base=dashboard, current="incidents")}
<div class=shell>
<header class=topbar>
{_menu_button()}
<div class=heading><a class=back href="{_e(dashboard)}">{icon("back")}Back to the dashboard</a><h1>Incident</h1><p class=sub>Camera <strong class=mono>{_e(incident["camera_id"])}</strong> · read-only, loopback only</p></div>
</header>
<div class=title-block>
<p class=muted>Incident <span class=mono>{_e(incident["incident_id"])}</span></p>
<h2>{_e(incident["title"])}</h2>
<div data-region=title>{regions["title"]}</div>
</div>
<p class=sync id=sync role=status></p>
{NOSCRIPT}
<main class=detail>
<section id=snapshot class="panel p-snap" aria-label=Snapshot><div class=phead><h2>{icon("image")}Snapshot</h2></div><div data-region=snap>{regions["snap"]}</div></section>
<section class="panel p-summary" aria-label="What happened"><div class=phead><h2>{icon("info")}What happened</h2></div><div data-region=summary>{regions["summary"]}</div></section>
<section class="panel p-ack" aria-label=Acknowledgment><div class=phead><h2>{icon("check")}Acknowledgment</h2></div><div data-region=ack>{regions["ack"]}</div></section>
<section class="panel p-delivery" aria-label="Alert delivery"><div class=phead><h2>{icon("send")}Alert delivery</h2></div><div data-region=delivery>{regions["delivery"]}</div></section>
<section class="panel p-lifecycle" aria-label=Lifecycle><div class=phead><h2>{icon("list")}Lifecycle</h2></div><div data-region=lifecycle>{regions["lifecycle"]}</div></section>
<section class="panel p-scene" aria-label="Scene evidence"><div class=phead><h2>{icon("chat")}Scene evidence on this incident</h2></div><div data-region=scene>{regions["scene"]}</div></section>
<section class="panel p-tech" aria-label="Technical provenance"><div data-region=tech>{regions["tech"]}</div></section>
</main>
<footer class=foot>Read-only, loopback only (D45). Appearance: <a href="{_e(dashboard)}#settings">the dashboard's settings</a>.</footer>
</div>
</div>""", theme=look, page="incident", source=_source(f"{path}.json", look),
                     refresh_s=DETAIL_REFRESH_S, marker=marker)


# ---------------------------------------------------------------- server


class _Server(ThreadingHTTPServer):
    """At most ``max_connections`` connections at once; errors are counted, never printed."""

    daemon_threads = True
    block_on_close = False

    def __init__(self, address: tuple[str, int], handler: type, max_connections: int) -> None:
        super().__init__(address, handler)
        self._slots = threading.BoundedSemaphore(max_connections)
        self._counts_lock = threading.Lock()
        self.counts = {"refused_busy": 0, "write_timeouts": 0, "connection_errors": 0, "stream_busy": 0,
                       "stream_refused": 0}

    def count(self, name: str) -> None:
        with self._counts_lock:
            self.counts[name] += 1

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.count("refused_busy")
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)  # starts the connection's thread
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:  # a stalled or vanished browser, not a fault
        self.count("connection_errors")


class StatusServer:
    """Serves the page on 127.0.0.1:``port`` from its own thread; ``port`` 0 picks a free port (tests).

    ``preview`` (D69): None while the live view is off; otherwise it returns the runtime's LivePreview, or None
    while the runtime is still starting.

    ``runs`` (beta.2 phase 2, ``sentinel run --earlier-runs``): where the installation keeps its runs' records. The
    page's documents then carry the earlier runs' latest incidents (``earlier_runs``; never the plain /status.json),
    their pages open here, and every incident's page names the run that recorded it.
    """

    def __init__(
        self,
        port: int,
        snapshot: Callable[[], Mapping[str, Any]],
        db_path: Path,
        *,
        host: str = LOOPBACK_HOST,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        preview: Callable[[], LivePreview | None] | None = None,
        chat: Callable[[], Any] | None = None,
        max_connections: int = MAX_CONNECTIONS,
        handler_timeout_s: float = HANDLER_TIMEOUT_S,
        page_snapshot: Callable[[], Mapping[str, Any]] | None = None,
        evidence: Callable[[], Any] | None = None,
        runs: RunRecords | None = None,
        zones: Callable[[], Any] | None = None,
        zone_store: ZoneStore | None = None,
        guard_notice: Callable[[], Mapping[str, Any]] | None = None,
        guard_seen: Callable[[object, object], bool] | None = None,
    ) -> None:
        if host != LOOPBACK_HOST:
            raise ValueError(f"the status page binds {LOOPBACK_HOST} only")
        if not 0 <= port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        if not 1 <= max_connections <= MAX_CONNECTIONS:
            raise ValueError(f"max_connections must be between 1 and {MAX_CONNECTIONS}")
        if not 0 < handler_timeout_s <= HANDLER_TIMEOUT_S:
            raise ValueError(f"handler_timeout_s must be above 0 and at most {HANDLER_TIMEOUT_S:g}")
        self._snapshot = snapshot
        # part 28: the same status for a page's own request, read through the runtime's timed path when one is given
        # (DemoRuntime.page_snapshot; measurement only). The plain /status.json never uses it.
        self._page_snapshot = page_snapshot
        # part 28: what chat's recorded-fact answers read (chat_evidence): returns the runtime (its ``history`` and
        # ``occupants()``), or None while it is starting. None: every question takes the picture's path, as before.
        self._evidence = evidence
        self._recorded_times: deque[float] = deque(maxlen=RECORDED_PER_S)
        self._recorded_lock = threading.Lock()
        self._db_path = Path(db_path)
        self._runs = runs
        # beta.2 S3: returns the runtime's zone_overlay.ZoneView (the zones as saved, the points their rules test), or
        # None while it is starting. None here: the page shows nothing of zones (its region stays empty, and it has
        # no Zones button), and a picture never carries marks.
        self._zones = zones
        # beta.2 S3, the editor: what the next launch would start with, and where the page's saves go (config.save_zones)
        self._zone_store = zone_store if zones is not None else None
        # beta.2 fix13: what the memory guard says of its supervised-trial swap rule (guard_notice.GuardNotice.view),
        # only for a run launched under that rule (sentinel run --guard-notice). None: the strict rule, nothing shown.
        self._guard_notice = guard_notice
        self._guard_seen = guard_seen  # beta.2 fix15: guard_notice.GuardNotice.seen (None: nothing is written)
        self._framing_lock = threading.Lock()
        self._framing_cache: tuple[Any, dict[str, Any]] | None = None  # (zones, video and samples; the guidance)
        self._earlier_lock = threading.Lock()
        self._earlier: tuple[tuple[tuple[Any, ...], ...], dict[str, Any]] | None = None  # (signature, view)
        self._now = now
        self._preview = preview
        self._chat = chat  # D74: None while chat is off; else returns the runtime's ChatService, or None while starting
        self.chat_token = secrets.token_hex(16)  # in this server's pages only; required by the chat and live routes
        self._picture_slots = threading.BoundedSemaphore(MAX_PICTURE_RESPONSES)
        self._stream_slots = threading.BoundedSemaphore(MAX_STREAM_REQUESTS)
        self._instance = secrets.token_hex(8)  # a page's updates are ordered within one server instance (D73)
        # D99: the feature controls, once the runtime runs with --feature-controls (enable_controls)
        self._controls: Callable[[], Any] | None = None
        self._control_key: bytes | None = None
        self._key_lock = threading.Lock()
        self._key_failures: deque[float] = deque()
        self._locked_until = 0.0
        self._monotonic = time.monotonic
        self._sequence = itertools.count(1)
        self._sequence_lock = threading.Lock()
        handler = type("StatusHandler", (_Handler,), {"page": self, "timeout": handler_timeout_s})
        self._httpd = _Server((LOOPBACK_HOST, port), handler, max_connections)
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        host, port = self._httpd.server_address[:2]
        return str(host), int(port)

    def status(self, *, with_picture: bool = False, for_page: bool = False) -> dict[str, Any]:
        """``with_picture`` (pages only): let the live view encode a picture if one is due. ``for_page`` adds the chat's
        availability, which the plain /status.json does not carry."""
        snapshot = self._page_snapshot if for_page and self._page_snapshot is not None else self._snapshot
        runtime = snapshot()  # before the database is read: the cases' zone entries compare the two (incidents.entries)
        store = read_store(self._db_path, presence=runtime.get("zone_presence"),
                           health=runtime.get("detector_health"))  # beta.2 S11: likewise the health cases
        status = build_status(runtime, store, self._now(), self.preview_view(with_picture=with_picture))
        if not for_page:
            return status
        earlier = {} if self._runs is None else {"earlier_runs": self.earlier_view()}
        # beta.2 doorway batch: when the video was fresh and when not (coverage.CoverageLog), in the page's documents
        # only, and only when the runtime reports it
        coverage = {} if runtime.get("coverage") is None else {"coverage": runtime["coverage"]}
        video = (runtime.get("live") or {}).get("video")
        zones = {} if self._zones is None else {"zones": self.zones_view(video=video)}
        if zones and isinstance(runtime.get("zone_lines"), Mapping):  # beta.2 doorway batch: the threshold lines' counts
            zones["zones"]["lines"] = runtime["zone_lines"]
        notice = {} if self._guard_notice is None else {"guard_notice": self._guard_notice()}
        return {**status, "chat": self.chat_view(), "controls": self.controls_view(), **earlier, **zones, **coverage,
                **notice}

    def zones_view(self, *, video: str | None = None) -> dict[str, Any] | None:
        """Beta.2 S3: the configured zones as they are saved (zone_overlay.saved), for the page's documents; None
        without a zone source. Beta.2 doorway batch: with them, what the runtime's trail of measured foot points says
        about the framing (``framing``; ``video`` is the runtime's video state, for whether the samples are current)."""
        if self._zones is None:
            return None
        try:
            view = self._zones()
            out = {"state": "starting", "zones": []} if view is None else {"state": "running", "zones": view.saved()}
            trail = getattr(view, "trail", None)
            if trail is not None:  # read from a copy, in this request's thread: nothing of it runs on the loop
                out["framing"] = self._framing_guidance(trail, [z for z in view.zones if z.enabled], video)
        except Exception:  # noqa: BLE001 - never show exception text
            out = {"state": "unavailable", "zones": []}
        if self._zone_store is not None:
            try:
                following = zones_next_document(self._zone_store.next())
            except Exception:  # noqa: BLE001 - never show exception text
                following = {"state": "problem", "problem": "the configuration's folder cannot be read"}
            # the editor: only with the operator's key (the feature controls), a list that reads, a folder to save in
            editor = ("problem" if following["state"] != "ok" else "no_controls" if self._control_key is None
                      else "folder" if following.get("folder") else "on")
            out = {**out, "next": following, "editor": editor}
        return out

    def zone_marks(self, frame: Any, draft: str | None = None) -> str | None:
        """Beta.2 S3: the marks of a picture of ``frame`` as the ZONE_MARKS_HEADER's value (JSON, ASCII, at most
        ZONE_MARKS_MAX characters: people that do not fit are left out and counted), or None when there are none.
        ``draft`` (the editor's, ZONE_DRAFT_HEADER): the people are tested against that list instead of the run's
        zones, and the marks carry its number and what the validator says of it ("draft"); a draft that is not valid
        gets no verdicts, and one without a tracking result still gets its answer ("none")."""
        if self._zones is None:
            return None
        try:
            view = self._zones()
            drafted = None if draft is None or self._zone_store is None else self._zone_store.draft(draft)
            zones = None if drafted is None else (drafted["zones"] if drafted["zones"] is not None else ())
            # the live view takes a frame before the tracker has processed it: wait a moment for its own result
            marks = None if view is None else view.marks(frame, wait_s=ZONE_MARKS_WAIT_S, zones=zones)
            if drafted is not None:
                marks = {**(marks or {"frame": frame_token(frame), "own": False, "lag_ms": 0, "people": [], "more": 0,
                                      "none": True}),
                         "draft": {"n": drafted["n"], "problem": drafted["problem"]}}
            if marks is None:
                return None
            people = list(marks["people"])
            while True:
                text = json.dumps({**marks, "people": people, "more": marks["more"] + len(marks["people"]) - len(people)},
                                  separators=(",", ":"), ensure_ascii=True, allow_nan=False)
                if len(text) <= ZONE_MARKS_MAX or not people:
                    return text if len(text) <= ZONE_MARKS_MAX else None
                people.pop()
        except Exception:  # noqa: BLE001 - whatever the source gives, a picture is still sent, without marks
            return None

    def _framing_guidance(self, trail: Any, zones: Sequence[Any], video: str | None) -> dict[str, Any]:
        """The page's framing guidance. The comparison is made again only when the samples, the zones or the video
        state changed since the last reading; the samples' ages are always this reading's own. A page that refreshes
        every two seconds over a scene nobody stands in recompares nothing."""
        snapshot = trail.snapshot()
        samples = snapshot["samples"]
        key = (tuple(zone.revision for zone in zones), video, snapshot["version"], len(samples))
        with self._framing_lock:
            cached = self._framing_cache
        if cached is not None and cached[0] == key:
            return {**cached[1], "newest_ms": samples[-1]["age_ms"] if samples else None,
                    "oldest_ms": samples[0]["age_ms"] if samples else None, "since_ms": snapshot["since_ms"]}
        guide = framing.guidance(snapshot, zones, video=video)
        with self._framing_lock:
            self._framing_cache = (key, guide)
        return guide

    def calibration(self, request: object) -> tuple[int, dict[str, Any]]:
        """Beta.2 doorway batch, item 4: POST /zones/calibration's answer. ``request`` is {"n", "zones"}, the editor's
        draft as a picture's request carries it. The answer holds the trail's samples (each [x, y, cut off at the
        bottom edge, age in ms], oldest first), the size of the frames they were measured on, how many lie inside
        each zone active in this run and inside each zone of the draft (``framing.compare``: the rule's own test on
        the very points it tested; spatial inclusion only), and the guidance for the draft. A draft that is not
        valid gets the samples and the active zones' counts, and its problem."""
        if self._zones is None or self._zone_store is None:
            return 404, {"state": "off", "reason": "this page has no zone editor"}
        if not isinstance(request, dict) or set(request) != {"n", "zones"}:
            return 400, {"state": "invalid", "reason": "a draft is expected"}
        try:
            view = self._zones()
            trail = None if view is None else getattr(view, "trail", None)
            if trail is None:
                return 503, {"state": "starting", "reason": "the runtime keeps no samples yet"}
            started = time.perf_counter()
            drafted = self._zone_store.draft(json.dumps({"n": request["n"], "zones": request["zones"]},
                                                        separators=(",", ":"), ensure_ascii=False))
            snapshot = trail.snapshot()
            video = ((self._snapshot() or {}).get("live") or {}).get("video")
            active = framing.guidance(snapshot, list(view.zones), video=video)
            draft_zones = drafted.get("zones")
            draft = None if draft_zones is None else framing.guidance(snapshot, list(draft_zones), video=video,
                                                                      members=True)
            return 200, {
                "draft": {"n": drafted.get("n"), "problem": drafted.get("problem")},
                "state": active["state"], "count": active["samples"], "frame": active["frame"],
                "newest_ms": active["newest_ms"], "oldest_ms": active["oldest_ms"], "video": video,
                "resets": active["resets"], "reset_why": active["reset_why"], "bounds": active["bounds"],
                "samples": [[round(s["x"], 5), round(s["y"], 5), s["clipped"], s["age_ms"]] for s in snapshot["samples"]],
                "active": active["zones"], "drafted": None if draft is None else draft["zones"],
                # each zone of the draft that has a threshold line: its ends and where "inside" and "outside" are
                # written (the rule's own sides, rules.line), in the draft's order; null for a zone without one
                "line_sides": None if draft_zones is None else [
                    None if zone.line is None else line_shown(zone.line) for zone in draft_zones],
                "lines": framing.guidance_lines(draft if draft is not None else active),
                "basis": framing.SPATIAL_ONLY,
                # what this answer cost here, in this request's thread (never the runtime's loop)
                "made_in_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        except Exception:  # noqa: BLE001 - never show exception text
            return 500, {"state": "error", "reason": "the samples could not be compared"}

    def calibration_clear(self) -> tuple[int, dict[str, Any]]:
        """POST /zones/calibration/clear: the operator says the camera was moved: the trail starts again."""
        if self._zones is None or self._zone_store is None:
            return 404, {"state": "off", "reason": "this page has no zone editor"}  # the editor's button, as its comparison
        try:
            view = self._zones()
            trail = None if view is None else getattr(view, "trail", None)
            if trail is None:
                return 503, {"state": "starting", "reason": "the runtime keeps no samples yet"}
            trail.reset("operator")
            with self._framing_lock:
                self._framing_cache = None  # the page's next reading is made anew
            return 200, {"state": "cleared"}
        except Exception:  # noqa: BLE001 - never show exception text
            return 500, {"state": "error", "reason": "the samples could not be cleared"}

    def earlier_view(self) -> dict[str, Any] | None:
        """Beta.2 phase 2: the earlier runs' latest incidents (``read_earlier``), read again only when their records
        changed (``earlier_signature``); None without ``runs``."""
        if self._runs is None:
            return None
        with self._earlier_lock:
            listed, older = self._runs.overview()
            signature = _earlier_signature(listed)
            if self._earlier is not None and self._earlier[0] == signature:
                cached = self._earlier[1]
                if cached["older_runs"] == older:
                    return cached
                view = {**cached, "older_runs": older}
            else:
                view = _read_earlier(listed, older)
            self._earlier = (signature, view)
            return view

    def chat_service(self) -> Any | None:
        return None if self._chat is None else self._chat()

    def recorded(self, service: Any, routed: Route) -> tuple[int, dict[str, Any]] | None:
        """Part 28: the answer to a question about records (chat_routing: history, who, alerts), from the system's
        own records (chat_evidence), or None when it must take the usual path (no evidence source, or chat is off or
        unavailable: refused there as before). It uses no model slot, no frame and no place in the question interval;
        it is allowed while the memory gate holds chat paused; and it has its own small rate limit, for every viewer
        together. Read only."""
        if service.availability()["state"] not in ("available", "paused"):
            return None
        if routed.intent in GUIDES:  # a typed request to zoom or scan: the page's own controls, never a guess
            numbers = getattr(service, "pin_numbers", None)
            service.note_recorded(routed.intent)
            return 200, guide_answer(routed.intent, numbers is not None and numbers() is not None)
        source = None if self._evidence is None else self._evidence()
        if source is None or getattr(source, "history", None) is None:
            return None
        now = self._monotonic()
        with self._recorded_lock:
            if len(self._recorded_times) == RECORDED_PER_S and now - self._recorded_times[0] < 1.0:
                service.note_recorded("busy")
                return 429, {"state": "busy", "reason": f"at most {RECORDED_PER_S} recorded-fact questions a second"}
            self._recorded_times.append(now)
        history = source.history
        channels = ((self._snapshot().get("components") or {}).get("notifications") or {}).get("channels")
        answer = recorded_answer(
            routed, now_utc=self._now(), db_path=self._db_path, who=source.occupants(),
            window=history.window(None if routed.since_start else routed.period_s) if routed.intent == HISTORY else None,
            started_utc=history.started_utc, channels=list(channels) if isinstance(channels, Mapping) else None,
            this_run_only=self._runs is not None,  # beta.2 phase 2: the launcher's one database per launch
            # beta.2 fix16: for a question about how many people or visits there were, the running rule's view of
            # who is in a zone now, as the case's own page is given it
            presence=self._snapshot().get("zone_presence") if routed.counting else None)
        service.note_recorded(routed.intent)
        return 200, answer

    def capability(self, service: Any, routed: Route, *, held: bool = False) -> tuple[int, dict[str, Any]]:
        """Beta.2 fix16: the answer to a message that asks chat to do something, or whether it can
        (chat_routing.CAPABILITY): Sentinel's own fixed text (scene.chat_capability), with what this run offers. It
        is decided before anything else is looked at: no model slot, no frame, no held picture, no record of the
        incident database and no control is touched, and nothing changes. Where a question would not be taken at all
        (chat off, or unavailable) it is refused exactly as any question is; while the memory gate holds chat paused
        it is still answered, as a recorded-fact answer is. It shares that answer's small rate limit."""
        refused = service.refusal()
        if refused is not None:
            return refused
        now = self._monotonic()
        with self._recorded_lock:
            if len(self._recorded_times) == RECORDED_PER_S and now - self._recorded_times[0] < 1.0:
                service.note_capability(busy=True)
                return 429, {"state": "busy", "reason": f"at most {RECORDED_PER_S} such questions a second"}
            self._recorded_times.append(now)
        service.note_capability()
        return 200, capability_answer(routed.asked, self.capability_view(service), also=routed.also, held=held)

    def capability_view(self, service: Any) -> dict[str, Any]:
        """What this run offers, for a capability answer: from the runtime's own status and this page's own state. It
        reads no record and no picture; what cannot be read is left out, and the answer then says it is not known."""
        view: dict[str, Any] = {}
        try:
            snapshot = self._snapshot()
        except Exception:  # noqa: BLE001 - never show exception text; the answer says what is not known
            snapshot = {}
        components = snapshot.get("components") if isinstance(snapshot.get("components"), Mapping) else {}
        notifications = components.get("notifications")
        if isinstance(notifications, Mapping) and isinstance(notifications.get("channels"), Mapping):
            channels = sorted(str(name) for name in notifications["channels"])
            view["notifications"] = {"state": "on" if channels else "off", "channels": channels}
        with self._key_lock:
            controls = self._control_key is not None
        view["controls"] = controls
        # the zone editor saves only with the operator's key (the feature controls) and a zone store
        view["zone_editor"] = None if self._zone_store is None else "on" if controls else "no_controls"
        chat = service.availability()
        view["chat"] = {"state": chat.get("state")}
        block = snapshot.get("features") if isinstance(snapshot.get("features"), Mapping) else {}
        items = block.get("items") if controls and isinstance(block.get("items"), Mapping) else {}
        states = {}
        for name in FEATURE_INFO:
            item = items.get(name) if isinstance(items.get(name), Mapping) else None
            if item is None:
                preview = self._preview() if name == "live_view" and self._preview is not None else None
                item = _feature_from_components(name, {"chat": chat, "preview": (
                    {"enabled": True} if preview is not None else None)}, components)
            states[name] = item.get("actual")
        view["features"] = states
        numbers = getattr(service, "pin_numbers", None)
        view["zoom"] = bool(numbers is not None and numbers() is not None)
        return view

    # ------------------------------------------------------------ D99: feature controls

    def enable_controls(self, controls: Callable[[], Any], key: str) -> None:
        """Accept feature-control requests carrying ``key`` (the runtime's FeatureControls through ``controls``)."""
        with self._key_lock:
            self._controls = controls
            self._control_key = normalized_key(key)

    def controls_view(self) -> dict[str, Any]:
        """What the page needs to offer the controls: on or off for this run, and whether wrong keys locked them."""
        with self._key_lock:
            enabled = self._control_key is not None
            wait = max(0.0, self._locked_until - self._monotonic())
        return {"enabled": enabled, "locked_s": round(wait) if wait else 0,
                "key_file": CONTROL_KEY_NAME if enabled else None}

    def check_key(self, given: bytes) -> str:
        """"ok", "wrong" or "locked" (too many wrong keys lately: even the right one waits). Constant-time compare."""
        with self._key_lock:
            if self._control_key is None:
                return "wrong"
            now = self._monotonic()
            if now < self._locked_until:
                return "locked"
            if hmac.compare_digest(normalized_key(given.decode("latin-1")), self._control_key):
                return "ok"
            self._key_failures.append(now)
            while self._key_failures and now - self._key_failures[0] > KEY_FAILURE_WINDOW_S:
                self._key_failures.popleft()
            if len(self._key_failures) >= KEY_FAILURES_ALLOWED:
                self._locked_until = now + KEY_LOCKOUT_S
                self._key_failures.clear()
            return "wrong"

    def feature_controls(self) -> Any | None:
        return None if self._controls is None else self._controls()

    def chat_view(self) -> dict[str, str]:
        if self._chat is None:
            return dict(CHAT_OFF)
        service = self._chat()
        return dict(CHAT_STARTING) if service is None else service.availability()

    def marker(self) -> dict[str, Any]:
        """The next document's place in this server's order: a page applies only newer ones (D73)."""
        with self._sequence_lock:
            return {"instance": self._instance, "sequence": next(self._sequence)}

    def preview_view(self, *, with_picture: bool = False) -> dict[str, Any] | None:
        """The live view's state; None while it is off."""
        if self._preview is None:
            return None
        preview = self._preview()
        return dict(PREVIEW_STARTING) if preview is None else preview.view(with_picture=with_picture)

    def snapshot(self, incident_id: str) -> tuple[str, bytes | None]:
        if self._runs is None:
            return read_snapshot(self._db_path, incident_id)
        where = self.where(incident_id)
        if isinstance(where, str):
            return ("none" if where == "not_found" else "unavailable"), None
        path, connect, _ = where
        return read_snapshot(path, incident_id, connect=connect)

    def where(self, incident_id: str) -> tuple[Path, Callable[[Path], sqlite3.Connection], dict[str, Any]] | str:
        """Beta.2 phase 2 (with ``runs``): the database that holds the incident, how to open it and the run that
        recorded it: this run's, else an earlier run's, of every one (those named at or before the moment in the
        incident's ID first). Otherwise "not_found", or "unavailable" when a database that could hold it cannot be
        read."""
        if self._runs is None or not INCIDENT_ID.fullmatch(incident_id):
            return "not_found"
        unreadable = False
        stamped = STAMPED_ID.fullmatch(incident_id)
        candidates = [(self._db_path, connect_reader, {"name": self._runs.current, "this_run": True})] + [
            (path, connect_finished, {"name": name, "this_run": False})
            for name, path in self._runs.earlier(None, first=f"obs-{stamped[1]}" if stamped else None)]
        for path, connect, run in candidates:
            state = holds(path, incident_id, connect)
            if state == "yes":
                return path, connect, run
            unreadable = unreadable or state == "unavailable"
        return "unavailable" if unreadable else "not_found"

    def preview_picture(self, token: str) -> PreviewPicture | None:
        preview = None if self._preview is None else self._preview()
        return None if preview is None else preview.picture(token)

    def connection_counts(self) -> dict[str, int]:
        with self._httpd._counts_lock:
            return dict(self._httpd.counts)

    def incident(self, incident_id: str) -> dict[str, Any]:
        """One incident's document. With ``runs`` (beta.2 phase 2) an incident of an earlier run is found in that run's
        records too, and the document names the run that recorded it (``run``)."""
        runtime = self._snapshot()  # before the database is read (incidents.entries, incidents.health)
        presence, health = runtime.get("zone_presence"), runtime.get("detector_health")
        if self._runs is None:
            return {"generated_utc": self._now().isoformat(),
                    **read_incident(self._db_path, incident_id, presence=presence, health=health)}
        where = self.where(incident_id)
        if isinstance(where, str):
            return {"generated_utc": self._now().isoformat(), "state": where}
        path, connect, run = where
        detail = (read_incident(path, incident_id, connect=connect, presence=presence, health=health) if run["this_run"]
                  else read_incident(path, incident_id, connect=connect, finished=True))
        return {"generated_utc": self._now().isoformat(), **detail,
                **({"run": run} if detail["state"] == "available" else {})}

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("the status page can be started once")
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.25}, name="sentinel-status", daemon=True
        )
        self._thread.start()

    def stop(self, timeout_s: float) -> bool:
        """Stop serving and close the socket; False if the serving thread is still running at the timeout."""
        if self._thread is not None:
            stopper = threading.Thread(target=self._httpd.shutdown, daemon=True)
            stopper.start()
            stopper.join(timeout_s)
            self._thread.join(max(0.0, timeout_s))
        self._httpd.server_close()
        return self._thread is None or not self._thread.is_alive()


class _Handler(BaseHTTPRequestHandler):
    page: StatusServer
    server_version = "sentinel-status"
    sys_version = ""

    def setup(self) -> None:
        super().setup()  # applies ``timeout`` to the connection's reads and writes
        try:
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SEND_BUFFER_BYTES)
        except OSError:
            pass

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        if not self._host_allowed():
            self._send(421, "text/plain; charset=utf-8", b"misdirected request\n")
            return
        parts = urlsplit(self.path)
        path, theme = parts.path, look_from_query(parts.query)
        for_page = "page=1" in parts.query.split("&")[:8]  # a page updating itself (D73); exact, never echoed
        if path == TAB_ICON_PATH:
            self._send(200, "image/svg+xml", TAB_ICON)
            return
        if path == GRAIN_PATH:  # session 114: the deep black's noise (Carbon & Cream's dark mode)
            self._send(200, "image/svg+xml", GRAIN)
            return
        if path == SCRIPT_PATH:
            self._send(200, "text/javascript; charset=utf-8", SCRIPT)
            return
        if path == HEAD_SCRIPT_PATH:
            self._send(200, "text/javascript; charset=utf-8", HEAD_SCRIPT)
            return
        if path == LIVE_FRAME_PATH:
            self._send_live_frame(parts.query)
            return
        job = CHAT_JOB_PATH.fullmatch(path)
        if job is not None:
            self._chat_poll(job["id"])
            return
        held = CHAT_PICTURE_PATH.fullmatch(path)
        if held is not None:
            self._chat_picture(held["id"])
            return
        preview = PREVIEW_PATH.fullmatch(path)
        if preview is not None:
            self._send_picture(preview["token"])
            return
        snapshot = SNAPSHOT_PATH.fullmatch(path)
        if snapshot is not None:
            self._send_snapshot(snapshot["id"], download=snapshot["kind"] == "/download")
            return
        incident = INCIDENT_PATH.fullmatch(path)
        if path not in (*PAGE_PATHS, "/status.json") and incident is None:
            self._send(404, "text/plain; charset=utf-8", b"not found\n")
            return
        try:
            if incident is not None:
                detail = self.page.incident(incident["id"])
                if detail["state"] == "not_found":  # the requested ID is never echoed
                    self._send(404, "text/plain; charset=utf-8", b"not found\n")
                    return
                if detail["state"] != "available":
                    self._send(503, "text/plain; charset=utf-8", b"incident database unavailable\n")
                    return
                if incident["json"] and for_page:
                    document = incident_document(detail, self.page.marker(), theme=theme)
                    body, kind = json.dumps(document).encode(), "application/json"
                elif incident["json"]:
                    body, kind = json.dumps(detail, indent=2).encode(), "application/json"
                else:
                    body = render_incident_html(detail, theme=theme, marker=self.page.marker()).encode()
                    kind = "text/html; charset=utf-8"
            elif path == "/status.json" and for_page:  # the live page's update; pictures come from /live/frame (D75)
                document = page_document(self.page.status(for_page=True),
                                         {**self.page.marker(), "token": self.page.chat_token}, theme=theme)
                body, kind = json.dumps(document).encode(), "application/json"
            elif path == "/status.json":  # unchanged: never encodes, no page fields
                body, kind = json.dumps(self.page.status(), indent=2).encode(), "application/json"
            else:
                body = render_html(self.page.status(with_picture=True, for_page=True), theme=theme,
                                   marker=self.page.marker(), chat_token=self.page.chat_token, path=path).encode()
                kind = "text/html; charset=utf-8"
        except Exception:  # noqa: BLE001 - never show exception text
            self._send(500, "text/plain; charset=utf-8", b"status unavailable\n")
            return
        self._send(200, kind, body)

    def _send_snapshot(self, incident_id: str, *, download: bool) -> None:
        """A saved snapshot, only after its row, name, size and SHA-256 check; the ID is never echoed."""
        if not self.page._picture_slots.acquire(blocking=False):
            self._send(503, "text/plain; charset=utf-8", b"busy: too many picture requests\n")
            return
        try:
            try:
                state, data = self.page.snapshot(incident_id)
            except Exception:  # noqa: BLE001 - never show exception text
                self._send(500, "text/plain; charset=utf-8", b"snapshot unavailable\n")
                return
            if state == "unavailable":
                self._send(503, "text/plain; charset=utf-8", b"incident database unavailable\n")
            elif state == "not_verified":
                self._send(409, "text/plain; charset=utf-8", b"snapshot file missing or not matching its record\n")
            elif state != "ok" or data is None:
                self._send(404, "text/plain; charset=utf-8", b"no snapshot\n")
            else:
                disposition = "attachment" if download else "inline"
                self._send(200, "image/jpeg", data,
                           extra={"Content-Disposition": f'{disposition}; filename="sentinel-{incident_id}.jpg"'})
        finally:
            self.page._picture_slots.release()

    def _send_live_frame(self, query: str) -> None:
        """The player's next picture (D75): the newest live one newer than ``after``, or, after waiting at most
        STREAM_WAIT_S, why there is none (JSON). Only for this server's pages (its token, same origin); at most
        MAX_STREAM_REQUESTS at once. A picture carries its frame, ingest time and age when sent in headers."""
        if self.page._preview is None:
            self._json(404, {"state": "off", "reason": PREVIEW_OFF["reason"]})
            return
        if not self._token_ok() or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            self.server.count("stream_refused")  # type: ignore[attr-defined]
            self._json(403, {"state": "refused", "reason": "this page was served by an earlier runtime: reload it"})
            return
        after = None
        with_zones = False  # beta.2 S3: "zones=1" asks for the picture's marks (ZONE_MARKS_HEADER); exact, never echoed
        for part in query.split("&")[:8]:
            key, _, value = part.partition("=")
            if key == "after":
                after = parse_token(value)
                if after is None:
                    self._json(400, {"state": "invalid", "reason": "after must be <stream epoch>-<frame sequence>"})
                    return
            elif part == "zones=1":
                with_zones = True
        if not self.page._stream_slots.acquire(blocking=False):
            self.server.count("stream_busy")  # type: ignore[attr-defined]
            self._json(503, {"state": "busy", "reason": "too many live picture requests at once"})
            return
        try:
            try:
                preview = self.page._preview()
                answer = None if preview is None else preview.next_frame(after, STREAM_WAIT_S)
                stale_after_ms = None if preview is None else preview.bounds()["stale_after_ms"]
            except Exception:  # noqa: BLE001 - never show exception text
                self._json(500, {"state": "error", "reason": "the live picture is unavailable"})
                return
            if answer is None:
                self._json(200, {**PREVIEW_STARTING, "frame": None, "age_ms": None, "stale_after_ms": None})
            elif answer.picture is None:
                view = answer.view or {}
                self._json(200, {**{key: view.get(key) for key in ("state", "reason", "age_ms", "frame")},
                                 "stale_after_ms": stale_after_ms})
            else:
                picture = answer.picture
                draft = self.headers.get(ZONE_DRAFT_HEADER) if with_zones else None
                marks = self.page.zone_marks(picture.frame, draft) if with_zones else None
                self._send(200, "image/jpeg", picture.jpeg, extra={
                    "X-Frame": picture.token, "X-Frame-Ingest": frame_facts(picture.frame)["ingest_utc"],
                    "X-Frame-Age-Ms": str(answer.age_ms), "X-Frame-Size": f"{picture.width}x{picture.height}",
                    # beta.2 doorway batch: the camera's own picture size (the picture sent may be a scaled copy),
                    # for the zone editor's one-pixel steps and its magnified corner
                    "X-Frame-Source-Size": f"{picture.frame.native_width}x{picture.frame.native_height}",
                    "X-Time-Quality": picture.frame.source_time_quality.value,
                    "X-Stale-After-Ms": str(stale_after_ms),
                    **({} if marks is None else {ZONE_MARKS_HEADER: marks})})
        finally:
            self.page._stream_slots.release()

    def _send_picture(self, token: str) -> None:
        """The live view's picture named ``token``, only while its frame is live; the token is never echoed."""
        if not self.page._picture_slots.acquire(blocking=False):
            self._send(503, "text/plain; charset=utf-8", b"busy: too many picture requests\n")
            return
        try:
            try:
                picture = self.page.preview_picture(token)
            except Exception:  # noqa: BLE001 - never show exception text
                self._send(500, "text/plain; charset=utf-8", b"picture unavailable\n")
                return
            if picture is None:
                self._send(404, "text/plain; charset=utf-8", b"no current picture\n")
                return
            self._send(200, "image/jpeg", picture.jpeg)
        finally:
            self.page._picture_slots.release()

    def _refuse(self) -> None:
        self._send(405, "text/plain; charset=utf-8", b"read-only: GET only\n", allow="GET")

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _refuse  # noqa: N815

    def do_POST(self) -> None:  # noqa: N802 - the chat route (D74) and the feature controls (D99) only
        path = urlsplit(self.path).path
        if path not in (CHAT_PATH, CHAT_HOLD_PATH, FEATURES_PATH, UNLOCK_PATH, ZONES_PATH, ZONES_PREVIEW_PATH,
                        ZONES_CALIBRATION_PATH, ZONES_CALIBRATION_CLEAR_PATH, GUARD_SEEN_PATH):
            self._refuse()
            return
        if not self._host_allowed():
            self._send(421, "text/plain; charset=utf-8", b"misdirected request\n")
            return
        if path == GUARD_SEEN_PATH:
            self._guard_notice_seen()
            return
        if path == ZONES_PATH:
            self._zones_post()
            return
        if path in (ZONES_CALIBRATION_PATH, ZONES_CALIBRATION_CLEAR_PATH):
            self._zones_calibration(clear=path == ZONES_CALIBRATION_CLEAR_PATH)
            return
        if path == ZONES_PREVIEW_PATH:
            self._zones_preview()
            return
        if path == CHAT_HOLD_PATH:
            self._chat_hold()
            return
        if path != CHAT_PATH:
            self._control(path)
            return
        problem = self._chat_request_problem()
        if problem is not None:
            self._json(*problem)
            return
        length = self.headers.get("Content-Length")
        if length is None or not length.isdigit():
            self._json(411, {"state": "refused", "reason": "a Content-Length is required"})
            return
        if int(length) > CHAT_MAX_BODY:
            self._json(413, {"state": "invalid", "reason": "request too large"})
            return
        body = self.rfile.read(int(length))
        if self.page._chat is None:
            self._json(503, dict(CHAT_OFF))
            return
        service = self.page.chat_service()
        if service is None:
            self._json(503, dict(CHAT_STARTING))
            return
        try:
            question = parse_chat_request(body)
        except ChatRequestError as exc:
            self._json(400, {"state": "invalid", "reason": exc.label})
            return
        try:
            # Beta.2 fix16: first, whether the message asks chat to DO something (or whether it can): answered by
            # Sentinel's fixed text, before any keyword selects records and before the picture's path. Such a message
            # never reaches service.ask, whatever came with it (a held picture, a region, an earlier exchange).
            routed = route(question.question, question.previous)
            if routed.intent == CAPABILITY:
                self._json(*self.page.capability(service, routed, held=question.picture is not None))
                return
            # part 28: a question about records is answered from records
            answer = self.page.recorded(service, routed) if routed.intent != VISUAL else None
            self._json(*(answer if answer is not None else service.ask(question)))
        except Exception:  # noqa: BLE001 - never show exception text
            self._json(500, {"state": "error", "reason": "the question could not be taken"})

    def _zones_preview(self) -> None:
        """Beta.2 S3: POST /zones/preview: the marks of a held frame's people for the editor's draft. The body is
        {"n": the draft's number, "zones": the draft as POST /zones takes it, "people": the held frame's people as the
        device gave them (track number, box, three flags), "at": that frame's time}; the answer is {"people": their
        marks for the draft, "draft": {"n", "problem"}}, a draft that is not valid getting no verdicts. Only this page
        may ask; nothing is kept, saved or echoed."""
        page = self.page
        if page._zone_store is None:
            self._json(404, {"state": "off", "reason": "this page has no zone editor"})
            return
        length = self.headers.get("Content-Length", "")
        length = int(length) if length.isascii() and length.isdigit() and len(length) <= 9 else None
        problem = ((411, {"state": "invalid", "reason": "a Content-Length is required"}) if length is None
                   else self._chat_request_problem(max_body=ZONES_PREVIEW_MAX_BODY))
        body = self.rfile.read(length) if length is not None and length <= ZONES_PREVIEW_MAX_BODY else b""
        if problem is not None:
            self._json(*problem)
            return
        try:
            request = json.loads(body.decode("utf-8"))
            if not isinstance(request, dict) or set(request) != {"n", "zones", "people", "at"}:
                raise ValueError
            at = datetime.fromisoformat(request["at"].replace("Z", "+00:00")) if isinstance(request["at"], str) else None
            if at is None or at.tzinfo is None:
                raise ValueError
            # written as the page writes a picture's draft header (no spaces), so that the same draft meets the
            # same length limit here as with a live picture
            draft = page._zone_store.draft(json.dumps({"n": request["n"], "zones": request["zones"]},
                                                      separators=(",", ":"), ensure_ascii=False))
            people = marks_of_held(request["people"], draft["zones"] if draft["zones"] is not None else (), at)
        except (UnicodeDecodeError, ValueError, RecursionError, OverflowError):
            self._json(400, {"state": "invalid", "reason": "a draft, the held frame's people and its time are expected"})
            return
        except Exception:  # noqa: BLE001 - never show exception text
            self._json(500, {"state": "error", "reason": "the preview could not be made"})
            return
        self._json(200, {"people": people, "draft": {"n": draft["n"], "problem": draft["problem"]}})

    def _zones_calibration(self, *, clear: bool) -> None:
        """Beta.2 doorway batch: POST /zones/calibration (the samples against the active zones and a draft) and POST
        /zones/calibration/clear (the trail emptied on the operator's word; its body is ``{}``). Only this page may
        ask; nothing is kept, saved or echoed."""
        length = self.headers.get("Content-Length", "")
        length = int(length) if length.isascii() and length.isdigit() and len(length) <= 9 else None
        problem = ((411, {"state": "invalid", "reason": "a Content-Length is required"}) if length is None
                   else self._chat_request_problem(max_body=ZONES_CALIBRATION_MAX_BODY))
        body = self.rfile.read(length) if length is not None and length <= ZONES_CALIBRATION_MAX_BODY else b""
        if problem is not None:
            self._json(*problem)
            return
        try:
            request = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            self._json(400, {"state": "invalid", "reason": "a JSON body is expected"})
            return
        if clear:
            self._json(*(self.page.calibration_clear() if request == {} else
                         (400, {"state": "invalid", "reason": "an empty object is expected"})))
            return
        self._json(*self.page.calibration(request))

    def _zones_post(self) -> None:
        """Beta.2 S3: POST /zones saves the editor's list as the zones of the next launch. As a feature change, it
        must come from this page and carry the operator's key (the same key, the same count of wrong keys and the same
        lock); without the feature controls there is no such route. The body is read before any refusal that follows
        its size check (a refusal with an unread body can reach the page as a broken connection). Nothing of a
        request is echoed: a refusal's words are the zone validator's own. This run's zones are never changed."""
        page = self.page
        if page._control_key is None or page._zone_store is None:
            self._json(404, {"state": "off", "reason": "zones are saved from this page only in a run with the "
                                                       "operator's feature controls (--feature-controls)"})
            return
        controls = page.feature_controls()
        length = self.headers.get("Content-Length", "")
        length = int(length) if length.isascii() and length.isdigit() and len(length) <= 9 else None
        problem = ((411, {"state": "invalid", "reason": "a Content-Length is required"}) if length is None
                   else self._chat_request_problem(max_body=ZONES_MAX_BODY))
        body = self.rfile.read(length) if length is not None and length <= ZONES_MAX_BODY else b""
        if problem is not None:
            if controls is not None:
                controls.refused("not_this_page")
            self._json(*problem)
            return
        verdict = page.check_key(self.headers.get(CONTROL_HEADER, "").encode("latin-1", "replace"))
        if verdict != "ok":
            if controls is not None:
                controls.refused("locked" if verdict == "locked" else "wrong_key")
            wait = page.controls_view()["locked_s"]
            if verdict == "locked":
                self._json(429, {"state": "locked", "reason": f"too many wrong keys: controls are locked for {wait} s"})
            else:
                self._json(403, {"state": "refused", "reason": "the control key is not this run's"})
            return
        try:
            request = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            request = None
        try:
            code, document = page._zone_store.save(request)
        except Exception:  # noqa: BLE001 - never show exception text
            code, document = 500, {"state": "error", "reason": "the zones could not be saved; nothing was changed"}
        if code == 400 and controls is not None:
            controls.refused("invalid")
        self._json(code, document)

    def _control(self, path: str) -> None:
        """D99: POST /features/unlock (checks the key) and POST /features (one change). Each must come from this page
        (Origin, Sec-Fetch-Site, JSON with a Content-Length, the page token, as /chat) and carry the operator's key;
        wrong keys are counted and, KEY_FAILURES_ALLOWED in KEY_FAILURE_WINDOW_S, lock every control for
        KEY_LOCKOUT_S. Nothing in a request or a refusal is echoed or logged."""
        page = self.page
        if page._control_key is None:
            self._json(404, {"state": "off", "reason": "feature controls are off for this run (start sentinel run "
                                                       "with --feature-controls)"})
            return
        controls = page.feature_controls()
        problem = self._chat_request_problem(max_body=CONTROL_MAX_BODY)
        if problem is not None:
            if controls is not None:
                controls.refused("not_this_page")
            self._json(*problem)
            return
        verdict = page.check_key(self.headers.get(CONTROL_HEADER, "").encode("latin-1", "replace"))
        if verdict != "ok":
            if controls is not None:
                controls.refused("locked" if verdict == "locked" else "wrong_key")
            wait = page.controls_view()["locked_s"]
            if verdict == "locked":
                self._json(429, {"state": "locked", "reason": f"too many wrong keys: controls are locked for {wait} s"})
            else:
                self._json(403, {"state": "refused", "reason": "the control key is not this run's"})
            return
        body = self.rfile.read(int(self.headers["Content-Length"]))
        try:
            request = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            request = None
        if path == UNLOCK_PATH:
            if request != {}:
                self._json(400, {"state": "invalid", "reason": "an empty JSON object is expected"})
                return
            self._json(200, {"state": "unlocked"})
            return
        if controls is None:
            self._json(503, {"state": "starting", "reason": "the runtime is starting"})
            return
        if not isinstance(request, dict) or set(request) != {"feature", "state"}:
            controls.refused("invalid")
            self._json(400, {"state": "invalid", "reason": "exactly a feature and a state are expected"})
            return
        try:
            self._json(*controls.request(request["feature"], request["state"]))
        except Exception:  # noqa: BLE001 - never show exception text
            self._json(500, {"state": "error", "reason": "the change could not be taken"})

    def _chat_request_problem(self, max_body: int | None = None) -> tuple[int, dict[str, str]] | None:
        """Why a POST /chat is not from this page, or None. The token check runs last."""
        port = self.server.server_address[1]
        if self.headers.get("Origin") not in (f"http://{LOOPBACK_HOST}:{port}", f"http://localhost:{port}"):
            return 403, {"state": "refused", "reason": "only this page may ask"}
        if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return 403, {"state": "refused", "reason": "only this page may ask"}
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return 415, {"state": "refused", "reason": "a JSON body is required"}
        if self.headers.get("Transfer-Encoding") is not None:
            return 411, {"state": "refused", "reason": "a Content-Length is required"}
        if max_body is not None:  # D99: the controls check the length here, before anything else is read
            length = self.headers.get("Content-Length")
            if length is None or not length.isdigit():
                return 411, {"state": "refused", "reason": "a Content-Length is required"}
            if int(length) > max_body:
                return 413, {"state": "invalid", "reason": "request too large"}
        if not self._token_ok():
            return 403, {"state": "refused", "reason": "only this page may ask"}
        return None

    def _token_ok(self) -> bool:
        """The token this server put in its page, compared in constant time (as bytes: any header text compares)."""
        given = self.headers.get("X-Sentinel-Token", "").encode("latin-1", "replace")
        return hmac.compare_digest(given, self.page.chat_token.encode("ascii"))

    def _chat_hold(self) -> None:
        """Part 28: POST /chat/hold pins the newest live frame for a zoom or a scan (scene.roi). From this page only,
        as POST /chat: the same origin, token and bounded JSON body (which carries nothing); the chat service decides
        (available, live, not too often)."""
        problem = self._chat_request_problem(max_body=CHAT_MAX_BODY)
        if problem is not None:
            self._json(*problem)
            return
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        service = self.page.chat_service()
        if service is None:
            self._json(503, dict(CHAT_OFF if self.page._chat is None else CHAT_STARTING))
            return
        try:
            self._json(*service.hold())
        except Exception:  # noqa: BLE001 - never show exception text
            self._json(500, {"state": "error", "reason": "the picture could not be held"})

    def _guard_notice_seen(self) -> None:
        """Beta.2 fix15: POST /guard/notice/seen. From this page only (the same origin, token and bounded JSON body as
        POST /chat); the body's two values are checked by ``guard_notice.GuardNotice.seen``, which writes the
        acknowledgement for the guard or refuses. Nothing of this runtime changes, and no text of the body is kept."""
        problem = self._chat_request_problem(max_body=GUARD_SEEN_MAX_BODY)
        if problem is not None:
            self._json(*problem)
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        seen = self.page._guard_seen
        if seen is None:
            self._json(404, {"state": "refused", "reason": "this run has no guard notice"})
            return
        try:
            document = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            document = None
        if not isinstance(document, dict) or set(document) != {"seq", "state"}:
            self._json(400, {"state": "invalid", "reason": "seq and state are required"})
            return
        try:
            recorded = bool(seen(document["seq"], document["state"]))
        except Exception:  # noqa: BLE001 - never show exception text
            recorded = False
        self._json(200 if recorded else 409, {"state": "recorded" if recorded else "refused"})

    def _chat_picture(self, picture: str) -> None:
        """Part 28: GET /chat/picture/<id>, the pinned frame's picture for selecting a region: this page only (its
        token), never cached, and gone (404) once the pin is."""
        if not self._token_ok() or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            self._json(403, {"state": "refused", "reason": "only this page may ask"})
            return
        service = self.page.chat_service()
        try:
            jpeg = None if service is None else service.held_picture(picture)
        except Exception:  # noqa: BLE001 - never show exception text
            jpeg = None
        if jpeg is None:
            self._json(404, {"state": "picture_expired", "reason": "the held picture is gone"})
            return
        self._send(200, "image/jpeg", jpeg, extra={"Cache-Control": "no-store"})

    def _chat_poll(self, job_id: str) -> None:
        if not self._token_ok():
            self._json(403, {"state": "refused", "reason": "only this page may ask"})
            return
        service = self.page.chat_service()
        if service is None:
            self._json(404, {"state": "unknown"})
            return
        self._json(*service.poll(job_id))

    def _json(self, code: int, document: Mapping[str, Any]) -> None:
        self._send(code, "application/json", json.dumps(document).encode())

    def _host_allowed(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"{LOOPBACK_HOST}:{port}", f"localhost:{port}")

    def _send(self, code: int, kind: str, body: bytes, *, allow: str | None = None,
              extra: Mapping[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if allow is not None:
            self.send_header("Allow", allow)
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        try:
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except TimeoutError:  # a browser that stopped reading; http.server then drops the connection silently
            self.server.count("write_timeouts")  # type: ignore[attr-defined]
            raise

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - no request logging to stderr
        return
