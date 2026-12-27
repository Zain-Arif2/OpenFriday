"""Level 1 tool: open safe URLs or search Google/YouTube/Wikipedia/Maps."""

from __future__ import annotations

import webbrowser
from typing import Any
from urllib.parse import quote_plus, urlsplit

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import check_level, log_desktop_action
from openjarvis.tools._stubs import BaseTool, ToolSpec

SITE_ALIASES: dict[str, str] = {
    "gmail": "https://mail.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "linkedin": "https://www.linkedin.com",
    "chatgpt": "https://chatgpt.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
}

SEARCH_TEMPLATES: dict[str, str] = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "wikipedia": "https://en.wikipedia.org/wiki/Special:Search?search={q}",
    "maps": "https://www.google.com/maps/search/{q}",
}


@ToolRegistry.register("open_url")
class OpenUrlTool(BaseTool):
    """Open http/https URLs, site aliases, or URL-encoded searches (level 1+)."""

    tool_id = "open_url"

    def __init__(self, desktop_level: int = 1) -> None:
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="open_url",
            description=(
                "Open a website alias (gmail, youtube, github, linkedin, chatgpt, maps), "
                "an http/https URL, or a search on google/youtube/wikipedia/maps."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "site": {"type": "string"},
                    "engine": {
                        "type": "string",
                        "enum": ["google", "youtube", "wikipedia", "maps"],
                    },
                    "query": {"type": "string"},
                },
            },
            category="desktop",
        )

    def _result(self, content: str, *, success: bool = False, target: str = "") -> ToolResult:
        log_desktop_action(
            "open_url",
            target,
            approved=success,
            status="ok" if success else "refused",
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def execute(self, **params: Any) -> ToolResult:
        level_err = check_level(1, self._desktop_level)
        if level_err:
            return self._result(level_err, target=str(params.get("url") or params.get("query") or ""))

        query = str(params.get("query", "")).strip()
        engine = str(params.get("engine", "google")).strip().lower()
        site = str(params.get("site", "")).strip().lower()
        raw_url = str(params.get("url", "")).strip()

        target_url = ""
        if query:
            template = SEARCH_TEMPLATES.get(engine)
            if template is None:
                return self._result(
                    f"Unsupported search engine '{engine}'. Use google, youtube, wikipedia, or maps.",
                    target=query,
                )
            target_url = template.format(q=quote_plus(query))
        elif site:
            target_url = SITE_ALIASES.get(site, "")
            if not target_url:
                return self._result(f"Unknown site alias: {site}", target=site)
        elif raw_url:
            lowered = raw_url.casefold()
            if lowered in SITE_ALIASES:
                target_url = SITE_ALIASES[lowered]
            else:
                parts = urlsplit(raw_url)
                if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
                    return self._result(
                        "URL blocked: only http and https URLs are allowed.",
                        target=raw_url,
                    )
                if parts.username is not None or parts.password is not None:
                    return self._result(
                        "URL blocked: embedded credentials are not allowed.",
                        target=raw_url,
                    )
                target_url = raw_url
        else:
            return self._result("Provide a url, site alias, or search query.")

        if not webbrowser.open(target_url):
            return self._result("Browser did not accept the URL.", target=target_url)
        label = f"{engine} search for '{query}'" if query else target_url
        return self._result(f"Opened {label}.", success=True, target=target_url)


__all__ = ["OpenUrlTool", "SEARCH_TEMPLATES", "SITE_ALIASES"]

