"""Open a small, fixed set of desktop targets without invoking a shell."""

from __future__ import annotations

import difflib
import os
import re
import shutil
import stat as stat_module
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_APP_ALIASES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "vscode": "code",
    "visual studio code": "code",
    "code": "code",
    "explorer": "explorer",
    "file explorer": "explorer",
}
_DOMAIN = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*)?$"
)
_SIMPLE_OPEN = re.compile(r"^open\s+(.+)$", re.IGNORECASE)
_HINGLISH_OPEN = re.compile(r"^(.+?)\s+(?:kholo|open\s+karo)$", re.IGNORECASE)
_CREATE_FOLDER = re.compile(
    r"^(?:create\s+a\s+folder\s+called|make\s+a\s+folder\s+named)\s+(.+?)"
    r"(?:\s+and\s+open\s+it)?$",
    re.IGNORECASE,
)
_FOLDER_BANAO = re.compile(r"^folder\s+banao\s+(.+?)$", re.IGNORECASE)
_NAMED_FOLDER_BANAO = re.compile(
    r"^(.+?)\s+naam\s+ka\s+folder\s+banao(?:\s+aur\s+kholo)?$",
    re.IGNORECASE,
)
_BLOCKED_APP_NAMES = {
    "cmd",
    "cmd.exe",
    "command prompt",
    "powershell",
    "windows powershell",
    "powershell ise",
    "pwsh",
    "wscript",
    "cscript",
    "mshta",
    "rundll32",
    "regsvr32",
    "msiexec",
    "schtasks",
    "reg",
    "windows terminal",
    "windowsterminal",
    "wt",
    "terminal",
    "regedit",
    "registry editor",
    "task manager",
    "taskmgr",
    "run",
    "run dialog",
    "mmc",
    "services",
    "services console",
    "group policy editor",
    "local group policy editor",
    "settings",
    "control panel",
    "windows security",
    "windows defender firewall",
    "user account control",
}
_BLOCKED_FILE_SUFFIXES = {
    ".exe",
    ".com",
    ".scr",
    ".bat",
    ".cmd",
    ".ps1",
    ".psm1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".hta",
    ".msi",
    ".msp",
    ".reg",
    ".lnk",
    ".jar",
    ".py",
    ".sh",
    ".dll",
    ".cpl",
    ".msc",
    ".appref-ms",
    ".url",
    ".website",
    ".pif",
    ".scf",
    ".gadget",
}
_MAX_SEARCH_SECONDS = 0.75
_MAX_SEARCH_ENTRIES = 5000
_MAX_FILE_BYTES = 100 * 1024 * 1024


def parse_new_folder_shortcut(text: str) -> dict[str, Any] | None:
    """Recognize the exact English and Hinglish folder-create phrases."""
    phrase = re.sub(r"[.!?,;:]+$", "", text.strip()).strip()
    match = (
        _CREATE_FOLDER.fullmatch(phrase)
        or _FOLDER_BANAO.fullmatch(phrase)
        or _NAMED_FOLDER_BANAO.fullmatch(phrase)
    )
    if match is None:
        return None
    return {"kind": "new_folder", "target": match.group(1).strip(), "open_after": True}


def _normalize_alias_key(text: str) -> str:
    """Normalize a folder alias phrase for case-insensitive matching."""
    folded = re.sub(r"\s+", " ", text.strip().strip("\"'")).casefold()
    return folded.removeprefix("the ").strip()


