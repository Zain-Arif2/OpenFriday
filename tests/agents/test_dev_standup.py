"""Tests for the one-call developer standup agent."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from openjarvis.agents._stubs import AgentResult
from openjarvis.agents.dev_standup import DevStandupAgent
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


class _StubTool(BaseTool):
    def __init__(self, name: str, result: ToolResult) -> None:
        self.tool_id = name
        self._name = name
        self._result = result

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self._name, description="standup test tool")

    def execute(self, **params: Any) -> ToolResult:
        return self._result


def _tool(name: str, content: str, success: bool = True) -> _StubTool:
    return _StubTool(name, ToolResult(name, content, success=success))


def _agent(*tools: BaseTool) -> tuple[DevStandupAgent, MagicMock]:
    engine = MagicMock()
    engine.generate.return_value = {
        "content": "Three priorities. Old repo needs a release. Keep going!",
        "usage": {},
    }
    return DevStandupAgent(engine, "stub-model", tools=list(tools)), engine


def test_dev_standup_uses_both_tool_outputs_in_one_model_call() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "task output: Ship the patch"),
        _tool("github_repos", "repo output: OldRepo is stale"),
    )
    result = agent.run("standup")

    assert isinstance(result, AgentResult)
    assert result.turns == 1
    assert engine.generate.call_count == 1
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert "final user-facing developer standup" in prompt
    assert "do not explain your reasoning" in prompt
    assert "Ship the patch" in prompt
    assert "OldRepo is stale" in prompt


def test_dev_standup_returns_result_when_github_fails() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "task output: Ship the patch"),
        _tool("github_repos", "HTTP 403", success=False),
    )
    result = agent.run("standup")
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert "task_tracker unavailable" not in prompt
    assert "github_repos unavailable" in prompt
    assert result.content


def test_dev_standup_returns_result_when_tasks_fail() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "corrupt task file", success=False),
        _tool("github_repos", "repo output: OldRepo is stale"),
    )
    result = agent.run("standup")
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert "task_tracker unavailable" in prompt
    assert "OldRepo is stale" in prompt
    assert result.content


def test_dev_standup_strips_think_tags_and_caps_length() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "tasks"), _tool("github_repos", "repos")
    )
    engine.generate.return_value["content"] = (
        "<think>private reasoning</think> " + "word " * 130
    )
    result = agent.run("standup")
    assert "<think>" not in result.content
    assert "private reasoning" not in result.content
    assert len(result.content.split()) <= 120


def test_dev_standup_falls_back_when_model_returns_reasoning() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "No open tasks."),
        _tool(
            "github_repos", "OpenFriday: 45d since push, 2 stars, 1 open issues [STALE]"
        ),
    )
    engine.generate.return_value["content"] = (
        "We are given task data. We must output a standup. Let me reason about it."
    )

    result = agent.run("standup")

    assert "We are given" not in result.content
    assert "No open tasks are tracked" in result.content
    assert "OpenFriday needs attention" in result.content
    assert "45 days ago" in result.content
    assert engine.generate.call_args.kwargs["max_tokens"] <= 256


def test_dev_standup_is_registered() -> None:
    AgentRegistry.register_value("dev_standup", DevStandupAgent)
    assert AgentRegistry.contains("dev_standup")
