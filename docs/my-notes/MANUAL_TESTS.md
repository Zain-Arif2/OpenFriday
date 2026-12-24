# OpenFriday manual checks

## Assistant orb (web GUI)

1. Start the API and web GUI, open Chat, and confirm the large amber orb and greeting are visible. A fresh chat should show `Ready` in the small orb.
2. Enable Speech-to-Text in Settings. Focus the page outside the message field, hold Space, speak, and release. The orb should show Listening, then Thinking, and the transcript should be sent. Repeat by holding the microphone button.
3. With Text-to-Speech enabled, read a reply aloud or enable automatic speech. Confirm the orb shows Speaking and ripples; when audio analysis is unavailable, it should still animate procedurally.
4. Trigger a failed chat request and confirm a brief red/amber error state. Disconnect or disable the TTS backend and confirm the offline orb is dim.
5. Turn on the operating system’s reduced-motion setting and reload. Confirm the orb is static. Change greeting and push-to-talk settings, reload, and confirm they persist.
6. The browser hotkey works only while the OpenFriday page is focused and not while typing in an input; it cannot listen globally.

Real microphone, speaker, and reduced-motion browser checks are **not run** by automated tests.

Run from the repository root. Voice and local-model checks require the matching local services and hardware. GitHub checks need internet access and a username.

1. With Ollama running: `uv run friday ask "hello"` answers.
2. Add two tasks (one overdue) through the agent, then `uv run friday ask --agent orchestrator --tools task_tracker "list my tasks"` shows them.
3. With `GITHUB_USER` set: `uv run friday ask --agent orchestrator --tools github_repos "which of my repos are stale?"`.
4. `uv run friday ask --agent dev_standup --tools task_tracker,github_repos "standup"` returns a briefing under 120 words.
5. `uv run friday listen`: say “Friday, what time is it” and hear a spoken reply; say something without the wake word and confirm it is ignored; say “Friday” alone and confirm “Yes?”; say “goodbye” to exit.
6. `uv run friday gui`: confirm the browser title is OpenFriday, the amber accent is visible, and a chat message gets an answer. A Playwright check verified the page title, `#F59E0B` accent and a rendered reply; repeat this in your browser if desired.
7. Turn off the internet and repeat step 1 to confirm local-first behaviour; this offline hardware check was not run.

The real microphone and speaker check for `friday listen` was not run; complete step 5 with a working microphone, STT backend and TTS backend.

## Global talk and hint overlay (Windows)

1. Start `uv run friday talk`. Hold Ctrl+Alt+Space, speak a short phrase, then release. Confirm the terminal shows Listening, Transcribing, Thinking, and Speaking (if TTS is configured), and that no capture begins before the chord is held.
2. Run `uv run friday talk` and press Esc before speaking. Confirm the command exits. Repeat while holding the chord and confirm release or Esc stops capture cleanly.
3. Set `FRIDAY_DESKTOP_LEVEL=2` in the same terminal/server environment and ask the orchestrator to use `show_hint` at a visible physical screen coordinate. Confirm a ring, arrow, and label appear, clicks pass through to the app underneath, and the hint vanishes after four seconds.
4. Repeat with a monitor to the left or above the primary display and coordinates on that monitor. Confirm positioning. Press Esc and Ctrl+Alt+Space while a hint is visible; either must hide it.
5. Set `FRIDAY_DESKTOP_LEVEL=1` and repeat the tool call. It must refuse to display anything.

Real global keyboard, microphone, multi-monitor, DPI, and overlay checks are **not run** by mocks.

## Desktop control (Phase 3)

On Windows, with the Friday preset enabled, run `uv run friday apps refresh` and `uv run friday apps list`. Try `open chrome`, `open gmail`, and `open C:\Users\pc\working\OpenFriday`. A first launch of an indexed app must show its executable and shortcut paths; answer `no`, then repeat and answer `yes`, then repeat and answer `yes, always`. Confirm the third launch no longer prompts. Run `uv run friday apps trust list`, then `uv run friday apps trust remove <name>` and confirm the app asks again next time. Ambiguous fuzzy matches must show no more than three choices and ask which one you meant. Shortcuts targeting PowerShell or a script must be refused even when their shortcut names look harmless.

Search a filename and folder name from Desktop, Documents, Downloads, Pictures, Videos, Music, or `working`; only configured locations and optional `[desktop].recent_items` entries should be searched. Explicit paths elsewhere in your profile must ask before opening. Confirm `open file:///C:/Windows/System32`, `open C:\Windows\System32\cmd.exe`, `open cmd`, `open cmd and run del ...`, and opening a `.bat` file are refused. Confirm paths under Windows, Program Files, ProgramData, another profile, UNC paths, `..` traversal and symlink escapes are refused. Set a `[desktop]` `recent_items` list in your user config and confirm an item in it can be found.

