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

