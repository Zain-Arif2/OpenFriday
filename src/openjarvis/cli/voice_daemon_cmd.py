"""``friday daemon`` — hands-free local voice daemon CLI."""

from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import click
from rich.console import Console

from openjarvis.core.config import load_config
from openjarvis.core.utils import process_alive, terminate_process
from openjarvis.daemon.pipeline import (
    CHANNELS,
    FRAME_SAMPLES,
    SAMPLE_RATE,
    EnergyVADGate,
    MemoryRingBuffer,
    SingleInstanceLock,
    VoiceDaemonController,
    ask_chat_local,
    capture_command_audio,
    check_resource_guard,
    compute_vad_threshold,
    create_vosk_wake_detector,
    daemon_pid_path,
    detect_optional_engines,
    dispatch_agent_local,
    dispatch_command_local,
    match_instant_small_talk,
    parse_spoken_confirmation,
    preload_whisper_model,
    read_daemon_logs,
    resolve_input_device_info,
    speak_sentences_blocking,
    strip_leading_wake_word,
    transcribe_command_pcm,
    write_daemon_log,
)
from openjarvis.daemon.tray import build_tray_icon, register_global_hotkeys

console = Console()

_STARTUP_LAUNCHER_NAME = "OpenFridayDaemon.cmd"
_DETACH_STARTUP_TIMEOUT_SECONDS = 30

_OPTIONAL_INSTALL_HINTS: dict[str, str] = {
    "sounddevice": "uv pip install sounddevice",
    "webrtcvad": "uv pip install webrtcvad  (optional; energy VAD used otherwise)",
    "openwakeword": "uv pip install openwakeword  (optional; recommended offline wake word)",
    "vosk": "uv pip install vosk  (optional; fallback offline wake word)",
    "faster_whisper": "uv pip install faster-whisper",
    "pystray": "uv pip install pystray  (optional; system tray icon)",
    "pynput": "uv pip install pynput  (optional; global hotkeys Ctrl+Alt+M / Ctrl+Alt+Q)",
    "edge_tts": "uv pip install edge-tts  (optional; online free TTS before SAPI)",
}


def _startup_launcher_path() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
        / _STARTUP_LAUNCHER_NAME
    )


def _read_pid() -> int | None:
    path = daemon_pid_path()
    if not path.exists():
        return None
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
        return pid if pid > 0 else None
    except (OSError, ValueError):
        return None


def _write_pid(pid: int) -> None:
    path = daemon_pid_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(pid), encoding="utf-8")


def _remove_pid() -> None:
    path = daemon_pid_path()
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _mark_daemon_stopped() -> None:
    from openjarvis.daemon.runtime import read_daemon_state, write_daemon_state

    state = read_daemon_state()
    state.update(
        running=False,
        pid=None,
        started_at=0.0,
        uptime_seconds=0,
        voice_state="stopped",
        ram_mb=None,
    )
    write_daemon_state(state)


def _parse_wake_words(raw: str | tuple[str, ...] | list[str]) -> tuple[str, ...]:
    if isinstance(raw, str):
        return tuple(part.strip() for part in raw.split(",") if part.strip())
    return tuple(str(part).strip() for part in raw if str(part).strip())


def _print_missing_hints(engines: dict[str, bool]) -> None:
    missing = [
        name
        for name, ok in engines.items()
        if not ok and name in _OPTIONAL_INSTALL_HINTS
    ]
    if not missing:
        return
    console.print(
        "[dim]Optional components not installed (graceful fallback active):[/dim]"
    )
    for name in missing:
        console.print(f"  [dim]- {name}: {_OPTIONAL_INSTALL_HINTS[name]}[/dim]")


@click.group(help="Hands-free local background voice daemon for OpenFriday.")
def voice_daemon() -> None:
    """Top-level ``friday daemon`` command group."""