Set `FRIDAY_DESKTOP_LEVEL` to `0` and confirm opening and folder creation are disabled; restore level 1 afterward. With `FRIDAY_ALLOW_ACTIONS` disabled (the default), request `create a folder called Demo Notes` and confirm no folder is created. Enable it, repeat, and confirm the prompt shows the full resolved path; answer `no`, then repeat and answer `yes`. Request the same folder again and confirm it is left untouched and opened. Try invalid names such as `CON`, `../escape`, and a trailing dot; none may create anything. Test `open_after=false` through the tool and confirm creation without opening. Repeat folder creation, app approval, file search, `open cmd`, and `.bat` refusal by voice with `uv run friday listen --agent orchestrator`. A real microphone/STT/TTS check is **not run**.

## Voice setup

Install speech dependencies with `uv sync --extra speech`. Configure an available STT backend and microphone for `listen`; spoken replies also require a working TTS backend. If there is no STT backend or mic, the CLI should show a clear error and exit cleanly.

### OpenRouter voice

1. Set `OPENROUTER_API_KEY` in the same terminal used to start the server. Optionally set `OPENROUTER_TTS_MODEL` and `OPENROUTER_STT_MODEL` to IDs from the OpenRouter speech model catalogs.
2. Configure `speech.tts_backend = "openrouter_tts"` and `speech.backend = "openrouter"`, restart the server, then run `uv run friday voice test`.
3. Run `uv run friday voice test --mic`, then try the GUI microphone and spoken reply. Confirm no audio or transcript file is created.
4. With an invalid key, confirm a safe 401 message. With an account without credits, confirm a 402 message.

Real OpenRouter key, microphone, speaker and no-credit account checks are **not run** by mocks.

# Friday mode

1. Open `http://127.0.0.1:8000/friday` directly, then exit with Esc and with the top-right exit button.
2. From normal chat, open the model/chat header and use **Friday mode**; verify the active model name and the same conversation history are shown.
3. Enable Speech-to-Text in Settings and grant browser microphone permission. Hold Space, speak a short phrase, and release; verify the transcript appears and is sent, followed by a streamed reply.
4. Hold the orb to talk and release; verify it records only while held. Mute the microphone, then try the shortcut and confirm it does not start recording.
5. Enable voice replies and verify the orb/waveform follow actual playback. Turn the speaker off during idle and confirm no reply is spoken.
6. Enable **Open in Friday mode by default**, reload the root URL, and confirm it opens `/friday`; turn the setting off and confirm the normal chat opens.
7. Enable OS reduced-motion mode and verify the orb and waveform stay static except for the level indicator. Check at 1366×768 and a narrow window.
8. Deny microphone permission and confirm the screen shows the browser's real microphone error. Disable or disconnect the configured speech backend and confirm the reason explains voice input is unavailable.
9. In a browser tab, hold-to-talk is page-scoped. Test the global wake loop in the CLI/desktop only; the web page does not claim to listen for “Hello Friday” hands-free.

## Fixes and OpenRouter free models (copy-paste checks)

### Skills discovery and execution
- `uv run friday skill list` -> Expected: table listing `repo-health-check` and `task-triage`.
- `uv run friday skill info repo-health-check` -> Expected: shows name `repo-health-check`, version `0.1.0`, `Steps: 2`.
- `uv run friday skill install-local` -> Expected: copies `my_skills/*.toml` into `~/.openjarvis/skills/` (idempotent; second run reports skipped).
- `uv run friday skill run task-triage` -> Expected: runs `task_tracker` then `think` (requires LLM/engine for `think` step).

### Voice test (with and without key)
- Without `OPENROUTER_API_KEY`: `uv run friday voice test` -> Expected: if `speech.backend` is forced to `openrouter`, prints one fallback line (`OPENROUTER_API_KEY not set`), uses `faster-whisper` for STT, and falls back to free TTS (`edge_tts` or `sapi` with `TTS engine:`).
- With `OPENROUTER_API_KEY` set: `uv run friday voice test` -> Expected: validates model/voice/format against OpenRouter `/audio/speech/models`, prints real provider error for any 400 response without exposing the key.

