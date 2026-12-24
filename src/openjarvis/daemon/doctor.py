"""Health checks and small-model downloader for the OpenFriday voice daemon."""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.request import urlretrieve

from openjarvis.core.paths import get_config_dir
from openjarvis.daemon.gestures import detect_gesture_backends
from openjarvis.daemon.pipeline import detect_optional_engines

# Small English Vosk model (~40 MB) — downloaded into user cache only, never repo.
VOSK_SMALL_EN_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
VOSK_SMALL_EN_DIRNAME = "vosk-model-small-en-us-0.15"
VOSK_SMALL_EN_MIN_BYTES = 30_000_000

# Official MediaPipe Tasks GestureRecognizer model (~8.3 MB, Apache-2.0) — user cache only.
GESTURE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/"
    "gesture_recognizer/float16/1/gesture_recognizer.task"
)
GESTURE_MODEL_FILENAME = "gesture_recognizer.task"
GESTURE_MODEL_MIN_BYTES = 2_000_000

SYNC_EXTRAS_CMD = (
    "uv sync --extra dev --extra server --extra speech "
    "--extra inference-cloud --extra daemon --extra gestures"
)


@dataclass(frozen=True, slots=True)
class DoctorRow:
    component: str
    status: str  # "ok" | "missing" | "not configured"
    detail: str
    fix: str


def models_cache_dir() -> Path:
    """Return the user cache directory for daemon wake/STT models (never inside repo)."""
    return get_config_dir() / "models"


def vosk_model_dir() -> Path:
    return models_cache_dir() / VOSK_SMALL_EN_DIRNAME


def gesture_model_path() -> Path:
    return models_cache_dir() / GESTURE_MODEL_FILENAME


def _has_openwakeword_models() -> bool:
    base = models_cache_dir() / "openwakeword"
    if base.exists() and any(base.glob("*.onnx")):
        return True
    try:
        import openwakeword

        pkg_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        return pkg_dir.exists() and any(pkg_dir.glob("*.onnx"))
    except Exception:
        return False


def has_wake_word_backend(
    *,
    engines: dict[str, bool] | None = None,
    wake_words: tuple[str, ...] | None = None,
    oww_models_present: bool | None = None,
    vosk_present: bool | None = None,
) -> tuple[bool, str]:
    """Return ``(available, backend_name_or_reason)`` for offline wake-word listening.

    Vosk is the default backend for ``friday``; openWakeWord is only required
    when a configured wake word explicitly needs it (e.g. ``jarvis``).
    """
    from openjarvis.daemon.wake_word import DEFAULT_WAKE_WORDS, needs_openwakeword

    eng = engines if engines is not None else detect_optional_engines()
    words = wake_words if wake_words is not None else DEFAULT_WAKE_WORDS

    if eng.get("vosk"):
        if vosk_present if vosk_present is not None else vosk_model_dir().exists():
            return True, "vosk"
    if needs_openwakeword(words) and eng.get("openwakeword"):
        if oww_models_present if oww_models_present is not None else _has_openwakeword_models():
            return True, "openwakeword"
    return False, "no offline wake-word backend/model available"


def _probe_mic_device() -> tuple[str, str]:
    try:
        import sounddevice as sd

        info = sd.query_devices(kind="input")
        name = info.get("name", "default") if isinstance(info, dict) else str(info)
        return "ok", str(name)[:48]
    except Exception as exc:
        return "missing", str(exc)[:60]


