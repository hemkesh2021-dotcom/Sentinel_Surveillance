# Sentinel personal beta: installing on your own Jetson

> **READ THIS FIRST.** On any Jetson but the reference device, the default `check.sh` and `start.sh` are refused:
> the default admission admits only the exact files it was measured with on the reference device, and those files
> are not in this package. Your own files can be used only through the **opt-in device-artifacts route**
> (`--device-artifacts FILE`): for **core monitoring**, which is what a new installation starts, and for
> **experimental validation runs** of the two optional features. That route checks that your files are the ones
> your own record names. It validates **nothing** about your device's memory use, speed or stability, and it has
> **never been run on another device**. Section 1 says exactly what it does and does not do. Nothing in this package
> works around admission, and you must not either (no copied private files, no changed file times, no edited record).

An experimental tester pre-release (Sentinel v2.0.0-beta.2, application version `2.0.0b2`), under the MIT License
(`LICENSE`; section 15). **The beta name is a release designation, not a validation result.** Face recognition and
identity retention remain experimental. Visual chat requires a matching record, and nothing you set can stand for one. Snapshots and external notifications are off. Testing with more
than one person is deferred.

**Visual chat has two setups. Setup B is supported by an owner-approved extension. Setup A is pending.**
Run `bash check.sh` before launch. The Setup B configuration on the reference device shows
`chat_support=supported_by_extension`. Every other chat launch shows `chat_support=validation_run`.
Core monitoring remains available without enrollment.
Setup A uses a 640 × 480 substream with faces off. Setup B uses a single main stream, face recognition,
one enrollment, track-once retention, scene analysis and visual chat. Recognition and retention are experimental.

The 24 December trial (`chatqual-obs-20261224t151503z`) measured Setup B chat on the runtime at `7c0fa5c`.
On 25 December 2026 the owner extended that approval once to this build, as
`chatext-obs-20261224t151503z-20261225`. This build was not retested live. It differs from the measured
runtime in five files. `web/dashboard.css` and `web/dashboard.js` changed the zone editor layout and
scrolling at the end of a conversation. `cli.py`, `scene/chat_admission.py` and `status_page.py` hold the
extension rule and its wording. `VERSION` lists each file with its SHA-256 before and after, and Sentinel
compares them with the installed files at every launch. Any other runtime change ends the extension.
Every figure in that record describes the earlier runtime. Check 23 (`chatqual-obs-20261223t153101z`)
measured the substream on the earlier build `558ccc5` and is kept as history.
See section 9 for the decision on each launch.

**A new installation starts core monitoring:** person detection and tracking, optional zones drawn in the
dashboard or set in the configuration, incidents kept on this device, and the live view. **Nobody is enrolled for it:**
it needs no photos, no gallery, no passphrase, no face weights, no llama.cpp build and no scene model, only the
detector engine you build here. Face recognition and visual chat are optional, each by itself, each with its own
requirements (section 7). An installation that an earlier revision configured keeps its configuration, and with it
what it starts.

**Nothing private comes with it:** no gallery or enrollment, no camera address or credential, no detector engine, no
llama.cpp build, no device-artifacts record, no observation data. For core monitoring you download the detector
weights, build the detector engine and record it, on your own device; an optional feature adds its own files.

**52 application files differ from the accepted build.** The package's name carries a modification mark (`-mod…`)
for that reason, and `VERSION` names each of them with the accepted and the packaged SHA-256, and every file of the
package itself that changed since revision 9. Everything else under `app/` equals `949da67`.

- The memory guard (`app/benchmarks/runner/step5_guard.py`): when a run ends it signals only the processes that run
  started, and no longer every `llama-server` of your user. Its memory limits and deadlines are the accepted ones.
  Revision 10 adds two readiness requirements to the accepted ones: a run of the detector and tracker alone
  (`core`), and the same with visual chat (`core_chat`).
- The device-artifacts route: `app/src/sentinel/device_artifacts.py` (a new file) and its wiring in
  `app/src/sentinel/demo_runtime.py` and `app/src/sentinel/cli.py`. Without `--device-artifacts` the runtime decides
  exactly as the accepted build does. Revision 10: a record names the features it was made for and holds only
  their files; a record of the detector engine alone starts core monitoring, with no face recognition; a record
  never covers a feature it does not name. A record an earlier revision wrote is still read as it was.
- The version string (`app/src/sentinel/__init__.py`) is `2.0.0b2`. `sentinel --version` prints it. The file
  contributes to the runtime identity used for chat qualification.
- The dashboard's script (`app/src/sentinel/web/dashboard.js`): in the Ask panel, a scroll that the page makes
  itself is no longer taken for your own scrolling. Before, while a window was being resized in a browser that does
  not keep the view in place itself, the newest question could be left above the view. In revision 10, an
  incident's preview also shows the observation that opened the incident (the last item below), and the incident
  filters count this run's list only; and (beta.2 S3) while **Zones** is pressed it draws the zones and the point each
  rule tests over the live picture, with the rules of that layer and of the zones list in the stylesheet
  (`app/src/sentinel/web/dashboard.css`), which differs from the accepted build for the first time (section 7).
  At the end of a long conversation in Ask, a further swipe or wheel movement should scroll the page.
  A small correction also keeps the question field in place at fractional zoom while the list of tracks changes.
- Which observations may notify a channel (revision 10; six files): `app/src/sentinel/incidents/signals.py`,
  `app/src/sentinel/incidents/service.py`, `app/src/sentinel/storage/database.py`,
  `app/src/sentinel/alerts/outbox.py`, `app/src/sentinel/status_page.py` and `app/src/sentinel/chat_evidence.py`.
  The scene model's own unconfirmed fire/smoke warning is recorded and shown on the device and is no longer queued
  for a notification channel; a confirmed zone entry is, as before. The incident database moves to schema 4 the
  first time this revision opens it, and earlier revisions then refuse that database; schema 5 adds three indexes
  so that the dashboard's list of recent incidents no longer sorts the whole history on every refresh (no record is
  changed). This package's launcher
  keeps notification channels off, so nothing here changes what a launch from it sends: nothing.
- An incident per rule definition (revision 10; in two of those six files, `incidents/service.py` and
  `status_page.py`): in one incident database, the first entry seen under an edited zone's new definition opens a
  new incident linked to the earlier one instead of joining it, and an incident's page names its rule revision.
  Entries under one definition are grouped by the merge window as before. Through this package's launcher an edit
  takes effect at the next launch, which keeps its own incidents (next item).
- Incidents of earlier runs (revision 10; in `status_page.py` and `cli.py`, both named above, and the launcher):
  after a stop and a new launch, the dashboard lists the latest incidents of this installation's earlier runs
  under "Earlier runs", read only and apart from this run's, and opens their pages; each incident's page names the
  run that recorded it (its records folder). The earlier runs' records are only read: the folder of a run that
  stopped cleanly does not change at all; for a run that stopped abruptly, SQLite may update its shared-memory file
  (`sentinel.db-shm`) beside the database, and the database and its log are only read. With visual chat, an answer
  about alerts covers this run only and says so (`chat_evidence.py`).
