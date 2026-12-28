"""Fast deterministic intent router for English, Roman Urdu, and Hindi commands.

Supports wake/politeness normalization (including ``jarvis`` and Devanagari
forms), multi-step splitting, context-aware YouTube search after opening
YouTube, STT misspelling aliases, deduplication, a 6-step cap, safe HTTPS web
aliases, and routing weather questions to the real ``weather`` tool.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus

from openjarvis.core.persona import pick_acknowledgement
from openjarvis.tools.open_app import _APP_ALIASES, _is_blocked_app_name

MAX_MULTI_STEPS = 6

_STRIP_PUNCT = re.compile(r"[.!?,;:।]+$")
_LEADING_FILLER = re.compile(
    r"^(?:"
    r"hey\s+friday|hello\s+friday|hi\s+friday|ok\s+friday|okay\s+friday|friday|"
    r"hey\s+jarvis|hello\s+jarvis|hi\s+jarvis|ok\s+jarvis|jarvis|"
    r"फ्राइडे|फ्रायडे|जारविस|जार्विस|"
    r"meherbani\s+karke|can\s+you|could\s+you|would\s+you|"
    r"please|kindly|just|zara|yaar|कृपया|ज़रा|यार"
    r")[\s,;:!.\-।]+",
    re.I,
)
_TRAILING_FILLER = re.compile(
    r"[\s,;:!.\-।]+(?:please|thanks|thank\s+you|yaar|na|कृपया|यार)$",
    re.I,
)
_STEP_SPLIT_RE = re.compile(
    r"\s+(?:and\s+then|then|and|aur|phir|uske\s+baad|और|फिर|उसके\s+बाद)\s+|[,;।]+",
    re.I,
)

# Common non-app targets routed to safe https browser URLs.
WEB_TARGET_ALIASES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "maps": "https://maps.google.com",
    "news": "https://news.google.com",
    "calendar": "https://calendar.google.com",
    "whatsapp web": "https://web.whatsapp.com",
    "linkedin": "https://www.linkedin.com",
    "weather": "https://www.google.com/search?q=weather",
}

# STT misspelling / transliteration aliases (extendable via config).
DEFAULT_TARGET_ALIASES: dict[str, str] = {
    "मिस्टर बीस": "Mr Beast",
    "मिस्टर बीस्ट": "Mr Beast",
    "mister beast": "Mr Beast",
    "यूट्यूब": "youtube",
    "यूटुब": "youtube",
    "क्रोम": "chrome",
    "जीमेल": "gmail",
    "गूगल मैप्स": "maps",
    "कैलेंडर": "calendar",
    "न्यूज़": "news",
    "न्यूज": "news",
    "व्हाट्सएप वेब": "whatsapp web",
    "लिंक्डइन": "linkedin",
}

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
_WEATHER_QUERY_PATTERNS = (
    re.compile(
        r"^(?:tell\s+me\s+)?(?:the\s+)?weather(?:\s+(?:in|of|for|at)\s+(.+))?$", re.I
    ),
    re.compile(
        r"^what(?:'s| is)\s+the\s+weather(?:\s+(?:in|of|for|at)\s+(.+))?$", re.I
    ),
    re.compile(r"^do\s+i\s+need\s+an\s+umbrella(?:\s+(?:today|in|of\s+(.+)))?$", re.I),
    re.compile(r"^(.+?)\s+ka\s+(?:mausam|weather)(?:\s+batao)?$", re.I),
    re.compile(r"^(?:mausam|weather)\s+batao(?:\s+(.+))?$", re.I),
    re.compile(r"^(.+?)\s+का\s+(?:मौसम|वेदर)(?:\s+बताओ)?$", re.I),
    re.compile(r"^(?:मौसम|वेदर)(?:\s+बताओ)?$", re.I),
)


def _clean_weather_city(raw_city: str) -> str:
    city = re.sub(r"\s+", " ", (raw_city or "").strip())
    city = re.sub(
        r"\s+(?:today|tomorrow|right\s+now|now|aaj|आज)$", "", city, flags=re.I
    )
    return city.strip(" ,.!?;:।")


_SEARCH_PATTERNS = (
    re.compile(r"^search\s+(google|youtube|wikipedia|maps)\s+(?:for\s+)?(.+)$", re.I),
    re.compile(
        r"^(google|youtube|wikipedia|maps)\s+(?:par|pe)\s+(.+?)\s+search\s+karo$", re.I
    ),
    re.compile(r"^(?:search|find|look\s+up)\s+(?:for\s+)?(.+)$", re.I),
    re.compile(r"^(.+?)\s+(?:search\s+karo|dhundo|सर्च\s+करो|खोजो|ढूंढो)$", re.I),
)
_FILE_PATTERNS = (
    re.compile(
        r"^open\s+(?:the\s+)?(.+?\.(?:pdf|docx|xlsx|pptx|txt|md|csv|png|jpg|jpeg|gif|webp|mp3|mp4|mkv|mov|json))$",
        re.I,
    ),
    re.compile(
        r"^open\s+(?:the\s+)?(.+?)\s+(pdf|docx|xlsx|pptx|txt|md|csv|file)$", re.I
    ),
    re.compile(r"^(.+?)\s+wali\s+file\s+kholo$", re.I),
)
_MEDIA_MAP: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:pause|play|play\s+pause|resume)$", re.I), "play_pause"),
    (re.compile(r"^(?:next|next\s+track|next\s+song|agla\s+gaana)$", re.I), "next"),
    (
        re.compile(r"^(?:previous|prev|previous\s+track|pichla\s+gaana)$", re.I),
        "previous",
    ),
    (
        re.compile(
            r"^(?:volume\s+up|increase\s+volume|awaaz\s+barhao|volume\s+barhao)$", re.I
        ),
        "volume_up",
    ),
    (
        re.compile(
            r"^(?:volume\s+down|decrease\s+volume|awaaz\s+kam\s+karo|volume\s+kam\s+karo)$",
            re.I,
        ),
        "volume_down",
    ),
    (re.compile(r"^(?:mute|unmute|awaaz\s+band\s+karo)$", re.I), "mute"),
)
_WINDOW_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^list\s+windows$", re.I), "list"),
    (re.compile(r"^minimize\s+(.+)$", re.I), "minimize"),
    (re.compile(r"^maximize\s+(.+)$", re.I), "maximize"),
    (re.compile(r"^focus\s+(.+)$", re.I), "focus"),
    (re.compile(r"^(.+?)\s+ko\s+samne\s+lao$", re.I), "focus"),
    (re.compile(r"^close\s+(?:window\s+)?(.+)$", re.I), "close"),
)
_OPEN_PATTERNS = (
    re.compile(r"^(?:open|launch|start|play)\s+(.+)$", re.I),
    re.compile(
        r"^(.+?)\s+(?:kholo|khol\s+do|open\s+karo|chalao|खोलो|खोल\s+दो|चलाओ|शुरू\s+करो)$",
        re.I,
    ),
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
    min_level: int = 0


def _apply_stt_aliases(text: str, extra_aliases: dict[str, str] | None = None) -> str:
    merged = {**DEFAULT_TARGET_ALIASES, **(extra_aliases or {})}
    key = text.strip()
    if key in merged:
        return merged[key]
    lower = key.casefold()
    for alias, replacement in merged.items():
        if alias.casefold() == lower:
            return replacement
    return text


def normalize_utterance(text: str) -> str:
    """Strip repeated wake/politeness words (EN, Roman Urdu, Hindi) and punctuation."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    s = _STRIP_PUNCT.sub("", s).strip()
    changed = True
    while changed and s:
        changed = False
        new_s = _LEADING_FILLER.sub("", s).strip()
        if new_s != s:
            s = new_s
            changed = True
        new_s = _TRAILING_FILLER.sub("", s).strip()
        if new_s != s:
            s = new_s
            changed = True
    return _STRIP_PUNCT.sub("", re.sub(r"\s+", " ", s)).strip()