def build_doctor_report(
    *,
    stt_model: str = "base",
    tts_backend: str = "auto",
    wake_words: tuple[str, ...] | None = None,
) -> list[DoctorRow]:
    """Build status rows for every voice/gesture daemon component."""
    from openjarvis.daemon.wake_word import DEFAULT_WAKE_WORDS, needs_openwakeword, vosk_grammar

    engines = detect_optional_engines()
    gesture_backends = detect_gesture_backends()
    words = wake_words if wake_words is not None else DEFAULT_WAKE_WORDS
    use_oww = needs_openwakeword(words)
    rows: list[DoctorRow] = []

    # 1. Mic device
    if engines.get("sounddevice"):
        mic_status, mic_detail = _probe_mic_device()
        rows.append(
            DoctorRow(
                "Mic device",
                mic_status,
                mic_detail,
                "" if mic_status == "ok" else "Check Windows mic privacy settings / connect mic",
            )
        )
    else:
        rows.append(
            DoctorRow("Mic device", "missing", "sounddevice not installed", "uv sync --extra speech")
        )

    # 2. VAD
    if engines.get("webrtcvad"):
        rows.append(DoctorRow("VAD", "ok", "webrtcvad", ""))
    else:
        rows.append(
            DoctorRow(
                "VAD",
                "not configured",
                "using built-in energy VAD fallback",
                "uv sync --extra daemon",
            )
        )

    # 3. Wake word (Vosk default for "friday"; openWakeWord only if a word needs it)
    oww_ok = bool(engines.get("openwakeword"))
    oww_model = _has_openwakeword_models() if oww_ok else False
    vosk_ok = bool(engines.get("vosk"))
    vosk_model = vosk_model_dir().exists()
    grammar_disp = ", ".join(vosk_grammar(words))

    if vosk_ok and vosk_model:
        rows.append(DoctorRow("Wake word (Vosk, default)", "ok", f"grammar=[{grammar_disp}]", ""))
    elif vosk_ok and not vosk_model:
        rows.append(
            DoctorRow(
                "Wake word (Vosk, default)",
                "not configured",
                f"installed, small EN model missing (grammar=[{grammar_disp}])",
                "uv run friday daemon download-models",
            )
        )
    else:
        rows.append(
            DoctorRow("Wake word (Vosk, default)", "missing", "not installed", "uv sync --extra daemon")
        )

    if not use_oww:
        rows.append(
            DoctorRow(
                "Wake word (openWakeWord)",
                "not configured",
                "skipped (no configured word needs it)",
                "",
            )
        )
    elif oww_ok and oww_model:
        rows.append(DoctorRow("Wake word (openWakeWord)", "ok", "installed + model present", ""))
    elif oww_ok and not oww_model:
        rows.append(
            DoctorRow(
                "Wake word (openWakeWord)",
                "not configured",
                "installed, model missing",
                "uv run friday daemon download-models",
            )
        )
    else:
        rows.append(
            DoctorRow("Wake word (openWakeWord)", "missing", "not installed", "uv sync --extra daemon")
        )

    # 4. STT model
    if engines.get("faster_whisper"):
        rows.append(DoctorRow("STT (faster-whisper)", "ok", f"model={stt_model}", ""))
    else:
        rows.append(
            DoctorRow("STT (faster-whisper)", "missing", "not installed", "uv sync --extra speech")
        )

    # 5. TTS backend
    if engines.get("edge_tts"):
        rows.append(DoctorRow("TTS backend", "ok", f"edge_tts (config={tts_backend})", ""))
    else:
        rows.append(
            DoctorRow(
                "TTS backend",
                "not configured",
                "edge_tts missing; SAPI offline fallback",
                "uv sync --extra daemon",
            )
        )

    # 6. Tray
    if engines.get("pystray"):
        rows.append(DoctorRow("System tray", "ok", "pystray installed", ""))
    else:
        rows.append(
            DoctorRow("System tray", "missing", "pystray not installed", "uv sync --extra daemon")
        )

    # 7. Global hotkeys
    if engines.get("pynput"):
        rows.append(DoctorRow("Global hotkeys", "ok", "pynput installed", ""))
    else:
        rows.append(
            DoctorRow("Global hotkeys", "missing", "pynput not installed", "uv sync --extra daemon")
        )

    # 8. Camera / MediaPipe Tasks GestureRecognizer (.task model in user cache)
    if gesture_backends.get("cv2") and gesture_backends.get("mediapipe"):
        if gesture_model_path().exists():
            rows.append(
                DoctorRow(
                    "Camera / MediaPipe",
                    "ok",
                    f"cv2 + mediapipe.tasks + {GESTURE_MODEL_FILENAME}",
                    "",
                )
            )
        else:
            rows.append(
                DoctorRow(
                    "Camera / MediaPipe",
                    "not configured",
                    f"installed, {GESTURE_MODEL_FILENAME} missing",
                    "uv run friday daemon download-models",
                )
            )
    else:
        missing_parts = [k for k, v in gesture_backends.items() if not v]
        rows.append(
            DoctorRow(
                "Camera / MediaPipe",
                "missing",
                f"missing: {', '.join(missing_parts)}",
                "uv sync --extra gestures",
            )
        )

    return rows


