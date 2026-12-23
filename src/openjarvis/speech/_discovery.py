"""Auto-discover available speech-to-text backends."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from openjarvis.core.config import JarvisConfig
    from openjarvis.speech._stubs import SpeechBackend

# Priority order: local first, then cloud
DISCOVERY_ORDER = [
    "faster-whisper",
    "openrouter",
    "openai",
    "deepgram",
]


def _create_backend(
    key: str,
    config: "JarvisConfig",
) -> Optional["SpeechBackend"]:
    """Try to instantiate a speech backend by registry key."""
    from openjarvis.core.registry import SpeechRegistry

    if not SpeechRegistry.contains(key):
        return None

    try:
        backend_cls = SpeechRegistry.get(key)

        if key == "faster-whisper":
            return backend_cls(
                model_size=config.speech.model,
                device=config.speech.device,
                compute_type=config.speech.compute_type,
            )
        elif key == "openai":
            api_key = os.environ.get("OPENAI_API_KEY", "")
            if not api_key:
                return None
            return backend_cls(api_key=api_key)
        elif key == "openrouter":
            api_key = os.environ.get("OPENROUTER_API_KEY", "")
            if not api_key:
                return None
            return backend_cls(api_key=api_key)
        elif key == "deepgram":
            api_key = os.environ.get("DEEPGRAM_API_KEY", "")
            if not api_key:
                return None
            return backend_cls(api_key=api_key)
        else:
            return backend_cls()
    except Exception:
        return None


def _unavailable_reason(key: str) -> str:
    """Return a short human-readable reason why a backend could not be used."""
    env_keys = {
        "openrouter": "OPENROUTER_API_KEY",
        "openai": "OPENAI_API_KEY",
        "deepgram": "DEEPGRAM_API_KEY",
    }
    env_var = env_keys.get(key)
    if env_var and not os.environ.get(env_var, ""):
        return f"{env_var} not set"
    return "backend unavailable or unhealthy"


def resolve_speech_backend(
    config: "JarvisConfig",
    *,
    allow_fallback: bool = True,
) -> tuple[Optional["SpeechBackend"], str]:
    """Resolve the STT backend and return ``(backend, fallback_notice)``.

    When ``config.speech.backend`` is explicitly set to a backend that is
    unavailable and ``allow_fallback`` is true, falls back through
    ``DISCOVERY_ORDER`` and returns a one-line notice explaining what happened.
    """
    # Trigger registration of built-in backends
    import openjarvis.speech  # noqa: F401

    backend_key = config.speech.backend

    if backend_key != "auto":
        backend = _create_backend(backend_key, config)
        if backend is not None:
            try:
                if backend.health():
                    return backend, ""
            except Exception:
                pass
        if not allow_fallback:
            return None, ""
        reason = _unavailable_reason(backend_key)
        for fallback_key in DISCOVERY_ORDER:
            if fallback_key == backend_key:
                continue
            fallback = _create_backend(fallback_key, config)
            if fallback is None:
                continue
            try:
                if fallback.health():
                    notice = (
                        f"STT backend '{backend_key}' unavailable ({reason}); "
                        f"using '{fallback_key}' instead."
                    )
                    return fallback, notice
            except Exception:
                continue
        return (
            None,
            f"STT backend '{backend_key}' unavailable ({reason}); "
            "no fallback backend is available.",
        )

    # Auto-discovery: try each in priority order
    for key in DISCOVERY_ORDER:
        backend = _create_backend(key, config)
        if backend is None:
            continue
        try:
            if backend.health():
                return backend, ""
        except Exception:
            continue

    return None, ""


def get_speech_backend(
    config: "JarvisConfig",
    *,
    allow_fallback: bool = False,
) -> Optional["SpeechBackend"]:
    """Resolve the speech backend from config.

    If ``config.speech.backend`` is ``"auto"``, tries backends in
    priority order and returns the first healthy one.
    """
    backend, _notice = resolve_speech_backend(config, allow_fallback=allow_fallback)
    return backend
