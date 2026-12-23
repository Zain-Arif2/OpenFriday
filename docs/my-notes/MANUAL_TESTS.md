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

## Desktop control (Phase 2)

On Windows, with the Friday preset enabled, try these direct phrases: `open chrome`, `open gmail`, `chrome kholo`, and `gmail open karo`. They are routed to the tool before model inference. Try `open C:\Users\pc\working\OpenFriday` to open the project folder. Confirm an error is reported if the app is missing or Windows rejects a launch. Try `open file:///C:/Windows/System32` and `open cmd`; both must be refused. Opening a `.bat` file must also be refused because file opening is not available in Phase 1.

Set `FRIDAY_DESKTOP_LEVEL` to `0` and confirm opening and folder creation are disabled; restore level 1 afterward. With `FRIDAY_ALLOW_ACTIONS` disabled (the default), request `create a folder called Demo Notes` and confirm no folder is created. Enable `FRIDAY_ALLOW_ACTIONS`, repeat, and confirm the prompt shows the full resolved path; answer `no` and confirm no folder exists, then repeat and answer `yes` to create and open it. Ask to create `Demo Notes` again and confirm Friday leaves the existing folder untouched and opens it. Try invalid names such as `CON`, `../escape`, and a trailing dot; none may create anything. Test `open_after=false` through the tool and confirm the folder is created without opening. Arbitrary installed-app discovery and app approval prompts are Phase 3 and are **not run**. Repeat folder creation by `uv run friday listen --agent orchestrator`; Friday must speak the full path and wait for spoken `yes`. A real microphone/STT/TTS check is **not run**. Repeat `open cmd` and a `.bat` refusal by voice as well.

## Voice setup

Install speech dependencies with `uv sync --extra speech`. Configure an available STT backend and microphone for `listen`; spoken replies also require a working TTS backend. If there is no STT backend or mic, the CLI should show a clear error and exit cleanly.

