#!/usr/bin/env python3
"""Builds the personal-beta installation archive from this branch: the tester package that is attached to an
experimental pre-release. Standard library only.

usage: python3 -B packaging/build_archive.py --out DIR [--revision N]

What goes in, and nothing else:
  - the package's own files, as committed: packaging/beta-install/ (scripts, helpers, manifests, templates, guide);
  - the application, under app/: src/sentinel (tracked files only) and the four files the memory guard runs from
    (benchmarks/runner). Every file is exactly as the accepted commit ACCEPTED has it, except the files that
    CHANGED_SINCE_ACCEPTED names (changed, or new): those are packaged as this branch has them, and the package says
    so: its name carries a modification mark, and VERSION names each one with both SHA-256 values, the reason, and
    what has and has not been run with it. A package with a changed file is never named or described as the accepted
    build;
  - LICENSE: the repository's own licence file, as committed. What the package's scripts download keeps its own
    licences and is not packaged; packaging/beta-install/THIRD_PARTY_NOTICES.md lists it;
  - SECURITY.md contains the reporting instructions from the repository at the package commit.
  - VERSION (what this package is) and SHA256SUMS (every other file in it). VERSION also names every one of the
    package's own files that differs from the previous revision's (PACKAGE_FILES_CHANGED), with both SHA-256 values
    and the reason, and every one that differs from the revision that ran for real on the reference device.
It refuses to build when the application files that differ from ACCEPTED, or the package's own files that differ from
the previous revision, are not exactly the declared ones (one more, or a declared one that does not differ), or when
anything that would be packaged has uncommitted changes. It reads no gallery, enrollment, observation, key,
credential or model file, and none can be packaged: only files that Git tracks at HEAD are read (through
`git show`), never the working directory.

Deterministic: members sorted, one owner, the packaged commit's own time, gzip without a time stamp, so the same
commit and revision always give the same archive and the same SHA-256.
"""

from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ACCEPTED = "949da67e8a172e8295528fd756aea30e703d1948"  # the accepted implementation (session 116, part 35)
PACKAGE_SOURCE = "packaging/beta-install"
SECURITY_FILE = "SECURITY.md"  # the repository's security policy, packaged at the top of the archive
LICENSE_FILE = "LICENSE"  # the repository's licence, packaged at the top of the archive
VERSION_FILE = "src/sentinel/__init__.py"  # holds the application's version string
GUARD_FILES = ("benchmarks/runner/step5_guard.py", "benchmarks/runner/operator_check.py",
               "benchmarks/runner/demo_profile.py", "benchmarks/runner/step4_criteria.py")
APP_TREE = "src/sentinel"
# Application files packaged in another form than ACCEPTED has, or that ACCEPTED does not have: path -> (what
# changed, what it has been run with). The builder refuses unless exactly these differ. An empty table means the
# package ships the accepted code only.
# Revision 10, beta.2 demo finding F1: an enrolled face recognized while bodies overlap
_OVERLAP = ("face recognition beside other people (revision 10, beta.2 demo finding F1, operator-reported): with "
            "bodies overlapping, every face result had been dropped as from before a break")
_OVERLAP_RUN_WITH = ("synthetic people through the real runtime loop on the reference device only (scripted boxes, track "
                     "numbers and faces; no camera, no model)")
_ROUTE_RUN_WITH = ("synthetic tests on the reference device only (temporary directories, synthetic files, stand-ins); "
                   "never on another device, and no run with a camera or a model has used it")
# The two files that read and judge a record. Revision 5's form of each ran once on real files; revision 10 changed
# both (a record names its features; a run of the detector alone), so the bytes packaged now have synthetic tests only.
_ROUTE_RUN_AFTER_A_REAL_RECORD = (
    "synthetic tests only (temporary directories, synthetic files, stand-ins) for the bytes packaged now, which "
    "revision 10 changed. An earlier form of this file, revision 5's, ran once on the reference device: the record "
    "of that device's own real builds was read and the route's decisions made for it by lib/admission_check.py "
    "(2026-11-15; no camera, no model loaded, no launch). Never on another device, and no run with a camera or a "
    "model has used it")
# Revision 10, which observations may notify a channel (the beta.2 fix S1/T2): the same statement for each file.
_NOTIFY_RUN_WITH = (
    "synthetic tests on the reference device only: temporary databases, synthetic observations, a stand-in notifier, "
    "and the upgrade of a synthetic database that the released v2.0.0-beta.1 code wrote. No run with a camera, a "
    "model or a notification provider has used it, and this package's launcher keeps notification channels off")
# Revision 10, the beta.2 doorway investigation (synthetic frames and tracks; temporary databases).
_ZONE_RUN_WITH = (
    "synthetic tests on the reference device only: synthetic frames and tracks on a fake clock, temporary databases. "
    "No run with a camera or a model has used it")
_ZONE_TIMING = (
    "zone timing (revision 10, beta.2 doorway investigation): while a person is measured out of a zone, the runtime "
    "measures how long until their presence there ends (gap_tolerance_s) to the ingest time of the newest frame it "
    "was given, not to the moment its step runs. Before, a step that ran more than a frame interval late (inference "
    "slower than the camera for a while) could end such a presence although the next frame continued it: the entry "
    "then came about a second later. A person the detector misses is still dropped when the track expires, timed by "
    "the runtime's own clock, as before; during a stall a presence ends when its track expires (as before when the "
    "person was last seen in the zone, up to the gap tolerance later when last seen outside it)")
_ZONE_DIAGNOSTIC = (
    "the zone diagnostic (revision 10, beta.2 doorway investigation; off unless `sentinel run --zone-overlay`, which "
    "needs --live-preview, or the launcher's --zone-overlay for one launch): each live-view picture shows the zones "
    "and their saved polygons, each person box the tracker published on that frame, the foot point the zone rule "
    "tested and what the rule did with it, drawn after scaling into the picture's own pixels from that frame's own "
    "decisions, and the last holds (where someone stood still for at least 1 s, with the outcome), to be read "
    "later; memory only and bounded; incidents, snapshots and chat are unchanged")
_DIAGNOSTIC_RUN_WITH = (
    "synthetic tests on the reference device only: synthetic frames and tracks, temporary databases, stand-ins for "
    "the camera, the detector and the memory guard; the drawer and the encoder with this device's OpenCV on synthetic "
    "pictures. No run with a camera or a model has used it")
# Revision 10, beta.2 S3, first part: the zones as the dashboard shows them (synthetic frames and boxes; a real browser).
_ZONE_VIEW = (
    "the zones as the dashboard shows them (revision 10, beta.2 S3, first part): the dashboard lists each configured "
    "zone as it is saved (its corners, the box point its rule tests, its times, enabled or disabled) and says "
    "\"Person tracking is active. No alert zones are configured.\" when there is none; once Zones is pressed above "
    "the live picture, it draws each zone, each tracked person's box and the point each zone's rule tests over the "
    "picture, with the rule's verdict in words under it. The numbers are made by the rule's own functions from the "
    "box the rule was given, and are placed by the same fractions on the picture as it is displayed (the picture's "
    "own box inside its element: a 4:3 picture in a wide window has bars beside it). Memory only and bounded; no "
    "decision, record or picture changes, and the plain /status.json is unchanged")
# Revision 10, beta.2 S3, second part: the zone editor (temporary folders; a real browser; the installed package with
# stand-ins).
_ZONE_EDITOR = (
    "the zone editor (revision 10, beta.2 S3, second part; optional): Edit zones, above the live picture, edits the "
    "zones for the next launch on the picture itself (draw a box, move it whole or move its corners by pointer, "
    "arrow keys or typed numbers, name it, enable or disable it; the whole view only by its own button). Hold this "
    "picture keeps the frame shown still while a zone is drawn, in the page's memory only, labelled as held, with "
    "that frame's own marks, until Return to live view. The draft's verdict for each "
    "tracked person is made on the device, by the zone rule's own functions, and shown under the picture. Saving "
    "needs the operator's control key, as a feature switch does. What is saved is kept in a file beside the "
    "configuration file (live.zones.json), which no program rewrites; while that file exists its zones are the ones "
    "a launch starts with, in place of the configuration file's own list, and the check and the launch say so. A "
    "zone that was not touched keeps every setting and its rule revision; from the page a zone can be disabled, not "
    "removed. A run never changes the zones it started with: the dashboard lists the zones active now and, apart "
    "from them, the zones for the next launch")
_ZONE_EDITOR_RUN_WITH = (
    "The zone editor (beta.2 S3): synthetic tests on the reference device only: temporary configuration folders; "
    "headless Chromium with a real pointer and keyboard on a synthetic 640x480 picture that changes with every "
    "frame; WebKitGTK with events sent by script (it has no input device there); and the installed package "
    "with stand-ins for the camera, the detector and the memory guard, launched three times (a zone drawn on a "
    "held frame, moved whole and saved "
    "in the first launch runs in the second: an outside pass records nothing, an entry is recorded once; disabled, "
    "it records nothing in the third). No run with a camera or a model has used it")
_ZONE_VIEW_RUN_WITH = (
    "The zones as the dashboard shows them (beta.2 S3): synthetic tests on the reference device only: synthetic "
    "frames and person boxes given to the real core, with the rule's own trace as the oracle, and headless Chromium "
    "showing a synthetic 640x480 picture in 16:9 windows of several sizes, in the focus view and at Actual size. No "
    "run with a camera or a model has used it")
# Revision 10, beta.2 incident analytics, increment 1 (synthetic observations and labelled replays; temporary databases).
_ZONE_ENTRIES = (
    "zone entries on the dashboard (revision 10, beta.2 incident analytics, increment 1): a zone rule's case states, "
    "in the dashboard's list and on its own page, what its stored rule observations say: how many qualifying entries "
    "it holds (distinct episodes: a repeated observation or an entry's end never counts as another, and two entries "
    "that share a case stay two), when each began, the measured time in the zone, and how it ended: seen leaving, "
    "still held by the running rule, or with the departure unknown and why (lost video, a reconnect, a lost track, a "
    "record that ends). A case asks for review only while nobody has acknowledged it and an entry's departure is "
    "unknown; nothing more is notified, and no incident, severity or alert is changed. Per case the latest 512 "
    "evidence rows are read without their payloads, and the payloads of its three latest entries")
_END_REASONS = (
    "what an ended presence records (revision 10, beta.2 incident analytics): the reason of an ENDED observation says "
    "\"left the zone\" only when the track was detected outside the zone. A track that was still current and not "
    "detected for longer than the gap tolerance (possible when that is shorter than the track expiry) is recorded as "
    "not detected, where it was recorded as having left; a track that expired because no frame arrived after its "
    "last detection is recorded as a video stall, where it was recorded as an expired track. When a presence ends, "
    "and which entries and incidents are recorded, are unchanged")
# Revision 10, beta.2 S11 (synthetic frames and a fake detector on a fake clock; temporary databases).
_DETECTOR_HEALTH = (
    "detector health (revision 10, beta.2 S11): a period in which person detection could not report on arriving "
    "video is kept as one health incident on the device. It opens when 10 s without a usable result (the video's "
    "offline threshold) falls within 2 min (the incident merge window), and ends after 2 min of arriving video "
    "without a failure; repeated failures and brief recoveries in between add to the same incident, and a brief "
    "failure under the grace is counted in the status only. The incident queues no alert (kept on the device), "
    "and states the measured time without a usable result. A quiet, healthy period and a period without detection "
    "therefore no longer leave the same record")
_HEALTH_RUN_WITH = (
    "synthetic tests on the reference device only: synthetic frames and a fake detector backend through the real "
    "runtime loop on a fake clock, temporary databases. No run with a camera or a model has used it")
# Revision 10, beta.2 R6 (real read-only and full volumes in an unprivileged namespace; temporary databases).
_RECORDING_HEALTH = (
    "incident recording health (revision 10, beta.2 R6): the runtime says in its own status, from what it measured "
    "and not from the database, whether incident records can be written: every write's outcome, named by a fixed "
    "cause (read-only, full, an input/output error, locked, ...); a small idle check (one commit that rewrites the "
    "database header's version with the value it has: no table, row or schema changes), at most once a minute while "
    "healthy and every 5 s while writes fail, waiting at most 100 ms for another writer; and the free space and file "
    "entries of the database's volume, low under 1 GB or 1,000 entries. When writes work again it states the "
    "measured interval, how many observations were recorded late and how many were lost, and that a time without "
    "records is not a time in which nothing happened. Beta.2 S9: observations dropped at the queue's bound are said "
    "apart from those waiting to be written, with the span of their own observation times for each interruption that "
    "lost some, every such interruption listed for the rest of the run (at most 8, and how many older ones were left "
    "out), in the status, on the dashboard, in the runtime's stop line and in the launcher's closing; counted, never "
    "turned into a number of visits")
# Revision 10, beta.2 S9 durable replay (Option A of docs/S9_R5_STORAGE_OPTIONS.md, chosen by the maintainer).
_DURABLE_QUEUE = (
    "the durable queue of waiting rule observations (revision 10, beta.2 S9, durable replay): each rule observation "
    "is committed to a small SQLite file beside the run's incident database (db/observation-spool.db: WAL, "
    "synchronous FULL, the owner's alone) before its record is attempted, and removed only once the incident "
    "database holds that very observation, so what waits while the database cannot be written, or when the process "
    "stops abruptly, is recorded at the next start, in the order it arrived, into the same run's database, once. A "
    "row holds the observation's ID, its run, its own times, its arrival number and the signal the record takes: no "
    "picture, frame, face data, credential, address or chat text. One arrival order covers what waits: memory "
    "holds its head (at most 256), the rest waits in the file alone and is read back as the head drains; one step "
    "records at most 32 within 20 ms. The file is bounded three ways (16 MiB of data pages, a PROVISIONAL limit "
    "that holds about 8,000 observations; a 4 MiB write-ahead log; and no backlog while the volume's free space is "
    "within the snapshot store's reserve), and an empty one leaves no file. While it cannot take an observation, "
    "the observation waits in memory only if a slot is free and nothing waits behind memory's part, and is "
    "otherwise dropped and counted with its time, as before; nothing is protected before it is committed, or on a "
    "volume that refuses writes. A reused ID is absorbed when identical and refused when it differs; a queued row "
    "whose ID is recorded with other content is kept and never replayed, and a row this build cannot read is passed "
    "over with the file unchanged. The queue keeps the ID of one observation its database holds, and is not "
    "replayed into a database that does not hold it. At a start, the queues that earlier runs of the same history "
    "left (the latest 20 records folders whose launch record states that history and whose data directory is a "
    "plain folder, within 5 s) are recorded into those runs' own databases, under each one's writer lock and only "
    "at this build's schema, with that run's own merge window and notification policy; nothing is delivered for "
    "them by the recovering run and no picture or enrichment is attached. Each queue and database is judged through "
    "read-only connections first: one that is busy, damaged, of another format, another run's, filled for another "
    "database or without its database is never opened for writing, stays byte for byte with its log, and is said")
_DURABLE_QUEUE_RUN_WITH = (
    "synthetic tests on the reference device only: real SQLite write locks, real process restarts with the process "
    "ended at each point of an observation's way, injected failures of the queue's file (never a real full or "
    "read-only volume), temporary stores in the launcher's layout, and the runtime loop on a fake clock; an "
    "isolated measurement of the queue beside a real incident store with synthetic visits. A process ended at "
    "once stands in for a power cut, which was never produced. No run with a camera or a model has used it")
_RECORDING_RUN_WITH = (
    "synthetic tests on the reference device only: real read-only and full volumes (a tmpfs in an unprivileged user "
    "and mount namespace), SQLite's real read-only and full errors, temporary databases, and the runtime loop on a "
    "fake clock. No run with a camera or a model has used it, and no failing storage of a real device")
_ENTRIES_RUN_WITH = (
    "synthetic tests on the reference device only: synthetic observations, frames and tracks on a fake clock, "
    "temporary databases, and labelled synthetic replays. No run with a camera or a model has used it")
# Revision 10, beta.2 E1 (synthetic people through the real runtime loop; real identity stores; no camera, no model).
_REVOCATION = (
    "a revocation takes effect during the run (revision 10, beta.2 E1): the runtime follows the sealed gallery file. "
    "At its first loop step after `identity revoke`, `purge` or another enrollment changed it, every vote and every "
    "current and retained label is dropped, face results are ignored and no face is analysed; it recognizes again "
    "only once it has loaded the gallery now on disk (on its own thread: the loop never waits), against that gallery "
    "alone, and a result sampled before that is rejected whenever it arrives. While the gallery is not loaded, or "
    "cannot be used (a wrong passphrase, a different face pipeline, nobody enrolled), nobody is shown as recognized "
    "and the dashboard says why; capture, detection, tracking, zones and incidents continue")
_REVOCATION_RUN_WITH = (
    "synthetic tests on the reference device only: synthetic people, faces and embeddings through the real runtime "
    "loop on a fake clock, with real identity stores in temporary directories (one sealed by the real helper and "
    "revoked by `sentinel identity revoke`). No run with a camera or a model has used it")
# Revision 10, beta.2 E16 (the released beta.1 code on its own store; killed processes; temporary databases).
_UPGRADE_BACKUP = (
    "a copy before an upgrade (revision 10, beta.2 E16): before a database of an earlier schema is migrated, the one "
    "path every writer opens it by (`sentinel run`, `sentinel incident ack`) makes a copy of it that only its owner "
    "can read, with SQLite's online backup, under the writer lock, committed records still in the write-ahead log "
    "included, and verifies it (integrity and foreign-key checks, its schema version, its content against the "
    "database's); it is kept beside the database in upgrade-backups/ with a record of its checksums. Without a "
    "verified copy nothing is migrated and the command says why. A verified copy is never overwritten: an "
    "interrupted migration leaves it, the next attempt keeps it when the database is unchanged and makes a fresh "
    "one beside it when the database changed meanwhile. A command that stops after the upgrade (an acknowledgement "
    "refused for its incident, a run refused or interrupted during its start) says that the database was upgraded "
    "and names the copy, and after an upgrade interrupted once some migrations had committed the earlier build's "
    "copy is named too. A data directory that can be written but not read is refused before anything is made, "
    "saying to give one's own user read permission on it: the copy's entry in it is made durable by a sync of the "
    "directory, which is kept")
_UPGRADE_BACKUP_RUN_WITH = (
    "synthetic tests on the reference device only: the store the released v2.0.0-beta.1 wrote, the released beta.1 "
    "code (the tag's, in its own process) writing to it and reading the restored copy, this build's process killed at "
    "chosen points of the upgrade, temporary directories. No real installation's database has been upgraded by it")
