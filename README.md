# OpenFriday

OpenFriday is a personal assistant built on the OpenJarvis framework. It runs locally with Ollama by default and can use tools to track tasks and inspect public GitHub repositories. It also supports spoken answers and a hands-free wake-word mode.

> Forked from [open-jarvis/OpenJarvis](https://github.com/open-jarvis/OpenJarvis). OpenFriday keeps the upstream Apache 2.0 license; see [LICENSE](LICENSE).

## What I added

| Addition | What it does |
|---|---|
| OpenFriday branding | `friday` command, Friday persona, local Ollama starter preset, and amber frontend theme. The `jarvis` command remains available. |
| `github_repos` tool and `repo-health-check` skill | Lists recently pushed public repositories for a GitHub username and flags stale repositories. |
| `task_tracker` tool and `task-triage` skill | Saves dated tasks locally, lists open and overdue tasks, and marks or removes tasks. |
| `dev_standup` agent | Combines task and repository information into a short standup summary. |
| `friday listen` | Waits for “Friday”, sends the following request to the assistant, and speaks the reply. |
| Spoken `ask` answers | `friday ask --speak` reads a one-shot answer aloud using the existing speech stack. |
| `friday standup` | Runs `dev_standup` and speaks the briefing; `--no-speak` prints it only. |
| Scheduled standup | Uses the built-in scheduler to run the standup on weekdays at 09:00 in the selected IANA timezone. |

## Install

Install Python 3.11+, [uv](https://docs.astral.sh/uv/), and [Ollama](https://ollama.com/). The commands below work in PowerShell, macOS, and Linux shells:

```sh
git clone --branch feature/openfriday https://github.com/Zain-Arif2/OpenFriday.git
cd OpenFriday
uv sync --extra speech
ollama pull qwen3:4b
uv run friday init --preset friday --force
```

The clean-clone install was verified from the pushed `feature/openfriday` branch with `uv sync`, `uv run friday init --preset friday --force`, and `uv run friday ask "hello"`. Set `OPENJARVIS_HOME` and `OPENJARVIS_CONFIG` first if you want the initialization to use an isolated config directory. The `qwen3:4b` model must already be available in Ollama, or pull it with `ollama pull qwen3:4b`.

The preset selects Ollama, `qwen3:4b`, the orchestrator agent, and the built-in task and GitHub tools. Add `--extra dev` to install development tools too. For voice input, configure a working speech-to-text backend and microphone; speech output also needs a supported text-to-speech backend. The `speech` extra installs the local Faster Whisper STT dependencies. On Windows, use PowerShell for the commands above. On macOS/Linux, run them in a terminal. `uv run` works on both and keeps the project environment active for each command.

## Configure

Set these environment variables when needed:

| Variable | Purpose |
|---|---|
| `GITHUB_USER` | Default username for `github_repos` when the tool call does not provide one. |
| `GITHUB_TOKEN` | Optional GitHub bearer token for higher API limits or private account access. Read from the environment; do not commit it. |
| `OPENJARVIS_HOME` | Optional override for OpenFriday’s config, task, and user skill directory. |

The task list is stored in `tasks.json` under the configured OpenFriday data directory. GitHub requests use the GitHub API and need internet access.

## Try it

One-shot local chat:

```sh
uv run friday ask --model qwen3:4b "Hello, introduce yourself briefly."
```

Add or inspect tasks through the orchestrator:

```sh
uv run friday ask --agent orchestrator --tools task_tracker "Add a task to review the README due 2027-01-15."
uv run friday ask --agent orchestrator --tools task_tracker "List my tasks."
```

The calculator and task-tracker commands were run against the local `qwen3:4b` model. Task data is stored in the configured OpenFriday home directory.

Inspect a GitHub account and generate a standup:

```sh
uv run friday ask --agent orchestrator --tools github_repos "Which of my repositories are stale?"
uv run friday ask --agent dev_standup --tools task_tracker,github_repos "standup"
```

The GitHub and standup commands need `GITHUB_USER` or a username and internet access. `ask` uses the configured default agent if `--agent` is omitted. Pass `--agent orchestrator` and `--tools ...` when you want tool use.

The shortcut runs the same agent and speaks by default:

```sh
uv run friday standup --no-speak
uv run friday standup
```

**Not run end to end:** both commands require local model inference; the first prints without speech and the second also needs a working TTS backend.

Register a weekday 09:00 standup using the existing scheduler. Replace `Asia/Karachi` with your IANA timezone if needed:

```sh
uv run friday scheduler create "Generate my developer standup" --type cron --value "0 9 * * 1-5" --agent dev_standup --tools task_tracker,github_repos --timezone Asia/Karachi
uv run friday scheduler start
```

The scheduler command stays in the foreground; leave it running in a terminal or service. The creation command uses the scheduler database configured by OpenFriday. No new dependency was added.

Install the example skills into your user skill directory, then list them:

```powershell
New-Item -ItemType Directory -Force "$HOME\.openjarvis\skills" | Out-Null; Copy-Item .\my_skills\*.toml "$HOME\.openjarvis\skills\"
uv run friday skill list
```

**Not run with the real home directory:** copying these files changes the user's skill configuration. Skill discovery was checked in an isolated temporary home instead.

On macOS or Linux, use `mkdir -p ~/.openjarvis/skills && cp my_skills/*.toml ~/.openjarvis/skills/` in place of the PowerShell copy command.

Speak a one-shot answer or start hands-free listening:

```sh
uv run friday ask --model qwen3:4b --speak "Say hello."
uv run friday listen --wake-word friday --agent orchestrator
```

**Not run end to end:** `ask` did not finish local inference; `listen` needs a microphone and configured STT/TTS backends, which were not available for a hardware check.

Say “Friday, what time is it?” to ask a question. Say “Friday” alone to hear “Yes?” before the next request. Say “Friday, stop listening” or “Friday, goodbye” to exit. To try the GUI, install Node.js 22+, run `npm ci` in `frontend/`, then run `uv run friday gui` from the repository root.

## More detail

- [Architecture notes](docs/my-notes/ARCHITECTURE.md)
- [Manual test checklist](docs/my-notes/MANUAL_TESTS.md)
- [Three-minute demo script](docs/my-notes/DEMO_SCRIPT.md)
- [Skills installation notes](my_skills/README.md)\n
