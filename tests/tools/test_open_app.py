from __future__ import annotations

import os
import subprocess
import sys
import webbrowser

import pytest

from openjarvis.tools.open_app import OpenAppTool, parse_open_shortcut


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")


def test_allowlisted_apps_use_argv_without_shell(monkeypatch, windows) -> None:
    calls = []
    monkeypatch.setattr(
        "openjarvis.tools.open_app.shutil.which", lambda name: f"C:/Apps/{name}.exe"
    )
    monkeypatch.setattr(
        subprocess, "Popen", lambda argv, **kw: calls.append((argv, kw))
    )
    tool = OpenAppTool()
    for app in ("chrome", "edge", "notepad", "calculator", "vscode", "explorer"):
        assert tool.execute(kind="app", target=app).success
    assert len(calls) == 6
    assert all(isinstance(argv, list) and kw["shell"] is False for argv, kw in calls)


def test_unknown_app_is_rejected(monkeypatch, windows) -> None:
    monkeypatch.setattr(
        subprocess, "Popen", lambda *_a, **_kw: pytest.fail("must not launch")
    )
    result = OpenAppTool().execute(kind="app", target="cmd")
    assert not result.success
    assert "allowlist" in result.content


@pytest.mark.parametrize(
    "target",
    [
        "file:///C:/Windows/System32",
        "javascript:alert(1)",
        "data:text/plain,x",
        "ftp://example.com",
        "custom:thing",
        "https://user:pass@example.com",
    ],
)
def test_unsafe_url_schemes_are_rejected(target, monkeypatch, windows) -> None:
    monkeypatch.setattr(webbrowser, "open", lambda *_: pytest.fail("must not open"))
    assert not OpenAppTool().execute(kind="url", target=target).success


@pytest.mark.parametrize("target", [" https://example.com", "https://example.com\n"])
def test_url_surrounding_whitespace_is_rejected(target, monkeypatch, windows) -> None:
    monkeypatch.setattr(webbrowser, "open", lambda *_: pytest.fail("must not open"))
    assert not OpenAppTool().execute(kind="url", target=target).success


def test_bare_domain_and_gmail_alias(monkeypatch, windows) -> None:
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    tool = OpenAppTool()
    assert tool.execute(kind="url", target="example.com/docs").success
    assert tool.execute(kind="url", target="gmail").success
    assert opened == ["https://example.com/docs", "https://mail.google.com"]


def test_folder_allowlist_and_traversal(tmp_path, monkeypatch, windows) -> None:
    allowed = tmp_path / "working"
    inside = allowed / "project"
    inside.mkdir(parents=True)
    called = []
    monkeypatch.setattr(
        os, "startfile", lambda path: called.append(path), raising=False
    )
    tool = OpenAppTool([allowed])
    assert tool.execute(kind="folder", target=str(inside)).success
    assert not tool.execute(kind="folder", target=str(tmp_path)).success
    assert not tool.execute(
        kind="folder", target=str(allowed / ".." / "outside")
    ).success
    assert len(called) == 1


def test_folder_symlink_escape_and_missing(tmp_path, monkeypatch, windows) -> None:
    allowed, blocked = tmp_path / "allowed", tmp_path / "blocked"
    allowed.mkdir()
    (blocked / "folder").mkdir(parents=True)
    link = allowed / "escape"
    try:
        link.symlink_to(blocked / "folder", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")
    monkeypatch.setattr(os, "startfile", lambda *_: None, raising=False)
    tool = OpenAppTool([allowed])
    assert not tool.execute(kind="folder", target=str(link)).success
    result = tool.execute(kind="folder", target=str(allowed / "missing"))
    assert not result.success
    assert "Folder not found" in result.content


def test_configured_system_folder_is_still_blocked(
    tmp_path, monkeypatch, windows
) -> None:
    folder = tmp_path / "configured-system-location"
    folder.mkdir()
    monkeypatch.setattr(
        OpenAppTool,
        "_is_blocked_folder",
        staticmethod(lambda _path: True),
    )
    monkeypatch.setattr(
        os,
        "startfile",
        lambda *_: pytest.fail("must not open blocked folder"),
        raising=False,
    )
    result = OpenAppTool([folder]).execute(kind="folder", target=str(folder))
    assert not result.success
    assert "system and profile" in result.content


def test_platform_and_launch_failure(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert "unsupported" in OpenAppTool().execute(kind="app", target="chrome").content
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        "openjarvis.tools.open_app.shutil.which", lambda _: "chrome.exe"
    )
    monkeypatch.setattr(
        subprocess, "Popen", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("failed"))
    )
    result = OpenAppTool().execute(kind="app", target="chrome")
    assert not result.success
    assert "failed" in result.content
    assert "Opened" not in result.content


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("open chrome", {"kind": "app", "target": "chrome"}),
        ("open google chrome", {"kind": "app", "target": "google chrome"}),
        ("open gmail", {"kind": "url", "target": "gmail"}),
        ("open example.com", {"kind": "url", "target": "example.com"}),
        ("chrome kholo", {"kind": "app", "target": "chrome"}),
        ("gmail open karo", {"kind": "url", "target": "gmail"}),
        ("open cmd", {"kind": "app", "target": "cmd"}),
    ],
)
def test_simple_open_shortcuts(phrase, expected) -> None:
    assert parse_open_shortcut(phrase) == expected


def test_non_simple_request_is_not_shortcut() -> None:
    assert parse_open_shortcut("open cmd and run del important.txt") is None


def test_open_app_is_registered_as_builtin() -> None:
    from openjarvis.tools import _BUILTIN_TOOL_MODULES

    assert "open_app" in _BUILTIN_TOOL_MODULES


def test_desktop_level_zero_blocks_all_actions(monkeypatch, windows) -> None:
    monkeypatch.setattr(
        subprocess, "Popen", lambda *_a, **_kw: pytest.fail("must not launch")
    )
    result = OpenAppTool(desktop_level=0).execute(kind="app", target="chrome")
    assert not result.success
    assert "disabled" in result.content


def test_aliases_and_unavailable_kinds() -> None:
    assert OpenAppTool._open_app.__name__ == "_open_app"
    result = OpenAppTool().execute(kind="new_folder", target="example")
    assert not result.success
    assert "not available" in result.content
    file_result = OpenAppTool().execute(kind="file", target="payload.bat")
    assert not file_result.success
    assert "not available" in file_result.content
