"""Proves every tool in GET /v1/friday/tools is genuinely registered in ToolRegistry."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import openjarvis.tools  # noqa: F401
from openjarvis.core.friday_tools import get_friday_tool_names
from openjarvis.core.registry import ToolRegistry
from openjarvis.tools.intent_router import route_intents


def test_every_friday_tool_is_registered_in_tool_registry() -> None:
    from openjarvis.agents.tool_resolver import ensure_registries_populated

    ensure_registries_populated()
    registered = set(ToolRegistry.keys())
    missing = [name for name in get_friday_tool_names(3) if name not in registered]
    assert missing == [], f"Listed Friday tools missing from ToolRegistry: {missing}"


def test_router_handles_window_list_and_screen_look() -> None:
    w_intents = route_intents("which windows are open?")
    assert len(w_intents) == 1
    assert w_intents[0].tool_name == "window_list"
    assert w_intents[0].min_level == 1

    s_intents = route_intents("what's on my screen?")
    assert len(s_intents) == 1
    assert s_intents[0].tool_name == "screen_look"
    assert s_intents[0].requires_approval is True
    assert s_intents[0].min_level == 1


def test_end_to_end_api_tools_status_and_commands() -> None:
    from openjarvis.server.app import create_app

    client = TestClient(create_app(engine=MagicMock(), model="test-model"))

    # 1. GET /v1/friday/tools
    r_tools = client.get("/v1/friday/tools")
    assert r_tools.status_code == 200
    tools_payload = r_tools.json()
    registered = set(ToolRegistry.keys())
    for t in tools_payload["tools"]:
        assert t in registered, f"Tool '{t}' from /v1/friday/tools is not registered!"

    # 2. GET /v1/daemon/status
    r_status = client.get("/v1/daemon/status")
    assert r_status.status_code == 200
    assert "running" in r_status.json()
    assert "camera_owner" in r_status.json()

    # 3. POST /v1/friday/command ("tell me the weather of Lahore today")
    fake_weather = MagicMock(
        success=True, content="It's 19 degrees and clear in Lahore, sir."
    )
    with patch(
        "openjarvis.tools.open_meteo_weather.OpenMeteoWeatherTool.execute",
        return_value=fake_weather,
    ):
        r_w = client.post(
            "/v1/friday/command", json={"text": "tell me the weather of Lahore today"}
        )
    assert r_w.status_code == 200
    assert r_w.json()["matched"] is True
    assert r_w.json()["success"] is True

    # 4. POST /v1/friday/command ("which windows are open?")
    fake_wins = MagicMock(success=True, content="* VS Code")
    with (
        patch(
            "openjarvis.tools._desktop_policy.get_effective_desktop_level",
            return_value=1,
        ),
        patch(
            "openjarvis.tools.friday_registered_tools.WindowListTool.execute",
            return_value=fake_wins,
        ),
    ):
        r_win = client.post(
            "/v1/friday/command", json={"text": "which windows are open?"}
        )
    assert r_win.status_code == 200
    assert r_win.json()["matched"] is True
    assert r_win.json()["success"] is True
