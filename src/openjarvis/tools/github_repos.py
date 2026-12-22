"""List recently pushed GitHub repositories for a user."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("github_repos")
class GitHubReposTool(BaseTool):
    """Summarize repositories by recent push time, stars, and open issues."""

    tool_id = "github_repos"
    is_local = False

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="github_repos",
            description=(
                "List a GitHub user's recently pushed repositories. The username "
                "parameter is optional; when omitted or empty, use the "
                "GITHUB_USER environment variable. Call this tool for requests "
                "about the user's repositories or stale repositories."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": (
                            "Optional GitHub username. Omit or use an empty string "
                            "to use the GITHUB_USER environment variable."
                        ),
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 30,
                        "default": 10,
                    },
                },
                "required": [],
            },
            category="developer",
        )

    def execute(self, **params: Any) -> ToolResult:
        username = str(params.get("username") or os.environ.get("GITHUB_USER", ""))
        username = username.strip()
        if not username:
            return ToolResult(
                tool_name=self.tool_id,
                content=(
                    "No GitHub username supplied; pass username or set GITHUB_USER."
                ),
                success=False,
            )

        limit = params.get("limit", 10)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 30
        ):
            return ToolResult(
                tool_name=self.tool_id,
                content="limit must be an integer from 1 to 30.",
                success=False,
            )

        headers = {"Accept": "application/vnd.github+json"}
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            response = httpx.get(
                f"https://api.github.com/users/{quote(username, safe='')}/repos",
                params={"sort": "pushed", "per_page": limit},
                headers=headers,
                timeout=15.0,
            )
            response.raise_for_status()
            repositories = response.json()
            if not isinstance(repositories, list) or not repositories:
                return ToolResult(
                    tool_name=self.tool_id,
                    content=f"No repositories found for GitHub user '{username}'.",
                    success=False,
                )

            now = datetime.now(timezone.utc)
            lines: list[str] = []
            for repository in repositories:
                if not isinstance(repository, dict):
                    continue
                name = repository.get("name")
                pushed_at = repository.get("pushed_at")
                if not name or not pushed_at:
                    continue
                pushed = datetime.fromisoformat(str(pushed_at).replace("Z", "+00:00"))
                if pushed.tzinfo is None:
                    pushed = pushed.replace(tzinfo=timezone.utc)
                days_since_push = max(0, (now - pushed.astimezone(timezone.utc)).days)
                stale = " [STALE]" if days_since_push > 30 else ""
                stars = int(repository.get("stargazers_count") or 0)
                issues = int(repository.get("open_issues_count") or 0)
                lines.append(
                    f"{name}: {days_since_push}d since push, {stars} stars, "
                    f"{issues} open issues{stale}, "
                    f"pushed_at={pushed.astimezone(timezone.utc).date().isoformat()}"
                )

            if not lines:
                return ToolResult(
                    tool_name=self.tool_id,
                    content=f"No repositories found for GitHub user '{username}'.",
                    success=False,
                )
            return ToolResult(
                tool_name=self.tool_id,
                content="\n".join(lines),
                success=True,
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            return ToolResult(
                tool_name=self.tool_id,
                content=f"GitHub API returned HTTP {status} for user '{username}'.",
                success=False,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Could not fetch GitHub repositories for '{username}': {exc}",
                success=False,
            )


__all__ = ["GitHubReposTool"]
