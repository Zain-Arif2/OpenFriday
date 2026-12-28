"""Dynamic skill discovery and English/Roman Urdu voice matching (no hard-coding).

Discovers every skill from ``SkillManager`` (user skills dir + repo ``my_skills/``)
and ``SkillRegistry`` built-ins so newly added skills automatically work by voice
from both `/friday` and the background daemon.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from openjarvis.core.events import EventBus
from openjarvis.core.paths import get_config_dir
from openjarvis.skills.manager import SkillManager

MatchStatus = Literal["matched", "ambiguous", "none"]

_LIST_SKILLS_RE = re.compile(
    r"^(?:what\s+skills\s+do\s+you\s+have|list\s+(?:all\s+)?(?:my\s+)?skills|"
    r"show\s+(?:all\s+)?(?:my\s+)?skills|which\s+skills\s+are\s+available|"
    r"skills\s+dikhao|mere\s+skills\s+kya\s+hain)$",
    re.IGNORECASE,
)

_ACTION_WRAPPER_RE = re.compile(
    r"^(?:please\s+|can\s+you\s+|run\s+|execute\s+|start\s+|use\s+)?(.+?)(?:\s+chalao|\s+karo|\s+run\s+karo)?$",
    re.IGNORECASE,
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "run",
        "the",
        "my",
        "me",
        "a",
        "an",
        "for",
        "and",
        "or",
        "to",
        "of",
        "in",
        "on",
        "with",
        "please",
        "can",
        "you",
        "chalao",
        "karo",
        "skill",
        "give",
        "show",
        "do",
        "check",
        "review",
    }
)


@dataclass(frozen=True, slots=True)
class VoiceSkillInfo:
    name: str
    description: str
    tools: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    source: str = "skill_manager"


@dataclass(frozen=True, slots=True)
class VoiceSkillMatch:
    status: MatchStatus
    skill: VoiceSkillInfo | None = None
    candidates: list[VoiceSkillInfo] = field(default_factory=list)


def default_skill_dirs() -> list[Path]:
    """Return user skills dir and repo ``my_skills/`` when present."""
    dirs: list[Path] = []
    user_dir = get_config_dir() / "skills"
    if user_dir.exists():
        dirs.append(user_dir)
    repo_skills = Path(__file__).resolve().parents[3] / "my_skills"
    if repo_skills.exists() and repo_skills not in dirs:
        dirs.append(repo_skills)
    return dirs


def discover_all_voice_skills(
    extra_dirs: list[Path] | None = None,
) -> tuple[SkillManager, list[VoiceSkillInfo]]:
    """Build one unified skill list from SkillManager (user dir + my_skills)."""
    mgr = SkillManager(EventBus())
    paths = list(extra_dirs) if extra_dirs is not None else default_skill_dirs()
    mgr.discover(paths=paths)

    infos: list[VoiceSkillInfo] = []
    for name in sorted(mgr.skill_names()):
        manifest = mgr.resolve(name)
        steps = getattr(manifest, "steps", ()) or ()
        tools = tuple(
            str(getattr(step, "tool_name", "") or "")
            for step in steps
            if getattr(step, "tool_name", "")
        )
        infos.append(
            VoiceSkillInfo(
                name=manifest.name,
                description=str(getattr(manifest, "description", "") or ""),
                tools=tools,
                aliases=tuple(
                    str(alias)
                    for alias in (getattr(manifest, "metadata", {}) or {}).get(
                        "aliases", ()
                    )
                    if str(alias).strip()
                ),
            )
        )
    return mgr, infos


def is_list_skills_query(text: str) -> bool:
    """Return True if *text* asks Friday to list available skills."""
    cleaned = re.sub(r"[\s.!?,;:।]+$", "", re.sub(r"\s+", " ", (text or "").strip()))
    return bool(_LIST_SKILLS_RE.fullmatch(cleaned))


def _normalize_phrase(text: str) -> str:
    cleaned = re.sub(r"[-_]+", " ", (text or "").casefold())
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _content_tokens(text: str) -> set[str]:
    return {
        t
        for t in _normalize_phrase(text).split()
        if len(t) >= 3 and t not in _STOPWORDS
    }


def match_voice_skill(
    utterance: str,
    skills: list[VoiceSkillInfo],
) -> VoiceSkillMatch:
    """Match an English/Roman Urdu utterance to discovered skills dynamically.

    - Exact/substring match on skill name gets top priority.
    - Otherwise scores overlap between utterance tokens and skill name + description.
    - If two or more skills tie for the top score, returns ``status='ambiguous'``
      so Friday asks which one the user meant.
    """
    if not skills:
        return VoiceSkillMatch(status="none")

    m = _ACTION_WRAPPER_RE.match((utterance or "").strip())
    core = _normalize_phrase(m.group(1) if m else utterance)
    if not core:
        return VoiceSkillMatch(status="none")

    scored: list[tuple[int, VoiceSkillInfo]] = []
    u_tokens = _content_tokens(core)

    for skill in skills:
        s_name_norm = _normalize_phrase(skill.name)
        aliases = tuple(_normalize_phrase(alias) for alias in skill.aliases)
        s_tokens = _content_tokens(skill.name)
        d_tokens = _content_tokens(skill.description)

        score = 0
        if s_name_norm and (
            s_name_norm == core or s_name_norm in core or core in s_name_norm
        ):
            score += 10
        if any(
            alias and (alias == core or alias in core or core in alias)
            for alias in aliases
        ):
            score += 10
        alias_tokens = (
            set().union(*(_content_tokens(alias) for alias in aliases))
            if aliases
            else set()
        )
        score += 3 * len(u_tokens & s_tokens)
        score += 3 * len(u_tokens & alias_tokens)
        score += 1 * len(u_tokens & d_tokens)

        if score >= 3:
            scored.append((score, skill))

    if not scored:
        return VoiceSkillMatch(status="none")

    scored.sort(key=lambda pair: pair[0], reverse=True)
    top_score = scored[0][0]
    winners = [s for sc, s in scored if sc == top_score]
    if len(winners) > 1:
        return VoiceSkillMatch(status="ambiguous", candidates=winners[:4])
    return VoiceSkillMatch(status="matched", skill=winners[0], candidates=winners)


def summarize_skill_output(
    skill_name: str, full_output: str, *, honorific: str = "sir"
) -> tuple[str, str]:
    """Return ``(spoken_1_to_2_sentences, full_details)``."""
    raw = (full_output or "").strip()
    if not raw:
        return f"Finished skill '{skill_name}', {honorific}.", ""
    # Take at most the first 2 short sentences for spoken delivery.
    flat = re.sub(r"\s+", " ", raw)
    parts = re.split(r"(?<=[.!?।])\s+", flat)
    short = " ".join(parts[:2]).strip()
    if skill_name == "dev_standup":
        news_titles = []
        for line in raw.splitlines():
            if line.startswith("- ") and " | " in line:
                title = line[2:].split(" | ", 1)[0].strip()
                if title:
                    news_titles.append(title[:100])
        if news_titles:
            short = f"{short} IT news: " + "; ".join(news_titles[:3])
    if len(short) > 180:
        short = short[:177].rsplit(" ", 1)[0] + "..."
    if len(parts) > 2 or len(raw) > 180:
        spoken = f"{short} I've put the full output in Details, {honorific}."
    else:
        spoken = short
    return spoken, raw


__all__ = [
    "VoiceSkillInfo",
    "VoiceSkillMatch",
    "default_skill_dirs",
    "discover_all_voice_skills",
    "is_list_skills_query",
    "match_voice_skill",
    "summarize_skill_output",
]
