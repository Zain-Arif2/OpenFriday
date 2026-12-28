"""Create a deterministic, data-grounded developer standup."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, timedelta
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from openjarvis.agents._stubs import AgentContext, AgentResult, ToolUsingAgent
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import Message, Role, ToolCall, ToolResult

logger = logging.getLogger(__name__)
_DEFAULT_NEWS_FEED = "https://feeds.bbci.co.uk/news/technology/rss.xml"
_TASK_LINE = re.compile(
    r"^(?P<id>[a-fA-F0-9]{8}): (?P<title>.*?)"
    r"(?: \(due (?P<due>\d{4}-\d{2}-\d{2})\))?"
    r"(?: \[OVERDUE\])?$"
)
_REPO_LINE = re.compile(
    r"^(?P<name>.+?): (?P<days>\d+)d since push, (?P<stars>\d+) stars, "
    r"(?P<issues>\d+) open issues(?P<stale> \[STALE\])?"
    r"(?:, pushed_at=(?P<pushed>\d{4}-\d{2}-\d{2}))?$"
)


def _parse_data(task_report: str, repo_report: str, today: date) -> dict[str, Any]:
    """Convert tool results into a small DATA block with absolute dates."""
    tasks = []
    task_error = ""
    if "unavailable:" in task_report:
        task_error = task_report.split("unavailable:", 1)[1].strip()
    elif task_report.strip() != "No open tasks.":
        for line in task_report.splitlines():
            match = _TASK_LINE.match(line.strip())
            if not match:
                continue
            item = match.groupdict()
            due = item["due"]
            tasks.append(
                {
                    "id": item["id"],
                    "title": item["title"].strip(),
                    "due_date": due,
                    "days_until_due": (date.fromisoformat(due) - today).days
                    if due
                    else None,
                }
            )

    repositories = []
    repo_error = ""
    if "unavailable:" in repo_report:
        repo_error = repo_report.split("unavailable:", 1)[1].strip()
    elif repo_report.startswith(("Could not fetch", "No GitHub username")):
        repo_error = repo_report
    else:
        for line in repo_report.splitlines():
            match = _REPO_LINE.match(line.strip())
            if not match:
                continue
            item = match.groupdict()
            days = int(item["days"])
            pushed = item["pushed"] or (today - timedelta(days=days)).isoformat()
            repositories.append(
                {
                    "name": item["name"].strip(),
                    "last_pushed": pushed,
                    "days_since_push": days,
                    "stale": bool(item["stale"]) or days > 30,
                    "open_issues": int(item["issues"]),
                }
            )
    return {
        "today": today.isoformat(),
        "tasks": tasks,
        "task_error": task_error,
        "repositories": repositories,
        "repo_error": repo_error,
    }


def _deterministic_standup(data: dict[str, Any]) -> str:
    """Render facts directly from normalized tool data."""
    if data["tasks"]:
        entries = []
        for task in data["tasks"][:3]:
            if task["due_date"]:
                due = (
                    f"due {task['due_date']} ({task['days_until_due']} days from today)"
                )
            else:
                due = "no due date"
            entries.append(f"{task['id']} {task['title']} - {due}")
        task_line = "Tasks: " + "; ".join(entries)
    elif data["task_error"]:
        task_line = f"Tasks: unavailable ({data['task_error']})"
    else:
        task_line = "Tasks: nothing to report."

    if data["repositories"]:
        entries = [
            f"{repo['name']} - last pushed {repo['last_pushed']}, "
            f"{'stale' if repo['stale'] else 'recent'}, "
            f"{repo['open_issues']} open issues"
            for repo in data["repositories"][:3]
        ]
        repo_line = "Repositories: " + "; ".join(entries)
    elif data["repo_error"]:
        repo_line = f"Repositories: unavailable ({data['repo_error']})"
    else:
        repo_line = "Repositories: nothing to report."
    return f"{task_line}\n{repo_line}"


def _model_answer_is_grounded(content: str, data: dict[str, Any]) -> bool:
    """Accept model text only when it exactly matches the data-only renderer."""
    return content.strip() == _deterministic_standup(data)


def _standup_data(task_report: str, repo_report: str) -> dict[str, Any]:
    data = _parse_data(task_report, repo_report, date.today())
    stale_repositories = [repo for repo in data["repositories"] if repo["stale"]]
    data["repositories"] = (stale_repositories or data["repositories"])[:3]
    return data


def _append_news(content: str) -> str:
    feed_url = os.environ.get("FRIDAY_NEWS_RSS_URL", "").strip() or _DEFAULT_NEWS_FEED
    try:
        from openjarvis.connectors.news_rss import NewsRSSConnector

        host = (urlparse(feed_url).hostname or "").lower()
        source = "BBC News" if host.endswith("bbci.co.uk") else ""
        headlines = NewsRSSConnector().fetch_headlines(
            feed_url, source=source, limit=3, timeout=5.0
        )
    except (OSError, ValueError, SyntaxError, httpx.HTTPError) as exc:
        logger.warning("dev_standup news feed unavailable (%s)", type(exc).__name__)
        return f"{content}\nIT News: unavailable."

    if not headlines:
        return f"{content}\nIT News: unavailable."
    news_lines = [
        f"- {item['title']} | {item['source']} | {item['published_at']}"
        for item in headlines
    ]
    return f"{content}\nIT News:\n" + "\n".join(news_lines)


def deterministic_standup_from_tools() -> str:
    """Render task, repository, and RSS data without initializing a model."""
    from openjarvis.tools.github_repos import GitHubReposTool
    from openjarvis.tools.task_tracker import TaskTrackerTool

    reports = []
    for name, tool_factory, arguments in (
        ("task_tracker", TaskTrackerTool, {"action": "list"}),
        ("github_repos", GitHubReposTool, {}),
    ):
        try:
            result = tool_factory().execute(**arguments)
            report = result.content
            if not result.success:
                report = f"{name} unavailable: {report}"
        except Exception as exc:
            logger.warning("dev_standup %s tool failed (%s)", name, type(exc).__name__)
            report = f"{name} unavailable: tool error"
        reports.append(report)
    content = _deterministic_standup(_standup_data(reports[0], reports[1]))
    return _append_news(content)


@AgentRegistry.register("dev_standup")
class DevStandupAgent(ToolUsingAgent):
    """Gather task and repository status, then create one concise briefing."""

    agent_id = "dev_standup"

    def run(
        self,
        input: str,
        context: Optional[AgentContext] = None,
        **kwargs: Any,
    ) -> AgentResult:
        self._emit_turn_start(input)
        available = {tool.spec.name for tool in self._tools}
        results: list[ToolResult] = []
        for name, arguments in (
            ("task_tracker", {"action": "list"}),
            ("github_repos", {}),
        ):
            if name not in available:
                result = ToolResult(
                    tool_name=name,
                    content=f"{name} unavailable: tool was not enabled.",
                    success=False,
                )
            else:
                try:
                    result = self._executor.execute(
                        ToolCall(
                            id=f"dev-standup-{name}",
                            name=name,
                            arguments=json.dumps(arguments),
                        )
                    )
                except Exception as exc:
                    result = ToolResult(
                        tool_name=name,
                        content=f"{name} unavailable: {exc}",
                        success=False,
                    )
            if not result.success:
                result.content = f"{name} unavailable: {result.content}"
            results.append(result)

        result_map = {item.tool_name: item.content for item in results}
        data = _standup_data(
            result_map.get("task_tracker", ""), result_map.get("github_repos", "")
        )
        data_block = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        system_prompt = (
            "You are Friday, the assistant of OpenFriday. Write a plain-text "
            "standup under 120 words using ONLY the JSON DATA supplied by the "
            "user. Never invent repositories, task IDs, dates, counts, or status. "
            "Never add news, calendar events, weekdays, or other sources. Use "
            "absolute dates and the provided days_until_due values; do not say "
            "tomorrow/yesterday. If a section has no data, say 'nothing to report'; "
            "if a source failed, repeat its error briefly. No motivational filler. "
            "Format exactly two lines beginning 'Tasks:' and 'Repositories:'. "
            "For every task include its exact id, title, due date and day count. "
            "For every repository include its exact name, last_pushed date, stale "
            "or recent status, and open_issues count. List stale repositories first."
        )
        messages = [
            Message(role=Role.SYSTEM, content=system_prompt),
            Message(role=Role.USER, content=f"DATA {data_block}"),
        ]
        prompt_chars = sum(len(message.text) for message in messages)
        previous_temperature = self._temperature
        previous_max_tokens = self._max_tokens
        self._temperature = 0.0
        self._max_tokens = min(previous_max_tokens, 128)
        output_path = "model"
        try:
            try:
                generated = self._generate(messages)
                content = self._strip_think_tags(generated.get("content", "")).strip()
                if not _model_answer_is_grounded(content, data):
                    output_path = "deterministic_ungrounded_model_answer"
                    content = _deterministic_standup(data)
            except Exception as exc:
                logger.warning(
                    "dev_standup model call failed (%s); using deterministic DATA",
                    type(exc).__name__,
                )
                output_path = "deterministic_model_error"
                content = _deterministic_standup(data)
        finally:
            self._temperature = previous_temperature
            self._max_tokens = previous_max_tokens
        words = content.split()
        if len(words) > 120:
            content = " ".join(words[:120])
        content = _append_news(content)
        logger.info(
            "dev_standup output_path=%s approximate_prompt_tokens=%d",
            output_path,
            (prompt_chars + 3) // 4,
        )
        self._emit_turn_end(turns=1, content_length=len(content))
        return AgentResult(content=content, tool_results=results, turns=1)


__all__ = [
    "DevStandupAgent",
    "deterministic_standup_from_tools",
    "_deterministic_standup",
    "_model_answer_is_grounded",
    "_parse_data",
]