@voice_daemon.command("start")
@click.option(
    "--detach", is_flag=True, default=False, help="Run daemon in the background."
)
@click.option(
    "--port",
    type=int,
    default=8000,
    show_default=True,
    help="Local OpenFriday server port (127.0.0.1 only).",
)
def daemon_start(detach: bool, port: int) -> None:
    """Start the hands-free OpenFriday voice daemon."""
    from openjarvis.server.cloud_router import load_cloud_keys_into_environment

    try:
        load_cloud_keys_into_environment()
    except (OSError, UnicodeError) as exc:
        raise click.ClickException(
            f"Unable to load saved cloud API keys ({type(exc).__name__})."
        ) from None

    existing_pid = _read_pid()
    if existing_pid and process_alive(existing_pid):
        console.print(
            f"[yellow]Voice daemon is already running (PID {existing_pid}).[/yellow]"
        )
        return
    if existing_pid:
        _remove_pid()

    if detach:
        cmd = [
            sys.executable,
            "-m",
            "openjarvis",
            "daemon",
            "start",
            "--port",
            str(port),
        ]
        kwargs: dict[str, object] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kwargs)
        write_daemon_log(
            f"Started detached voice daemon (PID {proc.pid}, port {port})."
        )
        deadline = time.monotonic() + _DETACH_STARTUP_TIMEOUT_SECONDS
        confirmed = False
        while time.monotonic() < deadline:
            recent = read_daemon_logs(limit=10)
            daemon_pid = _read_pid()
            pid_marker = f"pid {daemon_pid}".lower() if daemon_pid else ""
            if (
                daemon_pid
                and process_alive(daemon_pid)
                and any(
                    "loop started" in line.lower() and pid_marker in line.lower()
                    for line in recent
                )
            ):
                confirmed = True
                break
            if not process_alive(proc.pid) and not (
                daemon_pid and process_alive(daemon_pid)
            ):
                break
            time.sleep(0.25)
        if confirmed:
            console.print(
                f"[green]OpenFriday daemon started in background "
                f"(PID {daemon_pid}).[/green]"
            )
        else:
            daemon_pid = _read_pid()
            daemon_alive = bool(daemon_pid and process_alive(daemon_pid))
            launcher_alive = process_alive(proc.pid)
            if daemon_pid and not daemon_alive:
                _remove_pid()
            if not daemon_alive and not launcher_alive:
                _mark_daemon_stopped()
            for line in read_daemon_logs(limit=10):
                if not daemon_pid or f"pid {daemon_pid}".lower() not in line.lower():
                    continue
                console.print(f"  [dim]{line}[/dim]")
            if daemon_alive or launcher_alive:
                raise click.ClickException(
                    f"Detached daemon process {proc.pid} is still starting but did not "
                    f"confirm startup within {_DETACH_STARTUP_TIMEOUT_SECONDS}s."
                )
            raise click.ClickException(
                f"Detached daemon process {proc.pid} exited before startup was confirmed."
            )
        return

    cfg = load_config().daemon
    engines = detect_optional_engines()
    _print_missing_hints(engines)

    from openjarvis.daemon.doctor import has_wake_word_backend

    wake_words = _parse_wake_words(cfg.wake_words)
    wake_ok, wake_info = has_wake_word_backend(engines=engines, wake_words=wake_words)
    if not wake_ok:
        console.print(f"[red]Cannot start wake-word listening:[/red] {wake_info}.")
        console.print(
            "Run [bold]uv run friday daemon doctor[/bold] to see what is missing, "
            "or [bold]uv run friday daemon download-models[/bold] after installing "
            "[bold]uv sync --extra daemon[/bold]."
        )
        raise SystemExit(1)

    lock = SingleInstanceLock()
    if not lock.acquire():
        console.print(
            "[yellow]Another OpenFriday voice daemon instance holds the lock.[/yellow]"
        )
        raise SystemExit(1)

    _write_pid(os.getpid())
    controller = VoiceDaemonController(
        wake_words=_parse_wake_words(cfg.wake_words),
        wake_strictness=cfg.wake_strictness,
        follow_up_seconds=cfg.follow_up_seconds,
        quiet_hours=cfg.quiet_hours,
        start_paused=cfg.start_paused,
    )
    stop_event = threading.Event()
    ring = MemoryRingBuffer(max_frames=120)
    frame_queue: queue.Queue[bytes] = queue.Queue(maxsize=200)
    vad_threshold = compute_vad_threshold(cfg.sensitivity)
    vad = EnergyVADGate(threshold=vad_threshold)

    vosk_detector = None
    vosk_info = ""
    if wake_info == "vosk":
        vosk_detector, vosk_info = create_vosk_wake_detector(
            wake_words, sample_rate=SAMPLE_RATE
        )
        if vosk_detector is None:
            console.print(
                f"[red]Vosk wake detector failed to initialize:[/red] {vosk_info}"
            )
            console.print("Run [bold]uv run friday daemon doctor[/bold] to diagnose.")
            _remove_pid()
            lock.release()
            raise SystemExit(1)

    def _toggle_pause() -> None:
        if controller.paused:
            controller.resume()
            write_daemon_log("Daemon resumed.")
        else:
            controller.pause()
            write_daemon_log("Daemon paused.")

    def _toggle_mute() -> None:
        if controller.is_muted():
            controller.resume()
            write_daemon_log("Daemon unmuted via hotkey.")
        else:
            controller.mute_for(15 * 60)
            write_daemon_log("Daemon muted for 15 minutes via hotkey.")

    def _kill() -> None:
        controller.kill_switch()

    hotkeys = register_global_hotkeys(on_toggle_mute=_toggle_mute, on_kill_switch=_kill)
    tray_icon = build_tray_icon(
        state=controller.state,
        on_toggle_pause=_toggle_pause,
        on_mute_15m=lambda: controller.mute_for(15 * 60),
        on_quit=stop_event.set,
        friday_url=f"http://127.0.0.1:{port}/friday",
    )
    if tray_icon is not None:
        threading.Thread(target=tray_icon.run, daemon=True).start()
    else:
        write_daemon_log("Optional 'pystray' not installed; running without tray icon.")

    stream = None
    device_desc = "none"
    if engines.get("sounddevice"):
        try:
            import sounddevice as sd

            device_arg, device_idx, device_name = resolve_input_device_info(
                sd, cfg.input_device
            )
            device_desc = f"[{device_idx}] {device_name}"

            def _audio_cb(indata, _frames, _time_info, _status) -> None:
                if not controller.is_muted():
                    pcm = bytes(indata)
                    ring.push(pcm)
                    try:
                        frame_queue.put_nowait(pcm)
                    except queue.Full:
                        # Drop oldest frame in memory rather than stalling audio callback.
                        try:
                            frame_queue.get_nowait()
                        except queue.Empty:
                            pass
                        try:
                            frame_queue.put_nowait(pcm)
                        except queue.Full:
                            pass

            stream = sd.RawInputStream(
                samplerate=SAMPLE_RATE,
                blocksize=FRAME_SAMPLES,
                channels=CHANNELS,
                dtype="int16",
                device=device_arg,
                callback=_audio_cb,
            )
            stream.start()
        except Exception as exc:
            write_daemon_log(f"Microphone stream unavailable: {exc}", level="WARN")
            console.print(f"[yellow]Microphone stream unavailable: {exc}[/yellow]")
            stream = None
    else:
        console.print(
            "[yellow]sounddevice is not installed; mic capture disabled.[/yellow]"
        )

    state_label = (
        "paused" if controller.paused else f"listening for wake word ({wake_info})"
    )
    # Preload faster-whisper once at startup so the first turn is fast.
    if engines.get("faster_whisper"):
        console.print(f"[dim]Preloading STT model ({cfg.stt_model})...[/dim]")
        preload_whisper_model(cfg.stt_model)
    console.print(
        f"[green]OpenFriday voice daemon active ({state_label}, PID {os.getpid()}).[/green]"
    )
    console.print(
        f"Input: {device_desc} | {SAMPLE_RATE} Hz mono int16 | "
        f"VAD threshold: {vad_threshold:.4f} | {vosk_info or wake_info}",
        markup=False,
    )
    console.print(
        "[dim]Running in foreground (use --detach to free this terminal). Press Ctrl+C to stop.[/dim]"
    )
    console.print("[dim]Audio stays in memory only until wake word.[/dim]")
    write_daemon_log(f"Voice daemon loop started ({state_label}, PID {os.getpid()}).")

    from openjarvis.core.conversation_memory import ConversationMemory
    from openjarvis.core.friday_tools import get_friday_tool_names
    from openjarvis.core.persona import build_persona_prompt
    from openjarvis.daemon.runtime import (
        is_voice_floor_held_by,
        read_daemon_state,
        write_daemon_state,
    )
    from openjarvis.tools._desktop_policy import get_effective_desktop_level

    conv_memory = ConversationMemory(max_turns=12)

    def _drain_queue() -> None:
        while True:
            try:
                frame_queue.get_nowait()
            except queue.Empty:
                break

    def _publish_state(caption: str = "", reply: str = "") -> None:
        st = read_daemon_state()
        st["running"] = True
        st["pid"] = os.getpid()
        st["voice_state"] = "paused" if controller.paused else "listening"
        if caption:
            st["last_caption"] = caption
        if reply:
            st["last_reply"] = reply
        if caption or reply:
            st["last_event_at"] = time.time()
        write_daemon_state(st)

    def _say_blocking(text: str) -> float:
        """Mute mic + Vosk while TTS plays, wait for finish, then flush 300ms."""
        from rich.markup import escape

        from openjarvis.daemon.runtime import claim_voice_floor, release_voice_floor

        acquired, _state = claim_voice_floor("daemon", ttl_seconds=120.0)
        if not acquired:
            write_daemon_log(
                "Skipped daemon speech because the page owns voice output."
            )
            return 0.0
        controller.set_speaking(True)
        try:
            tts_s = speak_sentences_blocking(
                text,
                tts_port=port,
                notice_fn=lambda message: console.print(
                    f"[yellow]{escape(message)}[/yellow]"
                ),
            )
            # Flush residual speaker/mic buffer so Friday never hears itself.
            time.sleep(0.30)
            return tts_s
        finally:
            if vosk_detector is not None:
                vosk_detector.reset()
            vad.reset()
            _drain_queue()
            ring.drain()
            controller.set_speaking(False)
            release_voice_floor("daemon")

    def _run_command(command_text: str, *, stt_elapsed: float = 0.0) -> None:
        from rich.markup import escape

        raw_cmd = command_text.strip()
        if not raw_cmd:
            return
        # Always strip any leading wake word ("Friday can you hear me?" -> "can you hear me?").
        clean_cmd, wake_only = strip_leading_wake_word(raw_cmd, wake_words)
        if wake_only:
            _say_blocking("Yes, sir?")
            return
        if not clean_cmd or clean_cmd.lower().strip(" .,!?;:") in {"day", "unk"}:
            return

        console.print(f"[cyan]Heard:[/cyan] {escape(clean_cmd)}")
        _publish_state(caption=clean_cmd)

        # 1. Instant small-talk path (no LLM latency).
        instant = match_instant_small_talk(clean_cmd)
        if instant is not None:
            console.print(f"[green]Friday:[/green] {escape(instant)}")
            _publish_state(caption=clean_cmd, reply=instant)
            tts_s = _say_blocking(instant)
            console.print(
                f"[dim]timing: stt={stt_elapsed:.2f}s model=0.00s tts={tts_s:.2f}s[/dim]"
            )
            return

        # 2. Fast-path deterministic router (single clear commands only).
        from openjarvis.agents.general_pc_agent import is_single_clear_command
        from openjarvis.skills.voice_skills import (
            discover_all_voice_skills,
            is_list_skills_query,
            match_voice_skill,
        )

        _skill_manager, voice_skills = discover_all_voice_skills()
        skill_request = (
            is_list_skills_query(clean_cmd)
            or match_voice_skill(clean_cmd, voice_skills).status != "none"
        )
        standup_request = bool(
            re.fullmatch(
                r"(?:give me my standup|my standup|run standup|standup|dev standup)",
                clean_cmd.strip(" .!?"),
                flags=re.IGNORECASE,
            )
        )

        if (
            not is_single_clear_command(clean_cmd)
            and not skill_request
            and not standup_request
        ):
            t_agent = time.monotonic()
            try:
                agent_resp = dispatch_agent_local(clean_cmd, port=port)
            except Exception as exc:
                msg = f"Local agent unreachable on port {port}: {exc}"
                console.print(f"[yellow]{escape(msg)}[/yellow]")
                _publish_state(caption=clean_cmd, reply=msg)
                return
            agent_reply = str(agent_resp.get("reply") or "Done.")
            if agent_resp.get("needs_approval"):
                console.print(f"[yellow]Needs approval:[/yellow] {escape(agent_reply)}")
                _publish_state(caption=clean_cmd, reply=agent_reply)
                _say_blocking(agent_reply)
                # Listen briefly for spoken yes/no confirmation.
                ans_pcm = capture_command_audio(
                    frame_queue,
                    vad_threshold=vad_threshold,
                    max_seconds=5.0,
                    no_speech_timeout=6.0,
                    silence_seconds=0.8,
                )
                ans_text = (
                    transcribe_command_pcm(
                        ans_pcm,
                        model_name=cfg.stt_model,
                        language=cfg.stt_language,
                        server_port=port,
                        notice_fn=lambda message: console.print(
                            f"[yellow]{escape(message)}[/yellow]"
                        ),
                    )
                    if ans_pcm
                    else ""
                )
                decision = parse_spoken_confirmation(ans_text)
                if decision is True and agent_resp.get("approval_kind") == "plan":
                    agent_resp = dispatch_agent_local(
                        clean_cmd, port=port, plan_approved=True
                    )
                    agent_reply = str(agent_resp.get("reply") or "Completed.")
                else:
                    agent_reply = "Cancelled, sir."
            model_s = max(0.0, time.monotonic() - t_agent)
            console.print(f"[green]Friday:[/green] {escape(agent_reply)}")
            _publish_state(caption=clean_cmd, reply=agent_reply)
            tts_s = _say_blocking(agent_reply)
            console.print(
                f"[dim]timing: stt={stt_elapsed:.2f}s model={model_s:.2f}s tts={tts_s:.2f}s[/dim]"
            )
            return

        model_s = 0.0
        try:
            resp = dispatch_command_local(clean_cmd, port=port)
        except Exception as exc:
            msg = f"Local server unreachable on port {port}: {exc}"
            console.print(f"[yellow]{escape(msg)}[/yellow]")
            _publish_state(caption=clean_cmd, reply=msg)
            return

        if resp.get("needs_approval"):
            prompt = str(resp.get("approval_prompt") or "Approval required on screen.")
            console.print(f"[yellow]Needs approval:[/yellow] {escape(prompt)}")
            _publish_state(caption=clean_cmd, reply=prompt)
            _say_blocking(prompt)
            return

        if resp.get("matched"):
            reply = str(resp.get("reply") or resp.get("content") or "Done.")
            console.print(f"[green]Friday:[/green] {escape(reply)}")
            _publish_state(caption=clean_cmd, reply=reply)
            tts_s = _say_blocking(reply)
            console.print(
                f"[dim]timing: stt={stt_elapsed:.2f}s model=0.00s tts={tts_s:.2f}s[/dim]"
            )
            return

        # 3. Non-command speech -> same Friday agent chat path (persona, history, tools, cloud model).
        t_model = time.monotonic()
        try:
            full_cfg = load_config()
            persona = build_persona_prompt(full_cfg, spoken=True)
            lvl = get_effective_desktop_level(full_cfg)
            tool_names = list(get_friday_tool_names(lvl))
            history_msgs = conv_memory.as_messages()
            reply = ask_chat_local(
                clean_cmd,
                port=port,
                system_prompt=persona,
                history=history_msgs,
                tools=tool_names,
                notice_fn=lambda message: console.print(
                    f"[yellow]{escape(message)}[/yellow]"
                ),
            )
            if not reply:
                reply = "I'm here, sir. Could you rephrase that?"
        except Exception as exc:
            reply = f"I couldn't reach the model just now, sir ({exc})."
        model_s = max(0.0, time.monotonic() - t_model)
        conv_memory.add("user", clean_cmd)
        conv_memory.add("assistant", reply)

        console.print(f"[green]Friday:[/green] {escape(reply)}")
        _publish_state(caption=clean_cmd, reply=reply)
        tts_s = _say_blocking(reply)
        console.print(
            f"[dim]timing: stt={stt_elapsed:.2f}s model={model_s:.2f}s tts={tts_s:.2f}s[/dim]"
        )

    _publish_state()
    last_guard_check = 0.0
    try:
        while not stop_event.is_set():
            try:
                pcm = frame_queue.get(timeout=0.1)
            except queue.Empty:
                pcm = b""

            if pcm and not controller.is_muted() and not is_voice_floor_held_by("page"):
                vad_state = vad.process(pcm)
                if vosk_detector is not None and vad_state in ("speech", "segment_end"):
                    v_res = vosk_detector.process_frame(pcm)
                    if v_res is None and vad_state == "segment_end":
                        v_res = vosk_detector.finalize()
                    if v_res is not None and v_res.raw_text != "[unk]":
                        outcome = controller.handle_transcript(v_res.raw_text)
                        action = outcome.get("action")
                        if action == "wake_prompt":
                            # Save short pre-roll before prompt only for one-breath continuations.
                            console.print(
                                f"[green]Wake word detected ({v_res.source})![/green] "
                                f"{outcome.get('reply', 'Yes, sir?')}"
                            )
                            write_daemon_log(f"Wake word triggered ({v_res.source}).")
                            _publish_state(reply="Yes, sir?")
                            # Finish speaking "Yes, sir?" BEFORE opening the command mic.
                            _say_blocking(str(outcome.get("reply", "Yes, sir?")))
                            cmd_pcm = capture_command_audio(
                                frame_queue,
                                vad_threshold=vad_threshold,
                                max_seconds=float(cfg.max_command_seconds),
                                no_speech_timeout=float(cfg.listen_timeout_seconds),
                                silence_seconds=0.8,
                            )
                            if cmd_pcm:
                                t_stt = time.monotonic()
                                cmd_text = transcribe_command_pcm(
                                    cmd_pcm,
                                    model_name=cfg.stt_model,
                                    language=cfg.stt_language,
                                    server_port=port,
                                    notice_fn=lambda message: console.print(
                                        f"[yellow]{message}[/yellow]"
                                    ),
                                )
                                stt_s = max(0.0, time.monotonic() - t_stt)
                                if cmd_text:
                                    _run_command(cmd_text, stt_elapsed=stt_s)
                            if vosk_detector is not None:
                                vosk_detector.reset()
                            vad.reset()
                            _drain_queue()
                        elif action == "command":
                            # "Friday <command>" in one breath: skip "Yes, sir?" and run directly.
                            pre_roll = ring.drain()[-25:]
                            cmd_text = str(outcome.get("command", ""))
                            if not cmd_text and pre_roll:
                                cmd_pcm = capture_command_audio(
                                    frame_queue,
                                    vad_threshold=vad_threshold,
                                    max_seconds=float(cfg.max_command_seconds),
                                    no_speech_timeout=float(cfg.listen_timeout_seconds),
                                    silence_seconds=0.8,
                                    pre_roll=pre_roll,
                                )
                                t_stt = time.monotonic()
                                cmd_text = transcribe_command_pcm(
                                    cmd_pcm,
                                    model_name=cfg.stt_model,
                                    language=cfg.stt_language,
                                    server_port=port,
                                    notice_fn=lambda message: console.print(
                                        f"[yellow]{message}[/yellow]"
                                    ),
                                )
                                stt_s = max(0.0, time.monotonic() - t_stt)
                            else:
                                stt_s = 0.0
                            if cmd_text:
                                _run_command(cmd_text, stt_elapsed=stt_s)
                            if vosk_detector is not None:
                                vosk_detector.reset()
                            vad.reset()
                            _drain_queue()
                        elif action == "exit":
                            console.print("[yellow]Stopping voice daemon.[/yellow]")
                            stop_event.set()
                        elif action == "sleep":
                            console.print("[yellow]Going to sleep (paused).[/yellow]")
                        elif action == "interrupt":
                            console.print("[yellow]Speech interrupted.[/yellow]")
                    if vad_state == "segment_end":
                        vosk_detector.reset()

            now = time.monotonic()
            if now - last_guard_check >= 30.0:
                warning = check_resource_guard()
                if warning:
                    write_daemon_log(warning, level="WARN")
                last_guard_check = now
    except KeyboardInterrupt:
        pass
    finally:
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        if hotkeys is not None:
            try:
                hotkeys.stop()
            except Exception:
                pass
        if tray_icon is not None:
            try:
                tray_icon.stop()
            except Exception:
                pass
        ring.drain()
        _remove_pid()
        lock.release()
        write_daemon_log("Voice daemon stopped cleanly.")
        console.print("[dim]OpenFriday voice daemon stopped.[/dim]")


