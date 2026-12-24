"""Mocked tests for MediaPipe Tasks GestureRecognizer integration and live gesture loop."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from openjarvis.daemon.doctor import (
    GESTURE_MODEL_FILENAME,
    build_doctor_report,
    download_daemon_models,
)
from openjarvis.daemon.gestures import (
    CameraArbitrationLock,
    create_gesture_recognizer,
    is_black_frame,
    map_mediapipe_gesture_name,
    run_gesture_loop,
)


def _mock_landmarks(offset_y: float = 0.0) -> list[SimpleNamespace]:
    return [SimpleNamespace(x=0.5, y=0.5 + offset_y) for _ in range(21)]


def test_map_mediapipe_gesture_name() -> None:
    assert map_mediapipe_gesture_name("Open_Palm") == "open_palm"
    assert map_mediapipe_gesture_name("Closed_Fist") == "fist"
    assert map_mediapipe_gesture_name("Thumb_Up") == "thumbs_up"
    assert map_mediapipe_gesture_name("Thumb_Down") == "thumbs_down"
    assert map_mediapipe_gesture_name("Victory") == "peace"
    assert map_mediapipe_gesture_name("Pointing_Up") == "point"
    assert map_mediapipe_gesture_name("Unknown") == "none"


def test_create_gesture_recognizer_missing_model_error(tmp_path: Path) -> None:
    rec, msg = create_gesture_recognizer(tmp_path / "missing.task")
    assert rec is None
    assert "download-models" in msg


def test_is_black_frame() -> None:
    assert is_black_frame(np.zeros((240, 320, 3), dtype=np.uint8)) is True
    assert is_black_frame(np.full((240, 320, 3), 80, dtype=np.uint8)) is False


def test_run_gesture_loop_camera_busy_and_black_frame_and_practice_no_actions() -> None:
    arb = CameraArbitrationLock()
    fake_cv2 = MagicMock()
    fake_cv2.flip.side_effect = lambda frame, _code: frame
    fake_cv2.cvtColor.side_effect = lambda frame, _code: frame
    fake_cv2.waitKey.return_value = 0

    # 1. Camera not opened -> clear busy error & lock released.
    closed_cap = MagicMock()
    closed_cap.isOpened.return_value = False
    ok, msg = run_gesture_loop(
        cv2_mod=fake_cv2,
        capture=closed_cap,
        recognizer=MagicMock(),
        arbitration=arb,
    )
    assert ok is False
    assert "busy" in msg.lower()
    assert arb.owner is None

    # 2. Black frames trigger clear warning; practice mode never triggers window_fn.
    black_cap = MagicMock()
    black_cap.isOpened.return_value = True
    black_cap.read.return_value = (True, np.zeros((240, 320, 3), dtype=np.uint8))
    fake_rec = MagicMock()
    fake_rec.recognize.return_value = SimpleNamespace(hand_landmarks=[], gestures=[])
    notes: list[str] = []
    window_fn = MagicMock()

    ok2, _msg2 = run_gesture_loop(
        cv2_mod=fake_cv2,
        capture=black_cap,
        recognizer=fake_rec,
        arbitration=arb,
        practice_mode=True,
        show_preview=True,
        max_frames=11,
        window_fn=window_fn,
        on_status=notes.append,
    )
    assert ok2 is True
    assert any("black" in n.lower() for n in notes)
    window_fn.assert_not_called()
    black_cap.release.assert_called_once()
    fake_rec.close.assert_called_once()
    # Once for the closed-camera exit and once for the practice loop exit.
    assert fake_cv2.destroyAllWindows.call_count == 2
    assert arb.owner is None


def test_doctor_and_download_models_include_gesture_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))

    # Doctor reports Camera / MediaPipe row (not configured when model missing).
    rows = build_doctor_report()
    cam_row = next(r for r in rows if r.component == "Camera / MediaPipe")
    assert cam_row.status == "not configured"
    assert GESTURE_MODEL_FILENAME in cam_row.detail

    # Download saves gesture model when size passes check.
    def _fake_download(url: str, dest: str) -> None:
        if "gesture_recognizer.task" in url:
            Path(dest).write_bytes(b"g" * 2_100_000)
        else:
            Path(dest).write_bytes(b"small")

    msgs = download_daemon_models(
        download_fn=_fake_download,
        oww_download_fn=lambda: None,
    )
    assert any("Gesture model saved" in m for m in msgs)
    assert (tmp_path / "models" / GESTURE_MODEL_FILENAME).exists()

