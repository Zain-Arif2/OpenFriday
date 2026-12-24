# OpenFriday Hands-Free Voice Daemon

Run Friday locally in the background so you can say **"Friday"** or **"Jarvis"** (English, Roman Urdu, or Hindi/Devanagari) without opening a browser tab or pressing Space.

## Privacy Statement

- Microphone audio stays strictly in an **in-memory ring buffer** until a wake word is detected.
- **No audio** from the always-on stream is written to disk or uploaded anywhere.
- **Non-wake transcripts** are never logged or persisted.
- Daemon logs (`daemon.log`) are sanitized to strip bearer tokens, API keys, and passwords.
- Commands are dispatched only to the local loopback server (`http://127.0.0.1:8000/v1/friday/command`).

## Optional Dependencies

The daemon degrades gracefully when optional packages are missing:

```powershell
# Recommended install using optional extras (keeps base install lightweight)
uv sync --extra dev --extra server --extra speech --extra inference-cloud --extra daemon --extra gestures
```

## Commands

```powershell
uv run friday daemon wake-words list
uv run friday daemon wake-words set friday,फ्राइडे
uv run friday daemon wake-words add jarvis
uv run friday daemon wake-words remove jarvis
uv run friday daemon doctor
uv run friday daemon download-models
uv run friday daemon test-mic
uv run friday daemon start
uv run friday daemon start --detach
uv run friday daemon status
uv run friday daemon logs -n 30
uv run friday daemon stop
uv run friday daemon install-startup
uv run friday daemon uninstall-startup
```

`friday daemon start` refuses to claim it is listening for the wake word if no offline wake-word backend/model is available — run `friday daemon doctor` to see what is missing. Use `--detach` to run in the background (verifies the child reached `"loop started"` in `daemon.log` and keeps the terminal free). One process runs both voice and (when enabled) lazy-loaded gestures with one tray icon, one PID file, and one log. Use `POST /v1/daemon/control` (or the **Background Friday** card in `/friday` Settings) to toggle voice/gestures live or **Pause all** (releases mic and camera immediately).

`install-startup` writes a per-user launcher to `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\OpenFridayDaemon.cmd` (no admin rights required).

## Controls & Hotkeys

- **`Ctrl+Alt+M`**: Mute / unmute microphone for 15 minutes (requires `pynput`).
- **`Ctrl+Alt+Q`**: Kill switch — stops active actions, clears follow-up window, pauses daemon.
- **Spoken sleep**: `"stop listening"` / `"go to sleep"` pauses the daemon.
- **Spoken interrupt**: `"Friday stop"` interrupts speech immediately.
- **Follow-up window**: After Friday replies, the next command within 20s needs no wake word.

## Safety & Approvals

- **LOW risk**: Executed immediately.
- **MEDIUM risk**: Spoken confirmation (`"yes"` / `"haan"` / `"हाँ"` or `"no"` / `"nahi"` / `"नहीं"`). Default deny.
- **HIGH risk**: Requires BOTH spoken confirmation AND explicit on-screen confirmation. Audio from speakers/videos can never authorize HIGH-risk actions.
- **BLOCKED**: Refused unconditionally (arbitrary shell, delete/move/rename/overwrite, executables, system folders).

## Configuration (`[daemon]`)

Editable with `friday config set daemon.<key> <value>`:

- `wake_words` (default: `friday`, `फ्राइडे`, `फ्रायडे`) — Vosk restricted grammar `["friday", "[unk]"]` is the default backend; openWakeWord is **not started** unless a word like `jarvis` is explicitly added via `friday daemon wake-words add jarvis`.
- `wake_strictness`: `normal` | `loose` | `strict` (default: `normal`)
- `stt_model`: `tiny` | `base` | `small` (default: `base`)
- `stt_language`: `auto` | `en-IN` | `hi-IN` | `ur-PK` | `en-US`
- `tts_backend`: `auto` (free chain: `edge_tts` -> Windows SAPI)
- `sensitivity`: `0.0` to `1.0`
- `follow_up_seconds`: default `20`
- `quiet_hours`: e.g. `"23:00-07:00"` (empty disables)
- `start_paused`: `false`
- `overlay`: `true`
- `input_device`: empty for default microphone, or numeric device index

## Phrases to Try

- `"Friday"` → chime + `"Yes, sir?"`, listens for follow-up.
- `"Friday open the working folder"`
- `"Friday search Mr Beast on YouTube"`
- `"Friday weather in Faisalabad"`
- `"Friday add a task review the README"`
- `"Friday, tell me the weather of Lahore today"`
- `"Friday, search latest AI news"`
- `"Friday, which windows are open?"`
- `"Friday, what's on my screen?"` (active window needs per-use consent; full screen requires on-screen card; screenshots stay in memory only and are never saved)
- `"जारविस यूट्यूब खोलो फिर मिस्टर बीस सर्च करो, वेदर बताओ"`
- False positives ignored: `"it's Friday"`, `"Friday night"`, `"see you on Friday"`, `"happy Friday"`, `"कल फ्राइडे को मिलते हैं"`.

## Troubleshooting

- **Mic probe fails / silent**: Check Windows Settings → Privacy & security → Microphone, verify the default input device isn't muted, and run `uv run friday daemon test-mic`.
- **Wrong microphone**: Pass its numeric index via `uv run friday config set daemon.input_device 1`.
- **Too many false triggers**: Set `uv run friday config set daemon.wake_strictness strict`.
- **High CPU/RAM**: Use `stt_model = "tiny"`, or check `uv run friday daemon logs` for resource-guard warnings.

