"""Shared safe HTTP helpers for OpenRouter speech backends."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

BASE_URL = "https://openrouter.ai/api/v1"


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
                for field in ("raw", "provider_name"):
                    value = metadata.get(field)
                    if isinstance(value, str) and value.strip():
                        pieces.append(value.strip())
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
    reason = safe_error(response, api_key)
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