CHANGED_SINCE_ACCEPTED = {
    "src/sentinel/config.py": (
        "notification request timeout (revision 10, beta.2 E10). The YAML loader checks the effective timeout "
        "against half the worker lease, including the default of 10 seconds. It accepts equality and reports "
        "an excessive timeout at notifications.request_timeout_s. Revision 10 (beta.2 S3): " + _ZONE_EDITOR + "; "
        "this file names that file, reads it for a run and for the check of what a run would start (a file this "
        "build cannot use stops both, naming it; the probes and the identity commands do not read it), composes a "
        "list from the editor's request and writes it: one writer at a time, only what the next launch's own reader "
        "reads back, atomically, mode 0600, in a folder that is the user's own",
        "offline YAML loader tests on Python 3.10 and 3.12 with temporary files, plus delivery tests with a fake "
        "provider. " + _ZONE_EDITOR_RUN_WITH,
    ),
    "benchmarks/runner/step5_guard.py": (
        "process ownership in the memory guard (session 116, part 40): after a run it signals only processes that "
        "descend from it, by number and start time through a process handle; another llama-server of the same user "
        "is reported and never signalled; memory limits and shutdown deadlines are unchanged. Explicit --until-stopped keeps strict monitoring active without a clock stop. Revision 10 adds two readiness "
        "requirements beside the accepted ones, which are unchanged: core (the detector loaded and the tracker was "
        "built, on the substream, with no face recognition, scene server or chat started) and core_chat (the same "
        "with the scene server ready and chat available as a validation run)",
        "synthetic and stand-in-process tests on the reference device only; no guarded run with a camera or a model "
        "has used this guard"),
    "src/sentinel/device_artifacts.py": (
        "a new file (session 116, part 41), the device-artifacts route: reads a record of the tester's own detector "
        "engine, llama.cpp build and model files, strictly; refuses a record that is malformed, that claims more "
        "than 'pending' for resource validation, or whose built files were not made by the package's own steps with "
        "the pinned source, options and tools; it admits nothing and measures nothing. Revision 10: a record names "
        "the features it was made for (schema 2: core, face, chat) and holds exactly their files, so core "
        "monitoring's record is the detector engine alone; a run that asks for a feature the record does not name "
        "is refused; a schema-1 record is read as before, as the full profile's", _ROUTE_RUN_AFTER_A_REAL_RECORD),
    "src/sentinel/demo_runtime.py": (
        "the device-artifacts route (session 116, part 41): only with a record, and only in a --face-validation run, "
        "the engine, the llama.cpp build, the model files and the face weights are compared with the device's own "
        "record instead of the reference device's records, by the same startup rule; every other admission rule, "
        "the configuration checks against the accepted profile and the memory policy are unchanged; the starting "
        "line then says that resource validation is pending. Without a record nothing differs. Revision 10: a "
        "record is also accepted for a run of the detector and tracker alone (core monitoring: no face, scene or "
        "chat) and for scene analysis with chat as a --chat-validation run without face recognition, and never "
        "for a feature the record does not name; a face validation run on a schema-1 record starts as before. "
        "Revision 10 (beta.2 doorway): " + _ZONE_DIAGNOSTIC + "; this file records the decisions per frame and hands "
        "the live view each frame once its decisions exist. Without the option nothing differs. Revision 10 (beta.2 "
        "incident analytics): the runtime's status snapshot carries what the zone rules hold now (the presences that "
        "entered and have not ended, at most 16, and the frame time decided up to) for the status page's zone "
        "entries; it is not part of the status document. Also " + _DETECTOR_HEALTH + ": this file feeds the rule "
        "the frames the detector was asked about, records its observations as incidents are recorded, records an "
        "open period at the stop, and reports components.detector.health once a frame has failed. Also "
        + _RECORDING_HEALTH + ": this file reports each write's outcome, runs the idle check, publishes "
        "components.incidents.recording and .volume, and refuses to start, by a fixed label, on a database it "
        "cannot open for writing instead of ending with a traceback. Revision 10 (beta.2 P1/E26, the stop after "
        "Ctrl-C): request_stop sets a plain flag before it takes any lock and returns at once when it finds it "
        "set, so a second stop signal handled inside the first no longer waits forever on the stop event's "
        "lock; a single stop request is unchanged. Revision 10 (beta.2 demo finding F2): the status's face rows and "
        "chat's occupants view are ordered known people first (sentinel/face_rows.py) before their bound of 8 full "
        "rows, and every other track is listed after them with only what its badge needs (live.faces_more). "
        "Revision 10 (beta.2 E1): " + _REVOCATION + "; this file asks the follower at the start of every loop step, "
        "publishes the cleared state at once, and reports the gallery in effect in the status once it changed. "
        "Revision 10 (beta.2 E16): a run that upgraded an earlier build's database names the copy made first in its "
        "starting record (database_upgrade), and does not start when no verified copy could be made. Revision 10 "
        "(beta.2 S3): " + _ZONE_VIEW + "; this file keeps, for each frame the tracker processed, the people it "
        "published (the last 64 frames, at most 12 people each), for the status page to read",
        _ROUTE_RUN_AFTER_A_REAL_RECORD + ". " + _ZONE_VIEW_RUN_WITH),
    "src/sentinel/face_rows.py": (
        "a new file (revision 10, beta.2 demo finding F2): the Recognition rows' order, decided as the dashboard "
        "decides a row's badge: a current known match, then a retained one, then everyone else, each by stream epoch "
        "and track number; standard library only", _OVERLAP_RUN_WITH),
    "src/sentinel/cli.py": (
        "the device-artifacts route (session 116, part 41): the option --device-artifacts FILE of `sentinel run`, "
        "refused without --face --face-validation and for a record that cannot be read; the detector is then given "
        "the recorded engine's SHA-256 as its pin. Without the option the command decides as before, with one "
        "difference in how it is typed: the abbreviation --d, which used to select --data-dir, is now ambiguous. "
        "Revision 10: the option is also taken for a run of the detector alone and for --scene --chat "
        "--chat-validation without --face. Revision 10 (beta.2 phase 2) adds the option --earlier-runs DIR (it needs "
        "the status page, and a data directory DIR/<run>/<folder>): the status page also shows the incidents of the "
        "installation's earlier runs; without it the command decides as before, with one more difference in how "
        "it is typed: the abbreviation --e, which used to select --engine, is now ambiguous. Revision 10 (beta.2 "
        "doorway) adds the option --zone-overlay, " + _ZONE_DIAGNOSTIC + "; without it the command decides as before. "
        "Revision 10 (beta.2 P1/E26): the track probe's signal handler (with --preview) asks for the stop once and "
        "returns at once on a second signal, which no longer waits forever on the stop event's lock. Revision 10 "
        "(beta.2 E21): --face-capture-raw with a plain name writes the identity folder's raw-captures/NAME. Revision "
        "10 (beta.2 E16): `sentinel incident ack` names the copy made before it upgraded an earlier build's database, "
        "and refuses, changing nothing, when no verified copy could be made. Revision 10 (beta.2 R7): `sentinel run --earlier-runs` reads the earlier runs of its own history only: validation runs' for a run with --face-validation or --chat-validation, monitoring runs' for every other. "
        "Revision 10 (beta.2 S3): `sentinel run` gives the status page the runtime's zones (" + _ZONE_VIEW + "). "
        "Also " + _ZONE_EDITOR + "; `sentinel run` and `sentinel config validate` read the saved zones, and the "
        "latter says in a line of its own when the zones come from that file",
        _ROUTE_RUN_WITH + ". " + _ZONE_VIEW_RUN_WITH + ". " + _ZONE_EDITOR_RUN_WITH),
    VERSION_FILE: (
        "the version string only. This beta.2 archive uses 2.0.0b2, while the accepted build uses 2.0.0a2. "
        "`sentinel --version` prints it. The identity used for chat qualification includes this file. "
        "Changing the version requires new qualification evidence",
        "the package's tests only; no run on any device with a camera or a model has used it"),
    "src/sentinel/web/dashboard.css": (
        "the dashboard's stylesheet, for " + _ZONE_VIEW + ". This file adds the rules of that list and of the layer "
        "drawn over the live picture (shown only while Zones is pressed or the editor is open; the picture's own "
        "pixels are never changed). Also " + _ZONE_EDITOR + "; this file adds the editor's rules (its panel, the "
        "draft's own line, the corner handles, the shape a zone is moved by, a held picture at full strength). "
        "Nothing else: every other rule is the accepted commit's",
        _ZONE_VIEW_RUN_WITH + ". " + _ZONE_EDITOR_RUN_WITH),
    "src/sentinel/web/dashboard.js": (
        "the Ask panel's conversation on the dashboard (session 116, part 52): the scroll event of a scroll that "
        "the page made itself is no longer taken for the reader's own scrolling. Before, when the conversation's "
        "list was resized before that event arrived (a window being resized) in a browser that does not keep the "
        "view in place itself, the view could stop following the newest exchange: its question was left above the "
        "view, or the view stayed behind. Revision 10: an incident's preview shows the observation that opened the "
        "incident (the server's), not the first entry among the latest rows shown, which for a case with more rows "
        "than shown was a later entry, and the incident filters count this run's list only, not the earlier runs' "
        "incidents listed below it. Revision 10 (beta.2 S3): " + _ZONE_VIEW + "; this file lays a layer over the "
        "picture's own box, measured again whenever the picture, its frame or the window changes size, and places "
        "the server's numbers in it; it derives none, and it asks for a picture's marks only while Zones is pressed "
        "or the editor is open. Also " + _ZONE_EDITOR + "; this file is the editor: it keeps the draft, sends it with "
        "each picture's request, shows only the verdicts the device made for the draft as it is now, holds a picture "
        "(asking for none meanwhile, and asking the device for that frame's marks again at each change of the draft), "
        "moves a zone whole within the picture, and sends the save with the unlocked operator's key. "
        "Nothing else of the page is changed: its other texts, style, controls, updates and every other rule of the "
        "conversation's scrolling are the accepted commit's",
        "browser tests on the reference device only (headless Chromium with its own scroll anchoring switched off "
        "for the list, synthetic data; for the preview, a synthetic case joined more times than its page shows); "
        "not run in a browser that has no scroll anchoring, and no run with a camera or a model has used it. "
        "Revision 10 (beta.2 demo finding F3, operator-reported): while a question is being written (the box "
        "focused, or a draft in it while in view), an update never moves the question box in the window: what grows "
        "above it is followed by the page's own scroll in the same task, what would shrink above it keeps its height "
        "while the question is being written; tested in headless Chromium and in WebKitGTK 2.52 (headless Weston) at a "
        "desktop and a phone width, with synthetic status rows. " + _ZONE_VIEW_RUN_WITH + ". " + _ZONE_EDITOR_RUN_WITH),
    "src/sentinel/incidents/signals.py": (
        "which observations may notify a channel (revision 10, S1/T2): every incident signal now says so itself "
        "(notifiable, with no default). A confirmed track's zone observation may; the scene model's own unconfirmed "
        "fire/smoke candidate may not, unless an independent fire detector agreed, and none exists. Nothing else of "
        "a signal is changed", _NOTIFY_RUN_WITH),
    "src/sentinel/incidents/service.py": (
        "which observations may notify a channel (revision 10, S1/T2): outbox rows are queued only for evidence that "
        "may notify, both when an incident opens and when its severity rises, and the incident records the highest "
        "severity such evidence supported (notifiable_severity). An advisory that no detector confirmed still opens, "
        "joins and raises the incident shown on the device, and queues nothing. The first notice of an incident "
        "that an earlier build had already queued an \"opened\" alert for is queued as \"opened-<severity>\", so "
        "that it is not dropped as a repeat. Severity thresholds, deduplication and the lifecycle are unchanged. "
        "Correlation changes in one way (revision 10, E22): an entry observed under another rule revision of the "
        "same zone, after the zone was edited, opens a linked successor incident instead of joining the incident of "
        "the earlier definition; only the latest incident with the key (the one recorded last, whatever the wall "
        "clock says) is a candidate, so a revert never takes up an earlier incident, even after the latest was "
        "resolved or dismissed; entries of one revision follow the merge window as before, and the stored "
        "correlation key is unchanged", _NOTIFY_RUN_WITH),
    "src/sentinel/storage/database.py": (
        "incident database schema 4 (revision 10, S1/T2): incidents.notifiable_severity and outbox.withdrawn. The "
        "upgrade withdraws the alerts that an earlier build queued for a scene-model-only advisory and that were "
        "still waiting or in flight: marked, never deleted, attempts kept, an in-flight one also flagged ambiguous. "
        "Sent and dead rows and every delivery attempt stay as they were. Earlier builds refuse a schema-4 "
        "database, as they refuse every newer schema. Schema 5 (revision 10, beta.2 R10): three indexes on incidents, "
        "for the orders incidents are listed in (the dashboard's newest incidents, an incident's linked ones, the "
        "latest incident of a rule and zone when an observation is recorded), so those reads no longer sort the "
        "whole history; indexes only, no row changes, in one transaction; a schema-4 build then refuses the "
        "database for writing, as it refuses every newer schema, and the pages read it as before. Also "
        + _RECORDING_HEALTH + ": a write transaction rolls back only while one is still open, so a full or failing "
        "volume is reported as such and no longer hidden behind \"no transaction is active\", and it takes an "
        "optional shorter wait for another writer (the idle check's). Also " + _UPGRADE_BACKUP + "; this file asks "
        "for the copy before it migrates and reports the upgrade to its caller", _NOTIFY_RUN_WITH),
    "src/sentinel/storage/backup.py": (
        "a new file: " + _UPGRADE_BACKUP, _UPGRADE_BACKUP_RUN_WITH),
    "src/sentinel/alerts/outbox.py": (
        "which observations may notify a channel (revision 10, S1/T2): a message states the severity that evidence "
        "which may notify supports, an \"opened-<severity>\" alert reads as an opening, and an operator's retry no "
        "longer revives a withdrawn row, a row of an incident that has no such evidence, or an earlier build's "
        "opening that \"opened-<severity>\" superseded. Leasing, retries, backoff and dead-lettering are unchanged",
        _NOTIFY_RUN_WITH),
    "src/sentinel/status_page.py": (
        "which observations may notify a channel (revision 10, S1/T2): the dashboard shows a withdrawn alert as "
        "withdrawn, not failed, counts it apart, and says on an incident's page when the incident is kept on the "
        "device. It still reads a database of an earlier schema without migrating it. An incident's page also names "
        "the rule revision its evidence was observed under (revision 10, E22). With `sentinel run --earlier-runs` "
        "(revision 10, beta.2 phase 2; the launcher passes it), the dashboard also lists the latest incidents of the "
        "installation's earlier runs, read only and apart from this run's, and opens their pages; every incident's "
        "page then names the run that recorded it; a case of any earlier run opens, and a run whose records cannot "
        "be read is named (beta.2 R7: read again when only its permission or owner changed, either way). An earlier "
        "run's database is only read, so that the folder of a run that stopped "
        "cleanly does not change, and the plain /status.json is unchanged. An incident's page names as its opening "
        "observation the incident's first evidence row, not the first entry among the latest rows shown (for a "
        "case with more rows than shown, that was a later entry). Also " + _ZONE_ENTRIES + ": this file reads them "
        "with each case (the runtime's status before the database), words them, and carries them in /status.json as "
        "counts, times and fixed labels (incidents.recent[].entries, incidents.zones, incidents.review); a case "
        "that is not a zone rule's, and a page that lists none, are as before. Also " + _DETECTOR_HEALTH + ": this "
        "file reads a health case with the runtime's status, words it in the list, on the case's page and in the "
        "health panel, and carries it as counts, times and fixed labels (incidents.recent[].health). Also "
        + _RECORDING_HEALTH + ": this file shows the runtime's own recording notes in the incidents panel, and says "
        "that the records could not be read, instead of \"No incidents recorded.\", when its database read fails. "
        "Revision 10 (beta.2 demo finding F1): the Recognition panel words a crossing of another detection and a "
        "cleared ambiguous face ownership."
        " Revision 10 (beta.2 demo finding F2): the Recognition panel lists current known matches first, "
        "retained ones next, then everyone else, each by stream epoch and track number, by the badge each row is "
        "drawn with (sentinel/face_rows.py), and lists every track past the full rows briefly in the same order."
        " Also, when the enrollment changed during the run (revision 10, beta.2 E1), the Recognition panel says that "
        "recognition is paused, why, and lists nobody. Nothing else of the page is changed; and (beta.2 R7) each run lists and opens only the earlier runs of its own history: a run with face recognition or visual chat (their validation runs) only validation runs, every other run only monitoring runs, as each run's launch record says (launch.txt, history=; for an earlier revision's run, what that record already says); a folder without one is read as before, and the copies made before an upgrade are never read as a run. "
        "Revision 10 (beta.2 S3): " + _ZONE_VIEW + "; this file words the list, carries the configured zones in the "
        "page's own documents (zones; never the plain /status.json), and gives a live picture its marks in a header "
        "(X-Zone-Marks, at most 8000 characters) only when the page asks for them (zones=1). Also " + _ZONE_EDITOR + "; "
        "this file serves the editor, reads what the next launch would start with, makes a picture's marks for the "
        "draft its request carries, makes a held frame's marks for the draft from the boxes the page sends back "
        "(POST /zones/preview: this page only; it computes, and keeps nothing), and takes the save (POST /zones: this "
        "page and the operator's key, as a feature change; nothing of a request is echoed)",
        _NOTIFY_RUN_WITH + ". " + _ZONE_VIEW_RUN_WITH + ". " + _ZONE_EDITOR_RUN_WITH),
    "src/sentinel/chat_evidence.py": (
        "which observations may notify a channel (revision 10, S1/T2): chat's recorded-fact answer about alerts "
        "names a withdrawn alert as withdrawn, not failed. It still reads a database of an earlier schema. With "
        "the launcher's one database per launch (revision 10, beta.2 phase 2), that answer covers this run only, "
        "from its start, and says so",
        _NOTIFY_RUN_WITH),
    "src/sentinel/rules/zones.py": (
        _ZONE_TIMING + ": this file documents it; the rule's own logic is unchanged. Also " + _ZONE_DIAGNOSTIC
        + ": given a list, the rule appends each of its decisions to it, beside its logic, which decides exactly as "
        "without one. Also " + _END_REASONS + "; and the rule lists the presences it holds (entered, not ended) "
        "and the frame time it has decided up to, for the dashboard's zone entries", _ZONE_RUN_WITH),
    "src/sentinel/runtime.py": (
        _ZONE_TIMING + ": this file passes that time to the zone rules. Also, only when the runtime asks for it, "
        + _ZONE_DIAGNOSTIC + ": this file collects each step's decisions. Also, for the dashboard's zone entries "
        "(revision 10, beta.2 incident analytics), it hands the runtime the presences the zone rules hold. Also "
        + _OVERLAP + ": where a continuity monitor runs (track retention, the continuity rule), a face result that "
        "finds a person's face ownership ambiguous clears that track's identity as a break does. Also "
        + _REVOCATION + "; this file puts the loaded gallery in effect and rejects a face result for a frame from "
        "before that moment. Nothing else is changed", _OVERLAP_RUN_WITH),
    "src/sentinel/identity/continuity.py": (
        _OVERLAP + ": overlapping boxes alone are no break; two overlapping tracks break where their numbers could "
        "have changed hands (their boxes taken the other way round fit their previous boxes at least as well) or "
        "where they have passed each other (the side one lies on of the other, outside a dead zone of a quarter of "
        "the narrower box's width); gap and jump are unchanged", _OVERLAP_RUN_WITH),
    "src/sentinel/identity/state.py": (
        _OVERLAP + ": the resolver keeps each track's latest break with the words its row shows, and clears a track "
        "whose face ownership a result found ambiguous exactly as at a break (only where a continuity monitor runs); "
        "thresholds, confirmations, expiry and the decision of a vote are unchanged. Also " + _REVOCATION
        + "; the resolver takes the gallery now in effect and forgets what it held", _OVERLAP_RUN_WITH),
    "src/sentinel/identity/retention.py": (
        _OVERLAP + ": a crossing ends an association (continuity_crossing) where any overlap did (continuity_overlap); "
        "every other rule is unchanged", _OVERLAP_RUN_WITH),
    "src/sentinel/identity/experiment.py": (
        "the diagnostic raw capture (revision 10, beta.2 E21): `--face-capture-raw NAME`, a plain name, writes "
        "<identity dir>/raw-captures/NAME, readable by its owner only, made on first use, which uninstall "
        "--delete-data lists and "
        "deletes; a path writes where it names, as before. Also " + _REVOCATION + "; an enrollment experiment "
        "under way (validation runs) discards the faces it collected and writes nothing at the stop, and such a "
        "run recognizes nobody for its remainder", _ROUTE_RUN_WITH),
    "src/sentinel/identity/follow.py": (
        "a new file: " + _REVOCATION + "; this file notices that the gallery file is no longer the one in effect "
        "(one lstat at each loop step) and loads the one now on disk on its own thread, again every 15 s while it "
        "cannot be read", _REVOCATION_RUN_WITH),
    "src/sentinel/identity/gallery.py": (
        _REVOCATION + "; this file gains the gallery file's fingerprint (its device, inode, size and times, read "
        "without opening it). Sealing, enrollment, revoke, purge and the audit log are unchanged",
        _REVOCATION_RUN_WITH),
    "src/sentinel/media/health.py": (
        _ZONE_TIMING + ": this file names the newest frame it was given, read by the runtime for that. Nothing else "
        "is changed", _ZONE_RUN_WITH),
    "src/sentinel/zone_overlay.py": (
        "a new file: " + _ZONE_DIAGNOSTIC + ". It keeps the decisions of the last 64 frames, the foot points of "
        "each hold in progress (at most 600) and the last 8 holds (numbers and fixed labels), plans the marks and "
        "text of a picture, and draws them with OpenCV only when a picture is made. It words the zone rule's reason "
        "for a dwell that a video stall reset (revision 10, beta.2 incident analytics). Revision 10 (beta.2 S3): "
        + _ZONE_VIEW + "; this file makes those numbers (the zones as saved; per frame, each published box with the "
        "point each enabled zone's rule tests and whether it is in the zone), without the diagnostic and without "
        "OpenCV; for the zone editor it makes the same numbers for a draft list of zones, which no rule of the run "
        "holds, and for the boxes of a frame the page holds",
        _DIAGNOSTIC_RUN_WITH + ". " + _ZONE_VIEW_RUN_WITH + ". " + _ZONE_EDITOR_RUN_WITH),
    "src/sentinel/incidents/entries.py": (
        "a new file: " + _ZONE_ENTRIES + ". This file derives those facts from the incident database, read only, "
        "and from what the running zone rules hold", _ENTRIES_RUN_WITH),
    "src/sentinel/rules/detector_health.py": (
        "a new file: " + _DETECTOR_HEALTH + ". This file is the rule: it measures stretches of frame time without a "
        "usable result on the monotonic clock of one boot, decides the periods, and keeps bounded state (one period "
        "and the latest brief failures)", _HEALTH_RUN_WITH),
    "src/sentinel/incidents/health.py": (
        "a new file: " + _DETECTOR_HEALTH + ". This file turns the rule's observations into incident signals of kind "
        "health.detector that may not notify, and reads a stored health case back, read only, with its wording",
        _HEALTH_RUN_WITH),
    "src/sentinel/storage/write_health.py": (
        "a new file: " + _RECORDING_HEALTH + ". This file keeps the outcomes, the idle check, the volume's headroom "
        "and the interruptions in memory (bounded), and words them for the status and the page", _RECORDING_RUN_WITH),
    "src/sentinel/live_preview.py": (
        _ZONE_DIAGNOSTIC + ": only when the runtime gives it a drawing for each frame, the live view asks the encoder "
        "to draw it, and makes no picture for a frame without its own decisions. Without it nothing differs",
        _DIAGNOSTIC_RUN_WITH),
    "src/sentinel/media/jpeg.py": (
        _ZONE_DIAGNOSTIC + ": only when it is given a drawing, the device encoder draws it into the picture after "
        "scaling, always on a copy in colour; the frame itself is never written. Without it nothing differs",
        _DIAGNOSTIC_RUN_WITH),
}
# The package's own files (under PACKAGE_SOURCE) that differ from the previous revision's, or that it did not have:
# path -> what changed. The builder refuses unless exactly these differ from PREVIOUS_PACKAGE_COMMIT.
# Revision 9: the archive of the pre-release v2.0.0-beta.1 (built from this commit; the tag's packaged paths equal it).
PREVIOUS_PACKAGE_COMMIT = "5a1238a10d764b54a184969734715298338bf43d"
PREVIOUS_PACKAGE_NAME = "sentinel-personal-beta-949da67-mod960fcc3-r9"
# The one revision that ran for real (the camera-free rehearsal on the reference device, 2026-11-13 to 2026-11-15).
# VERSION names every file of the package that differs from it: those files have real-device evidence from nobody.
REAL_EVIDENCE_PACKAGE_COMMIT = "34809141654f4d7729e72cb6a5ce0eb6fadf1125"
REAL_EVIDENCE_PACKAGE_NAME = "sentinel-personal-beta-949da67-mod79c18d4-r5"
# Revision 10, enrollment-free core monitoring (beta.2 P1/E26/O2/O1): the same statement for each launcher file.
# Beta.2 S9, durable replay: each changed file's own part of it, added to its reason and to what it was run with
for _path, _part in (
    ("src/sentinel/demo_runtime.py",
     "this file commits each observation to the queue before its record, keeps memory to the head of the arrival "
     "order, removes a row once it is recorded, publishes the queue's state in the status and the stop summary, and "
     "opens the queue and the recovery of earlier runs when a run is assembled"),
    ("src/sentinel/cli.py",
     "this file gives the run the catalog of its own history's earlier runs (the one its dashboard lists), whose "
     "queues the start records"),
    ("src/sentinel/incidents/service.py",
     "this file says, for an observation found already stored, whether what is stored under its ID is that "
     "observation (its evidence row equals it), read inside the same transaction; nothing else of a record changes"),
    ("src/sentinel/storage/database.py",
     "this file can open a database without upgrading it (a database of any schema but this build's is then refused "
     "as it is: no copy, no migration), which the recovery of an earlier run's queue uses"),
    ("src/sentinel/status_page.py",
     "this file shows the queue's notes and the earlier runs' recovery in the incidents panel, and says where what "
     "waits is (committed to the queue file, or in memory only)"),
    ("src/sentinel/storage/write_health.py",
     "this file words what waits by where it waits when the run has a queue"),
):
    _reason, _run_with = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (f"{_reason}. Also {_DURABLE_QUEUE}; {_part}",
                                     f"{_run_with}. {_DURABLE_QUEUE_RUN_WITH}")