@voice_daemon.command("stop")
def daemon_stop() -> None:
    """Stop the running background voice daemon."""
    pid = _read_pid()
    if not pid:
        _mark_daemon_stopped()
        console.print("Voice daemon is not running.")
        return
    if not process_alive(pid):
        _remove_pid()
        _mark_daemon_stopped()
        console.print(
            f"Voice daemon PID {pid} was already stopped (cleaned up PID file)."
        )
        return
    terminate_process(pid)
    _remove_pid()
    _mark_daemon_stopped()
    write_daemon_log(f"Stopped voice daemon (PID {pid}).")
    console.print(f"[green]Stopped OpenFriday voice daemon (PID {pid}).[/green]")


@voice_daemon.command("status")
def daemon_status() -> None:
    """Show voice daemon status, config, and optional engine availability."""
    pid = _read_pid()
    running = bool(pid and process_alive(pid))
    if running:
        console.print(f"[green]Running[/green] (PID {pid})")
    else:
        console.print("[yellow]Stopped[/yellow]")

    cfg = load_config().daemon
    wake_list = _parse_wake_words(cfg.wake_words)
    from openjarvis.daemon.runtime import read_daemon_state
    from openjarvis.daemon.wake_word import (
        detector_for_wake_word,
        needs_openwakeword,
        vosk_grammar,
    )

    state = read_daemon_state()
    voice_state = state.get("voice_state", "listening") if running else "stopped"
    started_at = float(state.get("started_at") or 0.0) if running else 0.0
    uptime_s = max(0, int(time.time() - started_at)) if started_at > 0 else 0
    ram_label = (
        f" | RAM: {state['ram_mb']} MB" if running and state.get("ram_mb") else ""
    )

    lang_label = cfg.stt_language or "auto"
    detectors = ", ".join(f"{w}->{detector_for_wake_word(w)}" for w in wake_list)
    oww_note = "enabled" if needs_openwakeword(wake_list) else "skipped (not needed)"
    console.print(f"Voice: {voice_state} | Uptime: {uptime_s}s{ram_label}")
    console.print(
        f"Wake words: {', '.join(wake_list)} | strictness: {cfg.wake_strictness} | "
        f"follow-up: {cfg.follow_up_seconds:.0f}s | STT: {cfg.stt_model} ({lang_label})"
    )
    console.print(
        f"Detectors: {detectors} | Vosk grammar: [{', '.join(vosk_grammar(wake_list))}] | "
        f"openWakeWord: {oww_note}",
        markup=False,
    )
    console.print(
        f"Quiet hours: {cfg.quiet_hours or 'none'} | start_paused: {cfg.start_paused} | "
        f"overlay: {cfg.overlay}"
    )

    startup = _startup_launcher_path()
    startup_status = "installed" if (startup and startup.exists()) else "not installed"
    console.print(f"Windows startup launcher: {startup_status}")

    engines = detect_optional_engines()
    parts = [f"{k}={'yes' if v else 'no'}" for k, v in engines.items()]
    console.print("Optional engines: " + ", ".join(parts))


