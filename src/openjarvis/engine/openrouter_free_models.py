"""OpenRouter free-model discovery, caching, defaults, and 429 rotation."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
CACHE_TTL_SECONDS = 6 * 3600  # 6 hours
MAX_RATE_LIMIT_ROTATIONS = 2
MAX_RETRY_AFTER_SECONDS = 10.0
RATE_LIMIT_COOLDOWN_SECONDS = 120.0  # 2-minute in-memory cooldown per 429'd model
RATE_LIMIT_EXHAUSTED_MESSAGE = (
    "free models are rate limited, wait a minute or add credits"
)

# In-memory map of normalized model id -> monotonic timestamp of last 429.
_RATE_LIMIT_COOLDOWNS: dict[str, float] = {}


def record_rate_limit(model_id: str, *, now: float | None = None) -> None:
    """Record a 429 event for *model_id* so it is skipped for 2 minutes."""
    norm = normalize_model_id(model_id)
    if norm:
        _RATE_LIMIT_COOLDOWNS[norm] = time.monotonic() if now is None else now


def is_model_on_cooldown(
    model_id: str,
    *,
    now: float | None = None,
    cooldown_seconds: float = RATE_LIMIT_COOLDOWN_SECONDS,
) -> bool:
    """Return True if *model_id* hit 429 within the last *cooldown_seconds*."""
    norm = normalize_model_id(model_id)
    last = _RATE_LIMIT_COOLDOWNS.get(norm)
    if last is None:
        return False
    ts = time.monotonic() if now is None else now
    if (ts - last) >= cooldown_seconds:
        _RATE_LIMIT_COOLDOWNS.pop(norm, None)
        return False
    return True


def clear_rate_limit_cooldowns() -> None:
    """Clear all in-memory 429 cooldown entries (useful in tests)."""
    _RATE_LIMIT_COOLDOWNS.clear()


@dataclass(frozen=True, slots=True)
class FreeModel:
    """Metadata for a single free OpenRouter model."""

    id: str
    context_length: int = 0
    tools: bool = False
    image_input: bool = False
    name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Small curated offline fallback list (never used as the sole source when online).
CURATED_FALLBACK_MODELS: tuple[FreeModel, ...] = (
    FreeModel(
        id="meta-llama/llama-3.3-70b-instruct:free",
        context_length=131072,
        tools=True,
        name="Meta: Llama 3.3 70B Instruct (free)",
    ),
    FreeModel(
        id="qwen/qwen3-235b-a22b:free",
        context_length=40960,
        tools=True,
        name="Qwen: Qwen3 235B A22B (free)",
    ),
    FreeModel(
        id="mistralai/mistral-small-3.1-24b-instruct:free",
        context_length=128000,
        tools=True,
        name="Mistral: Mistral Small 3.1 24B Instruct (free)",
    ),
    FreeModel(
        id="google/gemma-3-27b-it:free",
        context_length=131072,
        tools=False,
        name="Google: Gemma 3 27B IT (free)",
    ),
)


def normalize_model_id(model_id: str) -> str:
    """Strip duplicate ``openrouter/`` prefixes while preserving ``openrouter/auto``."""
    normalized = model_id.strip()
    while normalized.startswith("openrouter/openrouter/"):
        normalized = normalized.removeprefix("openrouter/")
    if normalized == "openrouter/auto":
        return normalized
    return normalized.removeprefix("openrouter/")


def to_openrouter_model_id(model_id: str) -> str:
    """Single source of truth: convert any catalog/user id to ``openrouter/<id>``.

    Always preserves ``:free`` suffixes and deduplicates ``openrouter/`` prefixes
    so the multi-engine layer routes strictly to OpenRouter (never NVIDIA NIM,
    Google, OpenAI, or Anthropic native endpoints).
    """
    raw = (model_id or "").strip()
    if not raw:
        raise ValueError("Model id must not be empty.")
    while raw.startswith("openrouter/openrouter/"):
        raw = raw.removeprefix("openrouter/")
    if raw == "openrouter/auto":
        return raw
    bare = raw.removeprefix("openrouter/")
    return f"openrouter/{bare}"


def assert_free_model_id(
    model_id: str,
    catalog: list[FreeModel] | tuple[FreeModel, ...] | None = None,
) -> str:
    """Ensure ``model_id`` is a free OpenRouter model; return ``openrouter/<id>``.

    Refuses any paid model id that neither ends with ``:free`` nor appears in
    the explicit zero-price free catalog. When ``catalog`` is provided, the id
    must also exist in that catalog (catching typos like ``does/not-exist:free``).
    """
    routed = to_openrouter_model_id(model_id)
    if routed in {"openrouter/free", "openrouter/auto"}:
        return routed
    bare = routed.removeprefix("openrouter/")
    pool = list(catalog) if catalog is not None else get_free_models()[0]
    if any(m.id == bare for m in pool):
        return routed
    if not bare.endswith(":free"):
        raise ValueError(
            f"Refused non-free model '{model_id}'. Choose a ':free' model from "
            "'friday cloud free-models'."
        )
    raise ValueError(
        f"Model '{model_id}' is not in the free OpenRouter catalog. "
        "Run 'friday cloud free-models' to see available IDs."
    )


def _is_zero_price(value: object) -> bool:
    if value is None:
        return False
    text = str(value).strip()
    if text == "0":
        return True
    try:
        return float(text) == 0.0
    except ValueError:
        return False


def filter_free_models(payload: object) -> list[FreeModel]:
    """Filter an OpenRouter ``/api/v1/models`` JSON payload to free models."""
    rows = payload.get("data", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        return []
    result: list[FreeModel] = []
    seen: set[str] = set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        model_id = raw_id.strip()
        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        is_free = model_id.endswith(":free") or (
            _is_zero_price(pricing.get("prompt"))
            and _is_zero_price(pricing.get("completion"))
        )
        if not is_free or model_id in seen:
            continue
        seen.add(model_id)
        supported = item.get("supported_parameters")
        has_tools = isinstance(supported, list) and "tools" in supported
        arch = item.get("architecture")
        input_modalities = arch.get("input_modalities") if isinstance(arch, dict) else None
        has_image = isinstance(input_modalities, list) and "image" in input_modalities
        ctx_raw = item.get("context_length", 0)
        try:
            ctx = int(ctx_raw) if ctx_raw is not None else 0
        except (TypeError, ValueError):
            ctx = 0
        name = item.get("name") if isinstance(item.get("name"), str) else ""
        result.append(
            FreeModel(
                id=model_id,
                context_length=ctx,
                tools=has_tools,
                image_input=has_image,
                name=name,
            )
        )
    # Sort tool-capable models first, then larger context, then id.
    result.sort(key=lambda m: (not m.tools, -m.context_length, m.id))
    return result


def _cache_file_path(cache_path: Path | None = None) -> Path:
    return cache_path or (get_config_dir() / "openrouter_free_models.json")


def _cloud_model_config_path() -> Path:
    return get_config_dir() / "cloud_model.json"


def _read_cache(path: Path, *, now: float) -> list[FreeModel] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fetched_at = float(data.get("fetched_at", 0))
        if now - fetched_at >= CACHE_TTL_SECONDS:
            return None
        models_raw = data.get("models", [])
        if not isinstance(models_raw, list) or not models_raw:
            return None
        return [
            FreeModel(
                id=str(m["id"]),
                context_length=int(m.get("context_length", 0)),
                tools=bool(m.get("tools", False)),
                name=str(m.get("name", "")),
            )
            for m in models_raw
            if isinstance(m, dict) and isinstance(m.get("id"), str)
        ]
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _write_cache(path: Path, models: list[FreeModel], *, now: float) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "fetched_at": now,
            "models": [m.to_dict() for m in models],
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError:
        logger.debug("Could not write OpenRouter free-model cache", exc_info=True)


def _default_fetcher() -> object:
    response = httpx.get(OPENROUTER_MODELS_URL, timeout=10.0)
    response.raise_for_status()
    return response.json()


def get_free_models(
    *,
    refresh: bool = False,
    tools_only: bool = False,
    cache_path: Path | None = None,
    fetcher: Callable[[], object] | None = None,
    now: float | None = None,
) -> tuple[list[FreeModel], str]:
    """Return ``(models, source)`` where source is ``live``, ``cache``, or ``fallback``."""
    ts = time.time() if now is None else now
    path = _cache_file_path(cache_path)

    if not refresh:
        cached = _read_cache(path, now=ts)
        if cached is not None:
            models = [m for m in cached if m.tools] if tools_only else cached
            return models, "cache"

    fetch = fetcher or _default_fetcher
    try:
        payload = fetch()
        models = filter_free_models(payload)
        if models:
            _write_cache(path, models, now=ts)
            filtered = [m for m in models if m.tools] if tools_only else models
            return filtered, "live"
    except Exception:
        logger.debug("OpenRouter free-model fetch failed; using fallback", exc_info=True)

    fallback = list(CURATED_FALLBACK_MODELS)
    filtered = [m for m in fallback if m.tools] if tools_only else fallback
    return filtered, "fallback"


def save_default_cloud_model(model_id: str) -> str:
    """Persist the chosen default cloud model id as ``openrouter/<id>``."""
    routed = to_openrouter_model_id(model_id)
    path = _cloud_model_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"default_model": routed}, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
    return routed


def load_default_cloud_model() -> str:
    """Read the persisted default cloud model id, normalized with ``openrouter/``."""
    path = _cloud_model_config_path()
    if not path.exists():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        val = data.get("default_model", "") if isinstance(data, dict) else ""
        text = str(val).strip()
        return to_openrouter_model_id(text) if text else ""
    except (OSError, ValueError, TypeError):
        return ""


def resolve_default_cloud_model() -> tuple[str, str]:
    """Return ``(routed_model_id, source)`` for the active default cloud model.

    Precedence:
      1. ``FRIDAY_CLOUD_MODEL`` environment variable
      2. Saved config default (via ``friday cloud use <id>``)
      3. First tool-capable free model from the catalog
    """
    env_model = os.environ.get("FRIDAY_CLOUD_MODEL", "").strip()
    if env_model:
        return to_openrouter_model_id(env_model), "FRIDAY_CLOUD_MODEL"
    saved = load_default_cloud_model()
    if saved:
        return saved, "config"
    models, source = get_free_models(tools_only=True)
    if models:
        return to_openrouter_model_id(models[0].id), f"default free model ({source})"
    return "", "none"


def parse_retry_after(exc: Exception) -> float:
    """Extract a clamped Retry-After delay (seconds) from an HTTP error if present."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return 0.0
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return 0.0
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(MAX_RETRY_AFTER_SECONDS, value))


