"""Tests for deterministic ``friday task`` CLI commands and weak-model hint."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.cli.ask import _is_weak_local_model


def test_task_add_list_done_and_remove(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "openjarvis.tools.task_tracker.get_config_dir", lambda: tmp_path
    )
    runner = CliRunner()

    added = runner.invoke(cli, ["task", "add", "Ship demo", "--due", "2099-05-01"])
    assert added.exit_code == 0, added.output
    assert "Added task " in added.output
    task_id = added.output.split()[2].rstrip(":")

    listed = runner.invoke(cli, ["task", "list"])
    assert listed.exit_code == 0, listed.output
    assert f"{task_id}: Ship demo (due 2099-05-01)" in listed.output

    done = runner.invoke(cli, ["task", "done", task_id])
    assert done.exit_code == 0, done.output
    assert f"Completed task {task_id}: Ship demo" in done.output

    listed_after = runner.invoke(cli, ["task", "list"])
    assert listed_after.exit_code == 0
    assert "No open tasks." in listed_after.output


def test_task_add_rejects_invalid_due_date(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "openjarvis.tools.task_tracker.get_config_dir", lambda: tmp_path
    )
    result = CliRunner().invoke(cli, ["task", "add", "Bad", "--due", "2026-02-30"])
    assert result.exit_code == 1
    assert "YYYY-MM-DD" in result.output


def test_weak_local_model_detection() -> None:
    assert _is_weak_local_model("qwen3.5:0.8b") is True
    assert _is_weak_local_model("llama3.2:1b") is True
    assert _is_weak_local_model("qwen3.5:1.5b") is True
    assert _is_weak_local_model("qwen3:8b") is False
    assert _is_weak_local_model("openrouter/meta-llama/llama-3.3-70b-instruct:free") is False

