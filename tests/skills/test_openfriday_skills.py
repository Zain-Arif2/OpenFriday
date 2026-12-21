"""Load and execute the user-provided OpenFriday skill manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openjarvis.core.types import ToolResult
from openjarvis.skills.executor import SkillExecutor
from openjarvis.skills.loader import load_skill
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec

_SKILL_DIR = Path(__file__).resolve().parents[2] / "my_skills"


class _StubTool(BaseTool):
    def __init__(self, name: str) -> None:
        self.tool_id = name
        self._name = name

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self._name, description="test tool")

    def execute(self, **params: Any) -> ToolResult:
        return ToolResult(
            tool_name=self._name,
            content=f"{self._name} output: {params}",
            success=True,
        )


def test_repo_health_skill_loads_and_runs_in_order() -> None:
    manifest = load_skill(_SKILL_DIR / "repo-health-check.toml")
    assert manifest.name == "repo-health-check"
    assert [step.tool_name for step in manifest.steps] == ["github_repos", "think"]

    tools = ToolExecutor([_StubTool("github_repos"), _StubTool("think")])
    result = SkillExecutor(tools).run(manifest)
    assert result.success
    assert {"repo_report", "attention_plan"}.issubset(result.context)
    assert "github_repos output" in result.context["repo_report"]
    assert "github_repos output" in result.context["attention_plan"]


def test_task_triage_skill_loads_and_runs_in_order() -> None:
    manifest = load_skill(_SKILL_DIR / "task-triage.toml")
    assert manifest.name == "task-triage"
    assert [step.tool_name for step in manifest.steps] == ["task_tracker", "think"]

    tools = ToolExecutor([_StubTool("task_tracker"), _StubTool("think")])
    result = SkillExecutor(tools).run(manifest)
    assert result.success
    assert {"open_tasks", "today_top_three"}.issubset(result.context)
    assert "task_tracker output" in result.context["open_tasks"]
    assert "task_tracker output" in result.context["today_top_three"]
