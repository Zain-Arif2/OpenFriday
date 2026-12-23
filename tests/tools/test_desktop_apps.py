from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from openjarvis.tools.desktop_apps import StartMenuIndex, TrustedApps
from openjarvis.tools.open_app import OpenAppTool, parse_open_shortcut
from openjarvis.tools.shell_links import ShortcutDetails


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "Program Files (x86)"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("APPDATA", str(profile / "AppData/Roaming"))
    return profile


def test_start_menu_index_exact_casefold_fuzzy_and_cache(tmp_path: Path) -> None:
    programs = tmp_path / "Programs"
    (programs / "Code.lnk").parent.mkdir(parents=True)
    (programs / "Visual Studio Code.lnk").touch()
    (programs / "Visual Studio Codium.lnk").touch()
    index = StartMenuIndex(
        start_menu_dirs=[programs], cache_path=tmp_path / "cache.json"
    )

    refreshed = index.refresh()
    assert len(refreshed) == 2
    assert [item.name for item in index.match("visual studio code")] == [
        "Visual Studio Code"
    ]
    assert len(index.match("Visual Studio Cod")) == 2
    assert index.list() == refreshed


def test_shortcut_router_recognizes_an_indexed_installed_app(monkeypatch) -> None:
    monkeypatch.setattr(
        "openjarvis.tools.desktop_apps.StartMenuIndex.match",
        lambda _self, query: [object()] if query == "paint" else [],
    )

    assert parse_open_shortcut("open paint") == {"kind": "app", "target": "paint"}


def test_start_menu_index_refreshes_expired_cache(tmp_path: Path) -> None:
    programs = tmp_path / "Programs"
    programs.mkdir()
    link = programs / "Editor.lnk"
    link.touch()
    index = StartMenuIndex(
        start_menu_dirs=[programs], cache_path=tmp_path / "cache.json", ttl_seconds=-1
    )
    assert index.list()[0].name == "Editor"
    link.unlink()
    assert index.list() == []


def test_start_menu_cache_cannot_launch_shortcuts_outside_index_roots(
    tmp_path: Path,
) -> None:
    programs = tmp_path / "Programs"
    programs.mkdir()
    outside = tmp_path / "Elsewhere" / "Editor.lnk"
    outside.parent.mkdir()
    outside.touch()
    cache = tmp_path / "cache.json"
    cache.write_text(
        json.dumps(
            {
                "created_at": time.time(),
                "apps": [{"name": "Editor", "path": str(outside)}],
            }
        ),
        encoding="utf-8",
    )
    index = StartMenuIndex(start_menu_dirs=[programs], cache_path=cache)

    assert index.list() == []


def test_trusted_apps_persist_and_remove(tmp_path: Path) -> None:
    store = TrustedApps(tmp_path / "trusted-apps.json")
    app_path = tmp_path / "Programs/Editor.lnk"
    app_path.parent.mkdir()
    app_path.touch()

    store.add("Editor", str(app_path))

    assert store.contains("Different label", str(app_path))
    assert store.entries()[0]["name"] == "Editor"
    assert store.remove("editor")
    assert store.entries() == []


def test_indexed_app_requires_approval_and_yes_always_trusts(
    tmp_path: Path, monkeypatch, windows
) -> None:
    programs = windows / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs"
    programs.mkdir(parents=True)
    link = programs / "Editor.lnk"
    link.touch()
    executable = windows / "Programs/Editor.exe"
    executable.parent.mkdir(parents=True)
    executable.touch()
    index = StartMenuIndex(
        start_menu_dirs=[programs], cache_path=tmp_path / "cache.json"
    )
    trusted = TrustedApps(tmp_path / "trusted-apps.json")
    opened: list[str] = []
    monkeypatch.setattr(
        os, "startfile", lambda path: opened.append(path), raising=False
    )

    denied = OpenAppTool(
        app_index=index,
        trusted_apps=trusted,
        shortcut_inspector=lambda _path: ShortcutDetails(str(executable), ""),
    ).execute(kind="app", target="Editor")
    approved = OpenAppTool(
        app_index=index,
        trusted_apps=trusted,
        shortcut_inspector=lambda _path: ShortcutDetails(str(executable), ""),
        approval_callback=lambda prompt: "yes, always",
    ).execute(kind="app", target="Editor")
    trusted_launch = OpenAppTool(
        app_index=index,
        trusted_apps=trusted,
        shortcut_inspector=lambda _path: ShortcutDetails(str(executable), ""),
    ).execute(kind="app", target="Editor")

    assert not denied.success and "Approval required" in denied.content
    assert approved.success and trusted_launch.success
    assert len(opened) == 2
    assert trusted.contains("Editor", str(link))


def test_indexed_app_rejects_shortcuts_that_target_blocked_commands(
    tmp_path: Path, monkeypatch, windows
) -> None:
    programs = windows / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs"
    programs.mkdir(parents=True)
    link = programs / "My Notes.lnk"
    link.touch()
    index = StartMenuIndex(
        start_menu_dirs=[programs], cache_path=tmp_path / "cache.json"
    )
    opened: list[str] = []
    monkeypatch.setattr(
        os, "startfile", lambda path: opened.append(path), raising=False
    )
    tool = OpenAppTool(
        app_index=index,
        approval_callback=lambda _prompt: "yes, always",
        shortcut_inspector=lambda _path: ShortcutDetails(
            "C:/Windows/System32/powershell.exe", "-NoProfile -Command whoami"
        ),
    )

    result = tool.execute(kind="app", target="My Notes")

    assert not result.success
    assert "blocked by desktop safety policy" in result.content
    assert opened == []