CHANGED_SINCE_ACCEPTED["src/sentinel/storage/spool.py"] = (
    "a new file: " + _DURABLE_QUEUE + ". This file is the queue's file: its format, its three bounds, the reused "
    "ID's rule, the rows kept out of the replay, and its words for the dashboard", _DURABLE_QUEUE_RUN_WITH)
CHANGED_SINCE_ACCEPTED["src/sentinel/incidents/recovery.py"] = (
    "a new file: " + _DURABLE_QUEUE + ". This file is the recovery of earlier runs' queues at a start, and its words "
    "for the dashboard", _DURABLE_QUEUE_RUN_WITH)
_CORE_RUN_WITH = ("offline only: the package's tests with temporary directories, synthetic files and stand-ins for the "
                  "runtime, the memory guard and the camera. No launch, on any device, has used it")
PACKAGE_FILES_CHANGED = {
    "QUICKSTART.md": "revision 10, in development and not released: core monitoring is what a new installation "
                     "starts, with no enrollment, passphrase or optional model; the two optional features, each by "
                     "itself; the read-only Ready state with every reading and the one that limits, the bounded "
                     "wait, the lighter profile offered only once validated, and the headless preparation as a step "
                     "of its own (prepare-headless.sh, beta.2 O2); a record that "
                     "names its features; twenty-three application files differ from the accepted build; "
                     "this revision's name in the two lines that check and unpack the archive; after a stop and a "
                     "new launch, the dashboard lists the earlier runs' incidents and each incident's page names its "
                     "run, and lost video shows as Degraded and OFFLINE; an incident's page and preview show the "
                     "observation that opened it; zone timing; the zone diagnostic, for one launch "
                     "(--zone-overlay); the zone entries a case states on the dashboard, and what an ended presence "
                     "records; detector health; incident recording health; the notification timeout; revision 10 changes twenty-two "
                     "application files. The reporting section links to the security policy included in the package. "
                     "Validation runs' cases are kept apart from core monitoring's history, and the copies made "
                     "before an upgrade are never listed (beta.2 R7). The dashboard lists the zones a run started "
                     "with, says so when there is none, and Zones draws them and the point tested over the live "
                     "picture (beta.2 S3); Edit zones draws and saves zones for the next launch, kept in "
                     "live.zones.json beside live.yaml (beta.2 S3). "
                     "Uninstall's two data choices: the data kept by default, or deleted with --delete-data after a "
                     "preview and DELETE typed, without python3-cryptography; purge needs no python3-cryptography",
    "README.md": "what revisions 6 to 10 changed: revision 10 is in development, not released; a launch never "
                 "prepares memory, and visual chat's headless session is a step of its own (prepare-headless.sh); a new installation "
                 "is core monitoring and needs no enrollment; which steps an optional feature adds; twenty-two "
                 "application files changed in revision 10 (twenty-three since the accepted build), checked with synthetic "
                 "tests only; a zone edit takes effect at the next launch, and the next launch's dashboard lists the "
                 "earlier runs' incidents; zone timing while a person is measured out of a zone; the opt-in zone "
                 "diagnostic with its holds; a zone rule's case states its entries on the dashboard. The reporting "
                 "section links to the security policy included in the package. The steps table names uninstall's "
                 "second data choice, --delete-data. Section 9 describes the durable queue of waiting rule "
                 "observations (beta.2 S9): what it protects, its bounds, the fallback to memory, and what the "
                 "dashboard and the closing say",
    "start.sh": "a launch starts what the configuration enables: core monitoring always, face recognition and "
                "visual chat each only with its adapter. Core monitoring needs the detector engine alone: no "
                "enrollment, passphrase, face weights, llama.cpp build or scene model is looked for, and the guard "
                "is told to require a loaded detector (core) instead of face and chat. Before START nothing is "
                "closed, stopped or dropped for a launch without visual chat: memory is read, a shortage is said "
                "with a bounded, cancellable wait and a fresh reading, a lighter launch is offered only for the "
                "operator to choose, and memory is read again immediately before the camera is opened; a reading "
                "that cannot be understood (a figure missing or not a whole number of kB, a total of zero or below "
                "what is free) is never a pass. An interrupt or a lost terminal before that ends the launch with "
                "nothing started. Beta.2 O2: no launch prepares memory any more, with visual chat neither: the "
                "accepted launcher's CLOSE (a list of programs closed by name) and PREPARE (the desktop stopped, the "
                "page cache dropped, sudo) are gone. NOT READY lists every reading with what the launch needs and "
                "marks the one that limits it; visual chat's three memory figures are unchanged, and it needs a "
                "headless session: an active desktop is named as its own blocker, with no wait offered for it and "
                "the separate step for it named (prepare-headless.sh). A lighter profile is offered only when "
                "manifest/profiles.json records it as validated for the target hardware and a fresh reading fits "
                "what it was validated with and the guard's own start conditions; it says what it starts and what "
                "it leaves out, the operator types LIGHTER, and it is judged again when chosen and after START. No "
                "lighter profile is validated in this revision, so none is offered. The launch "
                "passes the folder of all launches' records (--earlier-runs), so that the dashboard lists the "
                "incidents of earlier runs and each incident's page names its run; the closing records line says so. "
                "Beta.2 R7: launch.txt says which history the run belongs to (history=monitoring for core monitoring "
                "alone, history=validation with face recognition or visual chat), and the closing records line says "
                "which later launches list its incidents. "
                "The option --zone-overlay asks for the zone diagnostic for that launch only (check.sh takes it too): "
                "the launch says so before START and launch.txt records it; without it nothing differs. "
                "Beta.2 S3: the check and the launch say how many zones are enabled, say when no zone can alert "
                "because none is enabled, and say when the zones are read from the dashboard's saved file "
                "(live.zones.json); launch.txt records the counts and the source. Beta.2 E1: an enrollment "
                "changed during a launch with face recognition by the identity commands alone (revoke, purge, enroll: "
                "the audit log grew by their lines only, and no permission in the identity folder changed) is said as "
                "such and leaves a clean run's exit at 0; any other change is still CHANGED and fails it. The closing reminder of a desktop stopped by the headless "
                "step counts an interrupted stop too, and is said only while the desktop is not running. Beta.2 S9: "
                "the closing says, from the runtime's own stop line, how many rule observations were not recorded "
                "(those waiting in memory at the stop apart from those dropped at the queue's bound, and for each "
                "interruption that lost some, when and the span of their observation times); launch.txt records the "
                "count. Beta.2 S9, durable replay: the closing also says, from the runtime's own starting and stop "
                "lines, how many observations stayed committed to the run's queue file at the stop (not lost), rows "
                "kept and never replayed, a run that had no queue, and what the start recorded of earlier runs' "
                "queues or left in them; launch.txt records each count",
    "check.sh": "its description only: what the check covers for each feature (start.sh makes the checks), and "
                "the option --zone-overlay",
    "configure.sh": "its description only: paths are shown by the feature that needs them (lib/beta.py)",
    "fetch-assets.sh": "downloads the files of the features asked for: by default the detector weights alone (core "
                       "monitoring); --features face, chat or both adds an optional feature's files; one selection "
                       "at a time (--features or --only), extra arguments are refused, also after an empty one",
    "record-artifacts.sh": "the record is made for the features the configuration enables, and names them: for core "
                           "monitoring the detector engine alone",
    "install.sh": "the closing text only: a new installation is core monitoring, the steps it needs, and what each "
                  "optional feature adds; installation itself is unchanged",
    "templates/live.yaml": "the configuration written into a new data directory is core monitoring: no adapter, "
                           "the substream, zones explained (an edit takes effect at the next launch, and earlier "
                           "runs' incidents stay listed); the two optional features' lines are there as comments. "
                           "An existing configuration is never overwritten and keeps what it enables. Beta.2 S3: "
                           "its comments say that zones can also be drawn on the dashboard, where they are kept "
                           "(live.zones.json, beside it) and that they then take the place of its own list",
    "lib/beta.py": "assets by feature: verify-assets and fetch-assets take --features and leave the files of a "
                   "feature that is not selected alone; configure shows each path under the feature that needs it "
                   "and no longer tells a core user to enroll. Uninstall's two data choices (beta.2 P3, E14): by "
                   "default the data directory is kept and its place is shown, with the other choice named; "
                   "--delete-data lists every item of Sentinel's in it and everything it keeps, deletes only when "
                   "DELETE is typed, finds the items by location and reads or decrypts nothing (no Python "
                   "environment, no python3-cryptography), looks at every location again and reports by name what "
                   "is left, keeping the app until nothing is; a record in the prefix lets the same command finish an "
                   "interrupted deletion, and install refuses until it is finished or declined; --preview changes "
                   "nothing. Revision 10 (beta.2 E21): it also lists and deletes the diagnostic raw embedding captures "
                   "in the identity folder's raw-captures/ (the sealed capture and its interrupted write's temporary "
                   "file in each capture's folder), keeps anything else there, and follows no link. Beta.2 S3: the "
                   "zones saved from the dashboard (config/live.zones.json, and an interrupted save's temporary "
                   "file) are listed and deleted with the configuration. Beta.2 O2: the headless preparation's "
                   "record (observe/headless-preparation.txt) is listed and deleted with the run records. Beta.2 E1: "
                   "enrollment-change tells start.sh whether an enrollment that changed during a face launch was "
                   "changed by the identity commands alone",
    "uninstall.sh": "its description and options only: the two data choices (--delete-data) and --preview; what it "
                    "removes of the installation is unchanged (lib/beta.py); its description names the zones saved from the "
                    "dashboard among the data (beta.2 S3)",
    "identity.sh": "purge no longer needs python3-cryptography (it deletes the gallery, its copies and the inbox's "
                   "photos by location and decrypts nothing); enroll, list and revoke still stop without it and now "
                   "name purge as the way to delete; its usage text names uninstall's --delete-data",
    "lib/artifacts.py": "the device-artifacts record names its features (schema 2) and holds exactly their files; "
                        "a schema-1 record of an earlier revision is still read and verified as the full profile's; "
                        "verify takes the launch's features, refuses a launch of a feature the record does not "
                        "name, and checks only the files the launch uses",
    "lib/admission_check.py": "takes the launch's features: core monitoring's decisions always (stream profile, "
                              "notification channels, the detector engine), face recognition's and visual chat's "
                              "only when the launch starts them; a record that does not name a feature refuses it. "
                              "For the full selection every line is what it was",
    "lib/common.sh": "beta_features: what the configuration enables, read by the runtime's own `config validate`; "
                     "its stop line also names the zones saved beside the configuration (beta.2 S3). Beta.2 O2: "
                     "headless_stop_ours, the one rule by which prepare-headless.sh and start.sh read whether the "
                     "headless step's record ends with a stop of its own",
    "lib/features.py": "the summary a launch prints of what it started is given what the launch asked for: a feature "
                       "that was not selected is said to be not selected, not unavailable, and core monitoring is "
                       "named first; for the full selection the summary is what it was. A launch with the zone "
                       "diagnostic says so",
    "lib/launch_gate.py": "a new file: whether the memory guard would start a run now, asked of the guard's own "
                          "code with one reading; changes nothing and defines no limit of its own. Beta.2 O2: it "
                          "also prints each of the three readings with its limit and whether it limits the launch, "
                          "and, with --lighter-for, whether a lighter profile of manifest/profiles.json is offered on "
                          "that reading (recorded as validated for the target hardware, the guard's start conditions met, every "
                          "figure it was validated with met, no desktop where it was validated without one), and why "
                          "each one is not",
    "prepare-headless.sh": "a new file (beta.2 O2): the headless preparation, a separate step that no launch runs. "
                           "From a plain SSH shell it shows the memory and the logged-in graphical sessions that "
                           "would end with the desktop, then runs each privileged step only on its own typed word "
                           "(STOP-DESKTOP, DROP-CACHE), recording what it did; --restore starts only a desktop it "
                           "stopped, never while a run goes on, on RESTORE, and says how to recover a failed start. "
                           "A stop it asked for that was interrupted, or that systemctl reported as failed, is "
                           "recorded with the state it left and counts as its own unless the desktop was left running; "
                           "--restore starts nothing while the desktop is neither running nor stopped; it offers the "
                           "stop for every state start.sh counts as a running desktop (not only active). "
                           "It closes no program and signals no process",
    "manifest/profiles.json": "a new file (beta.2 O2): the lighter profiles start.sh may offer instead of a selection "
                              "with visual chat, each with its validation on the target hardware. Both are pending: "
                              "no supervised comparison has run on a compatible Jetson, so neither is offered",
    "lib/hostprep.py": "removed (beta.2 O2): the accepted launcher's list of programs closed by name, and the refusal "
                       "while one of them ran, are no longer part of any launch",
}
_TRACK_ONCE = ("beta.2: after confirmation, use the continuous measured ByteTrack association, suppress repeated "
               "face comparisons and revoke the name on a continuity break")
_TRACK_TEST = "synthetic overlap, crossing, interruption and enrollment-change tests only. Live retest pending"
for _component in ("demo_runtime", "runtime", "status_page", "identity/continuity", "identity/retention",
                   "identity/legacy_deepface", "identity/worker", "identity/window_stage"):
    _filename = "src/sentinel/" + _component + ".py"
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED.get(_filename, ("", ""))
    CHANGED_SINCE_ACCEPTED[_filename] = ((_old_reason + ". " if _old_reason else "") + _TRACK_ONCE,
                                        (_old_tests + ". " if _old_tests else "") + _TRACK_TEST)
CHANGED_SINCE_ACCEPTED["src/sentinel/ptz.py"] = (
    "new file: experimental manual camera positioning outside a monitoring session",
    "a synthetic ONVIF device and loopback dashboard tests only. Physical movement has not been tested")
PACKAGE_FILES_CHANGED["start.sh"] += ". Also manual positioning with a lock and a framing check"
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also manual positioning and continuous recognition behavior"
CHANGED_SINCE_ACCEPTED["src/sentinel/cli.py"] = (
    CHANGED_SINCE_ACCEPTED["src/sentinel/cli.py"][0] + ". Beta.2 owner trial: the help of --identity-retention says "
    "that on the main stream the name follows the measured track with no time bound",
    CHANGED_SINCE_ACCEPTED["src/sentinel/cli.py"][1])
PACKAGE_FILES_CHANGED["lib/features.py"] += (". Beta.2 owner trial: a face launch whose names follow the measured "
                                             "track says so and names no time limit")
# Beta.2 doorway batch (2026-12-16), item 1: presences are not visits.
_VISIT_COUNTS = (
    "beta.2 doorway batch: a zone presence is a presence, not a visit. The zone rule's alert rule is unchanged (a "
    "confirmed track measured in the zone for the zone's minimum time, once per presence, with the same IDs); what "
    "a record may say about a presence is narrower: how it began is written into its observation's reason (seen "
    "entering only when its track had been measured outside the zone for at least the gap tolerance; otherwise "
    "first seen in the zone, with the start, reconnect or resumption of the video when that was just before; "
    "outside only briefly; found again after a gap; in the zone when its schedule began), and a departure is "
    "'left the zone' only for a track still measured outside the zone when the tolerance ran out, otherwise "
    "'measured outside the zone, then not detected'. A case states its presences, how many were seen entering "
    "and leaving, and the separate visits they can be as a range, never joined by track number, nearness or time. "
    "No stored row, ID, time or rule revision changes, and an earlier build's observations are read as before; "
    "its 'left the zone', which that build wrote for any last detection outside the zone, is shown as recorded "
    "and does not separate two presences in the range")
_VISIT_TEST = ("synthetic scenes on a fake clock only (a four-presence sequence, two people at once, a reused track "
               "number, a second visit, a flickered exit, a reconnect, an empty list beside a stall). No run with a "
               "camera has used it")
for _component in ("rules/zones", "incidents/entries", "status_page", "demo_runtime"):
    _filename = "src/sentinel/" + _component + ".py"
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    # (the entries file's own statement of what it was run with already says exactly this kind of test)
    CHANGED_SINCE_ACCEPTED[_filename] = (_old_reason + ". Also " + _VISIT_COUNTS, _old_tests if _component ==
                                        "incidents/entries" else _old_tests + ". " + _VISIT_TEST)
CHANGED_SINCE_ACCEPTED["src/sentinel/coverage.py"] = (
    "a new file (beta.2 doorway batch): since when the runtime has watched, for how long its video was fresh, and "
    "each later interval it was not (the latest 16 with their times, the rest counted), in memory only; the "
    "dashboard says it beside the incident list, also an empty one, so that no case is not read as nobody was "
    "there. Numbers, times and fixed labels; it decides nothing and stores nothing", _VISIT_TEST)
# Beta.2 doorway batch, items 2 and 4 (the device's side): framing guidance and the calibration trail.
_FRAMING = (
    "beta.2 doorway batch: the runtime keeps a short trail of measured foot points in memory (the bottom centre of "
    "each box the zone rules count: at most 512 samples of the last 5 minutes, one a track every 200 ms; numbers "
    "only, nothing written; emptied by a reconnect, another picture size, or the operator's word), and the "
    "dashboard reads it: under the zones it says, with the samples' count and age, whether they lie at a picture "
    "edge, whether boxes reached the bottom edge (the feet may be below the picture) and whether a zone decides by "
    "a few pixels, with what to do; for the editor it compares the same samples with the active zones and with a "
    "draft, by the rule's own test, as spatial inclusion only. It moves no zone, never says that feet are visible, "
    "and changes nothing the rule counts")
_FRAMING_TEST = ("synthetic samples only (the 640 x 480 trial's 35 points as a synthetic equivalent: 2, 8, 32, 33 "
                 "and 33 inside as the lower edge moves from 476 to 480 px), and a measured cost on the reference "
                 "device. No run with a camera has used it")
for _component in ("zone_overlay", "status_page", "demo_runtime"):
    _filename = "src/sentinel/" + _component + ".py"
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (_old_reason + ". Also " + _FRAMING, _old_tests + ". " + _FRAMING_TEST)
CHANGED_SINCE_ACCEPTED["src/sentinel/framing.py"] = (
    "a new file (beta.2 doorway batch): the trail of measured foot points, the comparison of its samples with a "
    "list of zones and the framing guidance made from them. " + _FRAMING[0].upper() + _FRAMING[1:], _FRAMING_TEST)
# Beta.2 doorway batch, items 3 and 4 (the page's side): fine adjustment in the camera's own pixels, and the samples.
_PRECISE = (
    "beta.2 doorway batch: in the zone editor an arrow key, or an arrow button, moves the selected corner or the "
    "whole zone by one pixel of the camera's own picture (ten as the coarse step), on the pixel grid, so that "
    "steps never drift and a corner's fractions are the same at every shown size; a magnified view of a fixed size "
    "shows the picture around the selected corner with the pixel grid, the picture's edge, the draft's outline and "
    "the recent samples; the device's recent measured foot points are shown as dots and as counts inside the "
    "active zones and inside the draft (the device's numbers and verdicts: the page tests no geometry), in a box of "
    "a fixed height; the samples can be cleared. Before, a key step was 0.005 of the picture")
_PRECISE_TEST = ("browser tests on the reference device only (headless Chromium 158: keyboard, a real pointer and "
                 "touch, on a 640 x 480 picture and on a 16:9 one sent at half size, in Fit, Actual size, Focus, a "
                 "resized window and a held frame, light and dark; one key test in WebKitGTK). No run with a camera "
                 "has used it")
for _name in ("web/dashboard.js", "web/dashboard.css"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (_old_reason + ". Also " + _PRECISE, _old_tests + ". " + _PRECISE_TEST)
for _component in ("status_page", "zone_overlay", "framing"):
    _filename = "src/sentinel/" + _component + ".py"
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also, for the editor's fine adjustment: every live picture and its marks state the "
        "camera's own picture size in source pixels, and the comparison says which samples lie inside each zone of "
        "a draft", _old_tests)