def is_rate_limit_error(exc: Exception) -> bool:
    """Return True if an exception represents an HTTP 429 rate limit."""
    status = getattr(exc, "status_code", None)
    if status == 429:
        return True
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None) == 429


def call_with_rate_limit_rotation(
    call_fn: Callable[[str], Any],
    initial_model: str,
    *,
    candidate_models: list[str] | None = None,
    max_rotations: int = MAX_RATE_LIMIT_ROTATIONS,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_switch: Callable[[str, str], None] | None = None,
) -> tuple[Any, str]:
    """Call ``call_fn(model)``, rotating across tool-capable free models on 429.

    Hard-capped at ``max_rotations`` (default 3) rotations/retries.
    Returns ``(result, used_model)``.
    """
    current = normalize_model_id(initial_model)
    if candidate_models is None:
        free, _ = get_free_models(tools_only=True)
        pool = [m.id for m in free]
    else:
        pool = [normalize_model_id(m) for m in candidate_models if m.strip()]

    tried: list[str] = [current]
    # If the initial model is already on 429 cooldown, skip straight to a healthy candidate.
    if is_model_on_cooldown(current):
        replacement = next(
            (m for m in pool if m not in tried and not is_model_on_cooldown(m)),
            None,
        )
        if replacement is not None:
            previous = current
            current = replacement
            tried.append(current)
            if on_switch is not None:
                on_switch(previous, current)

    rotations = 0
    while True:
        try:
            return call_fn(current), current
        except Exception as exc:
            if not is_rate_limit_error(exc):
                raise
            record_rate_limit(current)
            if rotations >= max_rotations:
                raise RuntimeError(RATE_LIMIT_EXHAUSTED_MESSAGE) from None
            delay = parse_retry_after(exc)
            if delay > 0:
                sleep_fn(delay)
            next_model = next(
                (m for m in pool if m not in tried and not is_model_on_cooldown(m)),
                None,
            )
            if next_model is None:
                raise RuntimeError(RATE_LIMIT_EXHAUSTED_MESSAGE) from None
            rotations += 1
            previous = current
            current = next_model
            tried.append(current)
            if on_switch is not None:
                on_switch(previous, current)


__all__ = [
    "CACHE_TTL_SECONDS",
    "CURATED_FALLBACK_MODELS",
    "FreeModel",
    "MAX_RATE_LIMIT_ROTATIONS",
    "OPENROUTER_MODELS_URL",
    "RATE_LIMIT_COOLDOWN_SECONDS",
    "RATE_LIMIT_EXHAUSTED_MESSAGE",
    "assert_free_model_id",
    "call_with_rate_limit_rotation",
    "clear_rate_limit_cooldowns",
    "filter_free_models",
    "get_free_models",
    "is_model_on_cooldown",
    "is_rate_limit_error",
    "load_default_cloud_model",
    "normalize_model_id",
    "parse_retry_after",
    "record_rate_limit",
    "resolve_default_cloud_model",
    "save_default_cloud_model",
    "to_openrouter_model_id",
]