- A copy before an upgrade (revision 10; in `storage/backup.py`, a new file, `storage/database.py`, `cli.py` and
  `demo_runtime.py`): an incident database written by an earlier Sentinel (v2.0.0-beta.1 wrote schema 3) is upgraded
  by the first later Sentinel that writes to it: `sentinel incident ack` on an earlier run's folder, or `sentinel run`
  on a data directory that was kept. beta.1 does not write an upgraded database, so before anything is upgraded a copy
  of the database as it is, committed records still in its log included, is made and verified (SQLite's integrity and
  cross-link checks, and its content against the database's) and kept beside it in `upgrade-backups/`, readable by you
  only; the command names it, also when it then stops (an acknowledgement refused for its incident, a run refused or
  interrupted while it starts). Without a verified copy nothing is upgraded, and the command says why (a data
  directory you can write but not read is refused before anything is made: give your user read permission on it and
  run the command again). To go back to the earlier Sentinel with those records, copy the `.backup` file into a new,
  empty folder as `sentinel.db` and use that folder; records written after the upgrade are not in the copy. If an
  earlier upgrade was interrupted, the command names that earlier copy too: the one of schema 3 is the one beta.1
  opens. A copy is never listed under Earlier runs, and lies inside its run's records folder, which `uninstall.sh
  --delete-data` deletes whole. Shown on synthetic databases only, the released beta.1 code reading the restored copy;
  a launch from this package starts each run with a new database, so only the acknowledging command meets an earlier
  one.
- An incident's opening observation (revision 10; in `status_page.py` and the dashboard's script): an incident's
  page and its preview on the dashboard show the observation that opened it, however many rows were added later.
  Before, a case with more rows than its page shows (50) named a later entry, with its time and reason, as the
  observation that opened it.
- Zone timing (revision 10; three files: `app/src/sentinel/rules/zones.py`, `app/src/sentinel/runtime.py` and
  `app/src/sentinel/media/health.py`): how long a person measured out of a zone may stay out before their presence
  there ends (`gap_tolerance_s`) is measured in the frames' own time. Before, a step that ran more than a frame
  interval late could end such a presence although the next frame continued it, and the entry then came about a
  second later. A person the detector misses is still dropped when their track expires (`track_expiry_s`, timed by
  the runtime's own clock), as before. During a stall, with no frame arriving, a presence ends when its track
  expires: as before if the person was last seen in the zone, and up to the gap tolerance later, as expired, if last
  seen outside it. Checked offline only, with synthetic frames.
- The zone diagnostic (revision 10; opt-in, for one launch: section 9; three files: `app/src/sentinel/zone_overlay.py`,
  a new file, `app/src/sentinel/live_preview.py` and `app/src/sentinel/media/jpeg.py`, and its option in
  `rules/zones.py`, `runtime.py`, `demo_runtime.py` and `cli.py`, all named above): the live view's pictures show
  what the zone rule saw and decided. Without the option nothing of it runs.
- Zone entries on the dashboard (revision 10; one new file, `app/src/sentinel/incidents/entries.py`, and in
  `status_page.py`, `rules/zones.py`, `runtime.py`, `demo_runtime.py` and `zone_overlay.py`, all named above): a
  zone's case says, in the dashboard's list and on its own page, how many qualifying entries it holds, when each
  began, the measured time in the zone, and how it ended: seen leaving, still held by the rule, or with the
  departure unknown and why (section 9). It is read from the observations already stored; no incident, severity or
  alert is changed, and nothing more is notified.
- What an ended presence records (revision 10; in `rules/zones.py`): a presence is recorded as having left the zone
  only when the person was detected outside it. Before, a person who was merely no longer detected, in a zone whose
  `gap_tolerance_s` is shorter than the track expiry, was recorded as having left; and a presence that ended
  because no frame arrived any more was recorded as an expired track, where it now says that the video stalled.
  When a presence ends, and which entries are recorded, are unchanged.
- Presences are not visits (revision 10, beta.2 doorway batch; one new file, `app/src/sentinel/coverage.py`, and in
  `rules/zones.py`, `incidents/entries.py`, `status_page.py` and `demo_runtime.py`, all named above). The alert rule
  is unchanged: a confirmed person measured in a zone for its minimum time is recorded once, with the same IDs.
  What a case says about it changed. It counts **presences** (one track's continuous stay), states how each began
  and ended only as it was measured, and gives the fewest **separate visits** the presences can be, as a minimum
  with what it leaves undecided, never as an exact number or a maximum. An entry
  or a departure is stated only for a track that was measured **clear of the zone** and followed without a break
  (section 9 says what both mean; the zone's edge has a margin of one hundredth of the picture, in
  `rules/zones.py`, and `rules/geometry.py` measures the distance): "left the zone" when that was measured for at
  least half the gap tolerance after the last detection in the zone, decided from what was measured and not from
  the one frame that ends the presence. Otherwise the record says what was measured: outside the zone only within
  its edge margin, only briefly, then not detected, or not followed without a break. Beside the incident list, also
  an empty one, the dashboard says what this run's video covered (section 9). Records written by an earlier build
  are read as before; a build that wrote "left the zone" or "seen entering" for any distance outside the zone
  states no margin in its records, so its "then left" and its "seen entering" are shown as recorded and do not make
  two presences two visits.
- Framing guidance (revision 10, beta.2 doorway batch; one new file, `app/src/sentinel/framing.py`, and in
  `zone_overlay.py`, `status_page.py` and `demo_runtime.py`, all named above). The runtime keeps a short trail of
  measured foot points in memory, and the dashboard says under the zones what they show of the framing (section 9).
  It moves no zone and changes nothing the zone rule counts.
- Detector health (revision 10; two new files, `app/src/sentinel/rules/detector_health.py` and
  `app/src/sentinel/incidents/health.py`, and in `demo_runtime.py` and `status_page.py`, named above): a period in
  which person detection could not report while video kept arriving is kept as one health incident on this device
  (section 9). Before, nothing was kept once detection worked again: a quiet hour and an hour without detection left
  the same record.
- Incident recording health (revision 10; one new file, `app/src/sentinel/storage/write_health.py`, and in
  `demo_runtime.py`, `status_page.py` and `storage/database.py`, named above): the dashboard says, from the
  runtime's own measurements, whether incident records can still be written, and warns of a nearly full volume
  before writes fail (section 9). Before, a database that could not be written was noticed only when an incident
  needed recording, and a full volume could be reported as "no transaction is active".

- The notification settings in `app/src/sentinel/config.py` require the request timeout to be at most half the
  worker lease. If you set `notifications.lease_s` below 20 seconds, set `notifications.request_timeout_s`
  explicitly. Its default is 10 seconds.

**What has run where.** Revision 5 of this package ran for real on the reference device, without a camera: the
installation, the Python environment, the downloads, both builds, the record of the built files, its verification
and the route's admission decision (section 14 has the details). Revision 6 changed the packaging (the
installation's own cache locations, `guarded-build.sh`). Revision 7 changed the documentation and added the licence
and notice files. Revision 8 corrected the release designation and the version string, and how two documents name
the licence file. Revision 9, the archive of the pre-release v2.0.0-beta.1, changed one file of the application:
the dashboard's script (above).

Revision 10 belongs to beta.2. The beta.1 archive was revision 9.
In total, 52 application files differ from revision 9. Changes include zone entries, the guard,
incident recording, device checks and the dashboard. The launcher defaults to core monitoring without
enrollment (sections 7 to 9). `VERSION`
lists the files. The offline checks used temporary directories, test browsers, synthetic databases and
stand-ins for the camera, detector, notifier and memory guard. Earlier
builds of this revision have been installed and launched on the reference device: a rehearsal on 23 November 2026,
and the build `mod56f7042`, installed and tested there on 17 December 2026 (two of its core-monitoring runs were
stopped by the memory guard on one page swapped in each, and two launches were refused by the guard's own later
reading: section 9). The 24 December trial used an earlier dashboard at `7c0fa5c`. This candidate has
been checked offline only. Its Setup B chat support is the owner's extension of that trial, without a live
retest. Its zone editor reserves space for a longer draft preview and keeps the return
button in view on shorter phone screens.

The steps for core monitoring, in order: prerequisites (2) → install (3) → environment and the detector weights
(4) → the engine build (5) → your configuration and zones (7) → record and check (8) → launch (9). Your enrollment
(6) is for face recognition only. Sections 10 to 15: limits, uninstall, which steps touch a camera or face data,
reporting a problem, what was verified, and the licences.

## 1. Your own device: what the default refuses, and the opt-in route

### What the default admission refuses

The accepted code compares three kinds of file with records made on the reference device. That path is unchanged.

| What | How the default identifies it | What you will see with your own file |
|---|---|---|
| Detector engine (`yolov8n.engine`) | SHA-256 of the reference device's engine | `detector_engine=refused` (`engine_hash_mismatch`): a TensorRT engine built on your device is another file |
| llama.cpp build (`llama-server` and its libraries) | SHA-256 of the reference device's own build; one large library by size and build time | `scene_admission=refused`: a build made on your device, or in another directory, has other bytes |
| Scene model, its projector, the face weights | name, size and **modification time** of the reference device's copies | refused even though `fetch-assets.sh` proved your copies equal the pinned SHA-256: a download has another time |

### The opt-in device-artifacts route

`record-artifacts.sh` writes a record of your own files, for the features your configuration enables: the detector
engine alone for core monitoring; the face weights too with face recognition; the llama.cpp build, the scene model
and its projector too with visual chat. The record names those features. `check.sh --device-artifacts FILE` and
`start.sh --device-artifacts FILE` then identify your files by that record instead of by the reference device's.
Nothing uses the route unless you type the option. **A record covers only the features it names:** to start a
feature it does not name, enable the feature, move the record away and record again.

Checked every time, before anything starts:

- **The record itself**: its format, and that it claims nothing but `pending` for resource validation.
- **How each built file was made.** The engine must be `build-engine.sh`'s own, from the pinned `yolov8n.pt` with
  the pinned settings and tool versions; with visual chat, the llama.cpp build must be `build-llama.sh`'s own, at
  the pinned commit with the pinned options. Each script notes what it built when it finishes. A file made any other way is "inspected
  only": its checksum is known, how it was built is not, no record is written for it and nothing launches with it.
  Running a build script through `guarded-build.sh` (section 5) is running that script: the note is the same.
- **The downloaded files** of the optional features in use: the model, its projector and the two face weight files
  must equal the pinned SHA-256. Core monitoring uses none of them, and none is looked for.
- **Every file, whole**, against the record's SHA-256, size and modification time. A missing, changed, rebuilt or
  re-copied file is refused: run its step again, move the old record away and record again.
- **The platform** against the record: the device, L4T, CUDA, TensorRT, cuDNN, the kernel, the Python packages.
- **Everything the default requires besides file identity**, unchanged: your configuration's stream profile and
  adapters, and with face recognition its thresholds; face recognition, retention and chat only as validation-run
  features; no snapshots and no notifications. The runtime itself accepts a record for a run of the detector and
  tracker alone, for face recognition only as a `--face-validation` run, and for visual chat only as a
  `--chat-validation` run, and for nothing the record does not name.

What the route does **not** do:

- **It does not validate your device.** A record identifies files. No run on your device has been measured or
  judged against anything. The accepted resource profile your configuration names was measured on the reference
  device with the reference device's files: here it says which settings are run, not how your device behaves under
  them. Device resource validation is **pending**, and every check, launch and run record says so.
- **The launch gates and the guard's limits are limits, not evidence** (section 10). Their numbers come from the
  reference device. Passing them does not show that your device has the same headroom. A guard stop on your device
  is a result to report, not something to work around.
- **It does not verify your platform** (section 2), and it does not change the default admission.
- **It has never been run on another device.** Expect to be the first, and report what you see (section 13).

## 2. Platform and prerequisites

The only combination this build has run on (the reference device):

- NVIDIA Jetson Orin Nano developer kit, 8 GB
- L4T R36.4.7 (JetPack 6.2.1 packages), CUDA 12.6, TensorRT 10.3.0, cuDNN 9
- Python 3.10
- an Ubuntu **24.04** userland (the reference device was upgraded; NVIDIA ships JetPack 6 on Ubuntu 22.04)

`preflight.sh` passes only on that combination. On stock JetPack 6.1 to 6.2.1 (L4T R36.4.x, Ubuntu 22.04), which is
what you most likely have, it says **NOT VERIFIED** and `install.sh` goes on only with
`--accept-unverified-platform`: it may work, nobody has tried. Anything else fails with what to do.

You install the system prerequisites yourself; the package never uses sudo for that and installs no system package:

| Needed | On stock JetPack 6 |
|---|---|
| CUDA 12.6, TensorRT 10.3, cuDNN 9, the L4T CUDA driver library | `sudo apt install nvidia-jetpack` |
| TensorRT's Python binding for Python 3.10 | `sudo apt install python3-libnvinfer` (part of JetPack), or the extraction route below |
| Python 3.10 with venv | `sudo apt install python3.10 python3.10-venv` |
| cuDSS (`libcudss.so.0`), which the pinned torch build loads | `sudo apt install libcudss0-cuda-12` from NVIDIA's CUDA apt repository (Ultralytics' NVIDIA Jetson guide gives the repository steps) |
| OpenBLAS | `sudo apt install libopenblas0` |
| `python3-cryptography` for `/usr/bin/python3` (seals the enrollment) | `sudo apt install python3-cryptography` |
| git, cmake, a C++ compiler | `sudo apt install git cmake build-essential` |

### The TensorRT Python binding

`setup-env.sh` links NVIDIA's TensorRT Python binding (the `tensorrt` module for Python 3.10, TensorRT 10.3.0) into
the environment. The package does not contain, download or build one, and none is borrowed from anybody's device.
The preflight looks for it in `/usr/lib/python3.10/dist-packages`, or in the directory you name with
`SENTINEL_BETA_TENSORRT_PYTHON` (the directory that holds the `tensorrt` folder). There are two ways to supply it.

**Installed** (stock JetPack 6: Ubuntu 22.04, whose system Python is 3.10): `sudo apt install python3-libnvinfer`.
Expected to be the ordinary case. **Not verified**: it has never been tried with this package.

**Extracted, not installed** (the route used on the reference device, whose system Python is 3.12, so that the
package cannot be installed there). It downloads NVIDIA's own package from the apt repository your JetPack already
uses and unpacks it into a directory of your own. No sudo, nothing is installed:

```bash
mkdir -p ~/sentinel-prereq && cd ~/sentinel-prereq
apt-get download python3-libnvinfer=10.3.0.30-1+cuda12.5
sha256sum python3-libnvinfer_10.3.0.30-1+cuda12.5_arm64.deb
dpkg-deb -x python3-libnvinfer_10.3.0.30-1+cuda12.5_arm64.deb python3-libnvinfer
export SENTINEL_BETA_TENSORRT_PYTHON=~/sentinel-prereq/python3-libnvinfer/usr/lib/python3.10/dist-packages
```

Then run `preflight.sh` and `install.sh` (section 3) from that same shell. `install.sh` records the directory and
uses it again when you install again; keep the directory, the environment links to it.

| What was used on the reference device | |
|---|---|
| Source | `https://repo.download.nvidia.com/jetson/common`, suite `r36.4`, component `main` |
| Package | `python3-libnvinfer` 10.3.0.30-1+cuda12.5, arm64 (`pool/main/t/tensorrt/python3-libnvinfer_10.3.0.30-1+cuda12.5_arm64.deb`) |
| Size and SHA-256 | 649,382 B, `d2b7d6e9755e7dc470c1bdb2a5564c0916989ae6a4b4063a1cbfc2510b644a6d` |

Compare the `sha256sum` line with that value. The package is NVIDIA's build for Python 3.10 and for the TensorRT
libraries of exactly that version (`libnvinfer10` 10.3.0.30). **Extracting it does not make a platform supported:**
it worked on one device, where those system libraries are installed. If your `libnvinfer10` is another 10.3.0
build, the matching `python3-libnvinfer` version is the one to try; that was not verified.

## 3. Install

Download the archive and its `.sha256` file from the release page
(<https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases>) into one folder. Check the archive against
the checksum file, extract it anywhere, then, as your own user (never with sudo):

```bash
sha256sum -c sentinel-personal-beta-949da67-mod4d6bbc1-r10.tar.gz.sha256
tar -xzf sentinel-personal-beta-949da67-mod4d6bbc1-r10.tar.gz && cd sentinel-personal-beta-949da67-mod4d6bbc1-r10
bash preflight.sh        # reads facts only; changes nothing
bash install.sh          # defaults: ~/sentinel-beta (the installation) and ~/sentinel-beta-data (your data)
```

`bash install.sh --prefix DIR --data-dir DIR` chooses other directories. Installation copies the package and makes
the data directory; it uses no network, opens no camera, loads no model, installs no service and starts nothing, now
or at boot. Installing again refreshes the package and keeps your configuration, enrollment and run records. If an
installation is interrupted, run `install.sh` again: it completes it. Every script checks the installed package
against its own checksums before it does anything; never edit its files.

### Where the installation keeps its files

| Place | What | Made by |
|---|---|---|
| `<prefix>/package/` | this package | `install.sh` |
| `<prefix>/venv/` | the Python environment, with the packages' bytecode | `setup-env.sh` |
| `<prefix>/assets/` | the model files, the llama.cpp build, the detector engine, the build notes | `fetch-assets.sh`, the builds |
| `<prefix>/cache/` | the libraries' own caches and settings: pip's downloads, Ultralytics' settings, Matplotlib's font list, Keras' configuration, CUDA, torch and Hugging Face caches | every script that needs one |
| `<prefix>/tmp/` | temporary files of the scripts and of what they start | every script that needs one |
| `<data dir>/config/` | your settings, the zones you saved from the dashboard (`live.zones.json`) and your device-artifacts record | `install.sh`, you, the dashboard's zone editor |
| `<data dir>/identity/` | your enrollment | you (section 6) |
| `<data dir>/observe/` | one folder of records per run | `start.sh` |
| `<data dir>/builds/` | one folder of records per guarded build | `guarded-build.sh` |

The scripts give these variables a directory inside the installation, for themselves and for everything they start,
before anything is imported: `PIP_CACHE_DIR`, `XDG_CACHE_HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `HF_HOME`,
`TORCH_HOME`, `YOLO_CONFIG_DIR`, `DEEPFACE_HOME`, `CUDA_CACHE_PATH`, `KERAS_HOME`, `MPLCONFIGDIR` and `TMPDIR`.
`HOME` and your shell's own files are not changed, and nothing is written under your home directory except the two
directories you chose.

- **A value you have set in your shell is not used.** The script replaces it for its own run and names it once
  (`note: set in your shell, not used by this installation …`). A few variables that would move one of these places
  again are removed for the run (`PYTHONPYCACHEPREFIX`, `TEMP`, `TMP`, `HF_HUB_CACHE` and the like).
  `bash check.sh` prints the places in effect (`local_env …` lines), and `bash configure.sh` shows the two folders.
- **The face weights are not a cache.** They stay where the asset manifest puts them (`<prefix>/assets/deepface-home`,
  or your `DEEPFACE_HOME` setting in `site.conf`): the enrollment and the launch name that place themselves, and it
  is the place your record describes. The `DEEPFACE_HOME` above only keeps an incidental import from making folders
  under your home directory.
- **`cache/` and `tmp/` hold nothing you need to keep.** In the rehearsal on the reference device pip's downloads
  came to about 0.9 GB and the other libraries' entries to less than 1 MB. You may empty both while nothing from the
  installation is running; they are made again. A link or a foreign folder in their place is refused, not followed.
- **Settings under `~/.config` are not read by these scripts** (a per-user pip or git configuration there, for
  example): the programs they start look in the installation's own, empty settings folder instead. Files directly
  under your home directory and environment variables such as a proxy's are untouched.
- **Not covered:** programs you start yourself outside these scripts, and what the camera or your browser keep.

This part was new in revision 6 and was verified offline only (section 14).

## 4. The Python environment and the pinned downloads

From the installed package (`cd ~/sentinel-beta/package`), in this order:

```bash
bash setup-env.sh        # a new Python 3.10 environment with the pinned packages (downloads about 1.5 GB)
bash fetch-assets.sh     # core monitoring: the detector weights (about 6.5 MB), checked against their SHA-256
```

An optional feature's files are fetched only when you ask for them, now or later (the script only ever adds):
`bash fetch-assets.sh --features face` (the two face weight files, about 95 MB), `bash fetch-assets.sh --features
chat` (the scene model and its projector, about 1.25 GB), or `--features face,chat`.

Every Python package is pinned to one version and to its files' SHA-256 (`manifest/requirements-pypi.txt`,
`manifest/requirements-jetson.txt`); every model file has its upstream source, revision, licence and SHA-256 in
`manifest/assets.json`. A file that does not match is never used. `setup-env.sh` ends by importing the GPU and face
libraries once; no model is loaded. On the reference device, with its network, the two took about eight and seven
minutes with every optional file (about 1.35 GB); yours will differ.

## 5. Building on this device

Core monitoring needs one file built where it runs: the detector's TensorRT engine. Visual chat needs a second:
`llama-server` (llama.cpp at the pinned commit); skip that build unless you enable visual chat (section 7).
Remember section 1: the default admission refuses both; only the opt-in route can use them, and only when
the package's own scripts built them. Each script notes what it built when it finishes (under
`assets/provenance/`); if a build is interrupted, run it again rather than finishing it by hand.

### What was observed, and what was not measured

All of this is from **one device**, the reference device, with revision 5. These are whole-device readings: other
programs and the page cache move them too, so they are not a build's own demand.

| Build | Start | What happened |
|---|---|---|
| llama.cpp, two jobs | MemAvailable 5.80 GB, a desktop running | completed in 53 minutes; MemAvailable never below 4.66 GB |
| Engine, 2026-11-13 | MemFree 0.08 to 0.84 GB (4.6 to 5.5 GB "available") | failed in its first GPU allocations |
| Engine, 2026-11-14 | MemFree 5.12 GB, a desktop and other programs running | the monitor ended it after 136 s, when MemFree crossed below 1 GiB; no allocation error |
| Engine, 2026-11-15 | MemFree 6.95 GB, no desktop session, after a page-cache release | **completed in 187 s**; lowest MemFree 2.62 GB, lowest MemAvailable 3.51 GB, no swap used |

Three different things, which must not be read as one:

1. **The monitor's stops** say when a build is ended, for the device's safety: the engine step below 1 GiB of
   MemFree, below 2 GiB of MemAvailable, or after one hour; the llama.cpp step below 2 GiB of MemAvailable or after
   three hours. They are not what a build needs.
2. **The 5 GiB preparation figure** (5,368,709,120 B of MemFree) is what `guarded-build.sh engine` asks for before
   it starts. It was **chosen**, for the rehearsal's last attempt. It is not a measurement.
   `--min-start-free-bytes N` chooses another figure.
3. **The measurements** are the table above: one success, started with 6.95 GB free, during which MemFree fell by
   4.33 GB. The same fall from exactly 5 GiB would have ended just below the 1 GiB stop. That is arithmetic on one
   run of one device, not a requirement.

**The least memory the export needs has not been measured**, on any device. Not every 8 GB Jetson needs the same
preparation, and no completion time is promised: the export has taken 187 s once.

### Prepare memory yourself

On a Jetson the GPU's memory is taken out of free memory, and memory that is only "available" (page cache) does not
count for it; after the downloads and the llama.cpp build the cache is usually full. **Preparing memory is your own
step, done by hand.** Nothing in this package stops a desktop, closes a program, releases memory or uses sudo for
you during a build.

1. Save your work. Close what you do not need on the Jetson (an editor's remote session, a browser).
2. Work from a plain SSH shell on another machine, not from a terminal inside a desktop you are about to close.
3. Look first: `bash guarded-build.sh --check engine` starts nothing and prints MemFree, the largest processes and
   the graphical processes that are running.
4. **If you decide to close a graphical desktop for the build**, how depends on how yours is started, and closing it
   ends that session: unsaved work in it is lost.
   - A session run by a display manager: `sudo systemctl stop display-manager` (nothing is disabled; it comes back
     with `sudo systemctl start display-manager`, and by itself at the next boot).
   - A remote desktop (VNC or similar) is often started another way, and **stopping the display manager does not end
     it**. End it with the tool that started it (for a TigerVNC server started as `vncserver :N`, that is
     `vncserver -kill :N`), and start it afterwards the way you normally do.
   - Run the check of step 3 again: `graphical_processes_running` shows what is still there.
5. Release the page cache once, as your own command: `sync; sudo sysctl -w vm.drop_caches=1`
6. Read nothing large afterwards; start the build straight away.

A fresh boot is another way to free memory, but whatever starts at boot (a desktop, a remote desktop) is then
running again.

### Run the builds under the memory monitor

```bash
bash guarded-build.sh --check engine            # the start conditions only; starts nothing
bash guarded-build.sh engine                    # asks BUILD; uses the GPU. Core monitoring needs only this build
bash guarded-build.sh --check llama --jobs 2    # only for visual chat
bash guarded-build.sh llama --jobs 2            # asks BUILD
```

`guarded-build.sh` starts the build script itself, unchanged, and a monitor beside it that reads the device's
memory five times a second. It refuses to start (status 10, nothing started) while a model server, a Sentinel
runtime or another build of yours is running, while the engine is already there, or while memory is below the
figures above; nothing is stopped or freed for you. When the monitor stops a step it ends every process that step
started, and only those. Each run keeps its records in `~/sentinel-beta-data/builds/<step>-<UTC time>/`:
`RESULT.txt`, the step's log, the memory samples (`.mem.csv`) and the monitor's result.

| Exit status | Meaning |
|---|---|
| 0 | built; `RESULT.txt` reads `OUTCOME=built` |
| 10 | refused before anything started (the line says which condition) |
| 20 | the monitor stopped the step at a memory stop or at its time limit |
| 21 | the build script failed by itself (its `STOP:` line is repeated in the result) |
| 22 | stopped by you |
| 23 / 24 / 5 | the monitor refused at its own start / the monitor failed / something of the step was still running |
| 11 | another guarded build of this installation is running; nothing was started |

The build scripts can also be run by themselves (`bash build-llama.sh --jobs 2`, `bash build-engine.sh`): the same
recipe, without the monitor. `build-llama.sh` builds only in a build tree it started itself, refuses compiler or
linker flags set in your shell (`CFLAGS`, `CXXFLAGS`, `CPPFLAGS`, `CUDAFLAGS`, `LDFLAGS`), and links the binaries
again each time it runs, so run it once and record afterwards. `build-engine.sh` refuses to start when MemFree is
below 1.5 GB: that is a minimum for trying, not a figure known to be enough.

### Inspect, stop, recover

```bash
bash guarded-build.sh --status     # is one running; the last result
bash guarded-build.sh --stop       # from a second SSH shell: ends the running step cleanly
```

Ctrl-C **once** in the build's own window is the same clean stop. Either way the step's first process is asked to
end and the monitor ends the rest.

- **After a success:** bring back what you closed (your own commands, as in step 4), then go on with section 6.
- **After a refusal (10):** nothing was started. Fix what the line names and run the same command again.
- **After a monitor stop (20):** nothing of the step is left running, and no engine was written (an intermediate
  `yolov8n.onnx` may remain; it is made anew). Free more memory and run it again. The package never tries again by
  itself, and its stops are not to be worked around: a stop on your device is a result to report (section 13).
- **After a failure (21):** read the `STOP:` line and the log in the run's folder. `build-llama.sh` continues the
  build tree it started. If `assets/engine/yolov8n.engine` exists although the run did not end with
  `OUTCOME=built`, move that file away yourself before building again: an engine without its build note is never
  recorded or launched.
- **After a lost SSH connection:** a started step goes on without the terminal. Log in again and run `--status`.
  `guarded build running: yes`: wait for it, or `--stop`. Bring a desktop back only when it has ended: starting one
  takes memory from a running build.
- **If you cannot log in at all:** nothing was disabled, so a restart of the device brings back whatever starts at
  boot. A restart during a build ends that build; run the step again afterwards.

## 6. Your own enrollment (face recognition only)

In the experimental face launcher, two clear matching observations under the default rules
establish a name. ByteTrack then carries that association while the person stays continuously
measured. A stable known person no longer needs another face comparison each second. Other faces
can still be recognized. The dashboard distinguishes the earlier match from fresh evidence.
Uncertain ownership, lost measurements, crossing, a new camera stream, turning recognition off or
changing enrollment clear the affected association. A new match is then required. A track can
be wrong. Never use a displayed name to grant access. Validate with consenting participants.

**Core monitoring and visual chat need no enrollment: skip this section unless you enable face recognition**
(section 7). Without it nobody is enrolled, compared or named, and no gallery or passphrase exists.

**This step collects face data: your own.** No camera is used.

Recognition needs exactly one enrolled person: you. Nobody's enrollment comes with this package, and none is made
for you. Enrol **only yourself**: the build stores a consent flag, a date and one fixed sentence ("enrollment on this
device for the bounded Sentinel demo; revocable at any time"), and has no consent form or record for another person.
No name is stored anywhere.

1. Make one folder for your photos (the installer made `identity/` and `inbox/`, private to you):
   `mkdir -m 700 ~/sentinel-beta-data/identity/inbox/me`
2. **Copy** 3 to 8 photos of yourself into it: one face per photo, facing the camera, in your usual light, JPEG or
   PNG. From another machine: `scp -p photos/* <user>@<jetson>:sentinel-beta-data/identity/inbox/me/`
3. Try it first; this writes and deletes nothing and reports each photo:
   `bash identity.sh enroll me --consent-confirmed --consent-date YYYY-MM-DD --dry-run`
4. Enrol. `--consent-confirmed` is your own statement that you consent; the date is stored with the enrollment:
   `bash identity.sh enroll me --consent-confirmed --consent-date YYYY-MM-DD`
   It asks for a new gallery passphrase twice, hidden (at least 12 characters). The passphrase is never stored: you
   type it at every launch, and if you lose it the enrollment must be deleted and made again. The copies in the
   inbox folder are deleted once the enrollment is written.
5. `bash identity.sh list` shows one enrolled identity (an opaque id and the consent date).

At most 8 photos; at least 2 must pass (one clear face each, and they must agree with each other). The face model
runs on the CPU for a few seconds per photo. To withdraw: `bash identity.sh list`, then
`bash identity.sh revoke idn-…`; to delete everything: `bash identity.sh purge --yes` (it needs no
python3-cryptography; `uninstall.sh --delete-data` deletes it too, section 11). A launch that is running follows
either within about a second: its Recognition panel shows "Face recognition is paused: the enrollment changed" and
lists nobody until it has loaded the enrollment as it is now, and the withdrawn identity is not recognized again in
that launch (shown on synthetic tests only; not yet tried with a camera). The cases already recorded are not changed.
The enrollment records the
versions of the face libraries: if the Python environment is ever rebuilt with other versions, enrol again.

## 7. Settings, zones and the optional features

`bash configure.sh` shows every path in use, under the feature that needs it, and whether it is there. Your settings
are in `~/sentinel-beta-data/config/` and are never overwritten: `live.yaml` (your configuration) and `site.conf`
(`bash configure.sh --set ENGINE=/abs/path` and the like, if an asset is somewhere else). Neither holds the camera
address or a passphrase, and nothing in them is executed. The one file Sentinel itself writes there while it runs is
`live.zones.json`, the zones you save from the dashboard's editor (below); a copy of your configuration is then both
files.

**`live.yaml` decides what a launch starts.** As the installer writes it, that is core monitoring, on the camera's
**sub stream**. `check.sh` says what your file starts (`BETA_CHECK_PROFILE=`) and refuses a file whose notification
channels, or with face recognition whose thresholds or display labels, differ from the accepted ones. You may change
the camera's id.

**Zones are optional.** With none, people are still detected and tracked and the dashboard shows them; no zone
alert can occur, and the dashboard says so under the live picture: "Person tracking is active. No alert zones are
configured." A zone is a polygon in fractions of the picture; a person is in it while the bottom centre of
their box is. The file's own comments give an example. The whole view is a zone like any other, and only if you
write it or add it in the editor (below). **The dashboard shows the zones this run started with**, under the live
picture, each as this run loaded it (its
corners, the point of a person's box its rule tests, whether it is enabled). **Zones**, above the picture, draws
them over the live picture with each tracked person's box and the point tested, and says under the picture whether
that point is in each zone: the rule's own numbers, placed on the picture itself at whatever size it is shown (a 4:3
picture in a wide window has black bars beside it, which are not part of it). A box that reaches the bottom edge of
the picture has its bottom centre on that edge, which is outside every zone that tests that point, the whole view
included.

**Drawing a zone on the dashboard (optional).** **Edit zones**, above the live picture, edits the zones *for the
next launch* on the picture itself: **Draw a zone** and drag across the area (or **Add a box**, which needs no
pointer), move its corners (drag them, or focus one and use the arrow keys, Shift for larger steps, or type the
numbers), move the zone whole (drag it by its inside, or focus it and use the arrow keys: its shape is kept and it
stops at the picture's edges), name it, and switch **Enabled from the next launch** on or off. An arrow key moves
by **one pixel of the camera's own picture** (ten with Shift), whatever size the picture is shown at, in Fit, Actual
size or Focus and on a held frame: a corner that lay between two pixels first goes to the next whole pixel in that
direction, and from then on a step back undoes a step exactly. **Fine adjustment** under the corners does the same
without a keyboard: arrow buttons for the selected corner or the whole zone, a **Coarse steps** switch, and a
magnified view of the picture around the selected corner with the pixel grid, the picture's edge in red, the
draft's outline and the recent samples. **Recent measured foot points** lists how many samples the device holds
(the bottom centre of counted boxes of the last five minutes, at most 512, in memory only), how many of them lie
inside each active zone and inside each zone of the draft, by the zone rule's own test, and what they say of the
framing; the same samples are dots on the picture, green when inside the selected zone of the draft. They are
samples: not persons, not visits, and not a measure of how well a zone works; a count is where the point lay, not
whether the rule counted a stay. **Clear samples** starts them again after the camera was moved. **Add a whole-view
zone** makes the whole view a zone: it is never assumed. **Hold this picture** keeps the frame now shown still while
you draw: it is labelled HELD with its frame and time, its marks are that frame's own, it is kept in the page only
(nothing is saved, and monitoring goes on), and **Return to live view** shows new pictures again. While the editor
is open the picture shows the draft, and the
lines under the picture say what the zone rule *would* decide for each tracked person: the device's own answer for
the draft, not an estimate of the page. **The same answer is beside the name field** (beta.2 fix14). A new zone's
name field takes the keyboard; after **Add a box** or **Add a whole-view zone** the page is at that field and the
picture may be out of sight above. The device's answer for the draft is still asked for (with single pictures: at
most three for one state of the draft) and shown beside the field, with `(The picture with this draft is out of
sight.)` and **Show the picture**, which brings the picture back and leaves the keyboard where it is. If no answer
came it says so and how to ask again. Once the answer is shown, no picture is asked for while the picture stays out
of sight, as before. After a zone **drawn** on the picture the page stays at the picture (a finger's drawing leaves
the on-screen keyboard closed): type to name the zone. Before, the page went to the name field after every new
zone and the draft read `Checking the draft…` until you scrolled back to the picture. **While you type the name**
(beta.2 fix15) the name field, the answer beside it and **Show the picture** are brought into the window together,
also in a short window and when a phone's on-screen keyboard makes the visible window smaller, and stay there
until you scroll away yourself; **Show the picture** is offered whenever the picture is not in the window nearly
whole. (Before, the first letter typed after a drawn zone left the field at the window's lower edge and the answer
below it. Tried in a test browser's windows only, not on a phone.) **Save for the next launch** needs the operator's control key, as a feature
switch does (unlock under Features; the key is in the run's `control-key` file and is new for each run). Saving
never changes the run that is going: the dashboard lists **the zones active now (this run)** and, apart from them,
**the zones for the next launch**, and says that they take effect when Sentinel is stopped and started again. What
you save is kept in `live.zones.json` beside `live.yaml`, which is never rewritten. While that file exists its zones
are the ones a launch starts with, whole, and the `zones:` list of `live.yaml` is not used: `check.sh` and `start.sh`
say so, and how many are enabled. Delete the file (while Sentinel is stopped) to return to `live.yaml`'s list. From
the page a saved zone can be disabled, not removed. A zone you did not touch keeps every setting and its rule
revision; a zone you move or rename gets a new revision. An earlier revision of this package does not read
`live.zones.json`: after going back to one, only `live.yaml`'s zones apply. Editing a zone
changes its rule revision. The edit takes effect at the next launch, and every launch
keeps its own incidents: the latest earlier ones are listed under **Earlier runs** on the dashboard, and each one's
page names the rule revision it was seen under.

**The two optional features** are configured separately. Uncomment the selected feature's lines
in `live.yaml` exactly as shown. See section 9 for chat eligibility.

| Feature | Its lines in `live.yaml` | What it needs besides | Camera stream |
|---|---|---|---|
| Visual chat (scene analysis and chat) | `adapters:` and the `llama-lfm2-vl-scene` line | `bash fetch-assets.sh --features chat`; `bash guarded-build.sh llama --jobs 2`; the accepted launcher's memory preparation at launch (section 9) | sub |
| Face recognition | `adapters:`, the `legacy-deepface-facenet512-yunet` line and the `capture:` line | `bash fetch-assets.sh --features face`; your own enrollment (section 6); the gallery passphrase at each launch | **main** |

After enabling a feature, move your record away and record again (section 8): a record covers only the features it
names. To go back to core monitoring, comment the lines out again. An adapter line that is there but changed is
refused, never silently left out.

## 8. Record your files, then check (no credentials, no sudo, no camera, no model)

After the engine build of section 5:

```bash
bash record-artifacts.sh
```

It reads each file your configuration's features use, whole (the detector engine alone for core monitoring: a few
seconds; about 1.6 GB and a minute or two with visual chat), changes none, and writes
`~/sentinel-beta-data/config/device-artifacts.json`: the features it was made for, each file's name, size,
modification time and SHA-256, what this package's steps observed about it, and your platform's versions. It
prints the record's path. A record that is already there is never replaced: after a rebuild, or after enabling a
feature, move the old one away and record again. On a platform the preflight calls NOT VERIFIED it records only
with `--accept-unverified-platform`, and the record says so. The record never needs your enrollment; with face
recognition enabled, the check does.

```bash
bash check.sh --device-artifacts ~/sentinel-beta-data/config/device-artifacts.json
```

It ends with `BETA_CHECK=passed`, or with one `STOP:` line that says what is missing and what to do. It says what
your configuration starts (`BETA_CHECK_PROFILE=core …` for core monitoring), how many zones it has, and how memory
stands now. Core monitoring is checked without any enrollment, face weight, llama.cpp build or scene model: none is
looked for. With face recognition enabled and no enrollment it stops at `there is no enrollment`: that is a
refusal, not a pass, whatever the lines above it say.
With the route it also prints `artifact_verification=passed`, `resource_validation=pending` and a
`BETA_CHECK_ROUTE=` line: your files equal your record, and nothing about your device's resources was validated.
For a covered chat launch, the check prints `on_device_admission_evidence=chat_qualification_record` with
the matching record. For Setup B under the owner's extension it prints
`on_device_admission_evidence=chat_qualification_record_extended` with the record and the extension: a
measured run of an earlier build, and nothing measured on this one.
Every other check ends with `on_device_admission_evidence=pending`. The check itself
runs no measurement of your device.
Plain `bash check.sh` is the default admission: on a device other than the reference device it stops at "an
admission decision is not as this package expects" (section 1).

## 9. Launch, dashboard, stop

**This is the only step that opens a camera, and only after you type START.** It runs under the memory guard.

On your workstation, first (keep it open; on a Mac put `caffeinate -i` in front):

```bash
ssh -N -o ExitOnForwardFailure=yes -L 18090:127.0.0.1:18090 <user>@<jetson>
```

On the Jetson, in a plain SSH shell (not a desktop terminal, not a VS Code terminal):

```bash
bash ~/sentinel-beta/package/start.sh --device-artifacts ~/sentinel-beta-data/config/device-artifacts.json
```

(Plain `start.sh`, without the option, is the default admission and launches on the reference device only.) It first
checks every file your launch uses against your record again, and says what it will start.

**Core monitoring** is then two questions: the camera's **sub-stream URL** (hidden, never saved), and last
**START**. **Only typing START opens the camera.** Pressing Enter at any prompt stops without opening it. Before
START the launcher changes nothing on your device, whatever you selected: it closes no program, stops no desktop,
drops no cache and never asks for sudo. (By itself, that is: for a launch with visual chat that is short of memory
there is one typed word, **RELEASE**, described below, which gives back only the page cache of the two model
files the launcher has just verified.) It reads memory and says **READY** or **NOT READY**:

- **NOT READY** names what is short and lists every reading with what the launch needs, marking the one that limits
  it (`LIMITING`). For a passing shortage you may type **WAIT**: the launcher then reads memory again every 5 s for
  at most 300 s and returns to READY as soon as a reading fits. Enter, Ctrl-C or a lost SSH session ends the wait;
  so does the time limit. Nothing is started by a wait, and what you free is your own step, in another shell
  (section 5, "Prepare memory yourself", describes the choices).
- **With visual chat, NOT READY also says what holds the memory** (beta.2 fix16), read only: the figure that limits
  most; how much of the device's memory is cache (MemFree does not count it); how much of that cache the two model
  files hold that the launcher has just verified (measured, not estimated); every X, VNC or compositor process
  with its display, owner, process number and resident memory, among them a virtual desktop that no display manager
  owns (the launcher's desktop reading does not see one); and who is logged in. The launcher ends none of these and
  does not judge them: whether a desktop stays is its owner's decision. `check.sh` prints the same readings
  (`model_files_page_cache_bytes=`, `desktop_processes=`, `logins=`).
- **RELEASE (visual chat only; offered only where it can help).** Where MemFree is what is short and those two
  model files hold a measurable share of the cache, you may type **RELEASE**. The kernel is then told that the
  cached pages of exactly those two files are not needed (an advice on files opened read-only: no sudo, no other
  file, no system-wide cache, and no program is ended). The launcher says how many bytes were given back and how
  many are left (a page in use or not yet written stays, and nothing is forced), reads memory again and says both
  readings. If the launch then fits it says READY, and the camera's address and START are still yours; if not, it
  says so with the readings, and WAIT is still offered. A release that fails is said with its reason, and nothing
  is tried in its place. The pages return by themselves when the files are next read, so nothing is to be restored
  afterwards; `launch.txt` records that RELEASE was typed and what it gave back. This is not a way around a limit:
  the launch floor, the final check at START and the memory guard read memory exactly as before.
- **The launcher's own verification no longer fills the cache** (beta.2 fix16). A file of 16 MiB or more is read
  past the page cache when its SHA-256 is compared, so `check.sh` and `start.sh` leave free memory as they found
  it. Where the filesystem gives no direct reads the file is read the ordinary way and a line says so (`asset
  scene_model: read through the page cache ...`). A llama-server path that is your own setting (`LLAMA_SERVER` in
  `site.conf`) is named as that when nothing, or another build, is there, with what the installation's own place
  holds; no path is ever switched for you.
- **READY is provisional.** It is one reading, not a reservation, and the launcher says so under it: the start
  figure closest to its limit, with the bytes to spare (`The tightest start figure: memory in use (MemTotal -
  MemAvailable) is 1969135616 B, and this launch needs it below 2000000000 B: 30864384 B to spare.`); how much memory
  in use moved since its previous reading, as measured, with a warning when that movement is as large as what is to
  spare; and, apart from the start limits, the guard's limits for stopping a run that is under way (memory in use at
  or above 4,800,000,000 B, MemFree below 1,073,741,824 B, MemAvailable below 2,147,483,648 B, any swap-in or
  swap-out), which are other figures. To read memory again before you type the camera's address, type **RECHECK**
  at the URL prompt: the launcher reads again and says READY with the new figures, or stops there if it no longer
  fits. Nothing is closed, stopped or released by any of this. Every figure of one READY block is from one reading
  of the memory.
- **The reading that decides is the memory guard's own, and it comes later.** The guard reads memory itself after
  START, once the launcher has started its helpers and the guard, and it alone decides: it starts only with memory
  in use *below* 2,000,000,000 B (at that figure it refuses), MemFree at least 3,500,000,000 B and MemAvailable at
  least 4,000,000,000 B. READY says so, and RECHECK cannot show what will have been added by then. The launcher
  therefore reads what **this installation's own earlier launches** recorded: for each of the latest eight, the
  memory in use at its final check and at the guard's own first reading. It says the measured rises under READY
  (`Measured in this installation's 2 earlier launches on record: ... memory in use rose by 37494784 B to 38273024
  B.`) and warns when the largest is as large as what is now to spare (`WARNING (measured): a rise of 38273024 B,
  as measured then, is as large as the 30864384 B now to spare: the guard would refuse this launch after START`).
  It is a measurement of your device, not a limit: with no launch on record it says that nothing was measured, and
  it decides nothing. If the warning appears, free memory yourself before START (section 5), or stop with Enter.
- **Each start figure is followed on its own** (beta.2 fix13). A rise of memory in use is not a fall of MemFree:
  MemFree counts only memory nothing holds, and the page cache can give way to a process without memory in use
  showing it. READY therefore also says how much MemFree moved since the launcher's previous reading, and warns when
  it fell by as much as MemFree itself has to spare; and from the earlier launches' own records it says how much
  MemFree fell between the launcher's final check and the guard's first reading (`Measured in this installation's 1
  earlier launch on record, MemFree on its own: ... it fell by 41000000 B.`), with a forecast warning when that is as
  much as MemFree has to spare now (`WARNING (forecast from earlier launches): MemFree fell by up to 41000000 B then,
  and it has 10000640 B to spare now ...`). An earlier launch that recorded no MemFree of its own says nothing of
  it. With fewer than three launches on record for a figure READY says so for that figure, by the count of launches
  that recorded it (beta.2 fix14: `Few launches are on record for MemFree (1): ...`; before, the larger of the two
  counts decided for both): how much that figure varies is then not known. These
  are forecasts from earlier launches, not the guard's reading; the guard decides on its own reading after START. If
  the guard refuses, the closing gives memory in use and MemFree each with its own three readings (READY, the final
  check, the guard's). Measured on the reference device (synthetic folders, no run), before beta.2 fix13 changed
  the package tool: the two helpers the launcher starts before the guard and the guard's own interpreter held about
  31 MB of memory of their own (5.3, 13.7 and 11.9 MB); that is the size of the 33 to 38 MB the guard has read
  beyond the launcher, and does not prove it. Since that change (in this package) the watch helper's own private
  anonymous memory is 11,100,160 B where it was 13,705,216 B: 2,605,056 B less, measured the same way, five
  repeats each. That is the helper's own memory. A reduction of the whole system's memory in use was NOT
  demonstrated: the rise measured while the helpers ran varied between repeats by more than that (medians 30.7 MB
  before and 32.0 and 33.3 MB after), and nothing here says that the guard's reading is lower by it on a launch.
- After START memory is read once more, immediately before the camera is opened. If it no longer fits, the launch
  stops there, with the camera closed.
  It then says what the figure that was tightest at READY reads now and by how much it changed (`FINAL CHECK: the
  provisional READY no longer holds`). The final check and the guard after it decide; nothing is retried for you,
  and the address you typed is not kept: run `start.sh` again when memory allows.
- If the guard itself refuses after START, the camera is not opened either, and the closing lines say what the guard
  read (`GUARD CHECK: the provisional READY did not hold. The memory guard read memory itself, after this launcher
  had started it, and refused to start (initial_headroom_refused): memory in use (MemTotal - MemAvailable) is
  2006630400 B; the guard starts with it below 2000000000 B.`), the guard's whole reading, and the measured
  difference to the launcher's own readings (`... 37494784 B more than at the final check. These readings do not
  say what added it.`). This is what happened on the owner's device on 16 December, twice: READY with 1,969,135,616
  and 1,965,555,712 bytes in use (30.9 and 34.4 MB to spare), the launcher's final check passed, and the guard read
  2,006,630,400 and 2,003,828,736 and refused. What added the 37 to 38 MB is not established.
- **The guard's swap rule is strict by default.** While a run goes on, any change of the system's count of pages
  swapped in or out stops it, whatever memory reads, and the closing lines say which counter moved, from what to
  what, with the memory at that reading (`GUARD STOP: the memory guard stopped monitoring 165.2 s after the launch:
  the system's count of pages swapped in (pswpin) was 5204 when this run began and read 5205: a change of +1.`).
  This stopped two core-monitoring runs on the reference device, on one page each, with nothing swapped out and more
  than 5.26 GB available. The counters are the whole system's: whose page moved is not known from them.
  **GUARD STOP is said only for a stop the guard asked for** (`status=guard_stop`; beta.2 fix14). A condition the
  guard first read after you had pressed Ctrl-C, while the run was shutting down, did not stop the run and is said
  as that (`GUARD CONDITION DURING SHUTDOWN (not what stopped this run): the stop was asked for by you (Ctrl-C or
  stop.sh), 720.2 s after the launch; 721.4 s after the launch, while the run was shutting down, the memory guard
  read: ...`): the result line then reads `status=operator_interrupt ... memory_stop=None ...
  guard_condition_not_the_stop=swap_counter_change` and `ended_by=you` stands. If the guard's stop came first and
  you pressed Ctrl-C afterwards, both are kept (`A stop was also asked for by you ...: the guard's stop was the
  first and is what ended this run`). Before, the first case was said as a guard stop.
- **A supervised trial of core monitoring alone** may name another rule for one launch: add `--swap-in-trial` to
  the command above. The guard then records **one** page swapped in, once in the whole run and counted from the
  run's own first reading, as a **warning**, and monitoring goes on; but only with its readings on time, nothing
  swapped out, and memory healthy in every reading of the run so far: memory in use below 3,726,258,176 B, MemFree
  at least 2,147,483,648 B and MemAvailable at least 3,221,225,472 B (each of the guard's stop limits with 1 GiB to
  spare, a proposed figure). A second page, two at once, a count that falls, anything swapped out, a late or
  missing reading and every other stop limit still stop the run at once; the start limits and START are as above.
  It is a candidate, not validated, never the default and never chosen for you: stay with the device while it
  runs. The launcher says the rule before START and keeps it in `launch.txt`; the dashboard shows it under System
  health, with the warning and its figures if a page is let pass; the closing lines repeat the warning (`SWAP
  WARNING (supervised trial rule): one page was swapped in ...`), and after a stop say why the trial rule did not
  let that change pass. With face recognition or visual chat selected the option is not taken: the launcher says
  so and uses the strict rule. Nothing restarts a stopped run.
  **You are told at once, in two places** (beta.2 fix14). When the guard lets a page pass it writes one line on
  the terminal you launched from (`SWAP WARNING (supervised trial rule, PROVISIONAL): pswpin 5204 -> 5205 at
  165.2 s; ...`), while the run goes on, and puts the warning into its notice, which the dashboard shows. The guard
  renews that notice every 2 seconds; if it stops (the guard has ended, or could not write), the dashboard says
  `the guard's notice has not been renewed for N s ... Whether a page has been let pass since is NOT KNOWN here`
  and never that none was. `launch.txt` records `guard_swap_warnings=` with the guard's own count, or `unknown`
  when the guard's record of the run cannot be read (never 0 for a record that is not there).
  **Written is not seen: the guard must have evidence that you are there** (beta.2 fix15; proposed values). A line
  on a terminal and a notice in a file are written whether or not anybody reads them. So:
  (1) The trial rule is taken only when the launcher's standard input, output and error are all the terminal you
  type on. With standard error redirected or piped (`2>file`), or on another terminal, the launcher says `Swap
  rule: --swap-in-trial needs its warning on the terminal that is typed on, and ...: the strict rule is used`
  before START, and the guard checks the same for itself.
  (2) A page is let pass only while that terminal is still connected **and** the dashboard's System health is open
  in a **visible** browser tab: the page tells the guard so with every update (every 2 s), and the guard asks for
  an acknowledgement no older than 6 s. The terminal says `Memory guard: supervision is live ...` when both hold
  and `supervision is NOT live (...)` when one is lost; the dashboard says `The guard does NOT see live supervision
  now (...)`. Without live supervision a swapped-in page stops the run exactly as under the strict rule, and the
  closing says `The trial rule did not let this change pass: nobody was shown to be supervising when the page was
  swapped in (...)`. A terminal inside tmux or screen stays "connected" after you detach: it is the dashboard's
  acknowledgement that then shows whether anybody is there. Keep the dashboard's tab in front; a hidden tab says
  nothing.
  (3) The warning is provisional and promises nothing: the run goes on only if a visible dashboard tab
  acknowledges the warning itself within 6 s; the next line on the terminal says which (`SWAP WARNING acknowledged
  by the dashboard: the run goes on.` or `SWAP WARNING NOT DELIVERED (...): the allowance is withdrawn and the run
  is being stopped as the strict rule stops it.`), and the dashboard says the same. If the line cannot be written
  on the terminal, or the notice cannot be written, the allowance is withdrawn at once. After an acknowledged
  warning nothing more can be let pass in that run, with or without supervision.
  Losing the terminal or the dashboard never stops a run by itself, and nothing of this is ever in force under the
  strict rule. What no check can show is that a person is looking at a tab that is open and visible.
- A reading that cannot be understood (a figure missing or not a whole number of kB, or more memory free or available
  than the total) is NOT READY, never a pass.

What memory a launch needs is in section 10. No memory requirement has been established for core monitoring alone
on any device (earlier builds' runs on the reference device are observations: section 10): the figures are the
memory guard's existing ones, and they are limits, not evidence.

**With an optional feature** the launcher asks more, each only for its feature:

- *Face recognition:* the camera's **main-stream URL** instead of the sub stream's, and the **gallery passphrase**
  (hidden, never saved).
- *Visual chat:* it needs a **headless session**: its memory figures (section 10) were measured on the reference
  device with no desktop running. With a desktop running the launcher says NOT READY, names the desktop as the
  limit, offers no wait for it (it is not a shortage that passes) and names the one step for it: the separate
  headless preparation below. It never stops the desktop itself, and it closes no program by name or otherwise.
- *A lighter profile* (the same launch without visual chat) is offered at NOT READY **only** when the package records
  that profile as validated for the target hardware (`manifest/profiles.json`: on which hardware, from which evidence,
  with what memory, and whether a desktop may run) and a fresh reading fits what it was validated with, as well as
  the memory guard's own start conditions. The launcher then says what it starts, what it leaves out (scene analysis
  and chat) and how it was validated, and offers **LIGHTER** for this one launch; when none is offered it says why for
  each. It never makes that choice for you, your configuration is not changed, and memory is read again for it once
  chosen and again after START. **In this revision no lighter profile is validated** (no supervised comparison has
  run on a compatible Jetson), so none is offered: to launch without visual chat, remove the scene adapter's line from
  your configuration.

**Visual chat: supported, or a validation run (beta.2 fix16, fix19).** `bash check.sh` says which a launch would
be, in its `chat_support=` line, and the launcher says it again in the box before START and in `launch.txt`:

- `chat_support=validation_run` means an **experimental validation run** with `--chat --chat-validation`.
  This applies to every launch that neither a record of this build nor the owner's extension covers, and to
  explicit qualification runs. A
  launch that is exactly its setup names the setup whose approval is pending for this build (also where the
  registry holds an earlier build's record of it: that is history). A launch that is not exactly its setup (a
  run option such as the zone diagnostic, a changed timing or rule, the device-artifacts route), or that an
  approval of this build does not cover (another device, system software or model), names that first difference
  instead, whether or not any record exists. The Ask panel shows Experimental and monitoring history excludes
  these cases. **Setup A is pending on this build.**
- `chat_support=supported (Visual chat · Supported: qualification <id> ...)`: only from a build that carries a
  record of the launch's own setup which covers it exactly. Chat is then started without the validation flag,
  the Ask panel and the launcher say **Visual chat · Supported**, Settings → Features says so with the reason,
  and `launch.txt` names the setup and the record (`chat_mode=supported`, `chat_setup=<setup>`,
  `chat_qualification=<id>`). Answers stay advisory either way: one frame, described by the on-device scene
  model, which can be wrong.
- `chat_support=supported_by_extension (Visual chat · Supported by extension: ...)`: Setup B on the reference
  device with this build. The owner extended the approval measured on 24 December 2026 (`chatqual-obs-20261224t151503z`)
  to this build as `chatext-obs-20261224t151503z-20261225`. This build was not retested live. Chat starts
  without the validation flag. The Ask panel, Settings → Features, the box before START and `launch.txt`
  (`chat_extension=<id>` beside `chat_qualification=<id>`) say **Supported by extension**, never the plain
  Supported. Sentinel compares the five listed files with the installed ones at each launch, so any other
  change to the runtime returns chat to a validation run.

**The two setups.** A record is for exactly one of them, and a record of one never covers the other:

- **Setup A** (`sub_core_chat`): one 640 × 480 substream, core monitoring with scene analysis and chat, face
  recognition off. A supported launch is a **monitoring run**: its cases are listed by the next core monitoring
  launch under Earlier runs.
- **Setup B** (`main_face_chat`): one main stream, core monitoring with face recognition, scene analysis and
  chat, on the standard head-window face pipeline with track-once identity retention and one enrollment. The
  record covers **chat alone**. Face recognition and identity retention stay **experimental**: the launcher still
  passes `--face-validation` and `--identity-retention`, the box before START and the dashboard carry the
  separate experimental notice for them, and the run stays a **validation run** whose cases are kept out of core
  monitoring's history. Nothing in such a record says anything about recognition accuracy.

A record covers one build of Sentinel (the SHA-256 of its runtime files, the page's files among them), one scene
model with its projector and llama.cpp build, the reference detector engine, one device model with its L4T release
and kernel, one stream and the setup's features exactly; for setup B also the face pipeline, the retention rule
and the face weights. Anything else (the other setup, the zone diagnostic, the device-artifacts route, a
notification channel, another device or system software, a changed runtime file) is not covered: chat is then a
validation run, and `check.sh` names the first difference. The one exception is the owner's extension above. It
carries the 24 December record to this build and to no other, and only for the five files it lists.
What loaded is confirmed after the models have loaded,
and the dashboard says Supported only while the approved setup is in effect, as a claim of now (a page that is no
longer current says "last reported as supported"). Under the extension the words are "Supported by extension"
and "was supported by extension". An approval is of the setup exactly, so while it is not in
effect questions about the picture wait and the page says why: before a picture of the measured size has been
read and the detector has answered for it; with another picture size; while scene analysis or, in setup B, face
recognition is switched off. Three states last until Sentinel is started again, and the page says so: the scene
model has stopped, face recognition has stopped, or the gallery changed or could not be read during the run
(the next start decides anew). A question that was accepted and had not started when the wait began is ended,
and none holds a picture meanwhile; answers from the run's own records and about what chat can do are given as
in any pause. **A setup also binds your
configuration:** every timing, limit and rule that the measured behaviour rests on must be at the value this
package sets (the defaults of `capture`, `freshness`, `scene`,
`scene_server`, `hazard` and `incidents`, and with face recognition of `identity`; your camera's id, your zones
and your adapters are yours). A launch that changes one is a validation run, and `check.sh` names what was
changed (`chat_settings=`); a qualification run of such a launch is refused before the camera is opened.
Before START "Supported" is the decision made before anything is loaded; the launcher's closing lines say that
chat ran as supported only when the run became ready as the approved setup and the runtime's own last line says
that setup was in effect at some time of the run (`chat_supported_confirmed=yes` in `launch.txt`; otherwise
`not_in_effect`, `no`, `not_started` or `unknown`, each said in words). Nothing you type, set or place in the
installation stands for a record or for the extension,
and a record of an earlier build is history: it is listed as that and approves nothing by itself.

*How a record comes to exist (the maintainer's steps, not a tester's).* `bash start.sh --chat-qualification` runs
the setup your configuration selects as a **validation run** for 30 minutes from readiness, under the strict swap
rule, with the guard saving the runtime's own status at four moments; a steady load of questions is started from
another shell first. It is always timed: never `--until-stopped`, never the trial swap rule, never with the zone
diagnostic, and always a validation run, also on a build where that setup is already approved. It qualifies
nothing by itself. Each setup is run and read separately. Use the tested package's own commit (`VERSION`,
`package_commit=` in `launch.txt`) for the load and the reading. Keep the closed `db/sentinel.db` beside
`guard/`. Keep the load and the reports together outside the guard directory. Run
`PYTHONPATH=src python3 benchmarks/runner/chat_qualify.py read <run>/guard --setup <setup> --load <trial>/chat-load.jsonl --out <report>`
twice, into two files: the two readings must be byte-identical. An independent audit of the same run must agree,
and only then does `chat_qualify.py record <report> --second-reading <report2> --audit <audit.json>` print an
entry, as PENDING: only the maintainer's own commit of the registry approves it. For setup B the reading also
requires that face recognition was loaded with one enrollment, stayed on and at work at every capture, and that
the report holds no personal detail. (Check 23 was read with the earlier tools: package `558ccc5`, tools
`36d3a45`.) The reading says PASS, FAIL or MISSING for each predeclared item: memory
within the existing 5,000,000,000 B steady and 5,400,000,000 B peak limits, no scene deadline missed, the largest
wait of a scene check behind a question at most 2,000 ms and **at least one question interrupted by an incident**.
Periodic checks allow a question 1,500 ms to finish. They cannot supply the required incident evidence.
The trial also requires at least 100 answers bound to frames, no lost incident signals, at least 13.5 processed
frames per second at every status capture, readable memory samples covering at least 90% of the run and no
external notification attempts. A queued incident can hold one extra source image in memory while a periodic
check runs. At 640 × 480 BGR this can retain 921,600 bytes of pixel data. A missing image, replacement or
failed submission blocks qualification even if the incident itself was saved. Only a run
that passes every item gives a record, printed as *pending*; it enters a build by the maintainer's own commit with
their decision, and that build is a new package. What no record says: that answers are accurate, or that chat's
pause under memory pressure was exercised on a device (it is shown with scripted readings only).

*What chat does not do, in either case.* It answers; it performs no action. Asked to change a zone, move the
camera, send an alert, acknowledge an incident, switch a feature, run a command or say who somebody is, it does
none of it: Sentinel itself answers from fixed text, with what chat cannot do and where your own control for it is
(Edit zones with the run's control key, Settings → Features, `sentinel incident ack` with monitoring stopped,
`identity.sh`, `bash start.sh --position` outside a monitoring session). The scene model is not asked such a
question, and the card says that the answer is Sentinel's, not the model's.

*What chat does not count (beta.2 fix16).* Asked how many people or visits there **were** ("How many people came
to the door today?"), chat answers from the records, not from the picture: each zone case's presences, the fewest
separate visits its presences can be ("at least"), how many presences that leaves undecided, and that no count of
people or visits is recorded. A presence is one tracked stay in a zone: a tracker that loses a person and finds
them again records two, so three trips can read as one case with four presences, at least two visits and two
undecided. That is the record's honest state, and chat never turns it into an exact number. A question about the
picture ("How many people are in the picture?") or about now ("How many people are there?") is read as before.

*When chat cannot answer.* While memory pressure is high or cannot be read, chat waits and says why; it opens
again by itself once pressure has been low for 60 s. If the scene worker itself has stopped, chat and scene
analysis say so (Features shows an error of the scene worker) instead of "busy": monitoring continues, and
restarting Sentinel starts the worker again.

**Headless preparation (visual chat only; a separate step, never part of a launch).** For a Jetson whose owner
decides to run it without a desktop, from a plain SSH shell (not a terminal inside the desktop):

```bash
bash ~/sentinel-beta/package/prepare-headless.sh             # shows what would change, then asks before each step
bash ~/sentinel-beta/package/prepare-headless.sh --restore   # afterwards: starts the desktop again, if this step stopped it
```

It first lists the logged-in graphical sessions that would end with the desktop (their unsaved work is lost) and
the memory now, then asks for each privileged step by its own word: **STOP-DESKTOP** (`sudo systemctl stop
display-manager`; nothing is disabled) and **DROP-CACHE** (`sync; sudo sysctl -w vm.drop_caches=1`, once). Enter
skips a step. A remote desktop (VNC or similar) started another way is not ended by it. A desktop that is changing
(`activating`, `deactivating`) or whose state cannot be read counts as running, as for `start.sh`, and the stop is
offered for it. What it did is recorded in `~/sentinel-beta-data/observe/headless-preparation.txt` (deleted with the
run records by `uninstall.sh --delete-data`). A stop that was interrupted (Ctrl-C, a lost SSH session) or that
`systemctl` reported as failed is recorded with the state it left, and counts as this step's unless the desktop was
still running then. `--restore` starts only a desktop that this step stopped, and nothing while the desktop is
changing or its state cannot be read; it refuses while a run is still going (a desktop starting during a run can
take the memory the run needs), asks
**RESTORE**, and if the desktop does not start it says how to recover it. The launcher's closing lines remind you
when the desktop is still stopped by this step.

The models load first (1-2 minutes). By default, the launcher stops 60 minutes after readiness.
For one open-ended monitoring session use `bash start.sh --until-stopped`. This option works for core
monitoring, visual chat that a record of this build or the owner's extension covers (either setup) and the
owner's experimental
combination of face recognition and visual chat using the reference files. The combined option requires both
models and keeps validation history separate. It retains the strict memory and swap checks, startup timeout
and normal shutdown. Stop with Ctrl-C once or `bash stop.sh`. Closing a browser tab does not stop
monitoring. Keep the launcher terminal open or use tmux. The camera stops when the process exits.
This option does not restart after a fault or reboot. For this mode only, guard samples roll over
every 18,000 samples and retain the previous file. Check free disk space as incident history grows.
Qualification and all other validation runs remain timed. The run counts
as ready when the detector has loaded your recorded engine on the GPU and run its warm-up frames through detection
and tracking, and nothing you did not select was started; a run that does not become ready is stopped at once.
That shows a working detector and tracker, not yet the camera: the dashboard shows whether frames arrive. Start
nothing else on the Jetson until `OBS_exit`.

- **Dashboard (your browser):** http://127.0.0.1:18090/dashboard on the workstation, through the tunnel above. It
  shows the live view, the people being tracked and the incidents of your zones (with face recognition, also the
  experimental face labels); the page is served on the Jetson's 127.0.0.1 only. Each launch keeps its records in
  a folder of its own (`~/sentinel-beta-data/observe/obs-<UTC>`, named when it starts). After a stop and a new
  launch, the earlier runs' incidents are listed under **Earlier runs** (the latest 20 from the latest 20 runs),
  read only, and each incident's page names the run, by that folder, that recorded it; a case of an older run still
  opens from its address. **Validation runs are kept apart:** a launch with face recognition, or with visual chat
  as a validation run, lists
  and opens only earlier validation runs' cases, and a core monitoring launch only monitoring runs'. A launch whose
  chat a qualification record covers is a monitoring run when it has no face recognition (setup A); with face
  recognition (setup B) it stays a validation run, because recognition is experimental. Each run's
  `launch.txt` says which it was (`history=`). The copies
  of a database made before an upgrade (`db/upgrade-backups/`) are never listed and never opened as a run. Lost video shows as Degraded (`video stale`, then `video offline`) and OFFLINE in the
  live view, until frames arrive again.
- **What a zone's case says in the list.** Each case of a zone states its presences without being opened. A
  **presence** is one continuous stay of one track in the zone that lasted the zone's minimum time. It is not a
  person and not a visit: a tracker that loses a person and finds them again records two presences, and nothing
  joins presences by track number, nearness or time. The case's first line states four things apart: the number of
  **presences** observed; the fewest **separate visits** they can be, always as a minimum (`at least 2 separate
  visits`), with how many presences that leaves undecided (`; 2 more presences may be further visits or
  continuations (the record cannot tell)`); how many presences were seen entering and seen leaving; and, for a
  zone with a threshold line, how many began or ended with a confirmed crossing of it (`across the line: 1 inward,
  1 outward`). It never states an exact number of visits or a maximum: one presence can be more than one visit (a
  person who steps out and back within the gap tolerance, or a track that passes from one person to another, stays
  one presence, and a line can count two inward crossings within it), and a person who was never detected is in
  none. Two presences count as two visits for the minimum when both tracks were measured in the zone at the same
  time (and their boxes were measured apart: beta.2 fix14), when the earlier one was seen leaving before the later one began, or when the later one was seen entering.
  A case recorded by an earlier build is shown as it was recorded (`then left`, `entry not recorded (an earlier
  build's observation)`), with `N recorded by an earlier build` in its first line: none of it is counted as seen
  entering or leaving, and it separates no two presences. **Outside the zone, for an entry or
  a departure, means clear of it**: the person's foot point further from its edge than the **edge margin** (one
  hundredth of the picture: about 5 px of a 480-line picture), on a track that was followed without a break: no
  gap longer than the gap tolerance, no jump of its box from one frame to the next, and no other person's box over
  it, also the box of a person who was detected there within the gap tolerance and has just gone undetected (beta.2
  fix13: the tracker can pass a number to that box, and "then left" followed the other person). A person who stands on the zone's edge, with a foot point over the edge by less than the margin, has
  neither left nor entered, however long it lasts; nor (beta.2 fix13, proposed for evaluation) has one whose foot
  point is measured beyond the margin but never beyond **twice the margin** (0.02 of the picture: about 10 px down a
  480-line picture; a value in the picture, not a distance on the floor, and not yet measured on a device): the
  dashboard then says `measured outside the zone's edge margin, but never beyond twice that margin`, the visit stays
  undecided, and a step that really ended that near the edge is undecided too; a box that jumps across the picture, and two people whose boxes
  overlap, prove neither. **The same detections must not have another reading** (beta.2 fix14, proposed for
  evaluation; the independent reviews of 19 and 20 December 2026). A box that shows only a part of the person where
  they stood proves no exit, and one that grew back no entry: with the lower body hidden (behind furniture, a
  partial detection), one side hidden, or the box cut by the picture, the foot point leaves the zone without the
  person moving, and the dashboard says `measured outside the zone only while its box showed less of the person, as
  with a part of the body hidden`. Since beta.2 fix15 (rule 5) this no longer rests on the box's width: a box that
  lies within the place the person's box had in the zone is never evidence that they left, also when it got
  narrower or wider meanwhile; and for a box elsewhere, every place the person could stand if a part of them is
  missing must be clear of the zone. A box that leaves that place and keeps its proportions, as of a person who
  walks away from a camera above them, is trusted as before. The price, stated: a person who really leaves while
  only a part of them is detected is counted, but their exit is not stated until the whole box is seen clear of
  the zone; a person who walks straight away from a camera at head height (the box shrinks about its own top) and a
  person whose head the picture cuts off while they walk up it are not seen leaving. A new number first detected where a person who was measured leaving had stood, while that
  track is no longer detected or lies over the place, says `first seen where a track measured leaving had stood`
  and adds no visit to the minimum: one person under a new number looks the same. A second box on the same person
  (`its box was never measured apart from another presence's`) adds none either; two people who were measured apart
  once are two, also when that was before the second came into the zone and each was followed from there without a
  gap or a jump. A second box that overlaps the first by less than 0.4 and does not lie within it still reads as a
  second person, as two people side by side do: the two cannot be told apart from their boxes. A walk is followed
  by its own measured motion, and a first step too far to be followed (from standing, at a low frame rate) is taken
  as the walk's first when the very next detection goes on the same way and no other person's box was at either
  place (beta.2 fix15). **How this depends on the frame rate, as measured offline on scripted walks, not on a
  device:** at 30, 15 and 10 processed frames a second, and at uneven intervals between 33 and 198 ms, every
  scripted walk into and out of a zone was stated (96 walks at constant speed, 72 with a person's acceleration, and
  a further 96 with and without a threshold line); at 5 frames a second all of those 168 were stated too, but in
  the further set a walk across a third of the picture that is over in half a second, with a person's
  acceleration, has two or three frames, is not followed (`not followed without a break (its box jumped)`), and
  its entry or exit stays undecided (1 of 6 walks each way, with and without a line). The fewer frames a walk has, the less of it is measured: one displaced detection, a
  detection that returns, and two numbers that change places are breaks at every frame rate, and nothing is carried
  through frames that did not arrive. Write down the processed frames a second (System health) with any retest. A
  foot point at exactly twice the margin has stepped, across every edge alike, and an overlap at exactly a bound
  has reached it. A case's page says which rule decided its presences (`decided under rule 5: edge margin 0.01, a
  step beyond 2 margins`); a presence recorded on one margin by the build of 17 December is shown as recorded (`then
  left (as a build with one edge margin recorded it: no step beyond twice the margin was asked)`), is counted
  under `N recorded under one edge margin or another rule (not counted as seen)`, and separates no two presences.
  For the latest three presences it
  says when each began, what its record says of its end, and how it began: `in zone 3.1 s, then left` (measured
  clear of the zone for at least half the gap tolerance after the last detection in it: the whole stay was
  measured, and a frame without a detection at the end does not undo it); `still in the zone at the
  last report, 12.4 s so far`; or `in zone at least 2.9 s; departure not observed: video was lost` (also: the track
  was lost, the stream reconnected, the person was no longer detected, last measured outside the zone and then no
  longer detected, measured outside the zone only within its edge margin, outside its edge margin only briefly, not
  followed without a break, or the record ends); then `seen entering` (measured clear of the zone for at least the
  gap tolerance before), `entry not confirmed: measured outside the zone for only 0.3 s before` (or only within
  its edge margin, or not followed into the zone without a break), or `entry not
  observed: first seen in the zone` (with `after video started`, `after the stream reconnected` or `after video
  resumed` when that was just before: the person may have been there already). A time given as "at least" is what was measured, not the length of the visit. The case's own page lists every presence this way, above the stored
  rule observations, which are unchanged. **Needs review** appears only on a case that nobody has acknowledged and
  that holds a presence whose departure is unknown, with the question: did this person leave the zone? Nothing else
  asks for a decision. A case counts only its own presences: the first presence of a case may continue the last
  one of the case before it. And a visit while no frame arrives is not recorded at all: the line under the list
  (below) says when video was lost.
- **A threshold line (optional).** A zone may have a line across the way in, with one side named inside: in
  `live.yaml` as `line: {a: [x, y], b: [x, y], inside: left}` (the side as one looks from a to b on the picture), or
  in **Edit zones** under **Threshold line**: **Add a line**, drag its ends A and B (or use the arrows: one pixel of
  the camera's picture), and check the words on the picture; **Swap inside and outside** if the zone's side does
  not read inside. The line raises no alert and changes nothing the zone counts. A crossing is confirmed only for
  one confirmed person who was detected beyond the line's dead band (0.01 of the picture) on both sides, on every
  frame in between, without a jump or another person's box over theirs, and whose path went through the line
  itself. A person who stands on the line, walks past its end, or is lost by the tracker while crossing is counted
  as a change of side that was **not confirmed**, with why. A confirmed inward crossing is how a stay began (`seen
  entering: crossed the line inward`) only for a person the zone itself saw entering (measured clear of it for the
  whole gap tolerance, followed into it without a break), a confirmed outward one how it ended (`then left across
  the line`) only for a person the zone itself saw leaving (measured clear of it for half the gap tolerance, followed
  without a break, and not in it again): the same evidence as without a line (beta.2 fix13: before, one detection
  clear of the zone was enough, and one detection with the legs hidden made a departure across the line and two
  visits where the same detections without a line made one; beta.2 fix14: a detection whose box is shorter, so
  that the person's side of the line is not measured, crosses nothing, where a person whose legs were hidden had
  counted one crossing each way; beta.2 fix15: likewise a box that shows a part of the person where they stood, or
  one side of them). Both count for the case's fewest separate visits. The zone's row counts every confirmed crossing of
  the run; a count of crossings is not a count of visits. Draw the line on the zone's edge across the way in: a line
  through the middle of a zone still counts its crossings as crossings, and says nothing of entering or leaving the
  zone, also for a person first seen a pixel outside it. The zone's row says how many crossings each way were confirmed in this
  run, and how many changes of side were not. A reconnect, a new launch and a person already inside when the video
  starts cross nothing. An earlier revision of this package refuses a saved zones file that holds a line: remove
  the line before going back to one. Without a line a zone is exactly what it was.
- **Framing guidance.** Under the zones, one line says whether recent measured foot points give anything to check
  (`Framing: 2 things to check`), and the lines behind it say what: how many samples it is made of and how old they
  are; that most of them lie within a few pixels of a picture edge (`34 of 35 samples lie within 5 px of the
  picture's bottom edge`: aim the camera lower, so that the floor where a person stands is inside the picture);
  that boxes reached the picture's bottom edge (the feet may be below the picture, and such a box is in no zone
  that tests the bottom centre); or that a zone decides by a few pixels (how many samples would change sides if
  they lay 2 px elsewhere), and since beta.2 fix13 which of its edges decides: each edge is moved alone 2 px out and
  2 px in, its corners where the moved line meets the neighbouring edges, on the same samples (`Zone Doorway,
  its left edge: 231 of 315 samples are inside the zone; with that edge alone 2 px further out, 313; ...`), with what
  to do: draw that edge on floor that is plainly in the picture, clear of where the samples cluster, and compare a
  draft in the editor before saving. It is a preview: the zone is not changed, and more samples inside a zone is no
  proof that it works better. A sample is where the bottom centre of a counted box was measured on one frame: not a
  person, not a visit, and not a measure of how well a zone works. The samples are at most 512 of the last five
  minutes, kept in memory only, and start again when the stream reconnects. Nothing is concluded from fewer than 8,
  and with video that is not fresh the page says that the samples are from before. The guidance never moves a zone
  and never says that feet are visible.
- **What the video covered.** Under the incident list, also when it is empty, the dashboard says for how long this
  run's video was fresh and lists its interruptions, as of the runtime's last report. An **interruption** is any
  time longer than the track expiry (1 s) without a processed frame, or with video that was not fresh (a
  disconnect, stale or offline video), measured from the last fresh frame to the next: the same gap after which the
  zone rule ends a presence as "video stalled", so a case and this line name the same interval. A freeze of under
  two seconds is one (`no frame was processed`), and so is a pause of the device itself: also when the runtime's
  own loop was held up and took no step until the next frame, the presence ends as "video stalled" and the person is
  first seen again "after video resumed" (beta.2 fix13: before, such a pause read "not detected" and "detected in the
  zone again after 5.1 s"). A person who is not detected while frames go on (a covered lens still delivers frames)
  is not an interruption of the video: the case says the track expired. No
  case does not show that nobody was there: a person in view only during an interruption, one the detector missed,
  and one whose feet are below the picture's edge are not recorded. These figures are kept in memory for the run
  only.
- **When person detection cannot report.** While video arrives but the detector returns no usable result (it fails
  on every frame, or keeps failing), the live view says occupancy is unknown and the health panel says for how long
  detection could not report. Once that reaches 10 s within 2 minutes it becomes one health incident, kept on this
  device and never sent to a channel; repeated failures and short recoveries add to the same incident, and it ends
  after 2 minutes of arriving video without a failure, stating the measured time without a usable result. A single
  failed frame, or a few seconds of them, is counted in the health panel and opens nothing. Time without any frame
  is lost video, not a detector failure. Those timings are the video's offline threshold and the incident merge
  window, not measured choices; a health incident stays open until you act on it, like every incident.
- **When incident records cannot be written.** The runtime checks that it can still write its incident database:
  every write's outcome, and while nothing happens a small check once a minute (one write of the database's own
  header, no record changed). If writes fail (a full or read-only disk, an input/output error), the dashboard shows
  Degraded with the cause, and the incidents panel says since when, what waits in memory to be retried, and that
  observations made meanwhile are kept only in memory. A volume with less than 1 GB free is reported before writes
  fail. When writes work again it says for how long they failed, how many observations were recorded late and how
  many were lost: a time without records is not a time in which nothing happened. On this reference device the
  snapshot store already stops saving pictures below 10% of the disk free, earlier than this warning.
- **A zone diagnostic, for one launch (opt-in).** When a zone does not record what you expect, launch once with
  `--zone-overlay` added: `bash ~/sentinel-beta/package/start.sh --device-artifacts
  ~/sentinel-beta-data/config/device-artifacts.json --zone-overlay` (`check.sh` takes it too). Every picture of the
  live view then shows, drawn into the picture itself: your zones (yellow), each person's box, and the foot point the
  zone rule tests (the bottom centre of the box; a cross: green while it counts toward the zone's minimum time, cyan
  once it has entered, red outside the zone, orange when it is not counted). At the top: the frame's number and its
  size as decoded, each zone's saved polygon, what the rule did with each person and why, the newest entry or reset
  of the last 5 s, and the last two **holds**: where someone stood still for at least 1 s, with its time and length,
  the outcome (entered; reset, and why; in the zone but not long enough; not confirmed; out), the frames whose foot
  point was inside, the longest dwell and the median foot point. A hold stays on the pictures until two newer ones
  replace it, so a test made alone can be read on return to the dashboard. The marks are where the rule's own
  numbers put them, in Fit or Actual size and in a screenshot. Nothing is saved, and incidents are recorded exactly
  as without it. What else differs: each picture comes once the rule has decided on its frame (one step later),
  `launch.txt` and the run's starting line say the diagnostic was on, and the status page counts the decisions and
  lists the last eight holds. Pictures are made only while the dashboard shows them.
- **Feature-control key** (to pause or resume the live view, and face, scene or chat where they run, in Settings → Features), from
  another SSH shell once the run is ready: `cat "$(ls -d ~/sentinel-beta-data/observe/obs-*/ | sort | tail -n 1)db/control-key"`
