"""Windows click-through visual hints. This module never clicks or types."""

from __future__ import annotations

import argparse
import ctypes
import sys
from dataclasses import dataclass

TRANSPARENT_COLOR = "#010203"
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
GWL_EXSTYLE = -20
VK_ESCAPE = 0x1B
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SPACE = 0x20


@dataclass(frozen=True)
class ScreenBounds:
    left: int
    top: int
    width: int
    height: int


def virtual_bounds(monitors: list[tuple[int, int, int, int]]) -> ScreenBounds:
    """Combine physical monitor rectangles (x, y, width, height)."""
    if not monitors:
        raise ValueError("At least one monitor is required")
    left = min(x for x, _, _, _ in monitors)
    top = min(y for _, y, _, _ in monitors)
    right = max(x + width for x, _, width, _ in monitors)
    bottom = max(y + height for _, y, _, height in monitors)
    return ScreenBounds(left, top, right - left, bottom - top)


def screen_to_overlay(x: int, y: int, bounds: ScreenBounds) -> tuple[int, int]:
    """Convert physical desktop coordinates into virtual overlay coordinates."""
    return x - bounds.left, y - bounds.top


def emergency_hide_requested(is_down) -> bool:
    """Return true for Esc or the global Ctrl+Alt+Space stop chord."""
    return bool(is_down(VK_ESCAPE)) or all(
        is_down(key) for key in (VK_CONTROL, VK_MENU, VK_SPACE)
    )


def run_hint(x: int, y: int, label: str, duration: float = 4.0) -> None:
    """Display a short non-interactive ring and arrow over all Windows monitors."""
    if sys.platform != "win32":
        raise RuntimeError("The hint overlay is currently supported on Windows.")

    user32 = ctypes.windll.user32
    # Request physical pixel coordinates before Tk creates any windows.
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()
    bounds = ScreenBounds(
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )
    px, py = screen_to_overlay(x, y, bounds)
    if not (0 <= px < bounds.width and 0 <= py < bounds.height):
        raise ValueError("Hint coordinates are outside the virtual desktop.")

    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", TRANSPARENT_COLOR)
    root.geometry(f"{bounds.width}x{bounds.height}{bounds.left:+d}{bounds.top:+d}")
    canvas = tk.Canvas(root, bg=TRANSPARENT_COLOR, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)

    radius = 36
    canvas.create_oval(
        px - radius, py - radius, px + radius, py + radius, outline="#F59E0B", width=5
    )
    label_x = min(max(16, px + 55), bounds.width - 220)
    label_y = min(max(30, py - 48), bounds.height - 24)
    canvas.create_line(
        label_x, label_y + 9, px + 26, py - 20, fill="#F59E0B", width=4, arrow="last"
    )
    canvas.create_rectangle(
        label_x - 10,
        label_y - 17,
        label_x + 210,
        label_y + 19,
        fill="#151515",
        outline="#F59E0B",
        width=2,
    )
    canvas.create_text(
        label_x,
        label_y,
        text=label[:100],
        anchor="w",
        fill="#FFFFFF",
        font=("Segoe UI", 14, "bold"),
    )

    root.update_idletasks()
    hwnd = root.winfo_id()
    get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_style.argtypes = [ctypes.c_void_p, ctypes.c_int]
    get_style.restype = ctypes.c_ssize_t
    set_style.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    set_style.restype = ctypes.c_ssize_t
    style = get_style(hwnd, GWL_EXSTYLE)
    set_style(
        hwnd,
        GWL_EXSTYLE,
        style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
    )
    user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010)
    root.deiconify()
    root.update()

    def emergency_hide() -> None:
        def is_down(key: int) -> bool:
            return bool(user32.GetAsyncKeyState(key) & 0x8000)

        if emergency_hide_requested(is_down):
            root.destroy()
            return
        root.after(25, emergency_hide)

    root.after(25, emergency_hide)
    root.after(int(max(0.5, min(duration, 10.0)) * 1000), root.destroy)
    root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--x", type=int, required=True)
    parser.add_argument("--y", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--duration", type=float, default=4.0)
    args = parser.parse_args()
    run_hint(args.x, args.y, args.label, args.duration)


if __name__ == "__main__":
    main()
