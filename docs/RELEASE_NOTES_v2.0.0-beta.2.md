# Sentinel v2.0.0-beta.2

The [published prerelease](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v2.0.0-beta.2)
uses application version `2.0.0b2` and tester package revision 10, built from
[`890e65e`](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/commit/890e65e8bd6eea99456c62503ceec67b0058498d).
See the [Wiki](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki) for setup and the dashboard.
[Implementation status](IMPLEMENTATION_STATUS.md) records the changes and checks for each build.

This is a supervised, single-camera beta for one Jetson. It has no production acceptance.

## Visual chat: what is and is not claimed

- **Core monitoring is the default** and needs no enrollment, no face weights and no scene model: person detection
  and tracking, zones, incidents on the device, the live view.
- **Visual chat is opt-in, local and advisory** (LFM3-VL-2B through llama.cpp on the GPU; one Jetson Orin Nano
  Super; one camera stream). It answers questions about one identified frame, recorded facts from the system's own
  records, same-frame follow-ups, a refreshed frame, a digitally zoomed region of a held picture and a scan of the
  visible room in four parts. It performs no action, names nobody, and no model-only claim leaves the device.
- **Chat approval is specific to a runtime and a setup. Setup B is supported by an owner-approved extension.
  Setup A is pending for this release.** Setup A uses a 640 × 480 substream with face recognition off.
  Setup B uses the main stream with one enrollment, face recognition and track-once retention. Recognition
  and retention are experimental, and Setup B cases stay in validation history.
- **Setup B extension, 25 December 2026.** The owner extended the Setup B chat approval
  `chatqual-obs-20261224t151503z` once to this release, as `chatext-obs-20261224t151503z-20261225`.
  The release was not retested live. No walk, camera session or trial used it. The measured runtime
  (`7c0fa5c`) and this release differ in five files. `web/dashboard.css` and `web/dashboard.js` carry the
  zone editor and conversation scrolling changes below. `cli.py`, `scene/chat_admission.py` and
  `status_page.py` carry the extension rule and its wording. `VERSION` lists every file with its SHA-256
  before and after. At each launch Sentinel recomputes the measured identity from the installed files with
  only those five earlier checksums restored. A mismatch in any file leaves chat as a validation run. The
  extension does not pass to a later build, to Setup A, or to another device or model. The dashboard, the
  launcher and `VERSION` say "Supported by extension". Every figure in the 24 December record describes the
  earlier runtime.
- **Conversation scrolling.** Once a long conversation reaches its end, a further swipe or wheel movement
  can scroll the dashboard. The change also corrects a small shift of the question field at fractional zoom.
- **Zone editor.** The draft preview reserves room for wrapped text and reduces space between controls on
  narrow displays. This changes the runtime identity. The Setup B record
  `chatqual-obs-20261224t151503z` covered the reference Jetson Orin Nano Super
  with L4T 36.4.7, kernel 5.15.148-tegra, the pinned detector and LFM3-VL-2B files and one 2304 × 1296 main stream.
- **24 December trial and decision.** The owner ran the runtime from `7c0fa5c` for 30 minutes on one Jetson.
  Both readings agreed on all 47 checks and the independent audit passed. Chat answered 201 requests.
  All five cases received reports on time. The slowest checkpoint was 19.61 fps. System memory pressure
  peaked at 4.547 GB against a 4.8 GB stop threshold, without swap activity. Maximum scene wait was
  1,501.5 ms against the 2,000 ms limit.
- **Timing exception.** All three questions selected for the walking cues finished normally. Two other
  questions were interrupted by actual cases. A later long question overlapped the first delayed step's case.
  A short question overlapped an uncued crossing. The owner confirmed both additional crossings and accepted
  the timing deviations for Setup B chat only. This does not demonstrate repeatable interruption on cue.
