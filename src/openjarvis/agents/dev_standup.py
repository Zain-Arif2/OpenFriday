"""Create a short daily developer standup from tasks and GitHub repositories."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from openjarvis.agents._stubs import AgentContext, AgentResult, ToolUsingAgent
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import Message, Role, ToolCall, ToolResult

_REPO_STATUS = re.compile(
    r"^(?P<name>.+?): (?P<days>\d+)d since push, (?P<stars>\d+) stars, "
    r"(?P<issues>\d+) open issues(?P<stale> \[STALE\])?$"
)


def _fallback_standup(task_report: str, repo_report: str) -> str:
    """Build a short data-grounded briefing if the model returns analysis text."""
    task_lines = [
        line.strip()
        for line in task_report.splitlines()
        if line.strip() and line.strip() != "No open tasks."
    ][:3]
    priorities = (
        "Priorities: " + "; ".join(task_lines)
        if task_lines
        else "Priorities: No open tasks are tracked."
    )

    repositories = []
    for line in repo_report.splitlines():
        match = _REPO_STATUS.match(line.strip())
        if match:
            details = match.groupdict()
            repositories.append(
                (
                    bool(details["stale"]),
                    int(details["issues"]),
                    int(details["days"]),
                    details["name"],
                    details,
                )
            )
    if repositories:
        _, _, _, name, details = max(repositories)
        attention = (
            f"Repository: {name} needs attention: last push was "
            f"{details['days']} days ago, with {details['issues']} open issues."
        )
    elif repo_report.startswith("github_repos unavailable:"):
        attention = "Repository: GitHub status is unavailable right now."
    else:
        attention = "Repository: No repository status was available."

    return f"{priorities}\n{attention}\nKeep up the steady progress."


@AgentRegistry.register("dev_standup")
class DevStandupAgent(ToolUsingAgent):
    """Gather task and repository status, then generate one concise briefing."""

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
                results.append(
                    ToolResult(
                        tool_name=name,
                        content=f"{name} unavailable: tool was not enabled.",
                        success=False,
                    )
                )
                continue
            call = ToolCall(
                id=f"dev-standup-{name}",
                name=name,
                arguments=json.dumps(arguments),
            )
            try:
                result = self._executor.execute(call)
            except Exception as exc:
                result = ToolResult(
                    tool_name=name,
                    content=f"{name} unavailable: {exc}",
                    success=False,
                )
            if not result.success:
                result.content = f"{name} unavailable: {result.content}"
            results.append(result)

        task_report, repo_report = (result.content for result in results)
        messages = [
            Message(
                role=Role.SYSTEM,
                content=(
                    "Write a final user-facing developer standup in plain text, "
                    "under 100 words. Output only the briefing: do not explain "
                    "your reasoning, quote these instructions, or describe the "
                    "input data. Include up to 3 task priorities; if there are no "
                    "open tasks, say that clearly. Name one repository needing "
                    "attention and give a reason supported by the repository data. "
                    "Finish with one encouraging sentence. Use only the task and "
                    "repository data supplied below. If a source is unavailable, "
                    "say so briefly and do not invent facts."
                ),
            ),
            Message(
                role=Role.USER,
                content=(
                    f"Task tracker data:\n{task_report}\n\n"
                    f"GitHub repository data:\n{repo_report}"
                ),
            ),
        ]
        configured_max_tokens = self._max_tokens
        self._max_tokens = min(configured_max_tokens, 256)
        try:
            generated = self._generate(messages)
        finally:
            self._max_tokens = configured_max_tokens
        content = self._strip_think_tags(generated.get("content", ""))
        lowered = content.lstrip().lower()
        if not content or lowered.startswith(
            ("we are given", "the user says", "we must", "steps:", "let me")
        ):
            content = _fallback_standup(task_report, repo_report)
        words = content.split()
        if len(words) > 120:
            content = " ".join(words[:120])
        self._emit_turn_end(turns=1, content_length=len(content))
        return AgentResult(content=content, tool_results=results, turns=1)


__all__ = ["DevStandupAgent"]
