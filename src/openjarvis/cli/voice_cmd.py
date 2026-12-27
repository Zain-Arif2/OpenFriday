"""Voice diagnostics and setup commands."""

from __future__ import annotations

import io
import os
import time
import traceback
import wave

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner


@click.group("voice")
def voice() -> None:
    """Voice input and output tools."""


@voice.command("test")
@click.option("--mic", is_flag=True, help="Record three seconds and transcribe it.")
@click.option("--debug", is_flag=True, help="Show a traceback if the voice test fails.")
def test_voice(mic: bool, debug: bool) -> None:
    """Check configured speech backends and play a short sample."""
    print_cli_banner()
    console = Console()
    from openjarvis.core.config import load_config
    from openjarvis.speech._discovery import get_speech_backend, resolve_speech_backend
    from openjarvis.speech._tts_discovery import get_tts_backend, voice_preferences

    try:
        config = load_config()
        speech_cfg = getattr(config, "speech", None)
        configured_stt = getattr(speech_cfg, "backend", "auto") or "auto"
        stt_notice = ""
        if configured_stt != "auto":
            stt, stt_notice = resolve_speech_backend(config, allow_fallback=True)
        else:
            stt = get_speech_backend(config)
        preferred, voice_id, speed = voice_preferences(config)
        tts = get_tts_backend(preferred)
        if stt_notice:
            console.print(f"[yellow]{stt_notice}[/yellow]")
        console.print(f"STT backend: {getattr(stt, 'backend_id', 'unavailable')}")
        if tts is not None and preferred and tts.backend_id != preferred:
            reason_suffix = ""
            if preferred == "openrouter_tts" and not os.environ.get(
                "OPENROUTER_API_KEY"
            ):
                reason_suffix = " (OPENROUTER_API_KEY not set)"
            console.print(
                f"[yellow]TTS backend '{preferred}' skipped{reason_suffix}; "
                f"using '{tts.backend_id}' instead.[/yellow]"
            )
        console.print(f"TTS backend: {getattr(tts, 'backend_id', 'unavailable')}")
        if (stt is not None and getattr(stt, "backend_id", "") == "openrouter") or (
            tts is not None and getattr(tts, "backend_id", "") == "openrouter_tts"
        ):
            from openjarvis.cli._voice_chat import _openrouter_notice

            _openrouter_notice(console)
        if tts is None:
            raise RuntimeError("No healthy TTS backend is configured")

        from openjarvis.speech._tts_discovery import default_voice_for

        if tts.backend_id != preferred:
            voice_id = default_voice_for(tts.backend_id)
        if getattr(tts, "backend_id", "") == "openrouter_tts":
            catalog = tts.model_catalog()
            if catalog and tts.model not in catalog:
                selected = next(
                    (
                        name
                        for name, item in catalog.items()
                        if "wav" in item.get("formats", [])
                    ),
                    next(iter(catalog), ""),
                )
                if selected:
                    console.print(
                        "Configured TTS model is unavailable; using "
                        f"{selected} for this test only."
                    )
                    tts = type(tts)(model=selected)
                    voice_id = ""
            console.print(f"TTS model: {tts.model}")
        requested_format = "pcm" if tts.backend_id == "openrouter_tts" else "wav"
        console.print(f"TTS requested format: {requested_format}")
        start = time.perf_counter()
        result = tts.synthesize(
            "Hello, I am Friday.",
            voice_id=voice_id,
            speed=speed,
            output_format=requested_format,
        )
        if not isinstance(result.audio, bytes) or not result.audio:
            raise RuntimeError("TTS backend returned empty or invalid audio bytes")
        elapsed = time.perf_counter() - start
        console.print(
            f"TTS result: format={result.format}, bytes={len(result.audio)}, "
            f"seconds={elapsed:.2f}"
        )
        console.print(f"TTS voice: {result.voice_id or 'model default'}")
        if result.metadata.get("engine"):
            console.print(f"TTS engine: {result.metadata['engine']}")
        if result.metadata.get("voice_note"):
            console.print(result.metadata["voice_note"])
        if result.metadata.get("format_note"):
            console.print(result.metadata["format_note"])
        try:
            from openjarvis.speech.voice_io import play_wav

            audio, sample_rate = _playable_wav(
                result.audio, result.format, result.sample_rate
            )
            if audio is None:
                console.print(
                    f"Playback unavailable for returned {result.format} audio."
                )
            else:
                play_wav(audio, sample_rate=sample_rate)
        except Exception:
            console.print("Audio playback unavailable; synthesis completed.")

        if mic:
            if stt is None:
                raise RuntimeError("No healthy STT backend is configured")
            import numpy as np
            import sounddevice as sd

            console.print("Recording for 3 seconds. Speak now.")
            recording = sd.rec(48000 * 3, samplerate=48000, channels=1, dtype="int16")
            sd.wait()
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
    except Exception as exc:
        if debug:
            traceback.print_exc()
        console.print(f"Voice test failed: {exc}")
        raise click.exceptions.Exit(1) from None


def _playable_wav(
    audio: bytes, audio_format: str, sample_rate: int
) -> tuple[bytes | None, int]:
    """Return WAV bytes for playback, decoding supported formats in memory."""
    if audio_format == "wav":
        return audio, sample_rate
    if audio_format == "pcm":
        from openjarvis.speech.tts import pcm16_mono_to_wav

        return pcm16_mono_to_wav(audio, sample_rate), sample_rate
    try:
        import av
    except ImportError:
        return None, sample_rate
    try:
        with av.open(io.BytesIO(audio)) as source:
            stream = source.streams.audio[0]
            rate = stream.rate or sample_rate
            resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
            frames = [
                converted.to_ndarray().tobytes()
                for frame in source.decode(stream)
                for converted in resampler.resample(frame)
            ]
        pcm = b"".join(frames)
        if not pcm:
            return None, sample_rate
        output_buffer = io.BytesIO()
        with wave.open(output_buffer, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(rate)
            output.writeframes(pcm)
        return output_buffer.getvalue(), rate
    except Exception:
        return None, sample_rate
