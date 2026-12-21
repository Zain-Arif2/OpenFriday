"""Small JSON-backed personal task tracker."""

from __future__ import annotations

import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from openjarvis.core.paths import get_config_dir
from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


@ToolRegistry.register("task_tracker")
class TaskTrackerTool(BaseTool):
    """Add, list, complete, and remove tasks in the user's config directory."""

    tool_id = "task_tracker"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="task_tracker",
            description="Manage personal tasks with optional YYYY-MM-DD due dates.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["add", "list", "done", "remove"],
                    },
                    "title": {"type": "string"},
                    "due": {
                        "type": "string",
                        "description": "Optional due date in YYYY-MM-DD format.",
                    },
                    "id": {"type": "string"},
                },
                "required": ["action"],
            },
            category="productivity",
        )

    @property
    def _path(self) -> Path:
        return get_config_dir() / "tasks.json"

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action", "")).strip().lower()
        if action not in {"add", "list", "done", "remove"}:
            return self._failure("action must be add, list, done, or remove.")

        due = params.get("due")
        due_text = ""
        if due not in (None, ""):
            try:
                due_text = date.fromisoformat(str(due)).isoformat()
            except (TypeError, ValueError):
                return self._failure("due must be a valid date in YYYY-MM-DD format.")
            if str(due) != due_text:
                return self._failure("due must be a valid date in YYYY-MM-DD format.")

        try:
            tasks = self._load()
        except (OSError, ValueError, TypeError) as exc:
            return self._failure(f"Could not read task data safely: {exc}")

        if action == "list":
            open_tasks = [task for task in tasks if task.get("status") == "open"]
            open_tasks.sort(
                key=lambda task: (task.get("due") or "9999-12-31", task["id"])
            )
            if not open_tasks:
                return ToolResult(self.tool_id, "No open tasks.", success=True)
            today = date.today().isoformat()
            lines = []
            for task in open_tasks:
                due_label = f" (due {task['due']})" if task.get("due") else ""
                overdue = (
                    " [OVERDUE]" if task.get("due") and task["due"] < today else ""
                )
                lines.append(f"{task['id']}: {task['title']}{due_label}{overdue}")
            return ToolResult(self.tool_id, "\n".join(lines), success=True)

        if action == "add":
            title = str(params.get("title", "")).strip()
            if not title:
                return self._failure("title is required when adding a task.")
            task_id = uuid.uuid4().hex[:8]
            tasks.append(
                {"id": task_id, "title": title, "due": due_text, "status": "open"}
            )
            save_error = self._save(tasks)
            if save_error:
                return self._failure(save_error)
            return ToolResult(
                self.tool_id, f"Added task {task_id}: {title}", success=True
            )

        task_id = str(params.get("id", "")).strip()
        if not task_id:
            return self._failure(f"id is required to {action} a task.")
        task = next((item for item in tasks if item.get("id") == task_id), None)
        if task is None:
            return self._failure(f"No task found with id '{task_id}'.")
        if action == "done":
            task["status"] = "done"
            message = f"Completed task {task_id}: {task.get('title', '')}"
        else:
            tasks.remove(task)
            message = f"Removed task {task_id}: {task.get('title', '')}"
        save_error = self._save(tasks)
        if save_error:
            return self._failure(save_error)
        return ToolResult(self.tool_id, message, success=True)

    def _load(self) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        with self._path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, list) or any(
            not isinstance(item, dict) for item in data
        ):
            raise ValueError("task file must contain a JSON list of task objects")
        for item in data:
            if not all(key in item for key in ("id", "title", "status")):
                raise ValueError("each task must have id, title, and status fields")
            if not isinstance(item["id"], str) or not isinstance(item["title"], str):
                raise ValueError("task id and title must be strings")
            if item["status"] not in {"open", "done"}:
                raise ValueError("task status must be open or done")
            if item.get("due"):
                parsed_due = date.fromisoformat(str(item["due"]))
                if parsed_due.isoformat() != item["due"]:
                    raise ValueError("task due dates must use YYYY-MM-DD format")
        return data

    def _save(self, tasks: list[dict[str, Any]]) -> str:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(tasks, indent=2) + "\n", encoding="utf-8")
            temporary.replace(self._path)
        except OSError as exc:
            return f"Could not save task data: {exc}"
        return ""

    def _failure(self, content: str) -> ToolResult:
        return ToolResult(self.tool_id, content, success=False)


__all__ = ["TaskTrackerTool"]
