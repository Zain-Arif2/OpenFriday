"""Mocked tests for the background voice daemon runtime and endpoints."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.daemon.pipeline import VoiceDaemonController
from openjarvis.daemon.runtime import UnifiedDaemonService


def test_single_process_voice_pause_and_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    mic_stop = MagicMock()
    mic_start = MagicMock()
    voice = VoiceDaemonController()

    svc = UnifiedDaemonService(
        voice=voice,
        mic_stop_fn=mic_stop,
        mic_start_fn=mic_start,
    )
    assert svc.snapshot()["voice_state"] == "listening"

    paused = svc.set_voice_enabled(False)
    assert paused["voice_state"] == "paused"
    mic_stop.assert_called_once()

    resumed = svc.set_voice_enabled(True)
    assert resumed["voice_state"] == "listening"
    mic_start.assert_called_once()


def test_daemon_status_and_control_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    spawn = MagicMock()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    from openjarvis.core import utils as core_utils

    alive = MagicMock(return_value=True)
    terminate = MagicMock()
    monkeypatch.setattr(core_utils, "process_alive", alive)
    monkeypatch.setattr(core_utils, "terminate_process", terminate)
    from openjarvis.server.app import create_app

    client = TestClient(create_app(engine=MagicMock(), model="test-model"))
    (tmp_path / "voice_daemon.pid").write_text("123", encoding="utf-8")

    r_off = client.post("/v1/daemon/control", json={"action": "voice_off"})
    assert r_off.status_code == 200
    assert r_off.json()["state"]["voice_state"] == "paused"
    terminate.assert_called_once_with(123)

    r_on = client.post("/v1/daemon/control", json={"action": "voice_on"})
    assert r_on.status_code == 200
    assert r_on.json()["message"] == "Starting background Friday."
    spawn.assert_called_once()

    r_status = client.get("/v1/daemon/status")
    assert r_status.status_code == 200
    data = r_status.json()
    for key in (
        "running",
        "pid",
        "uptime_seconds",
        "voice_state",
        "voice_floor_owner",
        "voice_floor_active",
        "wake_words",
        "detectors",
    ):
        assert key in data