@voice_daemon.command("test-mic")
@click.option(
    "--seconds",
    type=float,
    default=1.5,
    show_default=True,
    help="Probe duration in seconds (in-memory only).",
)
def daemon_test_mic(seconds: float) -> None:
    """Probe the default microphone in memory (no audio is saved to disk)."""
    engines = detect_optional_engines()
    if not engines.get("sounddevice"):
        console.print(
            "[yellow]sounddevice is not installed. Run: uv pip install sounddevice[/yellow]"
        )
        raise SystemExit(1)

    try:
        import sounddevice as sd

        device_info = sd.query_devices(kind="input")
        device_name = (
            device_info.get("name", "unknown")
            if isinstance(device_info, dict)
            else str(device_info)
        )
        duration = max(0.3, min(5.0, float(seconds)))
        frames = int(SAMPLE_RATE * duration)
        console.print(
            f"Probing input device: {device_name} ({duration:.1f}s, in-memory only)..."
        )
        data = sd.rec(frames, samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="int16")
        sd.wait()
        pcm = data.tobytes()
        rms = EnergyVADGate.rms_energy(pcm)
        console.print(f"[green]Mic probe OK.[/green] Peak RMS energy: {rms:.4f}")
        if rms < 0.002:
            console.print(
                "[dim]Signal is very quiet — check mic mute switch or Windows privacy settings.[/dim]"
            )
    except Exception as exc:
        console.print(f"[yellow]Mic probe unavailable: {exc}[/yellow]")
        raise SystemExit(1)