def verify_file_min_size(path: Path, min_bytes: int, *, expected_sha256: str = "") -> tuple[bool, str]:
    """Verify downloaded file exists, meets minimum size, and matches optional SHA-256."""
    if not path.exists():
        return False, "file missing"
    size = path.stat().st_size
    if size < min_bytes:
        return False, f"file too small ({size} bytes < {min_bytes})"
    if expected_sha256:
        digest = hashlib.sha256(path.read_bytes()).hexdigest().lower()
        if digest != expected_sha256.lower():
            return False, "sha256 mismatch"
    return True, f"ok ({size} bytes)"


def download_daemon_models(
    *,
    download_fn: Callable[[str, str], Any] | None = None,
    oww_download_fn: Callable[[], Any] | None = None,
) -> list[str]:
    """Download small wake-word models into the user cache directory (never the repo)."""
    target_root = models_cache_dir()
    target_root.mkdir(parents=True, exist_ok=True)
    messages: list[str] = []

    # 1. openWakeWord bundled small ONNX models via its own utility.
    if oww_download_fn is not None:
        oww_download_fn()
        messages.append("openWakeWord models downloaded.")
    else:
        try:
            from openwakeword.utils import download_models

            download_models()
            messages.append("openWakeWord models downloaded.")
        except ImportError:
            messages.append("Skipped openWakeWord (not installed; run `uv sync --extra daemon`).")
        except Exception as exc:
            messages.append(f"openWakeWord download failed: {exc}")

    # 2. Vosk small English model (~40 MB) into user cache dir.
    fetcher = download_fn or urlretrieve
    dest_dir = vosk_model_dir()
    if dest_dir.exists():
        messages.append(f"Vosk model already present at {dest_dir}.")
    else:
        zip_path = target_root / f"{VOSK_SMALL_EN_DIRNAME}.zip"
        try:
            fetcher(VOSK_SMALL_EN_URL, str(zip_path))
            ok, reason = verify_file_min_size(zip_path, VOSK_SMALL_EN_MIN_BYTES)
            if not ok:
                if zip_path.exists():
                    zip_path.unlink()
                messages.append(f"Vosk download rejected: {reason}")
            else:
                with zipfile.ZipFile(zip_path, "r") as zf:
                    zf.extractall(target_root)
                messages.append(f"Vosk small EN model extracted to {dest_dir}.")
        except Exception as exc:
            messages.append(f"Vosk download failed: {exc}")
        finally:
            if zip_path.exists():
                try:
                    zip_path.unlink()
                except OSError:
                    pass

    # 3. MediaPipe Tasks GestureRecognizer model (~8.3 MB) into user cache dir.
    g_path = gesture_model_path()
    if g_path.exists():
        messages.append(f"Gesture model already present at {g_path}.")
    else:
        tmp_path = target_root / f"{GESTURE_MODEL_FILENAME}.part"
        try:
            fetcher(GESTURE_MODEL_URL, str(tmp_path))
            ok, reason = verify_file_min_size(tmp_path, GESTURE_MODEL_MIN_BYTES)
            if not ok:
                if tmp_path.exists():
                    tmp_path.unlink()
                messages.append(f"Gesture model download rejected: {reason}")
            else:
                tmp_path.replace(g_path)
                messages.append(f"Gesture model saved to {g_path}.")
        except Exception as exc:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            messages.append(f"Gesture model download failed: {exc}")
    return messages


def clear_models_cache() -> None:
    """Remove cached daemon models (helper for cleanup/tests)."""
    root = models_cache_dir()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


__all__ = [
    "DoctorRow",
    "GESTURE_MODEL_FILENAME",
    "GESTURE_MODEL_MIN_BYTES",
    "GESTURE_MODEL_URL",
    "SYNC_EXTRAS_CMD",
    "VOSK_SMALL_EN_DIRNAME",
    "VOSK_SMALL_EN_MIN_BYTES",
    "VOSK_SMALL_EN_URL",
    "build_doctor_report",
    "clear_models_cache",
    "download_daemon_models",
    "gesture_model_path",
    "has_wake_word_backend",
    "models_cache_dir",
    "verify_file_min_size",
    "vosk_model_dir",
]

