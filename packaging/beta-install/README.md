# Sentinel personal beta: installation package for testers

This archive installs Sentinel v2 on your own NVIDIA Jetson, for experimental testing. It belongs to the
experimental pre-release **v2.0.0-beta.1** of Sentinel (application version `2.0.0b1`):
<https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases>

**The beta name is a release designation, not a validation result.**

**Start with [`QUICKSTART.md`](QUICKSTART.md).** It is the installation guide, in the order to follow. This page is
only the summary.

## What you should know first

- **A new installation starts core monitoring, and nobody is enrolled for it.** Person detection and tracking,
  the zones you write into your configuration (none are needed), incidents kept on the device and the live view.
  It needs the detector engine you build on your device, and no photos, gallery, passphrase or optional model.
  Face recognition and visual chat are optional, each by itself (`QUICKSTART.md`, section 7).
- **Experimental, and it validates nothing.** Face recognition, identity retention and chat run only as
  experimental validation-run features. Nothing here is accepted for production, and no feature is admitted for
  normal use. Visual chat runs without that label only from a build that carries a chat qualification record
  covering the launch exactly (one build, model, device and selection, measured once and read by a predeclared
  check); **this package's build carries no chat qualification record**, and nothing you set can stand for one
  (`QUICKSTART.md`, section 9). Chat answers; it performs no action.
- **The default check and launch refuse on your device.** The default admission accepts only the exact files of
  the reference device, and those are not in this archive. Your own files can be used only through the opt-in
  device-artifacts route (`--device-artifacts FILE`): for core monitoring, and for experimental validation runs of
  the optional features. `QUICKSTART.md`, section 1, says what that route does and does not do.
- **What has actually been run:**
  - Revision 5 of this package completed a camera-free build rehearsal on the reference device (one Jetson Orin
    Nano 8 GB): installation, the Python environment, the downloads, the llama.cpp build, the detector engine
    export, the record of those files and its verification.
  - Revision 6's packaging changes (the installation's own cache locations, `guarded-build.sh`), revision 7's
    documents, licence and notice files, revision 8's corrections (the release name and version string, how two
    documents name the licence file), revision 9's change (one file of the application, the dashboard's
    script: how the Ask panel's conversation is followed while a window is resized) and this revision's were
    checked **offline only**, with tests, temporary directories and stand-ins; the dashboard's script in a test
    browser.
  - This revision, 10, is **in development and not released**: the archive of v2.0.0-beta.1 is revision 9. It
    changes twenty-two application files and the launcher. The scene model's own unconfirmed fire/smoke warning stays
    on the device and is no longer queued for a notification channel (synthetic tests only; the launcher keeps
    channels off). In one incident database, the first entry after a zone is edited opens a new incident linked
    to the earlier one (synthetic tests only); through the launcher an edit takes effect at the next launch, which
    keeps its own incidents, and after a stop and a new launch the dashboard lists the earlier runs' incidents,
    each naming its run (synthetic tests and a test browser only). While a person is measured out of a zone, how
    long until their presence there ends is timed by the frames, and an opt-in zone diagnostic (`start.sh
    --zone-overlay`) shows on the live view what the zone rule saw and decided, frame by frame, with the last holds
    (synthetic tests only). A zone's case states its entries in the dashboard's list: how many, when each began, the
    measured time in the zone, and whether the person was seen leaving or why that is unknown; it asks for review
    only for an unknown departure nobody has acknowledged (synthetic tests and labelled synthetic replays only). A
    period in which person detection could not report on arriving video is kept as one health incident on the
    device (synthetic tests only). The dashboard says whether incident records can still be written and warns of a
    nearly full disk before writes fail (real read-only and full volumes in a test namespace only).
    And a new installation starts core monitoring
    with no enrollment: the launcher changes nothing on the device before START, says when memory is short and
    offers a bounded wait (stand-ins only: **no launch of core monitoring has been made on any device**, and its
    memory need has not been measured).
  - **Never run:** a complete launch from this package; the complete check on real builds; anything on another
    Jetson.
- **Stock JetPack is unverified.** The reference device runs L4T R36.4.7 with an Ubuntu 24.04 userland. On stock
  JetPack 6 (Ubuntu 22.04) `preflight.sh` says NOT VERIFIED and `install.sh` goes on only if you pass
  `--accept-unverified-platform`. It may work; nobody has tried.