- **Clean stop:** Ctrl-C **once** in the Jetson window, then wait for `OBS_exit` (up to about 2 minutes; press no
  other key). Then close the tunnel with Ctrl-C.
- **If the window was lost:** `bash ~/sentinel-beta/package/stop.sh`. It asks only that observation's own guard or
  runtime to stop. For a run of an earlier revision whose launcher stopped the desktop, it also says what that run
  recorded about it.
- **If you stopped the desktop with the headless preparation:** `bash ~/sentinel-beta/package/prepare-headless.sh
  --restore` once the run has ended; if that fails, `sudo systemctl start display-manager`.

A Ctrl-C or the 60-minute stop that ends cleanly reads `clean=yes` and `OBS_exit=0`. With face recognition the
closing also reads `enrollment=unchanged`, or `enrollment=changed_by_identity_commands (revoke 1)` (or purge,
enroll) when you used `identity.sh` during the run, which the run follows (section 6); a change those commands
do not account for (none of their lines in the audit log, or a permission in the identity folder changed) reads
`enrollment=CHANGED` and `OBS_exit=1`: report it. A guard stop reads
`status=guard_stop`, `ended_by=the guard`, `OBS_exit=1`: the memory guard ended the run safely. With the route, the
run's folder also keeps the record it used (`device-artifacts.json`) and `launch.txt` reads
`resource_validation=pending`: a run that ends cleanly is an observation, not a validation of your device.

