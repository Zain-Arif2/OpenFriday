"""Fast deterministic intent router for English and Roman Urdu voice commands."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from openjarvis.core.persona import pick_acknowledgement
from openjarvis.tools.open_app import _APP_ALIASES, _is_blocked_app_name

_STRIP_PUNCT = re.compile(r"[.!?,;:]+$")
_CREATE_FOLDER_PATTERNS = (
    re.compile(r"^(?:create|make)\s+(?:a\s+)?folder\s+(?:called|named)?\s*(.+)$", re.I),
    re.compile(r"^folder\s+banao\s+(.+)$", re.I),
    re.compile(r"^(.+?)\s+naam\s+ka\s+folder\s+banao(?:\s+aur\s+kholo)?$", re.I),
)
_ADD_TASK_PATTERNS = (
    re.compile(r"^add\s+(?:a\s+)?task\s+(.+)$", re.I),
    re.compile(r"^task\s+add\s+karo\s+(.+)$", re.I),
    re.compile(r"^task\s+banao\s+(.+)$", re.I),
)
_LIST_TASKS_PATTERNS = (
    re.compile(r"^(?:show|list|view|get)\s+(?:my\s+)?(?:open\s+)?tasks?$", re.I),
    re.compile(r"^what(?:'s| is)\s+on\s+my\s+task\s+list$", re.I),
    re.compile(r"^(?:meri|mere|mera)\s+tasks?\s+(?:dikhao|batao|list\s+karo)$", re.I),
    re.compile(r"^tasks?\s+(?:dikhao|batao)$", re.I),
)
_OPEN_PATTERNS = (
    re.compile(r"^(?:open|launch|start)\s+(.+)$", re.I),
    re.compile(r"^(.+?)\s+(?:kholo|khol\s+do|open\s+karo)$", re.I),
)
_DOMAIN_RE = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}(?:/[^\s]*)?$"
)


@dataclass(frozen=True, slots=True)
class IntentMatch:
    """Resolved deterministic tool invocation."""

    tool_name: str
    arguments: dict[str, Any]
    requires_approval: bool = False
    approval_prompt: str = ""


def _clean_phrase(text: str) -> str:
    return _STRIP_PUNCT.sub("", (text or "").strip()).strip()


def route_intent(
    text: str,
    *,
    folder_aliases: dict[str, str] | None = None,
) -> IntentMatch | None:
    """Match simple English or Roman Urdu commands to a safe tool call.

    Returns ``None`` when the utterance should fall through to the LLM agent.
    """
    phrase = _clean_phrase(text)
    if not phrase:
        return None

    for pattern in _LIST_TASKS_PATTERNS:
        if pattern.fullmatch(phrase):
            return IntentMatch(tool_name="task_tracker", arguments={"action": "list"})

    for pattern in _ADD_TASK_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            title = match.group(1).strip().strip("\"'")
            if title:
                return IntentMatch(
                    tool_name="task_tracker",
                    arguments={"action": "add", "title": title},
                )

    for pattern in _CREATE_FOLDER_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            folder_name = match.group(1).strip().strip("\"'")
            if folder_name:
                return IntentMatch(
                    tool_name="open_app",
                    arguments={
                        "kind": "new_folder",
                        "target": folder_name,
                        "open_after": True,
                    },
                    requires_approval=True,
                    approval_prompt=f"Create folder '{folder_name}' and open it?",
                )

    for pattern in _OPEN_PATTERNS:
        match = pattern.fullmatch(phrase)
        if not match:
            continue
        target = match.group(1).strip().strip("\"'")
        if not target:
            return None
        folded = target.casefold()
        normalized_alias = folded.removeprefix("the ").strip()

        if _is_blocked_app_name(folded):
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "app", "target": target},
            )
        if folded in _APP_ALIASES:
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "app", "target": target},
            )
        if folder_aliases and normalized_alias in {
            k.strip().casefold().removeprefix("the ").strip() for k in folder_aliases
        }:
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "folder", "target": target},
            )
        if folded == "gmail" or _DOMAIN_RE.fullmatch(target):
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "url", "target": target},
            )
        if any(sep in target for sep in ("/", "\\", ":\\")) or folded.endswith(
            (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".sh", ".msi")
        ):
            kind = "folder" if folded.endswith(("\\", "/")) else "file"
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": kind, "target": target},
            )
        # Single/short noun phrases after open/kholo try app lookup with close matches.
        if len(target.split()) <= 3:
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "app", "target": target},
            )
    return None


def format_tool_outcome(
    intent: IntentMatch,
    *,
    success: bool,
    content: str,
    honorific: str = "sir",
) -> tuple[str, str]:
    """Return ``(spoken_reply, action_log)`` strictly reflecting tool success."""
    target = str(
        intent.arguments.get("target")
        or intent.arguments.get("title")
        or intent.arguments.get("action")
        or ""
    ).strip()
    status = "ok" if success else "blocked/failed"
    action_log = f"{intent.tool_name} -> {target}: {status}".strip()
    if success:
        if intent.tool_name == "open_app":
            return f"Opened {target}, {honorific}.", action_log
        if intent.tool_name == "task_tracker" and intent.arguments.get("action") == "add":
            return f"Added task {target}, {honorific}.", action_log
        if intent.tool_name == "task_tracker":
            return content, action_log
        return pick_acknowledgement(
            "success", honorific=honorific, tool_succeeded=True
        ), action_log
    # Never claim success when a tool returned failure/refusal.
    short_err = (content or "").strip().splitlines()[0][:180]
    if "blocked" in short_err.lower() or "not allowed" in short_err.lower():
        return short_err, action_log
    if "close matches" in short_err.lower() or "not found" in short_err.lower():
        return short_err, action_log
    return short_err or pick_acknowledgement("failed", honorific=honorific), action_log


__all__ = ["IntentMatch", "format_tool_outcome", "route_intent"]

