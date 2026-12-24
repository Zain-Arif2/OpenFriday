"""Daemon-side background hand gesture control (local-only, OFF by default).

Privacy and safety guarantees:
- Camera is OFF by default and requires explicit opt-in.
- Frames are processed strictly in memory; never saved, uploaded, or logged.
- Camera handle is released immediately on toggle-off, pause, quit, or crash.
- Zero network calls; MediaPipe (Apache-2.0) and OpenCV are optional extras.
- Window CLOSE is never triggered by gesture; pointer control requires
  ``desktop_level >= 2``, active controlling banner, and non-sensitive window.
- Fist (0.4s hold) triggers kill switch and disables gestures for the session.
"""

from __future__ import annotations

import importlib.util
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal

from openjarvis.tools.gesture_pointer import GesturePointerGuard, is_sensitive_window

GestureName = Literal[
    "none",
    "open_palm",
    "point",
    "pinch",
    "fist",
    "thumbs_up",
    "thumbs_down",
    "peace",
    "swipe_left",
    "swipe_right",
    "swipe_up",
    "swipe_down",
    "two_finger_up",
    "two_finger_down",
]

CameraOwner = Literal["daemon", "browser"]

DEFAULT_GESTURE_ACTION_MAP: dict[str, str] = {
    "open_palm": "activate",
    "fist": "kill_switch",
    "swipe_down": "minimize_active_window",
    "swipe_up": "maximize_restore_active_window",
    "swipe_left": "prev_window",
    "swipe_right": "next_window",
    "two_finger_up": "scroll_up",
    "two_finger_down": "scroll_down",
    "point": "move_pointer",
    "pinch": "click",
    "peace": "toggle_friday_details",
    "thumbs_up": "approve_low_medium",
    "thumbs_down": "deny_low_medium",
}

OPTIONAL_GESTURE_INSTALL_HINT = (
    "Optional packages missing. Install with: uv pip install opencv-python mediapipe"
)


def detect_gesture_backends() -> dict[str, bool]:
    """Check whether optional OpenCV and MediaPipe packages are installed."""
    return {
        "cv2": importlib.util.find_spec("cv2") is not None,
        "mediapipe": importlib.util.find_spec("mediapipe") is not None,
    }


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _xy(lm: Any) -> tuple[float, float]:
    if isinstance(lm, dict):
        return float(lm["x"]), float(lm["y"])
    return float(lm[0]), float(lm[1])


def _is_extended(pts: list[tuple[float, float]], tip: int, pip: int) -> bool:
    wrist = pts[0]
    return _dist(pts[tip], wrist) > _dist(pts[pip], wrist) * 1.12


def classify_hand_gesture(landmarks: list[Any]) -> GestureName:
    """Classify 21 normalized hand landmarks (mirrors frontend/src/lib/gestures.ts)."""
    if not landmarks or len(landmarks) < 21:
        return "none"
    pts = [_xy(lm) for lm in landmarks]
    wrist = pts[0]
    thumb_tip, thumb_ip, thumb_mcp = pts[4], pts[3], pts[2]
    index_tip = pts[8]

    index_ext = _is_extended(pts, 8, 6)
    middle_ext = _is_extended(pts, 12, 10)
    ring_ext = _is_extended(pts, 16, 14)
    pinky_ext = _is_extended(pts, 20, 18)

    hand_scale = max(0.05, _dist(wrist, pts[9]))
    pinch_dist = _dist(thumb_tip, index_tip) / hand_scale

    if pinch_dist < 0.35 and middle_ext:
        return "pinch"
    if index_ext and middle_ext and ring_ext and pinky_ext:
        return "open_palm"
    if index_ext and middle_ext and not ring_ext and not pinky_ext:
        return "peace"
    if index_ext and not middle_ext and not ring_ext and not pinky_ext:
        return "point"
    if not index_ext and not middle_ext and not ring_ext and not pinky_ext:
        thumb_ext = _dist(thumb_tip, pts[5]) / hand_scale > 0.55
        if thumb_ext:
            dy = thumb_tip[1] - thumb_mcp[1]
            if dy < -0.18 * hand_scale and thumb_tip[1] < thumb_ip[1]:
                return "thumbs_up"
            if dy > 0.18 * hand_scale and thumb_tip[1] > thumb_ip[1]:
                return "thumbs_down"
        return "fist"
    return "none"


