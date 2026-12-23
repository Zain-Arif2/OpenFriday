"""Free neural TTS backend using the optional ``edge-tts`` package."""

from __future__ import annotations

import asyncio
import importlib.util
from typing import List

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

_DEFAULT_VOICE = "en-US-AriaNeural"


@TTSRegistry.register("edge_tts")
class EdgeTTSBackend(TTSBackend):
    """Synthesize speech using Microsoft Edge's free online voices (no API key)."""

    backend_id = "edge_tts"

    def __init__(self, *, voice: str = _DEFAULT_VOICE) -> None:
        self._default_voice = voice or _DEFAULT_VOICE

    def health(self) -> bool:
        return importlib.util.find_spec("edge_tts") is not None

    def available_voices(self) -> List[str]:
        return [
            "en-US-AriaNeural",
            "en-US-GuyNeural",
            "en-GB-SoniaNeural",
            "en-GB-RyanNeural",
        ]

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "mp3",
    ) -> TTSResult:
        import edge_tts

        voice = voice_id or self._default_voice
        pct = round((speed - 1.0) * 100)
        rate = f"{pct:+d}%" if pct else "+0%"

        async def _generate() -> bytes:
            communicate = edge_tts.Communicate(text, voice, rate=rate)
            chunks: list[bytes] = []
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(chunk["data"])
            return b"".join(chunks)

        try:
            audio = asyncio.run(_generate())
        except RuntimeError:
            loop = asyncio.new_event_loop()
            try:
                audio = loop.run_until_complete(_generate())
            finally:
                loop.close()

        if not audio:
            raise RuntimeError("edge_tts returned empty audio bytes")
        return TTSResult(
            audio=audio,
            format="mp3",
            voice_id=voice,
            sample_rate=24000,
            metadata={"backend": self.backend_id, "requested_format": output_format},
        )