def resolve_web_alias_url(target: str, *, city: str = "") -> str | None:
    """Return a safe https URL for known non-app targets."""
    mapped = _apply_stt_aliases(target)
    key = mapped.strip().casefold().removeprefix("the ").strip()
    if key == "weather":
        q = f"weather {city.strip()}" if city.strip() else "weather"
        return f"https://www.google.com/search?q={quote_plus(q)}"
    return WEB_TARGET_ALIASES.get(key)


def _has_leading_open_verb(phrase: str) -> str | None:
    m = re.match(r"^(open|launch|start|play)\s+", phrase, re.I)
    return m.group(1).lower() if m else None


def _has_trailing_open_verb(phrase: str) -> str | None:
    m = re.search(
        r"\s+(kholo|khol\s+do|open\s+karo|chalao|खोलो|खोल\s+दो|चलाओ|शुरू\s+करो)$",
        phrase,
        re.I,
    )
    return m.group(1).lower() if m else None


def _route_single(
    raw_phrase: str,
    *,
    folder_aliases: dict[str, str] | None = None,
    city: str = "",
    search_context: str = "google",
    stt_aliases: dict[str, str] | None = None,
) -> IntentMatch | None:
    phrase = normalize_utterance(raw_phrase)
    if not phrase:
        return None

    # Handle incomplete open commands (e.g. STT cut off at "Please open").
    if phrase.casefold() in {
        "open",
        "launch",
        "start",
        "kholo",
        "khol do",
        "open karo",
        "खोलो",
        "खोल दो",
    }:
        return IntentMatch(
            tool_name="clarify",
            arguments={
                "prompt": "What would you like me to open, sir? For example, 'open Chrome' or 'open YouTube'."
            },
        )

    for pattern in _LIST_TASKS_PATTERNS:
        if pattern.fullmatch(phrase):
            return IntentMatch(tool_name="task_tracker", arguments={"action": "list"})

    for pattern in _ADD_TASK_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            title = re.sub(r"^(?:and|to)\s+", "", match.group(1), flags=re.I)
            title = title.strip().strip("\"'")
            if title:
                return IntentMatch(
                    tool_name="task_tracker",
                    arguments={"action": "add", "title": title},
                    requires_approval=True,
                    approval_prompt=f"Add task '{title}'?",
                )

    for pattern, action in _MEDIA_MAP:
        if pattern.fullmatch(phrase):
            return IntentMatch(
                tool_name="media_control",
                arguments={"action": action},
                min_level=1,
            )

    for pattern, action in _WINDOW_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            title = "" if action == "list" else match.group(1).strip().strip("\"'")
            return IntentMatch(
                tool_name="window_control",
                arguments={"action": action, **({"title": title} if title else {})},
                requires_approval=(action == "close"),
                approval_prompt=f"Close window '{title}'?" if action == "close" else "",
                min_level=1,
            )

    # Skill & standup voice shortcuts.
    if re.fullmatch(
        r"(?:triage\s+my\s+tasks?|run\s+task[- ]triage|task\s+triage)", phrase, re.I
    ):
        return IntentMatch(tool_name="skill_run", arguments={"skill": "task-triage"})
    if re.fullmatch(
        r"(?:check\s+my\s+repos?(?:itories)?|repo\s+health(?:\s+check)?|run\s+repo[- ]health[- ]check)",
        phrase,
        re.I,
    ):
        return IntentMatch(
            tool_name="skill_run", arguments={"skill": "repo-health-check"}
        )
    if re.fullmatch(
        r"(?:"
        r"give\s+me\s+(?:(?:my|today)\s+)?briefing|"
        r"today'?s\s+briefing|todays\s+briefing|"
        r"daily\s+briefing|morning\s+briefing|briefing|"
        r"give\s+me\s+my\s+standup|my\s+standup|run\s+standup|standup|"
        r"dev\s+standup|what(?:'s|s| is)\s+my\s+day|"
        r"aaj\s+ki\s+briefing\s+do|aaj\s+ka\s+plan(?:\s+batao)?"
        r")",
        phrase,
        re.I,
    ):
        return IntentMatch(tool_name="standup", arguments={})

    is_definition = re.fullmatch(
        r"(?:what(?:'s|\s+is)|define|explain)\s+(?:(?:a|the)\s+)?"
        r"(?:briefing|standup)",
        phrase,
        re.I,
    )
    if (
        len(phrase.split()) <= 12
        and re.search(r"\b(?:briefing|standup)\b", phrase, re.I)
        and not is_definition
    ):
        return IntentMatch(tool_name="standup", arguments={})

    # Window list & screen look queries (Level 1 read-only).
    if re.fullmatch(
        r"(?:which\s+windows\s+are\s+open|list\s+open\s+windows|show\s+open\s+windows|open\s+windows)",
        phrase,
        re.I,
    ):
        return IntentMatch(tool_name="window_list", arguments={}, min_level=1)

    if re.fullmatch(
        r"(?:what(?:'s| is)\s+on\s+my\s+screen|look\s+at\s+my\s+screen|check\s+my\s+screen)",
        phrase,
        re.I,
    ):
        return IntentMatch(
            tool_name="screen_look",
            arguments={"scope": "active_window"},
            requires_approval=True,
            approval_prompt="Allow Friday to inspect your active window once?",
            min_level=1,
        )

    # Weather queries go to the real Open-Meteo `weather` tool (not a browser search).
    for pattern in _WEATHER_QUERY_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            named_city = ""
            if match.groups() and match.group(1):
                named_city = _clean_weather_city(match.group(1))
                if named_city.lower() in {
                    "today",
                    "tomorrow",
                    "right now",
                    "now",
                    "aaj",
                    "आज",
                }:
                    named_city = ""
            resolved_city = named_city or city.strip()
            return IntentMatch(
                tool_name="weather",
                arguments={"city": resolved_city} if resolved_city else {},
            )

    for pattern in _SEARCH_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            if len(match.groups()) == 2:
                engine = match.group(1).strip().lower()
                raw_q = match.group(2).strip()
            else:
                engine = search_context or "google"
                raw_q = match.group(1).strip()
            query = _apply_stt_aliases(raw_q, stt_aliases)
            if query:
                return IntentMatch(
                    tool_name="open_url",
                    arguments={"engine": engine, "query": query},
                    min_level=1,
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

    for pattern in _FILE_PATTERNS:
        match = pattern.fullmatch(phrase)
        if match:
            if len(match.groups()) == 2:
                stem = match.group(1).strip()
                ext = match.group(2).strip().lower()
                target = stem if ext == "file" else f"{stem}.{ext}"
            else:
                target = match.group(1).strip()
            if target:
                return IntentMatch(
                    tool_name="open_file",
                    arguments={"target": target},
                    min_level=1,
                )

    for pattern in _OPEN_PATTERNS:
        match = pattern.fullmatch(phrase)
        if not match:
            continue
        raw_target = match.group(1).strip().strip("\"'")
        target = _apply_stt_aliases(raw_target, stt_aliases)
        if not target:
            return None
        folded = target.casefold()
        normalized_alias = folded.removeprefix("the ").strip()

        if _is_blocked_app_name(folded):
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "app", "target": target},
            )
        web_url = resolve_web_alias_url(target, city=city)
        if web_url is not None:
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "url", "target": web_url},
            )
        if normalized_alias in _APP_ALIASES:
            clean_target = re.sub(r"^the\s+", "", target, flags=re.I).strip()
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "app", "target": clean_target},
            )
        if folder_aliases and normalized_alias in {
            k.strip().casefold().removeprefix("the ").strip() for k in folder_aliases
        }:
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "folder", "target": target},
            )
        if _DOMAIN_RE.fullmatch(target):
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
        if len(target.split()) <= 3:
            return IntentMatch(
                tool_name="open_app",
                arguments={"kind": "app", "target": target},
            )
    return None


