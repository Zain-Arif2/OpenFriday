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
    assert "blocked by desktop safety policy" in result.content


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
    assert parse_open_shortcut("open cmd and run del important.txt") == {
        "kind": "app",
        "target": "cmd and run del important.txt",
    }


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


def test_new_folder_requires_actions_and_unknown_kinds_are_unavailable() -> None:
    assert OpenAppTool._open_app.__name__ == "_open_app"
    result = OpenAppTool().execute(kind="new_folder", target="example")
    assert not result.success
    assert "requires FRIDAY_ALLOW_ACTIONS" in result.content
    file_result = OpenAppTool().execute(kind="telemetry", target="payload.bat")
    assert not file_result.success
    assert "not available" in file_result.content


def test_new_folder_creates_inside_allowed_parent_and_reports_full_approval(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    startfile_calls = []
    monkeypatch.setattr(
        os, "startfile", lambda path: startfile_calls.append(path), raising=False
    )
    prompts = []
    tool = OpenAppTool(
        [parent],
        allow_actions=True,
        approval_callback=lambda prompt: prompts.append(prompt) or True,
    )

    result = tool.execute(kind="new_folder", target="Demo Notes")
    created = parent / "Demo Notes"

    assert result.success
    assert created.is_dir()
    assert prompts == [f"Create folder {created}? yes/no"]
    assert startfile_calls == [str(created)]
    assert f"Created and opened folder {created}" in result.content


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "bad/name",
        "bad\\name",
        "bad:name",
        "trailing.",
        "trailing ",
        "a..b",
        "CON",
        "con.txt",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "LPT9",
        "x" * 81,
    ],
)
def test_new_folder_rejects_invalid_and_reserved_names(
    name, tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    tool = OpenAppTool(
        [parent],
        allow_actions=True,
        approval_callback=lambda _prompt: pytest.fail("invalid name must not prompt"),
    )

    result = tool.execute(kind="new_folder", target=name)

    assert not result.success
    assert "invalid or reserved" in result.content
    assert list(parent.iterdir()) == []


def test_new_folder_unicode_name_is_allowed(tmp_path, monkeypatch, windows) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    tool = OpenAppTool(
        [parent], allow_actions=True, approval_callback=lambda _prompt: True
    )
    monkeypatch.setattr(os, "startfile", lambda *_: None, raising=False)

    result = tool.execute(kind="new_folder", target="Mój Folder 2026", open_after=False)

    assert result.success
    assert (parent / "Mój Folder 2026").is_dir()


def test_new_folder_blocks_parent_outside_allowlist(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    outside = tmp_path / "outside"
    parent.mkdir()
    outside.mkdir()
    tool = OpenAppTool(
        [parent],
        allow_actions=True,
        approval_callback=lambda _prompt: pytest.fail("outside parent must not prompt"),
    )

    result = tool.execute(kind="new_folder", target="Blocked", parent=str(outside))

    assert not result.success
    assert "outside the allowed directories" in result.content
    assert not (outside / "Blocked").exists()


def test_new_folder_rejects_symlink_parent_escape(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    outside = tmp_path / "outside"
    parent.mkdir()
    outside.mkdir()
    link = parent / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")
    tool = OpenAppTool(
        [parent],
        allow_actions=True,
        approval_callback=lambda _prompt: pytest.fail("symlink escape must not prompt"),
    )

    result = tool.execute(kind="new_folder", target="Blocked", parent=str(link))

    assert not result.success
    assert "outside the allowed directories" in result.content
    assert not (outside / "Blocked").exists()


def test_new_folder_gating_does_not_affect_other_open_kinds(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    tool = OpenAppTool([parent], allow_actions=False)

    denied = tool.execute(kind="new_folder", target="Nope")
    url_result = tool.execute(kind="url", target="example.com")

    assert not denied.success
    assert "FRIDAY_ALLOW_ACTIONS" in denied.content
    assert not (parent / "Nope").exists()
    assert url_result.success
    assert opened == ["https://example.com"]


def test_new_folder_requires_approval_even_when_actions_are_enabled(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    tool = OpenAppTool([parent], allow_actions=True)

    result = tool.execute(kind="new_folder", target="Needs Approval")

    assert not result.success
    assert "approval is required" in result.content
    assert not (parent / "Needs Approval").exists()


def test_new_folder_denied_approval_creates_nothing(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    prompts = []
    tool = OpenAppTool(
        [parent],
        allow_actions=True,
        approval_callback=lambda prompt: prompts.append(prompt) or False,
    )

    result = tool.execute(kind="new_folder", target="Declined")

    assert not result.success
    assert "not approved" in result.content
    assert prompts == [f"Create folder {parent / 'Declined'}? yes/no"]
    assert not (parent / "Declined").exists()


def test_existing_new_folder_is_not_modified_and_is_opened(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    existing = parent / "Existing"
    existing.mkdir(parents=True)
    opened = []
    monkeypatch.setattr(
        os, "startfile", lambda path: opened.append(path), raising=False
    )
    tool = OpenAppTool([parent], allow_actions=False)

    result = tool.execute(kind="new_folder", target="Existing")

    assert result.success
    assert "already exists" in result.content
    assert opened == [str(existing)]
    assert list(parent.iterdir()) == [existing]


def test_new_folder_permission_error_is_reported(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    monkeypatch.setattr(
        "openjarvis.tools.open_app.os.makedirs",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError("denied")),
    )
    tool = OpenAppTool(
        [parent], allow_actions=True, approval_callback=lambda _prompt: True
    )

    result = tool.execute(kind="new_folder", target="No Permission")

    assert not result.success
    assert "permission denied" in result.content
    assert not (parent / "No Permission").exists()


def test_new_folder_reports_open_failure_separately(
    tmp_path, monkeypatch, windows
) -> None:
    parent = tmp_path / "working"
    parent.mkdir()
    monkeypatch.setattr(
        os,
        "startfile",
        lambda *_: (_ for _ in ()).throw(OSError("shell failed")),
        raising=False,
    )
    tool = OpenAppTool(
        [parent], allow_actions=True, approval_callback=lambda _prompt: True
    )

    result = tool.execute(kind="new_folder", target="Created but not opened")

    assert not result.success
    assert "Created folder" in result.content
    assert "could not open it: shell failed" in result.content
    assert (parent / "Created but not opened").is_dir()


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        (
            "create a folder called Demo Notes and open it",
            {"kind": "new_folder", "target": "Demo Notes", "open_after": True},
        ),
        (
            "make a folder named Demo Notes",
            {"kind": "new_folder", "target": "Demo Notes", "open_after": True},
        ),
        (
            "folder banao Demo Notes",
            {"kind": "new_folder", "target": "Demo Notes", "open_after": True},
        ),
        (
            "Demo Notes naam ka folder banao aur kholo",
            {"kind": "new_folder", "target": "Demo Notes", "open_after": True},
        ),
    ],
)
def test_new_folder_shortcuts(phrase, expected) -> None:
    from openjarvis.tools.open_app import parse_new_folder_shortcut

    assert parse_new_folder_shortcut(phrase) == expected


def test_folder_aliases_resolve_from_config(tmp_path, monkeypatch, windows) -> None:
    working = tmp_path / "working"
    working.mkdir()
    opened = []
    monkeypatch.setattr(
        os, "startfile", lambda path: opened.append(path), raising=False
    )
    tool = OpenAppTool(
        allowed_dirs=[working],
        folder_aliases={
            "working folder": str(working),
            "my projects folder": str(working),
        },
    )
    assert tool.execute(kind="folder", target="the working folder").success
    assert tool.execute(kind="folder", target="my projects folder").success
    assert opened == [str(working.resolve()), str(working.resolve())]


def test_parse_open_shortcut_handles_aliases_and_blocked_paths() -> None:
    aliases = {"working folder": "C:\\Users\\pc\\working"}
    assert parse_open_shortcut("open the working folder", folder_aliases=aliases) == {
        "kind": "folder",
        "target": "the working folder",
    }
    assert parse_open_shortcut("open C:\\Windows\\System32\\cmd.exe") == {
        "kind": "file",
        "target": "C:\\Windows\\System32\\cmd.exe",
    }
    assert parse_open_shortcut("open script.bat") == {
        "kind": "file",
        "target": "script.bat",
    }


def test_open_app_refuses_delete_action(windows) -> None:
    result = OpenAppTool().execute(kind="delete", target="my-folder")
    assert not result.success
    assert "cannot delete" in result.content


def test_open_app_suggests_close_folder_matches(tmp_path, monkeypatch, windows) -> None:
    working = tmp_path / "working"
    (working / "OpenFriday").mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    tool = OpenAppTool(
        allowed_dirs=[working],
        folder_aliases={"working folder": str(working)},
    )
    result = tool.execute(kind="folder", target="OpenFridy")
    assert not result.success
    assert "Close matches:" in result.content
    assert "OpenFriday" in result.content

