from __future__ import annotations

from pathlib import Path

import pytest

from sentinel.cli import main
from sentinel.config import ConfigError, load_config
from sentinel.media.clock import NS_PER_SECOND

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "default.yaml"


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "sentinel.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def problems_for(tmp_path: Path, text: str) -> list[str]:
    with pytest.raises(ConfigError) as caught:
        load_config(write_config(tmp_path, text))
    return caught.value.problems


def test_shipped_default_config_is_valid_and_uses_the_guide_targets() -> None:
    config = load_config(DEFAULT_CONFIG)
    assert config.camera.id == "cam-1"
    assert config.freshness.stale_after_ns == 2 * NS_PER_SECOND
    assert config.freshness.offline_after_ns == 10 * NS_PER_SECOND
    assert config.freshness.track_expiry_ns == 1 * NS_PER_SECOND
    assert config.scene.interval_ns == 4 * NS_PER_SECOND
    assert config.scene.job_timeout_ns == 8 * NS_PER_SECOND
    assert config.scene.evidence_ttl_ns == 10 * NS_PER_SECOND


def test_every_problem_is_reported_with_its_location(tmp_path: Path) -> None:
    problems = problems_for(
        tmp_path,
        """\
config_version: 1
camera:
  id: 7
freshness:
  stale_afer_s: 2.0
  offline_after_s: -1
  track_expiry_s: .inf
""",
    )
    assert sorted(problems) == sorted(
        [
            "camera.id: Input should be a valid string (got 7)",
            "freshness.offline_after_s: Input should be greater than 0 (got -1)",
            "freshness.track_expiry_s: Input should be a finite number (got inf)",
            "freshness.stale_afer_s: unknown setting (did you mean 'stale_after_s'?)",
        ]
    )


def test_capture_defaults_and_bounds(tmp_path: Path) -> None:
    capture = load_config(DEFAULT_CONFIG).capture
    assert (capture.open_timeout_s, capture.read_timeout_s) == (10.0, 5.0)
    assert (capture.reconnect_initial_s, capture.reconnect_max_s, capture.decode_threads) == (1.0, 15.0, 1)
    assert load_config(write_config(tmp_path, "config_version: 1\ncamera: {id: cam-1}\n")).capture == capture

    problems = problems_for(
        tmp_path,
        "config_version: 1\ncamera: {id: cam-1}\n"
        "capture: {reconnect_initial_s: 5, reconnect_max_s: 2, decode_threads: 0, read_timeout_s: 61,"
        " url: rtsp://x}\n",
    )
    assert sorted(problems) == [
        "capture.decode_threads: Input should be greater than or equal to 1 (got 0)",
        "capture.read_timeout_s: Input should be less than or equal to 60 (got 61)",
        "capture.reconnect_max_s: must be at least reconnect_initial_s (2.0 < 5.0)",
        "capture.url: unknown setting",
    ]


def test_notification_default_timeout_must_fit_a_short_lease(tmp_path: Path) -> None:
    problems = problems_for(tmp_path, "config_version: 1\ncamera: {id: cam-1}\nnotifications: {lease_s: 15.0}\n")
    assert len(problems) == 1, problems
    assert problems[0].startswith("notifications.request_timeout_s: "), problems
    assert problems[0].endswith("must be at most half of lease_s (10.0 > 15.0 / 2)"), problems


def test_notification_explicit_timeout_above_half_of_the_lease_is_refused(tmp_path: Path) -> None:
    problems = problems_for(
        tmp_path,
        "config_version: 1\ncamera: {id: cam-1}\nnotifications: {lease_s: 20.0, request_timeout_s: 10.5}\n",
    )
    assert len(problems) == 1, problems
    assert problems[0].startswith("notifications.request_timeout_s: "), problems
    assert problems[0].endswith("must be at most half of lease_s (10.5 > 20.0 / 2)"), problems


def test_notification_timeout_of_exactly_half_the_lease_is_accepted(tmp_path: Path) -> None:
    text = "config_version: 1\ncamera: {id: cam-1}\nnotifications: {lease_s: 20.0, request_timeout_s: 10.0}\n"
    config = load_config(write_config(tmp_path, text))
    assert (config.notifications.lease_s, config.notifications.request_timeout_s) == (20.0, 10.0)


def test_notification_default_timeout_is_accepted_when_it_fits_the_lease(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, "config_version: 1\ncamera: {id: cam-1}\n"))
    assert (config.notifications.lease_s, config.notifications.request_timeout_s) == (60.0, 10.0)
    text = "config_version: 1\ncamera: {id: cam-1}\nnotifications: {lease_s: 20.0}\n"
    config = load_config(write_config(tmp_path, text))
    assert (config.notifications.lease_s, config.notifications.request_timeout_s) == (20.0, 10.0)


