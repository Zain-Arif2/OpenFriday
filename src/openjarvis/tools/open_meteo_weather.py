"""Read-only, key-free weather tool backed by Open-Meteo (HTTPS only)."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote_plus

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ALLOWED_WEATHER_HOSTS = frozenset(
    {"geocoding-api.open-meteo.com", "api.open-meteo.com"}
)
REQUEST_TIMEOUT_SECONDS = 8.0

# WMO weather interpretation codes mapped to concise spoken words.
WMO_WEATHER_CODES: dict[int, str] = {
    0: "clear",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "foggy",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "heavy freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light rain showers",
    81: "rain showers",
    82: "heavy rain showers",
    85: "snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with hail",
    99: "thunderstorm with heavy hail",
}


def weather_code_to_words(code: Any) -> str:
    """Map an Open-Meteo WMO ``weather_code`` to a short description."""
    try:
        return WMO_WEATHER_CODES.get(int(code), "changing conditions")
    except (TypeError, ValueError):
        return "changing conditions"


def _get_json_with_retry(url: str, *, params: dict[str, Any]) -> dict[str, Any]:
    """Fetch HTTPS JSON from one of the two allowed Open-Meteo hosts (1 retry)."""
    parsed_host = httpx.URL(url).host
    if not url.startswith("https://") or parsed_host not in ALLOWED_WEATHER_HOSTS:
        raise ValueError(f"Blocked weather host: {parsed_host}")
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = httpx.get(url, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
            if resp.status_code >= 500 and attempt == 0:
                time.sleep(0.2)
                continue
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, dict) else {}
        except (httpx.HTTPError, ValueError) as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.2)
    raise RuntimeError(f"Weather service unreachable: {last_exc}")


def _resolve_configured_city() -> str:
    try:
        from openjarvis.core.config import load_config

        cfg = load_config()
        persona_city = str(getattr(getattr(cfg, "persona", None), "city", "") or "").strip()
        if persona_city:
            return persona_city
        desktop_city = str(getattr(getattr(cfg, "desktop", None), "city", "") or "").strip()
        return desktop_city
    except Exception:
        return ""


@ToolRegistry.register("weather")
class OpenMeteoWeatherTool(BaseTool):
    """Fetch current weather and 2-day forecast from Open-Meteo (no API key)."""

    tool_id = "weather"
    is_local = False

    def __init__(self, *, default_city: str = "", honorific: str = "sir") -> None:
        self._default_city = default_city.strip()
        self._honorific = honorific.strip() or "sir"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="weather",
            description=(
                "Get real-time current weather, high/low temperature, wind, humidity, "
                "and rain probability for a city using Open-Meteo (no API key required)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name (for example, Lahore or London).",
                    },
                },
            },
            category="utility",
        )

    def execute(self, **params: Any) -> ToolResult:
        city = (
            str(params.get("city", "") or "").strip()
            or self._default_city
            or _resolve_configured_city()
        )
        if not city:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Which city, {self._honorific}?",
                success=False,
                metadata={"needs_city": True},
            )

        try:
            geo = _get_json_with_retry(
                GEOCODING_URL,
                params={"name": city, "count": 1},
            )
            results = geo.get("results") or []
            if not isinstance(results, list) or not results:
                return ToolResult(
                    tool_name=self.tool_id,
                    content=f"I couldn't find a city named '{city}', {self._honorific}.",
                    success=False,
                )
            place = results[0]
            lat = place["latitude"]
            lon = place["longitude"]
            resolved_name = str(place.get("name") or city)
            forecast = _get_json_with_retry(
                FORECAST_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": (
                        "temperature_2m,apparent_temperature,"
                        "relative_humidity_2m,wind_speed_10m,weather_code"
                    ),
                    "daily": (
                        "temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max"
                    ),
                    "timezone": "auto",
                    "forecast_days": 2,
                },
            )
        except Exception:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"I couldn't reach the weather service just now, {self._honorific}.",
                success=False,
            )

        current = forecast.get("current") or {}
        daily = forecast.get("daily") or {}
        temp = current.get("temperature_2m")
        feels = current.get("apparent_temperature")
        humidity = current.get("relative_humidity_2m")
        wind = current.get("wind_speed_10m")
        desc = weather_code_to_words(current.get("weather_code"))
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        rain_probs = daily.get("precipitation_probability_max") or []
        high = highs[0] if highs else None
        low = lows[0] if lows else None
        rain_prob = rain_probs[0] if rain_probs else None

        temp_str = f"{round(float(temp))} degrees" if temp is not None else "an unknown temperature"
        line1 = f"It's {temp_str} and {desc} in {resolved_name}, {self._honorific}."
        extras: list[str] = []
        if high is not None and low is not None:
            extras.append(f"High {round(float(high))}, low {round(float(low))}")
        if rain_prob is not None and float(rain_prob) >= 30:
            extras.append(f"{round(float(rain_prob))}% chance of rain")
        line2 = f" {'. '.join(extras)}." if extras else ""

        return ToolResult(
            tool_name=self.tool_id,
            content=f"{line1}{line2}".strip(),
            success=True,
            metadata={
                "city": resolved_name,
                "temperature_c": temp,
                "feels_like_c": feels,
                "humidity_percent": humidity,
                "wind_kmh": wind,
                "condition": desc,
                "high_c": high,
                "low_c": low,
                "rain_probability_percent": rain_prob,
                "search_url": f"https://www.google.com/search?q={quote_plus('weather ' + resolved_name)}",
            },
        )


__all__ = [
    "ALLOWED_WEATHER_HOSTS",
    "FORECAST_URL",
    "GEOCODING_URL",
    "OpenMeteoWeatherTool",
    "WMO_WEATHER_CODES",
    "weather_code_to_words",
]

