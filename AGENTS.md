# Working on Sentinel

Sentinel is a local-first video monitoring system for one RTSP camera and one NVIDIA
Jetson Orin Nano Super. The core tracks people, evaluates a doorway zone and records
incidents in SQLite. It can run without enrollment or a language model.

## Start here

- Check `git status -sb` and `git log -1 --oneline`. Preserve local work. Base new contributions on
  `master`. When reproducing a release, use its tag and matching installer revision.
- Keep changes scoped to the requested feature. Treat extra cameras, new sensors and model
  replacements as separate decisions. Verify device compatibility before changing dependencies.
- Read the [architecture](README.md#architecture) and [contribution guide](CONTRIBUTING.md).
  Check the relevant [release notes](docs/) for shipped behavior. Search the
  [implementation log](docs/IMPLEMENTATION_STATUS.md) by topic or commit for past evidence.
- Work in [src/sentinel/](src/sentinel/) for v2. The top-level `dashboard.py`,
  `surveillance4_1.py` and `requirements.txt` belong to [legacy v1](docs/LEGACY_V1.md).
  The [public website](https://github.com/hemkesh2021-dotcom/sentinel-site) has its own
  repository and a scripted demo. The device dashboard lives here.

## Follow a change through v2

| Task | Start under `src/sentinel/` | Check |
| --- | --- | --- |
| Startup and configuration | [cli.py](src/sentinel/cli.py), [config.py](src/sentinel/config.py), [runtime.py](src/sentinel/runtime.py) | [Default configuration](config/default.yaml), [config tests](tests/unit/test_config.py) |
| Camera input, YOLOv8n and ByteTrack | [media/](src/sentinel/media/), [inference/](src/sentinel/inference/), [tracking/](src/sentinel/tracking/), [contracts.py](src/sentinel/contracts.py) | [Frame identity](tests/unit/test_frame_identity.py), [coverage](tests/unit/test_coverage.py) |
| Doorway entry and visit counts | [rules/zones.py](src/sentinel/rules/zones.py), [incidents/entries.py](src/sentinel/incidents/entries.py) | [Doorway replays](tests/replay/test_doorway_compare.py), [entry tests](tests/unit/test_incident_entries.py) |
| Incidents, history and alerts | [incidents/](src/sentinel/incidents/), [storage/](src/sentinel/storage/), [alerts/](src/sentinel/alerts/) | [Incident flow](tests/replay/test_v2_14_incident_flow.py), [delivery](tests/replay/test_v2_15_delivery.py) |
| Face matching and retention | [identity/](src/sentinel/identity/), [face_rows.py](src/sentinel/face_rows.py) | [Identity replays](tests/replay/test_r1_face_identity.py), [continuity](tests/unit/test_identity_continuity.py) |
| Scene reports and visual chat | [scene/](src/sentinel/scene/), [chat_evidence.py](src/sentinel/chat_evidence.py) | [Chat admission](tests/unit/test_chat_admission.py), [stale results](tests/replay/test_r3_stale_scene_results.py) |
| Device dashboard and zone editor | [status_page.py](src/sentinel/status_page.py), [web/](src/sentinel/web/) | [Zone editor journey](tests/unit/test_zone_editor_journey_browser.py) |
| Jetson launcher and packaging | [memory_policy.py](src/sentinel/memory_policy.py), [guard_notice.py](src/sentinel/guard_notice.py) | [Operator checks](benchmarks/runner/), [installer](packaging/beta-install/), [archive builder](packaging/build_archive.py) |

## Run portable checks

Use Python 3.10 or newer from the repository root. Keep full Git history for package tests.
CI uses Python 3.10 and 3.12. Portable checks use fixtures and work without a camera or GPU.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
sentinel config validate config/default.yaml
python -m pytest tests/unit/test_config.py tests/replay/test_doorway_compare.py
```

Run the affected tests for the change. For a bug, reproduce the failure and keep the regression.
Run `python -m pytest` for the full portable suite. For dashboard changes, use a Chromium-family
browser and run `python tests/support/required_tests.py tests/support/required_browser_tests.txt`.
See [CI](.github/workflows/v2-portable.yml) for the exact environment. Use the
[Jetson quick start](packaging/beta-install/QUICKSTART.md) for a supervised device trial.

## Preserve these behaviors

- Keep device-only imports behind adapters. Preserve the validated JetPack and model profiles.
  Bound queues, image buffers and work per frame. Respect memory, disk and shutdown guards.
  The [requirements trace](docs/REQUIREMENTS_TRACE.md) lists whole-device targets of 5.0 GB
  steady and 5.4 GB peak. Check the actual limits of the selected profile and measure on device.
- Carry frame identity, source time, boot ID and stream epoch through results. Use monotonic time
  for age within a boot. Stale results belong in history. Distinguish empty scenes from lost coverage.
- Keep face ownership one-to-one. Leave ambiguous matches unresolved. Clear retained names when
  continuity breaks. Missing faces and empty galleries cannot confirm a stranger. Identity never
  grants access. Report only visits supported by the evidence.
- Keep scene checks active on empty frames. A model answer alone cannot trigger a critical alert
  or control a camera. Expire confirmations across outages and stream changes. Preserve incident
  transactions, restart recovery and outbox retries. Validate provider responses and redact errors.
- Keep private footage, galleries, camera URLs, tokens, control keys and run folders out of commits,
  prompts and test fixtures. Follow [SECURITY.md](SECURITY.md) for vulnerability reports.
- Report the tested commit, commands, failures, skips and outstanding checks. Distinguish synthetic
  replays, browser tests and measured Jetson runs. Record changed runtime behavior in the implementation
  log. Identify affected package revisions and preserve published archives and their checksums.
