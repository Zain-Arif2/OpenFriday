from __future__ import annotations

from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.tools.desktop_apps import AppShortcut, StartMenuIndex, TrustedApps


def test_apps_list_and_refresh_commands(monkeypatch) -> None:
    monkeypatch.setattr(
        StartMenuIndex,
        "list",
        lambda self: [AppShortcut("Editor", "C:/Programs/Editor.lnk")],
    )
    monkeypatch.setattr(
        StartMenuIndex,
        "refresh",
        lambda self: [AppShortcut("Editor", "C:/Programs/Editor.lnk")],
    )
    runner = CliRunner()

    listed = runner.invoke(cli, ["apps", "list"])
    refreshed = runner.invoke(cli, ["apps", "refresh"])

    assert listed.exit_code == 0
    assert "Editor" in listed.output
    assert refreshed.exit_code == 0
    assert "Indexed 1" in refreshed.output


def test_apps_trust_list_and_remove(tmp_path, monkeypatch) -> None:
    store = TrustedApps(tmp_path / "trusted-apps.json")
    app = tmp_path / "Editor.lnk"
    app.touch()
    store.add("Editor", str(app))
    monkeypatch.setattr("openjarvis.tools.desktop_apps.TrustedApps", lambda: store)
    runner = CliRunner()

    listed = runner.invoke(cli, ["apps", "trust", "list"])
    removed = runner.invoke(cli, ["apps", "trust", "remove", "Editor"])

    assert listed.exit_code == 0
    assert "Editor" in listed.output
    assert removed.exit_code == 0
    assert store.entries() == []
