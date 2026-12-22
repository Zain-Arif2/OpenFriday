"""Create a deterministic, data-grounded developer standup."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any, Optional

from openjarvis.agents._stubs import AgentContext, AgentResult, ToolUsingAgent
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import Message, Role, ToolCall, ToolResult

logger = logging.getLogger(__name__)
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
_TASK_ID = re.compile(r"\b[a-fA-F0-9]{8}\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_RELATIVE_DATE = re.compile(r"\b(?:tomorrow|yesterday|next week|last week)\b", re.I)
_REPO_LABEL = re.compile(r"\brepositories\s*:\s*([^\n]+)", re.I)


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
    """Accept only the required two-line format with source-backed facts."""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if (
        len(lines) != 2
        or not lines[0].casefold().startswith("tasks:")
        or not lines[1].casefold().startswith("repositories:")
        or _RELATIVE_DATE.search(content)
    ):
        return False

    task_map = {task["id"].casefold(): task for task in data["tasks"]}
    found_ids = _TASK_ID.findall(lines[0])
    if any(task_id.casefold() not in task_map for task_id in found_ids):
        return False
    if data["tasks"] and not found_ids:
        return False
    for task_id in found_ids:
        task = task_map[task_id.casefold()]
        if task["title"] not in lines[0]:
            return False
        if task["due_date"] and (
            task["due_date"] not in lines[0]
            or str(task["days_until_due"]) not in lines[0]
        ):
            return False

    dates = {
        value
        for value in [data["today"]]
        + [task["due_date"] for task in data["tasks"]]
        + [repo["last_pushed"] for repo in data["repositories"]]
        if value
    }
    if not set(_DATE.findall(content)).issubset(dates):
        return False

    label = _REPO_LABEL.search(lines[1])
    if data["repositories"] and not label:
        return False
    repo_map = {repo["name"].casefold(): repo for repo in data["repositories"]}
    if label:
        for entry in label[1].split(";"):
            repo = next(
                (
                    value
                    for name, value in sorted(
                        repo_map.items(), key=lambda pair: len(pair[0]), reverse=True
                    )
                    if entry.strip().casefold().startswith(name)
                ),
                None,
            )
            if repo is None:
                return False
            expected = (
                repo["last_pushed"],
                "stale" if repo["stale"] else "recent",
                f"{repo['open_issues']} open issues",
            )
            if any(fact not in entry for fact in expected):
                return False

    if not data["tasks"] and not data["task_error"]:
        if "nothing to report" not in lines[0].casefold():
            return False
    if not data["repositories"] and not data["repo_error"]:
        if "nothing to report" not in lines[1].casefold():
            return False
    if data["task_error"] and data["task_error"].casefold() not in lines[0].casefold():
        return False
    if data["repo_error"] and data["repo_error"].casefold() not in lines[1].casefold():
        return False
    return True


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
            ("github_repos", {"username": ""}),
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
        data = _parse_data(
            result_map.get("task_tracker", ""),
            result_map.get("github_repos", ""),
            date.today(),
        )
        stale_repositories = [repo for repo in data["repositories"] if repo["stale"]]
        data["repositories"] = (stale_repositories or data["repositories"])[:3]
        data_block = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        system_prompt = (
            "You are Friday, the assistant of OpenFriday. Write a plain-text "
            "standup under 120 words using ONLY the JSON DATA supplied by the "
            "user. Never invent repositories, task IDs, dates, counts, or status. "
            "Use absolute dates and the provided days_until_due values; do not "
            "say tomorrow/yesterday. If a section has no data, say 'nothing to "
            "report'; if a source failed, repeat its error briefly. No motivational "
            "filler. Format exactly two lines beginning 'Tasks:' and 'Repositories:'. "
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
            except Exception:
                logger.exception(
                    "dev_standup model call failed; using deterministic DATA"
                )
                output_path = "deterministic_model_error"
                content = _deterministic_standup(data)
        finally:
            self._temperature = previous_temperature
            self._max_tokens = previous_max_tokens
        words = content.split()
        if len(words) > 120:
            content = " ".join(words[:120])
        logger.info(
            "dev_standup output_path=%s approximate_prompt_tokens=%d",
            output_path,
            (prompt_chars + 3) // 4,
        )
        self._emit_turn_end(turns=1, content_length=len(content))
        return AgentResult(content=content, tool_results=results, turns=1)


__all__ = [
    "DevStandupAgent",
    "_deterministic_standup",
    "_model_answer_is_grounded",
    "_parse_data",
]