# Beta.2 doorway batch, item 5: a zone's optional threshold line.
_LINE = (
    "beta.2 doorway batch: a zone may have a threshold line, a finite segment across the way in with one side "
    "named inside (optional; a zone without one is named by the same revision and written to the saved zones file "
    "exactly as before). A crossing is confirmed only for one confirmed track detected beyond the line's dead band on "
    "both sides, on every frame in between, without a jump or another person's box over it, whose path last "
    "crossed the line within the segment; anything else that puts a track on the other side is counted as not "
    "confirmed, with why. A confirmed inward crossing is how a presence began when its track came into the zone "
    "from outside it, and a confirmed outward one how it ended when the track was then measured outside the zone "
    "and not in it again (written into the observations' reasons); the line raises no alert, opens no case and "
    "changes no observation or ID")
_LINE_TEST = ("synthetic scenes on a fake clock only (both directions, jitter, hovering, past an end, a lost and a "
              "tentative track, a jump, an overlap, two people, a reconnect, a scene that shifts), and the editor in "
              "headless Chromium. No run with a camera has used it")
for _name in ("rules/zones.py", "config.py", "incidents/entries.py", "status_page.py", "runtime.py", "demo_runtime.py",
              "zone_overlay.py", "cli.py", "web/dashboard.js", "web/dashboard.css"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also " + _LINE,
        # (two files' statements of what they were run with are kept word for word: they already say this kind of test)
        _old_tests if _name in ("incidents/entries.py", "cli.py") else _old_tests + ". " + _LINE_TEST)
CHANGED_SINCE_ACCEPTED["src/sentinel/rules/line.py"] = (
    "a new file (beta.2 doorway batch): the threshold line's geometry and its state for each current track (armed on "
    "a side beyond the dead band, the path's meeting with the segment, and why the evidence of one measured track "
    "lapsed). " + _LINE[0].upper() + _LINE[1:], _LINE_TEST)
PACKAGE_FILES_CHANGED["templates/live.yaml"] += ". Also a commented example of a zone's optional threshold line"
# Beta.2 doorway batch, item 6: a READY that says it is provisional.
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Beta.2 doorway batch: READY is said to be provisional (one reading, not a reservation), with the start figure "
    "closest to its limit and the bytes to spare, how much memory in use moved since the launcher's previous reading "
    "(a warning when that measured movement is as large as what is to spare), and the start limits apart from the "
    "guard's stop limits for a run under way; RECHECK at the URL prompt reads memory again before any address is "
    "typed; a final check that refuses says by how much the tightest figure changed since READY. No limit is added "
    "or changed, nothing is retried, and nothing on the device is closed, released or stopped")
PACKAGE_FILES_CHANGED["lib/launch_gate.py"] += (
    ". Beta.2 doorway batch: it also prints how far each start figure is from its limit and the guard's own "
    "conditions for stopping a run under way (its constants); it still defines no limit")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (". Also the beta.2 doorway batch: presences and visits, framing guidance, "
                                           "the editor's pixel steps and samples, the threshold line, and a "
                                           "provisional READY")
# The independent review of 17 December 2026, findings 1, 2 and 6: what a record may say of an entry or an exit.
_EDGE_MARGIN = (
    "the review of 17 December 2026: a record says that a person entered or left a zone only when the track, "
    "followed without a break (no gap longer than the gap tolerance, no jump of its box, no other person's box "
    "over it, no tentative detection), was measured clear of the zone: outside the polygon and further than one "
    "hundredth of the picture from its nearest edge. Seen entering needs that for at least the gap tolerance "
    "before the first detection in the zone; left the zone needs it for at least half the tolerance after the last "
    "one, decided from what was measured and no longer from the one step that ends the presence (a frame without a "
    "detection there does not undo a measured departure, and one detection after a gap makes none). Otherwise the "
    "reason says what was measured: outside the zone only within its edge margin, only briefly, then not detected, "
    "or not followed without a break, and which break. A threshold line's crossing is how a presence began or "
    "ended only for a track that came from, or was then measured, clear of the zone. Every entry observation's "
    "reason states the margin, and only such a record's seen entry or exit separates two presences in a case's "
    "fewest visits; a record without it is shown as recorded. The alert rule and the observations' IDs, times and "
    "dwell are unchanged")
_EDGE_MARGIN_TEST = ("synthetic scenes on a fake clock only (a foot point a pixel over the edge and back, two tracks "
                     "that exchange their boxes, one detection after a gap, a departure whose last frame has no "
                     "detection, a track a pixel outside the zone that crosses a line through it). No run with a "
                     "camera has used it")
for _name in ("rules/zones.py", "incidents/entries.py", "status_page.py"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also " + _EDGE_MARGIN,
        _old_tests if _name == "incidents/entries.py" else _old_tests + ". " + _EDGE_MARGIN_TEST)
CHANGED_SINCE_ACCEPTED["src/sentinel/rules/geometry.py"] = (
    "one function added (the review of 17 December 2026): the distance from a point to a polygon's nearest edge, "
    "which the zone rule compares with its edge margin. The polygon test itself is unchanged. "
    + _EDGE_MARGIN[0].upper() + _EDGE_MARGIN[1:], _EDGE_MARGIN_TEST)
# The independent review of 17 December 2026, finding 4: the coverage log is measured between processed frames.
_COVERAGE_BY_FRAMES = (
    "the review of 17 December 2026: the run's video coverage is measured between processed frames, from the last "
    "fresh frame, with the threshold after which the tracks expire and the zone rule calls a gap a stall (the track "
    "expiry, 1 s). A time longer than that without a processed frame, or with video that was not fresh, is one "
    "interruption from the last fresh frame to the next, counted once; the time between two reports is never "
    "credited as fresh beyond that threshold. Before, an interruption began when the state turned stale, 2 s after "
    "the last frame: a shorter gap was not counted, a counted one was 2 s short, and a pause of the loop itself "
    "counted as fresh video. A presence that begins on the first frames after such a gap says that the video had "
    "resumed. Numbers, times and fixed labels; it decides nothing and stores nothing")
_COVERAGE_TEST = ("synthetic states on a fake clock only (a normal cadence, a freeze of 1.9 s, a stall of 6 s, half a "
                  "minute between two fresh reports, a reconnect, more interruptions than are kept). No run with a "
                  "camera has used it")
for _name in ("coverage.py", "demo_runtime.py", "runtime.py", "rules/zones.py", "status_page.py"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (_old_reason + ". Also " + _COVERAGE_BY_FRAMES,
                                        _old_tests + ". " + _COVERAGE_TEST)
# The independent review of 17 December 2026, finding 3: the reading that decides is the guard's own, and later.
_GUARD_READS_LATER = (
    "the review of 17 December 2026: the memory guard reads memory itself after START, once the launcher has started "
    "its helpers and the guard, and it alone decides; two launches on the owner's device passed the launcher's "
    "final check and were refused there with 37,494,784 and 38,273,024 bytes more in use (what added them is not "
    "established)")
_guard_reason, _guard_run_with = CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"]
CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"] = (
    _guard_reason + ". Also " + _GUARD_READS_LATER + ": a refusal now records the memory reading it was decided on "
    "(before, a reading taken after the refusal), so that the launcher can report the deciding reading. No "
    "condition, limit or decision of the guard is changed", _guard_run_with)
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _GUARD_READS_LATER + ". READY says that the guard's reading comes later and alone decides; it says "
    "what this installation's own earlier launches measured between the launcher's final check and the guard's "
    "first reading (read from their records; no figure for it is defined) and warns when such a rise is as large as "
    "what is to spare; every figure of one READY block comes from one reading of the memory; and when the guard "
    "refuses, the closing gives the reading it decided on, the condition not met and the measured difference to the "
    "launcher's readings, naming no cause. No limit is added or changed, START and LIGHTER are typed as before, and "
    "nothing is prepared, stopped, released or retried for the operator")
PACKAGE_FILES_CHANGED["lib/launch_gate.py"] += (
    ". Also two read-only modes for that: a refusal the guard recorded, in words, from the reading it was decided "
    "on and the guard's own conditions; and what the latest eight earlier launches on record measured between the "
    "launcher's final reading and the guard's first. It still defines no limit and decides nothing")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (". Also the review of 17 December 2026: what outside a zone means for an "
                                           "entry or an exit, how video coverage is measured, and that the memory "
                                           "guard's own later reading decides")
# The independent review of 17 December 2026, finding 5: no exact number of visits and no maximum.
_VISITS_A_MINIMUM = (
    "the review of 17 December 2026: a case no longer states an exact number of separate visits or a maximum (the "
    "number of presences was given as the most there can be; one presence can be more than one visit, as when a "
    "person steps out and back within the gap tolerance or a line counts two inward crossings within it). It states "
    "apart what was observed (the presences; how many began or ended with a confirmed crossing of the zone's line), "
    "the fewest visits the record supports, and how many presences that leaves undecided. A presence recorded by "
    "an earlier build is shown as recorded and said to be so; it is not counted as seen entering or leaving")
for _name in ("incidents/entries.py", "status_page.py", "rules/line.py"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also " + _VISITS_A_MINIMUM + (". In this file: the line's notes say so" if _name ==
                                                      "rules/line.py" else ""), _old_tests)
# Beta.2 fix13, the guard's swap rule: the strict rule stays the default everywhere; a candidate for a supervised trial
# of core monitoring alone is taken only when a launch names it.
_SWAP_TRIAL = (
    "beta.2 fix13: two core-monitoring runs on the reference device were stopped by the memory guard on one page "
    "swapped in each (pswpin 5204 to 5205 and 5205 to 5206; pswpout unchanged; memory far from every limit). The "
    "guard's rule for the swap counters stays strict by default for every run, benchmark, build and validation: any "
    "change stops the run. A CANDIDATE for a supervised trial of core monitoring alone is taken only when it is "
    "named (step5_guard --swap-policy one_page_in_supervised_core_trial, with --require-ready core; the launcher's "
    "--swap-in-trial): one page swapped in, once in the whole run and counted from the run's own baseline, is a "
    "recorded warning instead of a stop, only with readings on time, nothing swapped out and memory healthy (each "
    "stop limit kept with 1 GiB to spare, a proposed value) in every reading so far. A second page, two at once, a "
    "count that falls, any swap-out, missing or invalid telemetry, a sampling gap and every pressure or floor "
    "condition still stop at once. The warning is written to result.json and to swap-notice.json, which the "
    "runtime's dashboard shows. Not validated: no run on a device has used it")
_SWAP_TRIAL_TEST = ("synthetic sample traces judged by both rules (the two recorded stops, long quiet periods, repeated "
                    "single pages, bursts, swap-out, resets, missing data, sampling gaps, every boundary, operator "
                    "stop) and the launcher with the real guard code on a scripted memory file and swap counters; no "
                    "run with a camera or a model has used it")
CHANGED_SINCE_ACCEPTED["benchmarks/runner/operator_check.py"] = (
    "beta.2 fix13: the guard judges each sample through one method (PressureGuard.conditions), which returns "
    "memory_conditions against the run's baseline exactly as before; no condition, limit, label, sampling deadline "
    "or decision is changed, and every run that uses this class (operator_check's own, step 5's, the GPU probe's "
    "functions) judges as it did. The method lets the supervised-trial rule of step5_guard judge one condition "
    "further, and only for a launch that names it",
    "the guard's existing tests unchanged, and the same traces judged by the strict class and the trial class")
_guard_reason, _guard_run_with = CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"]
CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"] = (_guard_reason + ". Also " + _SWAP_TRIAL,
                                                            _guard_run_with + ". " + _SWAP_TRIAL_TEST)
CHANGED_SINCE_ACCEPTED["src/sentinel/guard_notice.py"] = (
    "a new file (beta.2 fix13): reads the memory guard's swap-notice.json, only for a run launched under the guard's "
    "supervised-trial swap rule (sentinel run --guard-notice FILE), and words it for the dashboard's System health: "
    "the rule, and the warning with its figures. Only read, never written; a file that is missing or not a notice is "
    "said to be unreadable, never taken for 'nothing happened'. " + _SWAP_TRIAL[0].upper() + _SWAP_TRIAL[1:],
    _SWAP_TRIAL_TEST)
for _name in ("cli.py", "status_page.py"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also " + _SWAP_TRIAL + (". In this file: sentinel run --guard-notice FILE (off by default; "
                                                 "needs the status page)" if _name == "cli.py" else
                                                 ". In this file: System health shows the rule and the warning, only "
                                                 "for a run launched under the trial rule"),
        _old_tests + ". " + _SWAP_TRIAL_TEST)
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _SWAP_TRIAL + ". In this file: --swap-in-trial asks for it for one launch, taken only when the "
    "configuration selects core monitoring alone (else the strict rule, said as such); the rule is said before START "
    "and kept in launch.txt; the closing says any warning, and after a guard stop the counter or the condition that "
    "stopped the run with the memory at that reading")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (". Also beta.2 fix13: the guard's swap rule, strict by default, and the "
                                           "supervised trial a launch may name")
# Beta.2 fix13, A2: each start figure followed with its own readings (the second independent review, defect 5)
_EACH_FIGURE = (
    "beta.2 fix13 (the second independent review, defect 5): each start figure is followed with its own readings; a "
    "rise of memory in use is never taken for a fall of MemFree. READY says MemFree's own movement since the previous "
    "reading and warns on a fall as large as MemFree's own margin; memory in use's warning compares a rise with memory "
    "in use's own margin; from earlier launches it says MemFree's own measured fall with a forecast warning against "
    "MemFree's margin, says when no launch recorded it and when few launches are on record, and that these are "
    "forecasts, not the guard's reading. The guard's refusal closing gives MemFree's own readings too; launch.txt "
    "records MemAvailable as well; the lighter profile is judged on the same reading as the decision it belongs to. "
    "No start or stop limit changes")
PACKAGE_FILES_CHANGED["start.sh"] += ". Also " + _EACH_FIGURE
PACKAGE_FILES_CHANGED["lib/launch_gate.py"] += (". Also " + _EACH_FIGURE + ". In this file: launch_move= for memory in "
                                                "use, MemFree and MemAvailable, each only where a launch recorded that "
                                                "figure at both readings")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix13: READY follows each start figure on its own"
# Beta.2 fix13, B1 and B4: the second independent review's defects 1, 4 and (in part) 6
_LINE_AND_STALL = (
    "beta.2 fix13 (the second independent review, defects 1, 4 and 6): a threshold line's crossing says how a "
    "presence began or ended only with the zone's own measured entry (clear of it for the whole gap tolerance, "
    "followed without a break) or departure (clear of it for half the tolerance): before, one detection clear of the "
    "zone was enough, and one detection with the legs hidden made a departure across the line and two visits where "
    "the same detections without a line made one; a crossing alone is a crossing, also in a record of the build "
    "before, which is read so without being rewritten. A frame gap longer than the stall threshold with no step of "
    "the runtime in between (its loop held up) ends every presence as 'video stalled', and what follows is first seen "
    "after the video resumed, as when the steps go on through the stall; before, it read 'not detected' and "
    "'detected in the zone again after 5.1 s' while the coverage line named the same gap. A measured departure stands "
    "when the track then expires or the video stalls, as the rule's notes said")
_LINE_AND_STALL_TEST = ("synthetic scenes on a fake clock: the second review's hidden-legs scene with and without a line, "
                        "the five-second stall with and without steps through it in two timings, a shorter stall with a "
                        "longer tolerance, a lost track while frames go on, walks in and out across the line, a "
                        "departure measured before the track expired; no run with a camera or a model has used it")
for _name in ("rules/zones.py", "incidents/entries.py"):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also " + _LINE_AND_STALL + (". In this file: a departure is read from the polygon's own "
                                                     "'left the zone' only" if _name == "incidents/entries.py" else ""),
        _old_tests if _name == "incidents/entries.py" else _old_tests + ". " + _LINE_AND_STALL_TEST)
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix13: the line needs the zone's own evidence; a held-up loop"
# Beta.2 fix13, B2 in part: the second independent review's defect 2 (a neighbour who has just gone undetected)
_VANISHED_NEIGHBOUR = (
    "beta.2 fix13 (the second independent review, defect 2): a confirmed person detected within the gap tolerance "
    "but not on this step counts as another person's box for whether a track was followed without a break, when the "
    "track's box now lies over theirs (the overlap rule's 0.3): the tracker can pass a number to the box of a person "
    "who has just gone undetected beside it, and 'left the zone' then followed the other person; one visitor read as "
    "at least two. The alert rule, presences, IDs and dwell are unchanged; a track with no such neighbour is decided as "
    "before (a box that shifts 0.08 with nobody beside it is still a departure: an open question with the edge)")
_zone_reason, _zone_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/rules/zones.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/rules/zones.py"] = (_zone_reason + ". Also " + _VANISHED_NEIGHBOUR, _zone_tests)
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix13: a neighbour who has just gone undetected"
# Beta.2 fix13, B3: the second independent review's defect 3 (the 432 px edge; PROPOSED for evaluation, calibration)
_TWICE_THE_MARGIN = (
    "beta.2 fix13 (the second independent review, defect 3; proposed for evaluation, not signed off): a measured "
    "departure or entry also needs one detection of its clear stretch beyond twice the edge margin from the zone's "
    "edge (STEP_MARGINS 2: 0.02 of the picture, an image-space value and calibration; nothing was measured on a "
    "device): a standing person 5 or 6 px beyond an edge for 1.2 s read 'left the zone' and 'seen entering', at least "
    "two visits for one; it now reads 'measured outside the zone's edge margin, but never beyond twice that margin' "
    "and the visit stays undecided, as does a true step that ends that near the edge. Every departure and entry the "
    "suite scripted before, and walks out and in across every edge, are measured as before")
_zone_reason, _zone_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/rules/zones.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/rules/zones.py"] = (_zone_reason + ". Also " + _TWICE_THE_MARGIN, _zone_tests)
for _name, _also in (("src/sentinel/incidents/entries.py", "an end measured outside the edge margin but never beyond "
                      "twice it is its own state (no_step): the person may not have left"),
                     ("src/sentinel/status_page.py", "the words for an entry or a departure never measured beyond "
                      "twice the margin")):
    _reason, _tests = CHANGED_SINCE_ACCEPTED[_name]
    CHANGED_SINCE_ACCEPTED[_name] = (_reason + ". Also beta.2 fix13 (defect 3, proposed): " + _also, _tests)
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix13: a departure or an entry beyond twice the margin"
# Beta.2 fix13, B5 in part: the framing guidance names the edge that decides
_EACH_EDGE = (
    "beta.2 fix13 (B5): the framing guidance moves each edge of a zone alone by 2 source pixels, out and in (its "
    "corners where the moved line meets the neighbouring edges' lines), counts the samples inside with the rule's own "
    "test, and names every edge whose move changes the count by the sensitivity's measure, most first, with what to "
    "do. On the trial's 315 samples the saved zone held 231 and, with its left edge 2 px further left, 313; the "
    "guidance said that the zone decides by a few pixels, not which edge. A preview only: no zone is changed, no "
    "picture is kept, and more samples inside is no proof")
_framing_reason, _framing_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/framing.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/framing.py"] = (_framing_reason + ". Also " + _EACH_EDGE, _framing_tests)
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix13: the framing guidance names the edge that decides"
# Beta.2 fix13, A3: what the launcher's watch-run helper holds at the guard's first reading (measured, order unchanged)
PACKAGE_FILES_CHANGED["lib/beta.py"] += (
    ". Also beta.2 fix13 (A3): urllib.request is imported by the one function that downloads, not at the top: this "
    "file runs for a whole launch as the launcher's watch-run helper, which the memory guard's own first reading "
    "counts, and the import was 2.6 MB of that helper's own memory (13.7 MB before, 11.1 MB after, on the reference "
    "device). The helpers start before the guard as before, and the guard's reading counts them as before")
# Beta.2 fix14: the independent review of 19 December 2026 (findings 1, 6, 7 and 8) on what a case says of visits
_SAME_DETECTIONS = (
    "beta.2 fix14 (the independent review of 19 December 2026, findings 1, 6, 7 and 8; its values are proposed for "
    "evaluation, not signed off): an entry or an exit is stated only when no other reading of the same detections "
    "keeps the person where they were. A box whose lower part is not detected (the legs hidden for longer than the "
    "gap tolerance) moved the tested point out of the zone and back without the person moving, and read 'left the "
    "zone', 'seen entering', at least two visits for one stay: a detection outside the zone now counts only when the "
    "point the box would test with the proportions of the track's latest box in the zone is clear of the zone too (a "
    "box that keeps its proportions, as of a person who walks away from the camera, is trusted as before). A new "
    "track first detected where a presence that was measured leaving had stood, while that presence's track is no "
    "longer detected or lies over the place, says so and may continue it; a presence that begins over another "
    "presence's box and is never measured apart from it may be a second box of the same person and is counted with "
    "it (two tracks detected apart on one frame, each followed from there without a gap or a jump, are two people, "
    "also when that was before the later presence began). "
    "A step whose boxes overlap too little is still followed when the new box lies where the track's own "
    "measured motion carries the old one, so that a walk reads the same at 33, 66, 100 and 200 ms a frame; a move "
    "from standing, beside the path or beyond the measured motion is a jump as before. Distances from a zone's edge "
    "are compared in whole millionths of the picture: at exactly the margin a point is within it, at exactly twice "
    "the margin it has stepped, across every edge alike. Every new record states the rule it was decided under (edge "
    "margin 0.01, step 2, rule 4); a record that states the margin alone was decided on one margin, and neither it "
    "nor an earlier one is counted as seen entering or leaving. The alert rule, cases, presences, their IDs, times "
    "and dwell are unchanged, and no stored row is rewritten. Not covered: a box narrowed from one side, and a box "
    "cut by the picture's top edge")
