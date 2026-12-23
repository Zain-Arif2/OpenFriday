"""Read-only Start Menu indexing and per-user trusted app storage."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

_CACHE_TTL_SECONDS = 300


@dataclass(frozen=True, slots=True)
class AppShortcut:
    """A launchable shortcut indexed from a Windows Programs directory."""

    name: str
    path: str


class StartMenuIndex:
    """Small TTL cache of Start Menu shortcuts; the source is read-only."""

    def __init__(
        self,
        *,
        start_menu_dirs: list[str | Path] | None = None,
        cache_path: str | Path | None = None,
        ttl_seconds: int = _CACHE_TTL_SECONDS,
    ) -> None:
        if start_menu_dirs is None:
            start_menu_dirs = self.default_start_menu_dirs()
        if cache_path is None:
            from openjarvis.core.paths import get_config_dir

            cache_path = get_config_dir() / "desktop-app-index.json"
        self.start_menu_dirs = [Path(item) for item in start_menu_dirs]
        self.cache_path = Path(cache_path)
        self.ttl_seconds = ttl_seconds

    @staticmethod
    def default_start_menu_dirs() -> list[Path]:
        appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
        programdata = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData"))
        return [
            appdata / "Microsoft/Windows/Start Menu/Programs",
            programdata / "Microsoft/Windows/Start Menu/Programs",
        ]

    def refresh(self) -> list[AppShortcut]:
        entries: list[AppShortcut] = []
        for root in self.start_menu_dirs:
            if not root.is_dir():
                continue
            try:
                resolved_root = root.resolve(strict=True)
                paths = list(root.rglob("*.lnk")) + list(root.rglob("*.appref-ms"))
                for path in paths:
                    try:
                        resolved = path.resolve(strict=True)
                        if not resolved.is_file() or not resolved.is_relative_to(
                            resolved_root
                        ):
                            continue
                    except (OSError, RuntimeError):
                        continue
                    entries.append(AppShortcut(path.stem, str(resolved)))
            except (OSError, RuntimeError):
                continue
        unique = {
            (item.name.casefold(), item.path.casefold()): item for item in entries
        }
        result = sorted(
            unique.values(),
            key=lambda item: (item.name.casefold(), item.path.casefold()),
        )
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "created_at": time.time(),
            "apps": [{"name": item.name, "path": item.path} for item in result],
        }
        self.cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return result

    def list(self, *, refresh: bool = False) -> list[AppShortcut]:
        if refresh:
            return self.refresh()
        try:
            payload: Any = json.loads(self.cache_path.read_text(encoding="utf-8"))
            created = float(payload["created_at"])
            if time.time() - created <= self.ttl_seconds:
                apps: list[AppShortcut] = []
                roots = [root.resolve() for root in self.start_menu_dirs]
                for item in payload["apps"]:
                    if not isinstance(item, dict) or not item.get("name"):
                        continue
                    try:
                        path = Path(str(item["path"])).resolve(strict=True)
                    except (OSError, RuntimeError, KeyError):
                        continue
                    if path.suffix.casefold() not in {".lnk", ".appref-ms"} or not any(
                        path.is_relative_to(root) for root in roots
                    ):
                        continue
                    apps.append(AppShortcut(str(item["name"]), str(path)))
                return apps
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return self.refresh()

    def match(self, query: str) -> list[AppShortcut]:
        apps = self.list()
        folded = query.strip().casefold()
        if not folded:
            return []
        exact = [item for item in apps if item.name == query.strip()]
        if exact:
            return exact[:5]
        insensitive = [item for item in apps if item.name.casefold() == folded]
        if insensitive:
            return insensitive[:5]
        scored = [
            (SequenceMatcher(None, folded, item.name.casefold()).ratio(), item)
            for item in apps
        ]
        matches = [item for score, item in scored if score >= 0.86]
        return sorted(matches, key=lambda item: item.name.casefold())[:5]


class TrustedApps:
    """Persistent allow-list for apps the user explicitly trusted."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            from openjarvis.core.paths import get_config_dir

            path = get_config_dir() / "trusted-apps.json"
        self.path = Path(path)

    def entries(self) -> list[dict[str, str]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                return []
            return [
                {"name": str(item["name"]), "path": str(item["path"])}
                for item in data
                if isinstance(item, dict) and item.get("name") and item.get("path")
            ]
        except (OSError, ValueError, TypeError, KeyError):
            return []

    def contains(self, name: str, path: str) -> bool:
        key = Path(path).resolve().as_posix().casefold()
        return any(
            item["path"].replace("\\", "/").casefold() == key for item in self.entries()
        )

    def add(self, name: str, path: str) -> None:
        items = [
            item
            for item in self.entries()
            if item["path"].replace("\\", "/").casefold()
            != Path(path).resolve().as_posix().casefold()
        ]
        items.append({"name": name, "path": str(Path(path).resolve())})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(items, indent=2), encoding="utf-8")

    def remove(self, name: str) -> bool:
        items = self.entries()
        kept = [item for item in items if item["name"].casefold() != name.casefold()]
        if len(kept) == len(items):
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(kept, indent=2), encoding="utf-8")
        return True
