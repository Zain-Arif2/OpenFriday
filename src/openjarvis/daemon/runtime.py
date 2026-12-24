"""Background service state and single-voice floor arbitration for OpenFriday.

Guarantees:
- One PID file, one tray icon, one sanitized log, one process.
- Immediately releases mic on voice_off / pause_all / stop.
- Persists lightweight live status to ``get_config_dir() / "daemon_state.json"``
  so ``friday daemon status`` and ``GET /v1/daemon/status`` share exact truth.
- Single-voice floor lock ensures /friday page and daemon never speak or act
  at the same time (with automatic TTL expiry if a client closes abruptly).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from openjarvis.core.paths import get_config_dir
from openjarvis.daemon.pipeline import VoiceDaemonController, write_daemon_log
from openjarvis.daemon.wake_word import detector_for_wake_word

DEFAULT_VOICE_FLOOR_TTL_SECONDS = 15.0


def daemon_state_path() -> Path:
    return get_config_dir() / "daemon_state.json"


def current_ram_mb() -> float | None:
    """Return current process RSS in MB if psutil is available."""
    try:
        import psutil

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)
    except Exception:
        return None


def write_daemon_state(state: dict[str, Any]) -> None:
    try:
        path = daemon_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


def read_daemon_state() -> dict[str, Any]:
    path = daemon_state_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class UnifiedDaemonService:
    """Coordinates the background voice pipeline in one process."""

    def __init__(
        self,
        *,
        voice: VoiceDaemonController,
        mic_stop_fn: Callable[[], None] | None = None,
        mic_start_fn: Callable[[], None] | None = None,
    ) -> None:
        self.voice = voice
        self._mic_stop_fn = mic_stop_fn
        self._mic_start_fn = mic_start_fn
        self.started_at = time.time()
        self._persist_state()

    def set_voice_enabled(self, enabled: bool) -> dict[str, Any]:
        if enabled:
            self.voice.resume()
            if callable(self._mic_start_fn):
                self._mic_start_fn()
            write_daemon_log("Voice pipeline resumed.")
        else:
            self.voice.pause()
            if callable(self._mic_stop_fn):
                self._mic_stop_fn()
            write_daemon_log("Voice pipeline paused (mic released).")
        return self._persist_state()

    def pause_all(self) -> dict[str, Any]:
        """Immediately pause voice and release the microphone."""
        self.voice.pause()
        if callable(self._mic_stop_fn):
            self._mic_stop_fn()
        write_daemon_log("Pause all triggered (mic released).")
        return self._persist_state()

    def shutdown(self) -> None:
        self.pause_all()
        state = self.snapshot()
        state["running"] = False
        write_daemon_state(state)

    def snapshot(self) -> dict[str, Any]:
        words = list(self.voice.wake_words)
        return {
            "running": True,
            "pid": os.getpid(),
            "started_at": self.started_at,
            "uptime_seconds": max(0, int(time.time() - self.started_at)),
            "voice_state": "paused" if self.voice.paused else "listening",
            "wake_words": words,
            "detectors": {w: detector_for_wake_word(w) for w in words},
            "ram_mb": current_ram_mb(),
        }

    def _persist_state(self) -> dict[str, Any]:
        snap = self.snapshot()
        write_daemon_state(snap)
        return snap


def active_voice_floor_owner(
    state: dict[str, Any] | None = None,
    *,
    now: float | None = None,
) -> str:
    """Return active floor owner (``'page'`` | ``'daemon'`` | ``'none'``) honoring TTL."""
    st = state if state is not None else read_daemon_state()
    owner = str(st.get("voice_floor_owner") or "none").strip().lower()
    until = float(st.get("voice_floor_until") or 0.0)
    ts = time.time() if now is None else now
    if owner in {"page", "daemon"} and ts < until:
        return owner
    return "none"


def claim_voice_floor(
    owner: str,
    *,
    ttl_seconds: float = DEFAULT_VOICE_FLOOR_TTL_SECONDS,
    now: float | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Claim the single-voice floor so page and daemon never answer together."""
    req_owner = owner.strip().lower()
    ts = time.time() if now is None else now
    st = read_daemon_state()
    current = active_voice_floor_owner(st, now=ts)
    if current != "none" and current != req_owner:
        return False, st
    st["voice_floor_owner"] = req_owner
    st["voice_floor_until"] = ts + max(2.0, float(ttl_seconds))
    write_daemon_state(st)
    return True, st


def release_voice_floor(owner: str) -> dict[str, Any]:
    """Release the voice floor if currently held by *owner*."""
    req_owner = owner.strip().lower()
    st = read_daemon_state()
    if str(st.get("voice_floor_owner") or "").strip().lower() == req_owner:
        st["voice_floor_owner"] = "none"
        st["voice_floor_until"] = 0.0
        write_daemon_state(st)
    return st


def is_voice_floor_held_by(owner: str, *, now: float | None = None) -> bool:
    """Return True if *owner* currently holds an unexpired voice floor lease."""
    return active_voice_floor_owner(now=now) == owner.strip().lower()


__all__ = [
    "DEFAULT_VOICE_FLOOR_TTL_SECONDS",
    "UnifiedDaemonService",
    "active_voice_floor_owner",
    "claim_voice_floor",
    "current_ram_mb",
    "daemon_state_path",
    "is_voice_floor_held_by",
    "read_daemon_state",
    "release_voice_floor",
    "write_daemon_state",
]
