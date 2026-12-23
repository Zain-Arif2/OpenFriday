"""Windows global push-to-talk command."""

from __future__ import annotations

import io
import sys
import time
from collections.abc import Callable
from typing import Any

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner
from openjarvis.cli._voice_chat import VoiceSession, speak

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SPACE = 0x20
VK_ESCAPE = 0x1B


def hotkey_is_held(is_down: Callable[[int], bool]) -> bool:
    """Return whether Ctrl+Alt+Space is currently held."""
    return is_down(VK_CONTROL) and is_down(VK_MENU) and is_down(VK_SPACE)


def _transcribe(audio: bytes, session: VoiceSession) -> str:
    backend = session.get_stt_backend()
    if backend is None:
        raise RuntimeError("No speech-to-text backend is configured.")
    result = backend.transcribe(
        audio, format="wav", language=session.get_stt_language()
    )
    return result.text.strip()


def _wav_from_pcm(pcm: bytes) -> bytes:
    import numpy as np
    import soundfile as sf

    buffer = io.BytesIO()
    samples = np.frombuffer(pcm, dtype=np.int16)
    sf.write(buffer, samples, 16000, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def run_talk_loop(
    console: Any,
    session: VoiceSession,
    *,
    is_down: Callable[[int], bool] | None = None,
    stream_factory: Callable[..., Any] | None = None,
    ask_fn: Callable[..., str] | None = None,
    speak_fn: Callable[..., None] | None = None,
    transcribe_fn: Callable[[bytes, VoiceSession], str] | None = None,
    wav_fn: Callable[[bytes], bytes] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    agent: str = "orchestrator",
    tools: list[str] | None = None,
) -> None:
    """Capture only while the global chord is held, then transcribe and answer."""
    if sys.platform != "win32" and is_down is None:
        raise RuntimeError("Global push-to-talk is currently supported on Windows.")
    if is_down is None:
        import ctypes

        user32 = ctypes.windll.user32

        def windows_is_down(key: int) -> bool:
            return bool(user32.GetAsyncKeyState(key) & 0x8000)

        is_down = windows_is_down
    if stream_factory is None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError(
                "Install the desktop audio dependencies with: uv sync --extra desktop"
            ) from exc

        stream_factory = sd.RawInputStream
    if ask_fn is None:
        from openjarvis.sdk import Jarvis

        assistant = Jarvis()
        ask_fn = assistant.ask
    speak_fn = speak_fn or speak
    transcribe_fn = transcribe_fn or _transcribe
    wav_fn = wav_fn or _wav_from_pcm

    console.print(
        "[dim]Hold Ctrl+Alt+Space to speak; release to send. Esc exits.[/dim]"
    )
    active = False
    chunks: list[bytes] = []
    stream = None
    try:
        while not is_down(VK_ESCAPE):
            held = hotkey_is_held(is_down)
            if held and not active:
                chunks = []

                def capture(
                    indata: bytes, _frames: int, _time: object, status: object
                ) -> None:
                    if status:
                        console.print("[dim yellow]Audio input warning.[/dim yellow]")
                    chunks.append(bytes(indata))

                stream = stream_factory(
                    samplerate=16000, channels=1, dtype="int16", callback=capture
                )
                stream.start()
                active = True
                console.print(
                    "[bold cyan]● Listening[/bold cyan]  [dim](release to send)[/dim]"
                )
            elif not held and active:
                assert stream is not None
                stream.stop()
                stream.close()
                stream = None
                active = False
                console.print("[yellow]Transcribing…[/yellow]")
                try:
                    pcm = b"".join(chunks)
                    if not pcm:
                        console.print("[dim]Nothing heard.[/dim]")
                        continue
                    transcript = transcribe_fn(wav_fn(pcm), session)
                    chunks.clear()
                    if not transcript:
                        console.print("[dim]Nothing heard.[/dim]")
                        continue
                    console.print(f"[bold]You:[/bold] {transcript}")
                    console.print("[cyan]Thinking…[/cyan]")
                    answer = ask_fn(transcript, agent=agent, tools=tools)
                    console.print(f"[bold green]Friday:[/bold green] {answer}")
                    if answer:
                        console.print("[green]Speaking…[/green]")
                        speak_fn(answer, console, session)
                except Exception as exc:
                    console.print(f"[red]Voice turn failed: {exc}[/red]")
            sleep_fn(0.025)
    except KeyboardInterrupt:
        pass
    finally:
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
    console.print("[dim]Push-to-talk stopped.[/dim]")


@click.command("talk")
@click.option("--agent", default="orchestrator", show_default=True)
@click.option("--tools", help="Comma-separated tool names to enable")
def talk(agent: str, tools: str | None) -> None:
    """Talk to Friday with a Windows global hold-to-talk shortcut."""
    print_cli_banner()
    names = (
        [part.strip() for part in tools.split(",") if part.strip()] if tools else None
    )
    try:
        run_talk_loop(Console(), VoiceSession(), agent=agent, tools=names)
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
