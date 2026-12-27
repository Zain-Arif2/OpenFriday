"""Shared, policy-checked execution for discovered OpenFriday skills."""

from __future__ import annotations

import os
import re
from typing import Any

from openjarvis.core.events import EventBus
from openjarvis.core.types import ToolResult
from openjarvis.skills.voice_skills import discover_all_voice_skills
from openjarvis.tools.think import ThinkTool


class _FinalModelThinkTool(ThinkTool):
    """Use the configured model for final skill analysis, with a dated fallback."""

    def __init__(self, model: str | None) -> None:
        self._model = model

    def execute(self, **params: Any) -> ToolResult:
        thought = str(params.get("thought", ""))
        if self._model:
            from openjarvis.sdk import Jarvis

            assistant = Jarvis(model=self._model)
            try:
                output = assistant.ask(thought, context=False)
                return ToolResult(
                    self.tool_id, str(output or "").strip(), success=bool(output)
                )
            finally:
                assistant.close()

        dated_lines: list[tuple[str, str]] = []
        for line in thought.splitlines():
            match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", line)
            if match:
                dated_lines.append((match.group(1), line.strip()))
        if dated_lines:
            dated_lines.sort(key=lambda item: item[0])
            content = "No configured model; ranked by date:\n" + "\n".join(
                line for _due, line in dated_lines[:3]
            )
        else:
            content = "No configured model; no dated items were available to rank."
        return ToolResult(self.tool_id, content, success=True)


def run_discovered_skill(name: str, *, approved: bool = False) -> dict[str, Any]:
    """Run one SkillManager skill using the CLI's configured tool policy."""
    from openjarvis.agents.tool_resolver import ensure_registries_populated

    ensure_registries_populated()
    import openjarvis.tools  # noqa: F401
    from openjarvis.cli._tool_names import resolve_tool_names
    from openjarvis.cli.ask import _build_tools
    from openjarvis.core.config import load_config
    from openjarvis.core.registry import ToolRegistry
    from openjarvis.security import setup_security
    from openjarvis.skills.deterministic import DeterministicSkillThinkTool
    from openjarvis.tools._stubs import ToolExecutor

    bus = EventBus()
    manager, _skills = discover_all_voice_skills()
    try:
        manifest = manager.resolve(name)
    except KeyError:
        return {"ok": False, "error": f"Skill '{name}' was not found."}

    from openjarvis.cli.skill_cmd import _skill_tool_names

    names = _skill_tool_names(manager, name)
    config = load_config()
    enabled = resolve_tool_names(None, config.tools.enabled)
    unavailable = [
        tool_name
        for tool_name in names
        if not ToolRegistry.contains(tool_name)
        or (enabled and tool_name not in enabled)
    ]
    if unavailable:
        return {
            "ok": False,
            "error": "Skill requires unavailable or disabled tools: "
            + ", ".join(unavailable),
        }

    tools = _build_tools(names, config, None, "")
    by_name = {tool.spec.name: tool for tool in tools}
    requires_confirmation = [
        tool_name
        for tool_name in names
        if tool_name in by_name and by_name[tool_name].spec.requires_confirmation
    ]
    if requires_confirmation and not approved:
        return {
            "ok": False,
            "needs_approval": True,
            "approval_prompt": "Allow this skill to use: "
            + ", ".join(requires_confirmation)
            + "?",
        }

    configured_model = (
        os.environ.get("FRIDAY_CLOUD_MODEL", "").strip()
        or str(config.intelligence.default_model or "").strip()
        or str(config.intelligence.model_chat or "").strip()
        or None
    )
    if manifest.name in {"task-triage", "repo-health-check"} and "think" in by_name:
        by_name["think"] = DeterministicSkillThinkTool(manifest.name)
        tools = [by_name.get(tool.spec.name, tool) for tool in tools]
    elif "think" in by_name:
        by_name["think"] = _FinalModelThinkTool(configured_model)
        tools = [by_name.get(tool.spec.name, tool) for tool in tools]

    security = setup_security(config, None, bus)
    try:
        manager.set_tool_executor(
            ToolExecutor(
                tools,
                bus,
                capability_policy=security.capability_policy,
                rate_limiter=security.rate_limiter,
                agent_id=f"skill:{name}",
                interactive=True,
                confirm_callback=lambda _prompt: approved,
            )
        )
        result = manager.execute(name)
    finally:
        if security.audit_logger is not None:
            security.audit_logger.close()

    output_steps = result.step_results
    if manifest.name in {"task-triage", "repo-health-check"}:
        final_step = next(
            (item for item in reversed(output_steps) if item.tool_name == "think"),
            None,
        )
        if final_step is not None:
            output_steps = [final_step]
    output = "\n\n".join(
        str(item.content or "").strip()
        for item in output_steps
        if str(item.content or "").strip()
    )
    return {
        "ok": bool(result.success),
        "skill": manifest.name,
        "output": output,
        "steps": [
            {
                "tool": item.tool_name,
                "ok": bool(item.success),
                "output": str(item.content or ""),
            }
            for item in result.step_results
        ],
    }


__all__ = ["run_discovered_skill"]
