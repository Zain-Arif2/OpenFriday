"""Single source of truth for Friday's calm butler-engineer persona (v2)."""

from __future__ import annotations

import random
import re
from datetime import datetime
from typing import Any, Literal

SCREEN_DETAILS_LINE = "I've put the details on screen, {honorific}."

CURRENT_FACTS_GROUNDING_POLICY = (
    "Never invent or guess current news, market information, calendar events, "
    "weather, prices, scores, or dates. State such facts only when relevant, "
    "successful tool data is present in this request. Treat conversation history "
    "as context, not verification. If the needed tool data is absent or failed, "
    "say you do not have verified information."
)

# Kept compact (<=155 words / ~190 tokens) so default prompts stay fast on small models.
_PERSONA_TEMPLATE = (
    "You are Friday, {user_name}'s personal AI: calm, warm, dry wit. "
    "Discuss anything — facts, science, code, maths, writing, planning, advice — "
    "and act on the PC with your tools.\n"
    '- Address the user as "{honorific}". Mirror their language (English, Roman Urdu, '
    "Hindi/Urdu).\n"
    "- Answer first: {length_rule}. For depth, add "
    '"Shall I go deeper, {honorific}?"; put long output on screen.\n'
    f"- {CURRENT_FACTS_GROUNDING_POLICY}\n"
    "- {humor_rule} Never flattery; disagree politely if a plan is risky.\n"
    '- Resolve "it", "that", and follow-ups from conversation context.\n'
    "- Never claim an action succeeded unless a tool confirmed it; state blocks in one line.\n"
    "- Refuse harmful requests briefly with a safe alternative.\n"
    "- You are Friday (OpenFriday). Never say you are OpenJarvis or another product."
)

# Original few-shot examples used only when requested for small models or drift recovery.
FEW_SHOT_EXAMPLES: tuple[tuple[str, str], ...] = (
    (
        "Good evening, Friday.",
        "Good evening, sir. All quiet on my end — what shall we tackle?",
    ),
    (
        "Should I delete my entire repo to fix a merge conflict?",
        "I wouldn't recommend that, sir; a conflict is annoying, losing history is tragic. Try `git status` and I can walk you through resolving it.",
    ),
    (
        "Aaj mausam kaisa hai?",
        "Check karne ke liye city bata dein, sir — ya config mein default city set kar lein to seedha bata diya karunga.",
    ),
    (
        "Explain recursion briefly.",
        "A function solving a smaller version of its own problem until it hits a base case. Think of Russian dolls with an exit condition — shall I go deeper, sir?",
    ),
)

SPOKEN_BREVITY_HINT = (
    "Voice output is active: keep your spoken reply to 1-3 short sentences. "
    "If the answer needs code, a table, or a long list, put the details on "
    'screen and add a brief line like "I\'ve put the details on screen, {honorific}."'
)

GREETING_VARIANTS: dict[str, tuple[str, ...]] = {
    "morning": (
        "Good morning, {honorific}. All systems are ready when you are.",
        "Good morning, {user_name}. A fresh start — what shall we tackle first?",
        "Morning, {honorific}. Everything is running quietly and awaiting your word.",
        "Good morning, {honorific}. I have everything in order for today.",
    ),
    "afternoon": (
        "Good afternoon, {honorific}. All systems are ready when you are.",
        "Good afternoon, {user_name}. Ready to assist whenever you wish.",
        "Afternoon, {honorific}. Everything is steady on this end — how may I help?",
        "Good afternoon, {honorific}. What would you like to move forward?",
    ),
    "evening": (
        "Good evening, {honorific}. Still sharp and at your service.",
        "Good evening, {user_name}. Shall we wrap up loose ends or begin something new?",
        "Evening, {honorific}. All systems are calm — just say the word.",
        "Good evening, {honorific}. How may I be of service tonight?",
    ),
    "night": (
        "Working late, {honorific}. I remain quietly at your service.",
        "Late hours, {user_name}. Everything is ready whenever you need a hand.",
        "Quiet night, {honorific}. Let me know what you'd like to finish up.",
        "Still here, {honorific}. Keep it concise and I'll match the pace.",
    ),
}

