"""Level 3 tool: plan-approved multi-step desktop workflows with window checks."""

from __future__ import annotations

from typing import Any, Callable

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import (
    check_level,
    is_kill_switch_active,
    is_sensitive_window,
    log_desktop_action,
)
from openjarvis.tools._stubs import BaseTool, ToolSpec

MAX_PLAN_STEPS = 15


@ToolRegistry.register("task_plan")
class TaskPlanTool(BaseTool):
    """Execute an approved multi-step plan with strict caps and window guards (level 3)."""

    tool_id = "task_plan"

    def __init__(
        self,
        desktop_level: int = 0,
        approval_callback: Any = None,
        send_approval_callback: Any = None,
        active_window_fn: Callable[[], tuple[str, str]] | None = None,
        step_runner: Callable[[dict[str, Any]], ToolResult] | None = None,
    ) -> None:
        self._desktop_level = desktop_level
        self._approval_callback = approval_callback
        self._send_approval_callback = send_approval_callback or approval_callback
        self._active_window_fn = active_window_fn
        self._step_runner = step_runner

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="task_plan",
            description=(
                "Run a numbered multi-step desktop plan (max 15 steps) after a single "
                "plan approval. Re-checks active window before each step, aborts on "
                "unexpected or sensitive windows, and requires separate confirmation "
                "before sending any email or message."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "description": {"type": "string"},
                                "tool": {"type": "string"},
                                "args": {"type": "object"},
                                "expected_window": {"type": "string"},
                                "requires_send_confirm": {"type": "boolean"},
                            },
                            "required": ["description"],
                        },
                    },
                },
                "required": ["steps"],
            },
            category="desktop",
        )

    def _result(
        self,
        content: str,
        *,
        success: bool = False,
        target: str = "",
        approved: bool = False,
    ) -> ToolResult:
        log_desktop_action(
            "task_plan",
            target,
            approved=approved,
            status="ok" if success else "aborted/refused",
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def execute(self, **params: Any) -> ToolResult:
        level_err = check_level(3, self._desktop_level)
        if level_err:
            return self._result(level_err, target="plan")

        raw_steps = params.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            return self._result("steps must be a non-empty list.", target="plan")
        if len(raw_steps) > MAX_PLAN_STEPS:
            return self._result(
                f"Plan refused: maximum {MAX_PLAN_STEPS} steps allowed (got {len(raw_steps)}).",
                target=f"steps:{len(raw_steps)}",
            )

        numbered = "\n".join(
            f"{i}. {str(step.get('description', '')).strip()}"
            for i, step in enumerate(raw_steps, start=1)
        )
        if self._approval_callback is None:
            return self._result(
                f"Approval required for plan:\n{numbered}",
                target=f"steps:{len(raw_steps)}",
            )
        approved = self._approval_callback(f"Approve this plan?\n{numbered}\nyes/no")
        if approved is not True and str(approved).strip().casefold() != "yes":
            return self._result("Plan cancelled by user.", target=f"steps:{len(raw_steps)}")

        if self._step_runner is None:
            return self._result(
                "No step runner configured for task_plan execution.",
                target=f"steps:{len(raw_steps)}",
                approved=True,
            )

        progress: list[str] = []
        for idx, step in enumerate(raw_steps, start=1):
            if is_kill_switch_active():
                progress.append(f"{idx}. Aborted: kill switch activated.")
                return self._result(
                    "\n".join(progress),
                    target=f"step:{idx}",
                    approved=True,
                )

            expected = str(step.get("expected_window", "")).strip().casefold()
            if self._active_window_fn is not None:
                title, app = self._active_window_fn()
                if is_sensitive_window(title, app):
                    progress.append(
                        f"{idx}. Aborted: unexpected sensitive window '{title or app}'."
                    )
                    return self._result(
                        "\n".join(progress),
                        target=f"step:{idx}",
                        approved=True,
                    )
                if expected and expected not in f"{title} {app}".casefold():
                    progress.append(
                        f"{idx}. Aborted: expected window '{expected}' but found '{title or app}'."
                    )
                    return self._result(
                        "\n".join(progress),
                        target=f"step:{idx}",
                        approved=True,
                    )

            desc = str(step.get("description", "")).strip()
            if step.get("requires_send_confirm") or "send" in desc.lower():
                if self._send_approval_callback is None:
                    progress.append(f"{idx}. Aborted: send confirmation required for '{desc}'.")
                    return self._result("\n".join(progress), target=f"step:{idx}", approved=True)
                send_ok = self._send_approval_callback(f"Confirm send action: {desc}? yes/no")
                if send_ok is not True and str(send_ok).strip().casefold() != "yes":
                    progress.append(f"{idx}. Aborted: send action denied.")
                    return self._result("\n".join(progress), target=f"step:{idx}", approved=True)

            step_res = self._step_runner(step)
            if not step_res.success:
                progress.append(f"{idx}. Failed: {step_res.content}")
                return self._result("\n".join(progress), target=f"step:{idx}", approved=True)
            progress.append(f"{idx}. OK: {desc}")

        return self._result(
            "\n".join(progress),
            success=True,
            target=f"steps:{len(raw_steps)}",
            approved=True,
        )


__all__ = ["MAX_PLAN_STEPS", "TaskPlanTool"]

