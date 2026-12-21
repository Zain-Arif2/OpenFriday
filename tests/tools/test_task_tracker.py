"""Tests for the JSON-backed task tracker."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from openjarvis.core.registry import ToolRegistry
from openjarvis.tools.task_tracker import TaskTrackerTool


@pytest.fixture
def tool(tmp_path: Path, monkeypatch) -> TaskTrackerTool:
    monkeypatch.setattr(
        "openjarvis.tools.task_tracker.get_config_dir", lambda: tmp_path
    )
    return TaskTrackerTool()


def _task_id(result_content: str) -> str:
    return result_content.split()[2].rstrip(":")


def test_task_tracker_add_and_list(tool: TaskTrackerTool) -> None:
    added = tool.execute(action="add", title="Write demo", due="2099-01-02")
    assert added.success
    task_id = _task_id(added.content)

    listed = tool.execute(action="list")
    assert listed.success
    assert f"{task_id}: Write demo (due 2099-01-02)" in listed.content


def test_task_tracker_sorts_due_dates_and_marks_overdue(tool: TaskTrackerTool) -> None:
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tool.execute(action="add", title="Later", due=tomorrow)
    tool.execute(action="add", title="Past due", due=yesterday)

    result = tool.execute(action="list")
    assert result.success
    assert result.content.index("Past due") < result.content.index("Later")
    assert "Past due" in result.content and "[OVERDUE]" in result.content


def test_task_tracker_done_and_remove(tool: TaskTrackerTool) -> None:
    added = tool.execute(action="add", title="Finish work")
    task_id = _task_id(added.content)
    completed = tool.execute(action="done", id=task_id)
    assert completed.success
    assert tool.execute(action="list").content == "No open tasks."

    another = tool.execute(action="add", title="Remove work")
    removed = tool.execute(action="remove", id=_task_id(another.content))
    assert removed.success
    assert tool.execute(action="list").content == "No open tasks."


@pytest.mark.parametrize("params", [{}, {"action": "add"}, {"action": "wat"}])
def test_task_tracker_rejects_missing_or_unknown_input(
    tool: TaskTrackerTool, params: dict[str, str]
) -> None:
    assert not tool.execute(**params).success


def test_task_tracker_rejects_invalid_date(tool: TaskTrackerTool) -> None:
    result = tool.execute(action="add", title="Bad date", due="2026-02-30")
    assert not result.success
    assert "YYYY-MM-DD" in result.content


def test_task_tracker_reports_unknown_id(tool: TaskTrackerTool) -> None:
    result = tool.execute(action="done", id="missing")
    assert not result.success
    assert "No task found" in result.content


def test_task_tracker_handles_missing_file(tool: TaskTrackerTool) -> None:
    assert tool.execute(action="list").content == "No open tasks."


def test_task_tracker_reports_corrupt_json_without_overwriting(
    tool: TaskTrackerTool, tmp_path: Path
) -> None:
    path = tmp_path / "tasks.json"
    path.write_text("{bad json", encoding="utf-8")
    result = tool.execute(action="list")
    assert not result.success
    assert "Could not read task data" in result.content
    assert path.read_text(encoding="utf-8") == "{bad json"


def test_task_tracker_is_registered() -> None:
    ToolRegistry.register_value("task_tracker", TaskTrackerTool)
    assert ToolRegistry.contains("task_tracker")
