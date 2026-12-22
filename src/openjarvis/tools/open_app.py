"""Open a small, fixed set of desktop targets without invoking a shell."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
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


def parse_open_shortcut(text: str) -> dict[str, str] | None:
    """Recognize a small, unambiguous set of direct open requests."""
    phrase = re.sub(r"[.!?,;:]+$", "", text.strip()).strip()
    match = _SIMPLE_OPEN.fullmatch(phrase) or _HINGLISH_OPEN.fullmatch(phrase)
    if match is None:
        return None
    target = match.group(1).strip().strip("\"'")
    normalized = target.casefold()
    if not target:
        return None
    if normalized == "gmail" or _DOMAIN.fullmatch(target):
        return {"kind": "url", "target": target}
    if normalized in _APP_ALIASES or normalized in {
        "cmd",
        "powershell",
        "terminal",
        "command-prompt",
    }:
        return {"kind": "app", "target": target}
    if urlsplit(target).scheme:
        return {"kind": "url", "target": target}
    return None


@ToolRegistry.register("open_app")
class OpenAppTool(BaseTool):
    """Open allowlisted apps, safe URLs, or existing allowed folders."""

    tool_id = "open_app"

    def __init__(
        self,
        allowed_dirs: list[str | Path] | None = None,
        desktop_level: int = 1,
    ) -> None:
        default = Path.home() / "working"
        roots = allowed_dirs if allowed_dirs is not None else [default]
        self._allowed_dirs = [Path(p).expanduser().resolve() for p in roots]
        self._desktop_level = desktop_level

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
            if not target or any(ord(c) < 32 for c in target):
                return self._result("A valid target is required.")
            if kind == "app":
                return self._open_app(target)
            if kind == "url":
                return self._open_url(target)
            if kind == "folder":
                return self._open_folder(target)
            return self._result(
                f"The {kind or 'requested'} action is not available in this phase."
            )
        except Exception as exc:
            return self._result(f"Could not open target: {exc}")

    def _open_app(self, target: str) -> ToolResult:
        key = _APP_ALIASES.get(target.casefold())
        if key is None:
            return self._result(f"App not found in the allowlist: {target}")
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
