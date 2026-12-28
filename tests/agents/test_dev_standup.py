"""Tests for the one-call developer standup agent."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from openjarvis.agents._stubs import AgentResult
from openjarvis.agents.dev_standup import (
    DevStandupAgent,
    _deterministic_standup,
    _model_answer_is_grounded,
    _parse_data,
)
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@pytest.fixture(autouse=True)
def _avoid_live_news_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    from openjarvis.connectors.news_rss import NewsRSSConnector

    monkeypatch.setattr(NewsRSSConnector, "fetch_headlines", lambda *a, **k: [])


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
        "content": "Tasks: nothing to report.\nRepositories: nothing to report.",
        "usage": {},
    }
    return DevStandupAgent(engine, "stub-model", tools=list(tools)), engine


def test_dev_standup_uses_compact_data_block_and_zero_temperature() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "aabbccdd: Ship the patch (due 2027-01-15)"),
        _tool(
            "github_repos",
            "OldRepo: 45d since push, 2 stars, 1 open issues [STALE], "
            "pushed_at=2026-11-07",
        ),
    )
    result = agent.run("standup")

    assert isinstance(result, AgentResult)
    assert result.turns == 1
    assert engine.generate.call_count == 1
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert "ONLY the JSON DATA" in prompt
    assert "Ship the patch" in prompt
    assert "OldRepo" in prompt
    data = json.loads(prompt.rsplit("\nDATA ", 1)[1])
    assert (
        data["tasks"][0]["days_until_due"]
        == (date.fromisoformat("2027-01-15") - date.today()).days
    )
    assert engine.generate.call_args.kwargs["temperature"] == 0.0
    assert engine.generate.call_args.kwargs["max_tokens"] <= 128


def test_dev_standup_returns_result_when_github_fails() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "task output: Ship the patch"),
        _tool("github_repos", "HTTP 403", success=False),
    )
    result = agent.run("standup")
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert "task_tracker unavailable" not in prompt
    assert '"repo_error":"HTTP 403"' in prompt
    assert result.content


def test_dev_standup_returns_result_when_tasks_fail() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "corrupt task file", success=False),
        _tool("github_repos", "repo output: OldRepo is stale"),
    )
    result = agent.run("standup")
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert '"task_error":"corrupt task file"' in prompt
    assert '"repositories":[]' in prompt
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
    assert "Tasks: nothing to report." in result.content
    assert "OpenFriday" in result.content
    assert "last pushed" in result.content
    assert engine.generate.call_args.kwargs["max_tokens"] <= 128


def test_invented_repository_is_rejected_for_deterministic_data_template() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "aabbccdd: Review README (due 2027-01-15)"),
        _tool(
            "github_repos",
            "ActualRepo: 45d since push, 2 stars, 1 open issues [STALE], "
            "pushed_at=2026-11-07",
        ),
    )
    engine.generate.return_value["content"] = (
        "Tasks: aabbccdd due tomorrow.\nRepositories: Voxly needs attention."
    )

    result = agent.run("standup")

    assert "ActualRepo" in result.content
    assert "Voxly" not in result.content
    assert "2027-01-15" in result.content
    assert "tomorrow" not in result.content.lower()


def test_dev_standup_rejects_unprovided_weekday_news_and_calendar() -> None:
    today = date.today()
    due = (today + timedelta(days=2)).isoformat()
    pushed = (today - timedelta(days=40)).isoformat()
    agent, engine = _agent(
        _tool("task_tracker", f"aabbccdd: Ship release (due {due})"),
        _tool(
            "github_repos",
            f"ActualRepo: 40d since push, 2 stars, 1 open issues [STALE], "
            f"pushed_at={pushed}",
        ),
    )
    engine.generate.return_value["content"] = (
        f"Tasks: aabbccdd Ship release due {due} "
        "(2 days from today), Monday.\n"
        f"Repositories: ActualRepo - last pushed {pushed}, stale, "
        "1 open issues. Today's news headline is invented and a calendar "
        "event is fabricated."
    )

    result = agent.run("standup")

    assert result.content == (
        f"Tasks: aabbccdd Ship release - due {due} (2 days from today)\n"
        f"Repositories: ActualRepo - last pushed {pushed}, stale, 1 open issues\n"
        "IT News: unavailable."
    )


def test_dev_standup_falls_back_on_ollama_runtime_404(caplog) -> None:
    agent, engine = _agent(
        _tool("task_tracker", "aabbccdd: Review README (due 2027-01-15)"),
        _tool(
            "github_repos",
            "ActualRepo: 45d since push, 2 stars, 1 open issues [STALE], "
            "pushed_at=2026-11-07",
        ),
    )
    engine.generate.side_effect = RuntimeError(
        "Ollama returned 404: model was not found"
    )

    result = agent.run("standup")

    assert "aabbccdd Review README" in result.content
    assert "ActualRepo" in result.content
    assert "IT News: unavailable." in result.content
    assert "Ollama returned 404" not in result.content
    assert "using deterministic DATA" in caplog.text


def test_deterministic_standup_collects_data_without_model() -> None:
    from unittest.mock import patch

    from openjarvis.agents.dev_standup import deterministic_standup_from_tools

    with (
        patch("openjarvis.tools.task_tracker.TaskTrackerTool") as task_tool,
        patch("openjarvis.tools.github_repos.GitHubReposTool") as repos_tool,
    ):
        task_tool.return_value.execute.return_value = ToolResult(
            "task_tracker", "aabbccdd: Review README (due 2027-01-15)"
        )
        repos_tool.return_value.execute.return_value = ToolResult(
            "github_repos",
            "ActualRepo: 45d since push, 2 stars, 1 open issues [STALE], "
            "pushed_at=2026-11-07",
        )

        result = deterministic_standup_from_tools()

    assert "aabbccdd Review README" in result
    assert "ActualRepo" in result
    assert "IT News: unavailable." in result


def test_parse_data_computes_days_and_template_uses_only_source_entities() -> None:
    data = _parse_data(
        "aabbccdd: Review README (due 2027-01-15)",
        "ActualRepo: 31d since push, 2 stars, 1 open issues [STALE], "
        "pushed_at=2026-12-01",
        date(2027, 1, 10),
    )
    output = _deterministic_standup(data)

    assert data["tasks"][0]["days_until_due"] == 5
    assert "aabbccdd Review README" in output
    assert "2027-01-15 (5 days from today)" in output
    assert "ActualRepo" in output
    assert "2026-12-01" in output
    assert _model_answer_is_grounded(output, data)


def test_dev_standup_prioritizes_stale_repositories_in_compact_data() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "No open tasks."),
        _tool(
            "github_repos",
            "Fresh: 2d since push, 1 stars, 0 open issues, pushed_at=2027-01-08\n"
            "OldOne: 40d since push, 0 stars, 1 open issues [STALE], "
            "pushed_at=2026-12-01\n"
            "OldTwo: 50d since push, 0 stars, 0 open issues [STALE], "
            "pushed_at=2026-11-21\n"
            "OldThree: 60d since push, 0 stars, 0 open issues [STALE], "
            "pushed_at=2026-11-11\n"
            "OldFour: 70d since push, 0 stars, 0 open issues [STALE], "
            "pushed_at=2026-11-01",
        ),
    )

    agent.run("standup")
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    data = json.loads(prompt.rsplit("\nDATA ", 1)[1])

    assert [repo["name"] for repo in data["repositories"]] == [
        "OldOne",
        "OldTwo",
        "OldThree",
    ]


def test_failed_github_still_reports_tasks_and_failure_plainly() -> None:
    agent, engine = _agent(
        _tool("task_tracker", "aabbccdd: Review README (due 2027-01-15)"),
        _tool("github_repos", "HTTP 403", success=False),
    )
    engine.generate.side_effect = TimeoutError("model timed out")

    result = agent.run("standup")

    assert "aabbccdd Review README" in result.content
    assert "Repositories: unavailable" in result.content
    assert "HTTP 403" in result.content


def test_dev_standup_appends_feed_headlines_after_tasks_and_repos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openjarvis.connectors.news_rss import NewsRSSConnector

    fetch_headlines = MagicMock(
        return_value=[
            {
                "title": "A verified technology headline",
                "source": "BBC News",
                "published_at": "2026-04-01 10:00 UTC",
            }
        ]
    )
    monkeypatch.setattr(NewsRSSConnector, "fetch_headlines", fetch_headlines)
    monkeypatch.setenv("FRIDAY_NEWS_RSS_URL", "https://example.com/feed.xml")
    agent, engine = _agent(
        _tool("task_tracker", "No open tasks."),
        _tool("github_repos", "No GitHub username configured."),
    )

    result = agent.run("standup")

    assert result.content.endswith(
        "IT News:\n- A verified technology headline | BBC News | 2026-04-01 10:00 UTC"
    )
    fetch_headlines.assert_called_once_with(
        "https://example.com/feed.xml", source="", limit=3, timeout=5.0
    )
    prompt = "\n".join(message.text for message in engine.generate.call_args.args[0])
    assert "A verified technology headline" not in prompt


def test_dev_standup_uses_default_bbc_feed_with_five_second_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openjarvis.connectors.news_rss import NewsRSSConnector

    fetch_headlines = MagicMock(return_value=[])
    monkeypatch.setattr(NewsRSSConnector, "fetch_headlines", fetch_headlines)
    monkeypatch.delenv("FRIDAY_NEWS_RSS_URL", raising=False)
    agent, _engine = _agent(
        _tool("task_tracker", "No open tasks."),
        _tool("github_repos", "No GitHub username configured."),
    )

    agent.run("standup")

    fetch_headlines.assert_called_once_with(
        "https://feeds.bbci.co.uk/news/technology/rss.xml",
        source="BBC News",
        limit=3,
        timeout=5.0,
    )


def test_dev_standup_reports_news_unavailable_without_dropping_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openjarvis.connectors.news_rss import NewsRSSConnector

    monkeypatch.setattr(
        NewsRSSConnector,
        "fetch_headlines",
        MagicMock(side_effect=TimeoutError("private failure detail")),
    )
    agent, _engine = _agent(
        _tool("task_tracker", "No open tasks."),
        _tool("github_repos", "No GitHub username configured."),
    )

    result = agent.run("standup")

    assert result.content.startswith("Tasks: nothing to report.\n")
    assert "Repositories: unavailable" in result.content
    assert result.content.endswith("IT News: unavailable.")
    assert "private failure detail" not in result.content


def test_model_failure_logs_one_short_warning_and_uses_deterministic_data(
    caplog,
) -> None:
    agent, engine = _agent(
        _tool("task_tracker", "No open tasks."),
        _tool("github_repos", "No repos configured."),
    )
    engine.generate.side_effect = TimeoutError("request details should not be logged")

    result = agent.run("standup")

    assert result.content == (
        "Tasks: nothing to report.\n"
        "Repositories: nothing to report.\n"
        "IT News: unavailable."
    )
    warnings = [
        record
        for record in caplog.records
        if "dev_standup model call failed" in record.message
    ]
    assert len(warnings) == 1
    assert "TimeoutError" in warnings[0].message
    assert "request details" not in warnings[0].message
    assert not warnings[0].exc_info


def test_dev_standup_is_registered() -> None:
    AgentRegistry.register_value("dev_standup", DevStandupAgent)
    assert AgentRegistry.contains("dev_standup")
