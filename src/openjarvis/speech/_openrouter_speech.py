"""Shared safe HTTP helpers for OpenRouter speech backends."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

BASE_URL = "https://openrouter.ai/api/v1"


def safe_error(response: httpx.Response, api_key: str) -> str:
    """Return a bounded provider error without credentials or user metadata."""
    message = "Request failed"
    code = ""
    try:
        payload = response.json()
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        if isinstance(error, dict):
            message = str(error.get("message") or message)
            code = str(error.get("code") or "")
    except (ValueError, TypeError):
        pass
    message = message.replace(api_key, "[redacted]").replace("Bearer ", "")
    message = re.sub(
        r"(?i)authorization\s*[:=]\s*[^,;]+", "Authorization: [redacted]", message
    )
    message = " ".join(message.split())[:300]
    return f"{message} (code {code})" if code else message


def post_with_retry(url: str, api_key: str, *, json: dict[str, Any]) -> httpx.Response:
    """Post once, retrying a single rate-limit or provider-server failure."""
    for attempt in range(2):
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json=json,
                timeout=60.0,
            )
        except httpx.HTTPError:
            raise RuntimeError(
                "OpenRouter speech request failed due to a network error"
            ) from None
        if response.status_code not in (429, 500, 502, 503, 504) or attempt:
            return response
        time.sleep(0.25)
    return response


def raise_for_openrouter(response: httpx.Response, api_key: str) -> None:
    """Map common OpenRouter status codes to safe, actionable messages."""
    if response.is_success:
        return
    status = response.status_code
    reason = safe_error(response, api_key)
    if status == 401:
        raise RuntimeError(
            "OpenRouter rejected the key (401); check OPENROUTER_API_KEY"
        )
    if status == 402:
        raise RuntimeError(f"OpenRouter has no available credits (402): {reason}")
    if status == 404:
        raise RuntimeError(f"OpenRouter speech model was not found (404): {reason}")
    if status == 400:
        raise RuntimeError(f"OpenRouter rejected the speech request (400): {reason}")
    raise RuntimeError(f"OpenRouter speech request failed ({status}): {reason}")
