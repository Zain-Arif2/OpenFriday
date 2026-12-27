"""Shared safe HTTP helpers for OpenRouter speech backends."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

BASE_URL = "https://openrouter.ai/api/v1"
_LOG = logging.getLogger(__name__)


def safe_error(response: httpx.Response, api_key: str, spoken_text: str = "") -> str:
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
            excerpt = _safe_json_excerpt(payload, api_key, spoken_text)
            if excerpt:
                pieces.append(excerpt)
    elif response.text.strip():
        pieces.append(response.text.strip())

    message = ". ".join(dict.fromkeys(pieces))
    message = message.replace(api_key, "[redacted]") if api_key else message
    if spoken_text:
        message = message.replace(spoken_text, "[redacted spoken input]")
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


def _safe_json_excerpt(payload: object, api_key: str, spoken_text: str) -> str:
    """Render unfamiliar JSON errors without prompt or credential fields."""
    safe = _sanitize_json_value(payload, api_key, spoken_text)
    return json.dumps(safe, ensure_ascii=True, separators=(",", ":"))


def _sanitize_json_value(value: object, api_key: str, spoken_text: str) -> object:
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
            str(key): _sanitize_json_value(item, api_key, spoken_text)
            for key, item in value.items()
            if str(key).lower().replace("-", "_") not in private_fields
        }
    if isinstance(value, list):
        return [_sanitize_json_value(item, api_key, spoken_text) for item in value]
    if isinstance(value, str):
        if api_key:
            value = value.replace(api_key, "[redacted]")
        if spoken_text:
            value = value.replace(spoken_text, "[redacted spoken input]")
        value = re.sub(
            r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", value
        )
        return re.sub(r"(?i)bearer\s+[a-z0-9._~+/-]+=*", "Bearer [redacted]", value)
    return value


def _safe_response_headers(response: httpx.Response) -> dict[str, str]:
    """Return a small allowlist of non-secret response headers for diagnostics."""
    allowed = {
        "cf-ray": 128,
        "server": 128,
        "content-type": 200,
        "date": 128,
        "x-generation-id": 128,
        "x-request-id": 128,
        "retry-after": 32,
    }
    result: dict[str, str] = {}
    for name, limit in allowed.items():
        value = response.headers.get(name, "").strip()
        if not value:
            continue
        value = re.sub(r"[^a-zA-Z0-9._:/+, -]", "", value)[:limit]
        if value:
            result[name] = value
    return result


def _safe_body_excerpt(response: httpx.Response, api_key: str, spoken_text: str) -> str:
    """Return a redacted response excerpt while leaving response.content untouched."""
    raw_body = bytes(response.content)
    if not raw_body:
        return "<empty>"
    try:
        payload = json.loads(raw_body)
    except (ValueError, TypeError, UnicodeDecodeError):
        excerpt = raw_body.decode("utf-8", errors="replace")
        if api_key:
            excerpt = excerpt.replace(api_key, "[redacted]")
        if spoken_text:
            excerpt = excerpt.replace(spoken_text, "[redacted spoken input]")
        excerpt = re.sub(
            r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", excerpt
        )
        excerpt = re.sub(
            r"(?i)bearer\s+[a-z0-9._~+/-]+=*", "Bearer [redacted]", excerpt
        )
        excerpt = re.sub(
            r"(?i)authorization\s*[:=]\s*[^,;\n]+",
            "Authorization: [redacted]",
            excerpt,
        )
        return " ".join(excerpt.split())[:500] or "<empty>"
    return _safe_json_excerpt(payload, api_key, spoken_text)[:500]


def _utc_timestamp() -> str:
    """Return an exact, sortable UTC timestamp for an HTTP failure."""
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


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


def sanitize_error_detail(text: str) -> str:
    """Strip response headers, ray/generation IDs, and URLs with tokens."""
    cleaned = re.sub(r";\s*response headers:.*$", "", str(text), flags=re.IGNORECASE)
    cleaned = re.sub(
        r"(?i)\b(?:cf-ray|x-generation-id|x-request-id)\s*=\s*[^\s,;]+", "", cleaned
    )
    cleaned = re.sub(
        r"https?://[^\s]*[?&](?:token|key|api_key|sig|signature)=[^\s]*",
        "[redacted-url]",
        cleaned,
    )
    cleaned = re.sub(r"(?i)bearer\s+[a-z0-9._~+/-]+=*", "Bearer [redacted]", cleaned)
    cleaned = re.sub(
        r"(?i)\b(?:sk-or|sk|or-v1)-[a-z0-9_-]{8,}", "[redacted-key]", cleaned
    )
    return " ".join(cleaned.split())[:300]


def raise_for_openrouter(
    response: httpx.Response,
    api_key: str,
    *,
    model: str = "",
    output_format: str = "",
    spoken_text: str = "",
) -> None:
    """Map common OpenRouter status codes to safe, actionable messages."""
    if response.is_success:
        return
    failed_at_utc = _utc_timestamp()
    raw_body = bytes(response.content)
    status = response.status_code
    provider_error = safe_error(response, api_key, spoken_text)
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
        "OpenRouter speech request failed utc=%s status=%s model=%s format=%s "
        "body_bytes=%s response_headers=%s",
        failed_at_utc,
        status,
        model or "unknown",
        output_format or "unknown",
        len(raw_body),
        {**headers, "x-generation-id": generation_id or "unavailable"},
    )
    if os.environ.get("FRIDAY_OPENROUTER_TTS_DEBUG", "").lower() in {
        "1",
        "true",
        "yes",
    }:
        _LOG.warning(
            "OpenRouter speech safe error diagnostics utc=%s status=%s "
            "body_bytes=%s body_error=%s body_excerpt=%s response_headers=%s",
            failed_at_utc,
            status,
            len(raw_body),
            provider_error,
            _safe_body_excerpt(response, api_key, spoken_text),
            headers,
        )
    header_text = ", ".join(f"{name}={value}" for name, value in headers.items())
    if not generation_id:
        header_text = ", ".join(
            filter(None, (header_text, "x-generation-id=unavailable"))
        )
    detail = f"{reason}; utc={failed_at_utc}; response headers: {header_text}"
    if status == 401:
        raise RuntimeError(f"OpenRouter rejected the key (401): {detail}")
    if status == 402:
        # Never leak headers or raw response bodies for paid-credit rejections.
        raise RuntimeError(
            "OpenRouter has no available credits (402): "
            "OpenRouter audio needs paid credits - using free voice instead."
        )
    if status == 404:
        raise RuntimeError(f"OpenRouter speech model was not found (404): {detail}")
    if status == 400:
        raise RuntimeError(f"OpenRouter rejected the speech request (400): {detail}")
    raise RuntimeError(f"OpenRouter speech request failed ({status}): {detail}")
