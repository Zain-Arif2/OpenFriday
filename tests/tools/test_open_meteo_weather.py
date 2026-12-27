"""Mocked tests for the key-free Open-Meteo weather tool."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from openjarvis.tools.open_meteo_weather import (
    FORECAST_URL,
    GEOCODING_URL,
    OpenMeteoWeatherTool,
    _get_json_with_retry,
    weather_code_to_words,
)


def _geo_payload(name: str = "Faisalabad", lat: float = 31.42, lon: float = 73.08) -> dict:
    return {"results": [{"name": name, "latitude": lat, "longitude": lon}]}


def _forecast_payload() -> dict:
    return {
        "current": {
            "temperature_2m": 18.2,
            "apparent_temperature": 17.5,
            "relative_humidity_2m": 45,
            "wind_speed_10m": 9.4,
            "weather_code": 0,
        },
        "daily": {
            "temperature_2m_max": [24.1, 25.0],
            "temperature_2m_min": [11.3, 12.0],
            "precipitation_probability_max": [10, 40],
        },
    }


def test_weather_code_mapping() -> None:
    assert weather_code_to_words(0) == "clear"
    assert weather_code_to_words(61) == "light rain"
    assert weather_code_to_words(95) == "thunderstorm"
    assert weather_code_to_words(999) == "changing conditions"


def test_weather_tool_returns_grounded_reply() -> None:
    def fake_get(url, *, params):
        if url == GEOCODING_URL:
            return _geo_payload(params["name"])
        assert url == FORECAST_URL
        return _forecast_payload()

    with patch("openjarvis.tools.open_meteo_weather._get_json_with_retry", side_effect=fake_get):
        res = OpenMeteoWeatherTool().execute(city="Faisalabad")

    assert res.success is True
    assert res.content == "It's 18 degrees and clear in Faisalabad, sir. High 24, low 11."
    assert res.metadata["temperature_c"] == 18.2


def test_weather_tool_city_order_asks_when_unset() -> None:
    with patch("openjarvis.tools.open_meteo_weather._resolve_configured_city", return_value=""):
        res = OpenMeteoWeatherTool().execute()
    assert res.success is False
    assert res.content == "Which city, sir?"
    assert res.metadata.get("needs_city") is True


def test_weather_tool_unknown_city_and_network_error() -> None:
    with patch("openjarvis.tools.open_meteo_weather._get_json_with_retry", return_value={"results": []}):
        missing = OpenMeteoWeatherTool().execute(city="NoSuchPlaceXYZ")
    assert missing.success is False
    assert "couldn't find" in missing.content.lower()

    with patch(
        "openjarvis.tools.open_meteo_weather._get_json_with_retry",
        side_effect=RuntimeError("offline"),
    ):
        offline = OpenMeteoWeatherTool().execute(city="Lahore")
    assert offline.success is False
    assert "couldn't reach" in offline.content.lower()


def test_weather_host_guard_blocks_non_open_meteo_hosts() -> None:
    with pytest.raises(ValueError, match="Blocked weather host"):
        _get_json_with_retry("https://evil.example.com/api", params={})
    with pytest.raises(ValueError, match="Blocked weather host"):
        _get_json_with_retry("http://api.open-meteo.com/v1/forecast", params={})

