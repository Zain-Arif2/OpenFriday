"""Mocked tests for the unified single-process voice + gesture daemon service."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.daemon.gestures import CameraArbitrationLock, DaemonGestureWorker
from openjarvis.daemon.pipeline import VoiceDaemonController
from openjarvis.daemon.runtime import UnifiedDaemonService, read_daemon_state


def test_single_process_lazy_gestures_and_pause_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    arb = CameraArbitrationLock()
    fake_cap = MagicMock()
    created = []

    def _make_worker() -> DaemonGestureWorker:
        w = DaemonGestureWorker(arbitration=arb, capture_factory=lambda _i: fake_cap)
        created.append(w)
        return w

    mic_stop = MagicMock()
    mic_start = MagicMock()
    voice = VoiceDaemonController()

    # Default: gestures OFF -> MediaPipe / gesture worker NOT lazy-loaded.
    svc = UnifiedDaemonService(
        voice=voice,
        arbitration=arb,
        gesture_worker_factory=_make_worker,
        mic_stop_fn=mic_stop,
        mic_start_fn=mic_start,
        gestures_enabled_initial=False,
    )
    assert created == []
    assert svc.snapshot()["voice_state"] == "listening"
    assert svc.snapshot()["gestures_enabled"] is False
    assert svc.snapshot()["camera_owner"] == "none"

    # Toggle gestures ON at runtime -> lazy-loads worker and acquires camera.
    ok, _msg, snap = svc.set_gestures_enabled(True)
    assert ok is True
    assert len(created) == 1
    assert snap["gestures_enabled"] is True
    assert snap["camera_owner"] == "daemon"

    # Pause all immediately releases BOTH mic and camera.
    after = svc.pause_all()
    assert after["voice_state"] == "paused"
    assert after["gestures_enabled"] is False
    assert after["camera_owner"] == "none"
    mic_stop.assert_called_once()
    fake_cap.release.assert_called_once()


def test_camera_arbitration_between_daemon_and_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    arb = CameraArbitrationLock()
    arb.acquire("browser")
    voice = VoiceDaemonController()
    svc = UnifiedDaemonService(voice=voice, arbitration=arb)

    ok, msg, _snap = svc.set_gestures_enabled(True)
    assert ok is False
    assert "browser" in msg


def test_daemon_status_and_control_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    from openjarvis.server.app import create_app

    client = TestClient(create_app(engine=MagicMock(), model="test-model"))

    r1 = client.post("/v1/daemon/control", json={"action": "gestures_on"})
    assert r1.status_code == 200
    assert r1.json()["ok"] is True
    assert read_daemon_state()["camera_owner"] == "daemon"

    # Page cannot acquire camera while daemon owns it.
    r2 = client.post("/v1/daemon/control", json={"action": "page_camera_acquire"})
    assert r2.status_code == 200
    assert r2.json()["ok"] is False

    # Pause all releases camera.
    r3 = client.post("/v1/daemon/control", json={"action": "pause_all"})
    assert r3.status_code == 200
    assert r3.json()["state"]["camera_owner"] == "none"
    assert r3.json()["state"]["voice_state"] == "paused"

    r_status = client.get("/v1/daemon/status")
    assert r_status.status_code == 200
    data = r_status.json()
    for key in (
        "running",
        "pid",
        "uptime_seconds",
        "voice_state",
        "gestures_enabled",
        "camera_owner",
        "wake_words",
        "detectors",
    ):
        assert key in data