def test_offline_threshold_must_exceed_stale_threshold(tmp_path: Path) -> None:
    problems = problems_for(
        tmp_path,
        "config_version: 1\ncamera: {id: cam-1}\nfreshness: {stale_after_s: 5, offline_after_s: 2}\n",
    )
    assert problems == ["freshness.offline_after_s: must be greater than stale_after_s (2.0 <= 5.0)"]


def test_scene_evidence_must_outlive_the_job_deadline(tmp_path: Path) -> None:
    problems = problems_for(
        tmp_path,
        "config_version: 1\ncamera: {id: cam-1}\nscene: {job_timeout_s: 12, evidence_ttl_s: 10}\n",
    )
    assert problems == [
        "scene.evidence_ttl_s: must be at least job_timeout_s (10.0 < 12.0); "
        "otherwise results that meet their deadline are already expired"
    ]


def test_the_shipped_identity_section_is_the_codes_documented_starting_values(tmp_path: Path) -> None:
    # config/default.yaml is the documented starting point: copying it must not loosen matching. 0.70 is DeepFace
    # 0.0.99's Facenet512 cosine value, the code default and the value every device session ran with.
    identity = load_config(DEFAULT_CONFIG).identity
    assert identity.match_threshold == 0.70
    assert load_config(write_config(tmp_path, "config_version: 1\ncamera: {id: cam-1}\n")).identity == identity


def test_scene_server_defaults_bounds_and_no_host_setting(tmp_path: Path) -> None:
    server = load_config(DEFAULT_CONFIG).scene_server
    assert (server.port, server.request_timeout_s) == (18081, 20.0)
    assert load_config(write_config(tmp_path, "config_version: 1\ncamera: {id: cam-1}\n")).scene_server == server

    problems = problems_for(
        tmp_path,
        "config_version: 1\ncamera: {id: cam-1}\n"
        "scene_server: {port: 80, host: 0.0.0.0, cache_ram_mib: 8192}\n",
    )
    assert sorted(problems) == [
        "scene_server.cache_ram_mib: unknown setting",  # D41 is fixed in code
        "scene_server.host: unknown setting",  # loopback only (D42)
        "scene_server.port: Input should be greater than or equal to 1024 (got 80)",
    ]
    problems = problems_for(
        tmp_path, "config_version: 1\ncamera: {id: cam-1}\nscene_server: {request_timeout_s: 5}\n"
    )
    assert problems == ["<top level>: scene_server.request_timeout_s must be at least scene.job_timeout_s (5.0 < 8.0)"]


def test_duplicate_keys_are_rejected_instead_of_silently_overriding(tmp_path: Path) -> None:
    problems = problems_for(
        tmp_path,
        """\
config_version: 1
camera: {id: cam-1}
freshness:
  stale_after_s: 2.0
  stale_after_s: 20.0
""",
    )
    assert problems == ["YAML error at line 5, column 3: found duplicate key 'stale_after_s'"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "config_version: 2\ncamera: {id: cam-1}\n",
            "config_version: unsupported version 2; this build reads version 1",
        ),
        ("config_version: 1\n", "camera: required setting is missing"),
        # YAML 1.1 reads a bare `on` as a boolean
        ("config_version: 1\ncamera: {id: on}\n", "camera.id: Input should be a valid string (got True)"),
        (
            'config_version: 1\ncamera: {id: cam-1}\nfreshness: {stale_after_s: "2"}\n',
            "freshness.stale_after_s: Input should be a valid number (got '2')",
        ),
        ("- config_version: 1\n", "top level must be a mapping of settings, not list"),
        ("config_version: 1\ncamera: {id: cam-1\n", "YAML error at line 3, column 1:"),
    ],
)
def test_invalid_documents_fail_with_a_specific_message(
    tmp_path: Path, text: str, expected: str
) -> None:
    problems = problems_for(tmp_path, text)
    assert len(problems) == 1
    assert problems[0].startswith(expected)


def test_errors_never_echo_url_credentials(tmp_path: Path) -> None:
    problems = problems_for(
        tmp_path, 'config_version: 1\ncamera:\n  id: "rtsp://admin:hunter2@192.0.2.10/live"\n'
    )
    assert len(problems) == 1
    assert "hunter2" not in problems[0]
    assert "rtsp://<redacted>@192.0.2.10/live" in problems[0]


def test_cli_validate_exit_status_and_messages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["config", "validate", str(DEFAULT_CONFIG)]) == 0
    assert "valid Sentinel configuration" in capsys.readouterr().out

    bad = write_config(tmp_path, "config_version: 1\ncamera: {id: cam-1}\nfreshness: {offline_after_s: 1}\n")
    assert main(["config", "validate", str(bad)]) == 1
    assert (
        "freshness.offline_after_s: must be greater than stale_after_s (1.0 <= 2.0)"
        in capsys.readouterr().err
    )

    assert main(["config", "validate", str(tmp_path / "missing.yaml")]) == 1
    assert "cannot read file (No such file or directory)" in capsys.readouterr().err
