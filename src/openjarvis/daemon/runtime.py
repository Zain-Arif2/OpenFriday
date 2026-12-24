"""Single-process unified background service for OpenFriday voice + gestures.

Guarantees:
- One PID file, one tray icon, one sanitized log, one process.
- Lazy-loads gesture worker/MediaPipe only when gestures are enabled.
- Immediately releases mic and camera on pause_all, gestures_off, or stop.
- Persists lightweight live status to ``get_config_dir() / "daemon_state.json"``
  so ``friday daemon status`` and ``GET /v1/daemon/status`` share exact truth.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from openjarvis.core.paths import get_config_dir
from openjarvis.daemon.gestures import CameraArbitrationLock, DaemonGestureWorker
from openjarvis.daemon.pipeline import VoiceDaemonController, write_daemon_log
from openjarvis.daemon.wake_word import detector_for_wake_word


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
    """Coordinates voice pipeline and lazy-loaded gesture worker in one process."""

    def __init__(
        self,
        *,
        voice: VoiceDaemonController,
        arbitration: CameraArbitrationLock | None = None,
        gesture_worker_factory: Callable[[], DaemonGestureWorker] | None = None,
        mic_stop_fn: Callable[[], None] | None = None,
        mic_start_fn: Callable[[], None] | None = None,
        gestures_enabled_initial: bool = False,
    ) -> None:
        self.voice = voice
        self.arbitration = arbitration or CameraArbitrationLock()
        self._gesture_worker_factory = gesture_worker_factory
        self._gesture_worker: DaemonGestureWorker | None = None
        self._mic_stop_fn = mic_stop_fn
        self._mic_start_fn = mic_start_fn
        self.started_at = time.time()
        self.gestures_enabled = False
        if gestures_enabled_initial:
            self.set_gestures_enabled(True)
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

    def set_gestures_enabled(self, enabled: bool) -> tuple[bool, str, dict[str, Any]]:
        if not enabled:
            if self._gesture_worker is not None:
                self._gesture_worker.stop()
                self._gesture_worker = None
            self.gestures_enabled = False
            write_daemon_log("Gestures disabled (camera released).")
            return True, "gestures disabled", self._persist_state()

        # Lazy-load gesture worker only when enabled.
        if self._gesture_worker is None:
            if callable(self._gesture_worker_factory):
                worker = self._gesture_worker_factory()
            else:
                worker = DaemonGestureWorker(arbitration=self.arbitration)
            ok, msg = worker.start()
            if not ok:
                write_daemon_log(f"Gestures could not start: {msg}", level="WARN")
                return False, msg, self._persist_state()
            self._gesture_worker = worker
        self.gestures_enabled = True
        write_daemon_log("Gestures enabled (daemon owns camera).")
        return True, "gestures enabled", self._persist_state()

    def pause_all(self) -> dict[str, Any]:
        """Immediately release both microphone and camera."""
        self.voice.pause()
        if callable(self._mic_stop_fn):
            self._mic_stop_fn()
        if self._gesture_worker is not None:
            self._gesture_worker.stop()
            self._gesture_worker = None
        self.gestures_enabled = False
        write_daemon_log("Pause all triggered (mic and camera released).")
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
            "gestures_enabled": self.gestures_enabled,
            "camera_owner": self.arbitration.owner or "none",
            "wake_words": words,
            "detectors": {w: detector_for_wake_word(w) for w in words},
            "ram_mb": current_ram_mb(),
        }

    def _persist_state(self) -> dict[str, Any]:
        snap = self.snapshot()
        write_daemon_state(snap)
        return snap


__all__ = [
    "UnifiedDaemonService",
    "current_ram_mb",
    "daemon_state_path",
    "read_daemon_state",
    "write_daemon_state",
]

