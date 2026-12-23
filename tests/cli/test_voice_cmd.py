"""Tests for the voice diagnostic command."""

import io
import wave
from types import SimpleNamespace
from unittest.mock import Mock, patch

from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.cli.serve import _port_conflict_message, _port_is_in_use
from openjarvis.speech.tts import TTSResult


def test_playable_wav_wraps_gemini_pcm_for_playback():
    from openjarvis.cli.voice_cmd import _playable_wav

    audio, sample_rate = _playable_wav(b"\x00\x00\x01\x00", "pcm", 24000)

    assert sample_rate == 24000
    assert audio is not None and audio.startswith(b"RIFF")
    with wave.open(io.BytesIO(audio), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getframerate() == 24000


def test_voice_test_failure_is_one_line_without_debug_traceback():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="google/gemini-3.8-flash-lite-tts")
    tts.model_catalog.return_value = {
        "google/gemini-3.8-flash-lite-tts": {"formats": ["pcm", "wav"]}
    }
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
    tts = Mock(backend_id="openrouter_tts", model="google/gemini-3.8-flash-lite-tts")
    tts.model_catalog.return_value = {
        "google/gemini-3.8-flash-lite-tts": {"formats": ["pcm", "wav"]}
    }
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


def test_voice_test_requests_pcm_for_openrouter_and_requires_audio():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="google/gemini-3.8-flash-lite-tts")
    tts.model_catalog.return_value = {
        "google/gemini-3.8-flash-lite-tts": {"formats": ["pcm", "wav"]}
    }
    tts.synthesize.return_value = TTSResult(
        audio=b"\x00\x00\x01\x00", format="pcm", metadata={"model": tts.model}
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
    assert "TTS requested format: pcm" in result.output
    assert "format=pcm" in result.output
    assert tts.synthesize.call_args.kwargs["output_format"] == "pcm"


def test_voice_test_rejects_empty_audio_result():
    config = SimpleNamespace(speech=SimpleNamespace(language=""))
    tts = Mock(backend_id="openrouter_tts", model="google/gemini-3.8-flash-lite-tts")
    tts.model_catalog.return_value = {
        "google/gemini-3.8-flash-lite-tts": {"formats": ["pcm"]}
    }
    tts.synthesize.return_value = TTSResult(audio=b"", format="pcm")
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
