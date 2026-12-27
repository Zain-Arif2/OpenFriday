"""Mocked tests for daemon doctor, model downloader, wake-word start guard, and cloud 429 cooldown."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from openjarvis.daemon.doctor import (
    build_doctor_report,
    download_daemon_models,
    has_wake_word_backend,
    verify_file_min_size,
)
from openjarvis.engine.openrouter_free_models import (
    MAX_RATE_LIMIT_ROTATIONS,
    call_with_rate_limit_rotation,
    clear_rate_limit_cooldowns,
    is_model_on_cooldown,
    record_rate_limit,
)


def test_has_wake_word_backend_checks_models() -> None:
    # Default wake words only need Vosk; openWakeWord is NOT required.
    ok, _ = has_wake_word_backend(engines={"openwakeword": False, "vosk": False})
    assert ok is False

    # openWakeWord alone is skipped for default ("friday") wake words.
    ok2, _ = has_wake_word_backend(
        engines={"openwakeword": True, "vosk": False},
        oww_models_present=True,
    )
    assert ok2 is False

    # openWakeWord IS used when "jarvis" is explicitly configured.
    ok3, name3 = has_wake_word_backend(
        engines={"openwakeword": True, "vosk": False},
        wake_words=("friday", "jarvis"),
        oww_models_present=True,
    )
    assert ok3 is True
    assert name3 == "openwakeword"

    # Vosk is the default backend for "friday".
    ok4, name4 = has_wake_word_backend(
        engines={"openwakeword": False, "vosk": True},
        vosk_present=True,
    )
    assert ok4 is True
    assert name4 == "vosk"


def test_wake_words_cli_list_set_add_remove(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.toml"
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg_file))
    from openjarvis.cli.voice_daemon_cmd import voice_daemon
    from openjarvis.core.config import load_config

    if hasattr(load_config, "cache_clear"):
        load_config.cache_clear()

    runner = CliRunner()
    res_list = runner.invoke(voice_daemon, ["wake-words", "list"])
    assert res_list.exit_code == 0
    assert "friday" in res_list.output
    assert "vosk" in res_list.output
    assert "not started" in res_list.output

    res_add = runner.invoke(voice_daemon, ["wake-words", "add", "jarvis"])
    assert res_add.exit_code == 0
    assert "openwakeword" in res_add.output
    assert "will load" in res_add.output

    res_rem = runner.invoke(voice_daemon, ["wake-words", "remove", "jarvis"])
    assert res_rem.exit_code == 0
    assert "not started" in res_rem.output

    res_set = runner.invoke(voice_daemon, ["wake-words", "set", "friday,फ्राइडे"])
    assert res_set.exit_code == 0
    assert "Vosk grammar: [friday, [unk]]" in res_set.output


def test_doctor_report_and_cli_table() -> None:
    from openjarvis.cli.voice_daemon_cmd import voice_daemon

    rows = build_doctor_report()
    names = {r.component for r in rows}
    assert "Mic device" in names
    assert "VAD" in names
    assert "Wake word (openWakeWord)" in names
    assert "Wake word (Vosk, default)" in names
    assert "STT (faster-whisper)" in names
    assert "TTS backend" in names
    assert "System tray" in names
    assert "Global hotkeys" in names

    runner = CliRunner()
    res = runner.invoke(voice_daemon, ["doctor"])
    assert res.exit_code == 0
    assert "OpenFriday Daemon Doctor" in res.output
    assert "uv sync --extra" in res.output


def test_daemon_start_refuses_without_wake_backend() -> None:
    from openjarvis.cli.voice_daemon_cmd import voice_daemon

    runner = CliRunner()
    with (
        patch("openjarvis.cli.voice_daemon_cmd._read_pid", return_value=None),
        patch(
            "openjarvis.daemon.doctor.has_wake_word_backend",
            return_value=(False, "no offline wake-word backend/model available"),
        ),
    ):
        res = runner.invoke(voice_daemon, ["start"])
    assert res.exit_code == 1
    assert "friday daemon doctor" in res.output


def test_verify_and_download_models_rejects_tiny_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    tiny = tmp_path / "tiny.zip"
    tiny.write_bytes(b"small")
    ok, reason = verify_file_min_size(tiny, 100)
    assert ok is False
    assert "too small" in reason

    def _fake_download(_url: str, dest: str) -> None:
        Path(dest).write_bytes(b"x" * 10)

    msgs = download_daemon_models(
        download_fn=_fake_download,
        oww_download_fn=lambda: None,
    )
    assert any("openWakeWord models downloaded" in m for m in msgs)
    assert any("rejected" in m for m in msgs)


def test_rate_limit_rotation_cap_and_2min_cooldown() -> None:
    clear_rate_limit_cooldowns()
    assert MAX_RATE_LIMIT_ROTATIONS == 2

    # Record a 429 on model-a; it must be skipped for 120s.
    record_rate_limit("vendor/model-a:free", now=100.0)
    assert is_model_on_cooldown("vendor/model-a:free", now=150.0) is True
    assert is_model_on_cooldown("vendor/model-a:free", now=225.0) is False

    # Starting with a cooled-down model jumps straight to the next healthy one.
    record_rate_limit("vendor/model-a:free")
    calls: list[str] = []
    switches: list[tuple[str, str]] = []

    def _ok_call(model: str) -> str:
        calls.append(model)
        return f"ok:{model}"

    res, used = call_with_rate_limit_rotation(
        _ok_call,
        "vendor/model-a:free",
        candidate_models=[
            "vendor/model-a:free",
            "vendor/model-b:free",
            "vendor/model-c:free",
        ],
        sleep_fn=lambda _s: None,
        on_switch=lambda prev, nxt: switches.append((prev, nxt)),
    )
    assert res == "ok:vendor/model-b:free"
    assert used == "vendor/model-b:free"
    assert calls == ["vendor/model-b:free"]
    assert switches == [("vendor/model-a:free", "vendor/model-b:free")]

    # Hard cap: 429 across pool stops after at most 2 rotations.
    clear_rate_limit_cooldowns()

    class _RateLimitError(Exception):
        status_code = 429

    attempts: list[str] = []

    def _always_429(model: str) -> str:
        attempts.append(model)
        raise _RateLimitError("429")

    with pytest.raises(RuntimeError, match="free models are rate limited"):
        call_with_rate_limit_rotation(
            _always_429,
            "m/1:free",
            candidate_models=["m/1:free", "m/2:free", "m/3:free", "m/4:free"],
            sleep_fn=lambda _s: None,
        )
    # 1 initial + 2 rotations = 3 total attempts max.
    assert len(attempts) == 3
    clear_rate_limit_cooldowns()
