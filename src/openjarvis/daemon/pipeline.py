"""Local-first, privacy-safe pipeline for the hands-free Friday daemon.

Privacy guarantees:
- Audio stays strictly in an in-memory ring buffer until a wake word fires.
- Nothing is written to disk from the always-on audio stream.
- Non-wake transcripts are never logged or persisted.
- Daemon logs are sanitized to strip secrets, keys, and tokens.
"""

from __future__ import annotations

import collections
import importlib.util
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

import httpx

from openjarvis.core.paths import get_config_dir
from openjarvis.daemon.wake_word import (
    DEFAULT_WAKE_WORDS,
    WakeCooldown,
    is_interrupt_phrase,
    is_sleep_phrase,
    match_wake_word,
)

DaemonState = Literal["listening", "paused", "thinking", "speaking", "error"]
RiskTier = Literal["LOW", "MEDIUM", "HIGH", "BLOCKED"]

SAMPLE_RATE = 16000
CHANNELS = 1
FRAME_MS = 30
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)

_YES_WORDS: frozenset[str] = frozenset(
    {"yes", "yeah", "yep", "allow", "confirm", "go ahead", "haan", "ha", "हाँ", "जी हाँ"}
)
_NO_WORDS: frozenset[str] = frozenset(
    {"no", "nope", "deny", "cancel", "stop", "nahi", "nahin", "नहीं", "रद्द"}
)


