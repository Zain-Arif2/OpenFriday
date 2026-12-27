"""Deterministic final formatting for OpenFriday's daily skills."""

from __future__ import annotations

import re
from datetime import date

from openjarvis.core.types import ToolResult
from openjarvis.tools.think import ThinkTool

_TASK_LINE = re.compile(
    r"^\s*([\w-]+):\s*(.*?)(?:\s+\(due\s+(\d{4}-\d{2}-\d{2})\))?"
    r"(?:\s+\[OVERDUE\])?\s*$"
)
_REPO_LINE = re.compile(
    r"^\s*(.+?):\s*(\d+)d?\s+since\s+push\b.*?(?:pushed_at=(\d{4}-\d{2}-\d{2}))?"
)


def triage_tasks(text: str, *, today: date | None = None) -> str:
    """Rank open task lines: overdue, dated, then undated; keep stable ties."""
    current = today or date.today()
    tasks: list[tuple[int, str, int, str, str | None]] = []
    for index, line in enumerate(text.splitlines()):
        match = _TASK_LINE.match(line)
        if not match:
            continue
        task_id, title, due_text = match.groups()
        due = due_text or None
        overdue = bool(due and due < current.isoformat())
        group = 0 if overdue else 1 if due else 2
        tasks.append((group, due or "9999-12-31", index, task_id, title.strip()))

    if not tasks:
        return "No open tasks to triage."

    tasks.sort(key=lambda item: (item[0], item[1], item[2]))
    lines = ["Top open tasks (overdue, then due date, then undated):"]
    for rank, (group, due, _index, task_id, title) in enumerate(tasks[:3], 1):
        if group == 0:
            reason = f"Overdue since {due}; handle this first."
        elif group == 1:
            reason = f"Due {due}; this is the next deadline."
        else:
            reason = "No due date; take it after dated tasks."
        lines.append(f"{rank}. {title} [{task_id}] — {reason}")
    return "\n".join(lines)


def oldest_repositories(text: str) -> str:
    """Show up to three repositories with the oldest pushes in tool output."""
    if "GITHUB_USER is not set" in text:
        return "Set GITHUB_USER in your terminal, then rerun the skill."

    repositories: list[tuple[int, str, str | None]] = []
    for line in text.splitlines():
        match = _REPO_LINE.match(line)
        if match:
            name, days_text, pushed = match.groups()
            repositories.append((int(days_text), name.strip(), pushed))
    if not repositories:
        return text.strip() or "No repositories were returned by GitHub."

    repositories.sort(key=lambda item: (-item[0], item[1].casefold()))
    lines = ["Three repositories with the oldest last push:"]
    for name, (days, _repo_name, pushed) in enumerate(repositories[:3], 1):
        pushed_text = f"; last pushed {pushed}" if pushed else ""
        lines.append(f"{name}. {_repo_name} — {days} days since push{pushed_text}.")
    return "\n".join(lines)


class DeterministicSkillThinkTool(ThinkTool):
    """Use deterministic skill-specific formatting without an LLM call."""

    def __init__(self, skill_name: str) -> None:
        self._skill_name = skill_name

    def execute(self, **params: object) -> ToolResult:
        source = str(params.get("thought", ""))
        if self._skill_name == "task-triage":
            output = triage_tasks(source)
        elif self._skill_name == "repo-health-check":
            output = oldest_repositories(source)
        else:
            output = source.strip() or "No skill output was returned."
        return ToolResult(self.tool_id, output, success=True)


__all__ = ["DeterministicSkillThinkTool", "oldest_repositories", "triage_tasks"]