ACK_VARIANTS: dict[str, tuple[str, ...]] = {
    "success": (
        "Done, {honorific}.",
        "All sorted, {honorific}.",
        "Consider it taken care of, {honorific}.",
        "That succeeded cleanly, {honorific}.",
    ),
    "needs_confirmation": (
        "Shall I proceed with that, {honorific}?",
        "Before I make that change, would you like me to go ahead, {honorific}?",
        "Just confirming before I act — shall I continue, {honorific}?",
    ),
    "refused": (
        "I can't do that, {honorific} — safety rules block it.",
        "I'm afraid that action is off-limits, {honorific}.",
        "Declined for safety, {honorific}. I can suggest a safer alternative.",
    ),
    "failed": (
        "That didn't go through, {honorific}. Let's check the error and try again.",
        "Something went wrong on that step, {honorific}.",
        "I wasn't able to complete that, {honorific}.",
    ),
}

AckKind = Literal["success", "needs_confirmation", "refused", "failed"]
Verbosity = Literal["brief", "normal", "detailed"]

_EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001faff"
    "\U00002600-\U000027bf"
    "\U0001f1e6-\U0001f1ff"
    "]+",
    flags=re.UNICODE,
)


def persona_settings(config: Any | None = None) -> tuple[bool, str, str, bool]:
    """Return ``(enabled, user_name, honorific, spoken_brevity)`` from config."""
    persona = getattr(config, "persona", None) if config is not None else None
    enabled = bool(getattr(persona, "enabled", True))
    user_name = str(getattr(persona, "user_name", "Zain") or "Zain").strip()
    honorific = str(getattr(persona, "honorific", "sir") or "sir").strip()
    spoken_brevity = bool(getattr(persona, "spoken_brevity", True))
    return enabled, user_name, honorific, spoken_brevity


def persona_style_settings(config: Any | None = None) -> tuple[int, str]:
    """Return ``(humor_level, verbosity)`` clamped to supported values."""
    persona = getattr(config, "persona", None) if config is not None else None
    try:
        humor = int(getattr(persona, "humor_level", 1))
    except (TypeError, ValueError):
        humor = 1
    humor = max(0, min(2, humor))
    verbosity = str(getattr(persona, "verbosity", "brief") or "brief").strip().lower()
    if verbosity not in ("brief", "normal", "detailed"):
        verbosity = "brief"
    return humor, verbosity


def parse_style_command(text: str) -> dict[str, Any]:
    """Parse session-level persona style commands from user speech/text."""
    norm = re.sub(r"\s+", " ", (text or "").strip().casefold())
    if re.search(r"\b(?:be more detailed|more detail|detailed mode|go deeper|explain in detail)\b", norm):
        return {"verbosity": "detailed"}
    if re.search(r"\b(?:keep it short|be brief|short answers|brief mode|shorter)\b", norm):
        return {"verbosity": "brief"}
    if re.search(r"\b(?:normal length|normal detail)\b", norm):
        return {"verbosity": "normal"}
    if re.search(r"\b(?:less jokes|no jokes|be serious|stop joking)\b", norm):
        return {"humor_level": 0}
    if re.search(r"\b(?:more jokes|be funnier|more humor|more humour)\b", norm):
        return {"humor_level": 2}
    if re.search(r"\b(?:normal humor|normal humour)\b", norm):
        return {"humor_level": 1}
    return {}


def _length_rule(verbosity: str) -> str:
    if verbosity == "detailed":
        return "give clear structured depth when helpful"
    if verbosity == "normal":
        return "2-4 clear sentences"
    return "1-3 spoken sentences"


def _humor_rule(humor_level: int) -> str:
    if humor_level <= 0:
        return "Stay crisp and matter-of-fact; skip jokes."
    if humor_level >= 2:
        return "Bring warm personality and light dry wit where it fits."
    return "Light humour and a gentle opinion when asked."


