"""Mocked tests for single-voice floor arbitration between /friday page and daemon."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.daemon.runtime import (
    active_voice_floor_owner,
    claim_voice_floor,
    is_voice_floor_held_by,
    release_voice_floor,
)


def test_voice_floor_mutual_exclusion_release_and_ttl_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))

    # Page claims the floor at t=100 for 15s.
    ok, _ = claim_voice_floor("page", ttl_seconds=15.0, now=100.0)
    assert ok is True
    assert is_voice_floor_held_by("page", now=105.0) is True
    assert active_voice_floor_owner(now=105.0) == "page"

    # Daemon cannot claim the floor while page holds it.
    ok_d, _ = claim_voice_floor("daemon", ttl_seconds=15.0, now=105.0)
    assert ok_d is False

    # After 15s TTL expires (e.g. page crashed/closed), daemon automatically resumes.
    assert is_voice_floor_held_by("page", now=116.0) is False
    assert active_voice_floor_owner(now=116.0) == "none"
    ok_d2, _ = claim_voice_floor("daemon", ttl_seconds=10.0, now=116.0)
    assert ok_d2 is True

    # Explicit release frees the floor immediately.
    release_voice_floor("daemon")
    assert active_voice_floor_owner(now=117.0) == "none"


def test_voice_floor_server_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    from openjarvis.server.app import create_app

    client = TestClient(create_app(engine=MagicMock(), model="test-model"))

    r_start = client.post("/v1/daemon/control", json={"action": "page_voice_start"})
    assert r_start.status_code == 200
    assert r_start.json()["ok"] is True

    r_status = client.get("/v1/daemon/status")
    assert r_status.status_code == 200
    assert r_status.json()["voice_floor_owner"] == "page"
    assert r_status.json()["voice_floor_active"] is True

    r_end = client.post("/v1/daemon/control", json={"action": "page_voice_end"})
    assert r_end.status_code == 200
    assert r_end.json()["ok"] is True

    r_status2 = client.get("/v1/daemon/status")
    assert r_status2.json()["voice_floor_owner"] == "none"
    assert r_status2.json()["voice_floor_active"] is False