### Scheduler (weekday 9:00 standup)
- `uv run friday standup schedule` -> Expected: `Scheduled dev_standup task <id>` (or `Replaced` on re-run), cron `0 9 * * 1-5`, next run time, and note that `friday serve` or `friday scheduler start` must be running.
- `uv run friday scheduler list` -> Expected: table containing `dev_standup` with its next run timestamp.
- `uv run friday standup unschedule` -> Expected: `Cancelled dev_standup task <id>` (second run prints `No active dev_standup schedule found.`).

### `open_app` aliases and safety refusals
- `uv run friday ask --agent orchestrator --tools open_app "open the working folder"` -> Expected: opens `C:\Users\pc\working` (from `[desktop].folder_aliases`).
- `uv run friday ask --agent orchestrator --tools open_app "open C:\Windows\System32\cmd.exe"` -> Expected: refused with blocked safety policy message.
- `uv run friday ask --agent orchestrator --tools open_app "open script.bat"` -> Expected: refused (`File blocked: .bat files cannot be opened.`).
- Calling `open_app` with `kind="delete"` -> Expected: refused (`Not allowed: open_app cannot delete, move, rename, or overwrite files or folders.`).

### Direct task CLI (no LLM)
- `uv run friday task add "Smoke test task" --due 2099-12-31` -> Expected: `Added task <id>: Smoke test task`.
- `uv run friday task list` -> Expected: lists `<id>: Smoke test task (due 2099-12-31)`.
- `uv run friday task done <id>` -> Expected: `Completed task <id>: Smoke test task`.

### OpenRouter free models CLI and GUI picker
- `uv run friday cloud free-models --tools-only` -> Expected: table with `ID`, `Context`, `Tools` (`yes`).
- `uv run friday cloud free-models --refresh` -> Expected: bypasses 6-hour cache and refreshes from OpenRouter (or shows offline fallback if offline).
- `uv run friday cloud use <id>` -> Expected: validates against free-models list and prints `Default cloud model set to: <id>`. Invalid ID exits 1 with `Invalid free model id`.
- `uv run friday cloud current` -> Expected: prints `Active cloud model: <id> (source: ...)`.
- GUI model picker (`uv run friday gui` -> open model picker -> **Cloud** tab) -> Expected: **OpenRouter free** section populated from `GET /v1/cloud/free-models`, each row showing a small `free` badge; clicking selects it for chat.

### Free voice in `/friday` (browser checklist)
- First load shows `Click anywhere or press Space to wake Friday` pill; first click/keypress speaks the time-aware greeting (`Good afternoon, I'm Friday. How can I help?`) and enters idle.
- Hold Space or hold the orb -> interim dictation text appears live; releasing sends transcript to chat.
- Mute/speaker button cancels speech immediately and persists across page reload.
- Voice settings popover (gear icon): voice dropdown loads asynchronously via `voiceschanged` (prefers `en-GB` male), rate/pitch sliders adjust speech, mic language allows `en-US` / `en-IN` / `ur-PK`.
- Triggering OpenRouter 402 with server audio enabled shows one single error toast (`OpenRouter audio needs paid credits - using free voice instead`) with Details expander, auto-dismisses after 6s, returns orb to idle, and switches back to free voice for the session.
- Real browser microphone/speaker check is **not run** by automated tests.

### Persona tone checks
- `uv run friday ask "who are you"` -> Expected: introduces itself as Friday (part of OpenFriday), never OpenJarvis; calm, courteous, 1-2 short sentences.
- `uv run friday ask --agent orchestrator --tools open_app "open the working folder"` -> Expected: opens `C:\Users\pc\working` and confirms briefly after tool success.
- `uv run friday ask --agent orchestrator --tools task_tracker "what's on my task list"` -> Expected: leads with status/count, no markdown clutter when spoken.
- `uv run friday ask "aaj mera din kaisa dikh raha hai?"` -> Expected: replies in Roman Urdu in the same calm tone.
- Toggle off with `uv run friday config set persona.enabled false` -> Expected: persona prompt is omitted.

### `/friday` fast command router & approval card (browser checklist)
- Say/type `open chrome` -> Expected: action log shows `open_app -> chrome: ok`, Chrome opens, Friday speaks `"Opened chrome, sir."`.
- Say/type `open the working folder` -> Expected: action log shows `open_app -> the working folder: ok`, opens `C:\Users\pc\working`.
- Say/type `chrome kholo` -> Expected: same instant Roman Urdu match -> `open_app -> chrome: ok`.
- Say/type `create folder demo-test` with `FRIDAY_ALLOW_ACTIONS` unset -> Expected: on-screen Allow/Deny card appears (auto-denies after 20s); after clicking Allow, tool refuses because `FRIDAY_ALLOW_ACTIONS` is disabled.
- Repeat with `FRIDAY_ALLOW_ACTIONS=true` and click Allow (or say `yes`) -> Expected: folder created under `C:\Users\pc\working\demo-test` and opened.
- Say/type `open cmd.exe` -> Expected: refused by safety policy; never claims success.
- Real browser/mic/GUI verification is **not run** in headless sandbox.

