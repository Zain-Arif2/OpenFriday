"""Shared safe HTTP helpers for OpenRouter speech backends."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

import httpx

BASE_URL = "https://openrouter.ai/api/v1"
_LOG = logging.getLogger(__name__)


def safe_error(response: httpx.Response, api_key: str) -> str:
    """Read useful provider diagnostics without credentials or request metadata."""
    pieces: list[str] = []
    code = ""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error", payload)
        if isinstance(error, dict):
            for field in ("message",):
                value = error.get(field)
                if isinstance(value, str) and value.strip():
                    pieces.append(value.strip())
            value = error.get("code")
            if isinstance(value, (str, int)):
                code = str(value)
            metadata = error.get("metadata")
            if isinstance(metadata, dict):
                # Provider raw fields can echo the submitted prompt; never expose them.
                value = metadata.get("provider_name")
                if isinstance(value, str) and value.strip():
                    pieces.append(value.strip())
        elif isinstance(error, str) and error.strip():
            pieces.append(error.strip())
        if not pieces:
            for field in ("message", "detail", "reason", "error_description"):
                value = payload.get(field)
                if isinstance(value, str) and value.strip():
                    pieces.append(value.strip())
        if not pieces:
            excerpt = _safe_json_excerpt(payload)
            if excerpt:
                pieces.append(excerpt)
    elif response.text.strip():
        pieces.append(response.text.strip())

    message = ". ".join(dict.fromkeys(pieces))
    message = message.replace(api_key, "[redacted]") if api_key else message
    message = re.sub(r"(?i)bearer\s+[a-z0-9._~+/-]+=*", "Bearer [redacted]", message)
    message = re.sub(
        r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", message
    )
    message = re.sub(
        r"(?i)authorization\s*[:=]\s*[^,;\n]+", "Authorization: [redacted]", message
    )
    message = " ".join(message.split())[:500]
    if code:
        message = (
            f"{message} (provider code {code})" if message else f"provider code {code}"
        )
    return message or "Request failed"


def _safe_json_excerpt(payload: object) -> str:
    """Render unfamiliar JSON errors without prompt or credential fields."""
    safe = _sanitize_json_value(payload)
    return json.dumps(safe, ensure_ascii=True, separators=(",", ":"))


def _sanitize_json_value(value: object) -> object:
    """Recursively sanitize JSON values while retaining safe error details."""
    private_fields = {
        "raw",
        "input",
        "prompt",
        "text",
        "authorization",
        "api_key",
        "apikey",
        "token",
        "headers",
        "request",
        "messages",
        "content",
    }
    if isinstance(value, dict):
        return {
            str(key): _sanitize_json_value(item)
            for key, item in value.items()
            if str(key).lower().replace("-", "_") not in private_fields
        }
    if isinstance(value, list):
        return [_sanitize_json_value(item) for item in value]
    if isinstance(value, str):
        value = re.sub(
            r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", value
        )
        return re.sub(r"(?i)bearer\s+[a-z0-9._~+/-]+=*", "Bearer [redacted]", value)
    return value


def _safe_response_headers(response: httpx.Response) -> dict[str, str]:
    """Return a small allowlist of non-secret response headers for diagnostics."""
    allowed = {
        "content-type": 200,
        "x-generation-id": 128,
        "x-request-id": 128,
        "retry-after": 32,
    }
    result: dict[str, str] = {}
    for name, limit in allowed.items():
        value = response.headers.get(name, "").strip()
        if not value:
            continue
        value = re.sub(r"[^a-zA-Z0-9._:/+ -]", "", value)[:limit]
        if value:
            result[name] = value
    return result


def post_with_retry(url: str, api_key: str, *, json: dict[str, Any]) -> httpx.Response:
    """Post once, retrying a single rate-limit or provider-server failure."""
    for attempt in range(2):
        try:
            response = httpx.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=json,
                timeout=60.0,
            )
        except httpx.TimeoutException:
            raise RuntimeError(
                "OpenRouter speech request timed out after 60 seconds"
            ) from None
        except httpx.HTTPError:
            raise RuntimeError(
                "OpenRouter speech request failed due to a network error"
            ) from None
        if response.status_code not in (429, 500, 502, 503, 504) or attempt:
            return response
        time.sleep(0.25)
    return response


def raise_for_openrouter(
    response: httpx.Response,
    api_key: str,
    *,
    model: str = "",
    output_format: str = "",
) -> None:
    """Map common OpenRouter status codes to safe, actionable messages."""
    if response.is_success:
        return
    status = response.status_code
    provider_error = safe_error(response, api_key)
    reason = provider_error
    headers = _safe_response_headers(response)
    generation_id = headers.get("x-generation-id", "")
    if reason == "Request failed":
        context = "; ".join(
            item
            for item in (
                f"model {model}" if model else "",
                f"format {output_format}" if output_format else "",
            )
            if item
        )
        if context:
            reason = f"Request failed for {context}"
    _LOG.warning(
        "OpenRouter speech request failed status=%s model=%s format=%s "
        "generation_id=%s",
        status,
        model or "unknown",
        output_format or "unknown",
        generation_id or "unavailable",
    )
    if os.environ.get("FRIDAY_OPENROUTER_TTS_DEBUG", "").lower() in {
        "1",
        "true",
        "yes",
    }:
        _LOG.warning(
            "OpenRouter speech safe error diagnostics status=%s body_bytes=%s "
            "body_error=%s response_headers=%s",
            status,
            len(response.content),
            provider_error,
            headers,
        )
    header_text = ", ".join(f"{name}={value}" for name, value in headers.items())
    if not generation_id:
        header_text = ", ".join(
            filter(None, (header_text, "x-generation-id=unavailable"))
        )
    detail = f"{reason}; response headers: {header_text}" if header_text else reason
    if status == 401:
        raise RuntimeError(f"OpenRouter rejected the key (401): {detail}")
    if status == 402:
        raise RuntimeError(f"OpenRouter has no available credits (402): {detail}")
    if status == 404:
        raise RuntimeError(f"OpenRouter speech model was not found (404): {detail}")
    if status == 400:
        raise RuntimeError(f"OpenRouter rejected the speech request (400): {detail}")
    raise RuntimeError(f"OpenRouter speech request failed ({status}): {detail}")