def parse_open_shortcut(
    text: str,
    folder_aliases: dict[str, str] | None = None,
) -> dict[str, str] | None:
    """Recognize a small, unambiguous set of direct open requests."""
    phrase = re.sub(r"[.!?,;:]+$", "", text.strip()).strip()
    match = _SIMPLE_OPEN.fullmatch(phrase) or _HINGLISH_OPEN.fullmatch(phrase)
    if match is None:
        return None
    target = match.group(1).strip().strip("\"'")
    normalized = target.casefold()
    if not target:
        return None
    if normalized in _APP_ALIASES or _is_blocked_app_name(normalized):
        return {"kind": "app", "target": target}
    target_path = Path(target)
    suffix = target_path.suffix.casefold()
    has_path_sep = "/" in target or "\\" in target or ":\\" in target
    if suffix in _BLOCKED_FILE_SUFFIXES and (has_path_sep or suffix != ".com"):
        return {"kind": "file", "target": target}
    if normalized == "gmail" or _DOMAIN.fullmatch(target):
        return {"kind": "url", "target": target}
    if folder_aliases:
        alias_keys = {_normalize_alias_key(k) for k in folder_aliases}
        if _normalize_alias_key(target) in alias_keys:
            return {"kind": "folder", "target": target}
    if urlsplit(target).scheme:
        return {"kind": "url", "target": target}
    if not any(separator in target for separator in ("/", "\\")):
        try:
            from openjarvis.tools.desktop_apps import StartMenuIndex

            if StartMenuIndex().match(target):
                return {"kind": "app", "target": target}
        except (OSError, RuntimeError, ValueError):
            pass
    return None


def _is_blocked_app_name(name: str) -> bool:
    folded = name.strip().casefold()
    without_extension = folded.removesuffix(".exe").strip()
    return (
        folded in _BLOCKED_APP_NAMES
        or without_extension in _BLOCKED_APP_NAMES
        or any(
            without_extension.startswith(command + " ")
            for command in (
                "cmd",
                "powershell",
                "pwsh",
                "wscript",
                "cscript",
                "mshta",
                "rundll32",
                "regsvr32",
                "msiexec",
                "schtasks",
                "reg",
                "regedit",
                "mmc",
            )
        )
        or any(
            marker in folded
            for marker in (
                "powershell",
                "command prompt",
                "windows terminal",
                "windowsterminal",
                "taskmgr",
                "task manager",
                "registry editor",
                "group policy",
                "control panel",
                "windows security",
                "defender firewall",
                "user account control",
            )
        )
    )