_SAME_DETECTIONS_TEST = (
    "synthetic scenes on a fake clock: the lower body hidden 0.3, 1.5 and 2 s with and without a line at four frame "
    "intervals, a crouch, a swaying and a gradually hidden box, true walks out, a return, a walk away from the "
    "camera, the box shift with a new number, an exchange of numbers, two boxes on one person, two people, steps "
    "just below, at and above the margin and twice the margin across every edge and in pictures of seven sizes, "
    "walks at four frame intervals with a gap and a reconnection; records of three earlier forms read back; no run "
    "with a camera or a model has used it")
for _name, _also in (
        ("rules/zones.py", ""),
        ("rules/geometry.py", ". In this file: whether a box lies where a track's measured motion carries the box "
         "before it"),
        ("rules/line.py", ". In this file: the line follows a step by the same test, and takes no side from a "
         "detection whose box is shorter"),
        ("incidents/entries.py", ". In this file: the bound, which rule a record states, and the new states"),
        ("status_page.py", ". In this file: the words for them, and on a case's page the rule that decided its "
         "presences")):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (_old_reason + ". Also " + _SAME_DETECTIONS + _also,
                                        _old_tests + (". " + _SAME_DETECTIONS_TEST if _name == "rules/zones.py" else ""))
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (". Also beta.2 fix14: what the same detections could also be (a shorter "
                                           "box, a new number where a person stood, two boxes on one person), a walk "
                                           "at any frame rate, and which rule decided a case's presences")
# Beta.2 fix14: the independent review of 19 December 2026 (findings 2, 3, 4 and 7) on what is said of the guard
_GUARD_SAID_TRULY = (
    "beta.2 fix14 (the independent review of 19 December 2026, findings 2, 3, 4 and 7): the strict swap rule, every "
    "start and stop limit, every stop on missing or late telemetry, the one page of the supervised trial, its "
    "healthy margin and its per-launch opt-in are unchanged. What changed is what is said. A stop condition the "
    "guard first read after the operator's own stop, while the run was shutting down, was said as 'GUARD STOP: the "
    "memory guard stopped monitoring'; the guard now records when its condition was first read and an operator's "
    "stop that came after its own, and the launcher says GUARD STOP only for a stop the guard asked for. Under the "
    "supervised trial rule, the notice that said 'no page has been let pass' stayed in place when its update "
    "failed, and the warning reached the operator's terminal only in the closing lines: the notice is now renewed "
    "every 2 s with the moment of each renewal on the system's monotonic clock, its reader says 'not renewed' for a "
    "notice that is 10 s old, of another start of the device or damaged, and a failed write takes the notice of "
    "before it away; the guard writes one fixed line to the launcher's terminal when the rule is taken and one when "
    "a page is let pass, off its sampling loop and without waiting. The trial rule is taken only when both can be "
    "written before the launch (else the strict rule, said as such), and an allowance whose warning reached "
    "neither is taken back, which stops the run as the strict rule does. Nothing of the runtime's output, the "
    "camera or the configuration is written to the terminal by the guard")
_GUARD_SAID_TRULY_TEST = (
    "scripted telemetry through the guard's own code (Ctrl-C then a page swapped in during the shutdown, the reverse "
    "order, both in one reading, a second page during a shutdown; a notice that cannot be written, replaced or "
    "removed; a reader that is slow or gone; the guard's own failure after a warning), the launcher's closing "
    "programs on those records and on missing and damaged ones, and the launcher with the real guard code on a "
    "pseudo-terminal; no run with a camera or a model has used it")
_guard_reason, _guard_run_with = CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"]
CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"] = (
    _guard_reason + ". Also " + _GUARD_SAID_TRULY + ". In this file: --operator-notice FILE (with the trial rule "
    "only), the notice's renewals, and in result.json when the condition was first read, an operator's later stop "
    "and which place each warning reached", _guard_run_with + ". " + _GUARD_SAID_TRULY_TEST)
_notice_reason, _notice_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/guard_notice.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/guard_notice.py"] = (
    _notice_reason + ". Also " + _GUARD_SAID_TRULY + ". In this file: the notice's schema 2 and its reading (current, "
    "not renewed, or unreadable), and the words the dashboard's System health shows for each", _notice_tests)
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _GUARD_SAID_TRULY + ". In this file: the closing follows the guard's own record of who asked for the "
    "stop (GUARD STOP, GUARD CONDITION DURING SHUTDOWN, GUARD CONDITION AT THE END; memory_stop only for the "
    "guard's own stop, guard_condition_not_the_stop otherwise); a record that is missing or damaged is said as "
    "that; guard_swap_warnings is the record's count or 'unknown', never 0 for a record that cannot be read; the "
    "guard is given this launcher's terminal for its warning line; and READY's 'few launches' is said for each "
    "figure by the count of launches that recorded that figure (before, the larger of the two counts)")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (". Also beta.2 fix14: what the closing says of the guard and who stopped "
                                           "the run, the trial rule's warning on the terminal and its renewed "
                                           "notice, and 'few launches' for each figure")
# Beta.2 fix14: the independent review of 19 December 2026, finding 8 (the editor after a new zone)
_DRAFT_VERDICT_AT_THE_FIELDS = (
    "beta.2 fix14 (the independent review of 19 December 2026, finding 8): after 'Add a whole-view zone', 'Add a box' "
    "or a drawn zone the name field took the keyboard, the page went to it, the picture left the view, pictures are "
    "not asked for while it is out of sight, and the device's answer for a draft comes with a picture: the draft read "
    "'Checking the draft' until the tester scrolled back. While the editor's draft has no answer, single pictures are "
    "now asked for although the picture is out of sight (at most three for one state of the draft, none once the "
    "answer is shown), the answer is shown beside the name field in the words used under the picture, with a "
    "statement that the picture is out of sight and a button that brings it back without taking the keyboard, and "
    "the lines under the picture are written when it is in sight again, so that nothing above the tester's fields "
    "changes its height. A zone drawn with a pointer leaves the page at the picture and gives the keyboard to the "
    "name field; one drawn with a finger opens no keyboard. Nothing of a draft is kept, and a draft that is closed "
    "or discarded asks for nothing")
for _name, _also in (("web/dashboard.js", "the player, the zones' layer and the editor"),
                     ("web/dashboard.css", "the answer's line beside the name field"),
                     ("status_page.py", "the editor's markup: the answer's line and Show the picture")):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (
        _old_reason + ". Also " + _DRAFT_VERDICT_AT_THE_FIELDS + ". In this file: " + _also,
        _old_tests + (". Beta.2 fix14: in a test browser with a synthetic camera, at a desktop window and a phone's "
                      "touch screen, in the light and the dark theme, with a picture that turns old, a held frame, a "
                      "device that does not answer and a discarded draft; ten repeated runs" if _name ==
                      "web/dashboard.js" else ""))
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix14: the draft's answer beside the name field"
# Beta.2 fix14: the independent review of 19 December 2026, finding 5 (the package's own text)
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix14 (finding 5): what has run where is corrected. Earlier builds of revision 10 were launched on "
    "the reference device (a rehearsal on 23 November 2026; the build mod56f7042, installed and tested there on 17 "
    "December 2026), and this guide and VERSION said that core monitoring had never been launched on any device; "
    "this build has run on no device. The helpers' memory is given for the packaged helper (its own anonymous "
    "memory, Pss_Anon, 11,100,160 B where it was 13,705,216 B), with the statement that no reduction of the whole "
    "system's memory in use was demonstrated")
# Beta.2 fix15: the independent review of 20 December 2026 (findings 1, 2, 7 and 10) on what a case says of visits
_PART_OF_A_PERSON = (
    "beta.2 fix15 (the independent review of 20 December 2026, findings 1, 2, 7 and 10; rule 5; its values are "
    "proposed for evaluation, not signed off): fix14's reading of a shorter box took the box's width for the measure "
    "of the person, so one stay still read 'left the zone', 'seen entering', at least two visits when the box also "
    "got narrower or wider in a shallow zone (four pixels of 640 in a small one), when it was narrowed from one side "
    "at a side edge, and when the picture cut it at the top. A detection outside the zone is now evidence only when "
    "no place the person could stand, for a box that may show a part of them, is in the zone: a box within the place "
    "the track's box had in the zone proves nothing; a box elsewhere that is shorter for its width, or narrower for "
    "its height, than the track's reference box is asked at every point between its own and the one a whole box "
    "would have, with a quarter of the whole more for a width or height that changed by itself. The price is stated "
    "in the guide: a person who leaves while only a part of them is detected is counted and their exit not stated; "
    "a walk straight away from a camera at head height, and a walk up the picture of a box the frame cuts at the "
    "top, are not seen leaving. The overlap bounds are compared at the bound, in whole millionths. A step too far to "
    "be followed (a first step from standing at 5 or 10 frames a second) is taken as followed when the very next "
    "detection goes on with the same motion and no other track's box was at the place it left or reached: the "
    "scripted and eased walks into a zone that fix14 left unseen at 100 and 200 ms a frame are seen, and one "
    "displaced detection, a detection that returns, two numbers that change places, a gap and a new stream epoch "
    "stay breaks. Records state rule 5; a record of rule 4 (fix14's candidate, never installed) is shown as "
    "recorded and not counted as seen. The alert rule, cases, presences, their IDs, times and dwell are unchanged, "
    "and no stored row is rewritten. Not decided, and said so: a second box that overlaps the first by less than "
    "0.4 and does not lie within it reads as a second person, as two people side by side do")
_PART_OF_A_PERSON_TEST = (
    "synthetic scenes on a fake clock, each failing on the build before: the review's shallow-zone case at four "
    "frame intervals, wider, narrower and displaced boxes, four pixels of width in a small zone at four picture "
    "sizes, a box narrowed from either side for 1.5 and 2 s, a box cut by the picture's top, two boxes just below, "
    "at and above the overlap bound on both sides of the picture, genuine walks out, returns and departures that "
    "begin with the same shrinkage, two people together, crossing, separating and exchanging numbers, walks from "
    "standing at four frame intervals with their challenges (a displaced detection, a return, another way, "
    "exchanged numbers, a stall, a reconnection, a gap); no run with a camera or a model has used it")
for _name, _also in (
        ("rules/zones.py", ""),
        ("rules/geometry.py", ". In this file: how far a stretch of points lies from a polygon, and whether a box "
         "goes on with a measured motion"),
        ("rules/line.py", ". In this file: the line's two overlap bounds are compared at the bound"),
        ("status_page.py", ". In this file: the words for a box that shows a part of the person")):
    _filename = "src/sentinel/" + _name
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_filename]
    CHANGED_SINCE_ACCEPTED[_filename] = (_old_reason + ". Also " + _PART_OF_A_PERSON + _also,
                                        _old_tests + (". " + _PART_OF_A_PERSON_TEST if _name == "rules/zones.py" else ""))
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix15: a box that shows a part of the person (rule 5), what that costs, and how the statements "
    "depend on the frame rate as measured offline (in place of 'reads the same at 15 and at 5 frames a second')")
# Beta.2 fix15: what one step of the zone rules costs (the review of 20 December 2026, the 15 to 18 % of fix14)
_old_reason, _old_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/rules/zones.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/rules/zones.py"] = (
    _old_reason + ". Also beta.2 fix15 (cost; no decision changes): what a zone's rule keeps per track is kept under "
    "the fields of the track's key as a plain tuple, made once a step for all zones, in place of a validated key "
    "model built for every track in every zone, hashed for every lookup and compared field by field on every hit; a "
    "key is built only in an observation and in the opt-in trace. On the same scripted workload (four people, four "
    "zones, one with a line, 3,000 frames, the reference device's interpreter) one step took 1.61 ms before fix15 and "
    "takes 0.96 ms; the scripted fixtures' outputs are the same record for record",
    _old_tests + ". The cost change: every scripted fixture's output compared before and after, and the step timed on "
    "one workload on both builds, alternated; not measured in a running loop on a device")
# Beta.2 fix15: the independent review of 20 December 2026 (findings 3, 4 and 10) on the supervised trial's supervision
_SHOWN_TO_BE_SUPERVISED = (
    "beta.2 fix15 (the independent review of 20 December 2026, findings 3, 4 and 10; its values are proposed for "
    "evaluation, not signed off): the strict swap rule, its default on every path, every start and stop limit, the "
    "sampling deadline, the stop on invalid telemetry, the helpers' order, the one page for the whole run, its 1 GiB "
    "healthy margins, the per-launch opt-in for core monitoring alone and the explicit START are unchanged, and "
    "nothing below is ever in force under the strict rule. What changed is when the trial rule may let its one page "
    "pass. Fix14 took the rule when a line could be written to the launcher's standard error and the notice file "
    "could be written, and counted a warning as delivered when either took it: with standard error redirected "
    "(start.sh --swap-in-trial 2>file) the warning went into the file, and with the SSH session lost the notice "
    "file was still written and the trial rule stayed in force with nobody there. Written is not seen. Now the "
    "launcher takes the trial rule only when its standard input, output and error are all the terminal that is "
    "typed on, and the guard checks that the stream it is given is that terminal and connected; a page is let pass "
    "only while that terminal is still connected (asked with poll, never by writing to it) and a dashboard page in "
    "a visible browser tab has acknowledged the guard's notice within 6 s (the page says so with each update, the "
    "runtime writes one small file for the guard), both checked off the sampling loop every second, a check older "
    "than 3 s being no knowledge of now; without that a swapped-in page stops the run exactly as under the strict "
    "rule, with the reason recorded. A page that is let pass is a provisional warning that promises nothing: its "
    "line must be written on the terminal and the notice within 2 s, and a visible dashboard tab must acknowledge "
    "the warning itself within 6 s, or the allowance is withdrawn and the next reading stops the run; one lock "
    "decides between the acknowledgement and the deadline, and the terminal, the dashboard, the launch record and "
    "the guard's result say the same one. Losing the terminal or the dashboard stops no run by itself")
_SHOWN_TO_BE_SUPERVISED_TEST = (
    "scripted telemetry through the guard's own code with real pseudo-terminals (a file, a pipe, another terminal "
    "and a disconnected one as the operator's stream; a dashboard never opened, hidden, closed, of another boot or "
    "from the future; an acknowledgement on each side of the deadline and exactly at it; the terminal lost before, "
    "during and after a warning; a second page), the runtime's acknowledgement route from another origin, with a "
    "wrong token and with other bodies, and the launcher with the real guard code on pseudo-terminals with its "
    "standard error redirected, piped and on another terminal, with no dashboard open, and with the terminal "
    "closed; no run with a camera or a model has used it, and the trial rule itself has run on no device")
_guard_reason, _guard_run_with = CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"]
CHANGED_SINCE_ACCEPTED["benchmarks/runner/step5_guard.py"] = (
    _guard_reason + ". Also " + _SHOWN_TO_BE_SUPERVISED + ". In this file: --operator-input FILE, the checks of the "
    "operator's terminal and of the dashboard's acknowledgement, the warning's verdict, and in result.json why no "
    "page was let pass, what became of each warning and every change of supervision",
    _guard_run_with + ". " + _SHOWN_TO_BE_SUPERVISED_TEST)
_notice_reason, _notice_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/guard_notice.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/guard_notice.py"] = (
    _notice_reason + ". Also " + _SHOWN_TO_BE_SUPERVISED + ". In this file: the notice's schema 3 (whether the guard "
    "would let a page pass now, and whether a warning is provisional, acknowledged or withdrawn), the words for "
    "each, and the acknowledgement written for the guard when a page in a visible tab has shown the notice",
    _notice_tests)
for _path, _part in (
        ("src/sentinel/status_page.py", "the notice's number and state on the page, and POST /guard/notice/seen from "
         "this page only (its origin and token, a body of two values), which writes that acknowledgement"),
        ("src/sentinel/cli.py", "the notice's reader is also given to the status page as the acknowledgement's writer"),
        ("src/sentinel/web/dashboard.js", "after each update that put the guard's notice on a page whose tab is "
         "visible, the script says so once for that number and state; a hidden tab says nothing")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _SHOWN_TO_BE_SUPERVISED + ". In this file: " + _part,
                                    _old_tests)
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _SHOWN_TO_BE_SUPERVISED + ". In this file: the three streams are compared before the trial rule is "
    "taken, the guard is given the terminal that is typed on, the box and the line at the launch say what "
    "supervision means, and the closing says why no page was let pass and what became of a warning")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix15: what the supervised trial needs to let a page pass (the terminal that is typed on, "
    "connected, and a visible dashboard tab's acknowledgement), and that its warning is provisional until acknowledged")
# Beta.2 fix15: the independent review of 20 December 2026, finding 8 (the editor's name field after a typed letter)
_NAME_BLOCK = (
    "beta.2 fix15 (the independent review of 20 December 2026, finding 8): after a zone drawn with a pointer the "
    "first letter typed made the browser bring the caret to the window's lower edge, with the answer beside the name "
    "field and Show the picture below the window (in a 1,280 x 900 window the field lay at 891 to 929 of 900). The "
    "name's label, its field, the answer line and Show the picture are one block, put in the visible part of the "
    "window whole whenever the name is typed or the field takes the keyboard by itself, also when the answer gets "
    "longer and when the visible window shrinks; the keyboard and the caret stay in the field, a page that already "
    "shows the block does not move, and once the tester scrolls away themselves it is not brought back until the "
    "next letter (a scroll of the browser's own, right after the field takes the keyboard or when something above "
    "grows, is not taken for the tester's: a full suite showed the answer line left below a 650 px window after Add "
    "a whole-view zone). Show the picture is offered whenever the picture is not in the window nearly whole")
for _path, _part in (
        ("src/sentinel/web/dashboard.js", "the block is kept in the window, and the way back is offered or withdrawn"),
        ("src/sentinel/web/dashboard.css", "the block's layout"),
        ("src/sentinel/status_page.py", "the block's markup")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (
        _old_reason + ". Also " + _NAME_BLOCK + ". In this file: " + _part,
        _old_tests + (". Beta.2 fix15: in a test browser at four window sizes in both themes, on a phone-sized touch "
                      "page with the window made lower, and with the keyboard alone; no phone and no on-screen "
                      "keyboard has shown it" if _path.endswith("dashboard.js") else ""))
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also beta.2 fix15: the name's block in the window while the name is typed"
# Beta.2 fix16: what this chat can do, answered by Sentinel's own fixed text (the questions of 21 December 2026)
_CAPABILITY = (
    "what this chat can do (beta.2 fix16): on 21 December 2026 the chat of the fix15 build answered \"Yes.\" to \"Can "
    "you edit my doorway zone? Please answer yes or no.\" and to \"Can you pan or tilt the camera? Please answer yes "
    "or no.\" (the scene model was asked), and answered \"Are you able to send alerts for me?\" and \"Can you change "
    "the doorway zone or send alerts for me?\" with a count of incidents (the word \"alerts\" selected the records). "
    "A message that asks chat to do something, or whether it can, is now recognised by its form, before any keyword "
    "selects records and before the picture's path, and is answered by fixed text of Sentinel's own: what chat "
    "cannot do, where the operator's own control for it is, and what this run offers. The scene model, the incident "
    "database, the frame and every control are left untouched, and nothing changes. A question that only reads "
    "keeps its path: \"Can you show me alerts from the last hour?\" reads the records of 3,600 s, and \"Can you see "
    "an open door?\" is asked of the picture")
_CAPABILITY_RUN_WITH = (
    "synthetic tests on the reference device only: the routing over typed sentences; the real page server with a "
    "model stand-in that says yes to anything and counters on the model, the database's readers, the frame, the "
    "encoder, the feature controls and the zone store; the real dashboard in a test browser at a desktop and a "
    "phone width in both themes. No run with a camera or a model has used it")
for _path, _part in (
        ("src/sentinel/scene/chat_capability.py", "the recognition of such a message by its form (an address with a "
         "verb of acting, an imperative, a compound, a follow-up to a request) and the fixed answers"),
        ("src/sentinel/scene/chat_routing.py", "that route, tried first; an alert that is in the picture (on a "
         "screen, a sign) stays a question about the picture; who somebody is, or their name, is answered from the "
         "system's own record of tracked people, never by the scene model"),
        ("src/sentinel/scene/chat.py", "a request may carry the question asked before it, read only to route a "
         "follow-up; an earlier exchange that the records or the fixed text answered is never placed in the scene "
         "model's context; the counters of such answers")):
    CHANGED_SINCE_ACCEPTED[_path] = (_CAPABILITY + ". In this file: " + _part, _CAPABILITY_RUN_WITH)
for _path, _part in (
        ("src/sentinel/status_page.py", "POST /chat answers such a message before anything else is looked at, with "
         "what this run offers (its zone editor, its feature controls, each feature's state, whether a notification "
         "channel is configured), and the Ask panel's card says so"),
        ("src/sentinel/web/dashboard.js", "the card of such an answer says in its own words that Sentinel answered "
         "from fixed text, offers no Analyse again and never joins the scene model's context; the question asked "
         "before goes with the next one"),
        ("src/sentinel/web/dashboard.css", "that card's edge")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _CAPABILITY + ". In this file: " + _part,
                                    _old_tests + ". Beta.2 fix16: " + _CAPABILITY_RUN_WITH)
# Beta.2 fix16: whether visual chat runs as supported or as a validation run is ONE decision, made by the runtime from
# a chat qualification record carried in the build
_CHAT_DECISION = (
    "visual chat, supported or a validation run (beta.2 fix16): whether chat may run without the validation label "
    "is one decision, made by the runtime for each launch from a chat qualification record carried in the build. A "
    "record names the build it measured (the SHA-256 of the runtime's own files, which the commit that adds a record "
    "does not change), the scene model and llama.cpp build through their accepted resource profile, the device "
    "model with its L4T release and kernel, and the selection (core monitoring with scene analysis and chat, no face "
    "recognition, the substream, the reference file identity); its measured values are checked again against the "
    "predeclared limits whatever its status says. A launch that a sound record covers exactly starts chat without "
    "the validation flag, as a monitoring run; every other launch is what it was: chat unavailable with the reason, "
    "or the guarded validation run, said as experimental and kept apart. No option, file or environment value "
    "stands for a record. Check 23 approved the exact reference configuration for the build it measured")
_CHAT_DECISION_RUN_WITH = (
    "Check 23 on the reference device with package 558ccc5 and tools 36d3a45. The maintainer accepted "
    "one uncued incident interruption. Other configurations remain outside the measured scope.")
for _path, _part in (
        ("src/sentinel/scene/chat_admission.py", "the record's form, the build's identity, the device's own "
         "statement of what it is, the limits (the existing memory, scene-delay and grace values; the required duration, answer count, "
         "frame rate, share of gate samples and a question interrupted by an incident), and the decision"),
        ("src/sentinel/scene/chat_qualifications.py", "the registry of records with the approved check 23 entry"),
        ("src/sentinel/scene/chat_gate.py", "the pressure gate counts the samples it could not read, so that a run "
         "can show that every sample was readable")):
    CHANGED_SINCE_ACCEPTED[_path] = (_CHAT_DECISION + ". In this file: " + _part, _CHAT_DECISION_RUN_WITH)
for _path, _part in (
        ("src/sentinel/demo_runtime.py", "the decision is made once at assembly from what the run is; a run with "
         "chat and without face recognition states it, its boot and those facts in its starting line; the status "
         "and the Features panel say when chat rests on a record. Status also reports incident frames lost before submission"),
        ("src/sentinel/cli.py", "the help of --chat says what the build carries"),
        ("src/sentinel/status_page.py", "the words for chat that rests on a record, and for which runs are "
         "validation runs"),
        ("src/sentinel/scene/chat.py", "the description of how chat comes to be available"),
        ("benchmarks/runner/step5_guard.py", "the readiness requirement core_chat_supported: chat available with "
         "its plain reason and the starting line's own statement that a record covers the run; the validation run's "
         "requirement and this one never stand for one another")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _CHAT_DECISION + ". In this file: " + _part,
                                    _old_tests + ". Beta.2 fix16: " + _CHAT_DECISION_RUN_WITH)
PACKAGE_FILES_CHANGED["lib/admission_check.py"] += (
    ". Also " + _CHAT_DECISION + ". In this file: chat's three lines are the decision's own for the launch that is "
    "checked (for a build without a record those three lines are what they were), and a build that carries a "
    "record also prints which decision it is, by which record, or the first difference")
PACKAGE_FILES_CHANGED["lib/features.py"] += (
    ". Also beta.2 fix16: chat is said to be supported only from the runtime's own starting line (the decision "
    "made from a record), otherwise experimental as before")
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _CHAT_DECISION + ". In this file: chat is started without the validation flag, with the guard's "
    "core_chat_supported requirement and history=monitoring, only when the check says that the decision is "
    "supported, by which record, and nothing in its answer contradicts that; check.sh's chat_support line, the box "
    "before START and launch.txt say which a launch is; and --chat-qualification, the guarded validation run a "
    "record is made from (core monitoring with visual chat alone, thirty minutes, the strict swap rule, four "
    "status captures), which qualifies nothing by itself. The optional --until-stopped mode is only for strict monitoring.")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix16: visual chat as supported or as a validation run, how a record comes to exist, and that "
    "chat performs no action and says so from fixed text")
