# OpenFriday Hand Gesture Control

Optional, privacy-first, offline hand-gesture control for the `/friday` HUD.

## Privacy Statement

- Camera is **OFF by default**.
- Turning it on requires an explicit toggle and browser camera permission.
- An always-visible **Camera On (Local)** indicator and hideable mirrored preview are shown.
- Video frames stay strictly in browser memory; they are **never** uploaded, stored, logged, or screenshotted.
- All camera tracks stop immediately when toggled off or when the page closes.
- Zero runtime CDN calls.

## Gesture Chart

| Gesture | Hold | Action |
| --- | --- | --- |
| Open palm | 1.0s | Activate gesture control (20s window) / listen |
| Index pointing | — | Move smoothed mirrored virtual cursor |
| Pinch (thumb + index) | — | Click element under cursor |
| Horizontal / vertical swipe | — | Previous/next panel or scroll |
| Fist | 0.4s | Stop speaking / cancel (same as `Esc`) |
| Peace sign | 0.5s | Toggle Details drawer |
| Thumbs up / down | 0.5s | Allow / Deny **LOW/MEDIUM** approval cards only (`HIGH` ignores gestures) |

Press **`G`** on `/friday` to open the **Gesture Practice** overlay (recognizes gestures without triggering actions).

## Lighting & Distance Tips

- Sit **40–70 cm** from the webcam.
- Use even front lighting; avoid strong backlight behind your hand.
- Keep your hand roughly centered in the frame.

## Offline MediaPipe Setup & Licence Notice

To enable live landmark tracking offline (no CDN at runtime):

1. Install `@mediapipe/tasks-vision` (Apache-2.0) in `frontend/`:
   ```powershell
   cd frontend
   npm install @mediapipe/tasks-vision
   ```
2. Copy the MediaPipe WASM runtime and the **lite** `hand_landmarker.task` model into `frontend/public/mediapipe/`.
3. Retain MediaPipe's Apache-2.0 `LICENSE` / `NOTICE` alongside the bundled files.

## Phase 2 OS-Level Pointer Guard

The optional OS-level pointer guard (`src/openjarvis/tools/gesture_pointer.py`) is **disabled by default**, requires `desktop.level >= 2` plus per-session consent, is rate-limited (`>= 0.5s`), supports the kill switch (`Esc` held 1s / `Ctrl+Alt+Q`), and refuses sensitive or terminal windows (password managers, banking/payment, OTP/login, PowerShell, `cmd.exe`).

## Troubleshooting

- **Permission denied / no camera**: Allow camera access for `127.0.0.1:8000` in browser site settings.
- **Wrong camera**: Select the default webcam in OS/browser media settings.
- **Low FPS**: Tracking auto-reduces from 15 fps to 10 fps if frame processing exceeds budget; click **Off** to disable at any time.

## Daemon Mode vs In-Page Mode

- **In-page mode (`/friday`)**: controls the `/friday` UI overlay (cursor, swipe panels, Details drawer, LOW/MEDIUM approval cards).
- **Daemon mode (`friday daemon gestures`)**: runs in the same background service as voice even when `/friday` is minimized or closed, controlling active Windows windows (minimize/maximize/switch/scroll). Only **one** owner (`daemon` or `page`) can hold the camera at a time; toggle live with `friday daemon gestures on|off` or the **Background Friday** card in Settings.

```powershell
uv pip install opencv-python mediapipe
uv run friday daemon gestures status
uv run friday daemon gestures on
uv run friday daemon gestures test
uv run friday daemon gestures calibrate
uv run friday daemon gestures off
```

Window **close** is never executed by gesture (use voice/tray confirmation card instead). Fist (`0.4s` hold) or `Ctrl+Alt+Q` triggers the kill switch.

