"""Hands-free wake-word listening command."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import click
from rich.console import Console

from openjarvis.cli._banner import print_cli_banner
from openjarvis.cli._voice_chat import VOICE_EXIT, VoiceSession, record_voice, speak


def extract_command(transcript: str, wake_word: str = "friday") -> str | None:
    """Return text after a leading wake word, or None when it is absent."""
    transcript = transcript.strip()
    wake_word = wake_word.strip()
    if not transcript or not wake_word:
        return None
    match = re.match(
        rf"^(?:hey[\s,]+)?{re.escape(wake_word)}(?!\w)(?:[\s,.:;!?-]+|$)(.*)$",
        transcript,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return match.group(1).strip() if match else None


def _is_stop(command: str) -> bool:
    normalized = re.sub(r"[.!?,;:]+$", "", command.strip().casefold())
    return normalized in {"stop listening", "goodbye"}


def listen_loop(
    console: Any,
    session: VoiceSession,
    wake_word: str,
    agent: str,
    tools: list[str] | None,
    *,
    record_fn: Callable[..., str | None | object] | None = None,
    ask_fn: Callable[..., str] | None = None,
    speak_fn: Callable[..., None] | None = None,
) -> None:
    """Run the wake-word interaction loop with injectable I/O for tests."""
    record_fn = record_fn or record_voice
    speak_fn = speak_fn or speak
    if ask_fn is None:
        from openjarvis.sdk import Jarvis

        assistant = Jarvis()
        ask_fn = assistant.ask

    # Continuous wake-word audio must be transcribed locally. Never send ambient
    # recordings to cloud STT before a local wake phrase has been recognized.
    try:
        wake_backend = session.get_stt_backend()
    except Exception:
        wake_backend = None
    if getattr(wake_backend, "backend_id", "") == "openrouter":
        console.print(
            "[red]Wake-word listening requires local STT. Use friday talk or the "
            "mic button for cloud STT.[/red]"
        )
        return

    console.print(
        f"[dim]Waiting for '{wake_word}'... Say 'stop listening' to exit.[/dim]"
    )
    try:
        while True:
            transcript = record_fn(console, session)
            if transcript is VOICE_EXIT:
                break
            if not isinstance(transcript, str):
                continue
            command = extract_command(transcript, wake_word)
            if command is None:
                continue
            if not command:
                speak_fn("Yes?", console, session)
                follow_up = record_fn(console, session)
                if follow_up is VOICE_EXIT:
                    break
                command = follow_up.strip() if isinstance(follow_up, str) else ""
                if not command:
                    continue
            if _is_stop(command):
                speak_fn("Goodbye.", console, session)
                break
            try:
                from openjarvis.tools.open_app import parse_new_folder_shortcut

                has_open_app = "open_app" in (tools or [])
                if parse_new_folder_shortcut(command) is None and not has_open_app:
                    response = ask_fn(command, agent=agent, tools=tools)
                else:

                    def voice_approval(prompt: str) -> bool:
                        speak_fn(prompt, console, session)
                        answer = record_fn(console, session)
                        if not isinstance(answer, str):
                            return False
                        normalized = re.sub(r"[.!?,;:]+$", "", answer.strip())
                        if normalized.casefold() == "yes, always":
                            return "yes, always"
                        return normalized.casefold() == "yes"

                    response = ask_fn(
                        command,
                        agent=agent,
                        tools=tools,
                        approval_callback=voice_approval,
                    )
            except Exception as exc:
                console.print(f"[red]Assistant error: {exc}[/red]")
                continue
            if response:
                speak_fn(response, console, session)
    except KeyboardInterrupt:
        pass
    console.print("[dim]Stopped listening.[/dim]")


@click.command("listen")
@click.option(
    "--wake-word", default="friday", show_default=True, help="Wake word to listen for"
)
@click.option(
    "--agent",
    default="orchestrator",
    show_default=True,
    help="Agent used to answer requests",
)
@click.option("--tools", help="Comma-separated tool names to enable")
def listen(wake_word: str, agent: str, tools: str | None) -> None:
    """Listen continuously for a wake word and speak replies."""
    print_cli_banner()
    tool_names = (
        [name.strip() for name in tools.split(",") if name.strip()] if tools else None
    )
    listen_loop(Console(), VoiceSession(), wake_word, agent, tool_names)
