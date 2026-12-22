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

On Windows, with the Friday preset enabled, try these direct phrases: `open chrome`, `open gmail`, `chrome kholo`, and `gmail open karo`. They are routed to the tool before model inference. Try `open C:\Users\pc\working\OpenFriday` to open the project folder. Confirm an error is reported if the app is missing or Windows rejects a launch. Try `open file:///C:/Windows/System32` and `open cmd`; both must be refused. Opening a `.bat` file must also be refused because file opening is not available in Phase 1.

Set `FRIDAY_DESKTOP_LEVEL` to `0` and confirm opening is disabled; remove the override or set it to `1` to restore Phase 1. `FRIDAY_ALLOW_ACTIONS` is read and defaults to false, but folder creation is not implemented yet, so it must not create a folder at either setting. Arbitrary installed-app discovery and approval prompts are Phase 3 and are **not run**. Repeat the safe app, Gmail and project-folder requests through `uv run friday listen --agent orchestrator`, then repeat `open cmd` and a `.bat` request by voice; a real microphone/STT/TTS check is **not run**.

## Voice setup

Install speech dependencies with `uv sync --extra speech`. Configure an available STT backend and microphone for `listen`; spoken replies also require a working TTS backend. If there is no STT backend or mic, the CLI should show a clear error and exit cleanly.

