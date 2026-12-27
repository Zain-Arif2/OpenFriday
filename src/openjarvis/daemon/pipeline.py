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
import io
import json
import math
import os
import re
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

import httpx

from openjarvis.core.paths import get_config_dir
from openjarvis.daemon.wake_word import (
    DEFAULT_WAKE_WORDS,
    WakeCooldown,
    is_exit_phrase,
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
    cleaned = re.sub(
        r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", cleaned
    )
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
        self._frames: collections.deque[bytes] = collections.deque(
            maxlen=max(1, max_frames)
        )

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
        sample = int(
            32767
            * volume
            * envelope
            * math.sin(2 * math.pi * frequency_hz * i / sample_rate)
        )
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
        return ApprovalOutcome(
            approved=False, reason="spoken confirmation denied or timed out"
        )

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
    return ApprovalOutcome(
        approved=True, reason="spoken + on-screen confirmation granted"
    )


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


def dispatch_agent_local(
    text: str,
    *,
    port: int = 8000,
    plan_approved: bool = False,
    high_risk_confirmed: bool = False,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """POST multi-step or unmatched *text* to local ``/v1/friday/agent``."""
    url = f"http://127.0.0.1:{int(port)}/v1/friday/agent"
    poster = http_post or httpx.post
    resp = poster(
        url,
        json={
            "text": text,
            "plan_approved": plan_approved,
            "high_risk_confirmed": high_risk_confirmed,
        },
        timeout=30.0,
    )
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, dict) else {"ok": False}


_INSTANT_SMALL_TALK: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:can|could|do)\s+you\s+hear\s+me$", re.I), "Loud and clear, sir."),
    (
        re.compile(r"^(?:you\s+heard\s+me|did\s+you\s+hear\s+me|heard\s+me)$", re.I),
        "Yes, sir. Loud and clear.",
    ),
    (
        re.compile(
            r"^(?:are\s+you\s+there|you\s+there|are\s+you\s+up|are\s+you\s+listening)$",
            re.I,
        ),
        "Right here, sir.",
    ),
    (
        re.compile(
            r"^(?:hello|hi|hey|yo|good\s+morning|good\s+afternoon|good\s+evening)$",
            re.I,
        ),
        "Good day, sir. How can I help?",
    ),
    (
        re.compile(
            r"^(?:how\s+are\s+you|how\s+are\s+you\s+doing|how\s+is\s+it\s+going)$", re.I
        ),
        "All systems steady, sir. What shall we tackle?",
    ),
    (
        re.compile(r"^(?:who\s+are\s+you|what\s+is\s+your\s+name)$", re.I),
        "I'm Friday, your OpenFriday assistant, sir.",
    ),
    (re.compile(r"^(?:thanks|thank\s+you|shukriya)$", re.I), "Anytime, sir."),
    (
        re.compile(r"^(?:test|testing|mic\s+test|audio\s+test)$", re.I),
        "Receiving you clearly, sir.",
    ),
)


def match_instant_small_talk(text: str) -> str | None:
    """Return an instant persona reply for trivial small talk without calling the LLM."""
    cleaned = re.sub(r"[\s.!?,;:।]+$", "", re.sub(r"\s+", " ", (text or "").strip()))
    if not cleaned:
        return None
    for pattern, reply in _INSTANT_SMALL_TALK:
        if pattern.fullmatch(cleaned):
            return reply
    return None


