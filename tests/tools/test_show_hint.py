from __future__ import annotations

from unittest.mock import Mock

from openjarvis.tools.hint_overlay import (
    ScreenBounds,
    emergency_hide_requested,
    screen_to_overlay,
    virtual_bounds,
)
from openjarvis.tools.show_hint import ShowHintTool


def test_show_hint_requires_desktop_level_two() -> None:
    result = ShowHintTool(desktop_level=1).execute(x=10, y=20, label="Click here")

    assert not result.success
    assert "FRIDAY_DESKTOP_LEVEL 2" in result.content


def test_show_hint_validates_coordinates_and_label() -> None:
    tool = ShowHintTool(desktop_level=2)

    assert not tool.execute(x=True, y=20, label="Here").success
    assert not tool.execute(x=10, y=20, label=" ").success
    assert not tool.execute(x=10, y=20, label="x" * 101).success


def test_show_hint_launches_a_display_only_worker_on_windows(monkeypatch) -> None:
    monkeypatch.setattr("openjarvis.tools.show_hint.sys.platform", "win32")
    popen = Mock()
    monkeypatch.setattr("openjarvis.tools.show_hint.subprocess.Popen", popen)

    result = ShowHintTool(desktop_level=2).execute(x=-40, y=120, label="Choose Save")

    assert result.success
    command = popen.call_args.args[0]
    assert command[1:4] == ["-m", "openjarvis.tools.hint_overlay", "--x"]
    assert "Choose Save" in command
    assert "shell" not in popen.call_args.kwargs


def test_virtual_bounds_and_negative_monitor_coordinates() -> None:
    bounds = virtual_bounds([(-1920, 0, 1920, 1080), (0, -200, 2560, 1440)])

    assert bounds == ScreenBounds(-1920, -200, 4480, 1440)
    assert screen_to_overlay(-1820, 50, bounds) == (100, 250)


def test_hint_can_be_hidden_by_escape_or_shared_stop_hotkey() -> None:
    assert emergency_hide_requested(lambda key: key == 0x1B)
    assert emergency_hide_requested(lambda key: key in {0x11, 0x12, 0x20})
    assert not emergency_hide_requested(lambda _key: False)
