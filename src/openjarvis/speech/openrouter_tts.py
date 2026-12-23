"""OpenRouter text-to-speech backend."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import List

import httpx

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech._openrouter_speech import (
    BASE_URL,
    post_with_retry,
    raise_for_openrouter,
    safe_error,
)
from openjarvis.speech.tts import TTSBackend, TTSResult

_DEFAULT_MODEL = "google/gemini-3.8-flash-lite-tts"
_KOKORO_VOICE_RE = re.compile(r"^[a-z][fm]_[a-z]+$")
_MODEL_CACHE: tuple[float, dict[str, dict[str, object]]] | None = None
_MODEL_CACHE_LOCK = threading.Lock()
_MODEL_CACHE_TTL = 300.0
_GEMINI_TTS_MODEL = "google/gemini-3.8-flash-lite-tts"
_GEMINI_DEFAULT_VOICE = "Kore"
_LOG = logging.getLogger(__name__)


def _validate_audio_response(
    response: httpx.Response, *, audio_format: str, api_key: str, model: str
) -> None:
    """Reject successful HTTP responses that do not contain audio bytes."""
    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type in {"application/json", "text/json", "text/plain", "text/html"}:
        reason = safe_error(response, api_key)
        raise RuntimeError(
            f"OpenRouter returned a non-audio response for model {model}: {reason}"
        )

    audio = response.content
    valid = False
    if audio_format == "wav":
        valid = len(audio) >= 12 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"
    elif audio_format == "mp3":
        valid = audio.startswith(b"ID3") or (
            len(audio) >= 2 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0
        )
    elif audio_format == "pcm":
        valid = len(audio) >= 2 and len(audio) % 2 == 0

    allowed_types = {
        "wav": {"audio/wav", "audio/x-wav", "audio/wave", "application/octet-stream"},
        "mp3": {"audio/mpeg", "audio/mp3", "application/octet-stream"},
        "pcm": {"audio/pcm", "audio/l16", "application/octet-stream"},
    }
    if content_type and content_type not in allowed_types[audio_format]:
        valid = False
    if not audio or not valid:
        raise RuntimeError(
            f"OpenRouter returned invalid or empty {audio_format} audio "
            f"for model {model}"
        )


def _parse_model_catalog(payload: object) -> dict[str, dict[str, object]]:
    """Extract speech voices and formats from the public models response."""
    models = payload.get("data", []) if isinstance(payload, dict) else []
    catalog: dict[str, dict[str, object]] = {}
    if not isinstance(models, list):
        return catalog
    for model in models:
        if not isinstance(model, dict) or not isinstance(model.get("id"), str):
            continue
        modalities = model.get("output_modalities", [])
        speech = (
            next(
                (
                    item
                    for item in modalities
                    if isinstance(item, dict) and item.get("type") == "speech"
                ),
                None,
            )
            if isinstance(modalities, list)
            else None
        )
        if not speech:
            continue
        parameters = speech.get("supported_parameters", {})
        parameters = parameters if isinstance(parameters, dict) else {}
        voice_data = parameters.get("voice", {})
        voices = voice_data.get("values", []) if isinstance(voice_data, dict) else []
        format_data = parameters.get("response_format", {})
        formats = format_data.get("values", []) if isinstance(format_data, dict) else []
        catalog[model["id"]] = {
            "voices": [v for v in voices if isinstance(v, str)]
            if isinstance(voices, list)
            else [],
            "formats": [v for v in formats if isinstance(v, str)]
            if isinstance(formats, list)
            else [],
        }
    return catalog


def _fetch_model_catalog() -> dict[str, dict[str, object]]:
    """Fetch the public TTS catalog, using a short process-wide cache."""
    global _MODEL_CACHE
    now = time.monotonic()
    with _MODEL_CACHE_LOCK:
        if _MODEL_CACHE and now - _MODEL_CACHE[0] < _MODEL_CACHE_TTL:
            return dict(_MODEL_CACHE[1])
    try:
        response = httpx.get(f"{BASE_URL}/audio/speech/models", timeout=5.0)
        if not response.is_success:
            return {}
        catalog = _parse_model_catalog(response.json())
    except (httpx.HTTPError, ValueError, TypeError):
        return {}
    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE = (now, catalog)
    return dict(catalog)


@TTSRegistry.register("openrouter_tts")
class OpenRouterTTSBackend(TTSBackend):
    """Synthesize speech using OpenRouter's audio speech endpoint."""

    backend_id = "openrouter_tts"

    def __init__(self, *, api_key: str = "", model: str = "") -> None:
        self._api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        self._model = model or os.environ.get("OPENROUTER_TTS_MODEL", _DEFAULT_MODEL)
        self._last_error = ""

    @property
    def model(self) -> str:
        return self._model

    @property
    def last_error(self) -> str:
        return self._last_error

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        if not self._api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is not set in the server environment"
            )
        requested_format = output_format.lower().lstrip(".")
        if requested_format not in {"wav", "mp3", "pcm"}:
            raise ValueError("OpenRouter TTS output format must be wav, mp3, or pcm")
        catalog = _fetch_model_catalog()
        models = list(catalog)
        if catalog and self._model not in catalog:
            choices = ", ".join(models[:5]) or "none listed"
            raise RuntimeError(
                f"Unknown OpenRouter TTS model '{self._model}'. "
                f"Available models: {choices}"
            )
        capabilities = catalog.get(self._model, {})
        formats = capabilities.get("formats", [])
        fmt = requested_format
        is_gemini_tts = self._model == _GEMINI_TTS_MODEL
        if is_gemini_tts:
            fmt = "pcm"
        elif formats and fmt not in formats:
            fmt = next(
                (candidate for candidate in ("mp3", "pcm") if candidate in formats),
                formats[0],
            )
        voice = "" if _KOKORO_VOICE_RE.match(voice_id or "") else (voice_id or "")
        voices = capabilities.get("voices", [])
        voice_note = ""
        if is_gemini_tts:
            if voice and voice != _GEMINI_DEFAULT_VOICE and voice not in voices:
                voice_note = (
                    f"Voice '{voice}' is not offered by this model; "
                    f"used {_GEMINI_DEFAULT_VOICE} instead."
                )
            voice = (
                voice
                if voice == _GEMINI_DEFAULT_VOICE or voice in voices
                else _GEMINI_DEFAULT_VOICE
            )
        elif voice and (not voices or voice not in voices):
            voice_note = (
                f"Voice '{voice}' is not offered by this model; "
                "used model default voice."
            )
            voice = ""
        payload: dict[str, object] = {
            "model": self._model,
            "input": text,
            "response_format": fmt,
        }
        if voice:
            payload["voice"] = voice
        if is_gemini_tts:
            payload["instructions"] = "warm and friendly"
        elif speed != 1.0:
            payload["speed"] = speed
        endpoint = f"{BASE_URL}/audio/speech"
        _LOG.debug(
            "OpenRouter TTS POST %s content_type=application/json payload=%s",
            endpoint,
            {
                **payload,
                "input": f"[redacted text: {len(str(payload['input']))} chars]",
            },
        )
        try:
            response = post_with_retry(endpoint, self._api_key, json=payload)
            format_note = ""
            if response.status_code == 400 and fmt == "wav" and "mp3" in formats:
                fallback_payload = {**payload, "response_format": "mp3"}
                response = post_with_retry(
                    endpoint, self._api_key, json=fallback_payload
                )
                if response.is_success:
                    fmt = "mp3"
                    format_note = "WAV was rejected; retried once using MP3."
            raise_for_openrouter(
                response,
                self._api_key,
                model=self._model,
                output_format=fmt,
                spoken_text=text,
            )
        except RuntimeError as exc:
            self._last_error = str(exc)
            raise
        self._last_error = ""
        _validate_audio_response(
            response, audio_format=fmt, api_key=self._api_key, model=self._model
        )
        return TTSResult(
            audio=response.content,
            format=fmt,
            voice_id=voice,
            sample_rate=24000,
            metadata={
                "backend": self.backend_id,
                "model": self._model,
                "requested_format": requested_format,
                **({"voice_note": voice_note} if voice_note else {}),
                **({"format_note": format_note} if format_note else {}),
            },
        )

    def available_voices(self) -> List[str]:
        return list(_fetch_model_catalog().get(self._model, {}).get("voices", []))

    @staticmethod
    def available_models() -> list[str]:
        return list(_fetch_model_catalog())

    @staticmethod
    def model_catalog() -> dict[str, dict[str, object]]:
        return _fetch_model_catalog()

    def health(self) -> bool:
        return bool(self._api_key)
