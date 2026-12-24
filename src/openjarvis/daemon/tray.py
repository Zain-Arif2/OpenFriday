"""Optional system tray icon, global hotkeys, and minimal overlay for the daemon.

All dependencies (``pystray``, ``pynput``, ``tkinter``) are optional and
degrade gracefully with a clear message when unavailable.
"""

from __future__ import annotations

import webbrowser
from typing import Callable

from openjarvis.daemon.pipeline import DaemonState, write_daemon_log

STATE_COLORS: dict[DaemonState, str] = {
    "listening": "#4ADE80",
    "paused": "#71717A",
    "thinking": "#F59E0B",
    "speaking": "#38BDF8",
    "error": "#F87171",
}


def build_tray_icon(
    *,
    state: DaemonState = "listening",
    camera_on: bool = False,
    mic_on: bool = True,
    on_toggle_pause: Callable[[], None] | None = None,
    on_mute_15m: Callable[[], None] | None = None,
    on_toggle_gestures: Callable[[], None] | None = None,
    on_toggle_preview: Callable[[], None] | None = None,
    on_practice_mode: Callable[[], None] | None = None,
    on_pause_all: Callable[[], None] | None = None,
    on_quit: Callable[[], None] | None = None,
    friday_url: str = "http://127.0.0.1:8000/friday",
):
    """Create a ``pystray.Icon`` if ``pystray`` and ``PIL`` are installed."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return None

    def _make_image(current_state: DaemonState, cam: bool, mic: bool):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        color = STATE_COLORS.get(current_state, "#F59E0B")
        draw.ellipse((6, 6, 58, 58), fill=color)
        # Always-visible indicator dots for active camera (amber) and mic (green).
        if cam:
            draw.ellipse((42, 4, 60, 22), fill="#F59E0B", outline="#000000", width=2)
        if mic:
            draw.ellipse((4, 42, 22, 60), fill="#4ADE80", outline="#000000", width=2)
        return img

    status_label = f"OpenFriday (mic={'on' if mic_on else 'off'}, cam={'on' if camera_on else 'off'})"
    menu = pystray.Menu(
        pystray.MenuItem("Voice on/off", lambda _icon, _item: on_toggle_pause and on_toggle_pause()),
        pystray.MenuItem("Gestures on/off", lambda _icon, _item: on_toggle_gestures and on_toggle_gestures()),
        pystray.MenuItem("Mute 15 min", lambda _icon, _item: on_mute_15m and on_mute_15m()),
        pystray.MenuItem("Pause all (release mic & camera)", lambda _icon, _item: on_pause_all and on_pause_all()),
        pystray.MenuItem("Show preview", lambda _icon, _item: on_toggle_preview and on_toggle_preview()),
        pystray.MenuItem("Practice mode (no actions)", lambda _icon, _item: on_practice_mode and on_practice_mode()),
        pystray.MenuItem("Open Friday", lambda _icon, _item: webbrowser.open(friday_url)),
        pystray.MenuItem("Quit", lambda icon, _item: (on_quit and on_quit(), icon.stop())),
    )
    return pystray.Icon("OpenFriday", _make_image(state, camera_on, mic_on), status_label, menu)


def register_global_hotkeys(
    *,
    on_toggle_mute: Callable[[], None],
    on_kill_switch: Callable[[], None],
):
    """Register ``Ctrl+Alt+M`` (mute) and ``Ctrl+Alt+Q`` (kill switch) via pynput."""
    try:
        from pynput import keyboard
    except ImportError:
        write_daemon_log("Optional 'pynput' not installed; global hotkeys disabled.")
        return None

    hotkeys = keyboard.GlobalHotKeys(
        {
            "<ctrl>+<alt>+m": on_toggle_mute,
            "<ctrl>+<alt>+q": on_kill_switch,
        }
    )
    hotkeys.start()
    return hotkeys


__all__ = ["STATE_COLORS", "build_tray_icon", "register_global_hotkeys"]