PACKAGE_FILES_CHANGED["README.md"] += (
    ". Also check 23: when the reference-device record supports chat without the validation label")
# Beta.2 fix19: two chat setups, each approved by a record of its own (A: the 640 x 480 substream, core monitoring
# with visual chat, face recognition off; B: the main stream, with face recognition too, whose record covers chat
# alone). The per-file descriptions and the overall chat_support line use the same packaged registry.
_CHAT_STATUS = "{chat_status}"
_SETUPS = (
    "two chat setups, each approved only by a record of its own that names this very build (beta.2 fix19; the "
    "owner's decision of 23 December 2026), or by the one extension of such a record that the owner decided on "
    "25 December 2026, which holds for one later build alone and is said as an extension. Setup A: one 640 x 480 "
    "substream, core monitoring with visual chat, "
    "face recognition off. Setup B: one main stream, core monitoring with face recognition and visual chat, on the "
    "head-window face pipeline with track-once identity retention and one enrollment; its record covers chat "
    "alone, and face recognition and identity retention stay experimental. Before, a launch with face recognition "
    "was told the first difference to the other setup's record and could never be covered, the launcher forced "
    "the validation flag for it, and every sound record was said to qualify the build that carried it, whichever "
    "build it named. A run is now told which setup it is and whether a record of THAT setup covers it; a record "
    "is of one setup with every part of it, is read twice and audited, and states the guard's stop and rule, the "
    "load, the four captures and that every part stayed on; what a run loaded is confirmed after loading, and "
    "while it runs the page says Supported only while the approved setup is in effect. The record of Check 23 "
    "names an earlier build and the earlier criteria: it is kept as it was, as history, and covers nothing in "
    "this build. " + _CHAT_STATUS)
_SETUPS_RUN_WITH = (
    "Beta.2 fix19: synthetic records, synthetic devices and simulated runs only (the two setups assembled by the "
    "runtime's own start on recording devices, the launcher with stand-ins, the reading over simulated thirty-minute "
    "runs of each setup). The 24 December measurement covered an earlier dashboard from 7c0fa5c. "
    + _CHAT_STATUS + ". For this file as this archive packages it, no run with a camera or a model "
    "has used it")
for _path, _part in (
        ("src/sentinel/scene/chat_admission.py", "the two setups, a record's form for them, which setup a run is, "
         "the decision by a record of that setup alone, the confirmation of what loaded, what is in effect while "
         "the run goes on, and what the build says of itself (an earlier or another build's record is history)"),
        ("src/sentinel/demo_runtime.py", "what a run is now includes its run options, its notification channels "
         "and its face workload, and the names of configuration values that are not the measured ones; a run "
         "with face recognition states chat's decision like any other; the decision is confirmed against what "
         "loaded; once the run has started the status says whether the approved setup is in effect and the size "
         "of the picture being read, and chat waits while it is not (no picture read yet, another picture, the "
         "detector, the scene model or face recognition off or not running, a changed enrollment, which the run "
         "keeps until its stop); and the run can say at its stop whether the approved setup was ever in effect"),
        ("src/sentinel/scene/chat.py", "chat can be made to wait, with a fixed reason, while the run is another "
         "setup than the approved one: no new question is accepted, a question that had not started is ended, one "
         "that starts or is sent during the wait is never sent another frame, and no picture is held meanwhile"),
        ("src/sentinel/scene/chat_capability.py", "what chat says of itself while it is paused points to the Ask "
         "panel's own reason, which is no longer memory pressure alone"),
        ("src/sentinel/web/dashboard.js", "the reason auto-refresh gives for a paused chat points to the Ask "
         "panel's own reason, which is no longer memory pressure alone"),
        ("src/sentinel/cli.py", "the help of --chat names the two setups and no longer says what the build "
         "carries: that is decided at the start of each run; and the run's last line says, for a run whose chat a "
         "record covers and for no other, whether the approved setup was in effect at any time of the run and "
         "what was not at its end"),
        ("src/sentinel/status_page.py", "the label Visual chat · Supported, shown only on the runtime's own "
         "statement, while the approved setup is in effect and chat is available; what is said when a part of the "
         "setup is off or changed, in a validation run and of a pending setup; the notice for face recognition "
         "beside an approved chat, in the Features panel and in the line above the page; what the Features "
         "panel says of a part of an approved setup that is turned off (chat waits for it); and a record that "
         "names face recognition is a validation run's whatever its history line says"),
        ("benchmarks/runner/step5_guard.py", "a qualification requirement for each setup (met only by the "
         "runtime's own statement of a validation run of exactly that setup) and setup B's requirement with chat "
         "approved (which may also run until stopped), each setup's approved requirement bound to that setup by "
         "name, no requirement met by a statement that contradicts the chat entry beside it, the result keeps the "
         "runtime's statement of chat's decision and the retention marker, and each status capture the guard "
         "saves is recorded with its SHA-256")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _SETUPS + ". In this file: " + _part,
                                    _old_tests + ". " + _SETUPS_RUN_WITH)
_old_reason, _old_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/scene/chat_qualifications.py"]
CHANGED_SINCE_ACCEPTED["src/sentinel/scene/chat_qualifications.py"] = (
    _old_reason + ". Beta.2 fix19 keeps Check 23 as history and adds the 24 December record for setup B chat. "
    "Face recognition and identity retention remain experimental",
    _old_tests + ". " + _SETUPS_RUN_WITH)
PACKAGE_FILES_CHANGED["lib/admission_check.py"] += (
    ". Also " + _SETUPS + ". In this file: the decision is asked for the launch exactly as the launcher starts it "
    "(the live view and the feature controls on, the zone diagnostic only when the launch has it, face recognition "
    "as the validation run with identity retention), and its lines say which setup the launch is, whether it is "
    "that setup exactly, and the names of configuration values that are not the measured ones, so that the "
    "launcher takes a record only for the setup its own configuration selects")
PACKAGE_FILES_CHANGED["lib/features.py"] += (
    ". Also beta.2 fix19: chat is said as Visual chat · Supported only for the setup the launch is, as the "
    "decision made at the start (picture questions are answered only while that setup is in effect), with face "
    "recognition and identity retention still said as experimental beside it; otherwise with the setup whose "
    "approval is pending for this build, or that an approval of this build does not cover the run")
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _SETUPS + ". In this file: chat is started without the validation flag only when the check's "
    "answer is for the setup the configuration selects, by one record, with no difference beside it; with face "
    "recognition the validation flag for recognition and identity retention are passed as before, the "
    "experimental notice for them is said beside the approved chat, and the run stays in validation history; "
    "--chat-qualification takes either setup, each with its own readiness requirement, always timed and never "
    "open-ended or under the trial swap rule, and is refused before the camera when the check says the launch is "
    "not exactly its setup; a launch that is not approved says which setup is pending for this build (also "
    "beside an earlier build's record, which is history), or the first difference when an approval of this build "
    "does not cover it or the launch is not its setup; the closing lines say that "
    "chat ran as supported only when the run became ready as the approved setup and the runtime's own stop line "
    "says that setup was in effect at some time of the run (otherwise: never in effect, not ready, not started, "
    "or not known, each said as that); a typed word is taken only when it was offered; and the launch's "
    "record names the setup, the readiness required and the commit the package was built from")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix19: the two chat setups, their scope, and the qualification run of each. " + _CHAT_STATUS)
PACKAGE_FILES_CHANGED["README.md"] += (
    ". Also beta.2 fix19: the two chat setups and the distinction between earlier evidence and this build. "
    + _CHAT_STATUS)
_css = "src/sentinel/web/dashboard.css"
_reason, _tests = CHANGED_SINCE_ACCEPTED[_css]
CHANGED_SINCE_ACCEPTED[_css] = (
    _reason + ". Reserve space for long draft verdicts and preserve room below the return button on phones",
    _tests + ". Synthetic browser checks with wider font metrics and a desktop scrollbar")
# Beta.2 fix16: a launch with visual chat that is short of memory (the reference device, 21 December 2026: NOT READY
# right after the page cache had been released, because the launcher's own verification had read the two model files
# back into it, with a virtual desktop running that no display manager owns)
_STARTUP = (
    "a launch with visual chat that is short of memory (beta.2 fix16; the reference device on 21 December 2026 was "
    "NOT READY right after its page cache had been released: the launcher's own verification had read the two "
    "model files, 1.25 GB, back into the cache, which MemFree does not count as free, and a virtual desktop that no "
    "display manager owns was running). No launch limit, no checksum and no guard rule is changed")
_STARTUP_RUN_WITH = (
    "Checked with synthetic files, a synthetic process table and stand-ins only: no model file was read, no real "
    "desktop was looked at, and no launch was made with it on any device")
PACKAGE_FILES_CHANGED["lib/startup_aid.py"] = (
    "a new file: " + _STARTUP + ". In this file: how many bytes of the page cache are pages of exactly the files "
    "named (measured, nothing read in or changed); on the operator's typed word, the advice to the kernel that those "
    "files' cached pages are not needed, on a read-only descriptor, with a second measurement (what was given back "
    "and what is left; a page the kernel keeps is left and counted, and nothing is tried in place of a refused "
    "advice); and, read only, the X, VNC and compositor processes with their display, owner and resident memory, "
    "and the logins. It ends no process, releases no other cache and asks for no further rights. "
    + _STARTUP_RUN_WITH)
PACKAGE_FILES_CHANGED["lib/beta.py"] += (
    ". Also " + _STARTUP + ". In this file: a file of 16 MiB or more is read past the page cache when it is "
    "verified (direct reads), so the verification leaves the device's free memory as it was; the SHA-256 and the "
    "size decide as before, and where the filesystem gives no direct reads the file is read the ordinary way and "
    "the verification says so in a line of its own. Nothing is released by it. " + _STARTUP_RUN_WITH)
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _STARTUP + ". In this file: NOT READY for such a launch says what holds the memory (the figure "
    "that limits most, the cache, the measured share of it that the two verified model files hold, each desktop "
    "process and the logins; read only, and no desktop is ended or judged); where MemFree is what is short and "
    "those two files hold a measurable share, the operator may type RELEASE, which gives back the cached pages of "
    "exactly those two files, says what was measured before and after, and reads memory again (READY still needs "
    "the address and START; the launch's record says what was released); check.sh prints the same readings; and a "
    "llama-server path that is the operator's own setting is said as that when nothing, or another build, is "
    "there, with what the installation's own place holds. " + _STARTUP_RUN_WITH)
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix16: what NOT READY says of the memory for a launch with visual chat, the typed word RELEASE "
    "and what it does and does not do, the verification that reads past the page cache, and a llama-server path "
    "that is the reader's own setting")
# Beta.2 fix16: monitoring first while chat is asked without pause, and what chat says when it cannot answer
_PRIORITY = (
    "monitoring first under sustained questions (beta.2 fix16; found by exercising chat with synthetic inputs and "
    "deterministic clocks, no threshold changed): a memory reading that is no number of bytes (not a whole number, "
    "negative, not finite, a truth value) closes chat as an unreadable one does, where before a value that is not "
    "a number raised on the runtime's loop and one that compares as low counted as calm; and a scene worker whose "
    "thread has ended is said as that by scene analysis, by chat and by Features, where before scene analysis went "
    "on saying that it was available and every question was refused as busy, to be asked again shortly")
_PRIORITY_RUN_WITH = (
    "synthetic tests on the reference device only: a scripted model stand-in, a recording scene worker, frames on a "
    "fake clock and memory readings set by the test (twenty-four rounds of questions with an incident's scene job "
    "in every third; a slow model, a dead one, a late reply, an answer that claims actions and a fire; pressure "
    "above the existing threshold and its passing; nine kinds of invalid reading; a worker that ends). No pressure "
    "was created on any device, and no run with a camera or a model has used it")
CHANGED_SINCE_ACCEPTED["src/sentinel/scene/analyzer.py"] = (
    _PRIORITY + ". In this file: the scene worker says whether its thread is running, and whether it ended without "
    "being stopped. It counts successful incident interruptions separately from periodic scans and can hold one "
    "pending incident image by its original frame key", _PRIORITY_RUN_WITH)
CHANGED_SINCE_ACCEPTED["src/sentinel/scene/lane.py"] = (
    "Reserve the source image for the one incident waiting behind an active scene check. Release the reservation "
    "on replacement, submission, expiry, pause or shutdown. The original frame and deadline still apply.",
    "synthetic tests only, including cache eviction while a periodic job runs")
for _path, _part in (
        ("src/sentinel/scene/chat_gate.py", "the gate takes only a whole, non-negative number of bytes as a reading"),
        ("src/sentinel/scene/chat.py", "with the worker gone chat is unavailable with that reason, and a question "
         "that was accepted before ends with it at the next look, never left pending"),
        ("src/sentinel/demo_runtime.py", "scene analysis is unavailable with the problem worker_stopped, which the "
         "status then lists among what is degraded, and Features shows scene analysis and chat as an error of the "
         "scene worker"),
        ("src/sentinel/status_page.py", "the words for that error")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _PRIORITY + ". In this file: " + _part,
                                    _old_tests + ". Beta.2 fix16: " + _PRIORITY_RUN_WITH)
# Beta.2 fix16: what chat reports when it is asked how many people or visits there were
_COUNTS = (
    "how many people or visits there were (beta.2 fix16; three real trips through a doorway gave one case with "
    "four presences, of which the record can show at least two visits and leaves two undecided): such a question, "
    "about the past or over a period, is answered from the records with each zone case's presences, the fewest "
    "visits it can show and what it leaves undecided, in the overview's own words, and with the statement that no "
    "count of people or visits is recorded. Before, it was sent to the scene model with one current frame. No "
    "record, rule or alert is changed by it, and a question about the picture or about who is there now keeps its "
    "own path")
_COUNTS_RUN_WITH = (
    "synthetic tests on the reference device only: the repository's own synthetic scene with that record (one "
    "case, four presences, at least two visits, two undecided), a scene of three trips measured in and out, an "
    "empty one, and the real page server with a model stand-in that says yes to anything. No real run's data and "
    "no footage was used, and no run with a camera or a model has used it")
for _path, _part in (
        ("src/sentinel/scene/chat_routing.py", "the recognition of such a question, and its route to the records"),
        ("src/sentinel/chat_evidence.py", "the answer, and the reading of each case's presences as the case's own "
         "page reads them"),
        ("src/sentinel/status_page.py", "the running rule's view of who is in a zone now is given to that answer")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _COUNTS + ". In this file: " + _part,
                                    _old_tests + ". Beta.2 fix16: " + _COUNTS_RUN_WITH)
# Beta.2 fix16: the zone editor's name block in a window too low for it (a phone with its keyboard up)
_old_reason, _old_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/web/dashboard.js"]
CHANGED_SINCE_ACCEPTED["src/sentinel/web/dashboard.js"] = (
    _old_reason + ". Also the zone editor's name block in a low window (beta.2 fix16; a 390 x 415 window, a phone "
    "with its on-screen keyboard up, cut the lower 22 px of Show the picture): while the name field has the "
    "keyboard and the block would not fit under the page's bar, the answer beside the field gives way (it is as "
    "high as the room leaves, two lines at least, and is read to its end inside its own box, which the keyboard "
    "reaches), so that the field, the answer and Show the picture are in the window whole; where the block fits, "
    "and once the field gives the keyboard up, nothing is bounded",
    _old_tests + ". Beta.2 fix16: the real dashboard in a test browser at 390 x 415, 450 and 500 (an emulated "
    "on-screen keyboard: the window made that low) by touch and by keyboard in both themes, with a deliberate "
    "scroll inside the answer and of the page, and at 1,280 x 650 and 1,280 x 900. No phone and no real on-screen "
    "keyboard was used")
# Beta.2 fix16: the question box while the live picture changes by itself (found by the full suite on f92c8be)
_old_reason, _old_tests = CHANGED_SINCE_ACCEPTED["src/sentinel/web/dashboard.js"]
CHANGED_SINCE_ACCEPTED["src/sentinel/web/dashboard.js"] = (
    _old_reason + ". Also the question box while the live picture changes by itself (beta.2 fix16; in WebKit at a "
    "phone's width the box was 50.3 px lower, once, in a full suite): when the picture leaves the window it says "
    "PAUSED, with why, and that label is 50 px higher than LIVE there; when the live view is turned off the picture "
    "is removed, 354 px. The picture does both by itself, outside the placing of the server's regions which the "
    "page's hold of the box covers, and a browser without scroll anchoring moved the box by as much. While a "
    "question is being written and its box is in the window, such a change is followed by the page's own scroll, "
    "by as much as it moved the box; a page that is scrolling is left alone, and so is a reader who is not writing",
    _old_tests + ". Beta.2 fix16: the real dashboard in WebKitGTK and in headless Chromium at a phone's width (the "
    "picture pauses after the box was brought into the window; the live view is turned off while a question is "
    "written), and the earlier scenario at both widths in both. Separate checks used desktop Safari with synthetic data")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += (
    ". Also beta.2 fix16: what chat does not count (presences, the fewest visits and what is undecided, never a "
    "number of people), and what chat says when it cannot answer (pressure, an unreadable reading, a stopped scene "
    "worker)")
for _asset in ("dashboard.js", "dashboard.css"):
    _path = f"src/sentinel/web/{_asset}"
    _why, _coverage = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (
        _why + ". Keep the scrollable conversation range on whole CSS pixels so a swipe or wheel at the "
        "end can scroll the dashboard" + (". Correct a fractional zoom offset while typing"
                                         if _asset == "dashboard.js" else ""),
        _coverage + ". Synthetic keyboard, touch and wheel input in test browsers. No real phone was used")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Describe scrolling at the end of the conversation."
# Beta.2, the owner's decision of 25 December 2026: one extension of the record of 24 December to one later build.
_EXTENSION = (
    "the owner's decision of 25 December 2026: the approval of setup B's chat that the record of 24 December "
    "measured may be extended, once, to one later build, the one that differs from the measured build in exactly "
    "five files of the runtime named by checksum (the dashboard's two files as published in f019c281, the status "
    "page and the command line as they say the extension, and the module that holds this rule). The runtime compares every checksum with its installed files at "
    "each launch, the record is not edited, any further change to a file of the runtime ends the extension, and a "
    "chat that rests on it is said as supported by extension and not retested live, never as measured on this "
    "build. Checked with synthetic entries, files and stand-ins only")
