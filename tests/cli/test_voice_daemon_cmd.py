from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from click.testing import CliRunner

from openjarvis.cli import voice_daemon_cmd
from openjarvis.daemon.runtime import read_daemon_state, write_daemon_state


def test_detach_does_not_accept_a_stale_startup_log(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(voice_daemon_cmd, "process_alive", lambda _pid: False)
    monkeypatch.setattr(
        voice_daemon_cmd,
        "read_daemon_logs",
        lambda **_kwargs: ["Voice daemon loop started (listening, PID 999)."],
    )
    spawn = MagicMock(return_value=SimpleNamespace(pid=1234))
    monkeypatch.setattr(voice_daemon_cmd.subprocess, "Popen", spawn)

    result = CliRunner().invoke(voice_daemon_cmd.voice_daemon, ["start", "--detach"])

    assert result.exit_code != 0
    assert "exited before startup was confirmed" in result.output
    assert "started in background" not in result.output
    assert read_daemon_state()["voice_state"] == "stopped"
    assert voice_daemon_cmd._read_pid() is None
    assert "-m" in spawn.call_args.args[0]
    assert "openjarvis" in spawn.call_args.args[0]


def test_detach_confirms_only_the_child_process_startup(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(
        voice_daemon_cmd, "_read_pid", MagicMock(side_effect=[None, 4321])
    )
    monkeypatch.setattr(voice_daemon_cmd, "process_alive", lambda _pid: True)
    monkeypatch.setattr(
        voice_daemon_cmd,
        "read_daemon_logs",
        lambda **_kwargs: ["Voice daemon loop started (listening, PID 4321)."],
    )
    monkeypatch.setattr(
        voice_daemon_cmd.subprocess,
        "Popen",
        lambda *_args, **_kwargs: SimpleNamespace(pid=1234),
    )

    result = CliRunner().invoke(voice_daemon_cmd.voice_daemon, ["start", "--detach"])

    assert result.exit_code == 0
    assert "started in background (PID 4321)" in result.output


def test_status_does_not_report_stale_voice_state_when_stopped(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(voice_daemon_cmd, "_read_pid", lambda: None)
    monkeypatch.setattr(voice_daemon_cmd, "detect_optional_engines", lambda: {})
    write_daemon_state(
        {"running": True, "voice_state": "listening", "started_at": 1.0, "ram_mb": 10}
    )

    result = CliRunner().invoke(voice_daemon_cmd.voice_daemon, ["status"])

    assert result.exit_code == 0
    assert "Stopped" in result.output
    assert "Voice: stopped | Uptime: 0s" in result.output
    assert "RAM:" not in result.output
