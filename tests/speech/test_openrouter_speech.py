"""Mock-only coverage for OpenRouter speech backends."""

import base64
import json
from unittest.mock import patch

import httpx
import pytest

from openjarvis.speech._openrouter_speech import safe_error
from openjarvis.speech.openrouter_stt import OpenRouterSTTBackend
from openjarvis.speech.openrouter_tts import OpenRouterTTSBackend
from openjarvis.speech.tts import pcm16_mono_to_wav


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
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry",
        return_value=_response(
            200, content=b"RIFF\x04\x00\x00\x00WAVE", content_type="audio/wav"
        ),
    ) as post:
        result = backend.synthesize("hello", voice_id="bm_george", output_format="wav")
    payload = post.call_args.kwargs["json"]
    assert payload == {
        "model": "example/tts",
        "input": "hello",
        "response_format": "wav",
    }
    assert result.audio.startswith(b"RIFF")
    assert result.metadata["model"] == "example/tts"


def test_gemini_lite_direct_http_request_uses_pcm_voice_and_safe_payload(caplog):
    backend = OpenRouterTTSBackend(
        api_key="mock-secret", model="google/gemini-3.8-flash-lite-tts"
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
        return _response(200, content=b"\x00\x00\x01\x00", content_type="audio/pcm")

    with (
        patch("openjarvis.speech._openrouter_speech.httpx.post", fake_post),
        patch(
            "openjarvis.speech.openrouter_tts._fetch_model_catalog",
            return_value={
                "google/gemini-3.8-flash-lite-tts": {
                    "voices": ["Kore", "Puck"],
                    "formats": ["pcm", "wav"],
                }
            },
        ),
        caplog.at_level("DEBUG", logger="openjarvis.speech.openrouter_tts"),
    ):
        result = backend.synthesize(
            spoken_text,
            voice_id="af_heart",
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
        "model": "google/gemini-3.8-flash-lite-tts",
        "input": spoken_text,
        "response_format": "pcm",
        "voice": "Kore",
        "instructions": "warm and friendly",
    }
    assert "speed" not in sent
    assert "provider" not in sent
    assert result.format == "pcm"
    assert result.voice_id == "Kore"
    assert result.sample_rate == 24000
    assert spoken_text not in caplog.text
    assert "mock-secret" not in caplog.text
    assert "[redacted text:" in caplog.text


def test_openrouter_tts_default_model_is_gemini_lite(monkeypatch):
    monkeypatch.delenv("OPENROUTER_TTS_MODEL", raising=False)
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    assert backend.model == "google/gemini-3.8-flash-lite-tts"


def test_pcm16_helper_wraps_audio_with_correct_wav_parameters():
    import io
    import wave

    audio = pcm16_mono_to_wav(b"\x00\x00\x01\x00", sample_rate=24000)
    with wave.open(io.BytesIO(audio), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getframerate() == 24000
        assert wav.readframes(2) == b"\x00\x00\x01\x00"


def test_pcm16_helper_rejects_invalid_raw_audio():
    with pytest.raises(ValueError, match="non-empty even number"):
        pcm16_mono_to_wav(b"\x00")


def test_gemini_lite_never_retries_or_sends_mp3_after_pcm_error():
    backend = OpenRouterTTSBackend(
        api_key="mock-secret", model="google/gemini-3.8-flash-lite-tts"
    )
    with (
        patch(
            "openjarvis.speech.openrouter_tts._fetch_model_catalog",
            return_value={
                "google/gemini-3.8-flash-lite-tts": {
                    "voices": ["Kore"],
                    "formats": ["pcm", "wav"],
                }
            },
        ),
        patch(
            "openjarvis.speech.openrouter_tts.post_with_retry",
            return_value=_response(400, {"error": {"message": "rejected"}}),
        ) as post,
        pytest.raises(RuntimeError, match="rejected"),
    ):
        backend.synthesize("hello", output_format="mp3")
    post.assert_called_once()
    assert post.call_args.kwargs["json"]["response_format"] == "pcm"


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
            "CF-RAY": "ray-test-1-KHI",
            "Server": "cloudflare",
            "Date": "Wed, 23 Dec 2026 09:27:29 GMT",
            "Authorization": "Bearer should-not-be-logged",
        },
    )
    with (
        patch(
            "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
        ),
        patch.dict("os.environ", {"FRIDAY_OPENROUTER_TTS_DEBUG": "1"}),
        caplog.at_level("WARNING", logger="openjarvis.speech._openrouter_speech"),
    ):
        with pytest.raises(RuntimeError):
            backend.synthesize("private prompt", output_format="mp3")
    assert "provider rejected this request" in caplog.text
    assert "gen-debug-1" in caplog.text
    assert "application/json" in caplog.text
    assert "ray-test-1-KHI" in caplog.text
    assert "cloudflare" in caplog.text
    assert "Wed, 23 Dec 2026 09:27:29 GMT" in caplog.text
    assert "should-not-be-logged" not in caplog.text
    assert "private prompt" not in caplog.text
    assert "body_bytes=" in caplog.text