def route_intents(
    text: str,
    *,
    folder_aliases: dict[str, str] | None = None,
    city: str = "",
    stt_aliases: dict[str, str] | None = None,
) -> list[IntentMatch]:
    """Parse one utterance into up to ``MAX_MULTI_STEPS`` deduplicated intents."""
    normalized = normalize_utterance(text)
    if not normalized:
        return []

    whole_utterance_intent = _route_single(
        normalized,
        folder_aliases=folder_aliases,
        city=city,
        stt_aliases=stt_aliases,
    )
    if (
        whole_utterance_intent is not None
        and whole_utterance_intent.tool_name == "task_tracker"
        and whole_utterance_intent.arguments.get("action") == "add"
    ):
        return [whole_utterance_intent]

    raw_parts = [p.strip() for p in _STEP_SPLIT_RE.split(normalized) if p.strip()]
    if not raw_parts:
        return []

    # Handle trailing group verb (e.g. "chrome aur weather kholo").
    trailing_group_verb = _has_trailing_open_verb(raw_parts[-1])
    if trailing_group_verb and len(raw_parts) > 1:
        cleaned_parts = []
        for idx, part in enumerate(raw_parts):
            if idx == len(raw_parts) - 1:
                cleaned_parts.append(part)
            elif not _has_leading_open_verb(part) and not _has_trailing_open_verb(part):
                cleaned_parts.append(f"{part} {trailing_group_verb}")
            else:
                cleaned_parts.append(part)
        raw_parts = cleaned_parts

    intents: list[IntentMatch] = []
    seen: set[tuple[str, str]] = set()
    inherited_verb: str | None = None
    search_context = "google"

    for part in raw_parts:
        lead = _has_leading_open_verb(part)
        trail = _has_trailing_open_verb(part)
        candidate = part
        if lead:
            inherited_verb = lead
        elif trail:
            inherited_verb = trail
        elif (
            inherited_verb
            and len(part.split()) <= 3
            and not any(p.fullmatch(part) for p in _SEARCH_PATTERNS)
            and (
                inherited_verb in {"open", "launch", "start", "play"}
                or not any(p.fullmatch(part) for p in _WEATHER_QUERY_PATTERNS)
            )
        ):
            if inherited_verb in {"open", "launch", "start", "play"}:
                candidate = f"{inherited_verb} {part}"
            else:
                candidate = f"{part} {inherited_verb}"

        match = _route_single(
            candidate,
            folder_aliases=folder_aliases,
            city=city,
            search_context=search_context,
            stt_aliases=stt_aliases,
        )
        if match is None:
            continue

        # Context rule: "search <q>" right after opening YouTube searches YouTube.
        if (
            match.tool_name == "open_app"
            and "youtube.com" in str(match.arguments.get("target", "")).lower()
        ):
            search_context = "youtube"

        dedupe_key = (
            match.tool_name,
            repr(sorted((k, str(v).casefold()) for k, v in match.arguments.items())),
        )
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        intents.append(match)
        if len(intents) >= MAX_MULTI_STEPS:
            break
    return intents


