"""Tests for speech API endpoints."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

fastapi = pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from openjarvis.speech._stubs import TranscriptionResult  # noqa: E402


@pytest.fixture
def mock_speech_backend():
    backend = MagicMock()
    backend.backend_id = "mock"
    backend.health.return_value = True
    backend.transcribe.return_value = TranscriptionResult(
        text="Hello world",
        language="en",
        confidence=0.95,
        duration_seconds=1.5,
        segments=[],
    )
    return backend


@pytest.fixture
def app_with_speech(mock_speech_backend, monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    app = FastAPI()
    app.state.speech_backend = mock_speech_backend
    app.include_router(speech_router)
    return app


@pytest.fixture
def client(app_with_speech):
    return TestClient(app_with_speech)


def test_transcribe_endpoint(client, mock_speech_backend):
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("test.wav", b"fake audio data", "audio/wav")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["text"] == "Hello world"
    assert data["language"] == "en"
    assert data["confidence"] == 0.95
    assert data["duration_seconds"] == 1.5
    assert data["fallback_notice"]


def test_transcribe_prefers_groq_when_configured(
    client, mock_speech_backend, monkeypatch
):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    expected = TranscriptionResult(text="Groq transcript", language="en")

    with patch(
        "openjarvis.speech.groq.GroqWhisperSTTBackend.transcribe",
        return_value=expected,
    ):
        response = client.post(
            "/v1/speech/transcribe",
            files={"file": ("test.wav", b"audio", "audio/wav")},
        )

    assert response.status_code == 200
    assert response.json()["text"] == "Groq transcript"
    assert response.json()["fallback_notice"] is None
    mock_speech_backend.transcribe.assert_not_called()


def test_transcribe_falls_back_to_local_after_groq_failure(
    client, mock_speech_backend, monkeypatch
):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    with patch(
        "openjarvis.speech.groq.GroqWhisperSTTBackend.transcribe",
        side_effect=RuntimeError("provider unavailable"),
    ):
        response = client.post(
            "/v1/speech/transcribe",
            files={"file": ("test.wav", b"audio", "audio/wav")},
        )

    assert response.status_code == 200
    assert response.json()["text"] == "Hello world"
    assert response.json()["fallback_notice"] == (
        "Groq transcription is unavailable; using the local speech recognizer."
    )


def test_transcribe_endpoint_offloads_backend_work(client, mock_speech_backend):
    expected = TranscriptionResult(
        text="Offloaded",
        language="en",
        confidence=0.9,
        duration_seconds=1.0,
        segments=[],
    )

    with patch(
        "openjarvis.server.api_routes.asyncio.to_thread",
        new_callable=AsyncMock,
    ) as mock_to_thread:
        mock_to_thread.return_value = expected
        response = client.post(
            "/v1/speech/transcribe",
            files={"file": ("test.wav", b"fake audio data", "audio/wav")},
        )

    assert response.status_code == 200
    mock_to_thread.assert_awaited_once()
    args, kwargs = mock_to_thread.await_args
    assert args == (mock_speech_backend.transcribe, b"fake audio data")
    assert kwargs == {"format": "wav", "language": None}
    assert response.json()["text"] == "Offloaded"


def test_transcribe_endpoint_forwards_hotwords(client, mock_speech_backend):
    """The optional wake-word hint reaches the backend."""
    mock_speech_backend.supports_hotwords = True
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("u.wav", b"fake audio data", "audio/wav")},
        data={"hotwords": "  Jarvis "},
    )
    assert response.status_code == 200
    kwargs = mock_speech_backend.transcribe.call_args.kwargs
    assert kwargs["hotwords"] == "Jarvis"


def test_transcribe_endpoint_ignores_hotwords_for_legacy_backend(
    client, app_with_speech
):
    class LegacyBackend:
        def transcribe(self, audio, *, format, language):
            assert audio == b"recording"
            assert format == "wav"
            assert language == "en"
            return TranscriptionResult(text="Still works")

    app_with_speech.state.speech_backend = LegacyBackend()
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("test.wav", b"recording", "audio/wav")},
        data={"hotwords": "Jarvis", "language": "en"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "Still works"


def test_transcribe_endpoint_surfaces_backend_error(client, mock_speech_backend):
    mock_speech_backend.transcribe.side_effect = RuntimeError("missing cublas64_12.dll")

    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("test.wav", b"fake audio data", "audio/wav")},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Speech transcription failed. Please try again."
    assert "missing cublas64_12.dll" not in response.text


def test_groq_failure_fallback_hides_local_decoder_path_and_logs_metadata(
    client, mock_speech_backend, monkeypatch, caplog
):
    caplog.set_level("INFO", logger="openjarvis.server.api_routes")
    monkeypatch.setenv("GROQ_API_KEY", "mock-only-secret")
    mock_speech_backend.backend_id = "faster-whisper"
    temp_path = r"C:\Users\private\AppData\Local\Temp\recording.webm"
    mock_speech_backend.transcribe.side_effect = RuntimeError(
        f"[Errno 541478725] End of file: {temp_path}"
    )

    with patch(
        "openjarvis.speech.groq.GroqWhisperSTTBackend.transcribe",
        side_effect=RuntimeError("mock Groq request failure"),
    ):
        response = client.post(
            "/v1/speech/transcribe",
            files={"file": ("recording.webm", b"mock webm", "audio/webm")},
        )

    assert response.status_code == 500
    assert response.json()["detail"] == "Speech transcription failed. Please try again."
    assert temp_path not in response.text
    assert temp_path not in caplog.text
    assert "upload_bytes=9 format=webm" in caplog.text
    assert "backend=groq" in caplog.text
    assert "backend=faster-whisper fallback=True" in caplog.text
    assert "mock webm" not in caplog.text
    assert "mock-only-secret" not in caplog.text


def test_transcribe_rejects_empty_upload(client, mock_speech_backend):
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("recording.webm", b"", "audio/webm")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Recording too short, try again"
    mock_speech_backend.transcribe.assert_not_called()


def test_transcribe_no_file(client):
    response = client.post("/v1/speech/transcribe")
    assert response.status_code == 400 or response.status_code == 422


def test_health_endpoint(client):
    response = client.get("/v1/speech/health")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is True
    assert data["backend"] == "mock"


def test_health_endpoint_includes_unavailable_reason(client, mock_speech_backend):
    mock_speech_backend.health.return_value = False
    mock_speech_backend.last_error.return_value = (
        "Install with: uv sync --extra desktop"
    )

    response = client.get("/v1/speech/health")

    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False
    assert data["reason"] == "Install with: uv sync --extra desktop"


def test_friday_voice_chat_returns_discovered_groq_model(monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    with patch(
        "openjarvis.speech.groq.groq_chat_completion",
        return_value=("A concise answer.", "meta-llama/verified-model"),
    ) as chat:
        response = TestClient(app).post("/v1/speech/chat", json={"text": "Hi there"})

    assert response.status_code == 200
    assert response.json() == {
        "reply": "A concise answer.",
        "model": "groq/meta-llama/verified-model",
        "fallback_notice": None,
    }
    prompt = chat.call_args.kwargs["system_prompt"]
    assert "Never invent or guess current news" in prompt
    assert "successful tool data is present" in prompt


def test_friday_voice_chat_uses_local_engine_fallback(monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    generate = MagicMock(
        return_value={"content": "Local response.", "model": "ollama/test"}
    )
    app.state.engine = SimpleNamespace(generate=generate)
    app.state.model = "ollama/test"
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    with patch(
        "openjarvis.speech.groq.groq_chat_completion",
        side_effect=RuntimeError("Groq chat returned HTTP 429."),
    ):
        response = TestClient(app).post(
            "/v1/speech/chat",
            json={"text": "Hi there", "model": "groq/meta-llama/requested"},
        )

    assert response.status_code == 200
    assert response.json()["reply"] == "Local response."
    assert response.json()["model"] == "ollama/test"
    assert response.json()["fallback_notice"] == (
        "groq/meta-llama/requested failed (Groq chat returned HTTP 429.); "
        "answered with ollama/test."
    )
    assert generate.call_args.kwargs["model"] == "ollama/test"


def test_friday_voice_chat_passes_selected_groq_model(monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    with patch(
        "openjarvis.speech.groq.groq_chat_completion",
        return_value=("Selected model replied.", "meta-llama/selected"),
    ) as chat:
        response = TestClient(app).post(
            "/v1/speech/chat",
            json={"text": "Hi there", "model": "groq/meta-llama/selected"},
        )

    assert response.status_code == 200
    assert response.json()["model"] == "groq/meta-llama/selected"
    assert chat.call_args.kwargs["model"] == "groq/meta-llama/selected"


def test_friday_voice_chat_uses_saved_model_when_request_has_none(monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    with (
        patch(
            "openjarvis.core.model_preference.get_selected_model",
            return_value="groq/meta-llama/saved-model",
        ),
        patch(
            "openjarvis.speech.groq.groq_chat_completion",
            return_value=("Saved model replied.", "meta-llama/saved-model"),
        ) as chat,
    ):
        response = TestClient(app).post("/v1/speech/chat", json={"text": "Hi there"})

    assert response.status_code == 200
    assert response.json()["model"] == "groq/meta-llama/saved-model"
    assert chat.call_args.kwargs["model"] == "groq/meta-llama/saved-model"


def test_friday_voice_chat_uses_selected_non_groq_model():
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    generate = MagicMock(
        side_effect=lambda messages, **kwargs: {
            "content": "Selected response.",
            "model": kwargs["model"],
        }
    )
    app.state.engine = SimpleNamespace(generate=generate)
    app.state.model = "ollama/default"
    with patch("openjarvis.speech.groq.groq_chat_completion") as chat:
        response = TestClient(app).post(
            "/v1/speech/chat",
            json={"text": "Hi there", "model": "openrouter/provider/model"},
        )

    assert response.status_code == 200
    assert response.json()["model"] == "openrouter/provider/model"
    assert response.json()["fallback_notice"] is None
    chat.assert_not_called()
    assert response.json()["reply"] == "Selected response."
    assert "Never invent or guess current news" in generate.call_args.args[0][0].text


def test_health_no_backend(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openjarvis.server.api_routes import speech_router

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    app = FastAPI()
    app.state.speech_backend = None
    app.include_router(speech_router)
    client = TestClient(app)

    response = client.get("/v1/speech/health")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False


# ---------------------------------------------------------------------------
# Text-to-speech
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_tts_backend():
    from openjarvis.speech.tts import TTSResult

    backend = MagicMock()
    backend.backend_id = "mock_tts"
    backend.health.return_value = True
    backend.synthesize.return_value = TTSResult(
        audio=b"RIFFfake-wav-bytes",
        format="wav",
        duration_seconds=1.25,
        voice_id="mock-voice",
        sample_rate=22050,
    )
    return backend


def _tts_app(backend, *, config=None):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    # Pre-resolve so the route does not go through backend discovery.
    app.state.tts_backend = backend
    app.state.tts_resolved = True
    app.state.config = config
    return TestClient(app)


def _unresolved_tts_app():
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    app.state.config = SimpleNamespace(
        speech=SimpleNamespace(
            tts_backend="kokoro", voice_id="bm_george", voice_speed=1.0
        )
    )
    return app


def test_synthesize_returns_wav(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    response = client.post("/v1/speech/synthesize", json={"text": "Hallo Welt"})

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-sample-rate"] == "22050"
    assert response.headers["x-voice-id"] == "mock-voice"
    assert response.content == b"RIFFfake-wav-bytes"
    assert mock_tts_backend.synthesize.call_args.kwargs["output_format"] == "wav"


def test_synthesize_honours_request_overrides(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    client.post(
        "/v1/speech/synthesize",
        json={"text": "Hallo", "voice_id": "de_DE-thorsten-medium", "speed": 1.5},
    )

    kwargs = mock_tts_backend.synthesize.call_args.kwargs
    assert kwargs["voice_id"] == "de_DE-thorsten-medium"
    assert kwargs["speed"] == 1.5


def test_synthesize_rejects_empty_text(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    response = client.post("/v1/speech/synthesize", json={"text": "   "})

    assert response.status_code == 400
    mock_tts_backend.synthesize.assert_not_called()


def test_synthesize_rejects_oversized_text(mock_tts_backend):
    from openjarvis.server.api_routes import _MAX_TTS_CHARS

    client = _tts_app(mock_tts_backend)

    response = client.post(
        "/v1/speech/synthesize", json={"text": "a" * (_MAX_TTS_CHARS + 1)}
    )

    assert response.status_code == 413
    mock_tts_backend.synthesize.assert_not_called()


def test_synthesize_without_provider_returns_browser_fallback(monkeypatch):
    client = _tts_app(None)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)

    class UnavailableEdge:
        def __init__(self, *, voice):
            pass

        def health(self):
            return False

    with patch("openjarvis.speech.edge_tts_backend.EdgeTTSBackend", UnavailableEdge):
        response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.status_code == 503
    assert "female browser voice" in response.json()["detail"]


def test_synthesize_uses_browser_fallback_status_after_server_failures(
    mock_tts_backend, monkeypatch
):
    mock_tts_backend.synthesize.side_effect = RuntimeError("voice model missing")
    client = _tts_app(mock_tts_backend)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)

    class UnavailableEdge:
        def __init__(self, *, voice):
            pass

        def health(self):
            return False

    with patch("openjarvis.speech.edge_tts_backend.EdgeTTSBackend", UnavailableEdge):
        response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.status_code == 503
    assert "voice model missing" not in response.text


def test_synthesize_falls_back_after_openrouter_402(mock_tts_backend, monkeypatch):
    from openjarvis.speech.tts import TTSResult

    mock_tts_backend.backend_id = "openrouter_tts"
    mock_tts_backend.synthesize.side_effect = RuntimeError(
        "OpenRouter has no available credits (402)"
    )
    client = _tts_app(mock_tts_backend)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "configured-female-voice")

    class FakeElevenLabs:
        backend_id = "elevenlabs"

        def __init__(self, **kwargs):
            assert kwargs["voice_id"] == "configured-female-voice"

        def synthesize(self, text, **kwargs):
            return TTSResult(
                audio=b"elevenlabs-audio",
                format="mp3",
                voice_id=kwargs["voice_id"],
            )

    with patch(
        "openjarvis.speech.elevenlabs_tts.ElevenLabsTTSBackend",
        FakeElevenLabs,
    ):
        response = client.post("/v1/speech/synthesize", json={"text": "Hello"})

    assert response.status_code == 200
    assert response.content == b"elevenlabs-audio"
    assert response.headers["x-fallback-notice"] == (
        "OpenRouter TTS failed; using ElevenLabs."
    )


def test_synthesize_offloads_backend_work(mock_tts_backend):
    from openjarvis.speech.tts import TTSResult

    client = _tts_app(mock_tts_backend)
    expected = TTSResult(audio=b"RIFFoffloaded", format="wav", sample_rate=22050)

    with patch(
        "openjarvis.server.api_routes.asyncio.to_thread",
        new_callable=AsyncMock,
        return_value=expected,
    ) as to_thread:
        response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.content == b"RIFFoffloaded"
    to_thread.assert_awaited_once()


def test_synthesize_uses_actual_backend_audio_format(mock_tts_backend):
    from openjarvis.speech.tts import TTSResult

    mock_tts_backend.synthesize.return_value = TTSResult(
        audio=b"mp3-data", format="mp3", sample_rate=24000
    )
    response = _tts_app(mock_tts_backend).post(
        "/v1/speech/synthesize", json={"text": "Hello"}
    )
    assert response.content == b"mp3-data"
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["x-audio-format"] == "mp3"


def test_openrouter_pcm_is_wrapped_as_wav_for_browser_playback(mock_tts_backend):
    from openjarvis.speech.tts import TTSResult

    mock_tts_backend.backend_id = "openrouter_tts"
    mock_tts_backend.synthesize.return_value = TTSResult(
        audio=b"\x00\x00\x01\x00", format="pcm", sample_rate=24000
    )
    response = _tts_app(mock_tts_backend).post(
        "/v1/speech/synthesize", json={"text": "Hello"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-audio-format"] == "wav"
    assert response.headers["x-sample-rate"] == "24000"
    assert response.content.startswith(b"RIFF")
    assert mock_tts_backend.synthesize.call_args.kwargs["output_format"] == "pcm"


def test_tts_health_reports_backend(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    data = client.get("/v1/speech/tts/health").json()

    assert data["available"] is True
    assert data["backend"] == "mock_tts"


def test_tts_health_without_backend():
    client = _tts_app(None)

    data = client.get("/v1/speech/tts/health").json()

    assert data["available"] is False
    assert "reason" in data


def test_tts_health_retries_after_unavailable(mock_tts_backend):
    app = _unresolved_tts_app()
    client = TestClient(app)

    with patch(
        "openjarvis.speech._tts_discovery.get_tts_backend",
        side_effect=[None, mock_tts_backend],
    ) as discover:
        assert client.get("/v1/speech/tts/health").json()["available"] is False
        assert client.get("/v1/speech/tts/health").json()["available"] is True
        assert client.get("/v1/speech/tts/health").json()["available"] is True

    assert discover.call_count == 2


@pytest.mark.asyncio
async def test_concurrent_tts_health_requests_share_resolution(mock_tts_backend):
    app = _unresolved_tts_app()

    def discover(_preferred):
        time.sleep(0.05)
        return mock_tts_backend

    with patch(
        "openjarvis.speech._tts_discovery.get_tts_backend", side_effect=discover
    ) as mock_discover:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            responses = await asyncio.gather(
                *(client.get("/v1/speech/tts/health") for _ in range(3))
            )

    assert all(response.json()["available"] is True for response in responses)
    mock_discover.assert_called_once_with("kokoro")


@pytest.mark.asyncio
async def test_concurrent_unavailable_probes_share_attempt_then_retry(mock_tts_backend):
    app = _unresolved_tts_app()
    attempts = 0

    def discover(_preferred):
        nonlocal attempts
        attempts += 1
        time.sleep(0.05)
        return None if attempts == 1 else mock_tts_backend

    with patch(
        "openjarvis.speech._tts_discovery.get_tts_backend", side_effect=discover
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            responses = await asyncio.gather(
                *(client.get("/v1/speech/tts/health") for _ in range(3))
            )
            assert all(response.json()["available"] is False for response in responses)
            assert attempts == 1
            assert (await client.get("/v1/speech/tts/health")).json()["available"]

    assert attempts == 2


def test_invalid_synthesis_does_not_load_tts_backend():
    client = TestClient(_unresolved_tts_app())

    with patch("openjarvis.speech._tts_discovery.get_tts_backend") as discover:
        response = client.post("/v1/speech/synthesize", json={"text": "  "})

    assert response.status_code == 400
    discover.assert_not_called()


def test_voice_id_not_reused_across_backends(monkeypatch, mock_tts_backend):
    """A configured voice belongs to its backend; a fallback uses its own."""
    from types import SimpleNamespace

    from openjarvis.speech.tts import TTSResult

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    config = SimpleNamespace(
        speech=SimpleNamespace(
            tts_backend="kokoro", voice_id="bm_george", voice_speed=1.0
        )
    )
    client = _tts_app(mock_tts_backend, config=config)

    class FakeEdgeTTS:
        backend_id = "edge_tts"

        def __init__(self, *, voice):
            self.voice = voice

        def health(self):
            return True

        def synthesize(self, text, **kwargs):
            return TTSResult(
                audio=b"edge-audio",
                format="mp3",
                voice_id=kwargs["voice_id"],
            )

    with patch("openjarvis.speech.edge_tts_backend.EdgeTTSBackend", FakeEdgeTTS):
        response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.status_code == 200
    assert response.headers["x-voice-id"] == "en-US-AriaNeural"
    assert response.headers["x-voice-id"] != "bm_george"


def test_friday_tts_requires_the_environment_voice_id(monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router
    from openjarvis.speech.tts import TTSResult

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "configured-female-voice")
    calls = {}

    class FakeElevenLabs:
        def __init__(self, **kwargs):
            calls["constructor"] = kwargs

        def synthesize(self, text, **kwargs):
            calls["synthesis"] = (text, kwargs)
            return TTSResult(
                audio=b"female-audio",
                format="mp3",
                voice_id=kwargs["voice_id"],
            )

    app = FastAPI()
    app.include_router(speech_router)
    with patch(
        "openjarvis.speech.elevenlabs_tts.ElevenLabsTTSBackend",
        FakeElevenLabs,
    ):
        response = TestClient(app).post(
            "/v1/speech/friday-synthesize",
            json={"text": "Hello"},
        )

    assert response.status_code == 200
    assert response.content == b"female-audio"
    assert calls["constructor"]["voice_id"] == "configured-female-voice"
    assert calls["synthesis"][1]["voice_id"] == "configured-female-voice"


def test_friday_tts_falls_back_to_female_edge_voice(monkeypatch):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router
    from openjarvis.speech.tts import TTSResult

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "configured-female-voice")
    calls = {}

    class FailingElevenLabs:
        backend_id = "elevenlabs"

        def __init__(self, **kwargs):
            pass

        def synthesize(self, text, **kwargs):
            raise RuntimeError("ElevenLabs request failed (HTTP 429): quota exceeded")

    class FakeEdgeTTS:
        backend_id = "edge_tts"

        def __init__(self, *, voice):
            calls["voice"] = voice

        def health(self):
            return True

        def synthesize(self, text, **kwargs):
            return TTSResult(
                audio=b"edge-audio",
                format="mp3",
                voice_id=kwargs["voice_id"],
            )

    app = FastAPI()
    app.include_router(speech_router)
    with (
        patch(
            "openjarvis.speech.elevenlabs_tts.ElevenLabsTTSBackend",
            FailingElevenLabs,
        ),
        patch("openjarvis.speech.edge_tts_backend.EdgeTTSBackend", FakeEdgeTTS),
    ):
        response = TestClient(app).post(
            "/v1/speech/friday-synthesize",
            json={"text": "Hello"},
        )

    assert response.status_code == 200
    assert response.content == b"edge-audio"
    assert calls["voice"] == "en-US-AriaNeural"
    assert response.headers["x-fallback-notice"] == (
        "ElevenLabs failed; using female Edge TTS."
    )