def test_402_error_hides_raw_body_and_headers():
    backend = OpenRouterTTSBackend(api_key="mock-secret")
    response = httpx.Response(
        402,
        json={"error": {"message": "This request requires at least $0.50 in balance"}},
        headers={
            "X-Generation-Id": "gen-402-hidden",
            "CF-RAY": "ray-402-hidden",
        },
    )
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
    ):
        with pytest.raises(RuntimeError) as error:
            backend.synthesize("hello")
    msg = str(error.value)
    assert "OpenRouter audio needs paid credits - using free voice instead." in msg
    assert "$0.50" not in msg
    assert "gen-402-hidden" not in msg
    assert "ray-402-hidden" not in msg
    assert "response headers" not in msg


def test_sanitize_error_detail_strips_headers_ids_and_token_urls():
    from openjarvis.speech._openrouter_speech import sanitize_error_detail

    raw = (
        "Failed at https://example.com/audio?token=secret123 cf-ray=abc "
        "x-generation-id=gen-1 x-request-id=req-2; "
        "response headers: content-type=application/json"
    )
    cleaned = sanitize_error_detail(raw)
    assert "secret123" not in cleaned
    assert "cf-ray" not in cleaned
    assert "gen-1" not in cleaned
    assert "req-2" not in cleaned
    assert "response headers" not in cleaned


def test_tts_backend_order_never_auto_selects_openrouter():
    from openjarvis.speech._tts_discovery import TTS_BACKEND_ORDER

    assert "openrouter_tts" not in TTS_BACKEND_ORDER
    assert TTS_BACKEND_ORDER[0] == "kokoro"
    assert "edge_tts" in TTS_BACKEND_ORDER
    assert "sapi" in TTS_BACKEND_ORDER


def test_safe_debug_mode_reports_empty_provider_response_body(caplog):
    response = httpx.Response(400, content=b"")
    with (
        patch.dict("os.environ", {"FRIDAY_OPENROUTER_TTS_DEBUG": "1"}),
        patch("openjarvis.speech._openrouter_speech.httpx.post", return_value=response),
        caplog.at_level("WARNING", logger="openjarvis.speech._openrouter_speech"),
    ):
        with pytest.raises(RuntimeError, match="Request failed"):
            OpenRouterTTSBackend(api_key="mock-secret").synthesize(
                "hello", output_format="mp3"
            )
    assert "safe error diagnostics" in caplog.text
    assert "body_bytes=0" in caplog.text
    assert "body_error=Request failed" in caplog.text
    assert "body_excerpt=<empty>" in caplog.text
    assert "utc=" in caplog.text
    assert "x-generation-id': 'unavailable'" in caplog.text


def test_safe_error_excerpt_redacts_key_and_spoken_text(caplog):
    api_key = "mock-secret-value"
    spoken_text = "unique spoken phrase"
    response = httpx.Response(
        400,
        json={
            "unexpected": {
                "debug": f"{spoken_text} {api_key}",
                "raw": f"{spoken_text} {api_key}",
            },
            "provider_status": "invalid request",
        },
    )
    with (
        patch.dict("os.environ", {"FRIDAY_OPENROUTER_TTS_DEBUG": "1"}),
        caplog.at_level("WARNING", logger="openjarvis.speech._openrouter_speech"),
        pytest.raises(RuntimeError),
    ):
        from openjarvis.speech._openrouter_speech import raise_for_openrouter

        raise_for_openrouter(
            response,
            api_key,
            model="test/model",
            output_format="pcm",
            spoken_text=spoken_text,
        )
    assert spoken_text not in caplog.text
    assert api_key not in caplog.text
    assert "[redacted spoken input]" in caplog.text
    assert '"provider_status":"invalid request"' in caplog.text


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
        ({"error": "provider rejected request"}, "provider rejected request"),
        (
            {"error": {"message": "", "request": "private text", "status": 400}},
            '{"error":{"message":"","status":400}}',
        ),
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
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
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
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
    with (
        patch(
            "openjarvis.speech.openrouter_tts._fetch_model_catalog",
            return_value={"example/tts": {"voices": ["voice-a"], "formats": ["mp3"]}},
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
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
    with (
        patch(
            "openjarvis.speech.openrouter_tts._fetch_model_catalog",
            return_value={"example/tts": {"voices": [], "formats": ["wav", "mp3"]}},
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
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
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
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
    response = _response(200, content=b"not audio", content_type="audio/mpeg")
    with patch(
        "openjarvis.speech.openrouter_tts.post_with_retry", return_value=response
    ):
        with pytest.raises(RuntimeError, match="invalid or empty mp3 audio"):
            backend.synthesize("hello", output_format="mp3")


def test_tts_timeout_is_safe_and_does_not_retry():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/tts")
    with patch(
        "openjarvis.speech._openrouter_speech.httpx.post",
        side_effect=httpx.TimeoutException("request timed out"),
    ) as post:
        with patch("openjarvis.speech._openrouter_speech.time.sleep"):
            with pytest.raises(RuntimeError, match="timed out after 60 seconds"):
                backend.synthesize("hello", output_format="mp3")
    post.assert_called_once()


def test_unknown_tts_model_lists_available_ids():
    backend = OpenRouterTTSBackend(api_key="mock-secret", model="example/missing")
    with patch(
        "openjarvis.speech.openrouter_tts._fetch_model_catalog",
        return_value={
            "example/one": {"formats": ["mp3"]},
            "example/two": {"formats": ["wav"]},
        },
    ):
        with pytest.raises(
            RuntimeError, match="Unknown OpenRouter TTS model.*example/one, example/two"
        ):
            backend.synthesize("hello")
