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

## Desktop control (Phase 1)

On Windows, enable `open_app` in the configured tools and ask Friday to open Chrome and Gmail. Then ask it to open the `C:\Users\pc\working` folder (or a folder inside it). Confirm successful launches are reported only after the platform launch call succeeds. Try `open file:///C:/Windows/System32`; it must be refused. Ask to open `cmd`; it must be refused as an unknown app. Repeat safe requests through `friday listen` with working speech input and output. Voice checks are **not run** until a microphone and speech backends are available.

Creating folders with and without `FRIDAY_ALLOW_ACTIONS`, opening an arbitrary installed app with approval, and refusing `.bat` files are **not run**: those features are not implemented in Phase 1. Simple phrase routing (`open chrome`, `open gmail`, and Roman Urdu/Hinglish variants) is **not run** and is not implemented; requests currently depend on the model choosing the tool.

## Voice setup

Install speech dependencies with `uv sync --extra speech`. Configure an available STT backend and microphone for `listen`; spoken replies also require a working TTS backend. If there is no STT backend or mic, the CLI should show a clear error and exit cleanly.

