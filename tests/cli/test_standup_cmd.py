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

    with patch("openjarvis.sdk.Jarvis", return_value=jarvis):
        result = CliRunner().invoke(cli, ["standup", "--no-speak"])

    assert result.exit_code == 0, result.output
    assert "OPENFRIDAY" in result.output
    assert "Three priorities" in result.output
    assistant.ask.assert_called_once_with(
        "standup", agent="dev_standup", tools=["task_tracker", "github_repos"]
    )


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


def test_standup_speaks_by_default() -> None:
    assistant = Mock()
    assistant.ask.return_value = "A short standup."
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with (
        patch("openjarvis.sdk.Jarvis", return_value=jarvis),
        patch("openjarvis.cli._voice_chat.speak") as speak,
    ):
        result = CliRunner().invoke(cli, ["standup"])

    assert result.exit_code == 0, result.output
    speak.assert_called_once()
    assert speak.call_args.args[0] == "A short standup."


def test_standup_quiet_suppresses_banner() -> None:
    assistant = Mock()
    assistant.ask.return_value = "A short standup."
    jarvis = Mock()
    jarvis.__enter__ = Mock(return_value=assistant)
    jarvis.__exit__ = Mock(return_value=False)

    with patch("openjarvis.sdk.Jarvis", return_value=jarvis):
        result = CliRunner().invoke(cli, ["--quiet", "standup", "--no-speak"])

    assert result.exit_code == 0, result.output
    assert "OPENFRIDAY" not in result.output


def test_standup_help_shows_no_speak_flag() -> None:
    result = CliRunner().invoke(cli, ["standup", "--help"])
    assert result.exit_code == 0
    assert "--no-speak" in result.output