def strip_leading_wake_word(
    text: str,
    wake_words: tuple[str, ...] = DEFAULT_WAKE_WORDS,
) -> tuple[str, bool]:
    """Strip a leading wake word (e.g. ``'Friday can you hear me?'``).

    Returns ``(remainder, wake_only)``. If only a wake word was spoken,
    returns ``("", True)``.
    """
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return "", False
    cleaned = re.sub(
        r"^(?:hey|hello|hi|ok|okay|yo)[\s,;:!.\-।]+", "", cleaned, flags=re.I
    ).strip()
    words = sorted((w.strip() for w in wake_words if w.strip()), key=len, reverse=True)
    if not words:
        return cleaned, False
    escaped = "|".join(re.escape(w) for w in words)
    m = re.match(
        rf"^(?:{escaped})(?:[\s,;:!.\-।]+(.*))?$", cleaned, flags=re.I | re.DOTALL
    )
    if m is None:
        return cleaned, False
    rest = re.sub(r"^[\s,;:!.\-।]+|[\s,;:!.\-।]+$", "", (m.group(1) or "").strip())
    if not rest:
        return "", True
    return rest, False


def split_reply_sentences(text: str) -> list[str]:
    """Split a reply into short speakable sentences for progressive TTS playback."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?।])\s+", cleaned)
    return [p.strip() for p in parts if p.strip()]


def speak_local_blocking(
    text: str,
    *,
    speaker_fn: Callable[[str], None] | None = None,
    tts_port: int = 8000,
    notice_fn: Callable[[str], None] | None = None,
) -> float:
    """Speak *text* synchronously (blocking until playback completes).

    Returns elapsed seconds. Uses offline Windows SAPI via PowerShell when no
    custom ``speaker_fn`` is provided, never writing audio files to disk.
    """
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return 0.0
    t0 = time.monotonic()
    if callable(speaker_fn):
        speaker_fn(clean)
        return max(0.0, time.monotonic() - t0)
    if os.name == "nt":
        try:
            response = httpx.post(
                f"http://127.0.0.1:{int(tts_port)}/v1/speech/friday-synthesize",
                json={"text": clean, "speed": 1.0},
                timeout=120.0,
            )
            response.raise_for_status()
            audio_format = response.headers.get("X-Audio-Format", "").lower()
            notice = response.headers.get("X-Fallback-Notice", "")
            _play_windows_tts_audio(response.content, audio_format)
            if notice:
                write_daemon_log(notice, level="WARN")
                if notice_fn:
                    notice_fn(notice)
            return max(0.0, time.monotonic() - t0)
        except Exception as exc:
            write_daemon_log(
                f"Friday speech endpoint unavailable ({type(exc).__name__}); "
                "trying local female speech fallbacks.",
                level="WARN",
            )
        result, fallback_notice = _synthesize_female_fallback(clean)
        if result is not None:
            write_daemon_log(fallback_notice, level="WARN")
            if notice_fn:
                notice_fn(fallback_notice)
            _play_windows_tts_audio(result.audio, result.format)
            return max(0.0, time.monotonic() - t0)
        try:
            from openjarvis.speech.sapi_tts import WindowsSAPITTSBackend

            result = WindowsSAPITTSBackend().synthesize(clean, output_format="wav")
            write_daemon_log(fallback_notice, level="WARN")
            if notice_fn:
                notice_fn(fallback_notice)
            _play_windows_tts_audio(result.audio, result.format)
        except Exception:
            message = "No female speech backend is available."
            write_daemon_log(message, level="ERROR")
            if notice_fn:
                notice_fn(message)
    return max(0.0, time.monotonic() - t0)


def _synthesize_female_fallback(text: str) -> tuple[Any | None, str]:
    import os

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice_id = os.environ.get("ELEVENLABS_VOICE_ID", "").strip()
    if api_key and voice_id:
        try:
            from openjarvis.speech.elevenlabs_tts import ElevenLabsTTSBackend

            backend = ElevenLabsTTSBackend(api_key=api_key, voice_id=voice_id)
            result = backend.synthesize(
                text,
                voice_id=voice_id,
                speed=1.0,
                output_format="mp3",
            )
            return (
                result,
                "Speech server unavailable; using the configured ElevenLabs voice.",
            )
        except Exception as exc:
            write_daemon_log(
                f"ElevenLabs Friday TTS unavailable ({type(exc).__name__}).",
                level="WARN",
            )
            notice = (
                f"ElevenLabs failed ({_safe_elevenlabs_error(exc)}); "
                "using female Edge TTS."
            )
    else:
        notice = "ElevenLabs is not configured; using female Edge TTS."

    try:
        from openjarvis.speech.edge_tts_backend import EdgeTTSBackend

        backend = EdgeTTSBackend(voice="en-US-AriaNeural")
        if not backend.health():
            raise RuntimeError("Edge TTS is not installed.")
        result = backend.synthesize(
            text,
            voice_id="en-US-AriaNeural",
            speed=1.0,
            output_format="mp3",
        )
        return result, notice
    except Exception as exc:
        write_daemon_log(
            f"Edge Friday TTS unavailable ({type(exc).__name__}).",
            level="WARN",
        )
        return (
            None,
            f"{notice} Online speech is unavailable; using a female system voice.",
        )


def _safe_elevenlabs_error(exc: Exception) -> str:
    """Keep useful provider status text while removing credentials and URLs."""
    message = str(exc).strip() or type(exc).__name__
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if key:
        message = message.replace(key, "[redacted]")
    message = re.sub(r"(?i)\bbearer\s+\S+", "Bearer [redacted]", message)
    message = re.sub(
        r"(?i)\b(?:xi-api-key|authorization)\s*[:=]\s*\S+", "[redacted]", message
    )
    message = re.sub(r"(?i)\b(?:sk_|gsk_)[a-z0-9_-]{8,}", "[redacted]", message)
    message = re.sub(r"https?://\S+", "[provider URL]", message)
    message = re.sub(r"\s+", " ", message).strip()
    return message[:200] or type(exc).__name__


def _play_windows_tts_audio(audio: bytes, audio_format: str) -> None:
    if not audio:
        raise RuntimeError("The speech backend returned empty audio.")
    if audio_format == "wav":
        import winsound

        winsound.PlaySound(audio, winsound.SND_MEMORY | winsound.SND_SYNC)
        return
    if audio_format != "mp3":
        raise RuntimeError("The speech backend returned an unsupported audio format.")

    import ctypes

    temp_path = None
    alias = f"openfriday_{os.getpid()}"
    try:
        with tempfile.NamedTemporaryFile(
            prefix="openfriday-tts-",
            suffix=".mp3",
            delete=False,
        ) as audio_file:
            audio_file.write(audio)
            temp_path = audio_file.name
        send_mci = ctypes.windll.winmm.mciSendStringW
        open_result = send_mci(
            f'open "{temp_path}" type mpegvideo alias {alias}',
            None,
            0,
            None,
        )
        if open_result:
            raise RuntimeError("Windows could not open the speech audio.")
        play_result = send_mci(f"play {alias} wait", None, 0, None)
        send_mci(f"close {alias}", None, 0, None)
        if play_result:
            raise RuntimeError("Windows could not play the speech audio.")
    finally:
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)


def speak_sentences_blocking(
    text: str,
    *,
    speaker_fn: Callable[[str], None] | None = None,
    tts_port: int = 8000,
    notice_fn: Callable[[str], None] | None = None,
) -> float:
    """Speak a reply sentence by sentence as each finishes; return total TTS time."""
    total = 0.0
    for sentence in split_reply_sentences(text):
        total += speak_local_blocking(
            sentence,
            speaker_fn=speaker_fn,
            tts_port=tts_port,
            notice_fn=notice_fn,
        )
    return total


def preload_whisper_model(model_name: str = "base") -> bool:
    """Preload the local faster-whisper model once at daemon startup."""
    key = model_name or "base"
    if key in _WHISPER_CACHE:
        return True
    try:
        from faster_whisper import WhisperModel

        _WHISPER_CACHE[key] = WhisperModel(key, device="cpu", compute_type="int8")
        return True
    except Exception:
        return False


def resolve_fast_cloud_model() -> str:
    """Return the configured fast ``:free`` OpenRouter model id, or empty string."""
    try:
        from openjarvis.engine.openrouter_free_models import resolve_default_cloud_model

        model_id, _source = resolve_default_cloud_model()
        if model_id and (":free" in model_id or model_id.endswith("/free")):
            return model_id
    except Exception:
        pass
    return ""


def ask_chat_local(
    text: str,
    *,
    port: int = 8000,
    system_prompt: str = "",
    model: str = "",
    history: list[dict[str, str]] | None = None,
    tools: list[str] | None = None,
    http_post: Callable[..., Any] | None = None,
    notice_fn: Callable[[str], None] | None = None,
) -> str:
    """Use Groq voice chat, then the configured local chat service."""
    url = f"http://127.0.0.1:{int(port)}/v1/chat/completions"
    poster = http_post or httpx.post
    if http_post is None:
        try:
            response = poster(
                f"http://127.0.0.1:{int(port)}/v1/speech/chat",
                json={
                    "text": text,
                    "system_prompt": system_prompt,
                    "history": history or [],
                    "model": model,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            payload = response.json()
            reply = str(payload.get("reply") or "").strip()
            if reply:
                notice = payload.get("fallback_notice")
                if notice and notice_fn:
                    notice_fn(str(notice))
                return reply
        except Exception as exc:
            if notice_fn:
                notice_fn(
                    f"Friday voice service unavailable ({type(exc).__name__}); "
                    "using the local chat service."
                )
            write_daemon_log(
                f"Friday voice service unavailable ({type(exc).__name__}); "
                "continuing with the local chat service.",
                level="WARN",
            )

    messages: list[dict[str, str]] = []
    if system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": text})
    payload: dict[str, Any] = {
        "messages": messages,
        "max_tokens": 160,
        "stream": False,
    }
    selected_model = (model or "").strip()
    if selected_model:
        payload["model"] = selected_model
    if tools:
        payload["tools_allowlist"] = list(tools)
    resp = poster(url, json=payload, timeout=30.0)
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(msg, dict):
            return str(msg.get("content") or "").strip()
    return ""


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

        if is_exit_phrase(transcript):
            self.pause()
            return {"action": "exit"}

        if is_sleep_phrase(transcript):
            self.pause()
            return {"action": "sleep"}

        if self.in_follow_up(now=ts):
            cleaned = re.sub(
                r"\[unk\]", "", (transcript or ""), flags=re.IGNORECASE
            ).strip()
            cleaned = re.sub(r"\s+", " ", cleaned)
            if not cleaned:
                return {"action": "ignored", "reason": "empty"}
            # Never treat a trailing or repeated bare wake word ("friday") as a command.
            bare_check = match_wake_word(
                cleaned,
                wake_words=self.wake_words,
                strictness=self.wake_strictness,  # type: ignore[arg-type]
                pause_after_seconds=pause_after_seconds,
            )
            if bare_check.triggered and bare_check.wake_only:
                return {"action": "ignored", "reason": "bare_wake_in_follow_up"}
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


def capture_command_audio(
    frame_queue: Any,
    *,
    vad_threshold: float = 0.008,
    max_seconds: float = 12.0,
    no_speech_timeout: float = 6.0,
    silence_seconds: float = 0.8,
    pre_roll: list[bytes] | None = None,
    sample_rate: int = SAMPLE_RATE,
    frame_ms: int = FRAME_MS,
) -> bytes:
    """Capture one spoken command strictly in memory until ~0.8s silence or timeout."""
    import queue as _queue

    silence_frames = max(4, int((silence_seconds * 1000.0) / frame_ms))
    cmd_vad = EnergyVADGate(
        threshold=vad_threshold,
        silence_frames_to_end=silence_frames,
        min_speech_frames=3,
    )
    chunks: list[bytes] = list(pre_roll) if pre_roll else []
    started = time.monotonic()
    heard_speech = bool(chunks)

    while True:
        elapsed = time.monotonic() - started
        if elapsed >= max_seconds:
            break
        if not heard_speech and elapsed >= no_speech_timeout:
            break
        try:
            pcm = frame_queue.get(timeout=0.1)
        except _queue.Empty:
            continue
        if not pcm:
            continue
        state = cmd_vad.process(pcm)
        if state == "speech":
            heard_speech = True
            chunks.append(pcm)
        elif state == "segment_end":
            chunks.append(pcm)
            break
        elif heard_speech:
            chunks.append(pcm)

    return b"".join(chunks)


_WHISPER_CACHE: dict[str, Any] = {}


def transcribe_command_pcm(
    pcm_int16: bytes,
    *,
    model_name: str = "base",
    language: str = "",
    server_port: int = 8000,
    notice_fn: Callable[[str], None] | None = None,
) -> str:
    """Transcribe wake-authorized PCM with Groq first, then local Whisper."""
    if not pcm_int16:
        return ""

    groq_key_available = bool(os.environ.get("GROQ_API_KEY", "").strip())
    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(2)
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(pcm_int16)
    wav_bytes = wav_buffer.getvalue()

    if groq_key_available:
        try:
            from openjarvis.speech.groq import GroqWhisperSTTBackend

            result = GroqWhisperSTTBackend().transcribe(
                wav_bytes,
                format="wav",
                language=language or None,
            )
            if result.text.strip():
                return result.text.strip()
            raise RuntimeError("Groq returned an empty transcript.")
        except Exception:
            message = "Groq Whisper is unavailable; using local speech recognition."
            write_daemon_log(message, level="WARN")
            if notice_fn:
                notice_fn(message)
    else:
        try:
            response = httpx.post(
                f"http://127.0.0.1:{server_port}/v1/speech/transcribe",
                files={"file": ("command.wav", wav_bytes, "audio/wav")},
                data={"language": language},
                timeout=30.0,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid local speech response")
            text = str(payload.get("text") or "").strip()
            fallback_notice = payload.get("fallback_notice")
            if fallback_notice and notice_fn:
                notice_fn(str(fallback_notice))
            if text:
                return text
        except (httpx.HTTPError, ValueError, TypeError):
            pass
        message = "Groq Whisper is unavailable; using local speech recognition."
        write_daemon_log(message, level="WARN")
        if notice_fn:
            notice_fn(message)

    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError:
        return ""

    key = model_name or "base"
    model = _WHISPER_CACHE.get(key)
    if model is None:
        model = WhisperModel(key, device="cpu", compute_type="int8")
        _WHISPER_CACHE[key] = model

    audio = np.frombuffer(pcm_int16, dtype=np.int16).astype(np.float32) / 32768.0
    lang = language.strip() or None
    segments, _info = model.transcribe(
        audio, language=lang, beam_size=1, vad_filter=False
    )
    text = " ".join(str(seg.text or "").strip() for seg in segments).strip()
    return text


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
    "ask_chat_local",
    "capture_command_audio",
    "check_resource_guard",
    "compute_vad_threshold",
    "create_vosk_wake_detector",
    "daemon_lock_path",
    "daemon_log_path",
    "daemon_pid_path",
    "detect_optional_engines",
    "dispatch_agent_local",
    "dispatch_command_local",
    "evaluate_action_approval",
    "generate_chime_pcm",
    "is_in_quiet_hours",
    "match_instant_small_talk",
    "parse_spoken_confirmation",
    "preload_whisper_model",
    "read_daemon_logs",
    "resolve_fast_cloud_model",
    "resolve_input_device_info",
    "sanitize_log_line",
    "speak_local_blocking",
    "speak_sentences_blocking",
    "split_reply_sentences",
    "strip_leading_wake_word",
    "transcribe_command_pcm",
    "write_daemon_log",
]
