# Sentinel

**Local camera monitoring for NVIDIA Jetson.** Mark a doorway on one RTSP camera. When someone stays in the zone long enough, Sentinel opens a case you can review on the dashboard. YOLOv8n and TensorRT detect people, ByteTrack follows them, and SQLite keeps the incident history on the device.

**[Read the Sentinel Wiki](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki)** · [Try the demo](https://hemkesh2021-dotcom.github.io/sentinel-site/#doorway) · [Download Beta 2](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v2.0.0-beta.2) · [Release notes](docs/RELEASE_NOTES_v2.0.0-beta.2.md)

<a name="dashboard-preview"></a>

## Beta 2 dashboard

![Sentinel Beta 2 tracking a simulated person through a doorway, answering a question, showing the opening snapshot and editing the zone.](docs/media/dashboard-tour.gif)

[Open the 67-second GIF at full size](docs/media/dashboard-tour.gif) · [Project website](https://hemkesh2021-dotcom.github.io/sentinel-site/)

In the simulated feed, Track 32 spends 4.9 seconds in the doorway. With snapshots enabled, you can review the frame that triggered the one-second rule. The chat reply is scripted.

<a name="architecture"></a>

**Start with the [Wiki](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki) to understand how Sentinel works.** [Follow a frame through the system](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Architecture), [draw your first zone](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Dashboard-and-controls#draw-a-doorway-zone) or [check the tested configurations](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Status-and-limitations).

<a name="install-on-your-own-jetson-tester-package-experimental"></a>

## Install on a Jetson

**v2.0.0-beta.2** · application `2.0.0b2` · tester package r10 · supervised testing only.

1. Check the [platform requirements](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Getting-started). The reference system is a Jetson Orin Nano Super 8 GB with L4T R36.4.7 and Ubuntu 24.04. Stock JetPack and independent installations remain unverified.
2. Download the **r10 tester archive and its matching `.sha256` file** from [the prerelease](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/releases/tag/v2.0.0-beta.2). In a new folder, verify the pair before extraction. Continue only if the result is `OK`.

   ```bash
   sha256sum -c sentinel-personal-beta-949da67-mod4d6bbc1-r10.tar.gz.sha256
   ```

3. Follow the [installer guide](packaging/beta-install/QUICKSTART.md) to build the detector, record your files and check them with `--device-artifacts FILE`. Use the SSH tunnel for the dashboard. Type `START` only when ready to open the camera.

**Core monitoring** needs no face enrollment or language model. The tester profile leaves snapshots and external notifications off. Manual ONVIF positioning is experimental and runs with monitoring stopped.

The beta name is a release designation, not a validation result.

## Optional features and privacy

- **Local visual chat** uses LFM3-VL-2B. Only Setup B on the reference Jetson (main stream, faces enabled) has chat support, by extension of an earlier trial. The release was not retested live. Setup A (faces off) remains pending. [Check the limits](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Status-and-limitations#visual-chat).
- **Face recognition and identity retention remain experimental.** Enroll only with consent. Never use a match to grant access. Keep credentials, galleries and footage out of public reports.

<a name="portable-development-ci-runs-on-every-push"></a>

## Try the code

Use Python 3.10 or newer. The portable tests need no camera, GPU or model.

```bash
git clone --branch v2.0.0-beta.2 https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance.git
cd Sentinel_Surveillance
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
sentinel --version  # sentinel 2.0.0b2
python -m pytest
```

[Installation help](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/issues/new?template=installation-issue.md) · [Beta 2 discussion](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/discussions/8) · [Contribute](CONTRIBUTING.md) · [Report a security issue privately](SECURITY.md)

<a name="earlier-releases"></a>

Maintained by [Hemkesh](https://github.com/hemkesh2021-dotcom) · [Earlier releases](https://github.com/hemkesh2021-dotcom/Sentinel_Surveillance/wiki/Home#find-a-version) · [Legacy v1 scripts and credits](docs/LEGACY_V1.md)

For Sentinel’s MIT license, see [`LICENSE`](LICENSE). Downloaded components have [separate licenses](packaging/beta-install/THIRD_PARTY_NOTICES.md), including AGPL-3.0 and the LFM Open License.
