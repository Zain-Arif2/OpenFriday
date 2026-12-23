"""Voice diagnostics and setup commands."""

from __future__ import annotations

import time

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner


@click.group("voice")
def voice() -> None:
    """Voice input and output tools."""


@voice.command("test")
@click.option("--mic", is_flag=True, help="Record three seconds and transcribe it.")
def test_voice(mic: bool) -> None:
    """Check configured speech backends and play a short sample."""
    print_cli_banner()
    console = Console()
    from openjarvis.core.config import load_config
    from openjarvis.speech._discovery import get_speech_backend
    from openjarvis.speech._tts_discovery import get_tts_backend, voice_preferences

    config = load_config()
    stt = get_speech_backend(config)
    preferred, voice_id, speed = voice_preferences(config)
    tts = get_tts_backend(preferred)
    console.print(f"STT backend: {getattr(stt, 'backend_id', 'unavailable')}")
    console.print(f"TTS backend: {getattr(tts, 'backend_id', 'unavailable')}")
    if (stt is not None and getattr(stt, "backend_id", "") == "openrouter") or (
        tts is not None and getattr(tts, "backend_id", "") == "openrouter_tts"
    ):
        from openjarvis.cli._voice_chat import _openrouter_notice

        _openrouter_notice(console)
    if tts is None:
        raise click.ClickException("No healthy TTS backend is configured")

    from openjarvis.speech._tts_discovery import default_voice_for

    if tts.backend_id != preferred:
        voice_id = default_voice_for(tts.backend_id)
    start = time.perf_counter()
    result = tts.synthesize(
        "Hello, I am Friday.", voice_id=voice_id, speed=speed, output_format="wav"
    )
    elapsed = time.perf_counter() - start
    console.print(
        f"Synthesized {len(result.audio)} bytes in {elapsed:.2f}s using "
        f"{result.metadata.get('model', tts.backend_id)}"
    )
    try:
        from openjarvis.speech.voice_io import play_wav

        play_wav(result.audio, sample_rate=result.sample_rate)
    except Exception:
        console.print("Audio playback unavailable; synthesis completed.")

    if mic:
        if stt is None:
            raise click.ClickException("No healthy STT backend is configured")
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError as exc:
            raise click.ClickException(
                "Microphone test requires the speech extra"
            ) from exc
        console.print("Recording for 3 seconds. Speak now.")
        recording = sd.rec(48000 * 3, samplerate=48000, channels=1, dtype="int16")
        sd.wait()
        import io
        import wave

        wav = io.BytesIO()
        with wave.open(wav, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(48000)
            output.writeframes(np.asarray(recording).tobytes())
        transcript = stt.transcribe(
            wav.getvalue(), format="wav", language=config.speech.language or None
        )
        console.print(f"Transcript: {transcript.text}")