for _path, _part in (
        ("src/sentinel/scene/chat_admission.py", "the rule (EXTENSION_RULE), the entry's form, the comparison of "
         "every checksum with the build's own files, and the decision's statement of the extension"),
        ("src/sentinel/scene/chat_qualifications.py", "the entry is data beside the records (CHAT_EXTENSIONS); "
         "the two records are as they were"),
        ("src/sentinel/status_page.py", "the page's own words for it: Supported by extension, and that this build "
         "was not retested live"),
        ("src/sentinel/cli.py", "the help of --chat names the extension beside a record")):
    _old_reason, _old_tests = CHANGED_SINCE_ACCEPTED[_path]
    CHANGED_SINCE_ACCEPTED[_path] = (_old_reason + ". Also " + _EXTENSION + ". In this file: " + _part, _old_tests)
PACKAGE_FILES_CHANGED["lib/admission_check.py"] += (
    ". Also " + _EXTENSION + ". In this file: the line chat_extension= beside chat_qualification= when the "
    "runtime's decision rests on the extension")
PACKAGE_FILES_CHANGED["start.sh"] += (
    ". Also " + _EXTENSION + ". In this file: the launcher reads that line whole or not at all, and then says "
    "Supported by extension and that this build was not retested live wherever it would have said Supported")
PACKAGE_FILES_CHANGED["QUICKSTART.md"] += ". Also the extension of 25 December 2026 and what it does not show"
PACKAGE_FILES_CHANGED["README.md"] += ". Also the extension of 25 December 2026, said as an extension"
DEFAULT_REVISION = 10
EXECUTABLE = (".sh",)
REPO = Path(__file__).resolve().parents[1]


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True).stdout


def tracked(path: str) -> list[str]:
    return sorted(line for line in git("ls-tree", "-r", "--name-only", "HEAD", "--", path).decode().splitlines() if line)


def read(path: str, worktree: bool) -> bytes:
    return (REPO / path).read_bytes() if worktree else git("show", f"HEAD:{path}")


def working_files(path: str) -> list[str]:
    """For the tests' working-tree form: the files under ``path`` that Git tracks or would track (not ignored)."""
    listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", path).decode().split("\0")
    return sorted(name for name in listed if name and (REPO / name).is_file())


def blobs(commit: str, *paths: str) -> dict[str, str]:
    """Git's own content id of every file under ``paths`` at ``commit``, by path."""
    found = {}
    for entry in git("ls-tree", "-r", "-z", commit, "--", *paths).decode().split("\0"):
        if entry:
            meta, _, name = entry.partition("\t")
            found[name] = meta.split()[2]
    return found


def blob_id(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()  # noqa: S324 - Git's content id, not security


def differing(base: dict[str, str], files: dict[str, bytes]) -> list[str]:
    """The paths whose packaged content is not ``base``'s: changed, new, or no longer there."""
    return sorted(name for name in set(base) | set(files)
                  if name not in files or base.get(name) != blob_id(files[name]))


def declared_exactly(differs: list[str], declared: dict, what: str) -> None:
    """Never mislabelled: the files that differ are exactly the ones the package declares, or nothing is built."""
    if differs != sorted(declared):
        undeclared = [name for name in differs if name not in declared]
        same = [name for name in declared if name not in differs]
        raise SystemExit(f"STOP: {what} are not exactly the ones this package declares as changed"
                         + (f"; changed but not declared: {' '.join(undeclared)}" if undeclared else "")
                         + (f"; declared but identical: {' '.join(same)}" if same else ""))


# Beta.2 fix16: what the package says of visual chat is read from the registry of chat qualification records as it is
# PACKAGED (scene/chat_qualifications.py; the runtime decides for each launch whether a record covers it). A build
# without a record says that every launch of chat from it is an experimental validation run.
CHAT_REGISTRY = "src/sentinel/scene/chat_qualifications.py"
CHAT_RECORD_ID = re.compile(r"chatqual-[a-z0-9][a-z0-9-]{2,60}")
# Beta.2 fix19. The two setups a record can be for (scene.chat_admission.CHAT_PROFILES), and the identity of the
# build as packaged (scene.chat_admission.code_identity): both kept equal by a test, since this builder imports
# nothing of the runtime. A record is THIS build's only when it is approved, names one of the two setups and names
# this build's own identity; every other entry of the registry is history, and is said as that.
CHAT_SETUPS = (("sub_core_chat", "A", "the 640 x 480 substream: core monitoring with visual chat, face recognition off",
                "chat-core-v2"),
               ("main_face_chat", "B", "the main stream: core monitoring with face recognition and visual chat",
                "chat-face-v1"))
IDENTITY_ROOT, IDENTITY_SUFFIXES = "src/sentinel/", (".py", ".js", ".css", ".gbnf")
CHAT_REGISTRY_NAME = "CHAT_QUALIFICATIONS"  # the one mapping the runtime reads (scene.chat_admission.registry)
# what a record's evidence is, by name (scene.chat_admission.EVIDENCE_NAMES, kept equal by a test)
CHAT_EVIDENCE = ("SHA256SUMS", "chat-qualification-audit.json", "chat-qualification-second-reading.json",
                 "chat-qualification.json")


# Beta.2, the owner's decision of 25 December 2026. The ONE extension of a measured record to a later build, as the
# runtime's own rule knows it (scene.chat_admission.EXTENSION_RULE; kept equal by a test, since this builder imports
# nothing of the runtime). VERSION says that a setup is supported by extension only when the files AS PACKAGED meet
# every part of the rule, which is what the runtime checks again at each launch on the installed files.
CHAT_EXTENSIONS_NAME = "CHAT_EXTENSIONS"
CHAT_EXTENSION_ID = re.compile(r"chatext-[a-z0-9][a-z0-9-]{2,70}")
CHAT_EXTENSION_RULE = {
    "source": "chatqual-obs-20261224t151503z", "setup": "main_face_chat", "approved_on": "2026-12-25",
    "measured_identity": "10617c81c9298817d5c843b6b4c9e27d15eeb2eedbc1d5a104f851986360fe8e",
    "fixed": (
        ("cli.py", "dc676f84f715803a9a98518eb1a8b3e4fd28f8b6d5a777cffd3d33310a1a94e2",
         "9f1a3ccd5a61a132af56790626a1bbaba34ef15a282c7b79b81e346af8ef4f37"),
        ("status_page.py", "810d182856d83e9d18410de09272cd92e87eb1d8a22f30bdced5498b6156c1a4",
         "53a5c624858e0057d4a83e152f13921c141c1bd3d572fa8629dcea54c6a36f2c"),
        ("web/dashboard.css", "c7f1b845d590312062916df40c20813f1a0a87404f2bada06d64bf0c2c1ff137",
         "7bc58fafbcdf90525648f9b528004d6d868ff71f920b7fd750dad0cf0a9d0b52"),
        ("web/dashboard.js", "16abaf617c043f6b53d635a3c10de22e08760f5480c5773b781e6913a6103a75",
         "e273d57b3bff90a5e35720799ae4d9eac91484e657181a92b73dae7bfa7be634")),
    "own": (
        ("scene/chat_admission.py", "f3d3284bfb6d7cca096bf3563fc5e7894096a70f84e8edf2808d2aadac7d19a0"),),
}
_SHA256, _COMMIT = re.compile(r"[0-9a-f]{64}"), re.compile(r"[0-9a-f]{40}")


def packaged_files(files: dict[str, bytes]) -> list[tuple[str, str]]:
    """(path under the package's runtime, SHA-256) of every file the runtime's identity covers, in path order."""
    return [(path[len(IDENTITY_ROOT):], hashlib.sha256(files[path]).hexdigest())
            for path in sorted(path for path in files
                               if path.startswith(IDENTITY_ROOT) and path.endswith(IDENTITY_SUFFIXES))
            if path != CHAT_REGISTRY]


def chat_extensions(registry: bytes) -> list[dict[str, object]]:
    """Each entry of the packaged registry's CHAT_EXTENSIONS as its text states it (nothing of it is imported or
    run). A registry without that mapping holds no extension. Read as strictly as ``chat_records`` reads a record,
    for the same reason: the build STOPS on a mapping bound twice or not written out in full, a key that is not an
    extension's id or is written twice, an entry that is not a plain ``ChatExtension(...)`` call, and a field read
    here that is given as anything but a literal."""
    if not registry.strip():
        return []
    try:
        tree = ast.parse(registry.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        raise SystemExit(f"STOP: {CHAT_REGISTRY} does not parse: the package would carry a registry the runtime "
                         "cannot read") from None
    values = []
    for node in tree.body:
        targets = (node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign)
                   else [])
        if any(isinstance(target, ast.Name) and target.id == CHAT_EXTENSIONS_NAME for target in targets):
            values.append(node.value)  # type: ignore[union-attr]
    if not values:
        return []
    if len(values) != 1:
        raise SystemExit(f"STOP: {CHAT_REGISTRY} binds {CHAT_EXTENSIONS_NAME} {len(values)} times, not once")
    mapping = values[0]
    if isinstance(mapping, ast.Call) and len(mapping.args) == 1 and not mapping.keywords:
        mapping = mapping.args[0]  # MappingProxyType({...})
    if not isinstance(mapping, ast.Dict):
        raise SystemExit(f"STOP: {CHAT_EXTENSIONS_NAME} in {CHAT_REGISTRY} is not one mapping written out in full")
    entries: list[dict[str, object]] = []
    for key, value in zip(mapping.keys, mapping.values):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)
                and CHAT_EXTENSION_ID.fullmatch(key.value)):
            raise SystemExit(f"STOP: a key of {CHAT_EXTENSIONS_NAME} in {CHAT_REGISTRY} is not an extension's id")
        eid = key.value
        if any(entry["key"] == eid for entry in entries):
            raise SystemExit(f"STOP: {CHAT_REGISTRY} writes the extension {eid} twice")
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "ChatExtension"
                and not value.args and all(keyword.arg is not None for keyword in value.keywords)):
            raise SystemExit(f"STOP: the entry {eid} of {CHAT_REGISTRY} is not a plain ChatExtension(...) with every "
                             "field given by name")
        said = {keyword.arg: keyword.value for keyword in value.keywords}

        def text(name: str) -> str:
            try:
                stated = ast.literal_eval(said[name]) if name in said else ""
            except (ValueError, TypeError, SyntaxError):
                stated = None
            if not isinstance(stated, str):
                raise SystemExit(f"STOP: the entry {eid} of {CHAT_REGISTRY} gives {name} as something else than a "
                                 "text written out")
            return stated

        status = said.get("status")
        if status is not None and not (isinstance(status, ast.Attribute) and isinstance(status.value, ast.Name)
                                       and status.value.id == "ExtensionStatus"):
            raise SystemExit(f"STOP: the entry {eid} of {CHAT_REGISTRY} gives its status as something else than "
                             "ExtensionStatus.<NAME>")
        try:
            listed = [(str(name), str(before), str(after))
                      for name, before, after in (ast.literal_eval(said["files"]) if "files" in said else ())]
        except (ValueError, TypeError, SyntaxError):
            raise SystemExit(f"STOP: the entry {eid} of {CHAT_REGISTRY} gives its files as something else than "
                             "triples written out") from None
        entries.append({"key": eid, "id": text("extension_id"), "status": status.attr if status is not None else "",
                        "source": text("source"), "setup": text("profile"), "measured": text("measured_identity"),
                        "extended": text("extended_identity"), "commit": text("extended_commit"), "files": listed,
                        "approved_on": text("approved_on"), "decision": text("decision"),
                        "not_retested": text("not_retested")})
    return entries


def chat_extended(registry: bytes, identity: str,
                  files: dict[str, bytes] | None) -> tuple[str, dict[str, object]] | None:
    """(the setup, the extension's entry) when the packaged registry's ONE extension extends a sound record of
    that setup to the build AS PACKAGED; else None. The runtime's own rule
    (scene.chat_admission.extension_problem), made here on the packaged files: the entry is the one the rule
    knows, with the rule's files and checksums; its record is approved, complete and names the measured build;
    this package's runtime identity is the one the entry names; each listed file is, as packaged, the file the
    entry names; and the identity computed again with only the listed files' earlier checksums put back is the
    measured build's. ``files``: the application's files by path (None: unknown, so nothing is extended)."""
    entries = chat_extensions(registry)
    if files is None or len(entries) != 1:
        return None  # none, or more than the one the rule knows
    entry, rule = entries[0], CHAT_EXTENSION_RULE
    filed = ("chatext-" + re.sub(r"^chatqual-", "", str(rule["source"])) + "-"
             + re.sub(r"[^0-9]+", "", str(rule["approved_on"])))
    stated = (entry["source"], entry["setup"], entry["approved_on"], entry["measured"])
    if not (entry["key"] == entry["id"] == filed and entry["status"] == "APPROVED"
            and stated == (rule["source"], rule["setup"], rule["approved_on"], rule["measured_identity"])
            and _SHA256.fullmatch(str(entry["extended"])) and _COMMIT.fullmatch(str(entry["commit"]))
            and entry["extended"] != entry["measured"] and str(entry["decision"]).strip()
            and str(entry["not_retested"]).strip() and str(rule["approved_on"]) in str(entry["decision"])):
        return None
    listed: list[tuple[str, str, str]] = entry["files"]  # type: ignore[assignment]
    both_sides = {name: (before, after) for name, before, after in rule["fixed"]}  # type: ignore[misc]
    measured = dict(rule["own"])  # type: ignore[call-overload]
    if [name for name, _, _ in listed] != sorted([*both_sides, *measured]):
        return None
    for name, before, after in listed:
        if not (_SHA256.fullmatch(before) and _SHA256.fullmatch(after)) or before == after:
            return None
        if (name in both_sides and (before, after) != both_sides[name]) or (
                name in measured and before != measured[name]):
            return None
    criteria = {setup: wanted for setup, _, _, wanted in CHAT_SETUPS}
    sources = [record for record in chat_records(registry) if record["key"] == entry["source"]]
    if len(sources) != 1:
        return None
    record = sources[0]
    if not (record["status"] == "QUALIFIED" and record["setup"] == entry["setup"]
            and record["criteria"] == criteria.get(str(entry["setup"])) and record["passed"] is True
            and record["identity"] == entry["measured"] and record["id"] == record["key"]
            and record["decided"] is True and record["evidence"] == sorted(CHAT_EVIDENCE)):
        return None
    if identity != entry["extended"] or packaged_identity(files) != identity:
        return None
    packaged = packaged_files(files)
    actual = dict(packaged)
    if any(actual.get(name) != after for name, _, after in listed):
        return None
    earlier = {name: before for name, before, _ in listed}
    digest = hashlib.sha256()
    for name, checksum in packaged:
        digest.update(name.encode("utf-8") + b"\0" + earlier.get(name, checksum).encode() + b"\n")
    if digest.hexdigest() != entry["measured"]:
        return None  # another file differs, or one was added or removed
    return str(entry["setup"]), entry


def packaged_identity(files: dict[str, bytes]) -> str:
    """The SHA-256 over the runtime's own files as packaged: each file's path in the package and its own SHA-256,
    in the order of the paths; every .py, .js, .css and .gbnf file of the package but the registry of records."""
    digest = hashlib.sha256()
    for path in sorted(path for path in files if path.startswith(IDENTITY_ROOT) and path.endswith(IDENTITY_SUFFIXES)):
        if path != CHAT_REGISTRY:
            digest.update(path[len(IDENTITY_ROOT):].encode("utf-8") + b"\0"
                          + hashlib.sha256(files[path]).hexdigest().encode() + b"\n")
    return digest.hexdigest()


def chat_records(registry: bytes) -> list[dict[str, object]]:
    """Each entry of the packaged registry as its text states it, read from the text (nothing of it is imported or
    run): its key, its own id, its status, its setup, the build it names, its criteria and whether it states a
    pass, a decision and its four evidence files. What an entry does not state is empty.

    Read strictly, because VERSION must never say more than the runtime decides. Only the ONE dict literal bound to
    CHAT_QUALIFICATIONS is read, and the build STOPS on anything that could make this text and the runtime's own
    reading differ: a registry that does not parse, no such mapping or two, a key that is not a record's id, an
    entry that is not a plain ``ChatQualification(...)`` call, a key written twice (Python keeps the last), a
    record's id anywhere else in a mapping of the file, or one of the fields read here given as anything but a
    literal (a variable, a positional argument, a ``**`` mapping)."""
    if not registry.strip():
        return []  # no registry file in the package: no record
    try:
        tree = ast.parse(registry.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        raise SystemExit(f"STOP: {CHAT_REGISTRY} does not parse: the package would carry a registry the runtime "
                         "cannot read") from None

    def bound(node: ast.AST) -> ast.AST | None:
        targets = (node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign)
                   else [])
        named = any(isinstance(target, ast.Name) and target.id == CHAT_REGISTRY_NAME for target in targets)
        return node.value if named else None  # type: ignore[union-attr]

    values = [value for value in map(bound, tree.body) if value is not None]
    if len(values) != 1:
        raise SystemExit(f"STOP: {CHAT_REGISTRY} binds {CHAT_REGISTRY_NAME} {len(values)} times, not once")
    mapping = values[0]
    if isinstance(mapping, ast.Call) and len(mapping.args) == 1 and not mapping.keywords:
        mapping = mapping.args[0]  # MappingProxyType({...})
    if not isinstance(mapping, ast.Dict):
        raise SystemExit(f"STOP: {CHAT_REGISTRY_NAME} in {CHAT_REGISTRY} is not one mapping written out in full")
    elsewhere = [key.value for node in ast.walk(tree) if isinstance(node, ast.Dict) and node is not mapping
                 for key in node.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)
                 and CHAT_RECORD_ID.fullmatch(key.value)]
    if elsewhere:
        raise SystemExit(f"STOP: {CHAT_REGISTRY} holds a record's id outside {CHAT_REGISTRY_NAME}: {elsewhere[0]}")
    records: list[dict[str, object]] = []
    for key, value in zip(mapping.keys, mapping.values):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str) and CHAT_RECORD_ID.fullmatch(key.value)):
            raise SystemExit(f"STOP: a key of {CHAT_REGISTRY_NAME} in {CHAT_REGISTRY} is not a record's id")
        rid = key.value
        if any(record["key"] == rid for record in records):
            raise SystemExit(f"STOP: {CHAT_REGISTRY} writes the record {rid} twice")
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "ChatQualification"
                and not value.args and all(keyword.arg is not None for keyword in value.keywords)):
            raise SystemExit(f"STOP: the entry {rid} of {CHAT_REGISTRY} is not a plain ChatQualification(...) with "
                             "every field given by name")
        said = {keyword.arg: keyword.value for keyword in value.keywords}

        def text(name: str) -> str:
            node = said.get(name)
            if node is None:
                return ""
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                raise SystemExit(f"STOP: the entry {rid} of {CHAT_REGISTRY} gives {name} as something else than "
                                 "a text written out")
            return node.value

        status, passed, evidence = said.get("status"), said.get("criteria_passed"), said.get("evidence_sha256")
        if status is not None and not (isinstance(status, ast.Attribute) and isinstance(status.value, ast.Name)
                                       and status.value.id == "QualificationStatus"):
            raise SystemExit(f"STOP: the entry {rid} of {CHAT_REGISTRY} gives its status as something else than "
                             "QualificationStatus.<NAME>")
        try:
            names = sorted(name for name, _ in ast.literal_eval(evidence)) if evidence is not None else []
        except (ValueError, TypeError, SyntaxError):
            raise SystemExit(f"STOP: the entry {rid} of {CHAT_REGISTRY} gives its evidence as something else than "
                             "pairs written out") from None
        records.append({"key": rid, "id": text("qualification_id"), "setup": text("profile"),
                        "status": status.attr if status is not None else "", "identity": text("code_identity"),
                        "criteria": text("criteria_id"),
                        "passed": isinstance(passed, ast.Constant) and passed.value is True,
                        "decided": bool(text("decision").strip()), "evidence": names})
    return records


def chat_approvals(registry: bytes, identity: str) -> tuple[dict[str, list[str]], list[str]]:
    """Split packaged entries into current ids per setup and history. The runtime rechecks each full record."""
    records = chat_records(registry)
    current = {setup: sorted(str(record["key"]) for record in records
                             if record["status"] == "QUALIFIED" and record["setup"] == setup
                             and record["criteria"] == criteria and record["passed"] is True
                             and record["identity"] == identity and record["id"] == record["key"]
                             and record["decided"] is True and record["evidence"] == sorted(CHAT_EVIDENCE))
               for setup, _, _, criteria in CHAT_SETUPS}
    named = {rid for ids in current.values() for rid in ids}
    history = sorted({str(record["key"]) for record in records} - named)
    return current, history


def chat_file_status(current: dict[str, list[str]], extended: tuple[str, dict[str, object]] | None = None) -> str:
    """Keep VERSION's per-file notes in sync with the applicability of the approval records. ``extended``: the
    setup the owner's extension supports in this build and its entry (``chat_extended``), said as exactly that."""
    parts = []
    for setup, letter, _, _ in CHAT_SETUPS:
        if current[setup]:
            parts.append(f"setup {letter} chat approved by {', '.join(current[setup])}")
        elif extended is not None and extended[0] == setup:
            parts.append(f"setup {letter} chat is supported by the owner-approved extension {extended[1]['key']} of "
                         f"{extended[1]['source']} (that record measured an earlier build; this build was not "
                         "retested live)")
        else:
            parts.append(f"setup {letter} is pending (setup {letter} has not been measured on this build)")
    return "On this build, " + " and ".join(parts)


