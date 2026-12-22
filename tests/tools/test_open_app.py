from __future__ import annotations

import os
import subprocess
import sys
import webbrowser

import pytest

from openjarvis.tools.open_app import OpenAppTool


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
    ],
)
def test_unsafe_url_schemes_are_rejected(target, monkeypatch, windows) -> None:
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


def test_aliases_and_unavailable_kinds() -> None:
    assert OpenAppTool._open_app.__name__ == "_open_app"
    result = OpenAppTool().execute(kind="new_folder", target="example")
    assert not result.success
    assert "not available" in result.content
