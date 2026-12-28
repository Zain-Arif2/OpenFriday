# OpenFriday: 3-minute demo script

## Before recording

- Start Friday with a working chat model and check `uv run friday --help`.
- Set `GITHUB_USER` in the terminal. Example for PowerShell:
  `$env:GITHUB_USER = "your-github-username"`.
- Install the project skills with `uv run friday skill install-local`.
- Prepare a few sample tasks, including one overdue task, so the task skill has useful data.
- For the web voice demo, open Cloud Models and save the Groq key there. Do not show or speak any key. Confirm the model list loads and select a Groq chat model. ElevenLabs speech needs its server-side key and configured female voice; fallback speech may be used if a service is unavailable.
- Have the web app open at `http://127.0.0.1:8000/friday`, with microphone permission enabled. Record the real mic flow only if the services and microphone are working.
- Keep terminal commands and outputs visible, but never show secret values.

## Recording script (about 3 minutes)

### 0:00–0:25 — What OpenFriday is

**Show:** README title, the “What I added” table, then the architecture diagram in `docs/my-notes/ARCHITECTURE.md`.

**Say:** “This is OpenFriday, my personal-assistant fork of OpenJarvis. I kept the Python package compatible, added a Friday identity and local-first setup, and kept the Apache 2.0 license. The CLI and Python SDK use the core directly; the web UI talks to the same core through the FastAPI server. The core connects agents, tools and skills to local or cloud models.”

**Run:**

```powershell
uv run friday --version
uv run friday --help
```

“The `friday` command is the new name; `jarvis` remains as an alias.”

### 0:25–1:05 — Deterministic skills

**Show:** The installed skill list and run both skills. Keep `GITHUB_USER` set in the terminal environment.

```powershell
uv run friday skill install-local
uv run friday skill list
uv run friday skill run task-triage
uv run friday skill run repo-health-check
```

**Say:** “These are useful, repeatable workflows, not extra model calls. Task triage ranks open tasks by overdue status, due date, then undated tasks, and gives a short reason. Repo health check picks the three oldest pushes returned by GitHub and reports days since each push. The GitHub username comes from `GITHUB_USER`; no token is needed for public repositories.”

### 1:05–1:40 — Daily standup agent

**Run:**

```powershell
uv run friday ask --agent dev_standup --tools task_tracker,github_repos "standup"
```

**Say:** “Unlike those deterministic skills, this agent gathers task and repository tool results, then asks the selected chat model for one short briefing. I explicitly pass the agent and tools because a plain `ask` does not automatically run this tool loop.”

**Show:** The resulting priorities and repository rationale. If a data source is unavailable, point out that the agent reports it rather than pretending it succeeded.

### 1:40–2:35 — Groq picker and Friday voice

**Show:** Cloud Models briefly: the Groq key box, its Connected state, and the available `groq/<model-id>` options. Do not reveal the key. Then return to `/friday`.

**Say:** “The key is saved locally, not sent to the browser. The selected model is used for voice replies too. Speech audio goes to Groq for transcription; reply text is sent to the configured speech service.”

**Action:** Hold Space or the mic button and say: “Friday, give me one useful next step for today.” Show the live speech preview above the orb, release, and show the final transcript replacing it. Point out the matching new Actions entry, the reply, and the model label. If speech services fail or hit a limit, show the single fallback notice and identify the model that answered.

**Say:** “ElevenLabs is tried first, then a female Edge voice, then a female browser or Windows voice. In the daemon, the Friday wake word is checked locally; audio is sent for transcription only after wake and recording stops on silence.”

### 2:35–3:00 — Close

**Show:** Quick terminal montage of the hands-free CLI and the other additions, then the README setup and environment-variable names.

```powershell
uv run friday listen --help
uv run friday daemon status
uv run friday apps list
uv run friday scheduler list
```

**Say:** “I also added safe desktop app opening and a weekday standup scheduler. Someone else can install it from the README, configure only the services they want, and start with the local Ollama preset. I learned that tracing the actual entry point, agent loop, tool registry and engine router is more reliable than guessing from a feature name—and it makes additions easier to fit into the project’s existing patterns.”

## If a live dependency is unavailable

Do not fake output. Briefly show the relevant UI or command and say what could not be exercised:

- No Groq access: “Live cloud chat/transcription not run; this view shows where the key is configured.”
- No GitHub network or `GITHUB_USER`: “Live repository lookup not run.”
- No microphone: “Real voice round trip not run; the preview and transcript flow needs a microphone to demonstrate.”
- No TTS service: “Spoken reply not run; text reply is visible, and the configured fallback is shown.”
