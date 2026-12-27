"""Shared wake-word matching logic (English, Roman Urdu, Hindi/Devanagari).

Reused by both the background daemon and the browser hands-free listener.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Iterable, Literal

WakeStrictness = Literal["normal", "loose", "strict"]

DEFAULT_WAKE_WORDS: tuple[str, ...] = (
    "friday",
    "फ्राइडे",
    "फ्रायडे",
)

# Wake words that are best served by openWakeWord's bundled model instead of Vosk.
OPENWAKEWORD_TRIGGER_WORDS: frozenset[str] = frozenset(
    {
        "jarvis",
        "hey jarvis",
        "जारविस",
        "जार्विस",
    }
)


def parse_wake_words(raw: str | Iterable[str]) -> tuple[str, ...]:
    """Parse and deduplicate configured wake words while preserving order."""
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = re.sub(r"\s+", " ", str(item or "").strip())
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return tuple(result)


def detector_for_wake_word(word: str) -> Literal["vosk", "openwakeword"]:
    """Return the detector backend that handles *word* (Vosk is default for Friday)."""
    norm = re.sub(r"\s+", " ", (word or "").strip().casefold())
    if norm in OPENWAKEWORD_TRIGGER_WORDS:
        return "openwakeword"
    return "vosk"


def needs_openwakeword(wake_words: Iterable[str] = DEFAULT_WAKE_WORDS) -> bool:
    """Return True only when at least one configured wake word requires openWakeWord."""
    return any(detector_for_wake_word(w) == "openwakeword" for w in wake_words)


def vosk_grammar(wake_words: Iterable[str] = DEFAULT_WAKE_WORDS) -> list[str]:
    """Build restricted Vosk grammar list (always ends with ``[unk]``)."""
    entries: list[str] = []
    seen: set[str] = set()
    for word in wake_words:
        if detector_for_wake_word(word) != "vosk":
            continue
        # Only ASCII/Latin words are supported by the small English Vosk model.
        norm = re.sub(r"\s+", " ", word.strip().casefold())
        if norm and norm.isascii() and norm not in seen:
            seen.add(norm)
            entries.append(norm)
    if not entries:
        entries.append("friday")
    entries.append("[unk]")
    return entries


# Leading greetings allowed before the wake word.
_LEADING_GREETING_RE = re.compile(
    r"^(?:hey|hello|hi|ok|okay|yo|हे|हेलो|ओके)[\s,;:!.\-।]+",
    re.IGNORECASE,
)

# Words after a bare wake word that confirm an actual command/question.
_COMMAND_VERBS: frozenset[str] = frozenset(
    {
        "open",
        "launch",
        "start",
        "play",
        "pause",
        "resume",
        "stop",
        "mute",
        "unmute",
        "search",
        "find",
        "look",
        "tell",
        "what",
        "what's",
        "whats",
        "who",
        "how",
        "when",
        "where",
        "why",
        "show",
        "list",
        "add",
        "create",
        "make",
        "remind",
        "check",
        "weather",
        "volume",
        "minimize",
        "maximize",
        "focus",
        "close",
        "new",
        "standup",
        "please",
        "can",
        "could",
        "would",
        "kindly",
        "zara",
        "kholo",
        "khol",
        "batao",
        "bata",
        "dikhao",
        "banao",
        "chalao",
        "dhundo",
        "mausam",
        "lagao",
        "खोलो",
        "खोल",
        "बताओ",
        "बता",
        "दिखाओ",
        "बनाओ",
        "चलाओ",
        "लगाओ",
        "सर्च",
        "खोजो",
        "ढूंढो",
        "मौसम",
        "वेदर",
        "कृपया",
        "ज़रा",
    }
)

# Common English/Hindi non-command phrases that mention "Friday" incidentally.
_FALSE_POSITIVE_AFTER: frozenset[str] = frozenset(
    {
        "night",
        "nights",
        "morning",
        "afternoon",
        "evening",
        "weekend",
        "sale",
        "deals",
        "mood",
        "vibes",
        "feeling",
        "is",
        "was",
        "will",
        "को",
        "का",
        "की",
        "के",
        "रात",
    }
)

_SLEEP_PHRASES: frozenset[str] = frozenset(
    {
        "stop listening",
        "go to sleep",
        "sleep mode",
        "band ho jao",
        "so jao",
    }
)
_EXIT_PHRASES: frozenset[str] = frozenset({"stop listening", "goodbye", "good bye"})

_INTERRUPT_PHRASES: frozenset[str] = frozenset(
    {
        "stop",
        "friday stop",
        "jarvis stop",
        "quiet",
        "silence",
        "ruk jao",
        "ruko",
        "chup",
    }
)


@dataclass(frozen=True, slots=True)
class WakeMatch:
    """Result of evaluating a transcript against the wake-word rules."""

    triggered: bool
    wake_word: str = ""
    command: str = ""
    wake_only: bool = False
    reason: str = ""


def _strip_edge_punct(text: str) -> str:
    return re.sub(r"^[\s,;:!.\-।\"']+|[\s,;:!.\-।\"']+$", "", text or "")


def match_wake_word(
    transcript: str,
    *,
    wake_words: Iterable[str] = DEFAULT_WAKE_WORDS,
    strictness: WakeStrictness = "normal",
    pause_after_seconds: float | None = None,
) -> WakeMatch:
    """Evaluate whether *transcript* intentionally invokes Friday/Jarvis.

    Rules:
      - Plain wake word alone (e.g. ``"Friday"``) triggers with ``wake_only=True``.
      - ``"Friday <command>"`` strips the wake word and returns ``command``.
      - Optional leading greeting (``"hey/hello/ok"``) is allowed.
      - Never triggers when the wake word appears mid-sentence
        (e.g. ``"it's Friday"``, ``"see you on Friday"``, ``"happy Friday"``,
        ``"कल फ्राइडे को मिलते हैं"``).
      - In ``normal`` / ``strict`` mode, rejects incidental phrases such as
        ``"Friday night"``.
      - In ``strict`` mode, when ``pause_after_seconds`` is supplied, requires
        at least ``0.3s`` pause after the wake word.
    """
    cleaned = _strip_edge_punct(re.sub(r"\s+", " ", transcript or ""))
    if not cleaned:
        return WakeMatch(triggered=False, reason="empty")

    # Strip at most one leading greeting before checking for wake word at start.
    candidate = _LEADING_GREETING_RE.sub("", cleaned).strip()
    if not candidate:
        return WakeMatch(triggered=False, reason="greeting_only")

    words = tuple(
        sorted((w.strip() for w in wake_words if w.strip()), key=len, reverse=True)
    )
    if not words:
        return WakeMatch(triggered=False, reason="no_wake_words")

    escaped = "|".join(re.escape(w) for w in words)
    # Match wake word strictly at the beginning of the utterance.
    pattern = re.compile(
        rf"^(?P<wake>{escaped})(?:[\s,;:!.\-।]+(?P<rest>.*))?$",
        re.IGNORECASE | re.DOTALL,
    )
    match = pattern.match(candidate)
    if match is None:
        return WakeMatch(triggered=False, reason="not_at_start")

    wake = match.group("wake")
    rest = _strip_edge_punct(match.group("rest") or "")

    # Reject fused Latin word prefixes like "Fridayish".
    end_idx = match.end("wake")
    if (
        end_idx < len(candidate)
        and candidate[end_idx].isalnum()
        and candidate[end_idx].isascii()
    ):
        return WakeMatch(triggered=False, reason="partial_word")

    if not rest:
        return WakeMatch(
            triggered=True,
            wake_word=wake,
            command="",
            wake_only=True,
            reason="wake_only",
        )

    # Strict mode requires a ~0.3s pause after the wake word if timing is known.
    if (
        strictness == "strict"
        and pause_after_seconds is not None
        and pause_after_seconds < 0.3
    ):
        return WakeMatch(triggered=False, reason="no_pause_strict")

    first_token = rest.split()[0].casefold().strip(",.;:!?।\"'")
    if strictness == "loose":
        return WakeMatch(
            triggered=True,
            wake_word=wake,
            command=rest,
            wake_only=False,
            reason="loose_start",
        )

    if first_token in _FALSE_POSITIVE_AFTER:
        return WakeMatch(triggered=False, reason="false_positive_phrase")

    if first_token in _COMMAND_VERBS:
        return WakeMatch(
            triggered=True,
            wake_word=wake,
            command=rest,
            wake_only=False,
            reason="imperative",
        )

    # Roman Urdu and Hindi commands are often verb-final (for example, "chrome kholo").
    _verb_final = {
        "kholo",
        "khol",
        "batao",
        "bata",
        "dikhao",
        "banao",
        "chalao",
        "dhundo",
        "karo",
        "lagao",
        "खोलो",
        "खोल",
        "बताओ",
        "बता",
        "दिखाओ",
        "बनाओ",
        "चलाओ",
        "लगाओ",
        "करो",
        "खोजो",
        "ढूंढो",
    }
    rest_tokens = [tok.casefold().strip(",.;:!?।\"'") for tok in rest.split()]
    if any(tok in _verb_final for tok in rest_tokens):
        return WakeMatch(
            triggered=True,
            wake_word=wake,
            command=rest,
            wake_only=False,
            reason="verb_final",
        )

    # Comma/colon/period right after wake word usually signals direct address.
    after_wake = candidate[match.end("wake") :]
    if re.match(r"^[,:;!।]", after_wake):
        return WakeMatch(
            triggered=True,
            wake_word=wake,
            command=rest,
            wake_only=False,
            reason="direct_address",
        )

    return WakeMatch(triggered=False, reason="no_command_signal")


def is_sleep_phrase(text: str) -> bool:
    """Return True if *text* asks the daemon to pause/sleep."""
    normalized = _strip_edge_punct(re.sub(r"\s+", " ", (text or "").casefold()))
    return normalized in _SLEEP_PHRASES


def is_exit_phrase(text: str) -> bool:
    """Return True when the speaker explicitly asks Friday to stop listening."""
    normalized = _strip_edge_punct(re.sub(r"\s+", " ", (text or "").casefold()))
    return normalized in _EXIT_PHRASES


def is_interrupt_phrase(text: str) -> bool:
    """Return True if *text* interrupts speech or an active command."""
    normalized = _strip_edge_punct(re.sub(r"\s+", " ", (text or "").casefold()))
    return normalized in _INTERRUPT_PHRASES


class WakeCooldown:
    """Simple monotonic-clock cool-down to prevent wake-word retriggers."""

    def __init__(self, cooldown_seconds: float = 2.0) -> None:
        self._cooldown = max(0.0, float(cooldown_seconds))
        self._last_trigger: float | None = None

    def allow(self, *, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        if (
            self._last_trigger is not None
            and (ts - self._last_trigger) < self._cooldown
        ):
            return False
        self._last_trigger = ts
        return True

    def reset(self) -> None:
        self._last_trigger = None


__all__ = [
    "DEFAULT_WAKE_WORDS",
    "OPENWAKEWORD_TRIGGER_WORDS",
    "WakeCooldown",
    "WakeMatch",
    "WakeStrictness",
    "detector_for_wake_word",
    "is_interrupt_phrase",
    "is_exit_phrase",
    "is_sleep_phrase",
    "match_wake_word",
    "needs_openwakeword",
    "parse_wake_words",
    "vosk_grammar",
]
