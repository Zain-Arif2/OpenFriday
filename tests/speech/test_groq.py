"""Offline tests for Groq speech and chat adapters."""

import httpx
import pytest

from openjarvis.speech.groq import (
    GROQ_STT_MODEL,
    GroqWhisperSTTBackend,
    groq_chat_completion,
    limit_reply_sentences,
    list_groq_chat_models,
)


def _response(url: str, status: int, payload: dict) -> httpx.Response:
    return httpx.Response(
        status,
        json=payload,
        request=httpx.Request("GET", url),
    )


def test_list_models_filters_inactive_and_non_chat_models(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(
        "openjarvis.speech.groq.httpx.get",
        lambda *args, **kwargs: _response(
            args[0],
            200,
            {
                "data": [
                    {"id": "whisper-large-v3-turbo", "active": True},
                    {"id": "meta-llama/test-chat", "active": True},
                    {"id": "meta-llama/retired", "active": False},
                    {"id": "openai/gpt-oss", "active": True},
                ]
            },
        ),
    )

    assert list_groq_chat_models() == [
        "meta-llama/test-chat",
        "openai/gpt-oss",
    ]


def test_chat_uses_model_discovered_from_groq_api(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    requests = []

    def fake_get(url, **kwargs):
        requests.append(("GET", url))
        return _response(
            url,
            200,
            {"data": [{"id": "meta-llama/current-chat", "active": True}]},
        )

    def fake_post(url, **kwargs):
        requests.append(("POST", url, kwargs["json"]["model"]))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Hello there."}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("openjarvis.speech.groq.httpx.get", fake_get)
    monkeypatch.setattr("openjarvis.speech.groq.httpx.post", fake_post)

    assert groq_chat_completion("Hi") == ("Hello there.", "meta-llama/current-chat")
    assert requests == [
        ("GET", "https://api.groq.com/openai/v1/models"),
        (
            "POST",
            "https://api.groq.com/openai/v1/chat/completions",
            "meta-llama/current-chat",
        ),
    ]


def test_chat_uses_explicit_model_without_listing_models(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    requests = []

    def fake_post(url, **kwargs):
        requests.append(kwargs["json"]["model"])
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Selected model."}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(
        "openjarvis.speech.groq.httpx.get",
        lambda *args, **kwargs: pytest.fail("explicit model should not list models"),
    )
    monkeypatch.setattr("openjarvis.speech.groq.httpx.post", fake_post)

    assert groq_chat_completion("Hi", model="groq/meta-llama/selected") == (
        "Selected model.",
        "meta-llama/selected",
    )
    assert requests == ["meta-llama/selected"]


def test_chat_rejects_missing_key_without_network(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(
        "openjarvis.speech.groq.httpx.get",
        lambda *args, **kwargs: pytest.fail("unexpected network call"),
    )

    with pytest.raises(RuntimeError, match="GROQ_API_KEY is not set"):
        groq_chat_completion("Hi")


def test_transcribe_uses_whisper_turbo_and_returns_text(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    requests = []

    def fake_post(url, **kwargs):
        requests.append(kwargs)
        return httpx.Response(
            200,
            json={"text": "Transcribed words"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("openjarvis.speech.groq.httpx.post", fake_post)

    backend = GroqWhisperSTTBackend()
    result = backend.transcribe(b"audio", format="wav", language="en")

    assert result.text == "Transcribed words"
    assert requests[0]["data"] == {
        "model": GROQ_STT_MODEL,
        "response_format": "json",
        "language": "en",
    }
    assert requests[0]["files"]["file"] == (
        "audio.wav",
        b"audio",
        "audio/wav",
    )


def test_transcribe_reports_rate_limit_without_leaking_credentials(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")

    def fake_post(url, **kwargs):
        return httpx.Response(
            429,
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("openjarvis.speech.groq.httpx.post", fake_post)
    backend = GroqWhisperSTTBackend()

    with pytest.raises(RuntimeError, match="rate limited") as exc:
        backend.transcribe(b"audio")
    assert "private-test-key" not in str(exc.value)
    assert backend.last_error == "Groq transcription is rate limited."


def test_spoken_chat_reply_is_limited_to_two_sentences():
    assert limit_reply_sentences("First. Second! Third?") == "First. Second!"
