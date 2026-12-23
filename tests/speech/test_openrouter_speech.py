"""Mock-only coverage for OpenRouter speech backends."""

import base64
from unittest.mock import patch

import httpx
import pytest

from openjarvis.speech.openrouter_stt import OpenRouterSTTBackend
from openjarvis.speech.openrouter_tts import OpenRouterTTSBackend


def _response(
    status: int, body: object = None, content: bytes = b"audio"
) -> httpx.Response:
    if body is not None:
        return httpx.Response(
            status, json=body, request=httpx.Request("POST", "https://example.test")
        )
    return httpx.Response(
        status, content=content, request=httpx.Request("POST", "https://example.test")
    )


def test_tts_payload_omits_kokoro_voice_and_uses_model_default():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry", return_value=_response(200)
    ) as post:
        result = backend.synthesize("hello", voice_id="bm_george", output_format="wav")
    payload = post.call_args.kwargs["json"]
    assert payload == {"model": "qwen/test", "input": "hello", "response_format": "wav"}
    assert result.audio == b"audio"
    assert result.metadata["model"] == "qwen/test"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, {"error": {"message": "bad key"}}, "rejected the key"),
        (402, {"error": {"message": "no credits"}}, "no available credits"),
        (404, {"error": {"message": "missing model"}}, "not found"),
        (400, {"error": {"message": "voice invalid"}}, "voice invalid"),
    ],
)
def test_tts_provider_errors_are_readable_and_redacted(status, body, expected):
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry",
        return_value=_response(status, body),
    ):
        with pytest.raises(RuntimeError, match=expected):
            backend.synthesize("hello")


def test_provider_error_does_not_show_authorization_or_key():
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    body = {"error": {"message": "Authorization: Bearer mock-secret denied"}}
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry",
        return_value=_response(400, body),
    ):
        with pytest.raises(RuntimeError) as error:
            backend.synthesize("hello")
    assert "mock-secret" not in str(error.value)


def test_stt_sends_base64_audio_and_language():
    backend = OpenRouterSTTBackend(api_key="mock-secret", model="openai/whisper-1")
    audio = b"wav bytes"
    with patch(
        "openjarvis.speech.openrouter_stt.post_with_retry",
        return_value=_response(200, {"text": "Friday"}),
    ) as post:
        result = backend.transcribe(audio, format="wav", language="en")
    payload = post.call_args.kwargs["json"]
    assert payload["input_audio"] == {
        "data": base64.b64encode(audio).decode(),
        "format": "wav",
    }
    assert payload["language"] == "en"
    assert result.text == "Friday"


def test_stt_unsupported_format_is_clear_without_converter():
    backend = OpenRouterSTTBackend(api_key="mock-secret")
    with patch.dict("sys.modules", {"av": None}):
        with pytest.raises(ValueError, match="Unsupported audio format 'webm'"):
            backend.transcribe(b"not audio", format="webm")


def test_stt_converts_browser_audio_before_building_provider_payload():
    backend = OpenRouterSTTBackend(api_key="mock-secret")
    converted = b"pcm wav"
    with (
        patch(
            "openjarvis.speech.openrouter_stt._to_wav", return_value=(converted, "wav")
        ),
        patch(
            "openjarvis.speech.openrouter_stt.post_with_retry",
            return_value=_response(200, {"text": "converted"}),
        ) as post,
    ):
        result = backend.transcribe(b"webm bytes", format="webm")
    assert result.text == "converted"
    assert post.call_args.kwargs["json"]["input_audio"] == {
        "data": base64.b64encode(converted).decode(),
        "format": "wav",
    }


def test_tts_retries_rate_limit_once():
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    responses = [_response(429, {"error": {"message": "slow down"}}), _response(200)]
    with patch(
        "openjarvis.speech._openrouter_speech.httpx.post", side_effect=responses
    ) as post:
        with patch("openjarvis.speech._openrouter_speech.time.sleep"):
            backend.synthesize("hello")
    assert post.call_count == 2
