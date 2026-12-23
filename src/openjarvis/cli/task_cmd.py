"""Direct, LLM-free CLI commands for managing personal tasks."""

from __future__ import annotations

import click
from rich.console import Console

from openjarvis.tools.task_tracker import TaskTrackerTool


def _run_action(console: Console, **params: str) -> None:
    result = TaskTrackerTool().execute(**params)
    if result.success:
        console.print(result.content, markup=False)
        return
    console.print(f"[red]{result.content}[/red]")
    raise SystemExit(1)


@click.group("task")
def task() -> None:
    """Manage personal tasks without calling an LLM."""


@task.command("add")
@click.argument("title")
@click.option(
    "--due",
    default="",
    help="Optional due date in YYYY-MM-DD format.",
)
def task_add(title: str, due: str) -> None:
    """Add a new task."""
    params = {"action": "add", "title": title}
    if due:
        params["due"] = due
    _run_action(Console(), **params)


@task.command("list")
def task_list() -> None:
    """List open tasks."""
    _run_action(Console(), action="list")


@task.command("done")
@click.argument("task_id")
def task_done(task_id: str) -> None:
    """Mark a task as done."""
    _run_action(Console(), action="done", id=task_id)


@task.command("remove")
@click.argument("task_id")
def task_remove(task_id: str) -> None:
    """Remove a task by id."""
    _run_action(Console(), action="remove", id=task_id)


__all__ = ["task"]

