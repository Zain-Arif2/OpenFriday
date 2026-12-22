# OpenFriday three-minute demo

Use the repository root as the working directory. The first command installs the example skills for the current Windows user; use the POSIX alternative shown in the README on macOS/Linux.

## 0:00–0:25 — Rebrand

```powershell
uv run friday --version
uv run friday --help
```

These non-interactive CLI checks were run successfully: the version printed `OpenFriday, version 0.0.0+unknown` and help identified OpenFriday.

Show the Friday command and persona. Mention that `jarvis` remains available as an alias and that the preset uses Ollama with `qwen3:4b`.

## 0:25–1:10 — Skills

```powershell
New-Item -ItemType Directory -Force "$HOME\.openjarvis\skills" | Out-Null; Copy-Item .\my_skills\*.toml "$HOME\.openjarvis\skills\"
uv run friday skill list
uv run friday ask --agent orchestrator --tools task_tracker "Add a task to review the Friday demo due 2027-01-15."
uv run friday ask --agent orchestrator --tools task_tracker "List my tasks."
```

The copy command was run against an isolated temporary skill directory, not the real user directory; `friday skill list` showed both skills. The add task `ask` command succeeded with temporary task data and local `qwen3:4b`. The exact `List my tasks.` phrasing ran beyond several minutes without returning and was stopped; a shorter list request succeeded in an earlier check.

Explain that skills are discoverable tool workflows, while `task_tracker` stores the task data locally.

## 1:10–2:00 — Standup agent

Set `GITHUB_USER` before the recording, or provide your own GitHub username to the first request. This part needs Ollama and internet access to GitHub.

```powershell
uv run friday ask --agent orchestrator --tools github_repos "Which repositories are stale?"
uv run friday ask --agent dev_standup --tools task_tracker,github_repos "standup"
uv run friday standup --no-speak
```

The repository query, standup agent and `friday standup --no-speak` were run with `GITHUB_USER=Zain-Arif2`, internet access, and local `qwen3:4b`. The standup reported no open tasks and identified `watch-commerce-platform` as stale (148 days since push, 3 open issues).

Point out the tasks and repo status being combined into a short briefing. The default `ask` mode does not automatically choose tools, so these commands pass both the agent and tool names.

## 2:00–2:45 — Hands-free voice

```powershell
uv run friday listen --wake-word friday --agent orchestrator
```

**Not run:** this needs a microphone and configured STT/TTS backends. A real audio check is part of the manual test checklist.

Say: “Friday, what time is it?” Then say a sentence without “Friday” and show it is ignored. Say “Friday” alone, wait for “Yes?”, then ask “Tell me a short joke.” Finish with “Friday, goodbye.” This step needs a microphone, configured STT and TTS backends, and a local model.

## 2:45–3:00 — Close

The GUI was checked in Chrome with Playwright: page title `OpenFriday`, amber accent `#F59E0B`, and the assistant rendered the reply `UI_REPLY_FINAL` after a chat message. `uv run friday gui` was not launched during this check because the existing Vite and API dev servers were already running. Close by mentioning the Apache 2.0 license and the OpenJarvis fork credit in the README.

