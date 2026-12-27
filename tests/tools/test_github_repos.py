"""Tests for the GitHub repository summary tool."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import httpx
import pytest

from openjarvis.core.registry import ToolRegistry
from openjarvis.tools.github_repos import GitHubReposTool


def _repository(name: str, days_ago: int) -> dict[str, object]:
    pushed = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return {
        "name": name,
        "pushed_at": pushed.isoformat(),
        "stargazers_count": 5,
        "open_issues_count": 2,
    }


def test_github_repos_formats_recent_and_stale_results(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_USER", "octocat")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    response = MagicMock()
    response.json.return_value = [_repository("fresh", 2), _repository("old", 31)]

    with patch("openjarvis.tools.github_repos.httpx.get", return_value=response) as get:
        result = GitHubReposTool().execute(limit=2)

    assert result.success
    assert "fresh: 2d since push, 5 stars, 2 open issues" in result.content
    assert "old: 31d since push, 5 stars, 2 open issues [STALE]" in result.content
    args, kwargs = get.call_args
    assert args[0] == "https://api.github.com/users/octocat/repos"
    assert kwargs["params"] == {"sort": "pushed", "per_page": 2}
    assert kwargs["headers"]["Authorization"] == "Bearer test-token"


def test_github_repos_requires_username(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("GITHUB_USER", raising=False)
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    result = GitHubReposTool().execute()
    assert not result.success
    assert "GITHUB_USER is not set" in result.content
    assert "terminal" in result.content


def test_github_repos_uses_only_github_user_environment_variable(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_USER", "octocat")
    response = MagicMock()
    response.json.return_value = [_repository("fresh", 2)]

    with patch("openjarvis.tools.github_repos.httpx.get", return_value=response) as get:
        result = GitHubReposTool().execute()

    assert result.success
    assert get.call_args.args[0] == "https://api.github.com/users/octocat/repos"


def test_github_repos_ignores_username_parameter(monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_USER", raising=False)
    result = GitHubReposTool().execute(username="not-from-environment")
    assert not result.success
    assert "GITHUB_USER is not set" in result.content


def test_github_repos_output_includes_push_date(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_USER", "octocat")
    response = MagicMock()
    pushed = datetime(2026, 12, 1, tzinfo=timezone.utc)
    response.json.return_value = [
        {
            "name": "repo",
            "pushed_at": pushed.isoformat(),
            "stargazers_count": 0,
            "open_issues_count": 0,
        }
    ]
    with patch("openjarvis.tools.github_repos.httpx.get", return_value=response):
        result = GitHubReposTool().execute()
    assert result.success
    assert "pushed_at=2026-12-01" in result.content


@pytest.mark.parametrize("status", [403, 404])
def test_github_repos_reports_http_errors(monkeypatch, status: int) -> None:
    monkeypatch.setenv("GITHUB_USER", "octocat")
    response = MagicMock()
    response.status_code = status
    response.raise_for_status.side_effect = httpx.HTTPStatusError(
        f"HTTP {status}", request=MagicMock(), response=response
    )
    with patch("openjarvis.tools.github_repos.httpx.get", return_value=response):
        result = GitHubReposTool().execute()
    assert not result.success
    assert f"HTTP {status}" in result.content


def test_github_repos_reports_empty_results(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_USER", "octocat")
    response = MagicMock()
    response.json.return_value = []
    with patch("openjarvis.tools.github_repos.httpx.get", return_value=response):
        result = GitHubReposTool().execute()
    assert not result.success
    assert "No repositories" in result.content


def test_github_repos_converts_network_errors_to_tool_results(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_USER", "octocat")
    with patch(
        "openjarvis.tools.github_repos.httpx.get",
        side_effect=httpx.ConnectError("offline"),
    ):
        result = GitHubReposTool().execute()
    assert not result.success
    assert "Could not fetch" in result.content


@pytest.mark.parametrize("limit", [0, 31, "10", True])
def test_github_repos_rejects_bad_limit(limit: object) -> None:
    result = GitHubReposTool().execute(limit=limit)
    assert not result.success
    assert "limit must" in result.content


def test_github_repos_is_registered() -> None:
    ToolRegistry.register_value("github_repos", GitHubReposTool)
    assert ToolRegistry.contains("github_repos")
