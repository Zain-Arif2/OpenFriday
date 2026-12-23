"""Mock-only coverage for OpenRouter speech backends."""

import base64
import json
from unittest.mock import patch

import httpx
import pytest

from openjarvis.speech._openrouter_speech import safe_error
from openjarvis.speech.openrouter_stt import OpenRouterSTTBackend
from openjarvis.speech.openrouter_tts import OpenRouterTTSBackend


@pytest.fixture(autouse=True)
def mock_public_model_catalog():
    with patch(
        "openjarvis.speech.openrouter_tts._fetch_model_catalog", return_value={}
    ):
        yield


def _response(
    status: int,
    body: object = None,
    content: bytes = b"ID3\x04\x00\x00",
    content_type: str = "audio/mpeg",
) -> httpx.Response:
    if body is not None:
        return httpx.Response(
            status, json=body, request=httpx.Request("POST", "https://example.test")
        )
    return httpx.Response(
        status,
        content=content,
        headers={"content-type": content_type},
        request=httpx.Request("POST", "https://example.test"),
    )


def test_tts_payload_omits_kokoro_voice_and_uses_model_default():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry",
        return_value=_response(
            200, content=b"RIFF\x04\x00\x00\x00WAVE", content_type="audio/wav"
        ),
    ) as post:
        result = backend.synthesize("hello", voice_id="bm_george", output_format="wav")
    payload = post.call_args.kwargs["json"]
    assert payload == {"model": "qwen/test", "input": "hello", "response_format": "wav"}
    assert result.audio.startswith(b"RIFF")
    assert result.metadata["model"] == "qwen/test"


def test_qwen_next_direct_http_request_omits_rejected_fields_and_redacts_log(caplog):
    backend = OpenRouterTTSBackend(
        api_key="mock-secret", model="qwen/qwen-audio-3.1-tts-next"
    )
    spoken_text = "private phrase that must not appear in logs"
    request_parts = {}

    def fake_post(url, *, headers, json, timeout):
        request = httpx.Request("POST", url, headers=headers, json=json)
        request_parts.update(
            url=str(request.url),
            method=request.method,
            content_type=request.headers.get("content-type"),
            authorization=request.headers.get("authorization"),
            body=request.read(),
            timeout=timeout,
        )
        return _response(200)

    with (
        patch("openjarvis.speech._openrouter_speech.httpx.post", fake_post),
        caplog.at_level("DEBUG", logger="openjarvis.speech.openrouter_tts"),
    ):
        result = backend.synthesize(
            spoken_text,
            voice_id="some-provider-voice",
            speed=1.4,
            output_format="mp3",
        )

    assert request_parts["url"] == "https://openrouter.ai/api/v1/audio/speech"
    assert request_parts["method"] == "POST"
    assert request_parts["content_type"] == "application/json"
    assert request_parts["authorization"] == "Bearer mock-secret"
    assert request_parts["timeout"] == 60.0
    sent = json.loads(request_parts["body"])
    assert sent == {
        "model": "qwen/qwen-audio-3.1-tts-next",
        "input": f"Speak in a warm, clear, natural assistant voice. {spoken_text}",
        "response_format": "mp3",
        "provider": {"only": ["alibaba"]},
    }
    assert "voice" not in sent
    assert "speed" not in sent
    assert result.format == "mp3"
    assert spoken_text not in caplog.text
    assert "mock-secret" not in caplog.text
    assert "[redacted text:" in caplog.text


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


def test_provider_error_includes_status_reason_and_generation_id_safely():
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    response = httpx.Response(
        400,
        json={"error": {"message": "voice parameter is unsupported", "code": 400}},
        headers={"X-Generation-Id": "gen-test_123"},
    )
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
    ):
        with pytest.raises(RuntimeError) as error:
            backend.synthesize("hello", output_format="mp3")
    assert "(400)" in str(error.value)
    assert "voice parameter is unsupported" in str(error.value)
    assert "x-generation-id=gen-test_123" in str(error.value)
    assert "mock-secret" not in str(error.value)


