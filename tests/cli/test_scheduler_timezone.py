"""Tests for scheduler cron timezone registration."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from click.testing import CliRunner

from openjarvis.cli import cli


def test_scheduler_create_passes_timezone_metadata() -> None:
    store = Mock()
    scheduled = SimpleNamespace(
        id="task-1",
        schedule_type="cron",
        schedule_value="0 9 * * 1-5",
        next_run="2027-01-04T04:00:00+00:00",
        agent="dev_standup",
        tools="task_tracker,github_repos",
    )
    scheduler = Mock()
    scheduler.create_task.return_value = scheduled

    with (
        patch("openjarvis.cli.scheduler_cmd._get_store", return_value=store),
        patch("openjarvis.cli.scheduler_cmd._get_scheduler", return_value=scheduler),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "scheduler",
                "create",
                "Generate my developer standup",
                "--type",
                "cron",
                "--value",
                "0 9 * * 1-5",
                "--agent",
                "dev_standup",
                "--tools",
                "task_tracker,github_repos",
                "--timezone",
                "Asia/Karachi",
            ],
        )

    assert result.exit_code == 0, result.output
    scheduler.create_task.assert_called_once_with(
        prompt="Generate my developer standup",
        schedule_type="cron",
        schedule_value="0 9 * * 1-5",
        agent="dev_standup",
        tools="task_tracker,github_repos",
        metadata={"timezone": "Asia/Karachi"},
    )
    store.close.assert_called_once()


def test_scheduler_create_without_timezone_preserves_default_api() -> None:
    store = Mock()
    scheduler = Mock()
    scheduler.create_task.return_value = SimpleNamespace(
        id="task-2",
        schedule_type="once",
        schedule_value="2027-01-04T09:00:00Z",
        next_run="2027-01-04T09:00:00Z",
        agent="simple",
        tools="",
    )

    with (
        patch("openjarvis.cli.scheduler_cmd._get_store", return_value=store),
        patch("openjarvis.cli.scheduler_cmd._get_scheduler", return_value=scheduler),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "scheduler",
                "create",
                "one time job",
                "--type",
                "once",
                "--value",
                "2027-01-04T09:00:00Z",
            ],
        )

    assert result.exit_code == 0, result.output
    assert "metadata" not in scheduler.create_task.call_args.kwargs
