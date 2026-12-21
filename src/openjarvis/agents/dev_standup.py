"""Create a short daily developer standup from tasks and GitHub repositories."""

from __future__ import annotations

import json
from typing import Any, Optional

from openjarvis.agents._stubs import AgentContext, AgentResult, ToolUsingAgent
from openjarvis.core.registry import AgentRegistry
from openjarvis.core.types import Message, Role, ToolCall, ToolResult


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
                    "Write a plain-text developer standup under 120 words. Include "
                    "the top 3 priorities, one repository needing attention and why, "
                    "and one encouraging sentence. Use only the task and repository "
                    "data supplied by the user message. If a source is unavailable, "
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
        generated = self._generate(messages)
        content = self._strip_think_tags(generated.get("content", ""))
        words = content.split()
        if len(words) > 120:
            content = " ".join(words[:120])
        self._emit_turn_end(turns=1, content_length=len(content))
        return AgentResult(content=content, tool_results=results, turns=1)


__all__ = ["DevStandupAgent"]