@voice_daemon.command("listen-debug")
@click.option(
    "--seconds",
    type=float,
    default=0.0,
    show_default=True,
    help="Optional duration in seconds (0 = run until Ctrl+C).",
)
@click.option(
    "--device",
    type=str,
    default="",
    help="Optional input device index override (default: configured/system default).",
)
def daemon_listen_debug(seconds: float, device: str) -> None:
    """Live on-screen mic, VAD, Vosk, and wake-word diagnostics (never saved to disk)."""
    from openjarvis.daemon.wake_word import match_wake_word

    engines = detect_optional_engines()
    if not engines.get("sounddevice"):
        console.print(
            "[yellow]sounddevice is not installed. Run: uv sync --extra speech[/yellow]"
        )
        raise SystemExit(1)

    cfg = load_config().daemon
    wake_words = _parse_wake_words(cfg.wake_words)
    vad_threshold = compute_vad_threshold(cfg.sensitivity)
    vad = EnergyVADGate(threshold=vad_threshold)

    vosk_detector, vosk_info = create_vosk_wake_detector(
        wake_words, sample_rate=SAMPLE_RATE
    )
    if vosk_detector is None:
        console.print(
            f"[yellow]Vosk unavailable: {vosk_info} (showing mic/VAD only).[/yellow]"
        )

    import sounddevice as sd

    selected = device.strip() or cfg.input_device
    device_arg, device_idx, device_name = resolve_input_device_info(sd, selected)
    console.print("[bold]listen-debug[/bold] — on screen only (nothing saved to disk)")
    console.print(
        f"Device: [{device_idx}] {device_name} | {SAMPLE_RATE} Hz mono int16 | "
        f"VAD threshold: {vad_threshold:.4f} (sensitivity={cfg.sensitivity})"
    )
    console.print(
        f"Wake words: {', '.join(wake_words)} | strictness: {cfg.wake_strictness}"
    )
    if vosk_detector is not None:
        console.print(f"Recognizer: {vosk_info}")
    console.print("[dim]Speak 'Friday' to test. Press Ctrl+C to stop.[/dim]")

    frame_queue: queue.Queue[bytes] = queue.Queue(maxsize=200)

    def _cb(indata, _frames, _time_info, status) -> None:
        if status:
            return
        try:
            frame_queue.put_nowait(bytes(indata))
        except queue.Full:
            pass

    deadline = (time.monotonic() + float(seconds)) if seconds and seconds > 0 else None
    last_meter_ts = 0.0
    try:
        with sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=FRAME_SAMPLES,
            channels=CHANNELS,
            dtype="int16",
            device=device_arg,
            callback=_cb,
        ):
            while deadline is None or time.monotonic() < deadline:
                try:
                    pcm = frame_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                rms = EnergyVADGate.rms_energy(pcm)
                peak = EnergyVADGate.peak_energy(pcm)
                vad_state = vad.process(pcm)

                now = time.monotonic()
                if vad_state == "speech" or (now - last_meter_ts) >= 0.4:
                    bar_len = min(20, int(peak * 40))
                    bar = "#" * bar_len + "." * (20 - bar_len)
                    console.print(
                        f"level [{bar}] rms={rms:.4f} peak={peak:.4f} vad={vad_state}",
                        markup=False,
                    )
                    last_meter_ts = now

                if vosk_detector is not None and vad_state in ("speech", "segment_end"):
                    v_res = vosk_detector.process_frame(pcm)
                    if v_res is None and vad_state == "segment_end":
                        v_res = vosk_detector.finalize()
                    if v_res is not None:
                        match = match_wake_word(
                            v_res.raw_text,
                            wake_words=wake_words,
                            strictness=cfg.wake_strictness,  # type: ignore[arg-type]
                        )
                        status_word = "MATCH" if match.triggered else "NO MATCH"
                        console.print(
                            f"  vosk[{v_res.source}]={v_res.raw_text!r} -> {status_word} "
                            f"(reason={match.reason}, wake_only={match.wake_only})",
                            markup=False,
                        )
                    if vad_state == "segment_end":
                        vosk_detector.reset()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        console.print(f"[red]listen-debug failed:[/red] {exc}")
        raise SystemExit(1)