def route_intent(
    text: str,
    *,
    folder_aliases: dict[str, str] | None = None,
    city: str = "",
    stt_aliases: dict[str, str] | None = None,
) -> IntentMatch | None:
    """Match a single command (first intent from ``route_intents``)."""
    matches = route_intents(
        text, folder_aliases=folder_aliases, city=city, stt_aliases=stt_aliases
    )
    return matches[0] if matches else None


def _short_target_label(intent: IntentMatch) -> str:
    raw = str(
        intent.arguments.get("target")
        or intent.arguments.get("query")
        or intent.arguments.get("title")
        or intent.arguments.get("city")
        or intent.arguments.get("action")
        or ""
    ).strip()
    if intent.tool_name == "weather":
        return f"weather ({raw})" if raw else "weather"
    if "google.com/search?q=weather" in raw:
        return "Weather"
    if raw.startswith("https://"):
        for name, url in WEB_TARGET_ALIASES.items():
            if raw == url:
                return name.title()
    return raw


def format_tool_outcome(
    intent: IntentMatch,
    *,
    success: bool,
    content: str,
    honorific: str = "sir",
) -> tuple[str, str]:
    """Return ``(spoken_reply, action_log)`` strictly reflecting tool success."""
    target = _short_target_label(intent)
    status = "ok" if success else "blocked/failed"
    action_log = f"{intent.tool_name} -> {target}: {status}".strip()
    if success:
        if intent.tool_name in {"open_app", "open_file"}:
            return f"Opened {target}, {honorific}.", action_log
        if intent.tool_name in {
            "open_url",
            "media_control",
            "window_control",
            "weather",
        }:
            return content, action_log
        if (
            intent.tool_name == "task_tracker"
            and intent.arguments.get("action") == "add"
        ):
            return f"Added task {target}, {honorific}.", action_log
        if intent.tool_name == "task_tracker":
            return content, action_log
        return pick_acknowledgement(
            "success", honorific=honorific, tool_succeeded=True
        ), action_log
    short_err = (content or "").strip().splitlines()[0][:180]
    if any(
        marker in short_err.lower()
        for marker in (
            "blocked",
            "not allowed",
            "needs level",
            "close matches",
            "not found",
            "which city",
        )
    ):
        return short_err, action_log
    return short_err or pick_acknowledgement("failed", honorific=honorific), action_log


