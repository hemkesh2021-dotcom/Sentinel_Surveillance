# Sentinel v2.0.0-beta.2 — DRAFT release notes (not released)

**Status of this document: a draft, kept with the code it describes.** No tag `v2.0.0-beta.2` exists, nothing was
published, and the Python package still says `2.0.0b1`. The branch is `codex/beta2-core`; the latest candidate
package and what was and was not verified for it are in
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) (entries 14 to 26). These notes state what a release from
this branch would say, so that the documents cannot drift from the code while the work goes on. A release is the
maintainer's decision, after the device evidence listed under "Still missing".

Like beta.1, beta.2 would be an **experimental pre-release**: not production-accepted, and its name records no
validation result.

## Visual chat: what is and is not claimed

- **Core monitoring is the default** and needs no enrollment, no face weights and no scene model: person detection
  and tracking, zones, incidents on the device, the live view.
- **Visual chat is opt-in, local and advisory** (LFM3-VL-2B through llama.cpp on the GPU; one Jetson Orin Nano
  Super; one substream). It answers questions about one identified frame, recorded facts from the system's own
  records, same-frame follow-ups, a refreshed frame, a digitally zoomed region of a held picture and a scan of the
  visible room in four parts. It performs no action, names nobody, and no model-only claim leaves the device.
- **This build carries no chat qualification record.** Whether chat runs as *supported* or as an *experimental
  validation run* is one decision, made by the runtime for each launch from a qualification record carried in the
  build: a record names the exact build, scene model and llama.cpp build, device and system software, and selection
  (core monitoring with visual chat, no face recognition) that one measured run passed a predeclared reading with.
  The registry of records is empty, so **every launch of chat from this build is an experimental validation run**,
  said as such on every surface (the run, the help, the status, Features, the launcher, `check.sh`, the package's
  `VERSION`, the guides). No option, file or environment value stands for a record.
- **What would change that:** one supervised qualification run on the reference device
  (`start.sh --chat-qualification`, thirty minutes under the strict memory guard with a steady question load), its
  reading by `benchmarks/runner/chat_qualify.py` (memory within 5.0 GB steady and 5.4 GB peak, no scene deadline
  missed, the chat-induced scene delay within its limit, at least one running question ended for a scene check,
  real answers bound to their frames, nothing sent off the device), and the maintainer's own commit of the record.
  Four of that reading's limits are **proposed** and await the maintainer's decision. A record would cover that
  build, model, device and selection only: not face recognition with chat, and no other hardware.
- **Face recognition and identity retention remain experimental** until beta.3, with every recognition improvement
  of beta.2 kept. Automatic doorway realignment by the scene model is deferred until after beta.2; manual
  positioning and the current zone are unchanged.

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

- No run of this build with a camera or a model on any device. The run of 21 December 2026 (build `a27c544`,
  425 s, a validation run; 25 of 25 accepted model requests answered, 14.74 fps, 3.910 GB peak guard pressure, no
  pause, zero delivery attempts) is a comparison baseline for another build. It exercised neither pressure recovery
  nor cancellation and established no answer accuracy.
- The qualification run, its reading and the maintainer's decision on the proposed limits.
- Chat's pause and recovery under real memory pressure, and cancellation of a real in-flight request by a scene
  job, on the device (both shown with scripted inputs only; the separate preemption check is the device procedure).
- The measured cost of chat against core monitoring alone on matched runs.
- Answer accuracy: no claim is made, and no record would make one.