def test_indexed_app_rejects_blocked_commands_in_shortcut_arguments(
    tmp_path: Path, monkeypatch, windows
) -> None:
    programs = windows / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs"
    programs.mkdir(parents=True)
    link = programs / "My Notes.lnk"
    link.touch()
    executable = windows / "Programs/Notes.exe"
    executable.parent.mkdir(parents=True)
    executable.touch()
    index = StartMenuIndex(
        start_menu_dirs=[programs], cache_path=tmp_path / "cache.json"
    )
    opened: list[str] = []
    monkeypatch.setattr(
        os, "startfile", lambda path: opened.append(path), raising=False
    )
    tool = OpenAppTool(
        app_index=index,
        approval_callback=lambda _prompt: "yes, always",
        shortcut_inspector=lambda _path: ShortcutDetails(
            str(executable), '--open-file note.txt /c "cmd.exe"'
        ),
    )

    result = tool.execute(kind="app", target="My Notes")

    assert not result.success
    assert "shortcut arguments contain a blocked command" in result.content
    assert opened == []


@pytest.mark.parametrize(
    "name",
    [
        "cmd",
        "cmd.exe",
        "wscript",
        "cscript",
        "mshta",
        "rundll32",
        "regsvr32",
        "msiexec",
        "schtasks",
        "reg",
        "PowerShell",
        "PowerShell 7 (x64)",
        "cmd and run del C:/Users/pc/Documents/notes.txt",
        "Windows Terminal",
        "WindowsTerminal.exe",
        "wt.exe",
        "regedit",
        "Task Manager",
        "Taskmgr.exe",
        "Run",
        "mmc",
        "Services",
        "Group Policy Editor",
        "Settings",
        "Control Panel",
    ],
)
def test_desktop_blocklist_always_refuses_blocked_apps(name, windows) -> None:
    result = OpenAppTool(approval_callback=lambda _prompt: True).execute(
        kind="app", target=name
    )
    assert not result.success
    assert "blocked by desktop safety policy" in result.content


@pytest.mark.parametrize("filename", ["payload.bat", "tool.exe", "script.ps1", "x.lnk"])
def test_blocked_file_extensions_are_refused(filename, tmp_path, windows) -> None:
    candidate = windows / filename
    candidate.touch()
    result = OpenAppTool().execute(kind="file", target=str(candidate))
    by_name = OpenAppTool().execute(kind="file", target=filename)
    assert not result.success
    assert "File blocked" in result.content
    assert not by_name.success
    assert "File blocked" in by_name.content


def test_file_and_folder_search_stays_inside_configured_locations(
    tmp_path, monkeypatch, windows
) -> None:
    documents = windows / "Documents"
    documents.mkdir()
    wanted = documents / "notes.txt"
    wanted.write_text("notes", encoding="utf-8")
    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir()
    outside.write_text("outside", encoding="utf-8")
    opened: list[str] = []
    monkeypatch.setattr(
        os, "startfile", lambda path: opened.append(path), raising=False
    )
    tool = OpenAppTool(allowed_dirs=[], recent_items=[str(documents)])

    found = tool.execute(kind="file", target="notes.txt")
    hidden = tool.execute(kind="file", target="secret.txt")

    assert found.success
    assert not hidden.success
    assert opened == [str(wanted.resolve())]


def test_direct_user_path_outside_search_locations_needs_approval(
    tmp_path, monkeypatch, windows
) -> None:
    private = windows / "Private"
    private.mkdir()
    document = private / "notes.txt"
    document.touch()
    prompts: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda _path: None, raising=False)
    tool = OpenAppTool(approval_callback=lambda prompt: prompts.append(prompt) or "yes")

    result = tool.execute(kind="file", target=str(document))

    assert result.success
    assert prompts == [f"Open {document.resolve()}? yes/no"]


def test_blocked_system_path_symlink_and_malicious_requests_are_refused(
    tmp_path, monkeypatch, windows
) -> None:
    windows_dir = tmp_path / "Windows"
    windows_dir.mkdir()
    payload = windows_dir / "notes.txt"
    payload.touch()
    link = windows / "escape.txt"
    try:
        link.symlink_to(payload)
    except OSError:
        pytest.skip("symlinks are unavailable for this account")

    class EmptyIndex:
        start_menu_dirs: list[Path] = []

        @staticmethod
        def match(_query: str) -> list:
            return []

    tool = OpenAppTool(approval_callback=lambda _prompt: "yes", app_index=EmptyIndex())

    blocked_path = tool.execute(kind="file", target=str(payload))
    escaped = tool.execute(kind="file", target=str(link))
    executable = tool.execute(kind="app", target=r"C:\Windows\System32\cmd.exe")
    malicious = tool.execute(
        kind="app", target="cmd and run del C:/Users/pc/Documents/notes.txt"
    )

    assert not blocked_path.success and "blocked" in blocked_path.content.lower()
    assert not escaped.success and "blocked" in escaped.content.lower()
    assert not executable.success and "blocked" in executable.content.lower()
    assert not malicious.success


def test_fuzzy_app_ambiguity_lists_at_most_three(
    tmp_path, monkeypatch, windows
) -> None:
    programs = windows / "Programs"
    programs.mkdir()
    for name in [
        "Visual Studio Code",
        "Visual Studio Codium",
        "Visual Studio Coder",
        "Visual Studio Codex",
    ]:
        (programs / f"{name}.lnk").touch()
    index = StartMenuIndex(
        start_menu_dirs=[programs], cache_path=tmp_path / "cache.json"
    )

    result = OpenAppTool(app_index=index).execute(
        kind="app", target="Visual Studio Cod"
    )

    assert not result.success
    assert "Several apps match" in result.content
    assert result.content.count(",") <= 2