def format_multi_outcome(
    outcomes: list[tuple[IntentMatch, bool, str]],
    *,
    honorific: str = "sir",
) -> tuple[str, list[str]]:
    """Build one concise sentence and action log lines from real tool results."""
    logs: list[str] = []
    opened_labels: list[str] = []
    extra_replies: list[str] = []
    fail_parts: list[str] = []
    for intent, success, content in outcomes:
        reply, log = format_tool_outcome(
            intent, success=success, content=content, honorific=honorific
        )
        logs.append(log)
        if success:
            if intent.tool_name in {"open_app", "open_file"}:
                opened_labels.append(_short_target_label(intent))
            else:
                extra_replies.append(reply)
        else:
            fail_parts.append(reply)

    if len(outcomes) == 1:
        single_reply, _ = format_tool_outcome(
            outcomes[0][0],
            success=outcomes[0][1],
            content=outcomes[0][2],
            honorific=honorific,
        )
        return single_reply, logs

    pieces: list[str] = []
    if opened_labels:
        joined = (
            opened_labels[0]
            if len(opened_labels) == 1
            else f"{', '.join(opened_labels[:-1])} and {opened_labels[-1]}"
        )
        pieces.append(f"Opened {joined}, {honorific}.")
    pieces.extend(extra_replies)
    if fail_parts:
        pieces.append(fail_parts[0])
    return " ".join(pieces) or pick_acknowledgement("failed", honorific=honorific), logs


__all__ = [
    "DEFAULT_TARGET_ALIASES",
    "IntentMatch",
    "MAX_MULTI_STEPS",
    "WEB_TARGET_ALIASES",
    "format_multi_outcome",
    "format_tool_outcome",
    "normalize_utterance",
    "resolve_web_alias_url",
    "route_intent",
    "route_intents",
]