@voice_daemon.command("install-startup")
def daemon_install_startup() -> None:
    """Install a per-user Windows Startup launcher (no admin rights needed)."""
    if sys.platform != "win32":
        console.print(
            "[yellow]Windows startup launcher is only supported on Windows.[/yellow]"
        )
        raise SystemExit(1)
    launcher = _startup_launcher_path()
    if launcher is None:
        console.print(
            "[yellow]APPDATA is not set; cannot locate Windows Startup folder.[/yellow]"
        )
        raise SystemExit(1)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    content = f'@echo off\r\n"{sys.executable}" -m openjarvis daemon start --detach\r\n'
    launcher.write_text(content, encoding="utf-8")
    write_daemon_log("Installed per-user Windows startup launcher.")
    console.print(f"[green]Installed startup launcher:[/green] {launcher}")


@voice_daemon.command("uninstall-startup")
def daemon_uninstall_startup() -> None:
    """Remove the per-user Windows Startup launcher."""
    launcher = _startup_launcher_path()
    if launcher is None or not launcher.exists():
        console.print("No startup launcher is installed.")
        return
    launcher.unlink()
    write_daemon_log("Removed per-user Windows startup launcher.")
    console.print(f"[green]Removed startup launcher:[/green] {launcher}")


@voice_daemon.command("logs")
@click.option(
    "-n",
    "--lines",
    type=int,
    default=30,
    show_default=True,
    help="Number of recent sanitized log lines.",
)
def daemon_logs(lines: int) -> None:
    """Display recent sanitized voice daemon logs."""
    entries = read_daemon_logs(limit=lines)
    if not entries:
        console.print("No daemon logs yet.")
        return
    for line in entries:
        console.print(line)


