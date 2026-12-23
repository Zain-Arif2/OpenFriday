# OpenFriday manual checks

Run from the repository root. Voice and local-model checks require the matching local services and hardware. GitHub checks need internet access and a username.

1. With Ollama running: `uv run friday ask "hello"` answers.
2. Add two tasks (one overdue) through the agent, then `uv run friday ask --agent orchestrator --tools task_tracker "list my tasks"` shows them.
3. With `GITHUB_USER` set: `uv run friday ask --agent orchestrator --tools github_repos "which of my repos are stale?"`.
4. `uv run friday ask --agent dev_standup --tools task_tracker,github_repos "standup"` returns a briefing under 120 words.
5. `uv run friday listen`: say “Friday, what time is it” and hear a spoken reply; say something without the wake word and confirm it is ignored; say “Friday” alone and confirm “Yes?”; say “goodbye” to exit.
6. `uv run friday gui`: confirm the browser title is OpenFriday, the amber accent is visible, and a chat message gets an answer. A Playwright check verified the page title, `#F59E0B` accent and a rendered reply; repeat this in your browser if desired.
7. Turn off the internet and repeat step 1 to confirm local-first behaviour; this offline hardware check was not run.

The real microphone and speaker check for `friday listen` was not run; complete step 5 with a working microphone, STT backend and TTS backend.

## Desktop control (Phase 3)

On Windows, with the Friday preset enabled, run `uv run friday apps refresh` and `uv run friday apps list`. Try `open chrome`, `open gmail`, and `open C:\Users\pc\working\OpenFriday`. A first launch of an indexed app must show its executable and shortcut paths; answer `no`, then repeat and answer `yes`, then repeat and answer `yes, always`. Confirm the third launch no longer prompts. Run `uv run friday apps trust list`, then `uv run friday apps trust remove <name>` and confirm the app asks again next time. Ambiguous fuzzy matches must show no more than three choices and ask which one you meant. Shortcuts targeting PowerShell or a script must be refused even when their shortcut names look harmless.

Search a filename and folder name from Desktop, Documents, Downloads, Pictures, Videos, Music, or `working`; only configured locations and optional `[desktop].recent_items` entries should be searched. Explicit paths elsewhere in your profile must ask before opening. Confirm `open file:///C:/Windows/System32`, `open C:\Windows\System32\cmd.exe`, `open cmd`, `open cmd and run del ...`, and opening a `.bat` file are refused. Confirm paths under Windows, Program Files, ProgramData, another profile, UNC paths, `..` traversal and symlink escapes are refused. Set a `[desktop]` `recent_items` list in your user config and confirm an item in it can be found.

Set `FRIDAY_DESKTOP_LEVEL` to `0` and confirm opening and folder creation are disabled; restore level 1 afterward. With `FRIDAY_ALLOW_ACTIONS` disabled (the default), request `create a folder called Demo Notes` and confirm no folder is created. Enable it, repeat, and confirm the prompt shows the full resolved path; answer `no`, then repeat and answer `yes`. Request the same folder again and confirm it is left untouched and opened. Try invalid names such as `CON`, `../escape`, and a trailing dot; none may create anything. Test `open_after=false` through the tool and confirm creation without opening. Repeat folder creation, app approval, file search, `open cmd`, and `.bat` refusal by voice with `uv run friday listen --agent orchestrator`. A real microphone/STT/TTS check is **not run**.

## Voice setup

Install speech dependencies with `uv sync --extra speech`. Configure an available STT backend and microphone for `listen`; spoken replies also require a working TTS backend. If there is no STT backend or mic, the CLI should show a clear error and exit cleanly.

