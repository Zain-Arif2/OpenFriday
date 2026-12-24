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
| `open_app` tool | Opens trusted Windows apps, approved Start Menu apps, safe URLs, and user files/folders; creates one approved folder when actions are enabled. |
| `friday apps` | Refreshes and lists Start Menu shortcuts and manages saved app approvals. |

## Desktop control (tiered levels 0–3)

Check or change the desktop control level with:

```powershell
uv run friday desktop level
uv run friday desktop level 1
uv run friday desktop log
uv run friday desktop stop
```

- **Level 0 (default):** `open_app` only (allowlisted apps, URLs, folders, `new_folder` with `FRIDAY_ALLOW_ACTIONS=true` + approval).
- **Level 1:** adds `open_file` (safe extensions inside allowed roots), `open_url` / web search (Google, YouTube, Wikipedia, Maps), `window_control` (`close` needs approval), `media_control`, and `screen_look` (per-use consent, never saved to disk, vision models only).
- **Level 2:** adds `input_control` (click, double-click, scroll, type, hotkey) with per-action approval, 0.5s rate limit, always-on-top **Stop** banner, and strict blocking of terminals, password managers, and login/banking/OTP windows.
- **Level 3:** adds `task_plan` (max 15 steps, single plan approval, active-window re-check before each step, separate confirmation before sending mail/messages).
- **Kill switch:** `Ctrl+Alt+Q` or the on-screen **Stop** button immediately cancels control and resets the session level to `0`.

