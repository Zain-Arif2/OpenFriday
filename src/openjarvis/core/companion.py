"""Companion routing helpers for live facts, citations, and honesty retries."""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlparse

LiveRoute = Literal["weather", "web_search", "direct"]

_WEATHER_RE = re.compile(
    r"\b(?:weather|forecast|temperature|rain|umbrella|humidity|mausam)\b|मौसम|वेदर",
    re.IGNORECASE,
)

_CURRENT_FACT_RE = re.compile(
    r"\b(?:latest|news|today|tonight|yesterday|current|price|stock|bitcoin|exchange\s+rate|"
    r"score|match|winner|schedule|who\s+won|right\s+now|breaking|recent)\b",
    re.IGNORECASE,
)

_NO_LIVE_DATA_RE = re.compile(
    r"(?:don't|do not|cannot|can't)\s+have\s+access\s+to\s+(?:real[- ]time|live|current)\s+(?:data|info|information)"
    r"|i(?:'m| am)\s+a\s+text[- ]based\s+ai"
    r"|my\s+knowledge\s+cutoff",
    re.IGNORECASE,
)


def classify_live_info_query(text: str) -> LiveRoute:
    """Route current/local/numeric factual questions to tools; reasoning stays direct."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "direct"
    if _WEATHER_RE.search(cleaned):
        return "weather"
    if _CURRENT_FACT_RE.search(cleaned):
        return "web_search"
    return "direct"


def format_source_citation(url: str) -> str:
    """Return a clean short hostname (e.g. ``reuters.com``) for spoken citation."""
    try:
        host = urlparse((url or "").strip()).netloc.lower()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def needs_tool_retry(reply: str, *, tools_enabled: bool = True) -> bool:
    """Return True if *reply* falsely denies live-data access while tools are enabled."""
    if not tools_enabled:
        return False
    return bool(_NO_LIVE_DATA_RE.search(reply or ""))


def resolve_live_reply(
    reply: str,
    *,
    tools_enabled: bool = True,
    retry_fn: Any = None,
    offline_note: str = "I can't reach live data right now, sir, so this may be out of date.",
) -> str:
    """Retry once with tool use if the model denied live access; else return honest fallback."""
    if not needs_tool_retry(reply, tools_enabled=tools_enabled):
        return reply
    if callable(retry_fn):
        retried = str(retry_fn() or "").strip()
        if retried and not needs_tool_retry(retried, tools_enabled=tools_enabled):
            return retried
    return offline_note


__all__ = [
    "LiveRoute",
    "classify_live_info_query",
    "format_source_citation",
    "needs_tool_retry",
    "resolve_live_reply",
]

