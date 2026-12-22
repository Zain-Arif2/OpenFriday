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


@ToolRegistry.register("open_app")
class OpenAppTool(BaseTool):
    """Open allowlisted apps, safe URLs, or existing allowed folders."""

    tool_id = "open_app"

    def __init__(self, allowed_dirs: list[str | Path] | None = None) -> None:
        default = Path.home() / "working"
        self._allowed_dirs = [
            Path(p).expanduser().resolve() for p in (allowed_dirs or [default])
        ]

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
            target = str(params.get("target", "")).strip()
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
        if executable is None and key in {"notepad", "calc", "explorer", "msedge"}:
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