- **What Check 23 covers, exactly.** Record `chatqual-obs-20261223t153101z` approved the measured runtime
  (identity `3cfc98a4…`, package `558ccc5`) on Jetson Orin Nano Super, L4T 36.4.7, kernel 5.15.148-tegra and the
  pinned reference files, with one 640 × 480 substream, scene analysis and chat, without face recognition. That
  is setup A's configuration on the earlier build. Fix19 changed runtime and page files, so the record does not
  cover this candidate: it is kept unchanged as history, and no surface presents it as current.
- **Check 23, 23 December 2026.** Package `558ccc5`, recorder and reader `36d3a45`. In 30 minutes
  the model answered 233 requests. Every capture reached 14.94 fps or more. Peak pressure was
  4.018 GB, with no swap activity. All five cases got an on-time report. The longest scene wait was
  1,035.3 ms against a 2,000 ms limit. Both readings agreed and the independent audit passed.
- **Maintainer decision.** The maintainer accepted the uncued return that interrupted one short
  question and the merged early entry. The three cued long questions finished before their entries.
  No repeat was required. The result does not demonstrate reproducible cue timing, memory recovery
  under pressure, answer accuracy or unattended reliability.
- **Face recognition and identity retention remain experimental** until beta.3, with every recognition improvement
  of beta.2 kept, also in setup B: there only chat is being qualified, and the dashboard and the launcher keep
  the experimental notice for recognition and retention beside an approved chat. Deferred to beta.3 and not
  claimed here: recognition accuracy, false matches, two people crossing, occlusion, lost or reused tracks, and
  revocation. Automatic doorway realignment by the scene model is deferred until after beta.2; manual positioning
  and the current zone are unchanged.

## Live monitoring

Use `bash start.sh --until-stopped` for a single monitoring run without a scheduled stop.
The strict memory guard remains active. Ctrl-C in the launcher or `bash stop.sh` ends the run.
Setup B chat is supported by extension in this build. Every other chat launch is a validation run.
Qualification runs stay timed. Face recognition and identity
retention remain experimental and the run uses validation history.

## What changed for chat in beta.2 fix19

- **Admission is exact and separate for two setups.** A run is told which setup it is and whether a record of
  that setup covers it; a record of the other setup is never looked at. Before, a launch with face recognition
  was compared with the one record's features and refused at `features_face`, the launcher forced the validation
  flag whenever face recognition was selected, and the build's help listed any sound record as its own
  whichever build the record named.
- **A record names more of what it measured:** its setup, the run options, the stream and its picture size, the
  detector engine, for setup B the face pipeline, retention rule and weights, the guard's 4,800,000,000 B stop
  and strict swap rule, the load's cadence and span, the four captures with their frame rates, that every part of
  the setup stayed on, and that nothing was switched. Its evidence is the report, an identical second reading,
  the checksum list and the independent audit's result.
- **What a run loaded is confirmed after loading, and the label follows what is in effect.** "Visual chat ·
  Supported" is shown only on the runtime's own statement, while the approved setup is in effect and chat is
  available, and as a claim of now: a page that is no longer current says "last reported as supported". Under
  the extension the label is "Visual chat · Supported by extension", with "Not retested live on this build." An
  approval is of the setup exactly, so while it is not in effect questions about the picture wait and chat says
  why: before a picture of the measured size has been read and the detector has answered for it; with another
  picture size; with scene analysis or (setup B) face recognition switched off. When the scene model or face
  recognition has stopped, or the gallery changed during the run, they stay closed until the next start. A
  question that had not started when the wait began is ended. The launcher's closing lines say that chat ran as
  supported only when the run became ready as the approved setup and the runtime's own stop line says the setup
  was in effect at some time of the run; otherwise they say which it was (never in effect, not ready, not
  started, not known).
- **A setup also binds the configuration.** A run is a setup only with every timing, limit and rule that the
  measured behaviour rests on at its measured value (capture, freshness, scene analysis and its server, hazard
  and incident rules, and in setup B every identity rule). A scene deadline of two minutes would make "no missed
  scene deadline" empty, and a face result accepted a minute late is another face pipeline: such a run is not the
  setup, with or without a record, and it names the changed values.
