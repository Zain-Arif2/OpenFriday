"""Tests verifying OrchestratorAgent receives tool schemas and retry fallback."""

from __future__ import annotations

from typing import Any

from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.persona import (
    HONEST_FALLBACK_LINE,
    claims_no_computer_access,
    enforce_capability_honesty,
)
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


class _DummyTool(BaseTool):
    def __init__(self, name: str) -> None:
        self.tool_id = name
        self._name = name

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._name,
            description=f"Dummy {self._name} tool",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, **params: Any) -> ToolResult:
        return ToolResult(self.tool_id, f"{self._name} ok", success=True)


class _CapturingEngine:
    def __init__(self) -> None:
        self.seen_tools: list[list[str]] = []

    def generate(self, messages: Any, **kwargs: Any) -> dict[str, Any]:
        tools = kwargs.get("tools") or []
        names = [
            (t.get("function", {}).get("name") if isinstance(t, dict) else str(t))
            for t in tools
        ]
        self.seen_tools.append(names)
        return {"content": "I checked your tools, sir."}


def test_orchestrator_passes_tool_schemas_to_engine() -> None:
    engine = _CapturingEngine()
    tools = [
        _DummyTool("open_app"),
        _DummyTool("weather"),
        _DummyTool("task_tracker"),
        _DummyTool("github_repos"),
    ]
    agent = OrchestratorAgent(engine, "mock-model", tools=tools)
    res = agent.run("Can you help me check things?")
    assert res.content
    assert engine.seen_tools, "engine.generate should have been called"
    passed = set(engine.seen_tools[0])
    assert {"open_app", "weather", "task_tracker", "github_repos"}.issubset(passed)


def test_enforce_capability_honesty_retries_once_then_falls_back() -> None:
    calls = 0

    def bad_retry() -> str:
        nonlocal calls
        calls += 1
        return "I don't have access to real-time data."

    assert claims_no_computer_access("I can't open apps.") is True
    out = enforce_capability_honesty(
        "I don't have access to real-time data.",
        retry_fn=bad_retry,
    )
    assert calls == 1
    assert out == HONEST_FALLBACK_LINE

    def good_retry() -> str:
        return "It's 18 degrees and clear in Faisalabad, sir."

    fixed = enforce_capability_honesty(
        "I don't have access to real-time data.",
        retry_fn=good_retry,
    )
    assert fixed == "It's 18 degrees and clear in Faisalabad, sir."

