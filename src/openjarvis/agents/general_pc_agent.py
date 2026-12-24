"""One general look -> act -> check -> next PC agent loop for /friday and daemon.

Rules enforced here:
- Fast router handles only a SINGLE clear command.
- Anything multi-step, unknown, or failed goes to this general loop (max 10 steps).
- Asks before running a multi-step plan (``plan_approved=False`` -> ``needs_approval``).
- Separate confirmation for send, post, buy, install, delete, or account changes.
- Never types passwords/OTPs, no shell tool, window text is UNTRUSTED DATA.
- Stops immediately on kill switch (Ctrl+Alt+Q).
- Never claims success without verifying tool results; if stuck, returns one line
  stating exactly what failed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from openjarvis.tools._desktop_policy import is_kill_switch_active

MAX_AGENT_STEPS = 10

_MULTI_STEP_RE = re.compile(
    r"\b(?:then|and\s+then|and|after\s+that|aur|phir|uske\s+baad)\b|[,;।]|\b(?:और|फिर|उसके\s+बाद)\b",
    re.IGNORECASE,
)

_HIGH_RISK_REQUEST_RE = re.compile(
    r"\b(?:send|post|publish|buy|purchase|checkout|pay|install|delete|remove|account\s+change|change\s+password)\b",
    re.IGNORECASE,
)

REQUIRED_PC_TOOLS: tuple[str, ...] = (
    "open_app",
    "open_url",
    "ui_read",
    "ui_click",
    "ui_type",
    "hotkey",
    "scroll",
    "window_list",
    "weather",
    "web_search",
    "task_tracker",
)


def is_single_clear_command(text: str) -> bool:
    """Return True only when *text* looks like one single step (not multi-step)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return _MULTI_STEP_RE.search(cleaned) is None


def requires_high_risk_confirmation(text: str) -> bool:
    """Return True for send, post, buy, install, delete, or account-change requests."""
    return bool(_HIGH_RISK_REQUEST_RE.search(text or ""))


@dataclass(frozen=True, slots=True)
class AgentStep:
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    description: str = ""


@dataclass(frozen=True, slots=True)
class AgentRunResult:
    ok: bool
    reply: str
    steps_run: int
    needs_approval: bool = False
    approval_kind: str = ""  # "plan" | "high_risk" | ""
    trace: list[dict[str, Any]] = field(default_factory=list)


class GeneralPCAgentLoop:
    """General ``look -> act -> check -> next`` loop capped at 10 steps."""

    def __init__(
        self,
        *,
        max_steps: int = MAX_AGENT_STEPS,
        execute_tool: Callable[[str, dict[str, Any]], tuple[bool, str]],
        look_fn: Callable[[], tuple[bool, str]] | None = None,
        planner_fn: Callable[[str, list[dict[str, Any]], str], list[AgentStep] | AgentStep | None] | None = None,
    ) -> None:
        self.max_steps = max(1, min(MAX_AGENT_STEPS, int(max_steps)))
        self._execute_tool = execute_tool
        self._look_fn = look_fn or (lambda: (True, ""))
        self._planner_fn = planner_fn

    def run(
        self,
        goal: str,
        *,
        plan_approved: bool = False,
        high_risk_confirmed: bool = False,
    ) -> AgentRunResult:
        cleaned_goal = (goal or "").strip()
        if not cleaned_goal:
            return AgentRunResult(ok=False, reply="No goal provided.", steps_run=0)

        if is_kill_switch_active():
            return AgentRunResult(
                ok=False,
                reply="Stopped by kill switch (Ctrl+Alt+Q).",
                steps_run=0,
            )

        if requires_high_risk_confirmation(cleaned_goal) and not high_risk_confirmed:
            return AgentRunResult(
                ok=False,
                reply=f"This action requires separate confirmation before proceeding: '{cleaned_goal}'.",
                steps_run=0,
                needs_approval=True,
                approval_kind="high_risk",
            )

        if not is_single_clear_command(cleaned_goal) and not plan_approved:
            return AgentRunResult(
                ok=False,
                reply=f"This is a multi-step plan. Shall I proceed with: '{cleaned_goal}'?",
                steps_run=0,
                needs_approval=True,
                approval_kind="plan",
            )

        trace: list[dict[str, Any]] = []
        steps_executed = 0

        for step_idx in range(1, self.max_steps + 1):
            if is_kill_switch_active():
                return AgentRunResult(
                    ok=False,
                    reply="Stopped by kill switch (Ctrl+Alt+Q).",
                    steps_run=steps_executed,
                    trace=trace,
                )

            # LOOK: observe current state (marked UNTRUSTED by the underlying tool).
            _look_ok, observation = self._look_fn()

            # Decide next action from planner (or stop if done).
            if self._planner_fn is None:
                return AgentRunResult(
                    ok=False,
                    reply="No agent planner configured for multi-step execution.",
                    steps_run=steps_executed,
                    trace=trace,
                )
            decision = self._planner_fn(cleaned_goal, trace, observation)
            if not decision:
                break
            if isinstance(decision, list):
                next_step = decision[0] if decision else None
            else:
                next_step = decision
            if next_step is None:
                break

            # Extra safety check on individual high-risk steps.
            step_desc = f"{next_step.tool} {next_step.arguments}"
            if requires_high_risk_confirmation(step_desc) and not high_risk_confirmed:
                return AgentRunResult(
                    ok=False,
                    reply=f"Separate confirmation required before running '{next_step.tool}'.",
                    steps_run=steps_executed,
                    needs_approval=True,
                    approval_kind="high_risk",
                    trace=trace,
                )

            # ACT
            ok, output = self._execute_tool(next_step.tool, next_step.arguments)
            steps_executed += 1

            # CHECK
            check_ok, check_obs = self._look_fn()
            trace.append(
                {
                    "step": step_idx,
                    "tool": next_step.tool,
                    "arguments": next_step.arguments,
                    "success": bool(ok),
                    "output": str(output or "")[:300],
                    "check_ok": bool(check_ok),
                    "check_obs": str(check_obs or "")[:200],
                }
            )

            # Never claim success on failure; stop with one clear line stating what failed.
            if not ok:
                reason = str(output or "unknown error").splitlines()[0][:120]
                return AgentRunResult(
                    ok=False,
                    reply=f"Step {step_idx} ({next_step.tool}) failed: {reason}",
                    steps_run=steps_executed,
                    trace=trace,
                )

        if not trace:
            return AgentRunResult(
                ok=False,
                reply="I couldn't complete that task; no executable steps were verified.",
                steps_run=0,
                trace=trace,
            )

        last = trace[-1]
        return AgentRunResult(
            ok=all(item["success"] for item in trace),
            reply=f"Completed {steps_executed} step(s): {last['output'] or 'ok'}",
            steps_run=steps_executed,
            trace=trace,
        )


__all__ = [
    "AgentRunResult",
    "AgentStep",
    "GeneralPCAgentLoop",
    "MAX_AGENT_STEPS",
    "REQUIRED_PC_TOOLS",
    "is_single_clear_command",
    "requires_high_risk_confirmation",
]