- **Qualification is separate for each setup and always a timed validation run:** `--chat-qualification` takes
  either setup, with the setup's own readiness requirement, and is refused before the camera is opened when the
  launch is not exactly its setup; the reader is asked for one setup (`--setup`), refuses evidence of the other
  or of two runs put together, and for setup B requires face recognition loaded with one enrollment and at work
  at every capture. The guard seals each status capture it saves, and the reader requires each to be that file.
  The run is exactly 1,800 s, the load never silent for more than 30 s, the guard's samples cover it from
  readiness to the stop. An interruption counts only when a case of the run's own store opened while that
  question was running. A report holds no personal detail. The reader proposes PENDING only, and only from two
  identical readings and an independent audit that recounts every figure from the evidence.
- **Evidence boundary.** Synthetic tests exercise both setups. The live trial covered Setup B chat at
  `7c0fa5c`. This archive includes a newer dashboard and has had no live launch. Its Setup B chat support is
  the owner's extension of that trial.

## What changed for chat in beta.2 fix16

- **A message that asks chat to do something is answered by Sentinel itself, from fixed text**, before any keyword
  selects records and before the picture's path. On 21 December 2026 "Can you edit my doorway zone?" and "Can you
  pan or tilt the camera?" were answered "Yes." by the scene model, and "Are you able to send alerts for me?" with a
  count of incidents. The answer now says what chat can and cannot do and where the operator's own control is; the
  model, the records, the frame and every control handler are untouched, and the card says whose answer it is.
- **How many people or visits there were** is answered from the records: each zone case's presences, the fewest
  visits they can be and what is undecided, and that no count of people is recorded. Before, such a question went
  to the scene model with one current frame.
- **Monitoring first, checked under load with synthetic inputs:** one question at a time and one per interval; an
  incident's scene job ends a running question at once; a deadline ends a slow request; a late reply is never
  shown; a memory reading that is no number of bytes closes chat as an unreadable one does; a scene worker that has
  stopped is said as that, not as "busy".
- **Starting chat when memory is short:** the launcher's verification no longer reads the model files into the page
  cache; NOT READY says what holds the memory (the cache, the two model files' measured share, desktop processes
  including a virtual desktop that no display manager owns, the logins); and on the operator's typed RELEASE, only
  the cached pages of the two verified model files are given back. No limit, checksum or guard rule changed.
- **The zone editor on a phone with its keyboard up** (390 x 415): the name field, the device's answer for the
  draft and Show the picture are in the window whole.
- **The question box stays where it is while the live picture changes by itself** (at a phone's width, in a browser
  without scroll anchoring): the picture's change to PAUSED when it leaves the window made its label 50 px higher,
  and turning the live view off removed 354 px, and the box under them moved by as much. Checked in WebKitGTK and
  Chromium on the reference device. Separate synthetic checks on Mac Chrome and Safari preserved the draft
  when the preview disappeared. On Safari 27.3 a growing track list previously moved the field by 1.47 CSS px.
  With the correction the measured shift was 0.6 CSS px at the tested zoom. Real phone testing remains open. A reader outside the field is not
  covered: their page still moves by as much there.

## Still missing (nothing here is claimed)

- **Chat on this runtime.** No live measurement exists for it. Setup B is supported by the owner's extension
  without a live retest. Setup A awaits qualification.
- Face recognition in setup B: accuracy, false matches, two people crossing, occlusion, lost or reused tracks and
  revocation (beta.3).
- Real recovery from chat memory pressure and a repeatable interruption of a cued long question.
  The earlier swap stop remains unexplained. This run began with empty swap.
- The measured cost of chat against core monitoring alone on matched runs.
- Answer accuracy: no claim is made, and no record would make one.