def test_safe_debug_mode_logs_provider_reason_and_allowlisted_headers(caplog):
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    response = httpx.Response(
        400,
        json={"error": {"message": "provider rejected this request"}},
        headers={
            "X-Generation-Id": "gen-debug-1",
            "Content-Type": "application/json",
            "Authorization": "Bearer should-not-be-logged",
        },
    )
    with (
        patch(
            "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
        ),
        patch.dict("os.environ", {"FRIDAY_OPENROUTER_TTS_DEBUG": "1"}),
        caplog.at_level("DEBUG", logger="openjarvis.speech._openrouter_speech"),
    ):
        with pytest.raises(RuntimeError):
            backend.synthesize("private prompt", output_format="mp3")
    assert "provider rejected this request" in caplog.text
    assert "gen-debug-1" in caplog.text
    assert "application/json" in caplog.text
    assert "should-not-be-logged" not in caplog.text
    assert "private prompt" not in caplog.text


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            {
                "error": {
                    "message": "provider failed",
                    "code": 42,
                    "metadata": {"raw": "detail", "provider_name": "Example"},
                }
            },
            "provider failed. Example (provider code 42)",
        ),
        ("plain provider error", "plain provider error"),
        ("", "Request failed"),
        (
            {"error": {"message": "key sk-test_123456789abcdef was rejected"}},
            "key [redacted-key] was rejected",
        ),
    ],
)
def test_error_body_variants_are_parsed_and_redacted(body, expected):
    if isinstance(body, dict):
        response = httpx.Response(400, json=body)
    else:
        response = httpx.Response(400, text=body)
    assert safe_error(response, "") == expected


def test_error_redacts_openrouter_key_like_text():
    token = "sk-" + "or-v1-abcdef"
    response = httpx.Response(
        400, json={"error": {"message": f"token {token} was rejected"}}
    )
    assert safe_error(response, "") == "token [redacted-key] was rejected"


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
    responses = [
        _response(429, {"error": {"message": "slow down"}}),
        _response(200, content=b"RIFF\x04\x00\x00\x00WAVE", content_type="audio/wav"),
    ]
    with patch(
        "openjarvis.speech._openrouter_speech.httpx.post", side_effect=responses
    ) as post:
        with patch("openjarvis.speech._openrouter_speech.time.sleep"):
            backend.synthesize("hello")
    assert post.call_count == 2


def test_tts_uses_supported_format_and_model_default_for_invalid_voice():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    with (
        patch(
            "openjarvis.speech.openrouter_tts._fetch_model_catalog",
            return_value={"qwen/test": {"voices": ["voice-a"], "formats": ["mp3"]}},
        ),
        patch(
            "openjarvis.speech.openrouter_tts.post_with_retry",
            return_value=_response(200),
        ) as post,
    ):
        result = backend.synthesize(
            "hello", voice_id="not-supported", output_format="wav"
        )
    payload = post.call_args.kwargs["json"]
    assert payload["response_format"] == "mp3"
    assert "voice" not in payload
    assert result.format == "mp3"
    assert result.metadata["voice_note"] == (
        "Voice 'not-supported' is not offered by this model; used model default voice."
    )


def test_tts_retries_mp3_once_when_advertised_wav_gets_400():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    with (
        patch(
            "openjarvis.speech.openrouter_tts._fetch_model_catalog",
            return_value={"qwen/test": {"voices": [], "formats": ["wav", "mp3"]}},
        ),
        patch(
            "openjarvis.speech.openrouter_tts.post_with_retry",
            side_effect=[
                _response(400, content=b"", content_type=""),
                _response(200),
            ],
        ) as post,
    ):
        result = backend.synthesize("hello", output_format="wav")
    assert post.call_count == 2
    assert post.call_args_list[0].kwargs["json"]["response_format"] == "wav"
    assert post.call_args_list[1].kwargs["json"]["response_format"] == "mp3"
    assert result.format == "mp3"
    assert result.metadata["format_note"] == "WAV was rejected; retried once using MP3."


def test_tts_rejects_non_audio_success_response_without_echoing_key():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    response = _response(
        200,
        {"error": {"message": "provider returned JSON"}},
    )
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
    ):
        with pytest.raises(
            RuntimeError, match="non-audio response.*provider returned JSON"
        ):
            backend.synthesize("hello", output_format="mp3")


def test_tts_rejects_malformed_nonempty_audio():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    response = _response(200, content=b"not audio", content_type="audio/mpeg")
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
    ):
        with pytest.raises(RuntimeError, match="invalid or empty mp3 audio"):
            backend.synthesize("hello", output_format="mp3")


def test_tts_timeout_is_safe_and_does_not_retry():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/test")
    with patch(
        "openjarvis.speech._openrouter_speech.httpx.post",
        side_effect=httpx.TimeoutException("request timed out"),
    ) as post:
        with patch("openjarvis.speech._openrouter_speech.time.sleep"):
            with pytest.raises(RuntimeError, match="timed out after 60 seconds"):
                backend.synthesize("hello", output_format="mp3")
    post.assert_called_once()


def test_unknown_tts_model_lists_available_ids():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="qwen/missing")
    with patch(
        "openjarvis.speech.openrouter_tts._fetch_model_catalog",
        return_value={
            "qwen/one": {"formats": ["mp3"]},
            "qwen/two": {"formats": ["wav"]},
        },
    ):
        with pytest.raises(
            RuntimeError, match="Unknown OpenRouter TTS model.*qwen/one, qwen/two"
        ):
            backend.synthesize("hello")