Each rule observation is committed to a small queue file beside the run's incident database
(`db/observation-spool.db`) before it is recorded, and removed once it is. If the incident database could not be
written for a while, the observations wait there, in the order they arrived, and are written once it can be; if the
run stops meanwhile, also abruptly (a power cut), the next launch of the same kind records them into that run's own
records, with their own observation times, without a picture (the frame is gone) and without sending an alert for
them; the dashboard and the closing say how many. A launch that lost no write leaves no queue file. The queue is
bounded (16 MiB of data, about 8,000 observations, and a 4 MiB log), and takes no backlog while the volume's free
space is within the reserve kept for snapshots. While it cannot take an observation (those bounds, a full or
read-only volume, a damaged file at its place, which is left as it is), observations wait in memory only (at most
256) and are lost if the process stops; beyond that, further ones are dropped. The dashboard's incidents panel says
how many wait and where (committed to the queue file, or in memory only), how many were dropped, and for each
interruption that dropped some, when and the span of their observation times, for the rest of the run. The closing
then reads, for example, `rule_observations_not_recorded=6 (2 waiting in memory at the stop, never written; 4 dropped
at the queue's bound; ...)`, with the same times, and `rule_observations_queued=5 (...)` for those committed to the
queue file at the stop, which are not lost; `launch.txt` records each count. Observations not recorded are not
recorded anywhere, and the count is of entries and exits, not of visits. Nothing is protected before it is committed
to the queue file, or on a volume that refuses writes.