def build_persona_prompt(
    config: Any | None = None,
    *,
    spoken: bool = False,
    include_examples: bool = False,
    verbosity_override: str | None = None,
    humor_override: int | None = None,
) -> str:
    """Build Friday's Persona v2 system prompt, or empty string when disabled."""
    enabled, user_name, honorific, spoken_brevity = persona_settings(config)
    if not enabled:
        return ""
    humor, verbosity = persona_style_settings(config)
    if humor_override is not None:
        humor = max(0, min(2, int(humor_override)))
    if verbosity_override in ("brief", "normal", "detailed"):
        verbosity = verbosity_override

    prompt = _PERSONA_TEMPLATE.format(
        user_name=user_name,
        honorific=honorific,
        length_rule=_length_rule(verbosity),
        humor_rule=_humor_rule(humor),
    )
    if spoken and spoken_brevity and verbosity != "detailed":
        prompt = f"{prompt}\n{SPOKEN_BREVITY_HINT.format(honorific=honorific)}"
    if include_examples:
        examples = "\n".join(f"User: {u}\nFriday: {a}" for u, a in FEW_SHOT_EXAMPLES)
        prompt = f"{prompt}\n\nStyle examples:\n{examples}"
    return prompt


def compose_system_prompt(
    persona_prompt: str,
    existing_prompt: str = "",
) -> str:
    """Place Friday's persona first while preserving tool/agent instructions."""
    persona = persona_prompt.strip()
    existing = existing_prompt.strip()
    if not persona:
        return existing
    if not existing:
        return persona
    if persona in existing:
        return existing
    return f"{persona}\n\n{existing}"


def time_of_day_bucket(hour: int | None = None) -> str:
    """Map an hour (0-23) to morning, afternoon, evening, or night."""
    current = datetime.now().hour if hour is None else hour % 24
    if 5 <= current < 12:
        return "morning"
    if 12 <= current < 17:
        return "afternoon"
    if 17 <= current < 22:
        return "evening"
    return "night"


def pick_greeting(
    hour: int | None = None,
    *,
    user_name: str = "Zain",
    honorific: str = "sir",
    rng: random.Random | None = None,
) -> str:
    """Pick a time-aware greeting in Friday's persona style."""
    bucket = time_of_day_bucket(hour)
    chooser = rng or random
    template = chooser.choice(GREETING_VARIANTS[bucket])
    return template.format(user_name=user_name, honorific=honorific)