def mirror_point(pt: tuple[float, float]) -> tuple[float, float]:
    """Mirror normalized X coordinate so hand right == cursor right."""
    return (min(1.0, max(0.0, 1.0 - pt[0])), min(1.0, max(0.0, pt[1])))


class ExponentialSmoother:
    """Simple 2D exponential moving average filter for cursor smoothing."""

    def __init__(self, alpha: float = 0.35) -> None:
        self._alpha = min(1.0, max(0.05, float(alpha)))
        self._current: tuple[float, float] | None = None

    def next(self, pt: tuple[float, float]) -> tuple[float, float]:
        if self._current is None:
            self._current = (float(pt[0]), float(pt[1]))
            return self._current
        cx, cy = self._current
        nx = cx + self._alpha * (pt[0] - cx)
        ny = cy + self._alpha * (pt[1] - cy)
        self._current = (nx, ny)
        return self._current

    def reset(self) -> None:
        self._current = None


class SwipeDetector:
    """Trajectory detector for horizontal/vertical swipes and two-finger scroll."""

    def __init__(
        self,
        *,
        min_distance: float = 0.22,
        max_window_ms: float = 500.0,
        cooldown_ms: float = 700.0,
    ) -> None:
        self.min_distance = float(min_distance)
        self.max_window_ms = float(max_window_ms)
        self.cooldown_ms = float(cooldown_ms)
        self._history: list[tuple[float, float, float]] = []
        self._last_swipe_ms = -1e9

    def push(
        self,
        pt: tuple[float, float],
        now_ms: float,
        *,
        two_finger: bool = False,
    ) -> GestureName | None:
        self._history.append((pt[0], pt[1], now_ms))
        self._history = [item for item in self._history if (now_ms - item[2]) <= self.max_window_ms]
        if len(self._history) < 2 or (now_ms - self._last_swipe_ms) < self.cooldown_ms:
            return None
        x0, y0, _ = self._history[0]
        x1, y1, _ = self._history[-1]
        dx = x1 - x0
        dy = y1 - y0
        if not two_finger and abs(dx) >= self.min_distance and abs(dx) > abs(dy) * 1.4:
            self._last_swipe_ms = now_ms
            self._history.clear()
            return "swipe_right" if dx > 0 else "swipe_left"
        if abs(dy) >= self.min_distance and abs(dy) > abs(dx) * 1.4:
            self._last_swipe_ms = now_ms
            self._history.clear()
            if two_finger:
                return "two_finger_down" if dy > 0 else "two_finger_up"
            return "swipe_down" if dy > 0 else "swipe_up"
        return None


class FpsGovernor:
    """Adaptive FPS throttle: 15 fps -> 10 fps under load -> 5 fps when idle."""

    def __init__(
        self,
        *,
        target_fps: int = 15,
        budget_ms: float = 45.0,
        idle_after_seconds: float = 3.0,
    ) -> None:
        self._base_fps = max(5, min(20, int(target_fps)))
        self._current_fps = self._base_fps
        self._budget_ms = float(budget_ms)
        self._idle_after_ms = max(500.0, float(idle_after_seconds) * 1000.0)
        self._slow_frames = 0
        self._last_frame_ms = -1e9
        self._last_hand_ms = 0.0
        self._reduced_for_load = False

    @property
    def current_fps(self) -> int:
        return self._current_fps

    def should_process(self, now_ms: float) -> bool:
        interval = 1000.0 / self._current_fps
        if (now_ms - self._last_frame_ms) < interval:
            return False
        self._last_frame_ms = now_ms
        return True

    def record_frame(self, duration_ms: float, *, hand_detected: bool, now_ms: float) -> None:
        if hand_detected:
            self._last_hand_ms = now_ms
            if not self._reduced_for_load:
                self._current_fps = self._base_fps
        if duration_ms > self._budget_ms:
            self._slow_frames += 1
            if self._slow_frames >= 5:
                self._reduced_for_load = True
                self._current_fps = min(self._current_fps, 10)
        else:
            self._slow_frames = 0
        if not hand_detected and (now_ms - self._last_hand_ms) >= self._idle_after_ms:
            self._current_fps = 5


