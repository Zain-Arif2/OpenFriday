"""Tests for the voice diagnostic command."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.cli.serve import _port_conflict_message, _port_is_in_use
from openjarvis.speech.tts import TTSResult


def test_voice_test_failure_is_one_line_without_debug_traceback():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="qwen/test")
    tts.model_catalog.return_value = {"qwen/test": {"formats": ["wav"]}}
    tts.synthesize.side_effect = RuntimeError("provider says no")
    with (
        patch("openjarvis.cli.voice_cmd.print_cli_banner"),
        patch("openjarvis.core.config.load_config", return_value=config),
        patch("openjarvis.speech._discovery.get_speech_backend", return_value=None),
        patch("openjarvis.speech._tts_discovery.get_tts_backend", return_value=tts),
        patch(
            "openjarvis.speech._tts_discovery.voice_preferences",
            return_value=("openrouter_tts", "", 1.0),
        ),
    ):
        result = CliRunner().invoke(cli, ["--quiet", "voice", "test"])
    assert result.exit_code == 1
    assert "Voice test failed: provider says no" in result.output
    assert "Traceback" not in result.output


def test_voice_test_debug_includes_traceback():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="qwen/test")
    tts.model_catalog.return_value = {"qwen/test": {"formats": ["wav"]}}
    tts.synthesize.side_effect = RuntimeError("provider says no")
    with (
        patch("openjarvis.cli.voice_cmd.print_cli_banner"),
        patch("openjarvis.core.config.load_config", return_value=config),
        patch("openjarvis.speech._discovery.get_speech_backend", return_value=None),
        patch("openjarvis.speech._tts_discovery.get_tts_backend", return_value=tts),
        patch(
            "openjarvis.speech._tts_discovery.voice_preferences",
            return_value=("openrouter_tts", "", 1.0),
        ),
    ):
        result = CliRunner().invoke(cli, ["--quiet", "voice", "test", "--debug"])
    assert result.exit_code == 1
    assert "Traceback" in result.output


def test_voice_test_requests_mp3_for_openrouter_and_requires_audio():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="qwen/test")
    tts.model_catalog.return_value = {"qwen/test": {"formats": ["mp3", "wav"]}}
    tts.synthesize.return_value = TTSResult(
        audio=b"ID3\x04\x00\x00", format="mp3", metadata={"model": "qwen/test"}
    )
    with (
        patch("openjarvis.cli.voice_cmd.print_cli_banner"),
        patch("openjarvis.core.config.load_config", return_value=config),
        patch("openjarvis.speech._discovery.get_speech_backend", return_value=None),
        patch("openjarvis.speech._tts_discovery.get_tts_backend", return_value=tts),
        patch(
            "openjarvis.speech._tts_discovery.voice_preferences",
            return_value=("openrouter_tts", "", 1.0),
        ),
        patch("openjarvis.cli.voice_cmd._playable_wav", return_value=(b"wav", 24000)),
        patch("openjarvis.speech.voice_io.play_wav"),
    ):
        result = CliRunner().invoke(cli, ["--quiet", "voice", "test"])
    assert result.exit_code == 0
    assert "TTS requested format: mp3" in result.output
    assert "format=mp3" in result.output
    assert tts.synthesize.call_args.kwargs["output_format"] == "mp3"


def test_voice_test_rejects_empty_audio_result():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="qwen/test")
    tts.model_catalog.return_value = {"qwen/test": {"formats": ["mp3"]}}
    tts.synthesize.return_value = TTSResult(audio=b"", format="mp3")
    with (
        patch("openjarvis.cli.voice_cmd.print_cli_banner"),
        patch("openjarvis.core.config.load_config", return_value=config),
        patch("openjarvis.speech._discovery.get_speech_backend", return_value=None),
        patch("openjarvis.speech._tts_discovery.get_tts_backend", return_value=tts),
        patch(
            "openjarvis.speech._tts_discovery.voice_preferences",
            return_value=("openrouter_tts", "", 1.0),
        ),
    ):
        result = CliRunner().invoke(cli, ["--quiet", "voice", "test"])
    assert result.exit_code == 1
    assert "empty or invalid audio bytes" in result.output


def test_port_conflict_message_includes_powershell_process_command():
    message = _port_conflict_message(8000)
    assert "Port 8000 is already in use (another OpenFriday server?)" in message
    assert "Get-NetTCPConnection -LocalPort 8000" in message


def test_port_probe_detects_an_occupied_local_port():
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        assert _port_is_in_use("127.0.0.1", listener.getsockname()[1])