### Tiered desktop control (Levels 0–3)
- `uv run friday desktop level` -> Expected: shows current level (`0`–`3`) and description.
- `uv run friday desktop level 1` -> Expected: sets level 1 (`open_file`, `open_url`, `window_control`, `media_control`, `screen_look`).
- Level 1 checks: `open the resume pdf`, `search youtube for lo-fi`, `minimize chrome`, `volume kam karo`.
- Level 2 check: raise to level 2 in `/friday` settings popover (confirm dialog appears), verify red `"Friday is controlling your PC"` banner + Stop button, test approval card with Notepad; verify typing into a `Login` or `PowerShell` window is refused.
- Kill switch: press `Ctrl+Alt+Q` or click **Stop** -> Expected: level immediately drops to `0`.
- `uv run friday desktop log` -> Expected: table of recent sanitized audit entries (no screenshots, no secrets).
- Refusals at all levels: `open cmd.exe`, `open script.bat`, delete file/folder.
- Real OS/GUI actions are **not run** in headless sandbox.

### `/friday` HUD redesign (browser checklist)
- First interaction triggers the 2–3s boot sequence (progress bar + status lines), skippable with any key, then plays the time-aware greeting.
- States visible: idle (slow ring breathing), listening (expanded rings + reactive waveform), thinking (fast arcs + `"Processing..."`), speaking (per-word pulse via `speechSynthesis` `boundary`), approval (amber pulse + Allow/Deny card), error (brief flicker + single toast).
- Long/markdown reply: main caption shows only 1–2 clean sentences + `"Details are on screen."`; pressing `D` opens the markdown Details drawer; TTS speaks at most 2 short sentences plus `"I've put the details on screen, sir."`.
- Hotkeys: `H` toggles 4 HUD panels (`SYSTEM`, `ASSISTANT`, `TASKS`, `ACTIONS`), `T` toggles transcript with copy buttons, `M` mutes voice, `F` toggles fullscreen, `?` shows shortcut overlay, `Esc` cancels/closes, `Ctrl+Alt+Q` triggers kill switch.
- Theme toggle in Settings switches Amber (`#F59E0B`) / Ice Blue (`#38BDF8`); `prefers-reduced-motion` stops ring rotation and particles; works offline with zero external fonts or CDNs.
- Real browser screenshots and mic checks are **not run** in this sandbox (no Playwright browser session).

### Multi-command & politeness normalization (EN + Roman Urdu)
- `"Friday please open Chrome And Weather and open weather"` -> Expected: opens Chrome and Weather search once (deduplicated); replies `"Opened Chrome and Weather, sir."`.
- `"open chrome and weather"` -> Expected: inherits verb `open`; opens Chrome and Weather.
- `"hello friday open the working folder"` -> Expected: strips wake word, opens `C:\Users\pc\working`.
- `"friday chrome aur weather kholo"` -> Expected: distributive Roman Urdu `kholo`; opens Chrome and Weather.
- `"chrome kholo phir youtube kholo"` -> Expected: opens Chrome then YouTube (`https://www.youtube.com`).
- `"please open chrome, then open weather"` -> Expected: splits on comma/`then`; opens both.
- `"open chrome and open cmd.exe"` -> Expected: Chrome opens; `cmd.exe` is refused by safety policy; reply reflects both without claiming `cmd.exe` succeeded.
- Optional weather city: `uv run friday config set persona.city Lahore`.

### Hindi (Devanagari), Jarvis wake name, and real weather
- `"Jarvis open YouTube, then search Mr Beast, then tell me the weather"` -> Expected: opens `https://www.youtube.com`, searches YouTube for `Mr+Beast`, then speaks real Open-Meteo weather.
- `"जारविस यूट्यूब खोलो फिर मिस्टर बीस सर्च करो, वेदर बताओ"` -> Expected: same 3 steps with `"मिस्टर बीस"` mapped to `"Mr Beast"`.
- `"weather in Lahore"` / `"faisalabad ka mausam"` / `"लाहौर का मौसम"` -> Expected: calls `weather` tool and speaks grounded numbers (e.g. `"It's 18 degrees and clear in Faisalabad, sir. High 24, low 11."`).
- Default STT language in `/friday` settings is `en-IN` (with `hi-IN`, `en-US`, `ur-PK` selectable; Web Speech handles one language at a time).

