"""Tests for the hands-free listen command."""

from __future__ import annotations

from collections import deque
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner
from rich.console import Console

from openjarvis.cli import cli
from openjarvis.cli._voice_chat import VOICE_EXIT, record_voice
from openjarvis.cli.listen_cmd import extract_command, listen_loop


@pytest.mark.parametrize(
    ("transcript", "wake_word", "expected"),
    [
        ("Friday", "friday", ""),
        (" friday ", "friday", ""),
        ("Hey Friday", "friday", ""),
        ("hey, Friday!", "friday", ""),
        ("Friday, what time is it?", "friday", "what time is it?"),
        ("Hey Friday, open my notes", "friday", "open my notes"),
        ("FRIDAY tell me a joke", "friday", "tell me a joke"),
        ("Friday: summarize this", "friday", "summarize this"),
        ("Friday. Search the web", "friday", "Search the web"),
        ("Friday - check my tasks", "friday", "check my tasks"),
        ("computer, Friday help", "friday", None),
        ("I said Friday earlier", "friday", None),
        ("good morning Friday", "friday", None),
        ("", "friday", None),
        ("Fridayish, hello", "friday", None),
        ("Jarvis, status", "jarvis", "status"),
        ("Hey Jarvis!", "jarvis", ""),
        ("Friday do it", "", None),
    ],
)
def test_extract_command(transcript: str, wake_word: str, expected: str | None) -> None:
    assert extract_command(transcript, wake_word) == expected


def test_listen_help_exposes_options() -> None:
    result = CliRunner().invoke(cli, ["listen", "--help"])
    assert result.exit_code == 0
    assert "--wake-word" in result.output
    assert "--agent" in result.output
    assert "--tools" in result.output


def test_listen_banner_respects_quiet_flag() -> None:
    with patch("openjarvis.cli.listen_cmd.listen_loop"):
        normal = CliRunner().invoke(cli, ["listen"])
        quiet = CliRunner().invoke(cli, ["--quiet", "listen"])

    assert normal.exit_code == 0
    assert "OPENFRIDAY" in normal.output
    assert quiet.exit_code == 0
    assert "OPENFRIDAY" not in quiet.output


def _run_loop(utterances: list[object], ask: Mock, speak: Mock) -> None:
    remaining = deque(utterances)
    listen_loop(
        Console(quiet=True),
        Mock(),
        "friday",
        "orchestrator",
        ["task_tracker"],
        record_fn=lambda *_: remaining.popleft() if remaining else VOICE_EXIT,
        ask_fn=ask,
        speak_fn=speak,
    )


def test_ignores_transcript_without_wake_word_then_answers() -> None:
    ask, speak = Mock(return_value="The answer is 42."), Mock()
    _run_loop(
        ["What is 6 times 7?", "Friday, what is 6 times 7?", VOICE_EXIT], ask, speak
    )
    ask.assert_called_once_with(
        "what is 6 times 7?", agent="orchestrator", tools=["task_tracker"]
    )
    assert speak.call_args.args[0] == "The answer is 42."


def test_wake_loop_does_not_record_with_openrouter_stt_before_wake_phrase() -> None:
    backend = Mock(backend_id="openrouter")
    session = Mock()
    session.get_stt_backend.return_value = backend
    record = Mock()
    listen_loop(
        Console(quiet=True),
        session,
        "friday",
        "orchestrator",
        None,
        record_fn=record,
        ask_fn=Mock(),
        speak_fn=Mock(),
    )
    record.assert_not_called()


def test_wake_word_alone_prompts_and_accepts_follow_up_without_wake() -> None:
    ask, speak = Mock(return_value="Done."), Mock()
    _run_loop(["Hey Friday", "create a task to call Sam", VOICE_EXIT], ask, speak)
    assert [call.args[0] for call in speak.call_args_list] == ["Yes?", "Done."]
    ask.assert_called_once_with(
        "create a task to call Sam", agent="orchestrator", tools=["task_tracker"]
    )


@pytest.mark.parametrize(("answer", "approved"), [("yes", True), ("no", False)])
def test_folder_creation_speaks_full_path_and_requires_spoken_yes(
    answer: str, approved: bool
) -> None:
    ask, speak = Mock(return_value="Folder request complete."), Mock()
    utterances = deque(
        ["Friday, create a folder called Demo Notes and open it", answer, VOICE_EXIT]
    )

    def ask_with_voice_approval(command, *, approval_callback, **kwargs):
        assert command == "create a folder called Demo Notes and open it"
        assert (
            approval_callback(
                "Create folder C:\\Users\\pc\\working\\Demo Notes? yes/no"
            )
            is approved
        )
        return "Folder request complete."

    ask.side_effect = ask_with_voice_approval
    listen_loop(
        Console(quiet=True),
        Mock(),
        "friday",
        "orchestrator",
        ["open_app"],
        record_fn=lambda *_: utterances.popleft(),
        ask_fn=ask,
        speak_fn=speak,
    )

    assert speak.call_args_list[0].args[0] == (
        "Create folder C:\\Users\\pc\\working\\Demo Notes? yes/no"
    )
    assert speak.call_args_list[-1].args[0] == "Folder request complete."


@pytest.mark.parametrize("phrase", ["Friday stop listening", "Friday goodbye."])
def test_stop_phrases_exit_without_asking(phrase: str) -> None:
    ask, speak = Mock(), Mock()
    _run_loop([phrase], ask, speak)
    ask.assert_not_called()
    speak.assert_called_once()


def test_stop_phrase_in_wake_only_follow_up_exits() -> None:
    ask, speak = Mock(), Mock()
    _run_loop(["Friday", "stop listening"], ask, speak)
    ask.assert_not_called()
    assert speak.call_args_list[0].args[0] == "Yes?"


def test_voice_exit_stops_cleanly() -> None:
    ask, speak = Mock(), Mock()
    _run_loop([VOICE_EXIT], ask, speak)
    ask.assert_not_called()
    speak.assert_not_called()


def test_missing_stt_backend_prints_clear_error() -> None:
    from rich.console import Console

    output = []
    console = Console(file=_ListWriter(output), no_color=True)
    session = Mock()
    session.get_stt_backend.return_value = None
    assert record_voice(console, session) is VOICE_EXIT
    assert "No speech-to-text backend available" in "".join(output)


def test_missing_microphone_prints_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import openjarvis.speech.voice_io as voice_io

    output = []
    console = Console(file=_ListWriter(output), no_color=True)
    session = Mock()
    session.get_stt_backend.return_value = Mock()
    monkeypatch.setattr(
        voice_io, "record_until_silence", Mock(side_effect=OSError("mic unavailable"))
    )
    assert record_voice(console, session) is VOICE_EXIT
    assert "Mic error: mic unavailable" in "".join(output)


class _ListWriter:
    """Minimal text sink for checking Rich console output."""

    def __init__(self, output: list[str]) -> None:
        self.output = output

    def write(self, text: str) -> int:
        self.output.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def test_keyboard_interrupt_stops_cleanly() -> None:
    ask, speak = Mock(), Mock()
    listen_loop(
        Console(quiet=True),
        Mock(),
        "friday",
        "orchestrator",
        None,
        record_fn=Mock(side_effect=KeyboardInterrupt),
        ask_fn=ask,
        speak_fn=speak,
    )
    ask.assert_not_called()


def test_assistant_error_does_not_end_listening() -> None:
    ask = Mock(side_effect=[RuntimeError("offline"), "Back online."])
    speak = Mock()
    _run_loop(["Friday first", "Friday second", VOICE_EXIT], ask, speak)
    assert ask.call_count == 2
    speak.assert_called_once()