## 10. Operating limits (the accepted build's, unchanged)

- **Memory.** With visual chat, launch needs MemFree ≥ 5,680,693,248 B, MemAvailable ≥ 4,000,000,000 B and memory
  in use below 1,294,012,416 B (numbers from one run on the reference device). Without visual chat (core
  monitoring, with or without face recognition) launch needs what the memory guard itself needs to start: MemFree
  ≥ 3,500,000,000 B, MemAvailable ≥ 4,000,000,000 B and memory in use below 2,000,000,000 B. That is the guard's
  existing start headroom, set for the full stack: **no start figure has been established for core monitoring
  alone**, on any device (earlier builds' core-monitoring runs on the reference device recorded their memory, a
  peak of memory in use below 2.73 GB in the runs the guard stopped: observations of a few runs, not a
  requirement and not this build's), and with a desktop session running a device may not reach it until you free
  memory yourself. The
  guard stops the run at memory pressure
  ≥ 4,800,000,000 B, MemFree < 1 GiB, MemAvailable < 2 GiB, any swap activity or a sampling gap over 0.5 s
  (with `--swap-in-trial`, a supervised trial of core monitoring alone: one page swapped in, once in the run,
  with healthy memory, is a recorded warning instead; section 9).
  On your device these are the same limits, kept as limits: they were derived from the reference device's
  measurements, and nothing shows yet that a run on your device stays inside them.
- **Time.** By default 60 minutes after readiness. Optional `--until-stopped` retains the 300 s startup limit. A wait for memory before START:
  at most 300 s.
- **Scope.** One camera: its sub stream for core monitoring and visual chat, its main stream with face
  recognition. With face recognition: one enrolled person, one person in view; recognition is context only.
- **Chat.** Advisory answers about one frame; one question at a time, at most 300 characters. Monitoring comes first.
  It performs no action: a request to act is answered by Sentinel's own fixed text (section 9). Check `chat_support=` for your profile.
- **Other programs.** When a run ends, the memory guard stops a `llama-server` only if that run started it (it
  descends from the guard; checked by process number and start time). Another `llama-server` of your user is counted
  (`llama_server_unresolved` in `guard/result.json`), named in a NOTE by the launcher, left running and never
  signalled; the run then reads `clean=no`. The launcher still refuses to start while one runs, and its memory use
  can trigger the guard's stop: do not run another one during an observation.
- **Privacy.** The page is on the Jetson's 127.0.0.1 only. Each run keeps records (numbers per face result, no
  pictures) in `~/sentinel-beta-data/observe/obs-<UTC time>/`; `guard/run.err` holds the runtime's own messages,
  which can name the camera's host and port. Delete a folder when you no longer need it; never share footage, the
  enrollment or credentials.

