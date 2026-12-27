"""Mocked-audio tests for VAD threshold, Vosk partial/final handling, and listen-debug CLI."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from openjarvis.daemon.pipeline import (
    EnergyVADGate,
    VoskWakeDetector,
    compute_vad_threshold,
    resolve_input_device_info,
)


def _int16_frame(amplitude: int, samples: int = 480) -> bytes:
    """Create a synthetic little-endian int16 PCM frame."""
    return b"".join(
        int(amplitude).to_bytes(2, "little", signed=True) for _ in range(samples)
    )


def test_vad_threshold_triggers_on_normal_speech_peak() -> None:
    threshold = compute_vad_threshold(0.5)
    assert 0.003 <= threshold <= 0.01

    # Room noise (~0.0004) stays silent.
    quiet = _int16_frame(13)
    assert EnergyVADGate.rms_energy(quiet) < threshold

    # Speaking peak ~0.19 (~6225 int16) easily triggers speech.
    loud = _int16_frame(6225)
    assert EnergyVADGate.peak_energy(loud) == pytest.approx(6225 / 32768.0, rel=1e-3)
    vad = EnergyVADGate(
        threshold=threshold, silence_frames_to_end=2, min_speech_frames=1
    )
    assert vad.process(quiet) == "silence"
    assert vad.process(loud) == "speech"
    assert vad.process(quiet) == "speech"
    assert vad.process(quiet) == "segment_end"


def test_vosk_detector_handles_partial_and_final_and_dedupes() -> None:
    rec = MagicMock()
    rec.AcceptWaveform.side_effect = [False, False, True, False]
    rec.PartialResult.side_effect = [
        json.dumps({"partial": "friday"}),
        json.dumps({"partial": "friday"}),  # duplicate partial ignored
        json.dumps({"partial": ""}),
    ]
    rec.Result.return_value = json.dumps({"text": "friday"})
    rec.FinalResult.return_value = json.dumps({"text": "[unk]"})

    det = VoskWakeDetector(rec)
    frame = _int16_frame(4000)

    r1 = det.process_frame(frame)
    assert r1 is not None
    assert r1.raw_text == "friday"
    assert r1.is_final is False
    assert r1.source == "partial"

    # Duplicate partial is suppressed.
    assert det.process_frame(frame) is None

    # Final waveform accepted.
    r3 = det.process_frame(frame)
    assert r3 is not None
    assert r3.raw_text == "friday"
    assert r3.is_final is True
    assert r3.source == "final"

    # Finalize flushes remaining buffer.
    rf = det.finalize()
    assert rf is not None
    assert rf.raw_text == "[unk]"
    assert rf.is_final is True

    det.reset()
    rec.Reset.assert_called_once()


def test_resolve_input_device_info_returns_default_name() -> None:
    fake_sd = MagicMock()
    fake_sd.query_devices.return_value = {"index": 1, "name": "Microphone Array"}
    arg, idx, name = resolve_input_device_info(fake_sd, "")
    assert arg is None
    assert idx == 1
    assert name == "Microphone Array"

    arg2, idx2, _ = resolve_input_device_info(fake_sd, "2")
    assert arg2 == 2
    assert idx2 == 1


def test_cli_listen_debug_prints_live_diagnostics_without_writing_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))

    # Build a fake sounddevice module that injects one loud frame into callback.
    fake_sd = types.ModuleType("sounddevice")
    fake_sd.query_devices = lambda device=None, kind="input": {
        "index": 1,
        "name": "Mock Mic",
    }

    class _FakeStream:
        def __init__(self, *, callback, **_kw):
            self._cb = callback

        def __enter__(self):
            self._cb(_int16_frame(6225), 480, None, None)
            return self

        def __exit__(self, *_exc):
            return False

    fake_sd.RawInputStream = _FakeStream

    fake_rec = MagicMock()
    fake_rec.AcceptWaveform.return_value = True
    fake_rec.Result.return_value = json.dumps({"text": "friday"})
    fake_detector = VoskWakeDetector(fake_rec)

    from openjarvis.cli.voice_daemon_cmd import voice_daemon

    runner = CliRunner()
    with (
        patch.dict(sys.modules, {"sounddevice": fake_sd}),
        patch(
            "openjarvis.cli.voice_daemon_cmd.detect_optional_engines",
            return_value={"sounddevice": True, "vosk": True},
        ),
        patch(
            "openjarvis.cli.voice_daemon_cmd.create_vosk_wake_detector",
            return_value=(fake_detector, "vosk grammar=['friday', '[unk]']"),
        ),
    ):
        res = runner.invoke(voice_daemon, ["listen-debug", "--seconds", "0.25"])

    assert res.exit_code == 0
    assert "Device: [1] Mock Mic" in res.output
    assert "16000 Hz mono int16" in res.output
    assert "vad=speech" in res.output
    assert "vosk[final]='friday' -> MATCH" in res.output
    assert "reason=wake_only" in res.output
    # Privacy: never save audio or transcripts to disk.
    assert list(tmp_path.iterdir()) == []


def test_bare_wake_word_in_follow_up_does_not_loop_as_command() -> None:
    import queue

    from openjarvis.daemon.pipeline import VoiceDaemonController, capture_command_audio

    ctrl = VoiceDaemonController(follow_up_seconds=20.0, cooldown_seconds=1.0)
    first = ctrl.handle_transcript("friday", now=10.0)
    assert first["action"] == "wake_prompt"

    # Trailing Vosk final="friday" inside follow-up window must be ignored.
    dup = ctrl.handle_transcript("friday", now=10.3)
    assert dup["action"] == "ignored"
    assert dup["reason"] == "bare_wake_in_follow_up"

    # A real command inside follow-up still passes through.
    real = ctrl.handle_transcript("open chrome", now=12.0)
    assert real["action"] == "command"
    assert real["command"] == "open chrome"

    # capture_command_audio stops after silence frames and stays in memory.
    q: queue.Queue[bytes] = queue.Queue()
    loud = _int16_frame(6000)
    quiet = _int16_frame(10)
    for _ in range(4):
        q.put(loud)
    for _ in range(10):
        q.put(quiet)
    captured = capture_command_audio(
        q, vad_threshold=0.008, silence_seconds=0.15, max_seconds=2.0
    )
    assert len(captured) > 0
