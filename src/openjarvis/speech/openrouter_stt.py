"""OpenRouter speech-to-text backend."""

from __future__ import annotations

import base64
import io
import os
import wave
from typing import List, Optional

from openjarvis.core.registry import SpeechRegistry
from openjarvis.speech._openrouter_speech import (
    BASE_URL,
    post_with_retry,
    raise_for_openrouter,
)
from openjarvis.speech._stubs import SpeechBackend, TranscriptionResult

_DEFAULT_MODEL = "openai/whisper-1"
_ACCEPTED_FORMATS = {"wav", "mp3", "flac"}


def _to_wav(audio: bytes, audio_format: str) -> tuple[bytes, str]:
    """Convert browser formats to mono 16 kHz WAV using optional PyAV."""
    fmt = audio_format.lower().lstrip(".")
    if fmt in _ACCEPTED_FORMATS:
        return audio, fmt
    try:
        import av
    except ImportError:
        raise ValueError(
            f"Unsupported audio format '{fmt}': install the speech extra with "
            "PyAV to convert it"
        ) from None
    try:
        with av.open(io.BytesIO(audio)) as source:
            stream = source.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            samples: list[bytes] = []
            for frame in source.decode(stream):
                for converted in resampler.resample(frame):
                    samples.append(converted.to_ndarray().tobytes())
            for converted in resampler.resample(None):
                samples.append(converted.to_ndarray().tobytes())
        pcm = b"".join(samples)
        if not pcm:
            raise ValueError("Audio contained no samples")
        target = io.BytesIO()
        with wave.open(target, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(pcm)
        return target.getvalue(), "wav"
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise ValueError(f"Could not convert audio format '{fmt}' to WAV") from None
        raise ValueError(f"Could not convert audio format '{fmt}' to WAV") from None


@SpeechRegistry.register("openrouter")
class OpenRouterSTTBackend(SpeechBackend):
    """Transcribe audio using OpenRouter's base64 JSON endpoint."""

    backend_id = "openrouter"

    def __init__(self, *, api_key: str = "", model: str = "") -> None:
        self._api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        self._model = model or os.environ.get("OPENROUTER_STT_MODEL", _DEFAULT_MODEL)
        self._last_error = ""

    @property
    def model(self) -> str:
        return self._model

    @property
    def last_error(self) -> str:
        return self._last_error

    def transcribe(
        self,
        audio: bytes,
        *,
        format: str = "wav",
        language: Optional[str] = None,
        hotwords: Optional[str] = None,
    ) -> TranscriptionResult:
        del hotwords
        if not self._api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is not set in the server environment"
            )
        encoded_audio, fmt = _to_wav(audio, format)
        payload: dict[str, object] = {
            "model": self._model,
            "input_audio": {
                "data": base64.b64encode(encoded_audio).decode("ascii"),
                "format": fmt,
            },
        }
        if language:
            payload["language"] = language
        try:
            response = post_with_retry(
                f"{BASE_URL}/audio/transcriptions", self._api_key, json=payload
            )
            raise_for_openrouter(response, self._api_key)
        except RuntimeError as exc:
            self._last_error = str(exc)
            raise
        self._last_error = ""
        try:
            data = response.json()
        except ValueError:
            raise RuntimeError(
                "OpenRouter returned an invalid transcription response"
            ) from None
        transcript = data.get("text") if isinstance(data, dict) else None
        if not isinstance(transcript, str):
            raise RuntimeError("OpenRouter returned no transcription text")
        return TranscriptionResult(text=transcript, language=language)

    def health(self) -> bool:
        return bool(self._api_key)

    def supported_formats(self) -> List[str]:
        return ["wav", "mp3", "flac", "webm", "ogg", "m4a", "aac"]
