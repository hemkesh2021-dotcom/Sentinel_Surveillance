# Sentinel v2.0.0-beta.2 candidate

This candidate uses application version `2.0.0b2` and tester package revision 10.
[Implementation status](IMPLEMENTATION_STATUS.md) records the changes and checks for each build.
The maintainer will decide whether to publish after reviewing the results listed under “Still missing”.

This is a supervised, single-camera beta for one Jetson. It has no production acceptance.

## Visual chat: what is and is not claimed

- **Core monitoring is the default** and needs no enrollment, no face weights and no scene model: person detection
  and tracking, zones, incidents on the device, the live view.
- **Visual chat is opt-in, local and advisory** (LFM3-VL-2B through llama.cpp on the GPU; one Jetson Orin Nano
  Super; one camera stream). It answers questions about one identified frame, recorded facts from the system's own
  records, same-frame follow-ups, a refreshed frame, a digitally zoomed region of a held picture and a scan of the
  visible room in four parts. It performs no action, names nobody, and no model-only claim leaves the device.
- **Two setups, each approved only by a record of its own for the exact build (fix19). Both are pending
  for this candidate.** Setup A: one 640 × 480 substream, core monitoring with scene analysis and chat, face
  recognition off. Setup B: one main stream, core monitoring with face recognition, scene analysis and chat, on
  the head-window face pipeline with track-once identity retention and one enrollment; a record of it covers chat
  alone. Until a supervised run of each on this candidate has been read twice, audited and approved by the
  maintainer, every launch of chat from this candidate is an experimental validation run. For a launch that is
  exactly its setup the launcher and the dashboard say which setup is pending; for one that is not (a run option,
  a changed timing or rule) the launcher names what differs. The package checks this on each launch.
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
The owner build also allows the main-stream face and chat combination (setup B): experimental
throughout while its approval is pending, and with chat approved its face recognition and identity
retention stay experimental. Either way it uses validation history. Qualification and all other
validation sessions stay timed.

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
  available, and as a claim of now: a page that is no longer current says "last reported as supported". An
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
- **Checked with synthetic records, simulated runs and stand-ins only.** No run of this candidate has been made
  on the device.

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
  Chromium on the reference device; not in Safari and not on a phone. A reader who is not writing a question is not
  covered: their page still moves by as much there.

## Still missing (nothing here is claimed)

- **A qualification run of setup A and one of setup B on this candidate**, each supervised, read twice, audited
  and decided by the maintainer. Neither has been run. No run of the combined configuration on an earlier build
  is evidence for either setup.
- Face recognition in setup B: accuracy, false matches, two people crossing, occlusion, lost or reused tracks and
  revocation (beta.3).
- Real recovery from chat memory pressure and a repeatable interruption of a cued long question.
  The earlier swap stop remains unexplained. This run began with empty swap.
- The measured cost of chat against core monitoring alone on matched runs.
- Answer accuracy: no claim is made, and no record would make one.
