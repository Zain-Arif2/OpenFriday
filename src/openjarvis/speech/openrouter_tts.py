"""OpenRouter text-to-speech backend."""

from __future__ import annotations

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
)
from openjarvis.speech.tts import TTSBackend, TTSResult

_DEFAULT_MODEL = "qwen/qwen-audio-3.1-tts-next"
_KOKORO_VOICE_RE = re.compile(r"^[a-z][fm]_[a-z]+$")
_VOICE_CACHE: dict[str, tuple[float, list[str]]] = {}
_VOICE_CACHE_LOCK = threading.Lock()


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
        fmt = output_format.lower().lstrip(".")
        if fmt not in {"wav", "mp3"}:
            raise ValueError("OpenRouter TTS output format must be wav or mp3")
        voice = "" if _KOKORO_VOICE_RE.match(voice_id or "") else (voice_id or "")
        payload: dict[str, object] = {
            "model": self._model,
            "input": text,
            "response_format": fmt,
        }
        if voice:
            payload["voice"] = voice
        if speed != 1.0:
            payload["speed"] = speed
        try:
            response = post_with_retry(
                f"{BASE_URL}/audio/speech", self._api_key, json=payload
            )
            raise_for_openrouter(response, self._api_key)
        except RuntimeError as exc:
            self._last_error = str(exc)
            raise
        self._last_error = ""
        if not response.content:
            raise RuntimeError("OpenRouter returned empty speech audio")
        return TTSResult(
            audio=response.content,
            format=fmt,
            voice_id=voice,
            metadata={"backend": self.backend_id, "model": self._model},
        )

    def available_voices(self) -> List[str]:
        if not self._api_key:
            return []
        now = time.monotonic()
        with _VOICE_CACHE_LOCK:
            cached = _VOICE_CACHE.get(self._model)
            if cached and now - cached[0] < 300:
                return list(cached[1])
        try:
            response = httpx.get(
                f"{BASE_URL}/audio/speech/models/{self._model}",
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=15.0,
            )
            if not response.is_success:
                return []
            data = response.json()
            raw = data.get("voices", []) if isinstance(data, dict) else []
            voices = (
                [v for v in raw if isinstance(v, str)] if isinstance(raw, list) else []
            )
            with _VOICE_CACHE_LOCK:
                _VOICE_CACHE[self._model] = (now, voices)
            return voices
        except (httpx.HTTPError, ValueError, TypeError):
            return []

    def health(self) -> bool:
        return bool(self._api_key)