class CameraArbitrationLock:
    """Ensure only one owner (daemon or browser) holds the webcam at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: CameraOwner | None = None

    @property
    def owner(self) -> CameraOwner | None:
        with self._lock:
            return self._owner

    def acquire(self, owner: CameraOwner) -> tuple[bool, str]:
        with self._lock:
            if self._owner is None or self._owner == owner:
                self._owner = owner
                return True, f"camera acquired by {owner}"
            return (
                False,
                f"camera is busy (held by {self._owner}); disable {self._owner} gestures first",
            )

    def release(self, owner: CameraOwner) -> None:
        with self._lock:
            if self._owner == owner:
                self._owner = None


_GLOBAL_CAMERA_LOCK = CameraArbitrationLock()


def get_camera_owner() -> CameraOwner | None:
    return _GLOBAL_CAMERA_LOCK.owner


@dataclass(frozen=True, slots=True)
class GestureActionOutcome:
    executed: bool
    action: str
    reason: str


class DaemonGestureState:
    """Activation (1s open palm -> 20s window), hold/debounce, and kill switch."""

    def __init__(
        self,
        *,
        activation_seconds: float = 20.0,
        activate_hold_ms: float = 1000.0,
        fist_hold_ms: float = 400.0,
        action_cooldown_ms: float = 600.0,
    ) -> None:
        self.active = False
        self.killed = False
        self._activation_ms = max(1000.0, float(activation_seconds) * 1000.0)
        self._activate_hold_ms = float(activate_hold_ms)
        self._fist_hold_ms = float(fist_hold_ms)
        self._cooldown_ms = float(action_cooldown_ms)
        self._last_activity_ms = -1e9
        self._held: GestureName = "none"
        self._hold_start_ms = 0.0
        self._fired = False
        self._last_trigger_ms = -1e9

    def update(self, gesture: GestureName, now_ms: float) -> str | None:
        if self.active and (now_ms - self._last_activity_ms) > self._activation_ms:
            self.active = False
        if gesture != self._held:
            self._held = gesture
            self._hold_start_ms = now_ms
            self._fired = False
        if gesture == "none" or self.killed:
            return None
        elapsed = now_ms - self._hold_start_ms

        if gesture == "fist":
            if elapsed >= self._fist_hold_ms and not self._fired:
                self._fired = True
                self.active = False
                self.killed = True
                return "fist"
            return None

        if not self.active:
            if gesture == "open_palm" and elapsed >= self._activate_hold_ms and not self._fired:
                self._fired = True
                self.active = True
                self._last_activity_ms = now_ms
                self._last_trigger_ms = now_ms
                return "open_palm"
            return None

        self._last_activity_ms = now_ms
        if self._fired or (now_ms - self._last_trigger_ms) < self._cooldown_ms:
            return None
        self._fired = True
        self._last_trigger_ms = now_ms
        return gesture


def execute_daemon_gesture_action(
    gesture: GestureName,
    *,
    action_map: dict[str, str] | None = None,
    window_fn: Callable[[str], None] | None = None,
    scroll_fn: Callable[[str], None] | None = None,
    pointer_guard: GesturePointerGuard | None = None,
    banner_active: bool = False,
    on_kill_switch: Callable[[], None] | None = None,
    on_toggle_details: Callable[[], None] | None = None,
    approval_risk: str = "LOW",
    on_approval: Callable[[bool], None] | None = None,
    pointer_xy: tuple[int, int] = (0, 0),
    active_window_title: str = "",
) -> GestureActionOutcome:
    """Safely map a confirmed daemon gesture to an OS/UI action."""
    mapping = action_map or DEFAULT_GESTURE_ACTION_MAP
    action = mapping.get(gesture, "")
    if not action:
        return GestureActionOutcome(False, "", f"unmapped gesture: {gesture}")

    # Hard safety rule: window close is never executed by gesture.
    if action == "close_window":
        return GestureActionOutcome(
            False,
            action,
            "window close requires voice/tray confirmation card, never gesture",
        )

    if action == "kill_switch":
        if pointer_guard is not None:
            pointer_guard.kill_switch()
        if callable(on_kill_switch):
            on_kill_switch()
        return GestureActionOutcome(True, action, "kill switch activated")

    if action == "activate":
        return GestureActionOutcome(True, action, "gestures activated")

    if action in (
        "minimize_active_window",
        "maximize_restore_active_window",
        "prev_window",
        "next_window",
    ):
        if callable(window_fn):
            window_fn(action)
        return GestureActionOutcome(True, action, f"window action: {action}")

    if action in ("scroll_up", "scroll_down"):
        if callable(scroll_fn):
            scroll_fn(action)
        return GestureActionOutcome(True, action, f"scroll action: {action}")

    if action in ("move_pointer", "click"):
        if not banner_active:
            return GestureActionOutcome(
                False,
                action,
                "blocked: controlling banner is not active",
            )
        if active_window_title and is_sensitive_window(active_window_title):
            return GestureActionOutcome(
                False,
                action,
                "blocked over sensitive or terminal window",
            )
        if pointer_guard is None:
            return GestureActionOutcome(
                False,
                action,
                "pointer guard unavailable (requires desktop level 2+)",
            )
        res = (
            pointer_guard.click(pointer_xy[0], pointer_xy[1])
            if action == "click"
            else pointer_guard.move(pointer_xy[0], pointer_xy[1])
        )
        return GestureActionOutcome(res.allowed, action, res.reason)

    if action == "toggle_friday_details":
        if callable(on_toggle_details):
            on_toggle_details()
        return GestureActionOutcome(True, action, "toggled details")

    if action in ("approve_low_medium", "deny_low_medium"):
        if approval_risk.upper() in ("HIGH", "BLOCKED"):
            return GestureActionOutcome(
                False,
                action,
                "HIGH-risk actions ignore gestures — use on-screen card",
            )
        if callable(on_approval):
            on_approval(action == "approve_low_medium")
        return GestureActionOutcome(True, action, f"approval: {action}")

    return GestureActionOutcome(False, action, "unsupported action")


class DaemonGestureWorker:
    """Lifecycle wrapper for daemon webcam capture (always releases handle cleanly)."""

    def __init__(
        self,
        *,
        camera_index: int = 0,
        fps: int = 15,
        practice_mode: bool = False,
        arbitration: CameraArbitrationLock | None = None,
        capture_factory: Callable[[int], Any] | None = None,
    ) -> None:
        self.camera_index = int(camera_index)
        self.practice_mode = bool(practice_mode)
        self.governor = FpsGovernor(target_fps=fps)
        self._arb = arbitration or _GLOBAL_CAMERA_LOCK
        self._capture_factory = capture_factory
        self._cap: Any = None
        self.running = False

    def start(self) -> tuple[bool, str]:
        ok, msg = self._arb.acquire("daemon")
        if not ok:
            return False, msg

        if self._capture_factory is None:
            engines = detect_gesture_backends()
            if not (engines["cv2"] and engines["mediapipe"]):
                self._arb.release("daemon")
                return False, OPTIONAL_GESTURE_INSTALL_HINT
            try:
                import cv2

                self._cap = cv2.VideoCapture(self.camera_index, getattr(cv2, "CAP_DSHOW", 0))
            except Exception as exc:
                self._arb.release("daemon")
                return False, f"camera open failed: {exc}"
        else:
            try:
                self._cap = self._capture_factory(self.camera_index)
            except Exception as exc:
                self._arb.release("daemon")
                return False, f"camera open failed: {exc}"

        self.running = True
        return True, "daemon gesture worker started"

    def stop(self) -> None:
        self.running = False
        cap = self._cap
        self._cap = None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        self._arb.release("daemon")


# Standard 21-landmark hand skeleton edges (no mp.solutions dependency).
HAND_SKELETON_CONNECTIONS: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)

_MP_GESTURE_MAP: dict[str, GestureName] = {
    "Open_Palm": "open_palm",
    "Closed_Fist": "fist",
    "Thumb_Up": "thumbs_up",
    "Thumb_Down": "thumbs_down",
    "Victory": "peace",
    "Pointing_Up": "point",
}


def map_mediapipe_gesture_name(
    category_name: str,
    landmarks: list[Any] | None = None,
) -> GestureName:
    """Map a MediaPipe Tasks gesture label, falling back to geometric rules."""
    mapped = _MP_GESTURE_MAP.get(str(category_name or "").strip())
    if mapped is not None:
        return mapped
    if landmarks:
        return classify_hand_gesture(landmarks)
    return "none"


def is_black_frame(frame: Any, *, mean_threshold: float = 2.5) -> bool:
    """Return True if a captured frame appears completely dark/black."""
    try:
        mean_val = float(frame.mean())
        return mean_val < mean_threshold
    except Exception:
        return False


def draw_hand_skeleton(cv2_mod: Any, frame: Any, landmarks: list[Any]) -> None:
    """Draw 21 hand landmarks and bone connections directly using OpenCV."""
    if not landmarks or len(landmarks) < 21:
        return
    try:
        h, w = frame.shape[:2]
    except Exception:
        return
    pts: list[tuple[int, int]] = []
    for lm in landmarks:
        x = lm.x if hasattr(lm, "x") else _xy(lm)[0]
        y = lm.y if hasattr(lm, "y") else _xy(lm)[1]
        pts.append((int(x * w), int(y * h)))
    for a, b in HAND_SKELETON_CONNECTIONS:
        if a < len(pts) and b < len(pts):
            cv2_mod.line(frame, pts[a], pts[b], (0, 200, 255), 2)
    for px, py in pts:
        cv2_mod.circle(frame, (px, py), 3, (0, 255, 180), -1)


def create_gesture_recognizer(model_path: Any, *, num_hands: int = 1) -> tuple[Any | None, str]:
    """Create a MediaPipe Tasks GestureRecognizer (no legacy mp.solutions API)."""
    from pathlib import Path

    path = Path(model_path)
    if not path.exists():
        return (
            None,
            f"Gesture model missing at {path}. Run: uv run friday daemon download-models",
        )
    try:
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision

        options = vision.GestureRecognizerOptions(
            base_options=BaseOptions(model_asset_path=str(path)),
            running_mode=vision.RunningMode.IMAGE,
            num_hands=num_hands,
        )
        recognizer = vision.GestureRecognizer.create_from_options(options)
        return recognizer, "mediapipe.tasks.vision.GestureRecognizer"
    except Exception as exc:
        return None, f"Failed to initialize MediaPipe Tasks GestureRecognizer: {exc}"


def _extract_landmarks(result: Any) -> tuple[list[dict[str, float]], str]:
    """Extract normalized landmarks and top gesture category from a Tasks result."""
    hand_lms = getattr(result, "hand_landmarks", None) or []
    gestures = getattr(result, "gestures", None) or []
    if not hand_lms:
        return [], ""
    raw_hand = hand_lms[0]
    pts = [
        {
            "x": float(lm.x if hasattr(lm, "x") else lm[0]),
            "y": float(lm.y if hasattr(lm, "y") else lm[1]),
        }
        for lm in raw_hand
    ]
    top_name = ""
    if gestures and gestures[0]:
        top_name = str(getattr(gestures[0][0], "category_name", "") or "")
    return pts, top_name


def run_gesture_loop(
    *,
    camera_index: int = 0,
    fps: int = 15,
    width: int = 320,
    height: int = 240,
    practice_mode: bool = True,
    show_preview: bool = True,
    max_frames: int | None = None,
    model_path: Any = None,
    cv2_mod: Any = None,
    mp_mod: Any = None,
    capture: Any = None,
    recognizer: Any = None,
    arbitration: CameraArbitrationLock | None = None,
    window_fn: Callable[[str], None] | None = None,
    on_status: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Run the real low-CPU 320x240 gesture loop (shared by test and live modes).

    - Never saves or uploads frames; all processing stays in memory.
    - Uses MediaPipe Tasks ``GestureRecognizer`` (works on mediapipe 1.5.0+ with no ``mp.solutions``).
    - In ``practice_mode=True``, displays live preview with skeleton, FPS, and gesture label
      and triggers NO actions.
    """
    from pathlib import Path

    arb = arbitration or _GLOBAL_CAMERA_LOCK
    ok, msg = arb.acquire("daemon")
    if not ok:
        return False, msg

    cap = capture
    rec = recognizer
    cv2 = cv2_mod
    mp = mp_mod
    window_name = "OpenFriday Gestures (Practice — press q)" if practice_mode else "OpenFriday Gestures"

    try:
        if cv2 is None:
            import cv2 as _cv2

            cv2 = _cv2
        if rec is None:
            if model_path is None:
                from openjarvis.daemon.doctor import gesture_model_path

                model_path = gesture_model_path()
            rec, rec_msg = create_gesture_recognizer(Path(model_path))
            if rec is None:
                return False, rec_msg
        if mp is None and mp_mod is None:
            try:
                import mediapipe as _mp

                mp = _mp
            except ImportError:
                return False, OPTIONAL_GESTURE_INSTALL_HINT

        if cap is None:
            backend = getattr(cv2, "CAP_DSHOW", 0)
            cap = cv2.VideoCapture(int(camera_index), backend)
            try:
                cap.set(getattr(cv2, "CAP_PROP_FRAME_WIDTH", 3), int(width))
                cap.set(getattr(cv2, "CAP_PROP_FRAME_HEIGHT", 4), int(height))
            except Exception:
                pass

        if not cap.isOpened():
            return (
                False,
                f"Camera {camera_index} is busy or unavailable (close other apps using the webcam).",
            )

        governor = FpsGovernor(target_fps=fps)
        swipe_det = SwipeDetector()
        state = DaemonGestureState()
        black_streak = 0
        warned_black = False
        frames_processed = 0
        last_fps_ts = time.monotonic()
        display_fps = 0.0

        while max_frames is None or frames_processed < max_frames:
            now_ms = time.monotonic() * 1000.0
            if not governor.should_process(now_ms):
                time.sleep(0.005)
                continue

            t0 = time.monotonic()
            ret, frame = cap.read()
            if not ret or frame is None:
                return False, f"Failed to read frame from camera {camera_index} (camera busy or disconnected)."

            if is_black_frame(frame):
                black_streak += 1
                if black_streak >= 10 and not warned_black:
                    warned_black = True
                    if callable(on_status):
                        on_status("Warning: camera frames are black — check lens cover, privacy switch, or camera index.")
            else:
                black_streak = 0

            # Mirror for natural self-view without writing anything to disk.
            if hasattr(cv2, "flip"):
                frame = cv2.flip(frame, 1)

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if hasattr(cv2, "cvtColor") else frame
            if mp is not None and hasattr(mp, "Image") and hasattr(mp, "ImageFormat"):
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            else:
                mp_img = rgb

            result = rec.recognize(mp_img)
            pts, top_name = _extract_landmarks(result)
            hand_found = bool(pts)
            gesture = map_mediapipe_gesture_name(top_name, pts) if hand_found else "none"

            swipe: GestureName | None = None
            if hand_found:
                swipe = swipe_det.push((pts[9]["x"], pts[9]["y"]), now_ms)
            effective_gesture: GestureName = swipe or gesture

            triggered = state.update(effective_gesture, now_ms)
            if triggered and not practice_mode:
                execute_daemon_gesture_action(
                    triggered,  # type: ignore[arg-type]
                    window_fn=window_fn,
                )

            dt = time.monotonic() - t0
            display_fps = 1.0 / max(1e-3, time.monotonic() - last_fps_ts)
            last_fps_ts = time.monotonic()
            governor.record_frame(dt * 1000.0, hand_detected=hand_found, now_ms=now_ms)
            frames_processed += 1

            if show_preview and hasattr(cv2, "imshow"):
                if hand_found:
                    draw_hand_skeleton(cv2, frame, pts)
                if hasattr(cv2, "putText"):
                    label = f"{effective_gesture} | {'ACTIVE' if state.active else 'idle'} | {display_fps:.1f} FPS"
                    if practice_mode:
                        label = f"PRACTICE: {label}"
                    cv2.putText(
                        frame,
                        label,
                        (8, 22),
                        getattr(cv2, "FONT_HERSHEY_SIMPLEX", 0),
                        0.5,
                        (0, 220, 255),
                        1,
                    )
                cv2.imshow(window_name, frame)
                key = cv2.waitKey(1) & 0xFF if hasattr(cv2, "waitKey") else 0
                if key == ord("q") or key == 27:
                    break

        return True, f"Gesture loop exited cleanly ({frames_processed} frames processed)."
    except KeyboardInterrupt:
        return True, "Gesture loop stopped by user (Ctrl+C)."
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        if rec is not None and hasattr(rec, "close"):
            try:
                rec.close()
            except Exception:
                pass
        if show_preview and cv2 is not None and hasattr(cv2, "destroyAllWindows"):
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass
        arb.release("daemon")


__all__ = [
    "CameraArbitrationLock",
    "DEFAULT_GESTURE_ACTION_MAP",
    "DaemonGestureState",
    "DaemonGestureWorker",
    "ExponentialSmoother",
    "FpsGovernor",
    "GestureActionOutcome",
    "GestureName",
    "HAND_SKELETON_CONNECTIONS",
    "OPTIONAL_GESTURE_INSTALL_HINT",
    "SwipeDetector",
    "classify_hand_gesture",
    "create_gesture_recognizer",
    "detect_gesture_backends",
    "draw_hand_skeleton",
    "execute_daemon_gesture_action",
    "get_camera_owner",
    "is_black_frame",
    "map_mediapipe_gesture_name",
    "mirror_point",
    "run_gesture_loop",
]

