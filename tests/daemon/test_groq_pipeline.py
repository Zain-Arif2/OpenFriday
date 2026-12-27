"""Offline tests for Groq use in the wake-word daemon pipeline."""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

from openjarvis.daemon import pipeline
from openjarvis.speech._stubs import TranscriptionResult


def test_wake_authorized_pcm_is_sent_to_groq_as_wav(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    transcribe = MagicMock(return_value=TranscriptionResult(text="Friday, hello"))
    monkeypatch.setattr(
        "openjarvis.speech.groq.GroqWhisperSTTBackend.transcribe",
        transcribe,
    )

    text = pipeline.transcribe_command_pcm(b"\x01\x00" * 160, language="en")

    assert text == "Friday, hello"
    audio = transcribe.call_args.args[0]
    assert audio.startswith(b"RIFF")
    assert transcribe.call_args.kwargs == {
        "format": "wav",
        "language": "en",
    }


def test_daemon_uses_local_whisper_after_groq_failure(monkeypatch, tmp_path):
    monkeypatch.delitem(pipeline._WHISPER_CACHE, "base", raising=False)
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(
        "openjarvis.speech.groq.GroqWhisperSTTBackend.transcribe",
        MagicMock(side_effect=RuntimeError("provider unavailable")),
    )

    class LocalWhisper:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            return [SimpleNamespace(text="local transcript")], None

    class FakeAudio:
        def astype(self, _dtype):
            return self

        def __truediv__(self, _scale):
            return self

    monkeypatch.setitem(
        sys.modules,
        "numpy",
        SimpleNamespace(
            int16="int16",
            float32="float32",
            frombuffer=lambda *_args, **_kwargs: FakeAudio(),
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        SimpleNamespace(WhisperModel=LocalWhisper),
    )
    notices = []

    text = pipeline.transcribe_command_pcm(
        b"\x01\x00" * 160,
        notice_fn=notices.append,
    )

    assert text == "local transcript"
    assert notices == ["Groq Whisper is unavailable; using local speech recognition."]


def test_daemon_chat_uses_server_groq_voice_route(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    response = MagicMock()
    response.json.return_value = {
        "reply": "Short answer.",
        "model": "meta-llama/verified-model",
        "fallback_notice": None,
    }
    poster = MagicMock(return_value=response)
    monkeypatch.setattr(pipeline.httpx, "post", poster)

    reply = pipeline.ask_chat_local("hello", system_prompt="Friday", history=[])

    assert reply == "Short answer."
    args, kwargs = poster.call_args
    assert args[0] == "http://127.0.0.1:8000/v1/speech/chat"
    assert kwargs["json"] == {
        "text": "hello",
        "system_prompt": "Friday",
        "history": [],
    }
