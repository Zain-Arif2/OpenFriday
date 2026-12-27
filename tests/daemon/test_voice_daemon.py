"""Mocked tests for the hands-free local OpenFriday voice daemon."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from openjarvis.daemon.pipeline import (
    EnergyVADGate,
    MemoryRingBuffer,
    SingleInstanceLock,
    VoiceDaemonController,
    dispatch_command_local,
    evaluate_action_approval,
    generate_chime_pcm,
    is_in_quiet_hours,
    parse_spoken_confirmation,
    read_daemon_logs,
    sanitize_log_line,
    write_daemon_log,
)
from openjarvis.daemon.tray import build_tray_icon, register_global_hotkeys
from openjarvis.daemon.wake_word import WakeCooldown, match_wake_word


def _pcm_frame(amplitude: int, samples: int = 480) -> bytes:
    """Build a synthetic little-endian int16 PCM frame."""
    return b"".join(
        int(amplitude).to_bytes(2, "little", signed=True) for _ in range(samples)
    )


class TestWakeWordMatching:
    @pytest.mark.parametrize(
        "phrase",
        [
            "Friday",
            "hey friday",
            "ok friday",
            "फ्राइडे",
            "फ्रायडे",
        ],
    )
    def test_bare_wake_word_triggers_wake_only(self, phrase: str) -> None:
        m = match_wake_word(phrase)
        assert m.triggered is True
        assert m.wake_only is True
        assert m.command == ""

    def test_jarvis_not_in_default_wake_words_unless_added(self) -> None:
        from openjarvis.daemon.wake_word import (
            DEFAULT_WAKE_WORDS,
            detector_for_wake_word,
            needs_openwakeword,
            vosk_grammar,
        )

        assert DEFAULT_WAKE_WORDS == ("friday", "फ्राइडे", "फ्रायडे")
        assert match_wake_word("Jarvis open chrome").triggered is False
        assert (
            match_wake_word(
                "Jarvis open chrome", wake_words=("friday", "jarvis")
            ).triggered
            is True
        )
        assert needs_openwakeword(DEFAULT_WAKE_WORDS) is False
        assert needs_openwakeword(("friday", "jarvis")) is True
        assert detector_for_wake_word("friday") == "vosk"
        assert detector_for_wake_word("jarvis") == "openwakeword"
        assert vosk_grammar(DEFAULT_WAKE_WORDS) == ["friday", "[unk]"]

    @pytest.mark.parametrize(
        ("phrase", "expected_cmd"),
        [
            ("Friday open chrome", "open chrome"),
            ("hey friday weather in Faisalabad", "weather in Faisalabad"),
            ("friday chrome kholo", "chrome kholo"),
            ("फ्राइडे यूट्यूब खोलो", "यूट्यूब खोलो"),
            ("Friday, check my tasks", "check my tasks"),
        ],
    )
    def test_wake_word_with_command(self, phrase: str, expected_cmd: str) -> None:
        m = match_wake_word(phrase)
        assert m.triggered is True
        assert m.wake_only is False
        assert m.command == expected_cmd

    @pytest.mark.parametrize(
        "phrase",
        [
            "it's Friday",
            "Friday night",
            "see you on Friday",
            "happy Friday",
            "कल फ्राइडे को मिलते हैं",
            "Fridayish mood",
            "I like Jarvis movies",
        ],
    )
    def test_false_positives_rejected(self, phrase: str) -> None:
        m = match_wake_word(phrase, strictness="normal")
        assert m.triggered is False

    def test_strictness_levels(self) -> None:
        # Loose accepts wake word at start of any segment.
        assert match_wake_word("Friday night out", strictness="loose").triggered is True
        # Strict requires >= 0.3s pause when pause_after_seconds is provided.
        assert (
            match_wake_word(
                "Friday open chrome", strictness="strict", pause_after_seconds=0.1
            ).triggered
            is False
        )
        assert (
            match_wake_word(
                "Friday open chrome", strictness="strict", pause_after_seconds=0.4
            ).triggered
            is True
        )

    def test_cooldown_prevents_retrigger(self) -> None:
        cd = WakeCooldown(cooldown_seconds=2.0)
        assert cd.allow(now=10.0) is True
        assert cd.allow(now=11.0) is False
        assert cd.allow(now=12.1) is True


class TestVADAndAudioBuffer:
    def test_energy_vad_state_machine(self) -> None:
        vad = EnergyVADGate(
            threshold=0.02, silence_frames_to_end=2, min_speech_frames=2
        )
        quiet = _pcm_frame(10)
        loud = _pcm_frame(4000)

        assert vad.process(quiet) == "silence"
        assert vad.process(loud) == "speech"
        assert vad.process(loud) == "speech"
        assert vad.process(quiet) == "speech"
        assert vad.process(quiet) == "segment_end"
        assert vad.process(quiet) == "silence"

    def test_ring_buffer_and_chime_in_memory_only(self, tmp_path: Path) -> None:
        ring = MemoryRingBuffer(max_frames=3)
        for i in range(5):
            ring.push(f"f{i}".encode())
        assert len(ring) == 3
        assert ring.drain() == [b"f2", b"f3", b"f4"]

        chime = generate_chime_pcm()
        assert len(chime) > 0
        # Nothing written to disk.
        assert list(tmp_path.iterdir()) == []


class TestQuietHoursAndController:
    def test_quiet_hours_overnight_and_daytime(self) -> None:
        assert (
            is_in_quiet_hours("23:00-07:00", now=datetime(2026, 1, 1, 23, 30)) is True
        )
        assert is_in_quiet_hours("23:00-07:00", now=datetime(2026, 1, 1, 6, 15)) is True
        assert (
            is_in_quiet_hours("23:00-07:00", now=datetime(2026, 1, 1, 12, 0)) is False
        )
        assert is_in_quiet_hours("09:00-17:00", now=datetime(2026, 1, 1, 10, 0)) is True
        assert is_in_quiet_hours("", now=datetime(2026, 1, 1, 10, 0)) is False

    def test_follow_up_window_and_mute_while_speaking(self) -> None:
        ctrl = VoiceDaemonController(
            follow_up_seconds=20.0, cooldown_seconds=1.0, quiet_hours=""
        )
        # Bare wake word opens follow-up window.
        res = ctrl.handle_transcript("Friday", now=100.0)
        assert res["action"] == "wake_prompt"
        assert ctrl.handle_transcript("open chrome", now=110.0)["via"] == "follow_up"
        # After 20s expires, bare utterance is ignored again.
        assert ctrl.handle_transcript("open chrome", now=125.0)["action"] == "ignored"

        # While speaking, normal audio is muted, but "Friday stop" interrupts.
        ctrl.set_speaking(True, now=200.0)
        assert ctrl.is_muted(now=201.0) is True
        assert (
            ctrl.handle_transcript("open chrome", now=201.0)["reason"]
            == "speaking_muted"
        )
        assert ctrl.handle_transcript("Friday stop", now=202.0)["action"] == "interrupt"
        assert ctrl.state == "listening"

    def test_sleep_pause_resume_and_kill_switch(self) -> None:
        ctrl = VoiceDaemonController()
        assert ctrl.handle_transcript("stop listening", now=10.0)["action"] == "exit"
        assert ctrl.paused is True
        ctrl.resume()
        assert ctrl.handle_transcript("Goodbye!", now=11.0)["action"] == "exit"
        assert ctrl.paused is True
        assert (
            ctrl.handle_transcript("Friday open chrome", now=12.0)["action"]
            == "ignored"
        )
        ctrl.resume()
        assert ctrl.paused is False
        assert (
            ctrl.handle_transcript("Friday open chrome", now=15.0)["action"]
            == "command"
        )
        ctrl.kill_switch()
        assert ctrl.paused is True
        assert ctrl.state == "paused"

    def test_quiet_hours_blocks_commands(self) -> None:
        ctrl = VoiceDaemonController(quiet_hours="00:00-23:59")
        res = ctrl.handle_transcript("Friday open chrome", now=10.0)
        assert res["action"] == "ignored"
        assert res["reason"] == "quiet_hours"


class TestSingleInstanceAndApprovals:
    def test_single_instance_lock(self, tmp_path: Path) -> None:
        lock_file = tmp_path / "voice_daemon.lock"
        lock1 = SingleInstanceLock(lock_file)
        lock2 = SingleInstanceLock(lock_file)
        assert lock1.acquire() is True
        assert lock2.acquire() is False
        lock1.release()
        assert lock2.acquire() is True
        lock2.release()

    def test_spoken_confirmation_parsing(self) -> None:
        assert parse_spoken_confirmation("yes") is True
        assert parse_spoken_confirmation("Haan!") is True
        assert parse_spoken_confirmation("हाँ") is True
        assert parse_spoken_confirmation("no") is False
        assert parse_spoken_confirmation("nahi") is False
        assert parse_spoken_confirmation("नहीं") is False
        assert parse_spoken_confirmation("maybe") is None

    def test_approval_rules_and_speaker_audio_guard(self) -> None:
        assert (
            evaluate_action_approval("BLOCKED", spoken_answer="yes").approved is False
        )
        assert evaluate_action_approval("LOW").approved is True
        assert evaluate_action_approval("MEDIUM", spoken_answer="yes").approved is True
        assert evaluate_action_approval("MEDIUM", spoken_answer="").approved is False
        # HIGH requires spoken yes AND on-screen confirm.
        assert (
            evaluate_action_approval(
                "HIGH", spoken_answer="yes", screen_confirm_fn=None
            ).approved
            is False
        )
        assert (
            evaluate_action_approval(
                "HIGH", spoken_answer="yes", screen_confirm_fn=lambda: False
            ).approved
            is False
        )
        assert (
            evaluate_action_approval(
                "HIGH", spoken_answer="yes", screen_confirm_fn=lambda: True
            ).approved
            is True
        )
        # Speaker/video audio can NEVER authorize HIGH.
        assert (
            evaluate_action_approval(
                "HIGH",
                spoken_answer="yes",
                screen_confirm_fn=lambda: True,
                from_speaker_audio=True,
            ).approved
            is False
        )


class TestPrivacyLogsDispatchAndOptionalDeps:
    def test_sanitize_log_and_read_write(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        dirty = (
            "Authorization: Bearer abc.def.ghi sk-or-v1-1234567890 api_key=secret123"
        )
        cleaned = sanitize_log_line(dirty)
        assert "abc.def.ghi" not in cleaned
        assert "sk-or-v1-1234567890" not in cleaned
        assert "secret123" not in cleaned
        write_daemon_log(dirty)
        logs = read_daemon_logs(limit=5)
        assert len(logs) == 1
        assert "secret123" not in logs[0]

    def test_dispatch_command_local_uses_loopback_only(self) -> None:
        fake_resp = MagicMock()
        fake_resp.json.return_value = {"matched": True, "success": True}
        fake_post = MagicMock(return_value=fake_resp)

        out = dispatch_command_local(
            "open the working folder", port=8000, http_post=fake_post
        )
        assert out["matched"] is True
        called_url = fake_post.call_args.args[0]
        assert called_url == "http://127.0.0.1:8000/v1/friday/command"

    def test_graceful_degrade_without_optional_tray_or_hotkeys(self) -> None:
        with patch.dict("sys.modules", {"pystray": None, "pynput": None}):
            assert build_tray_icon() is None
            assert (
                register_global_hotkeys(
                    on_toggle_mute=lambda: None, on_kill_switch=lambda: None
                )
                is None
            )

    def test_cli_status_and_logs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        from openjarvis.cli.voice_daemon_cmd import voice_daemon

        runner = CliRunner()
        res = runner.invoke(voice_daemon, ["status"])
        assert res.exit_code == 0
        assert "Stopped" in res.output
        assert "Optional engines:" in res.output

        logs_res = runner.invoke(voice_daemon, ["logs"])
        assert logs_res.exit_code == 0
        assert "No daemon logs yet." in logs_res.output


def test_daemon_tts_uses_configured_elevenlabs_voice_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openjarvis.daemon.pipeline import _synthesize_female_fallback
    from openjarvis.speech import edge_tts_backend, elevenlabs_tts

    calls: list[tuple[str, object]] = []

    class FakeElevenLabs:
        def __init__(self, *, api_key: str, voice_id: str) -> None:
            calls.append(("elevenlabs_init", (api_key, voice_id)))

        def synthesize(self, text: str, **kwargs: object):
            calls.append(("elevenlabs_synthesize", (text, kwargs)))
            return MagicMock(audio=b"female-mp3", format="mp3")

    class FakeEdge:
        def __init__(self, *, voice: str) -> None:
            calls.append(("edge_init", voice))

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "female-voice-id")
    monkeypatch.setattr(elevenlabs_tts, "ElevenLabsTTSBackend", FakeElevenLabs)
    monkeypatch.setattr(edge_tts_backend, "EdgeTTSBackend", FakeEdge)

    result, notice = _synthesize_female_fallback("Hello.")

    assert result.audio == b"female-mp3"
    assert notice == "Speech server unavailable; using the configured ElevenLabs voice."
    assert calls == [
        ("elevenlabs_init", ("test-key", "female-voice-id")),
        (
            "elevenlabs_synthesize",
            (
                "Hello.",
                {
                    "voice_id": "female-voice-id",
                    "speed": 1.0,
                    "output_format": "mp3",
                },
            ),
        ),
    ]


def test_daemon_tts_uses_female_edge_when_elevenlabs_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openjarvis.daemon.pipeline import _synthesize_female_fallback
    from openjarvis.speech import edge_tts_backend, elevenlabs_tts

    class FailingElevenLabs:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def synthesize(self, *_args: object, **_kwargs: object):
            raise RuntimeError("HTTP 401 invalid test-key")

    class FakeEdge:
        def __init__(self, *, voice: str) -> None:
            assert voice == "en-US-AriaNeural"

        def health(self) -> bool:
            return True

        def synthesize(self, text: str, **kwargs: object):
            assert text == "Hello."
            assert kwargs["voice_id"] == "en-US-AriaNeural"
            return MagicMock(audio=b"edge-mp3", format="mp3")

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "female-voice-id")
    monkeypatch.setattr(elevenlabs_tts, "ElevenLabsTTSBackend", FailingElevenLabs)
    monkeypatch.setattr(edge_tts_backend, "EdgeTTSBackend", FakeEdge)

    result, notice = _synthesize_female_fallback("Hello.")

    assert result.audio == b"edge-mp3"
    assert (
        notice
        == "ElevenLabs failed (HTTP 401 invalid [redacted]); using female Edge TTS."
    )
    assert "test-key" not in notice


def test_daemon_tts_reports_when_no_female_online_voice_is_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openjarvis.daemon.pipeline import _synthesize_female_fallback
    from openjarvis.speech import edge_tts_backend

    class FailingEdge:
        def __init__(self, *, voice: str) -> None:
            assert voice == "en-US-AriaNeural"

        def health(self) -> bool:
            return False

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    monkeypatch.setattr(edge_tts_backend, "EdgeTTSBackend", FailingEdge)

    result, notice = _synthesize_female_fallback("Hello.")

    assert result is None
    assert notice == (
        "ElevenLabs is not configured; using female Edge TTS. "
        "Online speech is unavailable; using a female system voice."
    )