@ToolRegistry.register("open_app")
class OpenAppTool(BaseTool):
    """Open allowlisted targets and create one explicitly approved folder."""

    tool_id = "open_app"

    def __init__(
        self,
        allowed_dirs: list[str | Path] | None = None,
        desktop_level: int = 1,
        allow_actions: bool = False,
        approval_callback: Any = None,
        recent_items: list[str] | None = None,
        app_index: Any = None,
        trusted_apps: Any = None,
        shortcut_inspector: Any = None,
        folder_aliases: dict[str, str] | None = None,
    ) -> None:
        default = Path.home() / "working"
        roots = allowed_dirs if allowed_dirs is not None else [default]
        self._allowed_dirs = [Path(p).expanduser().resolve() for p in roots]
        self._desktop_level = desktop_level
        self._allow_actions = allow_actions is True
        self._approval_callback = approval_callback
        self._recent_items = list(recent_items or [])
        self._app_index = app_index
        self._trusted_apps = trusted_apps
        self._shortcut_inspector = shortcut_inspector
        raw_aliases = folder_aliases if folder_aliases is not None else {}
        self._folder_aliases = {
            _normalize_alias_key(k): str(v)
            for k, v in raw_aliases.items()
            if k and v
        }

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="open_app",
            description=(
                "Open an app, a web URL, a file or a folder on this Windows computer, "
                "or create one new folder and open it."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["app", "url", "folder", "file", "new_folder"],
                    },
                    "target": {"type": "string"},
                    "parent": {"type": "string"},
                    "open_after": {"type": "boolean"},
                },
                "required": ["kind", "target"],
            },
            category="desktop",
        )

    def _result(self, message: str, success: bool = False) -> ToolResult:
        return ToolResult(tool_name=self.tool_id, content=message, success=success)

    def execute(self, **params: Any) -> ToolResult:
        try:
            if sys.platform != "win32":
                return self._result("Desktop opening is unsupported on this platform.")
            kind = str(params.get("kind", "")).strip().lower()
            raw_target = str(params.get("target", ""))
            if kind == "url" and raw_target != raw_target.strip():
                return self._result("URL blocked: spaces are not allowed.")
            if isinstance(self._desktop_level, bool) or self._desktop_level not in {
                0,
                1,
                2,
                3,
            }:
                return self._result("Desktop level must be an integer from 0 to 3.")
            if self._desktop_level == 0:
                return self._result(
                    "Desktop actions are disabled by FRIDAY_DESKTOP_LEVEL."
                )
            target = raw_target.strip()
            if kind == "new_folder":
                return self._create_folder(
                    raw_target,
                    parent=params.get("parent"),
                    open_after=params.get("open_after", True),
                )
            if not target or any(ord(c) < 32 for c in target):
                return self._result("A valid target is required.")
            if kind == "app":
                return self._open_app(target)
            if kind == "url":
                return self._open_url(target)
            if kind == "folder":
                return self._open_folder_target(target)
            if kind == "file":
                return self._open_file_target(target)
            if kind in {"delete", "remove", "move", "rename", "overwrite"}:
                return self._result(
                    "Not allowed: open_app cannot delete, move, rename, or "
                    "overwrite files or folders."
                )
            return self._result(
                f"The {kind or 'requested'} action is not available in this phase."
            )
        except Exception as exc:
            return self._result(f"Could not open target: {exc}")

    def _open_app(self, target: str) -> ToolResult:
        normalized = target.strip().casefold()
        if _is_blocked_app_name(normalized):
            return self._result(f"App blocked by desktop safety policy: {target}")
        target_path = Path(target).expanduser()
        if target_path.is_absolute() or ":\\" in target:
            if target_path.suffix.casefold() in _BLOCKED_FILE_SUFFIXES:
                return self._result(
                    "App blocked: executable paths cannot be launched by name."
                )
            try:
                resolved_target = target_path.resolve(strict=True)
            except (OSError, RuntimeError):
                return self._result(f"App not found: {target}")
            if self._is_blocked_folder(resolved_target) or not self._is_user_path(
                resolved_target
            ):
                return self._result(
                    "App blocked: system and non-user paths are not allowed."
                )
            return self._result("App not found in the Start Menu index: " + target)

        key = _APP_ALIASES.get(normalized)
        if key is None:
            return self._open_indexed_app(target)
        executable = shutil.which(key)
        if executable is None:
            local_appdata = os.environ.get("LOCALAPPDATA")
            candidates = {
                "chrome": [
                    Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
                    / "Google/Chrome/Application/chrome.exe",
                    Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
                    / "Google/Chrome/Application/chrome.exe",
                ],
                "msedge": [
                    Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
                    / "Microsoft/Edge/Application/msedge.exe",
                    Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
                    / "Microsoft/Edge/Application/msedge.exe",
                ],
                "code": [
                    Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
                    / "Microsoft VS Code/Code.exe",
                ],
            }
            if local_appdata:
                candidates["chrome"].append(
                    Path(local_appdata) / "Google/Chrome/Application/chrome.exe"
                )
                candidates["code"].insert(
                    0,
                    Path(local_appdata) / "Programs/Microsoft VS Code/Code.exe",
                )
            executable = next(
                (str(path) for path in candidates.get(key, []) if path.is_file()),
                None,
            )
        if executable is None and key in {"notepad", "calc", "explorer"}:
            executable = f"{key}.exe"
        if executable is None:
            return self._result(f"App not found: {target}")
        subprocess.Popen([executable], shell=False)
        return self._result(f"Opened {target}.", True)

    def _open_indexed_app(self, target: str) -> ToolResult:
        from openjarvis.tools.desktop_apps import StartMenuIndex, TrustedApps

        index = self._app_index or StartMenuIndex()
        matches = index.match(target)
        if not matches:
            suggestions = self._close_app_matches(target, index)
            if suggestions:
                return self._result(
                    f"App not found: {target}. Close matches: {', '.join(suggestions)}."
                )
            return self._result(f"App not found in the Start Menu index: {target}")
        if len(matches) > 1:
            options = ", ".join(
                f"{item.name} ({Path(item.path).parent.name})" for item in matches[:3]
            )
            return self._result(
                f"Several apps match. Which one did you mean: {options}?"
            )
        app = matches[0]
        path = Path(app.path)
        try:
            path = path.resolve(strict=True)
        except OSError:
            return self._result(f"App shortcut not found: {app.name}")
        is_start_menu_shortcut = (
            any(
                path == root.resolve() or path.is_relative_to(root.resolve())
                for root in index.start_menu_dirs
            )
            and path.suffix.casefold() == ".lnk"
        )
        if not is_start_menu_shortcut:
            return self._result(
                "App blocked: only indexed Start Menu shortcuts launch."
            )
        all_users_programs = (
            Path(os.environ.get("PROGRAMDATA", "C:/ProgramData"))
            / "Microsoft/Windows/Start Menu/Programs"
        ).resolve()
        is_all_users_shortcut = path.is_relative_to(all_users_programs)
        if self._is_blocked_folder(path) and not is_all_users_shortcut:
            return self._result("App blocked: system locations are not allowed.")
        if _is_blocked_app_name(app.name):
            return self._result(f"App blocked by desktop safety policy: {app.name}")

        try:
            if self._shortcut_inspector is None:
                from openjarvis.tools.shell_links import inspect_shell_link

                inspector = inspect_shell_link
            else:
                inspector = self._shortcut_inspector
            shortcut = inspector(path)
        except Exception:
            return self._result(
                f"App blocked: could not inspect the launch target for {app.name}."
            )
        expanded_target = os.path.expandvars(shortcut.target)
        if expanded_target.startswith(("\\\\", "//")):
            return self._result(
                "App blocked: network executable targets are not allowed."
            )
        target_path = Path(expanded_target)
        if _is_blocked_app_name(target_path.name):
            return self._result(
                f"App blocked by desktop safety policy: {target_path.name}"
            )
        if target_path.suffix.casefold() in _BLOCKED_FILE_SUFFIXES - {".exe"}:
            return self._result(
                f"App blocked: shortcut target type {target_path.suffix} "
                "is not allowed."
            )
        if not target_path.is_absolute():
            return self._result(
                "App blocked: shortcut target is not an absolute app path."
            )
        try:
            target_path = target_path.resolve(strict=True)
        except OSError:
            return self._result(
                f"App blocked: launch target for {app.name} was not found."
            )
        if not target_path.is_file() or target_path.suffix.casefold() != ".exe":
            return self._result(
                "App blocked: only installed executable app targets launch."
            )
        if self._is_blocked_folder(target_path) and not self._is_program_files_path(
            target_path
        ):
            return self._result(
                "App blocked: executable target is in a blocked system location."
            )
        if self._contains_blocked_command(shortcut.arguments):
            return self._result(
                "App blocked: shortcut arguments contain a blocked command."
            )

        trusted = self._trusted_apps or TrustedApps()
        if not trusted.contains(app.name, str(path)):
            approval_prompt = (
                f"Open {app.name} ({target_path}; shortcut {path})? yes/no/yes, always"
            )
            if self._approval_callback is None:
                return self._result(f"Approval required: {approval_prompt}")
            try:
                choice = self._approval_callback(approval_prompt)
            except Exception as exc:
                return self._result(f"App approval failed: {exc}")
            normalized = choice.strip().casefold() if isinstance(choice, str) else ""
            if choice is not True and normalized not in {"yes", "yes, always"}:
                return self._result(f"App opening not approved: {app.name}.")
            if normalized == "yes, always":
                trusted.add(app.name, str(path))
        try:
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                return self._result("Desktop opening is unsupported on this platform.")
            startfile(str(path))
        except OSError as exc:
            return self._result(f"Could not open {app.name}: {exc}")
        return self._result(f"Opened {app.name}.", True)

    def _open_url(self, target: str) -> ToolResult:
        if any(ch.isspace() for ch in target):
            return self._result("URL blocked: spaces are not allowed.")
        if target.casefold() == "gmail":
            url = "https://mail.google.com"
        else:
            parts = urlsplit(target)
            if parts.scheme:
                if parts.scheme.casefold() not in {"http", "https"} or not parts.netloc:
                    return self._result(
                        "URL blocked: only http and https URLs are allowed."
                    )
                if parts.username is not None or parts.password is not None:
                    return self._result(
                        "URL blocked: embedded credentials are not allowed."
                    )
                url = target
            elif _DOMAIN.fullmatch(target):
                url = "https://" + target
            else:
                return self._result(
                    "URL not recognized. Use an http/https URL or a bare domain."
                )
        if not webbrowser.open(url):
            return self._result("The browser did not accept the URL.")
        return self._result(f"Opened {url}.", True)

    def _open_folder(self, target: str) -> ToolResult:
        raw = Path(target).expanduser()
        if ".." in raw.parts or target.startswith(("\\\\", "//")):
            return self._result(
                "Folder blocked: traversal and network paths are not allowed."
            )
        try:
            path = raw.resolve(strict=True)
        except FileNotFoundError:
            return self._result(f"Folder not found: {target}")
        if not path.is_dir():
            return self._result(f"Folder not found: {target}")
        if self._is_blocked_folder(path):
            return self._result(
                "Folder blocked: system and profile locations are not allowed."
            )
        if not any(
            path == root or path.is_relative_to(root) for root in self._allowed_dirs
        ):
            return self._result(
                "Folder blocked: it is outside the allowed directories."
            )
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            return self._result("Desktop opening is unsupported on this platform.")
        startfile(str(path))
        return self._result(f"Opened {path}.", True)

    def _close_app_matches(self, target: str, index: Any) -> list[str]:
        candidates = list(_APP_ALIASES.keys())
        try:
            apps = getattr(index, "apps", None) or getattr(index, "list_apps", lambda: [])()
            candidates.extend(
                str(getattr(item, "name", item)) for item in apps if item
            )
        except Exception:
            pass
        seen: dict[str, str] = {}
        for name in candidates:
            seen.setdefault(name.casefold(), name)
        # Use a strict cutoff so unrelated words (e.g. random cities) are never suggested.
        matched = difflib.get_close_matches(
            target.strip().casefold(), list(seen.keys()), n=3, cutoff=0.72
        )
        return [seen[key] for key in matched]

    def _close_item_matches(self, target: str, *, want_directory: bool) -> list[str]:
        candidates: list[str] = []
        if want_directory:
            candidates.extend(self._folder_aliases.keys())
        for root in self._search_roots():
            if not root.is_dir():
                continue
            try:
                for entry in root.iterdir():
                    if entry.is_dir() == want_directory:
                        candidates.append(entry.name)
            except OSError:
                continue
        seen: dict[str, str] = {}
        for name in candidates:
            seen.setdefault(name.casefold(), name)
        matched = difflib.get_close_matches(
            target.strip().casefold(), list(seen.keys()), n=3, cutoff=0.4
        )
        return [seen[key] for key in matched]

    def _open_folder_target(self, target: str) -> ToolResult:
        alias_key = _normalize_alias_key(target)
        if alias_key in self._folder_aliases:
            return self._open_folder(self._folder_aliases[alias_key])
        if self._looks_like_path(target):
            return self._open_resolved_item(
                Path(target).expanduser(), is_directory=True
            )
        return self._open_searched_target(target, want_directory=True)

    def _open_file_target(self, target: str) -> ToolResult:
        if self._looks_like_path(target):
            return self._open_resolved_item(
                Path(target).expanduser(), is_directory=False
            )
        return self._open_searched_target(target, want_directory=False)

    @staticmethod
    def _looks_like_path(target: str) -> bool:
        return bool(
            Path(target).is_absolute() or ":\\" in target or target.startswith("\\\\")
        )

    def _search_roots(self) -> list[Path]:
        home = Path.home()
        if sys.platform == "win32":
            home = Path(os.environ.get("USERPROFILE", str(home)))
        roots = [
            home / "Desktop",
            home / "Documents",
            home / "Downloads",
            home / "Pictures",
            home / "Videos",
            home / "Music",
            home / "working",
            *self._allowed_dirs,
        ]
        roots.extend(Path(item).expanduser() for item in self._recent_items)
        result: list[Path] = []
        seen: set[str] = set()
        for root in roots:
            try:
                resolved = root.resolve(strict=True)
            except OSError:
                continue
            key = str(resolved).casefold()
            if resolved.is_dir() and key not in seen and self._is_user_path(resolved):
                seen.add(key)
                result.append(resolved)
            elif resolved.exists() and key not in seen and self._is_user_path(resolved):
                seen.add(key)
                result.append(resolved)
        return result

    def _open_searched_target(self, target: str, *, want_directory: bool) -> ToolResult:
        if not target or any(ord(char) < 32 for char in target):
            return self._result("A valid file or folder name is required.")
        if ".." in Path(target).parts or target.startswith(("\\\\", "//")):
            return self._result(
                "Path blocked: traversal and network paths are not allowed."
            )
        if any(separator in target for separator in ("/", "\\")):
            return self._result(
                "Use a file or folder name, or provide an absolute path."
            )
        if (
            not want_directory
            and Path(target).suffix.casefold() in _BLOCKED_FILE_SUFFIXES
        ):
            return self._result(
                f"File blocked: {Path(target).suffix} files cannot be opened."
            )
        matches = self._search_items(target, want_directory=want_directory)
        if not matches:
            suggestions = self._close_item_matches(
                target, want_directory=want_directory
            )
            label = "folder" if want_directory else "file"
            if suggestions:
                return self._result(
                    f"No matching {label} found: {target}. "
                    f"Close matches: {', '.join(suggestions)}."
                )
            return self._result(f"No matching {label} found: {target}")
        if len(matches) > 1:
            names = ", ".join(str(path) for path in matches[:5])
            return self._result(
                f"Several matches found; which one did you mean? {names}"
            )
        return self._open_resolved_item(matches[0], is_directory=want_directory)

    def _search_items(self, query: str, *, want_directory: bool) -> list[Path]:
        folded = Path(query).name.casefold()
        deadline = time.monotonic() + _MAX_SEARCH_SECONDS
        inspected = 0
        found: list[Path] = []
        for root in self._search_roots():
            if root.is_file():
                candidates = (
                    [root]
                    if not want_directory and root.name.casefold() == folded
                    else []
                )
            else:
                candidates = []
                try:
                    for current, dirnames, filenames in os.walk(
                        root, followlinks=False
                    ):
                        if time.monotonic() > deadline:
                            return self._deduplicate(found)
                        inspected += 1
                        if inspected > _MAX_SEARCH_ENTRIES:
                            return self._deduplicate(found)
                        dirnames[:] = [
                            name
                            for name in dirnames
                            if not self._is_reparse_point(Path(current) / name)
                        ]
                        values = dirnames if want_directory else filenames
                        for name in values:
                            inspected += 1
                            if (
                                inspected > _MAX_SEARCH_ENTRIES
                                or time.monotonic() > deadline
                            ):
                                return self._deduplicate(found)
                            path = Path(current) / name
                            if name.casefold() == folded:
                                candidates.append(path)
                        if len(found) + len(candidates) >= 5:
                            break
                except OSError:
                    continue
            for path in candidates:
                try:
                    resolved = path.resolve(strict=True)
                    if resolved.is_dir() != want_directory or not self._is_user_path(
                        resolved
                    ):
                        continue
                    if not want_directory and (
                        resolved.suffix.casefold() in _BLOCKED_FILE_SUFFIXES
                        or resolved.stat().st_size > _MAX_FILE_BYTES
                    ):
                        continue
                    found.append(resolved)
                    if len(found) >= 5:
                        return self._deduplicate(found)
                except OSError:
                    continue
        return self._deduplicate(found)

    @staticmethod
    def _deduplicate(paths: list[Path]) -> list[Path]:
        return list(dict.fromkeys(paths))[:5]

    @staticmethod
    def _is_reparse_point(path: Path) -> bool:
        try:
            info = path.lstat()
        except OSError:
            return True
        reparse_attribute = getattr(stat_module, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        return path.is_symlink() or bool(
            getattr(info, "st_file_attributes", 0) & reparse_attribute
        )

    def _open_resolved_item(self, path: Path, *, is_directory: bool) -> ToolResult:
        if ".." in path.parts or str(path).startswith(("\\\\", "//")):
            return self._result(
                "Path blocked: traversal and network paths are not allowed."
            )
        try:
            resolved = path.resolve(strict=True)
        except OSError:
            return self._result(
                f"{'Folder' if is_directory else 'File'} not found: {path}"
            )
        if resolved.is_dir() != is_directory:
            return self._result(
                f"{'Folder' if is_directory else 'File'} not found: {path}"
            )
        if self._is_blocked_folder(resolved) or not self._is_user_path(resolved):
            return self._result(
                "Path blocked: system and profile locations are not allowed."
            )
        if not is_directory:
            if resolved.suffix.casefold() in _BLOCKED_FILE_SUFFIXES:
                return self._result(
                    f"File blocked: {resolved.suffix} files cannot be opened."
                )
            try:
                if resolved.stat().st_size > _MAX_FILE_BYTES:
                    return self._result(
                        "File blocked: files larger than 100 MB are not opened."
                    )
            except OSError:
                return self._result(f"File not found: {resolved}")
        roots = self._search_roots()
        inside_search = any(
            resolved == root or resolved.is_relative_to(root) for root in roots
        )
        if not inside_search:
            if self._approval_callback is None:
                return self._result(f"Approval required: Open {resolved}? yes/no")
            try:
                approved = self._approval_callback(f"Open {resolved}? yes/no")
            except Exception as exc:
                return self._result(f"Path approval failed: {exc}")
            if approved is not True and not (
                isinstance(approved, str)
                and approved.strip().casefold() in {"yes", "yes, always"}
            ):
                return self._result(f"Opening path not approved: {resolved}")
        try:
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                return self._result("Desktop opening is unsupported on this platform.")
            startfile(str(resolved))
        except OSError as exc:
            return self._result(f"Could not open {resolved}: {exc}")
        return self._result(f"Opened {resolved}.", True)

    @staticmethod
    def _is_user_path(path: Path) -> bool:
        try:
            home = Path(os.environ.get("USERPROFILE", str(Path.home()))).resolve()
            return path == home or path.is_relative_to(home)
        except (OSError, ValueError):
            return False

    @staticmethod
    def _is_program_files_path(path: Path) -> bool:
        roots = [
            Path(os.environ.get("PROGRAMFILES", "C:/Program Files")),
            Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")),
        ]
        try:
            return any(path.is_relative_to(root.resolve()) for root in roots)
        except (OSError, ValueError):
            return False

    @staticmethod
    def _contains_blocked_command(arguments: str) -> bool:
        return bool(
            re.search(
                r"(?i)(?<![a-z0-9_-])(?:cmd|powershell|pwsh|wscript|cscript|"
                r"mshta|rundll32|regsvr32|msiexec|schtasks|reg|regedit|mmc)"
                r"(?:\.exe)?(?![a-z0-9_-])",
                arguments,
            )
        )

    def _create_folder(
        self,
        name: str,
        *,
        parent: Any = None,
        open_after: Any = True,
    ) -> ToolResult:
        if not self._valid_folder_name(name):
            return self._result("Folder name is invalid or reserved.")
        if not isinstance(open_after, bool):
            return self._result("open_after must be true or false.")

        if not self._allowed_dirs:
            return self._result("No allowed parent directory is configured.")
        parent_value = parent if parent not in {None, ""} else self._allowed_dirs[0]
        parent_text = str(parent_value)
        parent_path = self._resolve_allowed_folder(parent_text)
        if isinstance(parent_path, str):
            return self._result(parent_path)
        folder_path = parent_path / name

        # Existing directories can be opened without granting create permission.
        if folder_path.exists():
            if not folder_path.is_dir():
                return self._result(f"A file already exists at {folder_path}.")
            if not open_after:
                return self._result(f"Folder already exists: {folder_path}.", True)
            opened = self._open_folder(str(folder_path))
            if opened.success:
                return self._result(f"Folder already exists; {opened.content}", True)
            return self._result(
                f"Folder already exists at {folder_path}, but could not open it: "
                f"{opened.content}"
            )

        if not self._allow_actions:
            return self._result(
                "Not allowed: folder creation requires FRIDAY_ALLOW_ACTIONS."
            )
        if self._approval_callback is None:
            return self._result(
                f"Not allowed: approval is required to create folder {folder_path}."
            )
        approval_prompt = f"Create folder {folder_path}? yes/no"
        try:
            approved = self._approval_callback(approval_prompt)
        except Exception as exc:
            return self._result(f"Folder creation approval failed: {exc}")
        if approved is not True and not (
            isinstance(approved, str) and approved.strip().casefold() == "yes"
        ):
            return self._result(f"Folder creation not approved: {folder_path}.")

        try:
            os.makedirs(folder_path, exist_ok=False)
        except FileExistsError:
            if folder_path.is_dir():
                if not open_after:
                    return self._result(f"Folder already exists: {folder_path}.", True)
                opened = self._open_folder(str(folder_path))
                if opened.success:
                    return self._result(
                        f"Folder already exists; {opened.content}", True
                    )
                return self._result(
                    f"Folder already exists at {folder_path}, but could not open it: "
                    f"{opened.content}"
                )
            return self._result(f"A file already exists at {folder_path}.")
        except PermissionError:
            return self._result(
                f"Could not create folder {folder_path}: permission denied."
            )
        except OSError as exc:
            return self._result(f"Could not create folder {folder_path}: {exc}")

        if not open_after:
            return self._result(f"Created folder {folder_path}.", True)
        try:
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                return self._result(
                    f"Created folder {folder_path}, but opening it is unsupported."
                )
            startfile(str(folder_path))
        except Exception as exc:
            return self._result(
                f"Created folder {folder_path}, but could not open it: {exc}"
            )
        return self._result(f"Created and opened folder {folder_path}.", True)

    @staticmethod
    def _valid_folder_name(name: str) -> bool:
        if not name or len(name) > 80 or name in {".", ".."}:
            return False
        if name != name.strip() or name.endswith((".", " ")) or ".." in name:
            return False
        if not all(char.isalpha() or char.isdigit() or char in " ._-" for char in name):
            return False
        stem = name.split(".", 1)[0].upper()
        if stem in {"CON", "PRN", "AUX", "NUL"}:
            return False
        if re.fullmatch(r"(?:COM|LPT)[1-9]", stem):
            return False
        return True

    def _resolve_allowed_folder(self, target: str) -> Path | str:
        raw = Path(target).expanduser()
        if ".." in raw.parts or target.startswith(("\\\\", "//")):
            return "Folder blocked: traversal and network paths are not allowed."
        try:
            path = raw.resolve(strict=True)
        except FileNotFoundError:
            return f"Folder not found: {target}"
        except OSError as exc:
            return f"Folder path could not be resolved: {exc}"
        if not path.is_dir():
            return f"Folder not found: {target}"
        if self._is_blocked_folder(path):
            return "Folder blocked: system and profile locations are not allowed."
        if not any(
            path == root or path.is_relative_to(root) for root in self._allowed_dirs
        ):
            return "Folder blocked: it is outside the allowed directories."
        return path

    @staticmethod
    def _is_blocked_folder(path: Path) -> bool:
        """Reject system, startup, and other-user locations independently of config."""
        if sys.platform != "win32":
            return False
        home = Path.home().resolve()
        roots = [
            Path(os.environ.get("SystemRoot", "C:/Windows")),
            Path(os.environ.get("PROGRAMFILES", "C:/Program Files")),
            Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")),
            Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")),
            Path(os.environ.get("APPDATA", str(home / "AppData/Roaming")))
            / "Microsoft/Windows/Start Menu/Programs/Startup",
        ]
        program_data_startup = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData"))
        roots.append(
            program_data_startup / "Microsoft/Windows/Start Menu/Programs/Startup"
        )
        for root in roots:
            try:
                if path == root or path.is_relative_to(root):
                    return True
            except (OSError, ValueError):
                return True

        profiles = home.parent
        try:
            if path.is_relative_to(profiles) and not path.is_relative_to(home):
                return True
        except (OSError, ValueError):
            return True
        return bool(
            path.drive and home.drive and path.drive.casefold() != home.drive.casefold()
        )