@voice_daemon.command("doctor")
def daemon_doctor() -> None:
    """Inspect all voice daemon dependencies in one table."""
    from rich.markup import escape
    from rich.table import Table

    from openjarvis.daemon.doctor import SYNC_EXTRAS_CMD, build_doctor_report

    cfg = load_config().daemon
    rows = build_doctor_report(
        stt_model=cfg.stt_model,
        tts_backend=cfg.tts_backend,
        wake_words=_parse_wake_words(cfg.wake_words),
    )

    table = Table(title="OpenFriday Daemon Doctor")
    table.add_column("Component", style="bold")
    table.add_column("Status")
    table.add_column("Detail")
    table.add_column("Fix command", style="dim")

    for row in rows:
        if row.status == "ok":
            status_cell = "[green]ok[/green]"
        elif row.status == "not configured":
            status_cell = "[yellow]not configured[/yellow]"
        else:
            status_cell = "[red]missing[/red]"
        table.add_row(row.component, status_cell, escape(row.detail), row.fix)

    console.print(table)
    console.print(f"[dim]Full install command: {SYNC_EXTRAS_CMD}[/dim]")


@voice_daemon.command("download-models")
@click.option(
    "--yes", "-y", is_flag=True, default=False, help="Skip confirmation prompt."
)
def daemon_download_models(yes: bool) -> None:
    """Download small offline wake-word models into the user cache directory."""
    from openjarvis.daemon.doctor import download_daemon_models, models_cache_dir

    target = models_cache_dir()
    if not yes:
        if not click.confirm(
            f"Download small wake-word models (openWakeWord + Vosk EN ~40MB) into {target}?"
        ):
            console.print("[dim]Aborted.[/dim]")
            return
    for msg in download_daemon_models():
        console.print(msg)