## 11. Uninstall and recovery

```bash
bash ~/sentinel-beta/package/uninstall.sh            # remove the app, KEEP my data (asks UNINSTALL); --keep-assets keeps the downloaded models and builds
bash ~/sentinel-beta/package/uninstall.sh --delete-data   # remove the app AND delete my local Sentinel data (shows it all, asks DELETE)
bash ~/sentinel-beta/package/uninstall.sh --delete-data --preview   # only show what it would delete and keep; nothing changes
```

| | Removed | Kept |
|---|---|---|
| `uninstall.sh` | the package, the Python environment, the assets, `cache/`, `tmp/`, the installer's two record files; then the prefix itself if nothing else is in it | your data directory, and anything in the prefix that the installer did not make |
| `uninstall.sh --keep-assets` | the same, without the assets | the assets (the downloads and both builds), and a small `uninstall.sh` in the prefix to remove them later |
| `uninstall.sh --delete-data` | the same, and in your data directory: the enrollment (sealed gallery, its copies, the inbox's photos, the audit log), any diagnostic raw embedding capture (`identity/raw-captures/`, made only by a validation run with `--face-capture-raw`; the launcher never makes one), every run's records (incidents, their pictures, launch and guard records), the build records, the configuration and settings, the zones saved from the dashboard, the device-artifacts record | anything in the data directory that Sentinel did not make (listed by name), and copies, exports, backups or delivered notifications outside it |

It removes only what the installer's own record names, and refuses while anything from the installation runs.
**By default your data directory is kept**, unchanged, and its place is shown: for an upgrade or a reinstall. With
`--delete-data` it lists every item it would delete and everything it keeps, then deletes only when you type
`DELETE` (`--yes` never answers that question). It finds Sentinel's data by where Sentinel writes it; nothing is read
or decrypted, so it works without the Python environment and without python3-cryptography. Each item is looked at
again after it is deleted: anything still there is reported by name, nothing of the app is removed then, and the
same command finishes it once the item can be deleted. An interrupted deletion is finished the same way (`bash
~/sentinel-beta/uninstall.sh --delete-data`, or without `--delete-data` to keep what is left). Deletion cannot be
undone. If you kept the assets, or an uninstall was interrupted, finish with `bash ~/sentinel-beta/uninstall.sh`. No
sudo; nothing outside the two directories is touched. The directory of an extracted TensorRT binding (section 2) and
the extracted archive are yours to delete.

Recovery, in one place: an interrupted `install.sh` or `uninstall.sh` is completed by running it again; an
interrupted download or environment setup by running that script again; builds as in section 5; a lost launch
window with `stop.sh` (section 9).

### Manual camera positioning (experimental, separate from monitoring)

Stop monitoring first. Disable automatic following in the camera app and stop other controllers.
Keep the Jetson dashboard tunnel on port 18090. From the installed package directory run
`bash start.sh --position`. This mode contacts the camera only after you type `POSITION`.
Use the camera’s local ONVIF device service URL, with no credentials in it. Type the ONVIF user
and password at the hidden prompts. Prefer HTTPS. Use HTTP only on a trusted private network.

Open `http://127.0.0.1:18090/` on the Mac and enter the temporary session key shown in the
terminal. Watch the view in the camera app. Press Stop to check acknowledgement before moving.
Use the available direction and zoom buttons for bounded steps. Home requests the camera's own
home position when supported. There is no automatic following. An unsupported control is absent.
This adapter needs a compatible ONVIF Media profile, same-origin PTZ endpoint, UsernameToken
authentication and a bounded generic velocity space for each movement axis. Support on a specific
camera requires a supervised check.

No zones, face recognition, or recording run during positioning. After any movement, restore
the original framing and check it visually, including zoom. Press Enter at the terminal to finish.
Type `ALIGNED` only when the view matches. Otherwise leave monitoring off and run positioning
again. A failed command can still move the camera. Check the device directly if Stop is uncertain.
The installation's launcher refuses a new monitoring run until the pending framing check clears.
The lock covers this installation only. Never run a second launcher or direct camera client that
moves the camera at the same time. A subsequent launch starts new tracks and face associations.

## 12. Which steps touch a camera or face data

| Step | Camera | Face data |
|---|---|---|
| `preflight.sh`, `install.sh`, `setup-env.sh`, `fetch-assets.sh`, `guarded-build.sh`, the build scripts, `record-artifacts.sh`, `configure.sh`, `uninstall.sh` | no | none (the two face *model* files are downloaded and hashed; they describe nobody) |
| `uninstall.sh --delete-data` | no | deletes the sealed enrollment and the inbox's photos as files, after you type DELETE; nothing is opened |
| `identity.sh enroll … --dry-run` | no | reads your photos; stores nothing |
| `identity.sh enroll …` | no | reads your photos, writes the sealed enrollment, deletes the copies in the inbox |
| `identity.sh list`, `revoke`, `purge` | no | reads or changes the sealed enrollment |
| `check.sh` | no | none: with face recognition enabled it only looks whether an enrollment is there; nothing is opened |
| `start.sh --position`, after POSITION | ONVIF queries and operator-requested commands only | none |
| Ordinary `start.sh`, before START | no | none |
| `start.sh`, after you type START | **yes: the camera's main stream** with face recognition, its sub stream without | core monitoring: **none** (nobody is enrolled, compared or named). With face recognition: **yes**, faces in view are compared with your enrollment; per-face numbers are recorded, no pictures |
| The dashboard, during a run | shows the live view, to your workstation through your SSH tunnel only | with face recognition, shows the experimental labels |
| `stop.sh` | no (it ends a run) | none |

Nothing is enrolled, opened or sent anywhere automatically. Snapshots and external notifications stay off.

## 13. Reporting a problem

Report security problems privately using the instructions in `SECURITY.md` at the top of the extracted package.
[Read the security policy online](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/blob/master/SECURITY.md).

Open an installation issue:
<https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/issues/new?template=installation-issue.md>. It asks for
what is below. **The tracker is public.** Keep the report free of the camera address, passwords, the passphrase, the
control key, names, pictures, footage and your enrollment, and paste single lines rather than whole log files
(`guard/run.err` can name your camera's host).

```text
When (UTC):
Package: (first line of ~/sentinel-beta/package/VERSION)
Device: (the first five lines of `bash preflight.sh`)
Step: preflight / install / setup-env / fetch-assets / guarded-build llama / guarded-build engine / enrollment / record-artifacts / check / launch (which prompt) / dashboard / stop / uninstall
What I did:
What I expected:
What happened (the exact STOP line, or the last lines printed):
For a guarded build: RESULT.txt of that run (~/sentinel-beta-data/builds/<step>-<UTC time>/), and how you prepared memory:
For a launch: the "Observation ended", "ended_by", "runtime_after_guard", "enrollment", "route" and "OBS_exit" lines:
For the device-artifacts route: everything `check.sh --device-artifacts FILE` printed (checksums and versions; no paths outside your home, no secrets):
Anything else running on the Jetson at the time:
```

## 14. What was and was not verified

**With revision 5, for real, on the reference device, without a camera** (the installation rehearsal of 2026-11-13
to 2026-11-15): the preflight with an extracted TensorRT binding; installation, reinstallation and uninstall in
separate directories; the Python environment built from the pinned files; every model file downloaded from upstream
and equal to its SHA-256; the llama.cpp build (two jobs, 53 minutes); the engine export, completed once (section 5),
under the monitor that is now `lib/guarded_run.py`; the device-artifacts record made from those builds, its
verification, and the route's admission decision for that record. In that rehearsal the caches and temporary files
were kept inside its own directory by a file of the rehearsal's, not by the package.

**Offline checks of changes in revisions 6, 7, 8, 9 and 10** (temporary directories, synthetic files, stand-ins; the
package's tests). Revision 6: the installation's own cache, settings and temporary locations in every script;
`guarded-build.sh` and its front end, with the monitor unchanged; uninstall removing `cache/` and `tmp/`. Revision 7:
this guide's wording, `README.md`, `LICENSE` and `THIRD_PARTY_NOTICES.md`. Revision 8: the release designation
`v2.0.0-beta.1` with the version string `2.0.0b1`, and how two documents name the licence file. Revision 9:
the dashboard's script, checked in a test browser with synthetic data (headless Chromium with its own scroll
anchoring switched off for the conversation; not in a browser that has no scroll anchoring). This revision, 10
(beta.2): which observations may notify a channel, checked with synthetic incident databases,
synthetic observations, a stand-in notifier and the upgrade of a synthetic database written by the released
v2.0.0-beta.1 code; no notification provider was called. And the linked successor incident after a zone edit,
checked with synthetic zone observations and the same synthetic database. And core monitoring from a new
installation: the launcher, the record's features, the admission check and the guard's `core` readiness, checked
on Linux with temporary installations and stand-ins for the camera, the detector, the memory guard and sudo; in
one test the package's own runtime ran with synthetic devices and recorded one synthetic zone entry. And the
dashboard's incidents of earlier runs and each incident's run, checked with synthetic databases and, through the
package's launcher and runtime with synthetic devices, in a test browser (a stop, a new launch, the first run's case
found again); and an incident's opening observation on its page and in the dashboard's preview, checked with a
synthetic case and in a test browser. Zone timing, and the zone diagnostic with its holds, checked with synthetic
frames and tracks, the diagnostic also through the package's launcher and runtime with synthetic devices, and its
drawing with this device's OpenCV on synthetic pictures. The zone entries a case states on the dashboard, and what
an ended presence records, checked with synthetic observations in temporary databases and with seven labelled
synthetic replays (an outside pass, an entry, repeated observations, two entries in one case, lost video during a
visit, a lost track, a visit while no frame arrives); no camera or model has shown them. Detector health, checked
with synthetic frames and a fake detector through the runtime loop: failing on every frame, failing in bursts,
failing slowly while the camera keeps delivering, single failures minutes apart, a brief glitch, a camera that
stalls, the stop while it fails, and the entry after recovery; no real detector failure has been observed.
Incident recording health, checked with real read-only and full volumes (a small tmpfs in an unprivileged
namespace) and SQLite's real read-only and full errors: what the dashboard shows while idle and after a failed
write, the resumption with its measured interval, and the next entry recorded exactly once; not on a real failing
disk. The two chat setups and the one decision between them (beta.2 fix19), checked with synthetic approval
records, simulated qualification runs of each setup read by the reader, stand-ins for the launcher's devices and a
test browser on the real dashboard. Those checks used no camera, model or enrollment.

**Earlier live evidence covers visual chat in Setup B only.** The measured runtime at `7c0fa5c` ran for 30 minutes
on the reference Jetson with one enrollment. It answered 201 questions and reported five cases on time.
The three questions selected for the walking cues finished normally. Two other questions were interrupted by
cases, one after a delayed step and one during an uncued crossing. The maintainer accepted the timing deviations.
This trial establishes neither repeatable timing on cue nor the accuracy of answers or recognition.
No record approves either setup on this runtime. Setup B chat is supported by the owner's extension of that
trial's approval, `chatext-obs-20261224t151503z-20261225`, without a live retest.
This candidate has had no live launch.

Earlier builds of revision 10
were launched on the reference device (a rehearsal on 23 November 2026; the build `mod56f7042`, installed and
tested there on 17 December 2026): the camera and the detector ran under the launcher and the guard, which are
observations of those builds (section 9).

**Not verified** on another device or on stock JetPack 6 with Ubuntu 22.04. The Setup B trial used the
reference files. Core monitoring alone, the device-artifacts route and a start with a desktop running have
no new measurements from this trial. The drawings and input checks on a Mac used synthetic data.
Minimum build memory and time remain unknown. No resource profile,
memory level, frame rate or stability figure exists for another Jetson. Tests with stand-ins are not an installation on a clean
Jetson.

## 15. Licences

- **This package's own files** (the scripts, their helpers, the manifests, this guide and the application under
  `app/`) are under the MIT License: `LICENSE`.
- **Nothing else is in the archive.** The Python packages and model files that `setup-env.sh` and `fetch-assets.sh`
  download, llama.cpp, and NVIDIA's software on your device keep their own licences. Read
  `THIRD_PARTY_NOTICES.md` before you start: it names each item with its source and its licence as upstream states
  it, among them AGPL-3.0 (Ultralytics and the detector weights), the LFM Open License v1.0 (the scene model, with
  a condition on commercial use) and NVIDIA's licence agreements.
- **Face embeddings are biometric data.** Enrol only yourself, and use a camera only where local privacy law
  allows it.