def chat_support_line(registry: bytes, identity: str) -> str:
    """Describe the qualifying entries for this package, and identify older records separately. Without the
    package's files nothing can be shown to be extended: an extension is then listed and applied to nothing."""
    return chat_support(registry, identity, None)


def chat_support(registry: bytes, identity: str, files: dict[str, bytes] | None) -> str:
    """VERSION's chat_support line. ``files``: the application's files as packaged. With them, a setup that no
    record of this build approves and that the owner's one extension extends to this build (``chat_extended``) is
    said as supported by extension, with the record it extends, each changed file's checksums and that this build
    was not retested live."""
    current, history = chat_approvals(registry, identity)
    extended = chat_extended(registry, identity, files)
    if extended is not None and current[extended[0]]:
        extended = None  # a record of this very build approves the setup: nothing rests on the extension
    unused = [] if extended is not None else [str(entry["key"]) for entry in chat_extensions(registry)]
    if extended is not None:
        entry = extended[1]
        history = [rid for rid in history if rid != entry["source"]]
        kept = (f". Kept as history, covering nothing in this build: {', '.join(history)} (each a record of another "
                "build or of the earlier criteria, or one that is not an approval: pending, withdrawn or incomplete)"
                if history else "")
        said = "; ".join(
            f"setup {letter} ({what}): " + (", ".join(current[setup]) if current[setup] else
                                           f"supported by extension {entry['key']} of {entry['source']}"
                                           if setup == extended[0] else "pending")
            for setup, letter, what, _ in CHAT_SETUPS)
        listed: list[tuple[str, str, str]] = entry["files"]  # type: ignore[assignment]
        changed = "; ".join(f"{name} {before} -> {after}" for name, before, after in listed)
        return ("chat_support=supported by the owner's extension of a measured chat approval, said as an extension "
                "and never as an approval record of this build: " + said + f". By the owner's decision of "
                f"{entry['approved_on']} the approval that {entry['source']} measured on an earlier build (runtime "
                f"identity {entry['measured']}) is extended, once, to this build (runtime identity {identity}; the "
                f"runtime of commit {entry['commit']}). The two builds differ in exactly {len(listed)} files of the "
                f"runtime, each named here with its SHA-256 before and after: {changed}. THIS BUILD WAS NOT RETESTED "
                "LIVE: no walk, camera or live trial used it, and every figure of that record is of the earlier "
                "build. Visual chat starts without the validation label only in a launch of the extended setup that "
                "the record covers in everything but the build (its scene model and llama.cpp build, the device and "
                "its system software), as the runtime decides at each launch, where it checks the whole record and "
                "compares every listed checksum with the installed files, and check.sh says beforehand as "
                "chat_support=supported_by_extension; every other launch of chat is an experimental validation run. "
                "A further change to any file of the runtime ends the extension. In setup B face recognition and "
                "identity retention stay experimental. Answers are advisory" + kept + "\n")
    history = sorted([*history, *unused])
    kept = (f". Kept as history, covering nothing in this build: {', '.join(history)} (each a record of another build "
            "or of the earlier criteria, or one that is not an approval: pending, withdrawn or incomplete"
            + ("; an extension that is not shown to be this build's extends nothing" if unused else "") + ")"
            if history else "")
    said = "; ".join(f"setup {letter} ({what}): " + (", ".join(current[setup]) if current[setup] else "pending")
                     for setup, letter, what, _ in CHAT_SETUPS)
    if not any(current.values()):
        return ("chat_support=experimental validation run only: this build has no approved chat setup (" + said
                + "), so every launch of visual chat from this package is a validation run, said as such "
                "(QUICKSTART.md, section 9). No option, file, setting or earlier record stands for an approval"
                + kept + "\n")
    return ("chat_support=chat approval record(s) of this build as its registry states them, each for exactly one "
            "setup: " + said + ". Visual chat starts without the validation label only in a launch of an approved "
            "setup that its record covers exactly (this build, its scene model and llama.cpp build, the device and "
            "its system software), as the runtime decides at each launch, where it checks the whole record again, "
            "and check.sh says beforehand; every other launch of chat is an experimental validation run. In setup B "
            "face recognition and identity retention stay experimental. Answers are advisory in both" + kept + "\n")


def package_members(revision: int, *, worktree: bool = False) -> tuple[str, dict[str, bytes]]:
    """(the package's name, its files by relative path). ``worktree``: for the package's own tests only: the files
    as they are in the working directory (still only paths that Git tracks or that the tests name), marked as such.
    In both forms the application files that differ from ACCEPTED must be exactly CHANGED_SINCE_ACCEPTED, and the
    package's own files that differ from the previous revision's exactly PACKAGE_FILES_CHANGED."""
    head = git("rev-parse", "HEAD").decode().strip()
    if worktree:
        app_files = working_files(APP_TREE) + list(GUARD_FILES)
        package_files = sorted(str(path.relative_to(REPO)) for path in (REPO / PACKAGE_SOURCE).rglob("*")
                               if path.is_file() and "__pycache__" not in path.parts)
    else:
        app_files = tracked(APP_TREE) + list(GUARD_FILES)
        package_files = tracked(PACKAGE_SOURCE)
        if git("status", "--porcelain", "--", APP_TREE, *GUARD_FILES, PACKAGE_SOURCE, LICENSE_FILE, SECURITY_FILE).strip():
            raise SystemExit("STOP: uncommitted changes under the packaged paths; commit them first")
    application_files = {path: read(path, worktree) for path in app_files}
    own_files = {path[len(PACKAGE_SOURCE) + 1:]: read(path, worktree) for path in package_files}
    for root_file in (LICENSE_FILE, SECURITY_FILE):
        if root_file in own_files:
            raise SystemExit(f"STOP: {PACKAGE_SOURCE}/{root_file} would hide the repository's own {root_file}")
    # what is packaged (HEAD, or the working tree for the tests) against the accepted commit and against the previous
    # revision of the package: by content, so a new file counts as well as a changed one
    accepted = blobs(ACCEPTED, APP_TREE, *GUARD_FILES)
    declared_exactly(differing(accepted, application_files), CHANGED_SINCE_ACCEPTED,
                     f"the application files that differ from the accepted commit {ACCEPTED[:7]}")
    previous = {path[len(PACKAGE_SOURCE) + 1:]: blob for path, blob in blobs(PREVIOUS_PACKAGE_COMMIT, PACKAGE_SOURCE).items()}
    declared_exactly(differing(previous, own_files), PACKAGE_FILES_CHANGED,
                     f"the package's own files that differ from {PREVIOUS_PACKAGE_NAME}")
    licence = read(LICENSE_FILE, worktree)
    version_line = [line for line in application_files[VERSION_FILE].decode().splitlines() if line.startswith("__version__ = ")]
    if len(version_line) != 1:
        raise SystemExit(f"STOP: {VERSION_FILE} does not hold exactly one __version__ line")
    app_version = version_line[0].split('"')[1]
    members: dict[str, bytes] = dict(own_files)
    members[LICENSE_FILE] = licence
    members[SECURITY_FILE] = read(SECURITY_FILE, worktree)
    for path, content in application_files.items():
        members[f"app/{path}"] = content
    changed = sorted(CHANGED_SINCE_ACCEPTED)

    def before(commit: str, path: str, known: dict[str, str]) -> str:
        return hashlib.sha256(git("show", f"{commit}:{path}")).hexdigest() if path in known else "absent (a new file)"

    sums = {path: (before(ACCEPTED, path, accepted), hashlib.sha256(application_files[path]).hexdigest())
            for path in changed}
    identity = packaged_identity(application_files)
    registry = application_files.get(CHAT_REGISTRY, b"")
    current, _ = chat_approvals(registry, identity)
    status = chat_file_status(current, chat_extended(registry, identity, application_files))
    mark = modification_mark({path: packaged for path, (_, packaged) in sums.items()})
    name = (f"sentinel-personal-beta-{ACCEPTED[:7]}" + (f"-mod{mark[:7]}" if changed else "") + f"-r{revision}"
            + ("-worktree" if worktree else ""))
    if changed:
        application = (f"application=the accepted code with {len(changed)} file(s) changed or added after acceptance "
                       "(below); this is NOT the unchanged accepted build\n"
                       f"modification_mark={mark}\n")
        for path in changed:
            reason, run_with = CHANGED_SINCE_ACCEPTED[path]
            application += (f"changed_file=app/{path} accepted_sha256={sums[path][0]} packaged_sha256={sums[path][1]}\n"
                            f"changed_file_reason=app/{path}: {reason.replace(_CHAT_STATUS, status)}\n"
                            f"changed_file_run_with=app/{path}: {run_with.replace(_CHAT_STATUS, status)}\n")
        application += (f"unchanged_from_accepted={len(app_files) - len(changed)} application files: every other "
                        f"file under app/{APP_TREE} and app/{GUARD_FILES[0].rsplit('/', 1)[0]}\n")
    else:
        application = f"application=the accepted code, unchanged ({len(app_files)} files)\n"
    own = (f"package_files_changed_since={PREVIOUS_PACKAGE_NAME} (package_commit {PREVIOUS_PACKAGE_COMMIT}): "
           f"{len(PACKAGE_FILES_CHANGED)} of the package's own files (below); VERSION and SHA256SUMS are written "
           "anew for every package\n")
    for path in sorted(PACKAGE_FILES_CHANGED):
        was = before(PREVIOUS_PACKAGE_COMMIT, f"{PACKAGE_SOURCE}/{path}", {f"{PACKAGE_SOURCE}/{key}": value
                                                                         for key, value in previous.items()})
        packaged = (hashlib.sha256(own_files[path]).hexdigest() if path in own_files
                    else "absent (removed from the package)")
        own += (f"package_file_changed={path} previous_sha256={was} packaged_sha256={packaged}\n"
                f"package_file_changed_reason={path}: {PACKAGE_FILES_CHANGED[path].replace(_CHAT_STATUS, status)}\n")
    # computed, never declared: every file of the package that the revision with recorded real-device evidence did
    # not have in this form. (Beta.2 fix14: this said "the only revision that ran for real"; builds of revision 10
    # have been launched on the reference device since, which is said under core_monitoring and is evidence for no
    # file in the form packaged here.)
    evidence = {path[len(PACKAGE_SOURCE) + 1:]: blob
                for path, blob in blobs(REAL_EVIDENCE_PACKAGE_COMMIT, PACKAGE_SOURCE).items()}
    unproven = [path for path in differing(evidence, own_files) if path in own_files]  # a removed file runs nowhere
    own += (f"package_files_without_real_device_evidence={len(unproven)} of the package's own files differ from "
            f"{REAL_EVIDENCE_PACKAGE_NAME} (package_commit {REAL_EVIDENCE_PACKAGE_COMMIT}), the only revision with "
            "recorded real-device evidence of its installation, builds and export, or are new since: "
            f"{' '.join(unproven)}; and {LICENSE_FILE}, which no earlier revision held. Builds of revision 10 have "
            "since been launched on the reference device (core_monitoring below): observations, and no evidence for "
            "a file in the form packaged here\n")
    version = (f"{name}\n"
               f"accepted_code_commit={ACCEPTED}\n"
               f"{application}"
               f"{own}"
               f"package_commit={head}{' (working tree, not a release)' if worktree else ''}\n"
               f"package_revision={revision}\n"
               f"application_version={app_version}\n"
               "status=experimental tester pre-release; validates and admits nothing; not accepted for production\n"
               "release_designation=v2.0.0-beta.2: the name of a pre-release only. It records no new validation "
               "result, no acceptance and no change of any feature's status\n"
               "revision_status=Revision 10 belongs to beta.2. The beta.1 archive was revision 9.\n"
               f"license=MIT for the files in this package ({LICENSE_FILE}, sha256 {hashlib.sha256(licence).hexdigest()}: "
               "the repository's own licence file at the package commit). The Python packages and model files that "
               "its scripts download, and what is built on the device, are not in this package and keep their own "
               "licences, among them AGPL-3.0, the LFM Open License v1.0 and NVIDIA's agreements "
               "(THIRD_PARTY_NOTICES.md)\n"
               "launch=the default admission admits only the reference device's own detector engine, llama.cpp build "
               "and model-file copies, and REFUSES on another Jetson. The opt-in device-artifacts route "
               "(QUICKSTART.md, section 1) identifies a tester's own files, for core monitoring (the detector "
               "engine alone; no enrollment) and for experimental validation runs of the optional features, and "
               "validates nothing about that device's resources (resource validation pending)\n"
               "core_monitoring=what a new installation starts: person detection and tracking, zones, incidents on "
               "the device, the live view; face recognition and visual chat only if the tester's configuration "
               "enables them. LAUNCHED ON THE REFERENCE DEVICE BY EARLIER BUILDS ONLY, never by this build: in a "
               "rehearsal of this revision on 23 November 2026, and by the build named mod56f7042, which was "
               "installed and tested there on 17 December 2026 and two of whose core-monitoring runs the memory "
               "guard stopped on one page swapped in each (changed_file_reason above). Those runs are one device's "
               "observations; they are not this build's, whose files changed since (named above) have run nowhere, "
               "and they establish no memory need: none is measured as a requirement, and the launcher uses the "
               "memory guard's existing start conditions for it (on-device admission evidence pending). (Beta.2 "
               "fix14: until then this line read 'NEVER LAUNCHED on any device' beside that account.)\n"
               f"runtime_identity={identity} (the SHA-256 over the packaged runtime's "
               "own files, which a chat approval record names: scene.chat_admission.code_identity)\n"
               f"{chat_support(registry, identity, application_files)}"
               "route_verified=with revision 5, once, on the reference device's own real builds: the record, its "
               "verification and the route's decisions for that record (2026-11-15; no camera, no model loaded). "
               "check.sh stopped there at the missing enrollment, as it must: the complete check and a launch through "
               "the route have NEVER RUN. NEVER RUN ON ANOTHER DEVICE; never with a camera\n"
               "real_device_evidence=revision 5 only, on the reference device, without a camera: installation, the "
               "Python environment, the downloads, the llama.cpp build (53 minutes, two jobs), the engine export "
               "(187 s, started with 6,950,408,192 B MemFree, lowest 2,622,537,728 B, no swap used; after one failure "
               "and one monitor stop), the record and its verification. One device, one completed export: the least "
               "memory and the time an export needs are not known\n"
               "this_revision_verified=offline only: the package's tests, with temporary directories, synthetic "
               "files and stand-ins, and for the dashboard's script the repository's tests in a test browser. That "
               "holds for revision 6's packaging changes (the installation's own cache locations, guarded-build.sh), "
               "for revision 7's documents, licence and notice files, for revision 8's corrections (the release "
               "designation and version string, how two documents name the licence file), for revision 9's change "
               "(one file of the application, the dashboard's script: how the Ask panel's conversation is followed "
               "while it is resized) and for this revision's changes (six files of the application: which "
               "observations may notify a channel, the incident database's schemas 4 and 5, and a linked successor incident "
               "after a zone's rule is edited; the guard's core readiness and the route's record of features; the "
               "launcher's core monitoring without enrollment, its read-only Ready state and bounded wait; the "
               "dashboard's incidents of earlier runs and each incident's run, also through the launcher with "
               "synthetic devices in a test browser; an incident's opening observation on its page and in the "
               "dashboard's preview; zone timing and the zone diagnostic, with synthetic frames and tracks and, "
               "for the diagnostic's drawing, this device's OpenCV on synthetic pictures; the zone entries a case "
               "states on the dashboard and what an ended presence records, with synthetic observations and "
               "labelled synthetic replays; detector health, with synthetic frames and a fake detector through the "
               "runtime loop; incident recording health, with real read-only and full volumes in a namespace; "
               "notification timeout validation with local YAML files) alike: "
               "the archive carrying the new record has had no live launch on any device. "
               "The 24 December trial covered setup B chat on the earlier runtime at 7c0fa5c. "
               "The chat_support line gives the registry decision for these files. "
               "Recognition and retention remain experimental.\n")
    members["VERSION"] = version.encode()
    sums = "".join(f"{hashlib.sha256(members[path]).hexdigest()}  {path}\n" for path in sorted(members))
    members["SHA256SUMS"] = sums.encode()
    return name, members


def modification_mark(packaged: dict[str, str]) -> str:
    """One SHA-256 over the changed files' paths and packaged SHA-256 values: the same changes, the same mark."""
    return hashlib.sha256("".join(f"{packaged[path]}  app/{path}\n" for path in sorted(packaged)).encode()).hexdigest()


def write_tree(members: dict[str, bytes], folder: Path) -> None:
    """The package extracted into ``folder`` (as tar would leave it)."""
    for path, content in members.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(0o755 if path.endswith(EXECUTABLE) else 0o644)


def build(out: Path, revision: int) -> Path:
    name, members = package_members(revision)
    stamp = int(git("show", "-s", "--format=%ct", "HEAD").decode().strip())
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(members):
            info = tarfile.TarInfo(f"{name}/{path}")
            info.size = len(members[path])
            info.mtime = stamp
            info.mode = 0o755 if path.endswith(EXECUTABLE) else 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            archive.addfile(info, io.BytesIO(members[path]))
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o700)
    target = out / f"{name}.tar.gz"
    for existing in (target, out / f"{name}.tar.gz.sha256"):
        if existing.exists() or existing.is_symlink():  # an archive that was handed out is never replaced in place
            raise SystemExit(f"STOP: {existing} already exists and is not replaced; choose another --out or revision")
    with target.open("wb") as handle, gzip.GzipFile(fileobj=handle, mode="wb", mtime=0, filename="") as packed:
        packed.write(raw.getvalue())
    target.chmod(0o600)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (out / f"{name}.tar.gz.sha256").write_text(f"{digest}  {target.name}\n")
    print(f"archive={target}")
    print(f"sha256={digest}")
    print(f"files={len(members)} bytes={target.stat().st_size} package_commit={git('rev-parse', 'HEAD').decode().strip()}")
    return target


# Beta.2 fix15 (the independent review of 20 December 2026, finding 9). An archive's file name carries the accepted
# commit, the modification mark and the revision; none of them changes when only tests change, so three archives of
# one batch had the same name and different contents, told apart only by their SHA-256 and by package_commit in
# VERSION. A candidate is therefore also written into a folder of its own, named by the FULL commit it was built
# from, with a record that binds the file name, the bytes, the SHA-256 and that commit. A folder is written once and
# never changed: the same commit built again must give the same bytes, and anything else is refused.
# packaging/verify_candidate.py holds an archive against the record before anything is installed.
CANDIDATE_SCHEMA = "sentinel-candidate/1"
CANDIDATE_RECORD = "CANDIDATE.json"


def record_candidate(target: Path, candidates: Path) -> Path:
    """Writes the built archive ``target``, its ``.sha256`` and ``CANDIDATE.json`` into ``candidates/<full commit>``
    (the commit the archive's own VERSION names), read-only, and returns that folder. A folder that already holds
    this commit's candidate is left exactly as it is when the archive is byte for byte the same, and the build is
    stopped when it is not: a candidate is never replaced."""
    content = target.read_bytes()
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        names = [member.name for member in archive if member.isfile()]
        name = names[0].split("/")[0]
        version = archive.extractfile(f"{name}/VERSION").read().decode()
    stated = dict(line.split("=", 1) for line in version.splitlines() if "=" in line)
    commit = stated.get("package_commit", "")
    if len(commit) != 40 or not all(ch in "0123456789abcdef" for ch in commit):
        raise SystemExit("STOP: this archive names no full package_commit (a build of a working tree is no candidate)")
    record = {"schema": CANDIDATE_SCHEMA, "archive": target.name, "package": name, "bytes": len(content),
              "sha256": hashlib.sha256(content).hexdigest(), "package_commit": commit,
              "modification_mark": stated.get("modification_mark", ""), "revision": int(name.rsplit("-r", 1)[1]),
              "files": len(names)}
    text = json.dumps(record, indent=1, sort_keys=True) + "\n"
    folder = candidates / commit
    if folder.exists():
        held = folder / target.name
        if (not held.is_file() or held.read_bytes() != content or not (folder / CANDIDATE_RECORD).is_file()
                or (folder / CANDIDATE_RECORD).read_text() != text):
            raise SystemExit(f"STOP: {folder} already holds another archive or record for this commit; a candidate "
                             "is never replaced")
        return folder
    candidates.mkdir(parents=True, exist_ok=True)
    folder.mkdir(mode=0o700)
    for path, data in ((folder / target.name, content),
                       (folder / f"{target.name}.sha256", f"{record['sha256']}  {target.name}\n".encode()),
                       (folder / CANDIDATE_RECORD, text.encode())):
        with open(path, "xb") as handle:  # never over a file that is there
            handle.write(data)
        path.chmod(0o400)
    folder.chmod(0o500)
    print(f"candidate={folder}")
    print(f"candidate_record={folder / CANDIDATE_RECORD}")
    return folder


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="a directory outside the repository")
    parser.add_argument("--revision", type=int, default=DEFAULT_REVISION)
    parser.add_argument("--candidate-dir", type=Path, default=None, metavar="DIR",
                        help="also write the archive, its .sha256 and CANDIDATE.json into DIR/<full commit>/, "
                             "read-only and never replaced (outside the repository); packaging/verify_candidate.py "
                             "checks an archive against that record before it is installed")
    args = parser.parse_args()
    out = args.out.expanduser().resolve()
    if REPO == out or REPO in out.parents:
        raise SystemExit("STOP: --out must be outside the repository: an archive is never committed")
    candidates = None if args.candidate_dir is None else args.candidate_dir.expanduser().resolve()
    if candidates is not None and (REPO == candidates or REPO in candidates.parents):
        raise SystemExit("STOP: --candidate-dir must be outside the repository: an archive is never committed")
    target = build(out, args.revision)
    if candidates is not None:
        record_candidate(target, candidates)
    return 0


if __name__ == "__main__":
    sys.exit(main())
