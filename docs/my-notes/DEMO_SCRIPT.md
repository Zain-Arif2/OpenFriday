# OpenFriday three-minute demo

## Assistant orb (Phase 1)

Open the empty chat to show the larger Friday orb and greeting. Start a chat request and point out the Thinking state; use the mic button or page-focused Space push-to-talk to show Listening; play a reply aloud to show Speaking. Mention the brief error and dim offline states, reduced-motion behavior, and that browser hotkeys are page-scoped. The browser microphone/audio demo is **not run** unless real devices and configured STT/TTS backends are available.

## Global talk and hint overlay (Phases 2–3)

On Windows, run `uv run friday talk`, hold Ctrl+Alt+Space while speaking, and release to send; show the terminal state indicator. With `FRIDAY_DESKTOP_LEVEL=2`, ask Friday to call `show_hint` at a visible screen point and show the amber ring/arrow passing clicks through. Press Esc to clear the hint. Real microphone and display recording are **not run** until tested on the demo PC.

## Desktop control voice demo (Phase 3)

Say: “Friday, open Chrome.” Then say: “Friday, open Gmail.” Choose a non-default app from `friday apps list`, say its name, show the resolved shortcut path and answer “yes, always.” Show `friday apps trust list`. Say: “Friday, open my OpenFriday project folder” and ask for a filename in Documents. Then say: “Friday, create a folder called Demo Notes and open it”; Friday speaks the full path and waits for spoken “yes.” Finish with “Friday, open cmd” and then “Friday, open payload.bat”; both must be refused. Simple app, URL and folder-create phrases are routed directly before model inference. A real voice recording is **not run** until microphone and STT/TTS setup is available.

Use the repository root as the working directory. Before the demo, make sure `OPENROUTER_API_KEY` is set in the shell environment and set `GITHUB_USER=Zain-Arif2`. Keep the key out of source files. This script uses OpenRouter model `openrouter/google/gemma-4-26b-a4b-it:free` for chat, tool, and standup demos. The first command installs example skills for the current Windows user; use the POSIX alternative shown in the README on macOS/Linux.

## 0:00–0:25 — Rebrand

```powershell
uv run friday --version
uv run friday --help
```

These non-interactive CLI checks were run successfully: the version printed `OpenFriday, version 0.0.0+unknown` and help identified OpenFriday.

Show the Friday command and persona. Mention that `jarvis` remains available as an alias. The local preset uses Ollama with `qwen3.5:0.8b`; this demo uses OpenRouter explicitly for the requests below.

## 0:25–1:10 — Skills

```powershell
New-Item -ItemType Directory -Force "$HOME\.openjarvis\skills" | Out-Null; Copy-Item .\my_skills\*.toml "$HOME\.openjarvis\skills\"
uv run friday skill list
$cloudModel = "openrouter/google/gemma-4-26b-a4b-it:free"
uv run friday ask --cloud --model $cloudModel --agent orchestrator --tools task_tracker "Add a task to review the Friday demo due 2027-01-15."
uv run friday ask --cloud --model $cloudModel --agent orchestrator --tools task_tracker "List my tasks."
```

The copy command was run against an isolated temporary skill directory, not the real user directory; `friday skill list` showed both skills. Earlier task-add and list checks used local `qwen3:4b`. The OpenRouter tool-call commands above are **not run** yet; verify them during the demo after the API key is available in the shell environment.

Explain that skills are discoverable tool workflows, while `task_tracker` stores the task data locally.

## 1:10–2:00 — Standup agent

Set `GITHUB_USER` before the recording, or provide your own GitHub username to the first request. This part needs OpenRouter access and internet access to GitHub.

```powershell
uv run friday ask --cloud --model $cloudModel --agent orchestrator --tools github_repos "Which repositories are stale?"
uv run friday ask --cloud --model $cloudModel --agent dev_standup --tools task_tracker,github_repos "standup"
uv run friday standup --no-speak --engine cloud --model $cloudModel
```

Earlier repository and standup checks used local `qwen3:4b`. The OpenRouter versions of these commands are **not run** in this verification because the key is not available in the execution shell. Do not claim the cloud demo succeeded until their real output is recorded.

Point out the tasks and repo status being combined into a short briefing. The default `ask` mode does not automatically choose tools, so these commands pass both the agent and tool names.

## 2:00–2:45 — Hands-free voice

```powershell
uv run friday listen --wake-word friday --agent orchestrator
```

**Not run:** this needs a microphone and configured STT/TTS backends. A real audio check is part of the manual test checklist.

Say: “Friday, what time is it?” Then say a sentence without “Friday” and show it is ignored. Say “Friday” alone, wait for “Yes?”, then ask “Tell me a short joke.” Finish with “Friday, goodbye.” This step needs a microphone, configured STT and TTS backends, and a local model.

## 2:45–3:00 — Close

The GUI was checked in Chrome with Playwright: page title `OpenFriday`, amber accent `#F59E0B`, and the assistant rendered the reply `UI_REPLY_FINAL` after a chat message. `uv run friday gui` was not launched during this check because the existing Vite and API dev servers were already running. Close by mentioning the Apache 2.0 license and the OpenJarvis fork credit in the README.

# Friday mode demo

1. Open `http://127.0.0.1:8000/friday` (or enable **Open in Friday mode by default** in Speech settings).
2. Show the minimal OpenFriday header, selected model, live orb, transcript area, waveform, and microphone/speaker/exit controls.
3. Hold Space or the orb, say a short prompt, and release. Show listening, thinking, streamed reply, and spoken playback if the configured TTS backend is available.
4. Point out that the same in-session voice turn is visible in normal chat, and that audio and transcript content are not written to activity logs or localStorage.
5. Exit with Esc to return to normal chat. Clarify that browser hotkeys are page-only and the “Hello Friday” wake loop is CLI/desktop only.
