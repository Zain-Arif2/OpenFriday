"""Groq-backed speech transcription and short-form chat helpers."""

from __future__ import annotations

import os
import re
from typing import Any

import httpx

from openjarvis.core.registry import SpeechRegistry
from openjarvis.speech._stubs import SpeechBackend, TranscriptionResult

_API_BASE = "https://api.groq.com/openai/v1"
GROQ_STT_MODEL = "whisper-large-v3-turbo"
_NON_CHAT_MODEL_MARKERS = (
    "whisper",
    "tts",
    "speech",
    "embedding",
    "moderation",
    "guard",
)


def limit_reply_sentences(text: str, limit: int = 2) -> str:
    """Keep spoken replies to a small, readable number of sentences."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(part for part in parts[:limit] if part)


def _api_key() -> str:
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set in the server environment.")
    return key


def list_groq_chat_models() -> list[str]:
    """Return active chat model IDs advertised by Groq's models API."""
    response = httpx.get(
        f"{_API_BASE}/models",
        headers={"Authorization": f"Bearer {_api_key()}"},
        timeout=15.0,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"Groq models API returned HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise RuntimeError("Groq models API returned invalid JSON.") from None
    records = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise RuntimeError("Groq models API returned no model list.")
    models = []
    for record in records:
        if not isinstance(record, dict):
            continue
        model_id = record.get("id")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        if record.get("active") is False:
            continue
        if any(marker in model_id.casefold() for marker in _NON_CHAT_MODEL_MARKERS):
            continue
        models.append(model_id.strip())
    if not models:
        raise RuntimeError("Groq has no active chat models available.")
    return models


def groq_chat_completion(
    text: str,
    *,
    system_prompt: str = "",
    history: list[dict[str, str]] | None = None,
    model: str = "",
) -> tuple[str, str]:
    """Generate a concise reply using a chat model discovered from Groq."""
    model = model.removeprefix("groq/").strip()
    if not model:
        models = list_groq_chat_models()
        model = next(
            (candidate for candidate in models if "llama" in candidate.casefold()),
            models[0],
        )
    prompt = system_prompt.strip() or (
        "You are Friday, a practical personal assistant."
    )
    messages = [
        {
            "role": "system",
            "content": prompt + " Reply concisely in one or two short sentences.",
        }
    ]
    for item in (history or [])[-20:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in {"user", "assistant"} and isinstance(content, str):
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": text})
    response = httpx.post(
        f"{_API_BASE}/chat/completions",
        headers={
            "Authorization": f"Bearer {_api_key()}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": messages,
            "max_tokens": 180,
        },
        timeout=30.0,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"Groq chat returned HTTP {response.status_code}.")
    try:
        payload: Any = response.json()
    except ValueError:
        raise RuntimeError("Groq chat returned invalid JSON.") from None
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("Groq chat returned no reply.") from None
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Groq chat returned an empty reply.")
    return limit_reply_sentences(content), model


@SpeechRegistry.register("groq")
class GroqWhisperSTTBackend(SpeechBackend):
    """Transcribe audio with Groq's Whisper large-v3 turbo endpoint."""

    backend_id = "groq"

    def __init__(self) -> None:
        self._last_error = ""

    @property
    def model(self) -> str:
        return GROQ_STT_MODEL

    @property
    def last_error(self) -> str:
        return self._last_error

    def transcribe(
        self,
        audio: bytes,
        *,
        format: str = "wav",
        language: str | None = None,
        hotwords: str | None = None,
    ) -> TranscriptionResult:
        del hotwords
        filename_ext = format.lower().lstrip(".")
        mime_type = {
            "wav": "audio/wav",
            "webm": "audio/webm",
            "mp3": "audio/mpeg",
            "m4a": "audio/mp4",
            "ogg": "audio/ogg",
            "flac": "audio/flac",
        }.get(filename_ext, "application/octet-stream")
        data = {"model": GROQ_STT_MODEL, "response_format": "json"}
        if language:
            data["language"] = language
        try:
            response = httpx.post(
                f"{_API_BASE}/audio/transcriptions",
                headers={"Authorization": f"Bearer {_api_key()}"},
                data=data,
                files={"file": (f"audio.{filename_ext}", audio, mime_type)},
                timeout=90.0,
            )
            if response.status_code == 429:
                raise RuntimeError("Groq transcription is rate limited.")
            if response.status_code >= 400:
                raise RuntimeError(
                    f"Groq transcription returned HTTP {response.status_code}."
                )
            payload = response.json()
            transcript = payload.get("text") if isinstance(payload, dict) else None
            if not isinstance(transcript, str):
                raise RuntimeError("Groq transcription returned no text.")
        except httpx.RequestError:
            self._last_error = "Groq transcription service is unavailable."
            raise RuntimeError(self._last_error) from None
        except ValueError:
            self._last_error = "Groq transcription returned invalid JSON."
            raise RuntimeError(self._last_error) from None
        except RuntimeError as exc:
            self._last_error = str(exc)
            raise
        self._last_error = ""
        return TranscriptionResult(text=transcript, language=language)

    def health(self) -> bool:
        return bool(os.environ.get("GROQ_API_KEY", "").strip())

    def supported_formats(self) -> list[str]:
        return ["wav", "webm", "mp3", "m4a", "ogg", "flac"]


__all__ = [
    "GROQ_STT_MODEL",
    "GroqWhisperSTTBackend",
    "groq_chat_completion",
    "limit_reply_sentences",
    "list_groq_chat_models",
]