def sanitize_log_line(text: str) -> str:
    """Strip secrets, bearer tokens, and long key-like strings from daemon logs."""
    cleaned = re.sub(r"(?i)bearer\s+[a-z0-9._~+/-]+=*", "Bearer [redacted]", str(text))
    cleaned = re.sub(r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", cleaned)
    cleaned = re.sub(
        r"(?i)(?:api[_-]?key|token|password|secret)\s*[:=]\s*[^\s,;]+",
        "[redacted]",
        cleaned,
    )
    return " ".join(cleaned.split())[:300]


def daemon_log_path() -> Path:
    return get_config_dir() / "daemon.log"


def daemon_pid_path() -> Path:
    return get_config_dir() / "voice_daemon.pid"


def daemon_lock_path() -> Path:
    return get_config_dir() / "voice_daemon.lock"


def write_daemon_log(message: str, *, level: str = "INFO") -> None:
    """Append one sanitized line to the daemon log file."""
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"{ts} [{level}] {sanitize_log_line(message)}\n"
    try:
        path = daemon_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def read_daemon_logs(limit: int = 50) -> list[str]:
    """Read and sanitize the last *limit* daemon log lines."""
    path = daemon_log_path()
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [sanitize_log_line(line) for line in lines[-max(1, limit) :]]


class SingleInstanceLock:
    """Non-blocking cross-platform single-instance lock for the daemon."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or daemon_lock_path()
        self._fh: Any = None

    def acquire(self) -> bool:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fh = self._path.open("a+b")
            if os.name == "nt":
                import msvcrt

                if fh.tell() == 0:
                    fh.write(b"\0")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fh = fh
            return True
        except OSError:
            return False

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self._fh.close()
        except OSError:
            pass
        self._fh = None

    def __enter__(self) -> "SingleInstanceLock":
        if not self.acquire():
            raise RuntimeError("Another OpenFriday daemon instance is already running.")
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


class MemoryRingBuffer:
    """Fixed-size in-memory ring buffer for PCM frames (never writes to disk)."""

    def __init__(self, max_frames: int = 100) -> None:
        self._frames: collections.deque[bytes] = collections.deque(maxlen=max(1, max_frames))

    def push(self, frame: bytes) -> None:
        self._frames.append(frame)

    def drain(self) -> list[bytes]:
        items = list(self._frames)
        self._frames.clear()
        return items

    def __len__(self) -> int:
        return len(self._frames)


def compute_vad_threshold(sensitivity: float = 0.5) -> float:
    """Map daemon sensitivity [0.0, 1.0] to a responsive RMS VAD threshold.

    At default ``sensitivity=0.5`` this returns ``0.008`` — sensitive enough for
    laptop microphones (normal speech peak ~0.19, RMS ~0.03-0.06) while staying
    well above quiet room noise (~0.0004).
    """
    clamped = min(0.85, max(0.0, float(sensitivity)))
    return max(0.003, 0.016 * (1.0 - clamped))


def resolve_input_device_info(
    sd_module: Any,
    configured_device: str | int | None = "",
) -> tuple[int | None, int | None, str]:
    """Resolve the input device argument, numeric index, and human-readable name."""
    raw = str(configured_device or "").strip()
    device_arg: int | None = int(raw) if raw.isdigit() else None
    try:
        info = sd_module.query_devices(device=device_arg, kind="input")
        if isinstance(info, dict):
            idx = info.get("index", device_arg)
            name = str(info.get("name", "unknown"))
            return device_arg, (int(idx) if idx is not None else None), name
        return device_arg, device_arg, str(info)
    except Exception:
        return device_arg, device_arg, "default (unresolved)"


@dataclass(frozen=True, slots=True)
class VoskResult:
    """One partial or final recognition result from Vosk (never written to disk)."""

    raw_text: str
    is_final: bool
    source: Literal["partial", "final"]


class VoskWakeDetector:
    """Restricted-grammar Vosk recognizer handling both partial and final results."""

    def __init__(
        self,
        recognizer: Any,
    ) -> None:
        self._recognizer = recognizer
        self._last_partial: str = ""

    def process_frame(self, pcm_int16: bytes) -> VoskResult | None:
        """Feed one int16 PCM frame and return a partial or final result if non-empty."""
        if not pcm_int16:
            return None
        try:
            accepted = bool(self._recognizer.AcceptWaveform(pcm_int16))
        except Exception:
            return None

        if accepted:
            self._last_partial = ""
            try:
                payload = json.loads(self._recognizer.Result() or "{}")
            except (TypeError, ValueError):
                return None
            text = str(payload.get("text", "") or "").strip()
            if not text:
                return None
            return VoskResult(raw_text=text, is_final=True, source="final")

        try:
            payload = json.loads(self._recognizer.PartialResult() or "{}")
        except (TypeError, ValueError):
            return None
        partial = str(payload.get("partial", "") or "").strip()
        if not partial or partial == self._last_partial:
            return None
        self._last_partial = partial
        return VoskResult(raw_text=partial, is_final=False, source="partial")

    def finalize(self) -> VoskResult | None:
        """Flush any remaining buffered audio from the recognizer."""
        self._last_partial = ""
        try:
            payload = json.loads(self._recognizer.FinalResult() or "{}")
        except (TypeError, ValueError, AttributeError):
            return None
        text = str(payload.get("text", "") or "").strip()
        if not text:
            return None
        return VoskResult(raw_text=text, is_final=True, source="final")

    def reset(self) -> None:
        self._last_partial = ""
        reset_fn = getattr(self._recognizer, "Reset", None)
        if callable(reset_fn):
            try:
                reset_fn()
            except Exception:
                pass


def create_vosk_wake_detector(
    wake_words: tuple[str, ...] = DEFAULT_WAKE_WORDS,
    *,
    sample_rate: int = SAMPLE_RATE,
) -> tuple[VoskWakeDetector | None, str]:
    """Instantiate a restricted-grammar Vosk detector from the user model cache."""
    from openjarvis.daemon.doctor import vosk_model_dir
    from openjarvis.daemon.wake_word import vosk_grammar

    model_path = vosk_model_dir()
    if not model_path.exists():
        return None, f"Vosk model not found at {model_path}"
    try:
        import vosk

        if hasattr(vosk, "SetLogLevel"):
            vosk.SetLogLevel(-1)
        grammar = vosk_grammar(wake_words)
        model = vosk.Model(str(model_path))
        recognizer = vosk.KaldiRecognizer(model, sample_rate, json.dumps(grammar))
        return VoskWakeDetector(recognizer), f"vosk grammar={grammar}"
    except Exception as exc:
        return None, f"Vosk init failed: {exc}"


class EnergyVADGate:
    """Low-CPU energy-based VAD gate with hysteresis (silence -> speech -> silence)."""

    def __init__(
        self,
        *,
        threshold: float = 0.008,
        silence_frames_to_end: int = 33,  # ~1s at 30ms/frame
        min_speech_frames: int = 4,
    ) -> None:
        self._threshold = max(0.001, float(threshold))
        self._silence_limit = max(1, int(silence_frames_to_end))
        self._min_speech = max(1, int(min_speech_frames))
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0

    @property
    def threshold(self) -> float:
        return self._threshold

    @staticmethod
    def rms_energy(pcm_int16: bytes) -> float:
        """Compute normalized RMS energy [0.0, 1.0] for little-endian int16 PCM."""
        count = len(pcm_int16) // 2
        if count == 0:
            return 0.0
        total = 0.0
        for i in range(0, count * 2, 2):
            sample = int.from_bytes(pcm_int16[i : i + 2], "little", signed=True)
            norm = sample / 32768.0
            total += norm * norm
        return math.sqrt(total / count)

    @staticmethod
    def peak_energy(pcm_int16: bytes) -> float:
        """Compute normalized peak amplitude [0.0, 1.0] for little-endian int16 PCM."""
        count = len(pcm_int16) // 2
        if count == 0:
            return 0.0
        peak = 0
        for i in range(0, count * 2, 2):
            sample = abs(int.from_bytes(pcm_int16[i : i + 2], "little", signed=True))
            if sample > peak:
                peak = sample
        return peak / 32768.0

    def process(self, pcm_int16: bytes) -> Literal["silence", "speech", "segment_end"]:
        energy = self.rms_energy(pcm_int16)
        is_voice = energy >= self._threshold
        if is_voice:
            self._in_speech = True
            self._speech_frames += 1
            self._silence_frames = 0
            return "speech"
        if self._in_speech:
            self._silence_frames += 1
            if self._silence_frames >= self._silence_limit:
                had_enough = self._speech_frames >= self._min_speech
                self._in_speech = False
                self._speech_frames = 0
                self._silence_frames = 0
                return "segment_end" if had_enough else "silence"
            return "speech"
        return "silence"

    def reset(self) -> None:
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0


def is_in_quiet_hours(quiet_hours: str, *, now: datetime | None = None) -> bool:
    """Return True when *now* falls inside a ``HH:MM-HH:MM`` quiet window."""
    raw = (quiet_hours or "").strip()
    if not raw or "-" not in raw:
        return False
    start_s, end_s = (part.strip() for part in raw.split("-", 1))
    try:
        sh, sm = (int(x) for x in start_s.split(":", 1))
        eh, em = (int(x) for x in end_s.split(":", 1))
        if not (0 <= sh < 24 and 0 <= sm < 60 and 0 <= eh < 24 and 0 <= em < 60):
            return False
    except ValueError:
        return False
    dt = now or datetime.now()
    current_min = dt.hour * 60 + dt.minute
    start_min = sh * 60 + sm
    end_min = eh * 60 + em
    if start_min == end_min:
        return False
    if start_min < end_min:
        return start_min <= current_min < end_min
    # Overnight range, e.g. 23:00-07:00
    return current_min >= start_min or current_min < end_min


def generate_chime_pcm(
    *,
    frequency_hz: float = 660.0,
    duration_s: float = 0.12,
    sample_rate: int = SAMPLE_RATE,
    volume: float = 0.2,
) -> bytes:
    """Synthesize a tiny in-memory chime tone (no external audio assets)."""
    count = max(1, int(sample_rate * duration_s))
    buf = bytearray(count * 2)
    for i in range(count):
        envelope = math.sin(math.pi * i / count)
        sample = int(32767 * volume * envelope * math.sin(2 * math.pi * frequency_hz * i / sample_rate))
        buf[i * 2 : i * 2 + 2] = int(sample).to_bytes(2, "little", signed=True)
    return bytes(buf)


def parse_spoken_confirmation(text: str) -> bool | None:
    """Return True for yes/haan/हाँ, False for no/nahi/नहीं, else None."""
    cleaned = re.sub(r"[\s.!?,;:।]+$", "", (text or "").strip().casefold())
    if cleaned in _YES_WORDS:
        return True
    if cleaned in _NO_WORDS:
        return False
    return None


@dataclass
class ApprovalOutcome:
    approved: bool
    reason: str


def evaluate_action_approval(
    risk: RiskTier,
    *,
    spoken_answer: str = "",
    screen_confirm_fn: Callable[[], bool] | None = None,
    from_speaker_audio: bool = False,
) -> ApprovalOutcome:
    """Enforce background approval rules by risk tier.

    - ``BLOCKED``: always denied.
    - ``LOW``: allowed without extra confirmation.
    - ``MEDIUM``: requires spoken yes (``yes``/``haan``/``हाँ``); default deny.
    - ``HIGH``: requires spoken yes AND an on-screen confirmation. Audio from
      speakers/videos can NEVER authorize HIGH-risk actions.
    """
    if risk == "BLOCKED":
        return ApprovalOutcome(approved=False, reason="blocked by safety policy")
    if risk == "LOW":
        return ApprovalOutcome(approved=True, reason="low risk")

    if from_speaker_audio and risk == "HIGH":
        return ApprovalOutcome(
            approved=False,
            reason="speaker audio cannot authorize HIGH-risk actions",
        )

    voice_ok = parse_spoken_confirmation(spoken_answer)
    if voice_ok is not True:
        return ApprovalOutcome(approved=False, reason="spoken confirmation denied or timed out")

    if risk == "MEDIUM":
        return ApprovalOutcome(approved=True, reason="spoken confirmation granted")

    # HIGH requires both spoken confirmation AND explicit on-screen confirmation.
    if screen_confirm_fn is None:
        return ApprovalOutcome(
            approved=False,
            reason="HIGH-risk action requires on-screen confirmation",
        )
    try:
        screen_ok = bool(screen_confirm_fn())
    except Exception:
        screen_ok = False
    if not screen_ok:
        return ApprovalOutcome(approved=False, reason="on-screen confirmation denied")
    return ApprovalOutcome(approved=True, reason="spoken + on-screen confirmation granted")


def detect_optional_engines() -> dict[str, bool]:
    """Report availability of optional local audio/wake/tray dependencies."""
    return {
        name: importlib.util.find_spec(name) is not None
        for name in (
            "sounddevice",
            "webrtcvad",
            "openwakeword",
            "vosk",
            "faster_whisper",
            "pystray",
            "edge_tts",
            "pynput",
            "psutil",
        )
    }


def dispatch_command_local(
    text: str,
    *,
    port: int = 8000,
    approved: bool = False,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """POST *text* to the local-only ``127.0.0.1`` ``/v1/friday/command`` endpoint."""
    url = f"http://127.0.0.1:{int(port)}/v1/friday/command"
    poster = http_post or httpx.post
    resp = poster(url, json={"text": text, "approved": approved}, timeout=15.0)
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, dict) else {"matched": False}


class VoiceDaemonController:
    """State machine coordinating wake word, follow-up window, mute, and kill switch."""

    def __init__(
        self,
        *,
        wake_words: tuple[str, ...] = DEFAULT_WAKE_WORDS,
        wake_strictness: str = "normal",
        follow_up_seconds: float = 20.0,
        cooldown_seconds: float = 2.0,
        quiet_hours: str = "",
        start_paused: bool = False,
    ) -> None:
        self.wake_words = wake_words
        self.wake_strictness = wake_strictness
        self.follow_up_seconds = max(0.0, float(follow_up_seconds))
        self.quiet_hours = quiet_hours
        self.cooldown = WakeCooldown(cooldown_seconds)
        self._lock = threading.Lock()
        self._paused = bool(start_paused)
        self._speaking = False
        self._muted_until = 0.0
        self._follow_up_until = 0.0
        self._state: DaemonState = "paused" if start_paused else "listening"
        self.last_caption = ""

    @property
    def state(self) -> DaemonState:
        with self._lock:
            return self._state

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused

    def set_speaking(self, speaking: bool, *, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            self._speaking = speaking
            if speaking:
                self._state = "speaking"
            else:
                self._state = "paused" if self._paused else "listening"
                if not self._paused and self.follow_up_seconds > 0:
                    self._follow_up_until = ts + self.follow_up_seconds

    def is_muted(self, *, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        with self._lock:
            return self._paused or self._speaking or ts < self._muted_until

    def mute_for(self, seconds: float, *, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            self._muted_until = ts + max(0.0, seconds)
            self._state = "paused"

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            self._follow_up_until = 0.0
            self._state = "paused"

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._muted_until = 0.0
            self._state = "listening"

    def kill_switch(self) -> None:
        """Immediately halt actions, clear follow-up, and pause the daemon."""
        with self._lock:
            self._paused = True
            self._speaking = False
            self._follow_up_until = 0.0
            self._state = "paused"
            self.last_caption = "Stopped by kill switch."
        write_daemon_log("Kill switch triggered; daemon paused.", level="WARN")

    def in_follow_up(self, *, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        with self._lock:
            return not self._paused and ts < self._follow_up_until

    def handle_transcript(
        self,
        transcript: str,
        *,
        now: float | None = None,
        pause_after_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Process one transcribed segment without persisting non-wake audio/text."""
        ts = time.monotonic() if now is None else now
        if self._speaking:
            if is_interrupt_phrase(transcript):
                self.set_speaking(False, now=ts)
                return {"action": "interrupt"}
            return {"action": "ignored", "reason": "speaking_muted"}

        if self._paused or ts < self._muted_until:
            return {"action": "ignored", "reason": "paused_or_muted"}

        if is_in_quiet_hours(self.quiet_hours):
            return {"action": "ignored", "reason": "quiet_hours"}

        if is_sleep_phrase(transcript):
            self.pause()
            return {"action": "sleep"}

        if self.in_follow_up(now=ts):
            cleaned = (transcript or "").strip()
            if not cleaned:
                return {"action": "ignored", "reason": "empty"}
            self.last_caption = cleaned
            return {"action": "command", "command": cleaned, "via": "follow_up"}

        match = match_wake_word(
            transcript,
            wake_words=self.wake_words,
            strictness=self.wake_strictness,  # type: ignore[arg-type]
            pause_after_seconds=pause_after_seconds,
        )
        if not match.triggered:
            # Never log or persist non-wake transcripts for privacy.
            return {"action": "ignored", "reason": match.reason}

        if not self.cooldown.allow(now=ts):
            return {"action": "ignored", "reason": "cooldown"}

        if match.wake_only:
            with self._lock:
                self._follow_up_until = ts + self.follow_up_seconds
            return {"action": "wake_prompt", "reply": "Yes, sir?"}

        self.last_caption = match.command
        return {"action": "command", "command": match.command, "via": "wake_word"}


def check_resource_guard() -> str | None:
    """Return a warning message if CPU or RAM usage is high (requires psutil)."""
    try:
        import psutil

        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory().percent
        if cpu >= 85 or ram >= 90:
            return f"High resource usage detected (CPU {cpu:.0f}%, RAM {ram:.0f}%)."
    except Exception:
        return None
    return None


__all__ = [
    "ApprovalOutcome",
    "CHANNELS",
    "DaemonState",
    "EnergyVADGate",
    "FRAME_MS",
    "FRAME_SAMPLES",
    "MemoryRingBuffer",
    "RiskTier",
    "SAMPLE_RATE",
    "SingleInstanceLock",
    "VoiceDaemonController",
    "VoskResult",
    "VoskWakeDetector",
    "check_resource_guard",
    "compute_vad_threshold",
    "create_vosk_wake_detector",
    "daemon_lock_path",
    "daemon_log_path",
    "daemon_pid_path",
    "detect_optional_engines",
    "dispatch_command_local",
    "evaluate_action_approval",
    "generate_chime_pcm",
    "is_in_quiet_hours",
    "parse_spoken_confirmation",
    "read_daemon_logs",
    "resolve_input_device_info",
    "sanitize_log_line",
    "write_daemon_log",
]