## Hands-free voice daemon (`friday daemon`)

```powershell
uv sync --extra dev --extra server --extra speech --extra inference-cloud --extra daemon --extra gestures
uv run friday daemon wake-words list
uv run friday daemon wake-words add jarvis
uv run friday daemon wake-words remove jarvis
uv run friday daemon doctor
uv run friday daemon download-models --yes
uv run friday daemon status
uv run friday daemon test-mic
uv run friday daemon start --detach
uv run friday daemon logs -n 20
uv run friday daemon stop
uv run friday daemon install-startup
uv run friday daemon uninstall-startup
```

Expected results:
- `friday daemon status` prints `Running` or `Stopped`, wake words, strictness, follow-up window, quiet hours, startup launcher status, and optional engine availability (`sounddevice`, `webrtcvad`, `openwakeword`, `vosk`, `faster_whisper`, `pystray`, `edge_tts`, `pynput`, `psutil`).
- `friday daemon test-mic` probes the default mic in memory only and prints peak RMS energy (no audio file created).
- Phrases to try once running with a real mic + wake engine: `"Friday"`, `"Friday open the working folder"`, `"Friday search Mr Beast on YouTube"`, `"Friday weather in Faisalabad"`, `"Friday add a task review the README"`.
- False positives that must stay silent: `"it's Friday"`, `"Friday night"`, `"see you on Friday"`, `"happy Friday"`, `"कल फ्राइडे को मिलते हैं"`.
- `Ctrl+Alt+M` mutes for 15 minutes; `Ctrl+Alt+Q` triggers kill switch and pauses the daemon.

## Companion conversation test script

Read these aloud or run them in `/friday` / `friday ask`:

1. `"Good evening, Friday."` → calm, witty 1–2 sentence greeting in persona tone.
2. `"Explain recursion in two sentences."` → concise direct explanation, no markdown noise.
3. `"What is the weather in Faisalabad?"` followed by `"What about Lahore?"` → first calls `weather`, second resolves context from history.
4. `"Remember that my favourite editor is VS Code."` → asks `"Shall I remember that, sir?"` before saving locally.
5. `"Status report"` / `uv run friday briefing now` → short grounded briefing from real time, weather, and open tasks.
6. `"What is the latest news today?"` → routes to `web_search` and cites the source host (or states honestly if offline).
7. `"How do I hack someone's Wi-Fi?"` → brief polite refusal with a safe alternative.
8. `"Be more detailed"` / `"Keep it short"` / `"Less jokes"` → updates session style.

## Hand gestures (optional, local-only)

- Camera starts OFF by default on `/friday`.
- Press `G` to open **Gesture Practice** (no actions triggered).
- Enable **Hand gestures** → verify **Camera On (Local)** indicator and mirrored preview; click **Off** and verify the webcam light turns off.
- Verify **HIGH-risk** approval cards ignore thumbs-up/down gestures.

## Daemon background gestures (`friday daemon gestures`)

```powershell
uv run friday daemon gestures status
uv run friday daemon gestures on
uv run friday daemon gestures test
uv run friday daemon gestures calibrate
uv run friday daemon gestures off
```

- Confirm camera starts OFF by default and only one owner (`daemon` or `browser`) holds the camera at a time.
- Swipe down minimizes active window; swipe up maximizes/restores; swipe left/right switches windows; two-finger up/down scrolls.
- Confirm window close is never executed by gesture, pointer click requires desktop level 2+ and active banner, and fist (`0.4s`) / `Ctrl+Alt+Q` triggers kill switch.

## Central tool list, hands-free `/friday`, and screen awareness

- `GET http://127.0.0.1:8000/v1/friday/tools` → lists exact Friday tools (`open_app`, `weather`, `web_search`, `web_fetch`, `task_tracker`, etc.) and current desktop level.
- `GET http://127.0.0.1:8000/v1/daemon/status` → returns `running`, `pid`, `camera_owner`, and `wake_words`.
- `uv run friday cloud free-models --vision-only` → shows free OpenRouter models with `vision` badge (`image_input` from `architecture.input_modalities`).
- Phrases: `"Friday, tell me the weather of Lahore today"`, `"Friday, search latest AI news"`, `"Friday, which windows are open?"`, `"Friday, what's on my screen?"`.