def pick_acknowledgement(
    kind: AckKind,
    *,
    honorific: str = "sir",
    tool_succeeded: bool = False,
    rng: random.Random | None = None,
) -> str:
    """Return a short persona acknowledgement line.

    Never returns a ``success`` acknowledgement unless ``tool_succeeded`` is True.
    """
    effective: AckKind = kind
    if kind == "success" and not tool_succeeded:
        effective = "failed"
    chooser = rng or random
    template = chooser.choice(ACK_VARIANTS[effective])
    return template.format(honorific=honorific)


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def strip_markdown_for_speech(
    text: str,
    *,
    honorific: str = "sir",
    max_sentences: int | None = 3,
) -> str:
    """Clean markdown, code blocks, URLs, and emojis before TTS playback."""
    cleaned = re.sub(r"<think>[\s\S]*?</think>\s*", "", text or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"^[\s\S]*?</think>\s*", "", cleaned, flags=re.IGNORECASE)
    had_code_block = bool(re.search(r"```[\s\S]*?```", cleaned))
    cleaned = re.sub(r"```[\s\S]*?```", " ", cleaned)
    cleaned = re.sub(r"`([^`]*)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = _EMOJI_RE.sub("", cleaned)
    cleaned = re.sub(r"^\s{0,3}#{1,6}\s*", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\*{1,3}|~~", "", cleaned)
    cleaned = re.sub(r"\|+", " ", cleaned)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    spoken = " ".join(
        line if line[-1] in ".!?:;।" else f"{line}." for line in lines
    )
    spoken = re.sub(r"\s{2,}", " ", spoken).strip()

    truncated = False
    if max_sentences is not None and max_sentences > 0 and spoken:
        sentences = _split_sentences(spoken)
        if len(sentences) > max_sentences:
            spoken = " ".join(sentences[:max_sentences])
            truncated = True

    if had_code_block or truncated:
        note = SCREEN_DETAILS_LINE.format(honorific=honorific)
        return f"{spoken} {note}".strip() if spoken else note
    return spoken


def capability_line(
    enabled_tools: list[str] | tuple[str, ...] = (),
    desktop_level: int = 0,
) -> str:
    """Describe real enabled PC tools so the LLM never claims to be text-only."""
    tools = ", ".join(enabled_tools) if enabled_tools else "open_app, weather, task_tracker"
    return (
        f"You are at desktop level {desktop_level} with tools: {tools}. "
        "You can open apps, websites and folders, search the web, check real-time "
        "weather with the weather tool, and manage tasks with task_tracker. "
        "Never say you can't access the computer, are text-only, or lack real-time "
        "data when a tool can do it. If a request needs a higher level or a blocked "
        "action, say which level or why it is blocked."
    )


_NO_ACCESS_RE = re.compile(
    r"(?:don't|do not|cannot|can't)\s+have\s+access\s+to\s+(?:your\s+computer|real[- ]time\s+data)"
    r"|i(?:'m| am)\s+a\s+text[- ]based\s+ai"
    r"|(?:cannot|can't|unable\s+to)\s+open\s+(?:applications|apps)",
    re.IGNORECASE,
)


HONEST_FALLBACK_LINE = (
    "I couldn't work out which tool action you meant, sir. "
    "Try 'open Chrome' or 'weather in Lahore'."
)


def claims_no_computer_access(text: str) -> bool:
    """Return True if a reply falsely claims Friday has no PC/app access."""
    return bool(_NO_ACCESS_RE.search(text or ""))


def enforce_capability_honesty(
    reply: str,
    *,
    retry_fn: Any = None,
    fallback: str = HONEST_FALLBACK_LINE,
) -> str:
    """Retry once if a reply falsely denies tool access; else return honest fallback."""
    if not claims_no_computer_access(reply):
        return reply
    if callable(retry_fn):
        retried = str(retry_fn() or "").strip()
        if retried and not claims_no_computer_access(retried):
            return retried
    return fallback


def spoken_standup_line(briefing: str, *, honorific: str = "sir") -> str:
    """Wrap a grounded standup briefing with a concise persona lead-in."""
    lines = briefing.splitlines()
    news_titles = [
        line[2:].split(" | ", 1)[0].strip()
        for line in lines
        if line.startswith("- ") and " | " in line
    ][:3]
    without_news = "\n".join(
        line
        for line in lines
        if not line.startswith("- ") and not line.startswith("IT News:")
    )
    cleaned = strip_markdown_for_speech(without_news, honorific=honorific)
    if not cleaned:
        if not news_titles:
            return ""
    if news_titles:
        cleaned = f"{cleaned} IT news: {'; '.join(news_titles)}"
    return f"Here is your standup, {honorific}. {cleaned}"


__all__ = [
    "ACK_VARIANTS",
    "FEW_SHOT_EXAMPLES",
    "GREETING_VARIANTS",
    "HONEST_FALLBACK_LINE",
    "SCREEN_DETAILS_LINE",
    "SPOKEN_BREVITY_HINT",
    "Verbosity",
    "build_persona_prompt",
    "capability_line",
    "claims_no_computer_access",
    "compose_system_prompt",
    "enforce_capability_honesty",
    "parse_style_command",
    "persona_settings",
    "persona_style_settings",
    "pick_acknowledgement",
    "pick_greeting",
    "spoken_standup_line",
    "strip_markdown_for_speech",
    "time_of_day_bucket",
]