- **Device resource validation is pending.** The launch gates and the memory guard's limits come from the
  reference device. Passing them shows nothing about your device.

## What is in the archive, and what is not

| In it | Not in it: you supply or make these yourself |
|---|---|
| Scripts and helpers, the pinned manifests, `QUICKSTART.md` | Your configuration (the camera address is typed at launch and never saved) |
| The application source under `app/` | The detector weights (downloaded from upstream by `fetch-assets.sh`) and the detector engine (built on your device), and the record of it: all that core monitoring needs |
| `VERSION` (exactly what this package is) and `SHA256SUMS` | Only for face recognition: your enrollment (photos of yourself, sealed with your own passphrase) and the face weights |
| `LICENSE` and `THIRD_PARTY_NOTICES.md` | Only for visual chat: the scene model files and the llama.cpp build (built on your device) |

No gallery, enrollment, credential, model, engine, device-artifacts record, recording or observation data of
anybody comes with it.

## The steps, and which of them touch a camera or face data

| Step | Command | Camera | Face data |
|---|---|---|---|
| Check the device | `bash preflight.sh` | no | none |
| Install | `bash install.sh` | no | none |
| Python environment, the detector weights | `bash setup-env.sh`, `bash fetch-assets.sh` | no | none |
| The engine build, under a memory monitor | `bash guarded-build.sh engine` | no | none |
| Record your files, then check | `bash record-artifacts.sh`, `bash check.sh --device-artifacts FILE` | no | none |
| Launch | `bash start.sh --device-artifacts FILE` | **yes, only after you type START** | core monitoring: none. With face recognition: **yes: faces in view are compared with your enrollment** |
| *Optional, visual chat:* its files and build | `bash fetch-assets.sh --features chat`, `bash guarded-build.sh llama --jobs 2` | no | none |
| *Optional, face recognition:* its files | `bash fetch-assets.sh --features face` | no | none (two face *model* files are downloaded; they describe nobody) |
| *Optional, face recognition:* your enrollment | `bash identity.sh enroll me --consent-confirmed --consent-date YYYY-MM-DD` | no | **yes: reads your photos and writes your sealed enrollment** |
| *Optional, visual chat:* a headless session (a separate step; never part of a launch) | `bash prepare-headless.sh`, later `bash prepare-headless.sh --restore` | no | none (it stops the desktop and drops the page cache only on your typed word for each) |
| Stop | Ctrl-C once, or `bash stop.sh` | ends the run | none |
| Remove | `bash uninstall.sh` | no | none (your data directory is kept) |
| Remove and delete your data | `bash uninstall.sh --delete-data` (shows what it deletes; asks DELETE) | no | **deletes your enrollment and your run records**, by location |

Memory preparation before the engine build (closing a desktop, releasing the page cache) is your own manual step;
no script does it for you. A launch never prepares memory either: it closes no program, stops no desktop and never
asks for sudo. Visual chat needs a headless session, which `prepare-headless.sh` prepares as a step of its own, on
your typed word for each change. The dashboard is reached through an SSH tunnel
(`ssh -N -o ExitOnForwardFailure=yes -L 18090:127.0.0.1:18090 <user>@<jetson>`) at
`http://127.0.0.1:18090/dashboard`. Details, recovery after an interrupted step and the operating limits are in
`QUICKSTART.md`.

## Licence

Sentinel's own files in this archive are under the MIT License: see `LICENSE`, the repository's own licence file,
at the top of the archive. The Python packages and
model files the scripts download, and the software you build, are **not** part of this archive and keep their own
licences, among them AGPL-3.0 (Ultralytics and the detector weights), the LFM Open License v1.0 (the scene model)
and NVIDIA's licence agreements. [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) lists each with its source.

Face embeddings are biometric data. Enrol only yourself, and do not point a camera at people or places where
local privacy law does not allow it.

## Reporting a problem

Report security problems privately using the instructions in `SECURITY.md` at the top of the extracted package.
[Read the security policy online](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/blob/master/SECURITY.md).

Open an installation issue:
<https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/issues/new?template=installation-issue.md>

The template asks for the first line of `VERSION`, the first lines of `bash preflight.sh`, the step and the exact
`STOP:` line. **The issue tracker is public.** Do not post the camera address, passwords, the gallery passphrase,
the control key, photos, footage, your enrollment, or whole log files: `guard/run.err` in a run's folder can name
your camera's host.
