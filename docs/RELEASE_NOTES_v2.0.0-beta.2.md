# Sentinel v2.0.0-beta.2 candidate

This candidate uses application version `2.0.0b2` and tester package revision 10.
[Implementation status](IMPLEMENTATION_STATUS.md) records the changes and checks for each build.
The maintainer will decide whether to publish after reviewing the results listed under “Still missing”.

This is a supervised, single-camera beta for one Jetson. It has no production acceptance.

## Visual chat: what is and is not claimed

- **Core monitoring is the default** and needs no enrollment, no face weights and no scene model: person detection
  and tracking, zones, incidents on the device, the live view.
- **Visual chat is opt-in, local and advisory** (LFM3-VL-2B through llama.cpp on the GPU; one Jetson Orin Nano
  Super; one substream). It answers questions about one identified frame, recorded facts from the system's own
  records, same-frame follow-ups, a refreshed frame, a digitally zoomed region of a held picture and a scan of the
  visible room in four parts. It performs no action, names nobody, and no model-only claim leaves the device.
- **Supported on the reference setup.** Record `chatqual-obs-20261223t153101z` covers the measured
  runtime on Jetson Orin Nano Super, L4T 36.4.7, kernel 5.15.148-tegra and pinned reference files.
  Monitoring uses one 640 × 480 substream with scene analysis and chat, without face recognition.
  Other configurations keep their validation requirements. The package checks this on each launch.
- **Check 23, 23 December 2026.** Package `558ccc5`, recorder and reader `36d3a45`. In 30 minutes
  the model answered 233 requests. Every capture reached 14.94 fps or more. Peak pressure was
  4.018 GB, with no swap activity. All five cases got an on-time report. The longest scene wait was
  1,035.3 ms against a 2,000 ms limit. Both readings agreed and the independent audit passed.
- **Maintainer decision.** The maintainer accepted the uncued return that interrupted one short
  question and the merged early entry. The three cued long questions finished before their entries.
  No repeat was required. The result does not demonstrate reproducible cue timing, memory recovery
  under pressure, answer accuracy or unattended reliability.
- **Face recognition and identity retention remain experimental** until beta.3, with every recognition improvement
  of beta.2 kept. Automatic doorway realignment by the scene model is deferred until after beta.2; manual
  positioning and the current zone are unchanged.

## Live monitoring

Use `bash start.sh --until-stopped` for a single monitoring run without a scheduled stop.
The strict memory guard remains active. Ctrl-C in the launcher or `bash stop.sh` ends the run.
The owner build also allows the experimental main-stream face and chat combination.
This uses validation history. Qualification and all other validation sessions stay timed.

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

- Real recovery from chat memory pressure and a repeatable interruption of a cued long question.
  The earlier swap stop remains unexplained. This run began with empty swap.
- The measured cost of chat against core monitoring alone on matched runs.
- Answer accuracy: no claim is made, and no record would make one.
