# OpenFriday architecture notes

These notes describe the current OpenJarvis code before the OpenFriday changes. The Python import package remains `openjarvis`. Paths below are relative to the repository root.

## How an agent works

The CLI uses the configured `agent.default_agent` for text requests; its default is `simple`. The simple agent makes one model call and does not run a tool loop. The SDK behaves differently: `Jarvis().ask()` defaults to direct mode, which calls the model without an agent. See `docs/architecture/query-flow.md` for those distinctions. To have an agent use tools, choose a tool-capable agent and enable tools.

In `src/openjarvis/agents/orchestrator.py`, `OrchestratorAgent._run_function_calling` prepares messages and tool definitions, then asks the model for a response. If the model returns tool calls, the agent builds `ToolCall` objects, executes them through its executor, and appends each result as a `TOOL` message. It then asks the model again with that updated conversation. It returns a final answer when the model responds without tool calls, or stops at the configured `max_turns` limit (10 by default). The loop guard can block repeated identical calls and A-B-A-B cycles.

## Tools and skills

A tool is a Python class derived from `BaseTool` in `src/openjarvis/tools/_stubs.py`. It provides a `ToolSpec` (including a JSON-schema `parameters` object) and an `execute(**params)` method that returns a `ToolResult`. `@ToolRegistry.register("name")` makes it discoverable. For a built-in tool, add its module to `_BUILTIN_TOOL_MODULES` in `src/openjarvis/tools/__init__.py` so it is imported and registered. `src/openjarvis/tools/calculator.py` is a concrete example. Then add tests under `tests/tools/` following nearby tool tests.

A skill packages a sequence of work and is exposed to agents as a skill tool. `SkillManager` discovers skill manifests and wraps them with `SkillTool`; agents receive the skill catalog in their prompt and can invoke a skill when useful. A TOML skill contains ordered tool steps. `SkillExecutor` runs those steps and makes earlier outputs available to later steps through named context keys and `{placeholder}` substitutions. A `SKILL.md` can also describe an agent skill in the agentskills.io format.

To add a TOML skill, write a manifest with a unique name and steps that reference registered tool names, then load and test it with `openjarvis.skills.loader.load_skill`. Check its execution with a `SkillExecutor` and the needed tool instances. User skills can be placed in `~/.openjarvis/skills/`; flat TOML files are discovered and shown by `jarvis skill list`. Built-in skills under `src/openjarvis/skills/data/` are packaged separately and do not appear in that user list. More detail is in `docs/architecture/skills.md`.

## Choosing a model engine

The configured engine is `engine.default` in the application config; `get_engine` in `src/openjarvis/engine/_discovery.py` first checks that engine's health. When a model name is supplied, the candidate must also pass `can_serve(model)`. If the configured engine is unavailable, `get_engine` tries discovered alternatives, preferring the same local or cloud class when possible. `can_serve` answers whether a backend can handle a named model; it does not itself choose the model.

`MultiEngine` in `src/openjarvis/engine/multi.py` routes to the engine that lists a model. If a model is not in the discovered list, prefixes such as `gpt-`, `claude-`, `gemini-`, and `openrouter/` route it to the cloud engine. Unknown non-cloud names raise an error rather than silently switching to cloud. Local backends include Ollama (`src/openjarvis/engine/ollama.py`), vLLM (the OpenAI-compatible engine registration), and llama.cpp (`src/openjarvis/engine/llama_cpp.py`). Cloud credentials are read from environment variables by the cloud engine, including `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `GOOGLE_API_KEY`; keys should not be stored in the repository. Provider setup is described in `docs/architecture/engine.md`.

When no model is specified in the CLI ask path, it consults `intelligence.default_model` and the configured routing policy. The default heuristic policy is `HeuristicRouter` in `src/openjarvis/learning/routing/router.py`. It analyzes query traits and picks from available models, favoring smaller models for simple requests and larger or code-capable models for more demanding requests; configured defaults and fallbacks apply as documented in its rules. An explicit model avoids that choice. The Python SDK's `_resolve_model` first uses `intelligence.default_model`; its exact fallback behavior is implemented there.

## How the interfaces connect

The Click CLI is assembled in `src/openjarvis/cli/__init__.py`; its ask path calls the SDK/core in-process. The Python SDK (`src/openjarvis/sdk.py`, `Jarvis`) also calls the shared core directly. The web GUI is a React frontend in `frontend/`; it sends HTTP requests to the FastAPI application created by `create_app` in `src/openjarvis/server/app.py`. The server API routes connect those requests to the same OpenJarvis core services. Thus CLI and SDK are in-process entry points, while the GUI crosses an HTTP boundary at the server.

```mermaid
flowchart LR
    CLI[Click CLI] --> Core
    SDK[Python SDK] --> Core
    GUI[React Web GUI] -->|HTTP| API[FastAPI server]
    API --> Core

    subgraph Shared core
        Core[Core services]
        Agent[Agent loop]
        Tools[Tools and skills]
        Config[Config and model router]
        Core --> Agent
        Core --> Tools
        Core --> Config
    end

    Config --> Engines
    subgraph Engines
        Engines[Engine selection]
        Engines --> Local[Local: Ollama / vLLM / llama.cpp]
        Engines --> Cloud[Cloud: OpenAI / Anthropic / Gemini]
    end
```
