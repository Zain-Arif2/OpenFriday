"""Short-term rolling conversation memory with automatic summary trimming.

Shared by `/friday`, the background voice daemon, and `friday talk` so
follow-up questions ("it", "that", "what about Lahore?") keep context
without growing prompts without bound.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_CLEAR_PHRASES: frozenset[str] = frozenset(
    {
        "forget this conversation",
        "clear conversation",
        "reset conversation",
        "new conversation",
        "start fresh",
        "baat bhool jao",
    }
)


@dataclass(frozen=True, slots=True)
class Turn:
    role: str  # "user" | "assistant"
    content: str


def is_clear_conversation_phrase(text: str) -> bool:
    """Return True if *text* asks Friday to clear short-term history."""
    norm = re.sub(r"[\s.!?,;:।]+$", "", re.sub(r"\s+", " ", (text or "").strip().casefold()))
    return norm in _CLEAR_PHRASES


class ConversationMemory:
    """Rolling turn buffer (default 12 turns) with compact running summary."""

    def __init__(self, *, max_turns: int = 12, max_summary_chars: int = 500) -> None:
        self.max_turns = max(2, int(max_turns))
        self.max_summary_chars = max(120, int(max_summary_chars))
        self._turns: list[Turn] = []
        self._summary: str = ""

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def turns(self) -> list[Turn]:
        return list(self._turns)

    def add(self, role: str, content: str) -> None:
        cleaned = (content or "").strip()
        if not cleaned:
            return
        norm_role = "assistant" if role == "assistant" else "user"
        self._turns.append(Turn(role=norm_role, content=cleaned))
        while len(self._turns) > self.max_turns:
            dropped = self._turns.pop(0)
            self._fold_into_summary(dropped)

    def _fold_into_summary(self, turn: Turn) -> None:
        snippet = re.sub(r"\s+", " ", turn.content)[:80].strip()
        label = "U" if turn.role == "user" else "F"
        entry = f"{label}: {snippet}"
        combined = f"{self._summary} | {entry}" if self._summary else entry
        if len(combined) > self.max_summary_chars:
            # Keep the most recent summarized context.
            combined = combined[-self.max_summary_chars :]
            cut = combined.find(" | ")
            if cut != -1:
                combined = combined[cut + 3 :]
        self._summary = combined

    def clear(self) -> None:
        self._turns.clear()
        self._summary = ""

    def as_messages(self, *, system_prompt: str = "") -> list[dict[str, str]]:
        """Build chat messages including persona, compact summary, and recent turns."""
        messages: list[dict[str, str]] = []
        sys_parts: list[str] = []
        if system_prompt.strip():
            sys_parts.append(system_prompt.strip())
        if self._summary:
            sys_parts.append(f"Earlier conversation summary (context only): {self._summary}")
        if sys_parts:
            messages.append({"role": "system", "content": "\n\n".join(sys_parts)})
        for turn in self._turns:
            messages.append({"role": turn.role, "content": turn.content})
        return messages


__all__ = [
    "ConversationMemory",
    "Turn",
    "is_clear_conversation_phrase",
]

