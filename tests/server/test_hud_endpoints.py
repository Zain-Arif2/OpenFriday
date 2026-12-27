"""Tests for lightweight HUD endpoints (/v1/system/stats, /v1/tasks/summary)."""

from __future__ import annotations

import builtins
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server.routes import router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_system_stats_returns_nulls_without_psutil(client: TestClient) -> None:
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "psutil":
            raise ImportError("psutil not installed")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=fake_import):
        resp = client.get("/v1/system/stats")

    assert resp.status_code == 200
    assert resp.json() == {
        "cpu_percent": None,
        "ram_percent": None,
        "disk_percent": None,
    }


def test_tasks_summary_returns_top_three_open_tasks(client: TestClient, tmp_path) -> None:
    with patch("openjarvis.tools.task_tracker.get_config_dir", return_value=tmp_path):
        from openjarvis.tools.task_tracker import TaskTrackerTool

        tool = TaskTrackerTool()
        for i in range(4):
            tool.execute(action="add", title=f"Task {i + 1}", due=f"2099-01-0{i + 1}")
        resp = client.get("/v1/tasks/summary")

    assert resp.status_code == 200
    tasks = resp.json()["tasks"]
    assert len(tasks) == 3
    assert "Task 1" in tasks[0]

