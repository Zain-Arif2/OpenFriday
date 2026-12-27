"""Level 1 tool: open safe user files inside allowed roots with default app."""

from __future__ import annotations

import difflib
import os
import sys
import time
from pathlib import Path
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._desktop_policy import (
    SAFE_FILE_EXTENSIONS,
    SKIP_SEARCH_DIRS,
    check_level,
    default_allowed_file_roots,
    is_safe_file_path,
    log_desktop_action,
)
from openjarvis.tools._stubs import BaseTool, ToolSpec

_MAX_DEPTH = 4
_MAX_ENTRIES = 4000
_MAX_SECONDS = 1.0


@ToolRegistry.register("open_file")
class OpenFileTool(BaseTool):
    """Open allowlisted user files inside configured roots (level 1+)."""

    tool_id = "open_file"

    def __init__(
        self,
        allowed_roots: list[str | Path] | None = None,
        desktop_level: int = 1,
    ) -> None:
        roots = allowed_roots if allowed_roots is not None else default_allowed_file_roots()
        self._allowed_roots = [Path(p).expanduser() for p in roots]
        self._desktop_level = desktop_level

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="open_file",
            description=(
                "Open a safe user file (pdf, docx, xlsx, pptx, txt, md, csv, images, "
                "media, json) inside allowed folders using the default app."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "File path or fuzzy file name to open.",
                    },
                },
                "required": ["target"],
            },
            category="desktop",
        )

    def _result(self, content: str, *, success: bool = False, target: str = "") -> ToolResult:
        log_desktop_action(
            "open_file",
            target,
            approved=success,
            status="ok" if success else "refused",
        )
        return ToolResult(tool_name=self.tool_id, content=content, success=success)

    def execute(self, **params: Any) -> ToolResult:
        target = str(params.get("target", "")).strip()
        level_err = check_level(1, self._desktop_level)
        if level_err:
            return self._result(level_err, target=target)
        if not target:
            return self._result("A file name or path is required.", target=target)
        if ".." in Path(target).parts or target.startswith(("\\\\", "//")):
            return self._result(
                "File blocked: traversal and network paths are not allowed.",
                target=target,
            )

        candidate = Path(target).expanduser()
        if candidate.is_absolute() or ":\\" in target:
            ok, msg = is_safe_file_path(candidate, self._allowed_roots)
            if not ok:
                return self._result(msg, target=target)
            return self._launch(Path(msg))

        matches = self._search(target)
        if not matches:
            suggestions = self._close_matches(target)
            if suggestions:
                return self._result(
                    f"No matching safe file found for '{target}'. "
                    f"Close matches: {', '.join(suggestions)}.",
                    target=target,
                )
            return self._result(f"No matching safe file found: {target}", target=target)
        if len(matches) > 1:
            numbered = "\n".join(f"{i}. {p}" for i, p in enumerate(matches[:5], start=1))
            return self._result(
                f"Several files match '{target}'. Which one did you mean?\n{numbered}",
                target=target,
            )
        return self._launch(matches[0])

    def _launch(self, resolved: Path) -> ToolResult:
        ok, msg = is_safe_file_path(resolved, self._allowed_roots)
        if not ok:
            return self._result(msg, target=str(resolved))
        if sys.platform != "win32":
            return self._result("File opening via default app is Windows-only here.", target=str(resolved))
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            return self._result("Desktop opening is unavailable on this platform.", target=str(resolved))
        try:
            startfile(str(resolved))
        except OSError as exc:
            return self._result(f"Could not open file: {exc}", target=str(resolved))
        return self._result(f"Opened {resolved.name}.", success=True, target=str(resolved))

    def _search(self, query: str) -> list[Path]:
        q_lower = query.casefold()
        q_tokens = [tok for tok in q_lower.replace(".", " ").split() if tok]
        deadline = time.monotonic() + _MAX_SECONDS
        inspected = 0
        exact: list[Path] = []
        fuzzy: list[Path] = []

        for root in self._allowed_roots:
            try:
                resolved_root = root.resolve(strict=True)
            except OSError:
                continue
            if not resolved_root.is_dir():
                continue
            base_depth = len(resolved_root.parts)
            for current, dirnames, filenames in os.walk(resolved_root, followlinks=False):
                if time.monotonic() > deadline or inspected >= _MAX_ENTRIES:
                    break
                cur_path = Path(current)
                if len(cur_path.parts) - base_depth >= _MAX_DEPTH:
                    dirnames[:] = []
                else:
                    dirnames[:] = [
                        d for d in dirnames if d.lower() not in SKIP_SEARCH_DIRS
                    ]
                for fname in filenames:
                    inspected += 1
                    if inspected > _MAX_ENTRIES or time.monotonic() > deadline:
                        break
                    fpath = cur_path / fname
                    if fpath.suffix.lower() not in SAFE_FILE_EXTENSIONS:
                        continue
                    f_lower = fname.casefold()
                    if f_lower == q_lower or fpath.stem.casefold() == q_lower:
                        ok, resolved = is_safe_file_path(fpath, self._allowed_roots)
                        if ok:
                            exact.append(Path(resolved))
                    elif q_tokens and all(tok in f_lower for tok in q_tokens):
                        ok, resolved = is_safe_file_path(fpath, self._allowed_roots)
                        if ok:
                            fuzzy.append(Path(resolved))
                    if len(exact) >= 5:
                        return list(dict.fromkeys(exact))[:5]
        return list(dict.fromkeys(exact or fuzzy))[:5]

    def _close_matches(self, query: str) -> list[str]:
        names: list[str] = []
        for root in self._allowed_roots:
            try:
                resolved_root = root.resolve(strict=True)
            except OSError:
                continue
            if not resolved_root.is_dir():
                continue
            try:
                for entry in resolved_root.iterdir():
                    if entry.is_file() and entry.suffix.lower() in SAFE_FILE_EXTENSIONS:
                        names.append(entry.name)
            except OSError:
                continue
        return difflib.get_close_matches(query, list(dict.fromkeys(names)), n=3, cutoff=0.45)


__all__ = ["OpenFileTool"]