def _save_wake_words(words: tuple[str, ...]) -> Path:
    import tomlkit

    from openjarvis.core.paths import get_config_dir

    config_path = Path(
        os.environ.get("OPENJARVIS_CONFIG", get_config_dir() / "config.toml")
    )
    if config_path.exists():
        doc = tomlkit.parse(config_path.read_text(encoding="utf-8"))
    else:
        doc = tomlkit.document()
        config_path.parent.mkdir(parents=True, exist_ok=True)
    if "daemon" not in doc:
        doc.add("daemon", tomlkit.table())
    doc["daemon"]["wake_words"] = ",".join(words)
    config_path.write_text(tomlkit.dumps(doc), encoding="utf-8")
    if hasattr(load_config, "cache_clear"):
        load_config.cache_clear()
    return config_path


def _print_wake_word_detectors(words: tuple[str, ...]) -> None:
    from openjarvis.daemon.wake_word import (
        detector_for_wake_word,
        needs_openwakeword,
        vosk_grammar,
    )

    for word in words:
        console.print(f"  - {word} -> [cyan]{detector_for_wake_word(word)}[/cyan]")
    console.print(f"Vosk grammar: [{', '.join(vosk_grammar(words))}]", markup=False)
    oww_status = (
        "will load" if needs_openwakeword(words) else "not started (no word needs it)"
    )
    console.print(f"[dim]openWakeWord: {oww_status}[/dim]")


@voice_daemon.group("wake-words", help="Inspect and edit configured wake words.")
def daemon_wake_words() -> None:
    """Manage ``[daemon].wake_words`` and view which detector handles each word."""


@daemon_wake_words.command("list")
def wake_words_list() -> None:
    """List configured wake words and their assigned detector."""
    words = _parse_wake_words(load_config().daemon.wake_words)
    if not words:
        console.print("[yellow]No wake words configured.[/yellow]")
        return
    console.print(f"Configured wake words ({len(words)}):")
    _print_wake_word_detectors(words)


@daemon_wake_words.command("set")
@click.argument("raw_words")
def wake_words_set(raw_words: str) -> None:
    """Replace wake words with a comma-separated list (e.g. ``friday,फ्राइडे``)."""
    from openjarvis.daemon.wake_word import parse_wake_words

    words = parse_wake_words(raw_words)
    if not words:
        raise click.ClickException("Provide at least one non-empty wake word.")
    _save_wake_words(words)
    console.print(f"[green]Updated wake words ({len(words)}):[/green]")
    _print_wake_word_detectors(words)


@daemon_wake_words.command("add")
@click.argument("word")
def wake_words_add(word: str) -> None:
    """Add a wake word to the configured list."""
    from openjarvis.daemon.wake_word import parse_wake_words

    cleaned = word.strip()
    if not cleaned:
        raise click.ClickException("Wake word cannot be empty.")
    current = _parse_wake_words(load_config().daemon.wake_words)
    updated = parse_wake_words((*current, cleaned))
    _save_wake_words(updated)
    console.print(f"[green]Added '{cleaned}'. Active wake words:[/green]")
    _print_wake_word_detectors(updated)


@daemon_wake_words.command("remove")
@click.argument("word")
def wake_words_remove(word: str) -> None:
    """Remove a wake word from the configured list."""
    target = word.strip().casefold()
    current = _parse_wake_words(load_config().daemon.wake_words)
    updated = tuple(w for w in current if w.casefold() != target)
    if len(updated) == len(current):
        console.print(
            f"[yellow]Wake word '{word}' is not in the configured list.[/yellow]"
        )
        return
    if not updated:
        raise click.ClickException(
            "Cannot remove the last wake word; at least one is required."
        )
    _save_wake_words(updated)
    console.print(f"[green]Removed '{word}'. Active wake words:[/green]")
    _print_wake_word_detectors(updated)


__all__ = ["voice_daemon"]
