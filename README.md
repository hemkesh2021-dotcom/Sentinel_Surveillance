<div align="center">

```
███████╗███████╗███╗   ██╗████████╗██╗███╗   ██╗███████╗██╗     
██╔════╝██╔════╝████╗  ██║╚══██╔══╝██║████╗  ██║██╔════╝██║     
███████╗█████╗  ██╔██╗ ██║   ██║   ██║██╔██╗ ██║█████╗  ██║     
╚════██║██╔══╝  ██║╚██╗██║   ██║   ██║██║╚██╗██║██╔══╝  ██║     
███████║███████╗██║ ╚████║   ██║   ██║██║ ╚████║███████╗███████╗
╚══════╝╚══════╝╚═╝  ╚═══╝   ╚═╝   ╚═╝╚═╝  ╚═══╝╚══════╝╚══════╝
```

**Sentinel v2: edge monitoring for one camera on an NVIDIA Jetson**
*Person detection and tracking · zone rules · incidents and alerts · a local dashboard ·
local visual chat (experimental until a setup is approved for the exact build) · experimental face recognition*

![Version](https://img.shields.io/badge/version-2.0.0--beta.2-orange?style=for-the-badge)
![Status](https://img.shields.io/badge/status-experimental_pre--release-red?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Jetson](https://img.shields.io/badge/NVIDIA-Jetson_Orin_Nano-76B900?style=for-the-badge&logo=nvidia&logoColor=white)
[![Website](https://img.shields.io/badge/website-live_demo-76B900?style=for-the-badge)](https://hemkesh2021-dotcom.github.io/sentinel-site/)

</div>

## Explore Sentinel in your browser

**[Understand the project](https://hemkesh2021-dotcom.github.io/sentinel-site/)** ·
**[Try the interactive dashboard](https://hemkesh2021-dotcom.github.io/sentinel-site/dashboard.html)**

The project site explains how a camera observation becomes a local incident and shows the hardware and processing flow.
The interactive demo lets you explore incidents, the Ask panel, appearance settings and scripted scenarios such as
an arrival, retained identity and a stalled stream — **no Jetson, installation or camera is needed**.
It uses synthetic scenes and scripted answers; it demonstrates the interface, not recognition accuracy or live model performance.
For a real device, continue with the [beta installer](#install-on-your-own-jetson-tester-package-experimental)
and [Wiki](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki).

## Beta 2 dashboard

![Sentinel Beta 2 dashboard tracking a simulated figure through the doorway, answering a question, showing the incident snapshot and editing the zone.](docs/media/dashboard-tour.gif)

[Open the 67-second GIF at full size](docs/media/dashboard-tour.gif) · [Try the doorway simulation](https://hemkesh2021-dotcom.github.io/sentinel-site/#doorway)

Recorded in the Beta 2 dashboard with a simulated camera feed and a scripted chat reply.

<details>
<summary>View the earlier Beta 1 dashboard in light and dark mode</summary>

### Light mode

![Sentinel dashboard in light mode, using synthetic demonstration data](docs/media/dashboard-light.png)

### Dark mode

![Sentinel dashboard in dark mode, using synthetic demonstration data](docs/media/dashboard-dark.png)

</details>

## Try it

| If you have | Do this |
|---|---|
| A browser | Open the [project website](https://hemkesh2021-dotcom.github.io/sentinel-site/): a hardware tour and a [demo dashboard](https://hemkesh2021-dotcom.github.io/sentinel-site/dashboard.html) running the real dashboard code on a scripted scene. No device is involved. |
| Any computer with Python 3.10+ | Clone the beta, run `pip install -e '.[dev]'`, then `pytest` ([Portable development](#portable-development-ci-runs-on-every-push)). No camera, GPU or model needed. |
| A Jetson Orin Nano | Try the experimental [tester package](packaging/beta-install/QUICKSTART.md), and report problems with the [installation issue form](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/issues/new?template=installation-issue.md). |

## Read more

- [Your slowest model shouldn't make your fastest decisions: lessons from an edge AI camera on a Jetson](https://dev.to/hemkesh2021dotcom/your-slowest-model-shouldnt-make-your-fastest-decisions-lessons-from-an-edge-ai-camera-on-a-jetson-5ep6) (dev.to; also on [Hashnode](https://hemkesh.hashnode.dev/slowest-model-fastest-decisions-edge-ai-jetson))

---

> **Sentinel v2.0.0-beta.2 candidate** · Tester installer revision 10 · Application `2.0.0b2`
>
> Start with [one camera on one Jetson](#install-on-your-own-jetson-tester-package-experimental).
> Core monitoring works without face enrollment or a language model.
> The beta name is a release designation, not a validation result. This candidate is for supervised testing.

## What to try in beta.2

- **Draw a doorway.** Mark the floor where people cross, check the tracked foot point, save and restart.
  Watch one entry, then reopen the incident from Earlier runs.
- **Read a visit count.** Sentinel distinguishes confirmed visits from uncertain returns when someone leaves
  the picture. A visit count does not identify how many different people entered.
- **Ask about a frame or a recorded incident.** Visual chat can use one held frame for follow-ups, zoom and
  room scans. The dashboard identifies the source. A question cannot move the camera or send an alert.
- **Position a compatible camera.** Manual positioning runs separately from monitoring. Check the zone after moving.
- **Try optional recognition.** The dashboard lists known faces first. Recognition and identity retention remain
  experimental. A name can be cleared when people cross or tracking becomes uncertain.

Read the [beta.2 candidate notes](docs/RELEASE_NOTES_v2.0.0-beta.2.md) for the scope of visual chat,
[installation guide](packaging/beta-install/QUICKSTART.md) for device requirements and
[version history](#earlier-releases) for earlier releases.

## Overview

Sentinel watches one camera from an NVIDIA Jetson Orin Nano. It detects and tracks people, applies zone rules, opens
incidents in a local SQLite database and delivers alerts through a restart-safe outbox. A dashboard on the device's
loopback address shows the live picture, the incidents with their snapshots and, in validation runs, face recognition
per tracked person. Face recognition (DeepFace with Facenet512 and YuNet) and scene analysis with a local
vision-language model (LFM3-VL-2B through llama.cpp's `llama-server`) are optional lanes. They run only when the
configuration lists their adapters as admitted, or in guarded validation runs.

v2 is a rewrite of the v1 prototype as a tested package (`src/sentinel/`, command `sentinel`). Every observation
carries its frame's source time, the boot and the stream epoch. Stale or mismatched results never drive a current
decision. A face is associated with at most one person, and an unknown face is never called a stranger. Fire or smoke
from the scene model alone is never a critical alarm. Empty, fresh, stale and offline states are published
explicitly.

## Architecture

```mermaid
flowchart TB
    CAMERA["RTSP camera"] --> CAPTURE

    subgraph JETSON["NVIDIA Jetson — local inference and storage"]
        CAPTURE["Capture and buffers<br/>One stream · frame stamps"]
        DETECT["YOLOv8n / TensorRT<br/>ByteTrack"]
        RULES["Zone and scene rules"]
        STATE["Track state and history<br/>Bounded RAM"]
        DB[("SQLite incidents<br/>Delivery outbox")]
        OUTBOX["Alert worker<br/>Retries and delivery status"]
        GALLERY[("Sealed gallery")]
        FACE["Face matching<br/>YuNet · Facenet512<br/>Track association"]
        VLM["LFM3-VL-2B / llama.cpp<br/>Shared scene and chat worker"]
        DASH["Dashboard / status API<br/>127.0.0.1:18090"]

        CAPTURE --> DETECT --> RULES
        RULES --> STATE
        RULES --> DB --> OUTBOX
        DETECT -. frames and tracked people .-> FACE
        GALLERY -. matching .-> FACE
        FACE -. track identity .-> STATE
        CAPTURE -. frames .-> VLM
        VLM -. scene reports .-> RULES
        CAPTURE -. live preview .-> DASH
        STATE --> DASH
        DB --> DASH
        VLM -. visual answers .-> DASH
    end

    OUTBOX -. when configured .-> TELEGRAM["Telegram alerts"]
    DASH <-->|SSH tunnel| BROWSER["Operator browser"]
```

Solid arrows show the core data flow. The preview reuses captured frames.
The [beta.2 candidate](docs/RELEASE_NOTES_v2.0.0-beta.2.md) fixes the zone editor layout. Setup B visual
chat is supported by an owner-approved extension of the 24 December approval. The updated build was not
retested live. Setup A is pending. Face recognition and track-once retention remain experimental.

- **Two Ask paths:** visual questions use the shared local scene model, with scene monitoring taking priority and
  chat bounded and cancellable. Questions about recorded activity use current track state, bounded RAM history and
  read-only SQLite queries; that path does not call the model.
- **Controls:** appearance stays in the browser. Operator-key-protected feature controls pause or resume the
  runtime's available lanes.
- **Guarded sessions:** the validation launcher supervises the runtime with the memory guard. This is an external
  supervisor for those sessions, not an always-running component of every installation.

| Area | Package path |
|---|---|
| Capture, frame identity, freshness | `src/sentinel/media/` |
| Person detection and tracking | `src/sentinel/inference/`, `src/sentinel/tracking/` |
| Zone and schedule rules, scene hazards | `src/sentinel/rules/` |
| Incidents, snapshots, the database | `src/sentinel/incidents/`, `src/sentinel/storage/` |
| Alert outbox and Telegram | `src/sentinel/alerts/` |
| Face association, sealed gallery, matching | `src/sentinel/identity/` |
| Scene analysis, llama-server, chat | `src/sentinel/scene/` |
| Status page and dashboard | `src/sentinel/status_page.py`, `src/sentinel/web/` |
| The runtime and the command line | `src/sentinel/demo_runtime.py`, `src/sentinel/runtime.py`, `src/sentinel/cli.py` |
| Operator check tooling (memory guard, readings) | `benchmarks/runner/` |

Device-only libraries (TensorRT, CUDA, DeepFace, OpenCV) are imported only when a device lane starts, so the package,
its configuration checks and its tests run on any machine.

## Feature status

Updated for the **v2.0.0-beta.2** candidate. Implemented behavior, a successful observation and formal
acceptance are different claims.

| Feature | Implemented and checked | Availability and remaining limits |
|---|---|---|
| Detection, tracking, zone rules, incidents and alert outbox | Portable tests; bounded reference-device checks, including one real Telegram send | Core monitoring; no production acceptance |
| Dashboard, live preview and incident details | Browser tests and reference-device observations; light/dark appearance and Settings | Preview is opt-in; snapshots and notifications are off in the tester profile |
| Face recognition | YuNet / Facenet512, track association and single-person observations; satisfactory behavior reported by the maintainer on 11 November | Validation runs only; F2 has never passed, false-acceptance data and multiple-person testing are pending |
| Identity retention | Separate established-identity ledger, bounded by track life, evidence and time; regression tests and operator feedback | Opt-in `--identity-retention`; proposed values, not validated wrong-identity retention rates |
| Visual Ask, follow-ups, refresh, zoom and scan | Local LFM3 model path with scene priority, bounded held frames and cancellation; offline/browser checks and operator feedback | Supported by a record of the exact build for one of two setups (A: 640 × 480 substream, no face recognition; B: main stream with face recognition, chat alone), or by the owner's one recorded extension of such a record. Setup B is supported by an owner-approved extension of the approval measured on an earlier build, and the updated build was not retested live. Setup A is pending. Answer accuracy is unverified. |
| Ask from records | Supported questions use track state, bounded RAM history and read-only incident/delivery queries; coverage and gaps are stated | Shares chat availability; no model inference on this path and no arbitrary database queries |
| Scene analysis | Capped LFM3 profile and guarded integration observations on the reference device | Requires the configured admitted profile or validation route; no general device/resource guarantee |
| Runtime feature controls | Same-origin/page-token protections and operator key; pause/resume the run's existing lanes | Opt-in; controls do not load or admit new features |
| Tester installer r10 | Core monitoring is the default. Earlier builds ran on the reference device | Other Jetsons and stock JetPack remain unverified |

The default face-vote rule is unchanged. With retention enabled, **Known · current match** and **Known · retained**
are distinct: a numeric track ID alone never establishes continuity. The model cannot establish a person's identity;
supported “who” questions report the system's recognition records.

During the 24 December Setup B trial on the earlier dashboard, 201 questions were answered and two real cases interrupted different
requests from the three completed cue questions. The maintainer accepted these timing deviations. In an earlier capped LFM3 integration
check, execution, recognition-execution and memory passed, but the overall reading did not pass because cancellation
was not exercised. A separate cancellation check is separate evidence. The
[Wiki status page](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Status-and-limitations) and
[session record](docs/IMPLEMENTATION_STATUS.md) preserve those limits.

## Getting started

### Portable development (CI runs on every push)

Use Python 3.10 or newer. The portable suite needs no camera, GPU or model.
Before a tag is published, check the dashboard job, the portable suites on Python 3.10 and 3.12
and the required browser journey on the release commit.

Once the tag is available, use the following commands. For an unpublished checkout, skip the first two lines.

```bash
git clone --branch v2.0.0-beta.2 https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance.git
cd Sentinel_Surveillance
python -m venv .venv && . .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest                              # browser tests run when a Chromium-family browser is found
sentinel config validate config/default.yaml  # checks a configuration file
sentinel --version                            # sentinel 2.0.0b2
```

### Install on your own Jetson (tester package, experimental)

Use the r10 archive and matching `.sha256` file from the same
[GitHub prerelease](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases).
If beta.2 is not listed, its public package is still pending. In a new folder containing just the two files, run

```bash
sha256sum -c sentinel-personal-beta-*-r10.tar.gz.sha256
```

Continue only after the checksum succeeds. Extract the verified archive and read
[`packaging/beta-install/QUICKSTART.md`](packaging/beta-install/QUICKSTART.md). The guide is also inside the archive.
Record the archive name, its verified SHA-256 and the package commit shown in `VERSION`.

- **Core monitoring** needs a camera and an engine built on your Jetson. Face enrollment is optional.
- **Own-device builds** use the opt-in `--device-artifacts` route. This verifies the files named by your record.
  It cannot grant supported chat or establish memory use, speed or stability on another device.
- **Stock JetPack is unverified.** The reference device runs L4T R36.4.7 with an Ubuntu 24.04 userland. On stock
  JetPack 6 the installer goes on only with `--accept-unverified-platform`.
- **You supply your own camera and configuration.** The archive contains no gallery, credentials, weights, engine or recordings.
- **Face data and camera controls.** Use `identity.sh enroll` for optional enrollment. Monitoring requires START.
  Camera positioning is a separate operator action. Section 12 of the guide explains the steps.
- **Licences.** The archive holds Sentinel's own files (MIT). What it downloads keeps its own licences, among them
  AGPL-3.0 and the LFM Open License v1.0:
  [`THIRD_PARTY_NOTICES.md`](packaging/beta-install/THIRD_PARTY_NOTICES.md).

Problems go to the [installation issue form](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/issues/new?template=installation-issue.md).

### Choose the right device guide

For a new tester installation, use the [installer guide for this checkout](packaging/beta-install/QUICKSTART.md).
It covers prerequisites, memory preparation, guarded builds, enrollment, artifact checks, the SSH tunnel and clean stop.
**The launch's final START prompt is the step that permits the camera to open.**

[`docs/BETA_QUICKSTART.md`](docs/BETA_QUICKSTART.md) records the maintainer's separate private launcher and existing
device setup. It is not an installation recipe for another account. The root `BUILD.md`, `SETUP_GUIDE.txt` and v1
scripts are legacy documentation/code, not the v2 tester installation path.

## Data and privacy

- Credentials (the camera URL, the Telegram token, the gallery passphrase) come from the environment and are never
  written to the repository or the database. Configuration files must hold none.
- The face gallery is sealed with a passphrase, needs recorded consent to enroll, and can be revoked and purged
  (`sentinel identity`). Face embeddings are biometric data.
- The gallery holds no names. Dashboard labels are anonymous by default; optional operator-configured display labels
  can appear in records answers. Face recognition is context only: it never grants or denies anything.
- Never commit galleries, photos, footage, run evidence or credentials.

## Repository layout

Start with the [code map and test guide for contributors and coding agents](AGENTS.md).
It traces a frame from the RTSP camera through detection and tracking to the incident dashboard.

| Path | What it is |
|---|---|
| `src/sentinel/`, `tests/`, `config/`, `pyproject.toml` | Sentinel v2 |
| `benchmarks/runner/` | v2 operator check tooling (memory guard, readings of saved evidence) |
| `packaging/` | the tester installation package (`beta-install/`) and the tool that builds its archive |
| `docs/` | v2 status record, requirements trace, alpha notes, release notes, legacy v1 README |
| `surveillance4_1.py`, `dashboard.py`, `build_face_db.py`, `start_sentinel.sh`, `requirements.txt`, `.env.example`, `BUILD.md`, `SETUP_GUIDE.txt`, `tests/test_dashboard.py` | legacy v1; the setup guides carry v2 navigation notices; see [`docs/LEGACY_V1.md`](docs/LEGACY_V1.md) |

## Earlier releases

`master` now carries v2 development and current documentation. Use release tags for an exact historical version:

| Release | Source |
|---|---|
| [v2.0.0-beta.1](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v2.0.0-beta.1) | [Tagged beta source](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/tree/v2.0.0-beta.1) |
| [v2.0.0-alpha.2](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v2.0.0-alpha.2) | [Tagged alpha.2 source](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/tree/v2.0.0-alpha.2) |
| [v2.0.0-alpha.1](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v2.0.0-alpha.1) | [Tagged alpha.1 source](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/tree/v2.0.0-alpha.1) |
| [v1.1.0](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v1.1.0) | [Legacy guide](docs/LEGACY_V1.md); GitHub's latest stable release |

The obsolete candidate branches were removed after their commits were included in `master`.
The alpha tags, releases and source downloads are preserved; link to those instead of deleted branch names.

## Maintainer

V2 maintainer: Hemkesh ([@hemkesh2021-dotcom](https://github.com/hemkesh2021-dotcom)).
Historical v1 contributor credits are kept in [`docs/LEGACY_V1.md`](docs/LEGACY_V1.md#authors).

## License

Sentinel's own code is under the MIT License: see [`LICENSE`](LICENSE). Third-party software and model files are not
part of this repository and keep their own licences; the tester package's
[`THIRD_PARTY_NOTICES.md`](packaging/beta-install/THIRD_PARTY_NOTICES.md) lists the ones it downloads.

This project is for personal / educational use. Do not deploy in public spaces without complying with local privacy
laws — face embeddings are **biometric data** (see DPDP / GDPR / BIPA).

> Note: YOLOv8 / Ultralytics is **AGPL-3.0**. Any closed-source or commercial deployment requires either open-sourcing
> the derived work or an Ultralytics commercial license.