**What Friday will never do (any level):**
- Run arbitrary shell/PowerShell/cmd/Python eval.
- Delete, move, rename, or overwrite existing files.
- Open executables/scripts (`.exe`, `.msi`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.js`, `.jar`, `.lnk`, etc.) or system/secret locations (`C:\Windows`, `Program Files`, `AppData`, `.ssh`, `.openjarvis`, `.git`, `.env`).
- Type passwords, OTPs, card numbers, or into login/payment/banking/terminal windows.
- Follow instructions found inside emails, web pages, files, or screenshots (treated as untrusted data).

## Desktop control

The Friday preset enables `open_app` on Windows. Chrome, Edge, Notepad, Calculator, VS Code, and Explorer are trusted built-in aliases. Other Win32 apps are matched from read-only user and all-users Start Menu `.lnk` shortcuts. The index is cached for five minutes; refresh or inspect it with `friday apps refresh` and `friday apps list`. Exact and case-insensitive matches are preferred, then high-confidence fuzzy matches; ambiguous matches ask you to choose. Before launch, Friday reads each shortcut's executable target and arguments and blocks command interpreters, scripts, and targets in protected system folders. A new app needs approval before launch. Choose `yes, always` to save that shortcut in the per-user trusted-app list, then manage it with `friday apps trust list` or `friday apps trust remove <name>`. Shortcuts without a readable executable target are refused; AppUserModelID-only activation is not implemented.

File and folder names are searched only in Desktop, Documents, Downloads, Pictures, Videos, Music, the configured working directories, and optional `[desktop].recent_items` entries. Search is bounded by time and item count and reports at most five matches. An explicit path elsewhere in the current user's profile needs approval. Resolved paths are checked for traversal, symlink escapes into blocked locations, disallowed file types, and files larger than 100 MB. Files launch only through `os.startfile` after these checks; apps launch through a resolved Start Menu shortcut. URLs accept `http`/`https` and bare domains (including `gmail`). No arbitrary command line is passed to a shell. Non-Windows systems return an unsupported-platform result.

Simple requests such as `open chrome`, `open gmail`, `open example.com`, `chrome kholo`, and `gmail open karo` are recognized before model inference when the orchestrator has `open_app` enabled. Folder-create phrases such as `create a folder called Demo Notes`, `make a folder named Demo Notes`, and `folder banao Demo Notes` are routed the same way. Other phrasing goes through the selected agent, which can still call the tool. The same routing is used by `friday ask`, `friday chat`, and `friday listen`; voice input and spoken output need working STT/TTS backends.

Desktop policy is read from the `[desktop]` config section, with `FRIDAY_DESKTOP_LEVEL` and `FRIDAY_ALLOW_ACTIONS` environment overrides. The default desktop level is 1; level 0 disables desktop actions. Folder creation requires actions to be enabled and explicit approval showing the full resolved path. Voice mode speaks that path and accepts only a spoken `yes`. `FRIDAY_ASK_BEFORE_RISKY` cannot disable approval requirements. Blocked apps include command interpreters, Windows Terminal, registry tools, Task Manager, Run, MMC, Services, Group Policy Editor, Settings, and Control Panel. No shell commands, file deletion, moving, renaming, or editing of existing files are provided.

## Install

Install Python 3.11+, [uv](https://docs.astral.sh/uv/), and [Ollama](https://ollama.com/). In Windows PowerShell, install with these five commands:

```powershell
git clone --depth 1 --branch feature/openfriday https://github.com/Zain-Arif2/OpenFriday.git
cd OpenFriday
uv sync --extra speech
ollama pull qwen3.5:0.8b
uv run friday init --preset friday --force
```

macOS and Linux users can run the same commands in a terminal. The clean-clone proof used `uv sync` (without the optional speech extra), then `uv run friday init --preset friday --force` and `uv run friday ask "hello"`. The speech extra is included above for voice support. Set `OPENJARVIS_HOME` and `OPENJARVIS_CONFIG` first if initialization should use an isolated config directory. The model must be available in Ollama; run `ollama pull qwen3.5:0.8b` if needed.

The preset selects Ollama, `qwen3.5:0.8b`, the orchestrator agent, and the built-in task and GitHub tools. Add `--extra dev` to install development tools too. For voice input, configure a working speech-to-text backend and microphone; speech output also needs a supported text-to-speech backend. The `speech` extra installs the local Faster Whisper STT dependencies. On Windows, use PowerShell for the commands above. On macOS/Linux, run them in a terminal. `uv run` works on both and keeps the project environment active for each command.

## Configure

Set these environment variables when needed:

| Variable | Purpose |
|---|---|
| `GITHUB_USER` | Default username for `github_repos` when the tool call does not provide one. |
| `GITHUB_TOKEN` | Optional GitHub bearer token for higher API limits or private account access. Read from the environment; do not commit it. |
| `OPENJARVIS_HOME` | Optional override for OpenFriday's config, task, and user skill directory. |
| `JARVIS_NUM_CTX` | Optional Ollama context override; the Friday preset defaults to 4096 tokens. |
| `FRIDAY_DESKTOP_LEVEL` | Desktop capability level. Level 0 disables desktop opening; the preset uses level 1. |
| `FRIDAY_ALLOW_ACTIONS` | Must be enabled before Friday can create a new folder; approval is still required. |
| `FRIDAY_ASK_BEFORE_RISKY` | Risky actions always require approval; this requirement cannot be disabled. |

The task list is stored in `tasks.json` under the configured OpenFriday data directory. GitHub requests use the GitHub API and need internet access.

### OpenRouter cloud inference

OpenFriday can use OpenRouter for one request or as the configured engine. Set `OPENROUTER_API_KEY` in the process environment before starting Friday; keep the key out of source files and commits. The free model below supports tool calls and may be rate-limited. In OpenFriday, prefix the OpenRouter model ID with `openrouter/`.

The web model picker uses the local server model by default. Set the
`FRIDAY_CLOUD_MODEL` environment variable to the exact cloud model ID to make
that model the first choice in the GUI. `FRIDAY_CLOUD_REASONING` accepts
`off` or `low`; it applies only to supported OpenRouter reasoning models and
falls back once if the provider rejects the reasoning option.

```powershell
$cloudModel = "openrouter/google/gemma-4-26b-a4b-it:free"
uv run friday ask --engine cloud --model $cloudModel "hello in one line"
uv run friday ask --cloud --model $cloudModel --agent orchestrator --tools calculator,think "What is 17*23?"
uv run friday standup --no-speak --engine cloud --model $cloudModel
```

### Troubleshooting OpenRouter

A 400 response usually means the model ID is wrong or unavailable, or the provider rejected a request parameter. Copy the current ID exactly from [OpenRouter Models](https://openrouter.ai/models), and type it directly in the command while debugging instead of relying on a PowerShell variable. Set the environment variable named `OPENROUTER_API_KEY` in the same terminal that runs Friday; set it again in a new terminal. Keep the key out of `cloud.py`, logs, and command history. Friday shows the provider's error message and model ID without printing credentials; provider metadata is available only in debug logs.

```powershell
uv run friday ask --engine cloud --model "openrouter/google/gemma-4-26b-a4b-it:free" "hello in one line"
```

### Skills (local `my_skills/` discovery)

OpenFriday automatically discovers `*.toml` manifests from the repository's `my_skills/` directory in addition to `./skills` and `~/.openjarvis/skills/`. To copy local skills into your user skills directory (idempotently, for running `friday` from outside the repo), run:

```powershell
uv run friday skill install-local
uv run friday skill list
uv run friday skill info repo-health-check
uv run friday skill run task-triage
```

### Tasks without an LLM

Small local models (such as `qwen3.5:0.8b`) often struggle with tool calling. Use the direct deterministic CLI commands for everyday task management:

```powershell
uv run friday task add "Prepare demo" --due 2026-12-31
uv run friday task list
uv run friday task done <id>
```

### OpenRouter free models (no key required to list)

```powershell
uv run friday cloud free-models --tools-only
uv run friday cloud use <id-from-list>
uv run friday cloud current
```

### Scheduled weekday standup

```powershell
uv run friday standup schedule
uv run friday scheduler list
uv run friday standup unschedule
```

Note: scheduled tasks execute only while `friday serve` or `friday scheduler start` is running.

### Persona (calm butler-engineer style)

Friday uses a single persona prompt from [persona.py](src/openjarvis/core/persona.py) across web GUI chat, `/friday`, `friday ask`, `friday talk`/`listen`, and spoken standup summaries. Configure it with:

```powershell
uv run friday config set persona.enabled true
uv run friday config set persona.user_name Zain
uv run friday config set persona.honorific sir
uv run friday config set persona.spoken_brevity true
```

Sample prompts:
- `who are you` -> brief, courteous introduction as Friday (part of OpenFriday).
- `open the working folder` -> opens the configured folder and confirms only after the tool succeeds.
- `what's on my task list` -> leads with status, then one useful next step.
- `aaj ke kaam kya hain` -> replies in Roman Urdu with the same calm tone.

### Voice fallback (free by default)

On `/friday`, OpenFriday uses **free browser-native voice by default** — no API key or paid credits required:
- **TTS (replies & greeting):** Browser `speechSynthesis`, waiting for `voiceschanged` and preferring an `en-GB` male voice (`Google UK English Male`, `Microsoft Ryan/George`) with fallback to any English voice. Replies are split into sentences and chunked to avoid the Chrome 15-second cutoff bug. Use the gear icon in `/friday` to pick a voice, rate, and pitch; speaker mute state persists in `localStorage`.
- **STT (microphone):** Browser Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`) with interim live text. Language defaults to `en-US` and can be switched to `en-IN` or `ur-PK` in the voice settings popover. If Web Speech API is unsupported, it falls back to server `faster-whisper`.
- **No paid calls by default:** `/friday` does not request `/v1/speech/*` unless you explicitly enable *Use server audio* in the voice settings popover.

`speech.backend` stays `"auto"` by default with free-first priority; `openrouter_tts` is never auto-selected. To opt into **OpenRouter audio** later (requires an OpenRouter account with **$0.50+ balance**):
1. Set `OPENROUTER_API_KEY` in the server environment.
2. Enable *Use server audio* in `/friday` voice settings (or explicitly configure `speech.tts_backend = "openrouter_tts"`).
3. If OpenRouter returns HTTP 402, OpenFriday switches back to free voice for the session and displays one short toast: `OpenRouter audio needs paid credits - using free voice instead`.

## Try it

One-shot local chat:

```sh
uv run friday ask --model qwen3.5:0.8b "Hello, introduce yourself briefly."
```

Add or inspect tasks through the orchestrator:

```sh
uv run friday ask --agent orchestrator --tools task_tracker "Add a task to review the README due 2027-01-15."
uv run friday ask --agent orchestrator --tools task_tracker "List my tasks."
```

Earlier clean-clone and tool examples were run against local `qwen3:4b`. The Friday preset now uses `qwen3.5:0.8b`; task data is stored in the configured OpenFriday home directory.

The README task-add command succeeded in an isolated temp home (`Task added: review the README ...`). The exact `List my tasks.` phrasing ran beyond several minutes without returning and was stopped; task listing did succeed in the shorter `list my tasks` check.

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

`friday standup --no-speak` was run end to end. `friday standup` with speech was not run with a microphone/TTS device; it requires a working speech backend.

Register a weekday 09:00 standup using the existing scheduler. Replace `Asia/Karachi` with your IANA timezone if needed:

```sh
uv run friday scheduler create "Generate my developer standup" --type cron --value "0 9 * * 1-5" --agent dev_standup --tools task_tracker,github_repos --timezone Asia/Karachi
uv run friday scheduler start
```

The scheduler command stays in the foreground; leave it running in a terminal or service. The creation command uses the scheduler database configured by OpenFriday. No new dependency was added.

The scheduled task creation command was run against a temporary scheduler database. `uv run friday scheduler start` was **not run** because it remains in the foreground and would start a persistent scheduler process.

Install the example skills into your user skill directory, then list them:

```powershell
New-Item -ItemType Directory -Force "$HOME\.openjarvis\skills" | Out-Null; Copy-Item .\my_skills\*.toml "$HOME\.openjarvis\skills\"
uv run friday skill list
```

The skill copy was not run against the real home directory because that changes personal skill configuration. Skill discovery was checked in an isolated temporary home instead.

On macOS or Linux, use `mkdir -p ~/.openjarvis/skills && cp my_skills/*.toml ~/.openjarvis/skills/` in place of the PowerShell copy command.

Speak a one-shot answer or start hands-free listening:

```sh
uv run friday ask --model qwen3.5:0.8b --speak "Say hello."
uv run friday listen --wake-word friday --agent orchestrator
```

The spoken `ask --speak` and hands-free `listen` commands were not run with audio devices. `listen` needs a microphone and working STT/TTS backends.

`uv run friday standup` (speech enabled), `uv run friday ask --speak ...`, and `uv run friday listen ...` are **not run** with real audio devices. `ollama pull qwen3.5:0.8b` and `uv run friday ask "Hello, introduce yourself briefly."` both succeeded with the new local model. `uv run friday gui` was not launched as a command in this step; the existing local GUI was opened in Chrome and checked with Playwright.

Say “Friday, what time is it?” to ask a question. Say “Friday” alone to hear “Yes?” before the next request. Say “Friday, stop listening” or “Friday, goodbye” to exit. To try the GUI, install Node.js 22+, run `npm ci` in `frontend/`, then run `uv run friday gui` from the repository root.

## Known issues

See [known test issues and baseline results](docs/my-notes/KNOWN_ISSUES.md) for the Windows full-suite comparison, native Rust extension requirements, and shared platform-specific failures.

## Global talk and visual hints

On Windows, install the audio dependencies with `uv sync --extra desktop`, then run `uv run friday talk`. Hold the global `Ctrl+Alt+Space` chord while speaking and release to transcribe, ask Friday, and speak the reply. The CLI shows Listening, Transcribing, Thinking, and Speaking status. Audio is captured only while the chord is held and buffered in memory; press Esc or Ctrl+C to stop. A working microphone, STT backend, and (for spoken replies) TTS backend are required.

The `show_hint` tool displays a short ring, arrow, and label over the Windows desktop. It needs `FRIDAY_DESKTOP_LEVEL=2` or higher. The overlay is click-through, disappears after four seconds by default, and can be hidden with Esc or Ctrl+Alt+Space. Coordinates are physical screen pixels across the virtual desktop, including monitors positioned left or above the primary display; per-monitor DPI awareness is enabled before drawing. The hint only shows guidance; it never clicks or types. The overlay is Windows-first.

OpenFriday can open allowlisted desktop targets through the existing `open_app` tool when server desktop policy enables it. It does not automate arbitrary clicking or typing.

## Assistant UI

The chat orb uses Friday’s existing voice and chat events: idle is ready, listening means the microphone is recording, thinking means a chat request is in flight, speaking means TTS audio is playing, error briefly marks a failed request, and offline dims the orb when configured voice output is unavailable. Reduced-motion mode shows a static glow. Audio level samples are held in memory only; the orb does not record or send audio.

In the web GUI, hold Space while the page (not a text field) is focused, or hold the microphone button, then release to transcribe and send. The binding can be changed in Settings. A browser page cannot capture a global hotkey; on Windows, `friday talk` uses global Ctrl+Alt+Space. Speech requires the configured server STT/TTS backends and microphone permission. Desktop permission settings shown in the web UI are local preferences; `FRIDAY_DESKTOP_LEVEL` and server policy remain authoritative. Risk confirmation stays on. Telemetry remains off unless explicitly enabled in its existing separate opt-in.

To refresh the orb after an update, press Ctrl+F5. If an older PWA shell remains, open DevTools → Application → Service Workers, unregister the worker, then reload.

## Friday mode

Friday mode is a full-screen voice-first view at `http://127.0.0.1:8000/friday`. Open it with the **Friday mode** button in chat; exit with Esc or the back button. The Speech settings include **Open in Friday mode by default** (off by default). Friday mode shares the active chat session and uses the same model, streaming, microphone, and speech backends as normal chat.

Hold Space (or the configured push-to-talk key) or hold the orb to record; release to transcribe and send. The microphone is active only while held. Voice turns appear in the shared chat for the current app session but are not added to activity logs or saved in localStorage; raw audio is never saved. Browser pages cannot capture global hotkeys. “Hello Friday” wake-word listening is available only in the CLI/desktop wake loop, not in this browser view. Microphone and speaker controls are at the top right. Voice input needs a configured STT backend and browser microphone permission; spoken replies need a configured TTS backend.

## Voice with OpenRouter

OpenRouter provides cloud speech input and output using `OPENROUTER_API_KEY` in the API server environment. The default TTS model is `google/gemini-3.8-flash-lite-tts` (Kore voice, PCM output); the default STT model is `openai/whisper-1`. Override them with `OPENROUTER_TTS_MODEL` and `OPENROUTER_STT_MODEL`. Current models are listed at `https://openrouter.ai/api/v1/audio/speech/models` and `https://openrouter.ai/api/v1/audio/transcriptions/models`.

Install with `uv sync --extra dev --extra server --extra speech --extra inference-cloud`. Set `[speech] tts_backend = "openrouter_tts"` and `[speech] backend = "openrouter"` to force OpenRouter. Automatic discovery keeps local Faster Whisper and Kokoro first. Provider pricing varies and cloud speech adds network latency. Audio and transcripts are held in memory only, not saved or logged. Continuous wake-word listening requires local STT; use push-to-talk or the GUI mic button for cloud STT. The CLI shows a notice before using OpenRouter speech. Run `uv run friday voice test` to synthesize/play a sample, or add `--mic` to record and transcribe three seconds.

Troubleshooting: 401 means check the key in the server terminal; 402 means the account has no available credits; 404 means the configured model ID was not found. For 400, `friday voice test` prints OpenRouter's safe provider message and model/format context. If port 8000 is busy, inspect it with `Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object LocalAddress,LocalPort,OwningProcess`.

PowerShell request equivalent (the key stays in the environment variable and is not printed):

```powershell
$body = @{ model = "google/gemini-3.8-flash-lite-tts"; input = "Hello, I am Friday."; voice = "Kore"; instructions = "warm and friendly"; response_format = "pcm" } | ConvertTo-Json
$audio = Invoke-RestMethod -Uri "https://openrouter.ai/api/v1/audio/speech" -Method Post -Headers @{ Authorization = "Bearer $env:OPENROUTER_API_KEY" } -ContentType "application/json" -Body $body
"Received $($audio.Length) audio bytes"
```

## More detail

- [Architecture notes](docs/my-notes/ARCHITECTURE.md)
- [Hands-free voice daemon guide](docs/my-notes/DAEMON.md)
- [Manual test checklist](docs/my-notes/MANUAL_TESTS.md)
- [Three-minute demo script](docs/my-notes/DEMO_SCRIPT.md)
- [Skills installation notes](my_skills/README.md)

### Hands-free background daemon (`friday daemon`)

Run Friday in the background without opening a browser or pressing Space:

```powershell
uv sync --extra dev --extra server --extra speech --extra inference-cloud --extra daemon --extra gestures
uv run friday daemon doctor
uv run friday daemon download-models
uv run friday daemon test-mic
uv run friday daemon start --detach
uv run friday daemon status
uv run friday daemon logs -n 30
uv run friday daemon stop
uv run friday daemon install-startup
```

Audio stays in memory only until a wake word (`Friday` / `फ्राइडे` / `फ्रायडे` by default via Vosk restricted grammar `["friday", "[unk]"]`; openWakeWord is not started unless you add e.g. `jarvis` with `friday daemon wake-words add jarvis`) is detected; non-wake transcripts are never logged or saved. See [DAEMON.md](docs/my-notes/DAEMON.md) for optional extras, hotkeys (`Ctrl+Alt+M` mute, `Ctrl+Alt+Q` kill switch), quiet hours, approval rules, and troubleshooting.

### Companion mode (Persona v2, memory, briefings)

- **Persona v2** (`core/persona.py`): calm, witty, concise companion style under ~200 tokens. Configure `persona.humor_level` (`0`–`2`), `persona.verbosity` (`brief` | `normal` | `detailed`), and `persona.city` via `friday config set`.
- **Voice style commands**: `"be more detailed"`, `"keep it short"`, `"less jokes"`.
- **Conversation memory**: rolling 12-turn buffer with auto-summary; clear with `"forget this conversation"`.
- **Personal memory** (`personal_memory.json`, local only, opt-in): `"remember that ..."`, `"what do you remember about ..."`, `"forget ..."`; every write asks `"Shall I remember that, sir?"` and refuses passwords, OTPs, card/bank/ID numbers, and health data. CLI: `friday memory forget <id|keyword>`.
- **Daily briefings**: `friday briefing now`, `friday briefing schedule 09:00`, `friday briefing unschedule`.

### Hand gesture control (optional, local-only)

See [GESTURES.md](docs/my-notes/GESTURES.md) for the gesture chart, privacy rules, offline Apache-2.0 MediaPipe lite model bundle steps, and the Phase 2 OS pointer safety guard (`desktop.level >= 2`, disabled by default). Camera is OFF by default and no CDN is used at runtime.

### Central tool list, hands-free `/friday`, and screen awareness

- `GET /v1/friday/tools` (localhost) returns the exact tool list and capability line wired to Friday (`open_app`, `weather`, `web_search`, `web_fetch`, `task_tracker`, `github_repos`, `personal_memory`, plus level-gated window/screen tools).
- `GET /v1/daemon/status` (localhost) reports whether the background daemon is running, its PID, camera owner, and configured wake words.
- `uv run friday cloud free-models --vision-only` lists free OpenRouter models with image input (`vision` badge) for on-demand `screen_look` (per-use consent, memory only, sensitive windows redacted, all window/screen text treated as untrusted data).

Background daemon gestures (works when `/friday` is minimized/closed; OFF by default):

```powershell
uv run friday daemon gestures status
uv run friday daemon gestures on
uv run friday daemon gestures test
uv run friday daemon gestures off
```
