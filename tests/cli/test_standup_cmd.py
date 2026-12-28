"""Tests for the standup shortcut command."""

from unittest.mock import Mock, patch

from click.testing import CliRunner

from openjarvis.cli import cli


def test_standup_no_speak_prints_agent_briefing() -> None:
    assistant = Mock()
    assistant.ask.return_value = (
        "Three priorities. One repo needs attention. You can do this."
    )
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with (
        patch("openjarvis.sdk.Jarvis", return_value=jarvis),
        patch("openjarvis.core.model_preference.get_selected_model", return_value=""),
    ):
        result = CliRunner().invoke(cli, ["standup", "--no-speak"])

    assert result.exit_code == 0, result.output
    assert "OPENFRIDAY" in result.output
    assert "Three priorities" in result.output
    assistant.ask.assert_called_once_with(
        "standup", agent="dev_standup", tools=["task_tracker", "github_repos"]
    )


def test_standup_prints_deterministic_data_when_model_initialization_fails() -> None:
    with (
        patch(
            "openjarvis.sdk.Jarvis",
            side_effect=RuntimeError("Ollama returned 404: model was not found"),
        ),
        patch("openjarvis.core.model_preference.get_selected_model", return_value=""),
        patch(
            "openjarvis.agents.dev_standup.deterministic_standup_from_tools",
            return_value=(
                "Tasks: aabbccdd Review README\n"
                "Repositories: ActualRepo\n"
                "IT News: unavailable."
            ),
        ),
    ):
        result = CliRunner().invoke(cli, ["standup", "--no-speak"])

    assert result.exit_code == 0, result.output
    assert "Model unavailable" in result.output
    assert "aabbccdd Review README" in result.output
    assert "Repositories: ActualRepo" in result.output
    assert "IT News: unavailable." in result.output
    assert "Ollama returned 404" not in result.output
    assert "Could not generate the standup" not in result.output


def test_standup_passes_engine_and_model_overrides() -> None:
    assistant = Mock()
    assistant.ask.return_value = "Cloud standup."
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with patch("openjarvis.sdk.Jarvis", return_value=jarvis) as jarvis_class:
        result = CliRunner().invoke(
            cli,
            [
                "standup",
                "--no-speak",
                "--engine",
                "cloud",
                "--model",
                "openrouter/google/gemma-4-26b-a4b-it:free",
            ],
        )

    assert result.exit_code == 0, result.output
    jarvis_class.assert_called_once_with(
        engine_key="cloud", model="openrouter/google/gemma-4-26b-a4b-it:free"
    )
    assistant.ask.assert_called_once_with(
        "standup", agent="dev_standup", tools=["task_tracker", "github_repos"]
    )


def test_standup_uses_saved_model_unless_cli_overrides_it() -> None:
    assistant = Mock()
    assistant.ask.return_value = "Saved-model standup."
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with (
        patch("openjarvis.sdk.Jarvis", return_value=jarvis) as jarvis_class,
        patch(
            "openjarvis.core.model_preference.get_selected_model",
            return_value="groq/meta-llama/saved-model",
        ),
    ):
        saved = CliRunner().invoke(cli, ["standup", "--no-speak"])
        assert saved.exit_code == 0, saved.output
        jarvis_class.assert_called_once_with(model="groq/meta-llama/saved-model")

        jarvis_class.reset_mock()
        overridden = CliRunner().invoke(
            cli,
            ["standup", "--no-speak", "--model", "qwen3.5:4b"],
        )

    assert overridden.exit_code == 0, overridden.output
    jarvis_class.assert_called_once_with(model="qwen3.5:4b")


def test_standup_speaks_by_default() -> None:
    assistant = Mock()
    assistant.ask.return_value = "A short standup."
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with (
        patch("openjarvis.sdk.Jarvis", return_value=jarvis),
        patch("openjarvis.cli._voice_chat.speak") as speak,
        patch("openjarvis.core.model_preference.get_selected_model", return_value=""),
    ):
        result = CliRunner().invoke(cli, ["standup"])

    assert result.exit_code == 0, result.output
    speak.assert_called_once()
    assert speak.call_args.args[0] == "Here is your standup, sir. A short standup."


def test_standup_quiet_suppresses_banner() -> None:
    assistant = Mock()
    assistant.ask.return_value = "A short standup."
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with (
        patch("openjarvis.sdk.Jarvis", return_value=jarvis),
        patch("openjarvis.core.model_preference.get_selected_model", return_value=""),
    ):
        result = CliRunner().invoke(cli, ["--quiet", "standup", "--no-speak"])

    assert result.exit_code == 0, result.output
    assert "OPENFRIDAY" not in result.output


def test_standup_help_shows_no_speak_flag() -> None:
    result = CliRunner().invoke(cli, ["standup", "--help"])
    assert result.exit_code == 0
    assert "--no-speak" in result.output


def test_standup_schedule_is_idempotent_and_unschedule_cleans_up(tmp_path) -> None:
    from openjarvis.scheduler.store import SchedulerStore

    db_path = tmp_path / "scheduler.db"

    def make_store() -> SchedulerStore:
        return SchedulerStore(str(db_path))

    with patch("openjarvis.cli.scheduler_cmd._get_store", side_effect=make_store):
        first = CliRunner().invoke(cli, ["standup", "schedule"])
        assert first.exit_code == 0, first.output
        assert "Scheduled dev_standup task" in first.output
        assert "0 9 * * 1-5" in first.output
        assert "friday serve" in first.output

        second = CliRunner().invoke(cli, ["standup", "schedule"])
        assert second.exit_code == 0, second.output
        assert "Replaced dev_standup task" in second.output

        listed = CliRunner().invoke(cli, ["scheduler", "list", "--status", "active"])
        assert listed.exit_code == 0, listed.output
        assert "dev_standup" in listed.output
        assert listed.output.count("dev_standup") == 1

        unsched = CliRunner().invoke(cli, ["standup", "unschedule"])
        assert unsched.exit_code == 0, unsched.output
        assert "Cancelled dev_standup task" in unsched.output

        again = CliRunner().invoke(cli, ["standup", "unschedule"])
        assert again.exit_code == 0, again.output
        assert "No active dev_standup schedule found." in again.output
